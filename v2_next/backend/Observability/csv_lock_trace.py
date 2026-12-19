"""Opt-in, file-local timing of CSV lock ownership for a diagnostic build."""

from collections import deque
from contextlib import contextmanager, nullcontext
from itertools import count
import json
import logging
import os
from pathlib import Path
import queue
import threading
import time

_MAX_RECORDS = 250_000
_BUFFER_RECORDS = 16_384
_FLUSH_SECONDS = 0.15
_CLOSE_SECONDS = 0.5
_RUNTIME_MIN_WALL_NS = 500_000
_QUEUE_SIGNAL_NS = 300_000_000
_RUNTIME_ALL = frozenset({"_admit_csv_locked", "enqueue_detailed", "get_runtime_state"})
_SCHEMA = "sfl-csv-lock-trace-v1"
_active = None
_queue_detail = threading.local()


class _Recorder:
    def __init__(self, path):
        self.path = path
        self.pending = deque(maxlen=_BUFFER_RECORDS)
        self.tickets = count()
        self.done = threading.Event()
        self.gate = threading.Lock()
        self.in_flight = 0
        self.admissions = {}
        self.signalled = set()
        self.failure = None
        self.signal_path = (path.with_name("csv-admission-trigger.ndjson")
                            if os.environ.get("SFL_CSV_ADMISSION_CAPTURE") == "1" else None)
        self.file = path.open("x", encoding="utf-8", newline="\n")
        self.worker = threading.Thread(target=self._drain, name="CSVLockTrace", daemon=True)
        self._write({
            "schema": _SCHEMA, "kind": "begin", "pid": os.getpid(),
            "clock": "perf_counter_ns", "timestamp_ns": time.perf_counter_ns(),
            "record_limit": _MAX_RECORDS, "runtime_min_wall_ns": _RUNTIME_MIN_WALL_NS,
            "runtime_unfiltered_functions": sorted(_RUNTIME_ALL),
        })
        self.file.flush()

    def _write(self, record):
        self.file.write(json.dumps(record, ensure_ascii=True, separators=(",", ":")) + "\n")

    def enter(self):
        with self.gate:
            if self.done.is_set():
                return False
            self.in_flight += 1
            return True

    def watch_admission(self, key, started):
        with self.gate:
            if not self.done.is_set():
                self.admissions[key] = started

    def unwatch_admission(self, key):
        with self.gate:
            self.admissions.pop(key, None)

    def leave(self, row):
        with self.gate:
            if self.done.is_set():
                return
            self.in_flight -= 1
            if row is not None:
                ticket = next(self.tickets)
                if ticket < _MAX_RECORDS:
                    self.pending.append((ticket, row))

    def close(self):
        with self.gate:
            self.done.set()
        self.worker.join(timeout=_CLOSE_SECONDS)
        if self.worker.is_alive() or self.failure:
            logging.getLogger(__name__).warning(
                "CSV lock trace closeout incomplete: %s", self.failure or "writer deadline",
            )

    def _drain(self):
        wrote = 0
        try:
            notification = self.signal_path.open("x", encoding="utf-8", newline="\n") if self.signal_path else nullcontext()
            with self.file, notification as signal:
                while True:
                    while self.pending:
                        ticket, row = self.pending.popleft()
                        self._write({"kind": "hold", "id": ticket, **row})
                        if signal is not None and "admission_marks" in row:
                            key = (row["tid"], row["acquire_ns"])
                            marks = {label: stamp for label, stamp, _ in row["admission_marks"]}
                            if "queue_put_end" in marks:
                                self._signal(signal, key, marks["queue_put_begin"], marks["queue_put_end"], "completed")
                            self.signalled.discard(key)
                        wrote += 1
                    if signal is not None:
                        with self.gate:
                            checked = time.perf_counter_ns()
                            active = list(self.admissions.items())
                        for key, started in active:
                            self._signal(signal, key, started, checked, "held")
                    self.file.flush()
                    if self.done.wait(_FLUSH_SECONDS) and not self.pending:
                        submitted = next(self.tickets)
                        self._write({
                            "kind": "end", "pid": os.getpid(), "timestamp_ns": time.perf_counter_ns(),
                            "submitted": submitted, "written": wrote, "lost": submitted - wrote,
                            "in_flight_at_close": self.in_flight,
                        })
                        self.file.flush()
                        return
        except (OSError, ValueError) as error:
            self.failure = str(error)

    def _signal(self, stream, key, started, checked, phase):
        if checked-started < _QUEUE_SIGNAL_NS or key in self.signalled:
            return
        tid, acquired = key
        self.signalled.add(key)
        stream.write(json.dumps({"schema": "sfl-csv-queue-trigger-v2", "pid": os.getpid(),
                                 "tid": tid, "acquire_ns": acquired, "queue_begin_ns": started, "checked_ns": checked,
                                 "threshold_ns": _QUEUE_SIGNAL_NS,
                                 "emitted_ns": time.perf_counter_ns(), "phase": phase}, separators=(",", ":")) + "\n")
        stream.flush()


