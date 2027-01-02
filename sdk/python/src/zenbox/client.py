"""Small dependency-free synchronous client for the ZENBOX execution API."""

from __future__ import annotations

import json
import math
import urllib.error
import urllib.parse
import urllib.request
from collections.abc import Mapping
from typing import Any
from urllib.parse import urlsplit

API_KEY_SCOPES = frozenset(
    {
        "executions:create",
        "executions:read",
        "executions:cancel",
        "api_keys:manage",
    }
)
MAX_API_KEY_TTL_SECONDS = 30 * 24 * 60 * 60
MAX_KEY_ROTATION_OVERLAP_SECONDS = 24 * 60 * 60


def _is_finite_number(value: object) -> bool:
    if type(value) not in (int, float):
        return False
    try:
        return math.isfinite(value)
    except (OverflowError, TypeError, ValueError):
        return False


class ZenboxError(Exception):
    """Base class for SDK errors."""


class ZenboxAPIError(ZenboxError):
    def __init__(
        self,
        status: int,
        code: str,
        message: str,
        request_id: str | None = None,
    ):
        super().__init__(f"{code}: {message}")
        self.status = status
        self.code = code
        self.message = message
        self.request_id = request_id


class ZenboxTransportError(ZenboxError):
    """The API could not be reached or returned an invalid response."""


