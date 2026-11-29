# ZEN — gVisor Host Compatibility Audit and Backend Design

**Status:** Research and proposed design; Owner review required
**Repository:** zixzax141298-ui/Zen
**Baseline branch:** main
**Baseline commit:** bae129f8536c8cac02a4005b2823effa2ad115eb
**Workstream:** ZEAI Sandbox Isolation
**Scope:** Read-only host compatibility research and backend design

## 1. Purpose

This document evaluates the host requirements and integration considerations
for the approved gVisor `runsc` isolation target.

It proposes a design boundary between ZEN's existing SandboxBackend contract
and a future gVisor implementation.

This is a research and design artifact. It does not implement, install,
configure, or activate gVisor.

## 2. Executive Findings

1. gVisor is an application kernel implemented in userspace. Its Sentry
   implements a Linux-like system interface for sandboxed workloads.
2. `runsc` is the OCI runtime entry point used to create and manage gVisor
   sandboxes.
3. Official gVisor documentation identifies Linux, x86_64/AMD64 or ARM64,
   and Linux kernel 5.6+ as installation requirements.
4. The default `systrap` platform uses seccomp's `SECCOMP_RET_TRAP` mechanism.
   The KVM platform requires host KVM support and access to `/dev/kvm`.
5. gVisor does not independently replace host resource controls. Its security
   documentation identifies host cgroups as part of resource-exhaustion
   protection.
6. Network access is possible in gVisor configurations. ZEN's network-disabled
   requirement therefore needs explicit runtime configuration and verification.
7. Current ZEN Sandbox contracts provide an orchestration boundary, not a
   complete host-enforcement evidence mechanism.

**Disposition:** gVisor is a plausible approved backend target, but compatibility
and enforcement must be established for each exact host. No host is presumed
compatible merely because it runs Linux or can execute a `runsc` binary.

## 3. Repository Baseline

The following files were inspected at the baseline commit:

- `src/zen/sandbox/contracts.py`
- `src/zen/sandbox/policy.py`
- `src/zen/sandbox/runtime.py`
- `docs/engineering/ZEAI_SANDBOX_ISOLATION.md`
- `docs/engineering/ZEAI-01_CHANGE_PLAN.md`
- `docs/engineering/ZEAI-01_THREAT_MODEL.md`
- `AGENTS.md`
- `AI_RULES.yaml`
- `RULES.md`
- `SECURITY.md`

### 3.1 Existing backend boundary

`SandboxBackend` currently defines:

- `probe(policy) -> CapabilityReport`
- `execute(request, policy, output) -> SandboxResult`

`SandboxRuntime` validates the request, calls `probe()` before execution,
rejects missing required controls, and delegates execution only after the
capability report passes its current checks.

The current required controls are:

- `process_isolation`
- `filesystem_isolation`
- `network_isolation`
- `resource_limits`
- `secret_isolation`

The current policy declares resource limits, workspace boundaries,
environment allowlisting, and network-disabled behavior.

### 3.2 Evidence limitation

`CapabilityReport.evidence` is currently a non-empty string.

A non-empty string does not establish:

- Runtime binary identity or integrity.
- Runtime version or platform.
- Host kernel compatibility.
- Actual cgroup enforcement.
- Actual network denial.
- Actual filesystem mount boundaries.
- Independent verification of process containment.

The future backend must not treat the existence of this string as sufficient
host-level proof. Strengthening the evidence contract would be a separate
approved change.

## 4. Official gVisor Facts

The following statements are based on official gVisor documentation:

### 4.1 Architecture

gVisor provides a userspace application kernel called the Sentry. The Gofer
process mediates filesystem access. `runsc` implements the OCI runtime
interface and manages sandbox lifecycle.

This is not equivalent to simply launching an ordinary container with
`runc`.

### 4.2 Host operating system and CPU

The official installation documentation states:

- Linux is required.
- Supported CPU architectures are x86_64 and ARM64.
- Linux kernel 5.6+ is required.

These are documented prerequisites, not proof that every distribution,
kernel configuration, device, or container environment is compatible.

### 4.3 Platform choices

The official platform documentation describes:

- `systrap`: default platform; uses seccomp `SECCOMP_RET_TRAP` for syscall
  interception. It does not require hardware virtualization support.
- `KVM`: uses host KVM functionality and requires suitable virtualization
  support and access to `/dev/kvm`.
- `ptrace`: no longer a supported platform and must not be selected as a
  future ZEN compatibility target.

The platform choice is a security-relevant configuration and must be
recorded in backend evidence.

### 4.4 Distribution and runtime files

The official installation guide documents a multi-file distribution model
introduced in July 2026. The release archive includes `runsc`, the
containerd shim, and a `gvisor-bin/` directory containing sidecar binaries.

`runsc` expects the sidecar directory alongside its executable.

The guide also states that the legacy best-effort automatic download behavior
is scheduled to be removed at the end of September 2026. ZEN must not rely on
that behavior.

