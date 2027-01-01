"""Regression tests for the sandbox orchestration components."""

from __future__ import annotations

import sys
from pathlib import Path
from unittest.mock import Mock

import pytest

from zen.sandbox.delegated_cgroup_manager import (
    DelegatedCgroupError,
    DelegatedCgroupManager,
)
from zen.sandbox.execution_engine import ExecutionEngine, ExecutionEngineError
from zen.sandbox.process_manager import ProcessManager
from zen.sandbox.recovery_manager import RecoveryManager
from zen.sandbox.runtime import SandboxRuntime
from zen.sandbox.runtime_manager import RuntimeManager
from zen.sandbox.policy import SandboxPolicy
from zen.sandbox.contracts import SandboxResult
from zen.sandbox.resource_manager import limits_for_policy


def test_runtime_manager_enforces_revisioned_lifecycle():
    manager = RuntimeManager()
    created = manager.create("zen-unit01")
    starting = manager.transition(
        created.sandbox_id, "STARTING", expected_revision=created.revision
    )
    running = manager.transition(
        created.sandbox_id, "RUNNING", expected_revision=starting.revision
    )
    assert running.state == "RUNNING"
    with pytest.raises(RuntimeError, match="stale lifecycle revision"):
        manager.transition("zen-unit01", "STOPPING", expected_revision=0)
    with pytest.raises(RuntimeError, match="invalid lifecycle transition"):
        manager.transition("zen-unit01", "CREATED", expected_revision=running.revision)


def test_process_manager_terminates_registered_process_group():
    manager = ProcessManager()
    handle = manager.spawn(
        (sys.executable, "-c", "import time; time.sleep(30)"),
        cwd=Path.cwd(),
        environment={"PATH": ""},
    )
    report = manager.terminate(handle, grace_seconds=0.05)
    assert report.leader_reaped is True
    assert report.group_absent is True
    assert report.verified is True


def test_execution_engine_uses_only_executable_inside_rootfs(tmp_path):
    workspace = tmp_path / "workspace"
    workspace.mkdir()
    script = workspace / "main.zen"
    script.write_text("1 + 1", encoding="utf-8")
    rootfs = tmp_path / "rootfs"
    interpreter = rootfs / "usr" / "bin" / "zen"
    interpreter.parent.mkdir(parents=True)
    interpreter.write_text("#!/bin/true\n", encoding="utf-8")
    interpreter.chmod(0o755)

    policy = SandboxPolicy(workspace_root=workspace)
    runtime = SandboxRuntime(policy)
    expected = SandboxResult(exit_code=0, stop_verified=True)
    runtime.run = Mock(return_value=expected)
    engine = ExecutionEngine(runtime, rootfs)

    result = engine.execute("/usr/bin/zen", "/workspace/main.zen", cwd=workspace)
    assert result is expected
    runtime.run.assert_called_once_with(
        ("/usr/bin/zen", "/workspace/main.zen"),
        cwd=workspace.resolve(),
        environment=None,
        stdin=b"",
    )


def test_execution_engine_rejects_interpreter_outside_rootfs(tmp_path):
    workspace = tmp_path / "workspace"
    workspace.mkdir()
    (workspace / "main.zen").write_text("1", encoding="utf-8")
    rootfs = tmp_path / "rootfs"
    rootfs.mkdir()
    policy = SandboxPolicy(workspace_root=workspace)
    engine = ExecutionEngine(SandboxRuntime(policy), rootfs)
    with pytest.raises(ExecutionEngineError, match="missing or escapes"):
        engine.execute("/usr/bin/python", "/workspace/main.zen", cwd=workspace)


def test_recovery_manager_stops_orphaned_running_sandbox(tmp_path):
    state_root = tmp_path / "state"
    state_root.mkdir()
    manager = RuntimeManager()
    item = manager.create("zen-recover01")
    item = manager.transition(
        item.sandbox_id, "STARTING", expected_revision=item.revision
    )
    item = manager.transition(
        item.sandbox_id, "RUNNING", expected_revision=item.revision
    )
    observed = ["running", "stopped"]
    manager_recovery = RecoveryManager(
        state_root,
        manager,
        state_probe=lambda _sandbox_id: observed.pop(0),
        stop_runtime=lambda _sandbox_id: True,
    )
    manager_recovery.persist(item)

    result = manager_recovery.recover(item.sandbox_id)
    assert result.stop_attempted is True
    assert result.stop_verified is True
    assert result.lifecycle_state == "STOPPED"


