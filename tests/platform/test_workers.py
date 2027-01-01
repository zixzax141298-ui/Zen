import pytest

from zen_platform.workers import WorkerAuthenticationError, WorkerRegistry

CONTROLS = frozenset({"cpu_quota", "memory_limit", "pid_limit", "verified_cleanup"})


class Clock:
    def __init__(self, value=1000.0):
        self.value = value

    def __call__(self):
        return self.value


@pytest.fixture
def setup():
    clock = Clock()
    registry = WorkerRegistry(b"w" * 32, clock=clock)
    credential = registry.enroll_worker("tenant-a", "worker-a", 600)
    return registry, credential, clock


def publish(registry, credential):
    return registry.publish_capability_report(
        credential,
        runtimes=(("python", "3.12"),),
        cpu_millicores=4000,
        memory_bytes=8 * 1024**3,
        reported_controls=CONTROLS,
    )


def test_enrollment_returns_credential_and_rejects_duplicate(setup):
    registry, credential, _clock = setup
    assert credential.startswith("zw_")
    with pytest.raises(ValueError, match="already exists"):
        registry.enroll_worker("tenant-a", "worker-a")


def test_credentials_are_tenant_and_worker_scoped(setup):
    registry, credential, _clock = setup
    registry.heartbeat(credential)
    with pytest.raises(WorkerAuthenticationError):
        registry.heartbeat("zw_0000000000000000_" + "A" * 43)
    assert (
        registry.eligible_workers(
            "tenant-b",
            runtime="python",
            runtime_version="3.12",
            required_controls=CONTROLS,
            cpu_millicores=1000,
            memory_bytes=1024,
        )
        == ()
    )


def test_worker_claims_are_not_promoted_to_verified_enforcement(setup):
    registry, credential, _clock = setup
    publish(registry, credential)
    candidates = registry.eligible_workers(
        "tenant-a",
        runtime="python",
        runtime_version="3.12",
        required_controls=CONTROLS,
        cpu_millicores=2000,
        memory_bytes=2 * 1024**3,
    )
    assert len(candidates) == 1
    assert candidates[0].assurance_status == "UNKNOWN"
    assert candidates[0].requires_host_probe is True
    assert candidates[0].reported_controls == CONTROLS


def test_missing_report_or_missing_control_is_not_eligible(setup):
    registry, credential, _clock = setup
    registry.heartbeat(credential)
    request = dict(
        runtime="python",
        runtime_version="3.12",
        required_controls=CONTROLS,
        cpu_millicores=1000,
        memory_bytes=1024,
    )
    assert registry.eligible_workers("tenant-a", **request) == ()
    registry.publish_capability_report(
        credential,
        runtimes=(("python", "3.12"),),
        cpu_millicores=4000,
        memory_bytes=8 * 1024**3,
        reported_controls=frozenset({"cpu_quota"}),
    )
    assert registry.eligible_workers("tenant-a", **request) == ()


def test_stale_report_is_not_eligible(setup):
    registry, credential, clock = setup
    publish(registry, credential)
    clock.value += 61
    assert (
        registry.eligible_workers(
            "tenant-a",
            runtime="python",
            runtime_version="3.12",
            required_controls=CONTROLS,
            cpu_millicores=1000,
            memory_bytes=1024,
        )
        == ()
    )


def test_revocation_invalidates_worker_and_advances_generation(setup):
    registry, credential, _clock = setup
    publish(registry, credential)
    before = registry.eligible_workers(
        "tenant-a",
        runtime="python",
        runtime_version="3.12",
        required_controls=CONTROLS,
        cpu_millicores=1000,
        memory_bytes=1024,
    )[0]
    registry.revoke_worker("tenant-a", "worker-a")
    assert (
        registry.eligible_workers(
            "tenant-a",
            runtime="python",
            runtime_version="3.12",
            required_controls=CONTROLS,
            cpu_millicores=1000,
            memory_bytes=1024,
        )
        == ()
    )
    with pytest.raises(WorkerAuthenticationError):
        registry.heartbeat(credential)
    assert before.generation == 1


def test_invalid_resource_and_report_inputs_are_rejected(setup):
    registry, credential, _clock = setup
    with pytest.raises(ValueError):
        registry.publish_capability_report(
            credential,
            runtimes=(("python", "3.12"),),
            cpu_millicores=True,
            memory_bytes=1024,
            reported_controls=CONTROLS,
        )
    with pytest.raises(ValueError):
        registry.eligible_workers(
            "tenant-a",
            runtime="python",
            runtime_version="3.12",
            required_controls=CONTROLS,
            cpu_millicores=1000,
            memory_bytes=1024,
            report_max_age_seconds=301,
        )


def test_credential_expiry_blocks_worker_operations(setup):
    registry, credential, clock = setup
    clock.value += 600
    with pytest.raises(WorkerAuthenticationError):
        registry.heartbeat(credential)
