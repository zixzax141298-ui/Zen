"""Immutable policy for ZEAI sandbox workloads."""

import math
from dataclasses import dataclass, field
from pathlib import Path


@dataclass(frozen=True, slots=True)
class SandboxPolicy:
    """Declarative limits; this policy does not itself provide OS isolation."""

    workspace_root: Path
    timeout_seconds: float = 10.0
    max_memory_bytes: int = 256 * 1024 * 1024
    max_cpu_seconds: int = 10
    max_cpu_millicores: int = 1000
    max_output_bytes: int = 1024 * 1024
    max_stdin_bytes: int = 1024 * 1024
    max_argv_count: int = 128
    max_argv_item_bytes: int = 32 * 1024
    max_argv_total_bytes: int = 128 * 1024
    max_environment_count: int = 32
    max_environment_value_bytes: int = 8 * 1024
    max_environment_total_bytes: int = 32 * 1024
    allowed_environment: frozenset[str] = field(default_factory=frozenset)
    network_enabled: bool = False

    def __post_init__(self) -> None:
        try:
            root = Path(self.workspace_root).expanduser().resolve()
        except (OSError, RuntimeError, TypeError, ValueError):
            raise ValueError(
                "workspace_root must be a valid, resolvable filesystem path"
            ) from None

        object.__setattr__(self, "workspace_root", root)

        timeout = self.timeout_seconds
        if type(timeout) not in (int, float):
            raise ValueError("timeout_seconds must be a finite positive number")

        try:
            normalized_timeout = float(timeout)
        except (OverflowError, ValueError):
            raise ValueError(
                "timeout_seconds must be a finite positive number"
            ) from None

        if not math.isfinite(normalized_timeout) or normalized_timeout <= 0:
            raise ValueError("timeout_seconds must be a finite positive number")

        object.__setattr__(self, "timeout_seconds", normalized_timeout)

        positive_limits = {
            "max_memory_bytes": self.max_memory_bytes,
            "max_cpu_seconds": self.max_cpu_seconds,
            "max_cpu_millicores": self.max_cpu_millicores,
            "max_output_bytes": self.max_output_bytes,
            "max_stdin_bytes": self.max_stdin_bytes,
            "max_argv_count": self.max_argv_count,
            "max_argv_item_bytes": self.max_argv_item_bytes,
            "max_argv_total_bytes": self.max_argv_total_bytes,
            "max_environment_count": self.max_environment_count,
            "max_environment_value_bytes": self.max_environment_value_bytes,
            "max_environment_total_bytes": self.max_environment_total_bytes,
        }

        for name, value in positive_limits.items():
            if type(value) is not int or value <= 0:
                raise ValueError(f"{name} must be a positive integer")

        if type(self.network_enabled) is not bool:
            raise ValueError("network_enabled must be a boolean")

        if self.network_enabled:
            raise ValueError(
                "network access is prohibited by the current sandbox contract"
            )

        if type(self.allowed_environment) is not frozenset:
            raise ValueError("allowed_environment must be a frozenset")

        for name in self.allowed_environment:
            if type(name) is not str or not name.isidentifier():
                raise ValueError(
                    "environment allowlist contains an invalid variable name"
                )

    def contains_path(self, path: Path) -> bool:
        """Return true only when the resolved path remains inside workspace_root."""
        try:
            Path(path).expanduser().resolve().relative_to(self.workspace_root)
            return True
        except (OSError, RuntimeError, TypeError, ValueError):
            return False
