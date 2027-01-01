"""Opt-in, bounded real-runsc cgroup pressure tests.

Run only on a disposable Linux host as root with an explicitly delegated
empty cgroup-v2 parent:
    ZEN_REAL_RUNSC_RESOURCE_PRESSURE=1 PYTHONPATH=src \
        python3 -m pytest -v -s tests/test_gvisor_resource_pressure.py

This suite deliberately applies memory and PID pressure. It is separate from
the ordinary real-runsc acceptance suite and is never enabled by default.
"""

from __future__ import annotations

import json
import os
import shutil
import subprocess
import tempfile
import threading
import unittest
from pathlib import Path

from zen.sandbox import SandboxPolicy, SandboxRuntime
from zen.sandbox.contracts import REQUIRED_CONTROLS, CapabilityReport
from zen.sandbox.gvisor_backend import GVisorBackend

_ENABLED = os.environ.get("ZEN_REAL_RUNSC_RESOURCE_PRESSURE") == "1"
_MEMORY_LIMIT = 256 * 1024 * 1024
_PID_LIMIT = 256

_PRESSURE_SOURCE = r"""
#include <errno.h>
#include <fcntl.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <sys/types.h>
#include <sys/wait.h>
#include <unistd.h>

static int wait_for_ready(const char *path) {
    for (int attempt = 0; attempt < 1000; attempt++) {
        if (access(path, F_OK) == 0) return 0;
        usleep(10000);
    }
    return -1;
}

int main(int argc, char **argv) {
    const char *mode = argc > 1 ? argv[1] : "";

    if (!strcmp(mode, "memory")) {
        if (argc < 3 || wait_for_ready(argv[2]) != 0) return 5;
        puts("ZEN_GVISOR_GUEST_STARTED");
        fflush(stdout);
        sleep(60);
        return 0;
    }

    if (!strcmp(mode, "sleep")) {
        if (argc < 3 || wait_for_ready(argv[2]) != 0) return 5;
        puts("ZEN_GVISOR_GUEST_STARTED");
        fflush(stdout);
        sleep(60);
        return 0;
    }

    if (!strcmp(mode, "host-memory")) {
        if (argc < 4) return 64;
        int fd = open(argv[2], O_WRONLY | O_CLOEXEC);
        if (fd < 0) return 3;
        char pid_text[32];
        int length = snprintf(pid_text, sizeof(pid_text), "%ld", (long)getpid());
        if (write(fd, pid_text, (size_t)length) != length) {
            close(fd);
            return 4;
        }
        close(fd);
        if (wait_for_ready(argv[3]) != 0) return 5;
        size_t bytes = 384UL * 1024UL * 1024UL;
        volatile unsigned char *buffer = malloc(bytes);
        if (!buffer) {
            printf("host_malloc_failed errno=%d\\n", errno);
            return 2;
        }
        for (size_t offset = 0; offset < bytes; offset += 4096) {
            buffer[offset] = 1;
        }
        puts("host_memory_touched");
        fflush(stdout);
        sleep(2);
        free((void *)buffer);
        return 0;
    }

    if (!strcmp(mode, "host-fork")) {
        if (argc < 4) return 64;
        int fd = -1;
        for (int attempt = 0; attempt < 500; attempt++) {
            fd = open(argv[2], O_WRONLY | O_CLOEXEC);
            if (fd >= 0) break;
            usleep(10000);
        }
        if (fd < 0) return 3;
        char pid_text[32];
        int length = snprintf(pid_text, sizeof(pid_text), "%ld", (long)getpid());
        if (write(fd, pid_text, (size_t)length) != length) {
            close(fd);
            return 4;
        }
        close(fd);
        if (wait_for_ready(argv[3]) != 0) return 5;
        int spawned = 0;
        while (spawned < 320) {
            pid_t child = fork();
            if (child < 0) break;
            if (child == 0) {
                usleep(1500000);
                _exit(0);
            }
            spawned++;
        }
        printf("host_forked=%d errno=%d\n", spawned, errno);
        fflush(stdout);
        for (;;) {
            pid_t waited = waitpid(-1, NULL, 0);
            if (waited > 0) continue;
            if (waited < 0 && errno == EINTR) continue;
            break;
        }
        return 0;
    }

    return 64;
}
"""


