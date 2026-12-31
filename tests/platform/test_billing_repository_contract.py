"""Conformance tests for supported prepaid billing repository backends."""

from decimal import Decimal

import pytest

from zen_platform.billing import (
    EntryKind,
    PrepaidBillingLedger,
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
    assert ledger_repository.reservation(
        "tenant-a", reservation.reservation_id
    ).status is ReservationStatus.SETTLED
    assert [entry.kind for entry in ledger_repository.entries("tenant-a")] == [
        EntryKind.CREDIT,
        EntryKind.RESERVATION,
        EntryKind.CHARGE,
        EntryKind.RELEASE,
    ]


def test_repository_contract_keeps_tenant_scoped_reservation_reads(
    ledger_repository,
):
    ledger_repository.open_account("tenant-a", "USD")
    ledger_repository.open_account("tenant-b", "USD")
    ledger_repository.credit(
        "tenant-a",
        Decimal("5"),
        currency="USD",
        idempotency_key="payment-a",
        payment_reference="provider-payment-a",
    )
    reservation = ledger_repository.reserve(
        "tenant-a",
        "execution-a",
        Decimal("2"),
        currency="USD",
        idempotency_key="reserve-a",
    )

    from zen_platform.billing import ReservationNotFound

    with pytest.raises(ReservationNotFound):
        ledger_repository.reservation("tenant-b", reservation.reservation_id)
