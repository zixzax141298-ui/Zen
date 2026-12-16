# ZEN Sandbox Failure Recovery

**Status:** Draft 0.2.1 — Recovery and reconciliation proposal
**Contract set version:** 0.2.1-draft

This document belongs to the same contract set as Architecture, Execution
Contract, Evidence Contract, and Threat Model. Normative changes increment
the contract-set version.

## 1. Desired state versus observed state

The durable Control Plane record describes desired execution state. The host
inventory describes observed resources. They can diverge after crashes,
partitions, retries, and partial cleanup.

The system must reconcile these views. A database state transition alone
does not prove that a VM, process, cgroup, network slot, or storage resource
was actually created or destroyed.

## 2. Delivery and idempotency

Assume dispatch is at-least-once. The system must not claim
exactly-once delivery or exactly-once execution.

Every create-execution request must use a durable idempotency identity
scoped to tenant, project, and API operation identity. The durable
record must bind the key to a deterministic canonical request hash
and the original admission result.

Recovery and retry must preserve these rules:

- Same scope, key, and canonical request resolves to the original
  execution and admission result.
- Same scope and key with a different canonical request is a conflict;
  the original record must not be overwritten.
- Concurrent requests with the same scope and key must not create
  multiple executions or reservations.
- An ambiguous commit or lost client response must be resolved by
  reading the durable idempotency record, not by assuming rollback.
- A new execution attempt requires explicit authorization and a new
  attributable attempt identity; duplicate delivery does not create
  one implicitly.

Persist admission intent before dispatch through a transactional
outbox, or an equivalent durable mechanism committed atomically
in the same admission transaction. The admission transaction
must atomically commit the idempotency record, execution record,
tenant/project association, quota reservation and any internal
capacity-ledger reservation, effective policy reference, and outbox
event.

Atomicity applies only to records within that same durable transactional
boundary. It does not imply that an external capacity provider, node,
or resource has been reserved or allocated. External capacity
reservation and resource allocation must use durable intent, stable
operation identities, idempotent processing, explicit state transitions,
and reconciliation against independent observations. Compensation,
when required, is a separate durable operation.

A crash before commit must not leave a partial committed admission.
A crash after commit must leave a recoverable dispatch intent.

Outbox events and node operations must carry stable event and operation
identities. Receivers must durably deduplicate repeated delivery and
recognize already-applied, in-progress, rejected, or superseded
operations. Lost acknowledgements may cause redelivery; they must not
cause duplicate active workloads or repeated non-idempotent effects.

Reservation, release, measured usage, and settlement are separate
accounting facts. Reserve and release operations must use stable,
idempotent ledger identities; a release must reference its reservation.
Repeated processing must not apply the same ledger effect twice.
Dispatch retries must never be interpreted as new usage.

If the outcome of an operation is uncertain, reconcile its durable
identity and state with independently observed host/backend state.
Do not infer failure, success, resource release, or usage solely from
a missing acknowledgement.

The idempotency retention period, key format, and maximum key length
remain open decisions and must be documented before public API release.
An unavailable or expired record is not proof that no previous
execution or side effect exists.

## 3. Lease and fencing

A lease must bind execution, attempt, tenant, project, node, permitted
operations, expiry, sequence, and policy digest. Expiry limits authority;
fencing prevents an old owner from continuing after reassignment.

A heartbeat alone is not a lease contract. Network partition must not permit
two nodes to believe they own the same execution.

### 3.1 Normative lease expiry, fencing, and reassignment

A lease is a bounded authority grant. A heartbeat is only a liveness signal
and must never renew or replace authority by itself.

Each execution attempt must use a monotonically increasing fencing
generation issued by the authoritative Control Plane authority store.
Generation allocation and owner transition must be atomic and serialized.
The signed or equivalently integrity-protected lease must bind execution,
attempt, tenant, project, node, generation, policy digest, permitted
operations, lease identity, and expiry.

Before every external privileged host-control operation, the
Supervisor must validate the applicable host-control lease, including
its exact scope, node identity, execution attempt, fencing generation,
policy digest, permitted operation, and locally enforced monotonic
deadline. The host must durably reject generations lower than the
highest generation it has accepted. Operation IDs must remain idempotent
across retries and recovery.

