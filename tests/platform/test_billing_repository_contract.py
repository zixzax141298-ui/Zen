"""Conformance tests for supported prepaid billing repository backends."""

from decimal import Decimal

import pytest

from zen_platform.billing import (
    BillingConflict,
    EntryKind,
    InsufficientCredit,
    PrepaidBillingLedger,
    ReservationNotFound,
    ReservationStatus,
)
from zen_platform.billing_repository import BillingLedgerRepository
from zen_platform.billing_sqlite import SQLitePrepaidBillingLedger


@pytest.fixture(params=["memory", "sqlite"])
def ledger_repository(request, tmp_path):
    def clock():
        return 1_800_000_000.0

    if request.param == "memory":
        return PrepaidBillingLedger(clock=clock)
    return SQLitePrepaidBillingLedger(
        tmp_path / "billing.sqlite3",
        clock=clock,
    )


def test_supported_backend_satisfies_billing_repository_protocol(
    ledger_repository,
):
    assert isinstance(ledger_repository, BillingLedgerRepository)


def test_repository_contract_preserves_atomic_domain_lifecycle(
    ledger_repository,
):
    account = ledger_repository.open_account("tenant-a", "USD")
    assert account.available_balance == Decimal("0")

    credit = ledger_repository.credit(
        "tenant-a",
        Decimal("10"),
        currency="USD",
        idempotency_key="payment-event-1",
        payment_reference="provider-payment-1",
    )
    assert credit.kind is EntryKind.CREDIT

    reservation = ledger_repository.reserve(
        "tenant-a",
        "execution-1",
        Decimal("6"),
        currency="USD",
        idempotency_key="reserve-1",
    )
    assert reservation.status is ReservationStatus.HELD
    assert ledger_repository.snapshot("tenant-a").available_balance == Decimal(
        "4.00000000"
    )

    settled = ledger_repository.settle(
        "tenant-a",
        reservation.reservation_id,
        Decimal("2.5"),
        usage_event_id="usage-event-1",
    )
    assert [entry.kind for entry in settled] == [
        EntryKind.CHARGE,
        EntryKind.RELEASE,
    ]

    final_snapshot = ledger_repository.snapshot("tenant-a")
    assert final_snapshot.credited_total == Decimal("10.00000000")
    assert final_snapshot.charged_total == Decimal("2.50000000")
    assert final_snapshot.reserved_total == Decimal("0")
    assert final_snapshot.available_balance == Decimal("7.50000000")
    assert (
        ledger_repository.reservation(
            "tenant-a", reservation.reservation_id
        ).status
        is ReservationStatus.SETTLED
    )
    assert [entry.kind for entry in ledger_repository.entries("tenant-a")] == [
        EntryKind.CREDIT,
        EntryKind.RESERVATION,
        EntryKind.CHARGE,
        EntryKind.RELEASE,
    ]


def test_credit_is_idempotent_and_rejects_key_or_payment_reference_conflicts(
    ledger_repository,
):
    ledger_repository.open_account("tenant-a", "USD")
    first = ledger_repository.credit(
        "tenant-a",
        Decimal("5"),
        currency="USD",
        idempotency_key="payment-event-1",
        payment_reference="provider-payment-1",
    )
    replay = ledger_repository.credit(
        "tenant-a",
        Decimal("5"),
        currency="USD",
        idempotency_key="payment-event-1",
        payment_reference="provider-payment-1",
    )
    same_payment = ledger_repository.credit(
        "tenant-a",
        Decimal("5"),
        currency="USD",
        idempotency_key="payment-event-2",
        payment_reference="provider-payment-1",
    )

    assert replay == first
    assert same_payment == first
    assert len(ledger_repository.entries("tenant-a")) == 1

    with pytest.raises(BillingConflict):
        ledger_repository.credit(
            "tenant-a",
            Decimal("6"),
            currency="USD",
            idempotency_key="payment-event-1",
            payment_reference="provider-payment-1",
        )

    with pytest.raises(BillingConflict):
        ledger_repository.credit(
            "tenant-a",
            Decimal("6"),
            currency="USD",
            idempotency_key="payment-event-3",
            payment_reference="provider-payment-1",
        )


