"""Read-only Linux capability discovery for BYOC sandbox hosts.

Discovery is advisory only. A capability is never marked PROVEN merely because
a binary, mount option, namespace handle, or kernel interface exists. Runtime
providers must still apply controls and independently read them back.
"""

from __future__ import annotations

import re
import shutil
from dataclasses import dataclass
from enum import Enum
from pathlib import Path


class CapabilityStatus(str, Enum):
    SUPPORTED = "SUPPORTED"
    UNSUPPORTED = "UNSUPPORTED"
    UNKNOWN = "UNKNOWN"


@dataclass(frozen=True, slots=True)
class StorageHostCapabilities:
    path: Path
    mountpoint: Path
    filesystem: str
    mount_options: frozenset[str]
    project_quota: CapabilityStatus
    source: str


@dataclass(frozen=True, slots=True)
class NetworkHostCapabilities:
    network_namespace_handle_present: bool | None
    network_namespace_creation: CapabilityStatus
    cap_net_admin: CapabilityStatus
    nft_binary: str | None
    source: str


@dataclass(frozen=True, slots=True)
class BYOCHostCapabilities:
    storage: StorageHostCapabilities
    network: NetworkHostCapabilities


def _unescape_mountinfo(value: str) -> str:
    return re.sub(
        r"\\([0-7]{3})",
        lambda match: chr(int(match.group(1), 8)),
        value,
    )


def _mount_records(mountinfo: str) -> list[tuple[Path, str, frozenset[str]]]:
    records: list[tuple[Path, str, frozenset[str]]] = []
    for line in mountinfo.splitlines():
        before, separator, after = line.partition(" - ")
        if not separator:
            continue
        left = before.split()
        right = after.split()
        if len(left) < 6 or len(right) < 3:
            continue
        mountpoint = Path(_unescape_mountinfo(left[4]))
        filesystem = right[0]
        options = frozenset(
            _unescape_mountinfo(item)
            for item in (*left[5].split(","), *right[2].split(","))
            if item
        )
        records.append((mountpoint, filesystem, options))
    return records


class LinuxBYOCCapabilityProbe:
    """Inspect a Linux BYOC host without changing host configuration."""

    def __init__(
        self,
        *,
        mountinfo_path: str | Path = "/proc/self/mountinfo",
        status_path: str | Path = "/proc/self/status",
        netns_path: str | Path = "/proc/self/ns/net",
    ) -> None:
        self._mountinfo_path = Path(mountinfo_path)
        self._status_path = Path(status_path)
        self._netns_path = Path(netns_path)

    def inspect_storage(self, path: str | Path) -> StorageHostCapabilities:
        try:
            target = Path(path).expanduser().resolve(strict=True)
            raw = self._mountinfo_path.read_text(encoding="utf-8")
        except (OSError, RuntimeError, ValueError) as exc:
            raise RuntimeError("storage host capability inspection failed") from exc

        candidates = []
        for mountpoint, filesystem, options in _mount_records(raw):
            try:
                target.relative_to(mountpoint)
            except ValueError:
                continue
            candidates.append((len(str(mountpoint)), mountpoint, filesystem, options))
        if not candidates:
            raise RuntimeError("no containing mount was found for storage path")

        _, mountpoint, filesystem, options = max(candidates, key=lambda item: item[0])
        quota_options = {"prjquota", "pquota"}
        disabled_options = {"noprjquota", "nopquota", "noquota"}
        supported_filesystems = {"ext4", "xfs"}
        if filesystem not in supported_filesystems:
            # Do not infer project-quota semantics for an unknown filesystem.
            quota = CapabilityStatus.UNKNOWN
        elif options.intersection(disabled_options):
            quota = CapabilityStatus.UNSUPPORTED
        elif options.intersection(quota_options):
            quota = CapabilityStatus.SUPPORTED
        else:
            quota = CapabilityStatus.UNKNOWN

        return StorageHostCapabilities(
            path=target,
            mountpoint=mountpoint,
            filesystem=filesystem,
            mount_options=options,
            project_quota=quota,
            source=str(self._mountinfo_path),
        )

    def inspect_network(self) -> NetworkHostCapabilities:
        try:
            namespace_handle_present: bool | None = self._netns_path.exists()
        except OSError:
            namespace_handle_present = None

        cap_net_admin = CapabilityStatus.UNKNOWN
        try:
            for line in self._status_path.read_text(encoding="utf-8").splitlines():
                if line.startswith("CapEff:"):
                    effective = int(line.split(":", 1)[1].strip(), 16)
                    cap_net_admin = (
                        CapabilityStatus.SUPPORTED
                        if effective & (1 << 12)
                        else CapabilityStatus.UNSUPPORTED
                    )
                    break
        except (OSError, ValueError):
            pass

        return NetworkHostCapabilities(
            network_namespace_handle_present=namespace_handle_present,
            # A visible namespace handle does not prove that the process can
            # create or configure another namespace. That requires an active
            # disposable-host test, so read-only discovery remains UNKNOWN.
            network_namespace_creation=CapabilityStatus.UNKNOWN,
            cap_net_admin=cap_net_admin,
            nft_binary=shutil.which("nft"),
            source=str(self._status_path),
        )

    def inspect(self, storage_path: str | Path) -> BYOCHostCapabilities:
        return BYOCHostCapabilities(
            storage=self.inspect_storage(storage_path),
            network=self.inspect_network(),
        )
