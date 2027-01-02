"""Minimal WSGI transport for the ZEN execution gateway.

This adapter deliberately exposes only operations implemented by Gateway.
It does not create tenants/API keys, provision sandboxes, or claim runtime
isolation. Deployments must inject durable IdentityService and ExecutionService
implementations before this can be considered production-ready.
"""

from __future__ import annotations

import json
import re
import secrets
from collections.abc import Callable, Mapping
from typing import Any

from .gateway import Gateway

_MAX_BODY_BYTES = 128 * 1024
_EXECUTION_PATH = re.compile(r"^/v1/executions/([a-zA-Z0-9_-]{1,128})(/cancel)?$")
_ALLOWED_METHODS = {
    "/v1/executions": ("POST",),
}
_JSON_HEADERS = [
    ("Content-Type", "application/json; charset=utf-8"),
    ("Cache-Control", "no-store"),
    ("X-Content-Type-Options", "nosniff"),
    ("Referrer-Policy", "no-referrer"),
]


class _DuplicateJSONKey(ValueError):
    pass


def _object_without_duplicates(pairs: list[tuple[str, Any]]) -> dict[str, Any]:
    result: dict[str, Any] = {}
    for key, value in pairs:
        if key in result:
            raise _DuplicateJSONKey("duplicate JSON object key")
        result[key] = value
    return result


def _json_bytes(value: Mapping[str, object]) -> bytes:
    return json.dumps(
        value, ensure_ascii=False, separators=(",", ":"), sort_keys=True
    ).encode("utf-8")


class ZenPlatformWSGI:
    """Expose the supported Gateway operations through a WSGI application."""

    def __init__(self, gateway: Gateway):
        if not isinstance(gateway, Gateway):
            raise TypeError("gateway must be a Gateway")
        self._gateway = gateway

    def __call__(self, environ: Mapping[str, object], start_response: Callable):
        request_id = secrets.token_hex(16)
        method = str(environ.get("REQUEST_METHOD", ""))
        path = str(environ.get("PATH_INFO", ""))
        headers = list(_JSON_HEADERS) + [("X-Request-ID", request_id)]

        if path == "/healthz":
            if method != "GET":
                return self._respond(start_response, 405, {"error": {"code": "METHOD_NOT_ALLOWED", "message": "method not allowed"}}, headers + [("Allow", "GET")])
            return self._respond(start_response, 200, {"status": "ok"}, headers)

        if path == "/v1/executions":
            if method != "POST":
                return self._respond(start_response, 405, {"error": {"code": "METHOD_NOT_ALLOWED", "message": "method not allowed"}}, headers + [("Allow", "POST")])
            api_key = self._bearer(environ)
            if api_key is None:
                return self._respond(start_response, 401, {"error": {"code": "UNAUTHORIZED", "message": "authentication failed"}}, headers + [("WWW-Authenticate", "Bearer")])
            idempotency_key = environ.get("HTTP_IDEMPOTENCY_KEY")
            body, error = self._read_json(environ)
            if error is not None:
                return self._respond(start_response, error[0], {"error": {"code": error[1], "message": error[2]}}, headers)
            response = self._gateway.create(api_key, idempotency_key, body)
            return self._respond(start_response, response.status, dict(response.body), headers)

        match = _EXECUTION_PATH.fullmatch(path)
        if match:
            execution_id, cancel_suffix = match.groups()
            expected_method = "POST" if cancel_suffix else "GET"
            if method != expected_method:
                return self._respond(start_response, 405, {"error": {"code": "METHOD_NOT_ALLOWED", "message": "method not allowed"}}, headers + [("Allow", expected_method)])
            api_key = self._bearer(environ)
            if api_key is None:
                return self._respond(start_response, 401, {"error": {"code": "UNAUTHORIZED", "message": "authentication failed"}}, headers + [("WWW-Authenticate", "Bearer")])
            response = (
                self._gateway.cancel(api_key, execution_id)
                if cancel_suffix
                else self._gateway.get(api_key, execution_id)
            )
            return self._respond(start_response, response.status, dict(response.body), headers)

        return self._respond(
            start_response,
            404,
            {"error": {"code": "NOT_FOUND", "message": "route not found"}},
            headers,
        )

    @staticmethod
    def _bearer(environ: Mapping[str, object]) -> str | None:
        value = environ.get("HTTP_AUTHORIZATION")
        if type(value) is not str:
            return None
        scheme, separator, credential = value.partition(" ")
        if not separator or scheme.lower() != "bearer" or not credential:
            return None
        if credential.strip() != credential or any(ch.isspace() for ch in credential):
            return None
        return credential

    @staticmethod
    def _read_json(environ: Mapping[str, object]) -> tuple[object | None, tuple[int, str, str] | None]:
        content_type = str(environ.get("CONTENT_TYPE", "")).split(";", 1)[0].strip().lower()
        if content_type != "application/json":
            return None, (415, "UNSUPPORTED_MEDIA_TYPE", "content type must be application/json")
        raw_length = environ.get("CONTENT_LENGTH", "")
        try:
            length = int(raw_length) if raw_length else 0
        except (TypeError, ValueError):
            return None, (400, "INVALID_REQUEST", "invalid content length")
        if length <= 0 or length > _MAX_BODY_BYTES:
            return None, (413 if length > _MAX_BODY_BYTES else 400, "INVALID_REQUEST", "request body size is invalid")
        stream = environ.get("wsgi.input")
        if stream is None or not hasattr(stream, "read"):
            return None, (400, "INVALID_REQUEST", "request body is unavailable")
        try:
            raw = stream.read(length)
            if type(raw) is not bytes or len(raw) != length:
                return None, (400, "INVALID_REQUEST", "request body is incomplete")
            body = json.loads(raw.decode("utf-8"), object_pairs_hook=_object_without_duplicates)
        except (UnicodeDecodeError, json.JSONDecodeError, _DuplicateJSONKey, RecursionError):
            return None, (400, "INVALID_REQUEST", "request body must be valid JSON without duplicate keys")
        if type(body) is not dict:
            return None, (400, "INVALID_REQUEST", "request body must be a JSON object")
        return body, None

    @staticmethod
    def _respond(start_response: Callable, status: int, body: Mapping[str, object], headers: list[tuple[str, str]]):
        payload = _json_bytes(body)
        phrase = {
            200: "OK",
            202: "Accepted",
            400: "Bad Request",
            401: "Unauthorized",
            403: "Forbidden",
            404: "Not Found",
            405: "Method Not Allowed",
            413: "Content Too Large",
            415: "Unsupported Media Type",
            429: "Too Many Requests",
            500: "Internal Server Error",
        }.get(status, "Error")
        start_response(f"{status} {phrase}", headers + [("Content-Length", str(len(payload)))])
        return [payload]


def create_wsgi_app(gateway: Gateway) -> ZenPlatformWSGI:
    """Factory used by WSGI servers and integration tests."""
    return ZenPlatformWSGI(gateway)
