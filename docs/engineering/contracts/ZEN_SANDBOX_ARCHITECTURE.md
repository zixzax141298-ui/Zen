# ZEN Sandbox Architecture

Status: Draft 0.2.1 — Architecture contract proposal, not implementation evidence
Contract set version: 0.2.1-draft
Product principle: Controlled Possibility. Verifiable Execution.

Change control: normative changes increment the contract-set version. Open
decisions do not. This document belongs to the same contract set as
Execution Contract, Failure Recovery, Evidence Contract, and Threat Model.

## 1. Purpose and product identity

ZEN Sandbox defines a controlled computational domain in which a workload receives only the capabilities, resources, data access, and execution authority explicitly granted to it.

ZEN Sandbox is an independent execution infrastructure product. It is not part of the ZEN programming language and does not require the ZEN language or runtime to operate.

The platform must support multiple runtime adapters through language-neutral contracts. Python is the proposed first MVP runtime. Other runtimes, including JavaScript, Rust, and ZEN, may be added independently when their adapters satisfy the same execution and security contracts.

The product is defined by its execution authority, isolation boundaries, resource governance, lifecycle guarantees, and verifiable evidence—not by a particular VM, container, programming language, or runtime implementation.

A VM, microVM, container, or other mechanism is an implementation choice, not the product definition.

The system must distinguish:

- Policy intent.
- Host and backend configuration.
- Applied enforcement mechanisms.
- Independent behavioral testing.
- Evidence provenance and verification.
- External attestation, when an appropriate trust root exists.

A configured control is not automatically an enforced control. A mechanism reporting successful application is not proof that every possible attack is prevented.

## 2. Goals

- Provide a language-neutral execution contract.
- Operate independently of the ZEN programming language.
- Support multiple runtime and isolation adapters through explicit contracts.
- Separate control-plane decisions from host-side execution authority.
- Enforce resource and network boundaries outside untrusted workload code.
- Define lifecycle, cancellation, cleanup, reconciliation, and recovery semantics.
- Produce evidence whose strength never exceeds its provenance.
- Record resource reservation, measurement, and commercial settlement separately.
- Support deterministic policy resolution and immutable execution inputs.
- Permit runtime expansion without coupling the platform to one language.
- Provide a foundation that can serve developers, businesses, and AI agents.

## 3. Non-goals for the initial MVP

- Arbitrary privileged host access, host paths, devices, or kernel modules.
- User-supplied runtime binaries or arbitrary runtime images.
- Unrestricted internet access or arbitrary package installation.
- GPU, multi-region scheduling, or Kubernetes as a mandatory dependency.
- Warm pools, snapshots, pause/resume, or fork before separate security contracts, sanitization procedures, and acceptance tests are verified.
- Hardware attestation without a defined and validated trust root.
- Reimplementation of upstream Firecracker or gVisor.
- Making ZEN Language a mandatory dependency.
- Claiming production-grade security based solely on successful API execution or application logs.

## 4. Logical architecture

1. Consumer: REST API, SDK, CLI, and agent integrations.

2. Edge: TLS termination, bounded request handling, rate limiting, request identity, and tracing.

3. Control Plane: authentication, authorization, tenant/project scope, policy compilation, quota reservation, template resolution, scheduling, idempotency, durable execution state, and transactional admission.

4. Durable dispatch: transactional outbox or a database-backed queue. Dispatch must tolerate retries and duplicate delivery.

5. Capability Registry: stores host and backend capability reports, supported controls, limits, provenance, observation time, expiry, health status, and verification state.

6. Node Agent / Orchestrator: reports host capabilities, accepts authenticated jobs, maintains authority leases, manages node lifecycle, and reconciles observed host state.

7. Execution Supervisor: validates effective policy and current authority, constructs an allowlisted backend configuration, starts and monitors execution, enforces timeout and cancellation, measures usage, and performs cleanup.

8. Isolation adapters: candidate mechanisms include Linux namespaces, cgroups and seccomp, gVisor, and Firecracker/KVM. These mechanisms are not interchangeable security guarantees.

9. Runtime adapters: language-specific components that execute workloads inside an approved isolation boundary. Runtime adapters must not receive host-level authority.

