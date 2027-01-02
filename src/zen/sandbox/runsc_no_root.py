"""Command-level gVisor lifecycle primitives for no-root-container sandboxes.

The no-root-container mode has two distinct OCI objects: a sandbox (Sentry)
and one or more workload containers attached to it. This client intentionally
does not delete host bundle/state directories. Callers may remove those only
after independently verifying both workload-container and sandbox absence.
"""

from __future__ import annotations

import json
import os
import re
import stat
import subprocess
import time
from collections.abc import Callable, Sequence
from dataclasses import dataclass
from pathlib import Path

from .execution_backend import GuestExecutionRequest
from .contracts import (
    SandboxExecutionError,
    SandboxOutputCollector,
    SandboxUnavailableError,
)
from .gvisor_backend import _bounded_run
from .network_policy import NetworkPolicy

_RUNSC_ID = re.compile(r"zen-[A-Za-z0-9_-]{1,58}\Z")
_STATE_TIMEOUT_SECONDS = 5.0
_STATE_MAX_OUTPUT_BYTES = 8192
_COMMAND_MAX_OUTPUT_BYTES = 1024 * 1024
_DELETE_TIMEOUT_SECONDS = 10.0
_STOP_POLL_INTERVAL_SECONDS = 0.05


class RunscNoRootError(RuntimeError):
    """A no-root-container runsc operation failed or remained unverified."""

    def __init__(
        self,
        message: str,
        *,
        timed_out: bool = False,
        output_exceeded: bool = False,
    ) -> None:
        if type(timed_out) is not bool or type(output_exceeded) is not bool:
            raise TypeError("runsc error flags must be booleans")
        super().__init__(message)
        self.timed_out = timed_out
        self.output_exceeded = output_exceeded


class RunscNoRootInterrupted(RunscNoRootError):
    """An exec request was interrupted after its workload was stopped."""

    def __init__(
        self,
        *,
        stop_verified: bool,
        timed_out: bool = False,
        output_exceeded: bool = False,
    ) -> None:
        if type(stop_verified) is not bool:
            raise TypeError("stop_verified must be a boolean")
        if type(timed_out) is not bool or type(output_exceeded) is not bool:
            raise TypeError("interruption flags must be booleans")
        if timed_out and output_exceeded:
            raise ValueError("an exec interruption cannot be timeout and overflow")
        self.stop_verified = stop_verified
        super().__init__(
            "runsc exec was interrupted; workload termination "
            + ("was verified" if stop_verified else "is unverified"),
            timed_out=timed_out,
            output_exceeded=output_exceeded,
        )


@dataclass(frozen=True, slots=True)
class RunscObjectState:
    """Observed state for one runsc object."""

    object_id: str
    status: str | None
    absent: bool
    detail: str

    @property
    def running(self) -> bool:
        return not self.absent and self.status == "running"

    @property
    def stopped(self) -> bool:
        return not self.absent and self.status == "stopped"


