"""OCI bundle builders for persistent no-root gVisor execution.

The sandbox bundle intentionally has no process and no root filesystem. Each
workload bundle references a service-owned, pre-resolved image rootfs and
joins the existing sandbox using gVisor's documented CRI annotations.
"""

from __future__ import annotations

import math
import os
import re
import stat
from pathlib import Path, PurePosixPath
from typing import Any

from .execution_backend import ExecutionResourceSpec
from .image_resolver import ResolvedImage
from .oci_bundle import (
    _encode_bounded_oci_json,
    _link_fd_exclusive_at,
    _snapshot_oci_json,
)

_SANDBOX_ID = re.compile(r"zen-[A-Za-z0-9_-]{1,58}\Z")
_CONTAINER_TYPE_ANNOTATION = "io.kubernetes.cri.container-type"
_SANDBOX_ID_ANNOTATION = "io.kubernetes.cri.sandbox-id"
_DEFAULT_INIT_ARGV = ("/usr/bin/sleep", "infinity")
_UID = 65534
_GID = 65534
_CPU_PERIOD = 100_000


class OCIBundleError(RuntimeError):
    """An OCI lifecycle bundle cannot be created or validated safely."""


def _validate_id(value: str, field: str) -> str:
    if type(value) is not str or not _SANDBOX_ID.fullmatch(value):
        raise OCIBundleError(f"{field} is invalid")
    return value


def _validate_guest_mount_path(value: str) -> str:
    if (
        type(value) is not str
        or not value.startswith("/")
        or len(value) > 4096
        or "\x00" in value
        or "//" in value
        or any(ord(char) < 32 or ord(char) == 127 for char in value)
    ):
        raise OCIBundleError("guest workspace path must be a normalized absolute path")
    path = PurePosixPath(value)
    if str(path) != value or value == "/" or any(p in {".", ".."} for p in path.parts):
        raise OCIBundleError("guest workspace path is invalid")
    return value


def build_no_root_sandbox_config(sandbox_id: str) -> dict[str, Any]:
    """Build the deliberately empty OCI bundle that owns the Sentry lifetime."""
    _validate_id(sandbox_id, "sandbox_id")
    # gVisor rejects process/root on a --no-root-container sandbox bundle.
    return {"ociVersion": "1.0.2"}


def validate_init_process(
    image: ResolvedImage,
    init_argv: tuple[str, ...] = _DEFAULT_INIT_ARGV,
) -> tuple[str, ...]:
    """Validate a fixed, non-shell init executable inside the resolved rootfs."""
    if type(image) is not ResolvedImage:
        raise OCIBundleError("image must be a ResolvedImage")
    if (
        type(init_argv) is not tuple
        or not init_argv
        or len(init_argv) > 16
        or any(
            type(item) is not str
            or not item
            or "\x00" in item
            or len(item.encode("utf-8")) > 4096
            for item in init_argv
        )
    ):
        raise OCIBundleError("init argv is invalid")
    executable = init_argv[0]
    guest_executable = PurePosixPath(executable)
    if not guest_executable.is_absolute() or any(
        part in {".", ".."} for part in guest_executable.parts
    ):
        raise OCIBundleError("init executable must be an absolute guest path")
    try:
        rootfs_info = image.rootfs_path.lstat()
        if stat.S_ISLNK(rootfs_info.st_mode) or not stat.S_ISDIR(rootfs_info.st_mode):
            raise OCIBundleError("resolved image rootfs must be a real directory")
        rootfs = image.rootfs_path.resolve(strict=True)
        candidate = (rootfs / executable.lstrip("/")).resolve(strict=True)
        candidate.relative_to(rootfs)
        executable_info = candidate.stat()
    except OCIBundleError:
        raise
    except (OSError, RuntimeError, ValueError) as exc:
        raise OCIBundleError(
            "init executable is unavailable in resolved image"
        ) from exc
    if not stat.S_ISREG(executable_info.st_mode) or not executable_info.st_mode & 0o111:
        raise OCIBundleError("init executable must be a regular executable file")
    return init_argv


