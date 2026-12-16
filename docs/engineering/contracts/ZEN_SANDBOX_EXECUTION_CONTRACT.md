# ZEN Sandbox Execution Contract

**Status:** Draft 0.2.1 — Language-neutral contract proposal
**Contract set version:** 0.2.1-draft

This document belongs to the same contract set as Architecture, Failure
Recovery, Evidence Contract, and Threat Model. Normative changes increment
the contract-set version.

## 1. Contract principle

A caller requests an execution capability. The server authenticates the
caller, authorizes the tenant/project, validates the request, computes an
effective policy, reserves capacity, and dispatches work. Caller-supplied
fields never grant themselves additional privilege.

## 2. Illustrative request

```json
{
  "runtime": "python",
  "runtime_version": "3.12",
  "source": "print(1 + 1)",
  "limits": {
    "timeout_seconds": 10
  }
}
```

This is illustrative, not a finalized public schema. The server selects the
runtime image, immutable digest, backend, resource ceilings, filesystem
configuration, network policy, and retention rules.

## 3. Caller-controlled versus server-controlled fields

The caller may select only documented workload inputs and permitted
capabilities. The server controls runtime image/digest, backend, CPU and
memory ceilings, PID and disk limits, mounts, host paths, privileges, network
policy, secret injection, and retention.

Unknown privileged fields must be rejected, not ignored.

The public request schema MUST reject, with `INVALID_REQUEST` or
`FORBIDDEN`, any of the following when present under caller control:

- `hostPath` or equivalent host filesystem path injection
- `privileged` mode or privilege-escalation flags
- device nodes or device cgroup rules
- added capabilities (`cap_add` or equivalent)
- arbitrary sysctls
- security contexts that grant privilege escalation
- caller-supplied runtime image or digest override
- any mount not matching a documented permitted capability

Additional privileged fields discovered later MUST be added to this reject
list in a versioned schema change. They MUST NOT be silently ignored.

## 4. Validation and admission

Before accepting work, the service must:

- Authenticate the API key or token.
- Authorize tenant, project, and requested operation.
- Validate schema, source size, runtime allowlist, and parameter bounds.
- Derive the idempotency scope and key from the authenticated
  tenant/project context and the requested API operation identity.
- Look up the durable idempotency record for that scope and key before
  selecting a canonicalization version or preparing a new admission.
- If a durable record exists, load its recorded canonicalization
  version and canonicalize the validated workload inputs using that
  exact version. Compare the resulting request identity with the
  original record. Do not compare hashes produced by different
  canonicalization versions.
- If the required canonicalization version is unavailable, fail
  explicitly without creating a new admission, execution, attempt,
  reservation, or effective policy.
- If no durable record exists, canonicalize the validated workload
  inputs using the currently designated canonicalization version.
  Persist that version with the new idempotency record.
- A matching existing record returns the original result without
  creating a reservation, execution, attempt, or new effective policy.
  A different canonical request under the same key is rejected.
- For a request with no existing record, resolve an immutable
  template/runtime digest and prepare the effective policy without
  external side effects.
- Atomically claim the idempotency scope/key and commit the new
  admission. Within this same transaction, check quota and internal
  capacity-ledger availability and persist the idempotency record,
  execution record, tenant/project association, quota reservation and
  any internal capacity-ledger reservation, effective policy reference
  or immutable digest, and transactional outbox event. The transaction
  records durable intent for external capacity reservation or resource
  allocation; it does not perform or atomically commit those external
  effects.

  External capacity availability and reservation must be handled
  through separate durable operations after the admission transaction
  commits. An internal capacity-ledger check does not establish that
  external capacity has been reserved or allocated.
- Use a durable uniqueness constraint or equivalent serialization
  mechanism to arbitrate concurrent requests. If another request wins
  the same key during preparation, roll back the losing admission
  transaction, load the winner's durable record, and evaluate the
  losing request using the canonicalization version stored in that
  record. If that version is unavailable, fail explicitly without
  creating another admission or reservation. Do not compare hashes
  produced by different canonicalization versions.
- Reject unsupported backend requirements rather than silently
  downgrading.
