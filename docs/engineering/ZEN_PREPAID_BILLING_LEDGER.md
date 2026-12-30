# ZEN Prepaid Billing Ledger Foundation

**Status:** implementation foundation; not production billing  
**Billing mode implemented:** prepaid only  
**Persistence:** process-local memory  
**Prices:** not defined by this module

## 1. Purpose

Provide a small tenant-scoped domain foundation for prepaid execution billing.
The ledger handles verified credits, pre-execution balance reservations,
settlement against an actual charge, and release of unused reservations.
It is independent of payment providers, HTTP APIs, Worker transport, and the
sandbox runtime.

## 2. Account and transaction flow

1. Open one billing account per tenant and currency.
2. A trusted payment integration verifies a successful payment before calling
   `credit`. The provider event ID is the idempotency key; the provider's
   canonical payment reference is unique within the tenant.
3. Before dispatch, the control plane calculates an upper-bound reservation
   and calls `reserve`. Insufficient available credit rejects admission.
4. After execution, a trusted billing component calculates the actual
   billable amount and calls `settle` with a unique usage-event ID.
5. The ledger posts the actual charge and releases the unused part of the
   reservation. If execution never starts or is safely cancelled before
   billable work, the caller may call `release`.

Actual charges greater than the reservation are rejected. The orchestrator
must enforce the reserved cost ceiling and stop or deny further billable work
before an overrun; this module does not perform execution control.

## 3. Accounting invariants

- One currency per tenant account; currency changes are rejected.
- Amounts use `Decimal`, are finite and non-negative, and support at most
  eight decimal places. Floats are rejected.
- Cumulative credited balance is capped to the supported monetary range.
- Available balance is `verified credits - settled charges - active holds`.
- A reservation reduces available balance before dispatch.
- Settlement cannot exceed its reservation.
- Unused reservation value is released after settlement.
- Payment references and idempotency keys prevent duplicate credits.
- Usage-event IDs and idempotency fingerprints prevent duplicate or altered
  settlement requests.
- Reservation lookup and ledger reads are tenant-scoped.
- Ledger entries are immutable records with monotonic process-local sequence
  numbers and server-assigned timestamps.

## 4. BYOC measurement trust boundary

The ledger accepts an amount from a trusted internal billing caller; it does
not calculate CPU/RAM prices or ingest Worker metrics. A Worker running on a
customer-controlled host can report claims, but those claims are not
independent proof of resource consumption or host integrity.

Therefore:

- Worker-reported CPU/RAM values are telemetry only until independently
  verified under an approved trust model.
- Do not post charges directly from unverified Worker claims.
- Platform-controlled events (for example, authenticated API operations) may
  be billed only under a separately defined and reviewed pricing policy.
- The caller of `credit`, `reserve`, `settle`, and `release` must enforce
  tenant authorization and execution lifecycle rules. This module is not an
  authentication boundary.

## 5. Explicit exclusions

This change does not implement:

- Durable database storage, cross-process locking, or multi-node consistency.
- Payment-provider checkout, webhook verification, refunds, or auto top-up.
- Postpaid credit exposure, invoicing, tax, FX conversion, or collections.
- Spending caps, budget alerts, customer dashboard, public API, or SDK.
- Worker transport, trusted metering, resource pricing, or sandbox dispatch.
- Production financial settlement or a claim of production readiness.

The current implementation is in-memory and loses all state on process
restart. It is a domain/test foundation only. Before handling real money, the
ledger needs a durable transactional repository, payment-event verification,
reconciliation, audit retention, spending controls, and independent review.

## 6. Verification

Focused test command:

```bash
PYTHONPATH=src python -m pytest -q tests/platform/test_billing.py
```

Tests cover account currency, credit idempotency, payment-reference
uniqueness, reservations, insufficient balance, settlement, release,
replay/conflict behavior, tenant isolation, Decimal validation, and concurrent
reservations within one process.

Passing these tests does not prove persistence, multi-process atomicity,
payment-provider correctness, metering accuracy, or production readiness.
