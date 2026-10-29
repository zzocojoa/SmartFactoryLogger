import csv
import hashlib
import io
import tempfile
import unittest
from pathlib import Path, PurePosixPath, PureWindowsPath
from unittest.mock import patch

from backend.FacilityData.changeover_candidate_resolution_fact import (
    CHANGEOVER_CANDIDATE_RESOLUTION_FACT_COLUMNS,
    CHANGEOVER_CANDIDATE_RESOLUTION_RULE_VERSION,
    CHANGEOVER_CANDIDATE_RESOLUTION_SCHEMA_VERSION,
    build_changeover_candidate_resolution_fact_manifest,
    build_process_phase_event_fact_manifest,
    infer_changeover_candidate_resolution_facts,
    infer_process_phase_event_facts,
)


def _row(
    sample_seq: int,
    *,
    candidate_id: str = "chg_pre",
    phase: str = "pre_changeover_hold_candidate",
    count: int = 12,
    timestamp_utc: str = "2026-06-25T00:00:00Z",
    product_no: str = "100",
    mold_no: str = "7",
    expectedness: str = "expected_candidate",
) -> dict[str, str]:
    return {
        "changeover_candidate_id": candidate_id,
        "process_phase_candidate": phase,
        "temperature_expectedness_candidate": expectedness,
        "Product_No_operator": product_no,
        "Mold_No_operator": mold_no,
        "Count": str(count),
        "logger_service_instance_id": "logger-1",
        "sample_seq": str(sample_seq),
        "timestamp_utc": timestamp_utc,
    }


