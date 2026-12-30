"""BYOC worker identity and capability-registry foundation.

This module is a process-local prototype. It does not open a network listener,
dispatch workloads, or establish host enforcement. Capability data is a
worker-authenticated claim and always requires a host-side runtime probe.
"""

from __future__ import annotations

import hashlib
import hmac
import math
import re
import secrets
import threading
import time
from collections.abc import Callable
from dataclasses import dataclass

_ID_PATTERN = re.compile(r"[a-z0-9][a-z0-9-]{0,62}")
_TOKEN_PATTERN = re.compile(r"zw_([0-9a-f]{16})_([A-Za-z0-9_-]{43})")
_CONTROL_PATTERN = re.compile(r"[a-z][a-z0-9_.-]{0,63}")
_MIN_PEPPER_BYTES = 32
_MAX_CREDENTIAL_TTL_SECONDS = 30 * 24 * 60 * 60
_DEFAULT_REPORT_MAX_AGE_SECONDS = 60
_MAX_REPORT_MAX_AGE_SECONDS = 300


class WorkerAuthenticationError(Exception):
    """Uniform worker credential failure."""


@dataclass(frozen=True, slots=True)
class WorkerCapabilityReport:
    """Server-received worker claims; not proof of host enforcement."""

    runtimes: tuple[tuple[str, str], ...]
    cpu_millicores: int
    memory_bytes: int
    reported_controls: frozenset[str]
    received_at: float


@dataclass(frozen=True, slots=True)
class WorkerCandidate:
    """A scheduling candidate that still requires a host-side probe."""

    tenant_id: str
    worker_id: str
    generation: int
    cpu_millicores: int
    memory_bytes: int
    reported_controls: frozenset[str]
    assurance_status: str = "UNKNOWN"
    requires_host_probe: bool = True


@dataclass(frozen=True, slots=True)
class _WorkerRecord:
    tenant_id: str
    worker_id: str
    token_digest: bytes
    credential_expires_at: float
    generation: int = 1
    revoked: bool = False
    last_seen_at: float | None = None
    report: WorkerCapabilityReport | None = None


