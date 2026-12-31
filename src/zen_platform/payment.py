"""Payment-provider boundary and Midtrans Snap adapter.

Durable payment-intent persistence lives in zen_platform.payment_sqlite;
HTTP ingress is a separate ASGI layer. This module does not enable live
payments or provide a production application composition by itself.
"""

from __future__ import annotations

import base64
import hashlib
import hmac
import json
import re
import urllib.error
import urllib.parse
import urllib.request
from dataclasses import dataclass
from decimal import Decimal, InvalidOperation
from typing import Callable, Protocol


_ORDER_ID_PATTERN = re.compile(r"[A-Za-z0-9][A-Za-z0-9._:-]{0,49}")
_CURRENCY = "IDR"
_MIDTRANS_SNAP_HOSTS = frozenset({"app.sandbox.midtrans.com", "app.midtrans.com"})
_MIDTRANS_API_HOSTS = frozenset({"api.sandbox.midtrans.com", "api.midtrans.com"})


class PaymentError(Exception):
    """Base class for safe payment integration failures."""


class PaymentProviderError(PaymentError):
    """The provider request failed or returned an invalid response."""


class PaymentIntentConflict(PaymentError):
    """A durable payment intent conflicts with an existing order."""


class PaymentCheckoutInProgress(PaymentError):
    """Another request currently owns checkout creation for this order."""


class PaymentVerificationError(PaymentError):
    """A provider notification or status could not be verified."""


class PaymentNotSettledError(PaymentVerificationError):
    """The provider confirms that the transaction has not settled yet."""


@dataclass(frozen=True, slots=True)
class PaymentIntent:
    """Trusted server-side mapping between an order and its billing account."""

    order_id: str
    tenant_id: str
    amount: Decimal
    currency: str = _CURRENCY

    def __post_init__(self) -> None:
        if type(self.order_id) is not str or not _ORDER_ID_PATTERN.fullmatch(
            self.order_id
        ):
            raise ValueError("payment intent order_id is invalid")
        if type(self.tenant_id) is not str or not re.fullmatch(
            r"[a-z0-9][a-z0-9-]{0,62}", self.tenant_id
        ):
            raise ValueError("payment intent tenant_id is invalid")
        if (
            type(self.amount) is not Decimal
            or not self.amount.is_finite()
            or self.amount <= 0
            or self.amount != self.amount.to_integral_value()
        ):
            raise ValueError("payment intent amount must be a positive whole IDR value")
        if self.currency != _CURRENCY:
            raise ValueError("payment intent currency must be IDR")


@dataclass(frozen=True, slots=True)
class PaymentCheckout:
    order_id: str
    token: str
    redirect_url: str


@dataclass(frozen=True, slots=True)
class VerifiedPayment:
    order_id: str
    transaction_id: str
    amount: Decimal
    currency: str
    transaction_status: str
    fraud_status: str | None = None


class PaymentIntentRepository(Protocol):
    """Trusted lookup contract; implementations must be durable in production."""

    def get_by_order_id(self, order_id: str) -> PaymentIntent:
        """Return the server-created intent, never data supplied by a webhook."""
        ...

    def list_pending(self, *, limit: int = 100) -> tuple[PaymentIntent, ...]:
        """Return a bounded, deterministic batch of pending trusted intents."""
        ...

    def get_checkout(self, order_id: str) -> PaymentCheckout | None:
        """Return the persisted Snap session, if one has already been created."""
        ...

    def claim_checkout(self, order_id: str) -> str | None:
        """Acquire a bounded lease for creating the Snap session."""
        ...

    def save_checkout(
        self, checkout: PaymentCheckout, *, claim_token: str
    ) -> PaymentCheckout:
        """Persist one Snap session under its active claim."""
        ...

    def release_checkout_claim(self, order_id: str, claim_token: str) -> None:
        """Release a checkout claim after a provider failure."""
        ...


class BillingCreditRepository(Protocol):
    def credit(
        self,
        tenant_id: str,
        amount: Decimal,
        *,
        currency: str,
        idempotency_key: str,
        payment_reference: str,
    ) -> object:
        """Post a credit after trusted payment verification."""
        ...


class PaymentProvider(Protocol):
    def create_checkout(
        self, order_id: str, amount: Decimal, currency: str
    ) -> PaymentCheckout:
        """Create a hosted checkout session."""

    def verify_webhook_signature(self, payload: dict[str, object]) -> bool:
        """Verify the provider's webhook signature."""

    def fetch_verified_payment(self, order_id: str) -> VerifiedPayment:
        """Fetch canonical payment state directly from the provider."""


