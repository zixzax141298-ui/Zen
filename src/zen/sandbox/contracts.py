"""Typed contracts between the sandbox runtime and an OS isolation backend."""
from collections.abc import Mapping
from dataclasses import dataclass, field
from pathlib import Path
from types import MappingProxyType
from typing import Protocol

REQUIRED_CONTROLS = frozenset({
    "process_isolation",
    "filesystem_isolation",
    "network_isolation",
    "resource_limits",
    "secret_isolation",
})


@dataclass(frozen=True, slots=True)
class SandboxRequest:
    argv: tuple[str, ...]
    cwd: Path
    environment: Mapping[str, str] = field(default_factory=dict)
    stdin: bytes = b""

    def __post_init__(self) -> None:
        if (
            type(self.argv) is not tuple
            or not self.argv
            or any(
                type(arg) is not str or not arg or "\x00" in arg
                for arg in self.argv
            )
        ):
            raise ValueError("argv must be a non-empty tuple of valid strings")

        if not isinstance(self.cwd, Path):
            raise TypeError("cwd must be a Path")

        if not isinstance(self.environment, Mapping):
            raise TypeError("environment must be a mapping")

        snapshot = {}
        for key, value in self.environment.items():
            if (
                type(key) is not str
                or not key
                or "\x00" in key
                or type(value) is not str
                or "\x00" in value
            ):
                raise ValueError("environment contains an invalid entry")
            snapshot[key] = value

        if type(self.stdin) is not bytes:
            raise ValueError("stdin must be bytes")

        object.__setattr__(
            self, "environment", MappingProxyType(snapshot)
        )


@dataclass(frozen=True, slots=True)
class CapabilityReport:
    """Backend's evidence-backed list of controls it can enforce."""

    enforced_controls: frozenset[str]
    evidence: str = ""

    def __post_init__(self) -> None:
        controls = self.enforced_controls

        if type(controls) is not frozenset:
            raise ValueError("enforced_controls must be a frozenset")

        if any(
            type(control) is not str or control not in REQUIRED_CONTROLS
            for control in controls
        ):
            raise ValueError("enforced_controls contains an unknown control")

        if type(self.evidence) is not str or not self.evidence.strip():
            raise ValueError("evidence must be a non-empty string")

    @property
    def missing_controls(self) -> frozenset[str]:
        return REQUIRED_CONTROLS - self.enforced_controls


@dataclass(frozen=True, slots=True)
class SandboxResult:
    exit_code: int
    stdout: bytes = b""
    stderr: bytes = b""
    timed_out: bool = False
    # Independently recorded observations; empty does not claim stop proof.
    stop_verified: bool = False
    evidence_lines: tuple[str, ...] = ()

    def __post_init__(self) -> None:
        if type(self.exit_code) is not int:
            raise ValueError("exit_code must be an integer")

        if type(self.stdout) is not bytes:
            raise ValueError("stdout must be bytes")

        if type(self.stderr) is not bytes:
            raise ValueError("stderr must be bytes")

        if type(self.timed_out) is not bool:
            raise ValueError("timed_out must be a boolean")

        if type(self.stop_verified) is not bool:
            raise ValueError("stop_verified must be a boolean")

        lines = self.evidence_lines
        if type(lines) is not tuple or any(type(item) is not str for item in lines):
            raise ValueError("evidence_lines must be a tuple of strings")


class SandboxOutputCollector:
    """Thread-safe bounded collector for streamed backend output."""

    def __init__(self, max_output_bytes: int):
        from threading import Lock

        if (
            type(max_output_bytes) is not int
            or max_output_bytes <= 0
        ):
            raise ValueError("max_output_bytes must be a positive integer")

        self._limit = max_output_bytes
        self._stdout = bytearray()
        self._stderr = bytearray()
        self._exceeded = False
        self._violated = False
        self._lock = Lock()

    @property
    def stdout(self) -> bytes:
        with self._lock:
            return bytes(self._stdout)

    @property
    def stderr(self) -> bytes:
        with self._lock:
            return bytes(self._stderr)

    @property
    def exceeded(self) -> bool:
        with self._lock:
            return self._exceeded

    @property
    def violated(self) -> bool:
        """Whether any output contract violation has occurred."""
        with self._lock:
            return self._violated

    def write_stdout(self, chunk: bytes) -> None:
        self._write(self._stdout, chunk)

    def write_stderr(self, chunk: bytes) -> None:
        self._write(self._stderr, chunk)

    def _write(self, target: bytearray, chunk: bytes) -> None:
        if type(chunk) is not bytes:
            with self._lock:
                self._violated = True
            raise SandboxExecutionError("backend output chunks must be bytes")

        with self._lock:
            if len(target) + len(chunk) > self._limit:
                self._exceeded = True
                self._violated = True
                raise SandboxExecutionError(
                    "backend exceeded the configured output limit while streaming"
                )
            target.extend(chunk)


class SandboxBackend(Protocol):
    """OS-specific backend. Implementations must enforce, not merely simulate."""

    def probe(self, policy: object) -> CapabilityReport:
        """Return controls proven available for this exact host and policy."""
        ...

    def execute(
        self,
        request: SandboxRequest,
        policy: object,
        output: SandboxOutputCollector,
    ) -> SandboxResult:
        """Stream stdout/stderr to output while the process is running.

        Returned SandboxResult stdout/stderr must remain empty. Output must
        never be buffered without bounds and returned only after completion.
        """
        ...


class SandboxUnavailableError(RuntimeError):
    """Raised when required isolation cannot be proven."""


class SandboxExecutionError(RuntimeError):
    """Raised when backend output violates the declared execution contract."""
