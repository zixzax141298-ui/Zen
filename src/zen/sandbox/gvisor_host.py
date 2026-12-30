"""Read-only host capability discovery for the future gVisor backend."""

import platform
import shutil
from collections.abc import Callable
from dataclasses import dataclass
from pathlib import Path


@dataclass(frozen=True, slots=True)
class HostCapabilityEvidence:
    """Immutable observations; observations are not proof of enforcement."""

    observations: tuple[tuple[str, str], ...]
    unknown: tuple[str, ...]

    def __post_init__(self) -> None:
        if type(self.observations) is not tuple:
            raise ValueError("observations must be a tuple")
        if type(self.unknown) is not tuple:
            raise ValueError("unknown must be a tuple")

        keys = set()
        for item in self.observations:
            if (
                type(item) is not tuple
                or len(item) != 2
                or any(type(value) is not str for value in item)
                or not item[0]
                or not item[1]
                or item[0] in keys
            ):
                raise ValueError("invalid or duplicate observation")
            keys.add(item[0])

        if any(type(item) is not str or not item for item in self.unknown):
            raise ValueError("unknown entries must be non-empty strings")

        if len(set(self.unknown)) != len(self.unknown):
            raise ValueError("unknown entries must be unique")

        if keys.intersection(self.unknown):
            raise ValueError("a capability cannot be both observed and unknown")

    def get(self, name: str) -> str | None:
        """Return an observation without converting unknown into false."""
        for key, value in self.observations:
            if key == name:
                return value
        return None

    def to_text(self) -> str:
        """Return deterministic, human-readable evidence."""
        lines = ["gVisor host probe: read-only observations"]
        lines.extend(
            f"OBSERVED {key}={value}"
            for key, value in self.observations
        )
        lines.extend(f"UNKNOWN {name}" for name in self.unknown)
        lines.append(
            "NOTICE: observations do not prove isolation enforcement"
        )
        return "\n".join(lines)


class GVisorHostProbe:
    """Collect host facts without installing software or changing the host."""

    def __init__(
        self,
        *,
        proc_root: Path = Path("/proc"),
        sys_root: Path = Path("/sys"),
        executable_lookup: Callable[[str], str | None] = shutil.which,
        system_lookup: Callable[[], str] = platform.system,
        machine_lookup: Callable[[], str] = platform.machine,
        kernel_lookup: Callable[[], str] = platform.release,
    ):
        self.proc_root = Path(proc_root)
        self.sys_root = Path(sys_root)
        self.executable_lookup = executable_lookup
        self.system_lookup = system_lookup
        self.machine_lookup = machine_lookup
        self.kernel_lookup = kernel_lookup

    @staticmethod
    def _read(path: Path) -> str | None:
        try:
            return path.read_text(encoding="utf-8").strip()
        except (OSError, UnicodeError):
            return None

    @staticmethod
    def _link(path: Path) -> str | None:
        try:
            import os
            return os.readlink(path)
        except OSError:
            return None

    def collect(self) -> HostCapabilityEvidence:
        observations: list[tuple[str, str]] = []
        unknown: list[str] = []

        def record(name: str, value: str | None) -> None:
            if value is None or value == "":
                unknown.append(name)
            else:
                observations.append((name, value))

        def observe_lookup(name: str, lookup: Callable[[], str]) -> None:
            try:
                value = lookup()
            except Exception:  # noqa: BLE001 - An unexpected observation callback failure must remain UNKNOWN.
                unknown.append(name)
            else:
                record(name, value)

        observe_lookup("os", self.system_lookup)
        observe_lookup("architecture", self.machine_lookup)
        observe_lookup("kernel_release", self.kernel_lookup)

        try:
            runsc = self.executable_lookup("runsc")
        except Exception:  # noqa: BLE001 - An unexpected executable lookup failure must remain UNKNOWN.
            unknown.append("runsc_path")
        else:
            record("runsc_path", runsc if runsc else "not_found")

        seccomp = self._read(
            self.proc_root / "sys/kernel/seccomp/actions_avail"
        )
        record("seccomp_actions", seccomp)

        process_status = self._read(
            self.proc_root / "self/status"
        )
        if process_status is None:
            unknown.append("process_seccomp_status")
        else:
            status_values = {}
            for line in process_status.splitlines():
                if ":" in line:
                    key, value = line.split(":", 1)
                    status_values[key] = value.strip()

            if "Seccomp" in status_values:
                record("process_seccomp_mode", status_values["Seccomp"])
            else:
                unknown.append("process_seccomp_mode")

            if "NoNewPrivs" in status_values:
                record("process_no_new_privs", status_values["NoNewPrivs"])
            else:
                unknown.append("process_no_new_privs")

        for namespace in (
            "user", "pid", "mnt", "net", "ipc", "uts", "cgroup"
        ):
            value = self._link(
                self.proc_root / f"self/ns/{namespace}"
            )
            record(f"namespace_{namespace}", value)

        controllers = self._read(
            self.sys_root / "fs/cgroup/cgroup.controllers"
        )
        record("cgroup_v2_controllers", controllers)

        cgroup = self._read(self.proc_root / "self/cgroup")
        record("process_cgroup_membership", cgroup)

        return HostCapabilityEvidence(
            observations=tuple(observations),
            unknown=tuple(unknown),
        )
