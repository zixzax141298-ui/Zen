# gVisor OOM Assurance

**Status:** observer `IMPLEMENTED`; OS-level OOM handling `NOT_TESTED`.
**Owner approval is required before any real OOM test.**

## 1. Historical problem

Source: the Owner's report of a VPS campaign (run `20261229T181004Z`). The
artifacts are not in this repository and were not re-inspected, so these are
`HISTORICAL` reported observations:

- The workload reached about 116 MiB under a 128 MiB OCI memory limit, with
  `memory.swap.max` 0.
- The kernel logged `gvisor_sentry invoked oom-killer`, the memcg OOM killed
  `gvisor_sentry`, and `runsc` exited 137.
- The last `memory.events` snapshot could not show whether an OOM had happened,
  because the cgroup was already gone.
- It was **not** shown that the ZEN supervisor survived or cleaned up.

`DERIVED`: the memcg limit covers the Sentry as well as the guest workload, so
the usable guest memory is lower than the configured limit. How much lower is
`UNKNOWN`.

## 2. Delegated cgroup runtime integration

The delegated-cgroup integration now provides the following implementation
path in `gvisor_backend.py` and `delegated_cgroup_manager.py`:

- A service manager/operator provisions an empty delegated cgroup-v2 parent.
  ZEN does not create or alter the host service hierarchy.
- `ZEN_DELEGATED_CGROUP_ROOT` selects that parent. The manager verifies the
  parent is beneath `/sys/fs/cgroup`, has `cpu`, `memory`, and `pids`
  controllers, and has no direct processes before enabling child controllers.
- A per-sandbox child is created and CPU, memory, swap, and host-task limits are
  written and read back before the workload starts.
- A small isolated Python launcher moves its own PID into the child cgroup
  before `execve` replaces it with `runsc`. This avoids the post-`Popen` race;
  runsc descendants inherit the cgroup unless the runtime explicitly migrates
  them elsewhere.
- Cleanup requests `cgroup.kill`, waits for `cgroup.events populated=0`, and
  removes the child only after the empty state is verified. Failed cleanup
  retains the cgroup and state directory and cancels a pending successful
  result.
- The OCI `linux.cgroupsPath` is intentionally omitted for this path: ZEN
  performs host-side placement before runsc starts rather than relying on
  runsc's reported cgroup-v2 support. OCI resource fields remain configuration
  metadata; kernel cgroup readback is recorded separately.

`GVisorBackend.probe()` still declares an empty `enforced_controls` set and
rejects production execution. Code integration and unit tests do not establish
host enforcement. The delegated parent must be provisioned and validated on
the target host, and the real-runsc/resource-pressure suites must pass there
before any control can be considered proven. This PR does not provision or
modify a VPS service unit.

## 3. Observer

`src/zen/sandbox/oom_observer.py` reads one cgroup v2 directory, optionally a
dedicated parent cgroup, and `/proc` for the PIDs it is told to track. It never
writes to a cgroup and never sends a signal. It cannot prevent an OOM kill.

- Take the first sample **before** the workload starts.
- Supply `parent_cgroup` to keep counters after `runsc delete` removes the
  workload cgroup. `DERIVED` from cgroup v2 semantics: a parent's
  `memory.events` includes descendant events unless mounted with
  `memory_localevents`. Use a parent dedicated to one run, or counts cannot be
  attributed. Real-kernel behavior here is `NOT_TESTED`.
- Polling is bounded: interval 0.01 to 5 s (default 0.1), timeout at most 600 s.
- A short event can fall between samples. Counters persist, process exits and
  peak usage can be missed.

## 4. Evidence

JSONL records of type `metadata`, `sample` and `summary`, created with mode
0600 and never overwritten, bounded in size. A truncated file is marked
incomplete. `write_manifest` produces `SHA256SUMS`; check it with
`sha256sum -c SHA256SUMS`. A checksum shows the files did not change after it
was written, not that their content is true.

A value that could not be read is `null` with a status such as `missing` or
`permission_denied`. It is never `0`. No environment variables or workload
output are collected.

## 5. Classification

| Label | Basis |
|---|---|
| `OOM_EVENT_OBSERVED` | `oom` counter rose |
| `OOM_KILL_OBSERVED` | `oom_kill` counter rose |
| `WORKLOAD_EXIT` | workload exit status explicitly recorded, or a tracked workload process was observed alive and later ended |
| `SENTRY_TERMINATION`, `RUNSC_TERMINATION`, `SUPERVISOR_TERMINATION` | process gone, or nonzero exit status |
| `OBSERVER_FAILURE` | observer error or timeout |
| `EVIDENCE_INCOMPLETE` | any missing mandatory fact |
| `UNKNOWN_CAUSE` | abnormal termination without an observed OOM kill |

Exit code 137 alone is never classified as OOM. A termination label is an
observation, not a cause. "No OOM kill" is reported only when all of these hold;
otherwise it is unknown:

- the workload is known to have run (the cgroup was seen populated, a
  workload exit was explicitly recorded, or its tracked process was
  observed alive and later terminated);
- a later sample saw the cgroup unpopulated or removed, so record exit statuses
  **before** the last sample;
- a counter was readable in that sample and is either still zero or had its
  baseline taken before the workload was seen.

`failure_domain` is `none` only when "no OOM kill" was established.

`assess()` returns `PASS` only when all criteria pass: effective memory limit,
counters before and after, a counter change, victim identified from kernel
evidence, supervisor alive and outside the workload cgroup, workload status,
CP-2 cleanup, `populated=0`, container absent, healthy host, and complete
evidence with a valid checksum. A missing fact gives `UNKNOWN`.

`CleanupFacts.container_absent_verified` must come from an independent
`runsc state` check. A successful `runsc delete` is not enough (PR #116).

## 6. Tests

`tests/test_oom_observer.py` uses fixture directories and creates no memory
pressure. It proves observer logic only. One read-only integration test reads
the test process's own cgroup and skips where cgroup v2 is unavailable.
No automated test performs a real OOM.

## 7. Operator procedure (not executed)

`python -m zen.sandbox.oom_harness` is observe-only: it runs preflight checks,
records a baseline, and waits. It does not start or stop the workload, so the
timeout and limits on the workload are the operator's responsibility.

Prerequisites, all approved by the Owner:

1. A disposable or explicitly approved host with cgroup v2, never production.
2. A dedicated parent and child cgroup, prepared by the operator, with
   `memory.max` at most 256 MiB, `memory.swap.max` 0 and `pids.max` at most 256.
3. At least the memory limit plus 512 MiB of available host memory.
4. A workload with no network access and its own wall-clock timeout, started
   inside the child cgroup. How `runsc` is placed there is **not yet
   established** and must be verified without memory pressure first.

Steps: set `ZEN_OOM_STRESS=I_HAVE_OWNER_APPROVAL`, run the harness with
`--cgroup`, `--parent-cgroup`, `--container-id`, `--output`, `--commit-sha` and
`--runsc-version`, wait for `READY`, then start the workload. Afterwards verify
cleanup (CP-2), check host health and the kernel log for the victim, and verify
`SHA256SUMS`. Any failed preflight stops the test.

The harness does not collect exit statuses, kernel logs or cleanup results, so
its output alone can never satisfy `assess()`.

## 8. NOT_TESTED

- Any real OOM, on CI, Termux or VPS.
- Parent-counter survival after `runsc delete` on a real kernel.
- Supervisor survival after a memcg OOM.
- Sentry PID discovery; callers must supply PIDs.
- Placing `runsc` in a prepared cgroup.
