"""Dependency-injected ASGI ingress for hosted prepaid payments.

The application does not trust client-supplied tenant IDs, credit amounts,
currency, or provider state. Authentication and plan pricing are supplied by
server-owned callbacks. TLS termination and distributed rate limiting belong
to the deployment edge and are documented separately.
"""

from __future__ import annotations

import hashlib
import json
import re
from collections.abc import Callable, Mapping
from decimal import Decimal
from typing import Any

from zen_platform.payment import (
    PaymentError,
    PaymentNotSettledError,
    PaymentIntent,
    PaymentIntentConflict,
    PaymentOrchestrator,
    PaymentProviderError,
    PaymentVerificationError,
)

MAX_BODY_BYTES = 16 * 1024
_IDEMPOTENCY = re.compile(r"[A-Za-z0-9._:-]{8,128}")
_PLAN_ID = re.compile(r"[a-z0-9][a-z0-9._-]{0,63}")
_TENANT_ID = re.compile(r"[a-z0-9][a-z0-9-]{0,62}")


class PaymentAPI:
    """Small ASGI application for checkout and Midtrans notification ingress.

    tenant_resolver receives the Authorization header value and must return
    the authenticated tenant ID or None. plan_price_resolver receives that
    tenant ID and a plan ID and must return a server-owned whole-IDR price.
    """

    def __init__(
        self,
        orchestrator: PaymentOrchestrator,
        tenant_resolver: Callable[[str | None], str | None],
        plan_price_resolver: Callable[[str, str], Decimal],
    ) -> None:
        if not callable(tenant_resolver) or not callable(plan_price_resolver):
            raise TypeError("payment API resolvers must be callable")
        self._orchestrator = orchestrator
        self._tenant_resolver = tenant_resolver
        self._plan_price_resolver = plan_price_resolver

    async def __call__(self, scope: Mapping[str, Any], receive, send) -> None:
        if scope.get("type") != "http":
            return
        method = scope.get("method")
        path = scope.get("path")
        headers = self._headers(scope.get("headers", []))
        if headers is None:
            await self._respond(send, 400, {"error": "invalid headers"})
            return

        if method == "POST" and path == "/v1/payments/checkout":
            await self._checkout(headers, receive, send)
            return
        if method == "POST" and path == "/webhooks/midtrans":
            await self._webhook(headers, receive, send)
            return
        await self._respond(send, 404, {"error": "not found"})

    async def _checkout(self, headers, receive, send) -> None:
        try:
            tenant_id = self._tenant_resolver(headers.get("authorization"))
        except Exception:  # noqa: BLE001
            # Authentication failures are deliberately uniform.
            tenant_id = None
        if type(tenant_id) is not str or not _TENANT_ID.fullmatch(tenant_id):
            await self._respond(send, 401, {"error": "authentication failed"})
            return
        key = headers.get("idempotency-key")
        if type(key) is not str or not _IDEMPOTENCY.fullmatch(key):
            await self._respond(send, 400, {"error": "valid Idempotency-Key required"})
            return
        body = await self._read_json(headers, receive)
        if body is None:
            await self._respond(send, 400, {"error": "invalid JSON request"})
            return
        if set(body) != {"plan_id"} or type(body.get("plan_id")) is not str:
            await self._respond(send, 400, {"error": "only plan_id is accepted"})
            return
        plan_id = body["plan_id"]
        if not _PLAN_ID.fullmatch(plan_id):
            await self._respond(send, 400, {"error": "invalid plan_id"})
            return
        try:
            amount = self._plan_price_resolver(tenant_id, plan_id)
            if (
                type(amount) is not Decimal
                or not amount.is_finite()
                or amount <= 0
                or amount != amount.to_integral_value()
                or amount > Decimal("999999999999")
            ):
                raise ValueError("invalid server plan price")
            digest = hashlib.sha256(
                f"{tenant_id}\x00{key}".encode("utf-8")
            ).hexdigest()[:40]
            intent = PaymentIntent(
                order_id=f"zen-{digest}",
                tenant_id=tenant_id,
                amount=amount,
                currency="IDR",
            )
            checkout = self._orchestrator.create_checkout(intent)
        except PaymentIntentConflict:
            await self._respond(send, 409, {"error": "idempotency conflict"})
            return
        except (KeyError, ValueError):
            await self._respond(send, 400, {"error": "unknown or unavailable plan"})
            return
        except PaymentError:
            await self._respond(send, 502, {"error": "payment provider unavailable"})
            return
        except Exception:  # noqa: BLE001
            # Never expose repository or provider internals.
            await self._respond(send, 500, {"error": "internal payment error"})
            return
        await self._respond(
            send,
            201,
            {
                "order_id": checkout.order_id,
                "checkout_url": checkout.redirect_url,
                "currency": "IDR",
                "amount": str(amount),
            },
        )

    async def _webhook(self, headers, receive, send) -> None:
        if (
            headers.get("content-type", "").split(";", 1)[0].strip().lower()
            != "application/json"
        ):
            await self._respond(send, 415, {"error": "application/json required"})
            return
        body = await self._read_json(headers, receive)
        if body is None:
            await self._respond(send, 400, {"error": "invalid JSON notification"})
            return
        try:
            self._orchestrator.process_webhook(body)
        except PaymentNotSettledError:
            # Canonical provider state may lag a notification. Return 503 so
            # Midtrans retries rather than treating a transient state as a
            # permanently rejected notification.
            await self._respond(
                send, 503, {"error": "payment status is not settled yet"}
            )
            return
        except PaymentVerificationError:
            await self._respond(send, 400, {"error": "notification rejected"})
            return
        except PaymentProviderError:
            await self._respond(
                send, 503, {"error": "verification temporarily unavailable"}
            )
            return
        except PaymentError:
            await self._respond(send, 503, {"error": "payment processing unavailable"})
            return
        except Exception:  # noqa: BLE001
            # Never expose repository or provider internals.
            await self._respond(send, 503, {"error": "payment processing unavailable"})
            return
        await self._respond(send, 200, {"status": "accepted"})

    @staticmethod
    def _headers(raw_headers) -> dict[str, str] | None:
        result: dict[str, str] = {}
        try:
            for raw_name, raw_value in raw_headers:
                name = raw_name.decode("ascii").lower()
                value = raw_value.decode("latin-1").strip()
                if name in result:
                    return None
                result[name] = value
        except (AttributeError, UnicodeDecodeError, TypeError, ValueError):
            return None
        return result

    @staticmethod
    async def _read_json(headers, receive) -> dict[str, object] | None:
        content_type = headers.get("content-type", "").split(";", 1)[0].strip().lower()
        if content_type != "application/json":
            return None
        declared = headers.get("content-length")
        if declared is not None:
            if not declared.isdigit() or int(declared) > MAX_BODY_BYTES:
                return None
        chunks = bytearray()
        while True:
            message = await receive()
            if message.get("type") == "http.disconnect":
                return None
            if message.get("type") != "http.request":
                continue
            chunk = message.get("body", b"")
            if type(chunk) is not bytes or len(chunk) > MAX_BODY_BYTES - len(chunks):
                return None
            chunks.extend(chunk)
            if not message.get("more_body", False):
                break
        try:
            value = json.loads(chunks)
        except (UnicodeDecodeError, json.JSONDecodeError):
            return None
        return (
            value
            if type(value) is dict and all(type(k) is str for k in value)
            else None
        )

    @staticmethod
    async def _respond(send, status: int, body: dict[str, object]) -> None:
        encoded = json.dumps(body, separators=(",", ":")).encode("utf-8")
        await send(
            {
                "type": "http.response.start",
                "status": status,
                "headers": [
                    (b"content-type", b"application/json"),
                    (b"content-length", str(len(encoded)).encode("ascii")),
                    (b"cache-control", b"no-store"),
                    (b"x-content-type-options", b"nosniff"),
                ],
            }
        )
        await send({"type": "http.response.body", "body": encoded})
