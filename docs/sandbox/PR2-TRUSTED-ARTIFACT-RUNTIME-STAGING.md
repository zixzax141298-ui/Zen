# PR2 — ZEN Trusted Artifact & Runtime Staging Design

**Status:** Architecture proposal
**Scope:** Documentation only
**Implementation status:** NOT IMPLEMENTED
**Staging enforcement:** NOT PROVEN
**Depends on:** PR1 — ZEN Sandbox Workload Execution Contract

## 1. Objective

Define a trust-oriented staging architecture for workload artifacts,
trusted executables, runtime components, and dependencies before they
are made available to ZEN Sandbox.

The design must resolve the executable-delivery gap identified in PR1
without weakening the existing workspace `noexec` restriction.

This proposal does not implement artifact acquisition, verification,
runtime installation, filesystem staging, or execution.

## 2. Design Principles

1. Fail closed when artifact identity or integrity cannot be established.
2. A pathname is a locator, not proof of artifact identity.
3. A digest proves byte equality against an expected digest; it does not
   independently prove publisher identity or authorization.
4. Runtime material must come from an explicitly trusted source.
5. Untrusted workload data must never modify trusted runtime material.
6. Staging must not weaken the active SandboxPolicy.
7. The writable workspace remains separate from executable runtime material.
8. No host executable fallback, runc fallback, or implicit runtime discovery
   is permitted for workload execution.
9. Network access remains disabled by default.
10. Every trust decision must have attributable evidence.
11. Temporary staging state must have bounded resource consumption.
12. Configuration and successful staging are not proof of runtime enforcement.

## 3. Existing Architecture Baseline

The current OCI builder:

- constructs OCI configuration without invoking runsc;
- configures the root filesystem as read-only;
- mounts the workspace read-write;
- applies `noexec`, `nosuid`, and `nodev` to the workspace mount;
- configures process arguments without shell interpolation;
- configures a memory resource limit;
- configures a per-process CPU rlimit.

The current implementation does not provide a complete trusted executable,
runtime, and dependency staging pipeline.

The current GVisorBackend prepares a minimal root filesystem and builds
an OCI bundle. Runtime presence and version are observations only.

The backend currently reports no independently proven isolation controls.
The SandboxRuntime must continue to reject execution when required controls
are missing.

This document does not change those behaviors.

## 4. Trust Model

### 4.1 Trust Domains

The design separates the following domains:

- TRUSTED_SOURCE: an explicitly authorized artifact or runtime source.
- TRUST_METADATA: authenticated metadata describing identity and authorization.
- VERIFIED_OBJECT: bytes whose digest matches the expected trusted digest.
- STAGING_AREA: isolated temporary preparation space.
- TRUSTED_RUNTIME: immutable executable and dependency material.
- WORKLOAD_INPUT: untrusted or workload-controlled input data.
- WORKSPACE_OUTPUT: writable workload output.
- SANDBOX_EXECUTION: material exposed to the selected isolation backend.

These names describe conceptual boundaries, not implemented components.

### 4.2 Trust Requirements

A workload manifest supplied by a caller is not itself a trust anchor.

A digest supplied by the same untrusted party as the artifact does not
establish publisher identity.

The expected digest or authenticated metadata must originate from an
independently authorized trust source.

The system must reject:

- unknown publishers or sources;
- missing trust metadata;
- unsupported digest algorithms;
- mismatched digests;
- revoked or unauthorized artifact identities, when revocation policy
  is part of the selected trust profile;
- ambiguous runtime identities;
- incomplete dependency closure;
- metadata that requests privileges beyond the active policy.

### 4.3 Hashing and Authentication

SHA-256 is the proposed baseline digest algorithm for artifact byte identity.

A digest comparison establishes that the bytes match the expected digest.
It does not establish who published those bytes.

Publisher authentication, authorization, signing-key lifecycle, and
revocation are separate trust functions that require an explicit design.

No signature format, key-management system, registry, or trust root is
declared implemented by this proposal.

## 5. Artifact Identity and Manifest

### 5.1 Proposed Artifact Descriptor

A future descriptor may contain:

