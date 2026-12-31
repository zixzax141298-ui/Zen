# ZEN Payment Provider Foundation — Midtrans

**Status:** provider adapter and verification boundary; not production payment enablement  
**Module:** `zen_platform.payment`  
**Initial provider:** Midtrans Snap  
**Currency:** IDR only

## 1. Purpose

This change introduces a provider-neutral contract and the first Midtrans Snap
adapter. It separates payment-provider communication from the prepaid billing
ledger. The provider adapter creates a hosted checkout, verifies notification
signatures, and obtains canonical transaction status directly from Midtrans.

The payment orchestrator credits the billing ledger only after:
1. The webhook signature is valid.
2. The order resolves to a trusted server-created payment intent.
3. Midtrans Get Status confirms a successful transaction.
4. The canonical order ID, amount, and currency exactly match the intent.

The webhook body never supplies the tenant ID or the amount that is credited.

## 2. Trust boundaries

- `PaymentIntentRepository` must resolve an order ID to a durable, server-created
  `PaymentIntent`. It must not trust tenant IDs or amounts from webhook fields.
- `PaymentProvider` is replaceable; the orchestrator does not depend on Midtrans
  response details beyond the normalized contract.
- `BillingCreditRepository` is the prepaid ledger boundary. The deterministic
  idempotency key and provider payment reference prevent repeated notifications
  from creating repeated credits when the selected ledger implementation
  correctly enforces its repository contract.
- The webhook signature is checked with
  `SHA512(order_id + status_code + gross_amount + ServerKey)`.
- A valid webhook signature is not treated as proof of settlement by itself.
  The orchestrator fetches transaction status server-to-server.
- Only `settlement`, or `capture` with `fraud_status=accept`, is accepted.
  Pending, deny, cancel, expire, refund, and other states do not create credit.
- The canonical provider amount and currency must match the trusted intent.

## 3. Midtrans behavior

- Snap checkout endpoint: `POST /snap/v1/transactions`.
- Transaction status endpoint: `GET /v2/{order_id}/status`.
- Server Key is sent using HTTP Basic authentication with an empty password.
- The adapter defaults to Midtrans sandbox endpoints.
- Production endpoints require explicit configuration and separate approval.
- IDR amounts must be positive whole rupiah values because Snap
  `gross_amount` is an integer.
- The adapter limits response bodies to 1 MiB and applies a bounded timeout.
- Provider credentials are injected at runtime; they are not read from source,
  returned in errors, or written to logs by this module.

## 4. Important implementation boundary

This PR provides a durable SQLite payment-intent repository and persists
the trusted intent before requesting hosted checkout. It intentionally does
not provide:
- A public HTTP checkout or webhook ingress route, TLS termination, or
  distributed rate limiting.
- A scheduler or supervised worker for periodic reconciliation, or durable
  operational audit events and retry telemetry.
- Payment expiry/cancellation, refunds, disputes, chargebacks, or partial
  payment workflows.
- PostgreSQL payment-intent storage or cross-store outbox processing.
- Non-IDR currencies, live merchant credentials, live transactions, or
  production enablement.

Therefore this is a durable provider foundation, not an end-to-end payment
product. It must not be exposed as a public payment service until a separately
reviewed HTTP ingress, persistent tenant authentication, operational
reconciliation, and deployment boundary exist. The trusted intent is committed
before a checkout URL is exposed to a customer.

## 5. Failure and retry semantics

The order-to-intent lookup and canonical status check happen before ledger
credit. If the process fails after the ledger commits but before the webhook
handler returns, Midtrans may retry the notification. The orchestrator uses
stable per-order idempotency and payment-reference values so a conforming
ledger returns the original credit rather than posting a second one.

The payment intent repository and ledger are separate persistence boundaries.
This PR does not claim an atomic transaction across them. If ledger credit
succeeds but the payment-intent status update fails, the pending intent must
be retried using the same ledger idempotency key. Periodic scheduling,
durable retry telemetry, and operational audit ownership remain outside this
PR's scope.

## 6. Security and operational exclusions

- Never accept a tenant ID or credit amount directly from a webhook payload.
- Never place Server Key in source control, frontend code, logs, exception
  messages, screenshots, or issue comments.
- Keep sandbox and production credentials separate.
- Restrict production egress to the required provider endpoints.
- Verify webhook ingress TLS, request size, rate limits, and audit behavior
  before deployment.
- Payment gateway fees are ZEN internal cost accounting. They are not silently
  deducted from customer prepaid credit.
- Settlement to a merchant bank account is separate from customer credit
  ledger entries.
- No real transaction, merchant onboarding, account configuration, VPS change,
  or deployment is included in this PR.

## 7. Verification plan

Unit tests use a fake HTTP transport and fake repository boundaries. They cover
checkout request shape, Basic authentication, signature verification, status
lookup, non-success rejection, trusted intent matching, and deterministic
idempotency values. They do not prove connectivity to Midtrans or merchant
account eligibility.

Official references:
- Midtrans Snap integration: https://docs.midtrans.com/docs/snap-snap-integration-guide
- Get Transaction Status: https://docs.midtrans.com/reference/get-transaction-status
- HTTP Notification / Webhooks: https://docs.midtrans.com/docs/https-notification-webhooks


## 8. Durable payment-intent repository and checkout workflow

The branch now includes `SQLitePaymentIntentRepository` in
`zen_platform.payment_sqlite`. It persists trusted order-to-tenant mappings,
whole-IDR amounts, pending/paid state, and provider transaction IDs. The
repository enforces private local database-file permissions, WAL mode,
bounded busy waits, unique order IDs, and unique provider transaction IDs.
Creating an identical order is idempotent; reusing an order ID with different
tenant or amount data is rejected.

`PaymentOrchestrator.create_checkout(intent)` persists the trusted intent
before requesting a hosted Snap checkout. A provider failure leaves the intent
pending so a retry can reuse the same order ID and trusted values. After
canonical provider verification, the orchestrator posts the ledger credit with
a stable idempotency key and then marks the payment intent paid.

The payment database and billing ledger remain separate commit boundaries. If
ledger credit succeeds and the payment-state update fails, the intent remains
pending; retry or reconciliation must repeat the same idempotent ledger credit
before recording the paid state. This is intentionally not described as a
distributed atomic transaction.

## 9. Remaining integration gates

This PR still does not expose a public HTTP checkout or webhook route. The
repository has a transport-independent execution gateway but no established
HTTP application/listener framework. Adding a payment listener without an
approved application-server boundary, tenant-authentication contract, TLS
termination model, request limits, rate limiting, and operational deployment
contract would create an unsafe public ingress surface.

Before sandbox merchant onboarding or production payment activation, the next
engineering increment must add and test:
- authenticated tenant checkout API that derives plan/credit amounts from
  server-owned pricing and authorization, never client-supplied credit;
- public webhook ingress with strict JSON/content-type/body limits, HTTPS,
  rate limiting, safe acknowledgements, and no tenant selection from payload;
- scheduled reconciliation of pending intents against canonical provider
  status, including crash recovery and audit outcomes;
- durable operational audit events and retention/backup procedures;
- refund, dispute, expiry, and manual reconciliation workflows;
- sandbox end-to-end tests against a merchant test account, followed by a
  separately approved live-readiness review.

Current tests use fakes and local SQLite only. They do not prove Midtrans
network connectivity, merchant approval, webhook delivery, or real settlement.