def build_workload_container_config(
    *,
    sandbox_id: str,
    image: ResolvedImage,
    workspace_path: str | Path,
    resources: ExecutionResourceSpec,
    guest_workspace_path: str = "/workspace",
    init_argv: tuple[str, ...] = _DEFAULT_INIT_ARGV,
    uid: int = _UID,
    gid: int = _GID,
) -> dict[str, Any]:
    """Build a workload OCI config attached to an existing no-root sandbox.

    The image rootfs is referenced by its absolute trusted path, which is
    permitted by the OCI runtime specification. It is never copied or mutated.
    """
    sandbox_id = _validate_id(sandbox_id, "sandbox_id")
    if type(resources) is not ExecutionResourceSpec:
        raise OCIBundleError("resources must be an ExecutionResourceSpec")
    if (
        type(uid) is not int
        or type(gid) is not int
        or not 1 <= uid <= 0xFFFFFFFF
        or not 1 <= gid <= 0xFFFFFFFF
    ):
        raise OCIBundleError("workload uid and gid must be non-root uint32 values")
    guest_workspace_path = _validate_guest_mount_path(guest_workspace_path)
    validated_init = validate_init_process(image, init_argv)

    raw_workspace = Path(workspace_path).expanduser()
    try:
        workspace_info = raw_workspace.lstat()
        if stat.S_ISLNK(workspace_info.st_mode) or not stat.S_ISDIR(
            workspace_info.st_mode
        ):
            raise OCIBundleError("workspace must be a real directory")
        workspace = raw_workspace.resolve(strict=True)
        rootfs = image.rootfs_path.resolve(strict=True)
    except OCIBundleError:
        raise
    except (OSError, RuntimeError, TypeError, ValueError) as exc:
        raise OCIBundleError("workspace or image rootfs is unavailable") from exc
    try:
        rootfs.relative_to(workspace)
    except ValueError:
        pass
    else:
        raise OCIBundleError("image rootfs must not be inside the writable workspace")
    try:
        workspace.relative_to(rootfs)
    except ValueError:
        pass
    else:
        raise OCIBundleError("workspace must not be inside the image rootfs")

    cpu_quota = max(
        1,
        resources.cpu_millicores * _CPU_PERIOD // 1000,
    )
    timeout_cpu_seconds = max(1, math.ceil(resources.timeout_seconds))
    capabilities = {
        "bounding": [],
        "effective": [],
        "inheritable": [],
        "permitted": [],
        "ambient": [],
    }
    return {
        "ociVersion": "1.0.2",
        "annotations": {
            _CONTAINER_TYPE_ANNOTATION: "container",
            _SANDBOX_ID_ANNOTATION: sandbox_id,
        },
        "process": {
            "terminal": False,
            "user": {"uid": uid, "gid": gid, "additionalGids": []},
            "args": list(validated_init),
            "env": [
                f"HOME={guest_workspace_path}",
                "PATH=/usr/bin:/bin",
            ],
            "cwd": "/",
            "noNewPrivileges": True,
            "capabilities": capabilities,
            "rlimits": [
                {
                    "type": "RLIMIT_CPU",
                    "soft": timeout_cpu_seconds,
                    "hard": timeout_cpu_seconds,
                }
            ],
        },
        "root": {"path": str(rootfs), "readonly": True},
        "hostname": "zen-workload",
        "mounts": [
            {
                "destination": "/proc",
                "type": "proc",
                "source": "proc",
                "options": ["nosuid", "noexec", "nodev"],
            },
            {
                "destination": "/tmp",
                "type": "tmpfs",
                "source": "tmpfs",
                "options": [
                    "nosuid",
                    "nodev",
                    "noexec",
                    "mode=1777",
                    f"size={resources.memory_bytes}",
                ],
            },
            {
                "destination": guest_workspace_path,
                "type": "bind",
                "source": str(workspace),
                "options": ["bind", "rw", "nosuid", "nodev", "noexec"],
            },
        ],
        "linux": {
            "resources": {
                "cpu": {"quota": cpu_quota, "period": _CPU_PERIOD},
                "memory": {
                    "limit": resources.memory_bytes,
                    "swap": resources.memory_bytes,
                },
                "pids": {"limit": resources.pids_limit},
            },
            "maskedPaths": [
                "/proc/acpi",
                "/proc/asound",
                "/proc/kcore",
                "/proc/keys",
                "/proc/latency_stats",
                "/proc/timer_list",
                "/proc/timer_stats",
                "/proc/sched_debug",
                "/proc/scsi",
                "/proc/sys",
                "/proc/sysrq-trigger",
                "/sys",
            ],
            "readonlyPaths": [
                "/proc/bus",
                "/proc/fs",
                "/proc/irq",
                "/proc/sysrq-trigger",
            ],
        },
    }


