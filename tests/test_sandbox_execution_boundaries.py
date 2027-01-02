"""Security and contract tests for workspace, network, secrets and audit evidence."""

from __future__ import annotations

from pathlib import Path
from unittest.mock import Mock

import pytest

from zen.sandbox.audit_evidence import AuditEvidenceJournal, AuditEvidenceError
from zen.sandbox.network_policy import (
    NetworkDestination,
    NetworkEnforcementEvidence,
    NetworkPolicy,
    NetworkPolicyError,
    NetworkPolicyManager,
)
from zen.sandbox.secrets import (
    SecretAccessError,
    SecretAccessPolicy,
    SecretBroker,
    SecretDeliveryReceipt,
    SecretReference,
)
from zen.sandbox.workspace import WorkspaceError, WorkspaceManager


def test_workspace_persists_files_with_private_permissions(tmp_path: Path) -> None:
    manager = WorkspaceManager(tmp_path / "workspaces")
    workspace = manager.create("zen-work01")
    manager.write_file("zen-work01", "src/main.py", b"print('ok')")
    assert manager.read_file("zen-work01", "src/main.py") == b"print('ok')"
    assert workspace.stat().st_mode & 0o077 == 0


@pytest.mark.parametrize("path", ["../escape", "/etc/passwd", "a/../../escape"])
def test_workspace_rejects_traversal(tmp_path: Path, path: str) -> None:
    manager = WorkspaceManager(tmp_path / "workspaces")
    manager.create("zen-work02")
    with pytest.raises(WorkspaceError):
        manager.resolve("zen-work02", path)


def test_workspace_rejects_symlink_escape(tmp_path: Path) -> None:
    manager = WorkspaceManager(tmp_path / "workspaces")
    workspace = manager.create("zen-work03")
    outside = tmp_path / "outside"
    outside.mkdir()
    (workspace / "escape").symlink_to(outside, target_is_directory=True)
    with pytest.raises(WorkspaceError):
        manager.resolve("zen-work03", "escape/file")


def test_workspace_file_operations_reject_symlinked_parent_and_target(
    tmp_path: Path,
) -> None:
    manager = WorkspaceManager(tmp_path / "workspaces")
    workspace = manager.create("zen-work05")
    outside = tmp_path / "outside"
    outside.mkdir()
    (workspace / "linked-dir").symlink_to(outside, target_is_directory=True)
    (outside / "secret.txt").write_bytes(b"outside")

    with pytest.raises(WorkspaceError):
        manager.read_file("zen-work05", "linked-dir/secret.txt")
    with pytest.raises(WorkspaceError):
        manager.write_file("zen-work05", "linked-dir/payload.txt", b"escape")
    with pytest.raises(WorkspaceError):
        manager.read_file("zen-work05", "linked-dir/secret.txt")
    assert not (outside / "payload.txt").exists()


