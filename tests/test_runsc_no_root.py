"""Regression tests for no-root-container runsc command semantics."""

from __future__ import annotations

import json
import subprocess
from pathlib import Path
from typing import Any

import pytest

from zen.sandbox.contracts import SandboxOutputCollector, SandboxUnavailableError
from zen.sandbox.execution_backend import GuestExecutionRequest
from zen.sandbox.network_policy import NetworkDestination, NetworkPolicy
from zen.sandbox.runsc_no_root import (
    RunscNoRootClient,
    RunscNoRootError,
    RunscNoRootInterrupted,
)


_ABSENT_ERROR = (
    'FetchSpec failed: loading container "zen-workload": file does not exist'
)


class FakeRunsc:
    def __init__(self, states: dict[str, list[subprocess.CompletedProcess[bytes]]]):
        self.states = states
        self.calls: list[list[str]] = []

    def __call__(
        self, argv: list[str], **kwargs: Any
    ) -> subprocess.CompletedProcess[bytes]:
        self.calls.append(list(argv))
        command = argv[3]
        arguments = argv[4:]
        if command == "state":
            object_id = arguments[0]
            responses = self.states[object_id]
            if len(responses) > 1:
                return responses.pop(0)
            return responses[0]
        if command == "exec":
            stdout = kwargs.get("stdout_collector")
            stderr = kwargs.get("stderr_collector")
            if stdout is not None:
                stdout(b"hello")
            if stderr is not None:
                stderr(b"warning")
            return subprocess.CompletedProcess(argv, 7, b"hello", b"warning")
        return subprocess.CompletedProcess(argv, 0, b"", b"")


def _result(
    argv: list[str], payload: dict[str, str]
) -> subprocess.CompletedProcess[bytes]:
    return subprocess.CompletedProcess(
        argv, 0, json.dumps(payload).encode("utf-8"), b""
    )


def _absent(object_id: str) -> subprocess.CompletedProcess[bytes]:
    detail = f'FetchSpec failed: loading container "{object_id}": file does not exist'
    return subprocess.CompletedProcess([], 1, b"", detail.encode("utf-8"))


def _client(tmp_path: Path, runner: FakeRunsc) -> RunscNoRootClient:
    binary = tmp_path / "runsc"
    binary.write_text("#!/bin/sh\nexit 0\n", encoding="utf-8")
    binary.chmod(0o755)
    root = tmp_path / "runtime"
    root.mkdir()
    return RunscNoRootClient(binary, root, command_runner=runner)


def _bundle(tmp_path: Path, name: str) -> Path:
    bundle = tmp_path / name
    bundle.mkdir()
    (bundle / "config.json").write_text('{"ociVersion":"1.0.2"}', encoding="utf-8")
    return bundle


def test_create_start_and_exec_use_distinct_sandbox_and_container_ids(
    tmp_path: Path,
) -> None:
    runner = FakeRunsc({})
    client = _client(tmp_path, runner)
    sandbox_bundle = _bundle(tmp_path, "sandbox")
    workload_bundle = _bundle(tmp_path, "workload")
    output = SandboxOutputCollector(1024)

    client.create_sandbox("zen-sandbox", sandbox_bundle)
    client.start_sandbox("zen-sandbox")
    client.create_container("zen-workload", workload_bundle)
    client.start_container("zen-workload")
    result = client.execute(
        "zen-workload",
        GuestExecutionRequest(
            argv=("python", "-c", "print('hello')"),
            cwd="/workspace/project",
            environment={"MODE": "test"},
            stdin=b"input",
        ),
        output,
        timeout_seconds=2,
    )

    assert result.returncode == 7
    assert output.stdout == b"hello"
    assert output.stderr == b"warning"
    assert runner.calls[0][3:] == [
        "create",
        "--no-root-container",
        "--bundle",
        str(sandbox_bundle.resolve()),
        "zen-sandbox",
    ]
    assert runner.calls[2][3:] == [
        "create",
        "--bundle",
        str(workload_bundle.resolve()),
        "zen-workload",
    ]
    exec_args = runner.calls[4][3:]
    assert exec_args[:5] == [
        "exec",
        "--cwd",
        "/workspace/project",
        "--env",
        "MODE=test",
    ]
    assert exec_args[5:] == [
        "zen-workload",
        "python",
        "-c",
        "print('hello')",
    ]


