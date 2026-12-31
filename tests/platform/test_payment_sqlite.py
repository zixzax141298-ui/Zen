"""Durability and idempotency tests for SQLite payment intents."""

import sqlite3
from decimal import Decimal

import pytest

from zen_platform.payment import (
    PaymentCheckout,
    PaymentCheckoutInProgress,
    PaymentIntent,
    PaymentOrchestrator,
    PaymentVerificationError,
)
from zen_platform.payment_sqlite import (
    PaymentIntentConflict,
    SQLitePaymentIntentRepository,
)


def _intent(order_id="zen-order-1", tenant_id="tenant-a", amount="25000"):
    return PaymentIntent(order_id, tenant_id, Decimal(amount), "IDR")


def test_payment_intent_survives_repository_restart(tmp_path):
    path = tmp_path / "payments.sqlite3"
    first = SQLitePaymentIntentRepository(path)
    first.create(_intent())

    second = SQLitePaymentIntentRepository(path)
    assert second.get_by_order_id("zen-order-1") == _intent()


def test_create_is_idempotent_but_rejects_changed_trusted_fields(tmp_path):
    repository = SQLitePaymentIntentRepository(tmp_path / "payments.sqlite3")
    assert repository.create(_intent()) == _intent()
    assert repository.create(_intent()) == _intent()

    with pytest.raises(PaymentIntentConflict):
        repository.create(_intent(tenant_id="tenant-b"))




def test_orchestrator_reuses_checkout_session_across_retries_and_restart(tmp_path):
    class CountingProvider:
        def __init__(self):
            self.calls = 0

        def create_checkout(self, order_id, amount, currency):
            self.calls += 1
            return PaymentCheckout(
                order_id,
                "snap-token",
                "https://app.sandbox.midtrans.com/snap/v2/vtweb/snap-token",
            )

    path = tmp_path / "payments.sqlite3"
    intent = _intent()
    first_repository = SQLitePaymentIntentRepository(path)
    provider = CountingProvider()
    first_orchestrator = PaymentOrchestrator(provider, first_repository, object())

    first = first_orchestrator.create_checkout(intent)
    retry = first_orchestrator.create_checkout(intent)

    assert first == retry
    assert provider.calls == 1

    restarted_repository = SQLitePaymentIntentRepository(path)
    restarted_provider = CountingProvider()
    restarted_orchestrator = PaymentOrchestrator(
        restarted_provider, restarted_repository, object()
    )
    after_restart = restarted_orchestrator.create_checkout(intent)

    assert after_restart == first
    assert restarted_provider.calls == 0



def test_schema_v1_migrates_checkout_session_columns_without_losing_intents(tmp_path):
    path = tmp_path / "payments.sqlite3"
    connection = sqlite3.connect(path)
    connection.execute(
        """
        CREATE TABLE payment_intents (
            order_id TEXT PRIMARY KEY,
            tenant_id TEXT NOT NULL,
            amount_idr TEXT NOT NULL,
            currency TEXT NOT NULL CHECK(currency = 'IDR'),
            state TEXT NOT NULL CHECK(state IN ('pending', 'paid')),
            provider_transaction_id TEXT UNIQUE,
            created_at REAL NOT NULL,
            updated_at REAL NOT NULL
        )
        """
    )
    connection.execute(
        """
        INSERT INTO payment_intents
        (order_id, tenant_id, amount_idr, currency, state,
         provider_transaction_id, created_at, updated_at)
        VALUES ('zen-order-1', 'tenant-a', '25000', 'IDR', 'pending', NULL, 1, 1)
        """
    )
    connection.execute("PRAGMA user_version=1")
    connection.commit()
    connection.close()

    repository = SQLitePaymentIntentRepository(path)

    assert repository.get_by_order_id("zen-order-1") == _intent()
    assert repository.get_checkout("zen-order-1") is None
    connection = sqlite3.connect(path)
    try:
        version = connection.execute("PRAGMA user_version").fetchone()[0]
        columns = {
            row[1] for row in connection.execute("PRAGMA table_info(payment_intents)")
        }
    finally:
        connection.close()
    assert version == 3
    assert {
        "checkout_token",
        "checkout_url",
        "checkout_claim_token",
        "checkout_claimed_at",
    }.issubset(columns)


def test_checkout_session_survives_repository_restart_and_is_reused(tmp_path):
    from zen_platform.payment import PaymentCheckout

    path = tmp_path / "payments.sqlite3"
    first = SQLitePaymentIntentRepository(path)
    first.create(_intent())
    checkout = PaymentCheckout(
        "zen-order-1",
        "snap-token-1",
        "https://app.sandbox.midtrans.com/snap/v2/vtweb/snap-token-1",
    )
    claim = first.claim_checkout("zen-order-1")
    assert claim is not None
    assert first.save_checkout(checkout, claim_token=claim) == checkout

    second = SQLitePaymentIntentRepository(path)
    assert second.get_checkout("zen-order-1") == checkout
    assert second.claim_checkout("zen-order-1") is None




