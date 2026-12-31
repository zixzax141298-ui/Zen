# ZEN Production Database Policy — PostgreSQL

**Status:** Approved architecture policy; implementation and production readiness are not yet proven.  
**Scope:** ZEN-controlled control-plane and financial data.  
**Supersedes:** Any earlier allowance for SQLite as a production backend.

## 1. Binding production policy

| Component | Production responsibility | Authority |
|---|---|---|
| PostgreSQL | Primary database for durable control-plane, payment, billing, and financial state | Authoritative system of record |
| SQLite | Local development, deterministic tests, and explicitly test-only/embedded workflows | Not permitted as a production backend |
| Redis | Cache, ephemeral coordination, rate limiting, and queue transport | Non-authoritative |
| ClickHouse | Derived analytics and reporting | Non-authoritative; rebuildable |

No production deployment may select SQLite as the persistence backend for ZEN platform or financial records. This policy does not require installing or deploying PostgreSQL, Redis, or ClickHouse on any existing host; deployment requires a separately reviewed operational plan.

PostgreSQL is authoritative for tenants, billing accounts, payment intents, payment attempts, prepaid ledger entries, reservations, idempotency records, provider references, rate cards, subscription state, and required audit metadata.

Customer BYOC workload content remains in customer-controlled infrastructure by default. This policy does not authorize copying customer source, prompts, workspace files, secrets, or customer database content into ZEN.

## 2. Invariants

1. PostgreSQL is the sole authoritative SQL store for production ZEN control-plane and financial state.
2. Redis and ClickHouse must never be used to determine or mutate a customer balance or authoritative payment status.
3. Financial ledger entries are append-only through normal application roles. Corrections use compensating/reversal entries.
4. Monetary values use exact decimal/numeric representation, never binary floating point.
5. Every financial mutation is tenant-scoped and protected by database constraints, explicit transaction boundaries, and idempotency.
6. Provider verification is performed server-to-server. Browser redirects and client claims are not proof of payment.
7. Provider network calls must not be made while holding a database transaction or row lock.
8. A successful payment must atomically persist the ledger credit, payment reference/idempotency evidence, and payment-intent paid state in one PostgreSQL transaction.
9. Queue delivery is treated as at-least-once unless a transport guarantee is independently established. Consumers must be idempotent.
10. No migration may delete or overwrite source data before an independently verified backup, restore, and reconciliation path exists.
11. Production claims require independent tests and operational evidence; schema presence alone is not proof of readiness.

## 3. Current repository baseline (OBSERVED at policy adoption)

- `src/zen_platform/billing_sqlite.py` implements the durable SQLite prepaid ledger.
- `src/zen_platform/payment_sqlite.py` implements SQLite payment-intent persistence.
- `pyproject.toml` currently declares no runtime dependencies.
- Payment intent and prepaid ledger are separate persistence components. Their current SQLite commits do not form one atomic cross-repository transaction.
- PR #134 adds payment HTTP ingress and Midtrans Sandbox E2E harness but remains a draft PR stacked on the payment foundation branch. It must not be treated as merged or as proof of PostgreSQL support.
- SQLite implementations may remain useful for local tests and deterministic repository conformance, but production composition must reject them.

This section is a repository baseline, not a statement that PostgreSQL infrastructure or production data migration has been deployed.

## 4. Target PostgreSQL transaction model

The canonical Midtrans lookup and signature validation happen before opening the database transaction. After receiving a verified provider result:

1. Begin a PostgreSQL transaction.
2. Lock the trusted payment intent row using `SELECT ... FOR UPDATE`.
3. Validate tenant, order ID, provider, currency, amount, provider transaction ID, and eligible settlement state.
4. Check the unique provider transaction reference and tenant-scoped idempotency record.
5. Insert the immutable ledger credit and associated payment reference/idempotency evidence if not already recorded.
6. Transition the payment intent to paid and persist the canonical provider transaction ID and timestamps.
7. Commit once.

A retry after an unknown HTTP response must return the prior result without creating another credit. A conflicting provider transaction ID, amount, currency, tenant, or idempotency fingerprint must fail closed.

The ledger and payment-intent repositories must share a transaction/unit-of-work boundary backed by the same PostgreSQL connection. Separate repository interfaces that open independent connections do not satisfy this requirement.

## 5. Target schema domains

Initial PostgreSQL schema should cover:

- `tenants` and `billing_accounts`
- `payment_intents` and `payment_attempts`
- `billing_ledger_entries` (append-only)
- `billing_reservations`
- `billing_idempotency_records`
- `payment_references`
- versioned/effective-dated `rate_cards`
- `schema_migrations`

