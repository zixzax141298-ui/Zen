from __future__ import annotations

import subprocess
from pathlib import Path

import pytest

from zen.sandbox.byoc_capabilities import CapabilityStatus, StorageHostCapabilities
from zen.sandbox.xfs_project_quota import (
    Ext4ProjectQuotaProvider,
    JsonProjectIdRegistry,
    XfsProjectQuotaError,
    XfsProjectQuotaProvider,
)


class FakeCommandRunner:
    def __init__(self, report: str) -> None:
        self.report = report
        self.calls: list[list[str]] = []

    def __call__(self, argv, **kwargs):
        self.calls.append(list(argv))
        output = self.report if "report -p -b -n" in argv else ""
        return subprocess.CompletedProcess(argv, 0, output, "")


def _mount(path: Path) -> StorageHostCapabilities:
    return StorageHostCapabilities(
        path=path,
        mountpoint=Path("/mnt/zen-workspaces"),
        filesystem="xfs",
        mount_options=frozenset({"rw", "prjquota"}),
        project_quota=CapabilityStatus.SUPPORTED,
        source="test-mountinfo",
    )


def test_registry_allocates_stable_unique_project_ids(tmp_path: Path) -> None:
    registry = JsonProjectIdRegistry(
        tmp_path / "state" / "project-ids.json", first_id=100, last_id=101
    )
    state = tmp_path / "state"
    state.mkdir(mode=0o700)
    first = tmp_path / "workspace-a"
    second = tmp_path / "workspace-b"
    first.mkdir()
    second.mkdir()

    first_id = registry.get_or_allocate(first)
    assert registry.get_or_allocate(first) == first_id
    second_id = registry.get_or_allocate(second)

    assert (first_id, second_id) == (100, 101)
    third = tmp_path / "workspace-c"
    third.mkdir()
    with pytest.raises(XfsProjectQuotaError, match="exhausted"):
        registry.get_or_allocate(third)


def test_registry_rejects_untrusted_parent_directory(tmp_path: Path) -> None:
    state = tmp_path / "state"
    state.mkdir(mode=0o777)
    state.chmod(0o777)
    workspace = tmp_path / "workspace"
    workspace.mkdir()

    with pytest.raises(XfsProjectQuotaError, match="not trusted"):
        JsonProjectIdRegistry(state / "ids.json").get_or_allocate(workspace)


def test_provider_applies_and_reads_back_xfs_hard_limit(
    tmp_path: Path, monkeypatch
) -> None:
    state = tmp_path / "state"
    state.mkdir(mode=0o700)
    workspace = tmp_path / "workspace"
    workspace.mkdir()
    project_id = 100
    runner = FakeCommandRunner(
        f"Project ID Used Soft Hard Warn/Grace\n{project_id} 0 0 65536 00 [------]\n"
    )
    monkeypatch.setattr(
        "zen.sandbox.xfs_project_quota.shutil.which",
        lambda name: f"/usr/sbin/{name}",
    )
    provider = XfsProjectQuotaProvider(
        JsonProjectIdRegistry(
            state / "project-ids.json",
            first_id=project_id,
            last_id=project_id,
        ),
        command_runner=runner,
    )
    monkeypatch.setattr(provider, "_mount_for", _mount)

    evidence = provider.apply_and_verify(workspace, 64 * 1024 * 1024)

    assert evidence.verified is True
    assert evidence.requested_bytes == 64 * 1024 * 1024
    assert evidence.enforced_bytes == 65536 * 1024
    assert evidence.source == f"xfs_project_quota:{project_id}"
    assert len(runner.calls) == 4
    assert runner.calls[0][2] == "-c"
    assert runner.calls[0][3] == f"project -s -p {workspace} {project_id}"
    assert runner.calls[1][3] == f"project -c -p {workspace} {project_id}"
    assert runner.calls[2][3] == f"limit -p bhard=65536k {project_id}"
    assert runner.calls[3][3] == "report -p -b -n"


