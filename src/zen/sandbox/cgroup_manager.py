"""Read-only cgroup v2 verification for runsc-managed sandbox cgroups.

runsc owns cgroup creation and deletion in the current backend. This module
never creates directories, writes controller files, moves processes, or kills
tasks. It verifies observed configuration and deliberately does not equate
configured limits with enforcement under load.
"""

from __future__ import annotations

import re
from dataclasses import dataclass
from pathlib import Path

from .policy import SandboxPolicy
from .resource_manager import limits_for_policy

_CONTAINER_ID = re.compile(r"zen-[A-Za-z0-9_.-]{1,60}\Z")
_MAX_READ_BYTES = 4096


class CgroupObservationError(RuntimeError):
    """Raised when a cgroup cannot be safely observed."""


@dataclass(frozen=True, slots=True)
class CgroupV2Snapshot:
    container_id: str
    path: Path
    cpu_max: str
    memory_max: str
    memory_swap_max: str
    pids_max: str
    populated: int | None
    matched_limits: tuple[str, ...]

    @property
    def configuration_status(self) -> str:
        return "MATCHED" if len(self.matched_limits) == 4 else "UNKNOWN"

    def evidence_lines(self) -> tuple[str, ...]:
        lines = [
            f"OBSERVED cgroup_path={self.path}",
            f"OBSERVED cgroup_cpu_max={self.cpu_max}",
            f"OBSERVED cgroup_memory_max={self.memory_max}",
            f"OBSERVED cgroup_memory_swap_max={self.memory_swap_max}",
            f"OBSERVED cgroup_pids_max={self.pids_max}",
            f"OBSERVED cgroup_populated={self.populated if self.populated is not None else 'UNKNOWN'}",
            f"OBSERVED cgroup_limit_configuration={self.configuration_status}",
        ]
        lines.extend(
            f"OBSERVED cgroup_limit_match={name}" for name in self.matched_limits
        )
        lines.append(
            "NOTICE: configuration readback is not workload-under-load enforcement proof"
        )
        return tuple(lines)


class CgroupV2Manager:
    """Inspect one direct-child cgroup created by runsc; read-only by design."""

    def __init__(self, root: Path = Path("/sys/fs/cgroup")) -> None:
        self.root = Path(root)

    @staticmethod
    def _read(path: Path) -> str:
        try:
            with path.open("rb") as handle:
                data = handle.read(_MAX_READ_BYTES + 1)
        except OSError as exc:
            raise CgroupObservationError(
                f"cannot read cgroup file: {path.name}"
            ) from exc
        if len(data) > _MAX_READ_BYTES:
            raise CgroupObservationError(f"cgroup file too large: {path.name}")
        try:
            value = data.decode("ascii").strip()
        except UnicodeDecodeError as exc:
            raise CgroupObservationError(f"invalid cgroup file: {path.name}") from exc
        if not value or "\x00" in value:
            raise CgroupObservationError(f"empty or invalid cgroup file: {path.name}")
        return value

    def inspect(self, container_id: str, policy: SandboxPolicy) -> CgroupV2Snapshot:
        if type(container_id) is not str or not _CONTAINER_ID.fullmatch(container_id):
            raise CgroupObservationError("invalid sandbox container id")
        if type(policy) is not SandboxPolicy:
            raise TypeError("policy must be a SandboxPolicy")

        try:
            root = self.root.resolve(strict=True)
            path = root / container_id
            resolved = path.resolve(strict=True)
        except (OSError, RuntimeError, ValueError) as exc:
            raise CgroupObservationError(
                "cgroup root or sandbox cgroup is unavailable"
            ) from exc

        if resolved.parent != root or resolved != path:
            raise CgroupObservationError(
                "sandbox cgroup must be a direct, non-symlink child"
            )
        if not (resolved / "cgroup.procs").is_file():
            raise CgroupObservationError("path is not a cgroup v2 directory")

        values = {
            name: self._read(resolved / name)
            for name in ("cpu.max", "memory.max", "memory.swap.max", "pids.max")
        }
        try:
            events = self._read(resolved / "cgroup.events")
            event_map = {}
            for line in events.splitlines():
                parts = line.split()
                if len(parts) != 2 or not parts[1].isdigit():
                    raise ValueError
                event_map[parts[0]] = int(parts[1])
            populated = event_map["populated"]
            if populated not in (0, 1):
                raise ValueError
        except (KeyError, ValueError):
            populated = None

        limits = limits_for_policy(policy)
        expected_cpu = (
            f"{limits.cpu_quota_microseconds} {limits.cpu_period_microseconds}"
        )
        expected = {
            "cpu.max": expected_cpu,
            "memory.max": str(limits.memory_bytes),
            "memory.swap.max": "0",
            "pids.max": str(limits.pids),
        }
        matched = tuple(
            name for name, value in expected.items() if values[name] == value
        )
        return CgroupV2Snapshot(
            container_id=container_id,
            path=resolved,
            cpu_max=values["cpu.max"],
            memory_max=values["memory.max"],
            memory_swap_max=values["memory.swap.max"],
            pids_max=values["pids.max"],
            populated=populated,
            matched_limits=matched,
        )
