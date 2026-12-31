# ZEN Payment HTTP Ingress and Midtrans Sandbox E2E

**Status:** ASGI ingress and sandbox E2E harness; not production activation  
**Depends on:** PR #131 Midtrans provider and durable payment-intent foundation  
**Storage:** SQLite payment intents and prepaid ledger for single-host sandbox testing  
**Live payment activation:** not included

## 1. HTTP scope

This increment adds a dependency-injected ASGI application with two routes:

- `POST /v1/payments/checkout`
- `POST /webhooks/midtrans`

The checkout body accepts only `plan_id`. Tenant identity and IDR price are
resolved by server-owned callbacks. Webhook payloads never select the tenant
or credit amount. The webhook signature is verified before canonical status
is fetched directly from Midtrans. The SQLite repository stores the Snap token and redirect URL with the payment
intent; sequential retries return the same stored checkout session instead of
creating a replacement token. A 90-second SQLite claim lease prevents two
local processes from creating Snap sessions for the same order concurrently.
The SQLite file and its WAL remain service-user-only because the checkout
token must be treated as a customer-facing bearer value. The default Snap
page/token lifetime is 24 hours; automatic expiry recovery and safe renewal
policy are not implemented, so an expired session must not be silently
re-created against the same order ID.

## 2. Reconciliation semantics

Pending provider state is classified as `not_settled`. Invalid or mismatched
provider state is classified as `rejected`. Provider transport errors and
unexpected per-order failures are classified as `retry`, and do not abort
the rest of the bounded batch.

Only canonical status-code `200` with `settlement`, or `capture` with
`fraud_status=accept`, can credit the ledger. Credit uses stable order-scoped idempotency and a payment
reference. The ledger and payment-intent database are separate SQLite
transactions; recovery depends on repeating the same idempotent ledger credit.

## 3. Sandbox end-to-end run

The integration harness uses the actual Midtrans Sandbox API, a temporary
permission-restricted SQLite payment-intent repository, the actual SQLite
prepaid ledger, the ASGI checkout route, and the ASGI webhook route.

It creates a hosted checkout and prints the checkout URL. The operator
completes the payment using the Midtrans Sandbox test payment flow, after
which the harness polls canonical provider status and sends a correctly
signed notification through the ASGI webhook route. It then verifies exactly
one ledger credit and a paid payment intent. A duplicate webhook is replayed
to verify idempotency.

The harness is opt-in and is not run in ordinary CI. It requires a merchant
Sandbox Server Key; never use a production Server Key.

Run from the repository root:

```bash
PYTHONPATH=src python scripts/payment/midtrans_sandbox_e2e.py
```

Set the Server Key without writing it into source control or command history.
For an interactive shell:

```bash
read -rsp "Midtrans Sandbox Server Key: " ZEN_MIDTRANS_SANDBOX_SERVER_KEY
printf '\n'
export ZEN_MIDTRANS_SANDBOX_SERVER_KEY
PYTHONPATH=src python scripts/payment/midtrans_sandbox_e2e.py
unset ZEN_MIDTRANS_SANDBOX_SERVER_KEY
```

Optional environment variables:

- `ZEN_MIDTRANS_E2E_AMOUNT_IDR`: positive whole IDR amount; default `19000`.
- `ZEN_MIDTRANS_E2E_TENANT_ID`: isolated test tenant; default `zen-sandbox-e2e`.
- `ZEN_MIDTRANS_E2E_WAIT_SECONDS`: maximum wait for settlement; default `900`.

The harness uses ephemeral local storage and removes it on exit. Do not use
this harness against live endpoints or real customer funds.

## 4. Production deployment gates

This PR does not make the ASGI application safe to expose directly to the
public internet. Before any production activation, ZEN still requires:

- persistent tenant/API-key authentication and key rotation/revocation;
- server-owned plan catalog, entitlements, tax and invoice policy;
- TLS termination, edge request limits, distributed rate limiting and timeouts;
- a supervised reconciliation worker with durable attempt history, retry
  scheduling, dead-letter/manual review, and operational alerting;
- secure secret management, backup/restore and recovery drills;
- refund, dispute, chargeback, expiry, and manual adjustment workflows;
- production merchant approval and an independently reviewed live-readiness
  checklist.

No live credential, transaction, VPS mutation, deployment, or production
activation is included. Sandbox E2E success is not proof of live merchant
eligibility or production readiness.

## 5. Storage boundary

SQLite is used only for this single-host MVP and sandbox harness. Customer
prepaid credits remain in the append-only billing ledger. Provider fees are
ZEN internal cost accounting and are not silently deducted from customer
credits. Multi-instance billing and payment orchestration require the
separately reviewed PostgreSQL implementation and concurrency evidence.