def test_provider_rejects_non_xfs_mount(tmp_path: Path, monkeypatch) -> None:
    workspace = tmp_path / "workspace"
    workspace.mkdir()
    state = tmp_path / "state"
    state.mkdir(mode=0o700)
    runner = FakeCommandRunner("")
    provider = XfsProjectQuotaProvider(
        JsonProjectIdRegistry(state / "ids.json"), command_runner=runner
    )
    monkeypatch.setattr(
        provider,
        "_mount_for",
        lambda path: StorageHostCapabilities(
            path=path,
            mountpoint=Path("/mnt"),
            filesystem="ext4",
            mount_options=frozenset({"prjquota"}),
            project_quota=CapabilityStatus.SUPPORTED,
            source="test",
        ),
    )
    monkeypatch.setattr(
        "zen.sandbox.xfs_project_quota.shutil.which",
        lambda name: f"/usr/sbin/{name}",
    )

    with pytest.raises(XfsProjectQuotaError, match="only XFS"):
        provider.apply_and_verify(workspace, 4096)
    assert runner.calls == []


def test_provider_rejects_missing_quota_mount_option(
    tmp_path: Path, monkeypatch
) -> None:
    workspace = tmp_path / "workspace"
    workspace.mkdir()
    state = tmp_path / "state"
    state.mkdir(mode=0o700)
    runner = FakeCommandRunner("")
    provider = XfsProjectQuotaProvider(
        JsonProjectIdRegistry(state / "ids.json"), command_runner=runner
    )
    monkeypatch.setattr(
        provider,
        "_mount_for",
        lambda path: StorageHostCapabilities(
            path=path,
            mountpoint=Path("/mnt"),
            filesystem="xfs",
            mount_options=frozenset({"rw"}),
            project_quota=CapabilityStatus.UNKNOWN,
            source="test",
        ),
    )
    monkeypatch.setattr(
        "zen.sandbox.xfs_project_quota.shutil.which",
        lambda name: f"/usr/sbin/{name}",
    )

    with pytest.raises(XfsProjectQuotaError, match="not enabled"):
        provider.apply_and_verify(workspace, 4096)
    assert runner.calls == []


def test_provider_fails_closed_when_readback_is_missing(
    tmp_path: Path, monkeypatch
) -> None:
    workspace = tmp_path / "workspace"
    workspace.mkdir()
    state = tmp_path / "state"
    state.mkdir(mode=0o700)
    runner = FakeCommandRunner("Project ID Used Soft Hard\n999 0 0 10\n")
    provider = XfsProjectQuotaProvider(
        JsonProjectIdRegistry(state / "ids.json", first_id=100, last_id=100),
        command_runner=runner,
    )
    monkeypatch.setattr(provider, "_mount_for", _mount)
    monkeypatch.setattr(
        "zen.sandbox.xfs_project_quota.shutil.which",
        lambda name: f"/usr/sbin/{name}",
    )

    with pytest.raises(XfsProjectQuotaError, match="missing from XFS"):
        provider.apply_and_verify(workspace, 4096)


def test_provider_rejects_symlinked_workspace(tmp_path: Path) -> None:
    workspace = tmp_path / "workspace"
    workspace.mkdir()
    link = tmp_path / "link"
    link.symlink_to(workspace, target_is_directory=True)
    state = tmp_path / "state"
    state.mkdir(mode=0o700)
    provider = XfsProjectQuotaProvider(JsonProjectIdRegistry(state / "ids.json"))

    with pytest.raises(XfsProjectQuotaError, match="real directory"):
        provider.apply_and_verify(link, 4096)


