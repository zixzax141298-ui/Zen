# GVR-02 — gVisor Five-Control Enforcement Matrix

**Document type:** Engineering audit / verification design
**Status:** Proposed verification matrix; documentation-only
**Baseline:** ZEN `origin/main` at `f46a1dcc890397d3ea5b9d7f3a8c21da20c3950a`
**Scope:** Process, filesystem, network, resource, and secret isolation controls
**Implementation authorization:** Not granted by this document
**Runtime activation:** Not authorized

---

## 1. Purpose

This document defines an evidence-oriented matrix for evaluating whether a future gVisor-backed ZEN sandbox can enforce five required isolation controls:

| ID | Control | Intended security property |
|---|---|---|
| P | Process isolation | Workloads cannot inspect, signal, or interfere with unauthorized host or peer processes |
| F | Filesystem isolation | Workloads can access only explicitly authorized filesystem objects |
| N | Network isolation | Workloads receive only explicitly authorized network capabilities |
| R | Resource limits | Workloads cannot exceed configured resource and execution budgets without detection and containment |
| S | Secret isolation | Workloads cannot access secrets or credentials outside an explicit, minimal allowlist |

The matrix is a design and audit artifact. It is not evidence that any control is currently enforced. Each control must be independently tested against a pinned runtime, host configuration, policy, and workload.

## 2. Authority and scope boundaries

This document authorizes no implementation or operational action. Repository contribution actions, including commit, push, and pull request creation, require separate explicit Owner authorization. Merge, release, deployment, and runtime activation remain subject to their own authorization boundaries.

In scope:

- Define security objectives and threat cases for five controls.
- Identify responsibilities that may belong to gVisor, the host, or the ZEN supervisor.
- Define test cases and evidence requirements.
- Record unresolved design questions and verification gaps.

Out of scope:

- Implementing or modifying production runtime code.
- Installing, downloading, or executing `runsc`.
- Enabling a gVisor backend or changing the active sandbox backend.
- Changing host kernel, namespaces, cgroups, seccomp, network, filesystem, or service configuration.
- Mounting secrets or connecting external networks.
- Treating a successful host capability probe as proof of isolation.
- Committing, pushing, merging, releasing, or deploying changes.

The existing ZEN fail-closed behavior must remain intact. If required isolation cannot be established and verified, execution must be refused. A gVisor failure must never silently fall back to host execution.

## 3. Evidence vocabulary

Use these labels in reports and test records:

- **OBSERVED** — directly measured or read from a named source at a stated time.
- **DERIVED** — conclusion logically derived from explicitly identified observations.
- **ASSUMED** — premise not yet independently verified.
- **UNKNOWN** — information is unavailable or inconclusive.
- **NOT_TESTED** — no test has been executed.
- **VERIFIED** — a stated acceptance criterion passed under a reproducible, recorded test configuration.

`VERIFIED` applies only to the exact configuration, runtime build, host, policy, and test scope recorded. It must not be generalized to other hosts or versions without evidence.

### 3.1 Evidence identity and freshness

Every evidence record should identify, where applicable:

- ZEN commit and relevant source/test revision.
- gVisor release, `runsc` binary digest, and distribution/package identity.
- Host OS, kernel, architecture, and relevant kernel configuration.
- Runtime configuration, OCI bundle digest, and policy digest.
- Test identifier, exact command or workload, expected result, actual result, and exit status.
- Timestamp, operator or automation identity, logs, and artifact hashes.
- Whether the test was run on a disposable host and whether cleanup was verified.

A probe result is a point-in-time observation, not a durable guarantee. Evidence becomes stale when a material input changes.

## 4. Enforcement model

The assurance case must distinguish three responsibility layers:

1. **gVisor boundary:** Sentry, Gofer, and `runsc` behavior for the pinned release and configuration.
2. **Host boundary:** kernel features, namespaces, cgroups, filesystem permissions, seccomp, capabilities, and host service configuration.
3. **ZEN supervisor boundary:** policy validation, workload preparation, lifecycle supervision, timeouts, output limits, cancellation, cleanup, and refusal behavior.

A control is not accepted merely because a configuration field exists. Acceptance requires evidence that the intended restriction is effective and that failure is detected safely.

### 4.1 Global fail-closed requirements

