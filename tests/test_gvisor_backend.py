"""Unit tests for gVisor host probe and runsc backend foundation.

These tests exercise orchestration, discovery, fail-closed behavior, and
lifecycle error paths. They do NOT prove that gVisor isolation controls
are enforced on any host. Real runsc tests live in
test_gvisor_real_runsc.py.
"""

from __future__ import annotations

import os
import shutil
import subprocess
import sys
import tempfile
import time
import unittest
from pathlib import Path
from unittest import mock

from zen.sandbox import (
    GVisorBackend,
    GVisorHostProbe,
    HostCapabilityEvidence,
    SandboxExecutionError,
    SandboxPolicy,
    SandboxRuntime,
    SandboxUnavailableError,
)
from zen.sandbox.contracts import (
    REQUIRED_CONTROLS,
    CapabilityReport,
    SandboxOutputCollector,
    SandboxRequest,
)
from zen.sandbox.delegated_cgroup_manager import DelegatedCgroup
from zen.sandbox.gvisor_backend import (
    CleanupReport,
    RunscDiscoveryError,
    RunscRuntimeInfo,
    _bounded_run,
    _make_container_id,
    discover_runsc,
)

# `runsc state` payloads used to model guest stop verification (CP-2).
STATE_STOPPED = b'{"id": "zen-test", "status": "stopped"}'
STATE_RUNNING = b'{"id": "zen-test", "status": "running"}'


def _is_state_call(argv):
    return len(argv) > 1 and argv[1] == "state"


def _state_absent(container_id):
    return subprocess.CompletedProcess(
        args=["runsc", "state", container_id],
        returncode=128,
        stdout=b"",
        stderr=(
            f'FetchSpec failed: loading container "{container_id}": file does not exist'
        ).encode(),
    )


class _FakeDelegatedCgroupManager:
    """TEST ONLY cgroup adapter; it does not exercise kernel cgroup behavior."""

    def __init__(self):
        self.created = []
        self.terminated = []
        self.removed = []

    def create(self, sandbox_id, policy):
        path = Path("/fake/zen-delegated") / sandbox_id
        item = DelegatedCgroup(
            sandbox_id=sandbox_id,
            parent=path.parent,
            path=path,
            relative_path=f"fake/zen-delegated/{sandbox_id}",
            configured=("cpu.max", "memory.max", "memory.swap.max", "pids.max"),
        )
        self.created.append(item)
        return item

    def inspect(self, cgroup, policy):
        from zen.sandbox.delegated_cgroup_manager import DelegatedCgroupSnapshot

        return DelegatedCgroupSnapshot(
            sandbox_id=cgroup.sandbox_id,
            path=cgroup.path,
            cpu_max=f"{policy.max_cpu_millicores * 100} 100000",
            memory_max=str(policy.max_memory_bytes),
            memory_swap_max="0",
            pids_max=str(256),
            populated=1,
            matched_limits=("cpu.max", "memory.max", "memory.swap.max", "pids.max"),
        )

    def terminate_all(self, cgroup):
        self.terminated.append(cgroup)
        return True

    def remove_empty(self, cgroup):
        self.removed.append(cgroup)
        return True


class _LifecycleTestBackend(GVisorBackend):
    """TEST ONLY: declares controls and injects a fake cgroup adapter.

    Production GVisorBackend declares no controls and refuses to execute.
    Nothing here is evidence that any isolation control is enforced.
    """

    def __init__(self, *args, **kwargs):
        kwargs.setdefault("delegated_cgroup_manager", _FakeDelegatedCgroupManager())
        super().__init__(*args, **kwargs)

    def probe(self, policy):
        return CapabilityReport(
            enforced_controls=REQUIRED_CONTROLS,
            evidence="TEST ONLY: controls declared, not proven",
        )


@unittest.skipUnless(sys.platform.startswith("linux"), "Linux process-group test")
class GVisorProcessGroupLifecycleTests(unittest.TestCase):
    def _pid_state(self, pid):
        stat_path = Path(f"/proc/{pid}/stat")
        try:
            # The process may exit between any separate existence check and read.
            content = stat_path.read_text(encoding="utf-8")
            return content[content.rfind(")") + 2 :].split()[0]
        except (OSError, IndexError):
            return None

    def _wait_until_stopped(self, pid, timeout=3.0):
        deadline = time.monotonic() + timeout
        while time.monotonic() < deadline:
            state = self._pid_state(pid)
            if state is None or state == "Z":
                return True
            time.sleep(0.02)
        return False

    def test_leader_exit_terminates_inherited_process_group(self):
        with tempfile.TemporaryDirectory() as directory:
            pid_file = Path(directory) / "child.pid"

            child_code = (
                "import subprocess,sys,time,pathlib;"
                "p=subprocess.Popen([sys.executable,'-c',"
                "'import time; time.sleep(60)']);"
                f"pathlib.Path({str(pid_file)!r}).write_text(str(p.pid));"
            )

            result = _bounded_run(
                [sys.executable, "-c", child_code],
                timeout=5.0,
                max_output_bytes=4096,
            )

            self.assertEqual(result.returncode, 0)
            self.assertTrue(pid_file.exists())

            child_pid = int(pid_file.read_text(encoding="utf-8"))

            try:
                self.assertTrue(
                    self._wait_until_stopped(child_pid),
                    f"Descendant masih berjalan: PID {child_pid}",
                )
            finally:
                if self._pid_state(child_pid) not in (None, "Z"):
                    try:
                        os.kill(child_pid, 9)
                    except ProcessLookupError:
                        pass

    def test_stdin_delivery_is_covered_by_timeout(self):
        payload = b"x" * (4 * 1024 * 1024)

        with self.assertRaisesRegex(
            SandboxUnavailableError,
            "timed out",
        ):
            _bounded_run(
                [
                    sys.executable,
                    "-c",
                    "import time; time.sleep(60)",
                ],
                timeout=0.25,
                max_output_bytes=4096,
                stdin_data=payload,
            )

    def test_stdout_and_stderr_are_captured(self):
        result = _bounded_run(
            [
                sys.executable,
                "-c",
                (
                    "import sys;"
                    "sys.stdout.buffer.write(b'OUT');"
                    "sys.stderr.buffer.write(b'ERR')"
                ),
            ],
            timeout=5.0,
            max_output_bytes=4096,
        )

        self.assertEqual(result.returncode, 0)
        self.assertEqual(result.stdout, b"OUT")
        self.assertEqual(result.stderr, b"ERR")

    def test_output_limit_terminates_command(self):
        with self.assertRaisesRegex(
            SandboxUnavailableError,
            "output exceeded bound",
        ):
            _bounded_run(
                [
                    sys.executable,
                    "-c",
                    (
                        "import sys,time;"
                        "sys.stdout.write('x'*100000);"
                        "sys.stdout.flush();"
                        "time.sleep(60)"
                    ),
                ],
                timeout=5.0,
                max_output_bytes=128,
            )


