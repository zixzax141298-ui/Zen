"""Shared shapes between the gateway and the execution service."""

from __future__ import annotations

import hashlib
import json
from collections.abc import Mapping
from dataclasses import dataclass
from typing import Protocol

from .identity import Principal
from .policy import Decision

CANONICALIZATION_VERSION = "1"
CREATE_OPERATION = "executions.create.v1"


class ServiceError(Exception):
    """A stable error code from the execution contract, safe to return."""

    def __init__(self, code: str, message: str = ""):
        super().__init__(message or code)
        self.code = code
        self.message = message or code


@dataclass(frozen=True, slots=True)
class ExecutionSpec:
    runtime: str
    runtime_version: str
    source: str
    limits: tuple[tuple[str, int], ...] = ()
    egress: tuple[str, ...] = ()

    def digest(self) -> str:
        data = {
            "canonicalization": CANONICALIZATION_VERSION,
            "runtime": self.runtime,
            "runtime_version": self.runtime_version,
            "source": self.source,
            "limits": dict(self.limits),
            "egress": list(self.egress),
        }
        encoded = json.dumps(data, sort_keys=True, separators=(",", ":"))
        return hashlib.sha256(encoded.encode("utf-8")).hexdigest()


@dataclass(frozen=True, slots=True)
class ExecutionView:
    """The four state domains stay separate (execution contract section 7)."""

    execution_id: str
    tenant_id: str
    project_id: str
    request_digest: str
    outcome: str
    lifecycle: str
    resources: str
    evidence: str
    policy_digest: str
    exit_code: int | None = None
    stdout: bytes = b""
    stderr: bytes = b""
    error_code: str | None = None

    def public(self) -> Mapping[str, object]:
        return {
            "execution_id": self.execution_id,
            "outcome": self.outcome,
            "lifecycle": self.lifecycle,
            "resources": self.resources,
            "evidence": self.evidence,
            "policy_digest": self.policy_digest,
            "exit_code": self.exit_code,
            "stdout": self.stdout.decode("utf-8", "replace"),
            "stderr": self.stderr.decode("utf-8", "replace"),
            "error_code": self.error_code,
        }


class ExecutionService(Protocol):
    def find_by_idempotency(
        self, principal: Principal, idempotency_key: str
    ) -> ExecutionView | None: ...

    def admit(
        self,
        principal: Principal,
        idempotency_key: str,
        spec: ExecutionSpec,
        decision: Decision,
    ) -> ExecutionView:
        """Atomically claim the key and admit, or return the matching record."""
        ...

    def get(self, principal: Principal, execution_id: str) -> ExecutionView | None: ...

    def cancel(
        self, principal: Principal, execution_id: str
    ) -> ExecutionView | None: ...
