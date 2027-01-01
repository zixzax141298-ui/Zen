# ZEN Prepaid Billing Repository Contract

**Status:** first domain repository contract; no PostgreSQL adapter or deployment  
**Scope:** in-memory and SQLite prepaid billing implementations  
**Module:** `zen_platform.billing_repository.BillingLedgerRepository`

## 1. Purpose

This contract establishes a stable domain-facing interface before introducing
additional storage engines. It prevents callers from depending directly on
one concrete billing class while preserving explicit financial operation
semantics.

The contract is intentionally limited to prepaid billing. It does not define
a generic CRUD layer, a universal transaction manager, or interfaces for
unimplemented PostgreSQL, worker-registry, Redis, analytics, or object-storage
adapters.

## 2. Supported implementations

| Implementation | Durability / coordination | Intended use |
|---|---|---|
| `PrepaidBillingLedger` | Process-local memory; state is lost on restart | Domain tests and process-local development |
| `SQLitePrepaidBillingLedger` | Durable single-host database file; SQLite transactions coordinate independent local processes | Embedded and bounded single-host deployments |
| PostgreSQL | Not implemented by this change | Future primary durable control-plane backend |

Structural protocol conformance means an implementation exposes the required
domain methods. It does not make backend guarantees interchangeable.
The runtime-checkable Protocol verifies structural member presence; it does
not prove semantic correctness, transaction atomicity, or security.

## 3. Operation and transaction boundaries

Each mutating repository method is one domain operation. Implementations must
not expose intermediate state from a partially completed operation.

| Operation | Required atomic domain effect |
|---|---|
| `open_account` | Create the tenant account, or return the existing account when currency matches |
| `credit` | Record one verified payment credit, payment reference, and idempotency result |
| `reserve` | Check available balance and create the reservation plus ledger entry together |
| `settle` | Record the trusted charge, release unused reserved value, update reservation lifecycle, and persist idempotency together |
| `release` | Record the release, update reservation lifecycle, and persist idempotency together |
| `snapshot` | Read a consistent tenant-scoped balance snapshot |
| `entries` | Read only the requested tenant's ledger entries |
| `reservation` | Read a reservation only when its tenant matches the request |

The protocol does not provide a transaction spanning multiple method calls.
Cross-domain workflows must use explicit orchestration, durable state
transitions, and idempotency rather than assuming that multiple repository
calls form one transaction.

## 4. Security and financial invariants

- Every read and mutation is explicitly tenant-scoped. Implementations must
  derive tenant scope from authenticated server-side context, not trust an
  untrusted caller-supplied tenant identifier without authorization.
- Payment credits are posted only after trusted payment verification by the
  caller's payment-verification boundary. This repository does not verify
  provider signatures or payment status.
- A reservation must be created before execution dispatch.
- Settlement accepts only trusted billable usage calculated upstream; BYOC
  worker-reported CPU/RAM claims are not independently trusted evidence.
- Settlement cannot exceed the reserved amount.
- Idempotency keys are tenant-scoped and operation/input-bound. Replays with
  the same operation and input return the original result; reuse with
  conflicting input or operation must fail with a domain conflict.
- A provider payment reference must not create a second credit for the same
  tenant. Reuse with a conflicting amount or currency must fail.
- Ledger history is append-only; corrections require compensating entries,
  not mutation of historical entries.
- Failed mutations must leave no partial ledger, reservation, or idempotency
  state behind.
- Database-specific concurrency and durability guarantees remain properties
  of each implementation and must be tested independently.

## 5. Explicit exclusions

This change does not add PostgreSQL drivers, schemas, migrations, connection
pools, Redis, ClickHouse, object storage, payment-provider integrations,
trusted usage metering, worker persistence, network APIs, or deployment
configuration. It does not migrate or rewrite existing SQLite data.

A PostgreSQL implementation must later pass the same domain conformance
suite plus backend-specific tests for concurrent reservations, idempotency
races, transaction rollback, tenant isolation, schema migration, restart
durability, backup/restore, and connection-pool tenant-context isolation
before it can be selected as a system of record.