- descriptor_version
- artifact_id
- artifact_type
- source_identity
- digest_algorithm
- artifact_digest
- manifest_digest
- declared_size
- file_manifest
- trust_reference
- compatibility_profile

This is a conceptual model, not a finalized serialization schema.

### 5.2 File Manifest

A future file manifest must define canonical rules for:

- normalized relative path;
- object type;
- content digest for regular files;
- declared size;
- executable permission where explicitly authorized;
- permitted ownership and mode metadata;
- dependency relationship;
- deterministic ordering and encoding.

The manifest must reject duplicate normalized paths and ambiguous path
representations.

Absolute paths, parent traversal, empty path components where ambiguous,
NUL bytes, and unsupported special filesystem objects must be rejected.

### 5.3 Canonicalization

Digest semantics must identify exactly which bytes and metadata are covered.

The design must distinguish:

- digest of the original archive or artifact bytes;
- digest of each regular file;
- digest of a canonical manifest;
- digest of the complete staged runtime identity.

These values are not interchangeable.

Canonicalization rules must be deterministic across supported platforms.
They must not depend on filesystem enumeration order or locale.

## 6. Safe Artifact Intake

### 6.1 Bounded Input

Artifact intake must define explicit limits for:

- total compressed input size;
- total expanded size;
- number of entries;
- individual file size;
- path length;
- directory depth;
- metadata size;
- dependency count;
- processing time.

All limits must be checked before unbounded allocation or extraction.

### 6.2 Archive and Path Safety

Archive extraction, if supported, must reject:

- absolute paths;
- `..` traversal;
- paths escaping the staging root after normalization;
- symlinks escaping the authorized root;
- hardlink targets outside the authorized root;
- device nodes, sockets, and unsupported special files;
- duplicate paths after normalization;
- conflicting file and directory entries;
- unexpected ownership or privilege metadata.

The design must account for symlink substitution and time-of-check/time-of-use
races.

Path validation alone is insufficient if a later operation follows a
replaceable pathname.

### 6.3 Filesystem Operations

A future implementation should prefer descriptor-relative operations and
no-follow semantics where supported.

It must validate object type and identity after opening the object.

It must not silently fall back to unsafe pathname-based publication when
a required safe filesystem primitive is unavailable.

If the platform cannot provide the required guarantees, staging must fail
closed.

## 7. Verification Pipeline

The proposed verification order is:

1. ACCEPT_ARTIFACT_REFERENCE
2. VALIDATE_DESCRIPTOR
3. VALIDATE_TRUST_SOURCE
4. AUTHENTICATE_TRUST_METADATA
5. CHECK_ARTIFACT_BOUNDS
6. ACQUIRE_ARTIFACT
7. VERIFY_ARTIFACT_DIGEST
8. VALIDATE_MANIFEST
9. VERIFY_FILE_CONTENTS
10. VALIDATE_PATHS_AND_TYPES
11. VALIDATE_RUNTIME_COMPATIBILITY
12. AUTHORIZE_STAGING

Each stage must produce a distinguishable outcome.

A failure in any mandatory stage must prevent publication into the trusted
runtime area.

A successful digest check must not be recorded as publisher authentication
unless authentication was independently performed.

## 8. Runtime Identity and Dependency Closure

### 8.1 Runtime Descriptor

A future runtime descriptor may include:

- runtime_id
- runtime_version
- runtime_digest
- runtime_profile
- architecture
- operating_system_abi
- entrypoint_identity
- dependency_manifest_digest
- trust_reference

Runtime identity must not be inferred from a filename or executable path alone.

### 8.2 Dependency Closure

The runtime must declare its complete required dependency closure.

The design must address:

- direct dependencies;
- transitive dependencies;
- dynamic libraries;
- interpreter modules;
- runtime data files;
- ABI compatibility;
- architecture compatibility;
- dependency version conflicts.

Undeclared host dependencies must not be silently inherited.

The exact dependency discovery and resolution mechanism remains a design
decision.

### 8.3 ZEN Execution Profiles

The design must distinguish at least:

- interpreter-managed ZEN workload;
- externally executable workload, when explicitly supported.

The existence of a native ZEN executable or compiler must not be assumed.

