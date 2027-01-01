"""Bootstrap a systemd-delegated cgroup-v2 subtree before starting the agent.

The systemd service cgroup initially contains this process. This bootstrap
moves itself into a dedicated child first, then enables cpu/memory/pids on the
now-empty service cgroup. The service cgroup can subsequently own one child
cgroup per sandbox without violating the cgroup-v2 no-internal-process rule.
"""

from __future__ import annotations

import argparse
import json
import os
import re
import sys
from pathlib import Path
from typing import Sequence

_REQUIRED_CONTROLLERS = frozenset({"cpu", "memory", "pids"})
_SUPERVISOR_GROUP = "supervisor"
_MAX_CONTROL_FILE_BYTES = 16 * 1024
_ENV_NAME = re.compile(r"[A-Z_][A-Z0-9_]{0,127}\Z")


class CgroupSupervisorError(RuntimeError):
    """The service cgroup could not be safely delegated."""


def _read_control(path: Path) -> str:
    flags = os.O_RDONLY | getattr(os, "O_CLOEXEC", 0) | getattr(os, "O_NOFOLLOW", 0)
    try:
        fd = os.open(path, flags)
        try:
            chunks = bytearray()
            while len(chunks) <= _MAX_CONTROL_FILE_BYTES:
                chunk = os.read(
                    fd, min(4096, _MAX_CONTROL_FILE_BYTES + 1 - len(chunks))
                )
                if not chunk:
                    break
                chunks.extend(chunk)
        finally:
            os.close(fd)
    except OSError as exc:
        raise CgroupSupervisorError(f"cannot read {path.name}") from exc

    if len(chunks) > _MAX_CONTROL_FILE_BYTES:
        raise CgroupSupervisorError(f"{path.name} exceeds the read bound")
    try:
        value = chunks.decode("ascii").strip()
    except UnicodeDecodeError as exc:
        raise CgroupSupervisorError(f"invalid {path.name}") from exc
    if "\x00" in value:
        raise CgroupSupervisorError(f"invalid {path.name}")
    return value


def _write_control(path: Path, value: str) -> None:
    flags = os.O_WRONLY | getattr(os, "O_CLOEXEC", 0) | getattr(os, "O_NOFOLLOW", 0)
    try:
        fd = os.open(path, flags)
        try:
            payload = value.encode("ascii")
            offset = 0
            while offset < len(payload):
                written = os.write(fd, payload[offset:])
                if written <= 0:
                    raise OSError("short control-file write")
                offset += written
        finally:
            os.close(fd)
    except OSError as exc:
        raise CgroupSupervisorError(f"cannot write {path.name}") from exc


def _unified_cgroup_path(proc_cgroup: str) -> str:
    unified: list[str] = []
    for line in proc_cgroup.splitlines():
        fields = line.split(":", 2)
        if len(fields) == 3 and fields[0] == "0" and fields[1] == "":
            unified.append(fields[2])
    if len(unified) != 1 or not unified[0].startswith("/"):
        raise CgroupSupervisorError("a single unified cgroup-v2 membership is required")
    if "\x00" in unified[0]:
        raise CgroupSupervisorError("invalid process cgroup membership")
    return unified[0]


def _pid_list(value: str) -> set[int]:
    result: set[int] = set()
    for token in value.split():
        if not token.isascii() or not token.isdecimal():
            raise CgroupSupervisorError("invalid cgroup.procs content")
        pid = int(token)
        if pid <= 0:
            raise CgroupSupervisorError("invalid PID in cgroup.procs")
        result.add(pid)
    return result


def _validate_command(command: object) -> tuple[str, ...]:
    if type(command) is not list or not command:
        raise CgroupSupervisorError("agent argv must be a non-empty JSON array")
    if any(type(item) is not str or not item or "\x00" in item for item in command):
        raise CgroupSupervisorError("agent argv contains an invalid argument")
    if not Path(command[0]).is_absolute():
        raise CgroupSupervisorError("agent executable path must be absolute")
    return tuple(command)


def _child_cgroup_names(root: Path) -> set[str]:
    try:
        with os.scandir(root) as entries:
            return {
                entry.name for entry in entries if entry.is_dir(follow_symlinks=False)
            }
    except OSError as exc:
        raise CgroupSupervisorError("cannot inspect delegated child cgroups") from exc


def _create_supervisor_subgroup(root: Path) -> Path:
    supervisor = root / _SUPERVISOR_GROUP
    try:
        supervisor.mkdir(mode=0o700)
    except OSError as exc:
        raise CgroupSupervisorError("cannot create supervisor subgroup") from exc
    return supervisor