class GVisorHostProbeTests(unittest.TestCase):
    def setUp(self):
        self.temp_dir = tempfile.TemporaryDirectory()
        self.root = Path(self.temp_dir.name)
        self.proc = self.root / "proc"
        self.sys = self.root / "sys"

        (self.proc / "sys/kernel/seccomp").mkdir(parents=True)
        (self.proc / "self/ns").mkdir(parents=True)
        (self.sys / "fs/cgroup").mkdir(parents=True)

        (self.proc / "sys/kernel/seccomp/actions_avail").write_text(
            "kill_process kill_thread trap errno user_notif trace log allow",
            encoding="utf-8",
        )
        (self.proc / "self/status").write_text(
            "Name:\ttest\nSeccomp:\t0\nNoNewPrivs:\t0\n",
            encoding="utf-8",
        )
        (self.proc / "self/cgroup").write_text("0::/test\n", encoding="utf-8")
        (self.sys / "fs/cgroup/cgroup.controllers").write_text(
            "cpu memory pids", encoding="utf-8"
        )

        for namespace in ("user", "pid", "mnt", "net", "ipc", "uts", "cgroup"):
            (self.proc / f"self/ns/{namespace}").symlink_to("namespace:[12345]")

    def tearDown(self):
        self.temp_dir.cleanup()

    def make_probe(self, runsc=None):
        return GVisorHostProbe(
            proc_root=self.proc,
            sys_root=self.sys,
            executable_lookup=lambda name: runsc,
            system_lookup=lambda: "Linux",
            machine_lookup=lambda: "x86_64",
            kernel_lookup=lambda: "6.8.0-test",
        )

    def test_collects_read_only_host_observations(self):
        evidence = self.make_probe().collect()

        self.assertEqual(evidence.get("os"), "Linux")
        self.assertEqual(evidence.get("architecture"), "x86_64")
        self.assertEqual(evidence.get("kernel_release"), "6.8.0-test")
        self.assertEqual(
            evidence.get("seccomp_actions"),
            "kill_process kill_thread trap errno user_notif trace log allow",
        )
        self.assertEqual(evidence.get("process_seccomp_mode"), "0")
        self.assertEqual(evidence.get("process_no_new_privs"), "0")
        self.assertEqual(evidence.get("namespace_pid"), "namespace:[12345]")
        self.assertEqual(evidence.get("cgroup_v2_controllers"), "cpu memory pids")
        self.assertEqual(evidence.get("runsc_path"), "not_found")
        self.assertEqual(evidence.unknown, ())

    def test_missing_observation_remains_unknown(self):
        (self.proc / "sys/kernel/seccomp/actions_avail").unlink()

        evidence = self.make_probe().collect()

        self.assertIsNone(evidence.get("seccomp_actions"))
        self.assertIn("seccomp_actions", evidence.unknown)

    def test_runsc_presence_is_only_an_observation(self):
        evidence = self.make_probe("/usr/bin/runsc").collect()

        self.assertEqual(evidence.get("runsc_path"), "/usr/bin/runsc")

    def test_evidence_text_disclaims_enforcement(self):
        evidence = self.make_probe().collect()

        self.assertIn("OBSERVED architecture=x86_64", evidence.to_text())
        self.assertIn("do not prove isolation enforcement", evidence.to_text())

    def test_evidence_rejects_duplicate_observation_keys(self):
        with self.assertRaises(ValueError):
            HostCapabilityEvidence(
                observations=(
                    ("architecture", "x86_64"),
                    ("architecture", "aarch64"),
                ),
                unknown=(),
            )

    def test_evidence_rejects_empty_observation_value(self):
        with self.assertRaises(ValueError):
            HostCapabilityEvidence(
                observations=(("architecture", ""),),
                unknown=(),
            )

    def test_lookup_failures_are_recorded_as_unknown(self):
        def fail_lookup(*args):
            raise OSError("lookup failed")

        probe = GVisorHostProbe(
            proc_root=self.proc,
            sys_root=self.sys,
            executable_lookup=fail_lookup,
            system_lookup=fail_lookup,
            machine_lookup=fail_lookup,
            kernel_lookup=fail_lookup,
        )
        evidence = probe.collect()

        for name in ("os", "architecture", "kernel_release", "runsc_path"):
            with self.subTest(name=name):
                self.assertIn(name, evidence.unknown)
                self.assertIsNone(evidence.get(name))

    def test_evidence_rejects_observed_and_unknown_overlap(self):
        with self.assertRaises(ValueError):
            HostCapabilityEvidence(
                observations=(("architecture", "x86_64"),),
                unknown=("architecture",),
            )


class RunscDiscoveryTests(unittest.TestCase):
    def test_missing_runsc_raises(self):
        with self.assertRaises(RunscDiscoveryError):
            discover_runsc(executable_lookup=lambda name: None)

    def test_non_executable_raises(self):
        with tempfile.NamedTemporaryFile() as tmp:
            path = tmp.name
            with self.assertRaises(RunscDiscoveryError):
                discover_runsc(executable_lookup=lambda name: path)

    def test_version_parse_success(self):
        with tempfile.NamedTemporaryFile() as tmp:
            path = tmp.name
            os.chmod(path, 0o755)

            def fake_runner(argv, **kwargs):
                self.assertEqual(argv[0], path)
                self.assertEqual(argv[1], "--version")
                return subprocess.CompletedProcess(
                    args=argv,
                    returncode=0,
                    stdout=b"runsc version release-20241201.0\n",
                    stderr=b"",
                )

            info = discover_runsc(
                executable_lookup=lambda name: path,
                version_runner=fake_runner,
            )
            self.assertEqual(info.path, str(Path(path).resolve()))
            self.assertIn("release-20241201.0", info.version)
            self.assertIsInstance(info, RunscRuntimeInfo)

    def test_version_command_timeout_raises(self):
        with tempfile.NamedTemporaryFile() as tmp:
            path = tmp.name
            os.chmod(path, 0o755)

            def timeout_runner(argv, **kwargs):
                raise SandboxUnavailableError("command timed out")

            with self.assertRaises(RunscDiscoveryError):
                discover_runsc(
                    executable_lookup=lambda name: path,
                    version_runner=timeout_runner,
                )

    def test_container_id_unique_and_bounded(self):
        ids = {_make_container_id() for _ in range(50)}
        self.assertEqual(len(ids), 50)
        for cid in ids:
            self.assertTrue(cid.startswith("zen-"))
            self.assertLessEqual(len(cid), 64)


