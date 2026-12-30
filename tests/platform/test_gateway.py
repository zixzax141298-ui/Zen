import pytest

from zen_platform.contracts import ExecutionView
from zen_platform.gateway import MAX_SOURCE_BYTES, Gateway
from zen_platform.identity import SCOPES, IdentityService
from zen_platform.policy import (
    PLATFORM_CEILINGS,
    Limits,
    PolicyEngine,
    TenantPolicy,
)

BODY = {"runtime": "python", "runtime_version": "3.12", "source": "print(1)"}
IDEM = "request-0001"


class FakeService:
    """Records calls. It is not the orchestrator and enforces nothing."""

    def __init__(self):
        self.records = {}
        self.admitted = 0

    def find_by_idempotency(self, principal, key):
        return self.records.get((principal.tenant_id, principal.project_id, key))

    def admit(self, principal, key, spec, decision):
        self.admitted += 1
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
            if (view.tenant_id, view.execution_id) == (
                principal.tenant_id,
                execution_id,
            ):
                return view
        return None

    cancel = get


@pytest.fixture
def setup():
    identity = IdentityService(b"p" * 32)
    engine = PolicyEngine(b"k" * 32)
    service = FakeService()
    keys = {}
    for tenant in ("acme", "other"):
        identity.create_tenant(tenant)
        identity.create_agent(tenant, "proj", "bot")
        engine.set_policy(
            tenant,
            TenantPolicy(
                "1", frozenset({("python", "3.12")}), Limits(**PLATFORM_CEILINGS)
            ),
        )
        keys[tenant] = identity.issue_key(tenant, "bot", SCOPES, 60)
    keys["reader"] = identity.issue_key(
        "acme", "bot", frozenset({"executions:read"}), 60
    )
    return Gateway(identity, engine, service), service, keys


def test_create_then_replay_returns_same_execution(setup):
    gateway, service, keys = setup
    first = gateway.create(keys["acme"], IDEM, BODY)
    second = gateway.create(keys["acme"], IDEM, dict(BODY))
    assert (first.status, second.status) == (202, 200)
    assert first.body["execution_id"] == second.body["execution_id"]
    assert service.admitted == 1


def test_idempotency_key_reuse_with_other_request_is_rejected(setup):
    gateway, service, keys = setup
    gateway.create(keys["acme"], IDEM, BODY)
    response = gateway.create(keys["acme"], IDEM, {**BODY, "source": "print(2)"})
    assert response.status == 400
    assert service.admitted == 1


@pytest.mark.parametrize(
    "body,status",
    [
        ({**BODY, "privileged": True}, 403),
        ({**BODY, "hostPath": "/"}, 403),
        ({**BODY, "image": "x"}, 403),
        ({**BODY, "surprise": 1}, 400),
        ({**BODY, "source": ""}, 400),
        ({**BODY, "source": "x" * (MAX_SOURCE_BYTES + 1)}, 400),
        ({**BODY, "source": "\ud800"}, 400),
        ({**BODY, "limits": {"timeout_seconds": "5"}}, 400),
        ({**BODY, "limits": {"timeout_seconds": 11}}, 403),
        ({**BODY, "egress": ["169.254.169.254:80"]}, 403),
        ([], 400),
    ],
)
def test_bad_requests_never_reach_admission(setup, body, status):
    gateway, service, keys = setup
    assert gateway.create(keys["acme"], IDEM, body).status == status
    assert service.admitted == 0


def test_authentication_scope_and_tenant_isolation(setup):
    gateway, _service, keys = setup
    assert gateway.create("zk_bad", IDEM, BODY).status == 401
    assert gateway.create(keys["reader"], IDEM, BODY).status == 403
    execution_id = gateway.create(keys["acme"], IDEM, BODY).body["execution_id"]
    assert gateway.get(keys["reader"], execution_id).status == 200
    assert gateway.cancel(keys["reader"], execution_id).status == 403
    assert gateway.get(keys["other"], execution_id).status == 404
    assert gateway.cancel(keys["other"], execution_id).status == 404


def test_internal_failure_is_not_disclosed(setup):
    gateway, service, keys = setup

    def boom(*args):
        raise RuntimeError("secret host path /srv/x")

    service.find_by_idempotency = boom
    response = gateway.create(keys["acme"], IDEM, BODY)
    assert response.status == 500
    assert "/srv/x" not in str(response.body)