def test_recovery_manager_keeps_unknown_when_stop_is_unverified(tmp_path):
    state_root = tmp_path / "state"
    state_root.mkdir()
    manager = RuntimeManager()
    item = manager.create("zen-recover02")
    item = manager.transition(
        item.sandbox_id, "STARTING", expected_revision=item.revision
    )
    item = manager.transition(
        item.sandbox_id, "RUNNING", expected_revision=item.revision
    )
    recovery = RecoveryManager(
        state_root, manager, lambda _id: "running", lambda _id: False
    )
    recovery.persist(item)

    result = recovery.recover(item.sandbox_id)
    assert result.stop_verified is False
    assert result.lifecycle_state == "UNKNOWN"


def test_delegated_cgroup_parent_requires_empty_process_list(tmp_path):
    root = tmp_path / "delegated"
    root.mkdir()
    (root / "cgroup.controllers").write_text("cpu memory pids", encoding="ascii")
    (root / "cgroup.subtree_control").write_text("", encoding="ascii")
    (root / "cgroup.procs").write_text("123", encoding="ascii")
    manager = DelegatedCgroupManager(root, tmp_path)
    with pytest.raises(DelegatedCgroupError, match="must not contain processes"):
        manager.prepare_parent()


def test_delegated_cgroup_parent_requires_all_controllers(tmp_path):
    root = tmp_path / "delegated"
    root.mkdir()
    (root / "cgroup.controllers").write_text("cpu memory", encoding="ascii")
    (root / "cgroup.subtree_control").write_text("", encoding="ascii")
    (root / "cgroup.procs").write_text("", encoding="ascii")
    manager = DelegatedCgroupManager(root, tmp_path)
    with pytest.raises(DelegatedCgroupError, match="controllers are unavailable"):
        manager.prepare_parent()


def test_delegated_cgroup_termination_requires_populated_zero(tmp_path):
    from zen.sandbox.delegated_cgroup_manager import DelegatedCgroup

    mount_root = tmp_path / "cgroup"
    parent = mount_root / "service"
    child = parent / "zen-kill01"
    child.mkdir(parents=True)
    (child / "cgroup.kill").write_text("", encoding="ascii")
    (child / "cgroup.events").write_text("populated 0\nfrozen 0\n", encoding="ascii")
    (child / "cgroup.procs").write_text("", encoding="ascii")
    manager = DelegatedCgroupManager(parent, mount_root)
    cgroup = DelegatedCgroup(
        "zen-kill01",
        parent,
        child,
        "service/zen-kill01",
        ("cpu.max", "memory.max", "memory.swap.max", "pids.max"),
    )

    assert manager.terminate_all(cgroup) is True
    assert (child / "cgroup.kill").read_text(encoding="ascii") == "1"


def test_recovery_from_created_record_is_fail_closed(tmp_path):
    state_root = tmp_path / "state"
    state_root.mkdir()
    manager = RuntimeManager()
    item = manager.create("zen-recover03")
    recovery = RecoveryManager(
        state_root, manager, lambda _id: "unknown", lambda _id: False
    )
    recovery.persist(item)

    result = recovery.recover(item.sandbox_id)
    assert result.lifecycle_state == "UNKNOWN"
    assert result.stop_verified is False


def test_execution_engine_rejects_script_outside_workspace_mount(tmp_path):
    workspace = tmp_path / "workspace"
    workspace.mkdir()
    rootfs = tmp_path / "rootfs"
    interpreter = rootfs / "usr" / "bin" / "zen"
    interpreter.parent.mkdir(parents=True)
    interpreter.write_text("#!/bin/true\n", encoding="utf-8")
    interpreter.chmod(0o755)
    engine = ExecutionEngine(
        SandboxRuntime(SandboxPolicy(workspace_root=workspace)), rootfs
    )

    with pytest.raises(ExecutionEngineError, match="mounted /workspace"):
        engine.execute("/usr/bin/zen", "/etc/passwd", cwd=workspace)


