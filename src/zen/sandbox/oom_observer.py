"""Read-only cgroup v2 / process observer for OOM assurance.

The observer records evidence. It cannot prevent a kernel OOM kill, it never
writes to a cgroup, and it never sends a signal. A value that could not be read
is ``None`` with a status explaining why; it is never reported as zero.

It is not wired into GVisorBackend: ZEN does not currently create or name the
workload cgroup, so the caller must supply the cgroup path.
"""

from __future__ import annotations

import hashlib
import json
import os
import platform
import re
import time
from dataclasses import dataclass, field
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Callable, Mapping

SCHEMA_VERSION = 1

MIN_INTERVAL_SECONDS = 0.01
MAX_INTERVAL_SECONDS = 5.0
DEFAULT_INTERVAL_SECONDS = 0.1
MAX_TIMEOUT_SECONDS = 600.0
DEFAULT_TIMEOUT_SECONDS = 60.0
MIN_EVIDENCE_BYTES = 16 * 1024
DEFAULT_EVIDENCE_BYTES = 4 * 1024 * 1024
MAX_EVIDENCE_BYTES = 64 * 1024 * 1024
_MAX_FILE_BYTES = 64 * 1024

MANDATORY_FILES = (
    "memory.current",
    "memory.max",
    "memory.events",
    "memory.stat",
    "cgroup.events",
    "pids.current",
    "pids.max",
)
OPTIONAL_FILES = (
    "memory.high",
    "memory.peak",
    "memory.events.local",
    "memory.swap.current",
    "memory.swap.max",
)
_KEYED_FILES = frozenset(
    {"memory.events", "memory.events.local", "memory.stat", "cgroup.events"}
)
_LIMIT_FILES = frozenset({"memory.max", "memory.high", "memory.swap.max", "pids.max"})
_MEMORY_STAT_KEYS = frozenset(
    {"anon", "file", "kernel", "shmem", "slab", "sock", "pgmajfault"}
)
ROLES = ("supervisor", "runsc", "sentry", "workload")

OOM_EVENT_OBSERVED = "OOM_EVENT_OBSERVED"
OOM_KILL_OBSERVED = "OOM_KILL_OBSERVED"
WORKLOAD_EXIT = "WORKLOAD_EXIT"
SENTRY_TERMINATION = "SENTRY_TERMINATION"
RUNSC_TERMINATION = "RUNSC_TERMINATION"
SUPERVISOR_TERMINATION = "SUPERVISOR_TERMINATION"
OBSERVER_FAILURE = "OBSERVER_FAILURE"
EVIDENCE_INCOMPLETE = "EVIDENCE_INCOMPLETE"
UNKNOWN_CAUSE = "UNKNOWN_CAUSE"

_CONTAINER_ID_RE = re.compile(r"[A-Za-z0-9_.-]{1,64}\Z")


def _utc_now() -> str:
    return datetime.now(timezone.utc).isoformat()


def _read_text(path: Path) -> tuple[str | None, str]:
    """Read a small kernel file read-only and report why it failed."""
    try:
        with open(path, "rb") as handle:
            data = handle.read(_MAX_FILE_BYTES + 1)
    except FileNotFoundError:
        return None, "missing"
    except PermissionError:
        return None, "permission_denied"
    except OSError as exc:
        return None, f"error:{type(exc).__name__}"
    if len(data) > _MAX_FILE_BYTES:
        return None, "too_large"
    try:
        return data.decode("ascii"), "ok"
    except UnicodeDecodeError:
        return None, "invalid"


def _non_negative(text: str) -> int | None:
    return int(text) if text.isascii() and text.isdigit() else None


