from __future__ import annotations

import subprocess
from pathlib import Path

import pytest

from zen.sandbox.byoc_capabilities import CapabilityStatus, StorageHostCapabilities
from zen.sandbox.contracts import (
    SandboxExecutionError,
    SandboxOutputCollector,
    SandboxUnavailableError,
)
from zen.sandbox.execution_backend import (
    ExecutionCreateSpec,
    ExecutionResourceSpec,
    ExecutionState,
    GuestExecutionRequest,
)
from zen.sandbox.gvisor_execution_backend import (
    GVisorExecutionBackend,
    WorkspaceQuotaEvidence,
)
from zen.sandbox.image_resolver import ResolvedImage
from zen.sandbox.network_policy import NetworkDestination, NetworkPolicy
from zen.sandbox.runsc_no_root import RunscNoRootInterrupted, RunscObjectState
from zen.sandbox.workspace import WorkspaceManager


_DIGEST = "sha256:" + "a" * 64


class FakeImages:
    def __init__(self, rootfs: Path) -> None:
        self.rootfs = rootfs

    def resolve(self, image_reference: str) -> ResolvedImage:
        assert image_reference == "python:3.12-slim"
        return ResolvedImage(image_reference, _DIGEST, self.rootfs)


class FakeQuota:
    def __init__(self) -> None:
        self.calls: list[tuple[Path, int]] = []

    def apply_and_verify(self, workspace_path: Path, quota_bytes: int):
        self.calls.append((workspace_path, quota_bytes))
        return WorkspaceQuotaEvidence(
            requested_bytes=quota_bytes,
            enforced_bytes=quota_bytes,
            source="fake-filesystem-project-quota-readback",
            verified=True,
        )


class FakeRunsc:
    def __init__(self) -> None:
        self.states: dict[str, str] = {}
        self.calls: list[tuple[str, str]] = []

    @staticmethod
    def validate_network_policy(policy: NetworkPolicy) -> None:
        if type(policy) is not NetworkPolicy or policy.destinations:
            raise ValueError("egress allowlists unsupported")

    def state(self, object_id: str) -> RunscObjectState:
        state = self.states.get(object_id)
        if state is None:
            return RunscObjectState(object_id, None, True, "absent")
        return RunscObjectState(object_id, state, False, "observed")

    def create_sandbox(self, sandbox_id: str, bundle_dir: Path) -> None:
        self.calls.append(("create-sandbox", sandbox_id))
        self.states[sandbox_id] = "created"

    def create_container(self, container_id: str, bundle_dir: Path) -> None:
        self.calls.append(("create-workload", container_id))
        self.states[container_id] = "created"

    def start_sandbox(self, sandbox_id: str) -> None:
        self.calls.append(("start-sandbox", sandbox_id))
        self.states[sandbox_id] = "running"

    def start_container(self, container_id: str) -> None:
        self.calls.append(("start-workload", container_id))
        self.states[container_id] = "running"

    def execute(self, container_id, request, output, *, timeout_seconds):
        self.calls.append(("exec", container_id))
        output.write_stdout(b"hello")
        output.write_stderr(b"warning")
        return subprocess.CompletedProcess([], 7, b"hello", b"warning")

    def stop_container(self, container_id: str) -> bool:
        self.calls.append(("graceful-stop-workload", container_id))
        self.states.pop(container_id, None)
        return True

    def terminate_container(self, container_id: str) -> bool:
        self.calls.append(("force-kill-workload", container_id))
        self.states.pop(container_id, None)
        return True

    def delete_sandbox(self, sandbox_id: str, *, workload_container_id: str) -> bool:
        self.calls.append(("delete-sandbox", sandbox_id))
        if workload_container_id in self.states:
            return False
        self.states.pop(sandbox_id, None)
        return True


def _backend(tmp_path: Path, *, quota=None, runsc=None, host_probe=None):
    rootfs = tmp_path / "images" / "python" / "rootfs"
    executable = rootfs / "usr" / "bin" / "sleep"
    executable.parent.mkdir(parents=True)
    executable.write_bytes(b"fixture")
    executable.chmod(0o755)
    workspace_manager = WorkspaceManager(tmp_path / "workspaces")
    workspace_manager.create("zen-workspace-01")
    client = runsc or FakeRunsc()
    backend = GVisorExecutionBackend(
        image_resolver=FakeImages(rootfs.resolve()),
        workspace_manager=workspace_manager,
        runsc_client=client,
        bundle_root=tmp_path / "bundles",
        quota_provider=quota or FakeQuota(),
        host_capability_probe=host_probe,
    )
    return backend, client


