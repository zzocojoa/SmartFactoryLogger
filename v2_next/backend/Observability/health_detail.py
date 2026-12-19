"""Opt-in /health substage spans without changing the status response body."""
from contextlib import contextmanager
from contextvars import ContextVar
from dataclasses import dataclass, field
import json
import os
import threading
import time


PROBE_HEADER = "X-SFL-Health-Detail-Probe"
TIMING_HEADER = "X-SFL-Health-Detail-Timing"
MAX_SPANS = 36
MAX_HEADER_BYTES = 5000
_detail = ContextVar("health_request_detail", default=None)


@dataclass
class HealthDetail:
    probe_id: str
    spans: list = field(default_factory=list)
    overflow: bool = False

    def mark(self, name, start, cpu_start):
        if len(self.spans) >= MAX_SPANS:
            self.overflow = True
        else:
            stop = time.perf_counter_ns()
            cpu_stop = time.thread_time_ns()
            self.spans.append((name, threading.get_native_id(), start, stop, cpu_stop - cpu_start))

    def header(self, expected_worker_tid):
        body = json.dumps(
            {"v": 1, "probe": self.probe_id, "pid": os.getpid(), "worker_tid": expected_worker_tid,
             "overflow": self.overflow, "spans": self.spans},
            ensure_ascii=True,
            separators=(",", ":"),
        )
        if len(body) <= MAX_HEADER_BYTES:
            return body
        return None


@contextmanager
def capture_health_detail(detail):
    token = _detail.set(detail)
    try:
        yield
    finally:
        _detail.reset(token)


def detail_call(label, function, *args, **kwargs):
    detail = _detail.get()
    if detail is None:
        return function(*args, **kwargs)
    start, cpu = time.perf_counter_ns(), time.thread_time_ns()
    try:
        return function(*args, **kwargs)
    finally:
        detail.mark(label, start, cpu)


@contextmanager
def _timed_lock(detail, label, lock):
    start, cpu = time.perf_counter_ns(), time.thread_time_ns()
    with lock as acquired:
        detail.mark(label, start, cpu)
        yield acquired


def detail_lock(label, lock):
    detail = _detail.get()
    return lock if detail is None else _timed_lock(detail, label, lock)
