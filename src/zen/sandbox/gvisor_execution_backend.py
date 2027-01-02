"""Concrete fail-closed adapter for persistent gVisor no-root execution.

This adapter deliberately supports deny-all networking only. Aggregate workspace
disk capacity is accepted only through an injected filesystem quota provider
that applies a host filesystem limit and independently reads it back.
"""

from __future__ import annotations

import shutil
import stat
from dataclasses import dataclass
from pathlib import Path
from typing import Protocol

from .contracts import (
    CapabilityReport,
    SandboxExecutionError,
    SandboxOutputCollector,
    SandboxResult,
    SandboxUnavailableError,
)
from .execution_backend import (
    ExecutionBackend,
    ExecutionCreateSpec,
    ExecutionEvidence,
    ExecutionHandle,
    ExecutionObservation,
    ExecutionResourceSpec,
    ExecutionState,
    GuestExecutionRequest,
    EvidenceStatus,
    utc_timestamp,
)
from .image_resolver import ImageResolver
from .byoc_capabilities import CapabilityStatus, LinuxBYOCCapabilityProbe
from .oci_lifecycle_bundle import (
    build_no_root_sandbox_config,
    build_workload_container_config,
    write_lifecycle_bundle,
)
from .runsc_no_root import (
    RunscNoRootClient,
    RunscNoRootError,
    RunscNoRootInterrupted,
)
from .network_policy import NetworkPolicy
from .workspace import WorkspaceManager


@dataclass(frozen=True, slots=True)
class WorkspaceQuotaEvidence:
    """Independent filesystem quota read-back for one workspace."""

    requested_bytes: int
    enforced_bytes: int
    source: str
    verified: bool

    def __post_init__(self) -> None:
        if type(self.requested_bytes) is not int or self.requested_bytes <= 0:
            raise ValueError("requested_bytes must be positive")
        if type(self.enforced_bytes) is not int or self.enforced_bytes < 0:
            raise ValueError("enforced_bytes must be non-negative")
        if (
            type(self.source) is not str
            or not self.source.strip()
            or len(self.source) > 128
            or any(ord(char) < 32 or ord(char) == 127 for char in self.source)
        ):
            raise ValueError("quota evidence source is invalid")
        if type(self.verified) is not bool:
            raise ValueError("verified must be a boolean")


class WorkspaceQuotaProvider(Protocol):
    """Host filesystem quota adapter; a stat-only implementation is invalid."""

    def apply_and_verify(
        self, workspace_path: Path, quota_bytes: int
    ) -> WorkspaceQuotaEvidence:
        """Apply a filesystem-enforced limit and independently read it back."""
        ...


