import json
import os
import tempfile
import unittest
from dataclasses import replace
from pathlib import Path
from unittest import mock

from zen.sandbox.contracts import SandboxRequest
from zen.sandbox.oci_bundle import (
    MAX_OCI_CONFIG_BYTES,
    MAX_OCI_CONFIG_DEPTH,
    MAX_OCI_CONFIG_ITEMS,
    MAX_OCI_CONFIG_STRING_CHARS,
    OCIBundleError,
    _encode_bounded_oci_json,
    _snapshot_oci_json,
    build_oci_config,
    write_oci_bundle,
)
from zen.sandbox.policy import SandboxPolicy


class GVisorOCIBundleTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.base = Path(self.temp.name)

        self.workspace = self.base / "workspace"
        self.workdir = self.workspace / "project"
        self.bundle = self.base / "bundle"
        self.rootfs = self.bundle / "rootfs"

        self.workdir.mkdir(parents=True)
        self.rootfs.mkdir(parents=True)

        self.policy = SandboxPolicy(
            self.workspace,
            max_memory_bytes=64 * 1024 * 1024,
            max_cpu_seconds=7,
            allowed_environment=frozenset({"LANG", "TERM"}),
        )
        self.request = SandboxRequest(
            argv=("/usr/bin/python3", "-c", "print('zen')"),
            cwd=self.workdir,
            environment={"TERM": "dumb", "LANG": "C"},
        )

    def tearDown(self):
        self.temp.cleanup()

    def build(self, **kwargs):
        return build_oci_config(
            self.request,
            self.policy,
            bundle_dir=self.bundle,
            rootfs_dir=self.rootfs,
            **kwargs,
        )

    def test_builds_minimal_oci_configuration(self):
        config = self.build()

        self.assertEqual(config["ociVersion"], "1.0.2")
        self.assertEqual(
            config["root"],
            {
                "path": "rootfs",
                "readonly": True,
            },
        )
        self.assertEqual(
            config["process"]["args"],
            list(self.request.argv),
        )
        self.assertEqual(
            config["process"]["cwd"],
            "/workspace/project",
        )
        self.assertEqual(
            config["process"]["env"],
            ["LANG=C", "TERM=dumb"],
        )

    def test_process_runs_non_root_without_capabilities(self):
        config = self.build()
        process = config["process"]

        self.assertEqual(process["user"]["uid"], 65534)
        self.assertEqual(process["user"]["gid"], 65534)
        self.assertTrue(process["noNewPrivileges"])

        for values in process["capabilities"].values():
            self.assertEqual(values, [])

    def test_only_workspace_is_a_host_bind_mount(self):
        config = self.build()
        bind_mounts = [mount for mount in config["mounts"] if mount["type"] == "bind"]

        self.assertEqual(len(bind_mounts), 1)
        self.assertEqual(bind_mounts[0]["destination"], "/workspace")
        self.assertEqual(
            bind_mounts[0]["source"],
            str(self.workspace.resolve()),
        )
        self.assertNotIn("noexec", bind_mounts[0]["options"])
        self.assertIn("nosuid", bind_mounts[0]["options"])
        self.assertIn("nodev", bind_mounts[0]["options"])
        self.assertIn("bind", bind_mounts[0]["options"])
        self.assertNotIn("rbind", bind_mounts[0]["options"])

    def test_includes_isolated_namespace_configuration(self):
        config = self.build()
        namespaces = {item["type"] for item in config["linux"]["namespaces"]}

        self.assertEqual(
            namespaces,
            {"pid", "ipc", "uts", "mount", "network"},
        )

        # runsc configures this isolated namespace from the OCI spec. No
        # CNI interfaces or routes are supplied by this bundle.
        self.assertNotIn("interfaces", config["linux"])
        self.assertNotIn("routes", config["linux"])

    def test_maps_memory_and_per_process_cpu_limits(self):
        config = self.build()

        self.assertEqual(
            config["linux"]["resources"]["memory"]["limit"],
            self.policy.max_memory_bytes,
        )
        self.assertEqual(
            config["process"]["rlimits"],
            [
                {
                    "type": "RLIMIT_CPU",
                    "soft": 7,
                    "hard": 7,
                }
            ],
        )

    def test_accepts_argv_at_configured_policy_limits(self):
        policy = SandboxPolicy(
            self.workspace,
            max_argv_count=2,
            max_argv_item_bytes=2,
            max_argv_total_bytes=3,
        )
        request = SandboxRequest(argv=("ab", "c"), cwd=self.workdir)

        config = build_oci_config(
            request,
            policy,
            bundle_dir=self.bundle,
            rootfs_dir=self.rootfs,
        )
        self.assertEqual(config["process"]["args"], ["ab", "c"])

    def test_rejects_argv_exceeding_argument_count_limit(self):
        policy = SandboxPolicy(self.workspace, max_argv_count=2)
        request = SandboxRequest(argv=("one", "two", "three"), cwd=self.workdir)

        with self.assertRaises(OCIBundleError):
            build_oci_config(
                request,
                policy,
                bundle_dir=self.bundle,
                rootfs_dir=self.rootfs,
            )

    def test_rejects_argv_item_exceeding_byte_limit(self):
        policy = SandboxPolicy(self.workspace, max_argv_item_bytes=2)
        request = SandboxRequest(argv=("abc",), cwd=self.workdir)

        with self.assertRaises(OCIBundleError):
            build_oci_config(
                request,
                policy,
                bundle_dir=self.bundle,
                rootfs_dir=self.rootfs,
            )

    def test_rejects_argv_exceeding_total_byte_limit(self):
        policy = SandboxPolicy(
            self.workspace,
            max_argv_item_bytes=3,
            max_argv_total_bytes=4,
        )
        request = SandboxRequest(argv=("abc", "de"), cwd=self.workdir)

        with self.assertRaises(OCIBundleError):
            build_oci_config(
                request,
                policy,
                bundle_dir=self.bundle,
                rootfs_dir=self.rootfs,
            )

    def test_rejects_uid_or_gid_outside_oci_uint32_range(self):
        invalid_values = (
            {"uid": 0},
            {"gid": 0},
            {"uid": 0x1_0000_0000},
            {"gid": 0x1_0000_0000},
        )

        for values in invalid_values:
            with (
                self.subTest(values=values),
                self.assertRaises(OCIBundleError),
            ):
                self.build(**values)

    def test_accepts_maximum_oci_uint32_uid_and_gid(self):
        config = self.build(uid=0xFFFFFFFF, gid=0xFFFFFFFF)
        self.assertEqual(
            config["process"]["user"],
            {
                "uid": 0xFFFFFFFF,
                "gid": 0xFFFFFFFF,
                "additionalGids": [],
            },
        )

    def test_rejects_root_container_identity(self):
        with self.assertRaises(OCIBundleError):
            self.build(uid=0)

        with self.assertRaises(OCIBundleError):
            self.build(gid=0)

    def test_rejects_rootfs_outside_bundle(self):
        outside = self.base / "outside-rootfs"
        outside.mkdir()

        with self.assertRaises(OCIBundleError):
            build_oci_config(
                self.request,
                self.policy,
                bundle_dir=self.bundle,
                rootfs_dir=outside,
            )

    def test_rejects_bundle_inside_workspace(self):
        nested_bundle = self.workspace / "bundle"
        nested_rootfs = nested_bundle / "rootfs"
        nested_rootfs.mkdir(parents=True)

        with self.assertRaises(OCIBundleError):
            build_oci_config(
                self.request,
                self.policy,
                bundle_dir=nested_bundle,
                rootfs_dir=nested_rootfs,
            )

    def test_rejects_working_directory_outside_workspace(self):
        outside = self.base / "outside"
        outside.mkdir()

        request = SandboxRequest(
            argv=("/bin/true",),
            cwd=outside,
        )

        with self.assertRaises(OCIBundleError):
            build_oci_config(
                request,
                self.policy,
                bundle_dir=self.bundle,
                rootfs_dir=self.rootfs,
            )

    def test_linkat_enoent_attempts_proc_fd_fallback(self):
        import errno

        from zen.sandbox import oci_bundle

        fake_libc = mock.Mock()
        fake_libc.linkat = mock.Mock(side_effect=[-1, 0])

        with (
            mock.patch("ctypes.CDLL", return_value=fake_libc),
            mock.patch(
                "ctypes.get_errno",
                return_value=errno.ENOENT,
            ),
        ):
            oci_bundle._link_fd_exclusive_at(
                23,
                "config.json",
                29,
            )

        self.assertEqual(fake_libc.linkat.call_count, 2)
        self.assertEqual(
            fake_libc.linkat.call_args_list[0].args,
            (23, b"", 29, b"config.json", 0x1000),
        )
        self.assertEqual(
            fake_libc.linkat.call_args_list[1].args,
            (-100, b"/proc/self/fd/23", 29, b"config.json", 0x400),
        )

    def test_writer_publishes_valid_json_using_real_descriptor_link(self):
        import errno

        from zen.sandbox.oci_bundle import _link_fd_exclusive_at

        probe_source = ".zen-linkat-probe"
        probe_target = ".zen-linkat-probe-published"
        directory_fd = os.open(
            self.bundle,
            os.O_RDONLY | os.O_DIRECTORY | getattr(os, "O_CLOEXEC", 0),
        )
        source_fd = None

        try:
            source_fd = os.open(
                probe_source,
                os.O_WRONLY | os.O_CREAT | os.O_EXCL | os.O_NOFOLLOW,
                0o600,
                dir_fd=directory_fd,
            )
            os.write(source_fd, b"probe")
            os.fsync(source_fd)

            try:
                _link_fd_exclusive_at(
                    source_fd,
                    probe_target,
                    directory_fd,
                )
            except OSError as exc:
                unsupported = {
                    errno.EACCES,
                    errno.EPERM,
                    errno.ENOENT,
                    errno.EINVAL,
                    errno.ENOSYS,
                    errno.ENOTSUP,
                    getattr(errno, "EOPNOTSUPP", errno.ENOTSUP),
                }
                if exc.errno in unsupported:
                    self.skipTest(
                        "descriptor publication unavailable on this "
                        f"filesystem: errno={exc.errno} ({exc.strerror})"
                    )
                raise
        finally:
            if source_fd is not None:
                os.close(source_fd)

            for name in (probe_source, probe_target):
                try:
                    os.unlink(name, dir_fd=directory_fd)
                except FileNotFoundError:
                    pass

            os.close(directory_fd)

        config = self.build()
        result = write_oci_bundle(
            self.policy,
            config,
            bundle_dir=self.bundle,
            workspace_dir=self.workspace,
        )

        payload = result.read_bytes()

        self.assertEqual(result, self.bundle / "config.json")
        self.assertTrue(payload.endswith(b"\n"))
        self.assertEqual(json.loads(payload), config)
        self.assertEqual(result.stat().st_mode & 0o777, 0o600)
        self.assertFalse(result.is_symlink())
        self.assertEqual(
            list(self.bundle.glob(".config.json.*.tmp")),
            [],
        )

    def test_writer_refuses_symlink_config_target_without_modifying_referent(self):
        target = self.base / "protected-config.json"
        target.write_text("protected")

        config_link = self.bundle / "config.json"
        config_link.symlink_to(target)

        with self.assertRaises(OCIBundleError):
            write_oci_bundle(
                self.policy,
                self.build(),
                bundle_dir=self.bundle,
                workspace_dir=self.workspace,
            )

        self.assertTrue(config_link.is_symlink())
        self.assertEqual(target.read_text(), "protected")
        self.assertEqual(
            list(self.bundle.glob(".config.json.*.tmp")),
            [],
        )

    def test_writer_publishes_valid_json_with_trailing_newline(self):
        config = self.build()

        def simulated_descriptor_publish(source_fd, target_name, directory_fd):
            # Test simulation only; not a kernel linkat test.
            candidates = list(self.bundle.glob(".config.json.*.tmp"))
            self.assertEqual(len(candidates), 1)

            read_fd = os.open(candidates[0], os.O_RDONLY)
            try:
                source_stat = os.fstat(source_fd)
                read_stat = os.fstat(read_fd)
                self.assertEqual(
                    (source_stat.st_dev, source_stat.st_ino),
                    (read_stat.st_dev, read_stat.st_ino),
                )

                chunks = []
                remaining = read_stat.st_size
                while remaining:
                    chunk = os.read(read_fd, remaining)
                    if not chunk:
                        raise AssertionError("unexpected EOF reading temp file")
                    chunks.append(chunk)
                    remaining -= len(chunk)
                payload = b"".join(chunks)
            finally:
                os.close(read_fd)

            output_fd = os.open(
                target_name,
                os.O_WRONLY | os.O_CREAT | os.O_EXCL,
                0o600,
                dir_fd=directory_fd,
            )
            try:
                offset = 0
                while offset < len(payload):
                    offset += os.write(output_fd, payload[offset:])
                os.fsync(output_fd)
            finally:
                os.close(output_fd)

        from zen.sandbox import oci_bundle

        with mock.patch.object(
            oci_bundle,
            "_link_fd_exclusive_at",
            side_effect=simulated_descriptor_publish,
        ):
            result = write_oci_bundle(
                self.policy,
                config,
                bundle_dir=self.bundle,
                workspace_dir=self.workspace,
            )

        payload = result.read_bytes()
        self.assertEqual(result, self.bundle / "config.json")
        self.assertTrue(payload.endswith(b"\n"))
        self.assertFalse(payload.endswith(b"\\n"))
        self.assertEqual(json.loads(payload), config)
        self.assertEqual(result.stat().st_mode & 0o777, 0o600)

    def test_writer_validates_and_publishes_same_json_snapshot(self):
        from zen.sandbox import oci_bundle

        config = self.build()
        expected = json.loads(json.dumps(config, sort_keys=True))
        validated_snapshot = {}
        real_validate = oci_bundle._validate_oci_config

        def validate_then_mutate_original(snapshot, *, policy, workspace_dir):
            self.assertIsNot(snapshot, config)
            real_validate(
                snapshot,
                policy=policy,
                workspace_dir=workspace_dir,
            )
            validated_snapshot["value"] = json.loads(
                json.dumps(snapshot, sort_keys=True)
            )
            # Simulate caller-side mutation after validation. The writer must
            # still publish the already validated snapshot bytes.
            config["process"]["args"] = ["/attacker-controlled"]

        def simulated_descriptor_publish(source_fd, target_name, directory_fd):
            # Test simulation only; not a kernel linkat test.
            candidates = list(self.bundle.glob(".config.json.*.tmp"))
            self.assertEqual(len(candidates), 1)
            payload = candidates[0].read_bytes()
            output_fd = os.open(
                target_name,
                os.O_WRONLY | os.O_CREAT | os.O_EXCL,
                0o600,
                dir_fd=directory_fd,
            )
            try:
                offset = 0
                while offset < len(payload):
                    offset += os.write(output_fd, payload[offset:])
                os.fsync(output_fd)
            finally:
                os.close(output_fd)

        with (
            mock.patch.object(
                oci_bundle,
                "_validate_oci_config",
                side_effect=validate_then_mutate_original,
            ),
            mock.patch.object(
                oci_bundle,
                "_link_fd_exclusive_at",
                side_effect=simulated_descriptor_publish,
            ),
        ):
            result = write_oci_bundle(
                self.policy,
                config,
                bundle_dir=self.bundle,
                workspace_dir=self.workspace,
            )

        self.assertEqual(validated_snapshot["value"], expected)
        self.assertEqual(json.loads(result.read_bytes()), expected)
        self.assertEqual(
            config["process"]["args"],
            ["/attacker-controlled"],
        )

    def test_writer_rejects_snapshot_exceeding_node_limit(self):
        # Every collection stays within its individual item limit.
        # The complete tree exceeds the global node budget.
        value = [[None] * MAX_OCI_CONFIG_ITEMS for _ in range(8)]

        with self.assertRaises(OCIBundleError):
            _snapshot_oci_json(value)

    def test_writer_rejects_serialized_json_exceeding_byte_limit(self):
        value = "\x00" * 90000

        # Raw UTF-8 content is below 1 MiB.
        self.assertLess(
            2 * len(value.encode("utf-8")),
            MAX_OCI_CONFIG_BYTES,
        )

        # JSON escaping expands NUL characters to six bytes each.
        with self.assertRaises(OCIBundleError):
            _encode_bounded_oci_json([value, value])

    def test_writer_rejects_resource_limit_before_publication(self):
        config = self.build()
        config["process"]["args"] = ["/program"] * (MAX_OCI_CONFIG_ITEMS + 1)

        with self.assertRaises(OCIBundleError):
            write_oci_bundle(
                self.policy,
                config,
                bundle_dir=self.bundle,
                workspace_dir=self.workspace,
            )

        self.assertFalse((self.bundle / "config.json").exists())
        self.assertEqual(
            list(self.bundle.glob(".config.json.*.tmp")),
            [],
        )

    def test_writer_rejects_oversized_snapshot_collection(self):
        value = ["x"] * (MAX_OCI_CONFIG_ITEMS + 1)

        with self.assertRaises(OCIBundleError):
            _snapshot_oci_json(value)

    def test_writer_rejects_oversized_snapshot_string(self):
        value = "x" * (MAX_OCI_CONFIG_STRING_CHARS + 1)

        with self.assertRaises(OCIBundleError):
            _snapshot_oci_json(value)

    def test_writer_rejects_circular_snapshot(self):
        value = []
        value.append(value)

        with self.assertRaises(OCIBundleError):
            _snapshot_oci_json(value)

    def test_writer_rejects_excessive_snapshot_depth(self):
        value = None
        for _ in range(MAX_OCI_CONFIG_DEPTH + 1):
            value = [value]

        with self.assertRaises(OCIBundleError):
            _snapshot_oci_json(value)

    def test_writer_rejects_malformed_mount_and_namespace_types(self):
        mutations = (
            lambda config: config["mounts"][0]["options"].append({"bad": "type"}),
            lambda config: config["linux"]["namespaces"][0].update({"type": []}),
            lambda config: config["mounts"][1]["options"].append("unknown-option"),
            lambda config: config["mounts"][0]["options"].append("nosuid"),
        )

        for mutate in mutations:
            with self.subTest(mutate=mutate):
                config = self.build()
                mutate(config)
                with self.assertRaises(OCIBundleError):
                    write_oci_bundle(
                        self.policy,
                        config,
                        bundle_dir=self.bundle,
                        workspace_dir=self.workspace,
                    )
                self.assertFalse((self.bundle / "config.json").exists())

    def test_writer_rejects_workspace_substitution(self):
        config = self.build()
        other_workspace = self.base / "other-workspace"
        other_workspace.mkdir()

        with self.assertRaises(OCIBundleError):
            write_oci_bundle(
                self.policy,
                config,
                bundle_dir=self.bundle,
                workspace_dir=other_workspace,
            )

        self.assertFalse((self.bundle / "config.json").exists())

    def test_writer_rejects_bundle_inside_workspace(self):
        nested_bundle = self.workspace / "nested-bundle"
        (nested_bundle / "rootfs").mkdir(parents=True)

        config = self.build()

        with self.assertRaises(OCIBundleError):
            write_oci_bundle(
                self.policy,
                config,
                bundle_dir=nested_bundle,
                workspace_dir=self.workspace,
            )

        self.assertFalse((nested_bundle / "config.json").exists())

    def test_writer_rejects_workspace_inside_bundle(self):
        inner_workspace = self.bundle / "workspace"
        (inner_workspace / "project").mkdir(parents=True)

        config = self.build()
        config["mounts"][2]["source"] = str(inner_workspace.resolve())

        with self.assertRaises(OCIBundleError):
            write_oci_bundle(
                self.policy,
                config,
                bundle_dir=self.bundle,
                workspace_dir=inner_workspace,
            )

        self.assertFalse((self.bundle / "config.json").exists())

    def test_writer_rejects_unknown_oci_fields(self):
        mutations = (
            lambda config: config.update({"hooks": {}}),
            lambda config: config["process"].update({"apparmorProfile": "unexpected"}),
            lambda config: config["process"]["user"].update({"username": "unexpected"}),
            lambda config: config["linux"].update({"devices": []}),
            lambda config: config["linux"]["resources"].update({"cpu": {}}),
            lambda config: config["linux"]["resources"]["memory"].update({"swap": 0}),
            lambda config: config["linux"]["namespaces"][0].update(
                {"path": "/proc/1/ns/pid"}
            ),
            lambda config: config["process"]["rlimits"][0].update({"extra": True}),
        )

        for mutate in mutations:
            with self.subTest(mutate=mutate):
                config = self.build()
                mutate(config)
                with self.assertRaises(OCIBundleError):
                    write_oci_bundle(
                        self.policy,
                        config,
                        bundle_dir=self.bundle,
                        workspace_dir=self.workspace,
                    )
                self.assertFalse((self.bundle / "config.json").exists())

    def test_disables_swap_and_bounds_host_tasks(self):
        resources = self.build()["linux"]["resources"]
        self.assertEqual(resources["memory"]["swap"], resources["memory"]["limit"])
        self.assertEqual(resources["pids"], {"limit": 256})

    def test_writer_accepts_the_sandbox_cgroup_path(self):
        config = self.build(container_id="zen-0123abcd")
        self.assertEqual(config["linux"]["cgroupsPath"], "/zen-0123abcd")
        path = write_oci_bundle(
            self.policy,
            config,
            bundle_dir=self.bundle,
            workspace_dir=self.workspace,
        )
        self.assertIn("zen-0123abcd", path.read_text(encoding="utf-8"))

    def test_unsafe_container_id_cannot_name_a_cgroup(self):
        for container_id in ("zen-../x", "zen-a/b", "system.slice", "zen-", ""):
            with self.subTest(container_id=container_id):
                with self.assertRaises(OCIBundleError):
                    self.build(container_id=container_id)

    def test_writer_rejects_weakened_cgroup_settings(self):
        mutations = (
            lambda linux: linux.update({"cgroupsPath": "/"}),
            lambda linux: linux.update({"cgroupsPath": "/system.slice"}),
            lambda linux: linux["resources"].pop("pids"),
            lambda linux: linux["resources"]["pids"].update({"limit": 100000}),
            lambda linux: linux["resources"]["memory"].pop("swap"),
            lambda linux: linux["resources"]["memory"].update({"swap": -1}),
        )
        for mutate in mutations:
            config = self.build(container_id="zen-0123abcd")
            mutate(config["linux"])
            with self.subTest(linux=config["linux"]):
                with self.assertRaises(OCIBundleError):
                    write_oci_bundle(
                        self.policy,
                        config,
                        bundle_dir=self.bundle,
                        workspace_dir=self.workspace,
                    )
                self.assertFalse((self.bundle / "config.json").exists())

    def test_writer_rejects_memory_limit_above_policy(self):
        config = self.build()
        increased = self.policy.max_memory_bytes * 2
        config["linux"]["resources"]["memory"]["limit"] = increased
        config["mounts"][1]["options"] = [
            option
            for option in config["mounts"][1]["options"]
            if not option.startswith("size=")
        ] + [f"size={increased}"]
        with self.assertRaises(OCIBundleError):
            write_oci_bundle(
                self.policy,
                config,
                bundle_dir=self.bundle,
                workspace_dir=self.workspace,
            )
        self.assertFalse((self.bundle / "config.json").exists())

    def test_writer_rejects_cpu_limit_above_policy(self):
        config = self.build()
        increased = self.policy.max_cpu_seconds + 1
        config["process"]["rlimits"][0]["soft"] = increased
        config["process"]["rlimits"][0]["hard"] = increased
        with self.assertRaises(OCIBundleError):
            write_oci_bundle(
                self.policy,
                config,
                bundle_dir=self.bundle,
                workspace_dir=self.workspace,
            )
        self.assertFalse((self.bundle / "config.json").exists())

    def test_writer_rejects_arguments_above_policy(self):
        config = self.build()
        config["process"]["args"] = ["/" + ("a" * self.policy.max_argv_item_bytes)]
        with self.assertRaises(OCIBundleError):
            write_oci_bundle(
                self.policy,
                config,
                bundle_dir=self.bundle,
                workspace_dir=self.workspace,
            )
        self.assertFalse((self.bundle / "config.json").exists())

    def test_writer_rejects_environment_outside_policy_allowlist(self):
        config = self.build()
        config["process"]["env"].append("PATH=/bin")
        with self.assertRaises(OCIBundleError):
            write_oci_bundle(
                self.policy,
                config,
                bundle_dir=self.bundle,
                workspace_dir=self.workspace,
            )
        self.assertFalse((self.bundle / "config.json").exists())

    def test_writer_rejects_environment_value_above_policy(self):
        config = self.build()
        config["process"]["env"] = [
            "LANG=" + ("x" * (self.policy.max_environment_value_bytes + 1)),
            "TERM=dumb",
        ]
        with self.assertRaises(OCIBundleError):
            write_oci_bundle(
                self.policy,
                config,
                bundle_dir=self.bundle,
                workspace_dir=self.workspace,
            )
        self.assertFalse((self.bundle / "config.json").exists())

    def test_writer_rejects_argv_count_under_stricter_policy(self):
        config = self.build()
        strict_policy = replace(
            self.policy,
            max_argv_count=len(config["process"]["args"]) - 1,
        )

        with self.assertRaises(OCIBundleError):
            write_oci_bundle(
                strict_policy,
                config,
                bundle_dir=self.bundle,
                workspace_dir=self.workspace,
            )

        self.assertFalse((self.bundle / "config.json").exists())

    def test_writer_rejects_argv_total_bytes_under_stricter_policy(self):
        config = self.build()
        total_bytes = sum(len(arg.encode("utf-8")) for arg in config["process"]["args"])
        strict_policy = replace(
            self.policy,
            max_argv_total_bytes=total_bytes - 1,
        )

        with self.assertRaises(OCIBundleError):
            write_oci_bundle(
                strict_policy,
                config,
                bundle_dir=self.bundle,
                workspace_dir=self.workspace,
            )

        self.assertFalse((self.bundle / "config.json").exists())

    def test_writer_rejects_environment_count_under_stricter_policy(self):
        config = self.build()
        strict_policy = replace(
            self.policy,
            max_environment_count=len(config["process"]["env"]) - 1,
        )

        with self.assertRaises(OCIBundleError):
            write_oci_bundle(
                strict_policy,
                config,
                bundle_dir=self.bundle,
                workspace_dir=self.workspace,
            )

        self.assertFalse((self.bundle / "config.json").exists())

    def test_writer_rejects_environment_total_bytes_under_stricter_policy(self):
        config = self.build()
        total_bytes = sum(
            len(key.encode("utf-8")) + len(value.encode("utf-8"))
            for item in config["process"]["env"]
            for key, value in [item.partition("=")[::2]]
        )
        strict_policy = replace(
            self.policy,
            max_environment_total_bytes=total_bytes - 1,
        )

        with self.assertRaises(OCIBundleError):
            write_oci_bundle(
                strict_policy,
                config,
                bundle_dir=self.bundle,
                workspace_dir=self.workspace,
            )

        self.assertFalse((self.bundle / "config.json").exists())

    def test_writer_rejects_invalid_policy_type(self):
        config = self.build()

        with self.assertRaises(OCIBundleError):
            write_oci_bundle(
                object(),
                config,
                bundle_dir=self.bundle,
                workspace_dir=self.workspace,
            )

        self.assertFalse((self.bundle / "config.json").exists())

    def test_writer_rejects_config_with_weakened_security_invariants(self):
        mutations = (
            lambda config: config["root"].update({"readonly": False}),
            lambda config: config["process"]["user"].update({"uid": 0}),
            lambda config: config["process"]["capabilities"]["effective"].append(
                "CAP_SYS_ADMIN"
            ),
            lambda config: config["process"].update({"noNewPrivileges": False}),
            lambda config: config["mounts"][2]["options"].append("rbind"),
        )

        for mutate in mutations:
            with self.subTest(mutate=mutate):
                config = self.build()
                mutate(config)

                with self.assertRaises(OCIBundleError):
                    write_oci_bundle(
                        self.policy,
                        config,
                        bundle_dir=self.bundle,
                        workspace_dir=self.workspace,
                    )

                self.assertFalse((self.bundle / "config.json").exists())

    def test_writer_publishes_open_inode_if_temp_path_is_replaced(self):
        from zen.sandbox import oci_bundle

        config = self.build()

        def simulated_descriptor_publish(source_fd, target_name, directory_fd):
            candidates = list(self.bundle.glob(".config.json.*.tmp"))
            self.assertEqual(len(candidates), 1)

            # Open the original inode before replacing its temporary pathname.
            read_fd = os.open(candidates[0], os.O_RDONLY)
            source_stat = os.fstat(source_fd)
            read_stat = os.fstat(read_fd)
            self.assertEqual(
                (source_stat.st_dev, source_stat.st_ino),
                (read_stat.st_dev, read_stat.st_ino),
            )

            candidates[0].unlink()
            candidates[0].write_text('{"attacker": true}')

            # Simulate publication from the retained descriptor.
            # This does not verify kernel linkat support.
            try:
                chunks = []
                remaining = read_stat.st_size
                while remaining:
                    chunk = os.read(read_fd, remaining)
                    if not chunk:
                        raise AssertionError("unexpected EOF reading original inode")
                    chunks.append(chunk)
                    remaining -= len(chunk)
                payload = b"".join(chunks)
            finally:
                os.close(read_fd)

            output_fd = os.open(
                target_name,
                os.O_WRONLY | os.O_CREAT | os.O_EXCL,
                0o600,
                dir_fd=directory_fd,
            )
            try:
                offset = 0
                while offset < len(payload):
                    offset += os.write(output_fd, payload[offset:])
                os.fsync(output_fd)
            finally:
                os.close(output_fd)

        with mock.patch.object(
            oci_bundle,
            "_link_fd_exclusive_at",
            side_effect=simulated_descriptor_publish,
        ):
            result = write_oci_bundle(
                self.policy,
                config,
                bundle_dir=self.bundle,
                workspace_dir=self.workspace,
            )

        self.assertEqual(json.loads(result.read_text()), config)

    def test_rejects_environment_with_invalid_utf8_surrogate(self):
        request = SandboxRequest(
            argv=("/bin/true",),
            cwd=self.workdir,
            environment={"LANG": "\ud800"},
        )

        with self.assertRaises(OCIBundleError):
            build_oci_config(
                request,
                self.policy,
                bundle_dir=self.bundle,
                rootfs_dir=self.rootfs,
            )

    def test_writer_fails_closed_when_descriptor_publication_is_unavailable(self):
        import errno

        from zen.sandbox import oci_bundle

        with (
            mock.patch.object(
                oci_bundle,
                "_link_fd_exclusive_at",
                side_effect=OSError(
                    errno.ENOTSUP, "descriptor publication unavailable"
                ),
            ),
            self.assertRaises(OCIBundleError),
        ):
            write_oci_bundle(
                self.policy,
                self.build(),
                bundle_dir=self.bundle,
                workspace_dir=self.workspace,
            )

        self.assertFalse((self.bundle / "config.json").exists())
        self.assertEqual(list(self.bundle.glob(".config.json.*.tmp")), [])

    def test_writer_refuses_to_overwrite_existing_config(self):
        target = self.bundle / "config.json"
        target.write_text("original")

        with self.assertRaises(OCIBundleError):
            write_oci_bundle(
                self.policy,
                self.build(),
                bundle_dir=self.bundle,
                workspace_dir=self.workspace,
            )

        self.assertEqual(target.read_text(), "original")

    def test_writer_rejects_symlink_rootfs(self):
        outside = self.base / "outside-rootfs"
        outside.mkdir()
        self.rootfs.rmdir()
        self.rootfs.symlink_to(outside, target_is_directory=True)

        with self.assertRaises(OCIBundleError):
            write_oci_bundle(
                self.policy,
                self.build(),
                bundle_dir=self.bundle,
                workspace_dir=self.workspace,
            )

        self.assertFalse((self.bundle / "config.json").exists())

    def test_writer_rejects_symlink_bundle_path(self):
        alias = self.base / "bundle-alias"
        alias.symlink_to(self.bundle, target_is_directory=True)

        with self.assertRaises(OCIBundleError):
            write_oci_bundle(
                self.policy,
                self.build(),
                bundle_dir=alias,
                workspace_dir=self.workspace,
            )

        self.assertFalse((self.bundle / "config.json").exists())

    def test_writer_rejects_non_json_values(self):
        config = self.build()
        config["invalid"] = float("nan")

        with self.assertRaises(OCIBundleError):
            write_oci_bundle(
                self.policy,
                config,
                bundle_dir=self.bundle,
                workspace_dir=self.workspace,
            )

        self.assertFalse((self.bundle / "config.json").exists())

    def test_writer_failure_does_not_publish_partial_config(self):
        config = self.build()
        real_write = __import__("os").write
        calls = 0

        def partial_then_fail(fd, data):
            nonlocal calls
            calls += 1
            if calls == 1:
                return real_write(fd, data[:4])
            raise OSError("simulated write failure")

        with (
            mock.patch(
                "zen.sandbox.oci_bundle.os.write",
                side_effect=partial_then_fail,
            ),
            self.assertRaises(OCIBundleError),
        ):
            write_oci_bundle(
                self.policy,
                config,
                bundle_dir=self.bundle,
                workspace_dir=self.workspace,
            )

        self.assertFalse((self.bundle / "config.json").exists())
        self.assertEqual(
            list(self.bundle.glob(".config.json.*.tmp")),
            [],
        )

    def test_masked_paths_include_sys(self):
        config = self.build()
        masked = config["linux"]["maskedPaths"]
        self.assertIn("/sys", masked)
        self.assertIn("/proc/sys", masked)
        destinations = {m["destination"] for m in config["mounts"]}
        self.assertNotIn("/sys", destinations)
        self.assertNotIn("/dev", destinations)

    def test_readonly_root_and_single_writable_workspace_bind(self):
        config = self.build()
        self.assertTrue(config["root"]["readonly"])
        binds = [m for m in config["mounts"] if m.get("type") == "bind"]
        self.assertEqual(len(binds), 1)
        self.assertEqual(binds[0]["destination"], "/workspace")
        self.assertIn("rw", binds[0]["options"])

    def test_masked_paths_cannot_drop_required_entry(self):
        from zen.sandbox.oci_bundle import _validate_oci_config

        config = self.build()
        config["linux"]["maskedPaths"].remove("/proc/kcore")

        with self.assertRaises(OCIBundleError):
            _validate_oci_config(
                config,
                policy=self.policy,
                workspace_dir=self.workspace,
            )

    def test_readonly_paths_cannot_be_empty_or_incomplete(self):
        from zen.sandbox.oci_bundle import _validate_oci_config

        config = self.build()
        config["linux"]["readonlyPaths"] = []

        with self.assertRaises(OCIBundleError):
            _validate_oci_config(
                config,
                policy=self.policy,
                workspace_dir=self.workspace,
            )

        config = self.build()
        config["linux"]["readonlyPaths"].remove("/proc/irq")

        with self.assertRaises(OCIBundleError):
            _validate_oci_config(
                config,
                policy=self.policy,
                workspace_dir=self.workspace,
            )

    def test_protected_path_duplicates_are_rejected(self):
        from zen.sandbox.oci_bundle import _validate_oci_config

        config = self.build()
        config["linux"]["maskedPaths"].append("/sys")

        with self.assertRaises(OCIBundleError):
            _validate_oci_config(
                config,
                policy=self.policy,
                workspace_dir=self.workspace,
            )

    def test_devices_key_still_rejected(self):
        config = self.build()
        config["linux"]["devices"] = []
        from zen.sandbox.oci_bundle import _validate_oci_config

        with self.assertRaises(OCIBundleError):
            _validate_oci_config(
                config,
                policy=self.policy,
                workspace_dir=self.workspace,
            )

    def test_oci_config_contains_aggregate_cpu_quota(self):
        policy = replace(self.policy, max_cpu_millicores=500)
        config = build_oci_config(
            self.request,
            policy,
            bundle_dir=self.bundle,
            rootfs_dir=self.rootfs,
        )
        self.assertEqual(
            config["linux"]["resources"]["cpu"],
            {"quota": 50_000, "period": 100_000},
        )

    def test_writer_rejects_cpu_quota_mismatch(self):
        config = self.build()
        config["linux"]["resources"]["cpu"]["quota"] += 1
        with self.assertRaises(OCIBundleError):
            write_oci_bundle(
                self.policy,
                config,
                bundle_dir=self.bundle,
                workspace_dir=self.workspace,
            )


if __name__ == "__main__":
    unittest.main()
