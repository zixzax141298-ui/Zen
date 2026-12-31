# ZEN Payment and PostgreSQL Deep Audit — Static Findings

**Audit mode:** Static source review through the GitHub repository API.  
**Audited baseline:** `main` at `3aebad4ec858ec40a566ac7813889758f6354261`, plus PR #134 branch `feat/midtrans-sandbox-e2e-v2` at the audit-fix head.  
**Execution boundary:** Python tests and PostgreSQL integration tests were not run in the audit environment. Findings below are source-observed unless explicitly marked as design risk.

## Executive result

The current payment increment is not production-ready. The approved PostgreSQL policy is not implemented by this audit. Two concrete defects in PR #134 were corrected and pushed to its existing branch; remaining architecture and reliability gaps are recorded below.

## Findings

### F-01 — Missing reconciliation methods on PR #134 head

**Severity:** High  
**Status:** FIXED IN PR #134 BRANCH — CI NOT VERIFIED

The ASGI reconciliation tests invoke `PaymentOrchestrator.reconcile_pending()`, but the PR #134 source head lacked that method. The same source lacked a shared `process_verified_order()` method, even though the tests and intended reconciliation workflow require processing a trusted order outside webhook handling.

**Correction pushed:**
- Added `PaymentIntentRepository.list_pending()` to the protocol.
- Added `process_verified_order()` with trusted intent lookup, canonical provider status validation, amount/currency/order matching, transaction ID validation, stable ledger idempotency, and paid-state update.
- Added bounded `reconcile_pending(limit)` with per-order outcome classification and exception isolation.
- Refactored webhook processing to share the verified-order path.

**Required evidence:** targeted payment/API tests and full suite on the rebased PR branch.

### F-02 — Pending canonical payment returned HTTP 400

**Severity:** Medium  
**Status:** FIXED IN PR #134 BRANCH — CI NOT VERIFIED

`PaymentNotSettledError` is a subclass of `PaymentVerificationError`. The webhook route caught the parent exception and returned HTTP 400. Midtrans documents that 400/404 receive fewer retries than 503. A canonical status lookup that is still pending is a transient state, not a malformed notification.

**Correction pushed:**
- Catch `PaymentNotSettledError` before `PaymentVerificationError`.
- Return HTTP 503 for this transient state.
- Added an ASGI regression test asserting 503 and no ledger credit.

Midtrans documentation states that 503 triggers four retries, while 400/404 trigger two retries. Exact retry policies can change; re-check provider documentation before production activation.

### F-03 — Payment intent and ledger have no shared transaction boundary

**Severity:** Critical  
**Status:** OPEN — ARCHITECTURE BLOCKER

The payment orchestrator performs ledger `credit()` and payment intent `mark_paid()` as separate repository operations. `BillingLedgerRepository` explicitly exposes no transaction context spanning multiple calls. Stable ledger idempotency makes retry safer but does not make both records atomically consistent.

**Required correction:**
- Define a PostgreSQL-backed Unit of Work/transaction boundary.
- Payment intent, ledger entry, idempotency record, provider transaction reference, and paid state must use the same PostgreSQL connection and transaction.
- Provider network verification must occur before opening the transaction.
- Add crash/rollback/replay tests around commit uncertainty.

Do not claim atomic payment posting until those tests pass.

### F-04 — Reconciliation can starve later pending orders

**Severity:** High  
**Status:** OPEN — RELIABILITY BLOCKER

The SQLite pending query orders by `created_at, order_id` and limits the batch. It has no due-time, retry schedule, cursor, or attempt state. A repeatedly pending or failing oldest batch can be selected again indefinitely.

**Required correction:**
- Persist `next_reconcile_at`, attempt count, lease/claim token, claim expiry, and last classified error.
- Claim due rows in bounded batches with PostgreSQL `FOR UPDATE SKIP LOCKED`.
- Use bounded exponential backoff with jitter.
- Move exhausted cases to a manual-review/dead-letter state without blocking later orders.
- Test starvation with more pending rows than batch capacity and repeated failures in the first batch.

