"""Fail-closed gVisor runsc execution backend for ZEN Sandbox.

This module provides a real execution path through the reviewed runsc
runtime. It does NOT claim that the five isolation controls are verified.
CapabilityReport.enforced_controls remains empty until independent
enforcement evidence is established (see PR 2).

Design principles:
- Policy ≠ Configuration ≠ Enforcement ≠ Evidence
- No host execution fallback
- No runc fallback
- No silent security downgrade
- Fail closed on any missing or unverifiable prerequisite
"""

from __future__ import annotations

import json
import os
import re
import secrets
import shutil
import signal
import subprocess
import sys
import tempfile
import time
from collections.abc import Callable, Mapping, Sequence
from contextvars import ContextVar
from dataclasses import dataclass
from pathlib import Path

from .delegated_cgroup_manager import (
    DelegatedCgroup,
    DelegatedCgroupError,
    DelegatedCgroupManager,
)
from .contracts import (
    REQUIRED_CONTROLS,
    CapabilityReport,
    SandboxExecutionError,
    SandboxOutputCollector,
    SandboxRequest,
    SandboxResult,
    SandboxUnavailableError,
)
from .gvisor_host import GVisorHostProbe
from .oci_bundle import OCIBundleError, build_oci_config, write_oci_bundle
from .policy import SandboxPolicy

_RUNSC_VERSION_TIMEOUT_SECONDS = 5.0
_RUNSC_VERSION_MAX_OUTPUT_BYTES = 16 * 1024
_RUNSC_LIFECYCLE_TIMEOUT_SECONDS = 30.0
_RUNSC_DELETE_TIMEOUT_SECONDS = 10.0
_RUNSC_STATE_TIMEOUT_SECONDS = 5.0
_RUNSC_STATE_MAX_OUTPUT_BYTES = 8192
# Bounded polling for runsc to report the container as stopped after a kill.
_STOP_VERIFY_ATTEMPTS = 10
_STOP_VERIFY_INTERVAL_SECONDS = 0.1
_MAX_CONTAINER_ID_LEN = 64
_CONTAINER_ID_PREFIX = "zen-"
_STREAM_CHUNK_SIZE = 4096


def _single_line(line: str) -> str:
    """One evidence entry is one claim: untrusted text must not add lines."""
    return " ".join(line.splitlines())


@dataclass(frozen=True, slots=True)
class RunscRuntimeInfo:
    """Immutable observations about a discovered runsc binary.

    Presence and version are observations only. They do not prove that
    isolation controls are enforced on any particular host.
    """

    path: str
    version: str
    platform: str
    raw_version_output: str

    def to_evidence_lines(self) -> list[str]:
        return [
            f"OBSERVED runsc_path={self.path}",
            f"OBSERVED runsc_version={self.version}",
            f"OBSERVED runsc_platform={self.platform}",
            "NOTICE: runtime presence and version do not prove isolation enforcement",
        ]


