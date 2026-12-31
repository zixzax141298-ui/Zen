"""Thread-safe, explicit sandbox lifecycle state transitions."""

from __future__ import annotations

import re
from dataclasses import dataclass
from datetime import datetime, timezone
from threading import RLock

_SANDBOX_ID = re.compile(r"zen-[A-Za-z0-9_-]{1,58}\Z")
_TRANSITIONS = {
    "CREATED": frozenset({"STARTING", "FAILED"}),
    "STARTING": frozenset({"RUNNING", "STOPPING", "FAILED", "UNKNOWN"}),
    "RUNNING": frozenset({"STOPPING", "FAILED", "UNKNOWN"}),
    "STOPPING": frozenset({"STOPPED", "FAILED", "UNKNOWN"}),
    "STOPPED": frozenset({"RECOVERING"}),
    "FAILED": frozenset({"RECOVERING"}),
    "UNKNOWN": frozenset({"RECOVERING", "STOPPING"}),
    "RECOVERING": frozenset({"RUNNING", "STOPPING", "STOPPED", "FAILED", "UNKNOWN"}),
}


@dataclass(frozen=True, slots=True)
class SandboxLifecycle:
    sandbox_id: str
    state: str
    revision: int
    created_at: str
    updated_at: str
    detail: str = ""


class RuntimeManager:
    """Own lifecycle state; callers must supply independent runtime evidence."""

    def __init__(self) -> None:
        self._lock = RLock()
        self._items: dict[str, SandboxLifecycle] = {}

    @staticmethod
    def _validate_id(sandbox_id: str) -> None:
        if type(sandbox_id) is not str or not _SANDBOX_ID.fullmatch(sandbox_id):
            raise ValueError("invalid sandbox id")

    def create(self, sandbox_id: str) -> SandboxLifecycle:
        self._validate_id(sandbox_id)
        now = datetime.now(timezone.utc).isoformat()
        item = SandboxLifecycle(sandbox_id, "CREATED", 0, now, now)
        with self._lock:
            if sandbox_id in self._items:
                raise ValueError("sandbox already exists")
            self._items[sandbox_id] = item
        return item

    def get(self, sandbox_id: str) -> SandboxLifecycle | None:
        self._validate_id(sandbox_id)
        with self._lock:
            return self._items.get(sandbox_id)

    def transition(
        self,
        sandbox_id: str,
        new_state: str,
        *,
        expected_revision: int,
        detail: str = "",
    ) -> SandboxLifecycle:
        self._validate_id(sandbox_id)
        if new_state not in _TRANSITIONS:
            raise ValueError("unknown lifecycle state")
        if type(expected_revision) is not int or expected_revision < 0:
            raise ValueError("expected_revision must be a non-negative integer")
        if type(detail) is not str or len(detail) > 512 or "\x00" in detail:
            raise ValueError("invalid lifecycle detail")
        with self._lock:
            current = self._items.get(sandbox_id)
            if current is None:
                raise KeyError(sandbox_id)
            if current.revision != expected_revision:
                raise RuntimeError("stale lifecycle revision")
            if new_state not in _TRANSITIONS[current.state]:
                raise RuntimeError(
                    f"invalid lifecycle transition: {current.state} -> {new_state}"
                )
            updated = SandboxLifecycle(
                sandbox_id,
                new_state,
                current.revision + 1,
                current.created_at,
                datetime.now(timezone.utc).isoformat(),
                detail,
            )
            self._items[sandbox_id] = updated
            return updated

    def snapshot(self) -> tuple[SandboxLifecycle, ...]:
        with self._lock:
            return tuple(self._items[key] for key in sorted(self._items))