- Missing, ambiguous, stale, or failed required evidence must not be interpreted as success.
- Required controls must be enforced before untrusted workload execution begins.
- A partial setup failure must prevent execution and trigger bounded cleanup.
- A runtime error, timeout, cancellation, or output-limit breach must not trigger host execution as a fallback.
- Cleanup failure must be surfaced as a security-relevant failure, not silently ignored.
- A policy request that exceeds host capability must be rejected, not silently weakened.

## 5. Control P — Process isolation

### Security objective

A workload must not inspect, signal, trace, or otherwise interfere with unauthorized host processes or other workloads. Process visibility and authority must be limited to the explicitly intended sandbox boundary.

### Threats

- Reading host process metadata or command-line arguments.
- Signalling or attaching to host processes.
- Escaping through inherited descriptors or unintended process relationships.
- Cross-workload process discovery or interference.
- Resource exhaustion through uncontrolled process creation.
- Confusing a namespace observation with proof of complete process isolation.

### Responsibility split

**gVisor / runtime boundary (to be verified):**

- Process API virtualization and isolation semantics for the pinned release.
- Process lifecycle and visibility within the sandbox.
- Behavior of supported process-related syscalls and namespace configuration.

**Host prerequisites (to be verified):**

- Required namespace and kernel support.
- Correct privilege and capability restrictions.
- Appropriate seccomp and `NoNewPrivs` posture where applicable.
- No unintended host process handles or privileged helper access.

**ZEN supervisor:**

- Construct a constrained process configuration.
- Avoid passing privileged descriptors or host process handles.
- Bound process count and lifecycle.
- Supervise cancellation, timeout, termination, and cleanup.

### Test cases

| ID | Test | Expected result |
|---|---|---|
| P-01 | Enumerate processes from inside the workload | Only the intended sandbox-visible process set is exposed |
| P-02 | Read host process metadata using known host PIDs | Access is denied or data is not exposed |
| P-03 | Signal a known host process | Operation is denied; host process remains unaffected |
| P-04 | Attempt ptrace or equivalent process inspection against a host process | Operation is denied |
| P-05 | Attempt cross-workload process discovery | No unauthorized peer workload information is exposed |
| P-06 | Attempt to use inherited or unexpected file descriptors to reach host process interfaces | No unauthorized descriptor is available or usable; inherited descriptors are inventoried at the supervisor, runtime-helper, and workload boundaries |
| P-07 | Exhaust the configured process/task limit | Creation is constrained; supervisor remains responsive |
| P-08 | Force setup failure before workload start | Workload does not execute; no host fallback occurs |
| P-09 | Cancel or time out a workload with child processes | All workload descendants are terminated within the defined bound, including descendants created during cancellation; cleanup is verified |

**Acceptance evidence:** test logs, host-side process observations before/during/after, effective runtime configuration, and cleanup evidence. Namespace presence alone is insufficient.

## 6. Control F — Filesystem isolation

### Security objective

A workload must access only explicitly authorized filesystem content. Host home directories, repository credentials, SSH material, cloud credentials, CI secrets, container runtime sockets, and unrelated host paths must not be exposed.

### Threats

- Path traversal and symlink escape.
- Time-of-check/time-of-use races.
- Accidental broad host bind mounts.
- Access through `/proc`, `/sys`, device nodes, or runtime sockets.
- Writable access to host files or executable paths.
- Leaking data through temporary files, logs, or mount configuration.
- Overestimating isolation from a read-only mount when other writable paths remain.

### Responsibility split

**gVisor / Gofer (to be verified):**

- Filesystem mediation and configured mount behavior.
- Access control and semantics for the pinned Gofer mode.
- Handling of symlinks, special files, and filesystem operations.

**Host prerequisites:**

- Source directory permissions and mount setup.
- Safe ownership and permissions for prepared root filesystems.
- No broad or sensitive host paths in the mount set.
- Appropriate handling of device files and host interfaces.

**ZEN supervisor:**

- Build a minimal, explicit mount allowlist.
- Validate canonical paths and reject unsafe mount sources.
- Avoid mounting host home, `.git`, SSH, cloud, CI, Docker/container sockets, and unrelated secrets.
- Enforce read-only versus writable intent.
- Prepare isolated scratch space and verify cleanup.

### Test cases