def test_runtime_manager_rejects_invalid_sandbox_identifier():
    manager = RuntimeManager()
    with pytest.raises(ValueError, match="invalid sandbox id"):
        manager.create("../escape")


def test_recovery_manager_rejects_symlinked_record(tmp_path):
    state_root = tmp_path / "state"
    state_root.mkdir()
    outside = tmp_path / "outside.json"
    outside.write_text("{}", encoding="utf-8")
    (state_root / "zen-symlink01.json").symlink_to(outside)
    recovery = RecoveryManager(
        state_root, RuntimeManager(), lambda _id: "unknown", lambda _id: False
    )

    with pytest.raises(RuntimeError, match="unavailable"):
        recovery.recover("zen-symlink01")


def test_recovery_manager_rejects_duplicate_record_keys(tmp_path):
    state_root = tmp_path / "state"
    state_root.mkdir()
    (state_root / "zen-duplicate01.json").write_text(
        '{"sandbox_id":"zen-duplicate01","sandbox_id":"zen-duplicate01",'
        '"state":"RUNNING","revision":1,"created_at":"now","updated_at":"now"}',
        encoding="utf-8",
    )
    recovery = RecoveryManager(
        state_root, RuntimeManager(), lambda _id: "unknown", lambda _id: False
    )

    with pytest.raises(RuntimeError, match="invalid"):
        recovery.recover("zen-duplicate01")

def test_delegated_cgroup_parent_enables_and_verifies_controllers(tmp_path):
    mount_root = tmp_path / "cgroup"
    root = mount_root / "service"
    root.mkdir(parents=True)
    (root / "cgroup.controllers").write_text("cpu memory pids", encoding="ascii")
    (root / "cgroup.subtree_control").write_text("", encoding="ascii")
    (root / "cgroup.procs").write_text("", encoding="ascii")
    manager = DelegatedCgroupManager(root, mount_root)
    writes = []

    def fake_write(path, value):
        writes.append((path.name, value))
        path.write_text("cpu memory pids", encoding="ascii")

    manager._write = fake_write

    assert manager.prepare_parent() == root.resolve()
    assert writes == [
        ("cgroup.subtree_control", "+cpu +memory +pids"),
    ]


def test_delegated_cgroup_parent_rejects_relative_root(tmp_path):
    manager = DelegatedCgroupManager(Path("relative-cgroup"), tmp_path)
    with pytest.raises(DelegatedCgroupError, match="absolute path"):
        manager.prepare_parent()


def test_delegated_cgroup_inspect_reads_back_all_policy_limits(tmp_path):
    from zen.sandbox.delegated_cgroup_manager import DelegatedCgroup

    mount_root = tmp_path / "cgroup"
    parent = mount_root / "service"
    child = parent / "zen-inspect01"
    child.mkdir(parents=True)
    policy = SandboxPolicy(tmp_path)
    limits = limits_for_policy(policy)
    values = {
        "cpu.max": f"{limits.cpu_quota_microseconds} {limits.cpu_period_microseconds}",
        "memory.max": str(limits.memory_bytes),
        "memory.swap.max": "0",
        "pids.max": str(limits.pids),
        "cgroup.events": "populated 1\\nfrozen 0\\n",
    }
    for name, value in values.items():
        (child / name).write_text(value, encoding="ascii")
    cgroup = DelegatedCgroup(
        "zen-inspect01",
        parent,
        child,
        "service/zen-inspect01",
        ("cpu.max", "memory.max", "memory.swap.max", "pids.max"),
    )
    manager = DelegatedCgroupManager(parent, mount_root)

    snapshot = manager.inspect(cgroup, policy)

    assert snapshot.configuration_status == "MATCHED"
    assert snapshot.populated == 1
    assert set(snapshot.matched_limits) == {
        "cpu.max",
        "memory.max",
        "memory.swap.max",
        "pids.max",
    }


