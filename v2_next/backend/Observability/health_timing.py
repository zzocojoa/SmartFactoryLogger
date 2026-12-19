"""Opt-in loopback health checkpoints; wall time, not CPU or network time."""
from contextlib import contextmanager
from contextvars import ContextVar
from dataclasses import dataclass, field
import ipaddress
import json
import os
import re
import threading
import time

from starlette.requests import Request
from backend.Observability.health_detail import HealthDetail, PROBE_HEADER as DETAIL_PROBE_HEADER
from backend.Observability.health_clock import capture_health_clock


PROBE_HEADER = "X-SFL-Health-Probe"
TIMING_HEADER = "X-SFL-Health-Timing"
ENTRY_PROBE_HEADER = "X-SFL-Health-Entry-Probe"
ENTRY_TIMING_HEADER = "X-SFL-Health-Entry-Timing"


@dataclass
class HealthEntryTiming:
    probe_id: str
    tid: int = field(default_factory=threading.get_native_id)
    points: dict[str, tuple[int, int]] = field(default_factory=dict)

    def mark(self, name: str, wall_ns: int | None = None) -> None:
        if threading.get_native_id() == self.tid:
            self.points[name] = (
                time.perf_counter_ns() if wall_ns is None else wall_ns,
                time.thread_time_ns(),
            )

    def header(self) -> str | None:
        if tuple(self.points) != ("middleware_enter", "dispatch", "route_enter"):
            return None
        return json.dumps({
            "v": 1, "probe_id": self.probe_id, "pid": os.getpid(),
            "tid": self.tid, "points": self.points,
        }, separators=(",", ":"), ensure_ascii=True)


@dataclass
class HealthTiming:
    probe_id: str
    pid: int = field(default_factory=os.getpid)
    loop_tid: int = field(default_factory=threading.get_native_id)
    worker_tid: int = 0
    checkpoints: dict[str, int] = field(default_factory=dict)
    native: dict[str, dict] = field(default_factory=dict)
    entry: HealthEntryTiming | None = None
    detail: HealthDetail | None = None
    plc_lock_waits_ns: dict[str, int] = field(default_factory=dict)

    def mark(self, name: str) -> None:
        self.checkpoints[name] = time.perf_counter_ns()

    def header(self) -> str:
        # All names are fixed by the health route; only a validated hex ID is echoed.
        return json.dumps({
            "v": 2, "probe_id": self.probe_id, "pid": self.pid,
            "loop_tid": self.loop_tid, "worker_tid": self.worker_tid,
            "clock": "perf_counter_ns", "checkpoints": self.checkpoints,
            "native": self.native,
            "plc_lock_waits_ns": self.plc_lock_waits_ns,
        }, separators=(",", ":"), ensure_ascii=True)


_plc_waits = ContextVar("health_plc_waits", default=None)


@contextmanager
def capture_plc_health_waits(timing: HealthTiming):
    token = _plc_waits.set(timing.plc_lock_waits_ns)
    try:
        yield
    finally:
        _plc_waits.reset(token)


def start_plc_health_wait() -> int | None:
    return time.perf_counter_ns() if _plc_waits.get() is not None else None


def finish_plc_health_wait(name: str, started: int | None) -> None:
    if started is not None:
        _plc_waits.get()[name] = time.perf_counter_ns() - started


def _local_health_probe_id(request: Request) -> str | None:
    values = request.headers.getlist(PROBE_HEADER)
    if len(values) != 1 or re.fullmatch(r"[0-9a-f]{32}", values[0]) is None:
        return None
    # This is a diagnostic filter, not a substitute for the app's access controls.
    if request.client is None or "origin" in request.headers or "referer" in request.headers:
        return None
    try:
        if not ipaddress.ip_address(request.client.host).is_loopback:
            return None
    except ValueError:
        return None
    return values[0]


def start_health_entry_timing(request: Request) -> HealthEntryTiming | None:
    if request.method != "GET" or request.headers.getlist(ENTRY_PROBE_HEADER) != ["1"]:
        return None
    probe = _local_health_probe_id(request)
    if probe is None:
        return None
    timing = HealthEntryTiming(probe)
    timing.mark("middleware_enter")
    request.state.health_entry_timing = timing
    return timing


def start_health_timing(request: Request) -> HealthTiming | None:
    probe = _local_health_probe_id(request)
    if probe is None:
        return None
    entry = getattr(request.state, "health_entry_timing", None)
    timing = HealthTiming(probe, entry=entry)
    if entry is not None and request.headers.getlist(DETAIL_PROBE_HEADER) == ["1"]:
        timing.detail = HealthDetail(probe)
    timing.mark("route_enter")
    if entry is not None:
        entry.mark("route_enter", timing.checkpoints["route_enter"])
    timing.native["loop_begin"] = capture_health_clock()
    return timing
