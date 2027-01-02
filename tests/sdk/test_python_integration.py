import threading
from wsgiref.simple_server import WSGIRequestHandler, make_server

import pytest

from zen_platform.contracts import ExecutionView
from zen_platform.gateway import Gateway
from zen_platform.identity import SCOPES
from zen_platform.identity_sqlite import SQLiteIdentityService
from zen_platform.http_api import create_wsgi_app
from zen_platform.policy import Limits, PLATFORM_CEILINGS, PolicyEngine, TenantPolicy
from zenbox import Zenbox, ZenboxAPIError


class QuietHandler(WSGIRequestHandler):
    def log_message(self, _format, *args):
        return


class ExecutionStore:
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
        return next(
            (
                view
                for view in self.records.values()
                if view.tenant_id == principal.tenant_id
                and view.execution_id == execution_id
            ),
            None,
        )

    def cancel(self, principal, execution_id):
        return self.get(principal, execution_id)


@pytest.fixture
def live_api(tmp_path):
    identity = SQLiteIdentityService(tmp_path / "identity.sqlite3", b"i" * 32)
    identity.create_tenant("acme")
    identity.create_agent("acme", "project-a", "agent-a")
    key = identity.issue_key("acme", "agent-a", SCOPES, 3600)
    policy = PolicyEngine(b"p" * 32)
    policy.set_policy(
        "acme",
        TenantPolicy("1", frozenset({("python", "3.12")}), Limits(**PLATFORM_CEILINGS)),
    )
    app = create_wsgi_app(Gateway(identity, policy, ExecutionStore()))
    server = make_server("127.0.0.1", 0, app, handler_class=QuietHandler)
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    try:
        yield f"http://127.0.0.1:{server.server_port}", key
    finally:
        server.shutdown()
        thread.join(timeout=5)
        server.server_close()


def test_python_sdk_round_trip_over_real_http_transport(live_api):
    base_url, key = live_api
    client = Zenbox(key, base_url=base_url)
    request = {
        "runtime": "python",
        "runtime_version": "3.12",
        "source": "print('integration')",
        "idempotency_key": "integration-0001",
    }

    created = client.create_execution(**request)
    replayed = client.create_execution(**request)
    assert created["execution_id"] == replayed["execution_id"]

    fetched = client.get_execution(created["execution_id"])
    assert fetched["execution_id"] == created["execution_id"]

    cancelled = client.cancel_execution(created["execution_id"])
    assert cancelled["execution_id"] == created["execution_id"]


def test_python_sdk_surfaces_authentication_failure_over_http(live_api):
    base_url, _key = live_api
    client = Zenbox("zk_0000000000000000_" + "A" * 43, base_url=base_url)
    with pytest.raises(ZenboxAPIError) as caught:
        client.get_execution("exec-not-found")
    assert caught.value.status == 401
    assert caught.value.code == "UNAUTHORIZED"


def test_api_key_lifecycle_over_real_http_with_sqlite_identity(live_api):
    base_url, manager_key = live_api
    manager = Zenbox(manager_key, base_url=base_url)

    created = manager.create_api_key(
        scopes=["executions:read"],
        ttl_seconds=600,
    )
    key_id = created["key_id"]
    target_key = created["api_key"]
    assert target_key.startswith(f"zk_{key_id}_")

    inventory = manager.list_api_keys()
    metadata = next(item for item in inventory["items"] if item["key_id"] == key_id)
    assert metadata["scopes"] == ["executions:read"]
    assert "api_key" not in metadata

    rotated = manager.rotate_api_key(
        key_id,
        ttl_seconds=600,
        overlap_seconds=10,
    )
    replacement_id = rotated["key_id"]
    replacement_key = rotated["api_key"]
    assert replacement_id != key_id
    assert replacement_key != target_key

    manager.revoke_api_key(key_id)
    for credential in (target_key, replacement_key):
        client = Zenbox(credential, base_url=base_url)
        with pytest.raises(ZenboxAPIError) as caught:
            client.get_execution("exec-not-found")
        assert caught.value.status == 401
        assert caught.value.code == "UNAUTHORIZED"
