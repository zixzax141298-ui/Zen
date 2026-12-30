import threading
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
    _mac,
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
    arguments = {
        "execution_id": "exec-1",
        "request_digest": "d" * 64,
        "runtime": "python",
        "runtime_version": "3.12",
        "limits": {},
    }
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
    arguments = {
        "execution_id": "exec-1",
        "tenant_id": "acme",
        "request_digest": "d" * 64,
    }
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
    except Exception as exc:  # noqa: BLE001 - capture worker failures for parent-thread assertions.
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
    with pytest.raises(TypeError):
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
    with pytest.raises(TypeError):
        PolicyEngine(KEY, clock=42)


def test_decision_verifier_rejects_non_callable_clock():
    with pytest.raises(TypeError):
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
        {"egress": ["example.com"]},
        {"egress": (None,)},
    ],
)
def test_evaluate_rejects_malformed_input(engine, principal, overrides):
    engine.set_policy("acme", make_policy())
    with pytest.raises(ValueError):
        evaluate(engine, principal, **overrides)


def test_evaluate_rejects_non_mapping_limits(engine, principal):
    engine.set_policy("acme", make_policy())
    with pytest.raises(TypeError):
        evaluate(engine, principal, limits=None)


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


# F-01: platform ceilings must be immutable at runtime.

def test_platform_ceilings_are_immutable():
    with pytest.raises(TypeError):
        PLATFORM_CEILINGS["timeout_seconds"] = 999


# F-02: clock values and computed expiry values must be finite.

@pytest.mark.parametrize(
    "bad_clock",
    [True, False, None, "1000", float("nan"), float("inf"), float("-inf")],
)
def test_identity_rejects_invalid_clock_before_issuing_key(bad_clock):
    service = IdentityService(PEPPER, clock=lambda: bad_clock)
    service.create_tenant("acme")
    service.create_agent("acme", "proj", "bot")

    with pytest.raises(ValueError):
        service.issue_key("acme", "bot", SCOPES, 60)

    assert service._keys == {}


def test_identity_rejects_overflowing_issue_expiry_without_state_change():
    service = IdentityService(PEPPER, clock=lambda: 1e308)
    service.create_tenant("acme")
    service.create_agent("acme", "proj", "bot")

    with pytest.raises(ValueError):
        service.issue_key("acme", "bot", SCOPES, 1e308)

    assert service._keys == {}


@pytest.mark.parametrize(
    "bad_clock",
    [True, None, "1000", float("nan"), float("inf"), float("-inf")],
)
def test_identity_rejects_invalid_clock_before_rotation(bad_clock, identity):
    key = identity.issue_key("acme", "bot", SCOPES, 600)
    key_id = key.split("_")[1]
    original = identity._keys[key_id]
    identity._clock = lambda: bad_clock

    with pytest.raises(ValueError):
        identity.rotate_key(key_id, 600)

    assert len(identity._keys) == 1
    assert identity._keys[key_id] == original


def test_identity_rejects_overflowing_rotation_expiry_without_state_change(identity):
    key = identity.issue_key("acme", "bot", SCOPES, 600)
    key_id = key.split("_")[1]
    original = identity._keys[key_id]
    identity._clock = lambda: 1e308

    with pytest.raises(ValueError):
        identity.rotate_key(key_id, 1e308)

    assert len(identity._keys) == 1
    assert identity._keys[key_id] == original


@pytest.mark.parametrize(
    "bad_clock",
    [True, None, "1000", float("nan"), float("inf"), float("-inf")],
)
def test_identity_authentication_rejects_invalid_clock(bad_clock, identity):
    key = identity.issue_key("acme", "bot", SCOPES, 600)
    identity._clock = lambda: bad_clock

    with pytest.raises(AuthenticationError) as caught:
        identity.authenticate(key)

    assert caught.value.reason == "invalid clock"


@pytest.mark.parametrize(
    "bad_clock",
    [True, None, "1000", float("nan"), float("inf"), float("-inf")],
)
def test_policy_engine_rejects_invalid_clock_before_decision(
    bad_clock, engine, principal
):
    engine.set_policy("acme", make_policy())
    engine._clock = lambda: bad_clock

    with pytest.raises(ValueError):
        evaluate(engine, principal)


def test_policy_engine_rejects_overflowing_decision_expiry(principal, clock):
    engine = PolicyEngine(
        KEY, clock=lambda: 1e308, decision_ttl_seconds=1e308
    )
    engine.set_policy("acme", make_policy())

    with pytest.raises(ValueError):
        evaluate(engine, principal)


@pytest.mark.parametrize(
    "bad_clock",
    [True, None, "1000", float("nan"), float("inf"), float("-inf")],
)
def test_decision_verifier_rejects_invalid_clock(
    bad_clock, engine, principal
):
    engine.set_policy("acme", make_policy())
    decision = evaluate(engine, principal)
    verifier = DecisionVerifier(KEY, clock=lambda: bad_clock)

    with pytest.raises(InvalidDecision):
        verify(verifier, decision)


# F-03: policy digest and decision digest have separate contracts.