class _PressureBackend(GVisorBackend):
    """Test-only gate plus read-only observation of the live workload cgroup."""

    def __init__(
        self,
        helper_path: Path,
        ready_marker: Path,
        guest_started_marker: Path,
        *,
        inject_pid_pressure: bool = False,
        inject_memory_pressure: bool = False,
    ):
        super().__init__()
        self.helper_path = helper_path
        self.ready_marker = ready_marker
        self.guest_started_marker = guest_started_marker
        self.inject_pid_pressure = inject_pid_pressure
        self.inject_memory_pressure = inject_memory_pressure
        self.observed: dict[str, object] = {}

    def probe(self, policy):
        return CapabilityReport(
            enforced_controls=REQUIRED_CONTROLS,
            evidence="TEST ONLY: pressure harness gate; not production proof",
        )

    @staticmethod
    def _parse_events(path: Path) -> dict[str, int]:
        values: dict[str, int] = {}
        for line in path.read_text(encoding="utf-8").splitlines():
            fields = line.split()
            if len(fields) == 2:
                values[fields[0]] = int(fields[1])
        return values

    def _run(self, argv, **kwargs):
        if len(argv) < 4 or argv[1:3] != ["-I", "-S"]:
            return super()._run(argv, **kwargs)
        separator = argv.index("--")
        run_argv = argv[separator + 1 :]
        if len(run_argv) < 4 or run_argv[1] != "run":
            return super()._run(argv, **kwargs)

        bundle_arg = run_argv[2]
        if not bundle_arg.startswith("--bundle="):
            raise AssertionError("runsc invocation lacks an explicit OCI bundle")

        raw_bundle = Path(bundle_arg.split("=", 1)[1])
        if raw_bundle.is_symlink():
            raise AssertionError("pressure harness refuses a symlinked bundle")
        bundle = raw_bundle.resolve(strict=True)
        if bundle.name != "bundle" or not bundle.parent.name.startswith("zen-gvisor-"):
            raise AssertionError("pressure harness requires a private execution bundle")

        config_path = bundle / "config.json"
        config = json.loads(config_path.read_text(encoding="utf-8"))
        mounts = [
            mount
            for mount in config.get("mounts", [])
            if mount.get("destination") == "/workspace"
        ]
        if len(mounts) != 1:
            raise AssertionError("expected exactly one /workspace mount")
        options = mounts[0].get("options", [])
        if "noexec" not in options:
            raise AssertionError("private workspace mount unexpectedly lacks noexec")
        options.remove("noexec")
        config_path.write_text(json.dumps(config), encoding="utf-8")

        container_id = run_argv[-1]
        if "cgroupsPath" in config.get("linux", {}):
            raise AssertionError("runsc must not own delegated cgroup placement")

        cgroup_root = Path(os.environ["ZEN_DELEGATED_CGROUP_ROOT"]).resolve(strict=True)
        cgroup = (cgroup_root / container_id).resolve(strict=False)
        if cgroup.parent != cgroup_root or cgroup.name != container_id:
            raise AssertionError("workload cgroup path escaped the delegated parent")

        self.observed["cgroup_path"] = str(cgroup)
        self.ready_marker.unlink(missing_ok=True)
        stop = threading.Event()
        sample_lock = threading.Lock()

        def sample():
            try:
                memory_max = int((cgroup / "memory.max").read_text().strip())
                memory_current = int((cgroup / "memory.current").read_text().strip())
                memory_events = self._parse_events(cgroup / "memory.events")
                pids_max = int((cgroup / "pids.max").read_text().strip())
                pids_current = int((cgroup / "pids.current").read_text().strip())
                pids_events = self._parse_events(cgroup / "pids.events")
            except (OSError, ValueError):
                return

            with sample_lock:
                self.observed["memory_max"] = memory_max
                self.observed["memory_current_peak"] = max(
                    int(self.observed.get("memory_current_peak", 0)),
                    memory_current,
                )
                self.observed["memory_events"] = memory_events
                self.observed["pids_max"] = pids_max
                self.observed["pids_current_peak"] = max(
                    int(self.observed.get("pids_current_peak", 0)),
                    pids_current,
                )
                self.observed["pids_events"] = pids_events
                if "memory_events_before" not in self.observed:
                    self.observed["memory_events_before"] = memory_events.copy()
                    self.observed["pids_events_before"] = pids_events.copy()
                if not self.observed.get("baseline_ready"):
                    try:
                        self.ready_marker.touch(exist_ok=False)
                    except OSError as exc:
                        self.observed["observer_error"] = (
                            f"readiness marker creation failed:{type(exc).__name__}"
                        )
                    else:
                        self.observed["baseline_ready"] = True

        def watch():
            while not stop.wait(0.005):
                sample()

        watcher = threading.Thread(
            target=watch,
            name="zen-cgroup-pressure-observer",
        )
        watcher.start()
        helper = None
        original_stdout_collector = kwargs.get("stdout_collector")
        guest_started_token = b"ZEN_GVISOR_GUEST_STARTED\n"
        stdout_probe = bytearray()
        stdout_capture = bytearray()
        stderr_capture = bytearray()
        guest_started_signal = threading.Event()

        def collect_stdout(chunk: bytes) -> None:
            if len(stdout_capture) < 4096:
                stdout_capture.extend(chunk[: 4096 - len(stdout_capture)])
            if not guest_started_signal.is_set():
                stdout_probe.extend(chunk)
                if guest_started_token in stdout_probe:
                    try:
                        self.guest_started_marker.touch(exist_ok=False)
                    except FileExistsError:
                        pass
                    except OSError as exc:
                        self.observed["guest_started_marker_error"] = (
                            f"marker creation failed:{type(exc).__name__}"
                        )
                    else:
                        self.observed["guest_started_signal"] = "stdout_observed"
                    guest_started_signal.set()
                    stdout_probe.clear()
                elif len(stdout_probe) > len(guest_started_token):
                    del stdout_probe[: -len(guest_started_token)]

            if original_stdout_collector is not None:
                original_stdout_collector(chunk)

        original_stderr_collector = kwargs.get("stderr_collector")

        def collect_stderr(chunk: bytes) -> None:
            if len(stderr_capture) < 4096:
                stderr_capture.extend(chunk[: 4096 - len(stderr_capture)])
            if original_stderr_collector is not None:
                original_stderr_collector(chunk)

        kwargs["stdout_collector"] = collect_stdout
        kwargs["stderr_collector"] = collect_stderr
        try:
            if self.inject_pid_pressure or self.inject_memory_pressure:
                helper_mode = "host-fork" if self.inject_pid_pressure else "host-memory"
                helper = subprocess.Popen(
                    [
                        str(self.helper_path),
                        helper_mode,
                        str(cgroup / "cgroup.procs"),
                        str(self.guest_started_marker),
                    ],
                    stdin=subprocess.DEVNULL,
                    stdout=subprocess.PIPE,
                    stderr=subprocess.PIPE,
                    start_new_session=True,
                )
            return super()._run(argv, **kwargs)
        finally:
            if helper is not None:
                try:
                    stdout, stderr = helper.communicate(timeout=5.0)
                except subprocess.TimeoutExpired:
                    import signal

                    try:
                        os.killpg(helper.pid, signal.SIGKILL)
                    except ProcessLookupError:
                        pass
                    stdout, stderr = helper.communicate(timeout=2.0)
                self.observed["host_helper_exit"] = helper.returncode
                self.observed["host_helper_stdout"] = stdout.decode(
                    "utf-8", errors="replace"
                )
                if stderr:
                    self.observed["host_helper_stderr"] = stderr.decode(
                        "utf-8", errors="replace"
                    )[:512]
            stop.set()
            watcher.join(timeout=2.0)
            if watcher.is_alive():
                raise AssertionError("cgroup observer thread did not stop")
            sample()
            self.observed["runtime_stdout"] = stdout_capture.decode(
                "utf-8", errors="replace"
            )
            self.observed["runtime_stderr"] = stderr_capture.decode(
                "utf-8", errors="replace"
            )
            self.ready_marker.unlink(missing_ok=True)


