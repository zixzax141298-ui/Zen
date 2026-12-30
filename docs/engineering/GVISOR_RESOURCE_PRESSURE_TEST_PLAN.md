# ZEN gVisor Resource-Pressure Verification Plan

**Status:** IMPLEMENTED AS OPT-IN TEST HARNESS — NOT YET EXECUTED  
**PR:** #122 (depends on PR #121)  
**Default behavior:** disabled

This plan adds bounded real-runsc tests for the resource controls already
present in the OCI contract. It does not change production limits or claim
that a control is enforced before the tests pass on a disposable host.

## Resource budgets

| Dimension | Existing configured limit | Pressure workload bound | Required evidence |
|---|---:|---:|---|
| Memory | 256 MiB (memory.max) | One guest allocation/touch workload capped at 384 MiB; execution timeout 15 seconds | memory.events increments oom and oom_kill; stop verified; cgroup removed |
| Tasks | 256 host tasks (pids.max) | At most 320 fork attempts; children sleep 1.5 seconds then exit; execution timeout 15 seconds | pids.events max increments; observed pids.current never exceeds 256; stop verified; cgroup removed |

The pressure test runs each workload sequentially, never concurrently. The
memory limit bounds the workload cgroup at 256 MiB; the 384 MiB allocation is
intended to exceed that limit and provoke a cgroup OOM event. The PID test
attempts at most 320 children and relies on the cgroup task ceiling to reject
excess forks. The supervisor remains outside the workload cgroup.

## Execution safety

- This suite is separate from the normal 12-probe real-runsc acceptance suite.
- It is opt-in only through ZEN_REAL_RUNSC_RESOURCE_PRESSURE=1.
- The GitHub Actions workflow is manual-only and requires the operator to set
  confirm_bounded_pressure_tests=true; the default is false.
- Run only on an ephemeral GitHub runner or a disposable Linux host with no
  tenant workloads, production secrets, or unrelated services.
- Do not run this suite on the production host.
- No Docker daemon, systemd unit, cgroup delegation, or host runtime setting is
  modified by the test harness.
- The harness reads cgroup files only. It does not manually delete cgroups.
- If stop or cleanup cannot be verified, preserve state and report failure;
  do not forcibly remove the cgroup to make the test green.

## Acceptance criteria

**Memory pressure**
1. The live cgroup reports memory.max=268435456.
2. memory.events shows an increase in both oom and oom_kill.
3. The runsc container stop is independently verified.
4. Cleanup status is PROVEN and the workload cgroup is absent afterward.

**PID pressure**
1. The live cgroup reports pids.max=256.
2. pids.current approaches but never exceeds 256.
3. pids.events max increases during fork pressure.
4. The guest reaps its children, runsc stop is independently verified, cleanup
   status is PROVEN, and the workload cgroup is absent afterward.

A test failure is not to be bypassed. In particular, an OOM event without
verified stop and cgroup cleanup is a failed lifecycle result, not a successful
resource-enforcement result.

## What this does not prove

- Aggregate CPU bandwidth quota (the current contract uses per-process
  RLIMIT_CPU).
- Supervisor survival under arbitrary host memory exhaustion.
- Cross-sandbox noisy-neighbor isolation.
- Disk quota, I/O bandwidth, or network bandwidth limits.
- Production readiness or security certification.

Production CapabilityReport.enforced_controls must remain empty until the
complete control set has independent enforcement evidence and the required
review is complete.