def write_lifecycle_bundle(bundle_dir: str | Path, config: dict[str, Any]) -> Path:
    """Publish config.json exclusively using descriptor-relative operations."""
    raw_bundle = Path(bundle_dir).expanduser()
    try:
        bundle_info = raw_bundle.lstat()
        if stat.S_ISLNK(bundle_info.st_mode) or not stat.S_ISDIR(bundle_info.st_mode):
            raise OCIBundleError("bundle directory must be a real directory")
        bundle = raw_bundle.resolve(strict=True)
    except OCIBundleError:
        raise
    except (OSError, RuntimeError, TypeError, ValueError) as exc:
        raise OCIBundleError("bundle directory is unavailable") from exc

    snapshot = _snapshot_oci_json(config)
    payload = _encode_bounded_oci_json(snapshot)
    required_flags = ("O_DIRECTORY", "O_NOFOLLOW")
    if any(not hasattr(os, name) for name in required_flags):
        raise OCIBundleError("platform lacks safe directory-open flags")
    flags = os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW | getattr(os, "O_CLOEXEC", 0)
    try:
        directory_fd = os.open(bundle, flags)
    except OSError as exc:
        raise OCIBundleError("could not safely open bundle directory") from exc

    temporary_fd = None
    temporary_name = None
    published = False
    try:
        if not stat.S_ISDIR(os.fstat(directory_fd).st_mode):
            raise OCIBundleError("bundle path is not a directory")
        for attempt in range(10):
            name = f".config.json.{os.getpid()}.{attempt}.tmp"
            try:
                temporary_fd = os.open(
                    name,
                    os.O_WRONLY | os.O_CREAT | os.O_EXCL | os.O_NOFOLLOW,
                    0o600,
                    dir_fd=directory_fd,
                )
                temporary_name = name
                break
            except FileExistsError:
                continue
        if temporary_fd is None or temporary_name is None:
            raise OCIBundleError("could not allocate temporary OCI config")
        view = memoryview(payload)
        written = 0
        while written < len(view):
            count = os.write(temporary_fd, view[written:])
            if count <= 0:
                raise OCIBundleError("short write while publishing OCI config")
            written += count
        os.fsync(temporary_fd)
        _link_fd_exclusive_at(temporary_fd, "config.json", directory_fd)
        published = True
        os.close(temporary_fd)
        temporary_fd = None
        os.unlink(temporary_name, dir_fd=directory_fd)
        temporary_name = None
        os.fsync(directory_fd)
    except FileExistsError as exc:
        raise OCIBundleError("config.json already exists; refusing overwrite") from exc
    except OSError as exc:
        if published:
            raise OCIBundleError(
                "config published but directory durability is unknown"
            ) from exc
        raise OCIBundleError("failed to publish OCI config") from exc
    finally:
        if temporary_fd is not None:
            os.close(temporary_fd)
        if temporary_name is not None:
            try:
                os.unlink(temporary_name, dir_fd=directory_fd)
            except OSError:
                pass
        os.close(directory_fd)
    return bundle / "config.json"