class WorkerRegistry:
    """In-memory BYOC worker registry with tenant-scoped credentials.

    The registry is suitable for contract/unit-test development only. State
    is lost on restart and a shared process/pepper is not a production trust
    boundary. It intentionally does not convert worker claims into evidence.
    """

    def __init__(
        self,
        pepper: bytes,
        clock: Callable[[], float] = time.time,
    ) -> None:
        if type(pepper) is not bytes or len(pepper) < _MIN_PEPPER_BYTES:
            raise ValueError("pepper must be at least 32 bytes")
        if not callable(clock):
            raise TypeError("clock must be callable")
        self._pepper = pepper
        self._clock = clock
        self._lock = threading.RLock()
        self._workers: dict[tuple[str, str], _WorkerRecord] = {}
        self._token_index: dict[str, tuple[str, str]] = {}

    def enroll_worker(
        self,
        tenant_id: str,
        worker_id: str,
        credential_ttl_seconds: int = 24 * 60 * 60,
    ) -> str:
        """Enroll one worker and return its credential once."""
        self._validate_id(tenant_id, "tenant_id")
        self._validate_id(worker_id, "worker_id")
        if (
            type(credential_ttl_seconds) is not int
            or not 0 < credential_ttl_seconds <= _MAX_CREDENTIAL_TTL_SECONDS
        ):
            raise ValueError("credential_ttl_seconds is outside the allowed range")

        with self._lock:
            key = (tenant_id, worker_id)
            if key in self._workers:
                raise ValueError("worker already exists; use a new worker_id")
            now = self._now()
            token_id = secrets.token_hex(8)
            while token_id in self._token_index:
                token_id = secrets.token_hex(8)
            secret = secrets.token_urlsafe(32)
            self._workers[key] = _WorkerRecord(
                tenant_id=tenant_id,
                worker_id=worker_id,
                token_digest=self._digest(secret),
                credential_expires_at=now + credential_ttl_seconds,
            )
            self._token_index[token_id] = key
        return f"zw_{token_id}_{secret}"

    def heartbeat(self, credential: object) -> float:
        """Record a server-timestamped heartbeat for an authenticated worker."""
        with self._lock:
            key, record = self._authenticate(credential)
            now = self._now()
            self._workers[key] = _replace_record(record, last_seen_at=now)
            return now

    def publish_capability_report(
        self,
        credential: object,
        *,
        runtimes: tuple[tuple[str, str], ...],
        cpu_millicores: int,
        memory_bytes: int,
        reported_controls: frozenset[str],
    ) -> WorkerCapabilityReport:
        """Store worker claims using server receipt time, never worker time."""
        if type(runtimes) is not tuple or not runtimes:
            raise ValueError("runtimes must be a non-empty tuple")
        normalized_runtimes: list[tuple[str, str]] = []
        for item in runtimes:
            if (
                type(item) is not tuple
                or len(item) != 2
                or any(type(value) is not str or not value.strip() for value in item)
            ):
                raise ValueError("each runtime must be a non-empty name/version pair")
            normalized_runtimes.append(item)
        if len(set(normalized_runtimes)) != len(normalized_runtimes):
            raise ValueError("runtimes must be unique")
        if type(cpu_millicores) is not int or cpu_millicores <= 0:
            raise ValueError("cpu_millicores must be a positive integer")
        if type(memory_bytes) is not int or memory_bytes <= 0:
            raise ValueError("memory_bytes must be a positive integer")
        if type(reported_controls) is not frozenset or not reported_controls:
            raise ValueError("reported_controls must be a non-empty frozenset")
        if any(
            type(control) is not str or not _CONTROL_PATTERN.fullmatch(control)
            for control in reported_controls
        ):
            raise ValueError("reported_controls contains an invalid control name")

        with self._lock:
            key, record = self._authenticate(credential)
            now = self._now()
            report = WorkerCapabilityReport(
                runtimes=tuple(normalized_runtimes),
                cpu_millicores=cpu_millicores,
                memory_bytes=memory_bytes,
                reported_controls=reported_controls,
                received_at=now,
            )
            self._workers[key] = _replace_record(
                record, last_seen_at=now, report=report
            )
            return report

    def revoke_worker(self, tenant_id: str, worker_id: str) -> None:
        """Revoke a worker and advance its fencing generation."""
        self._validate_id(tenant_id, "tenant_id")
        self._validate_id(worker_id, "worker_id")
        with self._lock:
            key = (tenant_id, worker_id)
            record = self._workers.get(key)
            if record is None:
                raise KeyError(worker_id)
            if record.revoked:
                return
            self._workers[key] = _replace_record(
                record, revoked=True, generation=record.generation + 1
            )

    def eligible_workers(
        self,
        tenant_id: str,
        *,
        runtime: str,
        runtime_version: str,
        required_controls: frozenset[str],
        cpu_millicores: int,
        memory_bytes: int,
        report_max_age_seconds: int = _DEFAULT_REPORT_MAX_AGE_SECONDS,
    ) -> tuple[WorkerCandidate, ...]:
        """Return tenant-scoped candidates whose claims match a request.

        Eligibility is provisional. Every candidate requires an independent
        host-side probe immediately before workload boundary creation/start.
        """
        self._validate_id(tenant_id, "tenant_id")
        if any(
            type(value) is not str or not value.strip()
            for value in (runtime, runtime_version)
        ):
            raise ValueError("runtime and runtime_version must be non-empty")
        if type(required_controls) is not frozenset or not required_controls:
            raise ValueError("required_controls must be a non-empty frozenset")
        if any(
            type(control) is not str or not _CONTROL_PATTERN.fullmatch(control)
            for control in required_controls
        ):
            raise ValueError("required_controls contains an invalid control name")
        if type(cpu_millicores) is not int or cpu_millicores <= 0:
            raise ValueError("cpu_millicores must be a positive integer")
        if type(memory_bytes) is not int or memory_bytes <= 0:
            raise ValueError("memory_bytes must be a positive integer")
        if (
            type(report_max_age_seconds) is not int
            or not 0 < report_max_age_seconds <= _MAX_REPORT_MAX_AGE_SECONDS
        ):
            raise ValueError("report_max_age_seconds is outside the allowed range")

        candidates: list[WorkerCandidate] = []
        # Keep selection and revocation serialized. A stale snapshot must not
        # return a candidate after a concurrent revocation has completed.
        with self._lock:
            now = self._now()
            for record in self._workers.values():
                report = record.report
                if record.tenant_id != tenant_id or record.revoked:
                    continue
                if now >= record.credential_expires_at or report is None:
                    continue
                if (
                    record.last_seen_at is None
                    or now - record.last_seen_at > report_max_age_seconds
                ):
                    continue
                if now - report.received_at > report_max_age_seconds:
                    continue
                if report.received_at > now:
                    continue
                if (runtime, runtime_version) not in report.runtimes:
                    continue
                if report.cpu_millicores < cpu_millicores:
                    continue
                if report.memory_bytes < memory_bytes:
                    continue
                if not required_controls <= report.reported_controls:
                    continue
                candidates.append(
                    WorkerCandidate(
                        tenant_id=record.tenant_id,
                        worker_id=record.worker_id,
                        generation=record.generation,
                        cpu_millicores=report.cpu_millicores,
                        memory_bytes=report.memory_bytes,
                        reported_controls=report.reported_controls,
                    )
                )
        return tuple(sorted(candidates, key=lambda item: item.worker_id))

    def _authenticate(
        self, credential: object
    ) -> tuple[tuple[str, str], _WorkerRecord]:
        match = (
            _TOKEN_PATTERN.fullmatch(credential) if type(credential) is str else None
        )
        if match is None:
            raise WorkerAuthenticationError("worker authentication failed")
        token_id, secret = match.groups()
        key = self._token_index.get(token_id)
        record = self._workers.get(key) if key is not None else None
        if (
            record is None
            or record.revoked
            or self._now() >= record.credential_expires_at
            or not hmac.compare_digest(record.token_digest, self._digest(secret))
        ):
            raise WorkerAuthenticationError("worker authentication failed")
        return key, record

    def _digest(self, secret: str) -> bytes:
        return hmac.new(self._pepper, secret.encode("ascii"), hashlib.sha256).digest()

    def _now(self) -> float:
        try:
            value = self._clock()
            if type(value) not in (int, float) or not math.isfinite(value):
                raise ValueError
            return float(value)
        except (OverflowError, TypeError, ValueError):
            raise ValueError("clock must return a finite number") from None

    @staticmethod
    def _validate_id(value: str, name: str) -> None:
        if type(value) is not str or not _ID_PATTERN.fullmatch(value):
            raise ValueError(f"{name} must match {_ID_PATTERN.pattern}")


def _replace_record(record: _WorkerRecord, **changes: object) -> _WorkerRecord:
    values = {
        "tenant_id": record.tenant_id,
        "worker_id": record.worker_id,
        "token_digest": record.token_digest,
        "credential_expires_at": record.credential_expires_at,
        "generation": record.generation,
        "revoked": record.revoked,
        "last_seen_at": record.last_seen_at,
        "report": record.report,
    }
    values.update(changes)
    return _WorkerRecord(**values)