def test_delegated_cgroup_remove_does_not_accept_missing_parent(tmp_path):
    from zen.sandbox.delegated_cgroup_manager import DelegatedCgroup

    mount_root = tmp_path / "cgroup"
    mount_root.mkdir()
    parent = mount_root / "missing-parent"
    child = parent / "zen-missing01"
    cgroup = DelegatedCgroup(
        "zen-missing01", parent, child, "missing-parent/zen-missing01", ()
    )
    manager = DelegatedCgroupManager(parent, mount_root)

    with pytest.raises(DelegatedCgroupError, match="hierarchy is unavailable"):
        manager.remove_empty(cgroup)


def test_delegated_cgroup_remove_rejects_forged_missing_path(tmp_path):
    from zen.sandbox.delegated_cgroup_manager import DelegatedCgroup

    mount_root = tmp_path / "cgroup"
    parent = mount_root / "service"
    parent.mkdir(parents=True)
    outside = mount_root / "outside" / "zen-forged01"
    cgroup = DelegatedCgroup(
        "zen-forged01",
        parent,
        outside,
        "outside/zen-forged01",
        (),
    )
    manager = DelegatedCgroupManager(parent, mount_root)

    with pytest.raises(DelegatedCgroupError, match="does not match delegated child"):
        manager.remove_empty(cgroup)


def test_delegated_cgroup_termination_fails_if_populated_never_reaches_zero(
    tmp_path,
):
    from zen.sandbox.delegated_cgroup_manager import DelegatedCgroup

    mount_root = tmp_path / "cgroup"
    parent = mount_root / "service"
    child = parent / "zen-stuck01"
    child.mkdir(parents=True)
    (child / "cgroup.kill").write_text("", encoding="ascii")
    (child / "cgroup.events").write_text("populated 1\\nfrozen 0\\n", encoding="ascii")
    cgroup = DelegatedCgroup(
        "zen-stuck01",
        parent,
        child,
        "service/zen-stuck01",
        ("cpu.max", "memory.max", "memory.swap.max", "pids.max"),
    )
    manager = DelegatedCgroupManager(parent, mount_root)

    assert manager.terminate_all(cgroup, timeout_seconds=0.01) is False
    assert (child / "cgroup.kill").read_text(encoding="ascii") == "1"


def test_cgroup_exec_attaches_before_exec_and_preserves_pid(tmp_path):
    import subprocess

    cgroup = tmp_path / "zen-launch01"
    cgroup.mkdir()
    (cgroup / "cgroup.procs").write_text("", encoding="ascii")
    launcher = Path(__file__).parents[1] / "src" / "zen" / "sandbox" / "cgroup_exec.py"
    result = subprocess.run(
        [
            sys.executable,
            "-I",
            "-S",
            str(launcher),
            "--cgroup-dir",
            str(cgroup),
            "--",
            sys.executable,
            "-c",
            "import os; print(os.getpid())",
        ],
        check=False,
        capture_output=True,
        text=True,
        timeout=5,
    )

    assert result.returncode == 0, result.stderr
    executed_pid = int(result.stdout.strip())
    attached_pid = int((cgroup / "cgroup.procs").read_text(encoding="ascii").strip())
    assert executed_pid == attached_pid


def test_cgroup_exec_fails_closed_when_attachment_fails(tmp_path):
    import subprocess

    missing_cgroup = tmp_path / "missing-cgroup"
    marker = tmp_path / "must-not-run"
    launcher = Path(__file__).parents[1] / "src" / "zen" / "sandbox" / "cgroup_exec.py"
    result = subprocess.run(
        [
            sys.executable,
            "-I",
            "-S",
            str(launcher),
            "--cgroup-dir",
            str(missing_cgroup),
            "--",
            sys.executable,
            "-c",
            f"from pathlib import Path; Path({str(marker)!r}).write_text('ran')",
        ],
        check=False,
        capture_output=True,
        text=True,
        timeout=5,
    )

    assert result.returncode == 125
    assert "ZEN_CGROUP_EXEC_ATTACH_FAILED" in result.stderr
    assert not marker.exists()