The future installation and verification design must account for the complete
runtime package, not just the `runsc` executable.

## 5. Host Compatibility Audit Matrix

No target production host has yet been inspected. Every host-specific result
below remains UNKNOWN until measured.

| Area | Requirement or question | Current status |
|---|---|---|
| Operating system | Linux host | UNKNOWN per target |
| Kernel | Linux 5.6+ and compatible configuration | UNKNOWN per target |
| CPU architecture | x86_64 or ARM64 | UNKNOWN per target |
| Syscall interception | Required seccomp behavior for systrap | UNKNOWN per target |
| KVM platform | KVM support and `/dev/kvm` access if selected | UNKNOWN per target |
| cgroups | Host resource enforcement and delegation | UNKNOWN per target |
| Namespaces | Required namespace creation and isolation | UNKNOWN per target |
| Runtime package | `runsc` plus required sidecar binaries | NOT INSTALLED / NOT VERIFIED |
| Runtime provenance | Version, checksum, source and integrity | NOT VERIFIED |
| OCI integration | Runtime bundle and lifecycle compatibility | NOT TESTED |
| Filesystem | Workspace-only mount design | NOT TESTED |
| Network | Actual network denial | NOT TESTED |
| Secrets | No ambient credential inheritance | NOT TESTED |
| Process lifecycle | Containment and safe termination | NOT TESTED |

### 5.1 Android and Termux

The development environment must not be assumed to be a supported gVisor host.

Android uses a Linux kernel, but that fact alone does not establish that the
required kernel configuration, seccomp behavior, namespaces, cgroups, runtime
permissions, or installation model are available.

Termux is a development environment, not an approved production host target.

Any Android compatibility experiment would require a separately scoped,
non-production host audit. No installation or privileged configuration is
authorized by this document.

## 6. Proposed Backend Architecture

### 6.1 Component boundary

The proposed architecture preserves the existing ownership boundary:

`SandboxRuntime`
  -> `SandboxBackend`
    -> `GVisorBackend`
      -> validated OCI bundle and `runsc`
        -> gVisor Sentry and Gofer

The future backend would be responsible for translating a validated
`SandboxRequest` and `SandboxPolicy` into an isolated runtime configuration.

The existing `SandboxRuntime` remains responsible for request validation,
orchestration, and result contract checks.

This is a proposed design, not implemented behavior.

### 6.2 Probe phase

A future `GVisorBackend.probe()` should establish, at minimum:

1. Exact runtime executable path.
2. Runtime version and identity.
3. Integrity of the executable and required sidecar package.
4. Selected platform and its host prerequisites.
5. Host kernel version and architecture.
6. Availability of required namespaces and seccomp behavior.
7. Availability and delegation of required cgroup controls.
8. Runtime configuration and OCI integration compatibility.
9. Evidence that every mandatory ZEN control can be enforced.

A missing, ambiguous, stale, or unverifiable prerequisite must reject
execution.

The probe must not claim enforcement merely because a feature flag or
configuration field is present.

### 6.3 Execute phase

A future execution path should:

1. Create a private, bounded OCI bundle for the request.
2. Construct a minimal root filesystem and explicit mount set.
3. Mount only the declared workspace and required runtime resources.
4. Use an empty-by-default, explicitly allowlisted environment.
5. Disable networking through explicit runtime and host configuration.
6. Apply host-enforced CPU, memory, wall-clock, and output controls.
7. Start the workload using the reviewed `runsc` runtime.
8. Stream output through `SandboxOutputCollector`.
9. Terminate the workload safely on timeout or policy violation.
10. Remove only the private execution state created for that request.

The implementation must not invoke a shell command assembled from untrusted
input. Argument boundaries must remain explicit.

### 6.4 Process isolation

Verification must establish process containment, lifecycle ownership,
termination behavior, and absence of unintended host process access.

A successful `runsc` startup alone is not proof of these properties.

### 6.5 Filesystem isolation

The future design should expose only the minimum root filesystem and declared
workspace required by the workload.

Tests must cover path traversal, symlink behavior, mount leakage, host home
directory access, repository metadata, and credential paths.

The existing path resolution checks have a TOCTOU limitation. A backend must
not rely on a prior string/path check as its only filesystem boundary.

### 6.6 Network isolation

gVisor supports networking. Therefore ZEN's network-disabled contract must
be enforced explicitly.

The design must prevent unintended network interfaces and egress and test
loopback, DNS, IPv4, IPv6, and attempted external connections.

A policy value of `network_enabled = false` alone is not proof of host-level
network denial.

### 6.7 Resource enforcement

gVisor's security documentation states that host cgroups are relied upon
for resource exhaustion and denial-of-service protection.

The backend must prove host enforcement for CPU and memory. Wall-clock
timeouts and output limits also require explicit enforcement and tests.

Declarative values in `SandboxPolicy` are not proof that the host enforces
them.