- Dispatch only after the admission transaction commits.

The service must distinguish rejected requests from accepted jobs.

### 4.1 Create-request idempotency

Every create-execution request must include an idempotency key. Its
scope is tenant ID, project ID, and API operation identity, including
the operation version. The key is not global and is not scoped only
to the API key. Authentication and authorization are evaluated on
every request.

The service must validate the caller-controlled workload inputs
before evaluating request identity. Validation must not depend on
selecting a canonicalization version.

The service must derive the idempotency scope and key, then look up
the durable idempotency record before selecting a canonicalization
version.

If a durable record exists, the service must canonicalize the validated
workload inputs using the exact version stored in that original record.
It must compare the resulting request identity with the original
record. It must never compare hashes produced by different
canonicalization versions.

If no durable record exists, the service must use the currently
designated canonicalization version. It must persist the resulting
canonical request hash and version with the new idempotency record.

If another request wins the same idempotency key during concurrent
admission, the losing request must roll back its admission transaction,
load the winner's durable record, and evaluate its request using the
winner's recorded canonicalization version. If that version is
unavailable, the request must fail explicitly without creating another
admission or reservation.

Every canonicalization version required by a retained idempotency
record must remain available for the record's entire retention period.
If the required version is unavailable, the retry must fail explicitly
without creating a new admission, execution, attempt, or reservation.

The service must enforce these outcomes:

- Same scope and key with the same canonical request returns the
  original admission result and execution identity.
- Same scope and key with a different canonical request returns an
  idempotency conflict and leaves the original record unchanged.
- Concurrent requests with the same scope and key create at most one
  admission result and one reservation.
- A retry after a lost or ambiguous response resolves the durable
  record; it does not assume the original transaction rolled back.

A retry must not silently create a new execution attempt, reservation,
or policy evaluation. A genuinely new workload request requires a
new idempotency key. The idempotency record must preserve the original
effective policy digest and execution identity.

Admission records, execution records, tenant/project association,
quota reservation, any internal capacity-ledger reservation, effective
policy reference, and outbox event must commit atomically within the
same durable database transaction.

This atomicity does not extend to external capacity providers, nodes,
or resource allocation effects unless they explicitly participate in
the same transactional boundary. External operations must use durable
intent, stable operation identities, idempotent processing, explicit
state transitions, and reconciliation. Compensation is a separate
durable operation.

Dispatch is permitted only after admission commit. Outbox delivery is
at-least-once; every receiving operation must deduplicate using a
durable event or operation identity.

Reservation and release must use stable, idempotent ledger operation
identities. Repeated delivery must not apply the same accounting
effect twice. Reservation, measured usage, and settlement are separate
facts and must not be inferred from one another.

The idempotency retention period, key format, and maximum key length
remain open decisions for public API release. They must be documented
before that release. An unavailable or expired record must not be
treated as proof that no previous execution occurred.


### 4.2 Backend capability eligibility and revalidation

Backend capability is a mandatory scheduling and workload-start
precondition, not merely descriptive inventory.

The service must distinguish:

- Admission-time validation that the requested backend and mandatory
  controls are supported by the platform.
- Node-selection validation against the current capability report
  for the exact candidate node.
- Dispatch-time revalidation immediately before dispatch authority
  is committed or issued.
- Host-side revalidation by the Execution Supervisor before the
  execution boundary is created or the workload starts.

Every validation must establish that the capability report:

- Has a recognized schema version and reporting authority.
- Is attributable to the verified node and host identity.
- Matches the host profile, kernel, backend version, and relevant
  enforcement configuration actually observed.
- Covers every mandatory control and required resource limit.
- Has valid provenance and integrity protection.
- Is within its explicit maximum age and validity period according
  to the defined trusted time policy.
- Is not expired, revoked, invalidated, quarantined, contradictory,
  or otherwise unverifiable.

The scheduler must repeat eligibility checks immediately before
dispatch. A report accepted during node selection must not be assumed
valid at dispatch.

