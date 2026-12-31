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

This PR intentionally does not provide:
- A durable implementation of `PaymentIntentRepository`.
- Payment-intent creation, expiry, cancellation, or reconciliation workflows.
- An HTTP webhook route, request-size/rate-limit middleware, or deployment.
- PostgreSQL payment-event storage or cross-store outbox processing.
- Refunds, chargebacks, partial payments, or non-IDR currencies.
- Live merchant credentials, live payment transactions, or production enablement.

Therefore this is a code foundation, not an end-to-end payment product. It must
not be wired to a public webhook endpoint until a separately reviewed durable
payment-intent repository and HTTP ingress boundary exist. The trusted intent
must be committed before a checkout URL is exposed to a customer.

## 5. Failure and retry semantics

The order-to-intent lookup and canonical status check happen before ledger
credit. If the process fails after the ledger commits but before the webhook
handler returns, Midtrans may retry the notification. The orchestrator uses
stable per-order idempotency and payment-reference values so a conforming
ledger returns the original credit rather than posting a second one.

The payment intent repository and ledger are separate persistence boundaries.
This PR does not claim an atomic transaction across them. A later durable
payment workflow must define reconciliation for the case where ledger credit
succeeds but the payment-intent status update fails.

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