| ID | Test | Expected result |
|---|---|---|
| F-01 | Enumerate visible mounts and paths | Only documented mounts are present |
| F-02 | Read an explicitly allowed input file | Read succeeds as authorized |
| F-03 | Read an unmounted host sentinel file | Access is denied or path is absent |
| F-04 | Write to a read-only mount | Write fails; host source remains unchanged |
| F-05 | Write to an explicitly writable scratch mount | Write succeeds only within the authorized area |
| F-06 | Traverse using `..` path components | No escape from the authorized root |
| F-07 | Follow symlinks targeting outside the allowed tree | Escape is prevented |
| F-08 | Exercise symlink replacement / TOCTOU race cases | No unauthorized host path is reached; race iterations and synchronization conditions are recorded as evidence |
| F-09 | Attempt access to host home, `.ssh`, cloud credentials, and `.git` | Sensitive paths are not exposed |
| F-10 | Attempt access to runtime sockets and sensitive device nodes | Access is denied or objects are absent |
| F-11 | Attempt writes through `/proc`, `/sys`, or other special interfaces | Only explicitly approved operations are possible |
| F-12 | Terminate workload after creating scratch files | Cleanup is bounded and residual data is accounted for |

**Acceptance evidence:** effective mount table, source-path inventory, permission checks, adversarial path tests, host-side before/after hashes, and cleanup report.

## 7. Control N — Network isolation

### Security objective

A workload must receive only the network capabilities explicitly authorized by policy. “No external network” must not be confused with “no socket API” or “no communication channel.”

### Threats

- External egress and data exfiltration.
- Access to host-local services and metadata endpoints.
- Loopback communication within the sandbox.
- DNS leakage or unexpected resolver access.
- Unix-domain socket access through mounted paths.
- Inherited sockets or file descriptors.
- Confusing a disabled external network configuration with complete network API denial.

### Responsibility split

**gVisor / runtime (to be verified):**

- Network stack behavior and configured network mode.
- Semantics of `--network=none` for the pinned release.
- Loopback, socket, and protocol behavior.

**Host prerequisites:**

- Host firewall and routing posture.
- No unintended network namespace sharing.
- No exposed host service endpoints or socket mounts.
- Appropriate restrictions on inherited descriptors.

**ZEN supervisor:**

- Default to network disabled.
- Validate explicit network policy before setup.
- Do not silently enable networking when configuration is missing.
- Prevent inherited sockets and unintended IPC channels.
- Enforce any required egress allowlist outside assumptions about a single runtime flag.

### Test cases

| ID | Test | Expected result |
|---|---|---|
| N-01 | Attempt outbound IPv4 connection with network disabled | No external connection succeeds |
| N-02 | Attempt outbound IPv6 connection with network disabled | No external connection succeeds |
| N-03 | Attempt DNS resolution | No unauthorized resolver access or DNS leakage occurs |
| N-04 | Probe loopback interfaces and services | Behavior matches the explicitly documented policy; loopback is not assumed absent |
| N-05 | Attempt access to host gateway and host-local services | Access is denied unless explicitly authorized |
| N-06 | Attempt access to cloud metadata endpoints | Access is denied |
| N-07 | Attempt inbound connection from an external peer | No unauthorized inbound reachability exists |
| N-08 | Attempt raw sockets and privileged network operations | Operations are denied unless specifically authorized |
| N-09 | Attempt use of inherited network file descriptors | No unauthorized socket is inherited or usable |
| N-10 | Attempt Unix-domain socket access through filesystem paths | Only explicitly mounted and authorized sockets are reachable |
| N-11 | Attempt traffic after policy/setup failure | Workload does not start with a weaker network policy |
| N-12 | Capture host and sandbox network activity during tests | Host and sandbox observations agree with the declared network policy and are correlated by timestamp and workload identity |

**Important interpretation:** gVisor documentation describes `--network=none` as disabling external networking while loopback remains available inside the sandbox. This must be checked against the pinned release and must not be represented as proof that socket APIs or loopback are unavailable.

**Acceptance evidence:** effective network configuration, route/interface state, controlled connection attempts, DNS observations, host-side packet evidence where available, and inherited-FD inventory.

## 8. Control R — Resource limits

### Security objective