class MidtransSnapProvider:
    """Midtrans Snap adapter using only Python's standard library.

    The server key is supplied at runtime and is never included in error text.
    Sandbox is the default; production requires an explicit base URL.
    """

    def __init__(
        self,
        server_key: str,
        *,
        base_url: str = "https://app.sandbox.midtrans.com",
        status_base_url: str = "https://api.sandbox.midtrans.com",
        timeout: float = 10.0,
        opener: Callable[..., object] | None = None,
    ) -> None:
        if type(server_key) is not str or not server_key.strip():
            raise ValueError("server_key must be a non-empty string")
        if type(timeout) not in (int, float) or timeout <= 0 or timeout > 60:
            raise ValueError("timeout must be greater than 0 and at most 60 seconds")
        self._server_key = server_key
        self._base_url = self._validate_base_url(
            base_url, allowed_hosts=_MIDTRANS_SNAP_HOSTS
        )
        self._status_base_url = self._validate_base_url(
            status_base_url, allowed_hosts=_MIDTRANS_API_HOSTS
        )
        snap_is_sandbox = urllib.parse.urlsplit(self._base_url).hostname.startswith(
            "app.sandbox."
        )
        api_is_sandbox = urllib.parse.urlsplit(
            self._status_base_url
        ).hostname.startswith("api.sandbox.")
        if snap_is_sandbox != api_is_sandbox:
            raise ValueError(
                "Midtrans Snap and API origins must use the same environment"
            )
        self._timeout = float(timeout)
        self._opener = opener or urllib.request.urlopen

    @staticmethod
    def _validate_base_url(value: str, *, allowed_hosts: frozenset[str]) -> str:
        if type(value) is not str:
            raise ValueError("provider base URL must be a string")
        try:
            parsed = urllib.parse.urlsplit(value)
            hostname = parsed.hostname
            port = parsed.port
        except ValueError:
            raise ValueError("provider base URL is invalid") from None
        if (
            parsed.scheme != "https"
            or not hostname
            or hostname not in allowed_hosts
            or parsed.netloc != hostname
            or parsed.username is not None
            or parsed.password is not None
            or port is not None
        ):
            raise ValueError("provider base URL is not an approved Midtrans origin")
        if parsed.path not in ("", "/") or parsed.query or parsed.fragment:
            raise ValueError("provider base URL must not contain a path or query")
        return f"https://{hostname}"

    def create_checkout(
        self, order_id: str, amount: Decimal, currency: str
    ) -> PaymentCheckout:
        self._validate_order_id(order_id)
        amount = self._validate_idr_amount(amount)
        if currency != _CURRENCY:
            raise ValueError("Midtrans adapter currently supports IDR only")
        payload = {
            "transaction_details": {
                "order_id": order_id,
                "gross_amount": int(amount),
            }
        }
        response = self._request(
            "POST",
            f"{self._base_url}/snap/v1/transactions",
            payload,
        )
        token = response.get("token")
        redirect_url = response.get("redirect_url")
        redirect = (
            urllib.parse.urlsplit(redirect_url) if type(redirect_url) is str else None
        )
        expected_host = urllib.parse.urlsplit(self._base_url).netloc
        if (
            type(token) is not str
            or not token
            or redirect is None
            or redirect.scheme != "https"
            or redirect.netloc != expected_host
        ):
            raise PaymentProviderError("Midtrans returned an invalid checkout response")
        return PaymentCheckout(order_id, token, redirect_url)

    def verify_webhook_signature(self, payload: dict[str, object]) -> bool:
        if type(payload) is not dict:
            return False
        order_id = payload.get("order_id")
        status_code = payload.get("status_code")
        gross_amount = payload.get("gross_amount")
        signature_key = payload.get("signature_key")
        if not all(
            type(value) is str and value
            for value in (order_id, status_code, gross_amount, signature_key)
        ):
            return False
        if not _ORDER_ID_PATTERN.fullmatch(order_id):
            return False
        raw = f"{order_id}{status_code}{gross_amount}{self._server_key}".encode()
        expected = hashlib.sha512(raw).hexdigest()
        return hmac.compare_digest(expected, signature_key)

    def fetch_verified_payment(self, order_id: str) -> VerifiedPayment:
        self._validate_order_id(order_id)
        encoded_order_id = urllib.parse.quote(order_id, safe="")
        response = self._request(
            "GET",
            f"{self._status_base_url}/v2/{encoded_order_id}/status",
        )
        returned_order_id = response.get("order_id")
        transaction_id = response.get("transaction_id")
        transaction_status = response.get("transaction_status")
        fraud_status = response.get("fraud_status")
        if returned_order_id != order_id:
            raise PaymentVerificationError("Midtrans order ID does not match")
        if type(transaction_id) is not str or not transaction_id:
            raise PaymentVerificationError("Midtrans transaction ID is missing")
        if transaction_status == "pending":
            raise PaymentNotSettledError("Midtrans payment is not settled yet")
        if response.get("status_code") != "200":
            raise PaymentVerificationError(
                "Midtrans transaction status code is not successful"
            )
        if transaction_status != "settlement" and not (
            transaction_status == "capture" and fraud_status == "accept"
        ):
            raise PaymentVerificationError(
                "Midtrans payment state is not eligible for credit"
            )
        try:
            amount = self._validate_idr_amount(Decimal(str(response["gross_amount"])))
        except (KeyError, InvalidOperation, ValueError):
            raise PaymentVerificationError("Midtrans amount is invalid") from None
        currency = response.get("currency")
        if currency != _CURRENCY:
            raise PaymentVerificationError("Midtrans currency is not IDR")
        return VerifiedPayment(
            order_id=order_id,
            transaction_id=transaction_id,
            amount=amount,
            currency=_CURRENCY,
            transaction_status=str(transaction_status),
            fraud_status=fraud_status if type(fraud_status) is str else None,
        )

    def _request(
        self, method: str, url: str, payload: dict[str, object] | None = None
    ) -> dict[str, object]:
        credentials = base64.b64encode(f"{self._server_key}:".encode()).decode()
        body = (
            json.dumps(payload, separators=(",", ":")).encode()
            if payload is not None
            else None
        )
        request = urllib.request.Request(
            url,
            data=body,
            method=method,
            headers={
                "Authorization": f"Basic {credentials}",
                "Accept": "application/json",
                "Content-Type": "application/json",
            },
        )
        try:
            response = self._opener(request, timeout=self._timeout)
            with response:
                raw = response.read(1_048_577)
        except (OSError, urllib.error.URLError, TimeoutError):
            raise PaymentProviderError("Midtrans request failed") from None
        if len(raw) > 1_048_576:
            raise PaymentProviderError("Midtrans response exceeded the size limit")
        try:
            decoded = json.loads(raw)
        except (UnicodeDecodeError, json.JSONDecodeError):
            raise PaymentProviderError("Midtrans returned invalid JSON") from None
        if type(decoded) is not dict:
            raise PaymentProviderError("Midtrans returned an invalid response")
        return decoded

    @staticmethod
    def _validate_order_id(order_id: str) -> None:
        if type(order_id) is not str or not _ORDER_ID_PATTERN.fullmatch(order_id):
            raise ValueError(
                "order_id must be a safe identifier of at most 50 characters"
            )

    @staticmethod
    def _validate_idr_amount(amount: Decimal) -> Decimal:
        if type(amount) is not Decimal or not amount.is_finite():
            raise ValueError("amount must be a finite Decimal")
        if amount <= 0 or amount != amount.to_integral_value():
            raise ValueError("IDR amount must be a positive whole number")
        if amount > Decimal("999999999999"):
            raise ValueError("IDR amount exceeds the supported limit")
        return amount


