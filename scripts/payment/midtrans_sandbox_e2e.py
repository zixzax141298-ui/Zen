"""Manual Midtrans Sandbox E2E through checkout, webhook, and SQLite ledger."""

from __future__ import annotations

import asyncio
import hashlib
import json
import os
import re
import sys
import tempfile
import time
from decimal import Decimal
from pathlib import Path

from zen_platform.billing_sqlite import SQLitePrepaidBillingLedger
from zen_platform.payment import (
    MidtransSnapProvider,
    PaymentNotSettledError,
    PaymentOrchestrator,
    PaymentProviderError,
    PaymentVerificationError,
)
from zen_platform.payment_api import PaymentAPI
from zen_platform.payment_sqlite import SQLitePaymentIntentRepository


def _request(
    app, path: str, body: dict[str, object], headers: list[tuple[bytes, bytes]]
):
    raw = json.dumps(body, separators=(",", ":")).encode("utf-8")
    sent: list[dict[str, object]] = []

    async def receive():
        nonlocal raw
        current, raw = raw, b""
        return {"type": "http.request", "body": current, "more_body": False}

    async def send(message):
        sent.append(message)

    asyncio.run(
        app(
            {
                "type": "http",
                "method": "POST",
                "path": path,
                "headers": headers,
            },
            receive,
            send,
        )
    )
    if len(sent) != 2:
        raise RuntimeError("ASGI application returned an invalid response")
    payload = json.loads(sent[1]["body"])
    return sent[0]["status"], payload


def main() -> int:
    server_key = os.environ.get("ZEN_MIDTRANS_SANDBOX_SERVER_KEY", "")
    if not server_key:
        print("FAIL: ZEN_MIDTRANS_SANDBOX_SERVER_KEY is required", file=sys.stderr)
        return 2

    try:
        amount = Decimal(os.environ.get("ZEN_MIDTRANS_E2E_AMOUNT_IDR", "19000"))
        tenant_id = os.environ.get("ZEN_MIDTRANS_E2E_TENANT_ID", "zen-sandbox-e2e")
        wait_seconds = int(os.environ.get("ZEN_MIDTRANS_E2E_WAIT_SECONDS", "900"))
    except (ValueError, ArithmeticError):
        print("FAIL: invalid amount or wait limit", file=sys.stderr)
        return 2
    if (
        not amount.is_finite()
        or amount <= 0
        or amount != amount.to_integral_value()
        or amount > Decimal("999999999999")
        or not re.fullmatch(r"[a-z0-9][a-z0-9-]{0,62}", tenant_id)
        or wait_seconds < 1
    ):
        print("FAIL: invalid amount or wait limit", file=sys.stderr)
        return 2

    with tempfile.TemporaryDirectory(prefix="zen-midtrans-e2e-") as directory:
        root = Path(directory)
        root.chmod(0o700)
        intents = SQLitePaymentIntentRepository(root / "payment-intents.sqlite3")
        ledger = SQLitePrepaidBillingLedger(root / "billing-ledger.sqlite3")
        ledger.open_account(tenant_id, currency="IDR")
        provider = MidtransSnapProvider(server_key)
        orchestrator = PaymentOrchestrator(provider, intents, ledger)

        local_token = "zen-sandbox-e2e-local-token"
        app = PaymentAPI(
            orchestrator,
            tenant_resolver=lambda value: tenant_id
            if value == f"Bearer {local_token}"
            else None,
            plan_price_resolver=lambda tenant, plan: amount
            if tenant == tenant_id and plan == "sandbox-e2e"
            else (_ for _ in ()).throw(KeyError(plan)),
        )
        headers = [
            (b"authorization", f"Bearer {local_token}".encode("ascii")),
            (b"content-type", b"application/json"),
            (b"idempotency-key", f"e2e-{time.time_ns()}".encode("ascii")),
        ]
        status, checkout = _request(
            app,
            "/v1/payments/checkout",
            {"plan_id": "sandbox-e2e"},
            headers,
        )
        if status != 201:
            print(f"FAIL: checkout returned HTTP {status}: {checkout}", file=sys.stderr)
            return 1

        order_id = checkout["order_id"]
        retry_status, retry_checkout = _request(
            app,
            "/v1/payments/checkout",
            {"plan_id": "sandbox-e2e"},
            headers,
        )
        if retry_status != 201 or retry_checkout != checkout:
            print(
                "FAIL: checkout retry did not reuse the persisted Snap session",
                file=sys.stderr,
            )
            return 1
        print(
            "PASS: checkout created and retry reused the same Snap session "
            f"for {order_id}"
        )
        print("Open this Midtrans Sandbox checkout URL and complete the test payment:")
        print(checkout["checkout_url"])
        print(f"Waiting up to {wait_seconds} seconds for canonical settlement...")

        deadline = time.monotonic() + wait_seconds
        while time.monotonic() < deadline:
            try:
                verified = provider.fetch_verified_payment(order_id)
                break
            except PaymentNotSettledError:
                time.sleep(3)
            except PaymentProviderError:
                time.sleep(5)
            except PaymentVerificationError as exc:
                print(
                    f"FAIL: provider state is not creditable ({type(exc).__name__})",
                    file=sys.stderr,
                )
                return 1
        else:
            print(
                "FAIL: payment did not reach an eligible settled state",
                file=sys.stderr,
            )
            return 1

        gross_amount = f"{amount:.2f}"
        status_code = "200"
        signature = hashlib.sha512(
            f"{order_id}{status_code}{gross_amount}{server_key}".encode("utf-8")
        ).hexdigest()
        notification = {
            "order_id": order_id,
            "status_code": status_code,
            "gross_amount": gross_amount,
            "signature_key": signature,
        }
        webhook_headers = [(b"content-type", b"application/json")]
        first_status, first_body = _request(
            app, "/webhooks/midtrans", notification, webhook_headers
        )
        second_status, second_body = _request(
            app, "/webhooks/midtrans", notification, webhook_headers
        )
        if first_status != 200 or second_status != 200:
            print(
                f"FAIL: webhook responses were {first_status} and {second_status}",
                file=sys.stderr,
            )
            print(first_body, second_body, file=sys.stderr)
            return 1

        snapshot = ledger.snapshot(tenant_id)
        credits = [
            entry
            for entry in ledger.entries(tenant_id)
            if entry.kind.value == "CREDIT"
            and entry.reference_id == f"midtrans:{order_id}"
        ]
        if (
            snapshot.credited_total != amount
            or len(credits) != 1
            or credits[0].amount != amount
            or intents.list_pending()
        ):
            print(
                "FAIL: ledger or payment-intent postcondition did not hold",
                file=sys.stderr,
            )
            return 1

        print(
            "PASS: Midtrans Sandbox status verified; webhook replay produced "
            "exactly one IDR ledger credit."
        )
        print(f"OBSERVED: transaction_id={verified.transaction_id}")
        print(f"OBSERVED: credited_total_idr={snapshot.credited_total}")
        print("PASS: payment intent is paid and no pending intent remains.")
        return 0


if __name__ == "__main__":
    raise SystemExit(main())
