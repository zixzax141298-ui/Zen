"""Provider-neutral lifecycle contract for isolated execution backends.

This module defines an interface only. It does not implement isolation and
must never be used as evidence that a backend enforces any security control.
"""

from __future__ import annotations

import math
import re
from collections.abc import Mapping
from dataclasses import dataclass, field
from datetime import datetime, timezone
from enum import Enum
from pathlib import PurePosixPath
from types import MappingProxyType
from typing import Protocol, runtime_checkable

from .network_policy import NetworkPolicy
from .contracts import (
    CapabilityReport,
    SandboxOutputCollector,
    SandboxResult,
)

_SANDBOX_ID = re.compile(r"zen-[A-Za-z0-9_-]{1,58}\Z")
_BACKEND_ID = re.compile(r"[a-z][a-z0-9_-]{1,31}\Z")


class ExecutionState(str, Enum):
    """Normalized lifecycle states shared by execution providers."""

    CREATED = "CREATED"
    STARTING = "STARTING"
    RUNNING = "RUNNING"
    STOPPING = "STOPPING"
    STOPPED = "STOPPED"
    FAILED = "FAILED"
    UNKNOWN = "UNKNOWN"
    ABSENT = "ABSENT"


class EvidenceStatus(str, Enum):
    """Evidence outcome; UNKNOWN is deliberately not equivalent to PROVEN."""

    PROVEN = "PROVEN"
    FAILED = "FAILED"
    UNKNOWN = "UNKNOWN"


@dataclass(frozen=True, slots=True)
class ExecutionResourceSpec:
    """Requested resource envelope; values are intent until independently proven."""

    cpu_millicores: int
    memory_bytes: int
    pids_limit: int
    disk_bytes: int
    timeout_seconds: float

    def __post_init__(self) -> None:
        for name in ("cpu_millicores", "memory_bytes", "pids_limit", "disk_bytes"):
            value = getattr(self, name)
            if type(value) is not int or value <= 0:
                raise ValueError(f"{name} must be a positive integer")
        if type(self.timeout_seconds) not in (int, float):
            raise ValueError("timeout_seconds must be a finite positive number")
        try:
            timeout = float(self.timeout_seconds)
        except (OverflowError, ValueError):
            raise ValueError(
                "timeout_seconds must be a finite positive number"
            ) from None
        if not math.isfinite(timeout) or timeout <= 0:
            raise ValueError("timeout_seconds must be a finite positive number")
        object.__setattr__(self, "timeout_seconds", timeout)


_WORKSPACE_ID = re.compile(r"[A-Za-z0-9][A-Za-z0-9_-]{0,63}\\Z")
_IMAGE_REFERENCE = re.compile(r"[A-Za-z0-9][A-Za-z0-9._/:@+-]{0,254}\\Z")


def _validate_guest_path(value: str, field_name: str) -> str:
    """Validate a lexical POSIX guest path; no host path is accepted here."""
    if (
        type(value) is not str
        or not value.startswith("/")
        or len(value) > 4096
        or "\\x00" in value
        or any(ord(char) < 32 or ord(char) == 127 for char in value)
    ):
        raise ValueError(f"{field_name} must be a bounded absolute guest path")
    parts = value.split("/")
    if any(part in {".", ".."} for part in parts) or "//" in value:
        raise ValueError(f"{field_name} must be normalized without traversal")
    normalized = str(PurePosixPath(value))
    if normalized != value:
        raise ValueError(f"{field_name} must be normalized")
    return value


