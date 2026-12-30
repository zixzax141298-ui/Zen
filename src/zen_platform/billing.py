"""Prepaid tenant credit ledger foundation.

This process-local implementation is a domain/test foundation, not a durable
or production payment system. Only trusted internal callers should post
verified payment credits or settle charges derived from billable usage.
"""

from __future__ import annotations

import math
import re
import secrets
import threading
import time
from collections.abc import Callable
from dataclasses import dataclass
from decimal import Decimal, InvalidOperation
from enum import Enum

_CURRENCY_PATTERN = re.compile(r"[A-Z]{3}")
_ID_PATTERN = re.compile(r"[a-z0-9][a-z0-9-]{0,62}")
_REFERENCE_PATTERN = re.compile(r"[A-Za-z0-9][A-Za-z0-9._:-]{0,127}")
_AMOUNT_QUANTUM = Decimal("0.00000001")
_MAX_AMOUNT = Decimal("999999999999999999.99999999")


class BillingError(Exception):
    """Base class for safe billing-domain failures."""


class AccountNotFound(BillingError):
    """No billing account exists for the tenant."""


class InsufficientCredit(BillingError):
    """Available prepaid credit cannot cover a reservation."""


class BillingConflict(BillingError):
    """An idempotency key or reservation was reused inconsistently."""


class ReservationNotFound(BillingError):
    """The reservation does not exist for this tenant."""


class EntryKind(str, Enum):
    CREDIT = "CREDIT"
    RESERVATION = "RESERVATION"
    CHARGE = "CHARGE"
    RELEASE = "RELEASE"


class ReservationStatus(str, Enum):
    HELD = "HELD"
    SETTLED = "SETTLED"
    RELEASED = "RELEASED"


@dataclass(frozen=True, slots=True)
class LedgerEntry:
    entry_id: str
    sequence: int
    tenant_id: str
    kind: EntryKind
    amount: Decimal
    currency: str
    idempotency_key: str
    execution_id: str | None
    reservation_id: str | None
    reference_id: str | None
    created_at: float


@dataclass(frozen=True, slots=True)
class Reservation:
    reservation_id: str
    tenant_id: str
    execution_id: str
    amount: Decimal
    currency: str
    status: ReservationStatus
    created_at: float
    settled_amount: Decimal | None = None


@dataclass(frozen=True, slots=True)
class AccountSnapshot:
    tenant_id: str
    currency: str
    credited_total: Decimal
    charged_total: Decimal
    reserved_total: Decimal
    available_balance: Decimal
    entry_count: int


@dataclass(frozen=True, slots=True)
class _IdempotencyRecord:
    operation: str
    fingerprint: tuple[object, ...]
    result: object


