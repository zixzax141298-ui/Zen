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
import subprocess
import tempfile
from dataclasses import dataclass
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


def _bounded_run(
    argv: Sequence[str],
    *,
    timeout: float,
    max_output_bytes: int,
    cwd: str | None = None,
    env: Mapping[str, str] | None = None,
) -> subprocess.CompletedProcess[bytes]:
    """Run a command with argument array, timeout, and bounded output.

    Never uses shell=True.
    """
    if not argv or any(type(a) is not str for a in argv):
        raise ValueError("argv must be a non-empty sequence of strings")

    try:
        proc = subprocess.Popen(
            list(argv),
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

    stdout = bytearray()
    stderr = bytearray()
    exceeded = False

    try:
        try:
            out, err = proc.communicate(timeout=timeout)
            if out:
                if len(out) > max_output_bytes:
                    exceeded = True
                    stdout.extend(out[:max_output_bytes])
                else:
                    stdout.extend(out)
            if err:
                if len(err) > max_output_bytes:
                    exceeded = True
                    stderr.extend(err[:max_output_bytes])
                else:
                    stderr.extend(err)
        except subprocess.TimeoutExpired:
            _kill_process_group(proc)
            try:
                out, err = proc.communicate(timeout=2.0)
                if out:
                    stdout.extend(out[: max(0, max_output_bytes - len(stdout))])
                if err:
                    stderr.extend(err[: max(0, max_output_bytes - len(stderr))])
            except Exception:
                pass
            raise SandboxUnavailableError(
                f"command timed out after {timeout}s: {argv[0]}"
            )
    finally:
        if proc.poll() is None:
            _kill_process_group(proc)

    if exceeded:
        raise SandboxUnavailableError(
            f"command output exceeded bound ({max_output_bytes} bytes): {argv[0]}"
        )

    return subprocess.CompletedProcess(
        args=list(argv),
        returncode=proc.returncode if proc.returncode is not None else -1,
        stdout=bytes(stdout),
        stderr=bytes(stderr),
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


def _prepare_minimal_rootfs(rootfs: Path) -> None:
    """Create a minimal rootfs directory tree required by OCI/runsc."""
    rootfs.mkdir(parents=True, exist_ok=True)
    for name in ("dev", "proc", "tmp", "workspace"):
        (rootfs / name).mkdir(exist_ok=True)
    try:
        os.chmod(rootfs, 0o755)
    except OSError:
        pass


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
    ):
        self.host_probe = (
            GVisorHostProbe() if host_probe is None else host_probe
        )
        self._configured_runsc_path = runsc_path
        self._executable_lookup = executable_lookup
        self._cached_runtime: RunscRuntimeInfo | None = None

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
        state_dir: tempfile.TemporaryDirectory[str] | None = None
        created = False
        started = False
        timed_out = False
        exit_code = -1

        try:
            state_dir = tempfile.TemporaryDirectory(prefix="zen-gvisor-")
            state_path = Path(state_dir.name).resolve()
            bundle_dir = state_path / "bundle"
            rootfs_dir = bundle_dir / "rootfs"
            bundle_dir.mkdir(parents=True, exist_ok=False)
            _prepare_minimal_rootfs(rootfs_dir)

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

            # create
            create_argv = [
                runsc,
                "create",
                f"--bundle={bundle_dir}",
                container_id,
            ]
            try:
                create_result = _bounded_run(
                    create_argv,
                    timeout=_RUNSC_LIFECYCLE_TIMEOUT_SECONDS,
                    max_output_bytes=64 * 1024,
                    env=env,
                )
            except SandboxUnavailableError as exc:
                raise SandboxExecutionError(
                    f"runsc create failed: {exc}"
                ) from exc

            if create_result.returncode != 0:
                detail = (create_result.stderr or create_result.stdout or b"")[
                    :512
                ].decode("utf-8", errors="replace")
                raise SandboxExecutionError(
                    f"runsc create exited {create_result.returncode}: {detail}"
                )
            created = True

            # start
            start_argv = [runsc, "start", container_id]
            try:
                start_result = _bounded_run(
                    start_argv,
                    timeout=_RUNSC_LIFECYCLE_TIMEOUT_SECONDS,
                    max_output_bytes=64 * 1024,
                    env=env,
                )
            except SandboxUnavailableError as exc:
                raise SandboxExecutionError(
                    f"runsc start failed: {exc}"
                ) from exc

            if start_result.returncode != 0:
                detail = (start_result.stderr or start_result.stdout or b"")[
                    :512
                ].decode("utf-8", errors="replace")
                raise SandboxExecutionError(
                    f"runsc start exited {start_result.returncode}: {detail}"
                )
            started = True

            # wait
            wait_timeout = max(1.0, float(policy.timeout_seconds) + 2.0)
            wait_argv = [runsc, "wait", container_id]
            try:
                wait_result = _bounded_run(
                    wait_argv,
                    timeout=wait_timeout,
                    max_output_bytes=policy.max_output_bytes * 2,
                    env=env,
                )
                raw_out = (wait_result.stdout or b"").strip()
                try:
                    exit_code = (
                        int(raw_out.split()[0])
                        if raw_out
                        else wait_result.returncode
                    )
                except (ValueError, IndexError):
                    exit_code = wait_result.returncode
            except SandboxUnavailableError:
                timed_out = True
                exit_code = -1
                try:
                    _bounded_run(
                        [runsc, "kill", container_id, "KILL"],
                        timeout=5.0,
                        max_output_bytes=4096,
                        env=env,
                    )
                except Exception:
                    pass

            if timed_out:
                return SandboxResult(
                    exit_code=-1,
                    stdout=b"",
                    stderr=b"",
                    timed_out=True,
                )

            return SandboxResult(
                exit_code=exit_code,
                stdout=b"",
                stderr=b"",
                timed_out=False,
            )

        finally:
            if created or started:
                try:
                    _bounded_run(
                        [runtime.path, "delete", "--force", container_id],
                        timeout=_RUNSC_DELETE_TIMEOUT_SECONDS,
                        max_output_bytes=8192,
                        env={"PATH": "/usr/bin:/bin", "HOME": "/tmp"},
                    )
                except Exception:
                    pass

            if state_dir is not None:
                try:
                    state_dir.cleanup()
                except Exception:
                    pass
