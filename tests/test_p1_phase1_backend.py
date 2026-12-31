"""P1 phase 1 backend tests.

Scope and limits (stated explicitly):
- These run against a fake runsc shell script executed as a real subprocess.
- They are backend-level unit tests. They are NOT ZEN gVisor integration tests.
- They do not exercise SandboxRuntime.run() and do not prove any isolation
  control. Integration status remains NOT_TESTED until CI runs real runsc.
"""

import pytest

from zen.sandbox.contracts import SandboxExecutionError, SandboxRequest
from zen.sandbox.gvisor_backend import GVisorBackend, _prepare_minimal_rootfs


def _fake_runsc(tmp_path, exit_code=0):
    """Create a fake runsc that answers --version and logs other calls."""
    log = tmp_path / "calls.log"
    script = tmp_path / "runsc"
    script.write_text(
        "#!/bin/sh\n"
        'if [ "$1" = "--version" ]; then echo "runsc version release-test-fake"; exit 0; fi\n'
        f'echo "$@" >> "{log}"\n'
        f"exit {exit_code}\n"
    )
    script.chmod(0o755)
    return script, log


# ---- P1-03: device isolation -------------------------------------------------


def test_rootfs_creates_no_device_nodes(tmp_path):
    rootfs = tmp_path / "rootfs"
    request = SandboxRequest(("/workspace/main.py",), tmp_path)

    evidence = _prepare_minimal_rootfs(rootfs, request, None)

    assert not any((rootfs / "dev").iterdir())
    assert "OBSERVED rootfs_device_nodes=none_created_by_policy" in evidence
    assert not any(line.endswith("=created") for line in evidence)


def test_host_path_executable_is_rejected(tmp_path):
    request = SandboxRequest(("/usr/bin/python3",), tmp_path)

    with pytest.raises(SandboxExecutionError):
        _prepare_minimal_rootfs(tmp_path / "rootfs", request, None)


# ---- P1-04: lifecycle termination --------------------------------------------


def test_kill_container_invokes_runsc_kill_all_and_records_success(tmp_path):
    runsc, log = _fake_runsc(tmp_path, exit_code=0)
    backend = GVisorBackend(runsc_path=str(runsc))
    runtime = backend._resolve_runtime()

    lines = backend._kill_container(runtime, "zen-abc123")

    assert log.read_text().splitlines() == ["kill --all zen-abc123 KILL"]
    assert "OBSERVED guest_kill_exit=0" in lines


def test_kill_container_failure_is_recorded_not_silent(tmp_path):
    runsc, _log = _fake_runsc(tmp_path, exit_code=1)
    backend = GVisorBackend(runsc_path=str(runsc))
    runtime = backend._resolve_runtime()

    lines = backend._kill_container(runtime, "zen-abc123")

    assert "OBSERVED guest_kill_exit=1" in lines


def test_kill_does_not_claim_stop_verified(tmp_path):
    # A successful kill is an observation only. The helper must not return
    # any line that claims the guest stopped.
    runsc, _ = _fake_runsc(tmp_path, exit_code=0)
    backend = GVisorBackend(runsc_path=str(runsc))
    runtime = backend._resolve_runtime()

    lines = backend._kill_container(runtime, "zen-abc123")

    assert not any("stop_verified" in line.lower() for line in lines)
    assert not any(line.startswith("FAIL") or "stopped" in line for line in lines)