class PrepaidBillingLedger:
    """Thread-safe in-memory prepaid ledger with tenant-scoped idempotency.

    Atomicity is limited to this Python process. State is lost on restart and
    is not shared across processes or hosts. Production use requires a durable
    transactional repository with equivalent uniqueness and locking rules.
    """

    def __init__(self, clock: Callable[[], float] = time.time) -> None:
        if not callable(clock):
            raise TypeError("clock must be callable")
        self._clock = clock
        self._lock = threading.RLock()
        self._accounts: dict[str, str] = {}
        self._entries: list[LedgerEntry] = []
        self._reservations: dict[str, Reservation] = {}
        self._idempotency: dict[tuple[str, str], _IdempotencyRecord] = {}
        self._payment_references: dict[
            tuple[str, str], tuple[Decimal, str, LedgerEntry]
        ] = {}
        self._sequence = 0

    def open_account(self, tenant_id: str, currency: str = "USD") -> AccountSnapshot:
        """Create a zero-balance account; repeated same-currency calls are safe."""
        self._validate_id(tenant_id, "tenant_id")
        self._validate_currency(currency)
        with self._lock:
            existing = self._accounts.get(tenant_id)
            if existing is not None and existing != currency:
                raise BillingConflict("tenant account currency cannot be changed")
            self._accounts[tenant_id] = currency
            return self._snapshot_unlocked(tenant_id)

    def credit(
        self,
        tenant_id: str,
        amount: Decimal,
        *,
        currency: str,
        idempotency_key: str,
        payment_reference: str,
    ) -> LedgerEntry:
        """Post a credit after an upstream payment has been verified."""
        amount = self._positive_amount(amount)
        self._validate_currency(currency)
        self._validate_reference(idempotency_key, "idempotency_key")
        self._validate_reference(payment_reference, "payment_reference")
        fingerprint = (amount, currency, payment_reference)
        with self._lock:
            self._require_account(tenant_id, currency)
            replay = self._idempotent_result(
                tenant_id, idempotency_key, "credit", fingerprint
            )
            if replay is not None:
                return replay  # type: ignore[return-value]
            payment_key = (tenant_id, payment_reference)
            prior_payment = self._payment_references.get(payment_key)
            if prior_payment is not None:
                prior_amount, prior_currency, prior_entry = prior_payment
                if prior_amount != amount or prior_currency != currency:
                    raise BillingConflict(
                        "payment reference was reused with different value"
                    )
                self._remember(
                    tenant_id, idempotency_key, "credit", fingerprint, prior_entry
                )
                return prior_entry
            snapshot = self._snapshot_unlocked(tenant_id)
            if snapshot.credited_total + amount > _MAX_AMOUNT:
                raise BillingConflict("account credit ceiling reached")
            entry = self._append_entry(
                tenant_id=tenant_id,
                kind=EntryKind.CREDIT,
                amount=amount,
                currency=currency,
                idempotency_key=idempotency_key,
                reference_id=payment_reference,
            )
            self._remember(tenant_id, idempotency_key, "credit", fingerprint, entry)
            self._payment_references[payment_key] = (amount, currency, entry)
            return entry

    def reserve(
        self,
        tenant_id: str,
        execution_id: str,
        amount: Decimal,
        *,
        currency: str,
        idempotency_key: str,
    ) -> Reservation:
        """Hold an upper-bound amount before an execution is dispatched."""
        self._validate_id(tenant_id, "tenant_id")
        self._validate_reference(execution_id, "execution_id")
        amount = self._positive_amount(amount)
        self._validate_currency(currency)
        self._validate_reference(idempotency_key, "idempotency_key")
        fingerprint = (execution_id, amount, currency)
        with self._lock:
            self._require_account(tenant_id, currency)
            replay = self._idempotent_result(
                tenant_id, idempotency_key, "reserve", fingerprint
            )
            if replay is not None:
                return self._reservations[replay.reservation_id]  # type: ignore[union-attr]
            snapshot = self._snapshot_unlocked(tenant_id)
            if snapshot.available_balance < amount:
                raise InsufficientCredit("insufficient available credit")
            reservation_id = secrets.token_hex(16)
            reservation = Reservation(
                reservation_id=reservation_id,
                tenant_id=tenant_id,
                execution_id=execution_id,
                amount=amount,
                currency=currency,
                status=ReservationStatus.HELD,
                created_at=self._now(),
            )
            self._reservations[reservation_id] = reservation
            self._append_entry(
                tenant_id=tenant_id,
                kind=EntryKind.RESERVATION,
                amount=amount,
                currency=currency,
                idempotency_key=idempotency_key,
                execution_id=execution_id,
                reservation_id=reservation_id,
            )
            self._remember(
                tenant_id, idempotency_key, "reserve", fingerprint, reservation
            )
            return reservation

    def settle(
        self,
        tenant_id: str,
        reservation_id: str,
        actual_amount: Decimal,
        *,
        usage_event_id: str,
    ) -> tuple[LedgerEntry, ...]:
        """Charge actual billable usage and release any unused reservation.

        actual_amount must be calculated upstream from trusted billable usage.
        Worker-reported BYOC metrics are not independently trusted by this
        ledger. Charges above the reservation are rejected.
        """
        self._validate_id(tenant_id, "tenant_id")
        self._validate_reference(reservation_id, "reservation_id")
        actual_amount = self._non_negative_amount(actual_amount)
        self._validate_reference(usage_event_id, "usage_event_id")
        fingerprint = (reservation_id, actual_amount)
        with self._lock:
            reservation = self._get_reservation(tenant_id, reservation_id)
            self._require_account(tenant_id, reservation.currency)
            replay = self._idempotent_result(
                tenant_id, usage_event_id, "settle", fingerprint
            )
            if replay is not None:
                return replay  # type: ignore[return-value]
            if reservation.status is not ReservationStatus.HELD:
                raise BillingConflict("reservation is no longer held")
            if actual_amount > reservation.amount:
                raise BillingConflict("actual charge exceeds reserved amount")

            entries: list[LedgerEntry] = []
            unused = reservation.amount - actual_amount
            if actual_amount > 0:
                entries.append(
                    self._append_entry(
                        tenant_id=tenant_id,
                        kind=EntryKind.CHARGE,
                        amount=actual_amount,
                        currency=reservation.currency,
                        idempotency_key=usage_event_id,
                        execution_id=reservation.execution_id,
                        reservation_id=reservation_id,
                        reference_id=usage_event_id,
                    )
                )
            if unused > 0:
                entries.append(
                    self._append_entry(
                        tenant_id=tenant_id,
                        kind=EntryKind.RELEASE,
                        amount=unused,
                        currency=reservation.currency,
                        idempotency_key=usage_event_id,
                        execution_id=reservation.execution_id,
                        reservation_id=reservation_id,
                        reference_id=usage_event_id,
                    )
                )
            updated = Reservation(
                reservation_id=reservation.reservation_id,
                tenant_id=reservation.tenant_id,
                execution_id=reservation.execution_id,
                amount=reservation.amount,
                currency=reservation.currency,
                status=(
                    ReservationStatus.SETTLED
                    if actual_amount > 0
                    else ReservationStatus.RELEASED
                ),
                created_at=reservation.created_at,
                settled_amount=actual_amount,
            )
            self._reservations[reservation_id] = updated
            result = tuple(entries)
            self._remember(tenant_id, usage_event_id, "settle", fingerprint, result)
            return result

    def release(
        self,
        tenant_id: str,
        reservation_id: str,
        *,
        idempotency_key: str,
    ) -> LedgerEntry:
        """Release a hold when execution did not start or was safely cancelled."""
        self._validate_id(tenant_id, "tenant_id")
        self._validate_reference(reservation_id, "reservation_id")
        self._validate_reference(idempotency_key, "idempotency_key")
        fingerprint = (reservation_id,)
        with self._lock:
            reservation = self._get_reservation(tenant_id, reservation_id)
            self._require_account(tenant_id, reservation.currency)
            replay = self._idempotent_result(
                tenant_id, idempotency_key, "release", fingerprint
            )
            if replay is not None:
                return replay  # type: ignore[return-value]
            if reservation.status is not ReservationStatus.HELD:
                raise BillingConflict("reservation is no longer held")
            entry = self._append_entry(
                tenant_id=tenant_id,
                kind=EntryKind.RELEASE,
                amount=reservation.amount,
                currency=reservation.currency,
                idempotency_key=idempotency_key,
                execution_id=reservation.execution_id,
                reservation_id=reservation_id,
            )
            self._reservations[reservation_id] = Reservation(
                reservation_id=reservation.reservation_id,
                tenant_id=reservation.tenant_id,
                execution_id=reservation.execution_id,
                amount=reservation.amount,
                currency=reservation.currency,
                status=ReservationStatus.RELEASED,
                created_at=reservation.created_at,
                settled_amount=Decimal("0"),
            )
            self._remember(tenant_id, idempotency_key, "release", fingerprint, entry)
            return entry

    def snapshot(self, tenant_id: str) -> AccountSnapshot:
        self._validate_id(tenant_id, "tenant_id")
        with self._lock:
            if tenant_id not in self._accounts:
                raise AccountNotFound("billing account not found")
            return self._snapshot_unlocked(tenant_id)

    def entries(self, tenant_id: str) -> tuple[LedgerEntry, ...]:
        self._validate_id(tenant_id, "tenant_id")
        with self._lock:
            if tenant_id not in self._accounts:
                raise AccountNotFound("billing account not found")
            return tuple(
                entry for entry in self._entries if entry.tenant_id == tenant_id
            )

    def reservation(self, tenant_id: str, reservation_id: str) -> Reservation:
        self._validate_id(tenant_id, "tenant_id")
        self._validate_reference(reservation_id, "reservation_id")
        with self._lock:
            return self._get_reservation(tenant_id, reservation_id)

    def _snapshot_unlocked(self, tenant_id: str) -> AccountSnapshot:
        currency = self._accounts[tenant_id]
        tenant_entries = [
            entry for entry in self._entries if entry.tenant_id == tenant_id
        ]
        credited = sum(
            (
                entry.amount
                for entry in tenant_entries
                if entry.kind is EntryKind.CREDIT
            ),
            Decimal("0"),
        )
        charged = sum(
            (
                entry.amount
                for entry in tenant_entries
                if entry.kind is EntryKind.CHARGE
            ),
            Decimal("0"),
        )
        reserved = sum(
            (
                item.amount
                for item in self._reservations.values()
                if item.tenant_id == tenant_id and item.status is ReservationStatus.HELD
            ),
            Decimal("0"),
        )
        return AccountSnapshot(
            tenant_id=tenant_id,
            currency=currency,
            credited_total=credited,
            charged_total=charged,
            reserved_total=reserved,
            available_balance=credited - charged - reserved,
            entry_count=len(tenant_entries),
        )

    def _append_entry(
        self,
        *,
        tenant_id: str,
        kind: EntryKind,
        amount: Decimal,
        currency: str,
        idempotency_key: str,
        execution_id: str | None = None,
        reservation_id: str | None = None,
        reference_id: str | None = None,
    ) -> LedgerEntry:
        created_at = self._now()
        self._sequence += 1
        entry = LedgerEntry(
            entry_id=secrets.token_hex(16),
            sequence=self._sequence,
            tenant_id=tenant_id,
            kind=kind,
            amount=amount,
            currency=currency,
            idempotency_key=idempotency_key,
            execution_id=execution_id,
            reservation_id=reservation_id,
            reference_id=reference_id,
            created_at=created_at,
        )
        self._entries.append(entry)
        return entry

    def _idempotent_result(
        self,
        tenant_id: str,
        key: str,
        operation: str,
        fingerprint: tuple[object, ...],
    ) -> object | None:
        record = self._idempotency.get((tenant_id, key))
        if record is None:
            return None
        if record.operation != operation or record.fingerprint != fingerprint:
            raise BillingConflict("idempotency key was reused with different input")
        return record.result

    def _remember(
        self,
        tenant_id: str,
        key: str,
        operation: str,
        fingerprint: tuple[object, ...],
        result: object,
    ) -> None:
        self._idempotency[(tenant_id, key)] = _IdempotencyRecord(
            operation, fingerprint, result
        )

    def _get_reservation(self, tenant_id: str, reservation_id: str) -> Reservation:
        reservation = self._reservations.get(reservation_id)
        if reservation is None or reservation.tenant_id != tenant_id:
            raise ReservationNotFound("reservation not found")
        return reservation

    def _require_account(self, tenant_id: str, currency: str) -> None:
        self._validate_id(tenant_id, "tenant_id")
        existing = self._accounts.get(tenant_id)
        if existing is None:
            raise AccountNotFound("billing account not found")
        if existing != currency:
            raise BillingConflict("currency does not match billing account")

    def _now(self) -> float:
        try:
            value = self._clock()
            if type(value) not in (int, float) or not math.isfinite(value):
                raise ValueError
            return float(value)
        except (OverflowError, TypeError, ValueError):
            raise ValueError("clock must return a finite number") from None

    @staticmethod
    def _validate_id(value: str, name: str) -> None:
        if type(value) is not str or not _ID_PATTERN.fullmatch(value):
            raise ValueError(f"{name} must match {_ID_PATTERN.pattern}")

    @staticmethod
    def _validate_reference(value: str, name: str) -> None:
        if type(value) is not str or not _REFERENCE_PATTERN.fullmatch(value):
            raise ValueError(f"{name} must be a non-empty safe identifier")

    @staticmethod
    def _validate_currency(currency: str) -> None:
        if type(currency) is not str or not _CURRENCY_PATTERN.fullmatch(currency):
            raise ValueError("currency must be a three-letter uppercase code")

    @staticmethod
    def _normalize_amount(value: Decimal, *, allow_zero: bool) -> Decimal:
        if type(value) is not Decimal or not value.is_finite():
            raise ValueError("amount must be a finite Decimal")
        if value < 0 or (not allow_zero and value == 0) or value > _MAX_AMOUNT:
            raise ValueError("amount is outside the allowed range")
        try:
            normalized = value.quantize(_AMOUNT_QUANTUM)
        except InvalidOperation:
            raise ValueError("amount precision is invalid") from None
        if normalized != value:
            raise ValueError("amount supports at most 8 decimal places")
        return normalized

    @classmethod
    def _positive_amount(cls, value: Decimal) -> Decimal:
        return cls._normalize_amount(value, allow_zero=False)

    @classmethod
    def _non_negative_amount(cls, value: Decimal) -> Decimal:
        return cls._normalize_amount(value, allow_zero=True)
