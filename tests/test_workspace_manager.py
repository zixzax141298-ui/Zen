from __future__ import annotations

from pathlib import Path

import pytest

from zen.sandbox.workspace import WorkspaceError, WorkspaceManager


def test_workspace_manager_accepts_opaque_contract_workspace_ids(
    tmp_path: Path,
) -> None:
    manager = WorkspaceManager(tmp_path / "workspace-root")
    created = manager.create("workspace-01")

    assert created == (tmp_path / "workspace-root" / "workspace-01")
    assert manager.resolve("workspace-01") == created.resolve()


def test_workspace_manager_rejects_symlinked_configured_root(
    tmp_path: Path,
) -> None:
    real_root = tmp_path / "real-root"
    real_root.mkdir()
    root_link = tmp_path / "root-link"
    root_link.symlink_to(real_root, target_is_directory=True)

    with pytest.raises(WorkspaceError, match="real directory"):
        WorkspaceManager(root_link)


def test_workspace_manager_rejects_symlinked_workspace(
    tmp_path: Path,
) -> None:
    manager = WorkspaceManager(tmp_path / "workspace-root")
    outside = tmp_path / "outside"
    outside.mkdir()
    (manager.root / "workspace-01").symlink_to(outside, target_is_directory=True)

    with pytest.raises(WorkspaceError, match="non-symlink"):
        manager.resolve("workspace-01")


def test_workspace_manager_rejects_traversal_and_absolute_ids(
    tmp_path: Path,
) -> None:
    manager = WorkspaceManager(tmp_path / "workspace-root")

    for workspace_id in ("../escape", "/etc", "a/b", ""):
        with pytest.raises(ValueError, match="identifier"):
            manager.resolve(workspace_id)
