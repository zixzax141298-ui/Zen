"""Tests for the prepaid billing ledger foundation."""

from concurrent.futures import ThreadPoolExecutor
from decimal import Decimal

import pytest

from zen_platform.billing import (
    AccountNotFound,
    BillingConflict,
    EntryKind,
    InsufficientCredit,
    PrepaidBillingLedger,
    ReservationNotFound,
    ReservationStatus,
)


class Clock:
    def __init__(self):
        self.value = 1_800_000_000.0

    def __call__(self):
        return self.value


def make_ledger():
    ledger = PrepaidBillingLedger(clock=Clock())
    ledger.open_account("tenant-a", "USD")
    return ledger


def credit(ledger, amount="10.00000000", key="payment-1"):
    return ledger.credit(
        "tenant-a",
        Decimal(amount),
        currency="USD",
        idempotency_key=key,
        payment_reference=f"provider-{key}",
    )


def test_open_account_is_idempotent_for_same_currency():
    ledger = PrepaidBillingLedger()
    first = ledger.open_account("tenant-a", "USD")
    second = ledger.open_account("tenant-a", "USD")
    assert first == second
    assert first.available_balance == Decimal("0")
    with pytest.raises(BillingConflict):
        ledger.open_account("tenant-a", "IDR")


def test_credit_posts_once_and_replays_same_result():
    ledger = make_ledger()
    first = credit(ledger)
    replay = credit(ledger)
    assert first == replay
    assert ledger.snapshot("tenant-a").available_balance == Decimal("10.00000000")
    assert len(ledger.entries("tenant-a")) == 1


def test_idempotency_key_cannot_be_reused_with_different_credit():
    ledger = make_ledger()
    credit(ledger)
    with pytest.raises(BillingConflict):
        credit(ledger, amount="11.00000000")


def test_account_credit_ceiling_is_enforced():
    ledger = make_ledger()
    credit(ledger, amount="999999999999999999.99999999")
    with pytest.raises(BillingConflict, match="ceiling"):
        credit(ledger, amount="0.00000001", key="payment-2")
    assert ledger.snapshot("tenant-a").credited_total == Decimal(
        "999999999999999999.99999999"
    )


def test_payment_reference_cannot_credit_the_same_payment_twice():
    ledger = make_ledger()
    first = ledger.credit(
        "tenant-a",
        Decimal("10"),
        currency="USD",
        idempotency_key="event-1",
        payment_reference="payment-intent-1",
    )
    replay = ledger.credit(
        "tenant-a",
        Decimal("10"),
        currency="USD",
        idempotency_key="event-2",
        payment_reference="payment-intent-1",
    )
    assert first == replay
    assert ledger.snapshot("tenant-a").available_balance == Decimal("10.00000000")
    with pytest.raises(BillingConflict):
        ledger.credit(
            "tenant-a",
            Decimal("11"),
            currency="USD",
            idempotency_key="event-3",
            payment_reference="payment-intent-1",
        )


def test_reservation_reduces_available_balance_before_dispatch():
    ledger = make_ledger()
    credit(ledger)
    reservation = ledger.reserve(
        "tenant-a",
        "exec-1",
        Decimal("6"),
        currency="USD",
        idempotency_key="reserve-1",
    )
    snapshot = ledger.snapshot("tenant-a")
    assert reservation.status is ReservationStatus.HELD
    assert snapshot.reserved_total == Decimal("6.00000000")
    assert snapshot.available_balance == Decimal("4.00000000")


def test_reservation_is_idempotent():
    ledger = make_ledger()
    credit(ledger)
    first = ledger.reserve(
        "tenant-a",
        "exec-1",
        Decimal("6"),
        currency="USD",
        idempotency_key="reserve-1",
    )
    second = ledger.reserve(
        "tenant-a",
        "exec-1",
        Decimal("6"),
        currency="USD",
        idempotency_key="reserve-1",
    )
    assert first == second
    assert ledger.snapshot("tenant-a").reserved_total == Decimal("6.00000000")


