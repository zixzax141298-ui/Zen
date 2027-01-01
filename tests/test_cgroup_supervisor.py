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
    def _write(path: Path, content: str) -> None:
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(content, encoding="ascii")

    def _install_fake_cgroup_io(self):
        original_write = supervisor._write_control

        def create_subgroup(root: Path) -> Path:
            child = root / "supervisor"
            child.mkdir(mode=0o700)
            for name, value in (
                ("cgroup.procs", ""),
                ("cgroup.type", "domain"),
                ("cgroup.controllers", ""),
                ("cgroup.subtree_control", ""),
                ("cgroup.events", "populated 0\n"),
            ):
                self._write(child / name, value)
            return child

        def fake_write(path: Path, value: str) -> None:
            if path.name == "cgroup.procs" and path.parent.name == "supervisor":
                self._write(path, value + "\n")
                self._write(self.root / "cgroup.procs", "")
                return
            if path.name == "cgroup.subtree_control":
                current = set(path.read_text(encoding="ascii").split())
                for token in value.split():
                    if token.startswith("+"):
                        current.add(token[1:])
                    elif token.startswith("-"):
                        current.discard(token[1:])
                self._write(path, " ".join(sorted(current)) + "\n")
                return
            original_write(path, value)

        return patch.multiple(
            supervisor,
            _create_supervisor_subgroup=create_subgroup,
            _write_control=fake_write,
        )

    def test_moves_supervisor_before_enabling_child_controllers(self) -> None:
        with self._install_fake_cgroup_io():
            result = supervisor.prepare_delegated_root(
                self.root,
                mount_root=self.mount,
                pid=self.pid,
                proc_cgroup=self.proc_cgroup,
            )

        self.assertEqual(result, self.root)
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

    def test_rejects_other_direct_processes(self) -> None:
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

    def test_rejects_missing_controller(self) -> None:
        self._write(self.root / "cgroup.controllers", "cpu pids\n")
        with self.assertRaisesRegex(supervisor.CgroupSupervisorError, "unavailable"):
            supervisor.prepare_delegated_root(
                self.root,
                mount_root=self.mount,
                pid=self.pid,
                proc_cgroup=self.proc_cgroup,
            )

    def test_rejects_non_domain_cgroup(self) -> None:
        self._write(self.root / "cgroup.type", "threaded\n")
        with self.assertRaisesRegex(supervisor.CgroupSupervisorError, "domain cgroup"):
            supervisor.prepare_delegated_root(
                self.root,
                mount_root=self.mount,
                pid=self.pid,
                proc_cgroup=self.proc_cgroup,
            )

    def test_rejects_stale_child_cgroups(self) -> None:
        (self.root / "zen-stale-workload").mkdir()
        with self.assertRaisesRegex(supervisor.CgroupSupervisorError, "stale child"):
            supervisor.prepare_delegated_root(
                self.root,
                mount_root=self.mount,
                pid=self.pid,
                proc_cgroup=self.proc_cgroup,
            )

    def test_rejects_existing_supervisor_subgroup(self) -> None:
        (self.root / "supervisor").mkdir()
        with self.assertRaisesRegex(
            supervisor.CgroupSupervisorError, "stale child cgroups"
        ):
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

    def test_rejects_root_outside_mount(self) -> None:
        outside = self.base / "outside"
        outside.mkdir()
        with self.assertRaisesRegex(supervisor.CgroupSupervisorError, "outside"):
            supervisor.prepare_delegated_root(
                outside,
                mount_root=self.mount,
                pid=self.pid,
                proc_cgroup=self.proc_cgroup,
            )

    def test_agent_command_requires_absolute_executable_and_exact_strings(self) -> None:
        self.assertEqual(
            supervisor._validate_command(["/usr/bin/python3", "-I"]),
            ("/usr/bin/python3", "-I"),
        )
        for invalid in ([], ["python3"], ["/bin/echo", 3], ["/bin/echo", "x\x00y"]):
            with self.subTest(invalid=invalid):
                with self.assertRaises(supervisor.CgroupSupervisorError):
                    supervisor._validate_command(invalid)


if __name__ == "__main__":
    unittest.main()
