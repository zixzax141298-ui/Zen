"""Opt-in real-runsc acceptance probes for ZEN's five isolation dimensions.

Run only on a disposable Linux host as root with runsc, static-capable gcc,
and an explicitly delegated empty cgroup-v2 parent:
    ZEN_DELEGATED_CGROUP_ROOT=/sys/fs/cgroup/<delegated-parent>
    ZEN_REAL_RUNSC=1 PYTHONPATH=src python3 -m pytest -q tests/test_gvisor_real_runsc.py

The test-only backend opens the production execution gate solely for these
probes. It does not make production GVisorBackend trusted or prove all controls.
Each test covers a narrow observable. In particular, cgroup file observation
without resource pressure is configuration evidence, not enforcement proof.

KNOWN DEVIATION: production /workspace is mounted noexec and ships no binaries.
The harness removes noexec only in its private temporary OCI bundle for probes;
the unmodified noexec behavior is tested separately. Never use this harness for
tenant workloads or on a host whose state is not disposable.
"""

import json
import os
import shutil
import subprocess
import sys
import tempfile
import threading
import unittest
from pathlib import Path
from unittest import mock

from zen.sandbox import SandboxPolicy, SandboxRuntime
from zen.sandbox.contracts import REQUIRED_CONTROLS, CapabilityReport
from zen.sandbox.gvisor_backend import GVisorBackend

_ENABLED = os.environ.get("ZEN_REAL_RUNSC") == "1"

_PROBE_SOURCE = r"""
#include <arpa/inet.h>
#include <errno.h>
#include <netinet/in.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <sys/socket.h>
#include <unistd.h>

int main(int argc, char **argv) {
    const char *mode = argc > 1 ? argv[1] : "";
    if (!strcmp(mode, "hello")) { puts("hello-from-guest"); return 0; }
    if (!strcmp(mode, "exit7")) { return 7; }
    if (!strcmp(mode, "sleep")) { sleep(60); return 0; }
    if (!strcmp(mode, "env")) {
        puts(getenv(argv[2]) ? "PRESENT" : "ABSENT");
        return 0;
    }
    if (!strcmp(mode, "spin")) {
        volatile unsigned long long counter = 0;
        for (;;) { counter++; }
    }
    if (!strcmp(mode, "exists")) {
        puts(access(argv[2], F_OK) == 0 ? "PRESENT" : "ABSENT");
        return 0;
    }
    if (!strcmp(mode, "write")) {
        FILE *f = fopen(argv[2], "w");
        puts(f ? "WRITTEN" : "DENIED");
        if (f) fclose(f);
        return 0;
    }
    if (!strcmp(mode, "connect")) {
        int fd = socket(AF_INET, SOCK_STREAM, 0);
        struct sockaddr_in a;
        memset(&a, 0, sizeof a);
        a.sin_family = AF_INET;
        a.sin_port = htons(443);
        inet_pton(AF_INET, "1.1.1.1", &a.sin_addr);
        if (fd < 0 || connect(fd, (struct sockaddr *)&a, sizeof a) != 0) {
            puts("BLOCKED");
        } else {
            puts("CONNECTED");
        }
        return 0;
    }
    return 64;
}
"""


class _RealLifecycleBackend(GVisorBackend):
    """TEST ONLY: opens the control gate on a disposable host."""

    def probe(self, policy):
        return CapabilityReport(
            enforced_controls=REQUIRED_CONTROLS,
            evidence="TEST ONLY: controls declared, not proven",
        )

    def __init__(self, *, allow_workspace_exec):
        super().__init__()
        self.allow_workspace_exec = allow_workspace_exec

    def _run(self, argv, **kwargs):
        if len(argv) < 4 or argv[1:3] != ["-I", "-S"]:
            return super()._run(argv, **kwargs)
        separator = argv.index("--")
        run_argv = argv[separator + 1 :]
        if self.allow_workspace_exec and run_argv[1:2] == ["run"]:
            bundle_arg = Path(run_argv[2].removeprefix("--bundle="))
            if bundle_arg.is_symlink():
                raise AssertionError("workspace-exec probe refuses a symlinked bundle")
            bundle = bundle_arg.resolve(strict=True)
            # Only mutate the backend's private per-execution bundle. Never
            # follow a caller-controlled path or alter a shared/production bundle.
            if bundle.name != "bundle" or not bundle.parent.name.startswith(
                "zen-gvisor-"
            ):
                raise AssertionError("workspace-exec probe requires a private bundle")
            config_path = bundle / "config.json"
            config = json.loads(config_path.read_text())
            workspace_mounts = [
                mount
                for mount in config["mounts"]
                if mount.get("destination") == "/workspace"
            ]
            if len(workspace_mounts) != 1:
                raise AssertionError("expected exactly one /workspace mount")
            options = workspace_mounts[0].get("options", [])
            if "noexec" not in options:
                raise AssertionError(
                    "production workspace mount unexpectedly lacks noexec"
                )
            options.remove("noexec")
            config_path.write_text(json.dumps(config))
        return super()._run(argv, **kwargs)

    def execute(self, request, policy, output):
        try:
            return super().execute(request, policy, output)
        finally:
            if output.stderr:
                print("runsc/guest stderr:", output.stderr[-2000:])