Each profile requires an explicit runtime identity, entrypoint contract,
dependency model, and compatibility rules.

## 9. Staging Architecture

### 9.1 Separation of Material

The proposed staging layout separates:

- immutable trusted runtime material;
- immutable verified workload executable material;
- read-only workload input;
- writable workload output;
- temporary staging state;
- OCI bundle and runtime state.

The exact directory names and host paths are implementation details
to be decided later.

No untrusted workload process may modify trusted runtime material.

### 9.2 Candidate Execution Layouts

Two candidate layouts require evaluation.

**Option A — Immutable Runtime in Rootfs**

Trusted executables, interpreter, libraries, and runtime data are prepared
inside a verified root filesystem.

The OCI root filesystem remains read-only.

Advantages:
- one coherent runtime identity;
- fewer separately mounted executable surfaces;
- clear separation from writable workspace.

Open questions:
- rootfs construction and provenance;
- reproducibility;
- runtime update and replacement;
- dependency closure;
- staging cost and size.

**Option B — Separate Read-Only Executable Mount**

Trusted executable and runtime material are staged separately and mounted
read-only at a controlled destination.

The workspace remains independently mounted with `noexec`.

Advantages:
- independent runtime lifecycle;
- potentially smaller runtime-specific staging units;
- explicit mount boundary.

Open questions:
- mount validation and ownership;
- executable mount policy;
- dependency path resolution;
- mount ordering and race resistance;
- whether the selected backend enforces the intended mount semantics.

Neither option is approved or implemented by this proposal.

### 9.3 Prohibited Shortcut

The workspace `noexec` restriction must not be removed merely to make
the current entrypoint executable.

Copying an unverified executable into the workspace and weakening mount
options is not an acceptable substitute for trusted staging.

Host PATH lookup, host interpreter fallback, and implicit execution outside
the selected sandbox are prohibited.

## 10. Publication and Immutability

A staged object must not become available as trusted runtime material until
all required verification stages have succeeded.

Publication must:

- avoid overwriting an existing trusted object;
- prevent partial objects from appearing as complete;
- use an atomic publication strategy where supported;
- bind publication to the verified object identity;
- avoid pathname substitution races;
- enforce ownership and permissions;
- preserve the verified digest as evidence.

If safe atomic publication cannot be established, staging must fail closed.

Immutability is a required property of the design, not a claim that a
read-only mount alone proves all host-side integrity properties.

## 11. OCI Integration Boundary

The future staging interface must provide the OCI builder with explicit,
verified references for:

- root filesystem;
- trusted executable/runtime material;
- read-only input data;
- writable output data;
- working directory;
- entrypoint and argument vector.

The OCI builder must not independently discover arbitrary executables
from the host.

It must not accept a workload-provided path as proof of trust.

The OCI builder remains a configuration builder; its output is not proof
that runsc enforces the requested properties.

No OCI configuration or backend code is changed by this proposal.

## 12. Resource and Secret Boundaries

Staging must have independent bounds for disk usage, expanded size,
file count, memory consumption, processing time, and temporary state.

Workload resource requests must never increase SandboxPolicy limits.

Secrets must not be embedded in artifact manifests or staged runtime images.

Secret references require a separately designed secure resolution mechanism.
Host environment inheritance remains prohibited.

Network access remains disabled by default. Artifact acquisition must not
silently introduce network access into workload execution.

## 13. Cleanup and Failure Handling

The lifecycle must account for:

- incomplete downloads or copies;
- digest mismatch;
- invalid manifest;
- path validation failure;
- dependency resolution failure;
- publication failure;
- interrupted staging;
- temporary directory cleanup failure;
- partially published objects;
- runtime startup failure.

Temporary staging material must be removed or retained under an explicit,
auditable quarantine policy.

Cleanup failure must be surfaced as security-relevant evidence.

A successful cleanup request is not proof that all underlying filesystem
objects or processes have been removed.

No cleanup failure may trigger host execution fallback.

## 14. Staging Evidence

A future staging record should distinguish:

- artifact reference;
- source identity;
- trust metadata identity;
- authentication result;
- expected digest;
- observed digest;
- manifest digest;
- runtime identity and digest;
- dependency closure identity;
- staging profile;
- staging destination identity;
- verification outcomes;
- publication outcome;
- cleanup outcome;
- timestamps and failure reason.

Evidence must distinguish OBSERVED, DERIVED, ASSUMED, UNKNOWN,
and NOT_TESTED facts.

A digest match must not be represented as proof of publisher identity.

ZIIF may later bind artifact and runtime identities to execution evidence.
That integration requires a separate schema and design review.

## 15. Security Invariants

The future implementation must preserve these invariants:

1. Unverified artifacts are never published as trusted runtime material.
2. A caller-supplied digest is not automatically a trust anchor.
3. Trusted runtime material is not writable by the workload.
4. Workspace remains `noexec`.
5. Runtime dependencies are explicit and bounded.
6. Path traversal and unsafe filesystem objects are rejected.
7. Partial publication is not treated as successful staging.
8. Missing verification capability blocks staging.
9. No host or alternate runtime fallback is allowed.
10. Network remains disabled unless a separately approved policy changes it.
11. Staging cannot weaken SandboxPolicy.
12. Configuration is not represented as enforcement proof.

## 16. Validation Strategy

Future tests must include:

- valid artifact with independently trusted expected digest;
- mismatched artifact digest;
- missing or unauthorized trust metadata;
- unsupported digest algorithm;
- malformed and duplicate manifest entries;
- absolute and traversal paths;
- symlink and hardlink escape attempts;
- special filesystem objects;
- archive expansion and file-count limits;
- file replacement during verification;
- dependency closure mismatch;
- runtime digest mismatch;
- incompatible architecture or ABI;
- interrupted staging;
- atomic publication collision;
- partial publication failure;
- cleanup failure;
- attempted workspace execution under `noexec`;
- attempted modification of trusted runtime material.

Mocks may test decision logic and failure paths.

Real filesystem tests are required for descriptor, symlink, publication,
permission, and race-sensitive behavior.

Real gVisor integration tests are a separate validation plane.
Passing staging tests does not prove the five sandbox isolation controls.

## 17. Acceptance Criteria

- [ ] Trust domains and trust anchors are explicitly defined.
- [ ] Digest identity is distinguished from publisher authentication.
- [ ] Artifact descriptor and manifest semantics are specified.
- [ ] Canonicalization rules are defined before implementation.
- [ ] Intake and extraction limits are specified.
- [ ] Path traversal and filesystem object policies are explicit.
- [ ] Symlink and TOCTOU risks are addressed.
- [ ] Runtime identity and dependency closure are explicit.
- [ ] ZEN interpreter and external executable profiles are distinguished.
- [ ] Immutable rootfs and separate read-only mount options are evaluated.
- [ ] Workspace `noexec` remains mandatory.
- [ ] Publication is atomic or fails closed.
- [ ] Staging cleanup and failure evidence are specified.
- [ ] OCI integration receives verified material only.
- [ ] Validation strategy includes real filesystem tests.
- [ ] No host fallback or unreviewed runtime fallback is introduced.
- [ ] No implementation or enforcement claim is made by this proposal.

## 18. Non-Goals

This proposal does not:

- implement artifact download or registry access;
- implement signature verification or key management;
- implement archive extraction;
- implement a runtime package manager;
- create or modify rootfs images;
- change SandboxRequest or SandboxPolicy;
- change OCI configuration;
- change GVisorBackend;
- remove workspace `noexec`;
- enable network access;
- claim gVisor enforcement;
- implement ZIIF integration;
- authorize commit, push, merge, or deployment.

## 19. Proposed Follow-up Sequence

1. Review and approve the staging trust model.
2. Decide the trust metadata and authentication model.
3. Specify artifact and manifest canonicalization.
4. Select the trusted runtime staging layout.
5. Design descriptor-safe filesystem operations.
6. Implement isolated staging primitives in a separately reviewed change.
7. Add real filesystem and adversarial tests.
8. Integrate verified staging with OCI bundle construction.
9. Validate the complete ZEN workload path under real runsc.
10. Prove all five isolation controls independently.

Each implementation stage requires its own tests, evidence, and review.
