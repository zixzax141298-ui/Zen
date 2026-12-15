# ZEN Sandbox Architecture

Status: Draft 0.2 — Architecture contract proposal, not implementation evidence
Product principle: Controlled Possibility. Verifiable Execution.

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

Admission must avoid partial reservation and ambiguous dispatch.

Where PostgreSQL or an equivalent transactional database is used, one admission transaction must atomically persist:

- The idempotency record and request identity.
- The execution record.
- Tenant and project association.
- Quota and capacity reservation.
- The effective policy reference or immutable policy digest.
- The transactional outbox event.

The transaction must either commit all required admission records or commit none of them.

Dispatch occurs after the transaction commits. The dispatcher may deliver events more than once.

The system must not claim exactly-once delivery or exactly-once execution.

Instead, it must use:

- At-least-once dispatch.
- Stable operation identities.
- Idempotent processing.
- Attempt identity and fencing.
- Durable state transitions.
- Reconciliation of uncertain outcomes.

Node-side operations must reject duplicate operations that have already been applied or superseded, while preserving enough evidence to explain the result.

Quota reservation and release must use idempotent ledger events.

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

A capability report must not remain valid indefinitely.

The scheduler must reject expired, incomplete, contradictory, or unhealthy capability records for mandatory controls.

A signed report can establish report origin and integrity. It does not by itself prove that the reported host is secure or that a control works correctly.

The scheduler must never silently downgrade to a weaker backend or omit a mandatory control.

If no eligible host exists, the execution must be rejected or remain in a documented non-running state. It must not start under an unapproved fallback.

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

Implementations should use descriptor-relative path resolution and no-follow/beneath semantics, such as "openat2" with appropriate resolution restrictions where available, or an equivalent mechanism.

Path validation based only on string prefix checks is insufficient.

The host Supervisor must retain independent control over execution termination, resource limits, and cleanup if the Guest Agent hangs, crashes, or becomes compromised.

## 12. Security invariants

- No execution before all mandatory controls are applied and checked.
- No silent fallback to a weaker backend.
- Network is denied by default unless a specific policy permits it.
- No ambient host secrets or unnecessary host mounts.
- Host-side resource controls remain authoritative.
- Runtime images and templates are selected by the server and pinned by immutable digest.
- Tenant identity is bound to every execution and management operation.
- Privileged operations require current authority and valid fencing.
- Stale owners cannot continue authorized operations.
- Cancellation covers the complete execution boundary and descendants.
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