### 6.8 Secret isolation

The workload must not inherit ambient credentials or access host credential
stores.

The design must cover environment variables, filesystem mounts, inherited
file descriptors, Git credentials, SSH material, CI tokens, cloud credentials,
and other host-provided secrets.

Environment filtering alone is insufficient to prove secret isolation.

## 7. Failure and Trust Rules

The future backend must preserve the existing ZEN fail-closed direction:

- Missing `runsc`: reject.
- Invalid runtime package or integrity mismatch: reject.
- Unsupported host or platform: reject.
- Missing required kernel control: reject.
- Missing cgroup enforcement: reject.
- Missing network isolation: reject.
- Missing filesystem boundary: reject.
- Missing secret isolation: reject.
- Missing or stale evidence: reject.
- Runtime startup or execution failure: report failure without weaker fallback.

There must be no fallback to `runc`, ordinary host execution, or an
unreviewed backend.

No untrusted workload may execute until the real backend and every mandatory
control have passed independent verification.

## 8. Verification Matrix for a Future Implementation

| ID | Verification target | Required evidence |
|---|---|---|
| GV-01 | Runtime identity | Version, path, package integrity |
| GV-02 | Host compatibility | Kernel, architecture, required features |
| GV-03 | Platform selection | Explicit platform and prerequisites |
| GV-04 | Process isolation | Containment and safe termination tests |
| GV-05 | Filesystem isolation | Workspace boundary and traversal tests |
| GV-06 | Network isolation | Egress, DNS, loopback, IPv4/IPv6 denial |
| GV-07 | CPU enforcement | Host-level limit and adversarial test |
| GV-08 | Memory enforcement | Host-level limit and adversarial test |
| GV-09 | Wall-clock | Timeout and process cleanup |
| GV-10 | Output | Bounded streaming and violation handling |
| GV-11 | Secret isolation | Environment, mounts, descriptors and credentials |
| GV-12 | Fail-closed | Missing runtime/control/evidence cases |
| GV-13 | Runtime lifecycle | Start, inspect, terminate, cleanup |
| GV-14 | Evidence integrity | Commit-, host-, policy- and runtime-bound evidence |
| GV-15 | Independent review | Reproducible host-level verification |

FakeBackend tests may continue to test orchestration contracts. They must
not be counted as evidence for any host-level gVisor control.

## 9. Risks and Open Questions

1. Which exact Linux host is the first supported production target?
2. Which platform is acceptable for that host: `systrap` or KVM?
3. What host privilege model is required to create and manage namespaces?
4. How will cgroup delegation be provisioned and verified?
5. Which OCI bundle lifecycle will ZEN own?
6. How will runtime package provenance and sidecar integrity be recorded?
7. How will structured, independently reviewable evidence replace or extend
   the current free-form evidence string?
8. How will host-level network denial be proven independently?
9. How will the backend safely handle cleanup after host or runtime failure?

These questions remain open. This document does not invent host capabilities
or resolve questions without evidence.

## 10. Scope Exclusions

This audit and design do not authorize:

- Production source-code changes.
- `GVisorBackend` implementation.
- Installing or configuring gVisor.
- Host kernel, namespace, seccomp, cgroup, or network changes.
- Dependency changes.
- CI workflow activation or permission changes.
- Untrusted workload execution.
- Firecracker/MicroVM implementation.
- Autonomous repair, approval, merge, release, or deployment.

## 11. Acceptance Criteria for This Research PR

- Exact baseline commit is recorded.
- Existing SandboxBackend contract is described accurately.
- Official gVisor host and platform requirements are referenced.
- Host-specific unknowns are explicitly labeled.
- Backend probe and execute responsibilities are proposed.
- Mandatory controls have testable future acceptance criteria.
- Fail-closed behavior and no-fallback requirements are preserved.
- No implementation or host capability is claimed as verified.

No runtime tests are claimed by this documentation-only change.

## 12. Official References

- gVisor overview: https://gvisor.dev/docs/
- Installation and host requirements: https://gvisor.dev/docs/user_guide/install/
- Security model: https://gvisor.dev/docs/architecture_guide/security/
- Platform architecture: https://gvisor.dev/docs/architecture_guide/platforms/
- Platform configuration: https://gvisor.dev/docs/user_guide/platforms/
- Production guidance: https://gvisor.dev/docs/user_guide/production/
- Filesystem architecture: https://gvisor.dev/docs/user_guide/filesystem/
- Networking architecture: https://gvisor.dev/docs/architecture_guide/networking/
- FAQ and supported operating systems: https://gvisor.dev/docs/user_guide/faq/

---

**Final disposition:** This PR proposes a bounded gVisor host compatibility audit
and backend design. It does not establish that any ZEN host is compatible,
that gVisor is installed, or that OS-level isolation is implemented.

Implementation requires a separate security Change Plan and explicit
Owner approval. Merge also requires separate Owner approval.