def test_reserve_and_settle_replays_do_not_duplicate_financial_entries(
    ledger_repository,
):
    ledger_repository.open_account("tenant-a", "USD")
    ledger_repository.credit(
        "tenant-a",
        Decimal("10"),
        currency="USD",
        idempotency_key="payment-event-1",
        payment_reference="provider-payment-1",
    )

    reservation = ledger_repository.reserve(
        "tenant-a",
        "execution-1",
        Decimal("6"),
        currency="USD",
        idempotency_key="reserve-1",
    )
    reservation_replay = ledger_repository.reserve(
        "tenant-a",
        "execution-1",
        Decimal("6"),
        currency="USD",
        idempotency_key="reserve-1",
    )
    assert reservation_replay == reservation

    settled = ledger_repository.settle(
        "tenant-a",
        reservation.reservation_id,
        Decimal("2"),
        usage_event_id="usage-event-1",
    )
    settled_replay = ledger_repository.settle(
        "tenant-a",
        reservation.reservation_id,
        Decimal("2"),
        usage_event_id="usage-event-1",
    )

    assert settled_replay == settled
    assert len(ledger_repository.entries("tenant-a")) == 4
    assert ledger_repository.snapshot("tenant-a").available_balance == Decimal(
        "8.00000000"
    )


def test_release_is_idempotent_and_returns_reserved_balance(
    ledger_repository,
):
    ledger_repository.open_account("tenant-a", "USD")
    ledger_repository.credit(
        "tenant-a",
        Decimal("5"),
        currency="USD",
        idempotency_key="payment-event-1",
        payment_reference="provider-payment-1",
    )
    reservation = ledger_repository.reserve(
        "tenant-a",
        "execution-1",
        Decimal("3"),
        currency="USD",
        idempotency_key="reserve-1",
    )

    release = ledger_repository.release(
        "tenant-a",
        reservation.reservation_id,
        idempotency_key="release-1",
    )
    replay = ledger_repository.release(
        "tenant-a",
        reservation.reservation_id,
        idempotency_key="release-1",
    )

    assert replay == release
    assert release.kind is EntryKind.RELEASE
    assert ledger_repository.snapshot("tenant-a").available_balance == Decimal(
        "5.00000000"
    )
    assert ledger_repository.snapshot("tenant-a").reserved_total == Decimal("0")
    assert (
        ledger_repository.reservation(
            "tenant-a", reservation.reservation_id
        ).status
        is ReservationStatus.RELEASED
    )


def test_failed_reserve_and_over_reservation_settlement_leave_state_unchanged(
    ledger_repository,
):
    ledger_repository.open_account("tenant-a", "USD")
    ledger_repository.credit(
        "tenant-a",
        Decimal("5"),
        currency="USD",
        idempotency_key="payment-event-1",
        payment_reference="provider-payment-1",
    )

    with pytest.raises(InsufficientCredit):
        ledger_repository.reserve(
            "tenant-a",
            "execution-too-large",
            Decimal("6"),
            currency="USD",
            idempotency_key="reserve-too-large",
        )

    reservation = ledger_repository.reserve(
        "tenant-a",
        "execution-1",
        Decimal("3"),
        currency="USD",
        idempotency_key="reserve-1",
    )
    entries_before = ledger_repository.entries("tenant-a")

    with pytest.raises(BillingConflict):
        ledger_repository.settle(
            "tenant-a",
            reservation.reservation_id,
            Decimal("3.00000001"),
            usage_event_id="usage-event-too-large",
        )

    assert ledger_repository.entries("tenant-a") == entries_before
    assert (
        ledger_repository.reservation(
            "tenant-a", reservation.reservation_id
        ).status
        is ReservationStatus.HELD
    )
    assert ledger_repository.snapshot("tenant-a").available_balance == Decimal(
        "2.00000000"
    )


def test_repository_reads_are_tenant_scoped(ledger_repository):
    ledger_repository.open_account("tenant-a", "USD")
    ledger_repository.open_account("tenant-b", "USD")
    ledger_repository.credit(
        "tenant-a",
        Decimal("5"),
        currency="USD",
        idempotency_key="payment-a",
        payment_reference="provider-payment-a",
    )
    ledger_repository.credit(
        "tenant-b",
        Decimal("9"),
        currency="USD",
        idempotency_key="payment-b",
        payment_reference="provider-payment-b",
    )
    reservation = ledger_repository.reserve(
        "tenant-a",
        "execution-a",
        Decimal("2"),
        currency="USD",
        idempotency_key="reserve-a",
    )

    assert ledger_repository.snapshot("tenant-a").credited_total == Decimal(
        "5.00000000"
    )
    assert ledger_repository.snapshot("tenant-b").credited_total == Decimal(
        "9.00000000"
    )
    assert {entry.tenant_id for entry in ledger_repository.entries("tenant-a")} == {
        "tenant-a"
    }
    assert {entry.tenant_id for entry in ledger_repository.entries("tenant-b")} == {
        "tenant-b"
    }

    with pytest.raises(ReservationNotFound):
        ledger_repository.reservation("tenant-b", reservation.reservation_id)