def _spec(policy=None):
    return ExecutionCreateSpec(
        sandbox_id="zen-test-01",
        resources=ExecutionResourceSpec(
            cpu_millicores=500,
            memory_bytes=256 * 1024 * 1024,
            pids_limit=64,
            disk_bytes=64 * 1024 * 1024,
            timeout_seconds=12,
        ),
        network_policy=policy or NetworkPolicy(),
        workspace_id="zen-workspace-01",
    )


def test_probe_reports_discovery_without_claiming_enforcement(
    tmp_path: Path,
) -> None:
    backend, _ = _backend(tmp_path)

    report = backend.probe(_spec().resources, NetworkPolicy())

    assert report.enforced_controls == frozenset()
    assert "BYOC read-only discovery" in report.evidence
    assert "network_namespace_creation=UNKNOWN" in report.evidence


def test_adapter_full_lifecycle_and_bounded_streaming(tmp_path: Path) -> None:
    backend, runsc = _backend(tmp_path)
    handle = backend.create(_spec())

    assert handle.instance_id == "zen-w-test-01"
    assert backend.start(handle).state is ExecutionState.RUNNING
    output = SandboxOutputCollector(1024)
    result = backend.execute(
        handle,
        GuestExecutionRequest(argv=("python", "-c", "print('hello')")),
        output,
    )
    assert result.exit_code == 7
    assert result.stdout == b""
    assert output.stdout == b"hello"
    assert output.stderr == b"warning"
    assert backend.inspect(handle).state is ExecutionState.RUNNING
    assert backend.stop(handle).state is ExecutionState.STOPPED
    assert backend.inspect(handle).state is ExecutionState.ABSENT
    assert backend.delete(handle).state is ExecutionState.ABSENT
    assert not (tmp_path / "bundles" / "zen-test-01").exists()
    assert [name for name, _ in runsc.calls] == [
        "create-sandbox",
        "create-workload",
        "start-sandbox",
        "start-workload",
        "exec",
        "graceful-stop-workload",
        "delete-sandbox",
        "force-kill-workload",
        "delete-sandbox",
    ]


def test_adapter_requires_verified_aggregate_filesystem_quota(tmp_path: Path) -> None:
    class BadQuota:
        def apply_and_verify(self, workspace_path: Path, quota_bytes: int):
            return WorkspaceQuotaEvidence(
                requested_bytes=quota_bytes,
                enforced_bytes=quota_bytes * 2,
                source="untrusted-readback",
                verified=True,
            )

    backend, runsc = _backend(tmp_path, quota=BadQuota())
    with pytest.raises(SandboxUnavailableError, match="read-back"):
        backend.create(_spec())
    assert runsc.calls == []


def test_adapter_rejects_filesystem_that_disables_project_quota(
    tmp_path: Path,
) -> None:
    class UnsupportedFilesystemProbe:
        def inspect_storage(self, workspace_path: Path) -> StorageHostCapabilities:
            return StorageHostCapabilities(
                path=workspace_path,
                mountpoint=workspace_path.parent,
                filesystem="ext4",
                mount_options=frozenset({"noquota"}),
                project_quota=CapabilityStatus.UNSUPPORTED,
                source="test-mountinfo",
            )

    quota = FakeQuota()
    backend, runsc = _backend(
        tmp_path,
        quota=quota,
        host_probe=UnsupportedFilesystemProbe(),
    )

    with pytest.raises(SandboxUnavailableError, match="disables project quota"):
        backend.create(_spec())

    assert quota.calls == []
    assert runsc.calls == []


