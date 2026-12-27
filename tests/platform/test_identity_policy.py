from dataclasses import replace
import threading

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


class _LockProbe:
    """Deterministic lock contention observer for concurrency tests."""

    def __init__(self, lock, watched_names, gate_name=None):
        self._lock = lock
        self._watched_names = set(watched_names)
        self._gate_name = gate_name
        self.attempted = {
            name: threading.Event() for name in self._watched_names
        }
        self.gate_acquired = threading.Event()
        self.gate_release = threading.Event()

    def acquire(self, blocking=True):
        name = threading.current_thread().name
        if name in self.attempted:
            self.attempted[name].set()

        acquired = self._lock.acquire(blocking)
        if acquired and name == self._gate_name:
            self.gate_acquired.set()
            if not self.gate_release.wait(5):
                self._lock.release()
                raise RuntimeError("test lock gate timed out")
        return acquired

    def release(self):
        self._lock.release()

    def __enter__(self):
        self.acquire()
        return self

    def __exit__(self, exc_type, exc_value, traceback):
        self.release()


class _BlockingClock:
    def __init__(self, clock):
        self._clock = clock
        self.entered = threading.Event()
        self.release = threading.Event()

    def __call__(self):
        if threading.current_thread().name == "rotate-thread":
            self.entered.set()
            if not self.release.wait(5):
                raise RuntimeError("test clock gate timed out")
        return self._clock()


def _run_thread(target, results, errors):
    try:
        results.append(target())
    except Exception as exc:
        errors.append(exc)


def _join_threads(*threads):
    for thread in threads:
        thread.join(5)
    assert all(not thread.is_alive() for thread in threads)


def test_rotation_wins_race_then_revocation_cascades(identity, clock):
    old_key = identity.issue_key("acme", "bot", SCOPES, 600)
    old_id = old_key.split("_")[1]

    blocking_clock = _BlockingClock(clock)
    identity._clock = blocking_clock

    probe = _LockProbe(identity._lock, {"revoke-thread"})
    identity._lock = probe

    results = []
    errors = []

    rotate = threading.Thread(
        name="rotate-thread",
        target=_run_thread,
        args=(lambda: identity.rotate_key(old_id, 600, 30), results, errors),
    )
    revoke = threading.Thread(
        name="revoke-thread",
        target=_run_thread,
        args=(lambda: identity.revoke_key(old_id), [], errors),
    )

    rotate.start()
    try:
        assert blocking_clock.entered.wait(5)
        revoke.start()
        assert probe.attempted["revoke-thread"].wait(5)
    finally:
        blocking_clock.release.set()

    _join_threads(rotate, revoke)

    assert not errors
    assert len(results) == 1
    assert reason(identity, results[0]) == "revoked"
    assert reason(identity, old_key) == "revoked"


def test_revocation_wins_race_and_rotation_is_rejected(identity):
    old_key = identity.issue_key("acme", "bot", SCOPES, 600)
    old_id = old_key.split("_")[1]
    initial_key_count = len(identity._keys)

    probe = _LockProbe(
        identity._lock,
        {"revoke-thread", "rotate-thread"},
        gate_name="revoke-thread",
    )
    identity._lock = probe

    results = []
    errors = []

    revoke = threading.Thread(
        name="revoke-thread",
        target=_run_thread,
        args=(lambda: identity.revoke_key(old_id), [], errors),
    )

    def rotate_after_revocation():
        try:
            return identity.rotate_key(old_id, 600)
        except ValueError as exc:
            if "only an active key" in str(exc):
                return None
            raise

    rotate = threading.Thread(
        name="rotate-thread",
        target=_run_thread,
        args=(rotate_after_revocation, results, errors),
    )

    revoke.start()
    try:
        assert probe.gate_acquired.wait(5)
        rotate.start()
        assert probe.attempted["rotate-thread"].wait(5)
    finally:
        probe.gate_release.set()

    _join_threads(revoke, rotate)

    assert not errors
    assert results == [None]
    assert len(identity._keys) == initial_key_count
    assert reason(identity, old_key) == "revoked"


def test_concurrent_rotations_create_only_one_replacement(identity, clock):
    old_key = identity.issue_key("acme", "bot", SCOPES, 600)
    old_id = old_key.split("_")[1]

    blocking_clock = _BlockingClock(clock)
    identity._clock = blocking_clock

    probe = _LockProbe(identity._lock, {"rotate-second"})
    identity._lock = probe

    results = []
    errors = []

    first = threading.Thread(
        name="rotate-thread",
        target=_run_thread,
        args=(lambda: identity.rotate_key(old_id, 600, 30), results, errors),
    )
    second = threading.Thread(
        name="rotate-second",
        target=_run_thread,
        args=(lambda: identity.rotate_key(old_id, 600, 30), [], errors),
    )

    first.start()
    try:
        assert blocking_clock.entered.wait(5)
        second.start()
        assert probe.attempted["rotate-second"].wait(5)
    finally:
        blocking_clock.release.set()

    _join_threads(first, second)

    assert len(results) == 1
    assert len(errors) == 1
    assert isinstance(errors[0], ValueError)
    assert "already been rotated" in str(errors[0])
    assert len(identity._keys) == 2
    identity.authenticate(results[0])