@dataclass
class CleanupReport:
    """Record of cleanup attempts; failures are evidence, not silent."""

    container_id: str
    termination_attempted: bool = False
    termination_command_succeeded: bool = False
    termination_error: str = ""
    delete_attempted: bool = False
    delete_succeeded: bool = False
    delete_error: str = ""
    # Command success and independently verified container absence are distinct.
    delete_verification_attempted: bool = False
    delete_verified: bool = False
    delete_verification_error: str = ""
    state_dir_removed: bool = False
    state_dir_path: str = ""
    state_dir_retained: bool = False
    state_dir_status: str = "not_created"
    state_dir_error: str = ""
    # Stop verification is a runsc state observation, not kernel cgroup proof.
    stop_verification_attempted: bool = False
    stop_verified: bool = False
    stop_verification_result: str = "unknown"
    stop_verification_error: str = ""
    delegated_cgroup_required: bool = False
    delegated_cgroup_path: str = ""
    delegated_cgroup_termination_attempted: bool = False
    delegated_cgroup_termination_verified: bool = False
    delegated_cgroup_remove_attempted: bool = False
    delegated_cgroup_removed: bool = False
    delegated_cgroup_limits_verified: bool = False
    delegated_cgroup_observation_error: str = ""
    delegated_cgroup_error: str = ""

    def to_evidence_lines(self) -> list[str]:
        lines = [
            f"OBSERVED cleanup_container_id={self.container_id}",
            f"OBSERVED cleanup_termination_attempted={self.termination_attempted}",
            f"OBSERVED cleanup_termination_command_succeeded={self.termination_command_succeeded}",
        ]
        lines.extend(
            [
                f"OBSERVED cleanup_stop_verification_attempted={self.stop_verification_attempted}",
                f"OBSERVED cleanup_stop_verified={self.stop_verified}",
                f"OBSERVED cleanup_stop_verification_result={self.stop_verification_result}",
            ]
        )
        if self.stop_verification_error:
            lines.append(
                f"OBSERVED cleanup_stop_verification_error={self.stop_verification_error[:256]}"
            )
        if self.state_dir_path:
            lines.append(f"OBSERVED cleanup_state_dir_path={self.state_dir_path}")
        lines.append(f"OBSERVED cleanup_state_dir_retained={self.state_dir_retained}")
        lines.append(f"OBSERVED cleanup_state_dir_status={self.state_dir_status}")
        if self.termination_error:
            lines.append(
                f"OBSERVED cleanup_termination_error={self.termination_error[:256]}"
            )
        lines.extend(
            [
                f"OBSERVED cleanup_delete_attempted={self.delete_attempted}",
                f"OBSERVED cleanup_delete_succeeded={self.delete_succeeded}",
                f"OBSERVED cleanup_delete_verification_attempted={self.delete_verification_attempted}",
                f"OBSERVED cleanup_delete_verified={self.delete_verified}",
            ]
        )
        if self.delete_error:
            lines.append(f"OBSERVED cleanup_delete_error={self.delete_error[:256]}")
        if self.delete_verification_error:
            lines.append(
                f"OBSERVED cleanup_delete_verification_error={self.delete_verification_error[:256]}"
            )
        lines.append(f"OBSERVED cleanup_state_dir_removed={self.state_dir_removed}")
        if self.delegated_cgroup_required:
            lines.extend(
                [
                    f"OBSERVED cleanup_delegated_cgroup_path={self.delegated_cgroup_path}",
                    "OBSERVED cleanup_delegated_cgroup_termination_attempted="
                    f"{self.delegated_cgroup_termination_attempted}",
                    "OBSERVED cleanup_delegated_cgroup_termination_verified="
                    f"{self.delegated_cgroup_termination_verified}",
                    "OBSERVED cleanup_delegated_cgroup_remove_attempted="
                    f"{self.delegated_cgroup_remove_attempted}",
                    f"OBSERVED cleanup_delegated_cgroup_removed={self.delegated_cgroup_removed}",
                    "OBSERVED cleanup_delegated_cgroup_limits_verified="
                    f"{self.delegated_cgroup_limits_verified}",
                ]
            )
        if self.delegated_cgroup_observation_error:
            lines.append(
                "OBSERVED cleanup_delegated_cgroup_observation_error="
                f"{self.delegated_cgroup_observation_error[:256]}"
            )
        if self.delegated_cgroup_error:
            lines.append(
                f"OBSERVED cleanup_delegated_cgroup_error={self.delegated_cgroup_error[:256]}"
            )
        if self.state_dir_error:
            lines.append(
                f"OBSERVED cleanup_state_dir_error={self.state_dir_error[:256]}"
            )
        if self.cleanup_error:
            lines.append(f"OBSERVED cleanup_error={self.cleanup_error[:1024]}")
        lines.append(f"OBSERVED cleanup_status={self.cleanup_status}")
        return [_single_line(line) for line in lines]

    @property
    def security_relevant_failure(self) -> bool:
        """True when guest termination, container deletion, or state cleanup fails."""
        termination_failed = (
            self.termination_attempted
            and not self.termination_command_succeeded
            and not self.stop_verified
        )
        container_cleanup_failed = self.delete_attempted and not self.delete_verified
        state_cleanup_failed = bool(self.state_dir_error)
        stop_unverified = self.stop_verification_attempted and not self.stop_verified
        delegated_cgroup_failed = self.delegated_cgroup_required and not (
            self.delegated_cgroup_limits_verified
            and self.delegated_cgroup_termination_verified
            and self.delegated_cgroup_removed
        )
        return (
            termination_failed
            or container_cleanup_failed
            or state_cleanup_failed
            or stop_unverified
            or delegated_cgroup_failed
        )

    @property
    def cleanup_error(self) -> str:
        """Return a bounded aggregate of recorded cleanup errors."""
        errors = [
            self.termination_error,
            self.stop_verification_error,
            self.delete_error,
            self.delete_verification_error,
            self.state_dir_error,
            self.delegated_cgroup_observation_error,
            self.delegated_cgroup_error,
        ]
        return " | ".join(error for error in errors if error)[:1024]

    @property
    def cleanup_status(self) -> str:
        """Return PROVEN only when every required cleanup state is verified."""
        if self.stop_verification_attempted and not self.stop_verified:
            return "UNKNOWN"
        if self.delete_verification_attempted and not self.delete_verified:
            return "UNKNOWN"
        if self.delegated_cgroup_required and not (
            self.delegated_cgroup_limits_verified
            and self.delegated_cgroup_termination_verified
            and self.delegated_cgroup_removed
        ):
            return "UNKNOWN"
        if self.security_relevant_failure:
            return "FAILED"
        # Nothing observed is not proof.
        if not (self.stop_verified or self.state_dir_removed):
            return "UNKNOWN"
        return "PROVEN"


class RunscDiscoveryError(SandboxUnavailableError):
    """Raised when runsc cannot be located or validated for execution."""


def _kill_process_group(
    proc: subprocess.Popen[bytes],
    process_group_id: int | None = None,
) -> None:
    """Terminate the captured process group and reap the direct child.

    A successful killpg call is not proof that every descendant stopped.
    The caller must retain its independent cleanup evidence.
    """
    pgid = process_group_id
    if pgid is None:
        pgid = proc.pid

    try:
        if pgid > 0:
            os.killpg(pgid, signal.SIGKILL)
    except (ProcessLookupError, PermissionError, OSError):
        pass

    try:
        proc.wait(timeout=2.0)
    except subprocess.TimeoutExpired:
        try:
            proc.kill()
        except OSError:
            pass
        try:
            proc.wait(timeout=2.0)
        except (subprocess.TimeoutExpired, OSError):
            pass


def _stream_bounded(
    stream,
    *,
    limit: int,
    on_chunk: Callable[[bytes], None] | None = None,
) -> tuple[bytearray, bool]:
    """Read available binary data while retaining at most limit bytes."""
    buf = bytearray()
    exceeded = False

    if stream is None:
        return buf, False

    reader = getattr(stream, "read1", stream.read)

    try:
        while True:
            chunk = reader(_STREAM_CHUNK_SIZE)
            if not chunk:
                break

            remaining = max(0, limit - len(buf))
            accepted = chunk[:remaining]

            if accepted:
                buf.extend(accepted)
                if on_chunk is not None:
                    on_chunk(bytes(accepted))

            if len(accepted) != len(chunk):
                exceeded = True
                break

    except (OSError, ValueError):
        pass

    return buf, exceeded