def test_reservation_replay_returns_current_lifecycle_state():
    ledger = make_ledger()
    credit(ledger)
    reservation = ledger.reserve(
        "tenant-a",
        "exec-1",
        Decimal("6"),
        currency="USD",
        idempotency_key="reserve-1",
    )
    ledger.settle(
        "tenant-a",
        reservation.reservation_id,
        Decimal("2"),
        usage_event_id="usage-1",
    )
    replay = ledger.reserve(
        "tenant-a",
        "exec-1",
        Decimal("6"),
        currency="USD",
        idempotency_key="reserve-1",
    )
    assert replay.status is ReservationStatus.SETTLED


def test_reservation_rejects_insufficient_credit_without_mutation():
    ledger = make_ledger()
    credit(ledger, amount="2")
    with pytest.raises(InsufficientCredit):
        ledger.reserve(
            "tenant-a",
            "exec-1",
            Decimal("3"),
            currency="USD",
            idempotency_key="reserve-1",
        )
    assert ledger.snapshot("tenant-a").available_balance == Decimal("2.00000000")
    assert ledger.snapshot("tenant-a").reserved_total == Decimal("0")


def test_settlement_charges_actual_amount_and_releases_unused_hold():
    ledger = make_ledger()
    credit(ledger)
    reservation = ledger.reserve(
        "tenant-a",
        "exec-1",
        Decimal("6"),
        currency="USD",
        idempotency_key="reserve-1",
    )
    entries = ledger.settle(
        "tenant-a",
        reservation.reservation_id,
        Decimal("2.5"),
        usage_event_id="usage-1",
    )
    assert [entry.kind for entry in entries] == [EntryKind.CHARGE, EntryKind.RELEASE]
    snapshot = ledger.snapshot("tenant-a")
    assert snapshot.charged_total == Decimal("2.50000000")
    assert snapshot.reserved_total == Decimal("0")
    assert snapshot.available_balance == Decimal("7.50000000")
    assert (
        ledger.reservation("tenant-a", reservation.reservation_id).status
        is ReservationStatus.SETTLED
    )


def test_settlement_replay_is_idempotent():
    ledger = make_ledger()
    credit(ledger)
    reservation = ledger.reserve(
        "tenant-a",
        "exec-1",
        Decimal("6"),
        currency="USD",
        idempotency_key="reserve-1",
    )
    first = ledger.settle(
        "tenant-a",
        reservation.reservation_id,
        Decimal("2"),
        usage_event_id="usage-1",
    )
    replay = ledger.settle(
        "tenant-a",
        reservation.reservation_id,
        Decimal("2"),
        usage_event_id="usage-1",
    )
    assert first == replay
    assert ledger.snapshot("tenant-a").charged_total == Decimal("2.00000000")


def test_usage_event_id_cannot_be_reused_with_different_charge():
    ledger = make_ledger()
    credit(ledger)
    reservation = ledger.reserve(
        "tenant-a",
        "exec-1",
        Decimal("6"),
        currency="USD",
        idempotency_key="reserve-1",
    )
    ledger.settle(
        "tenant-a",
        reservation.reservation_id,
        Decimal("2"),
        usage_event_id="usage-1",
    )
    with pytest.raises(BillingConflict):
        ledger.settle(
            "tenant-a",
            reservation.reservation_id,
            Decimal("3"),
            usage_event_id="usage-1",
        )


def test_actual_charge_cannot_exceed_reservation():
    ledger = make_ledger()
    credit(ledger)
    reservation = ledger.reserve(
        "tenant-a",
        "exec-1",
        Decimal("3"),
        currency="USD",
        idempotency_key="reserve-1",
    )
    with pytest.raises(BillingConflict, match="exceeds"):
        ledger.settle(
            "tenant-a",
            reservation.reservation_id,
            Decimal("4"),
            usage_event_id="usage-1",
        )
    assert (
        ledger.reservation("tenant-a", reservation.reservation_id).status
        is ReservationStatus.HELD
    )
    assert ledger.snapshot("tenant-a").charged_total == Decimal("0")