class Zenbox:
    """Client for the currently implemented ZENBOX execution endpoints.

    The SDK intentionally does not expose methods for sandbox provisioning,
    terminal, filesystem, metrics, evidence, or streaming until those API
    contracts are implemented by the server.
    """

    def __init__(self, api_key: str, *, base_url: str, timeout: float = 15.0):
        if (
            not isinstance(api_key, str)
            or not api_key
            or any(ch.isspace() for ch in api_key)
        ):
            raise ValueError("api_key must be a non-empty token without whitespace")
        if not isinstance(base_url, str):
            raise ValueError("base_url must be a URL")
        parsed = urlsplit(base_url)
        if parsed.scheme not in {"https", "http"} or not parsed.netloc:
            raise ValueError("base_url must be an absolute HTTP(S) URL")
        if parsed.scheme != "https" and parsed.hostname not in {
            "localhost",
            "127.0.0.1",
            "::1",
        }:
            raise ValueError("HTTPS is required except for loopback development")
        if parsed.username or parsed.password or parsed.query or parsed.fragment:
            raise ValueError(
                "base_url must not contain credentials, query, or fragment"
            )
        if (
            isinstance(timeout, bool)
            or not isinstance(timeout, (int, float))
            or not math.isfinite(timeout)
            or timeout <= 0
        ):
            raise ValueError("timeout must be a finite positive number")
        self._api_key = api_key
        self._base_url = base_url.rstrip("/")
        self._timeout = float(timeout)

    def create_execution(
        self,
        *,
        runtime: str,
        runtime_version: str,
        source: str,
        idempotency_key: str,
        limits: Mapping[str, int] | None = None,
        egress: list[str] | None = None,
    ) -> dict[str, Any]:
        if not isinstance(idempotency_key, str) or not 8 <= len(idempotency_key) <= 128:
            raise ValueError("idempotency_key must contain 8 to 128 characters")
        body: dict[str, Any] = {
            "runtime": runtime,
            "runtime_version": runtime_version,
            "source": source,
        }
        if limits is not None:
            body["limits"] = dict(limits)
        if egress is not None:
            body["egress"] = list(egress)
        return self._request(
            "POST",
            "/v1/executions",
            body=body,
            headers={"Idempotency-Key": idempotency_key},
        )

    def list_api_keys(self) -> dict[str, Any]:
        return self._request("GET", "/v1/api-keys")

    def create_api_key(
        self, *, scopes: list[str], ttl_seconds: float
    ) -> dict[str, Any]:
        if (
            type(scopes) is not list
            or not scopes
            or any(type(scope) is not str or not scope for scope in scopes)
            or len(set(scopes)) != len(scopes)
            or not set(scopes) <= API_KEY_SCOPES
        ):
            raise ValueError(
                "scopes must be a unique non-empty list of supported scopes"
            )
        if (
            not _is_finite_number(ttl_seconds)
            or not 0 < ttl_seconds <= MAX_API_KEY_TTL_SECONDS
        ):
            raise ValueError(
                "ttl_seconds must be finite and within the supported lifetime"
            )
        return self._request(
            "POST",
            "/v1/api-keys",
            body={"scopes": scopes, "ttl_seconds": ttl_seconds},
        )

    def rotate_api_key(
        self,
        key_id: str,
        *,
        ttl_seconds: float,
        overlap_seconds: float = 0.0,
    ) -> dict[str, Any]:
        if (
            type(ttl_seconds) not in (int, float)
            or not math.isfinite(ttl_seconds)
            or not 0 < ttl_seconds <= MAX_API_KEY_TTL_SECONDS
        ):
            raise ValueError(
                "ttl_seconds must be finite and within the supported lifetime"
            )
        if (
            not _is_finite_number(overlap_seconds)
            or not 0 <= overlap_seconds <= MAX_KEY_ROTATION_OVERLAP_SECONDS
        ):
            raise ValueError(
                "overlap_seconds must be finite and within the supported limit"
            )
        return self._request(
            "POST",
            self._api_key_path(key_id) + "/rotate",
            body={
                "ttl_seconds": ttl_seconds,
                "overlap_seconds": overlap_seconds,
            },
        )

    def revoke_api_key(self, key_id: str) -> dict[str, Any]:
        return self._request("DELETE", self._api_key_path(key_id))

    @staticmethod
    def _api_key_path(key_id: str) -> str:
        if (
            not isinstance(key_id, str)
            or len(key_id) != 16
            or any(char not in "0123456789abcdef" for char in key_id)
        ):
            raise ValueError("key_id must be a 16-character lowercase hex identifier")
        return "/v1/api-keys/" + key_id

    def get_execution(self, execution_id: str) -> dict[str, Any]:
        return self._request("GET", self._execution_path(execution_id))

    def cancel_execution(self, execution_id: str) -> dict[str, Any]:
        return self._request("POST", self._execution_path(execution_id) + "/cancel")

    @staticmethod
    def _execution_path(execution_id: str) -> str:
        if (
            not isinstance(execution_id, str)
            or not execution_id
            or len(execution_id) > 128
        ):
            raise ValueError("execution_id must be a non-empty identifier")
        return "/v1/executions/" + urllib.parse.quote(execution_id, safe="")

    def _request(
        self,
        method: str,
        path: str,
        *,
        body: Mapping[str, Any] | None = None,
        headers: Mapping[str, str] | None = None,
    ) -> dict[str, Any]:
        request_headers = {
            "Accept": "application/json",
            "Authorization": f"Bearer {self._api_key}",
        }
        if headers:
            request_headers.update(headers)
        data = None
        if body is not None:
            data = json.dumps(body, ensure_ascii=False, separators=(",", ":")).encode(
                "utf-8"
            )
            request_headers["Content-Type"] = "application/json"
        request = urllib.request.Request(
            self._base_url + path,
            data=data,
            headers=request_headers,
            method=method,
        )
        try:
            with urllib.request.urlopen(request, timeout=self._timeout) as response:
                status = response.status
                request_id = response.headers.get("X-Request-ID")
                raw = response.read(2 * 1024 * 1024 + 1)
        except urllib.error.HTTPError as error:
            request_id = error.headers.get("X-Request-ID") if error.headers else None
            raw = error.read(2 * 1024 * 1024 + 1)
            self._raise_api_error(error.code, raw, request_id)
        except (urllib.error.URLError, TimeoutError, OSError) as error:
            raise ZenboxTransportError("ZENBOX API request failed") from error
        if len(raw) > 2 * 1024 * 1024:
            raise ZenboxTransportError(
                "ZENBOX API response exceeded the SDK size limit"
            )
        try:
            payload = json.loads(raw.decode("utf-8"))
        except (UnicodeDecodeError, json.JSONDecodeError) as error:
            raise ZenboxTransportError("ZENBOX API returned invalid JSON") from error
        if status < 200 or status >= 300:
            self._raise_api_error(status, raw, request_id)
        if not isinstance(payload, dict):
            raise ZenboxTransportError("ZENBOX API returned an invalid response object")
        return payload

    @staticmethod
    def _raise_api_error(status: int, raw: bytes, request_id: str | None) -> None:
        try:
            payload = json.loads(raw.decode("utf-8"))
            error = payload.get("error", {}) if isinstance(payload, dict) else {}
            code = (
                error.get("code", "API_ERROR")
                if isinstance(error, dict)
                else "API_ERROR"
            )
            message = (
                error.get("message", "request failed")
                if isinstance(error, dict)
                else "request failed"
            )
        except (UnicodeDecodeError, json.JSONDecodeError):
            code, message = "API_ERROR", "request failed"
        raise ZenboxAPIError(status, str(code), str(message), request_id)
