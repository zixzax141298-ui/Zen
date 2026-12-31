"""Scoped secret references and fail-closed delivery contracts.

Secret bytes are never returned to callers, put in environment variables, or
included in audit metadata. A reviewed host-side delivery adapter is required.
"""

from __future__ import annotations

import re
from dataclasses import dataclass, field
from typing import Callable, Protocol

_SECRET_ID = re.compile(r"[A-Za-z0-9][A-Za-z0-9_.:/-]{0,127}\Z")
_SANDBOX_ID = re.compile(r"zen-[A-Za-z0-9_-]{1,58}\Z")


class SecretAccessError(RuntimeError):
    """Secret access was denied or could not be verified."""


@dataclass(frozen=True, slots=True)
class SecretReference:
    secret_id: str
    version: str

    def __post_init__(self) -> None:
        if type(self.secret_id) is not str or not _SECRET_ID.fullmatch(self.secret_id):
            raise ValueError("invalid secret identifier")
        if type(self.version) is not str or not self.version or len(self.version) > 128:
            raise ValueError("invalid secret version")


@dataclass(frozen=True, slots=True)
class SecretAccessPolicy:
    principal_id: str
    sandbox_id: str
    allowed_references: frozenset[SecretReference]
    operations: frozenset[str] = field(default_factory=lambda: frozenset({"read"}))
    max_ttl_seconds: int = 60

    def __post_init__(self) -> None:
        if type(self.principal_id) is not str or not self.principal_id.strip():
            raise ValueError("principal_id is required")
        if type(self.sandbox_id) is not str or not _SANDBOX_ID.fullmatch(
            self.sandbox_id
        ):
            raise ValueError("invalid sandbox identifier")
        if type(self.allowed_references) is not frozenset or any(
            type(item) is not SecretReference for item in self.allowed_references
        ):
            raise ValueError("allowed_references must be a frozenset of references")
        if type(self.operations) is not frozenset or not self.operations <= {"read"}:
            raise ValueError("only explicit read access is supported")
        if (
            type(self.max_ttl_seconds) is not int
            or not 1 <= self.max_ttl_seconds <= 300
        ):
            raise ValueError("secret TTL must be between 1 and 300 seconds")


class SecretProvider(Protocol):
    def get(self, reference: SecretReference) -> bytes:
        """Retrieve one versioned secret from an external secret store."""


@dataclass(frozen=True, slots=True)
class SecretDeliveryReceipt:
    secret_id: str
    sandbox_id: str
    delivered: bool
    verified: bool
    evidence_id: str

    def __post_init__(self) -> None:
        if type(self.delivered) is not bool or type(self.verified) is not bool:
            raise ValueError("secret delivery flags must be booleans")
        if type(self.evidence_id) is not str or not self.evidence_id.strip():
            raise ValueError("secret delivery evidence is required")


class SecretDeliveryBackend(Protocol):
    def deliver(
        self, sandbox_id: str, secret_id: str, secret_bytes: bytes, ttl_seconds: int
    ) -> SecretDeliveryReceipt:
        """Deliver via a sandbox-scoped channel and verify guest-side receipt."""


class SecretBroker:
    """Authorize and deliver secrets without exposing material to the caller."""

    def __init__(
        self,
        provider: SecretProvider,
        backend: SecretDeliveryBackend,
        audit_sink: Callable[[dict[str, str]], None] | None = None,
    ):
        self._provider = provider
        self._backend = backend
        self._audit_sink = audit_sink

    def deliver(
        self,
        reference: SecretReference,
        policy: SecretAccessPolicy,
        *,
        principal_id: str,
        sandbox_id: str,
    ) -> SecretDeliveryReceipt:
        if reference not in policy.allowed_references:
            raise SecretAccessError("secret reference is not allowlisted")
        if principal_id != policy.principal_id or sandbox_id != policy.sandbox_id:
            raise SecretAccessError("secret access scope mismatch")
        if sandbox_id != policy.sandbox_id or "read" not in policy.operations:
            raise SecretAccessError("secret operation is not authorized")
        event = {
            "event": "secret_delivery_requested",
            "secret_id": reference.secret_id,
            "sandbox_id": sandbox_id,
            "principal_id": principal_id,
        }
        if self._audit_sink is not None:
            self._audit_sink(event)
        try:
            secret_bytes = self._provider.get(reference)
        except Exception as exc:
            raise SecretAccessError("secret provider lookup failed") from exc
        if type(secret_bytes) is not bytes or not secret_bytes:
            raise SecretAccessError("secret provider returned invalid material")
        try:
            receipt = self._backend.deliver(
                sandbox_id, reference.secret_id, secret_bytes, policy.max_ttl_seconds
            )
        except Exception as exc:
            raise SecretAccessError("secret delivery failed") from exc
        finally:
            secret_bytes = b""
        if (
            type(receipt) is not SecretDeliveryReceipt
            or receipt.secret_id != reference.secret_id
            or receipt.sandbox_id != sandbox_id
            or receipt.delivered is not True
            or receipt.verified is not True
        ):
            raise SecretAccessError("secret delivery could not be verified")
        if self._audit_sink is not None:
            self._audit_sink(
                {
                    "event": "secret_delivery_verified",
                    "secret_id": reference.secret_id,
                    "sandbox_id": sandbox_id,
                    "principal_id": principal_id,
                    "evidence_id": receipt.evidence_id,
                }
            )
        return receipt