def parse_value(name: str, text: str) -> Any:
    """Parse one cgroup v2 file. Raise ValueError on anything unexpected."""
    if name in _KEYED_FILES:
        result: dict[str, int] = {}
        for line in text.splitlines():
            parts = line.split()
            if len(parts) != 2 or _non_negative(parts[1]) is None:
                raise ValueError(f"invalid line in {name}")
            result[parts[0]] = int(parts[1])
        required = {
            "memory.events": ("oom", "oom_kill"),
            "memory.events.local": ("oom", "oom_kill"),
            "cgroup.events": ("populated",),
        }.get(name, ())
        if not result or any(key not in result for key in required):
            raise ValueError(f"required keys missing in {name}")
        if name == "memory.stat":
            return {k: v for k, v in result.items() if k in _MEMORY_STAT_KEYS}
        return result
    stripped = text.strip()
    if name in _LIMIT_FILES and stripped == "max":
        return "max"
    number = _non_negative(stripped)
    if number is None:
        raise ValueError(f"invalid number in {name}")
    return number


def read_cgroup(cgroup: Path) -> tuple[dict[str, Any], dict[str, str]]:
    """Return (values, statuses) for every known file of one cgroup."""
    values: dict[str, Any] = {}
    statuses: dict[str, str] = {}
    for name in MANDATORY_FILES + OPTIONAL_FILES:
        text, status = _read_text(cgroup / name)
        value = None
        if text is not None:
            try:
                value = parse_value(name, text)
            except ValueError:
                status = "invalid"
        values[name] = value
        statuses[name] = status
    return values, statuses


@dataclass(frozen=True)
class ProcessInfo:
    """One observation of a tracked process. ``state`` is never guessed."""

    pid: int
    state: str  # alive | zombie | gone | reused | unknown
    ppid: int | None = None
    start_ticks: int | None = None
    cgroup: str | None = None


def read_process(proc_root: Path, pid: int) -> ProcessInfo:
    base = proc_root / str(pid)
    text, status = _read_text(base / "stat")
    if text is None:
        # ESRCH surfaces as an OSError subclass when the task exits mid-read.
        gone = status in ("missing", "error:ProcessLookupError")
        return ProcessInfo(pid, "gone" if gone else "unknown")
    try:
        fields = text[text.rindex(")") + 2 :].split()
        state, ppid, start = fields[0], int(fields[1]), int(fields[19])
    except (ValueError, IndexError):
        return ProcessInfo(pid, "unknown")
    membership = None
    cgroup_text, _ = _read_text(base / "cgroup")
    for line in (cgroup_text or "").splitlines():
        if line.startswith("0::"):
            membership = line[3:]
    return ProcessInfo(
        pid,
        "zombie" if state in ("Z", "X") else "alive",
        ppid,
        start,
        membership,
    )


def read_host(proc_root: Path) -> dict[str, int | None]:
    """Host-wide context. ``oom_kill_total`` also counts cgroup OOM kills."""
    result: dict[str, int | None] = {
        "mem_available_bytes": None,
        "oom_kill_total": None,
    }
    for name, key, target, scale in (
        ("meminfo", "MemAvailable:", "mem_available_bytes", 1024),
        ("vmstat", "oom_kill", "oom_kill_total", 1),
    ):
        text, _ = _read_text(proc_root / name)
        for line in (text or "").splitlines():
            parts = line.split()
            if (
                len(parts) >= 2
                and parts[0] == key
                and _non_negative(parts[1]) is not None
            ):
                result[target] = int(parts[1]) * scale
    return result


@dataclass(frozen=True)
class ObserverConfig:
    container_id: str
    cgroup_path: Path
    cgroup_root: Path = Path("/sys/fs/cgroup")
    proc_root: Path = Path("/proc")
    # A dedicated ancestor survives removal of the workload cgroup and, on a
    # default cgroup v2 mount, its memory.events includes descendant events.
    parent_cgroup: Path | None = None
    interval_seconds: float = DEFAULT_INTERVAL_SECONDS
    timeout_seconds: float = DEFAULT_TIMEOUT_SECONDS
    max_evidence_bytes: int = DEFAULT_EVIDENCE_BYTES

    def __post_init__(self) -> None:
        if not _CONTAINER_ID_RE.match(self.container_id):
            raise ValueError("invalid container_id")
        if not MIN_INTERVAL_SECONDS <= self.interval_seconds <= MAX_INTERVAL_SECONDS:
            raise ValueError("interval_seconds out of bounds")
        if not 0 < self.timeout_seconds <= MAX_TIMEOUT_SECONDS:
            raise ValueError("timeout_seconds out of bounds")
        if not MIN_EVIDENCE_BYTES <= self.max_evidence_bytes <= MAX_EVIDENCE_BYTES:
            raise ValueError("max_evidence_bytes out of bounds")
        if self.parent_cgroup is not None and (
            self.parent_cgroup not in self.cgroup_path.parents
            or self.cgroup_root not in self.parent_cgroup.parents
        ):
            raise ValueError(
                "parent_cgroup must be an ancestor of cgroup_path below cgroup_root"
            )


