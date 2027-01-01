# systemd delegated cgroup-v2 bootstrap

**Status:** implementation candidate; host acceptance remains `NOT_TESTED`.

## Problem

A systemd service process initially resides directly in its service cgroup.
Under cgroup v2's no-internal-process rule, that cgroup cannot enable domain
controllers for children while a process remains directly inside it. The
service must move its own supervisor process into a child cgroup before it
enables `cpu`, `memory`, and `pids` for sandbox children.

The local systemd 255 host inspection did not establish support for
`DelegateSubgroup=`. This implementation therefore uses the documented
`Delegate=cpu memory pids` interface and performs the subgroup move in a small
Python bootstrap. It does not depend on `DelegateSubgroup=`.

## Files

- `src/zen/sandbox/cgroup_supervisor.py` validates the service cgroup, moves
  its own PID into `supervisor`, verifies that the parent is empty, enables
  child controllers, reads them back, and replaces itself with the agent.
- `packaging/systemd/zen-sandbox.service` is a service template for a rootful
  gVisor agent. It is not enabled or installed automatically.
- `packaging/systemd/zen-sandbox.env.example` shows the required JSON argv
  configuration. It is not a credential file and must be copied to
 `/etc/zen/zen-sandbox.env` by an operator after the agent executable exists.
- `tests/test_cgroup_supervisor.py` exercises bootstrap ordering and fail-closed
  validation using a fake cgroup filesystem. It does not prove kernel behavior.

## Bootstrap invariants

1. The configured root is absolute, canonical, symlink-free, below the cgroup
   mount, and exactly matches `/proc/self/cgroup` unified membership.
2. The root is a cgroup-v2 `domain` cgroup and exposes `cpu`, `memory`, and
   `pids`.
3. Before creating a subgroup, the root's direct process list contains only
   the bootstrap PID. Any additional PID is a hard failure.
4. The bootstrap creates a new `supervisor` child, moves its own PID there,
   reads back membership, and verifies the parent has no direct processes.
5. Only then does it enable `+cpu +memory +pids` and verify the readback.
6. The agent command is a JSON array of exact strings; its executable path must
   be absolute. No shell or command-string evaluation is used.
7. Any missing, ambiguous, or unverifiable condition returns a non-zero status.
   The bootstrap does not fall back to host execution or another runtime.

## Operator configuration

The service unit assumes the default `system.slice` placement and therefore
uses `/sys/fs/cgroup/system.slice/zen-sandbox.service` as its delegated root.
If the unit is moved to another slice, update the unit's `--root` argument and
verify the exact path against `/proc/self/cgroup` before activation.

The operator must:

1. Install the bootstrap at `/usr/lib/zen/cgroup_supervisor.py`.
2. Install the reviewed ZEN agent executable at the path configured in
   `/etc/zen/zen-sandbox.env`.
3. Copy `zen-sandbox.env.example` to `/etc/zen/zen-sandbox.env` and set
   `ZEN_SANDBOX_AGENT_ARGV_JSON` to a JSON array containing the exact agent
   executable and arguments.
4. Install the service unit as `/etc/systemd/system/zen-sandbox.service`, run `systemd-analyze verify`,
   and inspect the resulting cgroup path before starting it.
5. Confirm the service has `Delegate=cpu memory pids`, that the supervisor PID
   is under the `supervisor` child, and that the service cgroup atself has no
   direct PIDs and exposes the required subtree controllers.

The current repository baseline does not yet contain a production ZEN agent
executable at `/usr/local/libexec/zen/zen-sandbox-agent`. Consequently the
example unit is not deployable as is. Do not enable it until the actual agent
entry point and installation layout are implemented and reviewed.

## Security and verification limits

- The service runs as root because the current runsc path is rootful. This is a
  privileged host component and must be restricted to trusted ZEN agent code.
- `NoNewPrivileges=yes`, a private temporary directory, a restrictive umask,
  and control-group delegation are configured. Additional systemd filesystem
  and capability restrictions require testing against the exact gVisor and
  workspace layout before being added.
- The bootstrap unit tests use ordinary files and mocked cgroup writes. They do
  not prove cgroup-v2 kernel semantics, systemd delegation, gVisor process
  placement, resource enforcement, or customer isolation.
- Real acceptance must run on the exact Linux host with the installed systemd
  unit, runsc, and delegated cgroup parent. OOM/resource-pressure tests remain
  restricted to a disposable Linux runner/host.
- `CapabilityReport.enforced_controls` must remain empty until independent
  evidence proves every required control for the exact host and policy.
