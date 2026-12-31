"""Tests for the Midtrans adapter and payment verification boundary."""

import base64
import hashlib
import json
from decimal import Decimal

import pytest

from zen_platform.payment import (
    MidtransSnapProvider,
    PaymentCheckout,
    PaymentNotSettledError,
    PaymentOrchestrator,
    PaymentVerificationError,
    VerifiedPayment,
)


class FakeResponse:
    def __init__(self, payload):
        self._body = json.dumps(payload).encode()

    def __enter__(self):
        return self

    def __exit__(self, exc_type, exc, traceback):
        return False

    def read(self, size=-1):
        return self._body[:size]


class FakeIntentRepository:
    def __init__(self, intent):
        self.intent = intent
        self.lookup_calls = 0

    def get_by_order_id(self, order_id):
        self.lookup_calls += 1
        assert order_id == self.intent.order_id
        return self.intent

    def create(self, intent):
        assert intent == self.intent
        return intent

    def mark_paid(self, order_id, transaction_id):
        self.paid = (order_id, transaction_id)


class FakeLedger:
    def __init__(self):
        self.calls = []
        self.results = {}

    def credit(
        self,
        tenant_id,
        amount,
        *,
        currency,
        idempotency_key,
        payment_reference,
    ):
        result = (
            tenant_id,
            amount,
            currency,
            idempotency_key,
            payment_reference,
        )
        self.calls.append(result)
        if idempotency_key not in self.results:
            self.results[idempotency_key] = result
        return self.results[idempotency_key]


class FakeProvider:
    def __init__(self, *, signature_valid=True, verified=None):
        self.signature_valid = signature_valid
        self.verified = verified

    def create_checkout(self, order_id, amount, currency):
        return PaymentCheckout(
            order_id,
            "snap-token",
            "https://app.sandbox.midtrans.com/snap/v2/vtweb/snap-token",
        )

    def verify_webhook_signature(self, payload):
        return self.signature_valid

    def fetch_verified_payment(self, order_id):
        assert self.verified.order_id == order_id
        return self.verified


def test_midtrans_snap_checkout_uses_basic_auth_and_integer_idr():
    captured = {}

    def opener(request, timeout):
        captured["request"] = request
        captured["timeout"] = timeout
        return FakeResponse(
            {
                "token": "snap-token",
                "redirect_url": "https://app.sandbox.midtrans.com/snap/v2/vtweb/token",
            }
        )

    provider = MidtransSnapProvider("sandbox-secret", opener=opener)
    checkout = provider.create_checkout("zen-order-1", Decimal("25000"), "IDR")

    assert checkout == PaymentCheckout(
        "zen-order-1",
        "snap-token",
        "https://app.sandbox.midtrans.com/snap/v2/vtweb/token",
    )
    request = captured["request"]
    expected = base64.b64encode(b"sandbox-secret:").decode()
    assert request.get_header("Authorization") == f"Basic {expected}"
    assert json.loads(request.data) == {
        "transaction_details": {
            "order_id": "zen-order-1",
            "gross_amount": 25000,
        }
    }
    assert captured["timeout"] == 10.0


@pytest.mark.parametrize(
    ("base_url", "status_base_url"),
    [
        ("https://app.midtrans.com", "https://api.midtrans.com"),
        (
            "https://app.sandbox.midtrans.com/",
            "https://api.sandbox.midtrans.com/",
        ),
    ],
)
def test_midtrans_accepts_only_official_matching_environment_origins(
    base_url, status_base_url
):
    provider = MidtransSnapProvider(
        "sandbox-secret",
        base_url=base_url,
        status_base_url=status_base_url,
    )

    assert provider._base_url == base_url.rstrip("/")
    assert provider._status_base_url == status_base_url.rstrip("/")


