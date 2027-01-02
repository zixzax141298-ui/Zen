"""Fail-closed ext4/XFS project-quota providers for ZEN workspaces.

Providers assign each canonical workspace path a stable project ID in a
service-owned registry, apply project inheritance, set a hard block limit,
and independently read back project membership and quota limits. They never
enable quota mount options or change host mount configuration.
"""

from __future__ import annotations

import fcntl
import json
import os
import re
import shutil
import stat
import subprocess
import tempfile
from pathlib import Path
from typing import Callable

from .byoc_capabilities import LinuxBYOCCapabilityProbe, StorageHostCapabilities
from .gvisor_execution_backend import WorkspaceQuotaEvidence


class XfsProjectQuotaError(RuntimeError):
    """Project quota could not be safely applied or verified."""


class JsonProjectIdRegistry:
    """Durable, process-safe mapping from canonical workspace paths to IDs."""

    def __init__(
        self,
        path: str | Path,
        *,
        first_id: int = 1_000_000_000,
        last_id: int = 1_999_999_999,
    ) -> None:
        self._path = Path(path)
        self._first_id = first_id
        self._last_id = last_id
        if (
            type(first_id) is not int
            or type(last_id) is not int
            or first_id < 1
            or last_id < first_id
            or last_id > 0xFFFFFFFF
        ):
            raise ValueError("project ID range is invalid")

    def get_or_allocate(self, workspace_path: Path) -> int:
        raw_workspace = Path(workspace_path).expanduser()
        info = raw_workspace.lstat()
        if stat.S_ISLNK(info.st_mode) or not stat.S_ISDIR(info.st_mode):
            raise XfsProjectQuotaError("workspace must be a real directory")
        workspace = raw_workspace.resolve(strict=True)
        if re.fullmatch(r"/[A-Za-z0-9_./-]+", str(workspace)) is None:
            raise XfsProjectQuotaError("workspace path contains unsupported characters")
        parent = self._path.parent
        parent_info = parent.lstat()
        if (
            stat.S_ISLNK(parent_info.st_mode)
            or not stat.S_ISDIR(parent_info.st_mode)
            or parent_info.st_uid != os.geteuid()
            or parent_info.st_mode & 0o022
        ):
            raise XfsProjectQuotaError("project registry directory is not trusted")

        lock_path = self._path.with_name(self._path.name + ".lock")
        flags = os.O_CREAT | os.O_RDWR | getattr(os, "O_NOFOLLOW", 0)
        lock_fd = os.open(lock_path, flags, 0o600)
        try:
            lock_info = os.fstat(lock_fd)
            if (
                not stat.S_ISREG(lock_info.st_mode)
                or lock_info.st_uid != os.geteuid()
                or lock_info.st_mode & 0o077
            ):
                raise XfsProjectQuotaError("project registry lock is not trusted")
            fcntl.flock(lock_fd, fcntl.LOCK_EX)
            mapping: dict[str, int] = {}
            if self._path.exists() or self._path.is_symlink():
                file_info = self._path.lstat()
                if (
                    stat.S_ISLNK(file_info.st_mode)
                    or not stat.S_ISREG(file_info.st_mode)
                    or file_info.st_uid != os.geteuid()
                    or file_info.st_mode & 0o077
                ):
                    raise XfsProjectQuotaError("project registry file is not trusted")
                try:
                    payload = json.loads(self._path.read_text(encoding="utf-8"))
                    if (
                        payload.get("version") != 1
                        or type(payload.get("paths")) is not dict
                    ):
                        raise ValueError("invalid registry schema")
                    mapping = payload["paths"]
                    if any(
                        type(key) is not str or type(value) is not int
                        for key, value in mapping.items()
                    ):
                        raise ValueError("invalid registry entries")
                    if any(
                        not self._first_id <= value <= self._last_id
                        for value in mapping.values()
                    ):
                        raise ValueError("registered project ID is outside its range")
                    if len(set(mapping.values())) != len(mapping):
                        raise ValueError("duplicate project IDs")
                except (OSError, ValueError, TypeError, AttributeError) as exc:
                    raise XfsProjectQuotaError("project registry is corrupt") from exc

            key = str(workspace)
            existing = mapping.get(key)
            if existing is not None:
                return existing
            used = set(mapping.values())
            project_id = self._first_id
            while project_id in used and project_id <= self._last_id:
                project_id += 1
            if project_id > self._last_id:
                raise XfsProjectQuotaError("project ID registry is exhausted")
            mapping[key] = project_id
            self._write_registry(mapping, parent)
            return project_id
        finally:
            fcntl.flock(lock_fd, fcntl.LOCK_UN)
            os.close(lock_fd)

    def _write_registry(self, mapping: dict[str, int], parent: Path) -> None:
        payload = json.dumps({"version": 1, "paths": mapping}, sort_keys=True) + "\n"
        fd, temporary_name = tempfile.mkstemp(prefix=".project-ids-", dir=parent)
        temporary = Path(temporary_name)
        try:
            os.fchmod(fd, 0o600)
            with os.fdopen(fd, "w", encoding="utf-8") as stream:
                stream.write(payload)
                stream.flush()
                os.fsync(stream.fileno())
            os.replace(temporary, self._path)
            directory_fd = os.open(parent, os.O_RDONLY | getattr(os, "O_DIRECTORY", 0))
            try:
                os.fsync(directory_fd)
            finally:
                os.close(directory_fd)
        finally:
            try:
                temporary.unlink()
            except FileNotFoundError:
                pass


