"""Fail-closed foundation for a future runsc-backed sandbox backend."""

from .contracts import (
    CapabilityReport,
    SandboxExecutionError,
    SandboxRequest,
    SandboxResult,
    SandboxUnavailableError,
)
from .gvisor_host import GVisorHostProbe
from .policy import SandboxPolicy


class GVisorBackend:
    """Discover host capabilities without claiming enforcement.

    Execution is intentionally unavailable until a separately reviewed
    runsc integration can prove every required isolation control.
    """

    def __init__(self, host_probe: GVisorHostProbe | None = None):
        self.host_probe = (
            GVisorHostProbe() if host_probe is None else host_probe
        )

    def probe(self, policy: SandboxPolicy) -> CapabilityReport:
        if type(policy) is not SandboxPolicy:
            raise SandboxUnavailableError(
                "gVisor probe requires a valid SandboxPolicy"
            )

        evidence = self.host_probe.collect()

        # Host observations are deliberately not promoted to enforced
        # controls. A later backend must prove enforcement independently.
        return CapabilityReport(
            enforced_controls=frozenset(),
            evidence=evidence.to_text(),
        )

    def execute(
        self,
        request: SandboxRequest,
        policy: SandboxPolicy,
        output: object,
    ) -> SandboxResult:
        raise SandboxExecutionError(
            "gVisor execution is not implemented; refusing host fallback"
        )
