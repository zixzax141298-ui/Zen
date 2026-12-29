"""Opt-in, observe-only harness for a future Owner-approved OOM test.

This module never starts a workload, allocates memory, writes to a cgroup,
changes swap or kernel settings, or sends a signal. It refuses to observe
unless an explicit guard is set and every preflight check passes. The workload
is started separately by the operator; see docs/sandbox/OOM_ASSURANCE.md.
"""

from __future__ import annotations

import argparse
import os
import sys
from pathlib import Path
from typing import Mapping, Sequence

from .oom_observer import (
    EvidenceWriter,
    ObserverConfig,
    OOMObserver,
    build_metadata,
    read_cgroup,
    read_host,
    read_process,
    write_manifest,
)

GUARD_VARIABLE = "ZEN_OOM_STRESS"
GUARD_VALUE = "I_HAVE_OWNER_APPROVAL"
# Ceilings for a test. Changing them is a resource-limit change.
MAX_APPROVED_MEMORY_BYTES = 256 * 1024 * 1024
MAX_APPROVED_PIDS = 256
HOST_HEADROOM_BYTES = 512 * 1024 * 1024


def preflight(
    config: ObserverConfig,
    *,
    env: Mapping[str, str],
    supervisor_pid: int,
) -> list[str]:
    """Return every reason the test must not run. Empty means it may."""
    problems: list[str] = []
    if env.get(GUARD_VARIABLE) != GUARD_VALUE:
        problems.append(f"{GUARD_VARIABLE} guard is not set")

    cgroup, root = config.cgroup_path, config.cgroup_root
    if cgroup == root or root not in cgroup.parents or ".." in cgroup.parts:
        problems.append("cgroup is not a dedicated child of the cgroup root")

    values, _ = read_cgroup(cgroup)
    limit = values["memory.max"]
    if not isinstance(limit, int) or not 0 < limit <= MAX_APPROVED_MEMORY_BYTES:
        problems.append("memory.max is unset, unreadable, or above the approved cap")
    if values["memory.swap.max"] != 0:
        problems.append("memory.swap.max is not verified as 0")
    pids = values["pids.max"]
    if not isinstance(pids, int) or not 0 < pids <= MAX_APPROVED_PIDS:
        problems.append("pids.max is unset, unreadable, or above the approved cap")
    events = values["cgroup.events"]
    if events is None or events["populated"] != 0:
        problems.append("cgroup is not verified as empty before the test")

    available = read_host(config.proc_root)["mem_available_bytes"]
    needed = (limit if isinstance(limit, int) else MAX_APPROVED_MEMORY_BYTES)
    if available is None or available < needed + HOST_HEADROOM_BYTES:
        problems.append("host memory headroom is insufficient or unknown")

    membership = read_process(config.proc_root, supervisor_pid).cgroup
    if membership is None or root not in cgroup.parents:
        problems.append("supervisor cgroup membership is unknown")
    else:
        workload = "/" + cgroup.relative_to(root).as_posix()
        if membership == workload or membership.startswith(workload + "/"):
            problems.append("supervisor is inside the workload cgroup")
    return problems


def main(argv: Sequence[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Observe a prepared OOM test cgroup")
    parser.add_argument("--cgroup", type=Path, required=True)
    parser.add_argument("--parent-cgroup", type=Path)
    parser.add_argument("--container-id", required=True)
    parser.add_argument("--output", type=Path, required=True, help="new directory")
    parser.add_argument("--commit-sha", required=True)
    parser.add_argument("--runsc-version", required=True)
    parser.add_argument("--timeout", type=float, default=60.0)
    args = parser.parse_args(argv)

    config = ObserverConfig(
        container_id=args.container_id,
        cgroup_path=args.cgroup,
        parent_cgroup=args.parent_cgroup,
        timeout_seconds=args.timeout,
    )
    problems = preflight(config, env=os.environ, supervisor_pid=os.getpid())
    if problems:
        for problem in problems:
            print(f"BLOCKED {problem}", file=sys.stderr)
        return 2

    values, _ = read_cgroup(config.cgroup_path)
    args.output.mkdir(mode=0o700)
    writer = EvidenceWriter(args.output / "oom.jsonl", config.max_evidence_bytes)
    try:
        writer.write(
            build_metadata(
                config,
                commit_sha=args.commit_sha,
                runsc_version=args.runsc_version,
                test_environment="owner-approved OOM test",
                resource_limits={
                    "memory.max": values["memory.max"],
                    "pids.max": values["pids.max"],
                },
            )
        )
        observer = OOMObserver(config, writer)
        observer.track("supervisor", os.getpid())
        observer.sample()  # baseline, before the operator starts the workload
        print("READY start the workload now", flush=True)

        seen_populated = False

        def finished() -> bool:
            nonlocal seen_populated
            events = read_cgroup(config.cgroup_path)[0]["cgroup.events"]
            if events is None:
                return False
            seen_populated = seen_populated or events["populated"] == 1
            return seen_populated and events["populated"] == 0

        summary = observer.run(finished)
    finally:
        writer.close()
    write_manifest(args.output, ["oom.jsonl"])
    print(f"classification={','.join(summary.classification)}")
    print(f"evidence_complete={summary.complete}")
    return 0 if summary.complete else 1


if __name__ == "__main__":
    sys.exit(main())