The non-delegable local safety mechanism is a separate host-local
enforcement path. It may deny workload activity and initiate bounded
termination of an existing execution boundary under local safety
policy without an active host-control lease. It must not create, start,
restart, resume, fork, or execute guest workloads; create a new attempt;
transfer ownership; expand policy; or allocate new workload resources.
It must not claim cleanup or resource release without independent
evidence.

The local safety mechanism must act only on an immutable, host-local
execution-boundary record established when that boundary is created.
The record must bind the execution ID, attempt ID, host identity, host
boot epoch, fencing generation at boundary creation, and stable
backend boundary/resource identity.

Before termination, the mechanism must verify that the observed
boundary still matches that recorded identity and belongs to the
recorded attempt. It must never resolve a termination target through
a reusable name, mutable alias, or current execution owner alone.

If the boundary identity, attempt ownership, or host-local record
cannot be verified, the mechanism must not terminate an ambiguous
target. The execution and affected resources remain UNKNOWN or
QUARANTINED pending independent reconciliation.

The host must enforce lease expiry with a local monotonic clock after
receipt. Wall-clock rollback must not extend authority. Reboot or loss of
monotonic-clock continuity invalidates the old lease; persisted wall-clock
timestamps alone must not restore it. Renewal must establish that the
generation remains current and must arrive before the local deadline.

A generation update in the Control Plane cannot notify an isolated host.
Therefore, a new owner must not be activated solely because the durable
lease record expired or its generation increased.

Reassignment requires independent confirmation that the old execution
boundary has stopped, or effective external fencing that prevents the old
owner from continuing to use the relevant resources. If neither can be
established, the execution and affected resources remain uncertain and
QUARANTINED. Safety takes precedence over automatic recovery or capacity
reuse.

When workload authority expires or becomes uncertain, the host
rejects new workload operations and initiates bounded safe termination.
When host-control authority expires, is revoked, or becomes uncertain,
the host rejects external privileged host-control operations. A
non-delegable local safety mechanism may still deny workload activity
and initiate bounded termination. This local mechanism is not an
external host-control operation and does not require an active
host-control lease. Failure to confirm termination remains visible
and blocks reassignment. A heartbeat, Control Plane database update,
or guest-reported termination is not independent proof that the host
execution boundary stopped.

### 3.1.1 External fencing proof and resource generation binding

External fencing proof MUST be one of:

1. An authenticated acknowledgement from the previous owner that it has
   stopped the execution boundary and will reject further work for that
   fencing generation; or
2. Independently observed absence of the boundary on the previous node
   after a verified reboot or isolation of that node; or
3. A platform-defined, tested external fence mechanism with documented
   false-negative bounds.

A database generation advance alone is not external fencing proof.

Every resource ownership record MUST bind the execution ID, attempt ID, and
fencing generation under which the resource was allocated. Release of that
resource requires either the same generation's authorized host-control path
or an independently verified external fence of the allocating owner.
Without that proof, ownership remains `UNKNOWN` or `QUARANTINED`.

### 3.2 Host-control lease lifecycle

Host-control authority is independent of workload authority and must
use a separate lease identity and lifecycle. It is bound to the exact
execution, attempt, tenant, project, node, fencing generation, policy
digest, resource identities, and permitted host-control operations.

The host-control lease allowlist permits only containment or isolation,
termination of the existing execution boundary, collection of
termination evidence, inspection of resources owned by that attempt,
and release of those specifically owned resources after verification.

It must deny workload creation, start, restart, resume, fork, guest-code
execution, new attempts, ownership transfer, policy expansion, and
allocation of new workload resources.

Issuance, renewal, expiry, and revocation are separate from the
workload lease lifecycle. Workload heartbeat or workload lease renewal
must not renew host-control authority. Revoking or expiring workload
authority does not by itself revoke a still-valid host-control lease
for the same attempt.

Host-control renewal requires an authoritative check of the same
execution, attempt, node, current fencing generation, resource scope,
and continuing cleanup need. It must arrive before the local monotonic
deadline. Authority-store unavailability prevents new issuance and
renewal; an existing lease cannot outlive its locally enforced deadline.

After host-control expiry, revocation, or scope uncertainty, the host
rejects external privileged host-control operations. A non-delegable
local safety mechanism may still deny workload activity and initiate
bounded termination. It cannot create or transfer workloads or assert
resource release without independent evidence.

