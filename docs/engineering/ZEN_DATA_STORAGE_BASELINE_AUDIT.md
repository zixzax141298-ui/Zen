# ZEN Data & Storage Baseline Audit

**Status:** Repository-source inspection; static inventory only  
**Baseline commit:** `bda62e8a565fe638f6a62f3eae26f58a378e440c`  
**Audit date:** 2026-12-31  
**Scope:** Current repository storage-related implementation visible at the baseline commit

## 1. Executive summary

The repository has a durable single-host SQLite prepaid ledger, an in-memory billing domain, an in-memory BYOC worker registry, and an in-memory resource catalog/calculator. The inspected `pyproject.toml` declares no runtime dependencies. The inspected `src/zen_platform` tree contains no PostgreSQL, Redis, ClickHouse, or object-storage adapter modules.

This is a source-tree inspection, not a runtime host audit. It does not establish what may be installed or running on any developer machine or VPS.

## 2. Observed implementation

| Component | Observed implementation | Persistence status | Important boundary |
|---|---|---|---|
| Billing domain | `src/zen_platform/billing.py` | In-memory | Process restart loses state |
| Durable prepaid ledger | `src/zen_platform/billing_sqlite.py` | SQLite file, WAL, FULL synchronous | Single-host database file; no multi-node consistency or HA |
| Worker registry | `src/zen_platform/workers.py` | In-memory dictionaries and lock | Enrollment, heartbeat, report, revocation state lost on restart |
| Resource catalog | `src/zen_platform/resources.py` | Static in-process definitions | No database-backed rate-card/profile repository |
| PostgreSQL | No adapter found in inspected platform module tree | NOT_IMPLEMENTED | Target architecture only |
| Redis | No adapter found in inspected platform module tree | NOT_IMPLEMENTED | Target architecture only |
| ClickHouse | No adapter found in inspected platform module tree | NOT_IMPLEMENTED | Target architecture only |
| Object storage | No adapter found in inspected platform module tree | NOT_IMPLEMENTED | Target architecture only |
| Backup/restore automation | Not established by inspected source files | UNKNOWN / NOT_IMPLEMENTED in inspected scope | Requires separate operational audit |

## 3. Existing SQLite billing guarantees and limits

The current durable ledger documents and tests:
- SQLite WAL and `synchronous=FULL`.
- Explicit `BEGIN IMMEDIATE` transactions for balance-changing operations.
- Tenant-scoped idempotency and payment-reference constraints.
- Append-only ledger update/delete triggers and schema validation.
- Private service-owned parent directory and restrictive database file permissions.
- Transactional schema migration from v1 to v2.

Documented limitations:
- One-host SQLite file; no distributed lock, multi-node consistency, replication, failover, or HA.
- Same-service-UID and host administrator remain within the database trust boundary.
- No automated backup/restore or disaster-recovery tooling is included in the implementation.
- Tenant authorization and payment-provider verification are caller responsibilities.
- This is not a production payment system by itself.

See `docs/engineering/ZEN_DURABLE_PREPAID_LEDGER_SQLITE.md`.

## 4. Existing worker registry guarantees and limits

The current worker registry:
- Generates a worker credential once and stores a keyed digest.
- Uses HMAC-SHA256 with an injected pepper and constant-time digest comparison.
- Enforces tenant-scoped worker IDs, bounded credential TTL, and revocation generation.
- Assigns server-side receipt timestamps to worker heartbeat/capability claims.
- Keeps worker capability assurance at UNKNOWN and requires host-side probing.

Documented limitations:
- Process-local state; no restart durability.
- No remote transport, mTLS, worker daemon, durable lease/fencing, scheduler dispatch, or worker-to-runtime integration.
- Worker claims are not independent evidence.

See `docs/engineering/BYOC_WORKER_REGISTRY_FOUNDATION.md`.

## 5. Dependency and topology observations

At the audited baseline:
- `pyproject.toml` declares `dependencies = []`.
- The platform storage modules inspected use Python standard-library persistence/in-memory structures.
- No database service installation, production connection configuration, backup target, or deployed topology is proven by this repository audit.
- The repository does not establish whether a particular VPS has PostgreSQL, Redis, ClickHouse, or S3-compatible services installed.

## 6. Required next implementation slices

1. Define domain repository contracts and transaction boundaries.
2. Implement PostgreSQL schema/migrations and billing repository with conformance tests.
3. Persist worker registry and platform identity state.
4. Add execution metadata and trusted usage-event persistence.
5. Add Redis only for non-authoritative runtime state and queue transport.
6. Add S3-compatible object storage interface and customer-controlled BYOC adapter.
7. Add ClickHouse analytics pipeline only after event privacy and retention design.
8. Implement encrypted external backups and automated restore verification.

## 7. Evidence classification

- **OBSERVED:** File contents and repository tree at the baseline commit.
- **DERIVED:** Persistence limitations stated by the implementation and its data structures.
- **UNKNOWN:** Actual services installed on VPS, production database topology, backup destinations, encryption configuration, and live runtime behavior.
- **NOT_TESTED:** Database service connectivity, production concurrency, failover, backup restoration, cross-tenant attack testing, and disaster recovery.

No production security or availability claim is made by this audit.