@unittest.skipUnless(
    _ENABLED and bool(os.environ.get("ZEN_DELEGATED_CGROUP_ROOT")),
    "set ZEN_REAL_RUNSC=1 and ZEN_DELEGATED_CGROUP_ROOT (root, disposable host)",
)
class RealRunscLifecycleTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        if os.geteuid() != 0:
            raise AssertionError("ZEN_REAL_RUNSC=1 requires root")
        for tool in ("runsc", "gcc"):
            if shutil.which(tool) is None:
                raise AssertionError(f"ZEN_REAL_RUNSC=1 requires {tool}")

        cls._tmp = tempfile.TemporaryDirectory()
        # Register cleanup immediately: later setup steps can fail.
        cls.addClassCleanup(cls._tmp.cleanup)
        base = Path(cls._tmp.name).resolve()
        base.chmod(0o755)
        cls.workspace = base / "workspace"
        cls.workspace.mkdir(mode=0o755)
        cls.peer_workspace = base / "peer-workspace"
        cls.peer_workspace.mkdir(mode=0o755)
        cls.peer_sentinel = cls.peer_workspace / "peer-only"
        cls.peer_sentinel.write_text("other-sandbox-only")
        cls.sentinel = base / "host-sentinel"
        cls.sentinel.write_text("host-only")
        source = base / "probe.c"
        source.write_text(_PROBE_SOURCE)
        binary = cls.workspace / "probe"
        subprocess.run(
            ["gcc", "-static", "-O1", "-o", str(binary), str(source)],
            check=True,
        )
        binary.chmod(0o755)
        cls.host_process = subprocess.Popen(
            [sys.executable, "-c", "import time; time.sleep(60)"],
            stdin=subprocess.DEVNULL,
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
            start_new_session=True,
        )
        cls.addClassCleanup(cls._stop_host_process, cls.host_process)

    @staticmethod
    def _stop_host_process(process):
        if process.poll() is not None:
            return
        process.terminate()
        try:
            process.wait(timeout=3)
        except subprocess.TimeoutExpired:
            process.kill()
            process.wait(timeout=3)

    def _run(
        self, *args, timeout_seconds=10, allow_workspace_exec=True, **policy_overrides
    ):
        backend = _RealLifecycleBackend(allow_workspace_exec=allow_workspace_exec)
        runtime = SandboxRuntime(
            SandboxPolicy(
                workspace_root=self.workspace,
                timeout_seconds=timeout_seconds,
                **policy_overrides,
            ),
            backend,
        )
        try:
            return runtime.run(["/workspace/probe", *args], cwd=self.workspace)
        except Exception:
            # Surface the backend's own observations in the CI log.
            print("\n".join(backend.last_evidence_lines))
            raise

    def test_production_bundle_cannot_execute_workspace_binaries(self):
        # The guest's exec denial is a workload failure, not a backend error.
        # Preserve the production noexec mount and assert its observable result.
        result = self._run("hello", allow_workspace_exec=False)
        self.assertNotEqual(result.exit_code, 0)
        self.assertIn(b"permission denied", result.stderr.lower())
        self.assertIs(result.stop_verified, True)

    def test_workload_cgroup_is_configured_and_removed(self):
        """Observe the pre-exec attached cgroup and its verified removal."""
        root = Path(os.environ["ZEN_DELEGATED_CGROUP_ROOT"]).resolve(strict=True)
        self.assertTrue((root / "cgroup.controllers").is_file(), "needs cgroup v2")
        seen = {}
        done = threading.Event()
        test = self

        class Watching(_RealLifecycleBackend):
            def _run(self, argv, **kwargs):
                if len(argv) < 4 or argv[1:3] != ["-I", "-S"]:
                    return super()._run(argv, **kwargs)
                separator = argv.index("--")
                run_argv = argv[separator + 1 :]
                if run_argv[1:2] != ["run"]:
                    return super()._run(argv, **kwargs)
                container_id = run_argv[-1]
                bundle_arg = run_argv[2]
                if not bundle_arg.startswith("--bundle="):
                    raise AssertionError("runsc invocation has no explicit bundle")
                bundle = Path(bundle_arg.split("=", 1)[1]).resolve(strict=True)
                config = json.loads((bundle / "config.json").read_text())
                if "cgroupsPath" in config.get("linux", {}):
                    raise AssertionError(
                        "runsc must not manage delegated cgroup placement"
                    )
                cgroup = root / container_id
                if cgroup.parent != root:
                    raise AssertionError("workload cgroup escaped delegated parent")

                def watch():
                    while not done.wait(0.05):
                        try:
                            values = {
                                name: (cgroup / name).read_text().strip()
                                for name in (
                                    "cpu.max",
                                    "memory.max",
                                    "memory.swap.max",
                                    "pids.max",
                                    "pids.current",
                                    "cgroup.procs",
                                )
                            }
                        except OSError:
                            continue
                        if values["cgroup.procs"]:
                            attached_pids = values["cgroup.procs"].split()
                            runsc_seen = False
                            for pid in attached_pids:
                                try:
                                    command_line = Path(
                                        f"/proc/{pid}/cmdline"
                                    ).read_bytes()
                                except OSError:
                                    continue
                                if b"runsc" in command_line:
                                    runsc_seen = True
                                    break
                            peak = max(
                                int(values["pids.current"]),
                                seen.get("peak", 0),
                            )
                            seen.update(
                                values,
                                peak=peak,
                                path=cgroup,
                                runsc_attached=runsc_seen,
                            )

                watcher = threading.Thread(target=watch)
                watcher.start()
                try:
                    return super()._run(argv, **kwargs)
                finally:
                    done.set()
                    watcher.join()

        backend = Watching(allow_workspace_exec=True)
        policy = SandboxPolicy(workspace_root=test.workspace, timeout_seconds=3)
        result = SandboxRuntime(policy, backend).run(
            ["/workspace/probe", "sleep"], cwd=test.workspace
        )

        self.assertTrue(result.timed_out)
        self.assertIn("path", seen, "workload cgroup was never observed")
        print(
            f"delegated cgroup observation: pids_peak={seen['peak']} "
            f"memory.max={seen['memory.max']} swap={seen['memory.swap.max']}"
        )
        self.assertEqual(seen["cpu.max"], f"{policy.max_cpu_millicores * 100} 100000")
        self.assertEqual(seen["memory.max"], str(policy.max_memory_bytes))
        self.assertEqual(seen["memory.swap.max"], "0")
        self.assertEqual(seen["pids.max"], "256")
        self.assertLess(seen["peak"], 128)
        self.assertNotIn(str(os.getpid()), seen["cgroup.procs"].split())
        self.assertTrue(
            seen["runsc_attached"],
            "runsc host process was not observed in child cgroup",
        )
        self.assertIn(
            "OBSERVED delegated_cgroup_limit_configuration=MATCHED",
            result.evidence_lines,
        )
        self.assertFalse(seen["path"].exists(), "delegated cgroup was not removed")

    def test_success_returns_output_with_verified_stop(self):
        result = self._run("hello")
        self.assertEqual(result.exit_code, 0)
        self.assertEqual(result.stdout.strip(), b"hello-from-guest")
        self.assertIs(result.stop_verified, True)

    def test_nonzero_exit_is_reported(self):
        self.assertEqual(self._run("exit7").exit_code, 7)

    def test_timeout_is_reported_with_verified_stop(self):
        result = self._run("sleep", timeout_seconds=2)
        self.assertTrue(result.timed_out)
        self.assertIs(result.stop_verified, True)

    def test_host_process_is_not_visible_in_guest_pid_namespace(self):
        self.assertIsNone(self.host_process.poll(), "host sentinel exited before probe")
        result = self._run("exists", f"/proc/{self.host_process.pid}")
        self.assertEqual(result.stdout.strip(), b"ABSENT")
        self.assertIs(result.stop_verified, True)

    def test_host_file_outside_workspace_is_absent(self):
        result = self._run("exists", str(self.sentinel))
        self.assertEqual(result.stdout.strip(), b"ABSENT")

    def test_other_workspace_is_not_visible(self):
        # The peer workspace exists on the host but is not mounted into this
        # sandbox. This is a narrow cross-workspace filesystem boundary probe.
        self.assertTrue(self.peer_sentinel.is_file())
        result = self._run("exists", str(self.peer_sentinel))
        self.assertEqual(result.stdout.strip(), b"ABSENT")

    def test_root_filesystem_is_not_writable(self):
        result = self._run("write", "/should-not-exist")
        self.assertEqual(result.stdout.strip(), b"DENIED")

    def test_host_environment_secret_is_not_inherited(self):
        secret_name = "ZEN_HOST_ONLY_SECRET_SENTINEL"
        with mock.patch.dict(os.environ, {secret_name: "never-print-this"}):
            result = self._run("env", secret_name)
        self.assertEqual(result.stdout.strip(), b"ABSENT")

    def test_cpu_time_limit_is_enforced(self):
        result = self._run("spin", timeout_seconds=5, max_cpu_seconds=1)
        self.assertNotEqual(result.exit_code, 0)
        self.assertIs(result.stop_verified, True)

    def test_outbound_tcp_is_blocked(self):
        result = self._run("connect")
        self.assertEqual(result.stdout.strip(), b"BLOCKED")


if __name__ == "__main__":
    unittest.main()
