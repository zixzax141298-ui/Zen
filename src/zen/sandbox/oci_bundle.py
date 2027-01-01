"""Build and write a conservative OCI bundle for future runsc integration.

This module constructs OCI configuration and can publish config.json into an
existing bundle. It does not invoke runsc or claim that isolation has been
verified. Runtime enforcement remains a separate integration and verification
responsibility.
"""

import json
import math
import os
import re
from pathlib import Path, PurePosixPath
from typing import Any

from .contracts import SandboxRequest
from .policy import SandboxPolicy
from .resource_manager import build_oci_linux_resources, limits_for_policy


class OCIBundleError(ValueError):
    """Raised when a safe OCI bundle cannot be constructed."""


def _overlaps(left: Path, right: Path) -> bool:
    return left == right or left in right.parents or right in left.parents


# Ceiling on host tasks in the sandbox cgroup (Sentry, gofer and their threads).
# It is not an exact limit on the number of guest processes.
SANDBOX_HOST_PIDS_LIMIT = 256
_CGROUPS_PATH_PATTERN = re.compile(r"/zen-[0-9a-f]{1,60}")


def build_oci_config(
    request: SandboxRequest,
    policy: SandboxPolicy,
    *,
    bundle_dir: Path,
    rootfs_dir: Path,
    container_id: str | None = None,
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
        raise OCIBundleError("container uid and gid must be positive uint32 integers")

    try:
        argv_items = [argument.encode("utf-8") for argument in request.argv]
    except UnicodeEncodeError:
        raise OCIBundleError("argv arguments must be valid UTF-8 strings") from None

    if len(argv_items) > policy.max_argv_count:
        raise OCIBundleError("argv exceeds the configured argument count limit")

    if any(len(argument) > policy.max_argv_item_bytes for argument in argv_items):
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
        raise OCIBundleError("root filesystem must be the bundle's direct rootfs child")

    if not workspace.is_dir():
        raise OCIBundleError("workspace root must be an existing directory")

    if _overlaps(bundle, workspace):
        raise OCIBundleError("bundle directory and workspace must not overlap")

    if not policy.contains_path(cwd) or not cwd.is_dir():
        raise OCIBundleError("working directory must be inside the workspace")

    relative_cwd = cwd.relative_to(workspace)
    container_cwd = PurePosixPath("/workspace").joinpath(*relative_cwd.parts)

    if len(request.environment) > policy.max_environment_count:
        raise OCIBundleError("environment exceeds the configured entry limit")

    environment_size = 0
    for key, value in request.environment.items():
        if key not in policy.allowed_environment:
            raise OCIBundleError(f"environment variable is not allowed: {key}")
        if "=" in key:
            raise OCIBundleError("environment variable name contains '='")
        try:
            key_bytes = key.encode("utf-8")
            value_bytes = value.encode("utf-8")
        except UnicodeEncodeError:
            raise OCIBundleError(
                "environment entries must contain valid UTF-8 strings"
            ) from None

        if len(value_bytes) > policy.max_environment_value_bytes:
            raise OCIBundleError(f"environment value exceeds its limit: {key}")
        environment_size += len(key_bytes) + len(value_bytes)

    if environment_size > policy.max_environment_total_bytes:
        raise OCIBundleError("environment exceeds the configured byte limit")

    process_environment = [
        f"{key}={value}" for key, value in sorted(request.environment.items())
    ]

    capabilities = {
        "bounding": [],
        "effective": [],
        "inheritable": [],
        "permitted": [],
        "ambient": [],
    }

    # Default mount view (contract S-02 / MNT-01):
    # - no host paths except the authorized workspace bind
    # - no device nodes
    # - no unrestricted /sys
    # - /proc is restricted (nosuid,noexec,nodev); sensitive paths masked
    # - rootfs read-only; only /workspace is writable bind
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
            # Workloads are executed from this dedicated writable mount.
            # Keep privilege/device restrictions, but do not set noexec.
            "options": [
                "bind",
                "rw",
                "nosuid",
                "nodev",
            ],
        },
    ]

    # Mask host-sensitive paths; do not expose unrestricted /sys.
    masked_paths = [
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
    ]
    readonly_paths = [
        "/proc/bus",
        "/proc/fs",
        "/proc/irq",
        "/proc/sysrq-trigger",
    ]

    config: dict[str, Any] = {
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
            "resources": build_oci_linux_resources(policy),
            "maskedPaths": masked_paths,
            "readonlyPaths": readonly_paths,
        },
    }
    if container_id is not None:
        cgroups_path = f"/{container_id}"
        if not _CGROUPS_PATH_PATTERN.fullmatch(cgroups_path):
            raise OCIBundleError("container_id cannot name a sandbox cgroup")
        config["linux"]["cgroupsPath"] = cgroups_path
    return config