class GVisorExecutionBackend(ExecutionBackend):
    """ExecutionBackend implementation over the no-root runsc client.

    The bundle root and workspace root must be service-owned. No caller-provided
    host path is accepted. The quota provider is mandatory because OCI bind
    mounts and per-file checks do not enforce aggregate disk capacity.
    """

    backend_id = "gvisor"

    def __init__(
        self,
        *,
        image_resolver: ImageResolver,
        workspace_manager: WorkspaceManager,
        runsc_client: RunscNoRootClient,
        bundle_root: str | Path,
        quota_provider: WorkspaceQuotaProvider | None = None,
        host_capability_probe: LinuxBYOCCapabilityProbe | None = None,
    ) -> None:
        self._images = image_resolver
        self._workspaces = workspace_manager
        self._runsc = runsc_client
        self._quota = quota_provider
        self._host_probe = host_capability_probe or LinuxBYOCCapabilityProbe()
        self._timeouts: dict[str, float] = {}
        raw_root = Path(bundle_root).expanduser()
        try:
            raw_root.mkdir(mode=0o700, parents=True, exist_ok=True)
            info = raw_root.lstat()
            if stat.S_ISLNK(info.st_mode) or not stat.S_ISDIR(info.st_mode):
                raise ValueError("bundle root must be a real directory")
            self._bundle_root = raw_root.resolve(strict=True)
        except (OSError, RuntimeError) as exc:
            raise ValueError("bundle root is unavailable") from exc

    @staticmethod
    def _workload_id(sandbox_id: str) -> str:
        suffix = sandbox_id.removeprefix("zen-")
        value = f"zen-w-{suffix}"
        if len(value) > 63:
            raise ValueError("sandbox identifier is too long for workload identity")
        return value

    def _paths(self, sandbox_id: str) -> tuple[Path, Path, Path]:
        root = self._bundle_root / sandbox_id
        sandbox_bundle = root / "sandbox"
        workload_bundle = root / "workload"
        return root, sandbox_bundle, workload_bundle

    def _handle(self, handle: ExecutionHandle) -> str:
        if type(handle) is not ExecutionHandle or handle.backend_id != self.backend_id:
            raise ValueError("execution handle belongs to another backend")
        expected = self._workload_id(handle.sandbox_id)
        if handle.instance_id != expected:
            raise ValueError("execution handle instance identity is invalid")
        return expected

    @staticmethod
    def _observation(
        handle: ExecutionHandle,
        state: ExecutionState,
        control: str,
        status: EvidenceStatus,
        source: str,
        detail: str,
    ) -> ExecutionObservation:
        evidence = ExecutionEvidence(
            control=control,
            status=status,
            source=source,
            detail=detail[:2048],
            observed_at=utc_timestamp(),
        )
        return ExecutionObservation(
            handle=handle,
            state=state,
            observed_at=utc_timestamp(),
            evidence=(evidence,),
        )

    def probe(
        self,
        resources: ExecutionResourceSpec,
        network_policy: NetworkPolicy,
    ) -> CapabilityReport:
        if type(resources) is not ExecutionResourceSpec:
            raise TypeError("resources must be an ExecutionResourceSpec")
        try:
            self._runsc.validate_network_policy(network_policy)
        except (RunscNoRootError, TypeError, ValueError) as exc:
            raise SandboxUnavailableError(
                "gVisor adapter currently supports deny-all networking only"
            ) from exc
        try:
            network = self._host_probe.inspect_network()
            network_summary = (
                f"network_namespace_creation={network.network_namespace_creation.value}; "
                f"cap_net_admin={network.cap_net_admin.value}; "
                f"nft_binary={'present' if network.nft_binary else 'not_found'}"
            )
        except Exception:
            network_summary = "network_capability_discovery=UNKNOWN"
        return CapabilityReport(
            enforced_controls=frozenset(),
            evidence=(
                "runsc client is configured; host resource, workspace quota, "
                "and process-isolation acceptance have not been independently "
                "proven by this probe; BYOC read-only discovery: " + network_summary
            ),
        )

    def create(self, spec: ExecutionCreateSpec) -> ExecutionHandle:
        if type(spec) is not ExecutionCreateSpec:
            raise TypeError("spec must be an ExecutionCreateSpec")
        try:
            self._runsc.validate_network_policy(spec.network_policy)
        except (RunscNoRootError, TypeError, ValueError) as exc:
            raise SandboxUnavailableError(
                "non-empty egress allowlists are not supported; deny-all only"
            ) from exc
        if self._quota is None:
            raise SandboxUnavailableError(
                "filesystem aggregate disk quota provider is required"
            )

        image = self._images.resolve(spec.image)
        workspace = self._workspaces.resolve(spec.workspace_id)
        try:
            storage_capability = self._host_probe.inspect_storage(workspace)
        except Exception as exc:
            raise SandboxUnavailableError(
                "BYOC workspace filesystem capabilities could not be inspected"
            ) from exc
        if storage_capability.project_quota is CapabilityStatus.UNSUPPORTED:
            raise SandboxUnavailableError(
                "BYOC workspace filesystem explicitly disables project quota"
            )
        try:
            quota = self._quota.apply_and_verify(workspace, spec.resources.disk_bytes)
        except Exception as exc:
            raise SandboxUnavailableError(
                "workspace filesystem quota could not be applied and verified"
            ) from exc
        if (
            type(quota) is not WorkspaceQuotaEvidence
            or quota.verified is not True
            or quota.requested_bytes != spec.resources.disk_bytes
            or quota.enforced_bytes <= 0
            or quota.enforced_bytes > spec.resources.disk_bytes
        ):
            raise SandboxUnavailableError(
                "workspace filesystem quota read-back does not match request"
            )

        workload_id = self._workload_id(spec.sandbox_id)
        root, sandbox_bundle, workload_bundle = self._paths(spec.sandbox_id)
        # Never adopt or clean up a pre-existing provider identity. A stale
        # object must be reconciled by a separate recovery workflow.
        for object_id in (spec.sandbox_id, workload_id):
            state = self._runsc.state(object_id)
            if not state.absent:
                raise SandboxUnavailableError(
                    "runsc identity already exists or its state is unknown"
                )
        if root.exists() or root.is_symlink():
            raise SandboxUnavailableError(
                "OCI bundle identity already exists; refusing reuse"
            )
        try:
            root.mkdir(mode=0o700)
            sandbox_bundle.mkdir(mode=0o700)
            workload_bundle.mkdir(mode=0o700)
            write_lifecycle_bundle(
                sandbox_bundle, build_no_root_sandbox_config(spec.sandbox_id)
            )
            workload_config = build_workload_container_config(
                sandbox_id=spec.sandbox_id,
                image=image,
                workspace_path=workspace,
                resources=spec.resources,
                guest_workspace_path=spec.guest_workspace_path,
            )
            write_lifecycle_bundle(workload_bundle, workload_config)
            self._runsc.create_sandbox(spec.sandbox_id, sandbox_bundle)
            self._runsc.create_container(workload_id, workload_bundle)
        except Exception as exc:
            # Best-effort rollback is accepted only after runsc independently
            # reports both objects absent. Otherwise retain bundles for recovery.
            workload_absent = self._runsc.terminate_container(workload_id)
            sandbox_absent = (
                self._runsc.delete_sandbox(
                    spec.sandbox_id, workload_container_id=workload_id
                )
                if workload_absent
                else False
            )
            if workload_absent and sandbox_absent:
                self._remove_bundle_root(root)
            raise SandboxUnavailableError(
                "gVisor create failed; cleanup "
                + ("verified" if workload_absent and sandbox_absent else "unknown")
            ) from exc

        self._timeouts[spec.sandbox_id] = spec.resources.timeout_seconds
        return ExecutionHandle(
            backend_id=self.backend_id,
            sandbox_id=spec.sandbox_id,
            instance_id=workload_id,
        )

    def start(self, handle: ExecutionHandle) -> ExecutionObservation:
        workload_id = self._handle(handle)
        try:
            self._runsc.start_sandbox(handle.sandbox_id)
            self._runsc.start_container(workload_id)
            observed = self._runsc.state(workload_id)
        except Exception as exc:
            cleanup = self._terminate(handle, graceful=False)
            cleanup_status = cleanup.evidence[0].status
            return self._observation(
                handle,
                cleanup.state,
                "start",
                cleanup_status,
                "runsc-state",
                "start failed: "
                + type(exc).__name__
                + "; rollback: "
                + cleanup.evidence[0].detail,
            )
        if observed.running:
            return self._observation(
                handle,
                ExecutionState.RUNNING,
                "start",
                EvidenceStatus.PROVEN,
                "runsc-state",
                "workload state=running",
            )
        return self._observation(
            handle,
            ExecutionState.UNKNOWN,
            "start",
            EvidenceStatus.UNKNOWN,
            "runsc-state",
            observed.detail or f"workload status={observed.status}",
        )

    def execute(
        self,
        handle: ExecutionHandle,
        request: GuestExecutionRequest,
        output: SandboxOutputCollector,
    ) -> SandboxResult:
        workload_id = self._handle(handle)
        if type(request) is not GuestExecutionRequest:
            raise TypeError("request must be a GuestExecutionRequest")
        if not isinstance(output, SandboxOutputCollector):
            raise TypeError("output must be a SandboxOutputCollector")
        observed = self._runsc.state(workload_id)
        if not observed.running:
            raise SandboxUnavailableError("workload is not observed running")
        timeout_seconds = self._timeouts.get(handle.sandbox_id)
        if timeout_seconds is None:
            raise SandboxUnavailableError(
                "execution timeout metadata is unavailable; refusing execution"
            )
        try:
            result = self._runsc.execute(
                workload_id,
                request,
                output,
                timeout_seconds=timeout_seconds,
            )
        except RunscNoRootInterrupted as exc:
            if exc.output_exceeded:
                raise SandboxExecutionError(
                    "gVisor workload output exceeded its configured bound"
                ) from exc
            if not exc.timed_out:
                raise SandboxUnavailableError(
                    "gVisor exec was interrupted; workload termination was verified"
                ) from exc
            return SandboxResult(
                exit_code=-1,
                stdout=b"",
                stderr=b"",
                timed_out=exc.timed_out,
                stop_verified=exc.stop_verified,
                evidence_lines=(
                    f"runsc workload={workload_id}",
                    "runsc exec interrupted",
                    f"runsc timed_out={exc.timed_out}",
                    f"runsc stop_verified={exc.stop_verified}",
                    "stdout/stderr streamed through bounded SandboxOutputCollector",
                ),
            )
        except Exception as exc:
            raise SandboxUnavailableError("gVisor workload execution failed") from exc
        return SandboxResult(
            exit_code=result.returncode,
            stdout=b"",
            stderr=b"",
            timed_out=False,
            stop_verified=False,
            evidence_lines=(
                f"runsc workload={workload_id}",
                f"runsc exit_code={result.returncode}",
                "stdout/stderr streamed through bounded SandboxOutputCollector",
            ),
        )

    def inspect(self, handle: ExecutionHandle) -> ExecutionObservation:
        workload_id = self._handle(handle)
        workload = self._runsc.state(workload_id)
        if workload.running:
            return self._observation(
                handle,
                ExecutionState.RUNNING,
                "lifecycle",
                EvidenceStatus.PROVEN,
                "runsc-state",
                "workload state=running",
            )
        if workload.status in {"created", "stopped"}:
            return self._observation(
                handle,
                ExecutionState.CREATED
                if workload.status == "created"
                else ExecutionState.STOPPED,
                "lifecycle",
                EvidenceStatus.PROVEN,
                "runsc-state",
                f"workload state={workload.status}",
            )
        if workload.absent:
            sandbox = self._runsc.state(handle.sandbox_id)
            if sandbox.absent:
                return self._observation(
                    handle,
                    ExecutionState.ABSENT,
                    "lifecycle",
                    EvidenceStatus.PROVEN,
                    "runsc-state",
                    "workload and sandbox are independently observed absent",
                )
            if sandbox.status in {"running", "stopped"}:
                return self._observation(
                    handle,
                    ExecutionState.STOPPED,
                    "lifecycle",
                    EvidenceStatus.PROVEN,
                    "runsc-state",
                    "workload is absent; remaining no-root sandbox state="
                    + sandbox.status,
                )
        return self._observation(
            handle,
            ExecutionState.UNKNOWN,
            "lifecycle",
            EvidenceStatus.UNKNOWN,
            "runsc-state",
            workload.detail or "workload state could not be established",
        )

    def _terminate(
        self, handle: ExecutionHandle, *, graceful: bool
    ) -> ExecutionObservation:
        workload_id = self._handle(handle)
        if graceful:
            workload_absent = self._runsc.stop_container(workload_id)
        else:
            workload_absent = self._runsc.terminate_container(workload_id)
        sandbox_absent = (
            self._runsc.delete_sandbox(
                handle.sandbox_id, workload_container_id=workload_id
            )
            if workload_absent
            else False
        )
        if workload_absent and sandbox_absent:
            return self._observation(
                handle,
                ExecutionState.STOPPED,
                "termination",
                EvidenceStatus.PROVEN,
                "runsc-state",
                "workload and sandbox independently observed absent after termination",
            )
        return self._observation(
            handle,
            ExecutionState.UNKNOWN,
            "termination",
            EvidenceStatus.UNKNOWN,
            "runsc-state",
            "workload or sandbox absence could not be verified; state retained",
        )

    def stop(self, handle: ExecutionHandle) -> ExecutionObservation:
        return self._terminate(handle, graceful=True)

    def kill(self, handle: ExecutionHandle) -> ExecutionObservation:
        return self._terminate(handle, graceful=False)

    def delete(self, handle: ExecutionHandle) -> ExecutionObservation:
        observation = self._terminate(handle, graceful=False)
        if observation.state is not ExecutionState.STOPPED:
            return observation
        root, _, _ = self._paths(handle.sandbox_id)
        try:
            self._remove_bundle_root(root)
        except (OSError, ValueError) as exc:
            return self._observation(
                handle,
                ExecutionState.UNKNOWN,
                "delete",
                EvidenceStatus.UNKNOWN,
                "bundle-filesystem",
                str(exc),
            )
        self._timeouts.pop(handle.sandbox_id, None)
        return self._observation(
            handle,
            ExecutionState.ABSENT,
            "delete",
            EvidenceStatus.PROVEN,
            "runsc-state+bundle-filesystem",
            "runsc objects absent and owned OCI bundle directory removed",
        )

    def _remove_bundle_root(self, root: Path) -> None:
        if root.parent != self._bundle_root:
            raise ValueError("bundle cleanup path escaped trusted root")
        try:
            info = root.lstat()
        except FileNotFoundError:
            return
        if stat.S_ISLNK(info.st_mode) or not stat.S_ISDIR(info.st_mode):
            raise ValueError("bundle cleanup target is not a real directory")
        shutil.rmtree(root)