class GVisorBackendTests(unittest.TestCase):
    def setUp(self):
        self.temp_dir = tempfile.TemporaryDirectory()
        self.root = Path(self.temp_dir.name)
        self.policy = SandboxPolicy(self.root)

    def tearDown(self):
        self.temp_dir.cleanup()

    def test_probe_never_claims_enforced_controls(self):
        backend = GVisorBackend(
            executable_lookup=lambda name: None,
        )
        report = backend.probe(self.policy)

        self.assertEqual(report.enforced_controls, frozenset())
        self.assertEqual(
            report.missing_controls,
            frozenset(
                {
                    "process_isolation",
                    "filesystem_isolation",
                    "network_isolation",
                    "resource_limits",
                    "secret_isolation",
                }
            ),
        )
        self.assertIn("read-only observations", report.evidence)
        self.assertIn("enforced_controls is empty", report.evidence)

    def test_probe_rejects_invalid_policy_type(self):
        backend = GVisorBackend(executable_lookup=lambda name: None)

        with self.assertRaises(SandboxUnavailableError):
            backend.probe(object())

    def test_probe_records_discovery_failure(self):
        backend = GVisorBackend(executable_lookup=lambda name: None)
        report = backend.probe(self.policy)
        self.assertIn("runsc_discovery=failed", report.evidence)

    def test_runtime_fails_closed_before_execution(self):
        class ExecutionSpyBackend(GVisorBackend):
            def __init__(self):
                super().__init__(executable_lookup=lambda name: None)
                self.execute_called = False

            def execute(self, request, policy, output):
                self.execute_called = True
                return super().execute(request, policy, output)

        backend = ExecutionSpyBackend()
        runtime = SandboxRuntime(self.policy, backend)

        with self.assertRaises(SandboxUnavailableError):
            runtime.run(["echo", "must-not-run"], cwd=self.root)

        self.assertFalse(backend.execute_called)

    def test_direct_execute_refuses_when_runsc_missing(self):
        backend = GVisorBackend(executable_lookup=lambda name: None)
        output = SandboxOutputCollector(self.policy.max_output_bytes)
        request = SandboxRequest(
            argv=("echo", "hello"),
            cwd=self.root,
            environment={},
            stdin=b"",
        )

        with self.assertRaises(SandboxUnavailableError) as ctx:
            backend.execute(request, self.policy, output)

        self.assertIn("unproven", str(ctx.exception).lower())

    def test_direct_execute_refuses_unproven_controls_with_runsc_present(self):
        # S-01: a discoverable runsc must not be enough to run a workload.
        runner = mock.Mock()
        backend = GVisorBackend(command_runner=runner)
        backend._resolve_runtime = mock.Mock(
            return_value=RunscRuntimeInfo(
                path="/usr/bin/runsc",
                version="test",
                platform="systrap",
                raw_version_output="test",
            )
        )
        request = SandboxRequest(argv=("/workspace/x",), cwd=self.root)
        output = SandboxOutputCollector(self.policy.max_output_bytes)

        with self.assertRaisesRegex(SandboxUnavailableError, "unproven"):
            backend.execute(request, self.policy, output)

        runner.assert_not_called()

    def test_gated_lifecycle_still_refuses_when_runsc_missing(self):
        backend = _LifecycleTestBackend(executable_lookup=lambda name: None)
        request = SandboxRequest(argv=("/workspace/x",), cwd=self.root)
        output = SandboxOutputCollector(self.policy.max_output_bytes)

        with self.assertRaisesRegex(SandboxUnavailableError, "runsc unavailable"):
            backend.execute(request, self.policy, output)

    def test_execute_rejects_invalid_request_type(self):
        backend = GVisorBackend(executable_lookup=lambda name: None)
        output = SandboxOutputCollector(1024)

        with self.assertRaises(SandboxExecutionError):
            backend.execute(None, self.policy, output)

    def test_execute_rejects_invalid_output_type(self):
        backend = GVisorBackend(executable_lookup=lambda name: None)
        request = SandboxRequest(
            argv=("true",),
            cwd=self.root,
            environment={},
            stdin=b"",
        )

        with self.assertRaises(SandboxExecutionError):
            backend.execute(request, self.policy, object())

    def test_no_host_fallback_on_discovery_failure(self):
        """Even if we monkey-patch, execute must not run the argv on host."""
        backend = GVisorBackend(executable_lookup=lambda name: None)
        output = SandboxOutputCollector(self.policy.max_output_bytes)
        request = SandboxRequest(
            argv=("echo", "host-fallback-forbidden"),
            cwd=self.root,
            environment={},
            stdin=b"",
        )

        with self.assertRaises(SandboxUnavailableError):
            backend.execute(request, self.policy, output)

        self.assertEqual(output.stdout, b"")
        self.assertEqual(output.stderr, b"")

    def test_probe_with_mocked_successful_discovery(self):
        with tempfile.NamedTemporaryFile() as tmp:
            path = tmp.name
            os.chmod(path, 0o755)

            with mock.patch(
                "zen.sandbox.gvisor_backend.discover_runsc",
                return_value=RunscRuntimeInfo(
                    path=path,
                    version="test-1.0",
                    platform="systrap",
                    raw_version_output="runsc version test-1.0",
                ),
            ):
                backend = GVisorBackend(
                    executable_lookup=lambda name: path,
                )
                report = backend.probe(self.policy)
                self.assertEqual(report.enforced_controls, frozenset())
                self.assertIn("runsc_discovery=success", report.evidence)
                self.assertIn("test-1.0", report.evidence)

    def _make_execute_cleanup_failure_fixture(
        self, run_side_effect=None, cleanup_succeeds=False
    ):
        runtime = RunscRuntimeInfo(
            path="/usr/bin/runsc",
            version="test",
            platform="systrap",
            raw_version_output="test",
        )
        backend = _LifecycleTestBackend()
        backend._resolve_runtime = mock.Mock(return_value=runtime)

        cleanup_report = mock.Mock()
        cleanup_report.security_relevant_failure = not cleanup_succeeds
        cleanup_report.termination_attempted = False
        cleanup_report.termination_command_succeeded = False
        cleanup_report.termination_error = ""
        cleanup_report.delete_attempted = True
        cleanup_report.delete_succeeded = cleanup_succeeds
        cleanup_report.delete_error = "" if cleanup_succeeds else "delete denied"
        cleanup_report.state_dir_error = ""
        # Delete only happens after verified stop, so success implies stop verified.
        cleanup_report.stop_verification_attempted = True
        cleanup_report.stop_verified = cleanup_succeeds
        cleanup_report.stop_verification_error = (
            "" if cleanup_succeeds else "status=running"
        )
        cleanup_report.to_evidence_lines.return_value = [
            f"OBSERVED cleanup_delete_succeeded={cleanup_succeeds}"
        ]

        cleanup_calls = []

        def cleanup(
            runtime_arg,
            container_id,
            state_dir,
            *,
            container_was_registered,
            termination_required=False,
            delegated_cgroup=None,
            delegated_cgroup_limits_verified=False,
            delegated_cgroup_observation_error="",
        ):
            cleanup_calls.append((container_id, termination_required, delegated_cgroup))
            return cleanup_report

        backend._cleanup = mock.Mock(side_effect=cleanup)

        if run_side_effect is None:
            backend._run = mock.Mock(
                return_value=subprocess.CompletedProcess(
                    args=["runsc", "run"],
                    returncode=0,
                    stdout=b"",
                    stderr=b"",
                )
            )
        else:
            backend._run = mock.Mock(side_effect=run_side_effect)

        request = SandboxRequest(
            argv=("echo", "cleanup-test"),
            cwd=self.root,
            environment={},
            stdin=b"",
        )
        output = SandboxOutputCollector(self.policy.max_output_bytes)

        def invoke():
            with (
                mock.patch(
                    "zen.sandbox.gvisor_backend._prepare_minimal_rootfs",
                    return_value=[],
                ),
                mock.patch(
                    "zen.sandbox.gvisor_backend.build_oci_config",
                    return_value={},
                ),
                mock.patch(
                    "zen.sandbox.gvisor_backend.write_oci_bundle",
                ),
            ):
                return backend.execute(request, self.policy, output)

        return backend, invoke, cleanup_report, cleanup_calls

    def test_execute_uses_pre_exec_cgroup_launcher(self):
        backend, invoke, _report, cleanup_calls = (
            self._make_execute_cleanup_failure_fixture(cleanup_succeeds=True)
        )

        result = invoke()

        argv = backend._run.call_args.args[0]
        self.assertEqual(argv[0], sys.executable)
        self.assertEqual(argv[1:3], ["-I", "-S"])
        self.assertTrue(argv[3].endswith("/cgroup_exec.py"))
        self.assertEqual(argv[4:6], ["--cgroup-dir", str(cleanup_calls[0][2].path)])
        self.assertEqual(argv[6], "--")
        self.assertEqual(argv[7:9], ["/usr/bin/runsc", "run"])
        self.assertIn(
            "OBSERVED oci_cgroups_path=not_used_host_preexec_attachment",
            result.evidence_lines,
        )
        self.assertIsNotNone(cleanup_calls[0][2])

    def test_cleanup_terminates_and_removes_delegated_cgroup(self):
        backend = _LifecycleTestBackend()
        cgroup = backend.delegated_cgroup_manager.create("zen-cleanup01", self.policy)
        runtime = RunscRuntimeInfo(
            path="/usr/bin/runsc",
            version="test",
            platform="systrap",
            raw_version_output="test",
        )

        report = backend._cleanup(
            runtime,
            cgroup.sandbox_id,
            None,
            container_was_registered=False,
            delegated_cgroup=cgroup,
            delegated_cgroup_limits_verified=True,
        )

        self.assertTrue(report.delegated_cgroup_termination_verified)
        self.assertTrue(report.delegated_cgroup_removed)
        self.assertFalse(report.security_relevant_failure)
        self.assertIn(
            "OBSERVED cleanup_delegated_cgroup_removed=True",
            report.to_evidence_lines(),
        )

    def test_cleanup_failure_retains_state_when_cgroup_kill_is_unverified(self):
        manager = _FakeDelegatedCgroupManager()
        manager.terminate_all = lambda cgroup: False
        backend = GVisorBackend(delegated_cgroup_manager=manager)
        cgroup = manager.create("zen-cleanup02", self.policy)
        state_dir = self.root / "retained-state"
        state_dir.mkdir()
        runtime = RunscRuntimeInfo(
            path="/usr/bin/runsc",
            version="test",
            platform="systrap",
            raw_version_output="test",
        )

        report = backend._cleanup(
            runtime,
            cgroup.sandbox_id,
            state_dir,
            container_was_registered=False,
            delegated_cgroup=cgroup,
            delegated_cgroup_limits_verified=True,
        )

        self.assertTrue(report.security_relevant_failure)
        self.assertFalse(report.delegated_cgroup_termination_verified)
        self.assertFalse(report.delegated_cgroup_remove_attempted)
        self.assertTrue(report.state_dir_retained)
        self.assertTrue(state_dir.exists())

    def test_execute_refuses_without_delegated_cgroup_root(self):
        backend = GVisorBackend()
        backend.probe = lambda policy: CapabilityReport(
            enforced_controls=REQUIRED_CONTROLS,
            evidence="TEST ONLY: gate opened to test delegated-root requirement",
        )
        backend._resolve_runtime = mock.Mock()
        request = SandboxRequest(argv=("/workspace/x",), cwd=self.root)

        with self.assertRaisesRegex(
            SandboxUnavailableError, "delegated cgroup v2 root"
        ):
            backend.execute(
                request,
                self.policy,
                SandboxOutputCollector(self.policy.max_output_bytes),
            )
        backend._resolve_runtime.assert_not_called()

    def test_execute_timeout_returns_attempt_and_cleanup_evidence(self):
        backend, invoke, _report, cleanup_calls = (
            self._make_execute_cleanup_failure_fixture(
                run_side_effect=SandboxUnavailableError(
                    "command timed out after 1 seconds"
                ),
                cleanup_succeeds=True,
            )
        )

        result = invoke()

        self.assertTrue(result.timed_out)
        self.assertEqual(result.exit_code, -1)
        # Stop is verified by cleanup after the timeout kill (CP-2).
        self.assertTrue(result.stop_verified)

        self.assertNotIn(
            "ATTEMPTED stop_action=kill_process_group",
            result.evidence_lines,
        )
        self.assertIn(
            "OBSERVED stop_reason=timeout",
            result.evidence_lines,
        )
        self.assertIn(
            "OBSERVED cleanup_delete_succeeded=True",
            result.evidence_lines,
        )

        self.assertFalse(
            any(
                line.startswith("OBSERVED stop_action=")
                for line in result.evidence_lines
            )
        )

        self.assertEqual(
            tuple(backend.last_evidence_lines),
            result.evidence_lines,
        )
        self.assertEqual(len(cleanup_calls), 1)
        self.assertTrue(cleanup_calls[0][1])

    def test_execute_success_does_not_require_guest_termination(self):
        _backend, invoke, _report, cleanup_calls = (
            self._make_execute_cleanup_failure_fixture(
                cleanup_succeeds=True,
            )
        )

        result = invoke()

        self.assertEqual(result.exit_code, 0)
        self.assertEqual(len(cleanup_calls), 1)
        self.assertFalse(cleanup_calls[0][1])

    def test_execute_nonzero_exit_does_not_require_redundant_termination(self):
        _backend, invoke, _report, cleanup_calls = (
            self._make_execute_cleanup_failure_fixture(
                run_side_effect=lambda *args, **kwargs: subprocess.CompletedProcess(
                    args=["runsc", "run"],
                    returncode=23,
                    stdout=b"",
                    stderr=b"workload failed",
                ),
                cleanup_succeeds=True,
            )
        )

        result = invoke()

        self.assertEqual(result.exit_code, 23)
        self.assertEqual(len(cleanup_calls), 1)
        self.assertFalse(cleanup_calls[0][1])

    def test_execute_output_overflow_requires_guest_termination(self):
        _backend, invoke, _report, cleanup_calls = (
            self._make_execute_cleanup_failure_fixture(
                run_side_effect=SandboxUnavailableError("output exceeded bound"),
                cleanup_succeeds=True,
            )
        )

        with self.assertRaises(SandboxExecutionError):
            invoke()

        self.assertEqual(len(cleanup_calls), 1)
        self.assertTrue(cleanup_calls[0][1])

    def test_execute_success_is_cancelled_when_cleanup_fails(self):
        backend, invoke, _report, cleanup_calls = (
            self._make_execute_cleanup_failure_fixture()
        )

        with self.assertRaises(SandboxExecutionError) as ctx:
            invoke()

        self.assertIn("fail-closed cleanup failure", str(ctx.exception))
        self.assertIn("container deletion failed", str(ctx.exception))
        self.assertEqual(len(cleanup_calls), 1)
        backend._cleanup.assert_called_once()
        self.assertTrue(
            any(
                line.startswith("FAIL cleanup_security_relevant_failure=")
                for line in backend.last_evidence_lines
            )
        )

    def test_execute_cleanup_failure_preserves_execution_exception_context(self):
        backend, invoke, _report, cleanup_calls = (
            self._make_execute_cleanup_failure_fixture(
                run_side_effect=SandboxUnavailableError("runner failed")
            )
        )

        with self.assertRaises(SandboxExecutionError) as ctx:
            invoke()

        self.assertIn("fail-closed cleanup failure", str(ctx.exception))
        original = ctx.exception.__context__
        self.assertIsInstance(original, SandboxExecutionError)
        self.assertIn("runsc run failed", str(original))
        self.assertIsInstance(original.__cause__, SandboxUnavailableError)
        self.assertTrue(cleanup_calls[0][1])
        self.assertEqual(len(cleanup_calls), 1)
        backend._cleanup.assert_called_once()

    def test_cleanup_reports_retained_state_directory_path(self):
        import shutil
        import tempfile
        from pathlib import Path

        state_dir = Path(tempfile.mkdtemp(prefix="zen-gvisor-retained-test-")).resolve()

        try:

            def runner(argv, **kwargs):
                return subprocess.CompletedProcess(
                    args=argv,
                    returncode=1,
                    stdout=b"",
                    stderr=b"termination denied",
                )

            backend = GVisorBackend(command_runner=runner)
            runtime = RunscRuntimeInfo(
                path="/usr/bin/runsc",
                version="test",
                platform="systrap",
                raw_version_output="test",
            )

            report = backend._cleanup(
                runtime,
                "zen-retained-state-test",
                state_dir,
                container_was_registered=True,
                termination_required=True,
            )

            self.assertEqual(report.state_dir_path, str(state_dir))
            self.assertTrue(report.state_dir_retained)
            self.assertEqual(report.state_dir_status, "retained")
            self.assertFalse(report.state_dir_removed)
            self.assertTrue(state_dir.is_dir())

            evidence = report.to_evidence_lines()
            self.assertIn(
                f"OBSERVED cleanup_state_dir_path={state_dir}",
                evidence,
            )
            self.assertIn(
                "OBSERVED cleanup_state_dir_retained=True",
                evidence,
            )
            self.assertIn(
                "OBSERVED cleanup_state_dir_status=retained",
                evidence,
            )
        finally:
            shutil.rmtree(state_dir, ignore_errors=True)

    def test_cleanup_termination_failure_preserves_state_and_skips_delete(self):
        calls = []

        def runner(argv, **kwargs):
            calls.append(argv)
            return subprocess.CompletedProcess(
                args=argv,
                returncode=1,
                stdout=b"",
                stderr=b"termination denied",
            )

        backend = GVisorBackend(command_runner=runner)
        state_dir = mock.Mock()
        runtime = RunscRuntimeInfo(
            path="/usr/bin/runsc",
            version="test",
            platform="systrap",
            raw_version_output="test",
        )

        report = backend._cleanup(
            runtime,
            "zen-termination-fail",
            state_dir,
            container_was_registered=True,
            termination_required=True,
        )

        self.assertEqual(len(calls), 11)
        self.assertEqual(
            calls[0][1:],
            ["kill", "--all", "zen-termination-fail", "KILL"],
        )
        self.assertTrue(all(call[1] == "state" for call in calls[1:]))
        self.assertTrue(report.termination_attempted)
        self.assertFalse(report.termination_command_succeeded)
        self.assertFalse(report.delete_attempted)
        self.assertFalse(report.state_dir_removed)
        state_dir.cleanup.assert_not_called()
        self.assertTrue(report.security_relevant_failure)

    def test_cleanup_verifies_stopped_even_when_kill_fails(self):
        calls = []

        def runner(argv, **kwargs):
            calls.append(argv)

            if argv[1] == "kill":
                return subprocess.CompletedProcess(
                    args=argv,
                    returncode=1,
                    stdout=b"",
                    stderr=b"container already stopped",
                )

            if argv[1] == "state":
                if any(call[1] == "delete" for call in calls[:-1]):
                    return _state_absent("zen-kill-failed-but-stopped")
                return subprocess.CompletedProcess(
                    args=argv,
                    returncode=0,
                    stdout=STATE_STOPPED,
                    stderr=b"",
                )

            if argv[1] == "delete":
                return subprocess.CompletedProcess(
                    args=argv,
                    returncode=0,
                    stdout=b"",
                    stderr=b"",
                )

            raise AssertionError(f"unexpected runsc command: {argv}")

        backend = GVisorBackend(command_runner=runner)
        state_dir = mock.Mock()
        runtime = RunscRuntimeInfo(
            path="/usr/bin/runsc",
            version="test",
            platform="systrap",
            raw_version_output="test",
        )

        report = backend._cleanup(
            runtime,
            "zen-kill-failed-but-stopped",
            state_dir,
            container_was_registered=True,
            termination_required=True,
        )

        self.assertEqual(
            [call[1] for call in calls],
            ["kill", "state", "delete", "state"],
        )
        self.assertTrue(report.termination_attempted)
        self.assertFalse(report.termination_command_succeeded)
        self.assertTrue(report.stop_verification_attempted)
        self.assertTrue(report.stop_verified)
        self.assertTrue(report.delete_succeeded)
        self.assertTrue(report.state_dir_removed)
        self.assertFalse(report.security_relevant_failure)
        state_dir.cleanup.assert_called_once()

    def test_cleanup_accepts_already_destroyed_runsc_container(self):
        calls = []

        def runner(argv, **kwargs):
            calls.append(argv)

            if argv[1] == "state":
                return subprocess.CompletedProcess(
                    args=argv,
                    returncode=128,
                    stdout=b"",
                    stderr=(
                        b"FetchSpec failed: loading container "
                        b'"zen-already-destroyed": file does not exist'
                    ),
                )

            raise AssertionError(f"unexpected command for absent container: {argv}")

        backend = GVisorBackend(command_runner=runner)
        state_dir = mock.Mock()
        runtime = RunscRuntimeInfo(
            path="/usr/bin/runsc",
            version="test",
            platform="systrap",
            raw_version_output="test",
        )

        report = backend._cleanup(
            runtime,
            "zen-already-destroyed",
            state_dir,
            container_was_registered=True,
            termination_required=False,
        )

        self.assertEqual([call[1] for call in calls], ["state"])
        self.assertTrue(report.stop_verification_attempted)
        self.assertTrue(report.stop_verified)
        self.assertFalse(report.termination_attempted)
        self.assertFalse(report.delete_attempted)
        self.assertFalse(report.delete_succeeded)
        self.assertTrue(report.state_dir_removed)
        self.assertFalse(report.state_dir_retained)
        self.assertFalse(report.security_relevant_failure)
        state_dir.cleanup.assert_called_once()

    def test_cleanup_escalates_after_normal_exit_leaves_container_running(self):
        calls = []
        state_calls = 0
        deleted = False

        def runner(argv, **kwargs):
            nonlocal state_calls, deleted
            calls.append(argv)
            if argv[1] == "state":
                if deleted:
                    return subprocess.CompletedProcess(
                        args=argv,
                        returncode=128,
                        stdout=b"",
                        stderr=(
                            b"FetchSpec failed: loading container "
                            b'"zen-normal-exit-still-running": file does not exist'
                        ),
                    )
                state_calls += 1
                payload = STATE_RUNNING if state_calls <= 10 else STATE_STOPPED
                return subprocess.CompletedProcess(
                    args=argv, returncode=0, stdout=payload, stderr=b""
                )
            if argv[1] == "kill":
                return subprocess.CompletedProcess(
                    args=argv, returncode=0, stdout=b"", stderr=b""
                )
            if argv[1] == "delete":
                deleted = True
                return subprocess.CompletedProcess(
                    args=argv, returncode=0, stdout=b"", stderr=b""
                )
            raise AssertionError(f"unexpected command: {argv}")

        backend = GVisorBackend(command_runner=runner)
        state_dir = mock.Mock()
        runtime = RunscRuntimeInfo(
            path="/usr/bin/runsc",
            version="test",
            platform="systrap",
            raw_version_output="test",
        )
        with mock.patch("zen.sandbox.gvisor_backend.time.sleep"):
            report = backend._cleanup(
                runtime,
                "zen-normal-exit-still-running",
                state_dir,
                container_was_registered=True,
                termination_required=False,
            )

        self.assertEqual(
            [call[1] for call in calls],
            ["state"] * 10 + ["kill", "state", "delete", "state"],
        )
        self.assertTrue(report.termination_attempted)
        self.assertTrue(report.termination_command_succeeded)
        self.assertTrue(report.stop_verified)
        self.assertTrue(report.delete_succeeded)
        self.assertTrue(report.state_dir_removed)
        self.assertFalse(report.security_relevant_failure)
        state_dir.cleanup.assert_called_once()

    def test_cleanup_retains_state_when_escalation_cannot_stop_container(self):
        calls = []

        def runner(argv, **kwargs):
            calls.append(argv)
            if argv[1] == "state":
                return subprocess.CompletedProcess(
                    args=argv, returncode=0, stdout=STATE_RUNNING, stderr=b""
                )
            if argv[1] == "kill":
                return subprocess.CompletedProcess(
                    args=argv, returncode=0, stdout=b"", stderr=b""
                )
            raise AssertionError(f"unexpected command: {argv}")

        backend = GVisorBackend(command_runner=runner)
        state_dir = mock.Mock()
        runtime = RunscRuntimeInfo(
            path="/usr/bin/runsc",
            version="test",
            platform="systrap",
            raw_version_output="test",
        )
        with mock.patch("zen.sandbox.gvisor_backend.time.sleep"):
            report = backend._cleanup(
                runtime,
                "zen-normal-exit-still-running",
                state_dir,
                container_was_registered=True,
                termination_required=False,
            )

        self.assertEqual(
            [call[1] for call in calls],
            ["state"] * 10 + ["kill"] + ["state"] * 10,
        )
        self.assertTrue(report.termination_attempted)
        self.assertTrue(report.termination_command_succeeded)
        self.assertFalse(report.stop_verified)
        self.assertFalse(report.delete_attempted)
        self.assertFalse(report.state_dir_removed)
        self.assertTrue(report.state_dir_retained)
        self.assertTrue(report.security_relevant_failure)
        state_dir.cleanup.assert_not_called()

    def test_cleanup_does_not_accept_absent_error_for_different_container(self):
        calls = []

        def runner(argv, **kwargs):
            calls.append(argv)
            return subprocess.CompletedProcess(
                args=argv,
                returncode=128,
                stdout=b"",
                stderr=(
                    b"FetchSpec failed: loading container "
                    b'"zen-someone-else": file does not exist'
                ),
            )

        backend = GVisorBackend(command_runner=runner)
        runtime = RunscRuntimeInfo(
            path="/usr/bin/runsc",
            version="test",
            platform="systrap",
            raw_version_output="test",
        )

        with mock.patch("zen.sandbox.gvisor_backend.time.sleep"):
            verified, detail = backend._verify_stopped(
                runtime,
                "zen-expected-container",
                {},
            )

        self.assertFalse(verified)
        self.assertIn("runsc state exited 128", detail)
        self.assertEqual(len(calls), 10)

    def test_cleanup_does_not_accept_absent_message_with_extra_output(self):
        calls = []

        def runner(argv, **kwargs):
            calls.append(argv)
            return subprocess.CompletedProcess(
                args=argv,
                returncode=128,
                stdout=b"",
                stderr=(
                    b"FetchSpec failed: loading container "
                    b'"zen-expected-container": file does not exist'
                    b"\nadditional diagnostic"
                ),
            )

        backend = GVisorBackend(command_runner=runner)
        runtime = RunscRuntimeInfo(
            path="/usr/bin/runsc",
            version="test",
            platform="systrap",
            raw_version_output="test",
        )

        with mock.patch("zen.sandbox.gvisor_backend.time.sleep"):
            verified, detail = backend._verify_stopped(
                runtime,
                "zen-expected-container",
                {},
            )

        self.assertFalse(verified)
        self.assertIn("runsc state exited 128", detail)
        self.assertEqual(len(calls), 10)

    def test_cleanup_does_not_accept_generic_state_error_as_absent(self):
        calls = []

        def runner(argv, **kwargs):
            calls.append(argv)
            if argv[1] == "state":
                return subprocess.CompletedProcess(
                    args=argv,
                    returncode=128,
                    stdout=b"",
                    stderr=b"permission denied",
                )
            if argv[1] == "kill":
                return subprocess.CompletedProcess(
                    args=argv,
                    returncode=0,
                    stdout=b"",
                    stderr=b"",
                )

            raise AssertionError(f"unexpected command for unverified state: {argv}")

        backend = GVisorBackend(command_runner=runner)
        state_dir = mock.Mock()
        runtime = RunscRuntimeInfo(
            path="/usr/bin/runsc",
            version="test",
            platform="systrap",
            raw_version_output="test",
        )

        with mock.patch("zen.sandbox.gvisor_backend.time.sleep"):
            report = backend._cleanup(
                runtime,
                "zen-generic-state-error",
                state_dir,
                container_was_registered=True,
                termination_required=False,
            )

        self.assertEqual(len(calls), 21)
        self.assertTrue(all(call[1] == "state" for call in calls[:10]))
        self.assertEqual(
            calls[10][1:5],
            ["kill", "--all", "zen-generic-state-error", "KILL"],
        )
        self.assertTrue(all(call[1] == "state" for call in calls[11:]))
        self.assertTrue(report.termination_attempted)
        self.assertTrue(report.termination_command_succeeded)
        self.assertFalse(report.stop_verified)
        self.assertFalse(report.delete_attempted)
        self.assertFalse(report.state_dir_removed)
        self.assertTrue(report.state_dir_retained)
        self.assertTrue(report.security_relevant_failure)
        state_dir.cleanup.assert_not_called()

    def test_cleanup_termination_precedes_delete_and_state_removal(self):
        calls = []

        def runner(argv, **kwargs):
            calls.append(argv)
            if _is_state_call(argv) and any(call[1] == "delete" for call in calls[:-1]):
                return _state_absent("zen-termination-success")
            return subprocess.CompletedProcess(
                args=argv,
                returncode=0,
                stdout=STATE_STOPPED if _is_state_call(argv) else b"",
                stderr=b"",
            )

        backend = GVisorBackend(command_runner=runner)
        state_dir = mock.Mock()
        runtime = RunscRuntimeInfo(
            path="/usr/bin/runsc",
            version="test",
            platform="systrap",
            raw_version_output="test",
        )

        report = backend._cleanup(
            runtime,
            "zen-termination-success",
            state_dir,
            container_was_registered=True,
            termination_required=True,
        )

        self.assertEqual(
            [call[1:] for call in calls],
            [
                ["kill", "--all", "zen-termination-success", "KILL"],
                ["state", "zen-termination-success"],
                ["delete", "--force", "zen-termination-success"],
                ["state", "zen-termination-success"],
            ],
        )
        self.assertTrue(report.termination_attempted)
        self.assertTrue(report.termination_command_succeeded)
        self.assertTrue(report.delete_succeeded)
        self.assertTrue(report.state_dir_removed)
        state_dir.cleanup.assert_called_once()
        self.assertFalse(report.security_relevant_failure)

    def test_cleanup_success_records_container_and_state_cleanup(self):
        calls = []

        def runner(argv, **kwargs):
            calls.append(argv)
            if _is_state_call(argv) and any(call[1] == "delete" for call in calls[:-1]):
                return _state_absent("zen-cleanup-success")
            return subprocess.CompletedProcess(
                args=argv,
                returncode=0,
                stdout=STATE_STOPPED if _is_state_call(argv) else b"",
                stderr=b"",
            )

        backend = GVisorBackend(command_runner=runner)
        state_dir = mock.Mock()
        runtime = RunscRuntimeInfo(
            path="/usr/bin/runsc",
            version="test",
            platform="systrap",
            raw_version_output="test",
        )

        report = backend._cleanup(
            runtime,
            "zen-cleanup-success",
            state_dir,
            container_was_registered=True,
        )

        self.assertEqual(len(calls), 3)
        self.assertEqual(calls[0][1], "state")
        self.assertEqual(calls[1][1:3], ["delete", "--force"])
        self.assertTrue(report.delete_attempted)
        self.assertTrue(report.delete_succeeded)
        self.assertTrue(report.delete_verification_attempted)
        self.assertTrue(report.delete_verified)
        self.assertTrue(report.state_dir_removed)
        self.assertFalse(report.security_relevant_failure)
        state_dir.cleanup.assert_called_once()

    def test_cleanup_delete_failure_is_security_relevant(self):
        def runner(argv, **kwargs):
            if _is_state_call(argv):
                return subprocess.CompletedProcess(
                    args=argv, returncode=0, stdout=STATE_STOPPED, stderr=b""
                )
            return subprocess.CompletedProcess(
                args=argv, returncode=1, stdout=b"", stderr=b"delete denied"
            )

        backend = GVisorBackend(command_runner=runner)
        state_dir = mock.Mock()
        runtime = RunscRuntimeInfo(
            path="/usr/bin/runsc",
            version="test",
            platform="systrap",
            raw_version_output="test",
        )

        report = backend._cleanup(
            runtime,
            "zen-cleanup-delete-fail",
            state_dir,
            container_was_registered=True,
        )

        self.assertTrue(report.delete_attempted)
        self.assertFalse(report.delete_succeeded)
        self.assertIn("delete denied", report.delete_error)
        self.assertFalse(report.state_dir_removed)
        state_dir.cleanup.assert_not_called()
        self.assertTrue(report.security_relevant_failure)

    def test_cleanup_state_directory_failure_is_security_relevant(self):
        calls = []

        def runner(argv, **kwargs):
            calls.append(argv)
            if _is_state_call(argv) and any(call[1] == "delete" for call in calls[:-1]):
                return _state_absent("zen-cleanup-state-fail")
            return subprocess.CompletedProcess(
                args=argv,
                returncode=0,
                stdout=STATE_STOPPED if _is_state_call(argv) else b"",
                stderr=b"",
            )

        backend = GVisorBackend(command_runner=runner)
        state_dir = mock.Mock()
        state_dir.cleanup.side_effect = OSError("directory busy")
        runtime = RunscRuntimeInfo(
            path="/usr/bin/runsc",
            version="test",
            platform="systrap",
            raw_version_output="test",
        )

        report = backend._cleanup(
            runtime,
            "zen-cleanup-state-fail",
            state_dir,
            container_was_registered=True,
        )

        self.assertTrue(report.delete_succeeded)
        self.assertFalse(report.state_dir_removed)
        self.assertIn("directory busy", report.state_dir_error)
        self.assertTrue(report.security_relevant_failure)

    def _cleanup_with_state_replies(self, container_id, state_replies):
        """Run _cleanup with kill exit 0 and a scripted sequence of state replies."""
        calls = []
        replies = list(state_replies)

        def runner(argv, **kwargs):
            calls.append(argv)
            if _is_state_call(argv):
                if any(call[1] == "delete" for call in calls[:-1]):
                    return _state_absent(container_id)
                stdout = replies.pop(0) if len(replies) > 1 else replies[0]
                return subprocess.CompletedProcess(
                    args=argv, returncode=0, stdout=stdout, stderr=b""
                )
            return subprocess.CompletedProcess(
                args=argv, returncode=0, stdout=b"", stderr=b""
            )

        backend = GVisorBackend(command_runner=runner)
        state_dir = mock.Mock()
        runtime = RunscRuntimeInfo(
            path="/usr/bin/runsc",
            version="test",
            platform="systrap",
            raw_version_output="test",
        )

        with mock.patch("zen.sandbox.gvisor_backend.time.sleep"):
            report = backend._cleanup(
                runtime,
                container_id,
                state_dir,
                container_was_registered=True,
                termination_required=True,
            )
        return report, calls, state_dir

    def test_kill_exit_zero_with_processes_persisting_fails_closed(self):
        # CP-2 / F-07: kill exit 0 is only a request outcome. While runsc
        # still reports the container running, delete must not happen.
        report, calls, state_dir = self._cleanup_with_state_replies(
            "zen-processes-persist", [STATE_RUNNING]
        )

        self.assertTrue(report.termination_command_succeeded)
        self.assertTrue(report.stop_verification_attempted)
        self.assertFalse(report.stop_verified)
        self.assertIn("status=running", report.stop_verification_error)
        self.assertFalse([c for c in calls if c[1] == "delete"])
        self.assertFalse(report.delete_attempted)
        self.assertFalse(report.state_dir_removed)
        state_dir.cleanup.assert_not_called()
        self.assertTrue(report.security_relevant_failure)
        self.assertIn(
            "OBSERVED cleanup_stop_verified=False",
            report.to_evidence_lines(),
        )

    def test_stop_verification_polls_until_runsc_reports_stopped(self):
        report, calls, _state_dir = self._cleanup_with_state_replies(
            "zen-poll-stop",
            [STATE_RUNNING, STATE_RUNNING, STATE_STOPPED],
        )

        self.assertEqual(
            [c[1] for c in calls],
            ["kill", "state", "state", "state", "delete", "state"],
        )
        self.assertTrue(report.stop_verified)
        self.assertTrue(report.delete_succeeded)
        self.assertTrue(report.state_dir_removed)
        self.assertFalse(report.security_relevant_failure)

    def test_unparseable_or_non_stopped_state_is_not_verified(self):
        for stdout in (b"", b"not json", b'["stopped"]', b'{"status": "paused"}'):
            with self.subTest(stdout=stdout):
                report, calls, _state_dir = self._cleanup_with_state_replies(
                    "zen-unverified", [stdout]
                )

                self.assertFalse(report.stop_verified)
                self.assertFalse([c for c in calls if c[1] == "delete"])
                self.assertFalse(report.state_dir_removed)
                self.assertTrue(report.security_relevant_failure)

    def test_cleanup_delete_success_without_verified_absence_preserves_state(self):
        calls = []

        def runner(argv, **kwargs):
            calls.append(argv)
            if _is_state_call(argv):
                return subprocess.CompletedProcess(
                    args=argv, returncode=0, stdout=STATE_STOPPED, stderr=b""
                )
            if argv[1] == "delete":
                return subprocess.CompletedProcess(
                    args=argv, returncode=0, stdout=b"", stderr=b""
                )
            raise AssertionError(f"unexpected runsc command: {argv}")

        backend = GVisorBackend(command_runner=runner)
        state_dir = mock.Mock()
        runtime = RunscRuntimeInfo(
            path="/usr/bin/runsc",
            version="test",
            platform="systrap",
            raw_version_output="test",
        )

        with mock.patch("zen.sandbox.gvisor_backend.time.sleep"):
            report = backend._cleanup(
                runtime,
                "zen-delete-not-verified",
                state_dir,
                container_was_registered=True,
            )

        self.assertTrue(report.delete_succeeded)
        self.assertTrue(report.delete_verification_attempted)
        self.assertFalse(report.delete_verified)
        self.assertIn("container still present", report.delete_verification_error)
        self.assertTrue(report.state_dir_retained)
        self.assertFalse(report.state_dir_removed)
        self.assertEqual(report.cleanup_status, "UNKNOWN")
        state_dir.cleanup.assert_not_called()
        self.assertTrue(report.security_relevant_failure)

    def test_cleanup_delete_requires_exact_not_found_response(self):
        calls = []

        def runner(argv, **kwargs):
            calls.append(argv)
            if _is_state_call(argv):
                if any(call[1] == "delete" for call in calls[:-1]):
                    detail = (
                        "unexpected prefix: FetchSpec failed: loading container "
                        '"zen-delete-prefix": file does not exist'
                    )
                    return subprocess.CompletedProcess(
                        args=argv,
                        returncode=128,
                        stdout=b"",
                        stderr=detail.encode("utf-8"),
                    )
                return subprocess.CompletedProcess(
                    args=argv, returncode=0, stdout=STATE_STOPPED, stderr=b""
                )
            if argv[1] == "delete":
                return subprocess.CompletedProcess(
                    args=argv, returncode=0, stdout=b"", stderr=b""
                )
            raise AssertionError(f"unexpected runsc command: {argv}")

        backend = GVisorBackend(command_runner=runner)
        state_dir = mock.Mock()
        runtime = RunscRuntimeInfo(
            path="/usr/bin/runsc",
            version="test",
            platform="systrap",
            raw_version_output="test",
        )

        with mock.patch("zen.sandbox.gvisor_backend.time.sleep"):
            report = backend._cleanup(
                runtime,
                "zen-delete-prefix",
                state_dir,
                container_was_registered=True,
            )

        self.assertTrue(report.delete_succeeded)
        self.assertFalse(report.delete_verified)
        self.assertTrue(report.delete_verification_error)
        self.assertTrue(report.state_dir_retained)
        state_dir.cleanup.assert_not_called()

    def test_cleanup_repeated_call_is_idempotent(self):
        import shutil
        import tempfile
        from pathlib import Path

        state_path = Path(tempfile.mkdtemp(prefix="zen-gvisor-repeat-"))
        calls = []

        def first_runner(argv, **kwargs):
            calls.append(argv)
            if _is_state_call(argv):
                if any(call[1] == "delete" for call in calls[:-1]):
                    return _state_absent("zen-repeat-cleanup")
                return subprocess.CompletedProcess(
                    args=argv, returncode=0, stdout=STATE_STOPPED, stderr=b""
                )
            if argv[1] == "delete":
                return subprocess.CompletedProcess(
                    args=argv, returncode=0, stdout=b"", stderr=b""
                )
            raise AssertionError(f"unexpected runsc command: {argv}")

        runtime = RunscRuntimeInfo(
            path="/usr/bin/runsc",
            version="test",
            platform="systrap",
            raw_version_output="test",
        )
        try:
            backend = GVisorBackend(command_runner=first_runner)
            first = backend._cleanup(
                runtime,
                "zen-repeat-cleanup",
                state_path,
                container_was_registered=True,
            )
            self.assertTrue(first.delete_verified)
            self.assertTrue(first.state_dir_removed)
            self.assertFalse(state_path.exists())

            second_calls = []

            def second_runner(argv, **kwargs):
                second_calls.append(argv)
                return _state_absent("zen-repeat-cleanup")

            backend2 = GVisorBackend(command_runner=second_runner)
            second = backend2._cleanup(
                runtime,
                "zen-repeat-cleanup",
                state_path,
                container_was_registered=True,
            )
            self.assertTrue(second.stop_verified)
            self.assertEqual(second.stop_verification_result, "absent")
            self.assertFalse(second.delete_attempted)
            self.assertTrue(second.state_dir_removed)
            self.assertEqual(second.cleanup_status, "PROVEN")
            self.assertEqual([call[1] for call in second_calls], ["state"])
        finally:
            shutil.rmtree(state_path, ignore_errors=True)

    def test_cleanup_report_serializes_command_and_verification_separately(self):
        report = CleanupReport(
            container_id="zen-evidence-cleanup",
            termination_attempted=True,
            termination_command_succeeded=True,
            stop_verification_attempted=True,
            stop_verified=True,
            stop_verification_result="stopped",
            delete_attempted=True,
            delete_succeeded=True,
            delete_verification_attempted=True,
            delete_verified=True,
            state_dir_removed=True,
            state_dir_path="/tmp/zen-evidence-cleanup",
            state_dir_status="removed",
        )

        evidence = report.to_evidence_lines()
        self.assertIn("OBSERVED cleanup_termination_attempted=True", evidence)
        self.assertIn("OBSERVED cleanup_termination_command_succeeded=True", evidence)
        self.assertIn("OBSERVED cleanup_stop_verified=True", evidence)
        self.assertIn("OBSERVED cleanup_delete_succeeded=True", evidence)
        self.assertIn("OBSERVED cleanup_delete_verification_attempted=True", evidence)
        self.assertIn("OBSERVED cleanup_delete_verified=True", evidence)
        self.assertIn("OBSERVED cleanup_state_dir_removed=True", evidence)
        self.assertIn("OBSERVED cleanup_status=PROVEN", evidence)

    def test_execute_reports_unverified_delete_in_failure_reason(self):
        def runner(argv, **kwargs):
            if _is_state_call(argv):
                return subprocess.CompletedProcess(
                    args=argv, returncode=0, stdout=STATE_STOPPED, stderr=b""
                )
            return subprocess.CompletedProcess(
                args=argv, returncode=0, stdout=b"", stderr=b""
            )

        backend = _LifecycleTestBackend(command_runner=runner)
        backend._cached_runtime = RunscRuntimeInfo(
            path="/usr/bin/runsc",
            version="test",
            platform="systrap",
            raw_version_output="test",
        )
        request = SandboxRequest(
            argv=("echo", "cleanup-test"),
            cwd=self.root,
            environment={},
            stdin=b"",
        )
        output = SandboxOutputCollector(self.policy.max_output_bytes)

        with (
            mock.patch(
                "zen.sandbox.gvisor_backend._prepare_minimal_rootfs",
                return_value=[],
            ),
            mock.patch(
                "zen.sandbox.gvisor_backend.build_oci_config",
                return_value={},
            ),
            mock.patch(
                "zen.sandbox.gvisor_backend.write_oci_bundle",
            ),
            mock.patch("zen.sandbox.gvisor_backend.time.sleep"),
            self.assertRaises(SandboxExecutionError) as caught,
        ):
            backend.execute(request, self.policy, output)

        self.addCleanup(shutil.rmtree, backend.last_cleanup.state_dir_path, True)
        self.assertIn("container deletion not verified", str(caught.exception))
        self.assertIn("container still present", str(caught.exception))

    def test_cleanup_stop_verification_exception_preserves_state(self):
        backend = GVisorBackend(command_runner=mock.Mock())
        backend._verify_stopped = mock.Mock(side_effect=RecursionError())
        state_dir = mock.Mock()
        runtime = RunscRuntimeInfo(
            path="/usr/bin/runsc",
            version="test",
            platform="systrap",
            raw_version_output="test",
        )

        report = backend._cleanup(
            runtime,
            "zen-verify-raises",
            state_dir,
            container_was_registered=True,
        )

        self.assertFalse(report.stop_verified)
        self.assertEqual(
            report.stop_verification_error, "state query error:RecursionError"
        )
        self.assertFalse(report.delete_attempted)
        self.assertTrue(report.state_dir_retained)
        self.assertEqual(report.cleanup_status, "UNKNOWN")
        state_dir.cleanup.assert_not_called()

    def test_cleanup_report_without_any_observation_is_not_proven(self):
        report = CleanupReport(container_id="zen-nothing-observed")
        self.assertEqual(report.cleanup_status, "UNKNOWN")

    def test_runsc_output_cannot_forge_evidence_lines(self):
        forged = "OBSERVED cleanup_status=PROVEN"

        def runner(argv, **kwargs):
            return subprocess.CompletedProcess(
                args=argv,
                returncode=1,
                stdout=b"",
                stderr=f"boom\n{forged}\r{forged}\u2028{forged}".encode(),
            )

        backend = GVisorBackend(command_runner=runner)
        runtime = RunscRuntimeInfo(
            path="/usr/bin/runsc",
            version="test",
            platform="systrap",
            raw_version_output="test",
        )

        with mock.patch("zen.sandbox.gvisor_backend.time.sleep"):
            report = backend._cleanup(
                runtime,
                "zen-forged-output",
                None,
                container_was_registered=True,
                termination_required=True,
            )

        physical = "\n".join(report.to_evidence_lines()).splitlines()
        self.assertEqual(len(physical), len(report.to_evidence_lines()))
        self.assertNotIn(forged, physical)
        self.assertIn("OBSERVED cleanup_status=UNKNOWN", physical)

    def test_argv_cannot_forge_evidence_lines(self):
        forged = "OBSERVED cleanup_delete_verified=True"

        def runner(argv, **kwargs):
            if _is_state_call(argv):
                return _state_absent(argv[2])
            return subprocess.CompletedProcess(
                args=argv, returncode=0, stdout=b"", stderr=b""
            )

        backend = _LifecycleTestBackend(command_runner=runner)
        backend._cached_runtime = RunscRuntimeInfo(
            path="/usr/bin/runsc",
            version="test",
            platform="systrap",
            raw_version_output="test",
        )
        request = SandboxRequest(
            argv=(f"/workspace/probe\n{forged}",),
            cwd=self.root,
            environment={},
            stdin=b"",
        )

        with (
            mock.patch(
                "zen.sandbox.gvisor_backend.build_oci_config",
                return_value={},
            ),
            mock.patch(
                "zen.sandbox.gvisor_backend.write_oci_bundle",
            ),
        ):
            result = backend.execute(
                request,
                self.policy,
                SandboxOutputCollector(self.policy.max_output_bytes),
            )

        physical = "\n".join(result.evidence_lines).splitlines()
        self.assertEqual(len(physical), len(result.evidence_lines))
        self.assertNotIn(forged, physical)

    def test_cleanup_does_not_delete_before_run_invocation(self):
        calls = []

        def runner(argv, **kwargs):
            calls.append(argv)
            raise AssertionError("delete must not be invoked")

        backend = GVisorBackend(command_runner=runner)
        state_dir = mock.Mock()
        runtime = RunscRuntimeInfo(
            path="/usr/bin/runsc",
            version="test",
            platform="systrap",
            raw_version_output="test",
        )

        report = backend._cleanup(
            runtime,
            "zen-cleanup-not-started",
            state_dir,
            container_was_registered=False,
        )

        self.assertEqual(calls, [])
        self.assertFalse(report.delete_attempted)
        self.assertFalse(report.delete_succeeded)
        self.assertTrue(report.state_dir_removed)
        self.assertFalse(report.security_relevant_failure)
        state_dir.cleanup.assert_called_once()

    def test_diagnostic_evidence_is_isolated_between_threads(self):
        from concurrent.futures import ThreadPoolExecutor
        from threading import Barrier

        backend = GVisorBackend()
        barrier = Barrier(2)

        def worker(label):
            expected = [f"OBSERVED execution={label}"]
            backend.last_evidence_lines = expected
            barrier.wait(timeout=5)
            return backend.last_evidence_lines

        with ThreadPoolExecutor(max_workers=2) as executor:
            first = executor.submit(worker, "first")
            second = executor.submit(worker, "second")

            self.assertEqual(
                first.result(timeout=10),
                ["OBSERVED execution=first"],
            )
            self.assertEqual(
                second.result(timeout=10),
                ["OBSERVED execution=second"],
            )

    def test_diagnostic_cleanup_is_isolated_between_threads(self):
        from concurrent.futures import ThreadPoolExecutor
        from threading import Barrier

        backend = GVisorBackend()
        barrier = Barrier(2)

        def worker(container_id):
            backend.last_cleanup = CleanupReport(container_id=container_id)
            barrier.wait(timeout=5)
            report = backend.last_cleanup
            return None if report is None else report.container_id

        with ThreadPoolExecutor(max_workers=2) as executor:
            first = executor.submit(worker, "zen-first")
            second = executor.submit(worker, "zen-second")

            self.assertEqual(first.result(timeout=10), "zen-first")
            self.assertEqual(second.result(timeout=10), "zen-second")

    def test_execute_invalid_request_clears_stale_diagnostics(self):
        backend = GVisorBackend()
        backend.last_evidence_lines = ["OBSERVED old_execution=true"]
        backend.last_cleanup = CleanupReport(container_id="zen-old")

        output = SandboxOutputCollector(1024)

        with self.assertRaises(SandboxExecutionError):
            backend.execute(None, self.policy, output)

        self.assertEqual(backend.last_evidence_lines, [])
        self.assertIsNone(backend.last_cleanup)


if __name__ == "__main__":
    unittest.main()
