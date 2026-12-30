# gVisor workload cgroup

**Status:** `IMPLEMENTED`; enforcement under load `NOT_TESTED`.

Each run names its cgroup `/<container-id>` and configures:

| Setting | Value | Host file (cgroup v2) |
|---|---|---|
| Memory | `SandboxPolicy.max_memory_bytes` | `memory.max` |
| Swap | none | `memory.swap.max = 0` |
| Host tasks | 256 | `pids.max` |

- `pids.max` counts host tasks of the Sentry, gofer and their threads. It is not
  an exact limit on guest processes and does not by itself close gap G-05.
- No CPU quota is set.
- The path is one level below the root. `runsc` removes the directories it
  creates, so a shared parent could not be removed while another run used it.
- `runsc delete` removes the cgroup, so OOM counters in it are lost. Keeping
  them needs a parent cgroup owned by a supervisor, which is not implemented.
- The supervisor is outside the new cgroup by construction. That does not show
  it survives a workload or host OOM.
- A host without the required controllers is expected to fail the run rather
  than execute without limits. This has not been tested.

The real-runsc test reads these files during a sleeping workload and checks
removal afterwards. It creates no memory pressure.