10. Guest Agent, when required: exposes narrowly scoped process and filesystem operations inside the guest. It is not authoritative for host isolation, resource enforcement, or final cleanup.

11. Evidence Engine: collects, validates, correlates, and reports provenance-bearing evidence for configured, applied, and tested controls.

12. Usage and Settlement: separately records reservations, measurements, usage events, and commercial settlement decisions.

## 5. Authority and trust boundaries

### 5.1 Authority separation

The Control Plane expresses desired state and authorizes work.

The Node Agent and Execution Supervisor perform host-side operations within a bounded and authenticated authority.

The isolation backend contains the untrusted workload.

Runtime adapters execute language-specific instructions but cannot grant themselves additional host privileges.

The Guest Agent, when present, provides a limited management interface inside the guest. It must not be the security authority for host-side resource enforcement, network boundaries, or termination.

The Evidence Engine evaluates evidence but cannot convert missing or untrusted evidence into a successful enforcement claim.

### 5.2 Host-side security authority

The host-side enforcement boundary is responsible for:

- Applying mandatory resource limits.
- Applying network restrictions.
- Restricting filesystem and device access.
- Enforcing execution timeout and termination.
- Validating execution authority and fencing generation.
- Confirming resource ownership and release.
- Reporting observed state and evidence.

A guest process, runtime adapter, or Guest Agent must not be trusted to enforce these host-side controls.

### 5.3 Control Plane limitations

The API and Control Plane must never execute untrusted source code in their own process.

Control Plane compromise must not automatically grant arbitrary host execution authority. Node operations must be authenticated, scoped, validated, and bounded.

Internal messages must use versioned, language-neutral contracts rather than language-specific objects or implicit runtime serialization.

## 6. Independent state domains

The system must maintain four independent state domains. They must not be collapsed into one execution status field.

### 6.1 Execution outcome

Represents the result of the workload:

- "UNDECIDED"
- "SUCCEEDED"
- "FAILED"
- "TIMED_OUT"
- "CANCELLED"

The outcome must not be inferred merely from the API request, guest response, or Control Plane timeout.

A final outcome requires evidence that the workload execution boundary has stopped or that the outcome can otherwise be established under a documented rule.

### 6.2 Execution lifecycle

Represents the operational lifecycle:

- "ADMITTING"
- "PROVISIONING"
- "INITIALIZING"
- "VERIFYING"
- "READY"
- "RUNNING"
- "STOPPING"
- "CLEANUP_PENDING"
- "CLOSED"

"CLOSED" means the execution lifecycle has completed according to its cleanup requirements. It is not interchangeable with a successful workload outcome.

### 6.3 Resource ownership

Represents ownership and release of individual resources or an explicitly defined resource set:

- "UNALLOCATED"
- "RESERVED"
- "ALLOCATED"
- "ACTIVE"
- "RELEASING"
- "RELEASED"
- "UNKNOWN"
- "QUARANTINED"

Resource records must identify the relevant resource, owner, execution attempt, node, and last verified observation.

A single global cleanup signal must not automatically mark every resource released.

Unknown ownership is not released ownership. Uncertain resources must remain visible and may require quarantine.

### 6.4 Evidence status

Represents the collection and validation state of evidence:

- "NOT_STARTED"
- "COLLECTING"
- "VALIDATING"
- "COMPLETE"
- "PARTIAL"
- "INVALID"
- "UNAVAILABLE"

"COMPLETE" means the required evidence collection and validation process completed. It does not mean every control passed.

Individual controls must retain their own result and evidence level.

### 6.5 Cross-domain invariants

- "SUCCEEDED" does not imply lifecycle "CLOSED".
- "CANCELLED" does not imply resources "RELEASED".
- "CLEANUP_PENDING" is not equivalent to "CLOSED".
- "UNKNOWN" is not equivalent to "RELEASED".
- "COMPLETE" evidence does not imply every control passed.
- Execution outcome, lifecycle, resource ownership, and evidence status must be independently queryable.
- State transitions must be validated and recorded with provenance.

Detailed transition rules belong in the Execution Contract and Failure Recovery Contract.

## 7. Admission, idempotency, and durable dispatch

Admission must avoid partial reservation, duplicate execution, and
ambiguous dispatch. The following rules apply to every create-execution
operation.

