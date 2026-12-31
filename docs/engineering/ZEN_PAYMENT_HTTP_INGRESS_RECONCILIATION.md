# ZEN Payment HTTP Ingress and Reconciliation

**Status:** implemented ASGI ingress and bounded reconciliation foundation; sandbox-only  
**Depends on:** PR #131 Midtrans provider and durable payment-intent foundation  
**Storage:** SQLite payment intents; prepaid ledger adapter supplied by composition root  
**Live payment activation:** not included

## 1. Scope

This increment adds a dependency-injected ASGI application with two routes:

- `POST /v1/payments/checkout`
- `POST /webhooks/midtrans`

It also adds an internal bounded reconciliation operation on
`PaymentOrchestrator`. No HTTP server framework or third-party runtime
dependency is introduced. The ASGI app is a callable; an application
composition root must supply authentication, trusted plan pricing, payment
repository, provider, and ledger dependencies.

## 2. Checkout trust boundary

The checkout body accepts only `plan_id`. It rejects extra fields, including
client-provided tenant IDs, amounts, currency, and credit quantities.

The application resolves tenant identity from the Authorization header using
a server-owned callback. It resolves the IDR amount from a server-owned plan
catalog callback. The idempotency key is scoped to the authenticated tenant
when deriving a deterministic order ID. The payment intent is persisted
before the Midtrans Snap checkout request.

A repeated request with the same tenant and idempotency key derives the same
order ID. The durable intent repository rejects a changed tenant or amount
for an existing order. A plan price change during a retry therefore requires
an explicit conflict/recovery policy; it must not silently alter an existing
payment.

## 3. Webhook boundary

The webhook route requires JSON and caps the request body at 16 KiB. The
orchestrator verifies Midtrans's signature, resolves the trusted persisted
intent, fetches canonical transaction state directly from Midtrans, checks
order/amount/currency, credits the tenant ledger with a stable idempotency key,
and records the provider transaction as paid.

The route never accepts tenant ID or credit amount from the notification.
Invalid notifications are rejected. Provider or persistence failures receive
a retryable server error so provider notification retries can recover safely.
No provider secret or internal exception text is returned to callers.

## 4. Reconciliation

`PaymentOrchestrator.reconcile_pending(limit=...)` reads a bounded batch of
pending intents and queries canonical provider status server-to-server. It
returns per-order outcomes: `credited`, `not_settled`, or `retry`.

The operation is intended for a trusted internal scheduled worker only. It
does not have a public route. Reconciliation and webhook processing share the
same stable ledger idempotency key, so a crash after ledger credit but before
the intent paid-state update can be retried without creating a second credit.

The current result is an in-process outcome tuple, not a durable operational
audit log or a scheduler. A future operations increment must persist attempt
counts, timestamps, last safe error category, and next retry time.

## 5. Deployment requirements (not implemented here)

Before exposing these routes on a network:

- terminate TLS at a trusted reverse proxy or ASGI server;
- enforce distributed rate limits and connection/request timeouts at the edge;
- enforce request body limits at both proxy and application layers;
- use a durable tenant authentication implementation; the current
  `IdentityService` is process-local and must not be treated as production
  identity persistence;
- use a server-owned plan catalog and authorization policy;
- configure sandbox Server Key only through secret management;
- restrict webhook route ingress to HTTPS and monitor provider retry behavior;
- run reconciliation as a separately authenticated internal worker;
- protect SQLite database, WAL, and shared-memory files with service-user-only
  permissions and encrypted backups;
- configure structured audit logging without payment secrets, API keys, or
  sensitive customer payloads.

The ASGI application itself does not implement TLS, distributed rate limiting,
persistent API-key authentication, scheduler/worker supervision, or
deployment configuration. Those are explicit integration gates, not implied
capabilities.

## 6. Verification boundary

Unit tests use fake providers, fake tenant/pricing resolvers, and in-process
ASGI messages. They validate route behavior and trust boundaries, not network
deployment, Midtrans Sandbox connectivity, webhook delivery, merchant
eligibility, or settlement. A real Midtrans Sandbox end-to-end test requires
separately configured merchant test credentials and explicit approval to use
them. Live credentials, real transactions, and production activation remain
out of scope.

## 7. PostgreSQL billing foundation is separate

This PR does not add PostgreSQL schemas, migrations, drivers, connection
pools, or a billing repository implementation. PostgreSQL billing is a
separate PR with its own schema and migration review, transactional
conformance tests, concurrency/idempotency race tests, tenant isolation,
restart durability, backup/restore, and connection-pool context isolation.
