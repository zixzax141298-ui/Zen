# ZEN Data & Storage Architecture — BYOC Standard

**Status:** Architecture baseline proposed for review; not a deployment or production-readiness claim  
**Architecture decision:** E2B-inspired polyglot persistence with ZEN BYOC data ownership  
**Applies to:** ZEN control plane, BYOC workers, customer runtime/storage integrations  
**Decision scope:** Data ownership, system-of-record boundaries, storage responsibilities, security invariants, and implementation sequence

## 1. Architectural objective

ZEN adopts the *polyglot persistence* pattern: each data class uses a storage system suited to its durability, query, consistency, and scale requirements. The design is inspired by the public E2B architecture pattern, but is not intended to reproduce E2B's private implementation.

ZEN-specific requirements take precedence:

1. Customer workload content remains in customer-controlled infrastructure by default (BYOC).
2. ZEN-controlled commercial records, payment verification evidence, and the financial ledger remain in ZEN-controlled infrastructure.
3. A customer-controlled worker or database is not automatically trusted as billing evidence.
4. Durable financial state must not depend on Redis, analytics storage, or customer infrastructure.
5. Storage providers and deployment locations must be replaceable behind explicit interfaces.
6. Security and production claims require independent tests and operational evidence.

This document defines a target architecture. It does not assert that all listed components are implemented, deployed, or production-ready.

## 2. Logical architecture

### 2.1 ZEN control plane — ZEN-controlled data

| Storage role | Target technology | System-of-record responsibility |
|---|---|---|
| Transactional platform database | PostgreSQL | Tenants, platform identities, API-key metadata, worker registry, execution/control-plane metadata, subscriptions, payment records, prepaid accounts, reservations, immutable financial ledger, rate-card versions, policy metadata |
| Ephemeral runtime state and coordination | Redis | Cache, rate limiting, short-lived routing hints, ephemeral presence, queue transport where appropriate |
| Analytics and observability | ClickHouse | Derived usage analytics, metrics, event analysis, operational reporting; never the financial system of record |
| Platform object storage | S3-compatible object storage | ZEN-owned artifacts, platform-generated archives, export bundles, and large audit/evidence objects subject to retention policy |
| Local embedded/test backend | SQLite | Development, deterministic tests, and explicitly bounded single-host deployments; not the target for multi-node financial consistency |

PostgreSQL is the target primary durable database for the ZEN control plane. SQLite remains a supported embedded backend where its single-host concurrency and durability model is sufficient. SQLite is not a distributed database and must not be used as a cross-node coordination mechanism.

### 2.2 Customer BYOC data plane — customer-controlled data

Customer infrastructure remains the default location for:

- Source code, prompts, input payloads, and user files.
- Sandbox workspace and persistent filesystem data.
- Customer application databases (PostgreSQL, MySQL, SQLite, or another customer-selected engine).
- Customer object storage and customer-owned artifacts.
- Checkpoints, snapshots, and execution outputs when the customer chooses to persist them.
- Workload logs that may contain customer content.

ZEN may retain the minimum control-plane metadata required to operate the service, such as tenant-scoped opaque identifiers, worker identity, execution lifecycle status, timestamps, policy version, and evidence references. Such metadata must not silently become a copy of customer workload content.

Customer data may be transferred to ZEN only for an explicit, documented product purpose, with authorization, minimization, transport protection, and retention/deletion rules. No source code, workspace contents, environment secrets, or customer database contents are copied to ZEN by default.

### 2.3 Conceptual flow

```text
Customer API / SDK
       |
       v
ZEN Control Plane
  | PostgreSQL: durable platform + financial records
  | Redis: ephemeral state / queue / cache
  | ClickHouse: derived analytics
  | S3-compatible: ZEN-owned objects
       |
       | authenticated, tenant-scoped control protocol
       v
Customer BYOC Worker
  | Customer database
  | Customer object storage
  | Customer workspace / volumes
  | Customer runtime artifacts
```

The control plane stores references and minimal metadata where possible; the customer data plane stores workload content.

## 3. Data ownership and responsibility contract

"Ownership" in this document means operational control and default storage location. It does not override statutory rights, contractual roles, or applicable data-protection law.

