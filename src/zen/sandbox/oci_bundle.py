"""Build and write a conservative OCI bundle for future runsc integration.

This module constructs OCI configuration and can publish config.json into an
existing bundle. It does not invoke runsc or claim that isolation has been
verified. Runtime enforcement remains a separate integration and verification
responsibility.
"""

import json
import os
from pathlib import Path, PurePosixPath

from .contracts import SandboxRequest
from .policy import SandboxPolicy


class OCIBundleError(ValueError):
    """Raised when a safe OCI bundle cannot be constructed."""


def _overlaps(left: Path, right: Path) -> bool:
    return (
        left == right
        or left in right.parents
        or right in left.parents
    )


def build_oci_config(
    request: SandboxRequest,
    policy: SandboxPolicy,
    *,
    bundle_dir: Path,
    rootfs_dir: Path,
    uid: int = 65534,
    gid: int = 65534,
) -> dict:
    """Build an OCI config without writing files or executing a workload.

    The root filesystem must be an explicit ``rootfs`` child of bundle_dir.
    The workspace is the only host bind mount.

    RLIMIT_CPU is per process. It is not an aggregate CPU budget for all
    descendants. The configured memory limit is represented as an OCI
    memory resource limit. Other resource controls still require separate
    supervisor/runtime enforcement and verification.
    """
    if type(request) is not SandboxRequest:
        raise OCIBundleError("request must be a SandboxRequest")

    if type(policy) is not SandboxPolicy:
        raise OCIBundleError("policy must be a SandboxPolicy")

    if not isinstance(bundle_dir, Path) or not isinstance(rootfs_dir, Path):
        raise OCIBundleError("bundle and rootfs paths must be Path objects")

    if (
        type(uid) is not int
        or type(gid) is not int
        or not 1 <= uid <= 0xFFFFFFFF
        or not 1 <= gid <= 0xFFFFFFFF
    ):
        raise OCIBundleError(
            "container uid and gid must be positive uint32 integers"
        )

    try:
        argv_items = [argument.encode("utf-8") for argument in request.argv]
    except UnicodeEncodeError:
        raise OCIBundleError("argv arguments must be valid UTF-8 strings") from None

    if len(argv_items) > policy.max_argv_count:
        raise OCIBundleError("argv exceeds the configured argument count limit")

    if any(
        len(argument) > policy.max_argv_item_bytes
        for argument in argv_items
    ):
        raise OCIBundleError("argv argument exceeds the configured item size limit")

    if sum(map(len, argv_items)) > policy.max_argv_total_bytes:
        raise OCIBundleError("argv exceeds the configured total size limit")

    try:
        bundle = bundle_dir.expanduser().resolve()
        rootfs = rootfs_dir.expanduser().resolve()
        workspace = policy.workspace_root.resolve()
        cwd = request.cwd.expanduser().resolve()
    except (OSError, RuntimeError, TypeError, ValueError):
        raise OCIBundleError("bundle paths must resolve safely") from None

    if not bundle.is_dir():
        raise OCIBundleError("bundle directory must already exist")

    if not rootfs.is_dir():
        raise OCIBundleError("root filesystem directory must already exist")

    if rootfs.parent != bundle or rootfs.name != "rootfs":
        raise OCIBundleError(
            "root filesystem must be the bundle's direct rootfs child"
        )

    if not workspace.is_dir():
        raise OCIBundleError("workspace root must be an existing directory")

    if _overlaps(bundle, workspace):
        raise OCIBundleError(
            "bundle directory and workspace must not overlap"
        )

    if not policy.contains_path(cwd) or not cwd.is_dir():
        raise OCIBundleError(
            "working directory must be inside the workspace"
        )

    relative_cwd = cwd.relative_to(workspace)
    container_cwd = PurePosixPath("/workspace").joinpath(
        *relative_cwd.parts
    )

    if len(request.environment) > policy.max_environment_count:
        raise OCIBundleError("environment exceeds the configured entry limit")

    environment_size = 0
    for key, value in request.environment.items():
        if key not in policy.allowed_environment:
            raise OCIBundleError(
                f"environment variable is not allowed: {key}"
            )
        if "=" in key:
            raise OCIBundleError("environment variable name contains '='")
        if len(value.encode("utf-8")) > policy.max_environment_value_bytes:
            raise OCIBundleError(
                f"environment value exceeds its limit: {key}"
            )
        environment_size += len(key.encode("utf-8")) + len(value.encode("utf-8"))

    if environment_size > policy.max_environment_total_bytes:
        raise OCIBundleError("environment exceeds the configured byte limit")

    process_environment = [
        f"{key}={value}"
        for key, value in sorted(request.environment.items())
    ]

    capabilities = {
        "bounding": [],
        "effective": [],
        "inheritable": [],
        "permitted": [],
        "ambient": [],
    }

    mounts = [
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
                f"size={policy.max_memory_bytes}",
            ],
        },
        {
            "destination": "/workspace",
            "type": "bind",
            "source": str(workspace),
            "options": [
                "rbind",
                "rw",
                "nosuid",
                "nodev",
                "noexec",
            ],
        },
    ]

    return {
        "ociVersion": "1.0.2",
        "process": {
            "terminal": False,
            "user": {
                "uid": uid,
                "gid": gid,
                "additionalGids": [],
            },
            "args": list(request.argv),
            "env": process_environment,
            "cwd": str(container_cwd),
            "noNewPrivileges": True,
            "capabilities": capabilities,
            "rlimits": [
                {
                    "type": "RLIMIT_CPU",
                    "soft": policy.max_cpu_seconds,
                    "hard": policy.max_cpu_seconds,
                }
            ],
        },
        "root": {
            "path": "rootfs",
            "readonly": True,
        },
        "hostname": "zen-sandbox",
        "mounts": mounts,
        "linux": {
            "namespaces": [
                {"type": "pid"},
                {"type": "ipc"},
                {"type": "uts"},
                {"type": "mount"},
                {"type": "network"},
            ],
            "resources": {
                "memory": {
                    "limit": policy.max_memory_bytes,
                },
            },
        },
    }