def test_policy_digest_excludes_request_specific_decision_fields(
    engine, principal
):
    engine.set_policy("acme", make_policy())
    first = evaluate(engine, principal)
    second = evaluate(
        engine,
        principal,
        execution_id="exec-2",
        request_digest="e" * 64,
    )

    assert first.policy_digest == second.policy_digest
    assert first.decision_digest != second.decision_digest


def test_policy_digest_changes_when_effective_policy_changes(
    engine, principal
):
    engine.set_policy("acme", make_policy())
    decision = evaluate(engine, principal)

    assert replace(
        decision, policy_version="2"
    ).policy_digest != decision.policy_digest

    assert replace(
        decision, runtime_version="3.13"
    ).policy_digest != decision.policy_digest

    assert replace(
        decision,
        limits=replace(decision.limits, timeout_seconds=6),
    ).policy_digest != decision.policy_digest

    assert replace(
        decision, tenant_id="other"
    ).policy_digest != decision.policy_digest


def test_policy_digest_covers_allowed_runtimes_and_tenant_ceilings(
    engine, principal
):
    engine.set_policy("acme", make_policy())
    decision = evaluate(engine, principal)

    changed_runtimes = replace(
        decision,
        allowed_runtimes=frozenset(
            set(decision.allowed_runtimes) | {("python", "3.13")}
        ),
    )
    assert changed_runtimes.policy_digest != decision.policy_digest

    changed_ceilings = replace(
        decision,
        policy_ceilings=replace(
            decision.policy_ceilings,
            timeout_seconds=4,
        ),
    )
    assert changed_ceilings.policy_digest != decision.policy_digest


def test_verifier_rejects_validly_signed_decision_above_tenant_ceiling(
    engine, principal
):
    engine.set_policy("acme", make_policy(timeout=5))
    decision = evaluate(engine, principal)

    forged = replace(
        decision,
        limits=replace(decision.limits, timeout_seconds=6),
    )
    object.__setattr__(forged, "mac", _mac(KEY, forged))

    verifier = DecisionVerifier(KEY)
    with pytest.raises(InvalidDecision):
        verifier.verify(
            forged,
            execution_id=forged.execution_id,
            tenant_id=forged.tenant_id,
            request_digest=forged.request_digest,
        )


def test_verifier_rejects_unsupported_runtime_in_policy(
    engine, principal
):
    engine.set_policy("acme", make_policy())
    decision = evaluate(engine, principal)

    unsupported = ("unsupported-runtime", "0")
    forged = replace(
        decision,
        allowed_runtimes=frozenset(
            set(decision.allowed_runtimes) | {unsupported}
        ),
    )
    object.__setattr__(forged, "mac", _mac(KEY, forged))

    verifier = DecisionVerifier(KEY)
    with pytest.raises(InvalidDecision):
        verifier.verify(
            forged,
            execution_id=forged.execution_id,
            tenant_id=forged.tenant_id,
            request_digest=forged.request_digest,
        )

# F-04/F-05: malformed Decision objects must fail closed with InvalidDecision.

_MISSING_DECISION_ATTRIBUTES = (
    "execution_id",
    "tenant_id",
    "project_id",
    "agent_id",
    "request_digest",
    "runtime",
    "runtime_version",
    "limits",
    "policy_version",
    "allowed_runtimes",
    "policy_ceilings",
    "expires_at",
    "mac",
)


@pytest.mark.parametrize("field", _MISSING_DECISION_ATTRIBUTES)
def test_verifier_rejects_decision_with_missing_attribute(
    engine, principal, clock, field
):
    engine.set_policy("acme", make_policy())
    decision = evaluate(engine, principal)
    object.__delattr__(decision, field)

    with pytest.raises(InvalidDecision):
        verify(DecisionVerifier(KEY, clock), decision)


@pytest.mark.parametrize(
    ("container", "field", "bad_value"),
    [
        ("limits", "timeout_seconds", "5"),
        ("limits", "max_memory_bytes", True),
        ("limits", "max_cpu_seconds", 0),
        ("limits", "max_output_bytes", PLATFORM_CEILINGS["max_output_bytes"] + 1),
        ("policy_ceilings", "timeout_seconds", "5"),
        ("policy_ceilings", "max_memory_bytes", False),
        ("policy_ceilings", "max_cpu_seconds", 0),
        (
            "policy_ceilings",
            "max_output_bytes",
            PLATFORM_CEILINGS["max_output_bytes"] + 1,
        ),
    ],
)
def test_verifier_rejects_malformed_nested_limits(
    engine, principal, clock, container, field, bad_value
):
    engine.set_policy("acme", make_policy())
    decision = evaluate(engine, principal)

    nested = getattr(decision, container)
    object.__setattr__(nested, field, bad_value)

    with pytest.raises(InvalidDecision):
        verify(DecisionVerifier(KEY, clock), decision)


def test_verifier_still_accepts_valid_decision_after_hardening(
    engine, principal, clock
):
    engine.set_policy("acme", make_policy())
    decision = evaluate(engine, principal)

    verified = verify(DecisionVerifier(KEY, clock), decision)

    assert verified is decision