| Data class | Default controller/operator | ZEN persistence rule |
|---|---|---|
| Customer source code, prompts, input/output content | Customer | Do not persist in ZEN by default |
| Customer workspace and application database | Customer | Remain in customer infrastructure |
| Customer secrets and credentials | Customer | Never copy plaintext secrets into ZEN records or logs |
| Customer artifacts and snapshots | Customer | Store in customer object storage by default |
| Tenant/account identity and platform access metadata | ZEN | Persist in PostgreSQL |
| API-key verifier/digest and key metadata | ZEN | Persist protected verifier/metadata; never store recoverable plaintext key |
| Worker identity, credential verifier, revocation/generation | ZEN control plane | Persist durably in PostgreSQL; secrets are returned once and protected |
| Execution/control-plane metadata | ZEN | Persist minimum lifecycle and policy metadata; avoid workload content |
| Payment provider events and verification result | ZEN | Persist canonical provider references, verification state, amount/currency, timestamps, and reconciliation state |
| Customer credit balance, reservations, charges, reversals | ZEN | PostgreSQL system of record; append-only financial ledger |
| Platform usage/evidence metadata | ZEN | Persist provenance, event IDs, sequence, tenant/execution references, and verification outcome |
| Analytics/metrics | ZEN | Derived and rebuildable; not authoritative for balances or payment state |
| Internal infrastructure costs | ZEN | Separate internal cost-accounting domain from customer billing |

ZEN must retain payment and financial records only for documented purposes and applicable legal/accounting retention periods. This does not grant unrestricted ownership of personal data. Access, processing purpose, retention, disclosure, and deletion must follow applicable Indonesian law and contracts.

## 4. System-of-record and consistency rules

1. PostgreSQL is authoritative for durable ZEN control-plane and financial state.
2. Financial credits are posted only after trusted payment verification. Browser redirects and unverified client claims are insufficient.
3. Financial mutations use database transactions, uniqueness constraints, idempotency keys, and explicit concurrency semantics.
4. Ledger corrections use compensating/reversal entries; historical ledger rows are not edited or deleted through normal application paths.
5. Redis is not authoritative for balances, payment status, reservations, worker enrollment, or durable execution records.
6. ClickHouse is a derived analytics sink. Losing or rebuilding it must not change a customer balance or payment result.
7. Object storage contains object bytes; PostgreSQL stores object metadata, ownership, checksum, lifecycle state, and references.
8. Object references must be tenant-scoped and authorization-checked. Opaque object keys alone are not authorization.
9. Cross-store operations are not assumed to be atomic. Use an outbox/inbox or an explicitly reconciled state machine where a PostgreSQL transaction must trigger queue or object-storage work.
10. Queue delivery is assumed to be at-least-once unless a specific transport proves otherwise. Consumers must be idempotent.
11. BYOC worker telemetry is a claim, not independent proof. Unverified customer-host CPU/RAM claims must not directly create billable charges.
12. Analytics and customer-controlled systems must not be able to mutate the ZEN financial ledger.

## 5. Security baseline

### Identity and authorization
- Separate customer API identities, worker identities, internal service identities, and database roles.
- Enforce tenant authorization in the service layer and database access paths; do not rely on caller-supplied tenant IDs alone.
- Use least-privilege database roles per service and environment.
- Use PostgreSQL row-level security only as defense in depth, with explicit transaction-scoped tenant context, connection-pool reset tests, and tests against missing/forged context. RLS does not replace application authorization.
- Worker enrollment, credential rotation, revocation, and fencing state must be durable and auditable.

### Secrets and cryptography
- Store secrets in a dedicated secret-management boundary; persist only verifiers/digests where possible.
- Require TLS for service-to-database, worker-to-control-plane, and object-storage transport.
- Require encryption at rest for production database volumes, backups, and object storage, with documented key ownership and rotation.
- Never log credentials, authorization headers, payment secrets, customer source, or environment values.
- Redact sensitive fields before telemetry and error reporting.

### Data integrity and abuse resistance
- Parameterized SQL; strict schema and input validation.
- Unique constraints for provider event IDs, payment references, idempotency keys, and stable event identities.
- Explicit transaction isolation and concurrency tests for balance reservation and settlement.
- Append-only financial ledger with controlled compensating entries.
- Tenant-scoped foreign keys where relational ownership requires them.
- Object checksum, size/type limits, lifecycle state, and tenant-scoped authorization.
- Audit security-sensitive access and administrative actions without logging customer content.
- Retention/deletion policies must cover primary stores, replicas, caches, analytics, object versions, and backups.

### Resilience and recovery
- Encrypted backups in a failure domain separate from the primary database.
- Documented RPO/RTO targets before production; test point-in-time recovery and restore into an isolated environment.
- Monitor disk capacity, WAL growth, replication lag, backup freshness, queue age, object lifecycle failures, and database connection saturation.
- Define fail-closed behavior for unavailable payment verification, database, and authorization services.
- Redis and ClickHouse outages must not corrupt or silently override PostgreSQL system-of-record data.

## 6. Storage abstraction boundaries

Application domains must depend on explicit repository or service contracts, not database-specific SQL scattered across business logic.

Target boundaries:

- `TenantRepository`
- `ApiCredentialRepository`
- `WorkerRegistryRepository`
- `ExecutionMetadataRepository`
- `BillingLedgerRepository`
- `PaymentEventRepository`
- `UsageEvidenceRepository`
- `ObjectStorage`
- `RuntimeStateStore`
- `AnalyticsSink`

