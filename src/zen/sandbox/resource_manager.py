"""Translate immutable sandbox policy into OCI Linux resource controls.

This module normalizes the policy limits used by OCI generation and delegated
cgroup configuration. It does not claim that those controls were enforced.
"""

from dataclasses import dataclass

from .policy import SandboxPolicy

SANDBOX_HOST_PIDS_LIMIT = 256
CPU_PERIOD_MICROSECONDS = 100_000


@dataclass(frozen=True, slots=True)
class ResourceLimits:
    """Normalized resource limits shared by OCI generation and verification."""

    cpu_quota_microseconds: int
    cpu_period_microseconds: int
    memory_bytes: int
    swap_bytes: int
    pids: int

    def __post_init__(self) -> None:
        for name in (
            "cpu_quota_microseconds",
            "cpu_period_microseconds",
            "memory_bytes",
            "pids",
        ):
            value = getattr(self, name)
            if type(value) is not int or value <= 0:
                raise ValueError(f"{name} must be a positive integer")
        if type(self.swap_bytes) is not int or self.swap_bytes < 0:
            raise ValueError("swap_bytes must be a non-negative integer")
        if self.swap_bytes > self.memory_bytes:
            raise ValueError("swap_bytes cannot exceed memory_bytes")


def limits_for_policy(policy: SandboxPolicy) -> ResourceLimits:
    """Return the exact limits represented in OCI config for this policy."""
    if type(policy) is not SandboxPolicy:
        raise TypeError("policy must be a SandboxPolicy")
    return ResourceLimits(
        cpu_quota_microseconds=policy.max_cpu_millicores
        * CPU_PERIOD_MICROSECONDS
        // 1000,
        cpu_period_microseconds=CPU_PERIOD_MICROSECONDS,
        memory_bytes=policy.max_memory_bytes,
        swap_bytes=0,
        pids=SANDBOX_HOST_PIDS_LIMIT,
    )


def build_oci_linux_resources(policy: SandboxPolicy) -> dict:
    """Build OCI Linux resource fields; this is configuration, not proof."""
    limits = limits_for_policy(policy)
    return {
        "cpu": {
            "quota": limits.cpu_quota_microseconds,
            "period": limits.cpu_period_microseconds,
        },
        "memory": {
            "limit": limits.memory_bytes,
            # OCI memory.swap is memory + swap; equal-to-limit disables swap.
            "swap": limits.memory_bytes + limits.swap_bytes,
        },
        "pids": {"limit": limits.pids},
    }
