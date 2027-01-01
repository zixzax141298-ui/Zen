from __future__ import annotations

import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from zen.sandbox import cgroup_supervisor as supervisor


class CgroupSupervisorTests(unittest.TestCase):
    def setUp(self) -> None:
        self.temp = tempfile.TemporaryDirectory()
        self.base = Path(self.temp.name)
        self.mount = self.base / "sys" / "fs" / "cgroup"
        self.root = self.mount / "system.slice" / "zen-sandbox.service"
        self.root.mkdir(parents=True)
        self.pid = 4242
        self._write(self.root / "cgroup.controllers", "cpu memory pids\n")
        self._write(self.root / "cgroup.subtree_control", "\n")
        self._write(self.root / "cgroup.procs", f"{self.pid}\n")
        self._write(self.root / "cgroup.type", "domain\n")
        self.proc_cgroup = "0::/system.slice/zen-sandbox.service\n"

    def tearDown(self) -> None:
        self.temp.cleanup()

    @staticmethod
    def _write(path: Path, value: str) -> None:
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(value, encoding="ascii")

    def _fake_cgroup_io(self):
        def create_supervisor(root: Path) -> Path:
            child = root / "supervisor"
            child.mkdir(mode=0o700)
            self._write(child / "cgroup.procs", "")
            return child

        def write_control(path: Path, value: str) -> None:
            if path.name == "cgroup.procs" and path.parent.name == "supervisor":
                self._write(path, value + "\n")
                self._write(self.root / "cgroup.procs", "")
                return
            if path.name == "cgroup.subtree_control":
                enabled = set(path.read_text(encoding="ascii").split())
                enabled.update(token[1:] for token in value.split())
                self._write(path, " ".join(sorted(enabled)) + "\n")
                return
            self._write(path, value + "\n")

        return create_supervisor, write_control

    def _prepare(self) -> Path:
        create_supervisor, write_control = self._fake_cgroup_io()
        with (
            patch.object(supervisor, "_create_supervisor_subgroup", create_supervisor),
            patch.object(supervisor, "_write_control", write_control),
        ):
            return supervisor.prepare_delegated_root(
                self.root,
                mount_root=self.mount,
                pid=self.pid,
                proc_cgroup=self.proc_cgroup,
            )

    def test_moves_supervisor_before_enabling_child_controllers(self) -> None:
        self.assertEqual(self._prepare(), self.root)
        self.assertEqual(
            set((self.root / "cgroup.subtree_control").read_text().split()),
            {"cpu", "memory", "pids"},
        )
        self.assertEqual((self.root / "cgroup.procs").read_text(), "")
        self.assertEqual(
            (self.root / "supervisor" / "cgroup.procs").read_text().strip(),
            str(self.pid),
        )

    def test_rejects_service_cgroup_membership_mismatch(self) -> None:
        with self.assertRaisesRegex(supervisor.CgroupSupervisorError, "does not match"):
            supervisor.prepare_delegated_root(
                self.root,
                mount_root=self.mount,
                pid=self.pid,
                proc_cgroup="0::/system.slice/other.service\n",
            )
        self.assertFalse((self.root / "supervisor").exists())

    def test_rejects_unexpected_direct_processes(self) -> None:
        self._write(self.root / "cgroup.procs", f"{self.pid}\n{self.pid + 1}\n")
        with self.assertRaisesRegex(
            supervisor.CgroupSupervisorError, "only the bootstrap PID"
        ):
            supervisor.prepare_delegated_root(
                self.root,
                mount_root=self.mount,
                pid=self.pid,
                proc_cgroup=self.proc_cgroup,
            )

    def test_rejects_missing_required_controller(self) -> None:
        self._write(self.root / "cgroup.controllers", "cpu pids\n")
        with self.assertRaisesRegex(supervisor.CgroupSupervisorError, "unavailable"):
            supervisor.prepare_delegated_root(
                self.root,
                mount_root=self.mount,
                pid=self.pid,
                proc_cgroup=self.proc_cgroup,
            )

    def test_rejects_threaded_cgroup(self) -> None:
        self._write(self.root / "cgroup.type", "threaded\n")
        with self.assertRaisesRegex(supervisor.CgroupSupervisorError, "domain"):
            supervisor.prepare_delegated_root(
                self.root,
                mount_root=self.mount,
                pid=self.pid,
                proc_cgroup=self.proc_cgroup,
            )

    def test_rejects_stale_child_cgroup(self) -> None:
        (self.root / "old-workload").mkdir()
        with self.assertRaisesRegex(supervisor.CgroupSupervisorError, "stale child"):
            supervisor.prepare_delegated_root(
                self.root,
                mount_root=self.mount,
                pid=self.pid,
                proc_cgroup=self.proc_cgroup,
            )

    def test_rejects_symlinked_root(self) -> None:
        alias = self.mount / "alias"
        alias.symlink_to(self.root, target_is_directory=True)
        with self.assertRaisesRegex(supervisor.CgroupSupervisorError, "canonical"):
            supervisor.prepare_delegated_root(
                alias,
                mount_root=self.mount,
                pid=self.pid,
                proc_cgroup=self.proc_cgroup,
            )

    def test_rejects_root_outside_cgroup_mount(self) -> None:
        outside = self.base / "outside"
        outside.mkdir()
        with self.assertRaisesRegex(supervisor.CgroupSupervisorError, "outside"):
            supervisor.prepare_delegated_root(
                outside,
                mount_root=self.mount,
                pid=self.pid,
                proc_cgroup=self.proc_cgroup,
            )

    def test_validates_agent_argv(self) -> None:
        self.assertEqual(
            supervisor._validate_command(["/usr/bin/python3", "-I"]),
            ("/usr/bin/python3", "-I"),
        )
        for invalid in ([], ["python3"], ["/bin/echo", 1], ["/bin/echo", "bad\x00arg"]):
            with self.subTest(invalid=invalid):
                with self.assertRaises(supervisor.CgroupSupervisorError):
                    supervisor._validate_command(invalid)


if __name__ == "__main__":
    unittest.main()
