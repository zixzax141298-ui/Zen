"""ASGI payment ingress tests using an in-process protocol harness."""

import asyncio
import json
from decimal import Decimal

from zen_platform.payment import (
    PaymentCheckout,
    PaymentIntent,
    PaymentNotSettledError,
    PaymentOrchestrator,
    VerifiedPayment,
)
from zen_platform.payment_api import PaymentAPI
from zen_platform.payment import PaymentIntentConflict


class FakeIntents:
    def __init__(self):
        self.items = {}
        self.paid = {}

    def create(self, intent):
        current = self.items.get(intent.order_id)
        if current is not None and current != intent:
            raise PaymentIntentConflict("conflict")
        self.items[intent.order_id] = intent
        return intent

    def get_by_order_id(self, order_id):
        return self.items[order_id]

    def mark_paid(self, order_id, transaction_id):
        self.paid[order_id] = transaction_id

    def list_pending(self, *, limit=100):
        return tuple(
            self.items[key] for key in sorted(self.items) if key not in self.paid
        )[:limit]


class FakeProvider:
    def __init__(self):
        self.signature_valid = True
        self.verified = {}
        self.errors = {}

    def create_checkout(self, order_id, amount, currency):
        return PaymentCheckout(
            order_id,
            "sandbox-token",
            "https://app.sandbox.midtrans.com/snap/v2/vtweb/sandbox-token",
        )

    def verify_webhook_signature(self, payload):
        return self.signature_valid

    def fetch_verified_payment(self, order_id):
        if order_id in self.errors:
            raise self.errors[order_id]
        value = self.verified.get(order_id)
        if value is None:
            raise PaymentNotSettledError("pending")
        return value


class FakeLedger:
    def __init__(self):
        self.credits = {}

    def credit(
        self,
        tenant_id,
        amount,
        *,
        currency,
        idempotency_key,
        payment_reference,
    ):
        value = (tenant_id, amount, currency, payment_reference)
        prior = self.credits.setdefault(idempotency_key, value)
        if prior != value:
            raise ValueError("idempotency conflict")
        return prior


def _app():
    intents = FakeIntents()
    provider = FakeProvider()
    ledger = FakeLedger()
    orchestrator = PaymentOrchestrator(provider, intents, ledger)
    app = PaymentAPI(
        orchestrator,
        tenant_resolver=lambda auth: "tenant-a" if auth == "Bearer valid-key" else None,
        plan_price_resolver=lambda tenant, plan: {
            ("tenant-a", "developer"): Decimal("19000"),
            ("tenant-a", "team"): Decimal("49000"),
        }[(tenant, plan)],
    )
    return app, intents, provider, ledger


def _request(app, path, body, *, headers=(), method="POST"):
    raw = body if isinstance(body, bytes) else json.dumps(body).encode()
    sent = []

    async def receive():
        nonlocal raw
        chunk, raw = raw, b""
        return {"type": "http.request", "body": chunk, "more_body": False}

    async def send(message):
        sent.append(message)

    scope = {
        "type": "http",
        "method": method,
        "path": path,
        "headers": list(headers),
    }
    asyncio.run(app(scope, receive, send))
    start = sent[0]
    payload = json.loads(sent[1]["body"])
    return start["status"], payload


def _checkout_headers():
    return [
        (b"authorization", b"Bearer valid-key"),
        (b"content-type", b"application/json"),
        (b"idempotency-key", b"request-0001"),
    ]


def test_checkout_rejects_client_amount_and_tenant_and_uses_server_price():
    app, intents, provider, ledger = _app()

    status, _ = _request(
        app,
        "/v1/payments/checkout",
        {"plan_id": "developer", "amount": 1, "tenant_id": "tenant-attacker"},
        headers=_checkout_headers(),
    )

    assert status == 400
    assert intents.items == {}

    status, body = _request(
        app,
        "/v1/payments/checkout",
        {"plan_id": "developer"},
        headers=_checkout_headers(),
    )

    assert status == 201
    assert body["amount"] == "19000"
    assert body["order_id"] in intents.items
    intent = intents.items[body["order_id"]]
    assert intent.tenant_id == "tenant-a"
    assert intent.amount == Decimal("19000")
    assert body["checkout_url"].startswith("https://app.sandbox.midtrans.com/")


