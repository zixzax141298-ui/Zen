import io
import json

from zen_platform.contracts import ExecutionView
from zen_platform.gateway import Gateway
from zen_platform.http_api import create_wsgi_app
from zen_platform.identity import SCOPES
from zen_platform.identity_sqlite import SQLiteIdentityService
from zen_platform.policy import Limits, PLATFORM_CEILINGS, PolicyEngine, TenantPolicy


class Service:
    def find_by_idempotency(self, principal, key):
        return None

    def admit(self, principal, key, spec, decision):
        return ExecutionView(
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

    def get(self, principal, execution_id):
        return None

    def cancel(self, principal, execution_id):
        return None


def build_app(tmp_path):
    identity = SQLiteIdentityService(tmp_path / "identity.sqlite3", b"p" * 32)
    identity.create_tenant("acme")
    identity.create_agent("acme", "project-a", "agent-a")
    policy = PolicyEngine(b"k" * 32)
    policy.set_policy(
        "acme",
        TenantPolicy("1", frozenset({("python", "3.12")}), Limits(**PLATFORM_CEILINGS)),
    )
    manager_key = identity.issue_key("acme", "agent-a", SCOPES, 3600)
    app = create_wsgi_app(Gateway(identity, policy, Service()))
    return app, manager_key


def request(app, method, path, *, body=None, key=None):
    raw = b"" if body is None else json.dumps(body).encode()
    environ = {
        "REQUEST_METHOD": method,
        "PATH_INFO": path,
        "CONTENT_TYPE": "application/json",
        "CONTENT_LENGTH": str(len(raw)),
        "wsgi.input": io.BytesIO(raw),
    }
    if key:
        environ["HTTP_AUTHORIZATION"] = f"Bearer {key}"
    result = {}

    def start_response(status, headers):
        result["status"] = int(status.split(" ", 1)[0])
        result["headers"] = dict(headers)

    payload = b"".join(app(environ, start_response))
    return result["status"], json.loads(payload)


def test_api_key_create_list_rotate_and_revoke_are_tenant_scoped(tmp_path):
    app, manager_key = build_app(tmp_path)
    status, created = request(
        app,
        "POST",
        "/v1/api-keys",
        key=manager_key,
        body={"scopes": ["executions:read"], "ttl_seconds": 600},
    )
    assert status == 201
    target_key = created["api_key"]
    target_id = created["key_id"]

    status, inventory = request(app, "GET", "/v1/api-keys", key=manager_key)
    assert status == 200
    assert any(item["key_id"] == target_id for item in inventory["items"])
    assert all("api_key" not in item for item in inventory["items"])

    status, rotated = request(
        app,
        "POST",
        f"/v1/api-keys/{target_id}/rotate",
        key=manager_key,
        body={"ttl_seconds": 600, "overlap_seconds": 10},
    )
    assert status == 201
    replacement_key = rotated["api_key"]
    assert replacement_key != target_key

    status, revoked = request(
        app, "DELETE", f"/v1/api-keys/{target_id}", key=manager_key
    )
    assert status == 200
    assert revoked["revoked"] is True

    status, _ = request(
        app,
        "GET",
        "/v1/executions/exec-not-owned",
        key=target_key,
    )
    assert status == 401


def test_api_key_creation_cannot_escalate_caller_scopes(tmp_path):
    app, _manager_key = build_app(tmp_path)
    identity = app._gateway.identity
    restricted = identity.issue_key(
        "acme", "agent-a", frozenset({"api_keys:manage"}), 600
    )
    status, body = request(
        app,
        "POST",
        "/v1/api-keys",
        key=restricted,
        body={"scopes": ["executions:create"], "ttl_seconds": 600},
    )
    assert status == 403
    assert body["error"]["code"] == "FORBIDDEN"


def test_api_key_routes_require_manage_scope(tmp_path):
    app, _manager_key = build_app(tmp_path)
    identity = app._gateway.identity
    reader = identity.issue_key(
        "acme", "agent-a", frozenset({"executions:read"}), 600
    )
    status, body = request(app, "GET", "/v1/api-keys", key=reader)
    assert status == 403
    assert body["error"]["code"] == "FORBIDDEN"