class EvidenceWriter:
    """Append bounded JSONL to a new file; never overwrite existing evidence."""

    # Room kept so the closing summary always fits.
    _RESERVE = 8 * 1024

    def __init__(self, path: Path, max_bytes: int):
        flags = os.O_WRONLY | os.O_CREAT | os.O_EXCL
        self._handle = os.fdopen(os.open(path, flags, 0o600), "wb")
        self._limit = max_bytes
        self._written = 0
        self.truncated = False

    def write(self, record: Mapping[str, object], *, final: bool = False) -> bool:
        line = (
            json.dumps(record, sort_keys=True, separators=(",", ":")) + "\n"
        ).encode()
        limit = self._limit if final else self._limit - self._RESERVE
        if self._written + len(line) > limit:
            self.truncated = True
            return False
        self._handle.write(line)
        self._handle.flush()
        self._written += len(line)
        return True

    def close(self) -> None:
        self._handle.close()


@dataclass
class _Counter:
    """Baseline and highest value of one monotonically increasing counter."""

    baseline: int | None = None
    highest: int | None = None
    regressed: bool = False
    baseline_before_run: bool = False

    def update(self, value: int, *, before_run: bool) -> None:
        if self.baseline is None:
            self.baseline = self.highest = value
            self.baseline_before_run = before_run
        elif self.highest is not None and value < self.highest:
            self.regressed = True
        else:
            self.highest = value

    @property
    def delta(self) -> int | None:
        if self.baseline is None or self.highest is None or self.regressed:
            return None
        return self.highest - self.baseline


@dataclass
class Summary:
    """Aggregated observations. ``None`` means unknown, not false or zero."""

    container_id: str
    samples: int = 0
    stop_reason: str = "not_stopped"
    oom_delta: int | None = None
    oom_kill_delta: int | None = None
    oom_event_observed: bool | None = None
    oom_kill_observed: bool | None = None
    memory_max: object = None
    memory_peak_observed: int | None = None
    populated_zero_observed: bool = False
    cgroup_disappeared: bool = False
    processes: dict[str, str] = field(default_factory=dict)
    process_times: dict[str, dict[str, str]] = field(default_factory=dict)
    terminated_roles: list[str] = field(default_factory=list)
    exit_codes: dict[str, int] = field(default_factory=dict)
    supervisor_outside_workload: bool | None = None
    observer_errors: list[str] = field(default_factory=list)
    truncated: bool = False
    incomplete_reasons: list[str] = field(default_factory=list)
    classification: list[str] = field(default_factory=list)
    failure_domain: str = "unknown"

    @property
    def complete(self) -> bool:
        return not self.incomplete_reasons

    def to_record(self) -> dict[str, object]:
        record = dict(vars(self))
        record["evidence_complete"] = self.complete
        return record