The job envelope must bind the selected node identity, capability
report identity and digest, backend configuration identity, and
capability validation context to the execution attempt and policy
digest. These references must be integrity-protected and must not be
replaceable by caller-controlled fields.

The host-side Execution Supervisor must independently verify the
envelope, current local host and backend identity, mandatory-control
availability, report validity, and execution lease before creating
the execution boundary or starting the workload. The capability
validation deadline must not exceed either the report expiry or the
applicable bounded lease authority.

A node change, host reboot, backend change, or material enforcement
configuration change requires fresh capability validation. Capability
evidence from a previous node or configuration must never be reused
as proof for a different node or configuration.

A report sequence or generation must be protected against replay and
must have an explicit reset or boot-epoch rule. A reboot must not make
an older report current again. The authoritative reporting identity
and generation context must remain verifiable.

Revocation and invalidation must be checked at every applicable
authority boundary. If a host is partitioned and cannot establish
current authority, it must not extend capability validity or lease
authority based on stale information. The bounded lease and local
monotonic expiry rules in the Failure Recovery Contract continue to
apply. Expiry or uncertainty must fail closed; it must not authorize
a replacement owner without the independent fencing requirements.

If any required check fails, the workload must not start. The system
must reject, defer, or safely reconcile the execution. It must not
silently downgrade the backend or omit a mandatory control.

## 5. Effective policy

The effective policy is immutable for one execution attempt and includes:
schema version, tenant and execution identity, runtime and image digest,
backend requirement, CPU, memory, PID, storage, I/O, timeout, output bounds,
filesystem permissions, network rules, secret policy, retention, mandatory
controls, and verification criteria.

A policy digest identifies the policy content. It does not prove that the
policy was enforced.

Filesystem policy must identify the authorized root, permitted filesystem
operations, mount view, and required path-resolution guarantees. The selected
backend capability report must establish support for those requirements.

Default mount view contains no host paths and no device nodes. `/proc` and
`/sys` (or backend equivalents) are absent unless the effective policy
explicitly grants a restricted view. Every mount is read-only unless listed
in the policy's writable-volume allowlist. Writable volumes must carry a
stable policy identity, size ceiling, and backend-specific binding.
Caller-supplied raw host paths are rejected.
Validation is required at node selection, immediately before dispatch, and
independently by the host Supervisor immediately before workload boundary
creation or start.

The host Supervisor must establish the effective filesystem boundary and
secure path-resolution mechanism before workload start. If the required root,
mount configuration, resolver semantics, or enforcement evidence is missing,
contradictory, unsupported, or unverifiable, the workload must not start.
A backend change requires fresh capability validation. No silent downgrade
or guest-only enforcement is permitted.

## 6. Internal job envelope

The internal message should carry versioned fields for job ID, execution ID,
tenant ID, project ID, attempt number, policy digest, runtime image digest,
backend requirement, lease identity, and a protected workload reference.

For a selected node, the envelope must additionally bind the verified
node identity, capability report ID and digest, report schema version
and sequence or generation context, backend configuration identity,
and the capability validation context. These fields must be
integrity-protected and associated with the same execution attempt
and policy digest. They must not be accepted from caller-controlled
input or silently substituted during dispatch.

The receiving host-side Execution Supervisor must verify these
references against its local identity and current configuration before
creating the execution boundary or starting the workload. A mismatch,
stale report, invalid lease, or unverifiable authority must reject
the operation.

Messages must be authenticated and safe to retry.

## 7. Independent state dimensions

The execution model must maintain the four independent state domains
defined by the Architecture Contract. They must not be collapsed into
one status field or inferred from one another.

**Execution outcome**

- `UNDECIDED`
- `SUCCEEDED`
- `FAILED`
- `TIMED_OUT`
- `CANCELLED`

The outcome describes the workload result. A terminal outcome does not
prove that the execution lifecycle is closed or that resources are released.

**Execution lifecycle**

- `ADMITTING`
- `PROVISIONING`
- `INITIALIZING`
- `VERIFYING`
- `READY`
- `RUNNING`
- `STOPPING`
- `CLEANUP_PENDING`
- `CLOSED`