MAX_OCI_CONFIG_BYTES = 1024 * 1024
MAX_OCI_CONFIG_DEPTH = 16
MAX_OCI_CONFIG_NODES = 2048
MAX_OCI_CONFIG_ITEMS = 256
MAX_OCI_CONFIG_STRING_CHARS = MAX_OCI_CONFIG_BYTES // 6


def _snapshot_oci_json(value):
    """Copy JSON data with bounded traversal and no caller-owned references."""
    budget = {"nodes": 0, "string_bytes": 0}
    active = set()

    def count_node():
        budget["nodes"] += 1
        if budget["nodes"] > MAX_OCI_CONFIG_NODES:
            raise OCIBundleError("OCI config exceeds the node limit")

    def copy_string(item):
        if len(item) > MAX_OCI_CONFIG_STRING_CHARS:
            raise OCIBundleError("OCI config string exceeds the size limit")
        try:
            encoded = item.encode("utf-8")
        except UnicodeEncodeError:
            raise OCIBundleError(
                "OCI config strings must contain valid UTF-8"
            ) from None

        budget["string_bytes"] += len(encoded)
        if budget["string_bytes"] > MAX_OCI_CONFIG_BYTES:
            raise OCIBundleError("OCI config strings exceed the total byte limit")
        return item

    def copy_value(item, depth):
        count_node()

        if depth > MAX_OCI_CONFIG_DEPTH:
            raise OCIBundleError("OCI config exceeds the nesting limit")

        if item is None or type(item) is bool:
            return item

        if type(item) is str:
            return copy_string(item)

        if type(item) is int:
            if item.bit_length() > 64:
                raise OCIBundleError("OCI config integer exceeds the size limit")
            return item

        if type(item) is float:
            if not math.isfinite(item):
                raise OCIBundleError("OCI config contains a non-finite number")
            return item

        if type(item) not in (dict, list):
            raise OCIBundleError("OCI config contains a non-JSON value")

        identity = id(item)
        if identity in active:
            raise OCIBundleError("OCI config contains a circular reference")

        if len(item) > MAX_OCI_CONFIG_ITEMS:
            raise OCIBundleError("OCI config collection exceeds the item limit")

        active.add(identity)
        try:
            if type(item) is list:
                result = []
                for index, child in enumerate(item):
                    if index >= MAX_OCI_CONFIG_ITEMS:
                        raise OCIBundleError(
                            "OCI config collection exceeds the item limit"
                        )
                    result.append(copy_value(child, depth + 1))
                return result

            result = {}
            for index, pair in enumerate(item.items()):
                if index >= MAX_OCI_CONFIG_ITEMS:
                    raise OCIBundleError("OCI config collection exceeds the item limit")

                key, child = pair
                count_node()
                if type(key) is not str:
                    raise OCIBundleError("OCI config object keys must be strings")

                copied_key = copy_string(key)
                result[copied_key] = copy_value(child, depth + 1)

            return result
        finally:
            active.remove(identity)

    try:
        return copy_value(value, 0)
    except RuntimeError:
        # Includes dictionary-size changes during traversal.
        raise OCIBundleError(
            "OCI config changed during bounded snapshot traversal"
        ) from None


def _encode_bounded_oci_json(snapshot):
    """Encode JSON incrementally and enforce a hard output-size limit."""
    encoder = json.JSONEncoder(
        ensure_ascii=False,
        sort_keys=True,
        indent=2,
        allow_nan=False,
    )
    payload = bytearray()

    for chunk in encoder.iterencode(snapshot):
        encoded = chunk.encode("utf-8")
        if len(payload) + len(encoded) + 1 > MAX_OCI_CONFIG_BYTES:
            raise OCIBundleError("serialized OCI config exceeds the byte limit")
        payload.extend(encoded)

    payload.append(0x0A)
    return bytes(payload)


