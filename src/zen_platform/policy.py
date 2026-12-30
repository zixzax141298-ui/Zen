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
from collections.abc import Callable, Mapping
from dataclasses import asdict, dataclass
from types import MappingProxyType

from .identity import Principal

# Equal to the current SandboxPolicy defaults. Raising any of them is a
# resource-limit change that requires Owner approval.
PLATFORM_CEILINGS: Mapping[str, int] = MappingProxyType({
    "timeout_seconds": 10,
    "max_memory_bytes": 256 * 1024 * 1024,
    "max_cpu_seconds": 10,
    "max_output_bytes": 1024 * 1024,
})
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
    allowed_runtimes: frozenset[tuple[str, str]]
    policy_ceilings: Limits
    expires_at: float
    mac: str = ""

    def policy_payload(self) -> bytes:
        """Canonical effective-policy identity, excluding request lifecycle data."""
        data = {
            "schema_version": 1,
            "tenant_id": self.tenant_id,
            "policy_version": self.policy_version,
            "allowed_runtimes": sorted(
                [list(runtime) for runtime in self.allowed_runtimes]
            ),
            "policy_ceilings": asdict(self.policy_ceilings),
            "runtime": self.runtime,
            "runtime_version": self.runtime_version,
            "limits": asdict(self.limits),
        }
        return json.dumps(
            data,
            sort_keys=True,
            separators=(",", ":"),
            allow_nan=False,
        ).encode("utf-8")

    @property
    def policy_digest(self) -> str:
        """SHA-256 of effective policy content, not the complete decision."""
        return hashlib.sha256(self.policy_payload()).hexdigest()

    def payload(self) -> bytes:
        """Canonical decision payload authenticated by the decision MAC."""
        data = asdict(self)
        del data["mac"]
        data["allowed_runtimes"] = sorted(
            [list(runtime) for runtime in self.allowed_runtimes]
        )
        data["policy_digest"] = self.policy_digest
        return json.dumps(
            data,
            sort_keys=True,
            separators=(",", ":"),
            allow_nan=False,
        ).encode("utf-8")

    @property
    def decision_digest(self) -> str:
        """SHA-256 of the request-bound decision payload, excluding its MAC."""
        return hashlib.sha256(self.payload()).hexdigest()


def _finite_float(value: object, name: str) -> float:
    if type(value) not in (int, float):
        raise ValueError(f"{name} must be a finite number")
    try:
        number = float(value)
    except (OverflowError, TypeError, ValueError):
        raise ValueError(f"{name} must be a finite number") from None
    if not math.isfinite(number):
        raise ValueError(f"{name} must be a finite number")
    return number


def _read_clock(clock: Callable[[], float]) -> float:
    return _finite_float(clock(), "clock value")


def _deadline(now: float, duration: float, name: str) -> float:
    try:
        result = now + duration
    except (OverflowError, TypeError, ValueError):
        raise ValueError(f"{name} must be finite") from None
    return _finite_float(result, name)


def _require_finite_positive_number(value: object, name: str) -> float:
    number = _finite_float(value, name)
    if number <= 0:
        raise ValueError(f"{name} must be a finite positive number")
    return number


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
        decision_ttl_seconds = _require_finite_positive_number(
            decision_ttl_seconds, "decision_ttl_seconds"
        )
        if not callable(clock):
            raise TypeError("clock must be callable")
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
            raise TypeError("limits must be a mapping")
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
        expires_at = _deadline(
            _read_clock(self._clock),
            self._ttl,
            "decision expires_at",
        )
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
            allowed_runtimes=policy.allowed_runtimes,
            policy_ceilings=policy.ceilings,
            expires_at=expires_at,
        )
        object.__setattr__(decision, "mac", _mac(self._key, decision))
        return decision


class DecisionVerifier:
    """Held by the enforcement side, never by the gateway."""

    def __init__(self, signing_key: bytes, clock: Callable[[], float] = time.time):
        if type(signing_key) is not bytes or len(signing_key) < _MIN_KEY_BYTES:
            raise ValueError("signing_key must be at least 32 bytes")
        if not callable(clock):
            raise TypeError("clock must be callable")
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
        if type(decision) is not Decision:
            raise InvalidDecision("not a valid decision")

        try:
            def validated_limits(value: object, name: str) -> dict[str, int]:
                if type(value) is not Limits:
                    raise InvalidDecision(f"{name} is invalid")

                fields: dict[str, int] = {}
                for field, platform_ceiling in PLATFORM_CEILINGS.items():
                    field_value = getattr(value, field)
                    if (
                        type(field_value) is not int
                        or not 0 < field_value <= platform_ceiling
                    ):
                        raise InvalidDecision(f"{name} is invalid")
                    fields[field] = field_value

                # Reconstruct through the dataclass constructor as an
                # independent check of the canonical Limits contract.
                Limits(**fields)
                return fields

            string_fields = (
                decision.execution_id,
                decision.tenant_id,
                decision.project_id,
                decision.agent_id,
                decision.request_digest,
                decision.runtime,
                decision.runtime_version,
                decision.policy_version,
            )
            if any(
                type(value) is not str or not value.strip()
                for value in string_fields
            ):
                raise InvalidDecision("not a valid decision")

            decision_limits = validated_limits(
                decision.limits, "decision limits"
            )
            tenant_ceilings = validated_limits(
                decision.policy_ceilings, "tenant policy ceilings"
            )

            allowed_runtimes = decision.allowed_runtimes
            if type(allowed_runtimes) is not frozenset:
                raise InvalidDecision("not a valid decision")

            if any(
                type(runtime) is not tuple
                or len(runtime) != 2
                or any(
                    type(part) is not str or not part.strip()
                    for part in runtime
                )
                for runtime in allowed_runtimes
            ):
                raise InvalidDecision("not a valid decision")

            if not allowed_runtimes <= SUPPORTED_RUNTIMES:
                raise InvalidDecision("decision contains an unsupported runtime")

            runtime_binding = (
                decision.runtime,
                decision.runtime_version,
            )
            if runtime_binding not in allowed_runtimes:
                raise InvalidDecision(
                    "decision runtime is not allowed by its policy"
                )

            if any(
                decision_limits[name] > tenant_ceilings[name]
                for name in decision_limits
            ):
                raise InvalidDecision(
                    "decision exceeds tenant policy ceilings"
                )

            now = _read_clock(self._clock)
            expires_at = _finite_float(
                decision.expires_at, "decision expires_at"
            )
            if now >= expires_at:
                raise InvalidDecision("decision expired")

            # Validate the stored MAC attribute before payload serialization.
            supplied_mac = decision.mac
            if type(supplied_mac) is not str:
                raise InvalidDecision("decision authentication failed")

            expected_mac = _mac(self._key, decision)
            if not hmac.compare_digest(
                expected_mac.encode("ascii"),
                supplied_mac.encode("ascii"),
            ):
                raise InvalidDecision("decision authentication failed")

            for name, value in (
                ("execution_id", execution_id),
                ("tenant_id", tenant_id),
                ("request_digest", request_digest),
            ):
                if type(value) is not str or not value.strip():
                    raise InvalidDecision("request binding is invalid")

            if (
                decision.execution_id != execution_id
                or decision.tenant_id != tenant_id
                or decision.request_digest != request_digest
            ):
                raise InvalidDecision(
                    "decision belongs to another request"
                )

            return decision

        except InvalidDecision:
            raise
        except (
            AttributeError,
            TypeError,
            ValueError,
            OverflowError,
            RecursionError,
        ) as exc:
            raise InvalidDecision("decision is malformed") from exc
