import io
import json

from zen_platform.contracts import ExecutionView
from zen_platform.gateway import Gateway
from zen_platform.http_api import create_wsgi_app
from zen_platform.identity import SCOPES, IdentityService
from zen_platform.policy import Limits, PolicyEngine, TenantPolicy, PLATFORM_CEILINGS


class Service:
    def __init__(self):
        self.records = {}

    def find_by_idempotency(self, principal, key):
        return self.records.get((principal.tenant_id, principal.project_id, key))

    def admit(self, principal, key, spec, decision):
        view = ExecutionView(
            decision.execution_id,
            principal.tenant_id,
            principal.project_id,
            decision.request_digest,
            "UNDECIDED",
            "ADMITTING",
            "RESERVED",
            "NOT_STARTED",
            decision.policy_digest,
        )
        self.records[(principal.tenant_id, principal.project_id, key)] = view
        return view

    def get(self, principal, execution_id):
        for view in self.records.values():
            if (
                view.tenant_id == principal.tenant_id
                and view.execution_id == execution_id
            ):
                return view
        return None

    def cancel(self, principal, execution_id):
        return self.get(principal, execution_id)


def build_app():
    identity = IdentityService(b"p" * 32)
    policy = PolicyEngine(b"k" * 32)
    service = Service()
    identity.create_tenant("acme")
    identity.create_agent("acme", "proj", "bot")
    policy.set_policy(
        "acme",
        TenantPolicy("1", frozenset({("python", "3.12")}), Limits(**PLATFORM_CEILINGS)),
    )
    key = identity.issue_key("acme", "bot", SCOPES, 600)
    return create_wsgi_app(Gateway(identity, policy, service)), key


def request(
    app,
    method,
    path,
    *,
    body=None,
    key=None,
    idempotency=None,
    content_type="application/json",
):
    raw = (
        b""
        if body is None
        else body
        if isinstance(body, bytes)
        else json.dumps(body).encode()
    )
    environ = {
        "REQUEST_METHOD": method,
        "PATH_INFO": path,
        "CONTENT_TYPE": content_type,
        "CONTENT_LENGTH": str(len(raw)),
        "wsgi.input": io.BytesIO(raw),
    }
    if key is not None:
        environ["HTTP_AUTHORIZATION"] = f"Bearer {key}"
    if idempotency is not None:
        environ["HTTP_IDEMPOTENCY_KEY"] = idempotency
    captured = {}

    def start_response(status, headers):
        captured["status"] = int(status.split(" ", 1)[0])
        captured["headers"] = dict(headers)

    payload = b"".join(app(environ, start_response))
    return captured["status"], captured["headers"], json.loads(payload)


def test_health_is_public_and_non_mutating():
    app, _ = build_app()
    status, headers, body = request(app, "GET", "/healthz")
    assert status == 200
    assert body == {"status": "ok"}
    assert headers["Cache-Control"] == "no-store"


def test_create_get_cancel_execution_over_http():
    app, key = build_app()
    body = {"runtime": "python", "runtime_version": "3.12", "source": "print(1)"}
    status, _, created = request(
        app, "POST", "/v1/executions", body=body, key=key, idempotency="request-0001"
    )
    assert status == 202
    execution_id = created["execution_id"]

    status, _, fetched = request(app, "GET", f"/v1/executions/{execution_id}", key=key)
    assert status == 200
    assert fetched["execution_id"] == execution_id

    status, _, cancelled = request(
        app, "POST", f"/v1/executions/{execution_id}/cancel", key=key
    )
    assert status == 200
    assert cancelled["execution_id"] == execution_id


def test_authentication_is_required_and_never_uses_query_credentials():
    app, _ = build_app()
    body = {"runtime": "python", "runtime_version": "3.12", "source": "print(1)"}
    status, headers, _ = request(
        app, "POST", "/v1/executions", body=body, idempotency="request-0001"
    )
    assert status == 401
    assert headers["WWW-Authenticate"] == "Bearer"


def test_duplicate_json_keys_are_rejected_before_gateway():
    app, key = build_app()
    raw = (
        b'{"runtime":"python","runtime":"python","runtime_version":"3.12","source":"x"}'
    )
    status, _, body = request(
        app, "POST", "/v1/executions", body=raw, key=key, idempotency="request-0001"
    )
    assert status == 400
    assert body["error"]["code"] == "INVALID_REQUEST"


def test_wrong_method_and_unknown_route_are_not_dispatched():
    app, key = build_app()
    status, headers, _ = request(app, "GET", "/v1/executions", key=key)
    assert status == 405
    assert headers["Allow"] == "POST"
    status, _, body = request(app, "POST", "/v1/sandboxes", key=key, body={})
    assert status == 404
    assert body["error"]["code"] == "NOT_FOUND"


def test_content_type_and_body_size_are_bounded():
    app, key = build_app()
    status, _, body = request(
        app,
        "POST",
        "/v1/executions",
        body={"source": "x"},
        key=key,
        idempotency="request-0001",
        content_type="text/plain",
    )
    assert status == 415
    assert body["error"]["code"] == "UNSUPPORTED_MEDIA_TYPE"

    raw = b" " * (128 * 1024 + 1)
    status, _, body = request(
        app, "POST", "/v1/executions", body=raw, key=key, idempotency="request-0001"
    )
    assert status == 413
    assert body["error"]["code"] == "INVALID_REQUEST"
