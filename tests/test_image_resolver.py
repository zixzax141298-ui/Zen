"""Security and contract tests for local OCI image resolution."""

from __future__ import annotations

from pathlib import Path

import pytest

from zen.sandbox.image_resolver import (
    ImageArtifact,
    ImageResolutionError,
    ImageResolver,
    LocalImageResolver,
)

_DIGEST = "sha256:" + "a" * 64


def _resolver(root: Path, reference: str = "python:3.12-slim") -> LocalImageResolver:
    return LocalImageResolver(
        root,
        {reference: ImageArtifact("layers/python/rootfs", _DIGEST)},
    )


def test_resolves_only_preprovisioned_exact_reference(tmp_path: Path) -> None:
    rootfs = tmp_path / "layers" / "python" / "rootfs"
    rootfs.mkdir(parents=True)
    (rootfs / "bin").mkdir()
    resolver = _resolver(tmp_path)

    resolved = resolver.resolve("python:3.12-slim")

    assert isinstance(resolver, ImageResolver)
    assert resolved.reference == "python:3.12-slim"
    assert resolved.content_digest == _DIGEST
    assert resolved.rootfs_path == rootfs.resolve()


def test_rejects_unknown_image_without_network_fallback(tmp_path: Path) -> None:
    (tmp_path / "layers" / "python" / "rootfs").mkdir(parents=True)
    resolver = _resolver(tmp_path)

    with pytest.raises(ImageResolutionError, match="not present"):
        resolver.resolve("alpine:latest")


def test_rejects_symlinked_rootfs_component(tmp_path: Path) -> None:
    outside = tmp_path / "outside"
    outside.mkdir()
    layers = tmp_path / "layers"
    layers.mkdir()
    (layers / "python").symlink_to(outside, target_is_directory=True)
    resolver = _resolver(tmp_path)

    with pytest.raises(ImageResolutionError, match="symlink"):
        resolver.resolve("python:3.12-slim")


def test_rejects_symlinked_rootfs_leaf(tmp_path: Path) -> None:
    outside = tmp_path / "outside"
    outside.mkdir()
    (tmp_path / "layers" / "python").mkdir(parents=True)
    (tmp_path / "layers" / "python" / "rootfs").symlink_to(
        outside, target_is_directory=True
    )
    resolver = _resolver(tmp_path)

    with pytest.raises(ImageResolutionError, match="symlink"):
        resolver.resolve("python:3.12-slim")


def test_rejects_artifact_path_traversal() -> None:
    with pytest.raises(ValueError, match="traversal-free"):
        ImageArtifact("../outside/rootfs", _DIGEST)
    with pytest.raises(ValueError, match="traversal-free"):
        ImageArtifact("/etc/rootfs", _DIGEST)


@pytest.mark.parametrize(
    "digest", ["sha256:abc", "sha512:" + "a" * 128, "sha256:" + "A" * 64]
)
def test_rejects_invalid_content_digest(digest: str) -> None:
    with pytest.raises(ValueError, match="sha256 digest"):
        ImageArtifact("layers/python/rootfs", digest)


def test_rejects_symlinked_image_store_root(tmp_path: Path) -> None:
    real_root = tmp_path / "real"
    real_root.mkdir()
    link = tmp_path / "link"
    link.symlink_to(real_root, target_is_directory=True)

    with pytest.raises(ImageResolutionError, match="real directory"):
        _resolver(link)


def test_artifact_mapping_is_snapshotted(tmp_path: Path) -> None:
    (tmp_path / "layers" / "python" / "rootfs").mkdir(parents=True)
    artifacts = {"python:3.12-slim": ImageArtifact("layers/python/rootfs", _DIGEST)}
    resolver = LocalImageResolver(tmp_path, artifacts)
    artifacts.clear()

    assert resolver.resolve("python:3.12-slim").content_digest == _DIGEST


def test_rejects_non_directory_rootfs(tmp_path: Path) -> None:
    path = tmp_path / "layers" / "python" / "rootfs"
    path.parent.mkdir(parents=True)
    path.write_text("not a rootfs", encoding="utf-8")
    resolver = _resolver(tmp_path)

    with pytest.raises(ImageResolutionError, match="must be a directory"):
        resolver.resolve("python:3.12-slim")
