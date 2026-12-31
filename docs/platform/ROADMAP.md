# Roadmap, change plan and verification matrix (DRAFT)

Each PR is a draft until the Owner reviews it. They are stacked: merge in order.

| PR | Milestone | Files | Accept when | Security impact | Rollback |
|---|---|---|---|---|---|
| 1 | M1 contracts | `docs/platform/*` | Owner accepts ownership and failure behavior | none (docs) | revert |
| 2 | M2 identity, M3 policy | `src/zen_platform/{__init__,identity,policy}.py`, `tests/platform/` | key lifecycle and deny-by-default tests | new trust code | delete package files |
| 3 | M4 gateway | `src/zen_platform/gateway.py` | schema, authz, tenant scope, idempotency identity tests | new input boundary | revert |
| 4 | M5 orchestrator, M6 scheduler, M7 runtime, M8 evidence | `orchestrator.py`, `scheduler.py`, `execution.py`, `evidence.py` | transition, lease, fail-closed, tamper tests | dispatch path; sandbox unchanged | revert |
| later | M9 public HTTP API and SDKs (Python, TypeScript) | after OD-P3 | contract tests | network listener | |
| later | M10 MCP and A2A | after M9 | same authz path as REST | new ingress | |
| later | M11 metering and billing | after OD-P6 | reconciliation tests | financial data | |

Compatibility for PR 2–4: additive; no change to `zen` or `zen.sandbox`; no new
dependency; no resource limit raised.

## Order of blockers before production

1. OD-P2 runtime image (without it nothing executes).
2. PID and disk limits (G-05, G-07), aggregate CPU (G-06).
3. Durable state (OD-P1) and authenticated workers.
4. Independent security review of the backend (G-11).

## Verification matrix

| Property | How | Status at PR 1 |
|---|---|---|
| Key hashing, rotation, revocation | unit | NOT_TESTED |
| Deny by default, no clamping | unit | NOT_TESTED |
| Tenant isolation in API | unit | NOT_TESTED |
| Gateway cannot widen limits | unit, tampered decision | NOT_TESTED |
| Fail closed with the real gVisor backend | unit with real class | NOT_TESTED |
| OS isolation of a platform-submitted workload | real `runsc` end to end | NOT_TESTED, blocked by OD-P2 |
| Evidence tamper detection | unit | NOT_TESTED |
| Restart recovery, multi-node fencing | integration | NOT_TESTED, no durable store |
