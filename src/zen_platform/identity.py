"""Tenant and agent identity with hashed, rotatable API keys.

The store is process-local and in-memory. State is lost on process restart;
this implementation is not durable or production persistence.
The pepper protects stored key digests, but does not isolate components
that share this process and its symmetric secret.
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
from dataclasses import dataclass, replace

SCOPES = frozenset(
    {
        "executions:create",
        "executions:read",
        "executions:cancel",
        "api_keys:manage",
    }
)
ID_PATTERN = re.compile(r"[a-z0-9][a-z0-9-]{0,62}")
_KEY_PATTERN = re.compile(r"zk_([0-9a-f]{16})_([A-Za-z0-9_-]{43})")
_MIN_PEPPER_BYTES = 32
MAX_API_KEY_TTL_SECONDS = 30 * 24 * 60 * 60
MAX_KEY_ROTATION_OVERLAP_SECONDS = 24 * 60 * 60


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


def _require_finite_number(value: object, name: str, *, positive: bool) -> float:
    number = _finite_float(value, name)
    if (positive and number <= 0) or (not positive and number < 0):
        qualifier = "positive" if positive else "non-negative"
        raise ValueError(f"{name} must be finite and {qualifier}")
    return number


def _read_clock(clock: Callable[[], float]) -> float:
    return _finite_float(clock(), "clock value")


def _deadline(now: float, duration: float, name: str) -> float:
    try:
        result = now + duration
    except (OverflowError, TypeError, ValueError):
        raise ValueError(f"{name} must be finite") from None
    return _finite_float(result, name)


class AuthenticationError(Exception):
    """Uniform caller-facing failure. ``reason`` is for internal audit only."""

    code = "UNAUTHORIZED"

    def __init__(self, reason: str):
        super().__init__("authentication failed")
        self.reason = reason


@dataclass(frozen=True, slots=True)
class Principal:
    tenant_id: str
    project_id: str
    agent_id: str
    key_id: str
    scopes: frozenset[str]


@dataclass(frozen=True, slots=True)
class _KeyRecord:
    principal: Principal
    digest: bytes
    expires_at: float
    revoked: bool = False
    replacement_key_id: str | None = None


def _require_id(value: str, name: str) -> None:
    if type(value) is not str or not ID_PATTERN.fullmatch(value):
        raise ValueError(f"{name} must match {ID_PATTERN.pattern}")


class IdentityService:
    def __init__(self, pepper: bytes, clock: Callable[[], float] = time.time):
        if type(pepper) is not bytes or len(pepper) < _MIN_PEPPER_BYTES:
            raise ValueError("pepper must be at least 32 bytes")
        if not callable(clock):
            raise TypeError("clock must be callable")
        self._pepper = pepper
        self._clock = clock
        self._lock = threading.Lock()
        self._keys: dict[str, _KeyRecord] = {}
        self._tenants: dict[str, bool] = {}
        self._agents: dict[tuple[str, str], tuple[str, bool]] = {}

    def create_tenant(self, tenant_id: str) -> None:
        _require_id(tenant_id, "tenant_id")
        with self._lock:
            if tenant_id in self._tenants:
                raise ValueError("tenant already exists")
            self._tenants[tenant_id] = True

    def create_agent(self, tenant_id: str, project_id: str, agent_id: str) -> None:
        _require_id(project_id, "project_id")
        _require_id(agent_id, "agent_id")
        with self._lock:
            if tenant_id not in self._tenants:
                raise ValueError("unknown tenant")
            if (tenant_id, agent_id) in self._agents:
                raise ValueError("agent already exists")
            self._agents[(tenant_id, agent_id)] = (project_id, True)

    def disable_tenant(self, tenant_id: str) -> None:
        with self._lock:
            if tenant_id not in self._tenants:
                raise ValueError("unknown tenant")
            self._tenants[tenant_id] = False

    def disable_agent(self, tenant_id: str, agent_id: str) -> None:
        with self._lock:
            project_id, _ = self._agents[(tenant_id, agent_id)]
            self._agents[(tenant_id, agent_id)] = (project_id, False)

    def issue_key(
        self,
        tenant_id: str,
        agent_id: str,
        scopes: frozenset[str],
        ttl_seconds: float,
    ) -> str:
        """Return the plaintext key once; only its keyed hash is retained."""
        if type(scopes) is not frozenset or not scopes or not scopes <= SCOPES:
            raise ValueError("scopes must be a non-empty set of known scopes")
        ttl_seconds = _require_finite_number(ttl_seconds, "ttl_seconds", positive=True)
        if ttl_seconds > MAX_API_KEY_TTL_SECONDS:
            raise ValueError("ttl_seconds exceeds the maximum API key lifetime")
        with self._lock:
            agent = self._agents.get((tenant_id, agent_id))
            if agent is None or not agent[1] or not self._tenants[tenant_id]:
                raise ValueError("unknown or disabled agent")

            expires_at = _deadline(_read_clock(self._clock), ttl_seconds, "expires_at")
            key_id = secrets.token_hex(8)
            secret = secrets.token_urlsafe(32)
            self._keys[key_id] = _KeyRecord(
                Principal(tenant_id, agent[0], agent_id, key_id, scopes),
                self._digest(secret),
                expires_at,
            )
        return f"zk_{key_id}_{secret}"

    def rotate_key(
        self, key_id: str, ttl_seconds: float, overlap_seconds: float = 0.0
    ) -> str:
        ttl_seconds = _require_finite_number(ttl_seconds, "ttl_seconds", positive=True)
        overlap_seconds = _require_finite_number(
            overlap_seconds, "overlap_seconds", positive=False
        )
        if ttl_seconds > MAX_API_KEY_TTL_SECONDS:
            raise ValueError("ttl_seconds exceeds the maximum API key lifetime")
        if overlap_seconds > MAX_KEY_ROTATION_OVERLAP_SECONDS:
            raise ValueError("overlap_seconds exceeds the maximum rotation overlap")

        # Validation, replacement creation, and lineage update are atomic.
        with self._lock:
            record = self._keys.get(key_id)
            now = _read_clock(self._clock)
            if record is None or record.revoked or now >= record.expires_at:
                raise ValueError("only an active key can be rotated")
            if record.replacement_key_id is not None:
                raise ValueError("key has already been rotated")

            principal = record.principal
            agent = self._agents.get((principal.tenant_id, principal.agent_id))
            if (
                agent is None
                or not agent[1]
                or not self._tenants.get(principal.tenant_id, False)
            ):
                raise ValueError("unknown or disabled agent")

            new_key_id = secrets.token_hex(8)
            while new_key_id in self._keys:
                new_key_id = secrets.token_hex(8)

            new_expires_at = _deadline(now, ttl_seconds, "expires_at")
            overlap_expires_at = _deadline(now, overlap_seconds, "overlap_expires_at")

            secret = secrets.token_urlsafe(32)
            new_principal = Principal(
                principal.tenant_id,
                agent[0],
                principal.agent_id,
                new_key_id,
                principal.scopes,
            )
            self._keys[new_key_id] = _KeyRecord(
                new_principal,
                self._digest(secret),
                new_expires_at,
            )
            self._keys[key_id] = replace(
                record,
                expires_at=min(record.expires_at, overlap_expires_at),
                replacement_key_id=new_key_id,
            )

        return f"zk_{new_key_id}_{secret}"

    def revoke_key(self, key_id: str) -> None:
        with self._lock:
            if key_id not in self._keys:
                raise KeyError(key_id)

            # Revoking an ancestor also revokes every replacement descendant.
            current_id: str | None = key_id
            visited: set[str] = set()
            while current_id is not None and current_id not in visited:
                visited.add(current_id)
                current = self._keys.get(current_id)
                if current is None:
                    break
                self._keys[current_id] = replace(current, revoked=True)
                current_id = current.replacement_key_id

    def authenticate(self, api_key: object) -> Principal:
        match = _KEY_PATTERN.fullmatch(api_key) if type(api_key) is str else None
        if match is None:
            raise AuthenticationError("malformed")
        key_id, secret = match.groups()
        digest = self._digest(secret)
        with self._lock:
            record = self._keys.get(key_id)
            stored = record.digest if record else bytes(len(digest))
            if not hmac.compare_digest(digest, stored) or record is None:
                raise AuthenticationError("unknown key or wrong secret")
            principal = record.principal
            if record.revoked:
                raise AuthenticationError("revoked")
            try:
                now = _read_clock(self._clock)
            except ValueError as exc:
                raise AuthenticationError("invalid clock") from exc
            if now >= record.expires_at:
                raise AuthenticationError("expired")
            if not self._tenants[principal.tenant_id]:
                raise AuthenticationError("tenant disabled")
            if not self._agents[(principal.tenant_id, principal.agent_id)][1]:
                raise AuthenticationError("agent disabled")
        return principal

    def _digest(self, secret: str) -> bytes:
        return hmac.new(self._pepper, secret.encode("ascii"), hashlib.sha256).digest()
