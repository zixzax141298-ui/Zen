import io
import json
import urllib.error

import pytest

from zenbox import Zenbox, ZenboxAPIError, ZenboxTransportError


class Response:
    def __init__(self, payload, status=202, headers=None):
        self._payload = json.dumps(payload).encode()
        self.status = status
        self.headers = headers or {"X-Request-ID": "req-test"}

    def __enter__(self):
        return self

    def __exit__(self, *_args):
        return False

    def read(self, size=-1):
        return self._payload if size < 0 else self._payload[:size]


def test_create_execution_sends_bearer_and_idempotency(monkeypatch):
    captured = {}

    def fake_urlopen(request, timeout):
        captured["request"] = request
        captured["timeout"] = timeout
        return Response({"execution_id": "exec-123", "lifecycle": "ADMITTING"})

    monkeypatch.setattr("urllib.request.urlopen", fake_urlopen)
    client = Zenbox("zk_test_secret", base_url="https://api.example.test", timeout=7)
    result = client.create_execution(
        runtime="python",
        runtime_version="3.12",
        source="print(1)",
        idempotency_key="request-0001",
    )
    assert result["execution_id"] == "exec-123"
    assert captured["request"].get_method() == "POST"
    assert captured["request"].get_header("Authorization") == "Bearer zk_test_secret"
    assert captured["request"].get_header("Idempotency-key") == "request-0001"
    assert captured["timeout"] == 7


def test_get_and_cancel_quote_execution_id(monkeypatch):
    requests = []

    def fake_urlopen(request, timeout):
        requests.append(request)
        return Response({"execution_id": "exec/123"})

    monkeypatch.setattr("urllib.request.urlopen", fake_urlopen)
    client = Zenbox("key", base_url="https://api.example.test")
    client.get_execution("exec/123")
    client.cancel_execution("exec/123")
    assert requests[0].full_url.endswith("/v1/executions/exec%2F123")
    assert requests[1].get_method() == "POST"
    assert requests[1].full_url.endswith("/v1/executions/exec%2F123/cancel")


def test_http_error_is_exposed_as_structured_api_error(monkeypatch):
    def fake_urlopen(_request, timeout):
        raise urllib.error.HTTPError(
            "https://api.example.test/v1/executions",
            403,
            "Forbidden",
            {"X-Request-ID": "req-denied"},
            io.BytesIO(b'{"error":{"code":"FORBIDDEN","message":"missing scope"}}'),
        )

    monkeypatch.setattr("urllib.request.urlopen", fake_urlopen)
    client = Zenbox("key", base_url="https://api.example.test")
    with pytest.raises(ZenboxAPIError) as caught:
        client.get_execution("exec-123")
    assert caught.value.status == 403
    assert caught.value.code == "FORBIDDEN"
    assert caught.value.request_id == "req-denied"


def test_invalid_response_json_fails_closed(monkeypatch):
    class InvalidResponse(Response):
        def __init__(self):
            self._payload = b"not-json"
            self.status = 200
            self.headers = {}

    monkeypatch.setattr(
        "urllib.request.urlopen", lambda *_args, **_kwargs: InvalidResponse()
    )
    client = Zenbox("key", base_url="https://api.example.test")
    with pytest.raises(ZenboxTransportError):
        client.get_execution("exec-123")


@pytest.mark.parametrize(
    "base_url",
    [
        "http://api.example.test",
        "https://user:password@api.example.test",
        "https://api.example.test?token=secret",
        "not-a-url",
    ],
)
def test_unsafe_base_urls_are_rejected(base_url):
    with pytest.raises(ValueError):
        Zenbox("key", base_url=base_url)


def test_loopback_http_is_allowed_for_local_development():
    client = Zenbox("key", base_url="http://127.0.0.1:8080")
    assert client._base_url == "http://127.0.0.1:8080"


def test_invalid_timeout_is_rejected():
    with pytest.raises(ValueError):
        Zenbox("key", base_url="https://api.example.test", timeout=0)


def test_api_key_lifecycle_methods_use_supported_routes(monkeypatch):
    requests = []

    def fake_urlopen(request, timeout):
        requests.append(request)
        return Response({"key_id": "0123456789abcdef", "revoked": True}, status=200)

    monkeypatch.setattr("urllib.request.urlopen", fake_urlopen)
    client = Zenbox("manager-key", base_url="https://api.example.test")
    client.list_api_keys()
    client.create_api_key(scopes=["executions:read"], ttl_seconds=600)
    client.rotate_api_key("0123456789abcdef", ttl_seconds=600)
    client.revoke_api_key("0123456789abcdef")

    assert requests[0].get_method() == "GET"
    assert requests[0].full_url.endswith("/v1/api-keys")
    assert requests[1].get_method() == "POST"
    assert requests[2].full_url.endswith("/v1/api-keys/0123456789abcdef/rotate")
    assert requests[3].get_method() == "DELETE"


def test_api_key_path_rejects_invalid_identifiers():
    client = Zenbox("key", base_url="https://api.example.test")
    with pytest.raises(ValueError):
        client.revoke_api_key("../other-tenant")


def test_api_key_inputs_reject_unknown_scopes_and_unsafe_lifetimes():
    client = Zenbox("manager-key", base_url="https://api.example.test")

    with pytest.raises(ValueError):
        client.create_api_key(scopes=["platform:admin"], ttl_seconds=600)
    with pytest.raises(ValueError):
        client.create_api_key(
            scopes=["executions:read", "executions:read"], ttl_seconds=600
        )
    with pytest.raises(ValueError):
        client.create_api_key(scopes=["executions:read"], ttl_seconds=float("inf"))
    with pytest.raises(ValueError):
        client.create_api_key(
            scopes=["executions:read"], ttl_seconds=30 * 24 * 60 * 60 + 1
        )
    with pytest.raises(ValueError):
        client.create_api_key(scopes=["executions:read"], ttl_seconds=10**1000)

    with pytest.raises(ValueError):
        client.rotate_api_key("0123456789abcdef", ttl_seconds=600, overlap_seconds=-1)
    with pytest.raises(ValueError):
        client.rotate_api_key(
            "0123456789abcdef",
            ttl_seconds=600,
            overlap_seconds=24 * 60 * 60 + 1,
        )
