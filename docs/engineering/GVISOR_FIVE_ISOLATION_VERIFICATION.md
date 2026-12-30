# ZEN gVisor Five-Isolation Verification Plan

**Status:** VERIFICATION HARNESS ADDED — real-host verification pending  
**Baseline:** PR #118 merge commit `321782008055e33908cd7fc763a5c0cd90685d5b`

This document defines the acceptance probes added for the five mandatory
isolation dimensions in `SECURITY.md`. A passing probe is evidence only for
the exact behavior it exercises. It does not establish a general security
certification or make the production backend executable.

## Five-control matrix

| Control | Required boundary | Real-runsc probe | Evidence limit |
|---|---|---|---|
| Process | Guest PID namespace, process lifecycle, verified stop | Host PID invisibility, timeout stop verification, process-group tests | Does not prove absence of every host-side helper leak; host sentinel cleanup is registered immediately after process creation |
| Filesystem | Only explicit workspace bind; rootfs read-only; no host credentials | Host sentinel outside workspace is absent; peer workspace sentinel is absent; root write denied | Does not prove every path, mount, symlink, or race condition |
| Network | Default deny; no host networking | Outbound TCP connection is blocked | One destination/protocol probe is not a complete egress policy audit |
| Resources | CPU, memory, swap, task, wall-clock, stdout/stderr bounds | CPU RLIMIT probe; cgroup memory/swap/PID configuration and removal observation; timeout/output unit tests | Idle cgroup observation is not memory/PID pressure enforcement; CPU RLIMIT is per process, not aggregate CPU bandwidth |
| Secrets | No ambient host credentials; explicit request allowlist only | Host-only environment sentinel is absent in guest | Does not prove all secret sources, file descriptors, mounted credentials, or logging paths |

## Current host blocker

The VPS currently reports:

- cgroup v2 mounted read/write with CPU, memory, and PIDs controllers.
- `runsc release-20261225.0` Docker runtime feature advertisement:
  `cgroup.v2=false`, `systemd=false`.
- `system.slice` reports `Delegate=no`.

Therefore, cgroup-backed memory/swap/PID enforcement is **BLOCKED / NOT_PROVEN**
on that host. A cgroup path or OCI resource object is configuration, not proof
that runsc applied it. Do not set `CapabilityReport.enforced_controls` from
these observations.

## Execution protocol

1. Use a disposable Linux host with no tenant workloads or production secrets.
2. Confirm runsc build provenance and advertised cgroup mode before testing.
3. Run unit tests first.
4. Run the opt-in suite only after confirming the host is disposable:
   `ZEN_REAL_RUNSC=1 PYTHONPATH=src python3 -m pytest -q tests/test_gvisor_real_runsc.py`.
5. Preserve each test result and host evidence separately. A failure caused by
   cgroup incompatibility must remain a failure; do not bypass the cgroup path
   to make the suite green.
6. Do not change Docker's default runtime, systemd delegation, host cgroup
   configuration, or install/replace runsc as part of this test suite.

## Explicitly not covered yet

- Memory pressure/OOM behavior under an independently verified memory cgroup.
- PID/task pressure and cleanup of all host-side Sentry/Gofer threads.
- Aggregate CPU bandwidth quota (the current OCI configuration uses
  per-process `RLIMIT_CPU`, not a cgroup CPU quota).
- Cross-sandbox filesystem, network, process, and secret non-interference.
- Secret delivery from a future secret broker or descriptor-based injection.
- Host-level audit of every Sentry and Gofer process after termination.

These remain **NOT_TESTED**. The production `GVisorBackend` remains fail-closed
and declares no enforced controls until the evidence standard is satisfied.