@pytest.mark.parametrize(
    ("base_url", "status_base_url"),
    [
        ("https://attacker.example", "https://api.sandbox.midtrans.com"),
        (
            "https://app.sandbox.midtrans.com.attacker.example",
            "https://api.sandbox.midtrans.com",
        ),
        ("https://app.sandbox.midtrans.com.evil", "https://api.sandbox.midtrans.com"),
        ("https://user@app.sandbox.midtrans.com", "https://api.sandbox.midtrans.com"),
        ("https://app.sandbox.midtrans.com:8443", "https://api.sandbox.midtrans.com"),
        ("http://app.sandbox.midtrans.com", "https://api.sandbox.midtrans.com"),
        ("https://app.sandbox.midtrans.com", "https://api.attacker.example"),
        ("https://app.midtrans.com", "https://api.sandbox.midtrans.com"),
    ],
)
def test_midtrans_rejects_unapproved_or_mixed_environment_origins(
    base_url, status_base_url
):
    with pytest.raises(ValueError):
        MidtransSnapProvider(
            "sandbox-secret",
            base_url=base_url,
            status_base_url=status_base_url,
        )


@pytest.mark.parametrize(
    ("amount", "currency"),
    [
        (Decimal("0"), "IDR"),
        (Decimal("-1"), "IDR"),
        (Decimal("1.25"), "IDR"),
        (Decimal("100"), "USD"),
    ],
)
def test_midtrans_rejects_invalid_checkout_amount_or_currency(amount, currency):
    provider = MidtransSnapProvider("sandbox-secret")
    with pytest.raises(ValueError):
        provider.create_checkout("zen-order-1", amount, currency)


def test_midtrans_verifies_webhook_signature_with_constant_time_digest():
    provider = MidtransSnapProvider("sandbox-secret")
    payload = {
        "order_id": "zen-order-1",
        "status_code": "200",
        "gross_amount": "25000.00",
    }
    raw = "zen-order-120025000.00sandbox-secret".encode()
    payload["signature_key"] = hashlib.sha512(raw).hexdigest()

    assert provider.verify_webhook_signature(payload)
    payload["gross_amount"] = "25001.00"
    assert not provider.verify_webhook_signature(payload)


def test_midtrans_status_is_fetched_server_to_server_and_validated():
    captured = {}

    def opener(request, timeout):
        captured["url"] = request.full_url
        captured["request"] = request
        return FakeResponse(
            {
                "order_id": "zen-order-1",
                "transaction_id": "txn-1",
                "status_code": "200",
                "transaction_status": "settlement",
                "gross_amount": "25000.00",
                "currency": "IDR",
            }
        )

    provider = MidtransSnapProvider("sandbox-secret", opener=opener)
    result = provider.fetch_verified_payment("zen-order-1")

    assert result == VerifiedPayment(
        "zen-order-1",
        "txn-1",
        Decimal("25000"),
        "IDR",
        "settlement",
    )
    assert captured["url"] == ("https://api.sandbox.midtrans.com/v2/zen-order-1/status")
    assert captured["request"].get_method() == "GET"


def test_midtrans_rejects_settlement_with_unsuccessful_status_code():
    provider = MidtransSnapProvider(
        "sandbox-secret",
        opener=lambda request, timeout: FakeResponse(
            {
                "order_id": "zen-order-1",
                "transaction_id": "txn-1",
                "status_code": "201",
                "transaction_status": "settlement",
                "gross_amount": "25000.00",
                "currency": "IDR",
            }
        ),
    )

    with pytest.raises(PaymentVerificationError):
        provider.fetch_verified_payment("zen-order-1")


def test_midtrans_rejects_pending_or_denied_provider_status():
    provider = MidtransSnapProvider(
        "sandbox-secret",
        opener=lambda request, timeout: FakeResponse(
            {
                "order_id": "zen-order-1",
                "transaction_id": "txn-1",
                "transaction_status": "pending",
                "gross_amount": "25000.00",
                "currency": "IDR",
            }
        ),
    )
    with pytest.raises(PaymentNotSettledError):
        provider.fetch_verified_payment("zen-order-1")


def test_orchestrator_credits_only_verified_intent_and_is_ledger_idempotent():
    from zen_platform.payment import PaymentIntent

    intent = PaymentIntent(
        order_id="zen-order-1",
        tenant_id="tenant-a",
        amount=Decimal("25000"),
        currency="IDR",
    )
    verified = VerifiedPayment(
        "zen-order-1",
        "txn-1",
        Decimal("25000"),
        "IDR",
        "settlement",
    )
    ledger = FakeLedger()
    orchestrator = PaymentOrchestrator(
        FakeProvider(verified=verified),
        FakeIntentRepository(intent),
        ledger,
    )
    payload = {"order_id": "zen-order-1"}

    first = orchestrator.process_webhook(payload)
    replay = orchestrator.process_webhook(payload)

    assert first == replay
    assert len(ledger.calls) == 2
    assert ledger.calls[0] == ledger.calls[1]
    assert ledger.results == {
        "midtrans-credit:zen-order-1": (
            "tenant-a",
            Decimal("25000"),
            "IDR",
            "midtrans-credit:zen-order-1",
            "midtrans:zen-order-1",
        )
    }