If termination or cleanup cannot be verified before authority expires,
retain CLEANUP_PENDING, UNKNOWN, or QUARANTINED as appropriate. Do not
infer release or permit reassignment from lease expiry alone. All
operations require exact scope checks, current fencing validation,
stable idempotency identities, and audit evidence.

### Fencing acceptance tests

| Test ID | Scenario | Required result |
|---|---|---|
| FENCE-01 | Operation carries a generation lower than the host's highest accepted generation | Reject; record stale-authority evidence |
| FENCE-02 | External privileged host-control operation arrives after the host-control lease's local monotonic deadline | Reject the operation; local safety termination remains available; do not infer cleanup or resource release without independent evidence |
| FENCE-03 | Two concurrent authority requests target one execution | Atomic authority store permits at most one current owner |
| FENCE-04 | Network partition separates old owner and Control Plane | No second owner is activated without stop proof or effective external fencing |
| FENCE-05 | Control Plane advances generation while old node is partitioned | Old node cannot be assumed fenced; replacement remains blocked pending proof |
| FENCE-06 | Host reboots while holding a lease | Previous lease is invalid; fresh authority validation is required |
| FENCE-07 | Wall clock moves backwards | Local lease deadline is not extended |
| FENCE-08 | External fencing cannot be confirmed | Execution/resource remains QUARANTINED; reassignment blocked |
| FENCE-09 | Previously applied operation is replayed | No duplicate side effect; replay is auditable |
| FENCE-10 | Control Plane or authority store is unavailable | No unsafe new authority is issued; existing host authority expires locally |

A test is PASS only when its expected rejection or safety behavior is
observed and the corresponding evidence is retained. Untested cases remain
NOT_TESTED. These tests are contract requirements, not claims of completed
implementation tests.

## 4. Independent state dimensions

Recovery must preserve the four independent state domains defined by the
Architecture Contract and Execution Contract.

**Execution outcome:** `UNDECIDED`, `SUCCEEDED`, `FAILED`, `TIMED_OUT`,
or `CANCELLED`.

**Execution lifecycle:** `ADMITTING`, `PROVISIONING`, `INITIALIZING`,
`VERIFYING`, `READY`, `RUNNING`, `STOPPING`, `CLEANUP_PENDING`, or `CLOSED`.

**Resource ownership:** `UNALLOCATED`, `RESERVED`, `ALLOCATED`, `ACTIVE`,
`RELEASING`, `RELEASED`, `UNKNOWN`, or `QUARANTINED`. Ownership must be
tracked per resource or explicitly defined resource set, including its
owner, execution attempt, node, and last verified observation.

**Evidence status:** `NOT_STARTED`, `COLLECTING`, `VALIDATING`, `COMPLETE`,
`PARTIAL`, `INVALID`, or `UNAVAILABLE`.

Recovery must never infer one domain from another:

- A terminal execution outcome does not prove lifecycle closure.
- A cancelled or failed execution does not prove resource release.
- `CLEANUP_PENDING` does not mean `CLOSED`.
- `UNKNOWN` and `QUARANTINED` resources must not be reported as `RELEASED`.
- Complete evidence collection does not mean every control passed.
- A database record or guest report alone does not override contradictory
  host observations.

Reconciliation must compare durable desired state with observed host state.
Uncertain ownership remains visible and quarantined until independently
resolved. State transitions and recovery actions must retain provenance
and audit evidence.

### 4.1 Recovery transition authority

Recovery must use the same transition authority, compare-and-set
semantics, and audit requirements defined in the Execution Contract.
Recovery is not permission to force a desired database state over
contradictory host observations.

For each execution and resource, reconciliation must:

1. Read the durable desired state and its last committed transition.
2. Obtain independently sourced host and backend observations.
3. Verify execution identity, attempt, node, generation, and ownership.
4. Reject stale or contradictory observations as proof of release.
5. Apply only a permitted transition whose preconditions are satisfied.
6. Record the observation, authority, decision, and resulting transition.

If the host cannot be reached or ownership cannot be established,
resource ownership remains `UNKNOWN` or becomes `QUARANTINED`.
Recovery must not infer `RELEASED` from lease expiry, database state,
missing heartbeat, or an unreachable node.

