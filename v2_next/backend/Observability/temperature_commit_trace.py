"""One optional, post-commit Windows trace signal for a bounded field window."""
import json
import os
from pathlib import Path
import threading

from .health_clock import capture_health_clock


THRESHOLD_NS = 41_838_510
ARM_NAME = "temperature-trigger-arm.json"
SIGNAL_NAME = "temperature-commit-trigger.json"
_ARM_SCHEMA = "sfl-temperature-trace-arm-v1"
_SIGNAL_SCHEMA = "sfl-temperature-commit-trigger-v1"
_MAX_ARM_BYTES = 4096
MAX_STAGES = 64


def _qpc(ns, frequency):
    """Invert integer nanosecond conversion, requiring a uniquely mapped tick."""
    if type(ns) is not int or ns < 0 or not 0 < frequency <= 1_000_000_000:
        raise ValueError("invalid trace clock")
    tick = (ns * frequency + 999_999_999) // 1_000_000_000
    if tick * 1_000_000_000 // frequency != ns:
        raise ValueError("unmapped perf counter timestamp")
    return tick


class TemperatureCommitTrace:
    def __init__(self, directory: Path):
        self.arm = directory / ARM_NAME
        self.signal = directory / SIGNAL_NAME
        self.lock = threading.Lock()
        self.status = "WAITING"
        self.error = None
        self.closed = False

    def _read_arm(self, anchor):
        with self.arm.open("rb") as handle:
            raw = handle.read(_MAX_ARM_BYTES + 1)
        if len(raw) > _MAX_ARM_BYTES:
            raise ValueError("trace arm too large")
        arm = json.loads(raw)
        if (arm["schema"] != _ARM_SCHEMA or type(arm["pid"]) is not int
                or arm["pid"] != anchor["pid"]
                or arm["process_created_filetime"] != anchor["process_created_filetime"]
                or type(arm["start_ns"]) is not int or type(arm["end_ns"]) is not int
                or not 0 <= arm["start_ns"] < arm["end_ns"]
                or arm["run_id"] != self.arm.parent.name):
            raise ValueError("trace arm identity or window differs")
        return arm

    def _signal(self, row, detail, anchor, arm):
        hz = anchor["qpc_frequency"]
        if (anchor["status"] != "OBSERVED" or anchor["tid"] != row["tid"]
                or anchor["pid"] != os.getpid()
                or not anchor["perf_before_ns"] <= anchor["qpc_ticks"] * 1_000_000_000 // hz <= anchor["perf_after_ns"]
                or row["end_ns"] > anchor["perf_before_ns"]):
            raise ValueError("trace clock anchor differs")
        if (detail is None or detail["truncated"] or detail["sequence"] != row["sequence"]
                or detail["run"] != row["run"]):
            raise ValueError("missing or incomplete stage evidence")
        if not row["start_ns"] <= detail["writer_acquired_ns"] <= detail["publish_start_ns"] <= row["publish_end_ns"] <= row["confirm_end_ns"] <= row["end_ns"]:
            raise ValueError("trace stage order differs")

        identity = {"pid": anchor["pid"], "native_thread_id": anchor["tid"],
                    "process_created_filetime": anchor["process_created_filetime"],
                    "thread_created_filetime": anchor["thread_created_filetime"]}

        def boundary(ns):
            return {"status": "OBSERVED", "identity": identity,
                    "boundary": {"qpc_ticks": _qpc(ns, hz), "qpc_frequency": hz,
                                 "perf_counter_ns": ns}}

        def window(start, end):
            if not row["start_ns"] <= start <= end <= row["end_ns"]:
                raise ValueError("trace stage outside commit")
            if start == end:
                return None  # The WPR decoder requires a positive interval.
            return {"start": boundary(start), "end": boundary(end)}

        stages = {}
        for name, start, end in [("writer_lock_acquire", row["start_ns"], detail["writer_acquired_ns"]),
                                 ("publish", detail["publish_start_ns"], row["publish_end_ns"]),
                                 ("confirm_publication", row["publish_end_ns"], row["confirm_end_ns"]),
                                 *detail["stages"]]:
            observed = window(start, end)
            if observed is not None:
                stages.setdefault(name, []).append(observed)
        syncs = [window(start, end) for name, start, end in detail["stages"] if name.endswith("_sync")]
        if (not any(name == "data_sync" for name, *_ in detail["stages"])
                or not any(name == "receipt_sync" for name, *_ in detail["stages"])
                or any(item is None for item in syncs)):
            raise ValueError("missing positive data or receipt sync boundary")
        event = {"seq": row["sequence"], "stream": "temperature", "run": row["run"],
                 "start": boundary(row["start_ns"]), "end": boundary(row["end_ns"]),
                 "sync_windows": syncs, "stage_windows": stages,
                 "stage_windows_truncated": False,
                 "wall_ms": (row["end_ns"] - row["start_ns"]) / 1_000_000}
        payload = {"schema": _SIGNAL_SCHEMA, "pid": anchor["pid"], "run_id": arm["run_id"],
                   "threshold_ns": THRESHOLD_NS, "arm": arm, "anchor": anchor,
                   "commit": row, "raw_stages": detail,
                   "streams": {"temperature": {"samples": [event]}}}
        pending = self.signal.with_suffix(".pending")
        # This signal is not production evidence. It is published atomically
        # after commit and deliberately has no additional disk synchronization.
        with pending.open("x", encoding="utf-8") as handle:
            json.dump(payload, handle, ensure_ascii=True, separators=(",", ":"))
        pending.rename(self.signal)

    def consider(self, row, detail):
        if row["stream"] != "temperature" or row["end_ns"] - row["start_ns"] <= THRESHOLD_NS:
            return
        with self.lock:
            if self.closed or self.status != "WAITING":
                return
            try:
                if not self.arm.is_file():
                    return
                anchor = capture_health_clock()
                if anchor["status"] != "OBSERVED":
                    raise ValueError("native trace anchor unavailable")
                arm = self._read_arm(anchor)
                if not arm["start_ns"] <= row["start_ns"] <= row["end_ns"] <= arm["end_ns"]:
                    return
                if self.signal.exists():
                    raise FileExistsError("trace signal already exists")
                self._signal(row, detail, anchor, arm)
                self.status = "TRIGGERED"
            except Exception as error:
                self.status = "FAILED"
                self.error = type(error).__name__

    def close(self, rows):
        with self.lock:
            self.closed = True
            if self.status == "WAITING":
                try:
                    if self.arm.is_file():
                        anchor = capture_health_clock()
                        if anchor["status"] != "OBSERVED":
                            raise ValueError("native trace anchor unavailable")
                        arm = self._read_arm(anchor)
                        eligible = any(row["kind"] == "commit" and row["stream"] == "temperature"
                                       and arm["start_ns"] <= row["start_ns"] <= row["end_ns"] <= arm["end_ns"]
                                       and row["end_ns"] - row["start_ns"] > THRESHOLD_NS for row in rows)
                        self.status = "FAILED" if eligible else "NO_TRIGGER"
                        self.error = "EligibleEventMissing" if eligible else None
                    else:
                        self.status = "NOT_ARMED"
                except Exception as error:
                    self.status = "FAILED"
                    self.error = type(error).__name__
            if self.status == "TRIGGERED" and not self.signal.is_file():
                self.status = "FAILED"
                self.error = "SignalMissing"
            return {"status": self.status, "error": self.error, "threshold_ns": THRESHOLD_NS}
