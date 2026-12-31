"""Deterministic tests for the OOM observer using fixture filesystems.

These prove observer logic only. They are not evidence of OS enforcement and
they never create memory pressure.
"""

from __future__ import annotations

import json
import os
import shutil
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from zen.sandbox import oom_harness, oom_observer as obs

LIMIT = 128 * 1024 * 1024


class FixtureCase(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.tmp = Path(tmp.name)
        self.root = self.tmp / "cgroup"
        self.proc = self.tmp / "proc"
        self.parent = self.root / "zen"
        self.cgroup = self.parent / "job"
        self.cgroup.mkdir(parents=True)
        self.proc.mkdir()
        self.write_cgroup()
        self.write_events(self.parent, 0, 0)
        self.time = 0.0

    def put(self, name, text, base=None):
        (base or self.cgroup).joinpath(name).write_text(text)

    def write_events(self, base, oom, kill):
        self.put(
            "memory.events", f"low 0\nhigh 0\nmax 0\noom {oom}\noom_kill {kill}\n", base
        )

    def write_cgroup(self, *, oom=0, kill=0, current=1000, populated=1):
        self.put("memory.current", f"{current}\n")
        self.put("memory.max", f"{LIMIT}\n")
        self.put("memory.high", "max\n")
        self.put("memory.peak", f"{current}\n")
        self.put("memory.stat", "anon 10\nfile 20\nunrelated 30\n")
        self.put("memory.swap.current", "0\n")
        self.put("memory.swap.max", "0\n")
        self.put("cgroup.events", f"populated {populated}\nfrozen 0\n")
        self.put("pids.current", "3\n")
        self.put("pids.max", "64\n")
        self.write_events(self.cgroup, oom, kill)

    def add_process(self, pid, *, state="S", start=100, cgroup="/supervisor"):
        base = self.proc / str(pid)
        base.mkdir(exist_ok=True)
        fields = [state, "1"] + ["0"] * 17 + [str(start)]
        (base / "stat").write_text(f"{pid} (a ) b) " + " ".join(fields) + "\n")
        (base / "cgroup").write_text(f"0::{cgroup}\n")

    def config(self, **kwargs):
        kwargs.setdefault("parent_cgroup", None)
        return obs.ObserverConfig(
            container_id="zen-test",
            cgroup_path=self.cgroup,
            cgroup_root=self.root,
            proc_root=self.proc,
            **kwargs,
        )

    def observer(self, writer=None, **kwargs):
        def sleep(seconds):
            self.time += seconds

        return obs.OOMObserver(
            self.config(**kwargs),
            writer,
            clock=lambda: self.time,
            sleep=sleep,
            now=lambda: "2026-01-01T00:00:00+00:00",
        )


class SamplingTests(FixtureCase):
    def test_normal_sampling_is_complete_and_reports_no_oom(self):
        observer = self.observer()
        record = observer.sample()
        self.write_cgroup(populated=0)
        observer.sample()
        summary = observer.finish()
        self.assertEqual(record["metrics"]["memory.current"], 1000)
        self.assertEqual(record["metrics"]["memory.high"], "max")
        self.assertEqual(record["metrics"]["memory.stat"], {"anon": 10, "file": 20})
        self.assertIs(summary.oom_kill_observed, False)
        self.assertIs(summary.oom_event_observed, False)
        self.assertTrue(summary.complete)
        self.assertEqual(summary.classification, [])

    def test_peak_tracks_highest_usage(self):
        observer = self.observer()
        for current in (1000, LIMIT - 1, 5):
            self.write_cgroup(current=current)
            observer.sample()
        self.assertEqual(observer.finish().memory_peak_observed, LIMIT - 1)

    def test_oom_event_without_kill_or_exit_137(self):
        observer = self.observer()
        observer.sample()
        self.write_cgroup(oom=1)
        observer.sample()
        summary = observer.finish()
        self.assertIn(obs.OOM_EVENT_OBSERVED, summary.classification)
        self.assertNotIn(obs.OOM_KILL_OBSERVED, summary.classification)

    def test_oom_kill_detected(self):
        observer = self.observer()
        observer.sample()
        self.write_cgroup(oom=1, kill=1)
        observer.sample()
        summary = observer.finish()
        self.assertEqual(summary.oom_kill_delta, 1)
        self.assertIn(obs.OOM_KILL_OBSERVED, summary.classification)

    def test_missing_optional_files_stay_complete_and_are_not_zero(self):
        observer = self.observer()
        for populated in (1, 0):
            self.write_cgroup(populated=populated)
            for name in obs.OPTIONAL_FILES:
                (self.cgroup / name).unlink(missing_ok=True)
            record = observer.sample()
        self.assertIsNone(record["metrics"]["memory.swap.current"])
        self.assertEqual(record["file_status"]["memory.swap.current"], "missing")
        self.assertTrue(observer.finish().complete)

    def test_missing_mandatory_file_is_incomplete(self):
        (self.cgroup / "pids.current").unlink()
        observer = self.observer()
        observer.sample()
        summary = observer.finish()
        self.assertIn("pids.current:missing", summary.incomplete_reasons)
        self.assertIn(obs.EVIDENCE_INCOMPLETE, summary.classification)

    def test_permission_denied(self):
        real_open = open

        def denied(path, *args, **kwargs):
            if str(path).endswith("memory.events"):
                raise PermissionError
            return real_open(path, *args, **kwargs)

        observer = self.observer()
        with mock.patch("builtins.open", denied):
            record = observer.sample()
        self.assertEqual(record["file_status"]["memory.events"], "permission_denied")
        self.assertIsNone(observer.finish().oom_kill_observed)

    def test_invalid_numeric_values(self):
        for text in ("-1", "abc", "", "1.5", "1_000"):
            with self.subTest(text=text):
                self.put("memory.current", text)
                record = self.observer().sample()
                self.assertIsNone(record["metrics"]["memory.current"])
                self.assertEqual(record["file_status"]["memory.current"], "invalid")

    def test_oversized_file_is_rejected(self):
        self.put("memory.current", "1" * (70 * 1024))
        record = self.observer().sample()
        self.assertEqual(record["file_status"]["memory.current"], "too_large")

    def test_counter_regression_is_not_conclusive(self):
        self.write_cgroup(oom=5, kill=5)
        observer = self.observer()
        observer.sample()
        self.write_cgroup()
        observer.sample()
        summary = observer.finish()
        self.assertIsNone(summary.oom_kill_observed)
        self.assertIn("oom_counter_regressed", summary.incomplete_reasons)

    def test_disappeared_cgroup_without_parent_is_unknown_not_false(self):
        observer = self.observer()
        observer.sample()
        shutil.rmtree(self.cgroup)
        summary = observer.run()
        self.assertEqual(summary.stop_reason, "cgroup_disappeared")
        self.assertIsNone(summary.oom_kill_observed)
        self.assertFalse(summary.populated_zero_observed)
        self.assertIn(obs.EVIDENCE_INCOMPLETE, summary.classification)

    def test_parent_counter_survives_removed_cgroup(self):
        observer = self.observer(parent_cgroup=self.parent)
        observer.sample()
        shutil.rmtree(self.cgroup)
        self.write_events(self.parent, 1, 1)
        summary = observer.run()
        self.assertIs(summary.oom_kill_observed, True)

    def test_running_workload_cannot_prove_absence_of_oom(self):
        observer = self.observer()
        observer.sample()
        self.assertIsNone(observer.finish().oom_kill_observed)

    def test_failed_parent_read_keeps_the_baseline(self):
        observer = self.observer(parent_cgroup=self.parent)
        observer.sample()
        (self.parent / "memory.events").unlink()
        observer.sample()
        self.write_events(self.parent, 1, 1)
        observer.sample()
        self.assertIs(observer.finish().oom_kill_observed, True)

    def test_host_context_is_recorded(self):
        (self.proc / "meminfo").write_text("MemAvailable: 2 kB\n")
        (self.proc / "vmstat").write_text("oom_kill 4\n")
        self.assertEqual(
            self.observer().sample()["host"],
            {"mem_available_bytes": 2048, "oom_kill_total": 4},
        )

    def test_parent_must_be_an_ancestor(self):
        with self.assertRaises(ValueError):
            self.config(parent_cgroup=self.tmp)


class ProcessTests(FixtureCase):
    def test_alive_then_exited(self):
        self.add_process(10)
        observer = self.observer()
        observer.track("sentry", 10)
        record = observer.sample()
        self.assertEqual(record["processes"]["sentry"]["state"], "alive")
        self.assertEqual(record["processes"]["sentry"]["ppid"], 1)
        shutil.rmtree(self.proc / "10")
        observer.sample()
        summary = observer.finish()
        self.assertIn(obs.SENTRY_TERMINATION, summary.classification)
        self.assertIn(obs.UNKNOWN_CAUSE, summary.classification)
        self.assertEqual(summary.failure_domain, "unknown")

    def test_killed_runsc_is_runtime_domain(self):
        self.add_process(10)
        observer = self.observer()
        observer.track("sentry", 10)
        observer.sample()
        shutil.rmtree(self.proc / "10")
        observer.record_exit("runsc", -9)
        observer.sample()
        self.assertEqual(observer.finish().failure_domain, "runtime")

    def test_clean_exit_is_not_a_failure(self):
        self.add_process(10)
        observer = self.observer()
        observer.track("sentry", 10)
        observer.sample()
        shutil.rmtree(self.proc / "10")
        observer.record_exit("runsc", 0)
        self.write_cgroup(populated=0)
        observer.sample()
        summary = observer.finish()
        self.assertEqual(summary.failure_domain, "none")
        self.assertNotIn(obs.UNKNOWN_CAUSE, summary.classification)
        self.assertIn("termination_seen", summary.process_times["sentry"])

    def test_reused_pid_is_a_termination(self):
        self.add_process(10, start=100)
        observer = self.observer()
        observer.track("runsc", 10)
        observer.sample()
        self.add_process(10, start=200)
        observer.sample()
        self.assertIn(obs.RUNSC_TERMINATION, observer.finish().classification)

    def test_exit_137_alone_is_not_oom(self):
        observer = self.observer()
        observer.sample()
        observer.record_exit("runsc", 137)
        self.write_cgroup(populated=0)
        observer.sample()
        summary = observer.finish()
        self.assertIs(summary.oom_kill_observed, False)
        self.assertNotIn(obs.OOM_KILL_OBSERVED, summary.classification)
        self.assertIn(obs.RUNSC_TERMINATION, summary.classification)
        self.assertIn(obs.UNKNOWN_CAUSE, summary.classification)

    def test_workload_gone_before_first_observation_is_not_run(self):
        self.write_cgroup(populated=0)
        observer = self.observer()
        observer.track("workload", 99)
        observer.sample()

        summary = observer.finish()

        self.assertNotIn("workload", summary.terminated_roles)
        self.assertNotIn(obs.WORKLOAD_EXIT, summary.classification)
        self.assertIsNone(summary.oom_kill_observed)
        self.assertEqual(summary.failure_domain, "unknown")

    def test_workload_zombie_before_first_observation_is_not_run(self):
        self.write_cgroup(populated=0)
        self.add_process(99, state="Z")
        observer = self.observer()
        observer.track("workload", 99)
        observer.sample()

        summary = observer.finish()

        self.assertNotIn("workload", summary.terminated_roles)
        self.assertNotIn(obs.WORKLOAD_EXIT, summary.classification)
        self.assertIsNone(summary.oom_kill_observed)

    def test_observed_workload_then_termination_is_workload_exit(self):
        self.write_cgroup(populated=0)
        self.add_process(99)
        observer = self.observer()
        observer.track("workload", 99)
        observer.sample()

        shutil.rmtree(self.proc / "99")
        observer.sample()
        # The termination is recorded during process observation at the end
        # of the sample. A following sample establishes stopped-after-run.
        observer.sample()
        summary = observer.finish()

        self.assertIn("workload", summary.terminated_roles)
        self.assertIn(obs.WORKLOAD_EXIT, summary.classification)
        self.assertIs(summary.oom_kill_observed, False)

    def test_workload_exit_is_workload_domain(self):
        observer = self.observer()
        observer.sample()
        observer.record_exit("workload", 1)
        summary = observer.finish()
        self.assertIn(obs.WORKLOAD_EXIT, summary.classification)
        self.assertEqual(summary.failure_domain, "workload")

    def test_supervisor_termination_is_host_domain(self):
        self.add_process(10, state="Z")
        observer = self.observer()
        observer.track("supervisor", 10)
        observer.sample()
        summary = observer.finish()
        self.assertIn(obs.SUPERVISOR_TERMINATION, summary.classification)
        self.assertEqual(summary.failure_domain, "host")

    def test_supervisor_placement(self):
        for cgroup, outside in (
            ("/supervisor", True),
            ("/zen/job", False),
            ("/zen/job/child", False),
            ("/zen/job-other", True),
        ):
            with self.subTest(cgroup=cgroup):
                self.add_process(10, cgroup=cgroup)
                observer = self.observer()
                observer.track("supervisor", 10)
                observer.sample()
                self.assertIs(observer.finish().supervisor_outside_workload, outside)


class AbsenceOfOomTests(FixtureCase):
    """ "No OOM" is a claim; each test removes one fact it depends on."""

    def test_workload_that_never_ran_is_unknown(self):
        self.write_cgroup(populated=0)
        summary = self.observer().run(lambda: True)
        self.assertIsNone(summary.oom_kill_observed)
        self.assertIsNone(summary.oom_event_observed)
        self.assertFalse(summary.populated_zero_observed)
        self.assertFalse(summary.complete)

    def test_baseline_taken_after_an_oom_is_unknown(self):
        self.write_cgroup(oom=1, kill=1)
        observer = self.observer()
        observer.sample()
        self.write_cgroup(oom=1, kill=1, populated=0)
        observer.sample()
        self.assertIsNone(observer.finish().oom_kill_observed)

    def test_old_counts_with_a_baseline_before_the_run_are_not_new_kills(self):
        self.write_cgroup(oom=2, kill=2, populated=0)
        observer = self.observer()
        observer.sample()
        for populated in (1, 0):
            self.write_cgroup(oom=2, kill=2, populated=populated)
            observer.sample()
        self.assertIs(observer.finish().oom_kill_observed, False)

    def test_exit_recorded_after_the_last_sample_is_unknown(self):
        self.write_cgroup(populated=0)
        observer = self.observer()
        observer.sample()
        observer.record_exit("runsc", 137)
        self.assertIsNone(observer.finish().oom_kill_observed)

    def test_runsc_clean_exit_without_workload_is_unknown(self):
        self.write_cgroup(populated=0)
        observer = self.observer()
        observer.sample()
        observer.record_exit("runsc", 0)
        observer.sample()
        summary = observer.finish()
        self.assertIsNone(summary.oom_kill_observed)
        self.assertEqual(summary.failure_domain, "unknown")

    def test_runsc_startup_failure_without_workload_is_unknown(self):
        self.write_cgroup(populated=0)
        observer = self.observer()
        observer.sample()
        observer.record_exit("runsc", 1)
        observer.sample()
        summary = observer.finish()
        self.assertIsNone(summary.oom_kill_observed)
        self.assertEqual(summary.failure_domain, "unknown")

    def test_unreadable_counters_do_not_give_failure_domain_none(self):
        observer = self.observer()
        (self.cgroup / "memory.events").unlink()
        observer.sample()
        observer.record_exit("runsc", 0)
        observer.sample()
        summary = observer.finish()
        self.assertIsNone(summary.oom_kill_observed)
        self.assertEqual(summary.failure_domain, "unknown")


class RunLoopTests(FixtureCase):
    def test_timeout_is_an_observer_failure(self):
        observer = self.observer(timeout_seconds=1.0, interval_seconds=0.5)
        summary = observer.run()
        self.assertEqual(summary.stop_reason, "timeout")
        self.assertEqual(summary.samples, 3)
        self.assertIn(obs.OBSERVER_FAILURE, summary.classification)

    def test_stop_request_takes_a_last_sample(self):
        summary = self.observer().run(lambda: True)
        self.assertEqual((summary.samples, summary.stop_reason), (1, "requested"))

    def test_observer_exception_is_recorded_not_raised(self):
        observer = self.observer()
        with mock.patch.object(obs, "read_cgroup", side_effect=RuntimeError):
            record = observer.sample()
        summary = observer.finish()
        self.assertEqual(record["observer_status"], "error:RuntimeError")
        self.assertIn(obs.OBSERVER_FAILURE, summary.classification)
        self.assertFalse(summary.complete)

    def test_config_bounds(self):
        for kwargs in (
            {"interval_seconds": 0},
            {"timeout_seconds": 10_000},
            {"max_evidence_bytes": 10},
        ):
            with self.subTest(**kwargs), self.assertRaises(ValueError):
                self.config(**kwargs)


class EvidenceTests(FixtureCase):
    def test_jsonl_and_metadata(self):
        path = self.tmp / "e.jsonl"
        writer = obs.EvidenceWriter(path, obs.DEFAULT_EVIDENCE_BYTES)
        writer.write(
            obs.build_metadata(
                self.config(),
                commit_sha="abc",
                runsc_version=None,
                test_environment="fixture",
                resource_limits={"memory.max": LIMIT},
            )
        )
        observer = self.observer(writer)
        observer.sample()
        observer.finish()
        writer.close()
        records = [json.loads(line) for line in path.read_text().splitlines()]
        self.assertEqual(
            [r["record"] for r in records], ["metadata", "sample", "summary"]
        )
        for key in (
            "timestamp",
            "container_id",
            "cgroup_path",
            "processes",
            "metrics",
            "oom_counters",
            "observer_status",
            "classification",
            "evidence_complete",
        ):
            self.assertIn(key, records[1])
        self.assertEqual(path.stat().st_mode & 0o777, 0o600)

    def test_existing_evidence_is_not_overwritten(self):
        path = self.tmp / "e.jsonl"
        path.write_text("keep")
        with self.assertRaises(FileExistsError):
            obs.EvidenceWriter(path, obs.DEFAULT_EVIDENCE_BYTES)

    def test_size_limit_keeps_summary_and_marks_incomplete(self):
        path = self.tmp / "e.jsonl"
        writer = obs.EvidenceWriter(path, obs.MIN_EVIDENCE_BYTES)
        observer = self.observer(writer)
        for _ in range(40):
            observer.sample()
        summary = observer.finish()
        writer.close()
        self.assertTrue(summary.truncated)
        self.assertFalse(summary.complete)
        self.assertLessEqual(path.stat().st_size, obs.MIN_EVIDENCE_BYTES)
        last = json.loads(path.read_text().splitlines()[-1])
        self.assertEqual(last["record"], "summary")
        self.assertFalse(last["evidence_complete"])

    def test_sha256_manifest(self):
        (self.tmp / "a").write_text("data")
        manifest = obs.write_manifest(self.tmp, ["a"])
        self.assertTrue(obs.verify_manifest(manifest))
        (self.tmp / "a").write_text("tampered")
        self.assertFalse(obs.verify_manifest(manifest))
        with self.assertRaises(ValueError):
            obs.write_manifest(self.tmp, ["../a"])
        self.put("EMPTY", "", self.tmp)
        self.assertFalse(obs.verify_manifest(self.tmp / "EMPTY"))


class AssessmentTests(FixtureCase):
    def summary(self):
        self.add_process(10)
        observer = self.observer()
        observer.track("supervisor", 10)
        observer.sample()
        self.write_cgroup(oom=1, kill=1, populated=0)
        observer.sample()
        observer.record_exit("runsc", 137)
        return observer.finish()

    def evaluate(self, summary, **overrides):
        arguments = dict(
            expected_memory_max=LIMIT,
            cleanup=obs.CleanupFacts(True, True, True),
            victims=("sentry",),
            host_healthy=True,
            checksum_valid=True,
        )
        arguments.update(overrides)
        return obs.assess(summary, **arguments)

    def test_all_facts_present_passes(self):
        self.assertEqual(self.evaluate(self.summary())[0], "PASS")

    def test_each_missing_fact_prevents_pass(self):
        summary = self.summary()
        for override in (
            {"expected_memory_max": None},
            {"cleanup": obs.CleanupFacts()},
            {"victims": ()},
            {"host_healthy": None},
            {"checksum_valid": None},
        ):
            with self.subTest(override=override):
                self.assertEqual(self.evaluate(summary, **override)[0], "UNKNOWN")

    def test_unverified_cleanup_fails(self):
        overall, criteria = self.evaluate(
            self.summary(), cleanup=obs.CleanupFacts(True, False, False)
        )
        self.assertEqual(overall, "FAIL")
        self.assertEqual(criteria["cleanup_cp2"], "FAIL")

    def test_known_failure_is_not_hidden_by_a_missing_fact(self):
        overall, criteria = self.evaluate(
            self.summary(),
            cleanup=obs.CleanupFacts(stop_verified=False),
            checksum_valid=False,
        )
        self.assertEqual(overall, "FAIL")
        self.assertEqual(criteria["cleanup_cp2"], "FAIL")
        self.assertEqual(criteria["evidence_complete_and_checksummed"], "FAIL")

    def test_successful_reading_alone_is_not_pass(self):
        observer = self.observer()
        observer.sample()
        summary = observer.finish()
        overall, _ = obs.assess(
            summary, expected_memory_max=LIMIT, cleanup=obs.CleanupFacts()
        )
        self.assertNotEqual(overall, "PASS")


class HarnessPreflightTests(FixtureCase):
    def setUp(self):
        super().setUp()
        self.write_cgroup(populated=0)
        (self.proc / "meminfo").write_text("MemAvailable: 4000000 kB\n")
        self.add_process(10)
        self.env = {oom_harness.GUARD_VARIABLE: oom_harness.GUARD_VALUE}

    def problems(self, env=None):
        return oom_harness.preflight(
            self.config(), env=self.env if env is None else env, supervisor_pid=10
        )

    def test_safe_fixture_passes(self):
        self.assertEqual(self.problems(), [])

    def test_guard_is_required(self):
        self.assertEqual(len(self.problems(env={})), 1)
        self.assertEqual(len(self.problems(env={oom_harness.GUARD_VARIABLE: "1"})), 1)

    def test_each_unsafe_condition_blocks(self):
        for name, text in (
            ("memory.max", "max"),
            ("memory.max", str(1024**3)),
            ("memory.swap.max", "max"),
            ("pids.max", "max"),
            ("cgroup.events", "populated 1\n"),
        ):
            with self.subTest(name=name, text=text):
                self.write_cgroup(populated=0)
                self.put(name, text)
                self.assertTrue(self.problems())

    def test_low_headroom_and_supervisor_inside_block(self):
        (self.proc / "meminfo").write_text("MemAvailable: 1000 kB\n")
        self.add_process(10, cgroup="/zen/job")
        self.assertEqual(len(self.problems()), 2)


@unittest.skipUnless(
    Path("/sys/fs/cgroup/cgroup.controllers").is_file(), "cgroup v2 not mounted"
)
class CgroupV2ReadOnlyIntegrationTests(unittest.TestCase):
    """Reads this process's real cgroup. Creates no load and writes nothing."""

    def test_reads_own_cgroup(self):
        membership = obs.read_process(Path("/proc"), os.getpid()).cgroup
        if membership in (None, "/"):
            self.skipTest("process is in the root cgroup; memory files are absent")
        cgroup = Path("/sys/fs/cgroup") / membership.lstrip("/")
        if not (cgroup / "memory.events").is_file():
            self.skipTest("memory controller not enabled for this cgroup")
        observer = obs.OOMObserver(obs.ObserverConfig("zen-ro", cgroup))
        record = observer.sample()
        observer.finish()
        self.assertEqual(record["observer_status"], "ok")
        for name in ("memory.current", "memory.events", "cgroup.events"):
            self.assertEqual(record["file_status"][name], "ok", name)


if __name__ == "__main__":
    unittest.main()