def test_orchestrator_rejects_invalid_signature_before_intent_lookup():
    from zen_platform.payment import PaymentIntent

    intent = PaymentIntent(
        order_id="zen-order-1",
        tenant_id="tenant-a",
        amount=Decimal("25000"),
    )
    ledger = FakeLedger()
    intents = FakeIntentRepository(intent)
    orchestrator = PaymentOrchestrator(
        FakeProvider(signature_valid=False),
        intents,
        ledger,
    )

    with pytest.raises(PaymentVerificationError):
        orchestrator.process_webhook({"order_id": "zen-order-1"})
    assert intents.lookup_calls == 0
    assert ledger.calls == []


def test_orchestrator_rejects_amount_mismatch_without_crediting():
    from zen_platform.payment import PaymentIntent

    intent = PaymentIntent(
        order_id="zen-order-1",
        tenant_id="tenant-a",
        amount=Decimal("25000"),
    )
    verified = VerifiedPayment(
        "zen-order-1",
        "txn-1",
        Decimal("25001"),
        "IDR",
        "settlement",
    )
    ledger = FakeLedger()
    orchestrator = PaymentOrchestrator(
        FakeProvider(verified=verified),
        FakeIntentRepository(intent),
        ledger,
    )

    with pytest.raises(PaymentVerificationError):
        orchestrator.process_webhook({"order_id": "zen-order-1"})
    assert ledger.calls == []


def test_orchestrator_rejects_capture_without_accepted_fraud_status():
    from zen_platform.payment import PaymentIntent

    intent = PaymentIntent(
        order_id="zen-order-1",
        tenant_id="tenant-a",
        amount=Decimal("25000"),
    )
    verified = VerifiedPayment(
        "zen-order-1",
        "txn-1",
        Decimal("25000"),
        "IDR",
        "capture",
        "deny",
    )
    ledger = FakeLedger()
    orchestrator = PaymentOrchestrator(
        FakeProvider(verified=verified),
        FakeIntentRepository(intent),
        ledger,
    )

    with pytest.raises(PaymentVerificationError):
        orchestrator.process_webhook({"order_id": "zen-order-1"})
    assert ledger.calls == []


def test_payment_intent_rejects_fractional_idr_amount():
    from zen_platform.payment import PaymentIntent

    with pytest.raises(ValueError):
        PaymentIntent(
            order_id="zen-order-1",
            tenant_id="tenant-a",
            amount=Decimal("25000.50"),
        )


def test_orchestrator_persists_intent_before_returning_checkout():
    from zen_platform.payment import PaymentIntent

    intent = PaymentIntent("zen-order-1", "tenant-a", Decimal("25000"), "IDR")
    intents = FakeIntentRepository(intent)
    orchestrator = PaymentOrchestrator(
        FakeProvider(verified=None), intents, FakeLedger()
    )

    checkout = orchestrator.create_checkout(intent)

    assert checkout.order_id == intent.order_id
    assert checkout.token == "snap-token"


def test_orchestrator_marks_durable_intent_paid_after_idempotent_credit():
    from zen_platform.payment import PaymentIntent

    intent = PaymentIntent("zen-order-1", "tenant-a", Decimal("25000"), "IDR")
    verified = VerifiedPayment(
        "zen-order-1", "txn-1", Decimal("25000"), "IDR", "settlement"
    )
    intents = FakeIntentRepository(intent)
    ledger = FakeLedger()
    orchestrator = PaymentOrchestrator(FakeProvider(verified=verified), intents, ledger)
    payload = {"order_id": "zen-order-1"}

    orchestrator.process_webhook(payload)

    assert intents.paid == ("zen-order-1", "txn-1")
    assert len(ledger.calls) == 1