### 7.1 Idempotency identity and request equivalence

Every create-execution request must carry an idempotency key.

The idempotency scope is the tuple:

- Tenant ID.
- Project ID.
- Operation identity, including the API operation or endpoint version.

The key is unique within that scope. It is not globally unique and is
not scoped only to an API key. Authentication and authorization must
still be evaluated for every request and retry.

The service must validate caller-controlled inputs before
evaluating request identity. It must derive the idempotency scope and
key, then look up the durable idempotency record before selecting a
canonicalization version.

If a durable record exists, the service must canonicalize the validated
inputs using the exact canonicalization version stored in that original
record. It must evaluate the retry against that record and must never
compare hashes produced by different canonicalization versions.

If no durable record exists, the service must use the currently
designated canonicalization version. It must persist the canonical
request hash and version with the new idempotency record.

If another request wins the same idempotency key during concurrent
admission, the losing request must roll back its admission transaction,
load the winner's durable record, and evaluate its request using the
winner's recorded canonicalization version. It must not compare hashes
produced by different versions.

Every canonicalization version required by a retained idempotency
record must remain available for the record's entire retention period.
If the required version is unavailable, the retry must fail explicitly
without creating a new admission, execution, attempt, or reservation.

The following behavior is mandatory:

- Same scope, same key, and same canonical request: return or identify
  the original admission result and execution. Do not create another
  execution or reservation.
- Same scope and same key but a different canonical request: reject
  with an idempotency conflict. Do not mutate or replace the original
  record.
- Concurrent requests using the same scope and key: serialize or
  arbitrate through a durable uniqueness/CAS mechanism so at most one
  request creates the admission result.
- A retry after an ambiguous client response must resolve the durable
  idempotency record. It must not assume that a lost response means
  the original transaction failed.

A successful retry must refer to the original execution identity,
attempt identity, and effective policy digest. It must not silently
create a new attempt or re-resolve the original request under a newer
policy. A new workload request requires a new idempotency key.

Idempotency records must remain durable for a documented retention
period. The exact retention period, key format, and maximum key length
are open decisions and must be finalized before public API release.
The service must not silently treat an expired or unavailable record
as proof that no prior execution exists.

### 7.2 Atomic admission transaction

Where PostgreSQL or an equivalent transactional database is used,
one admission transaction must atomically persist:

- The idempotency record, scope, canonical request hash, and
  canonicalization version.
- The execution record and its stable execution identity.
- Tenant and project association.
- Quota reservation and any capacity reservation recorded in the
  same internal ledger, including stable reservation operation identity.
- Durable intent and stable operation identity for any external capacity
  reservation or resource allocation. The external effect is not part of
  the database transaction unless the provider explicitly participates
  in that same transactional boundary.
- The effective policy reference or immutable policy digest.
- The transactional outbox event, with a stable event identity.

The transaction must either commit all required admission records or
commit none of them. Uniqueness constraints or an equivalent
serialization mechanism must arbitrate concurrent use of the same
idempotency scope and key.

Atomicity applies only to records committed within this same durable
transactional boundary. This includes internal quota and capacity-ledger
entries, but does not imply that an external node, provider, VM, network,
disk, or other resource has been allocated.

External capacity reservation and resource allocation must occur through
durable, idempotent operations with stable operation identities and
explicit state transitions. Their outcomes must be reconciled against
independent observations. Compensation, when required, is a separate
durable operation and must not be inferred from database rollback.

A transaction failure before commit must not leave a partial admission,
reservation, or dispatch intent. If the database connection is lost
while the commit result is unknown, the service must resolve the result
using the idempotency scope and key before attempting any new admission.

### 7.3 Durable dispatch and duplicate delivery

Dispatch occurs only after the admission transaction commits. The
dispatcher must read committed outbox events and may deliver them more
than once.

The system must not claim exactly-once delivery or exactly-once
execution. It must instead provide:

- At-least-once dispatch.
- Stable event and operation identities across redelivery.
- Durable deduplication at each receiving boundary.
- Idempotent processing of repeated operations.
- Attempt identity and fencing.
- Durable state transitions and reconciliation of uncertain outcomes.