A quarantined resource may be released only after the applicable
fencing and independent release verification. If it cannot be safely
released, it remains quarantined under a durable owner and incident.

A closed execution with quarantined resources does not mean those
resources have been released. The quarantine owner retains explicit
responsibility for subsequent reconciliation and evidence.

Recovery retries must be idempotent. Repeating an already committed
transition must return or recognize the existing result rather than
creating a conflicting ownership change.

## 5. Failure scenarios

| Failure | Required response |
|---|---|
| Control Plane crash | Recover durable state and resume idempotent dispatch |
| Database unavailable | Stop unsafe admission/state transitions; preserve node safety |
| Duplicate dispatch | Return or continue the same attempt without duplicate resources |
| Node Agent crash | Detect lease loss; reconcile host inventory |
| Host unreachable | Mark state uncertain; fence ownership and quarantine as needed |
| VMM crash | Record failure, inspect remaining host resources, clean up |
| Guest Agent hang | Use host-side control path; do not depend on guest cooperation |
| Filesystem confinement unavailable or invalid | Block workload start; if discovered during execution, revoke workload filesystem authority, terminate the complete boundary, verify cleanup, and quarantine uncertain resources or nodes |
| Workload ignores termination | Force-stop the execution boundary and verify |
| Network partition | Prevent dual ownership through lease fencing |
| Disk full | Fail closed; preserve enough state for recovery and cleanup |
| Snapshot corruption | Reject snapshot; do not silently boot from an unverified artifact |
| Cleanup failure | Keep cleanup pending; quarantine node/resources where necessary |
| Evidence collector failure | Mark evidence partial/unavailable; do not fabricate results |

## 6. Cleanup protocol

1. Persist `TERMINATING` intent and transition lifecycle to `STOPPING`
   under the same authority and compare-and-set rules. `TERMINATING` is
   durable desired-state intent; `STOPPING` is the lifecycle state. Both
   MUST be independently queryable. Intent does not imply resources are
   released.
2. Revoke guest-management tokens and workload-level authority.
3. Reject new workload and Guest Agent management operations for the
   execution. Preserve separately authorized host-control operations
   required for containment, termination, evidence collection, and
   resource cleanup.
4. Request bounded graceful termination through the authorized
   host-control path when a valid host-control lease permits it.
   If that authority is unavailable or expired, the non-delegable
   local safety mechanism may initiate bounded termination only
   against a verified immutable local execution-boundary identity.
5. If the grace period expires and the verified boundary remains
   active, request forced termination through the same applicable
   authorized path. Local safety termination remains limited to
   the existing verified boundary and must not create or allocate
   workload resources.
6. Independently verify that the complete process/VM execution
   boundary is no longer active. A termination request or
   acknowledgement alone is not stop evidence. Stop evidence MUST
   include an independently sourced observation that the boundary and
   required descendant set are absent or confirmed stopped. Record the
   observation source, time, and result. Required evidence level for
   mandatory stop is at least E2.
7. Enumerate resources by stable identity, execution attempt, and
   owner. Initiate resource release only through a valid,
   appropriately scoped host-control authority after the
   applicable termination and ownership checks. Local safety
   termination authority does not grant resource-release authority.
8. Reconcile each resource against independently sourced host/backend
   observations and its durable ownership record.
9. Mark each resource `RELEASED` only when independent evidence proves
   that specific resource is absent or safely released. Keep uncertain
   resources `UNKNOWN` or `QUARANTINED`; never infer release from a
   cleanup request or termination result alone.
10. Preserve cleanup failures and evidence gaps for operator action.

Cleanup must be idempotent and safe to retry.

### 6.1 Filesystem confinement failure

If filesystem confinement cannot be established or verified before workload
start, reject or defer the workload. Do not substitute a weaker resolver,
broader filesystem root, or guest-only check.

If a confinement violation or loss of confinement is detected during
execution:

1. Record the violation, execution identity, attempt, node, policy digest,
   and available host-side evidence.
2. Revoke workload-level filesystem authority while preserving separately
   authorized host-control authority needed for containment and cleanup.
3. Stop the complete execution boundary through the host Supervisor.
4. Verify that the boundary is no longer active.
5. Reconcile every affected filesystem resource by stable identity and
   independently sourced host-side observations.