The lifecycle describes operational progress. `CLOSED` is permitted only
after the applicable lifecycle and cleanup requirements are satisfied.

**Resource ownership**

- `UNALLOCATED`
- `RESERVED`
- `ALLOCATED`
- `ACTIVE`
- `RELEASING`
- `RELEASED`
- `UNKNOWN`
- `QUARANTINED`

Resource ownership must be recorded per resource or explicitly defined
resource set. Each record must identify the resource, owner, execution
attempt, node, and last verified observation. A global cleanup result must
not silently release every resource.

**Evidence status**

- `NOT_STARTED`
- `COLLECTING`
- `VALIDATING`
- `COMPLETE`
- `PARTIAL`
- `INVALID`
- `UNAVAILABLE`

Evidence status describes collection and validation progress. `COMPLETE`
does not mean that every control passed; each control retains its own
result and evidence level.

**Cross-domain invariants**

- `SUCCEEDED` does not imply lifecycle `CLOSED`.
- `FAILED`, `TIMED_OUT`, or `CANCELLED` does not imply resources `RELEASED`.
- Lifecycle `CLEANUP_PENDING` is not `CLOSED`.
- Resource ownership `UNKNOWN` or `QUARANTINED` is not `RELEASED`.
- Evidence `COMPLETE` does not imply every control passed.
- A transition in one domain must not silently mutate another domain.
- State transitions must be validated, durable, attributable, and auditable.
- Recovery must reconcile desired state with independently observed host
  state before claiming termination or resource release.

The Architecture Contract defines the shared state vocabulary. This section
defines its application to execution processing.

### 7.1 Transition authority and validation

Each state domain is an independent state machine. A state transition
must identify the domain, entity, previous state, requested state,
actor or authority, reason, timestamp, and causal operation or event.

Transitions must use durable compare-and-set or an equivalent serialized
mechanism. Concurrent transitions based on the same previous state must
not both succeed. A rejected transition must leave the authoritative
state unchanged and produce an auditable rejection record.

A transition in one domain must not implicitly transition another domain.
Cross-domain consequences require separate validated transitions with
their own preconditions and evidence.

The transition rules below define permitted state changes. Any transition
not explicitly permitted is rejected unless a separately versioned
contract amendment defines it.

### 7.1.1 Transition authority matrix

| Domain transition | Authority | Required evidence precondition |
|---|---|---|
| Outcome → terminal | Supervisor (host observation) or Control Plane on verified stop | Independent stop observation or documented rule |
| Lifecycle → STOPPING / CLEANUP_PENDING | Supervisor or local safety | Boundary identity match |
| Resource → RELEASED | Host-control path or verified external fence | Integrity-protected release observation |
| Evidence → COMPLETE | Evidence engine | All required records present and valid |

A transition without the listed authority, or without the required evidence
precondition, MUST be rejected and audited. Recovery uses the same matrix.

### 7.2 Execution outcome transitions

`UNDECIDED` is the only nonterminal outcome. It may transition once to
exactly one of:

- `SUCCEEDED`
- `FAILED`
- `TIMED_OUT`
- `CANCELLED`

Outcome assignment must be supported by the execution boundary's
observations and the applicable result contract. A request, guest claim,
Control Plane timeout, or cancellation signal alone is not sufficient
proof of the final workload outcome.

Once a terminal outcome is committed, it must not be overwritten by a
later event or retry. A correction requires a separately attributable
correction record; the original outcome remains auditable.

If admission is rejected before a workload execution boundary exists,
the lifecycle may close without inventing a workload outcome. In that
case the outcome remains `UNDECIDED`, and the admission rejection is
recorded separately.

### 7.3 Execution lifecycle transitions

`TERMINATING` is a durable desired-state / intent flag, not a synonym for a
lifecycle value. When termination is decided, the Control Plane or Supervisor
MUST persist `TERMINATING` intent and transition lifecycle to `STOPPING`
under the same authority and compare-and-set rules. Lifecycle `STOPPING`
means stop is in progress; it does not imply resources are released. Intent
and lifecycle MUST be independently queryable. Recovery treats contradictory
pairs as requiring reconciliation, not silent overwrite.