def _bounded_run(
    argv: Sequence[str],
    *,
    timeout: float,
    max_output_bytes: int,
    cwd: str | None = None,
    env: Mapping[str, str] | None = None,
    stdin_data: bytes | None = None,
    stdout_collector: Callable[[bytes], None] | None = None,
    stderr_collector: Callable[[bytes], None] | None = None,
) -> subprocess.CompletedProcess[bytes]:
    """Run a command with nonblocking bounded I/O and process-group cleanup.

    Output limits apply independently to stdout and stderr.
    Timeout covers stdin delivery as well as process execution.
    """
    import selectors

    if not argv or any(type(arg) is not str for arg in argv):
        raise ValueError("argv must be a non-empty sequence of strings")

    if timeout <= 0:
        raise ValueError("timeout must be positive")

    if max_output_bytes < 0:
        raise ValueError("max_output_bytes must not be negative")

    if stdin_data is not None and not isinstance(stdin_data, bytes):
        raise TypeError("stdin_data must be bytes or None")

    try:
        proc = subprocess.Popen(
            list(argv),
            stdin=subprocess.PIPE if stdin_data is not None else None,
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
            cwd=cwd,
            env=dict(env) if env is not None else None,
            start_new_session=True,
            bufsize=0,
        )
    except OSError as exc:
        raise SandboxUnavailableError(f"failed to spawn process: {argv[0]}") from exc

    # start_new_session=True makes the child's PID its initial PGID.
    # Capture this value immediately; getpgid(pid) can fail after leader exit.
    process_group_id = proc.pid

    stdout_buf = bytearray()
    stderr_buf = bytearray()
    exceeded = False
    timed_out = False

    selector = selectors.DefaultSelector()
    streams = {}
    stdin_offset = 0
    deadline = time.monotonic() + timeout
    cleanup_deadline = None
    leader_exit_handled = False
    termination_started = False

    def close_stream(stream):
        try:
            selector.unregister(stream)
        except (KeyError, ValueError, OSError):
            pass
        try:
            stream.close()
        except (OSError, ValueError):
            pass

    def terminate_group():
        nonlocal termination_started, cleanup_deadline

        if termination_started:
            return

        termination_started = True
        cleanup_deadline = time.monotonic() + 2.0
        _kill_process_group(proc, process_group_id)

        if proc.stdin is not None:
            close_stream(proc.stdin)

    try:
        for stream, target, collector in (
            (proc.stdout, stdout_buf, stdout_collector),
            (proc.stderr, stderr_buf, stderr_collector),
        ):
            if stream is None:
                continue

            os.set_blocking(stream.fileno(), False)
            selector.register(stream, selectors.EVENT_READ)
            streams[stream] = (target, collector)

        if proc.stdin is not None:
            os.set_blocking(proc.stdin.fileno(), False)

            if stdin_data:
                selector.register(proc.stdin, selectors.EVENT_WRITE)
            else:
                close_stream(proc.stdin)

        while selector.get_map():
            now = time.monotonic()

            if not termination_started:
                if now >= deadline and proc.poll() is None:
                    timed_out = True
                    terminate_group()

                elif exceeded:
                    terminate_group()

                elif proc.poll() is not None:
                    # A successful leader exit does not imply that its
                    # descendants have exited. Kill the original process group.
                    leader_exit_handled = True
                    terminate_group()

            if (
                termination_started
                and cleanup_deadline is not None
                and now >= cleanup_deadline
            ):
                for key in list(selector.get_map().values()):
                    close_stream(key.fileobj)
                break

            wait_time = 0.02

            if not termination_started:
                wait_time = min(wait_time, max(0.0, deadline - now))
            elif cleanup_deadline is not None:
                wait_time = min(
                    wait_time,
                    max(0.0, cleanup_deadline - now),
                )

            events = selector.select(wait_time)

            for key, mask in events:
                stream = key.fileobj

                if proc.stdin is not None and stream is proc.stdin:
                    try:
                        remaining = len(stdin_data) - stdin_offset

                        if remaining <= 0:
                            close_stream(stream)
                            continue

                        chunk = stdin_data[
                            stdin_offset : stdin_offset + min(65536, remaining)
                        ]

                        written = os.write(stream.fileno(), chunk)
                        stdin_offset += written

                        if stdin_offset >= len(stdin_data):
                            close_stream(stream)

                    except (BrokenPipeError, OSError, ValueError):
                        close_stream(stream)

                    continue

                target, collector = streams[stream]

                try:
                    chunk = os.read(stream.fileno(), _STREAM_CHUNK_SIZE)
                except BlockingIOError:
                    continue
                except (OSError, ValueError):
                    close_stream(stream)
                    continue

                if not chunk:
                    close_stream(stream)
                    continue

                remaining = max(0, max_output_bytes - len(target))
                accepted = chunk[:remaining]

                if accepted:
                    target.extend(accepted)

                    if collector is not None:
                        collector(bytes(accepted))

                if len(accepted) != len(chunk):
                    exceeded = True

            if proc.poll() is not None and not leader_exit_handled:
                leader_exit_handled = True
                terminate_group()

        # Reap the direct child even when its pipes closed first.
        try:
            proc.wait(timeout=2.0)
        except subprocess.TimeoutExpired:
            terminate_group()
            try:
                proc.wait(timeout=2.0)
            except subprocess.TimeoutExpired:
                pass

    finally:
        # Always attempt cleanup, including collector/selector exceptions.
        terminate_group()

        for key in list(selector.get_map().values()):
            close_stream(key.fileobj)

        selector.close()

        if proc.poll() is None:
            try:
                proc.wait(timeout=2.0)
            except subprocess.TimeoutExpired:
                try:
                    proc.kill()
                except OSError:
                    pass
                try:
                    proc.wait(timeout=2.0)
                except subprocess.TimeoutExpired:
                    pass

    if timed_out:
        raise SandboxUnavailableError(f"command timed out after {timeout}s: {argv[0]}")

    if exceeded:
        raise SandboxUnavailableError(
            f"command output exceeded bound ({max_output_bytes} bytes): {argv[0]}"
        )

    return subprocess.CompletedProcess(
        args=list(argv),
        returncode=proc.returncode if proc.returncode is not None else -1,
        stdout=bytes(stdout_buf),
        stderr=bytes(stderr_buf),
    )