def _link_fd_exclusive_at(
    source_fd: int,
    target_name: str,
    directory_fd: int,
) -> None:
    """Publish the inode held by source_fd without pathname substitution.

    AT_EMPTY_PATH is attempted first. If unavailable or denied, /proc/self/fd
    is used with AT_SYMLINK_FOLLOW. Both paths refer to the already-open inode.
    If neither primitive works, publication fails closed. There is deliberately
    no pathname-based publication or rename fallback.
    """
    import ctypes
    import errno

    try:
        libc = ctypes.CDLL(None, use_errno=True)
        linkat = libc.linkat
    except (AttributeError, OSError):
        raise OSError(
            errno.ENOTSUP,
            "descriptor-based atomic publication is unavailable",
        ) from None

    linkat.argtypes = (
        ctypes.c_int,
        ctypes.c_char_p,
        ctypes.c_int,
        ctypes.c_char_p,
        ctypes.c_int,
    )
    linkat.restype = ctypes.c_int

    target = os.fsencode(target_name)

    # Linux AT_EMPTY_PATH.
    result = linkat(source_fd, b"", directory_fd, target, 0x1000)
    if result == 0:
        return

    error_number = ctypes.get_errno()

    if error_number == errno.EEXIST:
        raise FileExistsError(error_number, os.strerror(error_number), target_name)

    fallback_errnos = {
        errno.EACCES,
        errno.EPERM,
        errno.ENOENT,
        errno.EINVAL,
        errno.ENOSYS,
        errno.ENOTSUP,
        getattr(errno, "EOPNOTSUPP", errno.ENOTSUP),
    }

    if error_number not in fallback_errnos:
        raise OSError(error_number, os.strerror(error_number), target_name)

    # AT_FDCWD and AT_SYMLINK_FOLLOW.
    # The procfs descriptor link identifies the same open inode.
    proc_fd_path = os.fsencode(f"/proc/self/fd/{source_fd}")
    result = linkat(-100, proc_fd_path, directory_fd, target, 0x400)

    if result == 0:
        return

    error_number = ctypes.get_errno()

    if error_number == errno.EEXIST:
        raise FileExistsError(error_number, os.strerror(error_number), target_name)

    raise OSError(
        error_number,
        os.strerror(error_number),
        target_name,
    )