class RunscNoRootClient:
    """Bounded runsc command client with explicit no-root sandbox semantics.

    Network mode is fixed to ``none`` in this first implementation. Egress
    allowlists are not translated into host firewall policy here and therefore
    must be rejected by the higher-level backend.
    """

    def __init__(
        self,
        runsc_path: str | Path,
        runtime_root: str | Path,
        *,
        command_runner: Callable[..., subprocess.CompletedProcess[bytes]] | None = None,
    ) -> None:
        binary = Path(runsc_path).expanduser()
        root = Path(runtime_root).expanduser()
        try:
            binary = binary.resolve(strict=True)
            root_info = root.lstat()
            if not os.path.isfile(binary) or not os.access(binary, os.X_OK):
                raise RunscNoRootError("runsc binary is not executable")
            if stat.S_ISLNK(root_info.st_mode) or not stat.S_ISDIR(root_info.st_mode):
                raise RunscNoRootError("runsc runtime root must be a real directory")
            root = root.resolve(strict=True)
        except RunscNoRootError:
            raise
        except (OSError, RuntimeError, TypeError, ValueError) as exc:
            raise RunscNoRootError(
                "runsc binary or runtime root is unavailable"
            ) from exc
        self.runsc_path = binary
        self.runtime_root = root
        self._command_runner = command_runner or _bounded_run

    @staticmethod
    def validate_network_policy(policy: NetworkPolicy) -> None:
        """Accept deny-all only; no allowlist is silently downgraded."""
        if type(policy) is not NetworkPolicy:
            raise TypeError("policy must be a NetworkPolicy")
        if policy.destinations:
            raise RunscNoRootError(
                "this runsc adapter enforces network=none; egress allowlists "
                "require a separately verified host network policy backend"
            )

    @staticmethod
    def _validate_id(object_id: str) -> str:
        if type(object_id) is not str or not _RUNSC_ID.fullmatch(object_id):
            raise ValueError("runsc object ID is invalid")
        return object_id

    def _run(
        self,
        command: str,
        arguments: Sequence[str] = (),
        *,
        timeout: float = _DELETE_TIMEOUT_SECONDS,
        max_output_bytes: int = _COMMAND_MAX_OUTPUT_BYTES,
        stdin_data: bytes | None = None,
        stdout_collector: Callable[[bytes], None] | None = None,
        stderr_collector: Callable[[bytes], None] | None = None,
    ) -> subprocess.CompletedProcess[bytes]:
        if type(command) is not str or not command or command.startswith("-"):
            raise ValueError("runsc command is invalid")
        if any(type(arg) is not str or "\x00" in arg for arg in arguments):
            raise ValueError("runsc arguments must be NUL-free strings")
        argv = [
            str(self.runsc_path),
            f"--root={self.runtime_root}",
            "--network=none",
            command,
            *arguments,
        ]
        try:
            result = self._command_runner(
                argv,
                timeout=timeout,
                max_output_bytes=max_output_bytes,
                env={"PATH": "/usr/bin:/bin", "HOME": "/"},
                stdin_data=stdin_data,
                stdout_collector=stdout_collector,
                stderr_collector=stderr_collector,
            )
        except Exception as exc:
            message = str(exc).lower()
            timed_out = isinstance(exc, SandboxUnavailableError) and (
                "timed out after" in message
            )
            output_exceeded = isinstance(exc, SandboxExecutionError) or (
                isinstance(exc, SandboxUnavailableError)
                and "output exceeded bound" in message
            )
            raise RunscNoRootError(
                f"runsc {command} invocation failed: {type(exc).__name__}",
                timed_out=timed_out,
                output_exceeded=output_exceeded,
            ) from exc
        if not isinstance(result, subprocess.CompletedProcess):
            raise RunscNoRootError("runsc command runner returned an invalid result")
        return result

    @staticmethod
    def _detail(result: subprocess.CompletedProcess[bytes]) -> str:
        raw = (result.stderr or b"") + b"\n" + (result.stdout or b"")
        return raw.decode("utf-8", errors="replace").strip()[:512]

    @staticmethod
    def _validated_bundle(bundle_dir: str | Path, label: str) -> Path:
        raw_bundle = Path(bundle_dir).expanduser()
        try:
            bundle_info = raw_bundle.lstat()
            if stat.S_ISLNK(bundle_info.st_mode) or not stat.S_ISDIR(
                bundle_info.st_mode
            ):
                raise RunscNoRootError(f"{label} bundle must be a real directory")
            bundle = raw_bundle.resolve(strict=True)
            config_info = (bundle / "config.json").lstat()
            if stat.S_ISLNK(config_info.st_mode) or not stat.S_ISREG(
                config_info.st_mode
            ):
                raise RunscNoRootError(f"{label} config.json must be a regular file")
        except RunscNoRootError:
            raise
        except (OSError, RuntimeError, TypeError, ValueError) as exc:
            raise RunscNoRootError(f"{label} OCI bundle is unavailable") from exc
        return bundle

    def create_sandbox(self, sandbox_id: str, bundle_dir: str | Path) -> None:
        sandbox_id = self._validate_id(sandbox_id)
        bundle = self._validated_bundle(bundle_dir, "sandbox")
        result = self._run(
            "create",
            ("--no-root-container", "--bundle", str(bundle), sandbox_id),
        )
        if result.returncode != 0:
            raise RunscNoRootError(
                f"runsc sandbox create failed: {self._detail(result)}"
            )

    def start_sandbox(self, sandbox_id: str) -> None:
        sandbox_id = self._validate_id(sandbox_id)
        result = self._run("start", (sandbox_id,))
        if result.returncode != 0:
            raise RunscNoRootError(
                f"runsc sandbox start failed: {self._detail(result)}"
            )

    def create_container(self, container_id: str, bundle_dir: str | Path) -> None:
        container_id = self._validate_id(container_id)
        bundle = self._validated_bundle(bundle_dir, "workload")
        result = self._run("create", ("--bundle", str(bundle), container_id))
        if result.returncode != 0:
            raise RunscNoRootError(
                f"runsc workload create failed: {self._detail(result)}"
            )

    def start_container(self, container_id: str) -> None:
        container_id = self._validate_id(container_id)
        result = self._run("start", (container_id,))
        if result.returncode != 0:
            raise RunscNoRootError(
                f"runsc workload start failed: {self._detail(result)}"
            )

    def execute(
        self,
        container_id: str,
        request: GuestExecutionRequest,
        output: SandboxOutputCollector,
        *,
        timeout_seconds: float,
    ) -> subprocess.CompletedProcess[bytes]:
        container_id = self._validate_id(container_id)
        if type(request) is not GuestExecutionRequest:
            raise TypeError("request must be a GuestExecutionRequest")
        if not isinstance(output, SandboxOutputCollector):
            raise TypeError("output must be a SandboxOutputCollector")
        if type(timeout_seconds) not in (int, float) or timeout_seconds <= 0:
            raise ValueError("timeout_seconds must be positive")

        arguments: list[str] = ["--cwd", request.cwd]
        for key, value in sorted(request.environment.items()):
            arguments.extend(("--env", f"{key}={value}"))
        arguments.extend((container_id, *request.argv))
        try:
            result = self._run(
                "exec",
                arguments,
                timeout=float(timeout_seconds),
                max_output_bytes=1024 * 1024,
                stdin_data=request.stdin,
                stdout_collector=output.write_stdout,
                stderr_collector=output.write_stderr,
            )
        except Exception as exc:
            # Killing the host-side runsc exec process group does not prove
            # that the guest process stopped. Retire the whole workload
            # container and verify its absence before reporting interruption.
            if not self.terminate_container(container_id):
                raise RunscNoRootError(
                    "runsc exec was interrupted and workload termination "
                    "could not be verified; runtime state must be retained"
                ) from exc
            raise RunscNoRootInterrupted(
                stop_verified=True,
                timed_out=isinstance(exc, RunscNoRootError) and exc.timed_out,
                output_exceeded=(
                    isinstance(exc, RunscNoRootError) and exc.output_exceeded
                ),
            ) from exc
        return result

    def state(self, object_id: str) -> RunscObjectState:
        object_id = self._validate_id(object_id)
        try:
            result = self._run(
                "state",
                (object_id,),
                timeout=_STATE_TIMEOUT_SECONDS,
                max_output_bytes=_STATE_MAX_OUTPUT_BYTES,
            )
        except RunscNoRootError as exc:
            return RunscObjectState(object_id, None, False, str(exc)[:512])

        if result.returncode != 0:
            detail = self._detail(result)
            expected_absent = (
                f'FetchSpec failed: loading container "{object_id}": '
                "file does not exist"
            )
            if detail == expected_absent:
                return RunscObjectState(object_id, None, True, "absent")
            return RunscObjectState(
                object_id, None, False, f"state query failed: {detail}"
            )
        try:
            payload = json.loads(result.stdout.decode("utf-8"))
        except (UnicodeDecodeError, ValueError):
            return RunscObjectState(object_id, None, False, "state JSON is invalid")
        if not isinstance(payload, dict) or type(payload.get("status")) is not str:
            return RunscObjectState(object_id, None, False, "state status is missing")
        return RunscObjectState(object_id, payload["status"], False, "observed")

    def _wait_for_state(
        self,
        object_id: str,
        *,
        accepted_statuses: frozenset[str] = frozenset(),
        accept_absent: bool = False,
        timeout_seconds: float = 2.0,
    ) -> RunscObjectState:
        deadline = time.monotonic() + timeout_seconds
        last = RunscObjectState(object_id, None, False, "not observed")
        while True:
            last = self.state(object_id)
            if last.absent and accept_absent:
                return last
            if last.status in accepted_statuses:
                return last
            if time.monotonic() >= deadline:
                return last
            time.sleep(
                min(_STOP_POLL_INTERVAL_SECONDS, max(0.0, deadline - time.monotonic()))
            )

    def stop_container(self, container_id: str) -> bool:
        """Gracefully stop, then delete, a workload after state verification.

        Unlike terminate_container(), this method sends TERM only. If the
        workload does not reach stopped/absent before the bounded wait, it
        returns False and retains the runtime object for an explicit kill path.
        """
        container_id = self._validate_id(container_id)
        observed = self.state(container_id)
        if observed.absent:
            return True
        if observed.status == "running":
            try:
                self._run(
                    "kill",
                    ("--all", container_id, "TERM"),
                    timeout=_DELETE_TIMEOUT_SECONDS,
                    max_output_bytes=_STATE_MAX_OUTPUT_BYTES,
                )
            except RunscNoRootError:
                # The state read below, not the signal request, is authoritative.
                pass
            observed = self._wait_for_state(
                container_id,
                accepted_statuses=frozenset({"stopped"}),
                accept_absent=True,
            )
            if observed.absent:
                return True
        if observed.status not in {"created", "stopped"}:
            return False
        try:
            self._run(
                "delete",
                (container_id,),
                timeout=_DELETE_TIMEOUT_SECONDS,
                max_output_bytes=_STATE_MAX_OUTPUT_BYTES,
            )
        except RunscNoRootError:
            pass
        return self._wait_for_state(container_id, accept_absent=True).absent

    def terminate_container(self, container_id: str) -> bool:
        """Kill and delete a workload container only after state verification."""
        container_id = self._validate_id(container_id)
        observed = self.state(container_id)
        if observed.absent:
            return True
        if observed.status == "running":
            try:
                self._run(
                    "kill",
                    ("--all", container_id, "KILL"),
                    timeout=_DELETE_TIMEOUT_SECONDS,
                    max_output_bytes=_STATE_MAX_OUTPUT_BYTES,
                )
            except RunscNoRootError:
                # A failed/ambiguous signal request is not a state observation.
                # Continue to query runsc state before deciding whether cleanup
                # succeeded or whether the object must be retained.
                pass
            observed = self._wait_for_state(
                container_id,
                accepted_statuses=frozenset({"stopped"}),
                accept_absent=True,
            )
            if observed.absent:
                return True
        if observed.status not in {"created", "stopped"}:
            return False

        try:
            self._run(
                "delete",
                (container_id,),
                timeout=_DELETE_TIMEOUT_SECONDS,
                max_output_bytes=_STATE_MAX_OUTPUT_BYTES,
            )
        except RunscNoRootError:
            # Verify absence independently even if the delete request failed.
            pass
        # A failed delete command may still have removed the object; always
        # perform an independent state query before deciding the postcondition.
        absent = self._wait_for_state(container_id, accept_absent=True)
        return absent.absent

    def delete_sandbox(self, sandbox_id: str, *, workload_container_id: str) -> bool:
        """Delete a no-root sandbox only after its workload container is absent.

        This method deliberately does not call ``runsc kill`` on the sandbox
        ID: no-root-container sandboxes have no init process to signal.
        """
        sandbox_id = self._validate_id(sandbox_id)
        workload_container_id = self._validate_id(workload_container_id)
        if not self.state(workload_container_id).absent:
            return False
        observed = self.state(sandbox_id)
        if observed.absent:
            return True
        if observed.status not in {"running", "stopped"}:
            return False
        try:
            self._run(
                "delete",
                (sandbox_id,),
                timeout=_DELETE_TIMEOUT_SECONDS,
                max_output_bytes=_STATE_MAX_OUTPUT_BYTES,
            )
        except RunscNoRootError:
            # The following state read is authoritative, not the command result.
            pass
        absent = self._wait_for_state(sandbox_id, accept_absent=True)
        return absent.absent
