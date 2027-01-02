"""Validation tests for the provider-neutral execution backend contract."""

from __future__ import annotations

from dataclasses import FrozenInstanceError

import pytest

from zen.sandbox.contracts import SandboxOutputCollector
from zen.sandbox.execution_backend import (
    EvidenceStatus,
    ExecutionBackend,
    ExecutionEvidence,
    ExecutionHandle,
    ExecutionObservation,
    ExecutionResourceSpec,
    ExecutionState,
    utc_timestamp,
)


def valid_resources() -> ExecutionResourceSpec:
    return ExecutionResourceSpec(
        cpu_millicores=500,
        memory_bytes=256 * 1024 * 1024,
        pids_limit=64,
        disk_bytes=1024 * 1024 * 1024,
        timeout_seconds=10,
    )


@pytest.mark.parametrize(
    ("field", "value"),
    [
        ("cpu_millicores", 0),
        ("cpu_millicores", True),
        ("memory_bytes", -1),
        ("pids_limit", 0),
        ("disk_bytes", 0),
        ("timeout_seconds", 0),
        ("timeout_seconds", float("inf")),
        ("timeout_seconds", float("nan")),
        ("timeout_seconds", True),
    ],
)
def test_resource_spec_rejects_invalid_limits(field, value):
    values = {
        "cpu_millicores": 500,
        "memory_bytes": 1024,
        "pids_limit": 64,
        "disk_bytes": 4096,
        "timeout_seconds": 5,
    }
    values[field] = value
    with pytest.raises(ValueError):
        ExecutionResourceSpec(**values)


def test_resource_spec_is_immutable_and_normalizes_timeout():
    spec = valid_resources()
    assert spec.timeout_seconds == 10.0
    with pytest.raises(FrozenInstanceError):
        spec.memory_bytes = 1


@pytest.mark.parametrize(
    ("backend_id", "sandbox_id", "instance_id"),
    [
        ("Firecracker", "zen-abc", "vm-1"),
        ("x", "zen-abc", "vm-1"),
        ("firecracker", "../escape", "vm-1"),
        ("firecracker", "zen-abc", ""),
        ("firecracker", "zen-abc", "bad\x00id"),
    ],
)
def test_handle_rejects_invalid_identity(backend_id, sandbox_id, instance_id):
    with pytest.raises(ValueError):
        ExecutionHandle(backend_id, sandbox_id, instance_id)


def test_handle_accepts_opaque_provider_identity():
    handle = ExecutionHandle("firecracker", "zen-abc_123", "fc-instance-opaque")
    assert handle.backend_id == "firecracker"
    assert handle.sandbox_id == "zen-abc_123"


def test_handle_rejects_control_characters_in_provider_identity():
    with pytest.raises(ValueError):
        ExecutionHandle("firecracker", "zen-abc", "instance\nforged")


def test_evidence_status_has_no_implicit_absent_success_state():
    assert {item.value for item in EvidenceStatus} == {
        "PROVEN",
        "FAILED",
        "UNKNOWN",
    }


def test_evidence_requires_explicit_status_and_attribution():
    with pytest.raises(ValueError):
        ExecutionEvidence(
            control="termination",
            status="PROVEN",  # enum required; strings are not silently trusted
            source="firecracker",
            detail="guest stopped",
            observed_at=utc_timestamp(),
        )
    evidence = ExecutionEvidence(
        control="termination",
        status=EvidenceStatus.UNKNOWN,
        source="jailer/process-observer",
        detail="process state could not be read",
        observed_at=utc_timestamp(),
    )
    assert evidence.status is EvidenceStatus.UNKNOWN


def test_evidence_rejects_control_characters_in_source_and_control():
    with pytest.raises(ValueError):
        ExecutionEvidence(
            control="termination\nforged",
            status=EvidenceStatus.UNKNOWN,
            source="provider-state",
            detail="unverified",
            observed_at=utc_timestamp(),
        )
    with pytest.raises(ValueError):
        ExecutionEvidence(
            control="termination",
            status=EvidenceStatus.UNKNOWN,
            source="provider\nforged",
            detail="unverified",
            observed_at=utc_timestamp(),
        )


def test_evidence_rejects_line_breaks_in_detail():
    with pytest.raises(ValueError):
        ExecutionEvidence(
            control="termination",
            status=EvidenceStatus.UNKNOWN,
            source="provider-state",
            detail="first line\nsecond line",
            observed_at=utc_timestamp(),
        )


def test_evidence_rejects_timestamp_without_timezone():
    with pytest.raises(ValueError):
        ExecutionEvidence(
            control="termination",
            status=EvidenceStatus.UNKNOWN,
            source="provider-state",
            detail="unverified",
            observed_at="2027-01-02T12:00:00",
        )


def test_observation_requires_typed_handle_state_and_evidence():
    handle = ExecutionHandle("gvisor", "zen-test", "runsc-id")
    evidence = ExecutionEvidence(
        control="cleanup",
        status=EvidenceStatus.UNKNOWN,
        source="runsc-state",
        detail="not observed",
        observed_at=utc_timestamp(),
    )
    observation = ExecutionObservation(
        handle=handle,
        state=ExecutionState.UNKNOWN,
        observed_at=utc_timestamp(),
        evidence=(evidence,),
    )
    assert observation.state is ExecutionState.UNKNOWN
    with pytest.raises(ValueError):
        ExecutionObservation(
            handle=handle,
            state="STOPPED",
            observed_at=utc_timestamp(),
        )


def test_protocol_is_runtime_checkable_without_claiming_implementation():
    class IncompleteBackend:
        backend_id = "gvisor"

    assert not isinstance(IncompleteBackend(), ExecutionBackend)


def test_output_collector_remains_existing_shared_contract():
    collector = SandboxOutputCollector(16)
    collector.write_stdout(b"vm-contract")
    assert collector.stdout == b"vm-contract"