@dataclass(frozen=True, slots=True)
class ExecutionCreateSpec:
    """Immutable inputs required before a provider allocates an instance.

    workspace_id is an opaque control-plane identifier, never a host path.
    guest_workspace_path is the mount location inside the isolated guest.
    The backend must resolve workspace_id through a trusted workspace manager
    and must not accept caller-supplied host filesystem paths.
    """

    sandbox_id: str
    resources: ExecutionResourceSpec
    network_policy: NetworkPolicy
    workspace_id: str
    guest_workspace_path: str = "/workspace"
    image: str = "python:3.12-slim"

    def __post_init__(self) -> None:
        if type(self.sandbox_id) is not str or not _SANDBOX_ID.fullmatch(
            self.sandbox_id
        ):
            raise ValueError("sandbox_id is invalid")
        if type(self.resources) is not ExecutionResourceSpec:
            raise ValueError("resources must be an ExecutionResourceSpec")
        if type(self.network_policy) is not NetworkPolicy:
            raise ValueError("network_policy must be a NetworkPolicy")
        if type(self.workspace_id) is not str or not _WORKSPACE_ID.fullmatch(
            self.workspace_id
        ):
            raise ValueError("workspace_id is invalid")
        guest_path = _validate_guest_path(
            self.guest_workspace_path, "guest_workspace_path"
        )
        if guest_path == "/":
            raise ValueError("guest_workspace_path cannot be the guest root")
        if (
            type(self.image) is not str
            or not _IMAGE_REFERENCE.fullmatch(self.image)
            or self.image.startswith("-")
            or ".." in self.image.split("/")
        ):
            raise ValueError("image must be a valid bounded OCI image reference")


@dataclass(frozen=True, slots=True)
class GuestExecutionRequest:
    """Command request whose cwd is explicitly inside the guest namespace."""

    argv: tuple[str, ...]
    cwd: str = "/workspace"
    environment: Mapping[str, str] = field(default_factory=dict)
    stdin: bytes = b""

    def __post_init__(self) -> None:
        if (
            type(self.argv) is not tuple
            or not self.argv
            or len(self.argv) > 128
            or any(
                type(arg) is not str
                or not arg
                or "\\x00" in arg
                or len(arg.encode("utf-8")) > 32768
                for arg in self.argv
            )
        ):
            raise ValueError("argv must be a bounded non-empty tuple of strings")
        _validate_guest_path(self.cwd, "cwd")
        if not isinstance(self.environment, Mapping):
            raise TypeError("environment must be a mapping")
        snapshot: dict[str, str] = {}
        for key, value in self.environment.items():
            if (
                type(key) is not str
                or not key
                or not key.isidentifier()
                or len(key) > 128
                or type(value) is not str
                or "\\x00" in value
                or len(value.encode("utf-8")) > 8192
            ):
                raise ValueError("environment contains an invalid entry")
            snapshot[key] = value
        if len(snapshot) > 64:
            raise ValueError("environment contains too many entries")
        if type(self.stdin) is not bytes or len(self.stdin) > 1024 * 1024:
            raise ValueError("stdin must be bytes no larger than 1 MiB")
        object.__setattr__(self, "environment", MappingProxyType(snapshot))


@dataclass(frozen=True, slots=True)
class ExecutionHandle:
    """Opaque provider handle. Do not put credentials or guest secrets here."""

    backend_id: str
    sandbox_id: str
    instance_id: str

    def __post_init__(self) -> None:
        if (
            type(self.backend_id) is not str
            or not _BACKEND_ID.fullmatch(self.backend_id)
        ):
            raise ValueError("backend_id is invalid")
        if (
            type(self.sandbox_id) is not str
            or not _SANDBOX_ID.fullmatch(self.sandbox_id)
        ):
            raise ValueError("sandbox_id is invalid")
        if (
            type(self.instance_id) is not str
            or not self.instance_id
            or len(self.instance_id) > 256
            or any(
                ord(char) < 32 or ord(char) == 127 for char in self.instance_id
            )
        ):
            raise ValueError("instance_id is invalid")


