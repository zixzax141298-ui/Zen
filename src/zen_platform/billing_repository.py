"""Explicit repository contract for ZEN prepaid billing backends.

The contract describes domain operations and their atomicity boundaries. It
does not promise that different backends have identical durability,
concurrency, or failure guarantees.
"""

from __future__ import annotations

from decimal import Decimal
from typing import Protocol, runtime_checkable

from zen_platform.billing import (
    AccountSnapshot,
    LedgerEntry,
    Reservation,
)


@runtime_checkable
class BillingLedgerRepository(Protocol):
    """Tenant-scoped prepaid-ledger operations shared by supported backends.

    Implementations must preserve the domain-level idempotency and tenant
    scoping semantics documented by each operation. Each mutation is one
    atomic operation; this interface intentionally exposes no transaction
    context spanning multiple calls.
    """

    def open_account(
        self, tenant_id: str, currency: str = "USD"
    ) -> AccountSnapshot:
        """Create an account, idempotently for an existing same-currency account."""
        ...

    def credit(
        self,
        tenant_id: str,
        amount: Decimal,
        *,
        currency: str,
        idempotency_key: str,
        payment_reference: str,
    ) -> LedgerEntry:
        """Post one credit after trusted upstream payment verification."""
        ...

    def reserve(
        self,
        tenant_id: str,
        execution_id: str,
        amount: Decimal,
        *,
        currency: str,
        idempotency_key: str,
    ) -> Reservation:
        """Atomically check available credit and create a reservation hold."""
        ...

    def settle(
        self,
        tenant_id: str,
        reservation_id: str,
        actual_amount: Decimal,
        *,
        usage_event_id: str,
    ) -> tuple[LedgerEntry, ...]:
        """Atomically charge trusted usage and release any unused reservation."""
        ...

    def release(
        self,
        tenant_id: str,
        reservation_id: str,
        *,
        idempotency_key: str,
    ) -> LedgerEntry:
        """Atomically release a held reservation."""
        ...

    def snapshot(self, tenant_id: str) -> AccountSnapshot:
        """Return a tenant-scoped account balance snapshot."""
        ...

    def entries(self, tenant_id: str) -> tuple[LedgerEntry, ...]:
        """Return ledger entries belonging only to the requested tenant."""
        ...

    def reservation(self, tenant_id: str, reservation_id: str) -> Reservation:
        """Return a reservation only when it belongs to the requested tenant."""
        ...