def test_state_only_accepts_exact_runsc_absence_message(tmp_path: Path) -> None:
    runner = FakeRunsc(
        {
            "zen-workload": [
                subprocess.CompletedProcess([], 1, b"", _ABSENT_ERROR.encode("utf-8"))
            ]
        }
    )
    state = _client(tmp_path, runner).state("zen-workload")

    assert state.absent is True
    assert state.status is None


def test_state_unknown_is_not_misreported_as_absent(tmp_path: Path) -> None:
    runner = FakeRunsc(
        {
            "zen-workload": [
                subprocess.CompletedProcess([], 1, b"", b"permission denied")
            ]
        }
    )
    state = _client(tmp_path, runner).state("zen-workload")

    assert state.absent is False
    assert state.status is None


def test_stop_container_uses_term_and_verifies_absence(tmp_path: Path) -> None:
    runner = FakeRunsc(
        {
            "zen-workload": [
                _result([], {"status": "running"}),
                _result([], {"status": "stopped"}),
                _absent("zen-workload"),
            ]
        }
    )
    client = _client(tmp_path, runner)

    assert client.stop_container("zen-workload") is True
    assert [call[3] for call in runner.calls] == [
        "state",
        "kill",
        "state",
        "delete",
        "state",
    ]
    assert runner.calls[1][4:] == ["--all", "zen-workload", "TERM"]


def test_terminate_container_verifies_stopped_then_absent(tmp_path: Path) -> None:
    runner = FakeRunsc(
        {
            "zen-workload": [
                _result([], {"status": "running"}),
                _result([], {"status": "stopped"}),
                _absent("zen-workload"),
            ]
        }
    )
    client = _client(tmp_path, runner)

    assert client.terminate_container("zen-workload") is True
    commands = [call[3] for call in runner.calls]
    assert commands == ["state", "kill", "state", "delete", "state"]
    assert runner.calls[1][4:] == ["--all", "zen-workload", "KILL"]


def test_terminate_container_fails_closed_on_unknown_state(tmp_path: Path) -> None:
    runner = FakeRunsc(
        {
            "zen-workload": [
                subprocess.CompletedProcess([], 1, b"", b"state unavailable")
            ]
        }
    )
    client = _client(tmp_path, runner)

    assert client.terminate_container("zen-workload") is False
    assert [call[3] for call in runner.calls] == ["state"]


def test_delete_sandbox_never_sends_kill_to_sandbox_id(tmp_path: Path) -> None:
    runner = FakeRunsc(
        {
            "zen-workload": [_absent("zen-workload")],
            "zen-sandbox": [
                _result([], {"status": "running"}),
                _absent("zen-sandbox"),
            ],
        }
    )
    client = _client(tmp_path, runner)

    assert (
        client.delete_sandbox("zen-sandbox", workload_container_id="zen-workload")
        is True
    )
    assert [call[3] for call in runner.calls] == [
        "state",
        "state",
        "delete",
        "state",
    ]
    assert runner.calls[2][4:] == ["zen-sandbox"]


def test_delete_sandbox_preserves_unknown_state(tmp_path: Path) -> None:
    runner = FakeRunsc(
        {
            "zen-workload": [
                subprocess.CompletedProcess([], 1, b"", b"state unavailable")
            ]
        }
    )
    client = _client(tmp_path, runner)

    assert (
        client.delete_sandbox("zen-sandbox", workload_container_id="zen-workload")
        is False
    )
    assert [call[3] for call in runner.calls] == ["state"]


@pytest.mark.parametrize("object_id", ["../bad", "-option", "x" * 100])
def test_rejects_unsafe_runsc_object_ids(tmp_path: Path, object_id: str) -> None:
    client = _client(tmp_path, FakeRunsc({}))

    with pytest.raises(ValueError, match="invalid"):
        client.state(object_id)


