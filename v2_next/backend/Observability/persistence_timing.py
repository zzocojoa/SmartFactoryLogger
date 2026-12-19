"""Bounded, opt-in timing for a representative persistence field comparison.

Collect records in RAM for orderly close. The explicitly armed temperature
trace may publish one post-commit signal. Diagnostic loss never revokes a
production commit.
"""
from contextlib import contextmanager
import json
import logging
import os
from pathlib import Path
import threading
import time

from .temperature_commit_trace import MAX_STAGES, TemperatureCommitTrace
from .health_clock import capture_health_clock

_LIMIT = 50_000
_SCHEMA = "sfl-persistence-timing-v1"
_active = None


class _Recorder:
    def __init__(self, path: Path, temperature_trigger=False):
        self.file = path.open("x", encoding="utf-8", newline="\n")
        self.lock = threading.Lock()
        self.rows = []
        self.submitted = 0
        self.closed = False
        self.failed = False
        self.temperature_trigger = TemperatureCommitTrace(path.parent) if temperature_trigger else None
        self.temperature_detail = threading.local() if self.temperature_trigger is not None else None
        try:
            begin = {"kind": "begin", "schema": _SCHEMA, "pid": os.getpid(),
                     "clock": "perf_counter_ns", "timestamp_ns": time.perf_counter_ns(),
                     "utc_ns": time.time_ns(), "limit": _LIMIT}
            if self.temperature_trigger is not None:
                begin["temperature_trace_identity"] = capture_health_clock()
            self._write(begin)
            self.file.flush()
        except BaseException:
            self.file.close()
            raise

    def _write(self, row):
        self.file.write(json.dumps(row, ensure_ascii=True, separators=(",", ":")) + "\n")

    def record(self, row):
        # This diagnostic must never change an already determined output result.
        try:
            with self.lock:
                if self.closed:
                    return False
                self.submitted += 1
                if len(self.rows) < _LIMIT:
                    self.rows.append(row)
                    return True
        except Exception:
            self.failed = True
        return False

    def temperature_enabled(self, root):
        return self.temperature_trigger is not None and root.parent.name == "temperature"

    def begin_temperature(self, root, sequence, writer_acquired):
        try:
            detail = {"run": root.name, "sequence": sequence, "writer_acquired_ns": writer_acquired,
                      "publish_start_ns": time.perf_counter_ns(), "stages": [], "truncated": False}
            self.temperature_detail.current = detail
            return detail
        except Exception:
            self.failed = True
            return None

    def end_temperature(self):
        try:
            self.temperature_detail.current = None
        except Exception:
            self.failed = True

    def commit(self, root, sequence, started, published, confirmed, temperature_detail=None):
        try:
            ended = time.perf_counter_ns()
            row = {"kind": "commit", "stream": root.parent.name, "run": root.name,
                   "sequence": sequence, "tid": threading.get_native_id(), "start_ns": started,
                   "publish_end_ns": published, "confirm_end_ns": confirmed, "end_ns": ended}
            if self.record(row) and self.temperature_trigger is not None:
                self.temperature_trigger.consider(row, temperature_detail)
        except Exception:
            self.failed = True

    def image_initialization(self, path, started, size, rows, ready):
        try:
            ended = time.perf_counter_ns()
            self.record({"kind": "image_init", "part": path.name, "tid": threading.get_native_id(),
                         "start_ns": started, "end_ns": ended, "bytes": size, "rows": rows, "ready": ready})
        except Exception:
            self.failed = True

    def close(self):
        try:
            with self.lock:
                if self.closed:
                    return
                self.closed = True
                rows, submitted, failed = self.rows, self.submitted, self.failed
                self.rows = []
            trigger = self.temperature_trigger.close(rows) if self.temperature_trigger is not None else None
            with self.file:
                for row in rows:
                    self._write(row)
                end = {"kind": "end", "schema": _SCHEMA, "pid": os.getpid(),
                       "timestamp_ns": time.perf_counter_ns(), "utc_ns": time.time_ns(),
                       "submitted": submitted, "written": len(rows),
                       "lost": submitted - len(rows), "failed": failed}
                if trigger is not None:
                    end["temperature_trigger"] = trigger
                self._write(end)
                self.file.flush()
        except Exception:
            # The incomplete measurement is distinguishable by its absent end.
            logging.getLogger(__name__).warning("Persistence timing closeout incomplete", exc_info=True)


def active_persistence_timing():
    return _active


def start_temperature_stage():
    recorder = _active
    if recorder is None or recorder.temperature_detail is None:
        return None
    detail = getattr(recorder.temperature_detail, "current", None)
    if detail is None or detail["truncated"]:
        return None
    try:
        return detail, time.perf_counter_ns()
    except Exception:
        detail["truncated"] = True
        return None


def end_temperature_stage(token, name):
    if token is None:
        return
    detail, started = token
    try:
        if len(detail["stages"]) >= MAX_STAGES:
            detail["truncated"] = True
        else:
            detail["stages"].append((name, started, time.perf_counter_ns()))
    except Exception:
        detail["truncated"] = True


@contextmanager
def persistence_timing_session():
    global _active
    requested = os.environ.get("SFL_PERSISTENCE_TIMING_FILE")
    if not requested:
        yield
        return
    path = Path(requested)
    if not path.is_absolute() or path.name != "persistence-timing.ndjson" or not path.parent.is_dir():
        raise RuntimeError("Invalid persistence timing destination")
    if _active is not None:
        raise RuntimeError("Persistence timing is already active")
    recorder = _Recorder(path, temperature_trigger=os.environ.get("SFL_PERSISTENCE_TEMPERATURE_TRIGGER") == "1")
    _active = recorder
    try:
        yield
    finally:
        close_persistence_timing()


def close_persistence_timing():
    global _active
    recorder, _active = _active, None
    if recorder is not None:
        recorder.close()
