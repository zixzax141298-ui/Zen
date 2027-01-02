from __future__ import annotations

import json
import os
from pathlib import Path

import pytest

from zen.sandbox.execution_backend import ExecutionResourceSpec
from zen.sandbox.image_resolver import ResolvedImage
from zen.sandbox.oci_lifecycle_bundle import (
    OCIBundleError,
    build_no_root_sandbox_config,
    build_workload_container_config,
    validate_init_process,
    write_lifecycle_bundle,
)

_DIGEST = "sha256:" + "b" * 64


def _image(tmp_path: Path) -> ResolvedImage:
    rootfs = tmp_path / "image-store" / "python" / "rootfs"
    executable = rootfs / "usr" / "bin" / "sleep"
    executable.parent.mkdir(parents=True)
    executable.write_bytes(b"trusted-init-fixture")
    executable.chmod(0o755)
    return ResolvedImage("python:3.12-slim", _DIGEST, rootfs.resolve())


def _resources() -> ExecutionResourceSpec:
    return ExecutionResourceSpec(
        cpu_millicores=500,
        memory_bytes=256 * 1024 * 1024,
        pids_limit=64,
        disk_bytes=1024 * 1024 * 1024,
        timeout_seconds=30,
    )


def test_no_root_sandbox_bundle_has_no_process_or_root() -> None:
    config = build_no_root_sandbox_config("zen-test-1")

    assert config == {"ociVersion": "1.0.2"}
    assert "process" not in config
    assert "root" not in config


def test_workload_bundle_joins_existing_sandbox_and_uses_absolute_rootfs(
    tmp_path: Path,
) -> None:
    image = _image(tmp_path)
    workspace = tmp_path / "workspaces" / "workspace-01"
    workspace.mkdir(parents=True)

    config = build_workload_container_config(
        sandbox_id="zen-test-1",
        image=image,
        workspace_path=workspace,
        resources=_resources(),
    )

    assert config["annotations"] == {
        "io.kubernetes.cri.container-type": "container",
        "io.kubernetes.cri.sandbox-id": "zen-test-1",
    }
    assert config["root"] == {"path": str(image.rootfs_path), "readonly": True}
    assert config["process"]["args"] == ["/usr/bin/sleep", "infinity"]
    assert config["process"]["user"] == {
        "uid": 65534,
        "gid": 65534,
        "additionalGids": [],
    }
    assert config["linux"]["resources"] == {
        "cpu": {"quota": 50_000, "period": 100_000},
        "memory": {
            "limit": 256 * 1024 * 1024,
            "swap": 256 * 1024 * 1024,
        },
        "pids": {"limit": 64},
    }
    workspace_mount = next(
        mount for mount in config["mounts"] if mount["destination"] == "/workspace"
    )
    assert workspace_mount["source"] == str(workspace.resolve())
    assert "noexec" in workspace_mount["options"]


def test_init_process_must_be_regular_executable_inside_rootfs(
    tmp_path: Path,
) -> None:
    image = _image(tmp_path)
    assert validate_init_process(image) == ("/usr/bin/sleep", "infinity")

    with pytest.raises(OCIBundleError, match="unavailable"):
        validate_init_process(image, ("/usr/bin/missing", "infinity"))

    non_executable = image.rootfs_path / "usr" / "bin" / "not-executable"
    non_executable.write_text("not executable", encoding="utf-8")
    non_executable.chmod(0o600)
    with pytest.raises(OCIBundleError, match="regular executable"):
        validate_init_process(image, ("/usr/bin/not-executable",))


def test_init_process_rejects_symlink_escape(tmp_path: Path) -> None:
    image = _image(tmp_path)
    outside = tmp_path / "outside-init"
    outside.write_bytes(b"outside")
    outside.chmod(0o755)
    link = image.rootfs_path / "usr" / "bin" / "escape"
    link.symlink_to(outside)

    with pytest.raises(OCIBundleError, match="unavailable"):
        validate_init_process(image, ("/usr/bin/escape",))


def test_workload_bundle_rejects_symlinked_workspace(tmp_path: Path) -> None:
    image = _image(tmp_path)
    workspace = tmp_path / "real-workspace"
    workspace.mkdir()
    link = tmp_path / "workspace-link"
    link.symlink_to(workspace, target_is_directory=True)

    with pytest.raises(OCIBundleError, match="real directory"):
        build_workload_container_config(
            sandbox_id="zen-test-1",
            image=image,
            workspace_path=link,
            resources=_resources(),
        )


@pytest.mark.parametrize("guest_path", ["/", "relative", "/workspace/../etc", "//workspace"])
def test_workload_bundle_rejects_unsafe_guest_mount_path(
    tmp_path: Path, guest_path: str
) -> None:
    image = _image(tmp_path)
    workspace = tmp_path / "workspace"
    workspace.mkdir()

    with pytest.raises(OCIBundleError):
        build_workload_container_config(
            sandbox_id="zen-test-1",
            image=image,
            workspace_path=workspace,
            resources=_resources(),
            guest_workspace_path=guest_path,
        )


def test_bundle_writer_publishes_config_exclusively(tmp_path: Path) -> None:
    bundle = tmp_path / "bundle"
    bundle.mkdir()
    config = build_no_root_sandbox_config("zen-test-1")

    result = write_lifecycle_bundle(bundle, config)

    assert result == bundle / "config.json"
    assert json.loads(result.read_text(encoding="utf-8")) == config
    assert result.stat().st_mode & 0o777 == 0o600
    with pytest.raises(OCIBundleError, match="refusing overwrite"):
        write_lifecycle_bundle(bundle, config)


def test_bundle_writer_rejects_symlinked_bundle(tmp_path: Path) -> None:
    real = tmp_path / "real"
    real.mkdir()
    link = tmp_path / "link"
    link.symlink_to(real, target_is_directory=True)

    with pytest.raises(OCIBundleError, match="real directory"):
        write_lifecycle_bundle(link, build_no_root_sandbox_config("zen-test-1"))