def test_release_restores_entire_reservation():
    ledger = make_ledger()
    credit(ledger)
    reservation = ledger.reserve(
        "tenant-a",
        "exec-1",
        Decimal("6"),
        currency="USD",
        idempotency_key="reserve-1",
    )
    first = ledger.release(
        "tenant-a", reservation.reservation_id, idempotency_key="cancel-1"
    )
    replay = ledger.release(
        "tenant-a", reservation.reservation_id, idempotency_key="cancel-1"
    )
    assert first == replay
    assert first.kind is EntryKind.RELEASE
    assert ledger.snapshot("tenant-a").available_balance == Decimal("10.00000000")
    assert (
        ledger.reservation("tenant-a", reservation.reservation_id).status
        is ReservationStatus.RELEASED
    )


def test_zero_usage_settlement_releases_reservation_without_charge():
    ledger = make_ledger()
    credit(ledger)
    reservation = ledger.reserve(
        "tenant-a",
        "exec-1",
        Decimal("6"),
        currency="USD",
        idempotency_key="reserve-1",
    )
    entries = ledger.settle(
        "tenant-a",
        reservation.reservation_id,
        Decimal("0"),
        usage_event_id="usage-0",
    )
    assert len(entries) == 1
    assert entries[0].kind is EntryKind.RELEASE
    assert ledger.snapshot("tenant-a").charged_total == Decimal("0")
    assert ledger.snapshot("tenant-a").available_balance == Decimal("10.00000000")


def test_tenant_cannot_read_or_settle_another_tenants_reservation():
    ledger = make_ledger()
    credit(ledger)
    reservation = ledger.reserve(
        "tenant-a",
        "exec-1",
        Decimal("2"),
        currency="USD",
        idempotency_key="reserve-1",
    )
    ledger.open_account("tenant-b", "USD")
    with pytest.raises(ReservationNotFound):
        ledger.reservation("tenant-b", reservation.reservation_id)
    with pytest.raises(ReservationNotFound):
        ledger.settle(
            "tenant-b",
            reservation.reservation_id,
            Decimal("1"),
            usage_event_id="usage-b",
        )
    assert ledger.snapshot("tenant-a").reserved_total == Decimal("2.00000000")
    assert ledger.snapshot("tenant-b").available_balance == Decimal("0")


def test_account_and_currency_are_required():
    ledger = PrepaidBillingLedger()
    with pytest.raises(AccountNotFound):
        ledger.snapshot("tenant-a")
    with pytest.raises(ValueError):
        ledger.open_account("tenant-a", "usd")


def test_amount_validation_rejects_float_nan_negative_and_excess_precision():
    ledger = make_ledger()
    for value in (1.0, Decimal("NaN"), Decimal("-1"), Decimal("0.000000001")):
        with pytest.raises(ValueError):
            ledger.credit(
                "tenant-a",
                value,
                currency="USD",
                idempotency_key="bad-credit",
                payment_reference="provider-bad",
            )


def test_concurrent_reservations_never_overdraw_available_credit():
    ledger = make_ledger()
    credit(ledger, amount="5")

    def reserve(index):
        try:
            ledger.reserve(
                "tenant-a",
                f"exec-{index}",
                Decimal("1"),
                currency="USD",
                idempotency_key=f"reserve-{index}",
            )
            return True
        except InsufficientCredit:
            return False

    with ThreadPoolExecutor(max_workers=10) as pool:
        results = list(pool.map(reserve, range(10)))
    assert sum(results) == 5
    snapshot = ledger.snapshot("tenant-a")
    assert snapshot.available_balance == Decimal("0")
    assert snapshot.reserved_total == Decimal("5.00000000")


def test_entries_are_tenant_scoped_and_sequence_is_monotonic():
    ledger = make_ledger()
    credit(ledger)
    reservation = ledger.reserve(
        "tenant-a",
        "exec-1",
        Decimal("1"),
        currency="USD",
        idempotency_key="reserve-1",
    )
    tenant_entries = ledger.entries("tenant-a")
    assert all(entry.tenant_id == "tenant-a" for entry in tenant_entries)
    assert [entry.sequence for entry in tenant_entries] == sorted(
        entry.sequence for entry in tenant_entries
    )
    assert (
        ledger.reservation("tenant-a", reservation.reservation_id).status
        is ReservationStatus.HELD
    )
