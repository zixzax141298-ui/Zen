"""Resolve OCI image references to pre-provisioned, trusted root filesystems.

This first-stage resolver is deliberately local-only: it never pulls images,
executes helpers, or accepts filesystem paths from an execution request. The
artifact mapping and image store are trusted service configuration. The
resolver validates path containment and rejects symlinked path components,
but does not independently verify image content digests or filesystem
immutability; those require a separately reviewed import/store pipeline.
"""

from __future__ import annotations

import re
import stat
from dataclasses import dataclass
from pathlib import Path, PurePosixPath
from types import MappingProxyType
from typing import Mapping, Protocol, runtime_checkable

_IMAGE_REFERENCE = re.compile(r"[A-Za-z0-9][A-Za-z0-9._/:@+-]{0,254}\\Z")
_SHA256_DIGEST = re.compile(r"sha256:[0-9a-f]{64}\\Z")


class ImageResolutionError(RuntimeError):
    """An image reference cannot be resolved safely from the trusted store."""


@dataclass(frozen=True, slots=True)
class ImageArtifact:
    """Trusted import metadata for one exact image reference.

    ``rootfs_relative_path`` is relative to the configured image-store root.
    ``content_digest`` must be supplied by the trusted image-import pipeline;
    this resolver validates its syntax but does not recompute it.
    """

    rootfs_relative_path: str
    content_digest: str

    def __post_init__(self) -> None:
        if type(self.rootfs_relative_path) is not str or not self.rootfs_relative_path:
            raise ValueError("rootfs_relative_path must be a non-empty relative path")
        relative = PurePosixPath(self.rootfs_relative_path)
        if (
            relative.is_absolute()
            or str(relative) != self.rootfs_relative_path
            or any(part in {"", ".", ".."} for part in relative.parts)
            or "\\\\" in self.rootfs_relative_path
            or "\\x00" in self.rootfs_relative_path
        ):
            raise ValueError(
                "rootfs_relative_path must be normalized and traversal-free"
            )
        if type(self.content_digest) is not str or not _SHA256_DIGEST.fullmatch(
            self.content_digest
        ):
            raise ValueError("content_digest must be a lowercase sha256 digest")


@dataclass(frozen=True, slots=True)
class ResolvedImage:
    """Resolved image metadata and a service-owned rootfs directory."""

    reference: str
    content_digest: str
    rootfs_path: Path

    def __post_init__(self) -> None:
        if type(self.reference) is not str or not _IMAGE_REFERENCE.fullmatch(
            self.reference
        ):
            raise ValueError("reference is invalid")
        if type(self.content_digest) is not str or not _SHA256_DIGEST.fullmatch(
            self.content_digest
        ):
            raise ValueError("content_digest is invalid")
        if not isinstance(self.rootfs_path, Path) or not self.rootfs_path.is_absolute():
            raise ValueError("rootfs_path must be an absolute Path")


@runtime_checkable
class ImageResolver(Protocol):
    """Resolve exact image references without trusting caller-supplied paths."""

    def resolve(self, image_reference: str) -> ResolvedImage:
        """Return a pre-provisioned rootfs or raise ImageResolutionError."""
        ...


class LocalImageResolver:
    """Resolve image references from an administrator-provisioned local store.

    The image store must be writable only by the trusted import/service
    boundary. This class rejects symlinks in the configured rootfs path and
    ensures that the selected rootfs remains beneath the store root. It does
    not pull, unpack, hash, chmod, or otherwise mutate image contents.
    """

    def __init__(
        self,
        image_store_root: str | Path,
        artifacts: Mapping[str, ImageArtifact],
    ) -> None:
        if not isinstance(artifacts, Mapping):
            raise TypeError("artifacts must be a mapping")
        configured: dict[str, ImageArtifact] = {}
        for reference, artifact in artifacts.items():
            if type(reference) is not str or not _IMAGE_REFERENCE.fullmatch(reference):
                raise ValueError("artifact mapping contains an invalid image reference")
            if type(artifact) is not ImageArtifact:
                raise TypeError(
                    "artifact mapping values must be ImageArtifact instances"
                )
            configured[reference] = artifact
        try:
            raw_root = Path(image_store_root).expanduser()
            root_info = raw_root.lstat()
            if not stat.S_ISDIR(root_info.st_mode) or stat.S_ISLNK(root_info.st_mode):
                raise ImageResolutionError("image store root must be a real directory")
            root = raw_root.resolve(strict=True)
        except ImageResolutionError:
            raise
        except (OSError, RuntimeError, TypeError, ValueError) as exc:
            raise ImageResolutionError("image store root is unavailable") from exc
        self._root = root
        self._artifacts = MappingProxyType(configured)

    @staticmethod
    def _resolve_without_symlinks(root: Path, relative_path: str) -> Path:
        current = root
        parts = PurePosixPath(relative_path).parts
        for index, component in enumerate(parts):
            current = current / component
            try:
                info = current.lstat()
            except OSError as exc:
                raise ImageResolutionError("image rootfs path is unavailable") from exc
            if stat.S_ISLNK(info.st_mode):
                raise ImageResolutionError("image rootfs path contains a symlink")
            if index < len(parts) - 1 and not stat.S_ISDIR(info.st_mode):
                raise ImageResolutionError("image rootfs parent is not a directory")
        try:
            resolved = current.resolve(strict=True)
            resolved.relative_to(root)
        except (OSError, RuntimeError, ValueError) as exc:
            raise ImageResolutionError(
                "image rootfs escaped the configured store"
            ) from exc
        if not stat.S_ISDIR(current.lstat().st_mode):
            raise ImageResolutionError("image rootfs must be a directory")
        return resolved

    def resolve(self, image_reference: str) -> ResolvedImage:
        if type(image_reference) is not str or not _IMAGE_REFERENCE.fullmatch(
            image_reference
        ):
            raise ImageResolutionError("image reference is invalid")
        artifact = self._artifacts.get(image_reference)
        if artifact is None:
            raise ImageResolutionError(
                "image reference is not present in the trusted store"
            )
        rootfs = self._resolve_without_symlinks(
            self._root, artifact.rootfs_relative_path
        )
        return ResolvedImage(
            reference=image_reference,
            content_digest=artifact.content_digest,
            rootfs_path=rootfs,
        )