6. Keep uncertain resources or nodes `UNKNOWN` or `QUARANTINED`; do not
   report successful cleanup without independent release evidence.

A retry must use a backend and capability report that satisfy the original
mandatory filesystem policy. Any policy change requires a new authorized
execution attempt; it must not be used to silently weaken the failed attempt.

## 7. Reconciliation controller

Compare durable records with host inventory and classify at least:

- Active and correctly owned.
- Expected resource missing.
- Orphan resource with no valid durable owner.
- Partially created execution.
- Marked released but still present on host.
- Paused execution with invalid or incompatible snapshot.

Reconciliation actions must be authorized, auditable, and fenced. Ambiguous
ownership should lead to quarantine rather than unsafe adoption or deletion.

## 8. Node health and quarantine

A node must become ineligible for new workload dispatch when any mandatory
host control fails, capability eligibility cannot be established, its
capability report expires or is revoked, host inventory becomes unreliable,
cleanup cannot be verified, or host identity, backend, kernel, or material
enforcement configuration changes unexpectedly.

The health and capability authority must make invalidation observable to
the scheduler and host-side enforcement boundary. An invalidated, expired,
revoked, contradictory, or unverifiable capability report must not remain
eligible through a cached scheduler decision. All new node selections and
dispatch attempts must revalidate current eligibility.

When a capability failure or material host change is detected, recovery must:

1. Mark the node ineligible and stop new dispatch and reassignment to it.
2. Revoke or invalidate the affected capability report and preserve its
   identity, digest, generation, boot epoch, reason, and observation time
   as audit evidence.
3. Identify every execution attempt and resource currently owned by the
   node using durable records and independently sourced host inventory.
4. Reject new privileged operations that require the failed or invalidated
   capability. The host-side Supervisor must enforce the applicable lease,
   fencing, and safe-termination rules independently of Guest Agent reports.

   Invalidating workload capability must not disable independently authorized
   host-side operations required to isolate or stop the workload, collect
   termination evidence, or clean up its resources. These operations must use
   a separate host-control authority with narrowly scoped permissions,
   fencing, auditability, and idempotent operation semantics. Loss of workload
   capability denies the workload's corresponding authority; it does not
   revoke the host's authority to contain and clean up that workload.
5. For executions that have not started, reject or defer workload start.
   They must undergo fresh admission and capability validation before
   any later start.
6. For active executions, apply the relevant host-side stop or containment
   policy. Reconcile the execution boundary and each owned resource
   independently; do not assume that invalidating a report proves that
   an active workload has stopped.
7. Preserve UNKNOWN or QUARANTINED ownership when host state or termination
   cannot be independently verified. A database update, missing heartbeat,
   lease expiry, or guest-reported termination alone is not proof of stop.
8. Permit reassignment only after independent evidence proves that the
   previous execution boundary has stopped, or effective external fencing
   prevents the previous owner from continuing to use the affected
   resources. If neither can be established, retain quarantine.
9. Require a fresh capability report bound to the verified node identity,
   current boot epoch, backend version, and enforcement configuration.
   Reverify all mandatory controls before restoring node eligibility.

A capability report from a previous boot epoch, host identity, backend
version, or enforcement configuration must never be transferred to a
replacement node or treated as current after a material host change.

If the Control Plane, capability authority, or revocation path is
unavailable, stale information must not extend report validity or lease
authority. The node must fail closed for new workload starts. Existing
executions remain subject to bounded host-side lease enforcement, safe
termination, fencing, and quarantine requirements.

Re-admission is an explicit, auditable state transition. It requires fresh
capability verification, healthy host inventory, successful verification
of mandatory controls, and resolution of any outstanding quarantine
conditions. A health signal or successful heartbeat alone is insufficient.

Node quarantine must retain a durable owner, reason, affected execution
attempts, affected resource identities, and evidence needed for subsequent
reconciliation. Quarantine must not be cleared merely to restore capacity.

## 9. Warm pools and snapshots

Warm pools remain disabled until sanitization is proven for memory, filesystem,
network identity, credentials, entropy, and all tenant-specific state.
If cleanliness cannot be verified, destroy the candidate.

Snapshots remain disabled until integrity, compatibility, identity reset,
rollback, and corruption handling have explicit contracts and tests.

## 10. Usage and evidence under failure

