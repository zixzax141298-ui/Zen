# VM and Firecracker Backend Acceptance

Status: **DRAFT — specification only; no VM backend implementation is approved by this document.**

## Purpose

Define the evidence required before ZENBOX may claim architecture readiness,
VM readiness, or Firecracker readiness. The shared interface is provider-neutral.
gVisor remains supported; Firecracker is an additional microVM backend.

## Non-goals

- QEMU success is not Firecracker acceptance.
- A declared resource limit is not enforcement evidence.
- A successful stop/kill command is not proof that the guest or its descendants stopped.
- This document does not authorize VPS installation, service changes, deployment,
  dependency changes, commit, push, or merge.

## Shared backend lifecycle

The `ExecutionBackend` contract defines:

`create -> start -> execute -> inspect -> stop/kill -> delete`

A provider may expose additional internal states, but it must map them to the
shared state model without converting uncertainty into success. Handles are
opaque and must not contain secrets. Resource specifications express requested
limits, not proof that the provider enforced them.

**Lifecycle postconditions:**
- `STOPPED` requires independent observation that the guest and workload
  process tree are no longer running; a successful stop/kill command is not enough.
- `ABSENT` requires independent verification that provider-owned runtime
  resources (processes, jailer state, network devices, mounts, sockets and
  backing storage) are removed.
- If an observation cannot establish a postcondition, the state remains
  `UNKNOWN`; do not silently downgrade it to success.

## Evidence vocabulary

- `PROVEN`: independently observed evidence supports the specific control.
- `FAILED`: evidence demonstrates that the control did not hold.
- `UNKNOWN`: evidence is absent, incomplete, ambiguous, stale, or unavailable.
- `NOT_TESTED`: the acceptance test has not been executed.

No aggregate readiness level may hide an individual `FAILED` or `UNKNOWN` result.

## Acceptance matrix

| ID | Requirement | Minimum evidence | Failure condition |
|---|---|---|---|
| VM-01 | KVM availability | Host architecture, `/dev/kvm`, KVM API and permission observations | Device absent or unusable |
| VM-02 | Guest creation and boot | Provider identity, guest boot completion, guest identity | Guest cannot boot or identity is ambiguous |
| VM-03 | CPU and memory isolation | Host-side cgroup/process accounting plus guest workload under contention | Limits are only configuration or are exceeded |
| VM-04 | Disk isolation | Per-guest backing storage, size enforcement and exhaustion test | Guest can consume unbounded host storage |
| VM-05 | Network isolation | Default-deny egress, IPv4/IPv6 tests, DNS tests, metadata-address tests | Any prohibited path succeeds or cannot be tested |
| VM-06 | Lifecycle and cleanup | Create/start/execute/stop/kill/delete with independent postconditions | Any process, VM, tap, socket, mount or storage artifact remains |
| VM-07 | Failure and recovery | Host/provider failure injection, stale-state reconciliation, audit chain | State is inferred from intent or recovery silently succeeds |
| VM-08 | Secret boundary | Guest cannot read host, CI, cloud, SSH, repository or owner credentials | Any secret crosses the boundary |
| FC-01 | Actual Firecracker execution | Firecracker binary/version, jailer configuration, KVM-backed guest boot, workload result | QEMU or fake provider used as substitute |
| FC-02 | Firecracker resource controls | CPU, memory, disk, PID/process and runtime stress tests | Configuration-only evidence |
| FC-03 | Firecracker network controls | Host-side network policy readback and negative connectivity tests | Guest obtains unapproved egress |
| FC-04 | Firecracker termination | Guest and jailer process tree absent; resources detached; storage cleanup verified | Command exit status is the only evidence |
| FC-05 | Firecracker auditability | Immutable/append-only event sequence tied to sandbox and provider identity | Missing, mutable, or unattributed evidence |

## Readiness levels

### Architecture-ready

- Shared lifecycle contract exists and is covered by contract tests.
- A gVisor adapter passes the same lifecycle contract suite.
- Existing gVisor behavior remains unchanged by the adapter.
- No concrete provider is represented as verified merely because it implements
  the Python protocol.

### VM-ready

- A real KVM-backed VM provider passes VM-01 through VM-08 on the target host.
- Failure injection and cleanup are independently observed.
- Network and storage isolation are demonstrated, not inferred.

### Firecracker-ready

- A real Firecracker + KVM workload passes FC-01 through FC-05.
- Jailer, guest process tree, network, storage and cleanup behavior are verified.
- Evidence identifies the exact host kernel, Firecracker build, jailer config,
  guest image digest, policy and test run.

## Current known boundary

The repository baseline inspected for this draft contains a gVisor `SandboxBackend`
with `probe()` and `execute()`, plus a separate `RuntimeManager` lifecycle
state machine. It does not yet contain a provider-neutral VM lifecycle
implementation or Firecracker backend. This document and the contract draft do
not establish VM-ready or Firecracker-ready status.