def test_checkout_idempotency_reuses_same_order_and_intent():
    app, intents, provider, ledger = _app()
    first_status, first = _request(
        app,
        "/v1/payments/checkout",
        {"plan_id": "developer"},
        headers=_checkout_headers(),
    )
    second_status, second = _request(
        app,
        "/v1/payments/checkout",
        {"plan_id": "developer"},
        headers=_checkout_headers(),
    )

    assert first_status == second_status == 201
    assert first["order_id"] == second["order_id"]
    assert len(intents.items) == 1


def test_checkout_rejects_missing_auth_and_invalid_idempotency():
    app, intents, provider, ledger = _app()
    status, _ = _request(
        app,
        "/v1/payments/checkout",
        {"plan_id": "developer"},
        headers=[
            (b"content-type", b"application/json"),
            (b"idempotency-key", b"request-0001"),
        ],
    )
    assert status == 401

    headers = [
        (b"authorization", b"Bearer valid-key"),
        (b"content-type", b"application/json"),
        (b"idempotency-key", b"short"),
    ]
    status, _ = _request(
        app, "/v1/payments/checkout", {"plan_id": "developer"}, headers=headers
    )
    assert status == 400


def test_checkout_returns_conflict_when_price_changes_for_same_idempotency_key():
    intents = FakeIntents()
    provider = FakeProvider()
    ledger = FakeLedger()
    price = {"amount": Decimal("19000")}
    orchestrator = PaymentOrchestrator(provider, intents, ledger)
    app = PaymentAPI(
        orchestrator,
        tenant_resolver=lambda auth: "tenant-a" if auth == "Bearer valid-key" else None,
        plan_price_resolver=lambda tenant, plan: price["amount"],
    )

    first_status, _ = _request(
        app,
        "/v1/payments/checkout",
        {"plan_id": "developer"},
        headers=_checkout_headers(),
    )
    price["amount"] = Decimal("20000")
    second_status, body = _request(
        app,
        "/v1/payments/checkout",
        {"plan_id": "developer"},
        headers=_checkout_headers(),
    )

    assert first_status == 201
    assert second_status == 409
    assert body == {"error": "idempotency conflict"}


def test_checkout_rejects_unknown_plan_without_creating_intent():
    app, intents, provider, ledger = _app()
    status, _ = _request(
        app,
        "/v1/payments/checkout",
        {"plan_id": "unknown"},
        headers=_checkout_headers(),
    )
    assert status == 400
    assert intents.items == {}


def test_webhook_rejects_invalid_signature_without_credit():
    app, intents, provider, ledger = _app()
    provider.signature_valid = False
    status, _ = _request(
        app,
        "/webhooks/midtrans",
        {"order_id": "zen-order-1"},
        headers=[(b"content-type", b"application/json")],
    )
    assert status == 400
    assert ledger.credits == {}


def test_webhook_credits_only_canonical_success_and_is_idempotent():
    app, intents, provider, ledger = _app()
    intent = PaymentIntent("zen-order-1", "tenant-a", Decimal("19000"))
    intents.create(intent)
    provider.verified["zen-order-1"] = VerifiedPayment(
        "zen-order-1", "midtrans-txn-1", Decimal("19000"), "IDR", "settlement"
    )
    for _ in range(2):
        status, body = _request(
            app,
            "/webhooks/midtrans",
            {"order_id": "zen-order-1"},
            headers=[(b"content-type", b"application/json")],
        )
        assert status == 200
        assert body["status"] == "accepted"

    assert len(ledger.credits) == 1
    assert intents.paid["zen-order-1"] == "midtrans-txn-1"