def _validate_oci_config(
    config: dict,
    *,
    policy: SandboxPolicy,
    workspace_dir: Path,
) -> None:
    """Reject OCI configurations outside the builder's security contract."""

    if type(config) is not dict:
        raise OCIBundleError("OCI config must be a dictionary")
    if type(policy) is not SandboxPolicy:
        raise OCIBundleError("policy must be a SandboxPolicy")

    def require_exact_keys(value, expected, label):
        if type(value) is not dict or set(value) != set(expected):
            raise OCIBundleError(f"OCI {label} contains missing or unsupported fields")

    require_exact_keys(
        config,
        {"ociVersion", "process", "root", "hostname", "mounts", "linux"},
        "top-level object",
    )

    if not isinstance(workspace_dir, Path):
        raise OCIBundleError("workspace_dir must be a Path")

    try:
        expected_workspace = workspace_dir.expanduser().resolve(strict=True)
    except (OSError, RuntimeError, TypeError, ValueError):
        raise OCIBundleError("authorized workspace must resolve safely") from None

    if not expected_workspace.is_dir():
        raise OCIBundleError("authorized workspace must be a directory")
    if expected_workspace != policy.workspace_root:
        raise OCIBundleError("policy workspace does not match authorized workspace")

    if config.get("ociVersion") != "1.0.2":
        raise OCIBundleError("unsupported OCI configuration version")

    if config.get("root") != {"path": "rootfs", "readonly": True}:
        raise OCIBundleError("OCI root filesystem must be read-only rootfs")
    if config.get("hostname") != "zen-sandbox":
        raise OCIBundleError("OCI hostname violates the sandbox contract")

    process = config.get("process")
    linux = config.get("linux")
    if type(process) is not dict or type(linux) is not dict:
        raise OCIBundleError("OCI process and linux sections are required")

    require_exact_keys(
        process,
        {
            "terminal",
            "user",
            "args",
            "env",
            "cwd",
            "noNewPrivileges",
            "capabilities",
            "rlimits",
        },
        "process object",
    )
    linux_keys = {"namespaces", "resources", "maskedPaths", "readonlyPaths"}
    if type(linux) is dict and "cgroupsPath" in linux:
        linux_keys.add("cgroupsPath")
    require_exact_keys(linux, linux_keys, "linux object")

    if process.get("terminal") is not False:
        raise OCIBundleError("OCI terminal mode must be disabled")
    if process.get("noNewPrivileges") is not True:
        raise OCIBundleError("noNewPrivileges must be enabled")

    user = process.get("user")
    if type(user) is not dict:
        raise OCIBundleError("OCI process user is required")
    require_exact_keys(user, {"uid", "gid", "additionalGids"}, "process user")

    for identity in ("uid", "gid"):
        value = user.get(identity)
        if type(value) is not int or not 1 <= value <= 0xFFFFFFFF:
            raise OCIBundleError("OCI process identity must be non-root uint32")

    if user.get("additionalGids") != []:
        raise OCIBundleError("additional process groups are prohibited")

    capabilities = process.get("capabilities")
    expected_capabilities = {
        "bounding",
        "effective",
        "inheritable",
        "permitted",
        "ambient",
    }
    if (
        type(capabilities) is not dict
        or set(capabilities) != expected_capabilities
        or any(type(values) is not list or values for values in capabilities.values())
    ):
        raise OCIBundleError("OCI capabilities must all be empty")

    args = process.get("args")
    if (
        type(args) is not list
        or not args
        or any(type(arg) is not str or not arg or "\x00" in arg for arg in args)
    ):
        raise OCIBundleError("OCI process arguments are invalid")
    try:
        argument_sizes = [len(arg.encode("utf-8")) for arg in args]
    except UnicodeEncodeError:
        raise OCIBundleError("OCI arguments must contain valid UTF-8") from None
    if len(args) > policy.max_argv_count:
        raise OCIBundleError("OCI arguments exceed the policy count limit")
    if any(size > policy.max_argv_item_bytes for size in argument_sizes):
        raise OCIBundleError("OCI argument exceeds the policy item size limit")
    if sum(argument_sizes) > policy.max_argv_total_bytes:
        raise OCIBundleError("OCI arguments exceed the policy total size limit")

    environment = process.get("env")
    if type(environment) is not list:
        raise OCIBundleError("OCI process environment is invalid")

    if len(environment) > policy.max_environment_count:
        raise OCIBundleError("OCI environment exceeds the policy entry limit")

    environment_names = set()
    environment_total_bytes = 0
    for item in environment:
        if type(item) is not str or "\x00" in item or "=" not in item:
            raise OCIBundleError("OCI process environment is invalid")
        key, _, value = item.partition("=")
        if not key or key in environment_names:
            raise OCIBundleError("OCI environment names must be unique and nonempty")
        if key not in policy.allowed_environment:
            raise OCIBundleError(f"OCI environment variable is not allowed: {key}")
        try:
            key_size = len(key.encode("utf-8"))
            value_size = len(value.encode("utf-8"))
        except UnicodeEncodeError:
            raise OCIBundleError("OCI environment must contain valid UTF-8") from None
        if value_size > policy.max_environment_value_bytes:
            raise OCIBundleError("OCI environment value exceeds the policy limit")
        environment_total_bytes += key_size + value_size
        environment_names.add(key)

    if environment_total_bytes > policy.max_environment_total_bytes:
        raise OCIBundleError("OCI environment exceeds the policy byte limit")

    cwd = process.get("cwd")
    if type(cwd) is not str:
        raise OCIBundleError("OCI working directory is invalid")
    cwd_path = PurePosixPath(cwd)
    if (
        not cwd_path.is_absolute()
        or len(cwd_path.parts) < 2
        or cwd_path.parts[1] != "workspace"
        or ".." in cwd_path.parts
    ):
        raise OCIBundleError("OCI working directory must be inside /workspace")

    namespaces = linux.get("namespaces")
    expected_namespaces = {"pid", "ipc", "uts", "mount", "network"}
    if type(namespaces) is not list or any(
        type(item) is not dict for item in namespaces
    ):
        raise OCIBundleError("OCI namespaces are invalid")

    for namespace in namespaces:
        require_exact_keys(namespace, {"type"}, "namespace")

    namespace_types = [item.get("type") for item in namespaces]
    if (
        any(type(value) is not str for value in namespace_types)
        or len(namespace_types) != len(expected_namespaces)
        or set(namespace_types) != expected_namespaces
    ):
        raise OCIBundleError("required OCI namespaces are missing or duplicated")

    mounts = config.get("mounts")
    if type(mounts) is not list or any(type(item) is not dict for item in mounts):
        raise OCIBundleError("OCI mounts are invalid")

    by_destination = {}
    for mount in mounts:
        if set(mount) != {"destination", "type", "source", "options"}:
            raise OCIBundleError("OCI mount contains unsupported fields")
        destination = mount.get("destination")
        if type(destination) is not str or destination in by_destination:
            raise OCIBundleError("OCI mount destinations must be unique")
        by_destination[destination] = mount

    if set(by_destination) != {"/proc", "/tmp", "/workspace"}:
        raise OCIBundleError("OCI mount set does not match the sandbox contract")

    def exact_options(mount, expected):
        options = mount.get("options")
        return (
            type(options) is list
            and all(type(option) is str for option in options)
            and len(options) == len(set(options))
            and set(options) == expected
        )

    proc_mount = by_destination["/proc"]
    if (
        proc_mount.get("type") != "proc"
        or proc_mount.get("source") != "proc"
        or not exact_options(proc_mount, {"nosuid", "noexec", "nodev"})
    ):
        raise OCIBundleError("OCI proc mount violates the sandbox contract")

    required_masked_paths = {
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
    }
    masked_paths = linux.get("maskedPaths")
    if (
        type(masked_paths) is not list
        or any(type(item) is not str for item in masked_paths)
        or len(masked_paths) != len(set(masked_paths))
        or set(masked_paths) != required_masked_paths
    ):
        raise OCIBundleError("OCI maskedPaths do not match the required protection set")

    required_readonly_paths = {
        "/proc/bus",
        "/proc/fs",
        "/proc/irq",
        "/proc/sysrq-trigger",
    }
    readonly_paths = linux.get("readonlyPaths")
    if (
        type(readonly_paths) is not list
        or any(type(item) is not str for item in readonly_paths)
        or len(readonly_paths) != len(set(readonly_paths))
        or set(readonly_paths) != required_readonly_paths
    ):
        raise OCIBundleError(
            "OCI readonlyPaths do not match the required protection set"
        )

    resources = linux.get("resources")
    if type(resources) is not dict:
        raise OCIBundleError("OCI resources section is invalid")
    require_exact_keys(resources, {"cpu", "memory", "pids"}, "resources")

    cpu = resources.get("cpu")
    if type(cpu) is not dict:
        raise OCIBundleError("OCI CPU resource section is invalid")
    require_exact_keys(cpu, {"quota", "period"}, "CPU resource")
    expected_limits = limits_for_policy(policy)
    if (
        type(cpu.get("quota")) is not int
        or type(cpu.get("period")) is not int
        or cpu["quota"] != expected_limits.cpu_quota_microseconds
        or cpu["period"] != expected_limits.cpu_period_microseconds
    ):
        raise OCIBundleError("OCI CPU quota does not match SandboxPolicy")

    pids = resources.get("pids")
    if type(pids) is not dict:
        raise OCIBundleError("OCI pids resource section is invalid")
    require_exact_keys(pids, {"limit"}, "pids resource")
    if type(pids.get("limit")) is not int or pids["limit"] != SANDBOX_HOST_PIDS_LIMIT:
        raise OCIBundleError("OCI pids limit does not match the sandbox contract")

    if "cgroupsPath" in linux:
        cgroups_path = linux["cgroupsPath"]
        if type(cgroups_path) is not str or not _CGROUPS_PATH_PATTERN.fullmatch(
            cgroups_path
        ):
            raise OCIBundleError("OCI cgroupsPath violates the sandbox contract")

    memory = resources.get("memory")
    if type(memory) is not dict:
        raise OCIBundleError("OCI memory resource section is invalid")
    require_exact_keys(memory, {"limit", "swap"}, "memory resource")
    if type(memory.get("swap")) is not int or memory["swap"] != memory.get("limit"):
        raise OCIBundleError("OCI swap limit must disable swap")
    memory_limit = memory.get("limit")
    if type(memory_limit) is not int or memory_limit <= 0:
        raise OCIBundleError("OCI memory limit must be a positive integer")
    if memory_limit != policy.max_memory_bytes:
        raise OCIBundleError("OCI memory limit does not match SandboxPolicy")

    tmp_mount = by_destination["/tmp"]
    expected_tmp_options = {
        "nosuid",
        "nodev",
        "noexec",
        "mode=1777",
        f"size={memory_limit}",
    }
    if (
        tmp_mount.get("type") != "tmpfs"
        or tmp_mount.get("source") != "tmpfs"
        or not exact_options(tmp_mount, expected_tmp_options)
    ):
        raise OCIBundleError("OCI tmpfs mount violates the sandbox contract")

    if "/dev" in by_destination or "/sys" in by_destination:
        raise OCIBundleError("OCI device or sys mounts are prohibited")

    for mount in mounts:
        mtype = mount.get("type")
        if mtype in {"devtmpfs", "devpts", "mqueue"}:
            raise OCIBundleError(f"OCI mount type is prohibited: {mtype}")
        options = mount.get("options")
        if isinstance(options, list) and any(
            type(opt) is str and opt.startswith("device") for opt in options
        ):
            raise OCIBundleError("OCI device mount options are prohibited")

    workspace_mount = by_destination["/workspace"]
    if workspace_mount.get("type") != "bind" or not exact_options(
        workspace_mount,
        {"bind", "rw", "nosuid", "nodev", "noexec"},
    ):
        raise OCIBundleError("OCI workspace bind options violate the contract")

    workspace_source = workspace_mount.get("source")
    if type(workspace_source) is not str:
        raise OCIBundleError("OCI workspace source is invalid")

    try:
        actual_workspace = Path(workspace_source).resolve(strict=True)
    except (OSError, RuntimeError, TypeError, ValueError):
        raise OCIBundleError("OCI workspace source cannot be resolved") from None

    if actual_workspace != expected_workspace or not actual_workspace.is_dir():
        raise OCIBundleError("OCI workspace source is not the authorized workspace")

    rlimits = process.get("rlimits")
    if type(rlimits) is not list or len(rlimits) != 1:
        raise OCIBundleError("OCI CPU rlimit configuration is invalid")

    cpu_limit = rlimits[0]
    if type(cpu_limit) is not dict:
        raise OCIBundleError("OCI CPU rlimit must be an object")
    require_exact_keys(cpu_limit, {"type", "soft", "hard"}, "CPU rlimit")
    if (
        cpu_limit.get("type") != "RLIMIT_CPU"
        or type(cpu_limit.get("soft")) is not int
        or type(cpu_limit.get("hard")) is not int
        or cpu_limit["soft"] != policy.max_cpu_seconds
        or cpu_limit["hard"] != policy.max_cpu_seconds
    ):
        raise OCIBundleError("OCI CPU rlimit does not match SandboxPolicy")


