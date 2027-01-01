# PR1 — ZEN Sandbox Workload Execution Contract

**Status:** Architecture proposal
**Scope:** Documentation only
**Implementation status:** NOT IMPLEMENTED
**Enforcement status:** NOT PROVEN

## 1. Objective

Define a stable, explicit contract for workloads accepted by ZEN Sandbox.

The contract establishes the boundary between workload identity, artifact
validation, runtime preparation, sandbox policy, execution, cleanup, and
execution evidence.

This document does not implement or claim production workload execution.

## 2. Design Principles

1. Fail closed whenever validation or security evidence is incomplete.
2. Workload input must never weaken the active SandboxPolicy.
3. Artifact identity must be cryptographically verifiable.
4. Executable runtime material must be separated from writable workspace data.
5. Network access is disabled by default.
6. Security claims require independently observable enforcement evidence.
7. Mocks and configuration inspection are supplementary, not enforcement proof.
8. Existing public APIs must not be broken by this contract proposal.

## 3. Existing Architecture Baseline

The current low-level SandboxRequest contains:

- argv: tuple of arguments
- cwd: working directory
- environment: environment mapping
- stdin: byte input

SandboxPolicy currently defines:

- workspace_root
- timeout_seconds
- max_memory_bytes
- max_cpu_seconds
- max_output_bytes
- max_stdin_bytes
- argument limits
- environment limits and allowlist
- network_enabled, which must remain false

SandboxRuntime validates requests and requires a CapabilityReport containing
all five required controls before execution.

The required controls are:

- process_isolation
- filesystem_isolation
- network_isolation
- resource_limits
- secret_isolation

The current GVisorBackend does not yet provide independently proven controls.
Its capability report must therefore remain fail-closed.

## 4. Validation Planes

The architecture separates three validation planes.

### 4.1 Program Validation

For ZEN source programs, the language pipeline may validate:

- lexical structure
- syntax and parsing
- semantic constraints
- AST integrity
- interpreter compatibility

This is a separate concern from accepting arbitrary workload artifacts.

### 4.2 Artifact and Runtime Validation

Before execution, the workload system must establish:

- artifact identity
- artifact digest
- runtime identity and version
- dependency closure
- entrypoint validity
- compatibility with the selected execution profile

A path alone is not a trusted artifact identity.

### 4.3 Sandbox Policy and Capability Validation

The sandbox must validate the requested workload against policy and independently
prove all five required isolation controls.

A configuration declaration, runsc version, Docker smoke test, or mock backend
does not independently prove ZEN backend enforcement.

## 5. Proposed Workload Contract

The following is a conceptual schema. It is not an implemented API or finalized
serialization format.

### 5.1 Identity

- schema_version: explicit contract version
- workload_id: stable workload identifier
- workload_type: declared workload category

### 5.2 Artifact

- artifact_ref: immutable artifact reference
- digest_algorithm: explicitly named digest algorithm
- digest: expected cryptographic digest
- manifest: declared files and dependencies

SHA-256 is a candidate digest algorithm. The exact canonicalization and manifest
rules must be specified before implementation.

### 5.3 Runtime

- runtime_id: trusted runtime identity
- runtime_version: explicit version
- runtime_digest: integrity reference
- dependencies: declared dependency closure

The contract must not assume that a native ZEN executable or compiler already
exists. Interpreter-managed ZEN workloads and external executables must be
separate, explicitly supported profiles.

### 5.4 Entrypoint

- executable_ref: trusted executable reference
- argv: argument array
- shell: prohibited

Execution must use an argument vector, not shell command interpolation.

### 5.5 Workspace

The contract must distinguish:

- read-only input data
- writable output data
- temporary runtime state
- trusted executable and runtime material

The current OCI builder mounts workspace data with noexec. This restriction must
not be removed merely to make execution work.

The executable delivery strategy remains an unresolved design requirement.
A trusted immutable runtime/rootfs or a separately controlled read-only
executable mount must be evaluated and verified.

### 5.6 Environment and Secrets

- Environment values must be explicitly allowlisted.
- Secret values must not be embedded in ordinary workload manifests.
- Secret references require a separately designed secure resolution mechanism.
- Host environment inheritance is prohibited.

### 5.7 Resource Policy

The workload may request resource limits, but it cannot increase or override
the limits imposed by SandboxPolicy.

