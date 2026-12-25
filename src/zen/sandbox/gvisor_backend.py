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

import os
import re
import secrets
import shutil
import signal
import stat
import subprocess
import tempfile
import threading
import time
from dataclasses import dataclass, field
from pathlib import Path
from typing import Callable, Mapping, Sequence

from .contracts import (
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
_MAX_CONTAINER_ID_LEN = 64
_CONTAINER_ID_PREFIX = "zen-"
_STREAM_CHUNK_SIZE = 4096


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
    delete_attempted: bool = False
    delete_succeeded: bool = False
    delete_error: str = ""
    state_dir_removed: bool = False
    state_dir_preserved: bool = False
    state_dir_error: str = ""

    def to_evidence_lines(self) -> list[str]:
        lines = [
            f"OBSERVED cleanup_container_id={self.container_id}",
            f"OBSERVED cleanup_delete_attempted={self.delete_attempted}",
            f"OBSERVED cleanup_delete_succeeded={self.delete_succeeded}",
        ]
        if self.delete_error:
            lines.append(f"OBSERVED cleanup_delete_error={self.delete_error[:256]}")
        lines.append(f"OBSERVED cleanup_state_dir_removed={self.state_dir_removed}")
        lines.append(f"OBSERVED cleanup_state_dir_preserved={self.state_dir_preserved}")
        if self.state_dir_error:
            lines.append(f"OBSERVED cleanup_state_dir_error={self.state_dir_error[:256]}")
        return lines

    @property
    def security_relevant_failure(self) -> bool:
        """True when container or temporary state may remain."""
        container_cleanup_failed = (
            self.delete_attempted and not self.delete_succeeded
        )
        state_cleanup_failed = bool(self.state_dir_error)
        return container_cleanup_failed or state_cleanup_failed


class RunscDiscoveryError(SandboxUnavailableError):
    """Raised when runsc cannot be located or validated for execution."""


def _kill_process_group(proc: subprocess.Popen[bytes]) -> None:
    """Best-effort termination of the process and its group."""
    try:
        if proc.pid:
            os.killpg(os.getpgid(proc.pid), signal.SIGKILL)
    except (OSError, ProcessLookupError):
        try:
            proc.kill()
        except OSError:
            pass
    try:
        proc.wait(timeout=2.0)
    except Exception:
        pass


def _stream_bounded(
    stream,
    *,
    limit: int,
    on_chunk: Callable[[bytes], None] | None = None,
) -> tuple[bytearray, bool]:
    """Read from a binary stream with a hard byte limit.

    Returns (data, exceeded). Calls on_chunk for each accepted chunk.
    Stops reading once the limit would be exceeded.
    """
    buf = bytearray()
    exceeded = False
    if stream is None:
        return buf, False
    try:
        while True:
            chunk = stream.read(_STREAM_CHUNK_SIZE)
            if not chunk:
                break
            if len(buf) + len(chunk) > limit:
                remaining = limit - len(buf)
                if remaining > 0:
                    part = chunk[:remaining]
                    buf.extend(part)
                    if on_chunk is not None:
                        on_chunk(bytes(part))
                exceeded = True
                break
            buf.extend(chunk)
            if on_chunk is not None:
                on_chunk(chunk)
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
    """Run a command with argument array, timeout, and hard-bounded streaming output.

    Never uses shell=True. Output is streamed and truncated at max_output_bytes
    per stream; the process group is terminated on overflow or timeout.
    """
    if not argv or any(type(a) is not str for a in argv):
        raise ValueError("argv must be a non-empty sequence of strings")

    try:
        proc = subprocess.Popen(
            list(argv),
            stdin=subprocess.PIPE if stdin_data is not None else None,
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
            cwd=cwd,
            env=dict(env) if env is not None else None,
            start_new_session=True,
        )
    except OSError as exc:
        raise SandboxUnavailableError(
            f"failed to spawn process: {argv[0]}"
        ) from exc

    stdout_buf = bytearray()
    stderr_buf = bytearray()
    exceeded = False
    timed_out = False

    def _reader(stream, target: bytearray, collector: Callable[[bytes], None] | None) -> None:
        nonlocal exceeded
        data, over = _stream_bounded(
            stream, limit=max_output_bytes, on_chunk=collector
        )
        target.extend(data)
        if over:
            exceeded = True

    try:
        if stdin_data is not None and proc.stdin is not None:
            try:
                proc.stdin.write(stdin_data)
                proc.stdin.close()
            except OSError:
                pass

        stdout_thread = threading.Thread(
            target=_reader,
            args=(proc.stdout, stdout_buf, stdout_collector),
            daemon=True,
        )
        stderr_thread = threading.Thread(
            target=_reader,
            args=(proc.stderr, stderr_buf, stderr_collector),
            daemon=True,
        )
        stdout_thread.start()
        stderr_thread.start()

        deadline = time.monotonic() + timeout
        while proc.poll() is None:
            if time.monotonic() >= deadline:
                timed_out = True
                _kill_process_group(proc)
                break
            if exceeded:
                _kill_process_group(proc)
                break
            time.sleep(0.02)

        stdout_thread.join(timeout=2.0)
        stderr_thread.join(timeout=2.0)

        if proc.poll() is None:
            _kill_process_group(proc)

    finally:
        if proc.poll() is None:
            _kill_process_group(proc)

    if timed_out:
        raise SandboxUnavailableError(
            f"command timed out after {timeout}s: {argv[0]}"
        )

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
        raise RunscDiscoveryError(
            "runsc version command failed"
        ) from exc
    except Exception as exc:
        raise RunscDiscoveryError(
            "failed to obtain runsc version"
        ) from exc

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
    - Create essential device nodes when the host permits mknod.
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

    devices = (
        ("null", 0o666, stat.S_IFCHR, os.makedev(1, 3)),
        ("zero", 0o666, stat.S_IFCHR, os.makedev(1, 5)),
        ("urandom", 0o666, stat.S_IFCHR, os.makedev(1, 9)),
    )
    for name, mode, kind, dev in devices:
        node = rootfs / "dev" / name
        try:
            if not node.exists():
                os.mknod(node, mode | kind, dev)
                os.chmod(node, mode)
            evidence.append(f"OBSERVED rootfs_device_{name}=created")
        except OSError as exc:
            evidence.append(
                f"OBSERVED rootfs_device_{name}=unavailable:{exc.errno}"
            )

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
    ):
        self.host_probe = (
            GVisorHostProbe() if host_probe is None else host_probe
        )
        self._configured_runsc_path = runsc_path
        self._executable_lookup = executable_lookup
        self._command_runner = command_runner
        self._cached_runtime: RunscRuntimeInfo | None = None
        self.last_cleanup: CleanupReport | None = None
        self.last_evidence_lines: list[str] = []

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
            raise SandboxUnavailableError(
                "gVisor probe requires a valid SandboxPolicy"
            )

        host_evidence = self.host_probe.collect()
        lines = [host_evidence.to_text(), ""]

        try:
            runtime = self._resolve_runtime()
            lines.extend(runtime.to_evidence_lines())
            lines.append("OBSERVED runsc_discovery=success")
        except RunscDiscoveryError as exc:
            lines.append(f"OBSERVED runsc_discovery=failed:{exc}")
            lines.append(
                "NOTICE: runsc is unavailable; execution will be rejected"
            )
        except Exception as exc:
            lines.append(f"OBSERVED runsc_discovery=error:{type(exc).__name__}")
            lines.append(
                "NOTICE: runsc discovery failed; execution will be rejected"
            )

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
    ) -> CleanupReport:
        """Always attempt cleanup; record failures as evidence."""
        report = CleanupReport(container_id=container_id)
        env = {"PATH": "/usr/bin:/bin", "HOME": "/tmp"}

        # A delete is necessary only after runsc run was attempted.
        # The invocation may have partially created a container even if
        # runsc run subsequently failed.
        if container_was_registered:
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
                    report.delete_error = detail.decode(
                        "utf-8", errors="replace"
                    )
            except Exception as exc:
                report.delete_succeeded = False
                report.delete_error = f"{type(exc).__name__}:{exc}"[:256]

        if (
            state_dir is not None
            and container_was_registered
            and not report.delete_succeeded
        ):
            try:
                if isinstance(state_dir, Path):
                    retained_path = state_dir
                    report.state_dir_preserved = (
                        retained_path.is_dir()
                        and not retained_path.is_symlink()
                    )
                else:
                    # TemporaryDirectory owns the path; its cleanup is
                    # intentionally withheld when container deletion fails.
                    report.state_dir_preserved = False
                    report.state_dir_error = (
                        "cannot independently verify retained temporary directory"
                    )
                if (
                    not report.state_dir_preserved
                    and not report.state_dir_error
                ):
                    report.state_dir_error = (
                        "retained state directory missing or not a real directory"
                    )
            except OSError as exc:
                report.state_dir_preserved = False
                report.state_dir_error = (
                    f"{type(exc).__name__}:{exc}"
                )[:256]
        elif state_dir is not None:
            try:
                if isinstance(state_dir, Path):
                    shutil.rmtree(state_dir)
                else:
                    state_dir.cleanup()
                report.state_dir_removed = True
            except Exception as exc:
                report.state_dir_removed = False
                report.state_dir_error = f"{type(exc).__name__}:{exc}"[:256]

        self.last_cleanup = report
        return report

    def execute(
        self,
        request: SandboxRequest,
        policy: SandboxPolicy,
        output: object,
    ) -> SandboxResult:
        if type(request) is not SandboxRequest:
            raise SandboxExecutionError("request must be a SandboxRequest")
        if type(policy) is not SandboxPolicy:
            raise SandboxExecutionError("policy must be a SandboxPolicy")
        if not isinstance(output, SandboxOutputCollector):
            raise SandboxExecutionError(
                "output must be a SandboxOutputCollector"
            )

        try:
            runtime = self._resolve_runtime()
        except RunscDiscoveryError as exc:
            raise SandboxUnavailableError(
                f"runsc unavailable for execution: {exc}"
            ) from exc

        container_id = _make_container_id()
        state_dir: Path | None = None
        container_registered = False
        timed_out = False
        exit_code = -1
        evidence: list[str] = []

        try:
            state_dir = Path(tempfile.mkdtemp(prefix="zen-gvisor-"))
            state_path = state_dir.resolve()
            bundle_dir = state_path / "bundle"
            rootfs_dir = bundle_dir / "rootfs"
            bundle_dir.mkdir(parents=True, exist_ok=False)

            try:
                rootfs_evidence = _prepare_minimal_rootfs(
                    rootfs_dir, request, policy
                )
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
            container_registered = True
            wait_timeout = max(1.0, float(policy.timeout_seconds) + 2.0)

            def on_stdout(chunk: bytes) -> None:
                output.write_stdout(chunk)

            def on_stderr(chunk: bytes) -> None:
                output.write_stderr(chunk)

            try:
                run_result = self._run(
                    run_argv,
                    timeout=wait_timeout,
                    max_output_bytes=policy.max_output_bytes,
                    env=env,
                    stdin_data=request.stdin if request.stdin else None,
                    stdout_collector=on_stdout,
                    stderr_collector=on_stderr,
                )
                exit_code = run_result.returncode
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
                    raise SandboxExecutionError(
                        f"runsc run failed: {exc}"
                    ) from exc

            if timed_out:
                evidence.extend(
                    (
                        "ATTEMPTED stop_action=kill_process_group",
                        "OBSERVED stop_reason=timeout",
                    )
                )

        finally:
            cleanup = self._cleanup(
                runtime,
                container_id,
                state_dir,
                container_was_registered=container_registered,
            )
            evidence.extend(cleanup.to_evidence_lines())

            if cleanup.security_relevant_failure:
                failures = []

                if cleanup.delete_attempted and not cleanup.delete_succeeded:
                    failures.append(
                        "container deletion failed: "
                        + (cleanup.delete_error or "unknown error")
                    )

                if cleanup.state_dir_error:
                    failures.append(
                        "state directory cleanup failed: "
                        + cleanup.state_dir_error
                    )

                evidence.append(
                    "FAIL cleanup_security_relevant_failure="
                    + "; ".join(failures)
                )

                self.last_evidence_lines = list(evidence)

                # Raising here cancels a pending successful return.
                # If execution already raised, Python retains that
                # original exception as the new exception's context.
                raise SandboxExecutionError(
                    "fail-closed cleanup failure: "
                    + "; ".join(failures)
                )

            self.last_evidence_lines = list(evidence)

        return SandboxResult(
            exit_code=-1 if timed_out else exit_code,
            stdout=b"",
            stderr=b"",
            timed_out=timed_out,
            stop_verified=False,
            evidence_lines=tuple(evidence),
        )