Required constraints include tenant-scoped foreign keys, unique provider transaction identity, unique payment references, unique tenant/idempotency keys, valid currency and amount constraints, and explicit state constraints. Use PostgreSQL `NUMERIC` for money. Use database roles that deny ordinary application UPDATE/DELETE on ledger history.

Row-level security may be used as defense in depth only with transaction-scoped tenant context and connection-pool reset tests. It does not replace application authorization.

## 6. Reconciliation and concurrency

Reconciliation must not repeatedly select the same oldest pending rows and starve later orders.

Recommended durable fields include:

- `next_reconcile_at`
- `reconcile_attempts`
- `reconcile_claim_token`
- `reconcile_claim_expires_at`
- `last_error_code`
- `paid_at`

Workers should claim due rows in bounded batches using `FOR UPDATE SKIP LOCKED` and a lease/fencing token. Retry uses bounded exponential backoff with jitter. Persist attempt history without storing secrets or unredacted provider payloads. Terminal/manual-review cases must not monopolize the active retry queue.

Checkout creation has a separate uncertainty boundary: a provider may create a Snap session before the local process persists its token. The implementation must document and test this crash window, lease expiry, provider timeout, and recovery behavior. A local lease is not an exactly-once guarantee for an external provider.

## 7. Migration plan

### Phase A — inventory and contract freeze

- Inventory every SQLite constructor, SQL statement, database path, and production composition path.
- Map all billing and payment repository methods to domain contracts.
- Define a PostgreSQL unit-of-work contract that can atomically coordinate payment intent and ledger writes.
- Identify existing data locations and determine whether any contain customer balances or real transactions.

### Phase B — PostgreSQL schema and migration framework

- Add a supported PostgreSQL driver and bounded connection-pool configuration.
- Implement versioned, ordered, transactional schema migrations with migration locking.
- Test fresh install and upgrade from every supported prior schema.
- Define least-privilege service, migration, and read-only roles.

### Phase C — repository adapters

- Implement PostgreSQL billing and payment repositories.
- Preserve domain-level contracts where semantics match; do not pretend SQLite and PostgreSQL guarantees are identical.
- Implement one shared transaction/unit-of-work boundary for verified payment credit.
- Add durable reconciliation attempts and safe worker claims.

### Phase D — conformance and failure testing

- Run repository conformance against PostgreSQL.
- Test parallel duplicate payment processing, unique provider references, tenant isolation, rollback, restart, connection loss, and worker lease recovery.
- Verify no partial state after failed commits and safe replay after uncertain responses.

### Phase E — controlled data migration and cutover

- Inventory and snapshot all source SQLite databases.
- Validate schema versions and integrity before export.
- Import accounts, reservations, ledger history, idempotency records, payment references, and payment intents with preserved identifiers and timestamps.
- Reconcile row counts, per-tenant balances, ledger totals, payment references, and checksums.
- Freeze source writes during final cutover; switch production composition to PostgreSQL only after reconciliation passes.
- Preserve verified source snapshots and a tested restore path. Do not dual-write two databases as an informal transition strategy.

### Phase F — production operations

- Define capacity and connection-pool limits from load tests.
- Configure TLS, secret management, encrypted backups, monitoring, alerts, and restore drills.
- Establish explicit RPO/RTO and verify point-in-time recovery.
- Complete security, privacy, tenant-isolation, and operational reviews before deployment.

## 8. Acceptance gates

| Gate | Required evidence |
|---|---|
| PostgreSQL schema | Fresh install and supported upgrade tests pass |
| Atomic payment credit | Intent, ledger, payment reference, and idempotency commit or roll back together |
| Duplicate processing | Parallel replay produces exactly one ledger credit |
| Tenant isolation | Cross-tenant reads/writes are denied, including pooled-connection reuse |
| Ledger integrity | Application role cannot update/delete historical ledger entries |
| Reconciliation | Bounded retries do not starve later orders; claim recovery is tested |
| Checkout uncertainty | Provider timeout/crash/session persistence windows have tested recovery behavior |
| Migration | Counts, checksums, balances, and payment references reconcile |
| Recovery | Encrypted backup restored successfully with documented RPO/RTO |
| Production composition | SQLite backend is rejected in production mode |
| Operations | TLS, secrets, monitoring, capacity, and access roles are reviewed |

## 9. Explicit non-goals

This policy does not authorize or claim:

- Installing or configuring databases on the VPS.
- Migrating live customer or financial data.
- Enabling real Midtrans transactions.
- Deploying production services.
- Removing SQLite test fixtures or local development support.
- Treating Redis as a durable ledger or ClickHouse as a transactional store.

Those actions require separate implementation evidence and, where applicable, explicit operational approval.
