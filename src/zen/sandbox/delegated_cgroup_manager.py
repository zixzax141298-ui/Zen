"""Explicit delegated cgroup-v2 parent and per-sandbox resource ownership.

The delegated root must be provisioned by the service manager. This module
never creates or changes the host's service hierarchy and never claims
workload enforcement until the workload is attached and observed separately.
"""

from __future__ import annotations

import re
import time
from dataclasses import dataclass
from pathlib import Path

from .policy import SandboxPolicy
from .resource_manager import limits_for_policy

_ID = re.compile(r"zen-[A-Za-z0-9_-]{1,58}\Z")
_CONTROLLERS = ("cpu", "memory", "pids")


class DelegatedCgroupError(RuntimeError):
    """A delegated cgroup operation could not be safely completed."""


@dataclass(frozen=True, slots=True)
class DelegatedCgroup:
    sandbox_id: str
    parent: Path
    path: Path
    relative_path: str
    configured: tuple[str, ...]


class DelegatedCgroupManager:
    """Manage children under an already delegated cgroup-v2 directory."""

    def __init__(
        self, delegated_root: Path, mount_root: Path = Path("/sys/fs/cgroup")
    ) -> None:
        self.root = Path(delegated_root)
        self.mount_root = Path(mount_root)

    @staticmethod
    def _read(path: Path) -> str:
        try:
            value = path.read_text(encoding="ascii").strip()
        except OSError as exc:
            raise DelegatedCgroupError(f"cannot read {path.name}") from exc
        if "\x00" in value:
            raise DelegatedCgroupError(f"invalid {path.name}")
        return value

    @staticmethod
    def _write(path: Path, value: str) -> None:
        try:
            with path.open("w", encoding="ascii") as stream:
                stream.write(value)
        except OSError as exc:
            raise DelegatedCgroupError(f"cannot write {path.name}") from exc

    def prepare_parent(self) -> Path:
        try:
            root = self.root.resolve(strict=True)
        except (OSError, RuntimeError, ValueError) as exc:
            raise DelegatedCgroupError("delegated root is unavailable") from exc
        if not root.is_dir():
            raise DelegatedCgroupError("delegated root is not a directory")
        required = {"cgroup.controllers", "cgroup.subtree_control", "cgroup.procs"}
        if not all((root / name).is_file() for name in required):
            raise DelegatedCgroupError("delegated root is not a cgroup-v2 directory")
        available = set(self._read(root / "cgroup.controllers").split())
        if not set(_CONTROLLERS).issubset(available):
            raise DelegatedCgroupError("required cgroup controllers are unavailable")
        if self._read(root / "cgroup.procs") not in ("", "0"):
            raise DelegatedCgroupError("delegated parent must not contain processes")
        enabled = set(self._read(root / "cgroup.subtree_control").split())
        missing = set(_CONTROLLERS) - enabled
        if missing:
            self._write(
                root / "cgroup.subtree_control",
                " ".join(f"+{x}" for x in sorted(missing)),
            )
        observed = set(self._read(root / "cgroup.subtree_control").split())
        if not set(_CONTROLLERS).issubset(observed):
            raise DelegatedCgroupError("controller delegation could not be verified")
        return root

    def create(self, sandbox_id: str, policy: SandboxPolicy) -> DelegatedCgroup:
        if type(sandbox_id) is not str or not _ID.fullmatch(sandbox_id):
            raise DelegatedCgroupError("invalid sandbox id")
        if type(policy) is not SandboxPolicy:
            raise TypeError("policy must be a SandboxPolicy")
        parent = self.prepare_parent()
        try:
            mount_root = self.mount_root.resolve(strict=True)
            parent.relative_to(mount_root)
        except (OSError, RuntimeError, ValueError) as exc:
            raise DelegatedCgroupError(
                "delegated parent is outside the configured cgroup mount"
            ) from exc
        child = parent / sandbox_id
        try:
            child.mkdir(mode=0o700)
        except OSError as exc:
            raise DelegatedCgroupError("cannot create sandbox cgroup") from exc
        try:
            limits = limits_for_policy(policy)
            values = {
                "cpu.max": (
                    f"{limits.cpu_quota_microseconds} {limits.cpu_period_microseconds}"
                ),
                "memory.max": str(limits.memory_bytes),
                "memory.swap.max": "0",
                "pids.max": str(limits.pids),
            }
            for name, value in values.items():
                self._write(child / name, value)
            matched = tuple(
                name
                for name, value in values.items()
                if self._read(child / name) == value
            )
            if len(matched) != len(values):
                raise DelegatedCgroupError("sandbox cgroup resource readback mismatch")
            relative_path = str(child.relative_to(mount_root))
            return DelegatedCgroup(sandbox_id, parent, child, relative_path, matched)
        except Exception:
            # Never recursively remove a cgroup or delete unrelated contents.
            try:
                child.rmdir()
            except OSError:
                pass
            raise

    def terminate_all(
        self, cgroup: DelegatedCgroup, *, timeout_seconds: float = 2.0
    ) -> bool:
        """Use cgroup.kill and verify populated=0; never infer success from write."""
        if type(cgroup) is not DelegatedCgroup:
            raise TypeError("cgroup must be a DelegatedCgroup")
        if type(timeout_seconds) not in (int, float) or timeout_seconds <= 0:
            raise ValueError("timeout_seconds must be positive")
        try:
            root = self.mount_root.resolve(strict=True)
            parent = self.root.resolve(strict=True)
            child = cgroup.path.resolve(strict=True)
            child.relative_to(root)
            if (
                child.parent != parent
                or cgroup.parent.resolve(strict=True) != parent
                or child.name != cgroup.sandbox_id
            ):
                raise DelegatedCgroupError("cgroup path escaped delegated parent")
            kill_file = child / "cgroup.kill"
            if not kill_file.is_file():
                raise DelegatedCgroupError("cgroup.kill is unavailable")
            self._write(kill_file, "1")
        except (OSError, RuntimeError, ValueError) as exc:
            if isinstance(exc, DelegatedCgroupError):
                raise
            raise DelegatedCgroupError(
                "cannot request cgroup-wide termination"
            ) from exc

        deadline = time.monotonic() + float(timeout_seconds)
        while True:
            try:
                events = dict(
                    line.split()
                    for line in self._read(child / "cgroup.events").splitlines()
                )
            except (OSError, ValueError) as exc:
                raise DelegatedCgroupError("cannot verify cgroup termination") from exc
            if events.get("populated") == "0":
                return True
            if time.monotonic() >= deadline:
                return False
            time.sleep(min(0.02, max(0.0, deadline - time.monotonic())))

    def remove_empty(self, cgroup: DelegatedCgroup) -> bool:
        if type(cgroup) is not DelegatedCgroup:
            raise TypeError("cgroup must be a DelegatedCgroup")
        try:
            root = self.root.resolve(strict=True)
            mount_root = self.mount_root.resolve(strict=True)
            root.relative_to(mount_root)
            child = cgroup.path.resolve(strict=True)
            if child.parent != root or child.name != cgroup.sandbox_id:
                raise DelegatedCgroupError("cgroup path escaped delegated root")
            try:
                events = dict(
                    line.split()
                    for line in self._read(child / "cgroup.events").splitlines()
                )
            except ValueError as exc:
                raise DelegatedCgroupError("invalid cgroup.events") from exc
            if events.get("populated") != "0":
                return False
            if self._read(child / "cgroup.procs") not in ("", "0"):
                return False
            child.rmdir()
            return True
        except FileNotFoundError:
            return True
        except OSError as exc:
            raise DelegatedCgroupError("cannot remove sandbox cgroup") from exc
