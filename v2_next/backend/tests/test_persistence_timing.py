import csv
from concurrent.futures import ThreadPoolExecutor
import json
import os
from pathlib import Path
import tempfile
import time
import unittest
from unittest.mock import patch

from backend.FacilityData.persistence_trace import PersistenceTraceWriter
from backend.FacilityData.spot_image_fact import SPOT_IMAGE_FACT_COLUMNS, SpotImageCaptureWriter
from backend.Observability import persistence_timing as timing
from backend.Observability.health_clock import capture_health_clock
from backend.Observability.temperature_commit_trace import ARM_NAME, SIGNAL_NAME, THRESHOLD_NS
from scripts.persistence_trace_container import TraceContainerWriter, iter_sealed_frames


class PersistenceTimingTests(unittest.TestCase):
    def setUp(self):
        self.temporary = tempfile.TemporaryDirectory()
        self.addCleanup(self.temporary.cleanup)
        self.root = Path(self.temporary.name)
        self.path = self.root / "persistence-timing.ndjson"
        previous = os.environ.get("SFL_PERSISTENCE_TIMING_FILE")
        os.environ["SFL_PERSISTENCE_TIMING_FILE"] = str(self.path)
        self.addCleanup(self.restore_env, previous)

    @staticmethod
    def restore_env(previous):
        if previous is None:
            os.environ.pop("SFL_PERSISTENCE_TIMING_FILE", None)
        else:
            os.environ["SFL_PERSISTENCE_TIMING_FILE"] = previous

    def rows(self):
        return [json.loads(line) for line in self.path.read_text(encoding="utf8").splitlines()]

    def test_disabled_session_leaves_trace_writer_unchanged(self):
        os.environ.pop("SFL_PERSISTENCE_TIMING_FILE")
        with timing.persistence_timing_session():
            writer = PersistenceTraceWriter(self.root / "csv" / "run", "producer")
            writer.append({"kind": "first"})
            self.assertTrue(writer.flush(force=True))
            self.assertIsNone(timing.active_persistence_timing())
        self.assertEqual(writer.snapshot()["committed_segment_seq"], 1)
        self.assertFalse(self.path.exists())

    def test_counts_confirmed_segments_and_initialization_only_at_close(self):
        clock = [10.0]
        with timing.persistence_timing_session():
            legacy = PersistenceTraceWriter(self.root / "temperature" / "legacy", "producer", clock=lambda: clock[0])
            self.assertTrue(legacy.flush(force=True))
            legacy.append({"kind": "first"})
            with patch.object(legacy, "_publish", side_effect=OSError("synthetic write failure")):
                self.assertFalse(legacy.flush(force=True))
            self.assertEqual(legacy.snapshot()["committed_segment_seq"], 0)
            clock[0] = 12.0
            self.assertTrue(legacy.flush(force=True))
            container = TraceContainerWriter(self.root / "image" / "container", "producer")
            container.append({"kind": "first"})
            self.assertTrue(container.flush(force=True))
            self.assertTrue(container.seal())
            files = list(container.root.glob("*.tracepack"))
            self.assertEqual(sum(len(list(iter_sealed_frames(f))) for f in files), 1)
            image_root = self.root / "data"
            image_root.mkdir()
            ledger = image_root / "spot_image_fact.csv"
            with ledger.open("w", encoding="utf-8-sig", newline="") as handle:
                csv.writer(handle).writerow(SPOT_IMAGE_FACT_COLUMNS)
            image = SpotImageCaptureWriter(image_root, image_root / "spot_images", retention_days=0)
            self.assertTrue(image._manifest_state_ready)
            self.assertEqual(len(self.rows()), 1)  # no diagnostic disk I/O during commits
        rows = self.rows()
        commits = [r for r in rows if r["kind"] == "commit"]
        self.assertEqual([(r["stream"], r["run"], r["sequence"]) for r in commits],
                         [("temperature", "legacy", 1), ("image", "container", 1)])
        for row in commits:
            self.assertLessEqual(row["start_ns"], row["publish_end_ns"])
            self.assertLessEqual(row["publish_end_ns"], row["confirm_end_ns"])
            self.assertLessEqual(row["confirm_end_ns"], row["end_ns"])
            self.assertGreater(row["tid"], 0)
        initial = [r for r in rows if r["kind"] == "image_init"]
        self.assertEqual(len(initial), 1)
        self.assertEqual(initial[0]["bytes"], ledger.stat().st_size)
        self.assertTrue(initial[0]["ready"])
        self.assertEqual(rows[-1]["submitted"], 3)
        self.assertEqual(rows[-1]["lost"], 0)
        self.assertFalse(rows[-1]["failed"])

    def test_competing_flushes_record_one_sequence(self):
        with timing.persistence_timing_session():
            writer = PersistenceTraceWriter(self.root / "csv" / "run", "producer")
            writer.append({"kind": "first"})
            with ThreadPoolExecutor(max_workers=2) as pool:
                self.assertTrue(all(pool.map(lambda _: writer.flush(force=True), range(2))))
        self.assertEqual([r["sequence"] for r in self.rows() if r["kind"] == "commit"], [1])
        self.assertEqual(writer.snapshot()["committed_segment_seq"], 1)

    def test_bounded_loss_is_visible_without_changing_commit_result(self):
        with patch.object(timing, "_LIMIT", 1), timing.persistence_timing_session():
            writer = PersistenceTraceWriter(self.root / "csv" / "run", "producer")
            for index in range(2):
                writer.append({"kind": "event", "i": index})
                self.assertTrue(writer.flush(force=True))
        self.assertEqual(writer.snapshot()["committed_segment_seq"], 2)
        self.assertEqual(self.rows()[-1]["submitted"], 2)
        self.assertEqual(self.rows()[-1]["written"], 1)
        self.assertEqual(self.rows()[-1]["lost"], 1)

    def test_failed_diagnostic_close_does_not_revoke_published_trace(self):
        with timing.persistence_timing_session():
            writer = PersistenceTraceWriter(self.root / "csv" / "run", "producer")
            writer.append({"kind": "first"})
            self.assertTrue(writer.flush(force=True))
            with patch.object(timing._Recorder, "_write", side_effect=OSError("synthetic diagnostic disk failure")):
                timing.close_persistence_timing()
        self.assertEqual(writer.snapshot()["committed_segment_seq"], 1)
        self.assertEqual(len(list(writer.root.glob("*.trace.jsonl"))), 1)
        self.assertEqual([r["kind"] for r in self.rows()], ["begin"])

    def arm_temperature_trace(self, *, expired=False):
        anchor = capture_health_clock()
        if anchor["status"] != "OBSERVED":
            self.skipTest("Windows x64 native timing required")
        start = time.perf_counter_ns()
        if expired:
            start -= 2_000_000_000
        arm = {"schema": "sfl-temperature-trace-arm-v1", "pid": os.getpid(),
               "process_created_filetime": anchor["process_created_filetime"], "run_id": self.root.name,
               "start_ns": start, "end_ns": start + (1_000_000_000 if expired else 30_000_000_000)}
        (self.root / ARM_NAME).write_text(json.dumps(arm), encoding="utf-8")
        return arm

    def temperature_writer(self):
        writer = TraceContainerWriter(self.root / "temperature" / "run", "producer",
                                      retain_open_handle=True, durable_receipts=True, coalesce_small_frames=True)
        self.addCleanup(writer._release_owned_handles)
        return writer

    @staticmethod
    def slow_temperature_commit(writer):
        actual_sync = os.fsync
        expected_fd = writer._held_handle.fileno()

        def slow_sync(fd):
            if fd == expected_fd:
                time.sleep(.05)
            actual_sync(fd)

        writer.append({"kind": "slow"})
        with patch.object(os, "fsync", side_effect=slow_sync):
            return writer.flush(force=True)

    def test_armed_temperature_trace_publishes_one_actual_successful_commit(self):
        with patch.dict(os.environ, {"SFL_PERSISTENCE_TEMPERATURE_TRIGGER": "1"}), timing.persistence_timing_session():
            writer = self.temperature_writer()
            writer.append({"kind": "first"})
            self.assertTrue(writer.flush(force=True))
            arm = self.arm_temperature_trace()
            self.assertTrue(self.slow_temperature_commit(writer))
            signal = self.root / SIGNAL_NAME
            first = signal.read_bytes()
            payload = json.loads(first)
            self.assertEqual(payload["arm"], arm)
            self.assertEqual(payload["commit"]["sequence"], 2)
            self.assertEqual(payload["commit"]["tid"], payload["anchor"]["tid"])
            event, = payload["streams"]["temperature"]["samples"]
            self.assertGreater(event["wall_ms"], THRESHOLD_NS / 1e6)
            self.assertEqual(len(event["sync_windows"]), 2)
            self.assertEqual(len(event["stage_windows"]["data_sync"]), 1)
            self.assertEqual(len(event["stage_windows"]["receipt_sync"]), 1)
            self.assertTrue(event["stage_windows"]["handle_identity"])
            self.assertTrue(event["stage_windows"]["path_identity"])
            self.assertTrue(self.slow_temperature_commit(writer))
            self.assertEqual(signal.read_bytes(), first)
            self.assertEqual(writer.snapshot()["committed_segment_seq"], 3)
            self.assertTrue(writer.seal())
        rows = self.rows()
        self.assertIn(payload["commit"], rows)
        self.assertEqual(rows[-1]["lost"], 0)
        self.assertEqual(rows[-1]["temperature_trigger"]["status"], "TRIGGERED")
        self.assertFalse((self.root / SIGNAL_NAME).with_suffix(".pending").exists())
        for stage, start, end in payload["raw_stages"]["stages"]:
            self.assertGreaterEqual(start, payload["commit"]["start_ns"], stage)
            self.assertLessEqual(end, payload["commit"]["end_ns"], stage)

    def test_slow_temperature_outside_armed_window_cannot_trigger(self):
        with patch.dict(os.environ, {"SFL_PERSISTENCE_TEMPERATURE_TRIGGER": "1"}), timing.persistence_timing_session():
            writer = self.temperature_writer()
            writer.append({"kind": "first"})
            self.assertTrue(writer.flush(force=True))
            self.arm_temperature_trace(expired=True)
            self.assertTrue(self.slow_temperature_commit(writer))
            self.assertFalse((self.root / SIGNAL_NAME).exists())
            self.assertTrue(writer.seal())
        self.assertEqual(self.rows()[-1]["temperature_trigger"]["status"], "NO_TRIGGER")

    def test_temperature_signal_collision_cannot_revoke_successful_commit(self):
        with patch.dict(os.environ, {"SFL_PERSISTENCE_TEMPERATURE_TRIGGER": "1"}), timing.persistence_timing_session():
            writer = self.temperature_writer()
            writer.append({"kind": "first"})
            self.assertTrue(writer.flush(force=True))
            self.arm_temperature_trace()
            signal = self.root / SIGNAL_NAME
            signal.write_bytes(b"existing")
            self.assertTrue(self.slow_temperature_commit(writer))
            self.assertEqual(signal.read_bytes(), b"existing")
            self.assertEqual(writer.snapshot()["committed_segment_seq"], 2)
            self.assertTrue(writer.seal())
        self.assertEqual(self.rows()[-1]["temperature_trigger"]["status"], "FAILED")
        self.assertEqual(self.rows()[-1]["temperature_trigger"]["error"], "FileExistsError")

    def test_temperature_trace_disabled_keeps_original_timing_schema(self):
        with patch.dict(os.environ, {"SFL_PERSISTENCE_TEMPERATURE_TRIGGER": "0"}), timing.persistence_timing_session():
            writer = self.temperature_writer()
            writer.append({"kind": "first"})
            self.assertTrue(writer.flush(force=True))
            self.assertTrue(self.slow_temperature_commit(writer))
            self.assertFalse((self.root / SIGNAL_NAME).exists())
            self.assertTrue(writer.seal())
        self.assertNotIn("temperature_trigger", self.rows()[-1])

    def test_temperature_failure_never_signals_an_uncommitted_frame(self):
        with patch.dict(os.environ, {"SFL_PERSISTENCE_TEMPERATURE_TRIGGER": "1"}), timing.persistence_timing_session():
            writer = self.temperature_writer()
            writer.append({"kind": "first"})
            self.assertTrue(writer.flush(force=True))
            self.arm_temperature_trace()
            writer.append({"kind": "failed"})
            with patch.object(os, "fsync", side_effect=OSError("synthetic data sync failure")):
                self.assertFalse(writer.flush(force=True))
            self.assertEqual(writer.snapshot()["committed_segment_seq"], 1)
            self.assertTrue(writer.snapshot()["manual_recovery_required"])
            self.assertFalse((self.root / SIGNAL_NAME).exists())
            self.assertIsNone(timing.active_persistence_timing().temperature_detail.current)
        commits = [row for row in self.rows() if row["kind"] == "commit"]
        self.assertEqual([row["sequence"] for row in commits], [1])
        self.assertEqual(self.rows()[-1]["temperature_trigger"]["status"], "NO_TRIGGER")

    def test_temperature_close_detects_missing_eligible_signal(self):
        with patch.dict(os.environ, {"SFL_PERSISTENCE_TEMPERATURE_TRIGGER": "1"}), timing.persistence_timing_session():
            recorder = timing.active_persistence_timing()
            arm = self.arm_temperature_trace()
            start = arm["start_ns"] + 1
            end = start + THRESHOLD_NS + 1
            # Model close winning the race after recording and before consider.
            self.assertTrue(recorder.record({"kind": "commit", "stream": "temperature", "run": "run",
                                             "sequence": 1, "tid": 1, "start_ns": start,
                                             "publish_end_ns": start, "confirm_end_ns": end, "end_ns": end}))
        self.assertEqual(self.rows()[-1]["temperature_trigger"]["status"], "FAILED")
        self.assertEqual(self.rows()[-1]["temperature_trigger"]["error"], "EligibleEventMissing")