def _link_exclusive_at(
    source_name: str,
    target_name: str,
    directory_fd: int,
) -> bool:
    """Publish exclusively; return True when the source was moved."""

    import ctypes
    import errno

    fallback_errnos = {
        errno.EACCES,
        errno.EPERM,
        errno.ENOTSUP,
        getattr(errno, "EOPNOTSUPP", errno.ENOTSUP),
        getattr(errno, "ENOSYS", errno.ENOTSUP),
    }

    link_function = getattr(os, "link", None)

    if link_function is not None:
        try:
            link_function(
                source_name,
                target_name,
                src_dir_fd=directory_fd,
                dst_dir_fd=directory_fd,
                follow_symlinks=False,
            )
            return False
        except FileExistsError:
            raise
        except OSError as exc:
            if exc.errno not in fallback_errnos:
                raise

    else:
        libc = ctypes.CDLL(None, use_errno=True)

        try:
            linkat = libc.linkat
        except AttributeError:
            linkat = None

        if linkat is not None:
            linkat.argtypes = (
                ctypes.c_int,
                ctypes.c_char_p,
                ctypes.c_int,
                ctypes.c_char_p,
                ctypes.c_int,
            )
            linkat.restype = ctypes.c_int

            result = linkat(
                directory_fd,
                os.fsencode(source_name),
                directory_fd,
                os.fsencode(target_name),
                0,
            )

            if result == 0:
                return False

            error_number = ctypes.get_errno()
            if error_number == errno.EEXIST:
                raise FileExistsError(
                    error_number,
                    os.strerror(error_number),
                    target_name,
                )
            if error_number not in fallback_errnos:
                raise OSError(
                    error_number,
                    os.strerror(error_number),
                    target_name,
                )

    # Hard-link publication is unavailable or denied.
    # RENAME_NOREPLACE provides atomic publication without overwriting.
    libc = ctypes.CDLL(None, use_errno=True)

    try:
        renameat2 = libc.renameat2
    except AttributeError:
        raise OSError(
            errno.ENOTSUP,
            "atomic no-replace rename is unavailable",
        ) from None

    renameat2.argtypes = (
        ctypes.c_int,
        ctypes.c_char_p,
        ctypes.c_int,
        ctypes.c_char_p,
        ctypes.c_uint,
    )
    renameat2.restype = ctypes.c_int

    result = renameat2(
        directory_fd,
        os.fsencode(source_name),
        directory_fd,
        os.fsencode(target_name),
        1,  # RENAME_NOREPLACE
    )

    if result == 0:
        return True

    error_number = ctypes.get_errno()
    if error_number == errno.EEXIST:
        raise FileExistsError(
            error_number,
            os.strerror(error_number),
            target_name,
        )

    raise OSError(
        error_number,
        os.strerror(error_number),
        target_name,
    )

