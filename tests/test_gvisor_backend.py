"""Unit tests for gVisor host probe and runsc backend foundation.

These tests exercise orchestration, discovery, fail-closed behavior, and
lifecycle error paths. They do NOT prove that gVisor isolation controls
are enforced on any host. Integration tests that require a real runsc
are skipped when the runtime is absent.
"""

from __future__ import annotations

import os
import subprocess
import tempfile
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
    SandboxOutputCollector,
    SandboxRequest,
)
from zen.sandbox.gvisor_backend import (
    RunscDiscoveryError,
    RunscRuntimeInfo,
    discover_runsc,
    _make_container_id,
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
        (self.proc / "self/cgroup").write_text(
            "0::/test\n", encoding="utf-8"
        )
        (self.sys / "fs/cgroup/cgroup.controllers").write_text(
            "cpu memory pids", encoding="utf-8"
        )

        for namespace in ("user", "pid", "mnt", "net", "ipc", "uts", "cgroup"):
            (self.proc / f"self/ns/{namespace}").symlink_to(
                "namespace:[12345]"
            )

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
        self.assertEqual(
            evidence.get("cgroup_v2_controllers"), "cpu memory pids"
        )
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
            frozenset({
                "process_isolation",
                "filesystem_isolation",
                "network_isolation",
                "resource_limits",
                "secret_isolation",
            }),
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

        self.assertIn("runsc unavailable", str(ctx.exception).lower())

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


@unittest.skip(
    "real runsc integration tests require a validated host and runsc binary; "
    "not executed in this environment (enforcement remains NOT_TESTED)"
)
class GVisorRunscIntegrationTests(unittest.TestCase):
    """Conditional integration tests.

    These tests are intentionally skipped unless a real, independently
    validated runsc environment is present. They must never be treated as
    proof of the five isolation controls.
    """

    def test_real_runsc_lifecycle_placeholder(self):
        self.fail("integration tests are not enabled on this host")


if __name__ == "__main__":
    unittest.main()