def test_expired_checkout_claim_can_be_recovered_without_stale_owner_overwrite(
    tmp_path,
):
    now = {"value": 1000.0}
    repository = SQLitePaymentIntentRepository(
        tmp_path / "payments.sqlite3", clock=lambda: now["value"]
    )
    repository.create(_intent())

    first_claim = repository.claim_checkout("zen-order-1")
    assert first_claim is not None
    now["value"] += 91
    second_claim = repository.claim_checkout("zen-order-1")
    assert second_claim is not None
    assert second_claim != first_claim

    checkout = PaymentCheckout(
        "zen-order-1",
        "snap-token",
        "https://app.sandbox.midtrans.com/snap/v2/vtweb/snap-token",
    )
    with pytest.raises(PaymentCheckoutInProgress):
        repository.save_checkout(checkout, claim_token=first_claim)

    assert repository.save_checkout(checkout, claim_token=second_claim) == checkout


def test_checkout_claim_excludes_concurrent_creators_and_can_be_released(tmp_path):
    repository = SQLitePaymentIntentRepository(tmp_path / "payments.sqlite3")
    repository.create(_intent())

    first_claim = repository.claim_checkout("zen-order-1")
    assert first_claim is not None
    second_repository = SQLitePaymentIntentRepository(
        tmp_path / "payments.sqlite3"
    )
    assert second_repository.claim_checkout("zen-order-1") is None

    repository.release_checkout_claim("zen-order-1", first_claim)
    second_claim = second_repository.claim_checkout("zen-order-1")

    assert second_claim is not None
    assert second_claim != first_claim


def test_checkout_save_requires_current_claim_owner(tmp_path):
    repository = SQLitePaymentIntentRepository(tmp_path / "payments.sqlite3")
    repository.create(_intent())
    claim = repository.claim_checkout("zen-order-1")
    assert claim is not None
    checkout = PaymentCheckout(
        "zen-order-1",
        "snap-token",
        "https://app.sandbox.midtrans.com/snap/v2/vtweb/snap-token",
    )

    with pytest.raises(PaymentCheckoutInProgress):
        repository.save_checkout(checkout, claim_token="stale-claim")

    assert repository.get_checkout("zen-order-1") is None


def test_checkout_session_cannot_be_reused_after_payment(tmp_path):
    repository = SQLitePaymentIntentRepository(tmp_path / "payments.sqlite3")
    repository.create(_intent())
    claim = repository.claim_checkout("zen-order-1")
    assert claim is not None
    repository.save_checkout(
        PaymentCheckout(
            "zen-order-1",
            "snap-token",
            "https://app.sandbox.midtrans.com/snap/v2/vtweb/snap-token",
        ),
        claim_token=claim,
    )
    repository.mark_paid("zen-order-1", "midtrans-txn-1")

    with pytest.raises(PaymentIntentConflict):
        repository.get_checkout("zen-order-1")


def test_mark_paid_is_idempotent_and_excludes_paid_from_pending(tmp_path):
    repository = SQLitePaymentIntentRepository(tmp_path / "payments.sqlite3")
    repository.create(_intent())

    repository.mark_paid("zen-order-1", "midtrans-txn-1")
    repository.mark_paid("zen-order-1", "midtrans-txn-1")

    assert repository.list_pending() == ()

    with pytest.raises(PaymentIntentConflict):
        repository.mark_paid("zen-order-1", "different-transaction")


def test_provider_transaction_id_cannot_be_reused_for_another_order(tmp_path):
    repository = SQLitePaymentIntentRepository(tmp_path / "payments.sqlite3")
    repository.create(_intent("zen-order-1"))
    repository.create(_intent("zen-order-2", tenant_id="tenant-b"))

    repository.mark_paid("zen-order-1", "midtrans-txn-1")
    with pytest.raises(PaymentIntentConflict):
        repository.mark_paid("zen-order-2", "midtrans-txn-1")


def test_unknown_order_never_returns_a_trusted_intent(tmp_path):
    repository = SQLitePaymentIntentRepository(tmp_path / "payments.sqlite3")
    with pytest.raises(PaymentVerificationError):
        repository.get_by_order_id("zen-order-1")


def test_pending_list_is_bounded_and_deterministic(tmp_path):
    repository = SQLitePaymentIntentRepository(tmp_path / "payments.sqlite3")
    repository.create(_intent("zen-order-2"))
    repository.create(_intent("zen-order-1"))

    assert tuple(item.order_id for item in repository.list_pending(limit=1)) == (
        "zen-order-2",
    )
    with pytest.raises(ValueError):
        repository.list_pending(limit=0)