The normal forward path is:

`ADMITTING` → `PROVISIONING` → `INITIALIZING` → `VERIFYING`
→ `READY` → `RUNNING` → `STOPPING` → `CLEANUP_PENDING` → `CLOSED`

The following rules apply:

- Admission acceptance is required before `PROVISIONING`.
- Provisioning completion is required before `INITIALIZING`.
- Initialization completion is required before `VERIFYING`.
- Mandatory startup checks must pass before `READY`.
- Explicit start authorization is required before `RUNNING`.
- A stop, cancellation, timeout, or execution failure after admission
  acceptance must initiate the termination path.
- From `PROVISIONING`, `INITIALIZING`, `VERIFYING`, `READY`, or
  `RUNNING`, a termination path must enter `STOPPING`, even if startup
  did not complete or the workload never became ready.
- If admission is rejected before acceptance, `ADMITTING` may transition
  directly to `CLOSED` only after proving that no execution boundary or
  resource was created.
- If admission was accepted but provisioning is aborted before an
  execution boundary is created, `PROVISIONING` must transition to
  `STOPPING`. The system must record an independently verified
  no-boundary observation, revoke pending execution authority, and
  cancel or fence pending dispatch.
- This no-boundary path must still reconcile every reservation and
  resource owned by the execution. It must not invent a successful
  workload outcome or treat the absence of a boundary as proof that
  reservations were released.
- `STOPPING` may transition to `CLEANUP_PENDING` only after termination
  or pending-dispatch cancellation has been requested and cleanup
  obligations have been durably recorded.
- `CLEANUP_PENDING` may transition to `CLOSED` only when either:
  (a) the execution boundary is independently verified never to have
  been created, or (b) the created execution boundary is independently
  verified stopped; and every resource owned by the execution is
  independently verified `RELEASED`.
- A resource in `UNKNOWN` or `QUARANTINED` prevents lifecycle closure.
  Quarantine preserves safety and ownership accountability; it does not
  constitute successful cleanup or resource release.

No transition may move a closed lifecycle back to an active lifecycle.
A retry or new execution requires a new execution identity or attempt
under the retry contract; it must not reopen a closed execution silently.

### 7.4 Resource ownership transitions

The normal allocation and release path is:

`UNALLOCATED` → `RESERVED` → `ALLOCATED` → `ACTIVE`
→ `RELEASING` → `RELEASED`

Additional permitted transitions are:

- `RESERVED` → `RELEASING` when a reservation is cancelled or expires
  under its reservation contract.
- `ALLOCATED` → `RELEASING` when activation is aborted or cleanup begins.
- `RESERVED`, `ALLOCATED`, `ACTIVE`, or `RELEASING` may transition
  to `UNKNOWN` when ownership or host presence cannot be established.
- `UNALLOCATED` may transition to `UNKNOWN` only when attributable
  evidence shows that a provisioning operation may have created the
  resource, but its result or resulting resource identity cannot be
  established. The system must retain the provisioning operation
  identity and uncertainty evidence; it must not create a phantom
  resource record from uncertainty alone.
- Any uncertain or unsafe ownership may transition to `QUARANTINED`.
- `UNKNOWN` or `QUARANTINED` may transition to `RELEASING` only
  after the resource identity and ownership authority are established,
  required fencing is independently verified, and the authorized
  cleanup procedure is confirmed safe.
- `RELEASING` may transition to `RELEASED` only after independent
  evidence proves the resource is absent or safely released.

`RELEASED` is terminal for that resource identity. Reallocation requires
a new ownership record or generation; it must not rewrite the old
resource history.

A database update, lease expiry, guest report, cleanup request, or
successful termination request is not by itself proof of release.
Uncertain resources must not be reassigned to a new owner.

### 7.5 Evidence status transitions

Each evidence collection attempt follows:

`NOT_STARTED` → `COLLECTING` → `VALIDATING`

Validation may conclude with exactly one of:

- `COMPLETE`
- `PARTIAL`
- `INVALID`
- `UNAVAILABLE`