def test_revoking_unknown_key_preserves_key_error(identity):
    with pytest.raises(KeyError):
        identity.revoke_key("0000000000000000")


def test_revoking_original_key_revokes_multiple_rotation_generations(identity):
    original = identity.issue_key("acme", "bot", SCOPES, 600)
    original_id = original.split("_")[1]
    second = identity.rotate_key(original_id, 600)
    second_id = second.split("_")[1]
    third = identity.rotate_key(second_id, 600)

    identity.revoke_key(original_id)

    assert reason(identity, original) == "revoked"
    assert reason(identity, second) == "revoked"
    assert reason(identity, third) == "revoked"


# Strict numeric and constructor input validation regressions.

@pytest.mark.parametrize("bad_ttl", [True, False, 0, -1, float("nan"), float("inf"), "10", None])
def test_issue_key_rejects_invalid_ttl(identity, bad_ttl):
    with pytest.raises(ValueError):
        identity.issue_key("acme", "bot", SCOPES, bad_ttl)


@pytest.mark.parametrize("bad_ttl", [True, False, 0, -1, float("nan"), float("inf"), "10", None])
def test_rotate_key_rejects_invalid_ttl(identity, bad_ttl):
    key = identity.issue_key("acme", "bot", SCOPES, 60)
    with pytest.raises(ValueError):
        identity.rotate_key(key.split("_")[1], bad_ttl)


@pytest.mark.parametrize("bad_overlap", [True, False, -1, float("nan"), float("inf"), "1", None])
def test_rotate_key_rejects_invalid_overlap(identity, bad_overlap):
    key = identity.issue_key("acme", "bot", SCOPES, 60)
    with pytest.raises(ValueError):
        identity.rotate_key(key.split("_")[1], 60, bad_overlap)


def test_identity_service_rejects_non_callable_clock():
    with pytest.raises(ValueError):
        IdentityService(PEPPER, clock=42)


@pytest.mark.parametrize("bad_version", ["", "   ", None, 1])
def test_tenant_policy_rejects_invalid_version(bad_version):
    with pytest.raises(ValueError):
        TenantPolicy(
            bad_version,
            frozenset({("python", "3.12")}),
            Limits(**PLATFORM_CEILINGS),
        )


@pytest.mark.parametrize(
    "bad_runtimes",
    [
        {("python", "3.12")},
        [],
        frozenset({("python",)}),
        frozenset({("python", "")}),
        frozenset({("ruby", "3.3")}),
    ],
)
def test_tenant_policy_rejects_invalid_runtimes(bad_runtimes):
    with pytest.raises(ValueError):
        TenantPolicy("1", bad_runtimes, Limits(**PLATFORM_CEILINGS))


def test_tenant_policy_rejects_invalid_ceilings():
    with pytest.raises(ValueError):
        TenantPolicy("1", frozenset({("python", "3.12")}), object())


@pytest.mark.parametrize(
    "bad_ttl",
    [True, False, 0, -1, float("nan"), float("inf"), "30", None],
)
def test_policy_engine_rejects_invalid_decision_ttl(clock, bad_ttl):
    with pytest.raises(ValueError):
        PolicyEngine(KEY, clock, decision_ttl_seconds=bad_ttl)


def test_policy_engine_rejects_non_callable_clock():
    with pytest.raises(ValueError):
        PolicyEngine(KEY, clock=42)


def test_decision_verifier_rejects_non_callable_clock():
    with pytest.raises(ValueError):
        DecisionVerifier(KEY, clock=42)


@pytest.mark.parametrize("bad_tenant_id", ["", "   ", None, 42])
def test_set_policy_rejects_invalid_tenant_id(engine, bad_tenant_id):
    with pytest.raises(ValueError):
        engine.set_policy(bad_tenant_id, make_policy())


def test_set_policy_rejects_wrong_policy_type(engine):
    with pytest.raises(ValueError):
        engine.set_policy("acme", object())


@pytest.mark.parametrize(
    "overrides",
    [
        {"execution_id": ""},
        {"request_digest": ""},
        {"runtime": ""},
        {"runtime_version": ""},
        {"limits": None},
        {"egress": ["example.com"]},
        {"egress": (None,)},
    ],
)
def test_evaluate_rejects_malformed_input(engine, principal, overrides):
    engine.set_policy("acme", make_policy())
    with pytest.raises(ValueError):
        evaluate(engine, principal, **overrides)


def test_evaluate_rejects_non_principal(engine):
    engine.set_policy("acme", make_policy())
    with pytest.raises(ValueError):
        engine.evaluate(
            object(),
            execution_id="exec-1",
            request_digest="d" * 64,
            runtime="python",
            runtime_version="3.12",
            limits={},
        )
