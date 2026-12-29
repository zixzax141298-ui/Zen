import tempfile
import unittest
from pathlib import Path

from zen.sandbox import (
    REQUIRED_CONTROLS,
    CapabilityReport,
    SandboxExecutionError,
    SandboxPolicy,
    SandboxResult,
    SandboxRuntime,
    SandboxUnavailableError,
)
from zen.sandbox.contracts import (SandboxOutputCollector, SandboxRequest)


class FakeBackend:
    def __init__(
        self,
        controls=REQUIRED_CONTROLS,
        evidence="test-only fake backend",
    ):
        self.controls = frozenset(controls)
        self.evidence = evidence
        self.request = None

    def probe(self, policy):
        return CapabilityReport(self.controls, self.evidence)

    def execute(self, request, policy, output):
        self.request = request
        output.write_stdout(b"ok")
        return SandboxResult(0, stop_verified=True)


class SandboxRequestContractTests(unittest.TestCase):
    def test_environment_is_copied_into_immutable_snapshot(self):
        original = {"SAFE": "original"}
        request = SandboxRequest(
            ("echo",), Path("."), original, b""
        )

        original["SAFE"] = "modified"

        self.assertEqual(request.environment["SAFE"], "original")

        with self.assertRaises(TypeError):
            request.environment["SAFE"] = "changed"

    def test_invalid_argv_is_rejected_at_construction(self):
        with self.assertRaises(ValueError):
            SandboxRequest((123,), Path("."), {}, b"")

    def test_invalid_stdin_is_rejected_at_construction(self):
        with self.assertRaises(ValueError):
            SandboxRequest(("echo",), Path("."), {}, "not-bytes")

    def test_invalid_environment_entry_is_rejected(self):
        with self.assertRaises(ValueError):
            SandboxRequest(
                ("echo",), Path("."), {"SAFE": 123}, b""
            )


class CapabilityReportContractTests(unittest.TestCase):
    def test_unknown_control_is_rejected_at_construction(self):
        with self.assertRaises(ValueError):
            CapabilityReport(
                frozenset({"unknown_control"}),
                "test evidence",
            )

    def test_mutable_control_set_is_rejected(self):
        with self.assertRaises(ValueError):
            CapabilityReport(
                set(REQUIRED_CONTROLS),
                "test evidence",
            )

    def test_empty_evidence_is_rejected(self):
        for evidence in ("", "   "):
            with self.subTest(evidence=repr(evidence)):
                with self.assertRaises(ValueError):
                    CapabilityReport(REQUIRED_CONTROLS, evidence)

    def test_non_string_evidence_is_rejected(self):
        with self.assertRaises(ValueError):
            CapabilityReport(REQUIRED_CONTROLS, None)


class SandboxRequestNulContractTests(unittest.TestCase):
    def test_embedded_nul_in_argv_is_rejected(self):
        with self.assertRaises(ValueError):
            SandboxRequest(("echo" + chr(0) + "bad",), Path("."), {}, b"")

    def test_embedded_nul_in_environment_is_rejected(self):
        with self.assertRaises(ValueError):
            SandboxRequest(
                ("echo",), Path("."), {"SAFE": "bad" + chr(0) + "value"}, b""
            )


class SandboxPolicyTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.root = Path(self.temp.name).resolve()
        self.policy = SandboxPolicy(
            self.root,
            allowed_environment=frozenset({"LANG", "LC_ALL"}),
        )

    def tearDown(self):
        self.temp.cleanup()

    def test_environment_allowlist_rejects_frozenset_subclass(self):
        class CustomFrozenSet(frozenset):
            pass

        with self.assertRaises(ValueError):
            SandboxPolicy(
                self.root,
                allowed_environment=CustomFrozenSet({"LANG"}),
            )

    def test_network_is_rejected_by_policy(self):
        with self.assertRaises(ValueError):
            SandboxPolicy(self.root, network_enabled=True)

    def test_path_must_remain_inside_workspace(self):
        self.assertTrue(self.policy.contains_path(self.root))
        self.assertFalse(self.policy.contains_path(self.root.parent))

    def test_invalid_workspace_root_type_is_rejected(self):
        for root in (None, 123, object()):
            with self.subTest(root_type=type(root).__name__):
                with self.assertRaises(ValueError):
                    SandboxPolicy(root)

    def test_symlink_to_external_directory_is_rejected(self):
        with tempfile.TemporaryDirectory() as outside:
            outside_root = Path(outside)
            link = self.root / "external-link"
            link.symlink_to(outside_root, target_is_directory=True)

            self.assertFalse(self.policy.contains_path(link))
            self.assertFalse(self.policy.contains_path(link / "file.txt"))

    def test_symlink_to_internal_directory_is_accepted(self):
        target = self.root / "inside"
        target.mkdir()
        link = self.root / "internal-link"
        link.symlink_to(target, target_is_directory=True)

        self.assertTrue(self.policy.contains_path(link))
        self.assertTrue(self.policy.contains_path(link / "file.txt"))


    def test_probe_keyboard_interrupt_is_not_swallowed(self):
        class InterruptBackend(FakeBackend):
            def probe(self, policy):
                raise KeyboardInterrupt()

        with self.assertRaises(KeyboardInterrupt):
            SandboxRuntime(self.policy, InterruptBackend()).run(
                ["echo"], cwd=self.root
            )

    def test_execute_system_exit_is_not_swallowed(self):
        class ExitBackend(FakeBackend):
            def execute(self, request, policy, output):
                raise SystemExit(7)

        with self.assertRaises(SystemExit):
            SandboxRuntime(self.policy, ExitBackend()).run(
                ["echo"], cwd=self.root
            )

    def test_probe_runtime_error_fails_closed_without_execution(self):
        class ProbeFailureBackend(FakeBackend):
            def __init__(self):
                super().__init__()
                self.execute_called = False

            def probe(self, policy):
                raise RuntimeError("simulated probe failure")

            def execute(self, request, policy, output):
                self.execute_called = True
                return super().execute(request, policy, output)

        backend = ProbeFailureBackend()

        with self.assertRaises(SandboxUnavailableError):
            SandboxRuntime(self.policy, backend).run(
                ["echo"], cwd=self.root
            )

        self.assertFalse(backend.execute_called)
        self.assertIsNone(backend.request)

    def test_execute_runtime_error_is_normalized(self):
        class ExecuteFailureBackend(FakeBackend):
            def __init__(self):
                super().__init__()
                self.execute_called = False

            def execute(self, request, policy, output):
                self.execute_called = True
                raise RuntimeError("simulated execution failure")

        backend = ExecuteFailureBackend()

        with self.assertRaises(SandboxExecutionError):
            SandboxRuntime(self.policy, backend).run(
                ["echo"], cwd=self.root
            )

        self.assertTrue(backend.execute_called)

    def test_missing_backend_fails_closed(self):
        with self.assertRaises(SandboxUnavailableError):
            SandboxRuntime(self.policy).run(["echo"], cwd=self.root)

    def test_missing_isolation_capability_fails_closed(self):
        backend = FakeBackend(
            REQUIRED_CONTROLS - {"network_isolation"}
        )
        with self.assertRaises(SandboxUnavailableError):
            SandboxRuntime(self.policy, backend).run(
                ["echo"], cwd=self.root
            )
        self.assertIsNone(backend.request)

    def test_invalid_capability_report_type_fails_closed(self):
        class InvalidReportBackend(FakeBackend):
            def probe(self, policy):
                return object()

        with self.assertRaises(SandboxUnavailableError):
            SandboxRuntime(
                self.policy, InvalidReportBackend()
            ).run(["echo"], cwd=self.root)

    def test_unknown_capability_control_fails_closed(self):
        class InvalidControlsBackend(FakeBackend):
            def probe(self, policy):
                report = object.__new__(CapabilityReport)
                object.__setattr__(
                    report,
                    "enforced_controls",
                    REQUIRED_CONTROLS | {"unknown_control"},
                )
                object.__setattr__(report, "evidence", "test evidence")
                return report

        with self.assertRaises(SandboxUnavailableError):
            SandboxRuntime(
                self.policy, InvalidControlsBackend()
            ).run(["echo"], cwd=self.root)

    def test_invalid_capability_evidence_type_fails_closed(self):
        class InvalidEvidenceBackend(FakeBackend):
            def probe(self, policy):
                report = object.__new__(CapabilityReport)
                object.__setattr__(
                    report, "enforced_controls", REQUIRED_CONTROLS
                )
                object.__setattr__(report, "evidence", None)
                return report

        with self.assertRaises(SandboxUnavailableError):
            SandboxRuntime(
                self.policy, InvalidEvidenceBackend()
            ).run(["echo"], cwd=self.root)

    def test_invalid_exit_code_fails_closed(self):
        class InvalidExitCodeBackend(FakeBackend):
            def execute(self, request, policy, output):
                return SandboxResult(True)

        with self.assertRaises(SandboxExecutionError):
            SandboxRuntime(
                self.policy, InvalidExitCodeBackend()
            ).run(["echo"], cwd=self.root)

    def test_invalid_timed_out_type_fails_closed(self):
        class InvalidTimeoutBackend(FakeBackend):
            def execute(self, request, policy, output):
                return SandboxResult(0, timed_out=1)

        with self.assertRaises(SandboxExecutionError):
            SandboxRuntime(
                self.policy, InvalidTimeoutBackend()
            ).run(["echo"], cwd=self.root)

    def test_adversarial_result_bypassing_constructor_is_rejected(self):
        class BytesSubclass(bytes):
            pass

        invalid_cases = (
            ("exit_code", True),
            ("timed_out", 1),
            ("stdout", BytesSubclass(b"")),
            ("stderr", BytesSubclass(b"")),
        )

        class AdversarialBackend(FakeBackend):
            def __init__(self, result):
                super().__init__()
                self.result = result

            def execute(self, request, policy, output):
                return self.result

        for field, invalid_value in invalid_cases:
            with self.subTest(field=field):
                result = object.__new__(SandboxResult)

                values = {
                    "exit_code": 0,
                    "stdout": b"",
                    "stderr": b"",
                    "timed_out": False,
                }
                values[field] = invalid_value

                for name, value in values.items():
                    object.__setattr__(result, name, value)

                backend = AdversarialBackend(result)

                with self.assertRaises(SandboxExecutionError):
                    SandboxRuntime(
                        self.policy, backend
                    ).run(["echo"], cwd=self.root)

    def test_adversarial_empty_evidence_bypassing_constructor_fails_closed(self):
        invalid_evidence = ("", "   ")

        class AdversarialEvidenceBackend(FakeBackend):
            def __init__(self, evidence):
                super().__init__()
                self.evidence = evidence

            def probe(self, policy):
                report = object.__new__(CapabilityReport)
                object.__setattr__(
                    report, "enforced_controls", REQUIRED_CONTROLS
                )
                object.__setattr__(report, "evidence", self.evidence)
                return report

        for evidence in invalid_evidence:
            with self.subTest(evidence=repr(evidence)):
                backend = AdversarialEvidenceBackend(evidence)

                with self.assertRaises(SandboxUnavailableError):
                    SandboxRuntime(
                        self.policy, backend
                    ).run(["echo"], cwd=self.root)

                self.assertIsNone(backend.request)

    def test_empty_backend_evidence_fails_closed(self):
        backend = FakeBackend(evidence=" ")
        with self.assertRaises(SandboxUnavailableError):
            SandboxRuntime(self.policy, backend).run(
                ["echo"], cwd=self.root
            )
        self.assertIsNone(backend.request)

    def test_sensitive_environment_is_rejected(self):
        backend = FakeBackend()
        with self.assertRaises(ValueError):
            SandboxRuntime(self.policy, backend).run(
                ["echo"],
                cwd=self.root,
                environment={"GITHUB_TOKEN": "not-a-real-token"},
            )
        self.assertIsNone(backend.request)

    def test_non_allowlisted_environment_is_rejected(self):
        backend = FakeBackend()
        with self.assertRaises(ValueError):
            SandboxRuntime(self.policy, backend).run(
                ["echo"], cwd=self.root, environment={"HOME": "/tmp"}
            )
        self.assertIsNone(backend.request)

    def test_only_allowlisted_environment_reaches_backend(self):
        backend = FakeBackend()
        result = SandboxRuntime(self.policy, backend).run(
            ["echo", "ok"],
            cwd=self.root,
            environment={"LANG": "C"},
        )
        self.assertEqual(result.stdout, b"ok")
        self.assertEqual(backend.request.environment, {"LANG": "C"})

    def test_invalid_cwd_types_are_rejected_before_backend(self):
        invalid_paths = (None, 123, object())

        for cwd in invalid_paths:
            with self.subTest(cwd_type=type(cwd).__name__):
                backend = FakeBackend()
                with self.assertRaises(ValueError):
                    SandboxRuntime(self.policy, backend).run(
                        ["echo"], cwd=cwd
                    )
                self.assertIsNone(backend.request)

    def test_cwd_resolution_errors_are_normalized(self):
        class BrokenPath:
            def __fspath__(self):
                raise OSError("simulated path resolution failure")

        backend = FakeBackend()

        with self.assertRaises(ValueError):
            SandboxRuntime(self.policy, backend).run(
                ["echo"], cwd=BrokenPath()
            )

        self.assertIsNone(backend.request)

    def test_working_directory_outside_workspace_is_rejected(self):
        backend = FakeBackend()
        with self.assertRaises(ValueError):
            SandboxRuntime(self.policy, backend).run(
                ["echo"], cwd=self.root.parent
            )
        self.assertIsNone(backend.request)

    def test_shell_command_string_is_rejected(self):
        backend = FakeBackend()
        with self.assertRaises(ValueError):
            SandboxRuntime(self.policy, backend).run(
                "echo ok; id", cwd=self.root
            )
        self.assertIsNone(backend.request)

    def test_argument_vector_is_forwarded_without_shell_interpretation(self):
        backend = FakeBackend()
        SandboxRuntime(self.policy, backend).run(
            ["echo", "ok; id"], cwd=self.root
        )
        self.assertEqual(backend.request.argv, ("echo", "ok; id"))

    def test_stdin_rejects_bytes_subclass_before_backend(self):
        class CustomBytes(bytes):
            pass

        backend = FakeBackend()
        with self.assertRaises(ValueError):
            SandboxRuntime(self.policy, backend).run(
                ["echo"], cwd=self.root, stdin=CustomBytes(b"input")
            )
        self.assertIsNone(backend.request)

    def test_stdin_exact_limit_is_accepted(self):
        backend = FakeBackend()
        policy = SandboxPolicy(self.root, max_stdin_bytes=3)
        SandboxRuntime(policy, backend).run(
            ["echo"], cwd=self.root, stdin=b"123"
        )
        self.assertEqual(backend.request.stdin, b"123")

    def test_stdin_over_limit_rejected_before_backend(self):
        backend = FakeBackend()
        policy = SandboxPolicy(self.root, max_stdin_bytes=3)
        with self.assertRaises(ValueError):
            SandboxRuntime(policy, backend).run(
                ["echo"], cwd=self.root, stdin=b"1234"
            )
        self.assertIsNone(backend.request)

    def test_argv_count_limit(self):
        backend = FakeBackend()
        policy = SandboxPolicy(self.root, max_argv_count=2)
        with self.assertRaises(ValueError):
            SandboxRuntime(policy, backend).run(
                ["echo", "one", "two"], cwd=self.root
            )
        self.assertIsNone(backend.request)

    def test_argv_item_limit_uses_utf8_bytes(self):
        backend = FakeBackend()
        policy = SandboxPolicy(self.root, max_argv_item_bytes=3)
        with self.assertRaises(ValueError):
            SandboxRuntime(policy, backend).run(
                ["echo", "éé"], cwd=self.root
            )
        self.assertIsNone(backend.request)

    def test_argv_total_limit(self):
        backend = FakeBackend()
        policy = SandboxPolicy(
            self.root,
            max_argv_item_bytes=8,
            max_argv_total_bytes=5,
        )
        with self.assertRaises(ValueError):
            SandboxRuntime(policy, backend).run(
                ["echo", "abc"], cwd=self.root
            )
        self.assertIsNone(backend.request)

    def test_environment_count_limit(self):
        backend = FakeBackend()
        policy = SandboxPolicy(
            self.root,
            allowed_environment=frozenset({"LANG", "LC_ALL"}),
            max_environment_count=1,
        )
        with self.assertRaises(ValueError):
            SandboxRuntime(policy, backend).run(
                ["echo"],
                cwd=self.root,
                environment={"LANG": "C", "LC_ALL": "C"},
            )
        self.assertIsNone(backend.request)

    def test_environment_value_limit_uses_utf8_bytes(self):
        backend = FakeBackend()
        policy = SandboxPolicy(
            self.root,
            max_environment_value_bytes=3,
        )
        with self.assertRaises(ValueError):
            SandboxRuntime(policy, backend).run(
                ["echo"], cwd=self.root, environment={"LANG": "éé"}
            )
        self.assertIsNone(backend.request)

    def test_environment_total_limit_includes_key_and_value(self):
        backend = FakeBackend()
        policy = SandboxPolicy(
            self.root,
            max_environment_total_bytes=4,
        )
        with self.assertRaises(ValueError):
            SandboxRuntime(policy, backend).run(
                ["echo"], cwd=self.root, environment={"LANG": "C"}
            )
        self.assertIsNone(backend.request)

    def test_streamed_output_exact_limit_is_accepted_per_stream(self):
        class ExactBackend(FakeBackend):
            def execute(self, request, policy, output):
                output.write_stdout(b"x" * policy.max_output_bytes)
                output.write_stderr(b"y" * policy.max_output_bytes)
                return SandboxResult(0, stop_verified=True)

        result = SandboxRuntime(
            self.policy, ExactBackend()
        ).run(["echo"], cwd=self.root)
        self.assertEqual(len(result.stdout), self.policy.max_output_bytes)
        self.assertEqual(len(result.stderr), self.policy.max_output_bytes)

    def test_streamed_stdout_over_limit_is_rejected(self):
        class OversizedBackend(FakeBackend):
            def execute(self, request, policy, output):
                output.write_stdout(b"x" * (policy.max_output_bytes + 1))
                return SandboxResult(0, stop_verified=True)

        with self.assertRaises(SandboxExecutionError):
            SandboxRuntime(
                self.policy, OversizedBackend()
            ).run(["echo"], cwd=self.root)

    def test_streamed_stderr_over_limit_is_rejected(self):
        class OversizedBackend(FakeBackend):
            def execute(self, request, policy, output):
                output.write_stderr(b"x" * (policy.max_output_bytes + 1))
                return SandboxResult(0, stop_verified=True)

        with self.assertRaises(SandboxExecutionError):
            SandboxRuntime(
                self.policy, OversizedBackend()
            ).run(["echo"], cwd=self.root)

    def test_backend_cannot_bypass_streaming_collector(self):
        class BypassBackend(FakeBackend):
            def execute(self, request, policy, output):
                return SandboxResult(0, b"unbounded", b"")

        with self.assertRaises(SandboxExecutionError):
            SandboxRuntime(
                self.policy, BypassBackend()
            ).run(["echo"], cwd=self.root)

    def test_collector_rejects_bytes_subclass(self):
        class CustomBytes(bytes):
            pass

        output = SandboxOutputCollector(16)
        with self.assertRaises(SandboxExecutionError):
            output.write_stdout(CustomBytes(b"output"))

    def test_collector_rejects_non_bytes_chunks(self):
        output = SandboxOutputCollector(4)
        with self.assertRaises(SandboxExecutionError):
            output.write_stdout("not bytes")

    def test_invalid_policy_resource_limits_are_rejected(self):
        fields = (
            "max_output_bytes",
            "max_stdin_bytes",
            "max_argv_count",
            "max_argv_item_bytes",
            "max_argv_total_bytes",
            "max_environment_count",
            "max_environment_value_bytes",
            "max_environment_total_bytes",
        )
        for field in fields:
            with self.subTest(field=field):
                with self.assertRaises(ValueError):
                    SandboxPolicy(self.root, **{field: 0})

    def test_boolean_policy_limit_is_rejected(self):
        with self.assertRaises(ValueError):
            SandboxPolicy(self.root, max_stdin_bytes=True)


    def test_argv_rejects_embedded_nul_before_backend(self):
        backend = FakeBackend()
        with self.assertRaises(ValueError):
            SandboxRuntime(self.policy, backend).run(
                ["echo", "left\x00right"], cwd=self.root
            )
        self.assertIsNone(backend.request)

    def test_environment_rejects_embedded_nul_before_backend(self):
        backend = FakeBackend()
        policy = SandboxPolicy(
            self.root, allowed_environment=frozenset({"SAFE"})
        )
        with self.assertRaises(ValueError):
            SandboxRuntime(policy, backend).run(
                ["echo"], cwd=self.root,
                environment={"SAFE": "left\x00right"},
            )
        self.assertIsNone(backend.request)

    def test_timeout_requires_finite_positive_number_not_bool(self):
        invalid_values = (
            True, False, 0, -1,
            float("nan"), float("inf"), -float("inf"), "10"
        )
        for value in invalid_values:
            with self.subTest(value=value):
                with self.assertRaises(ValueError):
                    SandboxPolicy(self.root, timeout_seconds=value)

    def test_timeout_rejects_integer_outside_float_range(self):
        with self.assertRaises(ValueError):
            SandboxPolicy(self.root, timeout_seconds=10**1000)

    def test_timeout_accepts_finite_positive_integer_or_float(self):
        for value in (1, 0.001, 10.5):
            with self.subTest(value=value):
                policy = SandboxPolicy(self.root, timeout_seconds=value)
                self.assertEqual(policy.timeout_seconds, value)

    def test_memory_limit_requires_positive_integer_not_bool(self):
        for value in (True, False, 0, -1, 1.5, "1024"):
            with self.subTest(value=value):
                with self.assertRaises(ValueError):
                    SandboxPolicy(self.root, max_memory_bytes=value)

    def test_cpu_limit_requires_positive_integer_not_bool(self):
        for value in (True, False, 0, -1, 1.5, "10"):
            with self.subTest(value=value):
                with self.assertRaises(ValueError):
                    SandboxPolicy(self.root, max_cpu_seconds=value)


