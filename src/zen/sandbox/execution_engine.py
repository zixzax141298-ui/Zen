"""Resolve an interpreter strictly inside a sandbox rootfs and execute via policy runtime."""

from __future__ import annotations

from pathlib import Path
from collections.abc import Sequence

from .contracts import SandboxResult
from .runtime import SandboxRuntime


class ExecutionEngineError(RuntimeError):
    """The requested runtime is not safely available inside the rootfs."""


class ExecutionEngine:
    """Build argv for an in-rootfs interpreter; never execute host interpreters."""

    def __init__(self, runtime: SandboxRuntime, rootfs: Path) -> None:
        if type(runtime) is not SandboxRuntime:
            raise TypeError("runtime must be a SandboxRuntime")
        self.runtime = runtime
        try:
            self.rootfs = Path(rootfs).resolve(strict=True)
        except (OSError, RuntimeError, ValueError) as exc:
            raise ExecutionEngineError("rootfs is unavailable") from exc
        if not self.rootfs.is_dir():
            raise ExecutionEngineError("rootfs must be a directory")

    def _guest_executable(self, guest_path: str) -> str:
        if (
            type(guest_path) is not str
            or not guest_path.startswith("/")
            or "\x00" in guest_path
        ):
            raise ExecutionEngineError(
                "interpreter path must be absolute inside rootfs"
            )
        candidate = self.rootfs / guest_path.lstrip("/")
        try:
            resolved = candidate.resolve(strict=True)
            resolved.relative_to(self.rootfs)
            mode = resolved.stat().st_mode
        except (OSError, RuntimeError, ValueError) as exc:
            raise ExecutionEngineError(
                "interpreter is missing or escapes rootfs"
            ) from exc
        import stat

        if not stat.S_ISREG(mode) or not (mode & 0o111):
            raise ExecutionEngineError("interpreter is not an executable regular file")
        if candidate.is_symlink():
            raise ExecutionEngineError("interpreter path must not be a symlink")
        return guest_path

    def execute(
        self,
        interpreter: str,
        script: str,
        *,
        cwd: Path,
        arguments: Sequence[str] = (),
        environment: dict[str, str] | None = None,
        stdin: bytes = b"",
    ) -> SandboxResult:
        executable = self._guest_executable(interpreter)
        if type(script) is not str or not script.startswith("/") or "\x00" in script:
            raise ExecutionEngineError("script path must be absolute in sandbox")
        if type(arguments) not in (tuple, list) or any(
            type(item) is not str or "\x00" in item for item in arguments
        ):
            raise ExecutionEngineError("invalid interpreter arguments")
        script_path = Path(script)
        try:
            workspace_relative = script_path.relative_to("/workspace")
        except ValueError as exc:
            raise ExecutionEngineError(
                "script path must be inside the mounted /workspace"
            ) from exc
        if not self.runtime.policy.contains_path(cwd):
            raise ExecutionEngineError("working directory is outside workspace policy")
        try:
            resolved_cwd = Path(cwd).resolve(strict=True)
            resolved_script = (
                self.runtime.policy.workspace_root / workspace_relative
            ).resolve(strict=True)
            resolved_script.relative_to(self.runtime.policy.workspace_root)
        except (OSError, RuntimeError, ValueError) as exc:
            raise ExecutionEngineError(
                "script is outside the authorized workspace"
            ) from exc
        if not resolved_script.is_file():
            raise ExecutionEngineError("script is not a regular file")
        argv = (executable, script, *tuple(arguments))
        return self.runtime.run(
            argv, cwd=resolved_cwd, environment=environment, stdin=stdin
        )