def test_workspace_write_remains_pinned_when_parent_is_replaced_by_symlink(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    import os

    manager = WorkspaceManager(tmp_path / "workspaces")
    workspace = manager.create("zen-work06")
    original_parent = workspace / "nested"
    original_parent.mkdir()
    outside = tmp_path / "outside"
    outside.mkdir()
    real_open = os.open
    swapped = False

    def racing_open(path, flags, *args, **kwargs):
        nonlocal swapped
        if (
            not swapped
            and isinstance(path, str)
            and path.startswith(".zen-tmp-")
            and kwargs.get("dir_fd") is not None
        ):
            original_parent.rename(workspace / "nested-original")
            original_parent.symlink_to(outside, target_is_directory=True)
            swapped = True
        return real_open(path, flags, *args, **kwargs)

    monkeypatch.setattr(os, "open", racing_open)
    manager.write_file("zen-work06", "nested/payload.txt", b"contained")

    assert swapped is True
    assert not (outside / "payload.txt").exists()
    assert (workspace / "nested-original" / "payload.txt").read_bytes() == b"contained"


def test_workspace_enforces_file_size(tmp_path: Path) -> None:
    manager = WorkspaceManager(tmp_path / "workspaces", max_file_bytes=3)
    manager.create("zen-work04")
    with pytest.raises(WorkspaceError, match="size"):
        manager.write_file("zen-work04", "large.bin", b"four")


def test_network_policy_defaults_to_deny_all() -> None:
    assert NetworkPolicy().destinations == ()


def test_network_policy_rejects_private_and_wildcard_destinations() -> None:
    with pytest.raises(ValueError):
        NetworkDestination("127.0.0.1", 443)
    with pytest.raises(ValueError):
        NetworkDestination("*.example.com", 443)


@pytest.mark.parametrize(
    "host",
    [
        "127.1",
        "2130706433",
        "0x7f000001",
        "100.64.0.1",
        "169.254.1.1",
        "192.168.1.1",
    ],
)
def test_network_policy_rejects_legacy_and_non_global_ip_forms(host: str) -> None:
    with pytest.raises(ValueError):
        NetworkDestination(host, 443)


def test_network_policy_accepts_public_ip_literal() -> None:
    assert NetworkDestination("8.8.8.8", 443).host == "8.8.8.8"


def test_network_policy_requires_independent_matching_evidence() -> None:
    policy = NetworkPolicy((NetworkDestination("example.com", 443),))
    backend = Mock()
    backend.apply_and_verify.return_value = NetworkEnforcementEvidence(
        policy.digest, True, True, "evidence-1"
    )
    evidence = NetworkPolicyManager().enforce("zen-net01", policy, backend)
    assert evidence.verified is True


def test_network_policy_fails_closed_on_mismatched_evidence() -> None:
    policy = NetworkPolicy((NetworkDestination("example.com", 443),))
    backend = Mock()
    backend.apply_and_verify.return_value = NetworkEnforcementEvidence(
        "0" * 64, True, True, "evidence-2"
    )
    with pytest.raises(NetworkPolicyError, match="unverified"):
        NetworkPolicyManager().enforce("zen-net02", policy, backend)


def test_secret_broker_delivers_only_with_explicit_scope() -> None:
    reference = SecretReference("project/db-password", "v1")
    policy = SecretAccessPolicy("agent-1", "zen-secret01", frozenset({reference}))
    provider = Mock()
    provider.get.return_value = b"secret-value"
    backend = Mock()
    backend.deliver.return_value = SecretDeliveryReceipt(
        reference.secret_id, "zen-secret01", True, True, "receipt-1"
    )
    audit = Mock()
    receipt = SecretBroker(provider, backend, audit).deliver(
        reference, policy, principal_id="agent-1", sandbox_id="zen-secret01"
    )
    assert receipt.verified is True
    assert backend.deliver.call_args.args[2] == b"secret-value"
    assert audit.call_count == 2


def test_secret_broker_rejects_scope_mismatch_before_provider_lookup() -> None:
    reference = SecretReference("project/db-password", "v1")
    policy = SecretAccessPolicy("agent-1", "zen-secret02", frozenset({reference}))
    provider = Mock()
    backend = Mock()
    with pytest.raises(SecretAccessError, match="scope"):
        SecretBroker(provider, backend).deliver(
            reference, policy, principal_id="agent-2", sandbox_id="zen-secret02"
        )
    provider.get.assert_not_called()


def test_secret_broker_rejects_unverified_delivery() -> None:
    reference = SecretReference("project/api-token", "v1")
    policy = SecretAccessPolicy("agent-1", "zen-secret03", frozenset({reference}))
    provider = Mock()
    provider.get.return_value = b"token"
    backend = Mock()
    backend.deliver.return_value = SecretDeliveryReceipt(
        reference.secret_id, "zen-secret03", True, False, "receipt-2"
    )
    with pytest.raises(SecretAccessError, match="verified"):
        SecretBroker(provider, backend).deliver(
            reference, policy, principal_id="agent-1", sandbox_id="zen-secret03"
        )


def test_audit_journal_appends_and_verifies_chain(tmp_path: Path) -> None:
    journal = AuditEvidenceJournal(tmp_path / "audit" / "events.jsonl")
    first = journal.append(
        "sandbox.created",
        actor="control-plane",
        execution_id="exec-1",
        attributes={"sandbox_id": "zen-audit01"},
    )
    second = journal.append(
        "sandbox.stopped",
        actor="supervisor",
        execution_id="exec-1",
        attributes={"stop_verified": True},
    )
    result = journal.verify()
    assert first != second
    assert result.valid is True
    assert result.event_count == 2
    assert result.head_hash == second


def test_audit_journal_detects_tampering(tmp_path: Path) -> None:
    path = tmp_path / "events.jsonl"
    journal = AuditEvidenceJournal(path)
    journal.append("sandbox.created", actor="control-plane", execution_id="exec-2")
    path.write_bytes(path.read_bytes().replace(b"sandbox.created", b"sandbox.deleted"))
    assert journal.verify().valid is False


def test_audit_journal_rejects_secret_like_attributes(tmp_path: Path) -> None:
    journal = AuditEvidenceJournal(tmp_path / "events.jsonl")
    with pytest.raises(ValueError, match="sensitive"):
        journal.append(
            "secret.read",
            actor="agent",
            execution_id="exec-3",
            attributes={"access_token": "must-not-be-recorded"},
        )


def test_audit_journal_refuses_to_append_to_corrupt_history(tmp_path: Path) -> None:
    path = tmp_path / "events.jsonl"
    path.parent.mkdir(exist_ok=True)
    path.write_text("{broken}\n", encoding="utf-8")
    journal = AuditEvidenceJournal(path)
    with pytest.raises(AuditEvidenceError, match="integrity"):
        journal.append("sandbox.created", actor="control-plane", execution_id="exec-4")


def test_workspace_root_rejects_symlinked_directory(tmp_path: Path) -> None:
    target = tmp_path / "workspace-target"
    target.mkdir(mode=0o700)
    link = tmp_path / "workspace-link"
    link.symlink_to(target, target_is_directory=True)

    with pytest.raises(WorkspaceError, match="real directory"):
        WorkspaceManager(link)


def test_workspace_root_rejects_group_or_world_writable_directory(
    tmp_path: Path,
) -> None:
    root = tmp_path / "unsafe-root"
    root.mkdir(mode=0o700)
    root.chmod(0o777)

    with pytest.raises(WorkspaceError, match="writable"):
        WorkspaceManager(root)


def test_workspace_rejects_permissions_broadened_after_creation(
    tmp_path: Path,
) -> None:
    manager = WorkspaceManager(tmp_path / "workspaces")
    workspace = manager.create("zen-work07")
    (workspace / "private.txt").write_bytes(b"private")
    workspace.chmod(0o755)

    with pytest.raises(WorkspaceError, match="permissions"):
        manager.read_file("zen-work07", "private.txt")


def test_closed_workspace_manager_never_falls_back_to_cwd(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    manager = WorkspaceManager(tmp_path / "workspaces")
    manager.close()
    monkeypatch.chdir(tmp_path)

    with pytest.raises(WorkspaceError, match="closed"):
        manager.create("zen-closed01")
    with pytest.raises(WorkspaceError, match="closed"):
        manager.read_file("zen-closed01", "payload.txt")
    assert not (tmp_path / "zen-closed01").exists()


def test_workspace_mkdir_rejects_empty_relative_path(tmp_path: Path) -> None:
    manager = WorkspaceManager(tmp_path / "workspaces")
    manager.create("zen-work08")

    with pytest.raises(WorkspaceError, match="directory path"):
        manager.mkdir("zen-work08", ".")
