"""Deny-by-default network policy contracts and fail-closed backend adapter."""

from __future__ import annotations

import hashlib
import ipaddress
import json
import re
from dataclasses import dataclass
from typing import Protocol

_HOST = re.compile(r"[a-z0-9](?:[a-z0-9.-]{0,251}[a-z0-9])?\Z")


class NetworkPolicyError(RuntimeError):
    """Network policy validation or enforcement failed."""


@dataclass(frozen=True, slots=True)
class NetworkDestination:
    host: str
    port: int
    protocol: str = "tcp"

    def __post_init__(self) -> None:
        if type(self.host) is not str or not self.host:
            raise ValueError("network destination host is required")
        host = self.host.rstrip(".").lower()
        try:
            host = host.encode("idna").decode("ascii")
        except UnicodeError:
            raise ValueError("network destination host is invalid") from None
        if not _HOST.fullmatch(host) or ".." in host or "*" in host:
            raise ValueError("network destination must be an exact hostname")
        # Reject legacy/non-canonical numeric IPv4 forms (for example
        # 127.1, 2130706433, and 0x7f000001) rather than letting them fall
        # through as DNS hostnames. The resolver/socket layer may interpret
        # these forms as loopback or another non-public address.
        if re.fullmatch(
            r"(?:0x[0-9a-f]+|[0-9]+)(?:\.(?:0x[0-9a-f]+|[0-9]+)){0,3}",
            host,
            flags=re.IGNORECASE,
        ):
            try:
                address = ipaddress.ip_address(host)
            except ValueError:
                raise ValueError(
                    "non-canonical numeric IP destinations are prohibited"
                ) from None
            if not address.is_global:
                raise ValueError("non-public IP destinations are prohibited")
        else:
            try:
                address = ipaddress.ip_address(host)
            except ValueError:
                address = None
            if address is not None and not address.is_global:
                raise ValueError("non-public IP destinations are prohibited")
        if type(self.port) is not int or not 1 <= self.port <= 65535:
            raise ValueError("network destination port is invalid")
        if self.protocol != "tcp":
            raise ValueError("only TCP egress destinations are supported")
        object.__setattr__(self, "host", host)


@dataclass(frozen=True, slots=True)
class NetworkPolicy:
    """Explicit egress allowlist; empty destinations means deny all."""

    destinations: tuple[NetworkDestination, ...] = ()

    def __post_init__(self) -> None:
        if type(self.destinations) is not tuple:
            raise ValueError("network destinations must be a tuple")
        if any(type(item) is not NetworkDestination for item in self.destinations):
            raise ValueError("network destinations contain an invalid entry")
        identities = [
            (item.host, item.port, item.protocol) for item in self.destinations
        ]
        if len(identities) != len(set(identities)):
            raise ValueError("network destinations must be unique")

    @property
    def digest(self) -> str:
        payload = [
            {"host": item.host, "port": item.port, "protocol": item.protocol}
            for item in sorted(self.destinations, key=lambda x: (x.host, x.port))
        ]
        encoded = json.dumps(payload, sort_keys=True, separators=(",", ":")).encode()
        return hashlib.sha256(encoded).hexdigest()


@dataclass(frozen=True, slots=True)
class NetworkEnforcementEvidence:
    policy_digest: str
    applied: bool
    verified: bool
    evidence_id: str

    def __post_init__(self) -> None:
        if type(self.policy_digest) is not str or len(self.policy_digest) != 64:
            raise ValueError("network evidence policy digest is invalid")
        if type(self.applied) is not bool or type(self.verified) is not bool:
            raise ValueError("network evidence flags must be booleans")
        if type(self.evidence_id) is not str or not self.evidence_id.strip():
            raise ValueError("network evidence identifier is required")


class NetworkEnforcementBackend(Protocol):
    """Host-side adapter; must apply rules and independently read them back."""

    def apply_and_verify(
        self, sandbox_id: str, policy: NetworkPolicy
    ) -> NetworkEnforcementEvidence: ...


class NetworkPolicyManager:
    """Never treats declarative policy as proof of effective enforcement."""

    def enforce(
        self,
        sandbox_id: str,
        policy: NetworkPolicy,
        backend: NetworkEnforcementBackend,
    ) -> NetworkEnforcementEvidence:
        if type(sandbox_id) is not str or not sandbox_id.startswith("zen-"):
            raise ValueError("invalid sandbox identifier")
        if type(policy) is not NetworkPolicy:
            raise TypeError("policy must be a NetworkPolicy")
        if backend is None:
            raise NetworkPolicyError("network enforcement backend is unavailable")
        try:
            evidence = backend.apply_and_verify(sandbox_id, policy)
        except Exception as exc:
            raise NetworkPolicyError("network policy enforcement failed") from exc
        if type(evidence) is not NetworkEnforcementEvidence:
            raise NetworkPolicyError("backend returned invalid enforcement evidence")
        if (
            evidence.policy_digest != policy.digest
            or evidence.applied is not True
            or evidence.verified is not True
        ):
            raise NetworkPolicyError("network policy enforcement is unverified")
        return evidence