CommandRunner = Callable[..., subprocess.CompletedProcess[str]]


class XfsProjectQuotaProvider:
    """Apply and independently read back aggregate workspace limits on XFS."""

    def __init__(
        self,
        registry: JsonProjectIdRegistry,
        *,
        command_runner: CommandRunner = subprocess.run,
        xfs_quota: str = "xfs_quota",
        timeout_seconds: float = 30.0,
    ) -> None:
        self._registry = registry
        self._run = command_runner
        self._xfs_quota = xfs_quota
        self._timeout = timeout_seconds

    def apply_and_verify(
        self, workspace_path: Path, quota_bytes: int
    ) -> WorkspaceQuotaEvidence:
        if type(quota_bytes) is not int or quota_bytes < 1024:
            raise XfsProjectQuotaError("quota must be at least one 1-KiB block")
        raw_workspace = Path(workspace_path).expanduser()
        info = raw_workspace.lstat()
        if stat.S_ISLNK(info.st_mode) or not stat.S_ISDIR(info.st_mode):
            raise XfsProjectQuotaError("workspace must be a real directory")
        workspace = raw_workspace.resolve(strict=True)
        if re.fullmatch(r"/[A-Za-z0-9_./-]+", str(workspace)) is None:
            raise XfsProjectQuotaError("workspace path contains unsupported characters")
        if shutil.which(self._xfs_quota) is None:
            raise XfsProjectQuotaError("xfs_quota is required")
        mount = self._mount_for(workspace)
        if mount.filesystem != "xfs":
            raise XfsProjectQuotaError("only XFS project quotas are supported")
        if not mount.mount_options.intersection({"prjquota", "pquota"}):
            raise XfsProjectQuotaError(
                "XFS project quotas are not enabled on the mount"
            )

        project_id = self._registry.get_or_allocate(workspace)
        self._run_checked(
            [
                self._xfs_quota,
                "-x",
                "-c",
                f"project -s -p {workspace} {project_id}",
                str(mount.mountpoint),
            ]
        )
        check = self._run_checked(
            [
                self._xfs_quota,
                "-x",
                "-c",
                f"project -c -p {workspace} {project_id}",
                str(mount.mountpoint),
            ]
        )
        if check.stdout.strip():
            raise XfsProjectQuotaError(
                "XFS project tree verification reported mismatches"
            )
        requested_kib = quota_bytes // 1024
        self._run_checked(
            [
                self._xfs_quota,
                "-x",
                "-c",
                f"limit -p bhard={requested_kib}k {project_id}",
                str(mount.mountpoint),
            ]
        )
        report = self._run_checked(
            [
                self._xfs_quota,
                "-x",
                "-c",
                "report -p -b -n",
                str(mount.mountpoint),
            ]
        )
        enforced_kib = self._read_hard_limit(report.stdout, project_id)
        enforced_bytes = enforced_kib * 1024
        if enforced_bytes <= 0 or enforced_bytes > quota_bytes:
            raise XfsProjectQuotaError(
                "XFS quota read-back does not match requested limit"
            )
        return WorkspaceQuotaEvidence(
            requested_bytes=quota_bytes,
            enforced_bytes=enforced_bytes,
            source=f"xfs_project_quota:{project_id}",
            verified=True,
        )

    def _mount_for(self, workspace: Path) -> StorageHostCapabilities:
        return LinuxBYOCCapabilityProbe().inspect_storage(workspace)

    def _run_checked(self, argv: list[str]) -> subprocess.CompletedProcess[str]:
        try:
            result = self._run(
                argv, check=True, capture_output=True, text=True, timeout=self._timeout
            )
        except (OSError, subprocess.SubprocessError) as exc:
            raise XfsProjectQuotaError("XFS quota command failed") from exc
        if result.returncode != 0:
            raise XfsProjectQuotaError("XFS quota command returned non-zero status")
        return result

    @staticmethod
    def _read_hard_limit(output: str, project_id: int) -> int:
        for line in output.splitlines():
            fields = line.split()
            if len(fields) >= 4 and fields[0].removeprefix("#") == str(project_id):
                try:
                    return int(fields[3])
                except ValueError as exc:
                    raise XfsProjectQuotaError(
                        "XFS quota report has invalid hard limit"
                    ) from exc
        raise XfsProjectQuotaError("project ID missing from XFS quota read-back")