class SandboxResultContractTests(unittest.TestCase):
    def test_valid_result_is_accepted(self):
        result = SandboxResult(0, b"stdout", b"stderr", True)

        self.assertEqual(result.exit_code, 0)
        self.assertEqual(result.stdout, b"stdout")
        self.assertEqual(result.stderr, b"stderr")
        self.assertIs(result.timed_out, True)

    def test_invalid_result_fields_are_rejected(self):
        invalid_cases = (
            ("exit_code", True),
            ("exit_code", 1.5),
            ("exit_code", "0"),
            ("stdout", "not bytes"),
            ("stdout", bytearray(b"output")),
            ("stderr", "not bytes"),
            ("stderr", bytearray(b"error")),
            ("timed_out", 1),
            ("timed_out", "false"),
        )

        defaults = {
            "exit_code": 0,
            "stdout": b"",
            "stderr": b"",
            "timed_out": False,
        }

        for field, invalid_value in invalid_cases:
            with self.subTest(field=field, value=invalid_value):
                values = dict(defaults)
                values[field] = invalid_value

                with self.assertRaises(ValueError):
                    SandboxResult(**values)


class SandboxBoundaryConsistencyTests(unittest.TestCase):
    def setUp(self):
        self.temp_dir = tempfile.TemporaryDirectory()
        self.root = Path(self.temp_dir.name)
        self.policy = SandboxPolicy(self.root)

    def tearDown(self):
        self.temp_dir.cleanup()

    def test_backend_probe_and_execute_are_each_called_once_in_order(self):
        class CountingBackend(FakeBackend):
            def __init__(self):
                super().__init__()
                self.calls = []

            def probe(self, policy):
                self.calls.append("probe")
                return super().probe(policy)

            def execute(self, request, policy, output):
                self.calls.append("execute")
                return super().execute(request, policy, output)

        backend = CountingBackend()
        result = SandboxRuntime(
            self.policy, backend
        ).run(["echo"], cwd=self.root)

        self.assertEqual(backend.calls, ["probe", "execute"])
        self.assertEqual(result.stdout, b"ok")

    def test_backend_result_metadata_is_preserved(self):
        class MetadataBackend(FakeBackend):
            def execute(self, request, policy, output):
                output.write_stdout(b"ok")
                return SandboxResult(
                    0,
                    stop_verified=True,
                    evidence_lines=(
                        "OBSERVED backend_stop=confirmed",
                    ),
                )

        result = SandboxRuntime(
            self.policy, MetadataBackend()
        ).run(["echo"], cwd=self.root)

        self.assertTrue(result.stop_verified)
        self.assertEqual(
            result.evidence_lines,
            ("OBSERVED backend_stop=confirmed",),
        )

    def test_unverified_workload_stop_is_rejected_even_on_exit_zero(self):
        # CP-2 / F-06: a result without verified stop must never reach the caller.
        class UnverifiedStopBackend(FakeBackend):
            def execute(self, request, policy, output):
                output.write_stdout(b"ok")
                return SandboxResult(0, stop_verified=False)

        with self.assertRaisesRegex(
            SandboxExecutionError, "backend did not verify workload stop"
        ):
            SandboxRuntime(
                self.policy, UnverifiedStopBackend()
            ).run(["echo"], cwd=self.root)

    def test_capability_report_subclass_is_rejected(self):
        class DerivedReport(CapabilityReport):
            pass

        class SubclassBackend(FakeBackend):
            def __init__(self):
                super().__init__()
                self.execute_called = False

            def probe(self, policy):
                return DerivedReport(REQUIRED_CONTROLS, "test evidence")

            def execute(self, request, policy, output):
                self.execute_called = True
                return super().execute(request, policy, output)

        backend = SubclassBackend()

        with self.assertRaises(SandboxUnavailableError):
            SandboxRuntime(self.policy, backend).run(
                ["echo"], cwd=self.root
            )

        self.assertFalse(backend.execute_called)

    def test_sandbox_result_subclass_is_rejected(self):
        class DerivedResult(SandboxResult):
            pass

        class SubclassBackend(FakeBackend):
            def execute(self, request, policy, output):
                return DerivedResult(0)

        with self.assertRaises(SandboxExecutionError):
            SandboxRuntime(
                self.policy, SubclassBackend()
            ).run(["echo"], cwd=self.root)

    def test_contains_path_normalizes_runtime_error(self):
        class BrokenPath:
            def __fspath__(self):
                raise RuntimeError("simulated symlink resolution failure")

        self.assertFalse(self.policy.contains_path(BrokenPath()))

    def test_output_collector_rejects_integer_subclass(self):
        class CustomInt(int):
            pass

        with self.assertRaises(ValueError):
            SandboxOutputCollector(CustomInt(16))

    def test_backend_cannot_swallow_output_limit_violation(self):
        class SwallowingBackend(FakeBackend):
            def execute(self, request, policy, output):
                try:
                    output.write_stdout(b"exceeds-limit")
                except SandboxExecutionError:
                    pass
                return SandboxResult(0, stop_verified=True)

        policy = SandboxPolicy(self.root, max_output_bytes=4)

        with self.assertRaises(SandboxExecutionError):
            SandboxRuntime(
                policy, SwallowingBackend()
            ).run(["echo"], cwd=self.root)

    def test_backend_cannot_swallow_invalid_output_chunk(self):
        class SwallowingBackend(FakeBackend):
            def execute(self, request, policy, output):
                try:
                    output.write_stdout("not bytes")
                except SandboxExecutionError:
                    pass
                return SandboxResult(0, stop_verified=True)

        with self.assertRaises(SandboxExecutionError):
            SandboxRuntime(
                self.policy, SwallowingBackend()
            ).run(["echo"], cwd=self.root)



class SandboxResultEvidenceContractTests(unittest.TestCase):
    def test_default_stop_verified_is_false(self):
        result = SandboxResult(0)
        self.assertFalse(result.stop_verified)
        self.assertEqual(result.evidence_lines, ())

    def test_invalid_evidence_lines_rejected(self):
        with self.assertRaises(ValueError):
            SandboxResult(0, evidence_lines=["not-a-tuple"])  # type: ignore[arg-type]

    def test_evidence_lines_must_be_strings(self):
        with self.assertRaises(ValueError):
            SandboxResult(0, evidence_lines=(1,))  # type: ignore[arg-type]



if __name__ == "__main__":
    unittest.main()