A receiver must durably recognize an event or operation already
applied, in progress, rejected, or superseded. Repeated delivery must
return or expose the recorded result; it must not create a second
active workload or repeat a non-idempotent side effect.

A new execution attempt is not an implicit consequence of redelivery.
Any new attempt must be explicitly authorized, durably recorded, and
bound to the applicable fencing generation.

### 7.4 Reservation and usage ledger

Quota reservation, internal capacity-ledger reservation, external
capacity reservation, resource allocation, release, usage measurement,
and settlement are distinct facts and operations.

Internal quota and capacity-ledger changes may participate in the
admission database transaction when they share its transactional
boundary. An external capacity reservation or resource allocation is
not atomically committed by that database transaction unless the
external provider explicitly supports the same transaction.

Every reservation, allocation, and release operation must use a stable
operation identity and have a durable outcome. Repeated operations with
the same identity must return or recognize the original result without
applying the effect twice. A release must reference the exact reservation
or resource it releases.

External operations require explicit state transitions and reconciliation
against independent host or provider observations. Compensation is a
separate idempotent operation. Reservation is not proof of allocation or
actual resource consumption. Dispatch redelivery is not a new usage
event. Usage measurement and settlement require their own attributable
evidence and idempotent ledger identities.

### 7.5 Crash and recovery guarantees

- Crash before admission transaction commit: no admission records,
  reservation, or outbox event from that transaction may be visible
  as committed.
- Crash after commit but before dispatch: the committed outbox event
  remains eligible for dispatch after recovery.
- Crash after dispatch but before acknowledgement: redelivery is
  allowed and must be deduplicated by the receiving boundary.
- Client response lost after commit: retry resolves the original
  idempotency record and returns the original admission result.
- Uncertain node-side outcome: reconcile using durable operation
  identity, attempt identity, fencing, and observed state. Do not
  infer that an operation failed merely because its acknowledgement
  was lost.

The system must preserve sufficient evidence to explain whether an
admission, reservation, dispatch, or node operation committed and
whether a repeated request reused the original result.

## 8. Authority leases and fencing

A lease is a time-bounded authority grant, not merely a heartbeat.

Every execution attempt must have a monotonically increasing fencing generation.

Every privileged host operation must carry and validate, at minimum:

- Execution ID.
- Attempt ID.
- Fencing generation.
- Operation ID.
- Effective policy digest.
- Authorized node identity.
- Lease identity or equivalent authority proof.

The host-side enforcement boundary must reject stale generations and unauthorized operations.

### 8.1 Lease expiry

A node must fail closed when it can no longer establish valid authority.

Lease validity must use an explicitly defined time source and bounded clock assumptions. Local lease expiry must not depend solely on an untrusted guest clock.

The implementation must document clock drift assumptions, lease duration, renewal behavior, and the maximum period during which authority may remain valid without renewal.

### 8.2 Reassignment

A new node must not receive authority for an execution merely because the database lease expired.

Before reassignment, the previous owner must be fenced or the previous execution boundary must be independently confirmed stopped.

If the old owner is unreachable and termination cannot be confirmed, the resource must be treated as uncertain and quarantined. The system must not risk concurrent execution by silently assigning a second owner.

A database generation update alone is insufficient if an isolated old node can continue operating without learning the new generation.

### 8.3 Normative fencing authority protocol

The following rules are mandatory for every execution attempt. A database
lease record, heartbeat, or Control Plane assertion alone is not proof that
a previous host has stopped executing.

### Authority issuance

The authoritative generation for an execution must increase monotonically.
Generation allocation and ownership transition must be serialized by a
strongly consistent authority store using an atomic transaction or
compare-and-swap operation.

At most one generation may be current for an execution. A generation must
never be reused, decremented, or inferred from a wall-clock timestamp.

An authority lease must be authenticated and integrity-protected. It must
bind at least:

- Execution ID and attempt ID.
- Tenant and project identity.
- Authorized node identity.
- Fencing generation.
- Effective policy digest.
- Lease ID and permitted operation set.
- Issuance identity and bounded expiry.
- Lease schema/version.

A lease must not grant operations outside its explicit scope. A new attempt
must not inherit authority from an earlier attempt.

### Host-side validation