def write_oci_bundle(
    policy: SandboxPolicy,
    config: dict,
    *,
    bundle_dir: Path,
    workspace_dir: Path,
) -> Path:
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
    expanded_bundle_dir = bundle_dir.expanduser()
    if expanded_bundle_dir.is_symlink():
        raise OCIBundleError("bundle directory must not be a symlink")

    try:
        bundle = expanded_bundle_dir.resolve(strict=True)
        workspace = workspace_dir.expanduser().resolve(strict=True)
    except (OSError, RuntimeError, TypeError, ValueError):
        raise OCIBundleError("bundle and workspace paths must resolve safely") from None

    if not bundle.is_dir():
        raise OCIBundleError("bundle directory must already exist")

    if not workspace.is_dir():
        raise OCIBundleError("workspace must be an existing directory")

    if _overlaps(bundle, workspace):
        raise OCIBundleError("bundle directory and workspace must not overlap")

    # Copy caller-owned data using bounded traversal before serialization.
    snapshot = _snapshot_oci_json(config)

    # Validate the independent snapshot before encoding it.
    _validate_oci_config(
        snapshot,
        policy=policy,
        workspace_dir=workspace_dir,
    )

    try:
        payload = _encode_bounded_oci_json(snapshot)
        parsed_snapshot = json.loads(payload)
    except (
        TypeError,
        ValueError,
        UnicodeError,
        RecursionError,
        OverflowError,
    ):
        raise OCIBundleError("OCI config is not valid bounded JSON data") from None

    # Validate the parsed representation too. These are the exact bytes
    # that will be written and published below.
    _validate_oci_config(
        parsed_snapshot,
        policy=policy,
        workspace_dir=workspace_dir,
    )

    required_flags = ("O_DIRECTORY", "O_NOFOLLOW")
    if any(not hasattr(os, name) for name in required_flags):
        raise OCIBundleError("platform lacks required safe directory-open flags")

    directory_flags = (
        os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW | getattr(os, "O_CLOEXEC", 0)
    )
    file_flags = (
        os.O_WRONLY
        | os.O_CREAT
        | os.O_EXCL
        | os.O_NOFOLLOW
        | getattr(os, "O_CLOEXEC", 0)
    )

    try:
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

            # Publish the inode held by the open descriptor, not a pathname.
            _link_fd_exclusive_at(
                temporary_fd,
                "config.json",
                directory_fd,
            )
            published = True

            os.close(temporary_fd)
            temporary_fd = None

            try:
                os.unlink(temporary_name, dir_fd=directory_fd)
            except FileNotFoundError:
                pass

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
            raise OCIBundleError("failed to write or publish OCI config") from None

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