def discover_runsc(
    *,
    executable_lookup: Callable[[str], str | None] = shutil.which,
    version_runner: Callable[..., subprocess.CompletedProcess[bytes]] | None = None,
) -> RunscRuntimeInfo:
    """Locate and validate a runsc binary.

    Returns observations only. A successful discovery does not prove that
    any isolation control is enforced.
    """
    try:
        path = executable_lookup("runsc")
    except Exception as exc:
        raise RunscDiscoveryError("runsc lookup failed") from exc

    if not path:
        raise RunscDiscoveryError("runsc executable not found on PATH")

    path = str(Path(path).resolve())

    if not os.path.isfile(path):
        raise RunscDiscoveryError(f"runsc path is not a file: {path}")

    if not os.access(path, os.X_OK):
        raise RunscDiscoveryError(f"runsc is not executable: {path}")

    runner = version_runner or (
        lambda argv, **kw: _bounded_run(
            argv,
            timeout=_RUNSC_VERSION_TIMEOUT_SECONDS,
            max_output_bytes=_RUNSC_VERSION_MAX_OUTPUT_BYTES,
        )
    )

    try:
        result = runner([path, "--version"])
    except SandboxUnavailableError as exc:
        raise RunscDiscoveryError("runsc version command failed") from exc
    except Exception as exc:
        raise RunscDiscoveryError("failed to obtain runsc version") from exc

    raw = (result.stdout or b"") + b"\n" + (result.stderr or b"")
    text = raw.decode("utf-8", errors="replace").strip()

    if result.returncode != 0 and not text:
        raise RunscDiscoveryError(
            f"runsc --version failed with code {result.returncode}"
        )

    version = "unknown"
    platform = "unknown"
    for line in text.splitlines():
        lower = line.lower()
        if "version" in lower:
            m = re.search(r"version\s+(\S+)", line, re.IGNORECASE)
            if m:
                version = m.group(1)
            else:
                version = line.strip()[:128]
        if "platform" in lower or "systrap" in lower or "kvm" in lower:
            platform = line.strip()[:128]

    if version == "unknown" and text:
        for line in text.splitlines():
            if line.strip():
                version = line.strip()[:128]
                break

    return RunscRuntimeInfo(
        path=path,
        version=version,
        platform=platform,
        raw_version_output=text[:_RUNSC_VERSION_MAX_OUTPUT_BYTES],
    )


def _make_container_id() -> str:
    """Generate a unique, collision-resistant container identifier."""
    token = secrets.token_hex(12)
    cid = f"{_CONTAINER_ID_PREFIX}{token}"
    if len(cid) > _MAX_CONTAINER_ID_LEN:
        cid = cid[:_MAX_CONTAINER_ID_LEN]
    return cid


def _prepare_minimal_rootfs(
    rootfs: Path,
    request: SandboxRequest,
    policy: SandboxPolicy,
) -> list[str]:
    """Prepare an explicit, reproducible minimal rootfs.

    Strategy (documented and fail-closed):
    - Create the directory skeleton required by OCI/runsc.
    - Create NO device nodes (P1-03: no device is granted by this backend).
    - Do NOT copy host binaries, interpreters, or libraries into the rootfs.
    - The workload executable must be available via the workspace bind-mount
      (container path under /workspace). Host-path executables are rejected.
    - Returns evidence lines describing what was prepared.

    This deliberately avoids silent host-execution fallback.
    """
    evidence: list[str] = [
        "OBSERVED rootfs_strategy=workspace_bind_only_no_host_binary_copy",
    ]

    rootfs.mkdir(parents=True, exist_ok=True)
    for name in ("dev", "proc", "tmp", "workspace"):
        (rootfs / name).mkdir(exist_ok=True)

    # P1-03: no device nodes are created. A failed mknod previously left
    # execution running without a defined device policy (fail-open). The
    # guest device set is now defined by the OCI bundle, not by this code.
    evidence.append("OBSERVED rootfs_device_nodes=none_created_by_policy")

    try:
        os.chmod(rootfs, 0o755)
    except OSError:
        pass

    argv0 = request.argv[0]
    if argv0.startswith("/") and not argv0.startswith("/workspace"):
        raise SandboxExecutionError(
            "executable must reside under the workspace bind-mount "
            f"(/workspace/...); host path rejected: {argv0}"
        )

    evidence.append(f"OBSERVED rootfs_argv0={argv0}")
    evidence.append("NOTICE: rootfs contains no host binaries or interpreters")
    return evidence