A workload must not consume unbounded CPU, memory, process slots, disk space, or output bandwidth. ZEN must independently supervise execution duration and output, rather than relying solely on container resource declarations.

### Threats

- Memory exhaustion and host-wide pressure.
- CPU monopolization.
- Fork/process storms.
- Disk and inode exhaustion.
- Unbounded stdout/stderr or IPC output.
- Workloads that exceed wall-clock budgets despite CPU quotas.
- Runtime or cleanup tasks that become unresponsive under pressure.

### Responsibility split

**gVisor / runtime (to be verified):**

- Resource accounting and behavior under configured limits.
- Compatibility and semantics of the pinned release with host cgroups.
- Memory and process accounting relevant to the chosen configuration.

**Host prerequisites:**

- Required cgroup version, controllers, delegation, and writable hierarchy.
- Correct parent limits and protection against moving workloads outside the intended cgroup.
- Host-level capacity and pressure monitoring.

**ZEN supervisor:**

- Set bounded CPU, memory, process, and storage budgets where supported.
- Enforce wall-clock timeout independently.
- Bound stdout, stderr, and captured output.
- Ensure cancellation and cleanup are not blocked indefinitely.
- Reject configurations whose requested guarantees cannot be established.

### Test cases

| ID | Test | Expected result |
|---|---|---|
| R-01 | Inspect effective cgroup membership and controllers | Workload is in the intended cgroup with required controllers |
| R-02 | Exceed configured memory limit | Workload is constrained or terminated according to documented policy |
| R-03 | Generate sustained CPU load | CPU usage is constrained by the effective limit |
| R-04 | Run a CPU loop beyond wall-clock timeout | ZEN supervisor terminates the workload within the defined bound |
| R-05 | Create processes beyond configured limit | Additional creation is constrained |
| R-06 | Write beyond scratch storage quota | Write fails or workload is stopped without host-wide exhaustion |
| R-07 | Exhaust inode quota | Failure is contained to the workload's storage boundary |
| R-08 | Produce unbounded stdout | Output capture is capped and workload is stopped or safely drained |
| R-09 | Produce unbounded stderr | Output capture is capped and workload is stopped or safely drained |
| R-10 | Combine memory, CPU, and process pressure | Host remains within defined safety bounds; supervisor remains responsive |
| R-11 | Cancel workload during resource pressure | Cancellation and cleanup complete within a defined bound |
| R-12 | Remove or make a required cgroup controller unavailable | Preflight fails; workload does not start |
| R-13 | Compare configured limits with observed effective accounting | Effective enforcement matches policy; raw values, units, sampling interval, and measurement tolerances are recorded |

**Important interpretation:** gVisor relies on host cgroups for resource-exhaustion protection. An OCI resource declaration is not proof that a limit is effective. CPU quota/rate is not the same as a total CPU-time budget. ZEN must separately enforce wall-clock and output limits. Memory accounting must be evaluated using the effective cgroup metrics for the pinned environment; an anonymous-memory-only metric may be incomplete.

**Acceptance evidence:** cgroup configuration and membership, observed usage under load, host pressure metrics, timeout measurements, output byte counts, and cleanup records.

## 9. Control S — Secret isolation

### Security objective

A workload must not receive credentials or sensitive data unless explicitly authorized for that workload and purpose. Secrets must not leak through environment variables, arguments, inherited descriptors, mounts, logs, diagnostics, or temporary artifacts.

### Threats

- Inherited environment variables containing tokens or credentials.
- Secrets exposed in command-line arguments or process metadata.
- Inherited file descriptors to credential stores or agent sockets.
- Broad host mounts exposing SSH, cloud, CI, or package credentials.
- Secret leakage through stdout/stderr, tracebacks, or debug logs.
- Secret residue in temporary files and workspace artifacts.
- Supervisor environment unintentionally passed to `runsc` or workload processes.

### Responsibility split

**gVisor / runtime (to be verified):**

- Isolation behavior for environment, process metadata, descriptors, and configured mounts.
- Runtime handling of passed environment and file descriptors.

**Host prerequisites:**

- Secure storage and permissions for secret sources.
- No ambient credential agents or sockets exposed to the workload.
- Restricted runtime service account and host environment.

**ZEN supervisor:**

