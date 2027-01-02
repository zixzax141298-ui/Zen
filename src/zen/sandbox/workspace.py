"""Persistent workspace storage with descriptor-relative filesystem access.

Path-returning helpers are advisory only. Security-sensitive reads and writes
walk directories from an already-open workspace root using dir_fd and
O_NOFOLLOW, so replacing a path component with a symlink cannot redirect an
operation outside the workspace.
"""

from __future__ import annotations

import os
import re
import stat
import uuid
from pathlib import Path

_WORKSPACE_ID = re.compile(r"zen-[A-Za-z0-9_-]{1,58}\Z")


class WorkspaceError(RuntimeError):
    """A workspace operation could not be completed safely."""


class WorkspaceManager:
    """Manage durable workspace directories beneath a trusted host root."""

    def __init__(self, root: str | Path, *, max_file_bytes: int = 8 * 1024 * 1024):
        if type(max_file_bytes) is not int or max_file_bytes <= 0:
            raise ValueError("max_file_bytes must be a positive integer")
        if not hasattr(os, "O_NOFOLLOW") or not hasattr(os, "O_DIRECTORY"):
            raise WorkspaceError(
                "safe workspace access requires O_NOFOLLOW and O_DIRECTORY"
            )
        raw_root = Path(root).expanduser()
        try:
            raw_root.mkdir(mode=0o700, parents=True, exist_ok=True)
            root_info = raw_root.lstat()
        except OSError:
            raise WorkspaceError("workspace root is unavailable") from None
        if not stat.S_ISDIR(root_info.st_mode) or stat.S_ISLNK(root_info.st_mode):
            raise WorkspaceError("workspace root must be a real directory")
        try:
            self.root = raw_root.resolve(strict=True)
        except (OSError, RuntimeError, ValueError):
            raise WorkspaceError("workspace root cannot be resolved safely") from None
        flags = os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW
        if hasattr(os, "O_CLOEXEC"):
            flags |= os.O_CLOEXEC
        descriptor = None
        try:
            descriptor = os.open(self.root, flags)
            info = os.fstat(descriptor)
            if not stat.S_ISDIR(info.st_mode):
                raise WorkspaceError("workspace root must be a real directory")
            if info.st_uid != os.geteuid():
                raise WorkspaceError("workspace root must be owned by the service user")
            if stat.S_IMODE(info.st_mode) & 0o022:
                raise WorkspaceError(
                    "workspace root must not be group- or world-writable"
                )
            self._root_fd = descriptor
            descriptor = None
        except WorkspaceError:
            if descriptor is not None:
                os.close(descriptor)
            raise
        except OSError:
            if descriptor is not None:
                os.close(descriptor)
            raise WorkspaceError("workspace root cannot be opened safely") from None
        self.max_file_bytes = max_file_bytes

    def close(self) -> None:
        """Close the pinned workspace-root descriptor."""
        descriptor = getattr(self, "_root_fd", None)
        if descriptor is not None:
            self._root_fd = None
            os.close(descriptor)

    def _require_root_fd(self) -> int:
        """Return the pinned root descriptor or fail after close()."""
        descriptor = getattr(self, "_root_fd", None)
        if type(descriptor) is not int:
            raise WorkspaceError("workspace manager is closed")
        return descriptor

    @staticmethod
    def _validate_id(workspace_id: str) -> str:
        if type(workspace_id) is not str or not _WORKSPACE_ID.fullmatch(workspace_id):
            raise ValueError("invalid workspace identifier")
        return workspace_id

    @staticmethod
    def _parts(relative_path: str | Path) -> tuple[str, ...]:
        try:
            candidate = Path(relative_path)
        except (TypeError, ValueError):
            raise WorkspaceError("workspace path must be relative") from None
        if candidate.is_absolute() or any(part == ".." for part in candidate.parts):
            raise WorkspaceError("workspace path must be relative and traversal-free")
        return tuple(part for part in candidate.parts if part not in ("", "."))

    @staticmethod
    def _directory_flags() -> int:
        flags = os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW
        if hasattr(os, "O_CLOEXEC"):
            flags |= os.O_CLOEXEC
        return flags

    def _open_workspace_fd(self, workspace_id: str) -> int:
        self._validate_id(workspace_id)
        root_fd = self._require_root_fd()
        descriptor = None
        try:
            descriptor = os.open(workspace_id, self._directory_flags(), dir_fd=root_fd)
            info = os.fstat(descriptor)
            if not stat.S_ISDIR(info.st_mode):
                raise WorkspaceError("workspace must be a non-symlink directory")
            if info.st_uid != os.geteuid():
                raise WorkspaceError("workspace must be owned by the service user")
            if stat.S_IMODE(info.st_mode) & 0o077:
                raise WorkspaceError("workspace permissions must be private (0700)")
            result = descriptor
            descriptor = None
            return result
        except WorkspaceError:
            if descriptor is not None:
                os.close(descriptor)
            raise
        except OSError:
            if descriptor is not None:
                os.close(descriptor)
            raise WorkspaceError("workspace is unavailable") from None

    def _open_parent_fd(
        self, workspace_id: str, relative_path: str | Path, *, create: bool
    ) -> tuple[int, str]:
        parts = self._parts(relative_path)
        if not parts:
            raise WorkspaceError("workspace file path is required")
        descriptor = self._open_workspace_fd(workspace_id)
        try:
            for part in parts[:-1]:
                if create:
                    try:
                        os.mkdir(part, mode=0o700, dir_fd=descriptor)
                    except FileExistsError:
                        pass
                child = os.open(part, self._directory_flags(), dir_fd=descriptor)
                os.close(descriptor)
                descriptor = child
            return descriptor, parts[-1]
        except (OSError, WorkspaceError):
            os.close(descriptor)
            raise WorkspaceError("workspace parent is unavailable or unsafe") from None

    def create(self, workspace_id: str) -> Path:
        workspace_id = self._validate_id(workspace_id)
        root_fd = self._require_root_fd()
        try:
            os.mkdir(workspace_id, mode=0o700, dir_fd=root_fd)
        except FileExistsError:
            raise WorkspaceError("workspace already exists") from None
        except OSError:
            raise WorkspaceError("workspace could not be created") from None
        descriptor = self._open_workspace_fd(workspace_id)
        os.close(descriptor)
        return self.root / workspace_id

    def _workspace(self, workspace_id: str) -> Path:
        workspace_id = self._validate_id(workspace_id)
        descriptor = self._open_workspace_fd(workspace_id)
        os.close(descriptor)
        return self.root / workspace_id

    def resolve(self, workspace_id: str, relative_path: str | Path = ".") -> Path:
        """Return a display path after a best-effort check.

        Do not use this returned pathname for security-sensitive I/O. Use
        read_file, write_file, or mkdir, which perform descriptor-relative I/O.
        """
        workspace = self._workspace(workspace_id)
        parts = self._parts(relative_path)
        current = workspace
        for index, part in enumerate(parts):
            current = current / part
            try:
                info = current.lstat()
            except FileNotFoundError:
                continue
            except OSError:
                raise WorkspaceError("workspace path is unavailable") from None
            if stat.S_ISLNK(info.st_mode):
                raise WorkspaceError("workspace symlinks are not permitted")
            if index < len(parts) - 1 and not stat.S_ISDIR(info.st_mode):
                raise WorkspaceError("workspace parent must be a directory")
        return current

    def mkdir(self, workspace_id: str, relative_path: str) -> Path:
        parts = self._parts(relative_path)
        if not parts:
            raise WorkspaceError("workspace directory path is required")
        descriptor = self._open_workspace_fd(workspace_id)
        try:
            for part in parts:
                try:
                    os.mkdir(part, mode=0o700, dir_fd=descriptor)
                except FileExistsError:
                    pass
                child = os.open(part, self._directory_flags(), dir_fd=descriptor)
                os.close(descriptor)
                descriptor = child
        except OSError:
            raise WorkspaceError(
                "workspace directory is unavailable or unsafe"
            ) from None
        finally:
            if descriptor is not None:
                os.close(descriptor)
        return self.root / workspace_id / Path(*parts)

    def write_file(self, workspace_id: str, relative_path: str, data: bytes) -> Path:
        if type(data) is not bytes:
            raise TypeError("workspace data must be bytes")
        if len(data) > self.max_file_bytes:
            raise WorkspaceError("workspace file exceeds configured size limit")
        parent_fd, filename = self._open_parent_fd(
            workspace_id, relative_path, create=True
        )
        temporary = f".zen-tmp-{uuid.uuid4().hex}"
        flags = os.O_WRONLY | os.O_CREAT | os.O_EXCL | os.O_NOFOLLOW
        if hasattr(os, "O_CLOEXEC"):
            flags |= os.O_CLOEXEC
        try:
            try:
                existing = os.stat(filename, dir_fd=parent_fd, follow_symlinks=False)
            except FileNotFoundError:
                existing = None
            if existing is not None and not stat.S_ISREG(existing.st_mode):
                raise WorkspaceError("workspace target must be a regular file")
            descriptor = os.open(temporary, flags, 0o600, dir_fd=parent_fd)
            try:
                with os.fdopen(descriptor, "wb") as stream:
                    stream.write(data)
                    stream.flush()
                    os.fsync(stream.fileno())
                os.replace(
                    temporary,
                    filename,
                    src_dir_fd=parent_fd,
                    dst_dir_fd=parent_fd,
                )
            except Exception:
                try:
                    os.unlink(temporary, dir_fd=parent_fd)
                except FileNotFoundError:
                    pass
                raise
        except WorkspaceError:
            raise
        except OSError:
            raise WorkspaceError("workspace file could not be written safely") from None
        finally:
            os.close(parent_fd)
        return self.root / workspace_id / Path(relative_path)

    def read_file(self, workspace_id: str, relative_path: str) -> bytes:
        parent_fd, filename = self._open_parent_fd(
            workspace_id, relative_path, create=False
        )
        flags = os.O_RDONLY | os.O_NOFOLLOW
        if hasattr(os, "O_CLOEXEC"):
            flags |= os.O_CLOEXEC
        try:
            descriptor = os.open(filename, flags, dir_fd=parent_fd)
            with os.fdopen(descriptor, "rb") as stream:
                info = os.fstat(stream.fileno())
                if not stat.S_ISREG(info.st_mode):
                    raise WorkspaceError("workspace target must be a regular file")
                if info.st_size > self.max_file_bytes:
                    raise WorkspaceError("workspace file exceeds configured size limit")
                data = stream.read(self.max_file_bytes + 1)
        except WorkspaceError:
            raise
        except OSError:
            raise WorkspaceError("workspace file is unavailable or unsafe") from None
        finally:
            os.close(parent_fd)
        if len(data) > self.max_file_bytes:
            raise WorkspaceError("workspace file exceeds configured size limit")
        return data

    def delete(self, workspace_id: str) -> None:
        workspace_id = self._validate_id(workspace_id)
        root_fd = self._require_root_fd()
        descriptor = self._open_workspace_fd(workspace_id)
        os.close(descriptor)
        try:
            os.rmdir(workspace_id, dir_fd=root_fd)
        except OSError:
            raise WorkspaceError(
                "workspace is not empty or cannot be removed"
            ) from None