### F-05 — Payment repository Protocol does not describe actual orchestrator requirements

**Severity:** High  
**Status:** OPEN — CONTRACT DEFECT

The orchestrator dynamically probes methods such as `create`, `get_checkout`, `claim_checkout`, `save_checkout`, `release_checkout_claim`, and `mark_paid`, while the protocol only declares a subset of these operations. This weakens static checking and allows an object to satisfy the declared Protocol while failing at runtime.

**Required correction:**
- Split explicit contracts by responsibility (intent lifecycle, checkout-session coordination, reconciliation, and payment settlement).
- Make production composition require the complete capability set; avoid optional `getattr` fallbacks for required production semantics.
- Add runtime Protocol/conformance tests for every supported adapter.

### F-06 — SQLite production implementations conflict with approved policy

**Severity:** Critical  
**Status:** OPEN — MIGRATION BLOCKER

`billing_sqlite.py` and `payment_sqlite.py` remain concrete durable implementations, and PR #134's sandbox harness uses them. The policy requires PostgreSQL for all production control-plane and financial persistence.

**Required correction:**
- Keep SQLite only for local/test use.
- Add a production composition guard that rejects SQLite repositories.
- Implement PostgreSQL adapters and migration framework.
- Verify that every production entrypoint selects PostgreSQL; tests alone do not establish the runtime composition.

### F-07 — Checkout lease is not an exactly-once provider guarantee

**Severity:** High  
**Status:** OPEN — RECOVERY DESIGN REQUIRED

The local checkout claim coordinates local repository users, but the external provider call and local token persistence cannot be one atomic transaction. A process can fail after Midtrans creates a session and before ZEN stores the token. Lease expiry can then permit a second provider call.

**Required correction:**
- Document this external side-effect uncertainty explicitly.
- Define provider idempotency support/strategy if available, expiry behavior, reconciliation, and operator recovery.
- Test timeout, process crash after provider response, lease expiry, and concurrent retries.
- Never describe the local claim lease as exactly-once checkout creation.

### F-08 — No production database operational evidence

**Severity:** Critical  
**Status:** OPEN — PRODUCTION BLOCKER

The repository policy does not establish that PostgreSQL is installed, configured, backed up, monitored, capacity-tested, or recoverable.

**Required evidence:**
- TLS and least-privilege roles.
- Encrypted backups and successful isolated restore.
- Documented RPO/RTO and tested point-in-time recovery.
- Connection-pool limits and load/concurrency tests.
- Tenant isolation under pooled connection reuse.
- Monitoring for saturation, WAL growth, disk, backup freshness, and replication lag where applicable.

No infrastructure mutation is included in this audit.

## PR #134 changes pushed during this audit

The following commits were pushed to `feat/midtrans-sandbox-e2e-v2`:

- `dfa05633883f4f5337b64468eadadec40d177300` — implement verified-order processing and reconciliation.
- `67c29e28c6cbb5ed3397f4e99319fdf05b9a0e99` — retry webhook when canonical state is pending.
- `134bc7f20e17300c8f1093473c301b6e63066e1f` — add pending-webhook regression test.

The PR remains open/draft. GitHub check-runs were not visible for the new head at audit time. These corrections are therefore **pushed but NOT TESTED** in CI or locally.

## Required next implementation order

1. Rebase PR #134 cleanly onto `main`; run focused tests and full CI.
2. Freeze payment and billing repository contracts with explicit transaction/unit-of-work semantics.
3. Implement PostgreSQL schema and transactional migration framework.
4. Implement PostgreSQL billing/payment adapters sharing one transaction boundary.
5. Add reconciliation scheduling, attempt history, claims, and starvation tests.
6. Add production composition guard rejecting SQLite.
7. Add PostgreSQL integration, concurrency, tenant-isolation, rollback, backup/restore, and recovery evidence.

## Scope and safety

This audit did not merge PRs, deploy, change VPS/database infrastructure, run live payments, or migrate customer/financial data. PostgreSQL implementation and production readiness remain unproven.