Before every privileged host operation, the Execution Supervisor must
validate the authenticated lease, node identity, execution and attempt
identity, policy digest, permitted operation, generation, and local lease
validity.

The host must durably retain the highest generation it has accepted for
the relevant execution. Lower generations must be rejected. Duplicate
operation IDs must be handled idempotently and must not repeat a completed
side effect.

A host-local generation record does not, by itself, reveal a newer
generation issued while that host is partitioned. Therefore it must not be
treated as sufficient protection against a disconnected stale owner.

### Lease time and reboot

Lease validity after receipt must be bounded using a local monotonic clock.
The implementation must define a maximum lease duration, renewal protocol,
clock-drift safety margin, and maximum authority interval without renewal.

Wall-clock rollback must not extend a lease. A reboot, loss of monotonic
clock continuity, or uncertainty about the lease deadline invalidates the
old local lease. The host must not restore privileged authority from a
persisted wall-clock expiry alone.

Renewal must prove that the lease generation remains current.
Failure to renew a workload lease before its locally enforced deadline
must stop acceptance of new workload operations and trigger safe
termination of the execution boundary. Failure to renew a host-control
lease must stop acceptance of external privileged host-control operations
when its locally enforced deadline is reached. These lease lifecycles are
independent. The non-delegable local safety mechanism may still initiate
bounded termination under the applicable safety policy, but must not
claim cleanup or resource release without independent evidence.

### Reassignment and external fencing

A Control Plane generation increment does not prove that an isolated old
host received the update or stopped running the workload.

Reassignment is permitted only after the previous execution boundary has
been independently confirmed stopped, or after an effective external
fencing mechanism has prevented the old owner from continuing to use the
relevant execution resources.

Where a bounded lease expires but independent stop evidence is unavailable,
the system must retain the execution and affected resources in an uncertain
or QUARANTINED state. It must not start a replacement owner merely because
the database lease expired.

If the backend supports fencing at a downstream resource boundary, such as
storage or network ownership, that boundary must validate the fencing
generation as well. Unsupported downstream fencing must be recorded as a
limitation, not assumed.

### Failure behavior

If authority cannot be authenticated, scoped, validated, or proven current,
the host must fail closed. It must reject the requested privileged operation,
preserve audit evidence, and follow the bounded termination and quarantine
rules. It must not silently extend authority or downgrade to heartbeat-only
ownership.

These rules define the contract; they do not claim that any implementation
or host currently satisfies it.

### 8.4 Separate workload and host-control authority

Workload authority and host-control authority are separate authority
domains. They must use distinct lease identities, permitted-operation
sets, issuance decisions, renewal decisions, expiry enforcement, and
revocation state. A workload lease must never implicitly grant
host-control operations, and a host-control lease must never grant
workload execution authority.

A host-control lease is a narrowly scoped, authenticated, and
integrity-protected authority grant. It must bind at least:

- Execution ID and attempt ID.
- Tenant and project identity.
- Exact authorized node and host identity.
- The current fencing generation for that execution attempt.
- Effective policy digest and host-control policy version.
- Host-control lease ID, issuer identity, schema/version, and expiry.
- Exact resource identities and ownership scope.
- An explicit allowlist of permitted host-control operations.

The host-control allowlist is limited to operations necessary to:
contain or isolate the existing execution boundary; terminate that
boundary and its descendants; collect termination and host-side
evidence; inspect resources belonging to that exact execution attempt;
and release those specifically owned resources after the required
termination and ownership checks.

A host-control lease must explicitly deny workload creation, workload
start, restart, resume, fork, guest-code execution, creation of a new
execution attempt, ownership transfer, policy expansion, and allocation
of new workload resources. Cleanup must not be used as a path to acquire
broader host privileges or resources.

Host-control issuance must be an explicit authority decision. It must
bind to the same execution attempt and current fencing generation as
the workload being contained. A host-control lease must not be inherited
by another attempt, node, tenant, project, or execution.

Workload lease expiry or revocation must reject further workload
operations. It must not, by itself, revoke an otherwise valid
host-control lease for the same execution attempt. This separation
allows the Supervisor to contain, terminate, gather evidence, and clean
up an execution after workload authority has been revoked.