def test_rejects_symlinked_runtime_root(tmp_path: Path) -> None:
    binary = tmp_path / "runsc"
    binary.write_text("#!/bin/sh\nexit 0\n", encoding="utf-8")
    binary.chmod(0o755)
    real_root = tmp_path / "real-runtime"
    real_root.mkdir()
    root_link = tmp_path / "runtime-link"
    root_link.symlink_to(real_root, target_is_directory=True)

    with pytest.raises(RunscNoRootError, match="real directory"):
        RunscNoRootClient(binary, root_link)


def test_network_policy_accepts_only_explicit_deny_all() -> None:
    RunscNoRootClient.validate_network_policy(NetworkPolicy())

    with pytest.raises(RunscNoRootError, match="egress allowlists"):
        RunscNoRootClient.validate_network_policy(
            NetworkPolicy(destinations=(NetworkDestination("example.com", 443),))
        )


def test_interrupted_exec_retires_and_verifies_workload_container(
    tmp_path: Path,
) -> None:
    class InterruptedRunsc(FakeRunsc):
        def __call__(
            self, argv: list[str], **kwargs: Any
        ) -> subprocess.CompletedProcess[bytes]:
            if argv[3] == "exec":
                self.calls.append(list(argv))
                raise SandboxUnavailableError("command timed out after 0.01s: runsc")
            return super().__call__(argv, **kwargs)

    runner = InterruptedRunsc(
        {
            "zen-workload": [
                _result([], {"status": "running"}),
                _result([], {"status": "stopped"}),
                _absent("zen-workload"),
            ]
        }
    )
    client = _client(tmp_path, runner)

    with pytest.raises(RunscNoRootInterrupted) as caught:
        client.execute(
            "zen-workload",
            GuestExecutionRequest(argv=("/bin/sleep", "60")),
            SandboxOutputCollector(1024),
            timeout_seconds=0.01,
        )

    assert caught.value.stop_verified is True
    assert caught.value.timed_out is True
    assert caught.value.output_exceeded is False
    assert [call[3] for call in runner.calls] == [
        "exec",
        "state",
        "kill",
        "state",
        "delete",
        "state",
    ]


def test_interrupted_exec_preserves_output_limit_reason(tmp_path: Path) -> None:
    class OutputLimitedRunsc(FakeRunsc):
        def __call__(
            self, argv: list[str], **kwargs: Any
        ) -> subprocess.CompletedProcess[bytes]:
            if argv[3] == "exec":
                self.calls.append(list(argv))
                raise SandboxUnavailableError(
                    "command output exceeded bound (1024 bytes): runsc"
                )
            return super().__call__(argv, **kwargs)

    runner = OutputLimitedRunsc(
        {
            "zen-workload": [
                _result([], {"status": "running"}),
                _result([], {"status": "stopped"}),
                _absent("zen-workload"),
            ]
        }
    )
    client = _client(tmp_path, runner)

    with pytest.raises(RunscNoRootInterrupted) as caught:
        client.execute(
            "zen-workload",
            GuestExecutionRequest(argv=("/bin/cat",)),
            SandboxOutputCollector(1024),
            timeout_seconds=1,
        )

    assert caught.value.stop_verified is True
    assert caught.value.timed_out is False
    assert caught.value.output_exceeded is True


def test_interrupted_exec_retains_unknown_workload_state(
    tmp_path: Path,
) -> None:
    class InterruptedRunsc(FakeRunsc):
        def __call__(
            self, argv: list[str], **kwargs: Any
        ) -> subprocess.CompletedProcess[bytes]:
            if argv[3] == "exec":
                self.calls.append(list(argv))
                raise RuntimeError("runsc exec transport interrupted")
            return super().__call__(argv, **kwargs)

    runner = InterruptedRunsc(
        {
            "zen-workload": [
                subprocess.CompletedProcess([], 1, b"", b"state unavailable")
            ]
        }
    )
    client = _client(tmp_path, runner)

    with pytest.raises(RunscNoRootError, match="termination could not be verified"):
        client.execute(
            "zen-workload",
            GuestExecutionRequest(argv=("/bin/sleep", "60")),
            SandboxOutputCollector(1024),
            timeout_seconds=0.01,
        )

    assert [call[3] for call in runner.calls] == ["exec", "state"]
