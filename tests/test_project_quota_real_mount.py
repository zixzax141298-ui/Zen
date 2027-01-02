"""Opt-in real filesystem project-quota acceptance test.

Run only on a disposable ext4/XFS mount with project quotas already enabled:

    ZEN_REAL_PROJECT_QUOTA_ROOT=/mnt/zen-quota-test \
      PYTHONPATH=src python -m pytest -q tests/test_project_quota_real_mount.py

The test changes project quota metadata on the supplied mount. Never point it
at a production/customer filesystem. It verifies independent read-back and
aggregate exhaustion under concurrent writers; mocked command tests are not a
substitute for this host-level acceptance.
"""

from __future__ import annotations

import concurrent.futures
import errno
import os
import re
import shutil
import subprocess
import tempfile
import threading
from pathlib import Path

import pytest

from zen.sandbox.byoc_capabilities import LinuxBYOCCapabilityProbe
from zen.sandbox.xfs_project_quota import (
    Ext4ProjectQuotaProvider,
    JsonProjectIdRegistry,
    XfsProjectQuotaProvider,
)

_ROOT = os.environ.get("ZEN_REAL_PROJECT_QUOTA_ROOT")
_ENABLED = bool(_ROOT)
_QUOTA_BYTES = 8 * 1024 * 1024
_CHUNK = 256 * 1024


@pytest.mark.skipif(
    not _ENABLED,
    reason="set ZEN_REAL_PROJECT_QUOTA_ROOT to a disposable project-quota mount",
)
def test_real_project_quota_enforces_aggregate_limit_under_concurrent_writes():
    if os.geteuid() != 0:
        pytest.fail("real project-quota acceptance requires root")

    mount_root = Path(_ROOT or "").expanduser()
    if not mount_root.is_dir():
        pytest.fail("ZEN_REAL_PROJECT_QUOTA_ROOT must be an existing directory")
    if re.fullmatch(r"/[A-Za-z0-9_./-]+", str(mount_root.resolve())) is None:
        pytest.fail("quota acceptance path contains unsupported characters")

    capability = LinuxBYOCCapabilityProbe().inspect_storage(mount_root)
    if capability.filesystem not in {"ext4", "xfs"}:
        pytest.fail(f"unsupported test filesystem: {capability.filesystem}")
    if not capability.mount_options.intersection({"prjquota", "pquota"}):
        pytest.fail("project quotas must already be enabled on the test mount")

    registry_dir = Path(tempfile.mkdtemp(prefix="zen-quota-registry-"))
    workspace = Path(tempfile.mkdtemp(prefix="zen-quota-workspace-", dir=mount_root))
    workspace.chmod(0o700)
    provider = None
    project_id = None
    try:
        registry = JsonProjectIdRegistry(registry_dir / "project-ids.json")
        if capability.filesystem == "xfs":
            if shutil.which("xfs_quota") is None:
                pytest.fail("xfs_quota is required for XFS acceptance")
            provider = XfsProjectQuotaProvider(registry)
        else:
            required = ("chattr", "lsattr", "find", "setquota", "repquota")
            missing = [name for name in required if shutil.which(name) is None]
            if missing:
                pytest.fail("missing ext4 quota tools: " + ", ".join(missing))
            provider = Ext4ProjectQuotaProvider(registry)

        evidence = provider.apply_and_verify(workspace, _QUOTA_BYTES)
        assert evidence.verified is True
        assert evidence.requested_bytes == _QUOTA_BYTES
        assert 0 < evidence.enforced_bytes <= _QUOTA_BYTES
        project_id = int(evidence.source.rsplit(":", 1)[1])

        barrier = threading.Barrier(4)
        payload = b"z" * _CHUNK

        def writer(index: int) -> tuple[int, bool]:
            target = workspace / f"writer-{index}.bin"
            descriptor = os.open(target, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
            written = 0
            quota_rejected = False
            try:
                barrier.wait(timeout=10)
                while written < 8 * _QUOTA_BYTES:
                    offset = 0
                    while offset < len(payload):
                        try:
                            count = os.write(descriptor, payload[offset:])
                        except OSError as exc:
                            if exc.errno not in {errno.EDQUOT, errno.ENOSPC}:
                                raise
                            quota_rejected = True
                            return written, quota_rejected
                        if count <= 0:
                            raise OSError("write made no progress")
                        offset += count
                        written += count
                    os.fsync(descriptor)
                return written, quota_rejected
            finally:
                os.close(descriptor)

        with concurrent.futures.ThreadPoolExecutor(max_workers=4) as executor:
            results = list(executor.map(writer, range(4)))

        total_written = sum(item[0] for item in results)
        assert any(item[1] for item in results), (
            "concurrent writes did not receive EDQUOT/ENOSPC; aggregate quota "
            f"may not be enforced (total_written={total_written})"
        )
        assert total_written < 4 * 8 * _QUOTA_BYTES, (
            "writers reached their per-worker ceiling without exhausting quota"
        )
    finally:
        if project_id is not None and provider is not None:
            mountpoint = capability.mountpoint
            if capability.filesystem == "xfs":
                subprocess_args = [
                    "xfs_quota",
                    "-x",
                    "-c",
                    f"limit -p bhard=0 {project_id}",
                    str(mountpoint),
                ]
            else:
                subprocess_args = [
                    "setquota",
                    "-P",
                    str(project_id),
                    "0",
                    "0",
                    "0",
                    "0",
                    str(mountpoint),
                ]
            subprocess.run(
                subprocess_args,
                check=True,
                capture_output=True,
                text=True,
                timeout=30,
            )
        shutil.rmtree(workspace, ignore_errors=False)
        shutil.rmtree(registry_dir, ignore_errors=False)
