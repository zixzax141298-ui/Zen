import tempfile
import unittest
from pathlib import Path

from zen.sandbox import (
    GVisorBackend,
    GVisorHostProbe,
    HostCapabilityEvidence,
    SandboxExecutionError,
    SandboxPolicy,
    SandboxRuntime,
    SandboxUnavailableError,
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
                observations=(("architecture", "x86_64"),
                              ("architecture", "aarch64")),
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


class GVisorBackendTests(unittest.TestCase):
    def setUp(self):
        self.temp_dir = tempfile.TemporaryDirectory()
        self.root = Path(self.temp_dir.name)
        self.policy = SandboxPolicy(self.root)

    def tearDown(self):
        self.temp_dir.cleanup()

    def test_probe_never_claims_enforced_controls(self):
        backend = GVisorBackend()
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

    def test_probe_rejects_invalid_policy_type(self):
        backend = GVisorBackend()

        with self.assertRaises(SandboxUnavailableError):
            backend.probe(object())

    def test_runtime_fails_closed_before_execution(self):
        class ExecutionSpyBackend(GVisorBackend):
            def __init__(self):
                super().__init__()
                self.execute_called = False

            def execute(self, request, policy, output):
                self.execute_called = True
                return super().execute(request, policy, output)

        backend = ExecutionSpyBackend()
        runtime = SandboxRuntime(self.policy, backend)

        with self.assertRaises(SandboxUnavailableError):
            runtime.run(["echo", "must-not-run"], cwd=self.root)

        self.assertFalse(backend.execute_called)

    def test_direct_execute_refuses_host_fallback(self):
        backend = GVisorBackend()

        with self.assertRaisesRegex(
            SandboxExecutionError, "refusing host fallback"
        ):
            backend.execute(None, self.policy, None)


if __name__ == "__main__":
    unittest.main()