def prepare_delegated_root(
    root: Path,
    *,
    mount_root: Path = Path("/sys/fs/cgroup"),
    pid: int | None = None,
    proc_cgroup: str | None = None,
) -> Path:
    """Move this process below ``root`` and enable required child controllers.

    ``pid`` and ``proc_cgroup`` are injectable only to support deterministic
    tests. Production callers use the current process and /proc/self/cgroup.
    """
    if pid is None:
        pid = os.getpid()
    if type(pid) is not int or pid <= 0:
        raise CgroupSupervisorError("invalid supervisor PID")

    configured_root = Path(root)
    configured_mount = Path(mount_root)
    if not configured_root.is_absolute() or not configured_mount.is_absolute():
        raise CgroupSupervisorError("cgroup paths must be absolute")
    if ".." in configured_root.parts or ".." in configured_mount.parts:
        raise CgroupSupervisorError("cgroup paths must not contain traversal")

    try:
        canonical_mount = configured_mount.resolve(strict=True)
        canonical_root = configured_root.resolve(strict=True)
    except (OSError, RuntimeError, ValueError) as exc:
        raise CgroupSupervisorError("delegated cgroup root is unavailable") from exc

    if canonical_mount != configured_mount or canonical_root != configured_root:
        raise CgroupSupervisorError("cgroup paths must be canonical and symlink-free")
    try:
        canonical_root.relative_to(canonical_mount)
    except ValueError as exc:
        raise CgroupSupervisorError("delegated root is outside cgroup mount") from exc
    if canonical_root == canonical_mount or not canonical_root.is_dir():
        raise CgroupSupervisorError("delegated root must be a child cgroup directory")

    if proc_cgroup is None:
        try:
            proc_cgroup = Path("/proc/self/cgroup").read_text(encoding="ascii")
        except (OSError, UnicodeError) as exc:
            raise CgroupSupervisorError(
                "cannot inspect process cgroup membership"
            ) from exc
    relative_membership = _unified_cgroup_path(proc_cgroup)
    expected_root = canonical_mount / relative_membership.lstrip("/")
    if expected_root != canonical_root:
        raise CgroupSupervisorError("configured root does not match service cgroup")

    required_files = (
        "cgroup.controllers",
        "cgroup.subtree_control",
        "cgroup.procs",
        "cgroup.type",
    )
    if any(not (canonical_root / name).is_file() for name in required_files):
        raise CgroupSupervisorError("delegated root is not a cgroup-v2 directory")
    if _read_control(canonical_root / "cgroup.type") != "domain":
        raise CgroupSupervisorError("delegated root must be a domain cgroup")

    available = set(_read_control(canonical_root / "cgroup.controllers").split())
    if not _REQUIRED_CONTROLLERS.issubset(available):
        raise CgroupSupervisorError("required cgroup controllers are unavailable")

    direct_pids = _pid_list(_read_control(canonical_root / "cgroup.procs"))
    if direct_pids != {pid}:
        raise CgroupSupervisorError(
            "service cgroup must contain only the bootstrap PID"
        )
    if _child_cgroup_names(canonical_root):
        raise CgroupSupervisorError("service cgroup contains stale child cgroups")

    supervisor = _create_supervisor_subgroup(canonical_root)
    if supervisor.resolve(strict=True) != supervisor:
        raise CgroupSupervisorError("supervisor subgroup is not canonical")

    if not (supervisor / "cgroup.procs").is_file():
        raise CgroupSupervisorError("supervisor subgroup is not a cgroup-v2 directory")
    if _read_control(supervisor / "cgroup.procs"):
        raise CgroupSupervisorError("new supervisor subgroup is unexpectedly populated")

    _write_control(supervisor / "cgroup.procs", str(pid))
    if pid not in _pid_list(_read_control(supervisor / "cgroup.procs")):
        raise CgroupSupervisorError("supervisor PID attachment could not be verified")
    if _read_control(canonical_root / "cgroup.procs"):
        raise CgroupSupervisorError(
            "delegated parent is not empty after supervisor move"
        )

    enabled = set(_read_control(canonical_root / "cgroup.subtree_control").split())
    missing = _REQUIRED_CONTROLLERS - enabled
    if missing:
        _write_control(
            canonical_root / "cgroup.subtree_control",
            " ".join(f"+{name}" for name in sorted(missing)),
        )

    observed = set(_read_control(canonical_root / "cgroup.subtree_control").split())
    if not _REQUIRED_CONTROLLERS.issubset(observed):
        raise CgroupSupervisorError("required child controllers could not be enabled")
    if _read_control(canonical_root / "cgroup.procs"):
        raise CgroupSupervisorError("delegated parent became populated unexpectedly")
    return canonical_root


def main(argv: Sequence[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--root", required=True)
    parser.add_argument(
        "--command-json-env",
        default="ZEN_SANDBOX_AGENT_ARGV_JSON",
    )
    args = parser.parse_args(list(argv) if argv is not None else None)

    if not _ENV_NAME.fullmatch(args.command_json_env):
        print("ZEN_CGROUP_SUPERVISOR_INVALID_ENV_NAME", file=sys.stderr)
        return 125
    raw_command = os.environ.get(args.command_json_env)
    if raw_command is None:
        print("ZEN_CGROUP_SUPERVISOR_AGENT_COMMAND_MISSING", file=sys.stderr)
        return 125

    try:
        command = _validate_command(json.loads(raw_command))
        root = prepare_delegated_root(Path(args.root))
    except (
        CgroupSupervisorError,
        json.JSONDecodeError,
        OSError,
        RuntimeError,
        ValueError,
    ) as exc:
        print(f"ZEN_CGROUP_SUPERVISOR_FAILED:{type(exc).__name__}", file=sys.stderr)
        return 125

    os.environ["ZEN_DELEGATED_CGROUP_ROOT"] = str(root)
    os.environ.pop(args.command_json_env, None)
    try:
        os.execvpe(command[0], command, os.environ)
    except OSError as exc:
        print(
            f"ZEN_CGROUP_SUPERVISOR_EXEC_FAILED:{type(exc).__name__}", file=sys.stderr
        )
        return 126
    return 126


if __name__ == "__main__":
    raise SystemExit(main())