Host-control renewal is independent of workload renewal. A heartbeat,
guest report, or workload lease renewal must not renew host-control
authority. Renewal requires an authoritative decision confirming the
same execution, attempt, node, current fencing generation, exact
resource scope, and continuing cleanup need. Renewal must arrive before
the locally enforced host-control deadline.

If the authority store or revocation service is unavailable, the host
must not issue or renew a host-control lease. An already issued lease
remains valid only until its locally enforced monotonic deadline and
only within its original scope. Wall-clock rollback, reboot, or loss of
monotonic-clock continuity must not extend or restore that authority.

The host must reject external privileged host-control operations after
host-control expiry, revocation, invalidation, or scope uncertainty.
This does not disable the host's non-delegable local safety mechanism
for denying new workload activity and initiating bounded termination
when required by local safety policy. That mechanism must not create,
start, resume, transfer, or allocate workloads, and must not claim
resource release without independent release evidence.

If host-control authority expires or becomes uncertain before cleanup
is verified, cleanup remains pending and affected resources remain
UNKNOWN or QUARANTINED. No authority transition or lease expiry alone
proves termination, release, or safe reassignment.

Every host-control operation must be authenticated, checked against
the exact lease scope and current fencing rules, assigned a stable
operation ID, idempotent across retries, and auditable. A stale owner
must not use an old host-control lease after a generation or ownership
transition. If a partition prevents the old host from learning of a
new generation, bounded local expiry and the independent fencing
requirements in this section remain mandatory.

These requirements define separate authority contracts. They do not
claim that any implementation currently enforces them.

## 9. Capability Registry and scheduling

A backend is eligible only when the target host has valid capability evidence for every mandatory control required by the effective policy.

The Capability Registry must include, where applicable:

- Host identity and profile.
- Kernel and operating system version.
- Backend and relevant component versions.
- Hardware and virtualization capabilities.
- Supported isolation controls.
- Supported resource controls and limits.
- Network and storage capabilities.
- Provenance of the capability report.
- Observation time and expiry.
- Node health and quarantine state.
- Relevant integrity metadata.
- Test and verification references.

A capability report must be a versioned, attributable record bound
to the exact host and backend configuration that was observed. It must
include, where applicable:

- Stable report ID, schema version, and monotonic report sequence or
  generation for the reporting node.
- Verified node and host identity.
- Host profile, kernel and operating system versions, backend identity,
  backend version, and relevant enforcement configuration.
- Collector identity, collection method, provenance, and integrity
  protection.
- Observation time, bounded validity period, and explicit expiry.
- Health state, quarantine state, and any revocation or invalidation reason.
- Supported controls, resource limits, verification references, and
  known limitations.

A capability report must not remain valid indefinitely. Its validity
must be evaluated against a defined trusted time source and an explicit
maximum age. Missing, uncertain, or contradictory time information
must not extend validity.

The scheduler must reject expired, revoked, incomplete, contradictory,
unverifiable, or unhealthy capability records for mandatory controls.
A signed report can establish report origin and integrity. It does not
by itself prove that the reported host is secure or that a control works.

Capability eligibility must be checked at each of these boundaries:

1. When the scheduler selects a node.
2. Immediately before dispatch is authorized.
3. By the host-side Execution Supervisor before the workload starts.

The dispatch and start checks must confirm that the report still refers
to the same verified node, host profile, backend configuration, and
mandatory controls. A node change requires capability validation against
the newly selected node; capability evidence must not be transferred
from the previous node.

A material change to host identity, kernel, backend version,
enforcement configuration, mandatory-control health, or quarantine
state must invalidate or revoke the affected capability report until
a fresh verification is completed. Revocation and invalidation must be
observable by the scheduler and host-side enforcement boundary.

If capability validity cannot be established at dispatch or start, the
workload must not start. The system must reject, defer, or safely
reconcile the execution without silently downgrading a mandatory control.

The scheduler must never silently downgrade to a weaker backend or
omit a mandatory control.

If no eligible host exists, the execution must be rejected or remain
in a documented non-running state. It must not start under an unapproved
fallback.

## 10. Runtime and isolation adapter contracts

Runtime adapters and isolation adapters are separate abstractions.

### 10.1 Runtime adapter

A runtime adapter defines:

