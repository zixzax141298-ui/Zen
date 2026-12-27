"""Deny-by-default policy decisions.

This module is independent of the gateway, orchestrator and sandbox. It only
decides; enforcement must re-verify the decision with ``DecisionVerifier``.

The engine stores policies in process-local memory; restart loses that state.
HMAC authenticates decisions but a shared symmetric key in one process is not
a security boundary between components. Production isolation needs separately
protected key custody and durable policy storage.
"""
from __future__ import annotations

import hashlib
import hmac
import json
import math
import threading
import time
from dataclasses import asdict, dataclass
from typing import Callable, Mapping

from .identity import Principal

# Equal to the current SandboxPolicy defaults. Raising any of them is a
# resource-limit change that requires Owner approval.
PLATFORM_CEILINGS: Mapping[str, int] = {
    "timeout_seconds": 10,
    "max_memory_bytes": 256 * 1024 * 1024,
    "max_cpu_seconds": 10,
    "max_output_bytes": 1024 * 1024,
}
SUPPORTED_RUNTIMES = frozenset({("python", "3.12")})
_MIN_KEY_BYTES = 32


class PolicyDenied(Exception):
    code = "FORBIDDEN"

    def __init__(self, reason: str):
        super().__init__(reason)
        self.reason = reason


class InvalidDecision(Exception):
    code = "POLICY_ENFORCEMENT_FAILED"


@dataclass(frozen=True, slots=True)
class Limits:
    timeout_seconds: int
    max_memory_bytes: int
    max_cpu_seconds: int
    max_output_bytes: int

    def __post_init__(self) -> None:
        for name, value in asdict(self).items():
            if type(value) is not int or not 0 < value <= PLATFORM_CEILINGS[name]:
                raise ValueError(f"{name} is outside the platform ceiling")


@dataclass(frozen=True, slots=True)
class TenantPolicy:
    version: str
    allowed_runtimes: frozenset[tuple[str, str]]
    ceilings: Limits

    def __post_init__(self) -> None:
        if type(self.version) is not str or not self.version.strip():
            raise ValueError("version must be a non-empty string")
        if type(self.allowed_runtimes) is not frozenset:
            raise ValueError("allowed_runtimes must be a frozenset")
        for runtime in self.allowed_runtimes:
            if (
                type(runtime) is not tuple
                or len(runtime) != 2
                or any(type(part) is not str or not part.strip() for part in runtime)
            ):
                raise ValueError("each runtime must be a pair of non-empty strings")
        if not self.allowed_runtimes <= SUPPORTED_RUNTIMES:
            raise ValueError("policy names an unsupported runtime")
        if type(self.ceilings) is not Limits:
            raise ValueError("ceilings must be a Limits instance")


@dataclass(frozen=True, slots=True)
class Decision:
    """An allow decision. Denials are exceptions, so none can be replayed."""

    execution_id: str
    tenant_id: str
    project_id: str
    agent_id: str
    request_digest: str
    runtime: str
    runtime_version: str
    limits: Limits
    policy_version: str
    expires_at: float
    mac: str = ""

    def payload(self) -> bytes:
        data = asdict(self)
        del data["mac"]
        return json.dumps(data, sort_keys=True, separators=(",", ":")).encode()

    @property
    def policy_digest(self) -> str:
        return hashlib.sha256(self.payload()).hexdigest()


def _require_finite_positive_number(value: object, name: str) -> None:
    if type(value) not in (int, float):
        raise ValueError(f"{name} must be a finite positive number")
    try:
        finite = math.isfinite(value)
    except OverflowError:
        finite = False
    if not finite or value <= 0:
        raise ValueError(f"{name} must be a finite positive number")


def _mac(key: bytes, decision: Decision) -> str:
    return hmac.new(key, decision.payload(), hashlib.sha256).hexdigest()