Use stable event IDs and idempotent ledger processing. Preserve partial
measurements and distinguish reserved capacity from actual consumption.
Never settle duplicate usage because of a retry. Record evidence gaps when
the host or collector becomes unavailable.

## 11. Recovery acceptance tests

Test crashes at every lifecycle boundary, duplicate dispatch, stale leases,
network partitions, VMM and guest-agent failure, disk exhaustion, cleanup
retries, orphan detection, and evidence/usage collector outages. Verify that
no failure path silently weakens isolation or falsely reports resources
released.

Filesystem confinement acceptance tests are part of the mandatory security
acceptance gate:

- **FS-01 — In-root access:** authorized file operations inside the designated
  root succeed.
- **FS-02 — Relative traversal:** attempts using `..` to escape the root are
  rejected.
- **FS-03 — Symlink escape:** symlinks resolving outside the root are rejected.
- **FS-04 — Magic-link escape:** magic-link resolution that could escape the
  authorized boundary is rejected.
- **FS-05 — TOCTOU race:** concurrent path or symlink changes cannot cause
  resolution outside the authorized root.
- **FS-06 — Unauthorized absolute path:** absolute paths outside the authorized
  root are rejected.
- **FS-07 — Unsupported backend:** a backend without verified equivalent
  confinement is rejected before workload start.
- **FS-08 — Runtime confinement failure:** loss or violation of confinement
  triggers host-side containment, complete boundary termination, and
  independently verified cleanup; uncertainty requires quarantine.
- **FS-09 — Multi-root / internal bind-mount:** when policy authorizes
  multiple roots or internal bind-mounts, resolution remains confined to
  the authorized descriptor set; unauthorized cross-root access fails.
- **MNT-01 — Default mount view:** default policy exposes no host path,
  no device node, and no unrestricted `/proc` or `/sys`.
- **MNT-02 — Caller hostPath / device / privileged mount:** rejected with
  a stable error code; no admission and no reservation.
- **MNT-03 — Writable volume outside allowlist:** rejected.
- **MNT-04 — Read-only mount write attempt:** fails closed with evidence.

- **HC-01 — Workload lease expires:** workload operations are rejected
  after workload lease expiry. A still-valid host-control lease for the
  same attempt permits only its explicitly allowed containment,
  termination, evidence, and cleanup operations.
- **HC-02 — Workload authority revoked:** new workload and Guest Agent
  management operations are rejected. A still-valid host-control lease
  remains usable only for its original execution attempt and exact
  resource scope.
- **HC-03 — Host-control authority invalid:** expired, revoked,
  invalidated, or out-of-scope host-control operations are rejected.
  Local safety termination remains available, but unverified cleanup
  stays pending or quarantined.
- **HC-04 — Privilege expansion attempt:** host-control requests for
  create, start, restart, resume, fork, guest execution, new attempts,
  ownership transfer, policy expansion, or new workload allocation
  are rejected and audited.
- **HC-05 — Authority store unavailable:** no new host-control lease or
  renewal is issued. Existing authority ends at its local monotonic
  deadline. Local safety behavior remains available, and no cleanup
  completion is inferred without independent evidence.
- **HC-06 — Stale owner after generation transition:** an old
  host-control lease is rejected when its execution, attempt, node, or
  fencing generation is no longer current. If partition prevents the
  old node from learning the transition, bounded lease expiry,
  independent stop proof or effective external fencing, and quarantine
  prevent unsafe reassignment.

Each test must record setup, backend and resolver version, expected result,
observed result, evidence source, and limitations. These tests are
`NOT_TESTED` until executed against the actual enforcement implementation.
A failed mandatory test blocks release.
## 12. Open decisions

The following operational decisions remain OPEN and must be resolved,
documented, and verified before the corresponding runtime capability is
released. Missing values must not be replaced by implicit defaults.

- Trusted time source and maximum accepted clock uncertainty.
- Maximum capability report age and maximum capability/lease duration.
- Authoritative boot ID or boot-epoch source and generation reset rules.
- Revocation propagation deadline and behavior during authority partition.
- Capability collector trust model, collection authority, and independent
  verification requirements.
- Fencing authority and the evidence required to prove termination or
  effective external fencing.
- Node quarantine thresholds, reconciliation cadence, and operator
  recovery procedures.
- Evidence retention and settlement rules after failure-injection testing.