class OOMObserver:
    """Sample one workload cgroup and its processes with bounded polling.

    Take the first sample before the workload starts: counter deltas are
    relative to it. ``run`` is synchronous; a supervisor that needs to launch
    the workload meanwhile calls it from its own thread.
    """

    def __init__(
        self,
        config: ObserverConfig,
        writer: EvidenceWriter | None = None,
        *,
        clock: Callable[[], float] = time.monotonic,
        sleep: Callable[[float], None] = time.sleep,
        now: Callable[[], str] = _utc_now,
    ):
        self.config = config
        self._writer = writer
        self._clock = clock
        self._sleep = sleep
        self._now = now
        self._pids: dict[str, int] = {}
        self._start_ticks: dict[str, int] = {}
        # (source, counter name) -> counter; source is "workload" or "parent".
        self._counters: dict[tuple[str, str], _Counter] = {}
        self._summary = Summary(container_id=config.container_id)
        self._mandatory_failures: set[str] = set()
        self._cgroup_seen = False
        self._last_events_fresh = False
        self._parent_events_fresh = False
        # Absence of OOM needs a workload that ran and was then seen stopped.
        self._seen_populated = False
        self._stopped_after_run = False

    def _workload_ran(self) -> bool:
        summary = self._summary
        return (
            self._seen_populated
            or "workload" in summary.terminated_roles
            or "workload" in summary.exit_codes
        )

    def track(self, role: str, pid: int) -> None:
        if role not in ROLES or type(pid) is not int or pid <= 0:
            raise ValueError("unknown role or invalid pid")
        self._pids[role] = pid
        self._start_ticks.pop(role, None)

    def record_exit(self, role: str, returncode: int) -> None:
        """Record an exit status collected by whoever reaped the process."""
        if role not in ROLES or type(returncode) is not int:
            raise ValueError("unknown role or invalid returncode")
        self._summary.exit_codes[role] = returncode

    def _workload_membership(self) -> str | None:
        try:
            relative = self.config.cgroup_path.relative_to(self.config.cgroup_root)
        except ValueError:
            return None
        return "/" + relative.as_posix()

    def _observe_processes(self) -> dict[str, dict[str, object]]:
        observed: dict[str, dict[str, object]] = {}
        workload = self._workload_membership()
        for role, pid in self._pids.items():
            info = read_process(self.config.proc_root, pid)
            state = info.state
            if info.start_ticks is not None:
                first = self._start_ticks.setdefault(role, info.start_ticks)
                if info.start_ticks != first:
                    state = "reused"
            self._summary.processes[role] = state
            times = self._summary.process_times.setdefault(role, {})
            if state == "alive":
                times.setdefault("first_seen", self._now())
            elif state in ("gone", "zombie", "reused"):
                times.setdefault("termination_seen", self._now())
            if state in ("gone", "zombie", "reused"):
                # A workload PID first observed after termination does not prove
                # that the workload ran. Require a prior live observation;
                # record_exit("workload", ...) is the explicit alternative.
                workload_termination_observed = (
                    role != "workload" or "first_seen" in times
                )
                if (
                    workload_termination_observed
                    and role not in self._summary.terminated_roles
                ):
                    self._summary.terminated_roles.append(role)
            elif role == "supervisor" and info.cgroup and workload:
                inside = info.cgroup == workload or info.cgroup.startswith(
                    workload.rstrip("/") + "/"
                )
                # Once seen inside, never upgrade back to outside.
                if self._summary.supervisor_outside_workload is not False:
                    self._summary.supervisor_outside_workload = not inside
            observed[role] = {
                "pid": pid,
                "ppid": info.ppid,
                "state": state,
                "cgroup": info.cgroup,
            }
        return observed

    def _count(
        self, source: str, events: Mapping[str, int], *, before_run: bool
    ) -> None:
        for name in ("oom", "oom_kill"):
            counter = self._counters.setdefault((source, name), _Counter())
            counter.update(events[name], before_run=before_run)

    def sample(self) -> dict[str, object]:
        """Take one sample. Errors are recorded, never raised."""
        summary = self._summary
        record: dict[str, object] = {
            "record": "sample",
            "timestamp": self._now(),
            "container_id": self.config.container_id,
            "cgroup_path": str(self.config.cgroup_path),
        }
        try:
            values, statuses = read_cgroup(self.config.cgroup_path)
            gone = not self.config.cgroup_path.is_dir()
            record.update(metrics=values, file_status=statuses)

            cgroup_events = values["cgroup.events"]
            populated = None if cgroup_events is None else cgroup_events["populated"]
            if populated == 1:
                self._seen_populated = True
            ran = self._workload_ran()
            before_run = populated == 0 and not ran

            events = values["memory.events"]
            self._last_events_fresh = events is not None
            if events is not None:
                self._count("workload", events, before_run=before_run)
            if self.config.parent_cgroup is not None:
                text, status = _read_text(self.config.parent_cgroup / "memory.events")
                parent = None
                if text is not None:
                    try:
                        parent = parse_value("memory.events", text)
                    except ValueError:
                        status = "invalid"
                record.update(parent_events=parent, parent_events_status=status)
                # Keep the earlier baseline when one read fails.
                self._parent_events_fresh = parent is not None
                if parent is not None:
                    self._count("parent", parent, before_run=before_run)

            if gone:
                if self._cgroup_seen:
                    summary.cgroup_disappeared = True
                else:
                    self._mandatory_failures.add("cgroup:never_seen")
            else:
                self._cgroup_seen = True
                for name in MANDATORY_FILES:
                    if statuses[name] != "ok":
                        self._mandatory_failures.add(f"{name}:{statuses[name]}")

            if values["memory.max"] is not None:
                summary.memory_max = values["memory.max"]
            for name in ("memory.current", "memory.peak"):
                value = values[name]
                if value is not None:
                    summary.memory_peak_observed = max(
                        value, summary.memory_peak_observed or 0
                    )
            if populated is not None:
                summary.populated_zero_observed = ran and populated == 0
            # A removed cgroup cannot still be populated.
            self._stopped_after_run = ran and (
                populated == 0 or (gone and self._cgroup_seen)
            )

            record["processes"] = self._observe_processes()
            record["host"] = read_host(self.config.proc_root)
            record["observer_status"] = "cgroup_gone" if gone else "ok"
        except Exception as exc:
            summary.observer_errors.append(type(exc).__name__)
            del summary.observer_errors[:-8]
            self._last_events_fresh = False
            self._parent_events_fresh = False
            self._stopped_after_run = False
            record["observer_status"] = f"error:{type(exc).__name__}"

        summary.samples += 1
        self._classify()
        record.update(
            oom_counters={
                f"{source}.{name}": {
                    "baseline": counter.baseline,
                    "highest": counter.highest,
                }
                for (source, name), counter in self._counters.items()
            },
            classification=list(summary.classification),
            evidence_complete=summary.complete,
        )
        self._write(record)
        return record

    def _write(self, record: Mapping[str, object], *, final: bool = False) -> None:
        if self._writer is None:
            return
        try:
            self._writer.write(record, final=final)
            self._summary.truncated = self._writer.truncated
        except Exception as exc:
            self._summary.observer_errors.append(f"write:{type(exc).__name__}")

    def _delta(self, name: str) -> tuple[int | None, bool]:
        """Return (delta, conclusive_for_absence) for a counter.

        A positive delta from either source proves the event. Absence needs a
        workload that ran and was then seen stopped, a counter still readable
        at that point, and a counter that covers the whole run: either it is
        still zero, or its baseline was taken before the workload was seen.
        """
        workload = self._counters.get(("workload", name))
        parent = self._counters.get(("parent", name))
        deltas = [
            counter.delta
            for counter in (workload, parent)
            if counter is not None and counter.delta is not None
        ]

        def proves_absence(counter: _Counter | None, fresh: bool) -> bool:
            if counter is None or counter.delta is None or not fresh:
                return False
            return counter.highest == 0 or (
                counter.baseline_before_run and self._seen_populated
            )

        conclusive = self._stopped_after_run and (
            proves_absence(workload, self._last_events_fresh)
            or proves_absence(parent, self._parent_events_fresh)
        )
        return (max(deltas) if deltas else None), conclusive

    def _classify(self) -> None:
        summary = self._summary
        reasons: list[str] = sorted(self._mandatory_failures)

        results: dict[str, bool | None] = {}
        for name, attribute in (("oom", "oom"), ("oom_kill", "oom_kill")):
            delta, conclusive = self._delta(name)
            setattr(summary, f"{attribute}_delta", delta)
            if delta is not None and delta > 0:
                results[name] = True
            else:
                results[name] = False if delta == 0 and conclusive else None
        summary.oom_event_observed = results["oom"]
        summary.oom_kill_observed = results["oom_kill"]

        if summary.oom_kill_observed is None:
            reasons.append("oom_counters_inconclusive")
        if any(counter.regressed for counter in self._counters.values()):
            reasons.append("oom_counter_regressed")
        if summary.observer_errors:
            reasons.append("observer_error")
        if summary.truncated:
            reasons.append("evidence_truncated")
        if summary.stop_reason == "timeout":
            reasons.append("observer_timeout")
        if "unknown" in summary.processes.values():
            reasons.append("process_state_unknown")

        found: list[str] = []
        if summary.oom_event_observed:
            found.append(OOM_EVENT_OBSERVED)
        if summary.oom_kill_observed:
            found.append(OOM_KILL_OBSERVED)
        if "workload" in summary.exit_codes or "workload" in summary.terminated_roles:
            found.append(WORKLOAD_EXIT)
        for role, label in (
            ("sentry", SENTRY_TERMINATION),
            ("runsc", RUNSC_TERMINATION),
            ("supervisor", SUPERVISOR_TERMINATION),
        ):
            if role in summary.terminated_roles or summary.exit_codes.get(role, 0) != 0:
                found.append(label)
        if summary.observer_errors or summary.stop_reason == "timeout":
            found.append(OBSERVER_FAILURE)
        if reasons:
            found.append(EVIDENCE_INCOMPLETE)

        runsc_exit = summary.exit_codes.get("runsc")
        clean_runtime_exit = runsc_exit == 0
        abnormal = (
            any(code != 0 for code in summary.exit_codes.values())
            or SUPERVISOR_TERMINATION in found
            or (
                not clean_runtime_exit
                and (SENTRY_TERMINATION in found or RUNSC_TERMINATION in found)
            )
        )
        # An exit status such as 137 says how a process ended, not why.
        if abnormal and not summary.oom_kill_observed:
            found.append(UNKNOWN_CAUSE)

        summary.incomplete_reasons = reasons
        summary.classification = found
        killed = runsc_exit is not None and (runsc_exit < 0 or runsc_exit == 137)
        runtime_lost = (
            SENTRY_TERMINATION in found or RUNSC_TERMINATION in found
        ) and not clean_runtime_exit
        if SUPERVISOR_TERMINATION in found:
            summary.failure_domain = "host"
        elif runtime_lost and (killed or summary.oom_kill_observed):
            summary.failure_domain = "runtime"
        elif summary.exit_codes.get("workload", 0) != 0:
            summary.failure_domain = "workload"
        elif clean_runtime_exit and summary.oom_kill_observed is False:
            summary.failure_domain = "none"
        else:
            summary.failure_domain = "unknown"

    def run(self, should_stop: Callable[[], bool] = lambda: False) -> Summary:
        """Poll until ``should_stop``, cgroup removal, or the timeout."""
        deadline = self._clock() + self.config.timeout_seconds
        while True:
            # Evaluate first so that one sample always follows the stop signal.
            try:
                stopping = bool(should_stop())
            except Exception as exc:
                self._summary.observer_errors.append(type(exc).__name__)
                stopping = True
            self.sample()
            if stopping:
                return self.finish("requested")
            if self._summary.cgroup_disappeared:
                return self.finish("cgroup_disappeared")
            if self._clock() >= deadline:
                return self.finish("timeout")
            self._sleep(self.config.interval_seconds)

    def finish(self, stop_reason: str = "requested") -> Summary:
        """Close the observation and write the summary record."""
        summary = self._summary
        summary.stop_reason = stop_reason
        if not summary.samples:
            self._mandatory_failures.add("samples:none")
        self._classify()
        self._write(
            {"record": "summary", "timestamp": self._now(), **summary.to_record()},
            final=True,
        )
        return summary