def test_webhook_returns_retryable_status_when_canonical_payment_is_pending():
    app, intents, provider, ledger = _app()
    intents.create(PaymentIntent("zen-order-pending", "tenant-a", Decimal("19000")))

    status, body = _request(
        app,
        "/webhooks/midtrans",
        {"order_id": "zen-order-pending"},
        headers=[(b"content-type", b"application/json")],
    )

    assert status == 503
    assert body == {"error": "payment status is not settled yet"}
    assert ledger.credits == {}


def test_webhook_requires_json_and_enforces_body_limit():
    app, intents, provider, ledger = _app()
    status, _ = _request(
        app,
        "/webhooks/midtrans",
        {"order_id": "zen-order-1"},
        headers=[(b"content-type", b"text/plain")],
    )
    assert status == 415

    status, _ = _request(
        app,
        "/webhooks/midtrans",
        b'{"data":"' + b"x" * 17000 + b'"}',
        headers=[(b"content-type", b"application/json")],
    )
    assert status == 400


def test_webhook_rejects_oversized_streamed_body_before_appending_chunk():
    app, intents, provider, ledger = _app()
    chunks = [
        {
            "type": "http.request",
            "body": b'{"data":"',
            "more_body": True,
        },
        {
            "type": "http.request",
            "body": b"x" * 17000,
            "more_body": False,
        },
    ]
    received = []

    async def receive():
        message = chunks.pop(0)
        received.append(message)
        return message

    sent = []

    async def send(message):
        sent.append(message)

    scope = {
        "type": "http",
        "method": "POST",
        "path": "/webhooks/midtrans",
        "headers": [(b"content-type", b"application/json")],
    }
    asyncio.run(app(scope, receive, send))

    assert sent[0]["status"] == 400
    assert len(received) == 2
    assert ledger.credits == {}


def test_webhook_rejects_non_bytes_asgi_body_chunk():
    app, intents, provider, ledger = _app()
    messages = [
        {
            "type": "http.request",
            "body": bytearray(b'{"order_id":"zen-order-1"}'),
            "more_body": False,
        }
    ]
    sent = []

    async def receive():
        return messages.pop(0)

    async def send(message):
        sent.append(message)

    scope = {
        "type": "http",
        "method": "POST",
        "path": "/webhooks/midtrans",
        "headers": [(b"content-type", b"application/json")],
    }
    asyncio.run(app(scope, receive, send))

    assert sent[0]["status"] == 400
    assert ledger.credits == {}


def test_reconciliation_keeps_processing_after_one_unexpected_failure():
    app, intents, provider, ledger = _app()
    first = PaymentIntent("zen-order-2", "tenant-a", Decimal("49000"))
    second = PaymentIntent("zen-order-3", "tenant-a", Decimal("19000"))
    intents.create(first)
    intents.create(second)

    provider.errors["zen-order-2"] = RuntimeError("isolated test failure")
    provider.verified["zen-order-3"] = VerifiedPayment(
        "zen-order-3", "midtrans-txn-3", Decimal("19000"), "IDR", "settlement"
    )
    result = app._orchestrator.reconcile_pending()

    assert result == (
        ("zen-order-2", "retry"),
        ("zen-order-3", "credited"),
    )
    assert intents.paid["zen-order-3"] == "midtrans-txn-3"
    assert len(ledger.credits) == 1


def test_reconciliation_classifies_invalid_payment_as_rejected():
    app, intents, provider, ledger = _app()
    intent = PaymentIntent("zen-order-4", "tenant-a", Decimal("19000"))
    intents.create(intent)
    provider.verified["zen-order-4"] = VerifiedPayment(
        "zen-order-4", "midtrans-txn-4", Decimal("19001"), "IDR", "settlement"
    )

    result = app._orchestrator.reconcile_pending()

    assert result == (("zen-order-4", "rejected"),)
    assert ledger.credits == {}