class PaymentOrchestrator:
    """Verify provider state, resolve a trusted intent, then credit the ledger.

    The intent repository is the trust boundary for order-to-tenant mapping.
    Webhook fields never select a tenant or credit amount. Ledger idempotency
    protects retries if a process fails after crediting but before returning.
    """

    def __init__(
        self,
        provider: PaymentProvider,
        intents: PaymentIntentRepository,
        ledger: BillingCreditRepository,
    ) -> None:
        self._provider = provider
        self._intents = intents
        self._ledger = ledger

    def create_checkout(self, intent: PaymentIntent) -> PaymentCheckout:
        """Persist a trusted intent before exposing a hosted checkout URL.

        The repository must provide a durable create(intent) operation. When
        supported, a persisted Snap session is returned on retries so the
        provider is not asked to replace a token for the same order ID. A
        provider failure leaves the intent pending for a safe retry.
        """
        if not isinstance(intent, PaymentIntent):
            raise TypeError("intent must be a PaymentIntent")
        create_intent = getattr(self._intents, "create", None)
        if not callable(create_intent):
            raise PaymentError("payment intent repository is not writable")
        create_intent(intent)
        get_checkout = getattr(self._intents, "get_checkout", None)
        if callable(get_checkout):
            existing_checkout = get_checkout(intent.order_id)
            if existing_checkout is not None:
                if not isinstance(existing_checkout, PaymentCheckout):
                    raise PaymentError("stored checkout session is invalid")
                return existing_checkout

        claim_checkout = getattr(self._intents, "claim_checkout", None)
        claim_token = (
            claim_checkout(intent.order_id) if callable(claim_checkout) else None
        )
        if callable(claim_checkout) and claim_token is None:
            existing_checkout = get_checkout(intent.order_id)
            if existing_checkout is not None:
                return existing_checkout
            raise PaymentCheckoutInProgress(
                "checkout creation is already in progress for this order"
            )

        try:
            checkout = self._provider.create_checkout(
                intent.order_id, intent.amount, intent.currency
            )
            if (
                not isinstance(checkout, PaymentCheckout)
                or checkout.order_id != intent.order_id
            ):
                raise PaymentProviderError(
                    "provider checkout does not match the trusted intent"
                )
            save_checkout = getattr(self._intents, "save_checkout", None)
            if callable(save_checkout):
                if claim_token is not None:
                    return save_checkout(checkout, claim_token=claim_token)
                return save_checkout(checkout)
            return checkout
        except Exception:
            release_claim = getattr(self._intents, "release_checkout_claim", None)
            if claim_token is not None and callable(release_claim):
                release_claim(intent.order_id, claim_token)
            raise

    def process_verified_order(self, order_id: str) -> object:
        """Fetch canonical provider state and idempotently credit one trusted order."""
        if type(order_id) is not str or not _ORDER_ID_PATTERN.fullmatch(order_id):
            raise PaymentVerificationError("Midtrans order ID is invalid")
        intent = self._intents.get_by_order_id(order_id)
        if not isinstance(intent, PaymentIntent):
            raise PaymentVerificationError("Trusted payment intent is invalid")
        verified = self._provider.fetch_verified_payment(order_id)
        if not isinstance(verified, VerifiedPayment):
            raise PaymentVerificationError("Canonical provider payment is invalid")
        successful = verified.transaction_status == "settlement" or (
            verified.transaction_status == "capture"
            and verified.fraud_status == "accept"
        )
        if (
            not successful
            or verified.order_id != intent.order_id
            or type(verified.transaction_id) is not str
            or not verified.transaction_id
            or len(verified.transaction_id) > 128
            or type(verified.amount) is not Decimal
            or not verified.amount.is_finite()
            or verified.amount != intent.amount
            or verified.currency != intent.currency
            or intent.currency != _CURRENCY
        ):
            raise PaymentVerificationError("Verified payment does not match its intent")
        result = self._ledger.credit(
            intent.tenant_id,
            verified.amount,
            currency=verified.currency,
            idempotency_key=f"midtrans-credit:{verified.order_id}",
            payment_reference=f"midtrans:{verified.order_id}",
        )
        mark_paid = getattr(self._intents, "mark_paid", None)
        if callable(mark_paid):
            # SQLite ledger and intent repositories commit separately. Stable
            # ledger idempotency makes a retry safe until PostgreSQL UoW exists.
            mark_paid(verified.order_id, verified.transaction_id)
        return result

    def process_webhook(self, payload: dict[str, object]) -> object:
        if type(payload) is not dict:
            raise PaymentVerificationError("Midtrans webhook payload is invalid")
        if not self._provider.verify_webhook_signature(payload):
            raise PaymentVerificationError("Midtrans webhook signature is invalid")
        order_id = payload.get("order_id")
        if type(order_id) is not str:
            raise PaymentVerificationError("Midtrans order ID is missing")
        return self.process_verified_order(order_id)

    def reconcile_pending(self, *, limit: int = 100) -> tuple[tuple[str, str], ...]:
        """Reconcile a bounded batch; isolate failures per order."""
        if type(limit) is not int or not 1 <= limit <= 1_000:
            raise ValueError("limit must be an integer from 1 to 1000")
        list_pending = getattr(self._intents, "list_pending", None)
        if not callable(list_pending):
            raise PaymentError(
                "payment intent repository does not support reconciliation"
            )
        pending = list_pending(limit=limit)
        if type(pending) not in (tuple, list) or len(pending) > limit:
            raise PaymentError("payment intent repository returned an invalid batch")
        outcomes: list[tuple[str, str]] = []
        for intent in pending:
            if not isinstance(intent, PaymentIntent):
                raise PaymentError(
                    "payment intent repository returned an invalid intent"
                )
            try:
                self.process_verified_order(intent.order_id)
            except PaymentNotSettledError:
                status = "not_settled"
            except PaymentVerificationError:
                status = "rejected"
            except Exception:
                status = "retry"
            else:
                status = "credited"
            outcomes.append((intent.order_id, status))
        return tuple(outcomes)