def write_oci_bundle(config: dict, *, bundle_dir: Path) -> Path:
    """Safely publish config.json without replacing an existing file.

    A temporary file is created relative to the opened bundle directory,
    written and fsynced, then published with an exclusive hard link. This
    avoids exposing a partially written config.json and refuses overwrites.

    The bundle and rootfs must already exist. This function does not invoke
    an OCI runtime. Filesystem and platform support are checked fail-closed.
    """
    import secrets
    import stat

    if type(config) is not dict:
        raise OCIBundleError("OCI config must be a dictionary")
    if not isinstance(bundle_dir, Path):
        raise OCIBundleError("bundle_dir must be a Path")
    if bundle_dir.is_symlink():
        raise OCIBundleError("bundle directory must not be a symlink")

    root_config = config.get("root")
    if type(root_config) is not dict or root_config.get("path") != "rootfs":
        raise OCIBundleError("OCI config root path must be 'rootfs'")

    try:
        payload = (
            json.dumps(
                config,
                ensure_ascii=False,
                sort_keys=True,
                indent=2,
                allow_nan=False,
            ).encode("utf-8")
            + b"\n"
        )
    except (TypeError, ValueError, UnicodeError):
        raise OCIBundleError("OCI config is not valid JSON data") from None

    required_flags = ("O_DIRECTORY", "O_NOFOLLOW")
    if any(not hasattr(os, name) for name in required_flags):
        raise OCIBundleError("platform lacks required safe directory-open flags")

    directory_flags = (
        os.O_RDONLY
        | os.O_DIRECTORY
        | os.O_NOFOLLOW
        | getattr(os, "O_CLOEXEC", 0)
    )
    file_flags = (
        os.O_WRONLY
        | os.O_CREAT
        | os.O_EXCL
        | os.O_NOFOLLOW
        | getattr(os, "O_CLOEXEC", 0)
    )

    try:
        bundle = bundle_dir.expanduser().resolve(strict=True)
        directory_fd = os.open(bundle, directory_flags)
    except (OSError, RuntimeError, TypeError, ValueError):
        raise OCIBundleError("could not safely open bundle directory") from None

    temporary_name = None
    temporary_fd = None
    rootfs_fd = None
    published = False

    try:
        directory_stat = os.fstat(directory_fd)
        if not stat.S_ISDIR(directory_stat.st_mode):
            raise OCIBundleError("bundle path is not a directory")

        try:
            rootfs_fd = os.open(
                "rootfs",
                os.O_RDONLY
                | os.O_DIRECTORY
                | os.O_NOFOLLOW
                | getattr(os, "O_CLOEXEC", 0),
                dir_fd=directory_fd,
            )
        except OSError:
            raise OCIBundleError(
                "bundle must contain a real rootfs directory"
            ) from None

        if not stat.S_ISDIR(os.fstat(rootfs_fd).st_mode):
            raise OCIBundleError("bundle rootfs is not a directory")

        try:
            for _ in range(10):
                candidate = ".config.json." + secrets.token_hex(16) + ".tmp"
                try:
                    temporary_fd = os.open(
                        candidate,
                        file_flags,
                        0o600,
                        dir_fd=directory_fd,
                    )
                    temporary_name = candidate
                    break
                except FileExistsError:
                    continue
            else:
                raise OCIBundleError(
                    "could not allocate a unique temporary config file"
                )
        except OSError:
            raise OCIBundleError(
                "could not create temporary OCI config safely"
            ) from None

        try:
            view = memoryview(payload)
            written = 0
            while written < len(view):
                count = os.write(temporary_fd, view[written:])
                if count <= 0:
                    raise OSError("short write while creating OCI config")
                written += count

            os.fsync(temporary_fd)
            os.close(temporary_fd)
            temporary_fd = None

            # link() is atomic and fails if config.json already exists.
            source_moved = _link_exclusive_at(
                temporary_name,
                "config.json",
                directory_fd,
            )
            published = True

            if not source_moved:
                os.unlink(temporary_name, dir_fd=directory_fd)

            temporary_name = None
            os.fsync(directory_fd)

        except FileExistsError:
            raise OCIBundleError(
                "config.json already exists; refusing to overwrite"
            ) from None
        except OSError:
            if published:
                raise OCIBundleError(
                    "config.json was published but directory durability "
                    "could not be confirmed"
                ) from None
            raise OCIBundleError(
                "failed to write or publish OCI config"
            ) from None

    finally:
        if temporary_fd is not None:
            try:
                os.close(temporary_fd)
            except OSError:
                pass

        if temporary_name is not None:
            try:
                os.unlink(temporary_name, dir_fd=directory_fd)
            except OSError:
                pass

        if rootfs_fd is not None:
            os.close(rootfs_fd)

        os.close(directory_fd)

    return bundle / "config.json"