@dataclass(frozen=True, slots=True)
class ExecutionEvidence:
    """A bounded, attributable observation; status is not inferred by this type."""

    control: str
    status: EvidenceStatus
    source: str
    detail: str
    observed_at: str

    def __post_init__(self) -> None:
        if (
            type(self.control) is not str
            or not self.control
            or len(self.control) > 96
            or any(ord(char) < 32 or ord(char) == 127 for char in self.control)
        ):
            raise ValueError("control must be a non-empty bounded string")
        if type(self.status) is not EvidenceStatus:
            raise ValueError("status must be an EvidenceStatus")
        if (
            type(self.source) is not str
            or not self.source.strip()
            or len(self.source) > 128
            or any(ord(char) < 32 or ord(char) == 127 for char in self.source)
        ):
            raise ValueError("source must be a non-empty bounded string")
        if (
            type(self.detail) is not str
            or len(self.detail) > 2048
            or any(ord(char) < 32 and char not in "\t" for char in self.detail)
            or "\x7f" in self.detail
        ):
            raise ValueError("detail must be a bounded string")
        _validate_timestamp(self.observed_at)


@dataclass(frozen=True, slots=True)
class ExecutionObservation:
    """One point-in-time provider observation, not a desired-state declaration."""

    handle: ExecutionHandle
    state: ExecutionState
    observed_at: str
    evidence: tuple[ExecutionEvidence, ...] = ()

    def __post_init__(self) -> None:
        if type(self.handle) is not ExecutionHandle:
            raise ValueError("handle must be an ExecutionHandle")
        if type(self.state) is not ExecutionState:
            raise ValueError("state must be an ExecutionState")
        _validate_timestamp(self.observed_at)
        if (
            type(self.evidence) is not tuple
            or len(self.evidence) > 128
            or any(type(item) is not ExecutionEvidence for item in self.evidence)
        ):
            raise ValueError("evidence must be a bounded tuple of ExecutionEvidence")


def _validate_timestamp(value: str) -> None:
    if type(value) is not str or not value or len(value) > 64:
        raise ValueError("observed_at must be a bounded timestamp string")
    try:
        parsed = datetime.fromisoformat(value)
    except ValueError:
        raise ValueError("observed_at must be an ISO-8601 timestamp") from None
    if parsed.tzinfo is None or parsed.utcoffset() is None:
        raise ValueError("observed_at must include a UTC offset")


def utc_timestamp() -> str:
    """Return an offset-aware UTC timestamp for observations."""
    return datetime.now(timezone.utc).isoformat()


@runtime_checkable
class ExecutionBackend(Protocol):
    """Lifecycle contract for a concrete, reviewed isolation provider.

    Implementations must fail closed. A method returning successfully is not
    itself proof of isolation, cleanup, or resource enforcement; implementations
    must attach attributable observations and preserve UNKNOWN on uncertainty.

    STOPPED may be returned only after independently observing that the guest
    and its workload processes are no longer running. ABSENT may be returned
    only after independently verifying that provider-owned runtime resources
    have been removed. A successful stop, kill, or delete request alone is not
    sufficient evidence for either postcondition.
    """

    @property
    def backend_id(self) -> str:
        """Stable provider identifier, e.g. 'gvisor' or 'firecracker'."""
        ...

    def probe(
        self,
        resources: ExecutionResourceSpec,
        network_policy: NetworkPolicy,
    ) -> CapabilityReport:
        """Report controls proven for this host and exact requested policies."""
        ...

    def create(self, spec: ExecutionCreateSpec) -> ExecutionHandle:
        """Allocate an isolated instance from validated immutable inputs."""
        ...

    def start(self, handle: ExecutionHandle) -> ExecutionObservation:
        """Start the instance and return an observed lifecycle state."""
        ...

    def execute(
        self,
        handle: ExecutionHandle,
        request: GuestExecutionRequest,
        output: SandboxOutputCollector,
    ) -> SandboxResult:
        """Execute one bounded request inside the already-started instance."""
        ...

    def inspect(self, handle: ExecutionHandle) -> ExecutionObservation:
        """Read actual provider state; never substitute desired state."""
        ...

    def stop(self, handle: ExecutionHandle) -> ExecutionObservation:
        """Request graceful shutdown; report STOPPED only after verification."""
        ...

    def kill(self, handle: ExecutionHandle) -> ExecutionObservation:
        """Request forced termination; report STOPPED only after verification."""
        ...

    def delete(self, handle: ExecutionHandle) -> ExecutionObservation:
        """Report ABSENT only after independently verifying resource removal."""
        ...