class Ext4ProjectQuotaProvider:
    """Apply and independently read back project quotas on ext4."""

    def __init__(
        self,
        registry: JsonProjectIdRegistry,
        *,
        command_runner: CommandRunner = subprocess.run,
        chattr: str = "chattr",
        lsattr: str = "lsattr",
        find: str = "find",
        setquota: str = "setquota",
        repquota: str = "repquota",
        timeout_seconds: float = 30.0,
    ) -> None:
        self._registry = registry
        self._run = command_runner
        self._chattr = chattr
        self._lsattr = lsattr
        self._find = find
        self._setquota = setquota
        self._repquota = repquota
        self._timeout = timeout_seconds

    def apply_and_verify(
        self, workspace_path: Path, quota_bytes: int
    ) -> WorkspaceQuotaEvidence:
        if type(quota_bytes) is not int or quota_bytes < 1024:
            raise XfsProjectQuotaError("quota must be at least one 1-KiB block")
        raw_workspace = Path(workspace_path).expanduser()
        info = raw_workspace.lstat()
        if stat.S_ISLNK(info.st_mode) or not stat.S_ISDIR(info.st_mode):
            raise XfsProjectQuotaError("workspace must be a real directory")
        workspace = raw_workspace.resolve(strict=True)
        if re.fullmatch(r"/[A-Za-z0-9_./-]+", str(workspace)) is None:
            raise XfsProjectQuotaError("workspace path contains unsupported characters")
        binaries = (
            self._chattr,
            self._lsattr,
            self._find,
            self._setquota,
            self._repquota,
        )
        if any(shutil.which(binary) is None for binary in binaries):
            raise XfsProjectQuotaError(
                "chattr, lsattr, find, setquota, and repquota are required"
            )
        mount = LinuxBYOCCapabilityProbe().inspect_storage(workspace)
        if mount.filesystem != "ext4":
            raise XfsProjectQuotaError("only ext4 project quotas are supported")
        if not mount.mount_options.intersection({"prjquota", "pquota"}):
            raise XfsProjectQuotaError(
                "ext4 project quotas are not enabled on the mount"
            )

        project_id = self._registry.get_or_allocate(workspace)
        self._run_checked(
            [
                self._find,
                str(workspace),
                "-xdev",
                "-exec",
                self._chattr,
                "-p",
                str(project_id),
                "{}",
                "+",
            ]
        )
        self._run_checked(
            [
                self._find,
                str(workspace),
                "-xdev",
                "-type",
                "d",
                "-exec",
                self._chattr,
                "+P",
                "-p",
                str(project_id),
                "{}",
                "+",
            ]
        )
        attrs = self._run_checked([self._lsattr, "-R", "-p", str(workspace)])
        self._verify_project_ids(attrs.stdout, project_id)
        hard_kib = quota_bytes // 1024
        self._run_checked(
            [
                self._setquota,
                "-P",
                str(project_id),
                "0",
                str(hard_kib),
                "0",
                "0",
                str(mount.mountpoint),
            ]
        )
        report = self._run_checked([self._repquota, "-P", "-n", str(mount.mountpoint)])
        enforced_kib = self._read_hard_limit(report.stdout, project_id)
        enforced_bytes = enforced_kib * 1024
        if enforced_bytes <= 0 or enforced_bytes > quota_bytes:
            raise XfsProjectQuotaError(
                "ext4 quota read-back does not match requested limit"
            )
        return WorkspaceQuotaEvidence(
            requested_bytes=quota_bytes,
            enforced_bytes=enforced_bytes,
            source=f"ext4_project_quota:{project_id}",
            verified=True,
        )

    def _run_checked(self, argv: list[str]) -> subprocess.CompletedProcess[str]:
        try:
            result = self._run(
                argv, check=True, capture_output=True, text=True, timeout=self._timeout
            )
        except (OSError, subprocess.SubprocessError) as exc:
            raise XfsProjectQuotaError("ext4 quota command failed") from exc
        if result.returncode != 0:
            raise XfsProjectQuotaError("ext4 quota command returned non-zero status")
        return result

    @staticmethod
    def _verify_project_ids(output: str, project_id: int) -> None:
        lines = [line for line in output.splitlines() if line.strip()]
        verified_entries = 0
        for line in lines:
            fields = line.split()
            if len(fields) == 1 and fields[0].endswith(":"):
                continue
            try:
                observed = int(fields[0])
            except (ValueError, IndexError) as exc:
                raise XfsProjectQuotaError(
                    "ext4 project ID read-back is malformed"
                ) from exc
            if observed != project_id:
                raise XfsProjectQuotaError(
                    "ext4 project tree contains a mismatched project ID"
                )
            verified_entries += 1
        if verified_entries == 0:
            raise XfsProjectQuotaError("ext4 project ID read-back contains no entries")

    @staticmethod
    def _read_hard_limit(output: str, project_id: int) -> int:
        for line in output.splitlines():
            fields = line.split()
            if not fields or fields[0].removeprefix("#") != str(project_id):
                continue
            numeric = []
            for field in fields[1:]:
                try:
                    numeric.append(int(field))
                except ValueError:
                    continue
            if len(numeric) < 3:
                raise XfsProjectQuotaError("ext4 quota report has invalid hard limit")
            return numeric[2]
        raise XfsProjectQuotaError("project ID missing from ext4 quota read-back")
