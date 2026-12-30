# ZEN Resource Profiles and Usage Pricing Foundation

**Status:** planning/catalog foundation; not a public service commitment  
**Rate card version:** 2026-12-31  
**Currency:** USD

## 1. Purpose and commercial boundary

This document defines target resource profiles and a deterministic reference
calculator. It does not define a production meter, runtime admission policy,
or final customer price.

ZEN's BYOC model means the customer supplies and pays for its own compute
infrastructure. ZEN must not rebill customer-host CPU/RAM consumption as if
ZEN owned that capacity. Any ZEN charge for BYOC must be defined as a separate
platform-service tariff with explicit billable events and a reviewed contract.
The CPU/RAM calculator in this change is a planning reference for declared
resource reservations; it is not a source of actual usage evidence.

## 2. Market positioning

Public list prices are directional benchmarks, not proof that unlike CPU
architectures or billing models are equivalent:

- E2B lists $0.000014 per vCPU-second and $0.0000045 per GiB-second
  (equivalent to $0.0504/vCPU-hour and $0.0162/GiB-hour).
- Modal lists separate CPU and memory rates. Its CPU unit is a physical core,
  with one physical core described as approximately two vCPUs where SMT is
  enabled. Modal Sandbox billing uses the higher of requested resources or
  measured use.
- Daytona lists CPU by core and notes that a core may correspond to two vCPUs
  on SMT-enabled systems; its published RAM rate is separate.

Prices and provider definitions change. Recheck official rate cards before
publishing ZEN prices or making a purchasing decision.

## 3. Proposed reference rate card

| Meter | Proposed reference price |
|---|---:|
| CPU | $0.055 / vCPU-hour |
| RAM | $0.018 / GiB-hour |
| Billing granularity | 1 second |
| Minimum billable duration | 1 second |

These values are a pricing hypothesis, not an approved public tariff or a
guaranteed margin. They exclude storage, egress, GPU, payment fees, tax,
support, idle capacity, and host costs. The calculator requires trusted
duration input and does not derive usage from customer Worker telemetry.

## 4. Target resource profiles

These are target SKU definitions for planning and calculator tests. They are
not currently launchable profiles and must not be exposed as enforced limits.

| Profile | CPU | RAM | Ephemeral storage target | PID/task ceiling target | Max runtime |
|---|---:|---:|---:|---:|---:|
| Micro | 0.5 vCPU | 0.5 GiB | 1 GiB | 64 | 15 minutes |
| Small | 1 vCPU | 1 GiB | 2 GiB | 128 | 1 hour |
| Standard | 2 vCPU | 4 GiB | 5 GiB | 256 | 4 hours |
| Performance | 4 vCPU | 8 GiB | 10 GiB | 512 | 8 hours |

PID/task figures are host-task ceiling targets, not guest process-count
guarantees. The registry deliberately sets `launch_eligible=False`. Profiles
cannot self-authorize. A future admission gate must verify fresh,
host-attributable evidence for every required control before dispatch.

## 5. Example reference prices

| Profile | Price/hour | Price/10 minutes |
|---|---:|---:|
| Micro | $0.0365 | $0.00608333 |
| Small | $0.0730 | $0.01216667 |
| Standard | $0.1820 | $0.03033333 |
| Performance | $0.3640 | $0.06066667 |

Rupiah examples may use a planning FX rate, but invoices require a versioned
exchange-rate policy. Do not hard-code an indicative USD/IDR rate into this
calculator.

## 6. Metering and prepaid-ledger integration requirements

1. Generate one immutable `execution_id` at admission and carry it through
   API, scheduler, runtime, usage events, and ledger.
2. Record start, verified stop, pause, resume, timeout, and resource-release
   events with stable event IDs and monotonic sequence numbers.
3. Deduplicate events and make ledger postings idempotent.
4. Persist the rate-card version and effective policy digest on every charge.
5. Never charge beyond a verified active interval. An unverified stop is an
   operational/security incident, not evidence of a clean stop.
6. Separate requested, allocated, measured, and enforced resource values.
7. Apply spending caps and concurrency reservations transactionally with
   admission; reconcile external capacity operations.
8. Do not meter storage or network egress until the usage source, ownership,
   and release semantics are independently verified.
9. GPU is a separate provider-backed SKU. Do not advertise GPU capability or
   price until provider supply, passthrough isolation, metering, and teardown
   are validated.

PR #127 provides a separate process-local prepaid ledger foundation. It is
not durable and is not production financial settlement. The resource
calculator must not be treated as a trusted metering source or bypass the
ledger's reservation and idempotency contract.

## 7. Enforcement gaps and launch gates

Current runtime evidence does not establish all profile guarantees:

- Aggregate CPU quota enforcement is not yet proven; per-process CPU time is
  not an aggregate vCPU quota.
- Memory and host-task pressure tests are limited to bounded test cases and
  do not establish general production readiness.
- Profile-specific disk quota and maximum-runtime enforcement require
  independent tests.
- `CapabilityReport.enforced_controls` must remain empty until evidence meets
  the repository's evidence contract.
- The existing 4-vCPU / 8-GiB lab VPS is a validation environment, not proof
  that ZEN can safely host the Performance SKU or serve production tenants.

Do not provision production capacity solely from these target SKU values.
First complete local tests, enforcement implementation, and independent
validation on a disposable host; then size capacity from measured peak
concurrency, runtime overhead, and a safety reserve.

## 8. Scope and explicit exclusions

This change contains a pure resource catalog and deterministic CPU/RAM
reference calculator. It does not change runtime limits, cgroups, Docker,
systemd, admission policy, public APIs, production deployment, trusted
metering, or durable billing. Those require separate reviewed work and
independent evidence.