class PolicyEngine:
    def __init__(
        self,
        signing_key: bytes,
        clock: Callable[[], float] = time.time,
        decision_ttl_seconds: float = 30.0,
    ):
        if type(signing_key) is not bytes or len(signing_key) < _MIN_KEY_BYTES:
            raise ValueError("signing_key must be at least 32 bytes")
        _require_finite_positive_number(
            decision_ttl_seconds, "decision_ttl_seconds"
        )
        if not callable(clock):
            raise ValueError("clock must be callable")
        self._key = signing_key
        self._clock = clock
        self._ttl = decision_ttl_seconds
        self._policies: dict[str, TenantPolicy] = {}
        self._lock = threading.Lock()

    def set_policy(self, tenant_id: str, policy: TenantPolicy) -> None:
        if type(tenant_id) is not str or not tenant_id.strip():
            raise ValueError("tenant_id must be a non-empty string")
        if type(policy) is not TenantPolicy:
            raise ValueError("policy must be a TenantPolicy instance")
        with self._lock:
            self._policies[tenant_id] = policy

    def evaluate(
        self,
        principal: Principal,
        *,
        execution_id: str,
        request_digest: str,
        runtime: str,
        runtime_version: str,
        limits: Mapping[str, object],
        egress: tuple[str, ...] = (),
    ) -> Decision:
        if type(principal) is not Principal:
            raise ValueError("principal must be a Principal instance")
        for name, value in (
            ("execution_id", execution_id),
            ("request_digest", request_digest),
            ("runtime", runtime),
            ("runtime_version", runtime_version),
        ):
            if type(value) is not str or not value.strip():
                raise ValueError(f"{name} must be a non-empty string")
        if type(principal.scopes) is not frozenset:
            raise ValueError("principal scopes must be a frozenset")
        if not isinstance(limits, Mapping):
            raise ValueError("limits must be a mapping")
        if (
            type(egress) is not tuple
            or any(type(host) is not str or not host.strip() for host in egress)
        ):
            raise ValueError("egress must be a tuple of non-empty strings")
        if "executions:create" not in principal.scopes:
            raise PolicyDenied("missing scope executions:create")
        with self._lock:
            policy = self._policies.get(principal.tenant_id)
        if policy is None:
            raise PolicyDenied("tenant has no policy")
        if (runtime, runtime_version) not in policy.allowed_runtimes:
            raise PolicyDenied("runtime is not allowed")
        if egress:
            raise PolicyDenied("network egress is not supported")
        ceilings = asdict(policy.ceilings)
        if not set(limits) <= set(ceilings):
            raise PolicyDenied("unsupported resource limit")
        effective = dict(ceilings)
        for name, value in limits.items():
            if type(value) is not int or not 0 < value <= ceilings[name]:
                raise PolicyDenied(f"{name} is outside the tenant ceiling")
            effective[name] = value
        decision = Decision(
            execution_id=execution_id,
            tenant_id=principal.tenant_id,
            project_id=principal.project_id,
            agent_id=principal.agent_id,
            request_digest=request_digest,
            runtime=runtime,
            runtime_version=runtime_version,
            limits=Limits(**effective),
            policy_version=policy.version,
            expires_at=self._clock() + self._ttl,
        )
        object.__setattr__(decision, "mac", _mac(self._key, decision))
        return decision


class DecisionVerifier:
    """Held by the enforcement side, never by the gateway."""

    def __init__(self, signing_key: bytes, clock: Callable[[], float] = time.time):
        if type(signing_key) is not bytes or len(signing_key) < _MIN_KEY_BYTES:
            raise ValueError("signing_key must be at least 32 bytes")
        if not callable(clock):
            raise ValueError("clock must be callable")
        self._key = signing_key
        self._clock = clock

    def verify(
        self,
        decision: object,
        *,
        execution_id: str,
        tenant_id: str,
        request_digest: str,
    ) -> Decision:
        if type(decision) is not Decision or type(decision.limits) is not Limits:
            raise InvalidDecision("not a decision")
        if type(decision.mac) is not str or not hmac.compare_digest(
            _mac(self._key, decision).encode(), decision.mac.encode()
        ):
            raise InvalidDecision("decision authentication failed")
        if (
            decision.execution_id != execution_id
            or decision.tenant_id != tenant_id
            or decision.request_digest != request_digest
        ):
            raise InvalidDecision("decision belongs to another request")
        if self._clock() >= decision.expires_at:
            raise InvalidDecision("decision expired")
        # Ceilings are checked again, independently of the issuer.
        Limits(**asdict(decision.limits))
        return decision
