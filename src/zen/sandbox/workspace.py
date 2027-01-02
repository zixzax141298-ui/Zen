"""Persistent, per-sandbox workspace storage with conservative path checks.

The workspace root must be a service-owned directory that is not writable by
untrusted workloads. This module is not a substitute for host mount isolation.
"""

from __future__ import annotations

import os
import re
import stat
import uuid
from pathlib import Path

_WORKSPACE_ID = re.compile(r"[A-Za-z0-9][A-Za-z0-9_-]{0,63}\Z")


class WorkspaceError(RuntimeError):
    """A workspace operation could not be completed safely."""


class WorkspaceManager:
    """Manage durable workspace directories beneath a trusted host root."""

    def __init__(self, root: str | Path, *, max_file_bytes: int = 8 * 1024 * 1024):
        if type(max_file_bytes) is not int or max_file_bytes <= 0:
            raise ValueError("max_file_bytes must be a positive integer")
        raw_root = Path(root).expanduser()
        try:
            raw_root.mkdir(mode=0o700, parents=True, exist_ok=True)
            root_info = raw_root.lstat()
        except OSError as exc:
            raise WorkspaceError("workspace root is unavailable") from exc
        if not stat.S_ISDIR(root_info.st_mode) or stat.S_ISLNK(root_info.st_mode):
            raise WorkspaceError("workspace root must be a real directory")
        try:
            self.root = raw_root.resolve(strict=True)
        except (OSError, RuntimeError, ValueError) as exc:
            raise WorkspaceError("workspace root cannot be resolved safely") from exc
        self.max_file_bytes = max_file_bytes

    @staticmethod
    def _validate_id(workspace_id: str) -> str:
        if type(workspace_id) is not str or not _WORKSPACE_ID.fullmatch(workspace_id):
            raise ValueError("invalid workspace identifier")
        return workspace_id

    def create(self, workspace_id: str) -> Path:
        workspace_id = self._validate_id(workspace_id)
        path = self.root / workspace_id
        try:
            path.mkdir(mode=0o700)
        except FileExistsError:
            raise WorkspaceError("workspace already exists") from None
        return path

    def _workspace(self, workspace_id: str) -> Path:
        workspace_id = self._validate_id(workspace_id)
        path = self.root / workspace_id
        try:
            info = path.lstat()
        except OSError:
            raise WorkspaceError("workspace is unavailable") from None
        if not stat.S_ISDIR(info.st_mode) or stat.S_ISLNK(info.st_mode):
            raise WorkspaceError("workspace must be a non-symlink directory")
        if path.resolve(strict=True).parent != self.root:
            raise WorkspaceError("workspace escaped the configured root")
        return path

    def resolve(self, workspace_id: str, relative_path: str | Path = ".") -> Path:
        workspace = self._workspace(workspace_id)
        candidate = Path(relative_path)
        if candidate.is_absolute() or any(
            part in ("..", "") for part in candidate.parts
        ):
            raise WorkspaceError("workspace path must be relative and traversal-free")
        target = workspace / candidate
        try:
            resolved = target.resolve(strict=False)
            resolved.relative_to(workspace.resolve(strict=True))
        except (OSError, RuntimeError, ValueError):
            raise WorkspaceError("workspace path escapes its boundary") from None
        current = workspace
        for part in candidate.parts:
            current = current / part
            if current.exists() or current.is_symlink():
                if current.is_symlink():
                    raise WorkspaceError("workspace symlinks are not permitted")
        return resolved

    def mkdir(self, workspace_id: str, relative_path: str) -> Path:
        target = self.resolve(workspace_id, relative_path)
        target.mkdir(mode=0o700, parents=True, exist_ok=True)
        if target.is_symlink() or not target.is_dir():
            raise WorkspaceError("workspace directory is not safe")
        return target

    def write_file(self, workspace_id: str, relative_path: str, data: bytes) -> Path:
        if type(data) is not bytes:
            raise TypeError("workspace data must be bytes")
        if len(data) > self.max_file_bytes:
            raise WorkspaceError("workspace file exceeds configured size limit")
        target = self.resolve(workspace_id, relative_path)
        if target == self._workspace(workspace_id):
            raise WorkspaceError("workspace file path is required")
        target.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
        if target.is_symlink():
            raise WorkspaceError("workspace symlinks are not permitted")
        temporary = target.parent / f".zen-tmp-{uuid.uuid4().hex}"
        flags = os.O_WRONLY | os.O_CREAT | os.O_EXCL
        if hasattr(os, "O_NOFOLLOW"):
            flags |= os.O_NOFOLLOW
        descriptor = os.open(temporary, flags, 0o600)
        try:
            with os.fdopen(descriptor, "wb") as stream:
                stream.write(data)
                stream.flush()
                os.fsync(stream.fileno())
            if target.is_symlink():
                raise WorkspaceError("workspace symlinks are not permitted")
            os.replace(temporary, target)
        finally:
            try:
                temporary.unlink()
            except FileNotFoundError:
                pass
        return target

    def read_file(self, workspace_id: str, relative_path: str) -> bytes:
        target = self.resolve(workspace_id, relative_path)
        try:
            info = target.lstat()
            if not stat.S_ISREG(info.st_mode) or stat.S_ISLNK(info.st_mode):
                raise WorkspaceError("workspace target must be a regular file")
            if info.st_size > self.max_file_bytes:
                raise WorkspaceError("workspace file exceeds configured size limit")
            flags = os.O_RDONLY
            if hasattr(os, "O_NOFOLLOW"):
                flags |= os.O_NOFOLLOW
            descriptor = os.open(target, flags)
            with os.fdopen(descriptor, "rb") as stream:
                data = stream.read(self.max_file_bytes + 1)
        except OSError:
            raise WorkspaceError("workspace file is unavailable") from None
        if len(data) > self.max_file_bytes:
            raise WorkspaceError("workspace file exceeds configured size limit")
        return data

    def delete(self, workspace_id: str) -> None:
        workspace = self._workspace(workspace_id)
        # Recursive deletion is intentionally not provided: callers must use a
        # separately reviewed cleanup adapter with mount/process ownership proof.
        try:
            workspace.rmdir()
        except OSError:
            raise WorkspaceError(
                "workspace is not empty or cannot be removed"
            ) from None
