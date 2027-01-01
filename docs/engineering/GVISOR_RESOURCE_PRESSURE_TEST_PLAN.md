# ZEN gVisor Resource-Pressure Verification Plan

**Status:** IMPLEMENTED AS OPT-IN TEST HARNESS — NOT YET EXECUTED  
**PR:** #122 (depends on PR #121)  
**Default behavior:** disabled

This plan adds bounded real-runsc tests for the existing OCI cgroup resource
limits. It does not change production limits or claim enforcement before the
tests pass on a disposable host.

## Resource budgets

| Dimension | Existing configured limit | Pressure workload bound | Required evidence |
|---|---:|---:|---|
| Memory | 256 MiB (memory.max) | One guest allocation/touch workload capped at 384 MiB; execution timeout 15 seconds | memory.events increments oom and oom_kill; stop verified; cgroup removed |
| Host tasks | 256 host tasks (pids.max) | One test-only host helper moved into the live workload cgroup; at most 320 fork attempts; children sleep 1.5 seconds; guest timeout 15 seconds | pids.events max increments; observed pids.current never exceeds 256; stop verified; cgroup removed |

The observer first waits for the workload cgroup to appear, records the
initial memory and PID event counters, and only then publishes a readiness
marker in the private workspace. Both guest workloads block on that marker, so
the pressure cannot begin before the baseline has been captured.

The memory test runs a guest allocation workload against the existing 256 MiB
cgroup limit. The 384 MiB allocation is intended to exceed that limit and
provoke a cgroup OOM event.

The PID test deliberately does **not** claim that OCI pids.max is a guest
process-count limit. The existing ZEN OCI contract documents pids.max as a
ceiling on host tasks belonging to the sandbox cgroup (Sentry, Gofer, and
threads), not an exact guest process count. To test the kernel controller
without making a false guest-process claim, a small fixed test helper is
started on the host, moves itself into the exact workload cgroup, and makes at
most 320 fork attempts. The helper waits for the observer's baseline-ready marker before forking. It runs only fixed test code, is bounded to
1.5-second children, and must exit before runsc cleanup. This proves the
kernel pids controller rejects additional host tasks in that cgroup; it does
not prove a guest process quota.

## Execution safety

- This suite is separate from the normal 12-probe real-runsc acceptance suite.
- It is opt-in only through ZEN_REAL_RUNSC_RESOURCE_PRESSURE=1 and requires
  ZEN_DELEGATED_CGROUP_ROOT to point to a dedicated empty delegated parent.
- The GitHub Actions workflow runs automatically for relevant pull requests and
  can also be started manually with confirm_bounded_pressure_tests=true.
- Run only on an ephemeral GitHub runner or a disposable Linux host with no
  tenant workloads, production secrets, or unrelated services.
- Do not run this suite on the production host.
- The test helper is trusted, fixed test code. It is not guest/tenant code and
  is never exposed inside the sandbox workspace as an executable workload.
- No Docker daemon, systemd unit, cgroup delegation, or host runtime setting is
  modified by the test harness.
- The harness reads cgroup files and moves only its own helper PID into the
  workload cgroup. It does not manually delete cgroups.
- If stop or cleanup cannot be verified, preserve state and report failure;
  do not forcibly remove the cgroup to make the test green.

## Acceptance criteria

**Memory pressure**
1. The live cgroup reports memory.max=268435456.
2. The event baseline is captured before the guest is released.
3. memory.events shows an increase in both oom and oom_kill.
4. The runsc container stop is independently verified.
5. Cleanup status is PROVEN and the workload cgroup is absent afterward.

**Host-task PID pressure**
1. The live cgroup reports pids.max=256.
2. pids.current approaches but never exceeds 256.
3. The event baseline is captured before the host helper starts forking.
4. pids.events max increases during the bounded host-helper fork pressure.
5. The helper exits, the guest sleep workload is stopped, runsc stop is
   independently verified, cleanup status is PROVEN, and the workload cgroup
   is absent afterward.

A test failure is not to be bypassed. In particular, an OOM event without
verified stop and cgroup cleanup is a failed lifecycle result, not a successful
resource-enforcement result.

## What this does not prove

- A per-guest-process limit; pids.max here is a host-task cgroup ceiling.
- Aggregate CPU bandwidth quota (the current contract uses per-process
  RLIMIT_CPU).
- Supervisor survival under arbitrary host memory exhaustion.
- Cross-sandbox noisy-neighbor isolation.
- Disk quota, I/O bandwidth, or network bandwidth limits.
- Production readiness or security certification.

Production CapabilityReport.enforced_controls must remain empty until the
complete control set has independent enforcement evidence and the required
review is complete.