def test_adapter_fails_closed_without_quota_provider(tmp_path: Path) -> None:
    rootfs = tmp_path / "rootfs"
    executable = rootfs / "usr" / "bin" / "sleep"
    executable.parent.mkdir(parents=True)
    executable.write_bytes(b"fixture")
    executable.chmod(0o755)
    manager = WorkspaceManager(tmp_path / "workspaces")
    manager.create("zen-workspace-01")
    runsc = FakeRunsc()
    backend = GVisorExecutionBackend(
        image_resolver=FakeImages(rootfs.resolve()),
        workspace_manager=manager,
        runsc_client=runsc,
        bundle_root=tmp_path / "bundles",
    )
    with pytest.raises(SandboxUnavailableError, match="quota provider"):
        backend.create(_spec())
    assert runsc.calls == []


def test_adapter_rejects_allowlist_before_creating_runtime_objects(
    tmp_path: Path,
) -> None:
    backend, runsc = _backend(tmp_path)
    policy = NetworkPolicy(destinations=(NetworkDestination("example.com", 443),))
    with pytest.raises(SandboxUnavailableError, match="deny-all"):
        backend.create(_spec(policy))
    assert runsc.calls == []


def test_inspect_reports_stopped_when_workload_is_absent(
    tmp_path: Path,
) -> None:
    backend, runsc = _backend(tmp_path)
    handle = backend.create(_spec())
    backend.start(handle)
    runsc.states.pop(handle.instance_id)

    observation = backend.inspect(handle)

    assert observation.state is ExecutionState.STOPPED
    assert observation.evidence[0].status.value == "PROVEN"


def test_adapter_rolls_back_partial_start_failure(tmp_path: Path) -> None:
    class StartFailureRunsc(FakeRunsc):
        def start_container(self, container_id: str) -> None:
            self.calls.append(("start-workload-failed", container_id))
            raise RuntimeError("injected workload start failure")

    backend, runsc = _backend(tmp_path, runsc=StartFailureRunsc())
    handle = backend.create(_spec())

    observation = backend.start(handle)

    assert observation.state is ExecutionState.STOPPED
    assert observation.evidence[0].status.value == "PROVEN"
    assert runsc.states == {}
    assert [name for name, _ in runsc.calls][-3:] == [
        "start-workload-failed",
        "force-kill-workload",
        "delete-sandbox",
    ]


def test_adapter_preserves_verified_timeout_result(tmp_path: Path) -> None:
    class TimedOutRunsc(FakeRunsc):
        def execute(self, container_id, request, output, *, timeout_seconds):
            self.calls.append(("exec-timeout", container_id))
            raise RunscNoRootInterrupted(
                stop_verified=True,
                timed_out=True,
            )

    backend, _ = _backend(tmp_path, runsc=TimedOutRunsc())
    handle = backend.create(_spec())
    backend.start(handle)

    result = backend.execute(
        handle,
        GuestExecutionRequest(argv=("/bin/sleep", "60")),
        SandboxOutputCollector(1024),
    )

    assert result.exit_code == -1
    assert result.timed_out is True
    assert result.stop_verified is True
    assert "runsc stop_verified=True" in result.evidence_lines


def test_adapter_rejects_output_overflow_after_verified_cleanup(
    tmp_path: Path,
) -> None:
    class OutputLimitedRunsc(FakeRunsc):
        def execute(self, container_id, request, output, *, timeout_seconds):
            self.calls.append(("exec-output-limit", container_id))
            raise RunscNoRootInterrupted(
                stop_verified=True,
                output_exceeded=True,
            )

    backend, _ = _backend(tmp_path, runsc=OutputLimitedRunsc())
    handle = backend.create(_spec())
    backend.start(handle)

    with pytest.raises(SandboxExecutionError, match="output exceeded"):
        backend.execute(
            handle,
            GuestExecutionRequest(argv=("/bin/cat",)),
            SandboxOutputCollector(1024),
        )


def test_adapter_preserves_unknown_cleanup_state(tmp_path: Path) -> None:
    class UnknownCleanup(FakeRunsc):
        def stop_container(self, container_id: str) -> bool:
            self.calls.append(("graceful-stop-workload", container_id))
            return False

        def terminate_container(self, container_id: str) -> bool:
            self.calls.append(("force-kill-workload", container_id))
            return False

    backend, _ = _backend(tmp_path, runsc=UnknownCleanup())
    handle = backend.create(_spec())
    backend.start(handle)
    observation = backend.stop(handle)
    assert observation.state is ExecutionState.UNKNOWN
    assert observation.evidence[0].status.value == "UNKNOWN"