The interfaces must express transaction boundaries, idempotency, tenant scope, and consistency requirements. They must not hide important database semantics behind a generic CRUD abstraction.

PostgreSQL is the primary production implementation target. SQLite implementations are retained where useful for local tests and single-host operation. Repository conformance tests must run against every supported backend. Do not promise interchangeable behavior where backend guarantees differ.

## 7. Deployment topology

The logical separation does not require every component to run on the current lab VPS.

- Development/test: SQLite and in-memory fakes may be used with explicit test-only configuration.
- Single-host private pilot: PostgreSQL on persistent storage may be used; backup must be external to the host. SQLite may remain available for embedded/local workflows.
- Multi-instance production: managed or separately operated PostgreSQL with backups, monitoring, and tested recovery; Redis for ephemeral coordination/queues; object storage for large objects.
- Analytics: introduce ClickHouse only when event volume and query needs justify its operational cost. It must remain non-authoritative.
- Customer data plane: BYOC worker uses customer-controlled database, filesystem, and object storage. ZEN does not provision or pay for customer application storage by default.

Do not deploy PostgreSQL, Redis, ClickHouse, or object storage to the existing VPS as part of this architecture document. Capacity, cost, network exposure, backup, and operational ownership require separate reviewed implementation decisions.

## 8. Migration strategy

1. Inventory all current data models, in-memory registries, SQLite files, filesystem paths, and external persistence assumptions.
2. Freeze domain contracts and define repository interfaces with tenant and transaction semantics.
3. Implement PostgreSQL schema and versioned migrations for one bounded domain at a time.
4. Add backend conformance, tenant-isolation, concurrency, rollback, and restart tests.
5. Migrate durable billing carefully; preserve ledger history and verify row counts, checksums, balances, and idempotency state before cutover.
6. Make PostgreSQL the selected system of record only after parity and recovery gates pass.
7. Add durable worker registry and execution metadata.
8. Add Redis as a non-authoritative runtime-state/queue layer with outbox/inbox and reconciliation.
9. Add customer BYOC object-storage adapter and local S3-compatible test implementation.
10. Add ClickHouse only after event schema, privacy filtering, retention, and operational need are established.
11. Run backup/restore, disaster-recovery, security, and load tests before any production-readiness claim.

No migration may delete or overwrite source data before an independently verified restore and reconciliation path exists.

## 9. Acceptance criteria for this architecture baseline

- [x] Explicit separation of ZEN control-plane data and customer BYOC workload data.
- [x] PostgreSQL designated target primary durable control-plane database.
- [x] SQLite bounded to embedded/development/single-host use where appropriate.
- [x] Redis designated non-authoritative cache/runtime-state/queue support.
- [x] ClickHouse designated derived analytics store, not financial system of record.
- [x] Object storage responsibility and customer-vs-ZEN boundary defined.
- [x] Financial source-of-truth and payment-verification requirements defined.
- [x] Tenant isolation, secrets, encryption, audit, retention, and recovery requirements documented.
- [x] Migration sequence and production gates documented.
- [ ] PostgreSQL schema, migrations, and repository implementations.
- [ ] Redis and queue integration with reconciliation.
- [ ] S3-compatible storage adapter and BYOC integration.
- [ ] Durable worker/execution repositories.
- [ ] ClickHouse schema and ingestion pipeline.
- [ ] Automated backup, restore drills, and disaster-recovery evidence.
- [ ] Independent security review and production deployment evidence.

Checked items mean the architecture contract is documented in this change. They do not mean the corresponding runtime capabilities are implemented or deployed.

## 10. Explicit exclusions

This architecture baseline does not:
- Install, configure, or deploy database services.
- Change VPS, firewall, DNS, systemd, Docker, or customer infrastructure.
- Add PostgreSQL/Redis/ClickHouse/object-storage dependencies to the runtime.
- Migrate or delete existing SQLite data.
- Implement payment-provider integration or claim payment verification.
- Treat customer worker metrics as trusted metering evidence.
- Copy customer source code, workspace, secrets, or database contents to ZEN.
- Claim production security, HA, multi-region, or disaster-recovery readiness.

## 11. References

- E2B public runtime repository and architecture materials are used only as public design references; ZEN does not assume access to E2B's private production topology.
- Existing ZEN implementation baselines:
  - `src/zen_platform/billing.py`
  - `src/zen_platform/billing_sqlite.py`
  - `src/zen_platform/workers.py`
  - `src/zen_platform/resources.py`
  - `docs/engineering/ZEN_DURABLE_PREPAID_LEDGER_SQLITE.md`
  - `docs/engineering/BYOC_WORKER_REGISTRY_FOUNDATION.md`
