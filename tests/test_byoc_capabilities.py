from __future__ import annotations

from pathlib import Path

import pytest

from zen.sandbox.byoc_capabilities import (
    CapabilityStatus,
    LinuxBYOCCapabilityProbe,
    _mount_records,
)


def test_mountinfo_parser_unescapes_mountpoint_and_reads_super_options() -> None:
    records = _mount_records(
        "36 25 0:32 / /var/lib/zen\\040workspaces rw,relatime "
        "- xfs /dev/vdb rw,attr2,inode64,prjquota"
    )

    assert len(records) == 1
    mountpoint, filesystem, options = records[0]
    assert mountpoint == Path("/var/lib/zen workspaces")
    assert filesystem == "xfs"
    assert "prjquota" in options


def test_storage_probe_selects_longest_containing_mount(tmp_path: Path) -> None:
    storage = tmp_path / "mnt" / "zen"
    storage.mkdir(parents=True)
    mountinfo = tmp_path / "mountinfo"
    mountinfo.write_text(
        f"1 0 8:1 / {tmp_path} rw - ext4 /dev/root rw\n"
        f"2 1 8:2 / {storage} rw - xfs /dev/data rw,prjquota\n",
        encoding="utf-8",
    )
    status = tmp_path / "status"
    status.write_text("Name:\ttest\nCapEff:\t0000000000000000\n", encoding="utf-8")
    netns = tmp_path / "netns"
    netns.write_text("namespace fixture", encoding="utf-8")

    result = LinuxBYOCCapabilityProbe(
        mountinfo_path=mountinfo,
        status_path=status,
        netns_path=netns,
    ).inspect_storage(storage)

    assert result.mountpoint == storage
    assert result.filesystem == "xfs"
    assert result.project_quota is CapabilityStatus.SUPPORTED


@pytest.mark.parametrize(
    ("options", "expected"),
    [
        ("rw,relatime", CapabilityStatus.UNKNOWN),
        ("rw,prjquota", CapabilityStatus.SUPPORTED),
        ("rw,noprjquota", CapabilityStatus.UNSUPPORTED),
    ],
)
def test_storage_probe_never_infers_project_quota_from_filesystem_name(
    tmp_path: Path,
    options: str,
    expected: CapabilityStatus,
) -> None:
    storage = tmp_path / "workspace"
    storage.mkdir()
    mountinfo = tmp_path / "mountinfo"
    mountinfo.write_text(
        f"1 0 8:1 / {tmp_path} {options} - ext4 /dev/root {options}\n",
        encoding="utf-8",
    )
    status = tmp_path / "status"
    status.write_text("CapEff:\t0000000000000000\n", encoding="utf-8")
    netns = tmp_path / "netns"
    netns.write_text("fixture", encoding="utf-8")

    result = LinuxBYOCCapabilityProbe(
        mountinfo_path=mountinfo,
        status_path=status,
        netns_path=netns,
    ).inspect_storage(storage)

    assert result.project_quota is expected


def test_storage_probe_does_not_assume_unknown_filesystem_quota_semantics(
    tmp_path: Path,
) -> None:
    storage = tmp_path / "workspace"
    storage.mkdir()
    mountinfo = tmp_path / "mountinfo"
    mountinfo.write_text(
        f"1 0 8:1 / {tmp_path} rw - btrfs /dev/root rw,prjquota\\n",
        encoding="utf-8",
    )
    status = tmp_path / "status"
    status.write_text("CapEff:\\t0000000000000000\\n", encoding="utf-8")
    netns = tmp_path / "netns"
    netns.write_text("fixture", encoding="utf-8")

    result = LinuxBYOCCapabilityProbe(
        mountinfo_path=mountinfo,
        status_path=status,
        netns_path=netns,
    ).inspect_storage(storage)

    assert result.filesystem == "btrfs"
    assert result.project_quota is CapabilityStatus.UNKNOWN


def test_network_probe_reports_cap_net_admin_from_effective_capabilities(
    tmp_path: Path,
) -> None:
    status = tmp_path / "status"
    status.write_text(f"CapEff:\t{1 << 12:016x}\n", encoding="utf-8")
    netns = tmp_path / "netns"
    netns.write_text("fixture", encoding="utf-8")
    mountinfo = tmp_path / "mountinfo"
    mountinfo.write_text("", encoding="utf-8")

    result = LinuxBYOCCapabilityProbe(
        mountinfo_path=mountinfo,
        status_path=status,
        netns_path=netns,
    ).inspect_network()

    assert result.network_namespace_handle_present is True
    assert result.network_namespace_creation is CapabilityStatus.UNKNOWN
    assert result.cap_net_admin is CapabilityStatus.SUPPORTED
    assert result.source == str(status)


def test_network_probe_does_not_claim_namespace_support_when_unreadable(
    tmp_path: Path,
) -> None:
    status = tmp_path / "status"
    status.write_text("Name:\ttest\n", encoding="utf-8")
    mountinfo = tmp_path / "mountinfo"
    mountinfo.write_text("", encoding="utf-8")

    result = LinuxBYOCCapabilityProbe(
        mountinfo_path=mountinfo,
        status_path=status,
        netns_path=tmp_path / "missing-netns",
    ).inspect_network()

    assert result.network_namespace_handle_present is False
    assert result.network_namespace_creation is CapabilityStatus.UNKNOWN
    assert result.cap_net_admin is CapabilityStatus.UNKNOWN