- Runtime identity and version.
- Immutable runtime artifact digest.
- Supported workload format.
- Input and output contract.
- Startup and readiness behavior.
- Exit and error mapping.
- Runtime-specific resource requirements.
- Runtime-specific evidence requirements.

A runtime adapter must not define or weaken host isolation policy.

### 10.2 Isolation adapter

An isolation adapter defines:

- Host compatibility requirements.
- Isolation boundary.
- Supported enforcement controls.
- Resource control mechanisms.
- Network boundary mechanisms.
- Lifecycle and termination operations.
- Cleanup and reconciliation behavior.
- Evidence sources and limitations.

An adapter must report unsupported controls explicitly.

No adapter may claim a security property solely because another backend provides it.

### 10.3 Compatibility

The scheduler must validate compatibility between:

- Effective policy.
- Host profile.
- Isolation adapter.
- Runtime adapter.
- Runtime artifact digest.

Unsupported combinations must be rejected before workload execution.

## 11. Guest Agent and filesystem confinement

A Guest Agent is an optional guest-side management component. It must not be a prerequisite for host-side termination or cleanup.

Guest Agent operations must be:

- Authenticated.
- Scoped to the execution and attempt.
- Bounded by operation and resource limits.
- Idempotent where retries are possible.
- Auditable.
- Revocable.

Filesystem operations must prevent path traversal, symlink escape, and time-of-check/time-of-use races.

Filesystem confinement is a mandatory host-enforced security control. Each
workload must be confined to its explicitly authorized filesystem root and
mount view. A workload must not access paths outside that boundary through
relative traversal, absolute paths, symbolic links, magic links, or
time-of-check/time-of-use races.

Path resolution must be anchored to a trusted root directory file descriptor.
On Linux, implementations MUST use `openat2` with at least
`RESOLVE_BENEATH`, `RESOLVE_NO_SYMLINKS`, and
`RESOLVE_NO_MAGICLINKS`, together with appropriate descriptor and flag
handling. `RESOLVE_NO_XDEV` is additionally required only when the effective
policy prohibits crossing mount points.

Where `openat2` is unavailable, an implementation may use a descriptor-relative,
component-by-component resolution mechanism with no-follow semantics, such as
`openat` with `O_NOFOLLOW`, only if it can demonstrate equivalent confinement
and race resistance. String-prefix validation, canonicalization followed by
ordinary path access, or a check-then-open sequence is not an equivalent
mechanism.

If the backend cannot establish or verify equivalent confinement, workload
creation or start must fail closed. The implementation must not silently
weaken filesystem isolation.

When the effective policy authorizes multiple roots or internal bind-mounts,
each authorized root must be opened as a separate trusted directory file
descriptor. Path resolution must remain confined to the union of those
descriptors under the same RESOLVE_* (or equivalent) constraints. An
authorized internal bind-mount does not relax RESOLVE_NO_XDEV for paths
outside the authorized set.

The host Supervisor must retain independent control over execution termination, resource limits, and cleanup if the Guest Agent hangs, crashes, or becomes compromised.

## 12. Security invariants

- No execution before all mandatory controls are applied and checked.
- No silent fallback to a weaker backend.
- Network is denied by default unless a specific policy permits it.
- No ambient host secrets or unnecessary host mounts.
- Default mount view contains no host paths and no device nodes. `/proc`
  and `/sys` (or backend equivalents) are absent unless the effective
  policy explicitly grants a restricted view. Every mount is read-only
  unless listed in the policy's writable-volume allowlist. Writable
  volumes must be identified by stable policy identity, size ceiling,
  and backend-specific binding. Caller-supplied raw host paths are
  rejected.
- Host-side resource controls remain authoritative.
- Runtime images and templates are selected by the server and pinned by immutable digest.
- Tenant identity is bound to every execution and management operation.
- Privileged operations require current authority and valid fencing.
- Stale owners cannot continue authorized operations.
- Cancellation covers the complete execution boundary and descendants.
  Stop evidence must include an independently sourced observation that
  the boundary (and required descendant set) is absent or confirmed
  stopped. A termination request acknowledgement alone is insufficient.