class GVisorBackend:
    """Executable gVisor runsc backend with strict fail-closed behavior.

    Execution is performed only through a validated runsc binary and a
    private OCI bundle. CapabilityReport.enforced_controls is intentionally
    left empty: presence of a working lifecycle is not evidence that the
    five isolation controls are enforced.
    """

    def __init__(
        self,
        host_probe: GVisorHostProbe | None = None,
        *,
        runsc_path: str | None = None,
        executable_lookup: Callable[[str], str | None] = shutil.which,
        command_runner: Callable[..., subprocess.CompletedProcess[bytes]] | None = None,
        delegated_cgroup_root: Path | None = None,
        delegated_cgroup_manager: DelegatedCgroupManager | None = None,
    ):
        self.host_probe = GVisorHostProbe() if host_probe is None else host_probe
        configured_root = delegated_cgroup_root
        if configured_root is None:
            configured_value = os.environ.get("ZEN_DELEGATED_CGROUP_ROOT")
            configured_root = Path(configured_value) if configured_value else None
        if delegated_cgroup_manager is not None and configured_root is not None:
            raise ValueError(
                "provide delegated_cgroup_manager or delegated_cgroup_root, not both"
            )
        self.delegated_cgroup_manager = (
            delegated_cgroup_manager
            if delegated_cgroup_manager is not None
            else (
                DelegatedCgroupManager(configured_root)
                if configured_root is not None
                else None
            )
        )
        self._configured_runsc_path = runsc_path
        self._executable_lookup = executable_lookup
        self._command_runner = command_runner
        self._cached_runtime: RunscRuntimeInfo | None = None
        self._last_cleanup_context: ContextVar[CleanupReport | None] = ContextVar(
            "zen_gvisor_last_cleanup", default=None
        )
        self._last_evidence_context: ContextVar[tuple[str, ...]] = ContextVar(
            "zen_gvisor_last_evidence", default=()
        )

    @property
    def last_cleanup(self) -> CleanupReport | None:
        """Return cleanup diagnostics for the current execution context."""
        return self._last_cleanup_context.get()

    @last_cleanup.setter
    def last_cleanup(self, value: CleanupReport | None) -> None:
        if value is not None and not isinstance(value, CleanupReport):
            raise TypeError("last_cleanup must be a CleanupReport or None")
        self._last_cleanup_context.set(value)

    @property
    def last_evidence_lines(self) -> list[str]:
        """Return a copy of evidence for the current execution context."""
        return list(self._last_evidence_context.get())

    @last_evidence_lines.setter
    def last_evidence_lines(self, value: Sequence[str]) -> None:
        if type(value) not in (list, tuple):
            raise TypeError("last_evidence_lines must be a list or tuple")
        if any(type(line) is not str for line in value):
            raise TypeError("evidence lines must contain strings")
        self._last_evidence_context.set(tuple(value))

    def _run(
        self,
        argv: Sequence[str],
        *,
        timeout: float,
        max_output_bytes: int,
        env: Mapping[str, str] | None = None,
        stdin_data: bytes | None = None,
        stdout_collector: Callable[[bytes], None] | None = None,
        stderr_collector: Callable[[bytes], None] | None = None,
    ) -> subprocess.CompletedProcess[bytes]:
        runner = self._command_runner or _bounded_run
        return runner(
            argv,
            timeout=timeout,
            max_output_bytes=max_output_bytes,
            env=env,
            stdin_data=stdin_data,
            stdout_collector=stdout_collector,
            stderr_collector=stderr_collector,
        )

    def _resolve_runtime(self) -> RunscRuntimeInfo:
        if self._cached_runtime is not None:
            return self._cached_runtime

        if self._configured_runsc_path:
            path = self._configured_runsc_path

            def lookup(name: str) -> str | None:
                if name == "runsc":
                    return path
                return self._executable_lookup(name)

            info = discover_runsc(executable_lookup=lookup)
        else:
            info = discover_runsc(executable_lookup=self._executable_lookup)

        self._cached_runtime = info
        return info

    def probe(self, policy: SandboxPolicy) -> CapabilityReport:
        if type(policy) is not SandboxPolicy:
            raise SandboxUnavailableError("gVisor probe requires a valid SandboxPolicy")

        host_evidence = self.host_probe.collect()
        lines = [host_evidence.to_text(), ""]

        try:
            runtime = self._resolve_runtime()
            lines.extend(runtime.to_evidence_lines())
            lines.append("OBSERVED runsc_discovery=success")
        except RunscDiscoveryError as exc:
            lines.append(f"OBSERVED runsc_discovery=failed:{exc}")
            lines.append("NOTICE: runsc is unavailable; execution will be rejected")
        except Exception as exc:  # noqa: BLE001 - Convert unexpected discovery failures into a fail-closed probe observation.
            lines.append(f"OBSERVED runsc_discovery=error:{type(exc).__name__}")
            lines.append("NOTICE: runsc discovery failed; execution will be rejected")

        if self.delegated_cgroup_manager is None:
            lines.append("UNKNOWN delegated_cgroup_root=not_configured")
        else:
            lines.append("OBSERVED delegated_cgroup_root=configured_not_verified")
        lines.append("")
        lines.append(
            "NOTICE: CapabilityReport.enforced_controls is empty; "
            "runtime presence does not prove process, filesystem, network, "
            "resource, or secret isolation"
        )

        return CapabilityReport(
            enforced_controls=frozenset(),
            evidence="\n".join(lines),
        )

    def _cleanup(
        self,
        runtime: RunscRuntimeInfo,
        container_id: str,
        state_dir: Path | tempfile.TemporaryDirectory[str] | None,
        *,
        container_was_registered: bool,
        termination_required: bool = False,
        delegated_cgroup: DelegatedCgroup | None = None,
        delegated_cgroup_limits_verified: bool = False,
        delegated_cgroup_observation_error: str = "",
    ) -> CleanupReport:
        """Coordinate guest termination, container deletion, and state cleanup."""
        report = CleanupReport(container_id=container_id)
        if delegated_cgroup is not None:
            report.delegated_cgroup_required = True
            report.delegated_cgroup_path = str(delegated_cgroup.path)
            report.delegated_cgroup_limits_verified = delegated_cgroup_limits_verified
            report.delegated_cgroup_observation_error = (
                delegated_cgroup_observation_error[:256]
            )

        if isinstance(state_dir, Path):
            report.state_dir_path = str(state_dir)
        elif state_dir is not None:
            state_dir_name = getattr(state_dir, "name", None)
            if isinstance(state_dir_name, str):
                report.state_dir_path = state_dir_name

        if state_dir is not None:
            report.state_dir_retained = True
            report.state_dir_status = "retained"

        env = {"PATH": "/usr/bin:/bin", "HOME": "/tmp"}
        stop_detail = ""

        if container_was_registered:

            def request_termination() -> None:
                if report.termination_attempted:
                    return

                report.termination_attempted = True
                try:
                    result = self._run(
                        [runtime.path, "kill", "--all", container_id, "KILL"],
                        timeout=_RUNSC_DELETE_TIMEOUT_SECONDS,
                        max_output_bytes=8192,
                        env=env,
                    )
                    report.termination_command_succeeded = result.returncode == 0

                    if result.returncode != 0:
                        detail = (result.stderr or result.stdout or b"")[:256]
                        report.termination_error = (
                            detail.decode("utf-8", errors="replace")
                            or f"runsc kill --all exited {result.returncode}"
                        )
                except Exception as exc:  # noqa: BLE001 - Record unexpected termination failures and continue independent stop verification.
                    report.termination_command_succeeded = False
                    report.termination_error = (f"{type(exc).__name__}:{exc}")[:256]

            # Explicitly requested termination happens before stop verification.
            if termination_required:
                request_termination()

            # A normal runsc run exit is not proof that the container stopped.
            report.stop_verification_attempted = True
            try:
                verified, stop_detail = self._verify_stopped(runtime, container_id, env)
            except Exception as exc:  # noqa: BLE001 - Treat unexpected stop-verification failures as unverified.
                verified = False
                stop_detail = f"state query error:{type(exc).__name__}"

            # Normal completion that still reports running/unknown is escalated.
            if not verified and not report.termination_attempted:
                request_termination()
                report.stop_verification_attempted = True
                try:
                    verified, stop_detail = self._verify_stopped(
                        runtime, container_id, env
                    )
                except Exception as exc:  # noqa: BLE001 - Preserve state when the post-termination verification fails.
                    verified = False
                    stop_detail = f"state query error:{type(exc).__name__}"

            report.stop_verified = verified
            report.stop_verification_result = stop_detail
            if not verified:
                report.stop_verification_error = stop_detail[:256]

            # A stopped container can be deleted. An already-absent
            # container must not receive a redundant delete command.
            if verified and stop_detail == "stopped":
                report.delete_attempted = True

                try:
                    result = self._run(
                        [runtime.path, "delete", "--force", container_id],
                        timeout=_RUNSC_DELETE_TIMEOUT_SECONDS,
                        max_output_bytes=8192,
                        env=env,
                    )
                    report.delete_succeeded = result.returncode == 0

                    if result.returncode != 0:
                        detail = (result.stderr or result.stdout or b"")[:256]
                        report.delete_error = (
                            detail.decode("utf-8", errors="replace")
                            or f"runsc delete exited {result.returncode}"
                        )

                except Exception as exc:  # noqa: BLE001 - Record unexpected deletion failures and still verify container absence.
                    report.delete_succeeded = False
                    report.delete_error = (f"{type(exc).__name__}:{exc}")[:256]

                # A zero exit from runsc delete is not proof of absence.
                # Verify independently; preserve state unless absence is proven.
                report.delete_verification_attempted = True
                try:
                    absent, absence_detail = self._verify_absent(
                        runtime, container_id, env
                    )
                except Exception as exc:  # noqa: BLE001 - Treat unexpected absence-verification failures as unverified.
                    absent = False
                    absence_detail = f"state query error:{type(exc).__name__}"
                report.delete_verified = absent
                if not absent:
                    report.delete_verification_error = absence_detail[:256]

        if delegated_cgroup is not None:
            report.delegated_cgroup_termination_attempted = True
            try:
                report.delegated_cgroup_termination_verified = bool(
                    self.delegated_cgroup_manager
                    and self.delegated_cgroup_manager.terminate_all(delegated_cgroup)
                )
                if not report.delegated_cgroup_termination_verified:
                    report.delegated_cgroup_error = (
                        "cgroup populated state did not reach zero"
                    )
            except Exception as exc:  # noqa: BLE001 - Preserve cgroup cleanup failure as security evidence.
                report.delegated_cgroup_error = (
                    f"termination:{type(exc).__name__}:{exc}"
                )[:256]

            if report.delegated_cgroup_termination_verified:
                report.delegated_cgroup_remove_attempted = True
                try:
                    report.delegated_cgroup_removed = bool(
                        self.delegated_cgroup_manager
                        and self.delegated_cgroup_manager.remove_empty(delegated_cgroup)
                    )
                    if not report.delegated_cgroup_removed:
                        report.delegated_cgroup_error = (
                            "empty cgroup removal was not verified"
                        )
                except Exception as exc:  # noqa: BLE001 - Preserve cgroup removal failure as security evidence.
                    report.delegated_cgroup_error = (
                        f"remove:{type(exc).__name__}:{exc}"
                    )[:256]

        # A state directory is removable only when runsc state and delegated
        # cgroup cleanup are both independently verified.
        runsc_cleanup_safe = not container_was_registered or (
            report.stop_verified
            and (
                stop_detail == "absent"
                or (report.delete_attempted and report.delete_verified)
            )
        )
        cgroup_cleanup_safe = delegated_cgroup is None or (
            report.delegated_cgroup_limits_verified
            and report.delegated_cgroup_termination_verified
            and report.delegated_cgroup_removed
        )
        state_cleanup_safe = runsc_cleanup_safe and cgroup_cleanup_safe

        if state_dir is not None and state_cleanup_safe:
            try:
                if isinstance(state_dir, Path):
                    shutil.rmtree(state_dir)
                else:
                    state_dir.cleanup()

                report.state_dir_removed = True
                report.state_dir_retained = False
                report.state_dir_status = "removed"

            except FileNotFoundError:
                # Repeated cleanup is idempotent when the directory is already absent.
                report.state_dir_removed = True
                report.state_dir_retained = False
                report.state_dir_status = "removed"
            except Exception as exc:  # noqa: BLE001 - Retain state and report unexpected filesystem cleanup failures.
                report.state_dir_removed = False
                report.state_dir_retained = True
                report.state_dir_status = "retained"
                report.state_dir_error = (f"{type(exc).__name__}:{exc}")[:256]

        self.last_cleanup = report
        return report

    @staticmethod
    def _parse_runsc_status(stdout: bytes) -> str | None:
        """Return the top-level "status" string from `runsc state` JSON, if any."""
        try:
            data = json.loads(stdout.decode("utf-8"))
        except (UnicodeDecodeError, ValueError):
            return None
        if not isinstance(data, dict):
            return None
        status = data.get("status")
        return status if isinstance(status, str) else None

    def _verify_stopped(
        self,
        runtime: RunscRuntimeInfo,
        container_id: str,
        env: Mapping[str, str],
    ) -> tuple[bool, str]:
        """Return verified stopped/absent state using bounded runsc queries.

        "absent" is accepted only for runsc's specific FetchSpec
        file-not-found response. Other command failures remain unverified.
        """
        last_detail = "no state observation"

        for attempt in range(_STOP_VERIFY_ATTEMPTS):
            if attempt:
                time.sleep(_STOP_VERIFY_INTERVAL_SECONDS)

            try:
                result = self._run(
                    [runtime.path, "state", container_id],
                    timeout=_RUNSC_STATE_TIMEOUT_SECONDS,
                    max_output_bytes=_RUNSC_STATE_MAX_OUTPUT_BYTES,
                    env=dict(env),
                )

            except Exception as exc:  # noqa: BLE001 - Keep unexpected runsc state-query failures unverified.
                last_detail = f"state query error:{type(exc).__name__}"
                continue

            if result.returncode != 0:
                output = (result.stderr or b"") + b"\n" + (result.stdout or b"")
                detail = output.decode("utf-8", errors="replace").strip()

                expected_absent_message = (
                    f'FetchSpec failed: loading container "{container_id}": '
                    "file does not exist"
                )

                if detail == expected_absent_message:
                    return True, "absent"

                last_detail = f"runsc state exited {result.returncode}" + (
                    f": {detail[:192]}" if detail else ""
                )
                continue

            status = self._parse_runsc_status(result.stdout or b"")

            if status == "stopped":
                return True, "stopped"

            last_detail = "status unparseable" if status is None else f"status={status}"

        return False, last_detail

    def _verify_absent(
        self,
        runtime: RunscRuntimeInfo,
        container_id: str,
        env: Mapping[str, str],
    ) -> tuple[bool, str]:
        """Return true only after runsc reports the exact container as absent.

        A successful delete command or a stopped state is not proof of
        deletion. All other state responses remain unverified.
        """
        last_detail = "no absence observation"

        for attempt in range(_STOP_VERIFY_ATTEMPTS):
            if attempt:
                time.sleep(_STOP_VERIFY_INTERVAL_SECONDS)

            try:
                result = self._run(
                    [runtime.path, "state", container_id],
                    timeout=_RUNSC_STATE_TIMEOUT_SECONDS,
                    max_output_bytes=_RUNSC_STATE_MAX_OUTPUT_BYTES,
                    env=dict(env),
                )
            except Exception as exc:  # noqa: BLE001 - Keep unexpected absence-query failures unverified.
                last_detail = f"state query error:{type(exc).__name__}"
                continue

            if result.returncode != 0:
                output = (result.stderr or b"") + b"\n" + (result.stdout or b"")
                detail = output.decode("utf-8", errors="replace").strip()
                expected_absent_message = (
                    f'FetchSpec failed: loading container "{container_id}": '
                    "file does not exist"
                )
                if detail == expected_absent_message:
                    return True, "absent"
                last_detail = f"runsc state exited {result.returncode}" + (
                    f": {detail[:192]}" if detail else ""
                )
                continue

            status = self._parse_runsc_status(result.stdout or b"")
            last_detail = (
                "container still present; status unparseable"
                if status is None
                else f"container still present; status={status}"
            )

        return False, last_detail

    def _kill_container(
        self,
        runtime: RunscRuntimeInfo,
        container_id: str,
    ) -> list[str]:
        """Ask runsc to SIGKILL the guest container and record the outcome.

        P1-04: killing the host-side runsc process is not enough. This sends
        KILL to the container itself. A zero exit code is recorded as an
        observation only. It does NOT prove that the guest or its descendants
        stopped. Stop is verified separately by _verify_stopped(), and the
        container is deleted only after that verification succeeds.
        """
        lines: list[str] = []
        try:
            result = self._run(
                [runtime.path, "kill", "--all", container_id, "KILL"],
                timeout=_RUNSC_DELETE_TIMEOUT_SECONDS,
                max_output_bytes=8192,
                env={"PATH": "/usr/bin:/bin", "HOME": "/tmp"},
            )
            lines.append(f"OBSERVED guest_kill_exit={result.returncode}")
        except Exception as exc:  # noqa: BLE001 - Record guest termination errors without claiming successful termination.
            lines.append(f"OBSERVED guest_kill_error={type(exc).__name__}")
        return lines

    def execute(
        self,
        request: SandboxRequest,
        policy: SandboxPolicy,
        output: object,
    ) -> SandboxResult:
        self.last_cleanup = None
        self.last_evidence_lines = []
        if type(request) is not SandboxRequest:
            raise SandboxExecutionError("request must be a SandboxRequest")
        if type(policy) is not SandboxPolicy:
            raise SandboxExecutionError("policy must be a SandboxPolicy")
        if not isinstance(output, SandboxOutputCollector):
            raise SandboxExecutionError("output must be a SandboxOutputCollector")

        # Gate on the backend itself, not only in SandboxRuntime: a direct
        # caller must not run a workload while any required control is unproven.
        missing = REQUIRED_CONTROLS - self.probe(policy).enforced_controls
        if missing:
            raise SandboxUnavailableError(
                "required isolation controls are unproven: "
                + ", ".join(sorted(missing))
            )

        if self.delegated_cgroup_manager is None:
            raise SandboxUnavailableError(
                "delegated cgroup v2 root is not configured; refusing execution"
            )

        try:
            runtime = self._resolve_runtime()
        except RunscDiscoveryError as exc:
            raise SandboxUnavailableError(
                f"runsc unavailable for execution: {exc}"
            ) from exc

        container_id = _make_container_id()
        delegated_cgroup: DelegatedCgroup | None = None
        state_dir: Path | None = None
        container_registered = False
        termination_required = False
        timed_out = False
        stop_verified = False
        delegated_cgroup_limits_verified = False
        delegated_cgroup_observation_error = ""
        exit_code = -1
        evidence: list[str] = []

        try:
            try:
                delegated_cgroup = self.delegated_cgroup_manager.create(
                    container_id, policy
                )
                evidence.append(
                    "OBSERVED delegated_cgroup_relative_path="
                    + delegated_cgroup.relative_path
                )
                evidence.append(
                    "OBSERVED delegated_cgroup_limits_configured="
                    + ",".join(delegated_cgroup.configured)
                )
            except (DelegatedCgroupError, OSError) as exc:
                raise SandboxUnavailableError(
                    f"delegated cgroup preparation failed: {type(exc).__name__}"
                ) from exc

            state_path = Path(tempfile.mkdtemp(prefix="zen-gvisor-")).resolve()
            state_dir = state_path
            bundle_dir = state_path / "bundle"
            rootfs_dir = bundle_dir / "rootfs"
            bundle_dir.mkdir(parents=True, exist_ok=False)

            try:
                rootfs_evidence = _prepare_minimal_rootfs(rootfs_dir, request, policy)
                evidence.extend(rootfs_evidence)
            except SandboxExecutionError:
                raise
            except Exception as exc:
                raise SandboxExecutionError(
                    f"rootfs preparation failed: {type(exc).__name__}"
                ) from exc

            try:
                config = build_oci_config(
                    request,
                    policy,
                    bundle_dir=bundle_dir,
                    rootfs_dir=rootfs_dir,
                )
                evidence.append(
                    "OBSERVED oci_cgroups_path=not_used_host_preexec_attachment"
                )
                write_oci_bundle(
                    policy,
                    config,
                    bundle_dir=bundle_dir,
                    workspace_dir=policy.workspace_root,
                )
            except OCIBundleError as exc:
                raise SandboxExecutionError(
                    f"OCI bundle construction failed: {exc}"
                ) from exc
            except Exception as exc:
                raise SandboxExecutionError(
                    f"OCI bundle construction error: {type(exc).__name__}"
                ) from exc

            runsc = runtime.path
            env = {
                "PATH": "/usr/bin:/bin",
                "HOME": "/tmp",
            }

            run_argv = [
                runsc,
                "run",
                f"--bundle={bundle_dir}",
                container_id,
            ]
            launcher = str(Path(__file__).with_name("cgroup_exec.py").resolve())
            launch_argv = [
                sys.executable,
                "-I",
                "-S",
                launcher,
                "--cgroup-dir",
                str(delegated_cgroup.path),
                "--",
                *run_argv,
            ]
            container_registered = True
            termination_required = True
            wait_timeout = max(1.0, float(policy.timeout_seconds) + 2.0)

            def on_stdout(chunk: bytes) -> None:
                output.write_stdout(chunk)

            def on_stderr(chunk: bytes) -> None:
                output.write_stderr(chunk)

            try:
                run_result = self._run(
                    launch_argv,
                    timeout=wait_timeout,
                    max_output_bytes=policy.max_output_bytes,
                    env=env,
                    stdin_data=request.stdin if request.stdin else None,
                    stdout_collector=on_stdout,
                    stderr_collector=on_stderr,
                )
                exit_code = run_result.returncode
                termination_required = False
                evidence.append("OBSERVED lifecycle=run_completed")
                evidence.append(f"OBSERVED exit_code={exit_code}")
            except SandboxUnavailableError as exc:
                msg = str(exc).lower()
                if "timed out" in msg:
                    timed_out = True
                    exit_code = -1
                    evidence.append("OBSERVED lifecycle=run_timeout")
                elif "exceeded bound" in msg:
                    evidence.append("OBSERVED lifecycle=output_overflow")
                    raise SandboxExecutionError(
                        f"workload output exceeded configured limit: {exc}"
                    ) from exc
                else:
                    evidence.append(f"OBSERVED lifecycle=run_failed:{exc}")
                    raise SandboxExecutionError(f"runsc run failed: {exc}") from exc

            if timed_out:
                evidence.append("OBSERVED stop_reason=timeout")

        finally:
            if delegated_cgroup is not None:
                try:
                    cgroup_snapshot = self.delegated_cgroup_manager.inspect(
                        delegated_cgroup, policy
                    )
                except Exception as exc:  # Observer failure must never prevent cleanup.
                    evidence.append(
                        f"UNKNOWN delegated_cgroup_observation={type(exc).__name__}"
                    )
                    delegated_cgroup_observation_error = type(exc).__name__
                else:
                    evidence.extend(cgroup_snapshot.evidence_lines())
                    delegated_cgroup_limits_verified = (
                        cgroup_snapshot.configuration_status == "MATCHED"
                        and cgroup_snapshot.populated in (0, 1)
                    )
                    if not delegated_cgroup_limits_verified:
                        delegated_cgroup_observation_error = (
                            "resource readback or populated state did not match"
                        )

            cleanup = self._cleanup(
                runtime,
                container_id,
                state_dir,
                container_was_registered=container_registered,
                termination_required=termination_required,
                delegated_cgroup=delegated_cgroup,
                delegated_cgroup_limits_verified=delegated_cgroup_limits_verified,
                delegated_cgroup_observation_error=delegated_cgroup_observation_error,
            )
            stop_verified = cleanup.stop_verified
            evidence.extend(cleanup.to_evidence_lines())
            # argv and runsc messages are untrusted and may contain newlines.
            evidence[:] = [_single_line(line) for line in evidence]

            if cleanup.security_relevant_failure:
                failures = []

                if (
                    cleanup.termination_attempted
                    and not cleanup.termination_command_succeeded
                    and not cleanup.stop_verified
                ):
                    failures.append(
                        "guest termination failed: "
                        + (cleanup.termination_error or "unknown error")
                    )

                if cleanup.delete_attempted and not cleanup.delete_succeeded:
                    failures.append(
                        "container deletion failed: "
                        + (cleanup.delete_error or "unknown error")
                    )
                elif cleanup.delete_attempted and not cleanup.delete_verified:
                    failures.append(
                        "container deletion not verified: "
                        + (cleanup.delete_verification_error or "unknown error")
                    )

                if cleanup.state_dir_error:
                    failures.append(
                        "state directory cleanup failed: " + cleanup.state_dir_error
                    )

                if cleanup.stop_verification_attempted and not cleanup.stop_verified:
                    failures.append(
                        "workload stop not verified: "
                        + (cleanup.stop_verification_error or "unknown")
                    )

                if getattr(cleanup, "delegated_cgroup_required", False) and not (
                    getattr(cleanup, "delegated_cgroup_limits_verified", False)
                    and getattr(cleanup, "delegated_cgroup_termination_verified", False)
                    and getattr(cleanup, "delegated_cgroup_removed", False)
                ):
                    failures.append(
                        "delegated cgroup cleanup not verified: "
                        + (
                            getattr(cleanup, "delegated_cgroup_error", "")
                            or getattr(
                                cleanup, "delegated_cgroup_observation_error", ""
                            )
                            or "unknown"
                        )
                    )

                evidence.append(
                    _single_line(
                        "FAIL cleanup_security_relevant_failure=" + "; ".join(failures)
                    )
                )

                self.last_evidence_lines = list(evidence)

                # Raising here cancels a pending successful return.
                # If execution already raised, Python retains that
                # original exception as the new exception's context.
                raise SandboxExecutionError(
                    "fail-closed cleanup failure: " + "; ".join(failures)
                )

            self.last_evidence_lines = list(evidence)

        return SandboxResult(
            exit_code=-1 if timed_out else exit_code,
            stdout=b"",
            stderr=b"",
            timed_out=timed_out,
            stop_verified=stop_verified,
            evidence_lines=tuple(evidence),
        )
