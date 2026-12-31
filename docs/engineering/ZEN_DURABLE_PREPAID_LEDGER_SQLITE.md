# ZEN Durable Prepaid Ledger — SQLite Foundation



**Status:** durable single-host storage foundation; not production financial settlement

**Storage engine:** Python standard-library SQLite

**Schema version:** 2

**Journal mode:** WAL

**Durability setting:** `synchronous=FULL`



## 1. Purpose



PR #128 adds a durable SQLite implementation of the existing prepaid-ledger

domain contract. Accounts, immutable ledger entries, reservations, payment

references, and idempotency records survive process restarts.



The in-memory `PrepaidBillingLedger` remains available for domain tests and

process-local use. `SQLitePrepaidBillingLedger` is a separate backend; callers

must explicitly select it and provide a database path.



## 2. Transaction and consistency model



- Every state-changing operation uses `BEGIN IMMEDIATE` and commits all

  related rows in one SQLite transaction.

- Every operation opens its own connection. Independent instances and

  processes coordinate through SQLite's writer lock.

- A reservation checks available credit and inserts the hold and ledger

  entry in the same transaction. Concurrent reservations cannot both spend

  the same available balance.

- Settlement writes charge/release entries, updates reservation state, and

  persists its idempotency result atomically.

- Credit posting, payment-reference uniqueness, and idempotency records are

  committed atomically.

- Ledger sequence numbers are database-generated and persist across restarts.

- A failed operation rolls back all writes in that transaction.

- Busy operations wait up to the configured bounded timeout; a timeout is

  surfaced to the caller. Callers should retry with the same idempotency key.



SQLite's transaction guarantees apply to one database file on one host. This

backend is not a distributed lock service and does not provide multi-node

consistency, replication, failover, or HA.



## 3. Filesystem and database security



- The database path must be a filesystem path; `:memory:` and SQLite URI

  paths are rejected.

- The parent directory must already exist, be owned by the service user, and

  must not be accessible by group/world (private service directory).

- The database file must be a regular, single-link, non-symlink file owned by

  the service user and is restricted to mode `0600`.

- SQLite foreign-key enforcement is enabled on every connection.

- WAL mode and `synchronous=FULL` are required.

- A schema version newer than this implementation is rejected. An

  unversioned database containing unrelated tables is rejected rather than

  adopted or overwritten.

- The database directory and host remain part of the trusted computing base.

  The application validates the opened file descriptor and restricts the

  parent directory to the service UID. This mitigates path replacement by

  other UIDs, but SQLite reopens the database by pathname; a malicious process

  running as the same service UID remains inside the trust boundary and can

  race or alter the database. A host administrator can also alter or delete

  it. SQLite does not provide tamper-proof audit storage.

- Schema v1 is structurally checked and migrated transactionally to v2. The

  migration preserves payment-reference rows and binds each payment reference

  to an entry belonging to the same tenant. Unsupported or structurally

  inconsistent schemas fail closed.

- SQL triggers reject every UPDATE and DELETE against ledger entries.
  
  Startup validates normalized trigger definitions against the exact expected
  full-table guards and rejects missing, weakened, partial-column, conditional,
  or additional ledger-entry triggers. Legacy v1 databases with pre-existing
  ledger-entry triggers are rejected before migration rather than silently
  retaining or replacing an unknown trigger. This remains an application-level
  guard, not protection against a database owner who can drop triggers or
  rewrite the file.

Operators must place the database in a service-owned directory with

appropriate backup, disk-capacity, monitoring, and access controls. Do not

place it on NFS or an unreviewed shared/network filesystem. A live WAL

database must be backed up using a SQLite-consistent backup procedure; copying

only the main `.sqlite3` file while writes are active is not a valid backup.



## 4. Domain and trust boundaries retained



The durable backend preserves the prepaid ledger contract:



- One currency per tenant account.

- Decimal-only amounts, finite values, maximum eight decimal places, and the

  existing monetary ceiling.

- Payment credits only after upstream payment verification.

- Payment reference uniqueness scoped to tenant.

- Tenant-scoped idempotency and reservation reads.

- Reservation before dispatch; insufficient balance rejects the reservation.

- Settlement only from trusted internal billable-usage calculations and never

  above the reserved amount.

- Unused reservation value is released atomically.

- BYOC Worker CPU/RAM claims are not trusted billing evidence.



This backend is not an authentication or payment-verification boundary.

Tenant authorization and execution lifecycle validation remain caller

responsibilities.



## 5. Verification coverage



The new tests cover:



- Credit, reservation, settlement, and release across process restart.

- Idempotent replay after restart.

- Payment-reference uniqueness across restart.

- Competing reservations from independent instances and separate processes.

- Transaction rollback when an operation fails mid-transaction.

- Database file permissions and symlink rejection.

- Rejection of group/world-accessible parent directories.

- Append-only trigger enforcement and exact trigger-definition validation.
  
- Rejection of no-op/conditional and partial-column UPDATE guards, no-op DELETE
  guards, and unexpected legacy ledger triggers.
  
- Corrupt idempotency replay rejection.

- Tenant-scoped ledger-entry lookups and composite payment-reference foreign keys.

- Transactional v1-to-v2 schema migration with preserved payment-reference data.

- Rejection of in-memory/URI paths, unsupported schema versions, and

  unversioned databases containing unexpected tables.

- Tenant isolation and amount validation.



Local validation in the implementation workspace used a validation-only

billing-domain stub matching the public domain dataclasses and exception

contract. The repository's real `billing.py` integration must be verified by

the PR's GitHub CI; this local run is not evidence of that integration.



## 6. Explicit exclusions and production gates



This PR does not implement:



- PostgreSQL or other multi-node transactional storage.

- HA, replication, failover, backup automation, restore drills, or migration

  tooling.

- Payment provider checkout, signature verification, webhook ingestion,

  refunds, or reconciliation.

- Trusted metering, execution-event provenance, pricing-policy selection,

  spending caps, budget alerts, or settlement orchestration.

- Public API, SDK, dashboard, Worker transport, runtime enforcement, or

  deployment.



Before real-money production use, ZEN still needs a reviewed production

database topology, migrations, backup/restore and disaster-recovery tests,

payment verification and reconciliation, trusted metering, tenant

authorization, audit retention, spending controls, operational monitoring,

and independent security review.
