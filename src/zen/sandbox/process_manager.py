"""Bounded process-group supervision primitives for sandbox helpers.

A process group is a useful cleanup boundary, but it is not a proof that
processes which deliberately escape the group have stopped. Production
workload-wide termination must additionally be tied to the delegated cgroup
or runsc container lifecycle and independently verified.
"""

from __future__ import annotations

import os
import signal
import subprocess
import time
from dataclasses import dataclass
from pathlib import Path
from threading import RLock
from typing import Mapping, Sequence


@dataclass(frozen=True, slots=True)
class ProcessHandle:
    pid: int
    process_group_id: int


@dataclass(frozen=True, slots=True)
class ProcessTermination:
    handle: ProcessHandle
    term_sent: bool
    kill_sent: bool
    leader_reaped: bool
    group_absent: bool

    @property
    def verified(self) -> bool:
        return self.leader_reaped and self.group_absent


class ProcessManager:
    """Spawn and terminate trusted supervisor helpers without a shell."""

    def __init__(self) -> None:
        self._lock = RLock()
        self._processes: dict[int, subprocess.Popen[bytes]] = {}

    def spawn(
        self,
        argv: Sequence[str],
        *,
        cwd: Path,
        environment: Mapping[str, str],
    ) -> ProcessHandle:
        if type(argv) not in (tuple, list) or not argv:
            raise ValueError("argv must be a non-empty sequence")
        if any(type(item) is not str or not item or "\x00" in item for item in argv):
            raise ValueError("argv contains an invalid argument")
        if not isinstance(cwd, Path):
            raise TypeError("cwd must be a Path")
        workdir = cwd.resolve(strict=True)
        if not workdir.is_dir():
            raise ValueError("cwd must be a directory")
        if not isinstance(environment, Mapping):
            raise TypeError("environment must be a mapping")
        env: dict[str, str] = {}
        for key, value in environment.items():
            if (
                type(key) is not str
                or not key
                or "=" in key
                or "\x00" in key
                or type(value) is not str
                or "\x00" in value
            ):
                raise ValueError("environment contains an invalid entry")
            env[key] = value
        proc = subprocess.Popen(
            list(argv),
            cwd=workdir,
            env=env,
            stdin=subprocess.DEVNULL,
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
            close_fds=True,
            start_new_session=True,
        )
        handle = ProcessHandle(proc.pid, proc.pid)
        with self._lock:
            self._processes[handle.pid] = proc
        return handle

    @staticmethod
    def _group_exists(pgid: int) -> bool:
        try:
            os.killpg(pgid, 0)
        except ProcessLookupError:
            return False
        except PermissionError:
            return True
        return True

    def terminate(
        self, handle: ProcessHandle, *, grace_seconds: float = 1.0
    ) -> ProcessTermination:
        if (
            type(handle) is not ProcessHandle
            or handle.pid <= 0
            or handle.process_group_id <= 0
        ):
            raise ValueError("invalid process handle")
        if type(grace_seconds) not in (int, float) or grace_seconds < 0:
            raise ValueError("grace_seconds must be non-negative")
        with self._lock:
            proc = self._processes.get(handle.pid)
        term_sent = False
        kill_sent = False
        try:
            os.killpg(handle.process_group_id, signal.SIGTERM)
            term_sent = True
        except ProcessLookupError:
            pass
        except OSError:
            pass
        deadline = time.monotonic() + float(grace_seconds)
        while time.monotonic() < deadline and self._group_exists(
            handle.process_group_id
        ):
            time.sleep(min(0.02, max(0.0, deadline - time.monotonic())))
        if self._group_exists(handle.process_group_id):
            try:
                os.killpg(handle.process_group_id, signal.SIGKILL)
                kill_sent = True
            except ProcessLookupError:
                pass
            except OSError:
                pass
        reaped = False
        if proc is not None:
            try:
                proc.wait(timeout=2.0)
                reaped = True
            except subprocess.TimeoutExpired:
                try:
                    proc.kill()
                    proc.wait(timeout=2.0)
                    reaped = True
                except (OSError, subprocess.TimeoutExpired):
                    reaped = False
        else:
            reaped = True
        absent = not self._group_exists(handle.process_group_id)
        if reaped and absent:
            with self._lock:
                self._processes.pop(handle.pid, None)
        return ProcessTermination(handle, term_sent, kill_sent, reaped, absent)
