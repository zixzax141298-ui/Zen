# Delegated cgroup-v2 runtime integration

**Status:** implementation candidate; host enforcement remains `NOT_VERIFIED`.

## Purpose

Connect the existing delegated cgroup manager to `GVisorBackend` without
relying on runsc to create or place cgroups. The supervisor remains outside
the workload child. Each sandbox receives a child cgroup under an
operator-provisioned delegated parent.

## Runtime contract

1. Configure `ZEN_DELEGATED_CGROUP_ROOT` to an absolute, canonical path below
   `/sys/fs/cgroup`.
2. The parent must be a cgroup-v2 directory, contain no direct processes, and
   expose `cpu`, `memory`, and `pids` in `cgroup.controllers`.
3. ZEN enables the required controllers in the parent, creates a unique
   `zen-*` child, applies `cpu.max`, `memory.max`, `memory.swap.max=0`, and
   `pids.max`, then reads all values back.
4. ZEN starts `cgroup_exec.py` as the child of the supervisor. The launcher
   joins its own PID to the child cgroup before replacing itself with `runsc`.
   No shell is used. The Python interpreter is started with `-I -S` to ignore
   user and site startup hooks.
5. The supervisor remains outside the child cgroup. The runsc process and its
   descendants inherit the child's membership unless a runtime component
   explicitly migrates itself; the real-runsc test must observe this on the
   target host.
6. After runsc lifecycle verification/deletion, ZEN writes `1` to
   `cgroup.kill`, waits for `cgroup.events populated=0`, then removes the empty
   child. A failed or unverified step retains the cgroup and state directory
   and turns a pending success into a failure.

The OCI `linux.cgroupsPath` field is deliberately omitted in this integration.
The host-side launcher owns placement before `runsc` executes. This avoids
assuming cgroup-v2 support from runsc metadata and avoids asking runsc to
create a child that ZEN has already provisioned.

## Configuration boundary

The service manager/operator, not ZEN, must provision and delegate the parent.
ZEN does not install a systemd unit, alter `Delegate=`, change host cgroup
controllers outside the configured parent, or mutate the VPS. The configured
parent must be dedicated to ZEN and must have no direct processes. Do not use a
shared user/session cgroup as a production tenancy boundary.

Example environment setting (path is illustrative; verify the actual service
hierarchy before use):

```bash
ZEN_DELEGATED_CGROUP_ROOT=/sys/fs/cgroup/<dedicated-delegated-parent>
```

## Evidence and limitations

- Unit tests verify path checks, policy limit readback logic, pre-exec PID
  identity preservation, attach failure behavior, and cleanup failure handling.
- The real-runsc acceptance suite requires root, a disposable Linux host,
  `runsc`, `gcc`, and `ZEN_DELEGATED_CGROUP_ROOT`.
- The resource-pressure suite is separate and opt-in. It must verify memory
  OOM/PID pressure under the delegated child and supervisor survival.
- `pids.max` limits host tasks in the cgroup; it is not an exact guest-process
  count.
- Cgroup configuration readback is not proof of CPU/memory/PID enforcement
  under load.
- `CapabilityReport.enforced_controls` remains empty. Production execution
  remains fail-closed until independent evidence supports every required
  control on the exact target host and policy.
