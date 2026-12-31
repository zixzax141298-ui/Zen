from __future__ import annotations

from pathlib import Path

import pytest

from zen.sandbox.cgroup_manager import CgroupObservationError, CgroupV2Manager
from zen.sandbox.policy import SandboxPolicy
from zen.sandbox.resource_manager import build_oci_linux_resources, limits_for_policy


def test_resource_limits_map_to_oci_cpu_memory_swap_and_pids(tmp_path):
    policy = SandboxPolicy(
        tmp_path, max_cpu_millicores=500, max_memory_bytes=64 * 1024 * 1024
    )
    resources = build_oci_linux_resources(policy)
    assert resources["cpu"] == {"quota": 50_000, "period": 100_000}
    assert resources["memory"] == {
        "limit": 64 * 1024 * 1024,
        "swap": 64 * 1024 * 1024,
    }
    assert resources["pids"] == {"limit": 256}


@pytest.mark.parametrize("value", [True, False, 0, -1, 1.5, "500"])
def test_cpu_millicores_reject_invalid_values(tmp_path, value):
    with pytest.raises(ValueError):
        SandboxPolicy(tmp_path, max_cpu_millicores=value)


def test_cpu_quota_is_derived_without_float_rounding(tmp_path):
    policy = SandboxPolicy(tmp_path, max_cpu_millicores=333)
    limits = limits_for_policy(policy)
    assert limits.cpu_quota_microseconds == 33_300
    assert limits.cpu_period_microseconds == 100_000


def _write_cgroup(
    path: Path,
    *,
    cpu="50000 100000",
    memory="67108864",
    swap="0",
    pids="256",
    populated="1",
):
    path.mkdir(parents=True)
    (path / "cgroup.procs").write_text("1234\n")
    (path / "cpu.max").write_text(cpu + "\n")
    (path / "memory.max").write_text(memory + "\n")
    (path / "memory.swap.max").write_text(swap + "\n")
    (path / "pids.max").write_text(pids + "\n")
    (path / "cgroup.events").write_text(f"populated {populated}\nfrozen 0\n")


def test_cgroup_manager_reports_exact_limit_readback(tmp_path):
    root = tmp_path / "cgroup"
    root.mkdir()
    policy = SandboxPolicy(
        tmp_path, max_cpu_millicores=500, max_memory_bytes=64 * 1024 * 1024
    )
    _write_cgroup(root / "zen-0123456789abcdef01234567")
    snapshot = CgroupV2Manager(root).inspect("zen-0123456789abcdef01234567", policy)
    assert snapshot.matched_limits == (
        "cpu.max",
        "memory.max",
        "memory.swap.max",
        "pids.max",
    )
    assert snapshot.configuration_status == "MATCHED"
    assert snapshot.populated == 1


def test_cgroup_manager_does_not_claim_all_limits_when_one_differs(tmp_path):
    root = tmp_path / "cgroup"
    root.mkdir()
    policy = SandboxPolicy(
        tmp_path, max_cpu_millicores=500, max_memory_bytes=64 * 1024 * 1024
    )
    _write_cgroup(root / "zen-0123456789abcdef01234567", cpu="max 100000")
    snapshot = CgroupV2Manager(root).inspect("zen-0123456789abcdef01234567", policy)
    assert "cpu.max" not in snapshot.matched_limits
    assert snapshot.configuration_status == "UNKNOWN"


def test_cgroup_manager_rejects_traversal_and_symlink(tmp_path):
    root = tmp_path / "cgroup"
    root.mkdir()
    policy = SandboxPolicy(tmp_path)
    with pytest.raises(CgroupObservationError):
        CgroupV2Manager(root).inspect("../outside", policy)
    outside = tmp_path / "outside"
    _write_cgroup(outside)
    (root / "zen-0123456789abcdef01234567").symlink_to(
        outside, target_is_directory=True
    )
    with pytest.raises(CgroupObservationError):
        CgroupV2Manager(root).inspect("zen-0123456789abcdef01234567", policy)