- Guest Agent failure cannot prevent host-side cleanup.
- Cleanup is not complete until relevant resources are individually verified released.
- Uncertain resources remain visible and may be quarantined.
- Evidence claims cannot exceed the measurement source and verification method.
- Reservation, measurement, and commercial settlement remain separate.
- Unsupported mandatory controls cause rejection, not silent degradation.

## 13. MVP boundary

The initial MVP must use:

- One approved host profile.
- One isolation backend.
- One runtime adapter, initially Python.
- One bounded workload shape.
- One explicit network policy, initially deny-by-default.
- One defined resource policy profile.
- One documented execution lifecycle.
- One evidence collection and validation path.

The first MVP must not enable warm pools, snapshots, pause/resume, or fork.

A backend becomes eligible only after host compatibility, mandatory enforcement, failure behavior, and cleanup are demonstrated on the actual target host.

The MVP must remain language-neutral even though only one runtime is initially supported.

## 14. Usage, measurement, and settlement

Resource reservation, resource measurement, and commercial settlement are separate records and decisions.

The platform must never fabricate missing usage measurements.

Missing or invalid measurements must be represented explicitly, with their provenance and limitations.

The commercial handling of missing measurements—such as waiver, capped charge, estimate, or no-charge treatment—remains an open product and billing decision. It must be documented before paid pilot billing.

Usage records must be idempotent and attributable to an execution attempt and tenant.

## 15. Failure and recovery responsibilities

The architecture must support:

- Control Plane restart.
- Database interruption.
- Duplicate dispatch.
- Node Agent restart.
- Node unavailability.
- Isolation backend crash.
- Guest Agent failure.
- Workload ignoring graceful termination.
- Network partition and lease expiry.
- Storage exhaustion.
- Cleanup failure.
- Evidence collection failure.

The Node Agent and Supervisor must reconcile observed host resources with durable desired state.

Database state alone is not proof that a host resource exists or has been released.

Uncertain ownership or cleanup must remain visible and must not be reported as successful release.

Detailed recovery procedures and failure transitions belong in the Failure Recovery Contract.

## 16. Operational and security boundaries

The system must distinguish development, feasibility, pilot, and production environments.

A development host is not automatically an eligible production execution host.

Host eligibility requires explicit compatibility and enforcement evidence.

The initial pilot must use bounded capacity, explicit workload restrictions, and an operational kill switch capable of stopping new admission.

Warm pools and snapshot-derived resources remain disabled until separate sanitization, tenant separation, lifecycle, and recovery contracts pass their acceptance tests.

## 17. Decisions still open

- Initial backend and host requirements.
- Control Plane and Supervisor implementation languages.
- Initial isolation backend selection.
- Guest Agent protocol and authentication.
- Runtime version and image lifecycle.
- Queue and persistence implementation.
- Resource defaults and quotas.
- Lease duration, clock assumptions, and fencing implementation details.
- Capability report authentication and expiry policy.
- Per-resource ownership representation.
- Usage measurement and missing-measurement settlement policy.
- Evidence signing and any external attestation trust root.
- Data retention and deletion policy.
- Paid pilot service limits and pricing.

Open decisions must not be treated as approved implementation choices.

## 18. Acceptance gates

Architecture approval is not a security pass.

Before public or paid untrusted workloads are accepted, tests must demonstrate the following on the actual target host and selected backend:

1. Host compatibility and backend capability validation.
2. Mandatory control application before execution.
3. Network denial and permitted-network enforcement.
4. Resource enforcement for CPU, memory, process count, and execution time.
5. Filesystem and tenant separation.
6. Runtime artifact and policy digest integrity.
7. Duplicate dispatch and idempotent operation behavior.
8. Stale-owner rejection and fencing under lease expiry and partition scenarios.
9. Timeout, cancellation, and descendant termination.
10. Guest Agent failure without loss of host-side cleanup authority.
11. Per-resource cleanup and reconciliation.
12. Recovery after Node Agent, backend, and Control Plane failures.
13. Evidence provenance, validation, and explicit reporting of missing evidence.
14. Usage reservation, measurement, and settlement consistency.

Each acceptance test must identify the invariant it validates, the test conditions, expected result, observed result, and evidence artifact.

Unsupported or untested host/backend combinations must be marked "NOT_TESTED" or "BLOCKED", not "PASS".

No architecture document, test plan, or signed application log alone constitutes proof of production security.
