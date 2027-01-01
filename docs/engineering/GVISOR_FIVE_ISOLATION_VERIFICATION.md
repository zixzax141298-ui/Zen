# ZEN gVisor Five-Isolation Verification

**Status:** REAL-RUNSC BASELINE VERIFIED ON VPS — bounded evidence only  
**PR:** #121  
**Verified test commit:** `57515836ce0d7c2c6940e368120be2cf23519a58`  
**Follow-up formatting commit:** `390a9692b1d5d4c26583fe3e645778f7d72a6d12`  
**Main baseline:** PR #118 merge commit `321782008055e33908cd7fc763a5c0cd90685d5b`

This document records the exact real-runsc probes executed on the VPS. A passing
probe is evidence only for the behavior and workload it exercises. It is not a
security certification and does not make the production backend executable.

## Verification results

The VPS run at test commit `57515836ce0d7c2c6940e368120be2cf23519a58`
reported:

- Python syntax: PASS.
- Real-runsc collection: 12 tests collected.
- Backend unit tests: 60 passed.
- Real-runsc acceptance probes: 12 passed, 0 failed, 0 skipped.
- Real-runsc process exit code: 0.
- Final Git worktree: clean.

The subsequent commit `390a9692b1d5d4c26583fe3e645778f7d72a6d12`
only applies Ruff formatting to the already-tested real-runsc test file.
GitHub Actions must be rerun against this newer HEAD before merge.

## Five-control matrix

| Control | Required boundary | VPS probe result | Evidence limit |
|---|---|---|---|
| Process | Guest PID namespace and lifecycle | Host PID absent in guest; success, nonzero exit, timeout and verified stop passed | Does not prove absence of every host-side Sentry/Gofer leak |
| Filesystem | Explicit workspace only; read-only rootfs | Host sentinel and peer-workspace sentinel absent; root write denied; production workspace `noexec` verified | Does not prove every path, mount, symlink, race, or kernel attack surface |
| Network | Default deny; no host networking | Outbound TCP probe blocked | One destination/protocol is not a complete egress policy audit |
| Resources | CPU, memory, swap, task and wall-clock bounds | Per-process CPU-time limit passed; live cgroup values and removal observed | Memory/PID pressure and aggregate CPU bandwidth are not tested |
| Secrets | No ambient host credentials | Host-only environment sentinel absent in guest | Does not cover every secret source, file descriptor, mounted credential, or logging path |

## Cgroup v2 evidence and metadata discrepancy

The direct-runsc VPS probe observed the exact workload cgroup while the
sleeping workload was active:

- `memory.max=268435456` (256 MiB).
- `memory.swap.max=0`.
- `pids.max=256`.
- `pids.current` and `cgroup.procs` were readable while populated.
- The cgroup path matched the OCI `linux.cgroupsPath` and runsc container ID.
- The cgroup directory was absent after the workload completed and cleanup ran.

This is positive evidence that the direct `runsc` path created, configured,
populated, and removed a cgroup v2 workload directory on this VPS for the
tested idle/sleep workload. It is stronger than merely inspecting OCI JSON.

A separate earlier Docker runtime feature report advertised
`cgroup.v2=false` and `systemd=false`; `system.slice` also reported
`Delegate=no`. Those observations are a metadata/configuration discrepancy
that still needs explanation. They do not negate the direct-runsc observations,
because ZEN invokes `runsc` directly rather than through Docker. Do not
interpret the metadata report as proof that direct-runsc cgroup v2 failed.

**Still NOT_PROVEN:** memory limit behavior under memory pressure, PID limit
behavior under fork pressure, aggregate CPU bandwidth enforcement, and
supervisor survival when the sandbox cgroup reaches its limits.

## Follow-up architecture note

The cgroup evidence above is historical and refers to the earlier direct-runsc
OCI `cgroupsPath` layout. The delegated-cgroup integration branch replaces
that placement path with a pre-exec host-side cgroup attachment under an
operator-provisioned parent. Historical observations do not prove the new
launcher, delegated parent, cgroup-wide kill, or cleanup path. Re-run the
updated real-runsc and resource-pressure suites against the exact new commit
before carrying any cgroup enforcement claim forward.

## Execution and security boundaries

1. Run the real-runsc suite only on a disposable Linux host with no tenant
   workloads or production secrets.
2. Run unit tests before the opt-in real-runsc suite.
3. The test harness opens the execution gate only in its test-only backend.
4. The workspace `noexec` mutation is confined to a validated private
   temporary OCI bundle; the production `noexec` behavior is tested separately.
5. Do not change Docker's default runtime, systemd delegation, host cgroup
   configuration, or install/replace runsc as part of this test suite.
6. Do not bypass a failing cgroup path to make a test green.

Production `GVisorBackend.probe()` continues to return an empty
`enforced_controls` set. No control may be marked PROVEN solely from these
bounded probes.

## Explicitly not tested

- Memory pressure/OOM behavior under the workload cgroup.
- PID/task pressure and complete Sentry/Gofer thread cleanup under pressure.
- Aggregate CPU bandwidth quota; current OCI configuration uses per-process
  `RLIMIT_CPU`, not a cgroup CPU quota.
- Simultaneous cross-sandbox process, filesystem, network, and secret
  non-interference.
- Secret delivery through a future secret broker or descriptor-based injection.
- Host-level audit of every Sentry and Gofer process after termination.
- Adversarial syscall, kernel attack-surface, and sustained concurrency testing.

These remain **NOT_TESTED**. Production execution remains fail-closed until
each required control has independent, host-specific enforcement evidence.