@unittest.skipUnless(
    _ENABLED and bool(os.environ.get("ZEN_DELEGATED_CGROUP_ROOT")),
    (
        "set ZEN_REAL_RUNSC_RESOURCE_PRESSURE=1 and "
        "ZEN_DELEGATED_CGROUP_ROOT on a disposable root Linux host"
    ),
)
class RealRunscResourcePressureTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        if os.geteuid() != 0:
            raise AssertionError("resource-pressure suite requires root")
        for tool in ("runsc", "gcc"):
            if shutil.which(tool) is None:
                raise AssertionError(f"resource-pressure suite requires {tool}")

        cls._tmp = tempfile.TemporaryDirectory(
            prefix="zen-gvisor-pressure-",
            dir="/var/tmp",
        )
        cls.addClassCleanup(cls._tmp.cleanup)
        base = Path(cls._tmp.name).resolve()
        base.chmod(0o755)
        cls.workspace = base / "workspace"
        cls.workspace.mkdir(mode=0o755)
        source = base / "pressure.c"
        source.write_text(_PRESSURE_SOURCE, encoding="utf-8")
        binary = cls.workspace / "pressure"
        subprocess.run(
            ["gcc", "-static", "-O1", "-o", str(binary), str(source)],
            check=True,
            timeout=30,
        )
        binary.chmod(0o755)

    def _execute(self, mode: str, *, timeout_seconds: float = 15.0):
        ready_marker = self.workspace / f".zen-pressure-ready-{mode}"
        guest_started_marker = self.workspace / f".zen-guest-started-{mode}"
        ready_marker.unlink(missing_ok=True)
        guest_started_marker.unlink(missing_ok=True)
        backend = _PressureBackend(
            self.workspace / "pressure",
            ready_marker,
            guest_started_marker,
            inject_pid_pressure=(mode == "pid"),
            inject_memory_pressure=(mode == "memory"),
        )
        policy = SandboxPolicy(
            workspace_root=self.workspace,
            timeout_seconds=timeout_seconds,
            max_memory_bytes=_MEMORY_LIMIT,
            max_cpu_seconds=10,
        )
        observed = backend.observed
        result = None
        error = None
        try:
            result = SandboxRuntime(policy, backend).run(
                [
                    "/workspace/pressure",
                    "memory" if mode == "memory" else "sleep",
                    f"/workspace/{ready_marker.name}",
                ],
                cwd=self.workspace,
            )
        except (
            Exception
        ) as exc:  # Preserve observer and cleanup evidence on runtime failure.
            error = exc
            observed["runtime_error_type"] = type(exc).__name__
            observed["runtime_error"] = str(exc)[:512]
            print(f"execution error: {type(exc).__name__}: {exc}")

        if result is not None:
            observed["runtime_exit_code"] = result.exit_code
            observed["runtime_timed_out"] = result.timed_out
            observed["runtime_stop_verified"] = result.stop_verified
            observed["runtime_result_stdout"] = result.stdout.decode(
                "utf-8", errors="replace"
            )[:1024]
            observed["runtime_result_stderr"] = result.stderr.decode(
                "utf-8", errors="replace"
            )[:1024]

        guest_started_marker.unlink(missing_ok=True)
        cleanup = backend.last_cleanup
        observed = backend.observed
        cgroup_path = observed.get("cgroup_path")
        if isinstance(cgroup_path, str):
            observed["cgroup_removed_after_cleanup"] = not Path(cgroup_path).exists()

        if cleanup is not None:
            print("\n".join(cleanup.to_evidence_lines()))
        print(f"pressure observations: {json.dumps(observed, sort_keys=True)}")
        return result, error, cleanup, observed

    def _assert_cleanup_verified(self, cleanup, observed):
        self.assertIsNotNone(cleanup, "backend did not produce cleanup evidence")
        self.assertTrue(
            observed.get("baseline_ready"),
            "cgroup baseline was not captured before pressure",
        )
        self.assertNotIn("observer_error", observed)
        self.assertTrue(cleanup.stop_verified, "workload stop was not verified")
        self.assertEqual(cleanup.cleanup_status, "PROVEN")
        self.assertTrue(observed.get("cgroup_removed_after_cleanup"))

    def test_memory_limit_triggers_cgroup_oom_event_and_cleanup(self):
        result, error, cleanup, observed = self._execute("memory")

        self.assertEqual(observed.get("memory_max"), _MEMORY_LIMIT)
        self.assertEqual(
            observed.get("guest_started_signal"),
            "stdout_observed",
            "memory workload did not confirm guest-side startup; "
            f"stdout={observed.get('runtime_stdout', '')!r} "
            f"stderr={observed.get('runtime_stderr', '')!r}",
        )
        before = observed.get("memory_events_before", {})
        after = observed.get("memory_events", {})
        self.assertGreater(
            int(after.get("oom", 0)),
            int(before.get("oom", 0)),
            "memory.events oom counter did not increase",
        )
        self.assertGreater(
            int(after.get("oom_kill", 0)),
            int(before.get("oom_kill", 0)),
            "memory.events oom_kill counter did not increase",
        )
        self._assert_cleanup_verified(cleanup, observed)

        # An OOM may be surfaced as a nonzero result or a bounded runtime error.
        # The cgroup event and verified cleanup are the acceptance evidence.
        if result is None:
            self.assertIsNotNone(error)

    def test_pid_limit_blocks_host_task_fork_pressure_and_cleans_cgroup(self):
        result, error, cleanup, observed = self._execute("pid")

        self.assertEqual(observed.get("pids_max"), _PID_LIMIT)
        self.assertLessEqual(int(observed.get("pids_current_peak", 0)), _PID_LIMIT)

        before = observed.get("pids_events_before", {})
        after = observed.get("pids_events", {})
        self.assertGreater(
            int(after.get("max", 0)),
            int(before.get("max", 0)),
            "pids.events max counter did not increase under fork pressure",
        )
        self._assert_cleanup_verified(cleanup, observed)
        self.assertEqual(observed.get("host_helper_exit"), 0)
        helper_output = str(observed.get("host_helper_stdout", ""))
        self.assertIn("host_forked=", helper_output)
        forked = int(helper_output.split("host_forked=", 1)[1].split()[0])
        self.assertLess(forked, 320, "host helper was not blocked by the task ceiling")
        self.assertIsNone(
            error,
            "sleeping guest should stop through its wall-clock timeout",
        )
        self.assertIsNotNone(result)
        self.assertTrue(result.timed_out)
        self.assertTrue(result.stop_verified)


if __name__ == "__main__":
    unittest.main()
