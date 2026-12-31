"""Crash-recovery reconciliation for persisted sandbox lifecycle records."""

from __future__ import annotations

import json
import os
import re
import secrets
import stat
from dataclasses import dataclass
from pathlib import Path
from typing import Callable

from .runtime_manager import RuntimeManager, SandboxLifecycle

_ID = re.compile(r"zen-[A-Za-z0-9_-]{1,58}\Z")
_MAX_RECORD_BYTES = 8192


@dataclass(frozen=True, slots=True)
class RecoveryResult:
    sandbox_id: str
    observed_runtime_state: str
    lifecycle_state: str
    stop_attempted: bool
    stop_verified: bool
    detail: str


class RecoveryManager:
    """Persist minimal lifecycle metadata and reconcile it with runsc evidence.

    Recovery never assumes that a stale RUNNING record means a live workload.
    It asks an injected runtime observer, requests stop only for a confirmed
    live runtime, and requires a second observation before reporting STOPPED.
    """

    def __init__(
        self,
        state_root: Path,
        runtime_manager: RuntimeManager,
        state_probe: Callable[[str], str],
        stop_runtime: Callable[[str], bool],
    ) -> None:
        self.root = Path(state_root)
        if type(runtime_manager) is not RuntimeManager:
            raise TypeError("runtime_manager must be a RuntimeManager")
        if not callable(state_probe) or not callable(stop_runtime):
            raise TypeError("recovery callbacks must be callable")
        self.runtime_manager = runtime_manager
        self.state_probe = state_probe
        self.stop_runtime = stop_runtime

    def _record_path(self, sandbox_id: str) -> Path:
        if type(sandbox_id) is not str or not _ID.fullmatch(sandbox_id):
            raise ValueError("invalid sandbox id")
        root = self.root.resolve(strict=True)
        if not root.is_dir():
            raise ValueError("state root must be a directory")
        return root / f"{sandbox_id}.json"

    def persist(self, item: SandboxLifecycle) -> Path:
        if type(item) is not SandboxLifecycle:
            raise TypeError("item must be a SandboxLifecycle")
        target = self._record_path(item.sandbox_id)
        payload = json.dumps(
            {
                "sandbox_id": item.sandbox_id,
                "state": item.state,
                "revision": item.revision,
                "created_at": item.created_at,
                "updated_at": item.updated_at,
            },
            sort_keys=True,
            separators=(",", ":"),
        ).encode("utf-8")
        if len(payload) > _MAX_RECORD_BYTES:
            raise ValueError("recovery record exceeds size limit")
        temp = target.with_name(f".{target.name}.{secrets.token_hex(8)}.tmp")
        flags = os.O_WRONLY | os.O_CREAT | os.O_EXCL
        fd = os.open(temp, flags, 0o600)
        try:
            with os.fdopen(fd, "wb") as stream:
                stream.write(payload)
                stream.flush()
                os.fsync(stream.fileno())
            os.replace(temp, target)
            directory_fd = os.open(target.parent, os.O_RDONLY)
            try:
                os.fsync(directory_fd)
            finally:
                os.close(directory_fd)
        except Exception:
            try:
                temp.unlink()
            except OSError:
                pass
            raise
        return target

    @staticmethod
    def _load_record(path: Path) -> dict:
        flags = os.O_RDONLY | getattr(os, "O_NOFOLLOW", 0)
        try:
            descriptor = os.open(path, flags)
        except OSError as exc:
            raise RuntimeError("recovery record is unavailable") from exc
        try:
            metadata = os.fstat(descriptor)
            if not stat.S_ISREG(metadata.st_mode):
                raise RuntimeError("recovery record must be a regular file")
            if metadata.st_size > _MAX_RECORD_BYTES:
                raise RuntimeError("recovery record exceeds size limit")
            with os.fdopen(descriptor, "rb") as stream:
                descriptor = -1
                raw = stream.read(_MAX_RECORD_BYTES + 1)
        finally:
            if descriptor >= 0:
                os.close(descriptor)
        if len(raw) > _MAX_RECORD_BYTES:
            raise RuntimeError("recovery record exceeds size limit")

        def reject_duplicate_keys(pairs):
            result = {}
            for key, value in pairs:
                if key in result:
                    raise ValueError("duplicate recovery record key")
                result[key] = value
            return result

        try:
            record = json.loads(
                raw.decode("utf-8"), object_pairs_hook=reject_duplicate_keys
            )
        except (UnicodeDecodeError, ValueError) as exc:
            raise RuntimeError("recovery record is invalid") from exc
        if type(record) is not dict:
            raise RuntimeError("recovery record must be an object")
        expected_keys = {
            "sandbox_id",
            "state",
            "revision",
            "created_at",
            "updated_at",
        }
        if set(record) != expected_keys:
            raise RuntimeError("recovery record fields are invalid")
        if (
            type(record["sandbox_id"]) is not str
            or type(record["state"]) is not str
            or type(record["revision"]) is not int
            or record["revision"] < 0
            or type(record["created_at"]) is not str
            or len(record["created_at"]) > 64
            or type(record["updated_at"]) is not str
            or len(record["updated_at"]) > 64
        ):
            raise RuntimeError("recovery record values are invalid")
        return record

    def recover(self, sandbox_id: str) -> RecoveryResult:
        path = self._record_path(sandbox_id)
        record = self._load_record(path)
        allowed_states = {
            "CREATED",
            "STARTING",
            "RUNNING",
            "STOPPING",
            "STOPPED",
            "FAILED",
            "UNKNOWN",
            "RECOVERING",
        }
        if (
            record["sandbox_id"] != sandbox_id
            or record["state"] not in allowed_states
        ):
            raise RuntimeError("recovery record failed validation")

        try:
            observed = self.state_probe(sandbox_id)
        except Exception:
            observed = "unknown"
        if type(observed) is not str or observed not in {
            "running",
            "stopped",
            "absent",
            "unknown",
        }:
            observed = "unknown"

        attempted = False
        verified = observed in {"stopped", "absent"}
        detail = "runtime state observed"
        if observed == "running":
            attempted = True
            try:
                self.stop_runtime(sandbox_id)
            except Exception:
                detail = "stop request failed"
            try:
                observed = self.state_probe(sandbox_id)
            except Exception:
                observed = "unknown"
            verified = type(observed) is str and observed in {"stopped", "absent"}
            if not verified and type(observed) is not str:
                observed = "unknown"
            detail = "stop verified" if verified else "stop remains unverified"

        target_state = "STOPPED" if verified else "UNKNOWN"
        current = self.runtime_manager.get(sandbox_id)
        if current is None:
            current = self.runtime_manager.create(sandbox_id)

        if current.state != target_state:
            if current.state == "CREATED":
                current = self.runtime_manager.transition(
                    sandbox_id,
                    "FAILED",
                    expected_revision=current.revision,
                    detail="recovery found no trusted active lifecycle",
                )
            if current.state == "STOPPED":
                current = self.runtime_manager.transition(
                    sandbox_id,
                    "RECOVERING",
                    expected_revision=current.revision,
                    detail="runtime state conflicts with stopped record",
                )
            if current.state == "FAILED":
                current = self.runtime_manager.transition(
                    sandbox_id,
                    "RECOVERING",
                    expected_revision=current.revision,
                )
            if current.state in {"STARTING", "RUNNING", "STOPPING"}:
                current = self.runtime_manager.transition(
                    sandbox_id,
                    "UNKNOWN",
                    expected_revision=current.revision,
                    detail="recovery reconciliation in progress",
                )
            if current.state == "RECOVERING":
                current = self.runtime_manager.transition(
                    sandbox_id,
                    target_state,
                    expected_revision=current.revision,
                    detail=detail,
                )
            elif current.state == "UNKNOWN" and target_state == "STOPPED":
                current = self.runtime_manager.transition(
                    sandbox_id,
                    "RECOVERING",
                    expected_revision=current.revision,
                )
                current = self.runtime_manager.transition(
                    sandbox_id,
                    "STOPPING",
                    expected_revision=current.revision,
                )
                current = self.runtime_manager.transition(
                    sandbox_id,
                    "STOPPED",
                    expected_revision=current.revision,
                    detail=detail,
                )
            elif current.state == "UNKNOWN" and target_state == "UNKNOWN":
                current = self.runtime_manager.transition(
                    sandbox_id,
                    "RECOVERING",
                    expected_revision=current.revision,
                )
                current = self.runtime_manager.transition(
                    sandbox_id,
                    "UNKNOWN",
                    expected_revision=current.revision,
                    detail=detail,
                )
        self.persist(current)
        return RecoveryResult(
            sandbox_id, observed, current.state, attempted, verified, detail
        )
