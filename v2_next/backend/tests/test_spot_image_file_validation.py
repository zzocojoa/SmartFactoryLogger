import csv
import hashlib
import io
import json
import os
import stat
import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

from PIL import Image

from scripts.validate_spot_image_files import inspect_image_file


class SpotImageFileValidationTests(unittest.TestCase):
    def test_shared_fact_reader_rejects_concatenated_segments(self) -> None:
        from scripts.persistence_audit_inputs import read_trace_segment

        with tempfile.TemporaryDirectory() as directory:
            paths = [Path(directory) / f"{seq}.trace.jsonl" for seq in (1, 2)]
            records = [{"kind": "image_producer_start"}, {"kind": "image_producer_stop"}]
            for seq, (path, record) in enumerate(zip(paths, records, strict=True), start=1):
                header = {"schema_version": 1, "producer_instance_id": "producer",
                          "writer_instance_id": "writer", "segment_id": seq}
                path.write_bytes(b"".join((json.dumps(line) + "\n").encode("utf-8") for line in (header, record)))
                identity, loaded, snapshot = read_trace_segment(path)
                self.assertEqual(identity, ("producer", "writer", seq))
                self.assertEqual(loaded, [record])
                self.assertEqual(snapshot["sha256"], hashlib.sha256(path.read_bytes()).hexdigest())
            joined = Path(directory) / "joined.trace.jsonl"
            joined.write_bytes(b"".join(path.read_bytes() for path in paths))
            with self.assertRaisesRegex(ValueError, "unexpected_trace_segment_header"):
                read_trace_segment(joined)

    def test_trace_readers_keep_pending_and_changed_files_out_of_evidence(self) -> None:
        from backend.FacilityData.persistence_validation import validate_csv_persistence_trace
        from scripts.persistence_audit_inputs import read_trace_segment
        from scripts.validate_persistence_outputs import audit_temperature_outputs
        from scripts.validate_spot_image_files import audit_image_trace

        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            path = root / "input.trace.jsonl"
            pending = root / ".input.pending"
            entries = ({"schema_version": 1, "producer_instance_id": "producer",
                        "writer_instance_id": "writer", "segment_id": 1}, {"kind": "producer_start"})
            contents = b"".join((json.dumps(line) + "\n").encode("utf-8") for line in entries)
            pending.write_bytes(contents)
            with self.assertRaisesRegex(ValueError, "unpublished_trace_segment"):
                read_trace_segment(pending)
            rejected = validate_csv_persistence_trace([pending])
            self.assertIn("unpublished_trace_segment", rejected["issues"])
            self.assertEqual(rejected["record_count"], 0)
            temperature = audit_temperature_outputs([], [pending])
            self.assertEqual(temperature["status"], "INCOMPLETE")
            self.assertIn("unpublished_trace_segment", temperature["issues"])
            self.assertEqual(audit_image_trace([pending])["issue_counts"]["unpublished_trace_segment"], 1)
            self.assertEqual(pending.read_bytes(), contents)

            open_file = Path.open

            def replace_on_read(target, mode="r", *args, **kwargs):
                if target == path and mode == "rb":
                    with open_file(target, "ab") as handle:
                        handle.write(b"{}\n")
                return open_file(target, mode, *args, **kwargs)

            path.write_bytes(contents)
            with patch.object(Path, "open", replace_on_read):
                with self.assertRaisesRegex(ValueError, "trace_changed_during_read"):
                    read_trace_segment(path)
            path.write_bytes(contents)
            with patch.object(Path, "open", replace_on_read):
                rejected = validate_csv_persistence_trace([path])
            self.assertIn("trace_changed_during_read", rejected["issues"])
            self.assertEqual(rejected["record_count"], 0)

            original_lstat = Path.lstat

            def reparse_parent(target):
                if target == root:
                    return SimpleNamespace(st_mode=stat.S_IFDIR, st_file_attributes=stat.FILE_ATTRIBUTE_REPARSE_POINT)
                return original_lstat(target)

            with (patch.object(Path, "lstat", reparse_parent),
                  patch.object(Path, "open", side_effect=AssertionError("linked input was opened"))):
                with self.assertRaisesRegex(ValueError, "symlink_or_reparse_point"):
                    read_trace_segment(path)
                rejected = validate_csv_persistence_trace([path])
            self.assertIn("symlink_or_reparse_point", rejected["issues"])
            self.assertEqual(rejected["record_count"], 0)

    def test_corrupt_pack_never_indexes_a_provisional_failure_record(self) -> None:
        from scripts.persistence_trace_container import TraceContainerWriter
        from scripts.persistence_audit_inputs import read_trace_segments
        from scripts.validate_spot_image_files import audit_image_trace
        with tempfile.TemporaryDirectory() as folder:
            root = Path(folder)
            writer = TraceContainerWriter(root/'image', 'image')
            for sequence in (1, 2):
                writer.append({'kind': 'image_disposition_range', 'scope_id': 'scope',
                               'first_producer_seq': sequence, 'last_producer_seq': sequence,
                               'status': 'REJECTED_FULL', 'reason': 'fixture'})
                self.assertTrue(writer.flush(force=True))
            active, = writer.root.glob('*.open')
            with self.assertRaisesRegex(ValueError, 'unpublished_trace_segment'):
                list(read_trace_segments(active))
            self.assertTrue(writer.seal())
            pack, = writer.root.glob('*.tracepack')
            valid = audit_image_trace([pack])
            self.assertEqual(valid['issue_counts']['recorded_image_admission_rejection'], 2)
            self.assertEqual(len(valid['image_trace_inputs']), 1)
            broken = root/'corrupt.tracepack'
            broken.write_bytes(pack.read_bytes()[:-1])
            found = audit_image_trace([broken])
            self.assertIn('container_incomplete', found['issue_counts'])
            self.assertNotIn('recorded_image_admission_rejection', found['issue_counts'])
            self.assertEqual(found['image_trace_inputs'], [])

    @staticmethod
    def make_copy(directory: Path) -> tuple[Path, Path, Path]:
        root = directory / "copy"
        capture = root / "spot_images"
        capture.mkdir(parents=True)
        image = capture / "recorded.jpg"
        Image.new("RGB", (8, 8), "blue").save(image)
        fact = root / "spot_image_fact.csv"
        with fact.open("w", encoding="utf-8-sig", newline="") as handle:
            writer = csv.writer(handle)
            writer.writerow(["spot_image_capture_id", "spot_image_path", "spot_image_sha256", "spot_image_size_bytes"])
            writer.writerow(["capture-1", "spot_images/recorded.jpg", hashlib.sha256(image.read_bytes()).hexdigest(), image.stat().st_size])
        return fact, capture, image

    def test_trace_checks_original_row_and_generation_with_unchanged_inputs(self) -> None:
        from scripts.validate_spot_image_files import audit_image_files

        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            fact, capture, image = self.make_copy(root)
            with fact.open("r", encoding="utf-8-sig", newline="") as stream:
                rows = list(csv.reader(stream))
            evidence = json.dumps({
                "contract_version": "SPOT_IMAGE_FACT_ROW_CONTENT_V1",
                "columns": rows[0], "values": rows[1],
            }, ensure_ascii=False, sort_keys=True, separators=(",", ":")).encode("utf-8")
            identity = {"capture_id": "capture-1", "scope_id": "scope-1"}
            destinations = [["image_fact", "a" * 64], ["image_jpeg", "b" * 64]]
            original_binding = {**identity, "config_generation": 4, "destinations": destinations}

            def output(digest, revision=1, state="DATA_WRITTEN_EVIDENCE_PENDING"):
                return {"revision": revision, "state": state, "output_payload_hash": digest,
                        "file_identity": [1, 2, 32, 4] if digest else None}

            jpeg = output(hashlib.sha256(image.read_bytes()).hexdigest())
            result = {"kind": "image_output_result", **original_binding, "source_payload_hash": "c" * 64,
                      "outputs": {"image_fact": output(hashlib.sha256(evidence).hexdigest(), 2),
                                  "image_jpeg": {**jpeg, "state": "COMMITTED"}}}
            deferred = {**result, "outputs": {
                "image_fact": output(None, state="RECOVERY_PENDING"), "image_jpeg": jpeg}}
            trace = root / "trace.jsonl"
            baseline = [
                {"schema_version": 1, "producer_instance_id": "producer", "writer_instance_id": "writer", "segment_id": 1},
                {"kind": "image_acquisition", **identity, "producer_seq": 7},
                {"kind": "image_admission_binding", **original_binding, "producer_seq": 7,
                 "required_sinks": ["image_fact", "image_jpeg"]},
                deferred,
            ]

            def write_trace(*extra):
                trace.write_text("".join(json.dumps(item) + "\n" for item in (*baseline, *extra)), encoding="utf-8")

            write_trace(result)
            originals = {entry: entry.read_bytes() for entry in (fact, image, trace)}
            verified = audit_image_files(fact, capture, root / "verified", trace_paths=(trace,))
            self.assertEqual(verified["status"], "PASS")
            self.assertEqual(verified["image_trace_gate"], "VERIFIED")
            self.assertEqual(verified["trace_matched_fact_rows"], 1)
            self.assertEqual(verified["full_data_gate"], "NOT_EVALUATED")
            self.assertEqual(originals, {entry: entry.read_bytes() for entry in originals})

            reordered = [values[::-1] for values in rows]
            with fact.open("w", encoding="utf-8-sig", newline="") as stream:
                csv.writer(stream).writerows(reordered)
            legacy = audit_image_files(fact, capture, root / "legacy")
            self.assertEqual(legacy["status"], "PASS")
            mismatch = audit_image_files(fact, capture, root / "mismatch", trace_paths=(trace,))
            self.assertEqual(mismatch["status"], "FAIL")
            self.assertIn("image_fact_output_hash_mismatch", mismatch["issue_counts"])
            fact.write_bytes(originals[fact])

            write_trace({**result, "config_generation": 5})
            wrong_generation = audit_image_files(fact, capture, root / "generation", trace_paths=(trace,))
            self.assertEqual(wrong_generation["image_trace_gate"], "FAIL")
            self.assertIn("image_output_binding_mismatch", wrong_generation["issue_counts"])

            write_trace(result, {**result, "outputs": {**result["outputs"], "image_jpeg": output("d" * 64)}})
            conflict = audit_image_files(fact, capture, root / "conflict", trace_paths=(trace,))
            self.assertEqual(conflict["image_trace_gate"], "FAIL")
            self.assertIn("conflicting_image_output_revision", conflict["issue_counts"])

    def test_duplicate_fact_is_failure_and_checked_file_count_is_unique(self) -> None:
        from scripts.validate_spot_image_files import audit_image_files

        with tempfile.TemporaryDirectory() as directory:
            fact, capture, _ = self.make_copy(Path(directory))
            lines = fact.read_text(encoding="utf-8-sig").splitlines()
            fact.write_text("\n".join([*lines, lines[1]]) + "\n", encoding="utf-8-sig")
            result = audit_image_files(fact, capture, Path(directory) / "result")
            self.assertEqual(result["status"], "FAIL")
            self.assertEqual(result["issue_counts"]["duplicate_capture_id_or_path"], 1)
            self.assertEqual(result["fact_row_count"], 2)
            self.assertEqual(result["checked_file_count"], 1)

    @unittest.skipUnless(os.name == "nt", "Windows path identity regression")
    def test_windows_case_alias_is_one_file_and_duplicate_reference(self) -> None:
        from scripts.validate_spot_image_files import audit_image_files

        with tempfile.TemporaryDirectory() as directory:
            fact, capture, _ = self.make_copy(Path(directory))
            lines = fact.read_text(encoding="utf-8-sig").splitlines()
            alias = lines[1].replace("capture-1", "capture-2").replace("spot_images/recorded.jpg", "SPOT_IMAGES/RECORDED.JPG")
            fact.write_text("\n".join([*lines, alias]) + "\n", encoding="utf-8-sig")
            result = audit_image_files(fact, capture, Path(directory) / "result")
            self.assertEqual(result["status"], "FAIL")
            self.assertEqual(result["checked_file_count"], 1)
            self.assertEqual(result["issue_counts"]["duplicate_capture_id_or_path"], 1)

    def test_audit_checks_reverse_reference_and_keeps_inputs_unchanged(self) -> None:
        from scripts.validate_spot_image_files import audit_image_files

        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory) / "copy"
            capture = root / "spot_images"
            capture.mkdir(parents=True)
            image = capture / "recorded.jpg"
            Image.new("RGB", (8, 8), "blue").save(image)
            orphan = capture / "orphan.jpg"
            orphan.write_bytes(image.read_bytes())
            fact = root / "spot_image_fact.csv"
            with fact.open("w", encoding="utf-8-sig", newline="") as handle:
                writer = csv.writer(handle)
                writer.writerow(["spot_image_capture_id", "spot_image_path", "spot_image_sha256", "spot_image_size_bytes"])
                writer.writerow(["capture-1", "spot_images/recorded.jpg", hashlib.sha256(image.read_bytes()).hexdigest(), image.stat().st_size])
            before = {str(path): path.read_bytes() for path in (fact, image, orphan)}
            result = audit_image_files(fact, capture, Path(directory) / "result")
            self.assertEqual(result["status"], "FAIL")
            self.assertEqual(result["orphan_file_count"], 1)
            self.assertEqual(result["checked_file_count"], 2)
            self.assertEqual(result["fact_row_count"], 1)
            self.assertEqual(result["full_data_gate"], "NOT_EVALUATED")
            self.assertEqual(before, {str(path): path.read_bytes() for path in (fact, image, orphan)})

    def test_matching_hash_does_not_hide_truncated_pixels(self) -> None:
        buffer = io.BytesIO()
        Image.new("RGB", (64, 64), "red").save(buffer, format="JPEG")
        payload = buffer.getvalue()[:-10]
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "truncated.jpg"
            path.write_bytes(payload)
            result = inspect_image_file(path, hashlib.sha256(payload).hexdigest(), len(payload))
        self.assertEqual(result["status"], "FAIL")
        self.assertIn("decode_failed", result["issues"])

    def test_healthy_copy_passes_only_image_scope_and_output_cannot_be_reused(self) -> None:
        from scripts.validate_spot_image_files import audit_image_files

        with tempfile.TemporaryDirectory() as directory:
            fact, capture, _ = self.make_copy(Path(directory))
            output = Path(directory) / "result"
            result = audit_image_files(fact, capture, output)
            self.assertEqual(result["status"], "PASS")
            self.assertEqual(result["full_data_gate"], "NOT_EVALUATED")
            self.assertEqual(result["issue_counts"], {})
            self.assertEqual(result["checked_file_count"], result["inventory_file_count"])
            self.assertEqual(json.loads((output / "summary.json").read_text()), result)
            with self.assertRaises(FileExistsError):
                audit_image_files(fact, capture, output)
            with self.assertRaisesRegex(ValueError, "outside_input_copy"):
                audit_image_files(fact, capture, capture.parent / "result")

    def test_actual_hash_and_size_are_compared_with_recorded_values(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            _, _, image = self.make_copy(Path(directory))
            result = inspect_image_file(image, "0" * 64, image.stat().st_size + 1)
            self.assertEqual(set(result["issues"]), {"sha256_mismatch", "size_mismatch"})
            self.assertEqual(result["status"], "FAIL")

    def test_unsafe_paths_do_not_read_outside_copy(self) -> None:
        from scripts.validate_spot_image_files import audit_image_files, sha256_file

        for path_text in ["../outside.jpg", "/outside.jpg", "C:\\outside.jpg", "\\\\server\\share\\x.jpg", "spot_images/x.jpg:stream"]:
            with self.subTest(path=path_text), tempfile.TemporaryDirectory() as directory:
                fact, capture, _ = self.make_copy(Path(directory))
                text = fact.read_text(encoding="utf-8-sig").replace("spot_images/recorded.jpg", path_text)
                fact.write_text(text, encoding="utf-8-sig")
                with patch("scripts.validate_spot_image_files.sha256_file", wraps=sha256_file) as hashing:
                    result = audit_image_files(fact, capture, Path(directory) / "result")
                self.assertEqual(result["status"], "FAIL")
                self.assertIn("unsafe_image_path", result["issue_counts"])
                self.assertFalse(any("outside.jpg" in str(call.args[0]) for call in hashing.call_args_list))

    def test_changed_copy_is_rejected_even_if_size_and_mtime_are_restored(self) -> None:
        from scripts.validate_spot_image_files import audit_image_files

        with tempfile.TemporaryDirectory() as directory:
            fact, capture, image = self.make_copy(Path(directory))
            before = image.stat()

            def change_after_inspection(*args):
                result = inspect_image_file(*args)
                data = bytearray(image.read_bytes())
                data[-12] ^= 1
                image.write_bytes(data)
                os.utime(image, ns=(before.st_atime_ns, before.st_mtime_ns))
                return result

            with patch("scripts.validate_spot_image_files.inspect_image_file", side_effect=change_after_inspection):
                result = audit_image_files(fact, capture, Path(directory) / "result")
            self.assertEqual(result["status"], "FAIL")
            self.assertIn("inventory_changed", result["issue_counts"])

    def test_every_animation_frame_is_decoded(self) -> None:
        buffer = io.BytesIO()
        Image.new("RGB", (16, 16), "red").save(
            buffer, format="GIF", save_all=True,
            append_images=[Image.new("RGB", (16, 16), "blue")],
        )
        payload = buffer.getvalue()
        with tempfile.TemporaryDirectory() as directory:
            image = Path(directory) / "two-frames.gif"
            image.write_bytes(payload)
            result = inspect_image_file(image, hashlib.sha256(payload).hexdigest(), len(payload))
        self.assertEqual(result["status"], "PASS")
        self.assertEqual(result["decoded_frames"], 2)

    def test_missing_image_is_failure_and_not_an_orphan(self) -> None:
        from scripts.validate_spot_image_files import audit_image_files

        with tempfile.TemporaryDirectory() as directory:
            fact, capture, image = self.make_copy(Path(directory))
            image.unlink()
            result = audit_image_files(fact, capture, Path(directory) / "result")
            self.assertEqual(result["status"], "FAIL")
            self.assertEqual(result["issue_counts"]["missing_file"], 1)
            self.assertEqual(result["orphan_file_count"], 0)


if __name__ == "__main__":
    unittest.main()