def test_ext4_provider_applies_and_reads_back_project_quota(
    tmp_path: Path, monkeypatch
) -> None:
    state = tmp_path / "state"
    state.mkdir(mode=0o700)
    workspace = tmp_path / "workspace"
    workspace.mkdir()
    project_id = 100

    class Ext4Runner(FakeCommandRunner):
        def __call__(self, argv, **kwargs):
            self.calls.append(list(argv))
            if argv[0].endswith("lsattr"):
                output = f"{project_id} --------------e---P {workspace}\n"
            elif argv[0].endswith("repquota"):
                output = "#100 -- 0 0 65536 0 0 0\n"
            else:
                output = ""
            return subprocess.CompletedProcess(argv, 0, output, "")

    runner = Ext4Runner("")
    monkeypatch.setattr(
        "zen.sandbox.xfs_project_quota.shutil.which",
        lambda name: f"/usr/sbin/{name}",
    )
    provider = Ext4ProjectQuotaProvider(
        JsonProjectIdRegistry(
            state / "project-ids.json",
            first_id=project_id,
            last_id=project_id,
        ),
        command_runner=runner,
    )
    monkeypatch.setattr(
        "zen.sandbox.xfs_project_quota.LinuxBYOCCapabilityProbe.inspect_storage",
        lambda self, path: StorageHostCapabilities(
            path=path,
            mountpoint=Path("/mnt/zen-workspaces"),
            filesystem="ext4",
            mount_options=frozenset({"rw", "prjquota"}),
            project_quota=CapabilityStatus.SUPPORTED,
            source="test-mountinfo",
        ),
    )

    evidence = provider.apply_and_verify(workspace, 64 * 1024 * 1024)

    assert evidence.verified is True
    assert evidence.enforced_bytes == 64 * 1024 * 1024
    assert evidence.source == "ext4_project_quota:100"
    assert runner.calls[0][1:] == [
        str(workspace),
        "-xdev",
        "-exec",
        "chattr",
        "-p",
        "100",
        "{}",
        "+",
    ]
    assert runner.calls[1][1:] == [
        str(workspace),
        "-xdev",
        "-type",
        "d",
        "-exec",
        "chattr",
        "+P",
        "-p",
        "100",
        "{}",
        "+",
    ]
    assert runner.calls[2][1:] == ["-R", "-p", str(workspace)]
    assert runner.calls[3][1:] == [
        "-P",
        "100",
        "0",
        "65536",
        "0",
        "0",
        "/mnt/zen-workspaces",
    ]


def test_ext4_provider_rejects_mismatched_project_id_readback(
    tmp_path: Path, monkeypatch
) -> None:
    state = tmp_path / "state"
    state.mkdir(mode=0o700)
    workspace = tmp_path / "workspace"
    workspace.mkdir()

    class BadTreeRunner(FakeCommandRunner):
        def __call__(self, argv, **kwargs):
            self.calls.append(list(argv))
            output = (
                "999 --------------e---P /workspace\n"
                if argv[0].endswith("lsattr")
                else ""
            )
            return subprocess.CompletedProcess(argv, 0, output, "")

    runner = BadTreeRunner("")
    monkeypatch.setattr(
        "zen.sandbox.xfs_project_quota.shutil.which",
        lambda name: f"/usr/sbin/{name}",
    )
    provider = Ext4ProjectQuotaProvider(
        JsonProjectIdRegistry(state / "ids.json", first_id=100, last_id=100),
        command_runner=runner,
    )
    monkeypatch.setattr(
        "zen.sandbox.xfs_project_quota.LinuxBYOCCapabilityProbe.inspect_storage",
        lambda self, path: StorageHostCapabilities(
            path=path,
            mountpoint=Path("/mnt"),
            filesystem="ext4",
            mount_options=frozenset({"prjquota"}),
            project_quota=CapabilityStatus.SUPPORTED,
            source="test",
        ),
    )

    with pytest.raises(XfsProjectQuotaError, match="mismatched project ID"):
        provider.apply_and_verify(workspace, 4096)
    assert len(runner.calls) == 3


def test_registry_rejects_workspace_path_with_command_metacharacters(
    tmp_path: Path,
) -> None:
    state = tmp_path / "state"
    state.mkdir(mode=0o700)
    workspace = tmp_path / "unsafe;workspace"
    workspace.mkdir()

    with pytest.raises(XfsProjectQuotaError, match="unsupported characters"):
        JsonProjectIdRegistry(state / "ids.json").get_or_allocate(workspace)
