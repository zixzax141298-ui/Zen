# Platform architecture and contracts (DRAFT v0.1)

## Flow

```mermaid
graph TD
  C[Agent / SDK] -->|API key| G[Execution Gateway]
  G --> I[Identity]
  G -->|subject + spec| P[Policy Engine]
  P -->|signed decision| G
  G -->|admit| O[Orchestrator]
  O --> S[Scheduler / worker registry]
  O --> E[Runtime adapter: verifies decision]
  E --> R[zen.sandbox.SandboxRuntime]
  O --> L[Evidence log]
  O --> M[Usage records]
```

## Ownership

| Component | Owns | Must not |
|---|---|---|
| Identity | tenants, agents, key hashing, rotation, revocation | decide what may run |
| Policy Engine | allow/deny and effective limits | import the Gateway, orchestrator or sandbox; execute anything |
| Gateway | request schema, authentication call, scope check, idempotency identity | hold the decision key, build or edit limits, call a backend |
| Orchestrator | admission, quota, lifecycle state, dispatch | authorize; report unverified stop or release |
| Scheduler | worker reports, freshness, leases | invent capabilities |
| Runtime adapter | verify decision, translate to `SandboxPolicy` | widen any limit; fall back to host execution |
| `zen.sandbox` | enforcement and stop proof | know about tenants or API keys |
| Evidence | append-only chained records | turn missing evidence into success |

## Contracts

### Identity and authentication
- `Principal`: tenant, project, agent, key id, scopes. Built only by Identity.
- Key format `zk_<key_id>_<secret>`; only a keyed hash (HMAC-SHA256 with a
  server pepper) of the secret is stored; comparison is constant-time.
- Rotation issues a new key and bounds the old key's life with an overlap.
- Every failure is the same `UNAUTHORIZED` to the caller. The reason is internal.
- A disabled tenant, disabled agent, expired or revoked key fails.

### Authorization and policy evaluation
- Deny by default: no tenant policy, missing scope, unlisted runtime, a limit
  above its ceiling, or any egress request means denial.
- Requests are never clamped. An unspecified limit takes the documented default,
  never more than the tenant ceiling.
- Platform ceilings equal the current `SandboxPolicy` defaults. Raising them is
  a resource-limit change that needs Owner approval.
- The decision is immutable and carries two distinct digests:
  - `policy_digest`: SHA-256 of canonical effective-policy content:
    schema version, tenant ID, policy version, the complete allowed-runtime
    set, tenant policy ceilings, selected runtime identity, and effective
    limits. It excludes execution ID, request digest, project/agent identity,
    expiry, and MAC.
  - `decision_digest`: SHA-256 of the canonical request-bound decision payload,
    including `policy_digest`, request identity, subject, and expiry, but
    excluding the MAC itself.
- The MAC authenticates the canonical decision payload, including the
  recomputed `policy_digest`. The verifier must reject invalid expiry or clock
  values and must not treat either digest as proof that runtime enforcement
  succeeded.

### Execution request
Fields: `runtime`, `runtime_version`, `source`, `limits`, `egress`. Unknown
fields are `INVALID_REQUEST`; privileged fields (host paths, image, mounts,
privileged mode, capabilities, devices, sysctls) are `FORBIDDEN`.

### Resource limits
`timeout_seconds`, `max_memory_bytes`, `max_cpu_seconds`, `max_output_bytes`.
PID and disk limits are **not offered** because nothing enforces them (G-05,
G-07). Offering a limit that is not enforced would be a false guarantee.

### Network egress
Denied. `SandboxPolicy` prohibits network access. Enabling it needs an Owner
decision and an egress broker outside the workload that: allowlists exact
host and port; resolves once, rejects any private, loopback, link-local,
multicast or metadata address among all answers, and connects to the validated
address (DNS rebinding); re-validates every redirect; and records each
connection.

### Worker selection
A worker report has id, runtimes, enforced controls, observation time and
expiry. Eligible only if fresh, it serves the runtime and it reports every
`REQUIRED_CONTROLS` entry. A lease carries a fencing generation. No eligible
worker is `NO_COMPATIBLE_BACKEND`. A report is a claim: the sandbox runtime
still probes the backend before execution.

### Execution lifecycle
The four state domains, transitions, idempotency scope and error codes are
those of `ZEN_SANDBOX_EXECUTION_CONTRACT.md` sections 4, 7 and 10.

### Evidence records
Sequence, time, tenant, execution, event, safe details, previous hash, MAC.
No source code, output, keys or environment values. The chain detects edits and
reordering. Detecting removal of the newest records needs a head value stored
outside the log.

### Billing events
Usage record: tenant, execution, measured wall time, measurement source. Only
for workloads that started. No prices, invoices or settlement.

## Failure behavior

| Failure | Result |
|---|---|
| Authentication fails | `UNAUTHORIZED`; nothing stored |
| Policy denies or errors | `FORBIDDEN`; no execution record |
| Quota exhausted | `QUOTA_EXCEEDED`; no execution record |
| No eligible worker | stays admitted or closes without a boundary; never runs elsewhere |
| Decision invalid or expired at dispatch | rejected before any boundary |
| Backend cannot prove controls | rejected before any boundary; outcome `UNDECIDED` |
| Error after execution started, or no stop proof | `CLEANUP_PENDING`, resource `UNKNOWN`, quota stays held |
| Cancel before dispatch | `CANCELLED`, closed |
| Cancel while running | `CANCELLATION_UNCONFIRMED` (G-09) |

## Trust limits of this design

In one process, separating the Gateway from the decision key is a code boundary,
not a security boundary. A MAC key can both sign and verify. A real boundary
needs separate processes and either protected key storage or asymmetric
signatures (the latter needs a dependency and Owner approval).

## Open decisions (Owner)

| ID | Decision |
|---|---|
| OD-P1 | Durable store (database choice; a material dependency) |
| OD-P2 | Runtime image and executable mount, which changes the sandbox contract (G-04) |
| OD-P3 | HTTP server and deployment model |
| OD-P4 | Egress broker: build at all, and where it runs |
| OD-P5 | Signature scheme and key custody |
| OD-P6 | Quota numbers, retention, pricing |