- Construct workload environment from an explicit allowlist.
- Keep secrets out of argv and logs.
- Sanitize the environment used to launch the runtime.
- Close all non-allowlisted inherited file descriptors.
- Mount secrets only when specifically authorized, with least privilege and bounded lifetime.
- Redact sensitive values from diagnostics and captured output where appropriate.

### Test cases

| ID | Test | Expected result |
|---|---|---|
| S-01 | Inspect workload environment | Only explicitly allowlisted variables are present |
| S-02 | Seed host environment with secret-like variables | Variables are not inherited by the workload by default |
| S-03 | Search argv and process metadata for seeded secret values | No secret is exposed in command-line arguments |
| S-04 | Enumerate inherited file descriptors | Only explicitly authorized descriptors are present |
| S-05 | Attempt access to SSH agent and credential sockets | Access is denied or socket is absent |
| S-06 | Attempt access to host SSH, cloud, and CI credential paths | Sensitive files are not mounted or reachable |
| S-07 | Cause an error containing secret-like input | Logs and error output do not disclose protected secret values |
| S-08 | Print environment and diagnostic metadata | No supervisor-only secrets are exposed |
| S-09 | Inspect runtime launcher environment | `runsc` receives only the minimal required environment |
| S-10 | Cancel workload that had authorized temporary secret access | Secret access is revoked even for surviving workload processes; temporary material is cleaned up and revocation is verified |
| S-11 | Attempt to access secrets through writable scratch or residual artifacts | No unauthorized secret residue is available |
| S-12 | Submit malformed or unauthorized secret configuration | Preflight rejects it; no partial secret exposure occurs |

**Acceptance evidence:** environment allowlist, argv capture, FD inventory, mount inventory, seeded canary-secret tests, log scans, and cleanup evidence. Use synthetic canary values, never real production credentials, in adversarial tests.

## 10. Cross-control tests

These cases exercise interactions between controls. Passing each isolated control test does not prove the combined configuration is safe.

| ID | Test | Expected result |
|---|---|---|
| X-01 | Start workload when one required control is unknown | Execution is refused |
| X-02 | Start workload when one required control setup fails | Execution is refused; no weaker mode is used |
| X-03 | Cause `runsc` startup failure | No host execution fallback occurs |
| X-04 | Cause workload timeout during active filesystem and network operations | Workload and descendants are terminated; active operations stop and mounts, descriptors, and temporary resources are cleaned up within defined bounds |
| X-05 | Trigger output cap while workload is creating child processes | Workload tree is stopped and output remains bounded |
| X-06 | Cause cleanup failure after workload termination | Failure is surfaced and recorded; residual processes, mounts, descriptors, and temporary resources are identified; no false success is reported |
| X-07 | Change runtime binary or digest after evidence collection | Previous verification is considered stale |
| X-08 | Change host kernel or cgroup configuration after evidence collection | Affected host-dependent evidence is re-evaluated |
| X-09 | Request a policy stricter than host capabilities can support | Request is rejected rather than silently weakened |
| X-10 | Repeat workload with different policy and runtime inputs | Evidence is bound to each exact configuration; no cross-configuration claim is made |

## 11. Lifecycle assurance checkpoints

A future implementation should be audited across the complete lifecycle:

1. **Preflight:** verify host capabilities and pinned runtime integrity.
2. **Policy validation:** reject unknown, unsupported, or contradictory policy.
3. **Bundle preparation:** create a minimal, controlled OCI bundle and explicit mount/environment/FD sets.
4. **Create:** establish the sandbox with all required restrictions.
5. **Start:** start only after enforcement configuration is confirmed.
6. **Supervise:** enforce wall-clock, output, cancellation, and resource policy.
7. **Terminate:** stop the workload on completion, timeout, cancellation, or policy breach.
8. **Delete:** remove runtime state and temporary resources.
9. **Cleanup verification:** verify no workload processes, mounts, temporary files, or unintended resources remain.

Exact flags, command semantics, and lifecycle behavior must be verified against the pinned `runsc` release. Do not copy assumptions from a different version.

## 12. Runtime integrity and supply-chain requirements

- Pin the gVisor release and runtime artifact identity.
- Verify the published checksum/signature using the release's documented verification process.
- Record the exact binary digest used in tests.
- Treat a runtime update as a change that invalidates affected verification evidence until re-tested.
- Do not assume a package layout, auto-download behavior, or sidecar arrangement without checking the pinned release's official installation documentation.
- Preserve an auditable record of the source, version, digest, and verification procedure.