`COMPLETE` means the required collection and validation process
completed. It does not mean every control passed.

A failed or interrupted collection must not be promoted to `COMPLETE`
without the required evidence. An invalid record must not be repaired
by silently changing its contents.

A retry creates a new attributable evidence attempt. Prior evidence
records and their validation results remain immutable and auditable.
An aggregate evidence view may be recomputed only from identifiable
underlying records and an explicitly versioned aggregation rule.

## 8. Cancellation and timeout

Cancellation stops new workload and Guest Agent management operations,
revokes guest management authority, and terminates the complete execution
boundary, including descendants. The system
may allow a bounded grace period before forced termination. It must then
verify that the boundary stopped and release associated resources.

Revoking guest management authority must not disable the Execution
Supervisor's separately authorized host-control operations. The Supervisor
must retain narrowly scoped authority to contain or terminate the complete
execution boundary, collect termination evidence, and clean up owned
resources. These operations must remain authenticated, lease/fencing-bound,
auditable, and safe to retry. Workload authority and host-control authority
must not be conflated.

### 8.1 Separate host-control authority

The Supervisor must validate host-control operations against a separate
host-control lease, not reuse workload permission as host-control
permission. The lease must be bound to the exact execution attempt,
node, fencing generation, policy digest, resource scope, and permitted
operation set defined by Architecture §8.4.

Cancellation or workload-lease revocation must not automatically
invalidate a still-valid host-control lease for that same attempt.
Conversely, a valid host-control lease must not authorize workload
creation, start, restart, resume, fork, guest execution, policy
expansion, or ownership transfer.

Host-control issuance, renewal, expiry, and revocation must be
independent of workload lease renewal and heartbeat. If the authority
store is unavailable, no new host-control lease or renewal may be
issued. The existing lease is usable only until its locally enforced
monotonic deadline.

After host-control expiry or invalidation, external privileged
host-control requests must be rejected. The local safety mechanism may
still deny workload activity and initiate bounded termination, but
cannot claim cleanup or resource release without independent evidence.
Unconfirmed termination or cleanup remains pending or quarantined.
Operation IDs, scope validation, fencing, and audit evidence apply to
every host-control operation.

If termination cannot be confirmed, report an unconfirmed or cleanup-pending
state. Never report successful cancellation based only on a request being
accepted.

## 9. Result contract

A result may include execution ID, terminal status, exit code, bounded
stdout/stderr, timestamps, duration, runtime identity, backend identity,
policy digest, measured resource usage, and evidence status.

Measurements must identify their source and limitations. Missing measurements
must be marked unavailable or partial, never fabricated.

## 10. Error vocabulary

Proposed stable error codes:

- `INVALID_REQUEST`
- `UNAUTHORIZED`
- `FORBIDDEN`
- `QUOTA_EXCEEDED`
- `UNSUPPORTED_RUNTIME`
- `NO_COMPATIBLE_BACKEND`
- `RUNTIME_UNAVAILABLE`
- `POLICY_ENFORCEMENT_FAILED`
- `EXECUTION_TIMEOUT`
- `EXECUTION_FAILED`
- `CANCELLATION_UNCONFIRMED`
- `CLEANUP_PENDING`
- `INTERNAL_ERROR`

Errors should distinguish admission, provisioning, execution, and cleanup
failures without exposing sensitive host internals.

## 11. Adapter requirements

A runtime adapter describes supported runtime identity and workload format.
A backend adapter describes host prerequisites, supported controls,
configuration semantics, evidence sources, and known limitations. Adapters
must fail closed when a mandatory control cannot be applied.

## 12. Open decisions

Finalize public endpoints, schemas, idempotency scope, retry semantics, lease
duration/fencing, runtime versions, resource limits, quotas, retention, and
backend compatibility only after feasibility tests and contract review.
Illustrative limits are not production defaults.

Until a versioned Resource Policy Profile is adopted, no production deployment
may claim resource-limit enforcement beyond the explicit numeric limits carried
in each effective policy. Absence of a profile is not a default of unlimited
resources. Capability reports must declare the measurement source and required
evidence level for `resource_limits`.