@contextmanager
def csv_lock_trace_session():
    """Activate only for a pinned field run with an explicitly supplied output directory."""
    global _active

    requested = os.environ.get("SFL_CSV_LOCK_TRACE_FILE")
    if not requested:
        yield
        return

    path = Path(requested)
    if not path.is_absolute() or path.name != "csv-lock-holds.ndjson" or not path.parent.is_dir():
        raise RuntimeError("Invalid CSV lock trace destination")
    if _active is not None:
        raise RuntimeError("CSV lock trace is already active")

    recorder = _Recorder(path)
    try:
        recorder.worker.start()
    except BaseException:
        recorder.file.close()
        raise
    _active = recorder
    try:
        yield
    finally:
        close_csv_lock_trace()


def close_csv_lock_trace():
    """Seal the opt-in trace before a direct process exit bypasses lifespan cleanup."""
    global _active
    recorder, _active = _active, None
    if recorder is not None:
        recorder.close()


def csv_admission_detail():
    return _AdmissionDetail() if _active is not None else None


class _AdmissionDetail:
    def __init__(self):
        self.marks = []
        self.capture = None
        self.owner = None

    def mark(self, label):
        stamp = time.perf_counter_ns()
        self.marks.append((label, stamp, time.thread_time_ns()))
        return stamp


class _ObservedQueueCondition(threading.Condition):
    def __init__(self, owner):
        super().__init__(owner.mutex)
        self.owner = owner

    def __enter__(self):
        current = getattr(_queue_detail, "value", None)
        detail = current[1] if current is not None and current[0] is self.owner else None
        if detail is not None:
            detail.mark("queue_mutex_attempt")
        result = super().__enter__()
        if detail is not None:
            detail.mark("queue_mutex_acquired")
        return result

    def __exit__(self, *exc):
        current = getattr(_queue_detail, "value", None)
        detail = current[1] if current is not None and current[0] is self.owner else None
        if detail is not None:
            detail.mark("queue_mutex_release_begin")
        return super().__exit__(*exc)


def csv_admission_queue(maxsize):
    observed = queue.Queue(maxsize=maxsize)
    if os.environ.get("SFL_CSV_ADMISSION_CAPTURE") == "1":
        observed.not_full = _ObservedQueueCondition(observed)
    return observed


def put_csv_admission(target, envelope, detail):
    if detail is None:
        target.put_nowait(envelope)
        return
    previous = getattr(_queue_detail, "value", None)
    _queue_detail.value = (target, detail)
    started = detail.mark("queue_put_begin")
    if detail.capture is not None:
        detail.capture.watch_admission(detail.owner, started)
    try:
        target.put_nowait(envelope)
    finally:
        # Stop the watchdog before it can read a timestamp past this boundary.
        if detail.capture is not None:
            detail.capture.unwatch_admission(detail.owner)
        detail.mark("queue_put_end")
        _queue_detail.value = previous


def observed_csv_lock(lock, kind, function, site, *, detail=None):
    """Return the original lock in ordinary runs."""
    recorder = _active
    if recorder is None:
        return lock
    return _observe(lock, kind, function, site, recorder, detail)


@contextmanager
def _observe(lock, kind, function, site, recorder, detail):
    if not recorder.enter():
        with lock as granted:
            yield granted
        return
    unfiltered = kind == "config" or function in _RUNTIME_ALL
    native_tid = threading.get_native_id()
    attempted = time.perf_counter_ns()
    try:
        with lock as granted:
            acquired = time.perf_counter_ns()
            cpu_start = time.thread_time_ns()
            if detail is not None and recorder.signal_path is not None:
                detail.capture = recorder
                detail.owner = (native_tid, acquired)
            try:
                yield granted
            finally:
                cpu = time.thread_time_ns() - cpu_start
                release_started = time.perf_counter_ns()
    finally:
        row = None
        if "release_started" in locals():
            release_ended = time.perf_counter_ns()
            # The append occurs after this lock is released. No external I/O is performed here.
            if unfiltered or max(acquired - attempted, release_started - acquired) >= _RUNTIME_MIN_WALL_NS:
                row = {
                    "lock": kind, "function": function, "site": site, "tid": native_tid,
                    "attempt_ns": attempted, "acquire_ns": acquired,
                    "release_begin_ns": release_started, "release_end_ns": release_ended, "hold_cpu_ns": cpu,
                }
                if detail is not None:
                    row["admission_marks"] = detail.marks
        recorder.leave(row)
