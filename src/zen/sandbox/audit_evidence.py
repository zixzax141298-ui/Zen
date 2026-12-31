"""Append-only hash-chained execution evidence journal.

The hash chain detects modification/reordering relative to a trusted checkpoint.
It does not provide signer authenticity or protect against a privileged host
rewriting the entire journal; production needs remote anchoring or signatures.
"""

from __future__ import annotations

import fcntl
import hashlib
import json
import os
import stat
import time
import uuid
from dataclasses import dataclass
from pathlib import Path
from typing import Any

_ZERO_HASH = "0" * 64
_FORBIDDEN_KEYS = (
    "secret",
    "token",
    "password",
    "credential",
    "private_key",
    "api_key",
)


class AuditEvidenceError(RuntimeError):
    """Audit evidence could not be safely written or verified."""


def _canonical(value: Any) -> bytes:
    try:
        return json.dumps(
            value,
            sort_keys=True,
            separators=(",", ":"),
            ensure_ascii=False,
            allow_nan=False,
        ).encode("utf-8")
    except (TypeError, ValueError, UnicodeEncodeError):
        raise ValueError("audit payload must be finite JSON data") from None


def _reject_duplicates(pairs: list[tuple[str, Any]]) -> dict[str, Any]:
    result: dict[str, Any] = {}
    for key, value in pairs:
        if key in result:
            raise ValueError("duplicate audit JSON key")
        result[key] = value
    return result


@dataclass(frozen=True, slots=True)
class AuditVerification:
    valid: bool
    event_count: int
    head_hash: str
    error: str = ""


class AuditEvidenceJournal:
    """Serialize writes under flock and fsync each appended event."""

    def __init__(self, path: str | Path, *, max_bytes: int = 64 * 1024 * 1024):
        if type(max_bytes) is not int or max_bytes <= 0:
            raise ValueError("max_bytes must be a positive integer")
        self.path = Path(path)
        self.path.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
        self.max_bytes = max_bytes

    @staticmethod
    def _validate_event(
        event_type: str, actor: str, execution_id: str, attributes: dict[str, Any]
    ) -> None:
        for name, value in (
            ("event_type", event_type),
            ("actor", actor),
            ("execution_id", execution_id),
        ):
            if type(value) is not str or not value or len(value) > 256:
                raise ValueError(f"{name} must be a non-empty bounded string")
        if type(attributes) is not dict:
            raise ValueError("attributes must be a dictionary")
        encoded = _canonical(attributes)
        if len(encoded) > 16 * 1024:
            raise ValueError("audit attributes exceed the size limit")
        pending = [attributes]
        while pending:
            current = pending.pop()
            if isinstance(current, dict):
                for key, value in current.items():
                    if type(key) is not str:
                        raise ValueError("audit attribute keys must be strings")
                    normalized = key.lower()
                    if any(marker in normalized for marker in _FORBIDDEN_KEYS):
                        raise ValueError("sensitive audit attribute key is forbidden")
                    if isinstance(value, (dict, list)):
                        pending.append(value)
            elif isinstance(current, list):
                pending.extend(current)

    def _open(self) -> int:
        flags = os.O_RDWR | os.O_CREAT
        if hasattr(os, "O_NOFOLLOW"):
            flags |= os.O_NOFOLLOW
        descriptor = os.open(self.path, flags, 0o600)
        info = os.fstat(descriptor)
        if not stat.S_ISREG(info.st_mode):
            os.close(descriptor)
            raise AuditEvidenceError("audit journal must be a regular file")
        return descriptor

    @staticmethod
    def _verify_bytes(raw: bytes) -> AuditVerification:
        previous = _ZERO_HASH
        count = 0
        try:
            for line in raw.splitlines():
                if not line:
                    raise ValueError("empty audit record")
                envelope = json.loads(line, object_pairs_hook=_reject_duplicates)
                if type(envelope) is not dict or set(envelope) != {"record", "hash"}:
                    raise ValueError("invalid audit envelope")
                record = envelope["record"]
                if type(record) is not dict or set(record) != {
                    "sequence",
                    "event_id",
                    "timestamp_ns",
                    "event_type",
                    "actor",
                    "execution_id",
                    "attributes",
                    "previous_hash",
                }:
                    raise ValueError("invalid audit record schema")
                if (
                    record["sequence"] != count + 1
                    or record["previous_hash"] != previous
                ):
                    raise ValueError("audit sequence or previous hash mismatch")
                expected = hashlib.sha256(
                    previous.encode() + _canonical(record)
                ).hexdigest()
                if envelope["hash"] != expected:
                    raise ValueError("audit record hash mismatch")
                previous = expected
                count += 1
        except (ValueError, TypeError, KeyError, json.JSONDecodeError) as exc:
            return AuditVerification(False, count, previous, str(exc))
        return AuditVerification(True, count, previous)

    def append(
        self,
        event_type: str,
        *,
        actor: str,
        execution_id: str,
        attributes: dict[str, Any] | None = None,
    ) -> str:
        data = {} if attributes is None else attributes
        self._validate_event(event_type, actor, execution_id, data)
        descriptor = self._open()
        try:
            fcntl.flock(descriptor, fcntl.LOCK_EX)
            os.lseek(descriptor, 0, os.SEEK_SET)
            existing = b""
            while True:
                chunk = os.read(descriptor, 65536)
                if not chunk:
                    break
                existing += chunk
                if len(existing) > self.max_bytes:
                    raise AuditEvidenceError(
                        "audit journal exceeds configured size limit"
                    )
            verification = self._verify_bytes(existing)
            if not verification.valid:
                raise AuditEvidenceError(
                    "existing audit journal failed integrity verification"
                )
            record = {
                "sequence": verification.event_count + 1,
                "event_id": str(uuid.uuid4()),
                "timestamp_ns": time.time_ns(),
                "event_type": event_type,
                "actor": actor,
                "execution_id": execution_id,
                "attributes": data,
                "previous_hash": verification.head_hash,
            }
            digest = hashlib.sha256(
                verification.head_hash.encode() + _canonical(record)
            ).hexdigest()
            line = _canonical({"record": record, "hash": digest}) + b"\n"
            if len(existing) + len(line) > self.max_bytes:
                raise AuditEvidenceError("audit journal exceeds configured size limit")
            os.lseek(descriptor, 0, os.SEEK_END)
            written = os.write(descriptor, line)
            if written != len(line):
                raise AuditEvidenceError("audit journal append was incomplete")
            os.fsync(descriptor)
            return digest
        except OSError as exc:
            raise AuditEvidenceError("audit journal operation failed") from exc
        finally:
            fcntl.flock(descriptor, fcntl.LOCK_UN)
            os.close(descriptor)

    def verify(self) -> AuditVerification:
        descriptor = self._open()
        try:
            fcntl.flock(descriptor, fcntl.LOCK_SH)
            chunks = []
            total = 0
            while True:
                chunk = os.read(descriptor, 65536)
                if not chunk:
                    break
                total += len(chunk)
                if total > self.max_bytes:
                    return AuditVerification(
                        False, 0, _ZERO_HASH, "journal size limit exceeded"
                    )
                chunks.append(chunk)
            return self._verify_bytes(b"".join(chunks))
        except OSError as exc:
            raise AuditEvidenceError("audit journal verification failed") from exc
        finally:
            fcntl.flock(descriptor, fcntl.LOCK_UN)
            os.close(descriptor)