def build_metadata(
    config: ObserverConfig,
    *,
    commit_sha: str | None,
    runsc_version: str | None,
    test_environment: str,
    resource_limits: Mapping[str, int],
    now: Callable[[], str] = _utc_now,
) -> dict[str, object]:
    """Build the metadata record. No environment variables are collected."""
    if any(type(v) is not int for v in resource_limits.values()):
        raise ValueError("resource_limits values must be integers")
    v2 = (config.cgroup_root / "cgroup.controllers").is_file()
    return {
        "record": "metadata",
        "schema_version": SCHEMA_VERSION,
        "timestamp": now(),
        "container_id": config.container_id,
        "cgroup_path": str(config.cgroup_path),
        "commit_sha": commit_sha,
        "kernel_version": platform.release(),
        "runsc_version": runsc_version,
        "cgroup_version": 2 if v2 else None,
        "test_environment": test_environment[:128],
        "resource_limits": dict(resource_limits),
        "observer_interval_seconds": config.interval_seconds,
        "observer_timeout_seconds": config.timeout_seconds,
    }


def _sha256(path: Path) -> str:
    digest = hashlib.sha256()
    with open(path, "rb") as handle:
        for block in iter(lambda: handle.read(65536), b""):
            digest.update(block)
    return digest.hexdigest()