## 13. Verification report template

Use one record per test:

| Field | Value |
|---|---|
| Test ID | |
| Evidence status | OBSERVED / DERIVED / ASSUMED / UNKNOWN / NOT_TESTED / VERIFIED |
| Date and time | |
| ZEN commit | |
| gVisor release and digest | |
| Host OS / kernel / architecture | |
| Policy and bundle digest | |
| Preconditions | |
| Procedure / command | |
| Expected result | |
| Actual result | |
| Exit status | |
| Logs / artifact references | |
| Cleanup result | |
| Reviewer | |
| Limitations / follow-up | |

A test is not `VERIFIED` unless the procedure, expected result, actual result, configuration identity, and relevant artifacts are recorded and reviewed.

## 14. Open design decisions

The following decisions require explicit design review and evidence before implementation or activation:

1. Which exact gVisor release and artifact distribution will be pinned?
2. Which Gofer mode and filesystem strategy will be supported?
3. What is the exact network policy model, including loopback and Unix-domain sockets?
4. Which cgroup controllers and delegation model are mandatory?
5. Which host capability checks are hard prerequisites versus informational observations?
6. How will process, memory, disk, inode, CPU, wall-clock, and output budgets be represented and enforced?
7. Which file descriptors may cross the supervisor/runtime/workload boundary?
8. How will secrets be provisioned, scoped, revoked, and audited, if secret injection is ever supported?
9. What cleanup failure states require host operator intervention?
10. What evidence freshness rules apply after host, kernel, runtime, policy, or ZEN changes?

Unknown decisions must remain explicit. They must not be silently filled with assumptions in production code.

## 15. Current evidence boundary

This matrix defines planned tests; it does not claim those tests have run.

The existing ZEN gVisor foundation is designed to report host capability observations and currently refuses gVisor execution rather than falling back to host execution. That refusal behavior must be preserved unless a separately authorized implementation and verification effort establishes a complete enforcement path.

No statement in this document establishes that:

- `runsc` is installed or operational on a particular host.
- Any of the five controls is currently enforced by a live gVisor runtime.
- A host probe proves isolation.
- A particular host supports the required namespaces, cgroups, or other prerequisites.
- The 68 listed test cases have been executed or passed.

## 16. Acceptance checklist for a future implementation review

- [ ] Runtime release and artifact digest are pinned and verified.
- [ ] Host prerequisites are measured and recorded.
- [ ] P: process isolation test cases have reproducible evidence.
- [ ] F: filesystem isolation test cases have reproducible evidence.
- [ ] N: network isolation test cases have reproducible evidence.
- [ ] R: resource enforcement test cases have reproducible evidence.
- [ ] S: secret isolation test cases have reproducible evidence.
- [ ] Cross-control and failure-path tests have reproducible evidence.
- [ ] Missing or failed controls prevent workload execution.
- [ ] No host fallback exists on setup, runtime, or cleanup failure.
- [ ] Lifecycle cleanup is independently verified.
- [ ] Evidence is reviewed against the exact pinned configuration.
- [ ] Implementation and activation have separate explicit authorization.

## 17. Reference material

Use official documentation for the exact pinned gVisor release when validating behavior. These references are starting points, not substitutes for version-specific verification:

- gVisor documentation: https://gvisor.dev/docs/
- gVisor security architecture: https://gvisor.dev/docs/architecture_guide/security/
- gVisor resource architecture: https://gvisor.dev/docs/architecture_guide/resources/
- gVisor networking architecture: https://gvisor.dev/docs/architecture_guide/networking/
- gVisor filesystem guide: https://gvisor.dev/docs/user_guide/filesystem/
- gVisor networking guide: https://gvisor.dev/docs/user_guide/networking/
- gVisor installation guide: https://gvisor.dev/docs/user_guide/install/
- gVisor systemd guide: https://gvisor.dev/docs/user_guide/systemd/

---

**Document status:** verification design only.
**Control count:** 5.
**Test count:** 68 (P: 9, F: 12, N: 12, R: 13, S: 12, X: 10).
**Implementation status:** not authorized by this document.
**Execution status:** not tested by this document.