class ChangeoverCandidateResolutionFactTests(unittest.TestCase):
    def test_manifest_capacity_bounds_native_path_rendering(self) -> None:
        from backend.FacilityData.changeover_candidate_resolution_fact import _manifest_content_capacity
        from backend.FacilityData.persistence_payload import decoded_string_bytes

        paths = [PurePosixPath(value) for value in ("", ".", "/", "//", "a", "abc", "a/abc",
                 "aa/abc", "aaaa/abc/abcde", "/온도/🙂.csv", "a" * 260, "a" * 4096)]
        paths += [PureWindowsPath(value) for value in ("", "C:", "C:/", "C:abc", "C:/온도/🙂.csv",
                  "//server/share/dir/file.csv", "//?/C:/dir/file.csv", "a/../abc")]
        for path in paths:
            for has_source in (False, True):
                with self.subTest(path=repr(path), source=has_source):
                    characters = max(1, sum(len(part) + 1 for part in path.parts))
                    rendered = str(path)
                    self.assertLessEqual(len(rendered), characters)
                    contents = [rendered, "a" * 64]
                    if has_source:
                        contents.extend(["b" * 64, "sha256:" + "b" * 64])
                    capacity = _manifest_content_capacity(path, has_source=has_source)
                    self.assertGreaterEqual(capacity, decoded_string_bytes(contents))
                    self.assertEqual(capacity, 4 * characters + 64 + (135 if has_source else 0))

    def test_fact_manifest_hash_handles_short_reads_and_boundaries(self) -> None:
        # Standalone tools have no CSV service or callback. Short OS reads
        # must not hash stale bytes left in the reusable buffer.
        for size in (0, 1, io.DEFAULT_BUFFER_SIZE - 1, io.DEFAULT_BUFFER_SIZE,
                     io.DEFAULT_BUFFER_SIZE + 1, 3 * io.DEFAULT_BUFFER_SIZE + 17):
            with self.subTest(size=size), tempfile.TemporaryDirectory() as tmp:
                root = Path(tmp)
                source = root / "source.csv"
                raw = bytes(index % 251 for index in range(size))
                source.write_bytes(raw)
                original_open, windows = Path.open, []

                class Reader:
                    def __init__(self, handle):
                        self.handle = handle

                    def __enter__(self):
                        return self

                    def __exit__(self, *args):
                        return self.handle.__exit__(*args)

                    def readinto(self, target):
                        windows.append(target)
                        with target[:7] as short:
                            return self.handle.readinto(short)

                def open_file(path, mode="r", *args, **kwargs):
                    handle = original_open(path, mode, *args, **kwargs)
                    return Reader(handle) if path == source and mode == "rb" else handle

                for build in (build_changeover_candidate_resolution_fact_manifest,
                              build_process_phase_event_fact_manifest):
                    with patch.object(Path, "open", open_file):
                        manifest = build(fact_path=root / "absent.csv", source_csv_path=source)
                    expected = hashlib.sha256(raw).hexdigest()
                    self.assertEqual(manifest["row_count"], 0)
                    self.assertIsNone(manifest["sha256"])
                    self.assertEqual(manifest["source_csv_sha256"], expected)
                    self.assertEqual(manifest["source_file_id"], "sha256:" + expected)
                self.assertTrue(windows)
                for window in windows:
                    with self.assertRaises(ValueError):
                        len(window)
                self.assertEqual(source.read_bytes(), raw)

    def test_changeover_fact_manifest_records_stats_and_source_hash(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            tmp_path = Path(tmp)
            source_csv = tmp_path / "Factory_Integrated_Log_v2_20260625_000000.csv"
            source_csv.write_text("schema_version,sample_seq\n2.4.0,1\n", encoding="utf-8-sig")
            source_hash = hashlib.sha256(source_csv.read_bytes()).hexdigest()
            fact_path = tmp_path / "changeover_candidate_resolution_fact.csv"
            with fact_path.open("w", encoding="utf-8-sig", newline="") as handle:
                writer = csv.writer(handle)
                writer.writerow(CHANGEOVER_CANDIDATE_RESOLUTION_FACT_COLUMNS)
                writer.writerow(
                    [
                        CHANGEOVER_CANDIDATE_RESOLUTION_SCHEMA_VERSION,
                        "chg_1",
                        "confirmed",
                        "2026-06-25T00:00:00Z",
                        CHANGEOVER_CANDIDATE_RESOLUTION_RULE_VERSION,
                        f"sha256:{source_hash}",
                        "logger-1",
                        "1",
                        "1",
                        "",
                        "0",
                        "[]",
                        "setup_candidate_mapped_posthoc",
                        "0.650",
                    ]
                )
            fact_hash = hashlib.sha256(fact_path.read_bytes()).hexdigest()

            manifest = build_changeover_candidate_resolution_fact_manifest(
                fact_path=fact_path,
                source_csv_path=source_csv,
            )

        self.assertEqual(manifest["row_count"], 1)
        self.assertEqual(manifest["sha256"], fact_hash)
        self.assertEqual(manifest["source_csv_sha256"], source_hash)
        self.assertEqual(manifest["source_file_id"], f"sha256:{source_hash}")

    def test_each_candidate_gets_one_terminal_resolution(self) -> None:
        rows = [
            {
                "changeover_candidate_id": "chg_1",
                "process_phase_candidate": "changeover_candidate",
                "logger_service_instance_id": "logger-1",
                "sample_seq": "10",
                "timestamp_utc": "2026-06-25T00:00:00Z",
            },
            {
                "changeover_candidate_id": "chg_1",
                "process_phase_candidate": "changeover_candidate",
                "logger_service_instance_id": "logger-1",
                "sample_seq": "11",
                "timestamp_utc": "2026-06-25T00:00:01Z",
            },
        ]

        facts = infer_changeover_candidate_resolution_facts(rows, source_file_id="sha256:abc")

        self.assertEqual(len(facts), 1)
        self.assertEqual(facts[0]["changeover_candidate_id"], "chg_1")
        self.assertEqual(facts[0]["confirmation_outcome"], "confirmed")
        self.assertEqual(facts[0]["sample_seq_start"], "10")
        self.assertEqual(facts[0]["sample_seq_end"], "11")

    def test_process_phase_event_maps_candidate_to_confirmed_phase(self) -> None:
        rows = [
            {
                "changeover_candidate_id": "chg_2",
                "process_phase_candidate": "setup_alignment_candidate",
                "temperature_expectedness_candidate": "expected_candidate",
                "logger_service_instance_id": "logger-1",
                "sample_seq": "20",
                "timestamp_utc": "2026-06-25T00:00:00Z",
            }
        ]

        facts = infer_process_phase_event_facts(rows, source_file_id="sha256:abc")

        self.assertEqual(len(facts), 1)
        self.assertEqual(facts[0]["process_phase_confirmed"], "setup_alignment")
        self.assertEqual(facts[0]["temperature_expectedness_confirmed"], "expected")

    def test_pre_changeover_hold_without_future_evidence_is_rejected(self) -> None:
        rows = [
            _row(100, timestamp_utc="2026-06-25T00:00:00Z"),
            _row(101, timestamp_utc="2026-06-25T00:00:01Z"),
            _row(
                102,
                candidate_id="",
                phase="production_stable",
                count=12,
                timestamp_utc="2026-06-25T00:02:00Z",
            ),
        ]

        resolution_facts = infer_changeover_candidate_resolution_facts(rows, source_file_id="sha256:abc")
        event_facts = infer_process_phase_event_facts(rows, source_file_id="sha256:abc")

        self.assertEqual(resolution_facts[0]["confirmation_outcome"], "rejected")
        self.assertEqual(
            resolution_facts[0]["resolution_reason"],
            "pre_changeover_hold_candidate_without_future_evidence",
        )
        self.assertEqual(event_facts[0]["process_phase_confirmed"], "unknown")
        self.assertEqual(event_facts[0]["phase_confirmation_state"], "posthoc_rejected")
        self.assertEqual(event_facts[0]["temperature_expectedness_confirmed"], "indeterminate")

    def test_pre_changeover_hold_confirms_with_future_evidence(self) -> None:
        evidence_rows = (
            _row(202, candidate_id="", phase="production_stable", count=0),
            _row(202, candidate_id="", phase="production_stable", product_no="200", mold_no="8"),
            _row(202, candidate_id="", phase="die_change_candidate"),
        )
        for evidence_row in evidence_rows:
            with self.subTest(evidence_row=evidence_row):
                rows = [
                    _row(200, timestamp_utc="2026-06-25T00:00:00Z"),
                    _row(201, timestamp_utc="2026-06-25T00:00:01Z"),
                    {**evidence_row, "timestamp_utc": "2026-06-25T00:03:00Z"},
                ]

                resolution_facts = infer_changeover_candidate_resolution_facts(rows, source_file_id="sha256:abc")
                event_facts = infer_process_phase_event_facts(rows, source_file_id="sha256:abc")

                self.assertEqual(resolution_facts[0]["confirmation_outcome"], "confirmed")
                self.assertEqual(event_facts[0]["process_phase_confirmed"], "pre_changeover_hold")
                self.assertEqual(event_facts[0]["phase_confirmation_state"], "posthoc_confirmed")

    def test_pre_changeover_hold_confirms_when_only_product_changes(self) -> None:
        rows = [
            _row(300, timestamp_utc="2026-06-25T00:00:00Z", product_no="100", mold_no="7"),
            _row(301, timestamp_utc="2026-06-25T00:00:01Z", product_no="100", mold_no="7"),
            _row(
                302,
                candidate_id="",
                phase="production_stable",
                timestamp_utc="2026-06-25T00:03:00Z",
                product_no="200",
                mold_no="7",
            ),
        ]

        event_facts = infer_process_phase_event_facts(rows, source_file_id="sha256:abc")

        self.assertEqual(event_facts[0]["process_phase_confirmed"], "pre_changeover_hold")
        self.assertEqual(event_facts[0]["phase_confirmation_state"], "posthoc_confirmed")
        self.assertEqual(
            event_facts[0]["confirmation_reason"],
            "pre_changeover_hold_candidate_confirmed_by_future_operator_context_changed",
        )

    def test_pre_changeover_hold_confirms_when_only_mold_changes(self) -> None:
        rows = [
            _row(400, timestamp_utc="2026-06-25T00:00:00Z", product_no="100", mold_no="7"),
            _row(401, timestamp_utc="2026-06-25T00:00:01Z", product_no="100", mold_no="7"),
            _row(
                402,
                candidate_id="",
                phase="production_stable",
                timestamp_utc="2026-06-25T00:03:00Z",
                product_no="100",
                mold_no="8",
            ),
        ]

        event_facts = infer_process_phase_event_facts(rows, source_file_id="sha256:abc")

        self.assertEqual(event_facts[0]["process_phase_confirmed"], "pre_changeover_hold")
        self.assertEqual(event_facts[0]["phase_confirmation_state"], "posthoc_confirmed")
        self.assertEqual(
            event_facts[0]["confirmation_reason"],
            "pre_changeover_hold_candidate_confirmed_by_future_operator_context_changed",
        )

    def test_general_idle_candidate_id_is_ignored_by_changeover_facts(self) -> None:
        rows = [
            _row(500, candidate_id="chg_idle", phase="idle_candidate", timestamp_utc="2026-06-25T00:00:00Z"),
            _row(501, candidate_id="chg_idle", phase="idle_candidate", timestamp_utc="2026-06-25T00:00:01Z"),
        ]

        resolution_facts = infer_changeover_candidate_resolution_facts(rows, source_file_id="sha256:abc")
        event_facts = infer_process_phase_event_facts(rows, source_file_id="sha256:abc")

        self.assertEqual(resolution_facts, [])
        self.assertEqual(event_facts, [])

    def test_lifecycle_candidate_confirms_terminal_production_stabilizing_phase(self) -> None:
        rows = [
            _row(600, candidate_id="chg_lifecycle", phase="die_change_candidate"),
            _row(601, candidate_id="chg_lifecycle", phase="setup_alignment_candidate"),
            _row(602, candidate_id="chg_lifecycle", phase="production_stabilizing"),
        ]

        resolution_facts = infer_changeover_candidate_resolution_facts(rows, source_file_id="sha256:abc")
        event_facts = infer_process_phase_event_facts(rows, source_file_id="sha256:abc")

        self.assertEqual(len(resolution_facts), 1)
        self.assertEqual(resolution_facts[0]["confirmation_outcome"], "confirmed")
        self.assertEqual(resolution_facts[0]["resolution_reason"], "production_stabilizing_mapped_posthoc")
        self.assertEqual(event_facts[0]["process_phase_confirmed"], "production_stabilizing")
        self.assertEqual(event_facts[0]["phase_confirmation_state"], "posthoc_confirmed")
    def test_same_candidate_id_across_noncontiguous_rows_is_one_lifecycle(self) -> None:
        rows = [
            {
                "changeover_candidate_id": "chg_repeat",
                "process_phase_candidate": "setup_candidate",
                "logger_service_instance_id": "logger-1",
                "sample_seq": "1",
                "timestamp_utc": "2026-06-25T00:00:00Z",
            },
            {
                "changeover_candidate_id": "chg_repeat",
                "process_phase_candidate": "setup_candidate",
                "logger_service_instance_id": "logger-1",
                "sample_seq": "2",
                "timestamp_utc": "2026-06-25T00:00:01Z",
            },
            {
                "changeover_candidate_id": "",
                "process_phase_candidate": "production_stable",
                "logger_service_instance_id": "logger-1",
                "sample_seq": "3",
                "timestamp_utc": "2026-06-25T00:00:02Z",
            },
            {
                "changeover_candidate_id": "chg_repeat",
                "process_phase_candidate": "setup_candidate",
                "logger_service_instance_id": "logger-1",
                "sample_seq": "4",
                "timestamp_utc": "2026-06-25T00:00:03Z",
            },
        ]

        resolution_facts = infer_changeover_candidate_resolution_facts(rows, source_file_id="sha256:abc")
        event_facts = infer_process_phase_event_facts(rows, source_file_id="sha256:abc")

        self.assertEqual(len(resolution_facts), 1)
        self.assertEqual(resolution_facts[0]["changeover_candidate_id"], "chg_repeat")
        self.assertEqual(resolution_facts[0]["sample_seq_start"], "1")
        self.assertEqual(resolution_facts[0]["sample_seq_end"], "4")
        self.assertEqual(len(event_facts), 1)
        self.assertEqual(event_facts[0]["source_changeover_candidate_id"], "chg_repeat")

    def test_stopped_after_production_without_future_evidence_does_not_create_candidate_fact(self) -> None:
        rows = [
            {
                "changeover_candidate_id": "",
                "process_segment_id": "seg_weak",
                "process_phase_candidate": "stopped_after_production_candidate",
                "temperature_expectedness_candidate": "expected_candidate",
                "Product_No_operator": "100",
                "Mold_No_operator": "7",
                "Count": "12",
                "logger_service_instance_id": "logger-1",
                "sample_seq": "700",
                "timestamp_utc": "2026-06-25T00:00:00Z",
            },
            {
                "changeover_candidate_id": "",
                "process_segment_id": "seg_after",
                "process_phase_candidate": "production_stable",
                "Product_No_operator": "100",
                "Mold_No_operator": "7",
                "Count": "12",
                "logger_service_instance_id": "logger-1",
                "sample_seq": "701",
                "timestamp_utc": "2026-06-25T00:02:00Z",
            },
        ]

        resolution_facts = infer_changeover_candidate_resolution_facts(rows, source_file_id="sha256:abc")
        event_facts = infer_process_phase_event_facts(rows, source_file_id="sha256:abc")

        self.assertEqual(resolution_facts, [])
        self.assertEqual(event_facts, [])

    def test_stopped_after_production_confirms_with_future_evidence(self) -> None:
        rows = [
            {
                "changeover_candidate_id": "",
                "process_segment_id": "seg_weak",
                "process_phase_candidate": "stopped_after_production_candidate",
                "temperature_expectedness_candidate": "expected_candidate",
                "Product_No_operator": "100",
                "Mold_No_operator": "7",
                "Count": "12",
                "logger_service_instance_id": "logger-1",
                "sample_seq": "800",
                "timestamp_utc": "2026-06-25T00:00:00Z",
            },
            {
                "changeover_candidate_id": "",
                "process_segment_id": "seg_reset",
                "process_phase_candidate": "setup_alignment_candidate",
                "Product_No_operator": "100",
                "Mold_No_operator": "7",
                "Count": "0",
                "logger_service_instance_id": "logger-1",
                "sample_seq": "801",
                "timestamp_utc": "2026-06-25T00:03:00Z",
            },
        ]

        resolution_facts = infer_changeover_candidate_resolution_facts(rows, source_file_id="sha256:abc")
        event_facts = infer_process_phase_event_facts(rows, source_file_id="sha256:abc")

        self.assertEqual(len(resolution_facts), 1)
        self.assertTrue(resolution_facts[0]["changeover_candidate_id"].startswith("chg_"))
        self.assertEqual(resolution_facts[0]["confirmation_outcome"], "confirmed")
        self.assertEqual(
            resolution_facts[0]["resolution_reason"],
            "stopped_after_production_candidate_confirmed_by_future_count_reset_to_0",
        )
        self.assertEqual(len(event_facts), 1)
        self.assertEqual(event_facts[0]["source_changeover_candidate_id"], resolution_facts[0]["changeover_candidate_id"])
        self.assertEqual(event_facts[0]["process_phase_confirmed"], "pre_changeover_hold")
        self.assertEqual(event_facts[0]["phase_confirmation_state"], "posthoc_confirmed")

    def test_legacy_possible_pre_changeover_hold_confirms_with_future_evidence(self) -> None:
        rows = [
            {
                "changeover_candidate_id": "",
                "process_segment_id": "seg_legacy",
                "process_phase_candidate": "possible_pre_changeover_hold",
                "temperature_expectedness_candidate": "unknown",
                "Product_No_operator": "100",
                "Mold_No_operator": "7",
                "Count": "12",
                "logger_service_instance_id": "logger-1",
                "sample_seq": "900",
                "timestamp_utc": "2026-06-25T00:00:00Z",
            },
            {
                "changeover_candidate_id": "",
                "process_segment_id": "seg_reset",
                "process_phase_candidate": "setup_alignment_candidate",
                "Product_No_operator": "100",
                "Mold_No_operator": "7",
                "Count": "0",
                "logger_service_instance_id": "logger-1",
                "sample_seq": "901",
                "timestamp_utc": "2026-06-25T00:03:00Z",
            },
        ]

        resolution_facts = infer_changeover_candidate_resolution_facts(rows, source_file_id="sha256:abc")
        event_facts = infer_process_phase_event_facts(rows, source_file_id="sha256:abc")

        self.assertEqual(len(resolution_facts), 1)
        self.assertEqual(resolution_facts[0]["confirmation_outcome"], "confirmed")
        self.assertEqual(len(event_facts), 1)
        self.assertEqual(event_facts[0]["process_phase_confirmed"], "pre_changeover_hold")
if __name__ == "__main__":
    unittest.main()