The design must address:

- wall-clock timeout
- memory
- CPU consumption across descendants
- process count
- output size
- stdin size
- file size
- file descriptor limits

Actual enforcement must be demonstrated on a real supported backend.

### 5.8 Network

Network access remains disabled by default.

The current policy rejects network_enabled=true. This contract does not authorize
introducing network access or weakening that restriction.

## 6. Execution Lifecycle

Proposed lifecycle:

1. ACCEPT
2. VALIDATE_SCHEMA
3. VALIDATE_POLICY
4. RESOLVE_ARTIFACT
5. VERIFY_ARTIFACT_DIGEST
6. RESOLVE_TRUSTED_RUNTIME
7. PREPARE_WORKSPACE
8. PREPARE_SANDBOX
9. PROBE_CAPABILITIES
10. AUTHORIZE_EXECUTION
11. EXECUTE
12. COLLECT_OUTPUT
13. CLEANUP
14. RECORD_EVIDENCE

Any failed mandatory stage must prevent progression to execution or successful
completion.

Cleanup failures must be surfaced as security-relevant failures. A failed delete
operation does not prove that an already-running process has stopped.

## 7. Execution Evidence

A future execution record should distinguish:

- workload identity and digest
- runtime identity and digest
- policy identity
- backend identity
- capability evidence for each required control
- execution result
- timeout status
- bounded stdout and stderr
- cleanup result
- timestamps and lifecycle outcome

Evidence must distinguish configuration from observed enforcement.

ZIIF integration may later bind workload and execution evidence to deterministic
integrity records. Its schema and relationship to workload identity require a
separate design decision.

## 8. Known Engineering Gaps

### 8.1 Executable Delivery

The current workspace noexec mount conflicts with executing a workload directly
from that workspace. The minimal rootfs does not currently provide a complete
trusted runtime, executable, and dependency set.

This must be resolved without weakening workspace execution restrictions.

### 8.2 Real Backend Integration

The existing CI workflow demonstrates that gVisor can run a Docker workload on
the CI host. It does not demonstrate that ZEN's GVisorBackend executes a ZEN
workload inside gVisor.

### 8.3 Five-Control Enforcement

Independent real-backend tests are still required for:

- process isolation
- filesystem isolation
- network isolation
- resource limits
- secret isolation

Each control must have observable positive and negative test evidence.

### 8.4 Resource Enforcement

CPU limits must account for descendants and aggregate workload consumption.
Per-process limits alone are insufficient evidence of aggregate enforcement.

### 8.5 Cleanup

Cleanup errors must remain visible in the execution outcome. Reporting an error
does not itself prove that all workload processes have terminated.

## 9. Acceptance Criteria

- [ ] Contract schema and versioning rules are specified.
- [ ] Workload identity and artifact digest semantics are specified.
- [ ] Runtime identity and dependency closure are specified.
- [ ] Entrypoint uses an argument vector, never a shell string.
- [ ] Workspace input/output boundaries are explicit.
- [ ] Trusted executable delivery is designed without weakening noexec.
- [ ] Workload requests cannot weaken SandboxPolicy.
- [ ] Environment and secret boundaries are explicit.
- [ ] Resource enforcement includes descendant processes.
- [ ] All five controls require independent enforcement evidence.
- [ ] Output collection is bounded.
- [ ] Cleanup outcome is recorded and security-relevant failures are surfaced.
- [ ] Real integration tests exercise ZEN's backend with real runsc.
- [ ] No host fallback or unreviewed runtime fallback exists.

## 10. Non-Goals

This proposal does not:

- implement a workload schema or parser
- change SandboxRequest or SandboxPolicy
- change OCI configuration
- implement executable staging
- claim real gVisor enforcement by ZEN
- enable network access
- introduce host execution fallback
- integrate ZIIF implementation
- authorize merge or deployment

## 11. Proposed Follow-up Sequence

1. Review and approve the workload contract.
2. Design trusted artifact and runtime staging.
3. Implement a contract adapter without breaking existing APIs.
4. Integrate ZEN workload execution with real gVisor.
5. Prove all five isolation controls independently.
6. Record execution evidence and design ZIIF integration.
7. Extend toward multi-workload orchestration.

Each implementation stage requires its own tests and review.
