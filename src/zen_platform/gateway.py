"""Execution Gateway: transport-independent request handling.

It holds no decision key and never touches a sandbox backend. No network
listener is provided (open decision OD-P3).
"""

from __future__ import annotations

import re
import secrets
from collections.abc import Callable, Mapping
from dataclasses import dataclass

from .contracts import ExecutionService, ExecutionSpec, ServiceError
from .identity import AuthenticationError, IdentityService, Principal
from .policy import PolicyDenied, PolicyEngine

MAX_SOURCE_BYTES = 64 * 1024
MAX_EGRESS_ENTRIES = 16
_ALLOWED_FIELDS = frozenset(
    {"runtime", "runtime_version", "source", "limits", "egress"}
)
_PRIVILEGED_FIELDS = frozenset(
    {
        "hostpath",
        "host_path",
        "privileged",
        "allow_privilege_escalation",
        "devices",
        "device_cgroup_rules",
        "cap_add",
        "capabilities",
        "sysctls",
        "security_context",
        "securitycontext",
        "image",
        "image_digest",
        "mounts",
        "volumes",
        "backend",
        "network",
    }
)
_IDEMPOTENCY_KEY = re.compile(r"[A-Za-z0-9._:-]{8,128}")
_STATUS = {
    "INVALID_REQUEST": 400,
    "UNAUTHORIZED": 401,
    "FORBIDDEN": 403,
    "NOT_FOUND": 404,
    "QUOTA_EXCEEDED": 429,
    "INTERNAL_ERROR": 500,
}


@dataclass(frozen=True, slots=True)
class Response:
    status: int
    body: Mapping[str, object]


def _text(value: object, name: str, max_bytes: int) -> str:
    if type(value) is not str or not value or "\x00" in value:
        raise ServiceError("INVALID_REQUEST", f"{name} must be a non-empty string")
    try:
        size = len(value.encode("utf-8"))
    except UnicodeEncodeError:
        raise ServiceError("INVALID_REQUEST", f"{name} is not valid Unicode") from None
    if size > max_bytes:
        raise ServiceError("INVALID_REQUEST", f"{name} is too large")
    return value


def parse_spec(body: object) -> ExecutionSpec:
    if type(body) is not dict or any(type(key) is not str for key in body):
        raise ServiceError("INVALID_REQUEST", "body must be an object")
    if any(key.lower() in _PRIVILEGED_FIELDS for key in body):
        raise ServiceError("FORBIDDEN", "privileged fields are server-controlled")
    if not set(body) <= _ALLOWED_FIELDS:
        raise ServiceError("INVALID_REQUEST", "unknown field")
    limits = body.get("limits", {})
    if (
        type(limits) is not dict
        or len(limits) > 8
        or any(
            type(k) is not str or len(k) > 64 or type(v) is not int or not 0 < v < 2**53
            for k, v in limits.items()
        )
    ):
        raise ServiceError("INVALID_REQUEST", "limits must map names to integers")
    egress = body.get("egress", [])
    if type(egress) is not list or len(egress) > MAX_EGRESS_ENTRIES:
        raise ServiceError("INVALID_REQUEST", "egress must be a short list")
    return ExecutionSpec(
        runtime=_text(body.get("runtime"), "runtime", 64),
        runtime_version=_text(body.get("runtime_version"), "runtime_version", 64),
        source=_text(body.get("source"), "source", MAX_SOURCE_BYTES),
        limits=tuple(sorted(limits.items())),
        egress=tuple(_text(item, "egress entry", 255) for item in egress),
    )


class Gateway:
    def __init__(
        self,
        identity: IdentityService,
        policy: PolicyEngine,
        service: ExecutionService,
    ):
        self._identity = identity
        self._policy = policy
        self._service = service

    @property
    def identity(self) -> IdentityService:
        """Return the identity provider used for request authentication."""
        return self._identity

    def create(
        self, api_key: object, idempotency_key: object, body: object
    ) -> Response:
        def action(principal: Principal) -> Response:
            if "executions:create" not in principal.scopes:
                raise ServiceError("FORBIDDEN", "missing scope")
            if type(idempotency_key) is not str or not _IDEMPOTENCY_KEY.fullmatch(
                idempotency_key
            ):
                raise ServiceError("INVALID_REQUEST", "invalid idempotency key")
            spec = parse_spec(body)
            digest = spec.digest()
            existing = self._service.find_by_idempotency(principal, idempotency_key)
            if existing is not None:
                if existing.request_digest != digest:
                    raise ServiceError(
                        "INVALID_REQUEST", "idempotency key reused with another request"
                    )
                return Response(200, existing.public())
            decision = self._policy.evaluate(
                principal,
                execution_id=f"exec-{secrets.token_hex(16)}",
                request_digest=digest,
                runtime=spec.runtime,
                runtime_version=spec.runtime_version,
                limits=dict(spec.limits),
                egress=spec.egress,
            )
            view = self._service.admit(principal, idempotency_key, spec, decision)
            return Response(202, view.public())

        return self._handle(api_key, action)

    def get(self, api_key: object, execution_id: str) -> Response:
        return self._lookup(api_key, execution_id, "executions:read", self._service.get)

    def cancel(self, api_key: object, execution_id: str) -> Response:
        return self._lookup(
            api_key, execution_id, "executions:cancel", self._service.cancel
        )

    def _lookup(self, api_key, execution_id, scope, operation) -> Response:
        def action(principal: Principal) -> Response:
            if scope not in principal.scopes:
                raise ServiceError("FORBIDDEN", "missing scope")
            view = operation(principal, execution_id)
            if view is None:
                raise ServiceError("NOT_FOUND", "no such execution")
            return Response(200, view.public())

        return self._handle(api_key, action)

    def _handle(
        self, api_key: object, action: Callable[[Principal], Response]
    ) -> Response:
        try:
            return action(self._identity.authenticate(api_key))
        except AuthenticationError:
            return self._error("UNAUTHORIZED", "authentication failed")
        except PolicyDenied as denied:
            return self._error("FORBIDDEN", denied.reason)
        except ServiceError as error:
            return self._error(error.code, error.message)
        except Exception:  # noqa: BLE001 - Fail closed and prevent internal exception details from reaching API clients.
            # Fail closed without exposing internals.
            return self._error("INTERNAL_ERROR", "internal error")

    @staticmethod
    def _error(code: str, message: str) -> Response:
        return Response(
            _STATUS.get(code, 500), {"error": {"code": code, "message": message}}
        )