def write_manifest(directory: Path, names: list[str]) -> Path:
    """Write SHA256SUMS (``sha256sum -c`` compatible) for files in directory."""
    if not names or any(Path(name).name != name for name in names):
        raise ValueError("manifest entries must be plain file names")
    manifest = directory / "SHA256SUMS"
    with open(manifest, "x", encoding="utf-8") as handle:
        for name in sorted(names):
            handle.write(f"{_sha256(directory / name)}  {name}\n")
    return manifest


def verify_manifest(manifest: Path) -> bool:
    """True only if the manifest is non-empty and every entry matches."""
    try:
        lines = manifest.read_text(encoding="utf-8").splitlines()
        for line in lines:
            digest, name = line.split("  ", 1)
            if Path(name).name != name or _sha256(manifest.parent / name) != digest:
                return False
    except (OSError, ValueError):
        return False
    return bool(lines)


@dataclass(frozen=True)
class CleanupFacts:
    """CP-2 results supplied by the supervisor. ``None`` means not established."""

    stop_verified: bool | None = None
    container_absent_verified: bool | None = None
    state_dir_removed: bool | None = None


def assess(
    summary: Summary,
    *,
    expected_memory_max: int | None,
    cleanup: CleanupFacts,
    victims: tuple[str, ...] = (),
    host_healthy: bool | None = None,
    checksum_valid: bool | None = None,
) -> tuple[str, dict[str, str]]:
    """Evaluate the OOM remediation acceptance criteria.

    ``victims`` are roles named by independent kernel evidence. Overall PASS
    requires every criterion to PASS; a missing fact is UNKNOWN.
    """

    def judge(value: bool | None) -> str:
        if value is None:
            return "UNKNOWN"
        return "PASS" if value else "FAIL"

    limit = None
    if expected_memory_max is not None and summary.memory_max is not None:
        limit = summary.memory_max == expected_memory_max
    supervisor_alive = None
    supervisor_state = summary.processes.get("supervisor")
    if supervisor_state in ("gone", "zombie", "reused"):
        supervisor_alive = False
    elif supervisor_state == "alive":
        outside = summary.supervisor_outside_workload
        supervisor_alive = None if outside is None else outside

    cleanup_facts = (
        cleanup.stop_verified,
        cleanup.container_absent_verified,
        cleanup.state_dir_removed,
    )
    criteria = {
        "memory_limit_effective": judge(limit),
        "oom_counters_available": judge(
            True if summary.oom_kill_delta is not None else None
        ),
        "oom_counter_change": judge(summary.oom_kill_observed),
        "victim_identified": judge(True if victims else None),
        "supervisor_alive_outside_workload": judge(supervisor_alive),
        "workload_status_identified": judge(
            True
            if "workload" in summary.exit_codes or "runsc" in summary.exit_codes
            else None
        ),
        # One known failure is a FAIL even when other facts are missing.
        "cleanup_cp2": judge(
            False if False in cleanup_facts else None if None in cleanup_facts else True
        ),
        "cgroup_unpopulated": judge(True if summary.populated_zero_observed else None),
        "container_absent": judge(cleanup.container_absent_verified),
        "host_healthy": judge(host_healthy),
        "evidence_complete_and_checksummed": judge(
            False
            if checksum_valid is False
            else None
            if checksum_valid is None or not summary.complete
            else True
        ),
    }
    if "FAIL" in criteria.values():
        overall = "FAIL"
    elif all(value == "PASS" for value in criteria.values()):
        overall = "PASS"
    else:
        overall = "UNKNOWN"
    return overall, criteria
