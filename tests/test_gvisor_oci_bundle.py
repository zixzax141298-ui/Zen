import json
import tempfile
import unittest
from unittest import mock
from pathlib import Path

from zen.sandbox.contracts import SandboxRequest
from zen.sandbox.oci_bundle import (
    OCIBundleError,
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
        self.assertEqual(config["root"], {
            "path": "rootfs",
            "readonly": True,
        })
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
        bind_mounts = [
            mount for mount in config["mounts"]
            if mount["type"] == "bind"
        ]

        self.assertEqual(len(bind_mounts), 1)
        self.assertEqual(bind_mounts[0]["destination"], "/workspace")
        self.assertEqual(
            bind_mounts[0]["source"],
            str(self.workspace.resolve()),
        )
        self.assertIn("noexec", bind_mounts[0]["options"])

    def test_includes_isolated_namespace_configuration(self):
        config = self.build()
        namespaces = {
            item["type"] for item in config["linux"]["namespaces"]
        }

        self.assertEqual(
            namespaces,
            {"pid", "ipc", "uts", "mount", "network"},
        )

    def test_maps_memory_and_per_process_cpu_limits(self):
        config = self.build()

        self.assertEqual(
            config["linux"]["resources"]["memory"]["limit"],
            self.policy.max_memory_bytes,
        )
        self.assertEqual(
            config["process"]["rlimits"],
            [{
                "type": "RLIMIT_CPU",
                "soft": 7,
                "hard": 7,
            }],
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
            request, policy,
            bundle_dir=self.bundle,
            rootfs_dir=self.rootfs,
        )
        self.assertEqual(config["process"]["args"], ["ab", "c"])

    def test_rejects_argv_exceeding_argument_count_limit(self):
        policy = SandboxPolicy(self.workspace, max_argv_count=2)
        request = SandboxRequest(
            argv=("one", "two", "three"), cwd=self.workdir
        )

        with self.assertRaises(OCIBundleError):
            build_oci_config(
                request, policy,
                bundle_dir=self.bundle,
                rootfs_dir=self.rootfs,
            )

    def test_rejects_argv_item_exceeding_byte_limit(self):
        policy = SandboxPolicy(self.workspace, max_argv_item_bytes=2)
        request = SandboxRequest(argv=("abc",), cwd=self.workdir)

        with self.assertRaises(OCIBundleError):
            build_oci_config(
                request, policy,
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
                request, policy,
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
            with self.subTest(values=values):
                with self.assertRaises(OCIBundleError):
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


    def test_writer_publishes_valid_json_with_trailing_newline(self):
        config = self.build()

        result = write_oci_bundle(config, bundle_dir=self.bundle)
        payload = result.read_bytes()

        self.assertEqual(result, self.bundle / "config.json")
        self.assertTrue(payload.endswith(b"\n"))
        self.assertFalse(payload.endswith(b"\\n"))
        self.assertEqual(json.loads(payload), config)
        self.assertEqual(result.stat().st_mode & 0o777, 0o600)

    def test_writer_refuses_to_overwrite_existing_config(self):
        target = self.bundle / "config.json"
        target.write_text("original")

        with self.assertRaises(OCIBundleError):
            write_oci_bundle(self.build(), bundle_dir=self.bundle)

        self.assertEqual(target.read_text(), "original")

    def test_writer_rejects_symlink_rootfs(self):
        outside = self.base / "outside-rootfs"
        outside.mkdir()
        self.rootfs.rmdir()
        self.rootfs.symlink_to(outside, target_is_directory=True)

        with self.assertRaises(OCIBundleError):
            write_oci_bundle(self.build(), bundle_dir=self.bundle)

        self.assertFalse((self.bundle / "config.json").exists())

    def test_writer_rejects_symlink_bundle_path(self):
        alias = self.base / "bundle-alias"
        alias.symlink_to(self.bundle, target_is_directory=True)

        with self.assertRaises(OCIBundleError):
            write_oci_bundle(self.build(), bundle_dir=alias)

        self.assertFalse((self.bundle / "config.json").exists())

    def test_writer_rejects_non_json_values(self):
        config = self.build()
        config["invalid"] = float("nan")

        with self.assertRaises(OCIBundleError):
            write_oci_bundle(config, bundle_dir=self.bundle)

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

        with mock.patch(
            "zen.sandbox.oci_bundle.os.write",
            side_effect=partial_then_fail,
        ):
            with self.assertRaises(OCIBundleError):
                write_oci_bundle(config, bundle_dir=self.bundle)

        self.assertFalse((self.bundle / "config.json").exists())
        self.assertEqual(
            list(self.bundle.glob(".config.json.*.tmp")),
            [],
        )


if __name__ == "__main__":
    unittest.main()
