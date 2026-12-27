from dataclasses import replace

import pytest

from zen.sandbox import SandboxPolicy
from zen_platform.identity import SCOPES, AuthenticationError, IdentityService
from zen_platform.policy import (
    PLATFORM_CEILINGS,
    DecisionVerifier,
    InvalidDecision,
    Limits,
    PolicyDenied,
    PolicyEngine,
    TenantPolicy,
)

PEPPER = b"p" * 32
KEY = b"k" * 32


class Clock:
    now = 1000.0

    def __call__(self):
        return self.now


@pytest.fixture
def clock():
    return Clock()


@pytest.fixture
def identity(clock):
    service = IdentityService(PEPPER, clock)
    service.create_tenant("acme")
    service.create_agent("acme", "proj", "bot")
    return service


def reason(service, key):
    with pytest.raises(AuthenticationError) as caught:
        service.authenticate(key)
    assert str(caught.value) == "authentication failed"
    return caught.value.reason


def test_key_is_returned_once_and_stored_only_hashed(identity):
    key = identity.issue_key("acme", "bot", SCOPES, 60)
    assert identity.authenticate(key).tenant_id == "acme"
    assert key.split("_", 2)[2] not in repr(identity._keys)


@pytest.mark.parametrize("bad", [None, "", "zk_x", b"zk_", 5])
def test_malformed_keys_are_rejected(identity, bad):
    assert reason(identity, bad) == "malformed"


def test_wrong_secret_expiry_and_revocation(identity, clock):
    key = identity.issue_key("acme", "bot", SCOPES, 60)
    wrong = key[:-1] + ("A" if key[-1] != "A" else "B")
    assert reason(identity, wrong) == "unknown key or wrong secret"
    clock.now += 60
    assert reason(identity, key) == "expired"
    other = identity.issue_key("acme", "bot", SCOPES, 60)
    identity.revoke_key(other.split("_")[1])
    assert reason(identity, other) == "revoked"


def test_rotation_overlap_then_old_key_dies(identity, clock):
    old = identity.issue_key("acme", "bot", SCOPES, 600)
    new = identity.rotate_key(old.split("_")[1], 600, overlap_seconds=10)
    identity.authenticate(old)
    identity.authenticate(new)
    clock.now += 10
    assert reason(identity, old) == "expired"
    identity.authenticate(new)


def test_revoked_key_cannot_be_rotated(identity):
    key_id = identity.issue_key("acme", "bot", SCOPES, 60).split("_")[1]
    identity.revoke_key(key_id)
    with pytest.raises(ValueError):
        identity.rotate_key(key_id, 60)


@pytest.mark.parametrize("target", ["tenant", "agent"])
def test_disabled_identity_cannot_authenticate(identity, target):
    key = identity.issue_key("acme", "bot", SCOPES, 60)
    if target == "tenant":
        identity.disable_tenant("acme")
    else:
        identity.disable_agent("acme", "bot")
    assert reason(identity, key) == f"{target} disabled"


def test_unknown_scope_is_refused(identity):
    with pytest.raises(ValueError):
        identity.issue_key("acme", "bot", frozenset({"admin"}), 60)


def test_platform_ceilings_do_not_exceed_sandbox_defaults(tmp_path):
    defaults = SandboxPolicy(tmp_path)
    for name, value in PLATFORM_CEILINGS.items():
        assert value <= getattr(defaults, name)


def make_policy(timeout=5):
    return TenantPolicy(
        "1",
        frozenset({("python", "3.12")}),
        Limits(**{**PLATFORM_CEILINGS, "timeout_seconds": timeout}),
    )


@pytest.fixture
def principal(identity):
    return identity.authenticate(identity.issue_key("acme", "bot", SCOPES, 60))


@pytest.fixture
def engine(clock):
    return PolicyEngine(KEY, clock)


def evaluate(engine, principal, **overrides):
    arguments = dict(
        execution_id="exec-1",
        request_digest="d" * 64,
        runtime="python",
        runtime_version="3.12",
        limits={},
    )
    arguments.update(overrides)
    return engine.evaluate(principal, **arguments)


def test_no_policy_means_deny(engine, principal):
    with pytest.raises(PolicyDenied):
        evaluate(engine, principal)


@pytest.mark.parametrize(
    "overrides",
    [
        {"runtime": "ruby"},
        {"limits": {"timeout_seconds": 6}},
        {"limits": {"timeout_seconds": 0}},
        {"limits": {"timeout_seconds": True}},
        {"limits": {"max_pids": 5}},
        {"egress": ("example.com:443",)},
    ],
)
def test_denials_are_never_clamped(engine, principal, overrides):
    engine.set_policy("acme", make_policy())
    with pytest.raises(PolicyDenied):
        evaluate(engine, principal, **overrides)


def test_missing_scope_is_denied(engine, principal):
    engine.set_policy("acme", make_policy())
    reader = replace(principal, scopes=frozenset({"executions:read"}))
    with pytest.raises(PolicyDenied):
        evaluate(engine, reader)


def verify(verifier, decision, **overrides):
    arguments = dict(
        execution_id="exec-1", tenant_id="acme", request_digest="d" * 64
    )
    arguments.update(overrides)
    return verifier.verify(decision, **arguments)


def test_decision_verifies_and_defaults_to_tenant_ceiling(engine, principal, clock):
    engine.set_policy("acme", make_policy())
    decision = evaluate(engine, principal)
    assert verify(DecisionVerifier(KEY, clock), decision).limits.timeout_seconds == 5


def test_tampered_foreign_swapped_or_expired_decision_is_refused(
    engine, principal, clock
):
    engine.set_policy("acme", make_policy())
    decision = evaluate(engine, principal)
    verifier = DecisionVerifier(KEY, clock)
    widened = replace(
        decision, limits=replace(decision.limits, timeout_seconds=10)
    )
    for call in (
        lambda: verify(verifier, widened),
        lambda: verify(verifier, replace(decision, mac="")),
        lambda: verify(verifier, None),
        lambda: verify(verifier, decision, tenant_id="other"),
        lambda: verify(verifier, decision, execution_id="exec-2"),
        lambda: verify(verifier, decision, request_digest="e" * 64),
        lambda: verify(DecisionVerifier(b"x" * 32, clock), decision),
    ):
        with pytest.raises(InvalidDecision):
            call()
    clock.now += 30
    with pytest.raises(InvalidDecision):
        verify(verifier, decision)
