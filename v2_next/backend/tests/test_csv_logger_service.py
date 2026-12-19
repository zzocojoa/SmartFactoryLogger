import asyncio
import csv
import hashlib
import io
import json
from contextlib import ExitStack, contextmanager
import os
from pathlib import Path
import queue
import shutil
import stat
import subprocess
import sys
import threading
import time
import tracemalloc
from typing import Any
import unittest
from uuid import uuid4
from unittest.mock import patch
from starlette.requests import Request
from starlette.responses import Response
from backend.FacilityData.persistence_identity import CSV_PERSISTENCE_IDENTITY_WORKSPACE
from backend.FacilityData.persistence_validation import validate_csv_persistence_trace
from backend.FacilityData.persistence_pressure import StoragePressureController
from backend.FacilityData.metadata_publication import MetadataFile

_TEST_ROOT = Path(__file__).resolve().parents[2]
_TEST_APPDATA_ROOT = _TEST_ROOT / ".tmp_test_appdata"
_TEST_TEMP_ROOT = _TEST_ROOT / ".tmp_test_temp"
_TEST_CONFIG_PATH = _TEST_APPDATA_ROOT / "config.ini"

os.environ.setdefault("APPDATA", str(_TEST_APPDATA_ROOT))
os.environ.setdefault("SFL_CONFIG_PATH", str(_TEST_CONFIG_PATH))


@contextmanager
def _override_test_env(key: str, value: str):
    # Restoring all of os.environ via patch.dict loses empty native environment
    # values on Windows. Preserve unrelated inherited Git configuration.
    previous = os.environ.get(key)
    os.environ[key] = value
    try:
        yield
    finally:
        if previous is None:
            os.environ.pop(key, None)
        else:
            os.environ[key] = previous


def _check_writable_temp_root(temp_root: Path) -> tuple[bool, str]:
    try:
        temp_root.mkdir(parents=True, exist_ok=True)
        probe_dir = temp_root / ".probe_dir"
        probe_dir.mkdir(parents=True, exist_ok=True)
        probe_path = probe_dir / ".probe_write.txt"
        probe_path.write_text("ok", encoding="utf-8")
        probe_path.unlink(missing_ok=True)
        if probe_dir.exists():
            shutil.rmtree(probe_dir)
    except PermissionError as exc:
        return False, f"temp root permission denied: {exc}"
    except OSError as exc:
        return False, f"temp root not writable: {exc}"
    return True, ""


def _remove_readonly_test_artifact(function: Any, path: str, _exc_info: Any) -> None:
    os.chmod(path, stat.S_IWRITE)
    function(path)


_TEMP_ROOT_READY, _TEMP_ROOT_REASON = _check_writable_temp_root(_TEST_TEMP_ROOT)

from backend.FacilityData.repository import CSVLoggerService, V2_CSV_COLUMNS
from backend.FacilityData.schemas import FactoryData
from backend import config
from backend import version as backend_version
from backend.version import __version__, get_runtime_info

try:
    from backend import app as backend_app
except Exception:
    backend_app = None


class CSVLoggerServiceTests(unittest.TestCase):
    def test_csv_prefix_profile_matches_raw_csv_records_without_scanning_tail(self) -> None:
        import itertools
        from backend.FacilityData.spot_observation_fact import _summary_csv_record_profile, _SummaryCsvPrefixRaw

        # Independent stdlib reader counts the physical lines actually used.
        class Lines:
            def __init__(self, value):
                self.text = io.StringIO(value, newline="")
                self.bytes = 0

            def __iter__(self):
                return self

            def __next__(self):
                line = self.text.readline()
                if not line:
                    raise StopIteration
                self.bytes += len(line.encode("utf-8"))
                return line

        samples = itertools.chain(
            ("".join(values) for size in range(5) for values in itertools.product('a,"\r\n', repeat=size)),
            ['é,汉\n😀,é\r\n' + "z" * 10000, '\n\r\n😀', '"é\r\n汉","a""😀"\rZ\n',
             '\ufeffa,b\n1,2\n', '\ufeff', '"' + 'x' * 4095 + '\r\n' + 'y' * 4096 + '"\r\nnext\n'])
        for value in samples:
            encoded = value.encode("utf-8")
            bom = value.startswith("\ufeff")
            for limit in (1, 2):
                lines = Lines(value[1:] if bom else value)
                reference = csv.reader(lines)
                expected = [next(reference, None) for _ in range(limit)]
                raw = io.BytesIO(encoded)
                _summary_csv_record_profile(raw, max_records=limit)
                extent = raw.tell()
                self.assertEqual(extent, lines.bytes + (3 if bom else 0), (value[:100], limit))
                raw.seek(0)
                view = _SummaryCsvPrefixRaw(raw, extent)
                with io.TextIOWrapper(io.BufferedReader(view), encoding="utf-8-sig", newline="") as text:
                    self.assertEqual(list(csv.reader(text)), [row for row in expected if row is not None])
                self.assertFalse(raw.closed, "The extent view must not own the actual source close")
                raw.close()

    def test_csv_prefix_reopens_actual_admitted_large_fields_without_changing_bytes(self) -> None:
        from backend.FacilityData.persistence_payload import csv_parser_field_limit

        for character in ("X", "é", "😀"):
            with self.subTest(character=character), self.create_temp_dir() as root:
                service = self.create_service(root, True, csv_v1_enabled=False, csv_v2_enabled=True)
                service.apply_config(csv_v2_sidecar_enabled=False, csv_v2_operational_fields_enabled=False,
                                     csv_v2_temperature_hardening_enabled=False)
                value = character * (1024**2)
                data = self.create_data("2026-03-09T07:20:25.000", 30.0)
                data.operator_metadata_missing_fields = [value]
                with patch.object(config, "SPOT_OBSERVATION_FACT_ENABLED", False), \
                        patch.object(config, "SPOT_IMAGE_CAPTURE_ENABLED", False):
                    service.start()
                    try:
                        self.assertEqual(service.enqueue_detailed(data)["status"], "ACCEPTED")
                    finally:
                        self.assertTrue(service.stop(timeout_sec=15))
                path, = self.list_v2_files(root)
                original, previous_limit = path.read_bytes(), csv.field_size_limit()
                self.assertTrue(service._v2_header_matches_current_schema(path))
                self.assertTrue(service._v2_header_matches_known_schema(path))
                self.assertEqual(csv.field_size_limit(), previous_limit)
                self.assertEqual(path.read_bytes(), original)
                self.assertEqual(service.get_runtime_state()["pending_payload_bytes"], 0)
                with path.open(encoding="utf-8-sig", newline="") as handle, \
                        csv_parser_field_limit(len(original)):
                    self.assertEqual(next(csv.DictReader(handle))["operator_metadata_missing_fields"], value)

    def test_csv_prefix_all_prechecks_refuse_full_pool_before_opening_source(self) -> None:
        from backend.FacilityData.repository import CSV_PENDING_PAYLOAD_BYTE_LIMIT, CSVOutputBudgetExceeded

        with self.create_temp_dir() as root:
            service, path, metadata = self._seed_v2_compatibility_metadata(root)
            original = {p: p.read_bytes() for p in (path, metadata)}
            opened = []
            original_open = Path.open

            def observed_open(file, *args, **kwargs):
                opened.append(file)
                return original_open(file, *args, **kwargs)

            checks = (lambda: service._v2_header_matches_current_schema(path),
                      lambda: service._v2_header_matches_known_schema(path),
                      lambda: service._v2_rollover_path_for_contract(path, service._get_active_v2_contract()))
            with service._reserve_csv_output(CSV_PENDING_PAYLOAD_BYTE_LIMIT), patch.object(Path, "open", observed_open):
                for check in checks:
                    with self.assertRaises(CSVOutputBudgetExceeded):
                        check()
            self.assertEqual(opened, [])
            self.assertEqual(service.get_runtime_state()["pending_payload_bytes"], 0)
            self.assertEqual({p: p.read_bytes() for p in original}, original)

    def test_csv_prefix_preflight_and_decoder_only_read_required_records(self) -> None:
        with self.create_temp_dir() as root:
            service, path, _ = self._seed_v2_compatibility_metadata(root)
            prefix = path.read_bytes()
            # Invalid/huge later rows cannot affect a header/first-row check.
            path.write_bytes(prefix + b'\xff,"' + b"z" * (5 * 1024**2))
            original = path.read_bytes()
            opened, reads = [], []
            original_open = Path.open

            class Reader:
                def __init__(self, handle):
                    self.handle = handle

                def __getattr__(self, name):
                    return getattr(self.handle, name)

                def read(self, size=-1):
                    reads.append((self.handle.tell(), size, service.get_runtime_state()["pending_payload_bytes"]))
                    return self.handle.read(size)

                def readinto(self, target):
                    reads.append((self.handle.tell(), len(target), service.get_runtime_state()["pending_payload_bytes"]))
                    return self.handle.readinto(target)

            def observed_open(file, mode="r", *args, **kwargs):
                handle = original_open(file, mode, *args, **kwargs)
                if file == path and "r" in mode:
                    opened.append(Reader(handle))
                    return opened[-1]
                return handle

            with patch.object(Path, "open", observed_open):
                self.assertTrue(service._v2_header_matches_current_schema(path))
            self.assertEqual(len(opened), 1)
            self.assertTrue(opened[0].closed)
            self.assertTrue(reads)
            self.assertTrue(all(size >= 0 and charge > 0 for _, size, charge in reads))
            self.assertLessEqual(max(start + size for start, size, _ in reads), len(prefix) + 4096)
            self.assertLessEqual(sum(size for _, size, _ in reads), len(prefix) * 2 + 4099)
            self.assertEqual(path.read_bytes(), original)
            self.assertEqual(service.get_runtime_state()["pending_payload_bytes"], 0)

    def test_csv_prefix_preserves_blank_first_record_and_header_only_semantics(self) -> None:
        with self.create_temp_dir() as root:
            service = self.create_service(root, True, csv_v1_enabled=False, csv_v2_enabled=True)
            service.apply_config(csv_v2_sidecar_enabled=False, csv_v2_operational_fields_enabled=False,
                                 csv_v2_temperature_hardening_enabled=False)
            path = root / "source.csv"
            contract = service._get_active_v2_contract()
            for ending in ("\r", "\n", "\r\n"):
                header = ",".join(contract.columns) + ending
                for body, expected in ((header, True), (header + ending + "wrong,ignored" + ending, True),
                                       (header + "wrong,version" + ending, False), (ending + header, False)):
                    with self.subTest(ending=ending, body=body[:30]):
                        path.write_bytes(body.encode("utf-8"))
                        self.assertEqual(service._v2_header_matches_current_schema(path), expected)

    def test_csv_prefix_uncertain_source_close_retains_credit_and_blocks_reuse(self) -> None:
        for after_close in (False, True):
            with self.subTest(after_close=after_close), self.create_temp_dir() as root:
                service, path, metadata = self._seed_v2_compatibility_metadata(root)
                original = {p: p.read_bytes() for p in (path, metadata)}
                readers = []
                original_open = Path.open

                class Reader:
                    def __init__(self, handle):
                        self.handle = handle
                        self.close_calls = 0

                    def __getattr__(self, name):
                        return getattr(self.handle, name)

                    def close(self):
                        self.close_calls += 1
                        if after_close:
                            self.handle.close()
                        raise OSError("injected prefix raw close uncertainty")

                def observed_open(file, mode="r", *args, **kwargs):
                    handle = original_open(file, mode, *args, **kwargs)
                    if file == path and "r" in mode:
                        readers.append(Reader(handle))
                        return readers[-1]
                    return handle

                try:
                    with patch.object(Path, "open", observed_open):
                        with self.assertRaises(OSError) as caught:
                            service._v2_header_matches_current_schema(path)
                        self.assertIsNone(caught.exception.__context__)
                        state = service.get_runtime_state()
                        self.assertEqual(state["csv_prefix_read_unresolved_count"], 1)
                        self.assertEqual(state["csv_prefix_read_unclosed_source_count"], int(not after_close))
                        self.assertEqual(state["pending_payload_bytes"] > 0, not after_close)
                        self.assertEqual(path in service._csv_prefix_read_reservations, not after_close)
                        self.assertFalse(service.stop())
                        with self.assertRaises(OSError):
                            service._v2_header_matches_current_schema(path)
                        with self.assertRaisesRegex(RuntimeError, "prefix reader cleanup"):
                            service.start()
                        self.assertEqual(len(readers), 1)
                        self.assertEqual(readers[0].close_calls, 1)
                    self.assertFalse(service._csv_sidecar_generations)
                    self.assertFalse(service._csv_sidecar_receipts)
                    self.assertEqual({p: p.read_bytes() for p in original}, original)
                finally:
                    for reader in readers:
                        reader.handle.close()
                    for reservation in service._csv_prefix_read_reservations.values():
                        reservation.close()

    def test_csv_prefix_parse_error_releases_error_contents_before_refund(self) -> None:
        import gc
        import weakref

        with self.create_temp_dir() as root:
            service, path, _ = self._seed_v2_compatibility_metadata(root)
            original, previous_limit = path.read_bytes(), csv.field_size_limit()
            documents, refunds = [], []
            reserve = service._reserve_csv_output

            class Document(str):
                pass

            class FailedReader:
                def __next__(self):
                    content = Document("X" * (1024**2))
                    documents.append(weakref.ref(content))
                    raise ValueError(content)

            @contextmanager
            def observed_reserve(size, **kwargs):
                with reserve(size, **kwargs):
                    try:
                        yield
                    finally:
                        gc.collect()
                        refunds.append(all(document() is None for document in documents))

            with patch.object(service, "_reserve_csv_output", observed_reserve), \
                    patch.object(csv, "reader", side_effect=lambda *_args, **_kwargs: FailedReader()):
                with self.assertRaises(OSError) as caught:
                    service._v2_header_matches_current_schema(path)
            self.assertIsNone(caught.exception.__context__)
            self.assertIsNone(caught.exception.__cause__)
            self.assertEqual(len(documents), 1)
            self.assertTrue(refunds and all(refunds))
            self.assertEqual(csv.field_size_limit(), previous_limit)
            self.assertEqual(service.get_runtime_state()["pending_payload_bytes"], 0)
            self.assertEqual(path.read_bytes(), original)

    def test_csv_prefix_text_close_failure_keeps_the_entire_chain_until_manual_cleanup(self) -> None:
        from backend.FacilityData import repository

        for after_close in (False, True):
            with self.subTest(after_close=after_close), self.create_temp_dir() as root:
                service, path, _ = self._seed_v2_compatibility_metadata(root)
                original, wrappers = path.read_bytes(), []
                constructor = io.TextIOWrapper

                class Text:
                    def __init__(self, handle):
                        self.handle = handle
                        self.close_calls = 0

                    def __getattr__(self, name):
                        return getattr(self.handle, name)

                    def close(self):
                        self.close_calls += 1
                        if after_close:
                            self.handle.close()
                        raise OSError("injected text close uncertainty")

                def observed_text(*args, **kwargs):
                    wrappers.append(Text(constructor(*args, **kwargs)))
                    return wrappers[-1]

                try:
                    with patch.object(repository.io, "TextIOWrapper", observed_text):
                        with self.assertRaises(OSError):
                            service._v2_header_matches_current_schema(path)
                    retained = service._csv_prefix_read_failures[path]
                    self.assertEqual(wrappers[0].close_calls, 1)
                    self.assertEqual(retained is not None, not after_close)
                    if retained is not None:
                        self.assertIs(retained[0], wrappers[0])
                        self.assertFalse(retained[-1].closed, "Do not close a child after its owner's close failed")
                    self.assertEqual(service.get_runtime_state()["pending_payload_bytes"] > 0, not after_close)
                    self.assertFalse(service.stop())
                    self.assertEqual(path.read_bytes(), original)
                finally:
                    for wrapper in wrappers:
                        wrapper.handle.close()
                    for handles in service._csv_prefix_read_failures.values():
                        for handle in handles or ():
                            if handle is not None and not handle.closed:
                                handle.close()
                    for reservation in service._csv_prefix_read_reservations.values():
                        reservation.close()

    def test_csv_prefix_parser_denial_closes_raw_without_allocating_reader(self) -> None:
        from backend.FacilityData.repository import CSV_PENDING_PAYLOAD_BYTE_LIMIT, CSVOutputBudgetExceeded
        from backend.FacilityData.spot_observation_fact import FACT_DIGEST_BUFFER_BYTES

        with self.create_temp_dir() as root:
            service, path, _ = self._seed_v2_compatibility_metadata(root)
            original, readers = path.read_bytes(), []
            original_open, original_reader = Path.open, csv.reader

            def observed_open(file, *args, **kwargs):
                result = original_open(file, *args, **kwargs)
                if file == path:
                    readers.append(result)
                return result

            with service._reserve_csv_output(CSV_PENDING_PAYLOAD_BYTE_LIMIT - FACT_DIGEST_BUFFER_BYTES - 3), \
                    patch.object(Path, "open", observed_open), patch.object(csv, "reader", wraps=original_reader) as parser:
                with self.assertRaises(CSVOutputBudgetExceeded):
                    service._v2_header_matches_current_schema(path)
                parser.assert_not_called()
            self.assertEqual(len(readers), 1)
            self.assertTrue(readers[0].closed)
            self.assertFalse(service._csv_prefix_read_failures)
            self.assertEqual(service.get_runtime_state()["pending_payload_bytes"], 0)
            self.assertEqual(path.read_bytes(), original)

    def test_csv_prefix_replaced_or_invalid_source_refuses_without_rollover(self) -> None:
        with self.create_temp_dir() as root:
            service, path, metadata = self._seed_v2_compatibility_metadata(root)
            original = {p: p.read_bytes() for p in (path, metadata)}
            saved, swapped = root / "preserved.csv", False
            original_open = Path.open

            def swapped_open(file, mode="r", *args, **kwargs):
                nonlocal swapped
                if file == path and "r" in mode and not swapped:
                    swapped = True
                    path.rename(saved)
                    path.write_bytes(b"foreign CSV\n")
                return original_open(file, mode, *args, **kwargs)

            with patch.object(Path, "open", swapped_open), self.assertRaises(OSError):
                service._v2_header_matches_current_schema(path)
            self.assertEqual(path.read_bytes(), b"foreign CSV\n")
            self.assertEqual(saved.read_bytes(), original[path])
            self.assertEqual(metadata.read_bytes(), original[metadata])
            self.assertFalse(service._csv_prefix_read_failures)
            path.write_bytes(b"\xffinvalid first record\n")
            previous_limit = csv.field_size_limit()
            with self.assertRaises(OSError) as caught:
                service._v2_header_matches_current_schema(path)
            self.assertIsNone(caught.exception.__context__)
            self.assertEqual(csv.field_size_limit(), previous_limit)
            self.assertEqual(service.get_runtime_state()["pending_payload_bytes"], 0)
            self.assertEqual(path.read_bytes(), b"\xffinvalid first record\n")
            self.assertEqual(set(root.glob("*.csv")), {path, saved})

    def test_manifest_csv_reader_mixed_width_rows_keep_independent_storage_bounds(self) -> None:
        # Flush while processing the same event instead of relying on the
        # scheduler to let formatting cross the regular flush deadline.
        with patch("backend.FacilityData.repository.CSV_FLUSH_INTERVAL_SECONDS", 0.0):
            for wide_fields in (["é😀"], ["😀" * (3 * 1024**2 // 4)] * 2):
                with self.subTest(wide_characters=sum(map(len, wide_fields))):
                    self._assert_manifest_mixed_width_contents(wide_fields)

    def _assert_manifest_mixed_width_contents(self, wide_fields) -> None:
        from backend.FacilityData.persistence_payload import csv_parser_field_limit

        with self.create_temp_dir() as tmp_dir:
            service = self.create_service(tmp_dir, True, csv_v1_enabled=False, csv_v2_enabled=True)
            service.apply_config(csv_v2_sidecar_enabled=True)
            fields_by_row = [["product_" + "X" * (2 * 1024**2), "mold_" + "Y" * (2 * 1024**2)], wide_fields]
            receipts = []
            service.start()
            try:
                for fields in fields_by_row:
                    data = self.create_data("2026-03-09T07:20:25.000", 30.0)
                    data.operator_metadata_missing_fields = fields
                    receipt = service.enqueue_detailed(data)
                    self.assertEqual(receipt["status"], "ACCEPTED")
                    receipts.append(receipt)
                    deadline = time.monotonic() + 10
                    while service.get_runtime_state()["pending_event_count"]:
                        self.assertLess(time.monotonic(), deadline)
                        time.sleep(.01)
                path, = self.list_v2_files(tmp_dir)
                original = path.read_bytes()
                self.assertTrue(service.stop(timeout_sec=30), "different records must not multiply each other's bounds")
                self.assertEqual(path.read_bytes(), original)
                state = service.get_runtime_state()
                self.assertEqual(state["csv_sidecar_write_failure_count"], 0)
                self.assertEqual(state["pending_payload_bytes"], 0)
                with csv_parser_field_limit(len(original)), path.open(encoding="utf-8-sig", newline="") as handle:
                    rows = list(csv.DictReader(handle))
                self.assertEqual(len(rows), 2)
                for index, row in enumerate(rows):
                    self.assertEqual(row["sample_seq"], str(index + 1))
                    self.assertEqual(row["logger_service_instance_id"], receipts[index]["producer_instance_id"])
                    self.assertEqual(row["operator_metadata_missing_fields"], ",".join(fields_by_row[index]))
                metadata = json.loads(path.with_suffix(".metadata.json").read_text(encoding="utf-8"))
                self.assertTrue(metadata["csv_closeout"]["finalized"])
                self.assertEqual(metadata["csv_closeout"]["final_persisted_sample_seq"], 2)
            finally:
                service.stop()

    def test_manifest_csv_reader_wide_admitted_rows_close_with_original_contents(self) -> None:
        from backend.FacilityData.persistence_payload import csv_parser_field_limit

        for character, count in (("é", 1024**2), ("😀", 1024**2 // 2)):
            with self.subTest(character=character), self.create_temp_dir() as tmp_dir:
                service = self.create_service(tmp_dir, True, csv_v1_enabled=False, csv_v2_enabled=True)
                service.apply_config(csv_v2_sidecar_enabled=True)
                fields = ["product_" + character * count, "mold_" + character * count]
                data = self.create_data("2026-03-09T07:20:25.000", 30.0)
                data.operator_metadata_missing_fields = fields
                service.start()
                try:
                    receipt = service.enqueue_detailed(data)
                    self.assertEqual(receipt["status"], "ACCEPTED")
                    deadline = time.monotonic() + 10
                    while service.get_runtime_state()["pending_event_count"]:
                        self.assertLess(time.monotonic(), deadline)
                        time.sleep(.01)
                    path, = self.list_v2_files(tmp_dir)
                    original = path.read_bytes()
                    limit = service.get_runtime_state()["pending_payload_byte_limit"]
                    reserve, peaks = service._reserve_csv_output, []

                    @contextmanager
                    def observed(amount):
                        with reserve(amount):
                            pending = service.get_runtime_state()["pending_payload_bytes"]
                            self.assertLessEqual(pending, limit)
                            peaks.append(pending)
                            yield

                    with patch.object(service, "_reserve_csv_output", observed):
                        self.assertTrue(service.stop(timeout_sec=30),
                                        "an admitted stored Unicode row must finish within the owner budget")
                    self.assertTrue(peaks)
                    state = service.get_runtime_state()
                    self.assertEqual(state["csv_sidecar_write_failure_count"], 0)
                    self.assertEqual(state["pending_payload_bytes"], 0)
                    metadata = json.loads(path.with_suffix(".metadata.json").read_text(encoding="utf-8"))
                    self.assertTrue(metadata["csv_closeout"]["finalized"])
                    self.assertEqual(metadata["csv_closeout"]["final_persisted_sample_seq"], 1)
                    self.assertEqual(path.read_bytes(), original)
                    with csv_parser_field_limit(len(original)):
                        rows = self.read_rows(path)
                    self.assertEqual(len(rows), 2)
                    self.assertEqual(receipt["producer_seq"], 1)
                    self.assertEqual(rows[1][rows[0].index("sample_seq")], "1")
                    self.assertEqual(rows[1][rows[0].index("logger_service_instance_id")], receipt["producer_instance_id"])
                    self.assertEqual(rows[1][rows[0].index("operator_metadata_missing_fields")], ",".join(fields))
                finally:
                    service.stop()

    def test_manifest_csv_reader_ascii_transport_cleanup_and_quota(self) -> None:
        from backend.FacilityData import spot_observation_fact as fact_module

        self._assert_manifest_csv_transport_cleanup(
            b"sample_seq,value\r\n1," + b"x" * 20000 + b"\r\n2,last\r\n", fact_module._SummaryAsciiRaw)

    def test_manifest_csv_reader_utf8_transport_cleanup_and_quota(self) -> None:
        from backend.FacilityData import spot_observation_fact as fact_module

        self._assert_manifest_csv_transport_cleanup(
            ("sample_seq,value\r\n1," + "xé😀" * 10000 + "\r\n2,last\r\n").encode(), fact_module._SummaryUtf8Raw)

    def _assert_manifest_csv_transport_cleanup(self, original, guard_type) -> None:
        import weakref
        from backend.FacilityData import spot_observation_fact as fact_module
        from backend.FacilityData.repository import CSVOutputBudgetExceeded

        with self.create_temp_dir() as tmp_dir:
            service = self.create_service(tmp_dir, False)
            path = tmp_dir / "ascii.csv"
            path.write_bytes(original)
            size, header_size, ascii_only, _ = fact_module._summary_csv_record_profile(io.BytesIO(original))
            profile = fact_module._summary_csv_utf8_profile(io.BytesIO(original)) if not ascii_only else None
            workspace = (fact_module._realtime_utf8_csv_workspace(profile[0], profile[3], profile[4], profile[5]) if profile is not None else
                         fact_module._realtime_csv_workspace(size, header_size, ascii_only=ascii_only))
            limit = service.get_runtime_state()["pending_payload_byte_limit"]
            previous_limit = csv.field_size_limit()
            original_guard, original_buffer = guard_type, io.BufferedReader
            original_text = io.TextIOWrapper
            for mode in ("normal", "early", "consumer-error", "raw-error", "constructor-error", "exact", "short"):
                with self.subTest(mode=mode):
                    guards, buffers = [], []
                    injected = OSError("injected ASCII reader boundary")

                    class TrackingGuard(original_guard):
                        def __init__(self, *args, **kwargs):
                            super().__init__(*args, **kwargs)
                            self.calls = 0
                            guards.append(self)

                        def readinto(self, target):
                            self.calls += 1
                            if mode == "raw-error" and self.calls == 2:
                                raise injected
                            return super().readinto(target)

                    def buffered(*args, **kwargs):
                        result = original_buffer(*args, **kwargs)
                        buffers.append(weakref.ref(result))
                        return result

                    def text(*args, **kwargs):
                        if mode == "constructor-error":
                            raise injected
                        return original_text(*args, **kwargs)

                    def consume(reader):
                        for row in reader:
                            self.assertEqual(row["sample_seq"], "1" if row["value"].startswith("x") else "2")
                            if mode == "consumer-error":
                                raise injected
                            if mode == "early":
                                return

                    reserve = service._reserve_csv_output

                    @contextmanager
                    def checked_reservation(amount):
                        with reserve(amount):
                            try:
                                yield
                            finally:
                                if amount == workspace:
                                    self.assertTrue(all(guard.closed and guard.raw is None for guard in guards))
                                    self.assertTrue(all(getattr(guard, "decoder", None) is None for guard in guards))
                                    self.assertTrue(all(reference() is None for reference in buffers),
                                                    "transport contents survived until quota refund")

                    peer = limit - workspace + (1 if mode == "short" else 0) if mode in ("exact", "short") else 0
                    with service._reserve_csv_output(peer), \
                            patch.object(service, "_reserve_csv_output", checked_reservation), \
                            patch.object(fact_module, guard_type.__name__, TrackingGuard), \
                            patch.object(fact_module.io, "BufferedReader", buffered), \
                            patch.object(fact_module.io, "TextIOWrapper", text):
                        if mode == "short":
                            with self.assertRaises(CSVOutputBudgetExceeded):
                                with service._manifest_csv_reader(path):
                                    self.fail("parser body entered after short quota")
                            self.assertEqual(guards, [])
                        elif mode.endswith("error"):
                            with self.assertRaises(OSError) as caught:
                                with service._manifest_csv_reader(path) as reader:
                                    consume(reader)
                            self.assertIs(caught.exception, injected)
                        else:
                            with service._manifest_csv_reader(path) as reader:
                                self.assertEqual(reader.reader.lines.handle.name, str(path))
                                consume(reader)
                                self.assertEqual(service._pending_processing_payload_bytes, workspace + peer)
                        self.assertEqual(service._pending_processing_payload_bytes, peer)
                    self.assertEqual(service._pending_processing_payload_bytes, 0)
                    self.assertTrue(all(guard.closed and guard.raw is None for guard in guards))
                    self.assertTrue(all(getattr(guard, "decoder", None) is None for guard in guards))
                    self.assertTrue(all(reference() is None for reference in buffers),
                                    "a constructor/read traceback kept the buffered transport after refund")
                    self.assertEqual(csv.field_size_limit(), previous_limit)
                    self.assertEqual(path.read_bytes(), original)

    def test_manifest_csv_reader_owns_contents_through_consumer_and_cleanup(self) -> None:
        from backend.FacilityData import spot_observation_fact as fact_module
        from backend.FacilityData.repository import CSVOutputBudgetExceeded

        with self.create_temp_dir() as tmp_dir:
            service = self.create_service(tmp_dir, False)
            path = tmp_dir / "realtime.csv"
            header = "diagnostic-😀" * 1024
            with path.open("w", encoding="utf-8-sig", newline="") as handle:
                writer = csv.writer(handle)
                writer.writerow([header, "sample_seq"])
                writer.writerow(["x" * 131072, "bad-earlier-sequence"])
                writer.writerow(["y" * 262144, "2"])
            original = path.read_bytes()
            profile = fact_module._summary_csv_utf8_profile(io.BytesIO(original))
            workspace = fact_module._realtime_utf8_csv_workspace(profile[0], profile[3], profile[4], profile[5])
            previous_limit = csv.field_size_limit()
            for mode in ("complete", "early", "error"):
                with self.subTest(mode=mode), service._reserve_csv_output(17):
                    injected = OSError("injected consumer failure")
                    held = []

                    def consume(reader):
                        total = 0
                        for row in reader:
                            value = row[header]
                            self.assertGreaterEqual(service._pending_processing_payload_bytes, workspace + 17)
                            total += len(value)
                            if mode == "error":
                                raise injected
                            if mode == "early":
                                return total
                        return total

                    try:
                        with service._manifest_csv_reader(path) as reader:
                            held.append(reader)
                            actual = consume(reader)
                            self.assertEqual(actual, 131072 if mode == "early" else 393216)
                            self.assertEqual(service._pending_processing_payload_bytes, workspace + 17,
                                             "EOF must not refund a still-owned CSV field buffer")
                    except OSError as error:
                        self.assertEqual(mode, "error")
                        self.assertIs(error, injected)
                        trace = error.__traceback__
                        while trace:
                            if trace.tb_frame.f_code.co_name == "consume":
                                self.assertIsNone(trace.tb_frame.f_locals.get("row"))
                                self.assertIsNone(trace.tb_frame.f_locals.get("value"))
                            trace = trace.tb_next
                    else:
                        self.assertNotEqual(mode, "error")
                    self.assertEqual(service._pending_processing_payload_bytes, 17)
                    self.assertEqual(len(held), 1)
                    self.assertIsNone(held[0].reader)
                    self.assertIsNone(held[0]._fieldnames)
                    self.assertEqual(csv.field_size_limit(), previous_limit)
                    self.assertEqual(path.read_bytes(), original)

            mode = "complete"
            limit = service.get_runtime_state()["pending_payload_byte_limit"]
            for free in (workspace - 1, workspace):
                with self.subTest(free=free), service._reserve_csv_output(limit - free):
                    entered = []
                    if free < workspace:
                        with self.assertRaises(CSVOutputBudgetExceeded):
                            with service._manifest_csv_reader(path):
                                entered.append(True)
                        self.assertEqual(entered, [])
                    else:
                        with service._manifest_csv_reader(path) as reader:
                            self.assertEqual(consume(reader), 393216)
                    self.assertEqual(service._pending_processing_payload_bytes, limit - free)
            self.assertEqual(service._pending_processing_payload_bytes, 0)
            self.assertEqual(csv.field_size_limit(), previous_limit)
            self.assertEqual(path.read_bytes(), original)

            small = tmp_dir / "small.csv"
            small.write_text("sample_seq\n1\n", encoding="utf-8")
            nested = tmp_dir / "offline-fact.csv"
            nested.write_text("diagnostic\n" + "x" * 4096 + "\n", encoding="utf-8")
            with service._manifest_csv_reader(small) as reader:
                list(reader)
                self.assertGreaterEqual(csv.field_size_limit(), 4096,
                                        "a small outer record must not narrow a nested offline reader")
                with fact_module._summary_fact_reader(nested, None) as fact_reader:
                    self.assertEqual(next(fact_reader)["diagnostic"], "x" * 4096)
            self.assertEqual(csv.field_size_limit(), previous_limit)
            self.assertEqual(service._pending_processing_payload_bytes, 0)

    def test_manifest_csv_reader_decode_and_last_sample_compatibility(self) -> None:
        from backend.FacilityData import spot_observation_fact as fact_module
        from backend.FacilityData.spot_observation_fact import SpotObservationFactWriter

        with self.create_temp_dir() as tmp_dir:
            service = self.create_service(tmp_dir, False)
            path = tmp_dir / "invalid.csv"
            original = b"sample_seq,Product_No_operator\n1,\xff\n"
            path.write_bytes(original)
            previous_limit = csv.field_size_limit()
            with self.assertRaises(UnicodeDecodeError) as caught:
                with service._manifest_csv_reader(path) as reader:
                    list(reader)
            self.assertEqual(caught.exception.object, b"")
            self.assertEqual(service._pending_processing_payload_bytes, 0)
            self.assertEqual(csv.field_size_limit(), previous_limit)
            self.assertEqual(path.read_bytes(), original)

            writer = SpotObservationFactWriter(tmp_dir / "spot_observation_fact.csv")
            self.assertTrue(writer.ensure_initialized())
            with self.closed_runtime_fact_owner(writer):
                for sequences, final in ((["bad-earlier", "3"], 3), (["3", "bad-last"], None), ([], None), (["0"], 0)):
                    with self.subTest(sequences=sequences):
                        path = tmp_dir / "realtime.csv"
                        with path.open("w", encoding="utf-8-sig", newline="") as handle:
                            output = csv.writer(handle)
                            output.writerow(["sample_seq", "Product_No_operator", "spot_observation_key"])
                            for sequence in sequences:
                                output.writerow([sequence, "6" * 4096 + "😀\n", ""])
                        original = path.read_bytes()
                        metadata = path.with_suffix(".metadata.json")
                        metadata.write_text("{}", encoding="utf-8")
                        size, header_size, ascii_only, _ = fact_module._summary_csv_record_profile(io.BytesIO(original))
                        profile = fact_module._summary_csv_utf8_profile(io.BytesIO(original)) if not ascii_only else None
                        workspace = (fact_module._realtime_utf8_csv_workspace(profile[0], profile[3], profile[4], profile[5]) if profile is not None else
                                     fact_module._realtime_csv_workspace(size, header_size, ascii_only=ascii_only))
                        reserve = service._reserve_csv_output
                        parser_refunds = []

                        @contextmanager
                        def observed_reservation(size, **kwargs):
                            with reserve(size, **kwargs):
                                try:
                                    yield
                                finally:
                                    if size == workspace:
                                        frame = sys._getframe()
                                        try:
                                            while frame and frame.f_code.co_name != "refresh_spot_observation_fact_manifest_for_csv":
                                                frame = frame.f_back
                                            self.assertIsNotNone(frame)
                                            self.assertIsNone(frame.f_locals.get("final_row"))
                                            reader = frame.f_locals["reader"]
                                            self.assertIsNone(reader.reader)
                                            self.assertIsNone(reader._fieldnames)
                                            parser_refunds.append(True)
                                        finally:
                                            del frame

                        with patch.object(service, "_reserve_csv_output", observed_reservation):
                            result = service.refresh_spot_observation_fact_manifest_for_csv(path)
                        self.assertEqual(result, metadata if final is not None else None)
                        if final is not None:
                            self.assertEqual(json.loads(metadata.read_text())["csv_closeout"]["final_persisted_sample_seq"], final)
                        else:
                            self.assertEqual(metadata.read_bytes(), b"{}")
                        self.assertEqual(parser_refunds, [True, True], "realtime join and fallback both own bounded readers")
                        self.assertEqual(service._pending_processing_payload_bytes, 0)
                        self.assertEqual(csv.field_size_limit(), previous_limit)
                        self.assertEqual(path.read_bytes(), original)

    def test_manifest_csv_reader_large_admitted_row_closes_with_original_contents(self) -> None:
        from backend.FacilityData import spot_observation_fact as fact_module
        from backend.FacilityData.persistence_payload import csv_parser_field_limit

        with self.create_temp_dir() as tmp_dir:
            service = self.create_service(tmp_dir, True, csv_v1_enabled=False, csv_v2_enabled=True)
            service.apply_config(csv_v2_sidecar_enabled=True)
            fields = ["product_" + "X" * (2 * 1024**2), "mold_" + "Y" * (2 * 1024**2)]
            data = self.create_data("2026-03-09T07:20:25.000", 30.0)
            data.operator_metadata_missing_fields = fields
            service.start()
            try:
                receipt = service.enqueue_detailed(data)
                self.assertEqual(receipt["status"], "ACCEPTED")
                deadline = time.monotonic() + 10
                while service.get_runtime_state()["pending_event_count"]:
                    self.assertLess(time.monotonic(), deadline)
                    time.sleep(.01)
                path, = self.list_v2_files(tmp_dir)
                original = path.read_bytes()
                workspace = fact_module._summary_csv_workspace(
                    fact_module._summary_csv_record_bytes(io.BytesIO(original)))
                self.assertGreater(workspace, service.get_runtime_state()["pending_payload_byte_limit"])
                size, header_size, ascii_only, _ = fact_module._summary_csv_record_profile(io.BytesIO(original))
                profiled = fact_module._realtime_csv_workspace(size, header_size, ascii_only=ascii_only)
                limit = service.get_runtime_state()["pending_payload_byte_limit"]
                self.assertTrue(ascii_only)
                self.assertLess(profiled, limit)
                reserve, observed = service._reserve_csv_output, []

                @contextmanager
                def record_reservation(amount):
                    with reserve(amount):
                        pending = service.get_runtime_state()["pending_payload_bytes"]
                        self.assertLessEqual(pending, limit)
                        observed.append((amount, pending))
                        yield

                with patch.object(service, "_reserve_csv_output", record_reservation):
                    self.assertTrue(service.stop(timeout_sec=30), "an admitted stored row must finish within the owner budget")
                self.assertTrue(any(amount == profiled and pending >= amount for amount, pending in observed))
                print("REALTIME_PROFILE_BOUNDARY=" + json.dumps({
                    "N": size, "H": header_size, "ASCII": ascii_only, "Q": profiled,
                    "generic_Q": workspace, "peak_reserved": max(pending for _, pending in observed), "limit": limit}))
                state = service.get_runtime_state()
                self.assertEqual(state["csv_sidecar_write_failure_count"], 0)
                self.assertEqual(state["pending_payload_bytes"], 0)
                metadata = json.loads(path.with_suffix(".metadata.json").read_text(encoding="utf-8"))
                self.assertTrue(metadata["csv_closeout"]["finalized"])
                self.assertEqual(metadata["csv_closeout"]["final_persisted_sample_seq"], 1)
                self.assertEqual(path.read_bytes(), original)
                with csv_parser_field_limit(len(original)):
                    rows = self.read_rows(path)
                self.assertEqual(len(rows), 2)
                self.assertEqual(receipt["producer_seq"], 1)
                self.assertEqual(rows[1][rows[0].index("sample_seq")], "1")
                self.assertEqual(rows[1][rows[0].index("logger_service_instance_id")], receipt["producer_instance_id"])
                self.assertEqual(rows[1][rows[0].index("operator_metadata_missing_fields")], ",".join(fields))
            finally:
                if service.running:
                    service.stop(timeout_sec=30)

    def test_manifest_csv_reader_budget_failure_retries_latest_registered_request(self) -> None:
        from dataclasses import replace
        from backend.FacilityData.spot_observation_fact import SpotObservationFactWriter
        from backend.FacilityData.repository import CSVOutputBudgetExceeded

        with self.create_temp_dir() as tmp_dir:
            writer = SpotObservationFactWriter(tmp_dir / "spot_observation_fact.csv")
            self.assertTrue(writer.ensure_initialized())
            with self.closed_runtime_fact_owner(writer):
                service = self.create_service(tmp_dir, True, csv_v1_enabled=False, csv_v2_enabled=True)
                service.apply_config(csv_v2_sidecar_enabled=True)
                service.start()
                try:
                    self.assertEqual(service.enqueue_detailed(
                        self.create_data("2026-03-09T07:20:25.000", 30.0))["status"], "ACCEPTED")
                    deadline = time.monotonic() + 5
                    while service.get_runtime_state()["pending_event_count"]:
                        self.assertLess(time.monotonic(), deadline)
                        time.sleep(.01)
                    path, = tmp_dir.glob("Factory_Integrated_Log*.csv")
                    metadata = path.with_suffix(".metadata.json")
                    original_csv, original_metadata = path.read_bytes(), metadata.read_bytes()
                    original_fact = writer.output_path.read_bytes()
                    original_reader = service._manifest_csv_reader
                    change_source = None

                    @contextmanager
                    def pressured_reader(csv_path):
                        if change_source is not None:
                            change_source()
                        state = service.get_runtime_state()
                        free = state["pending_payload_byte_limit"] - state["pending_payload_bytes"]
                        with service._reserve_csv_output(free):
                            with original_reader(csv_path) as reader:
                                yield reader

                    class GuardedLock:
                        def __init__(self, lock):
                            self.lock, self.owner = lock, None

                        def __enter__(inner):
                            self.assertNotEqual(inner.owner, threading.get_ident(), "non-reentrant runtime lock acquired twice")
                            inner.lock.acquire()
                            inner.owner = threading.get_ident()
                            return inner

                        def __exit__(inner, *_):
                            inner.owner = None
                            inner.lock.release()

                    with service._csv_sidecar_update_lock:
                        guard = GuardedLock(service._runtime_lock)
                        with patch.object(service, "_runtime_lock", guard), \
                                patch.object(service, "_manifest_csv_reader", pressured_reader):
                            for reason in ("older-reader-pressure", "latest-reader-pressure"):
                                self.assertIsNone(service.refresh_spot_observation_fact_manifest_for_csv(
                                    path, closeout_reason=reason))
                                state = service.get_runtime_state()
                                pending, = state["csv_sidecar_pending"]
                                self.assertEqual(pending["last_error"], CSVOutputBudgetExceeded.__name__)
                                self.assertFalse(pending["manual_recovery_required"])
                                self.assertEqual(state["pending_payload_bytes"], state["csv_probe_workspace_bytes"])
                                key = state["csv_config_generation"], metadata
                                self.assertEqual(service._csv_sidecar_receipts[key].update_request.reason, reason)
                                self.assertEqual(metadata.read_bytes(), original_metadata)
                            failures = service.get_runtime_state()["csv_sidecar_write_failure_count"]
                            for changed in ("generation", "object", "identity", "bytes", "sha"):
                                with self.subTest(changed=changed):
                                    original_receipt = service._csv_sidecar_receipts[key]
                                    saved = replace(original_receipt)

                                    def replace_source():
                                        with service._runtime_lock:
                                            if changed == "generation":
                                                service._csv_sidecar_generations[path] = key[0] + 1
                                            elif changed == "object":
                                                service._csv_sidecar_receipts[key] = replace(original_receipt)
                                            elif changed == "identity":
                                                device, file_id = original_receipt.created_identity
                                                original_receipt.created_identity = device, file_id + 1
                                            elif changed == "bytes":
                                                original_receipt.expected_bytes += 1
                                            else:
                                                original_receipt.expected_sha256 = "0" * 64

                                    change_source = replace_source
                                    try:
                                        self.assertIsNone(service.refresh_spot_observation_fact_manifest_for_csv(
                                            path, closeout_reason="stale-source-request"))
                                        self.assertEqual(service.get_runtime_state()["csv_sidecar_write_failure_count"], failures)
                                        self.assertEqual(service._csv_sidecar_receipts[key].update_request.reason,
                                                         "latest-reader-pressure")
                                        self.assertEqual(metadata.read_bytes(), original_metadata)
                                    finally:
                                        with service._runtime_lock:
                                            service._csv_sidecar_generations[path] = key[0]
                                            service._csv_sidecar_receipts[key] = original_receipt
                                            original_receipt.created_identity = saved.created_identity
                                            original_receipt.expected_bytes = saved.expected_bytes
                                            original_receipt.expected_sha256 = saved.expected_sha256
                                        change_source = None
                    deadline = time.monotonic() + 6
                    while service.get_runtime_state()["csv_sidecar_pending"]:
                        self.assertLess(time.monotonic(), deadline, service.get_runtime_state())
                        time.sleep(.01)
                    published = json.loads(metadata.read_text(encoding="utf-8"))
                    self.assertEqual(published["csv_closeout"]["closeout_reason"], "latest-reader-pressure")
                    self.assertGreaterEqual(service.get_runtime_state()["csv_sidecar_write_failure_count"], 2)
                    recovered = service.get_runtime_state()
                    self.assertEqual(recovered["pending_payload_bytes"], recovered["csv_probe_workspace_bytes"],
                                     "reader credit must be returned while an independent CSV probe may be active")
                    self.assertEqual(path.read_bytes(), original_csv)
                    self.assertEqual(writer.output_path.read_bytes(), original_fact)
                    self.assertFalse(service.stop(timeout_sec=5), "recovery must preserve failure history")
                    self.assertEqual(service.get_runtime_state()["pending_payload_bytes"], 0)
                finally:
                    if service.running:
                        service.stop(timeout_sec=5)

    @contextmanager
    def closed_runtime_fact_owner(self, writer):
        from backend.FacilityData.drivers import spot_api
        from backend.FacilityData.spot_observation_queue import SpotObservationQueue

        owner = SpotObservationQueue(lambda: writer, configured_path=writer.output_path,
                                     destination_path=writer.output_path, config_generation=1)
        try:
            deadline = time.monotonic() + 3
            while owner.snapshot()["initialization_state"] == "pending":
                self.assertLess(time.monotonic(), deadline, owner.snapshot())
                time.sleep(.01)
            self.assertEqual(owner.snapshot()["initialization_state"], "ready")
            self.assertTrue(owner.close(3), owner.snapshot())
            with (patch.object(config, "LOG_PATH", str(writer.output_path.parent)),
                  patch.object(config, "SPOT_OBSERVATION_FACT_ENABLED", True),
                  patch.object(spot_api, "_spot_observation_fact_writer", writer),
                  patch.object(spot_api, "_spot_observation_queue", owner),
                  patch.object(spot_api, "_spot_observation_queue_path", writer.output_path)):
                yield owner
        finally:
            owner.close(3)
            self.assertFalse(owner.snapshot()["writer_alive"], "runtime fact fixture left a worker alive")

    def test_runtime_content_boundaries_and_standalone_compatibility(self) -> None:
        from datetime import datetime, timedelta, timezone
        from pathlib import PurePosixPath, PureWindowsPath
        from backend.FacilityData.persistence_payload import decoded_string_bytes
        from backend.FacilityData.repository import CSVOutputBudgetExceeded

        paths = [PurePosixPath(value) for value in ("", "/", "//", "a/../b", "/온도/🙂", "a" * 4096)]
        paths += [PureWindowsPath(value) for value in ("", "C:", "C:/", "C:abc", "C:/온도/🙂",
                  "//server/share/dir/file.exe", "//?/C:/dir/file.exe")]
        for path in paths:
            capacity = backend_version._runtime_info_content_capacity(path)
            self.assertGreaterEqual(capacity, decoded_string_bytes([str(path), "9999-12-31T23:59:59"]))
            self.assertEqual(capacity, 4 * max(1, sum(len(part) + 1 for part in path.parts)) + 19)
        offsets = (None, timezone.utc, timezone(timedelta(hours=23, minutes=59, seconds=59, microseconds=999999)),
                   timezone(-timedelta(hours=23, minutes=59, seconds=59, microseconds=999999)))
        for value in (datetime.min, datetime.max):
            self.assertEqual(len(value.isoformat(timespec="seconds")), 19)
            for offset in offsets:
                text = value.replace(tzinfo=offset).isoformat()
                self.assertTrue(text.isascii())
                self.assertLessEqual(len(text), 42)
        self.assertEqual(len(datetime.max.replace(tzinfo=offsets[-1]).isoformat()), 42)

        with self.create_temp_dir() as tmp_dir:
            service = self.create_service(tmp_dir, True)
            limit = service.get_runtime_state()["pending_payload_byte_limit"]
            executable = tmp_dir / "real.exe"
            executable.write_bytes(b"metadata fixture")
            for path in (executable, tmp_dir / "missing.exe"):
                capacity = backend_version._runtime_info_content_capacity(path)
                calls = []
                original_str, original_stat = Path.__str__, Path.stat

                def observe_str(candidate):
                    if candidate is path:
                        calls.append("render")
                    return original_str(candidate)

                def observe_stat(candidate, *args, **kwargs):
                    if candidate is path:
                        calls.append("stat")
                    return original_stat(candidate, *args, **kwargs)

                with patch.object(backend_version, "_resolve_executable_path", return_value=path):
                    with service._reserve_csv_output(limit - capacity + 1), ExitStack() as resources:
                        with patch.object(Path, "__str__", observe_str), patch.object(Path, "stat", observe_stat), \
                                self.assertRaises(CSVOutputBudgetExceeded):
                            backend_version.get_runtime_info(
                                payload_reservation=service._reserve_csv_output, content_resources=resources)
                        self.assertEqual(calls, [], "runtime render/stat happened before content admission")
                    baseline = backend_version.get_runtime_info()
                    with service._reserve_csv_output(limit - capacity), ExitStack() as resources:
                        actual = backend_version.get_runtime_info(
                            payload_reservation=service._reserve_csv_output, content_resources=resources)
                        self.assertEqual(actual, baseline)
                        self.assertEqual(service.get_runtime_state()["pending_payload_bytes"], limit)
                        self.assertIs(actual["app_version"], backend_version.__version__)
                        actual = None
                    self.assertEqual(service.get_runtime_state()["pending_payload_bytes"], 0)
                    self.assertEqual(baseline["executable_mtime"] is None, path != executable)
            self.assertEqual(executable.read_bytes(), b"metadata fixture")
            with ExitStack() as resources, patch.object(backend_version, "_resolve_executable_path") as resolver:
                with self.assertRaisesRegex(ValueError, "runtime_content_reservation_required"):
                    backend_version.get_runtime_info(content_resources=resources)
                resolver.assert_not_called()

    def test_runtime_metadata_error_clears_frames_before_content_refund(self) -> None:
        with self.create_temp_dir() as tmp_dir:
            service = self.create_service(tmp_dir, True, csv_v1_enabled=False, csv_v2_enabled=True)
            service.apply_config(csv_v2_sidecar_enabled=True)
            executable = tmp_dir / "runtime.exe"
            executable.write_bytes(b"not executed")
            csv_path = tmp_dir / "runtime-error.csv"
            csv_path.write_bytes(b"Time,Spot\n")
            capacities = [42, backend_version._runtime_info_content_capacity(executable.resolve())]
            frames, refunded = [], []
            original_reserve = service._reserve_csv_output

            @contextmanager
            def reserve(size):
                with original_reserve(size):
                    try:
                        yield
                    finally:
                        if size in capacities:
                            caller = sys._getframe(1)
                            while caller and caller.f_code.co_name != "_write_v2_sidecar":
                                caller = caller.f_back
                            self.assertIsNotNone(caller)
                            self.assertIsNone(caller.f_locals["payload"])
                            self.assertIsNone(caller.f_locals["prepared"])
                            self.assertTrue(all(not frame.f_locals for frame in frames))
                            refunded.append(size)

            def fail_mtime(path):
                frames.append(sys._getframe())
                raise ValueError("injected executable metadata failure")

            with patch.object(config, "CONFIG_PATH", None), patch.object(service, "_reserve_csv_output", reserve), \
                    patch.object(backend_version.sys, "frozen", True, create=True), \
                    patch.object(backend_version.sys, "executable", str(executable)), \
                    patch.object(backend_version, "__file__", str(tmp_dir / "version.py")), \
                    patch.object(backend_version, "_resolve_executable_mtime", fail_mtime):
                service._write_v2_sidecar(csv_path)
            self.assertEqual(len(frames), 1)
            self.assertEqual(sorted(refunded), sorted(capacities))
            self.assertEqual(service.get_runtime_state()["pending_payload_bytes"], 0)
            pending, = service.get_runtime_state()["csv_sidecar_pending"]
            self.assertTrue(pending["manual_recovery_required"])
            self.assertEqual(pending["last_error"], "ValueError")
            self.assertEqual(csv_path.read_bytes(), b"Time,Spot\n")
            self.assertEqual(executable.read_bytes(), b"not executed")
            self.assertFalse(csv_path.with_suffix(".metadata.json").exists())

    def test_initial_runtime_metadata_content_remains_reserved(self) -> None:
        from datetime import datetime
        from backend.FacilityData.persistence_payload import decoded_string_bytes, prepare_json_payload

        with self.create_temp_dir() as tmp_dir:
            executable = tmp_dir / "실행🙂.exe"
            executable.write_bytes(b"runtime identity fixture, not executed")
            service = self.create_service(tmp_dir, True, csv_v1_enabled=False, csv_v2_enabled=True)
            service.apply_config(csv_v2_sidecar_enabled=True)
            csv_path = tmp_dir / "runtime-content.csv"
            csv_path.write_bytes(b"Time,Spot\n")
            entered, returned, rendered = [], [], []
            limit = service.get_runtime_state()["pending_payload_byte_limit"]

            def observe(frame, event, arg):
                if frame.f_code is backend_version.get_runtime_info.__code__:
                    if event == "call":
                        entered.append(service.get_runtime_state()["pending_payload_bytes"])
                    elif event == "return" and isinstance(arg, dict):
                        owned = decoded_string_bytes([arg["executable_path"], arg["executable_mtime"]])
                        returned.append((service.get_runtime_state()["pending_payload_bytes"] - entered[-1], owned))
                elif event == "call" and frame.f_code is json.dumps.__code__:
                    value = frame.f_locals.get("obj")
                    if isinstance(value, dict) and "schema_metadata" in value:
                        _, _, chars, width = prepare_json_payload(value, limit, indent=2, allow_nan=True)
                        rendered.append(service.get_runtime_state()["pending_payload_bytes"]
                                        - chars * (width + 8) - 2 * io.DEFAULT_BUFFER_SIZE)

            previous = sys.getprofile()
            try:
                with patch.object(config, "CONFIG_PATH", None), \
                        patch.object(backend_version.sys, "frozen", True, create=True), \
                        patch.object(backend_version.sys, "executable", str(executable)), \
                        patch.object(backend_version, "__file__", str(tmp_dir / "version.py")):
                    sys.setprofile(observe)
                    service._write_v2_sidecar(csv_path)
            finally:
                sys.setprofile(previous)
            self.assertEqual(len(returned), 1)
            self.assertGreaterEqual(returned[0][0], returned[0][1],
                                    "returned runtime metadata has no retained reservation")
            metadata = json.loads(csv_path.with_suffix(".metadata.json").read_bytes())["schema_metadata"]
            self.assertGreaterEqual(entered[0], decoded_string_bytes(metadata["created_at"]))
            self.assertEqual(len(rendered), 1)
            self.assertGreaterEqual(rendered[0], entered[0] + returned[0][0])
            self.assertEqual(metadata["runtime_info"]["executable_path"], str(executable.resolve()))
            self.assertEqual(metadata["runtime_info"]["executable_mtime"],
                             datetime.fromtimestamp(executable.stat().st_mtime).isoformat(timespec="seconds"))
            self.assertEqual(metadata["runtime_info"]["runtime_kind"], "frozen")
            self.assertIsNone(metadata["git_commit"])
            self.assertEqual(service.get_runtime_state()["pending_payload_bytes"], 0)
            self.assertEqual(csv_path.read_bytes(), b"Time,Spot\n")
            self.assertEqual(executable.read_bytes(), b"runtime identity fixture, not executed")

    def test_fact_manifest_read_error_cleans_frames_before_content_refund(self) -> None:
        from backend.FacilityData import changeover_candidate_resolution_fact as facts

        with self.create_temp_dir() as tmp_dir:
            service = self.create_service(tmp_dir, True, csv_v1_enabled=False, csv_v2_enabled=True)
            service.apply_config(csv_v2_sidecar_enabled=True)
            csv_path = tmp_dir / "manifest-read-error.csv"
            csv_path.write_bytes(b"Time,Spot\n")
            paths = [tmp_dir / name for name in (facts.CHANGEOVER_CANDIDATE_RESOLUTION_FACT_FILENAME,
                                                facts.PROCESS_PHASE_EVENT_FACT_FILENAME)]
            for path in paths:
                path.write_bytes(b"sample_seq\n1\n")
            capacities = [facts._manifest_content_capacity(path, has_source=False) for path in paths]
            original_reserve, original_open = service._reserve_csv_output, Path.open
            frames, refunds = [], []

            @contextmanager
            def reserve(size):
                with original_reserve(size):
                    try:
                        yield
                    finally:
                        if size in capacities:
                            caller = sys._getframe(1)
                            while caller and caller.f_code.co_name != "_write_v2_sidecar":
                                caller = caller.f_back
                            self.assertIsNotNone(caller)
                            self.assertIsNone(caller.f_locals["payload"])
                            self.assertIsNone(caller.f_locals["prepared"])
                            self.assertTrue(all(not frame.f_locals for frame in frames))
                            refunds.append(size)

            def fail_second_read(path, *args, **kwargs):
                if path == paths[1]:
                    frames.append(sys._getframe())
                    raise OSError("injected second fact read failure")
                return original_open(path, *args, **kwargs)

            with patch.object(config, "CONFIG_PATH", None), patch.object(service, "_reserve_csv_output", reserve), \
                    patch.object(Path, "open", fail_second_read), \
                    patch.object(backend_version.sys, "frozen", True, create=True), \
                    patch.object(backend_version, "__file__", str(tmp_dir / "version.py")):
                service._write_v2_sidecar(csv_path)
            self.assertEqual(len(frames), 1)
            self.assertEqual(sorted(refunds), sorted(capacities))
            self.assertEqual(service.get_runtime_state()["pending_payload_bytes"], 0)
            self.assertFalse(csv_path.with_suffix(".metadata.json").exists())
            pending = service.get_runtime_state()["csv_sidecar_pending"]
            self.assertEqual(len(pending), 1)
            self.assertTrue(pending[0]["manual_recovery_required"])
            self.assertEqual(service._csv_sidecar_write_failure_count, 1)
            self.assertEqual(csv_path.read_bytes(), b"Time,Spot\n")
            for path in paths:
                self.assertEqual(path.read_bytes(), b"sample_seq\n1\n")

    def test_fact_manifest_content_admission_and_boundaries(self) -> None:
        from backend.FacilityData import changeover_candidate_resolution_fact as facts
        from backend.FacilityData.repository import CSVOutputBudgetExceeded

        with self.create_temp_dir() as tmp_dir:
            service = self.create_service(tmp_dir, True)
            limit = service.get_runtime_state()["pending_payload_byte_limit"]
            raw = b"sample_seq\n1\n2\n"
            source = tmp_dir / "source.csv"
            source.write_bytes(raw)
            for build in (facts.build_changeover_candidate_resolution_fact_manifest,
                          facts.build_process_phase_event_fact_manifest):
                for state in ("missing", "empty", "populated"):
                    fact = tmp_dir / f"{state}.csv"
                    if state != "missing":
                        fact.write_bytes(raw if state == "populated" else b"")
                    for has_source in (False, True):
                        with self.subTest(builder=build.__name__, state=state, source=has_source):
                            capacity = facts._manifest_content_capacity(fact, has_source=has_source)
                            kwargs = {"fact_path": fact, "source_csv_path": source if has_source else None,
                                      "payload_reservation": service._reserve_csv_output}
                            calls, original_stat = [], Path.stat

                            def observe_stat(path, *args, **kw):
                                calls.append(path)
                                return original_stat(path, *args, **kw)

                            with service._reserve_csv_output(limit - capacity + 1), ExitStack() as resources:
                                with patch.object(Path, "stat", observe_stat), self.assertRaises(CSVOutputBudgetExceeded):
                                    build(**kwargs, content_resources=resources)
                                self.assertEqual(calls, [], "manifest I/O started before content admission")
                            scratch = io.DEFAULT_BUFFER_SIZE if state == "populated" or has_source else 0
                            pressure = limit - capacity - scratch
                            with service._reserve_csv_output(pressure), ExitStack() as resources:
                                manifest = build(**kwargs, content_resources=resources)
                                self.assertEqual(service.get_runtime_state()["pending_payload_bytes"], pressure + capacity)
                                self.assertEqual(manifest["fact_path"], str(fact))
                                self.assertEqual(manifest["row_count"], 2 if state == "populated" else 0)
                                digest = hashlib.sha256(raw).hexdigest()
                                self.assertEqual(manifest["sha256"], digest if state == "populated" else None)
                                self.assertEqual(manifest["source_csv_sha256"], digest if has_source else None)
                                self.assertEqual(manifest["source_file_id"], "sha256:" + digest if has_source else None)
                                columns = (facts.CHANGEOVER_CANDIDATE_RESOLUTION_FACT_COLUMNS
                                           if build is facts.build_changeover_candidate_resolution_fact_manifest
                                           else facts.PROCESS_PHASE_EVENT_FACT_COLUMNS)
                                self.assertTrue(all(a is b for a, b in zip(manifest["required_columns"], columns)))
                                self.assertEqual(len(manifest["required_columns"]), len(columns))
                                manifest = None
                            self.assertEqual(service.get_runtime_state()["pending_payload_bytes"], 0)
                            self.assertEqual(source.read_bytes(), raw)
                            if state != "missing":
                                self.assertEqual(fact.read_bytes(), raw if state == "populated" else b"")
                            with ExitStack() as resources, self.assertRaisesRegex(ValueError, "reservation_required"):
                                build(fact_path=fact, content_resources=resources)

    def test_fact_manifest_content_remains_reserved_through_sidecar_serialization(self) -> None:
        from backend.FacilityData import changeover_candidate_resolution_fact as facts
        from backend.FacilityData.persistence_payload import decoded_string_bytes, prepare_json_payload

        with self.create_temp_dir() as tmp_dir:
            service = self.create_service(tmp_dir, True, csv_v1_enabled=False, csv_v2_enabled=True)
            service.apply_config(csv_v2_sidecar_enabled=True)
            csv_path = tmp_dir / "manifest-content.csv"
            csv_path.write_bytes(b"Time,Spot\n")
            raw = b"sample_seq\n1\n2\n"
            for name in (facts.CHANGEOVER_CANDIDATE_RESOLUTION_FACT_FILENAME,
                         facts.PROCESS_PHASE_EVENT_FACT_FILENAME):
                (tmp_dir / name).write_bytes(raw)
            entered, returned, rendered = [], [], []
            limit = service.get_runtime_state()["pending_payload_byte_limit"]

            def observe(frame, event, arg):
                if frame.f_code is facts._build_fact_manifest.__code__:
                    if event == "call":
                        entered.append(service.get_runtime_state()["pending_payload_bytes"])
                    elif event == "return" and isinstance(arg, dict):
                        owned = decoded_string_bytes([arg["fact_path"], arg["sha256"]])
                        returned.append((service.get_runtime_state()["pending_payload_bytes"] - entered[-1], owned))
                elif event == "call" and frame.f_code is json.dumps.__code__:
                    value = frame.f_locals.get("obj")
                    if isinstance(value, dict) and "schema_metadata" in value:
                        _, _, chars, width = prepare_json_payload(value, limit, indent=2, allow_nan=True)
                        output_credit = chars * (width + 8) + 2 * io.DEFAULT_BUFFER_SIZE
                        rendered.append(service.get_runtime_state()["pending_payload_bytes"] - output_credit)

            previous = sys.getprofile()
            try:
                with patch.object(config, "CONFIG_PATH", None), \
                        patch.object(backend_version.sys, "frozen", True, create=True), \
                        patch.object(backend_version, "__file__", str(tmp_dir / "version.py")):
                    sys.setprofile(observe)
                    service._write_v2_sidecar(csv_path)
            finally:
                sys.setprofile(previous)
            self.assertEqual(len(returned), 2)
            for credit, owned in returned:
                self.assertGreaterEqual(credit, owned, "returned fact manifest content has no retained reservation")
            self.assertEqual(len(rendered), 1)
            self.assertGreaterEqual(rendered[0], sum(credit for credit, _ in returned))
            self.assertEqual(service.get_runtime_state()["pending_payload_bytes"], 0)
            metadata = json.loads(csv_path.with_suffix(".metadata.json").read_bytes())
            for key in ("changeover_candidate_resolution_fact_manifest", "process_phase_event_fact_manifest"):
                self.assertEqual(metadata[key]["row_count"], 2)
                self.assertEqual(metadata[key]["sha256"], hashlib.sha256(raw).hexdigest())
                self.assertEqual(Path(metadata[key]["fact_path"]).read_bytes(), raw)
            self.assertEqual(csv_path.read_bytes(), b"Time,Spot\n")

    def test_sidecar_failure_identity_is_scoped_to_generation_and_path(self) -> None:
        with self.create_temp_dir() as tmp_dir:
            service = self.create_service(tmp_dir, True)
            first_path = tmp_dir / "first.csv"
            second_path = tmp_dir / "second.csv"
            generation = service._write_settings().generation
            service._record_csv_sidecar_write_failure(first_path, OSError("offline"))
            self.assertEqual(service._csv_sidecar_pending, {})
            self.assertEqual(service._csv_sidecar_write_failure_count, 0)
            service._csv_sidecar_generations[first_path] = generation
            service._record_csv_sidecar_write_failure(first_path, OSError("inferred"))
            service._record_csv_sidecar_write_failure(first_path, ValueError("same"), generation=generation)
            service._record_csv_sidecar_write_failure(first_path, OSError("next"), generation=generation + 1)
            service._record_csv_sidecar_write_failure(second_path, OSError("other"), generation=generation)
            expected = ((generation, first_path, 2, "ValueError"),
                        (generation + 1, first_path, 1, "OSError"),
                        (generation, second_path, 1, "OSError"))
            self.assertEqual(len(service._csv_sidecar_pending), 3)
            self.assertEqual(len({id(state) for state in service._csv_sidecar_pending.values()}), 3)
            for selected_generation, path, count, error in expected:
                sidecar = path.with_suffix(".metadata.json")
                state = service._csv_sidecar_pending[selected_generation, sidecar]
                self.assertEqual(state["config_generation"], selected_generation)
                self.assertEqual(state["destination_key"], hashlib.sha256(str(sidecar.parent).encode()).hexdigest())
                self.assertEqual(state["required_file_key"], hashlib.sha256(str(sidecar).encode()).hexdigest())
                self.assertEqual(state["failure_count"], count)
                self.assertEqual(state["last_error"], error)
                self.assertFalse(state["manual_recovery_required"])
            self.assertEqual(service._csv_sidecar_write_failure_count, 4)
            self.assertTrue(service._runtime_write_failure_observed)
            self.assertEqual(service.get_runtime_state()["pending_payload_bytes"], 0)
            self.assertFalse(first_path.exists())
            self.assertFalse(second_path.exists())

    def test_sidecar_repeated_failure_reuses_identity_hashes(self) -> None:
        with self.create_temp_dir() as tmp_dir:
            service = self.create_service(tmp_dir, True)
            csv_path = tmp_dir / "failure-identity.csv"
            csv_path.write_bytes(b"Time,Spot\n")
            generation = service._write_settings().generation
            service._record_csv_sidecar_write_failure(csv_path, OSError("first"), generation=generation)
            key = generation, csv_path.with_suffix(".metadata.json")
            original_state = service._csv_sidecar_pending[key]
            original_identity = {name: original_state[name] for name in (
                "destination_key", "required_file_key", "oldest_pending_monotonic", "clock_domain")}
            original_state["manual_recovery_required"] = True
            calls = []

            def observe_hash(frame, event, arg):
                if (event == "c_call" and arg is hashlib.sha256
                        and frame.f_code is CSVLoggerService._record_csv_sidecar_write_failure.__code__):
                    calls.append(True)

            previous = sys.getprofile()
            limit = service.get_runtime_state()["pending_payload_byte_limit"]
            try:
                with service._reserve_csv_output(limit):
                    sys.setprofile(observe_hash)
                    service._record_csv_sidecar_write_failure(csv_path, ValueError("second"),
                                                             generation=generation, recovering=True)
                    service._record_csv_sidecar_write_failure(csv_path, OSError("third"), generation=generation)
                    sys.setprofile(previous)
                    self.assertEqual(calls, [], "repeated metadata failure recreated existing identity hashes")
                    self.assertEqual(service.get_runtime_state()["pending_payload_bytes"], limit)
            finally:
                sys.setprofile(previous)
            state = service._csv_sidecar_pending[key]
            self.assertIs(state, original_state)
            for name, value in original_identity.items():
                self.assertIs(state[name], value)
            self.assertEqual(state["failure_count"], 3)
            self.assertEqual(service._csv_sidecar_write_failure_count, 3)
            self.assertEqual(state["last_error"], "OSError")
            self.assertTrue(state["manual_recovery_required"])
            self.assertTrue(service._runtime_write_failure_observed)
            self.assertEqual(service.get_runtime_state()["pending_payload_bytes"], 0)
            self.assertEqual(csv_path.read_bytes(), b"Time,Spot\n")

    def test_snapshot_content_repeated_serialization_failure_cleans_before_refund(self) -> None:
        from backend.FacilityData import spot_config_provenance as provenance
        from backend.FacilityData import changeover_candidate_resolution_fact as facts

        with self.create_temp_dir() as tmp_dir:
            service = self.create_service(tmp_dir, True, csv_v1_enabled=False, csv_v2_enabled=True)
            service.apply_config(csv_v2_sidecar_enabled=True)
            csv_path = tmp_dir / "snapshot-failure.csv"
            csv_path.write_bytes(b"Time,Spot\n")
            original_reserve, original_dumps = service._reserve_csv_output, json.dumps
            frames, refunded = [], []
            with patch.object(config, "CONFIG_PATH", None):
                capacity = provenance._snapshot_content_capacity(config, "not_supported", None, None)[1]
                capacities = [capacity, 42, backend_version._runtime_info_content_capacity(Path(sys.executable).resolve())] + [
                    facts._manifest_content_capacity(tmp_dir / name, has_source=False)
                    for name in (facts.CHANGEOVER_CANDIDATE_RESOLUTION_FACT_FILENAME,
                                 facts.PROCESS_PHASE_EVENT_FACT_FILENAME)]

                @contextmanager
                def reserve(size):
                    with original_reserve(size):
                        try:
                            yield
                        finally:
                            if size in capacities:
                                caller = sys._getframe(1)
                                while caller and caller.f_code.co_name != "_write_v2_sidecar":
                                    caller = caller.f_back
                                self.assertIsNotNone(caller)
                                self.assertIsNone(caller.f_locals["payload"])
                                self.assertIsNone(caller.f_locals["prepared"])
                                self.assertTrue(all(not frame.f_locals for frame in frames))
                                refunded.append(size)

                def render(value, *args, **kwargs):
                    if isinstance(value, dict) and "schema_metadata" in value:
                        frames.append(sys._getframe())
                        raise OSError("injected sidecar render failure")
                    return original_dumps(value, *args, **kwargs)

                with patch.object(service, "_reserve_csv_output", reserve), patch.object(json, "dumps", render), \
                        patch.object(backend_version.sys, "frozen", True, create=True), \
                        patch.object(backend_version, "__file__", str(tmp_dir / "version.py")):
                    for index in range(3):
                        attempt = tmp_dir / f"snapshot-failure-{index}.csv"
                        attempt.write_bytes(b"Time,Spot\n")
                        service._write_v2_sidecar(attempt)
                        self.assertEqual(service.get_runtime_state()["pending_payload_bytes"], 0)
                        self.assertEqual(attempt.read_bytes(), b"Time,Spot\n")
                        self.assertFalse(attempt.with_suffix(".metadata.json").exists())
                self.assertEqual(sorted(refunded), sorted(capacities * 3))
                pending = service.get_runtime_state()["csv_sidecar_pending"]
                self.assertEqual(len(pending), 3)
                self.assertTrue(all(item["failure_count"] == 1 and item["manual_recovery_required"] for item in pending))
                self.assertEqual(csv_path.read_bytes(), b"Time,Spot\n")
                self.assertFalse(csv_path.with_suffix(".metadata.json").exists())

    def test_configuration_snapshot_content_remains_reserved_until_sidecar_release(self) -> None:
        from backend.FacilityData.persistence_payload import decoded_string_bytes, prepare_json_payload

        with self.create_temp_dir() as tmp_dir:
            service = self.create_service(tmp_dir, True, csv_v1_enabled=False, csv_v2_enabled=True)
            service.apply_config(csv_v2_sidecar_enabled=True)
            csv_path = tmp_dir / "snapshot-lifetime.csv"
            original_csv = b"Time,Spot\n"
            csv_path.write_bytes(original_csv)
            original_settings = "[SPOT]\nmodel=AL\n"
            settings_path = tmp_dir / "snapshot.ini"
            settings_path.write_text(original_settings, encoding="utf-8")
            source_model = "  " + "온도🙂" * 2048 + "  "
            observed = []
            limit = service.get_runtime_state()["pending_payload_byte_limit"]

            def observe_render(frame, event, arg):
                if event != "call" or frame.f_code is not json.dumps.__code__:
                    return
                value = frame.f_locals.get("obj")
                if not isinstance(value, dict) or "schema_metadata" not in value:
                    return
                snapshot = value["spot_configuration_snapshot"]
                _, _, characters, width = prepare_json_payload(value, limit, indent=2, allow_nan=True)
                output_credit = characters * (width + 8) + 2 * io.DEFAULT_BUFFER_SIZE
                # These are new returned contents, not borrowed source strings.
                owned = decoded_string_bytes([
                    snapshot["settings_file_sha256"], snapshot["spot_config_fingerprint_sha256"],
                    snapshot["spot_model_info"], snapshot["config_captured_at"],
                ])
                observed.append((service.get_runtime_state()["pending_payload_bytes"] - output_credit, owned))

            previous = sys.getprofile()
            try:
                with patch.object(config, "CONFIG_PATH", settings_path), \
                        patch.object(config, "SPOT_MODEL_INFO", source_model), \
                        patch.object(backend_version.sys, "frozen", True, create=True), \
                        patch.object(backend_version, "__file__", str(tmp_dir / "version.py")):
                    sys.setprofile(observe_render)
                    service._write_v2_sidecar(csv_path)
            finally:
                sys.setprofile(previous)
            self.assertEqual(len(observed), 1)
            retained, owned = observed[0]
            self.assertGreaterEqual(retained, owned,
                                    "configuration strings lost their reservation before sidecar serialization")
            self.assertEqual(service.get_runtime_state()["pending_payload_bytes"], 0)
            metadata = json.loads(csv_path.with_suffix(".metadata.json").read_bytes())
            self.assertEqual(metadata["spot_configuration_snapshot"]["spot_model_info"], source_model.strip())
            self.assertEqual(csv_path.read_bytes(), original_csv)
            self.assertEqual(settings_path.read_text(encoding="utf-8"), original_settings)

    def test_dev_provenance_bounded_output_and_cleanup(self) -> None:
        from backend.FacilityData.persistence_payload import PayloadBudgetExceeded
        from backend.FacilityData.repository import CSVOutputBudgetExceeded

        valid = self.VALID_GIT_COMMIT.encode("ascii")
        cases = [(b"", value, 0, 0, self.VALID_GIT_COMMIT if len(value) in (40, 41, 42) else None)
                 for value in (b"", valid[:-1], valid, valid + b"\n", valid + b"\r\n", valid + b" \r\n")]
        cases += [(b" M source\n", valid, 0, 0, None), (b"", valid, 1, 0, None),
                  (b"", valid, 0, 1, None), (b"", b"\xff", 0, 0, None), (b"", valid.upper(), 0, 0, None)]
        workspace = backend_version._GIT_OUTPUT_WORKSPACE_BYTES
        self.assertEqual(workspace, 641)
        original_temporary = backend_version.tempfile.TemporaryFile
        with self.create_temp_dir() as tmp_dir:
            service = self.create_service(tmp_dir, True)
            limit = service.get_runtime_state()["pending_payload_byte_limit"]
            for fault, values in [(None, v) for v in cases] + [(f, cases[2]) for f in ("create", "seek", "read", "close", "unexpected")]:
                with self.subTest(fault=fault, output=values):
                    status_bytes, head_bytes, status_code, head_code, expected = values
                    sinks, reads, commands, refunds = [], [], [], []

                    @contextmanager
                    def reserve(size):
                        self.assertEqual(size, workspace)
                        with service._reserve_csv_output(size):
                            try:
                                yield
                            finally:
                                frame = sys._getframe(1)
                                while frame and frame.f_code.co_name != "resolve_clean_git_commit":
                                    frame = frame.f_back
                                self.assertIsNotNone(frame)
                                self.assertEqual(frame.f_locals["raw"], b"")
                                self.assertEqual(frame.f_locals["text"], "")
                                self.assertTrue(all(sink.closed for sink in sinks))
                                refunds.append(size)

                    class Sink:
                        def __init__(self, handle): self.handle = handle
                        def __enter__(self): return self
                        def __exit__(self, *args):
                            self.handle.__exit__(*args)
                            if fault == "close": raise OSError("injected close failure after close")
                        def write(self, data): return self.handle.write(data)
                        def seek(self, *args):
                            if fault == "seek": raise OSError("injected seek failure")
                            return self.handle.seek(*args)
                        def read(self, size):
                            reads.append(size)
                            if fault == "read": raise OSError("injected read failure")
                            return self.handle.read(size)

                    def temporary(*args, **kwargs):
                        self.assertEqual(service.get_runtime_state()["pending_payload_bytes"], workspace + 40)
                        self.assertEqual(kwargs, {"mode": "w+b", "buffering": 0})
                        if fault == "create": raise OSError("injected temp creation failure")
                        handle = original_temporary(*args, **kwargs)
                        sinks.append(handle)
                        return Sink(handle)

                    def run(command, **kwargs):
                        commands.append(command)
                        self.assertNotIn("capture_output", kwargs)
                        self.assertNotIn("text", kwargs)
                        self.assertEqual(kwargs["stderr"], subprocess.DEVNULL)
                        if fault == "unexpected": raise RuntimeError("injected unexpected runner failure")
                        is_status = command[1] == "status"
                        kwargs["stdout"].write(status_bytes if is_status else head_bytes)
                        return subprocess.CompletedProcess(command, status_code if is_status else head_code)

                    with patch.object(backend_version.tempfile, "TemporaryFile", temporary), \
                            patch.object(backend_version.subprocess, "run", run):
                        with self.assertRaisesRegex(PayloadBudgetExceeded, "git_provenance_byte_limit"):
                            backend_version.resolve_clean_git_commit(tmp_dir, payload_reservation=reserve,
                                                                     payload_byte_limit=workspace - 1)
                        with service._reserve_csv_output(limit - workspace + 1):
                            with self.assertRaises(CSVOutputBudgetExceeded):
                                backend_version.resolve_clean_git_commit(tmp_dir, payload_reservation=reserve)
                        self.assertEqual(sinks, [])
                        self.assertEqual(commands, [])
                        with service._reserve_csv_output(40):
                            if fault == "unexpected":
                                with self.assertRaisesRegex(RuntimeError, "injected unexpected runner failure"):
                                    backend_version.resolve_clean_git_commit(tmp_dir, payload_reservation=reserve)
                            else:
                                actual = backend_version.resolve_clean_git_commit(
                                    tmp_dir, payload_reservation=reserve, payload_byte_limit=workspace)
                                self.assertEqual(actual, None if fault else expected)
                                actual = None
                            self.assertEqual(service.get_runtime_state()["pending_payload_bytes"], 40)
                    self.assertEqual(refunds, [workspace])
                    self.assertTrue(all(size == 43 for size in reads))
                    if status_bytes or status_code:
                        self.assertEqual(len(commands), 1)
                        self.assertEqual(reads, [])
                    self.assertEqual(service.get_runtime_state()["pending_payload_bytes"], 0)

    def test_dev_provenance_real_child_timeout_cleanup(self) -> None:
        original_run, original_popen = subprocess.run, subprocess.Popen
        original_temporary = backend_version.tempfile.TemporaryFile
        with self.create_temp_dir() as tmp_dir:
            service = self.create_service(tmp_dir, True)
            for mode in ("large-status", "large-stderr-valid-head", "status-timeout", "head-timeout"):
                with self.subTest(mode=mode):
                    processes, sinks = [], []

                    def popen(*args, **kwargs):
                        process = original_popen(*args, **kwargs)
                        processes.append(process)
                        return process

                    def temporary(*args, **kwargs):
                        sink = original_temporary(*args, **kwargs)
                        sinks.append(sink)
                        return sink

                    def run(command, **kwargs):
                        is_status = command[1] == "status"
                        code = "import os,time; "
                        if (mode == "status-timeout" and is_status) or (mode == "head-timeout" and not is_status):
                            code += "time.sleep(10)"
                            kwargs["timeout"] = 0.2
                        elif mode == "large-status" and is_status:
                            code += "[os.write(1,b'x'*8192) for _ in range(256)]"
                        else:
                            code += "[os.write(2,b'x'*8192) for _ in range(256)]; "
                            code += "pass" if is_status else f"os.write(1,{self.VALID_GIT_COMMIT.encode()!r}+b'\\n')"
                        return original_run([sys.executable, "-c", code], **kwargs)

                    with patch.object(backend_version.subprocess, "run", run), \
                            patch.object(backend_version.subprocess, "Popen", popen), \
                            patch.object(backend_version.tempfile, "TemporaryFile", temporary), \
                            service._reserve_csv_output(40):
                        # Synthetic children emit bytes/sleep only. Keep their
                        # cwd stable instead of coupling timeout cleanup to an
                        # unrelated temporary-directory deletion on Windows.
                        result = backend_version.resolve_clean_git_commit(
                            _TEST_ROOT, payload_reservation=service._reserve_csv_output)
                        self.assertEqual(result, self.VALID_GIT_COMMIT if mode == "large-stderr-valid-head" else None)
                        result = None
                        self.assertEqual(service.get_runtime_state()["pending_payload_bytes"], 40)
                    self.assertTrue(processes)
                    self.assertTrue(all(process.poll() is not None for process in processes))
                    self.assertTrue(sinks and all(sink.closed for sink in sinks))
                    self.assertEqual(len(processes), 1 if mode in ("large-status", "status-timeout") else 2)
                    self.assertEqual(service.get_runtime_state()["pending_payload_bytes"], 0)

    def test_dev_provenance_admission_precedes_git_process(self) -> None:
        from backend.FacilityData.repository import CSVOutputBudgetExceeded

        with self.create_temp_dir() as tmp_dir:
            repo = tmp_dir / "repo"
            repo.mkdir()
            for args in (("init",), ("config", "user.email", "fixture@example.invalid"),
                         ("config", "user.name", "Provenance Test")):
                subprocess.run(["git", *args], cwd=repo, check=True,
                               stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
            tracked = repo / "source.txt"
            tracked.write_bytes(b"preserve source\n")
            subprocess.run(["git", "add", "source.txt"], cwd=repo, check=True)
            subprocess.run(["git", "commit", "-m", "fixture"], cwd=repo, check=True,
                           stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
            expected = subprocess.check_output(["git", "rev-parse", "HEAD"], cwd=repo).decode("ascii").strip()
            service = self.create_service(tmp_dir, True)
            limit = service.get_runtime_state()["pending_payload_byte_limit"]
            original_run = subprocess.run
            with patch.object(backend_version.sys, "frozen", False, create=True), \
                    patch.object(backend_version, "_default_project_root", return_value=repo), \
                    patch.object(backend_version.subprocess, "run", wraps=original_run) as run:
                refused = False
                with service._reserve_csv_output(limit):
                    try:
                        service._resolve_clean_git_commit()
                    except CSVOutputBudgetExceeded:
                        refused = True
                    self.assertEqual(run.call_count, 0, "Git started before provenance workspace admission")
                    self.assertTrue(refused)
                    self.assertEqual(service.get_runtime_state()["pending_payload_bytes"], limit)
                with service._reserve_csv_output(40):
                    actual = service._resolve_clean_git_commit()
                    self.assertEqual(actual, expected)
                    self.assertEqual(service.get_runtime_state()["pending_payload_bytes"], 40)
                    actual = None
            self.assertEqual(service.get_runtime_state()["pending_payload_bytes"], 0)
            self.assertEqual(tracked.read_bytes(), b"preserve source\n")

    def test_bundled_provenance_bounds_errors_and_cleanup(self) -> None:
        from backend.FacilityData.persistence_payload import PayloadBudgetExceeded
        from backend.FacilityData.repository import CSVOutputBudgetExceeded

        base = {"git_commit": self.VALID_GIT_COMMIT,
                "schema_version": backend_version.BUILD_PROVENANCE_SCHEMA_VERSION,
                "source": backend_version.BUILD_PROVENANCE_SOURCE}
        cases = [(b"", None), (b"\xff", None), (b'{"unfinished":', None), (b"[]", None),
                 (json.dumps(dict(base, source="wrong")).encode(), None)]
        for value in ("ascii", "온도", "🙂", "\\\n\t\"", ["중복"] * 1000):
            cases.append((json.dumps(dict(base, ignored=value), ensure_ascii=False).encode("utf-8"),
                          self.VALID_GIT_COMMIT))
        cases.append((json.dumps(dict(base, ignored="tail" * 2048)).encode() + b" trailing", None))
        with self.create_temp_dir() as tmp_dir:
            path = tmp_dir / "provenance.json"
            service = self.create_service(tmp_dir, True)
            limit = service.get_runtime_state()["pending_payload_byte_limit"]
            original_open = Path.open
            for raw, expected in cases:
                with self.subTest(bytes=len(raw), expected=expected):
                    path.write_bytes(raw)
                    workspace = 13 * (len(raw) + 1) + 512
                    reads, released = [], []

                    @contextmanager
                    def reserve(size):
                        with service._reserve_csv_output(size):
                            try:
                                yield
                            finally:
                                frame = sys._getframe(1)
                                while frame and frame.f_code.co_name != "read_bundled_git_commit":
                                    frame = frame.f_back
                                self.assertIsNotNone(frame)
                                self.assertEqual(frame.f_locals["raw"], b"")
                                self.assertEqual(frame.f_locals["text"], "")
                                self.assertIsNone(frame.f_locals["payload"])
                                released.append(size)

                    class Reader:
                        def __init__(self, handle):
                            self.handle = handle

                        def __enter__(self):
                            return self

                        def __exit__(self, *args):
                            return self.handle.__exit__(*args)

                        def read(self, size):
                            reads.append(size)
                            return self.handle.read(size)

                    def open_source(candidate, mode="r", *args, **kwargs):
                        handle = original_open(candidate, mode, *args, **kwargs)
                        return Reader(handle) if candidate == path and mode == "rb" else handle

                    with patch.object(Path, "open", open_source):
                        with self.assertRaisesRegex(PayloadBudgetExceeded, "provenance_source_byte_limit"):
                            backend_version.read_bundled_git_commit(
                                path, payload_reservation=reserve, payload_byte_limit=workspace - 1)
                        self.assertEqual(reads, [])
                        self.assertEqual(released, [])
                        with service._reserve_csv_output(limit - workspace + 1):
                            with self.assertRaises(CSVOutputBudgetExceeded):
                                backend_version.read_bundled_git_commit(path, payload_reservation=reserve)
                            self.assertEqual(reads, [])
                        with service._reserve_csv_output(40):
                            actual = backend_version.read_bundled_git_commit(
                                path, payload_reservation=reserve, payload_byte_limit=workspace)
                            self.assertEqual(actual, expected)
                            self.assertEqual(service.get_runtime_state()["pending_payload_bytes"], 40)
                            actual = None  # Caller retires its returned reference before credit.
                    self.assertEqual(reads, [len(raw) + 1])
                    self.assertEqual(released, [workspace])
                    self.assertEqual(service.get_runtime_state()["pending_payload_bytes"], 0)
                    self.assertEqual(path.read_bytes(), raw)

            valid = json.dumps(base).encode()
            for fault in ("grow", "truncate", "read", "close"):
                with self.subTest(fault=fault):
                    path.write_bytes(valid)
                    calls = []

                    class FailingReader(Reader):
                        def read(self, size):
                            calls.append(size)
                            if fault == "read":
                                raise OSError("injected provenance read failure")
                            return self.handle.read(size)

                        def __exit__(self, *args):
                            self.handle.__exit__(*args)
                            if fault == "close":
                                raise OSError("injected provenance close failure after actual close")

                    def changed_source(candidate, mode="r", *args, **kwargs):
                        if candidate == path and mode == "rb":
                            if fault in ("grow", "truncate"):
                                with original_open(path, "wb") as writer:
                                    writer.write(valid + b" " if fault == "grow" else valid[:-1])
                            return FailingReader(original_open(candidate, mode, *args, **kwargs))
                        return original_open(candidate, mode, *args, **kwargs)

                    with patch.object(Path, "open", changed_source):
                        self.assertIsNone(backend_version.read_bundled_git_commit(
                            path, payload_reservation=reserve))
                    self.assertEqual(calls, [len(valid) + 1])
                    self.assertEqual(service.get_runtime_state()["pending_payload_bytes"], 0)

    def test_bundled_provenance_caller_failure_releases_commit(self) -> None:
        import gc

        with self.create_temp_dir() as tmp_dir:
            source = tmp_dir / backend_version.BUILD_PROVENANCE_FILENAME
            source.write_text(json.dumps({"git_commit": self.VALID_GIT_COMMIT,
                "schema_version": backend_version.BUILD_PROVENANCE_SCHEMA_VERSION,
                "source": backend_version.BUILD_PROVENANCE_SOURCE}), encoding="utf-8")
            service = self.create_service(tmp_dir, True, csv_v1_enabled=False, csv_v2_enabled=True)
            service.apply_config(csv_v2_sidecar_enabled=True)
            csv_path = tmp_dir / "caller-error.csv"
            csv_path.write_bytes(b"Time,Spot\n")
            original_write = Path.write_text
            caught, release_checks = [], []
            previous = sys.getprofile()
            gc_enabled = gc.isenabled()

            def failed_write(path, *args, **kwargs):
                if path == csv_path.with_suffix(".metadata.json"):
                    held_commit = sys._getframe(1).f_locals["runtime_git_commit"]
                    self.assertEqual(held_commit, self.VALID_GIT_COMMIT)
                    try:
                        raise ValueError("injected inner failure")
                    except ValueError as inner:
                        caught.append(inner)
                        raise OSError("injected metadata failure") from inner
                return original_write(path, *args, **kwargs)

            def observe_release(frame, event, arg):
                if (event != "return" or frame.f_code is not CSVLoggerService._reserve_csv_output.__wrapped__.__code__
                        or frame.f_locals.get("size") != 40 or not caught):
                    return
                owner = frame.f_back
                while owner and owner.f_code.co_name != "_write_v2_sidecar":
                    owner = owner.f_back
                if owner is not None:
                    self.assertIsNone(owner.f_locals["runtime_git_commit"])
                    self.assertIsNone(owner.f_locals["payload"])
                    self.assertIsNone(owner.f_locals["prepared"])
                    for error in caught:
                        tb = error.__traceback__
                        while tb:
                            if tb.tb_frame.f_code is failed_write.__code__:
                                self.assertEqual(tb.tb_frame.f_locals, {}, "chained error retains the returned commit")
                            tb = tb.tb_next
                    release_checks.append(True)

            try:
                gc.disable()
                sys.setprofile(observe_release)
                with patch.object(backend_version.sys, "frozen", True, create=True), \
                        patch.object(backend_version, "__file__", str(source.with_name("version.py"))), \
                        patch.object(Path, "write_text", failed_write):
                    service._write_v2_sidecar(csv_path)
            finally:
                sys.setprofile(previous)
                if gc_enabled:
                    gc.enable()
            self.assertEqual(release_checks, [True])
            self.assertEqual(service.get_runtime_state()["pending_payload_bytes"], 0)
            pending, = service.get_runtime_state()["csv_sidecar_pending"]
            self.assertTrue(pending["manual_recovery_required"])
            self.assertEqual(pending["last_error"], "OSError")
            self.assertEqual(csv_path.read_bytes(), b"Time,Spot\n")
            self.assertFalse(csv_path.with_suffix(".metadata.json").exists())

    def test_bundled_provenance_admission_and_retained_commit(self) -> None:
        with self.create_temp_dir() as tmp_dir:
            provenance_path = tmp_dir / backend_version.BUILD_PROVENANCE_FILENAME
            original = json.dumps({
                "git_commit": self.VALID_GIT_COMMIT,
                "schema_version": backend_version.BUILD_PROVENANCE_SCHEMA_VERSION,
                "source": backend_version.BUILD_PROVENANCE_SOURCE,
                "ignored": "온도🙂" * 2048,
            }, ensure_ascii=False).encode("utf-8")
            provenance_path.write_bytes(original)
            service = self.create_service(tmp_dir, True, csv_v1_enabled=False, csv_v2_enabled=True)
            service.apply_config(csv_v2_sidecar_enabled=True)
            csv_path = tmp_dir / "denied-provenance.csv"
            csv_path.write_bytes(b"Time,Spot\n")
            original_open, reads, parses, renders = Path.open, [], [], []

            def observe_open(path, mode="r", *args, **kwargs):
                if path == provenance_path:
                    reads.append(service.get_runtime_state()["pending_payload_bytes"])
                return original_open(path, mode, *args, **kwargs)

            def observe_json(frame, event, arg):
                if event != "call":
                    return
                if frame.f_code is json.loads.__code__:
                    caller = frame.f_back
                    if caller is not None and caller.f_code.co_name == "read_bundled_git_commit":
                        parses.append(service.get_runtime_state()["pending_payload_bytes"])
                if frame.f_code is json.dumps.__code__:
                    value = frame.f_locals.get("obj")
                    if isinstance(value, dict) and "schema_metadata" in value:
                        from backend.FacilityData.persistence_payload import prepare_json_payload
                        _, _, characters, width = prepare_json_payload(value, limit, indent=2, allow_nan=True)
                        renders.append(service.get_runtime_state()["pending_payload_bytes"]
                                       - characters * (width + 8) - 2 * io.DEFAULT_BUFFER_SIZE)

            limit = service.get_runtime_state()["pending_payload_byte_limit"]
            previous = sys.getprofile()
            with patch.object(backend_version.sys, "frozen", True, create=True), \
                    patch.object(backend_version, "__file__", str(provenance_path.with_name("version.py"))), \
                    patch.object(Path, "open", observe_open):
                try:
                    sys.setprofile(observe_json)
                    with service._reserve_csv_output(limit):
                        service._write_v2_sidecar(csv_path)
                        self.assertEqual(reads, [], "bundled provenance read before workspace admission")
                        self.assertEqual(parses, [])
                        self.assertEqual(service.get_runtime_state()["pending_payload_bytes"], limit)
                    pending, = service.get_runtime_state()["csv_sidecar_pending"]
                    self.assertEqual(pending["last_error"], "CSVOutputBudgetExceeded")
                    self.assertTrue(pending["manual_recovery_required"])
                    available = tmp_dir / "available-provenance.csv"
                    available.write_bytes(b"Time,Spot\n")
                    service._write_v2_sidecar(available)
                finally:
                    sys.setprofile(previous)
            workspace = 13 * (len(original) + 1) + 512
            self.assertEqual(reads, [workspace + 40])
            self.assertEqual(parses, [workspace + 40])
            from backend.FacilityData.changeover_candidate_resolution_fact import (
                CHANGEOVER_CANDIDATE_RESOLUTION_FACT_FILENAME,
                PROCESS_PHASE_EVENT_FACT_FILENAME,
                _manifest_content_capacity,
            )
            from backend.FacilityData.spot_config_provenance import _snapshot_content_capacity
            from backend.FacilityData.repository import _image_manifest_content_capacity
            snapshot_credit = _snapshot_content_capacity(config, "not_supported", None, None)[1]
            manifest_credit = sum(_manifest_content_capacity(tmp_dir / name, has_source=False)
                                  for name in (CHANGEOVER_CANDIDATE_RESOLUTION_FACT_FILENAME,
                                               PROCESS_PHASE_EVENT_FACT_FILENAME))
            runtime_credit = backend_version._runtime_info_content_capacity(Path(sys.executable).resolve())
            image_credit = _image_manifest_content_capacity(
                tmp_dir, str(getattr(config, "SPOT_IMAGE_CAPTURE_PATH", "spot_images") or "spot_images")
            )
            self.assertEqual(renders, [40 + 42 + CSV_PERSISTENCE_IDENTITY_WORKSPACE + runtime_credit
                                       + snapshot_credit + manifest_credit + image_credit],
                             "returned content lost its reservation before metadata serialization")
            self.assertEqual(service.get_runtime_state()["pending_payload_bytes"], 0)
            self.assertFalse(csv_path.with_suffix(".metadata.json").exists())
            self.assertEqual(csv_path.read_bytes(), b"Time,Spot\n")
            metadata = json.loads(available.with_suffix(".metadata.json").read_bytes())
            self.assertEqual(metadata["schema_metadata"]["git_commit"], self.VALID_GIT_COMMIT)
            self.assertEqual(provenance_path.read_bytes(), original)

    def test_fixed_sentinel_digest_reuses_verified_contract_without_rendering(self) -> None:
        with self.create_temp_dir() as tmp_dir:
            service = self.create_service(tmp_dir, True, csv_v1_enabled=False, csv_v2_enabled=True)
            baseline = service._spot_temperature_shadow_metadata()
            expected_hash = hashlib.sha256(json.dumps(
                baseline["sentinel_map"], sort_keys=True, separators=(",", ":")
            ).encode("utf-8")).hexdigest()
            rendered = []

            def observe_render(frame, event, arg):
                if event == "call" and frame.f_code is json.dumps.__code__:
                    value = frame.f_locals.get("obj")
                    if isinstance(value, dict) and value.get("version") == baseline["sentinel_map"]["version"]:
                        rendered.append(True)

            limit = service.get_runtime_state()["pending_payload_byte_limit"]
            previous = sys.getprofile()
            try:
                with service._reserve_csv_output(limit):
                    sys.setprofile(observe_render)
                    snapshots = [service._spot_temperature_shadow_metadata() for _ in range(3)]
                    sys.setprofile(previous)
                    self.assertEqual(rendered, [],
                                     "fixed sentinel contract rendered new JSON during metadata construction")
                    self.assertEqual(service.get_runtime_state()["pending_payload_bytes"], limit)
            finally:
                sys.setprofile(previous)
            self.assertEqual(service.get_runtime_state()["pending_payload_bytes"], 0)
            for snapshot in snapshots:
                self.assertEqual(snapshot["sentinel_map"], baseline["sentinel_map"])
                self.assertEqual(snapshot["sentinel_map_sha256"], expected_hash,
                                 "fixed sentinel digest no longer matches the exported contract")
                self.assertIs(snapshot["sentinel_map_sha256"], baseline["sentinel_map_sha256"])
                self.assertIs(snapshot["sentinel_map"]["document_title"], baseline["sentinel_map"]["document_title"])
            # Callers still receive independent mutable containers. Mutating one
            # result must not poison later sidecars or their fixed digest.
            snapshots[0]["sentinel_map"]["invalid_sentinel_meanings"]["6553.4"] = "caller mutation"
            snapshots[0]["sentinel_map"]["invalid_sentinel_values"].append("caller mutation")
            snapshots[0]["sentinel_map"]["page_numbers"].append(999)
            later = service._spot_temperature_shadow_metadata()
            self.assertEqual(later["sentinel_map"], baseline["sentinel_map"])
            self.assertEqual(later["sentinel_map_sha256"], expected_hash)
            self.assertEqual(snapshots[1]["sentinel_map"], baseline["sentinel_map"])

    def test_settings_parser_pressure_preserves_csv_and_pending_metadata(self) -> None:
        import configparser

        with self.create_temp_dir() as tmp_dir:
            service = self.create_service(tmp_dir, True, csv_v1_enabled=False, csv_v2_enabled=True)
            service.apply_config(csv_v2_sidecar_enabled=True)
            settings_path = tmp_dir / "parser-pressure.ini"
            original = b"[SPOT]\nmodel = bounded\n"
            settings_path.write_bytes(original)
            csv_path = tmp_dir / "parser-pressure.csv"
            csv_bytes = b"Time,Spot\n2026-10-30T01:00:00,300\n"
            csv_path.write_bytes(csv_bytes)
            original_open, reads, parses = Path.open, [], []

            def observe_open(path, mode="r", *args, **kwargs):
                if path == settings_path and mode == "rb":
                    reads.append(service.get_runtime_state()["pending_payload_bytes"])
                return original_open(path, mode, *args, **kwargs)

            def observe_parse(frame, event, arg):
                if event == "call" and frame.f_code is configparser.ConfigParser._read.__code__:
                    caller = frame.f_back
                    while caller and caller.f_code.co_name != "compute_settings_file_sha256":
                        caller = caller.f_back
                    if caller is not None:
                        parses.append(True)

            previous = sys.getprofile()
            limit = service.get_runtime_state()["pending_payload_byte_limit"]
            from backend.FacilityData.spot_config_provenance import _snapshot_content_capacity
            snapshot_credit = _snapshot_content_capacity(config, "not_supported", None, None)[1]
            runtime_credit = backend_version._runtime_info_content_capacity(Path(sys.executable).resolve())
            # Keep the source read exactly at the limit after the caller's timestamp,
            # settings identity and runtime content reservations.
            pressure = limit - 5 * (len(original) + 1) - snapshot_credit - 42 - runtime_credit - CSV_PERSISTENCE_IDENTITY_WORKSPACE
            try:
                sys.setprofile(observe_parse)
                # Use a real missing bundled provenance file so this test
                # reaches settings parsing independently of Git workspace
                # admission and the developer checkout's dirty/clean state.
                with patch.object(config, "CONFIG_PATH", settings_path), \
                        patch.object(backend_version.sys, "frozen", True, create=True), \
                        patch.object(backend_version, "__file__", str(tmp_dir / "version.py")), \
                        service._reserve_csv_output(pressure), patch.object(Path, "open", observe_open):
                    service._write_v2_sidecar(csv_path)
                    self.assertEqual(reads, [limit])
                    self.assertEqual(parses, [])
                    pending, = service.get_runtime_state()["csv_sidecar_pending"]
                    self.assertTrue(pending["manual_recovery_required"])
                    self.assertEqual(pending["last_error"], "CSVOutputBudgetExceeded")
                    self.assertEqual(service.get_runtime_state()["pending_payload_bytes"], pressure)
                self.assertEqual(service.get_runtime_state()["pending_payload_bytes"], 0)
                self.assertEqual(csv_path.read_bytes(), csv_bytes)
                self.assertFalse(csv_path.with_suffix(".metadata.json").exists())
                with patch.object(config, "CONFIG_PATH", settings_path):
                    snapshot = service._spot_configuration_snapshot("a" * 40)
                self.assertEqual(snapshot["settings_file_sha256"],
                                 hashlib.sha256(b'{"spot":{"model":"bounded"}}').hexdigest())
                self.assertEqual(parses, [True])
                self.assertEqual(service.get_runtime_state()["pending_payload_bytes"], 0)
                self.assertEqual(settings_path.read_bytes(), original)
            finally:
                sys.setprofile(previous)

    def test_settings_source_growth_keeps_admitted_csv_rows(self) -> None:
        with self.create_temp_dir() as tmp_dir:
            service = self.create_service(tmp_dir, True, csv_v1_enabled=False, csv_v2_enabled=True)
            service.apply_config(csv_v2_sidecar_enabled=True)
            settings_path = tmp_dir / "growing-source.ini"
            original = b"[SPOT]\nmodel = original\n"
            settings_path.write_bytes(original)
            original_open = Path.open
            changed = threading.Event()

            def open_file(path, mode="r", *args, **kwargs):
                if path == settings_path and mode == "rb" and not changed.is_set():
                    self.assertGreaterEqual(service.get_runtime_state()["pending_payload_bytes"],
                                            5 * (len(original) + 1))
                    with original_open(path, "ab") as writer:
                        writer.write(b"# external growth\n")
                    changed.set()
                return original_open(path, mode, *args, **kwargs)

            with patch.object(config, "CONFIG_PATH", settings_path), patch.object(Path, "open", open_file):
                service.start()
                try:
                    for index in range(2):
                        self.assertEqual(service.enqueue_detailed(self.create_data(
                            f"2026-03-09T07:20:2{index}.000", 30.0 + index))["status"], "ACCEPTED")
                    self.assertTrue(changed.wait(5))
                finally:
                    self.assertFalse(service.stop(timeout_sec=5))
            state = service.get_runtime_state()
            self.assertEqual(state["pending_payload_bytes"], 0)
            self.assertEqual(state["pending_event_count"], 0)
            pending, = state["csv_sidecar_pending"]
            self.assertTrue(pending["manual_recovery_required"])
            self.assertEqual(pending["last_error"], "ValueError")
            csv_path, = tmp_dir.glob("Factory_Integrated_Log*.csv")
            with csv_path.open(encoding="utf-8-sig", newline="") as handle:
                self.assertEqual([float(row["MainPress"]) for row in csv.DictReader(handle)], [30.0, 31.0])
            self.assertFalse(csv_path.with_suffix(".metadata.json").exists())
            self.assertFalse(service._csv_sidecar_recovery)
            self.assertEqual(settings_path.read_bytes(), original + b"# external growth\n")

    def test_initial_settings_source_reserves_before_read(self) -> None:
        with self.create_temp_dir() as tmp_dir:
            service = self.create_service(tmp_dir, True, csv_v1_enabled=False, csv_v2_enabled=True)
            service.apply_config(csv_v2_sidecar_enabled=True)
            settings_path = tmp_dir / "source-budget.ini"
            settings_path.write_text("[SPOT]\nmodel = 온도🙂\npassword = excluded\n", encoding="utf-8")
            original = settings_path.read_bytes()
            csv_path = tmp_dir / "denied-source.csv"
            csv_path.write_bytes(b"Time,Spot\n")
            original_open, reads = Path.open, []

            def observe_open(path, mode="r", *args, **kwargs):
                if path == settings_path and mode == "rb":
                    reads.append(service.get_runtime_state()["pending_payload_bytes"])
                return original_open(path, mode, *args, **kwargs)

            limit = service.get_runtime_state()["pending_payload_byte_limit"]
            with patch.object(config, "CONFIG_PATH", settings_path), \
                    service._reserve_csv_output(limit), patch.object(Path, "open", observe_open):
                service._write_v2_sidecar(csv_path)
                self.assertEqual(reads, [], "settings source read before workspace admission")
                pending, = service.get_runtime_state()["csv_sidecar_pending"]
                self.assertEqual(pending["last_error"], "CSVOutputBudgetExceeded")
                self.assertTrue(pending["manual_recovery_required"])
                self.assertEqual(service.get_runtime_state()["pending_payload_bytes"], limit)
            self.assertEqual(service.get_runtime_state()["pending_payload_bytes"], 0)
            self.assertFalse(csv_path.with_suffix(".metadata.json").exists())
            self.assertEqual(csv_path.read_bytes(), b"Time,Spot\n")

            with patch.object(config, "CONFIG_PATH", settings_path), patch.object(Path, "open", observe_open):
                snapshot = service._spot_configuration_snapshot("a" * 40)
            expected = hashlib.sha256(b'{"spot":{"model":"\\uc628\\ub3c4\\ud83d\\ude42"}}').hexdigest()
            self.assertEqual(snapshot["settings_file_sha256"], expected)
            self.assertEqual(len(reads), 1)
            self.assertGreaterEqual(reads[0], len(original))
            self.assertEqual(settings_path.read_bytes(), original)
            self.assertEqual(service.get_runtime_state()["pending_payload_bytes"], 0)

    def test_initial_config_hash_failure_keeps_admitted_csv_rows(self) -> None:
        for fault in ("render", "hash"):
            with self.subTest(fault=fault), self.create_temp_dir() as tmp_dir:
                service = self.create_service(tmp_dir, True, csv_v1_enabled=False, csv_v2_enabled=True)
                service.apply_config(csv_v2_sidecar_enabled=True)
                settings_path = tmp_dir / "hash-error.ini"
                settings_path.write_bytes(b"[SPOT]\nmodel = bounded\n")
                original = settings_path.read_bytes()
                original_dumps, original_sha = json.dumps, hashlib.sha256
                encountered = threading.Event()

                def fail():
                    self.assertGreater(service.get_runtime_state()["pending_payload_bytes"], 0)
                    encountered.set()
                    raise OSError("injected config fingerprint " + fault)

                def render(value, *args, **kwargs):
                    if fault == "render" and isinstance(value, dict) and "spot" in value:
                        fail()
                    return original_dumps(value, *args, **kwargs)

                def hash_bytes(value=b"", *args, **kwargs):
                    if fault == "hash" and value == b'{"spot":{"model":"bounded"}}':
                        fail()
                    return original_sha(value, *args, **kwargs)

                with patch.object(config, "CONFIG_PATH", settings_path), \
                        patch.object(json, "dumps", render), patch.object(hashlib, "sha256", hash_bytes):
                    service.start()
                    try:
                        for index in range(2):
                            self.assertEqual(service.enqueue_detailed(self.create_data(
                                f"2026-03-09T07:20:2{index}.000", 30.0 + index))["status"], "ACCEPTED")
                        self.assertTrue(encountered.wait(5))
                    finally:
                        self.assertFalse(service.stop(timeout_sec=5))
                state = service.get_runtime_state()
                self.assertEqual(state["pending_payload_bytes"], 0)
                self.assertEqual(state["pending_event_count"], 0)
                pending, = state["csv_sidecar_pending"]
                self.assertTrue(pending["manual_recovery_required"])
                self.assertEqual(pending["last_error"], "OSError")
                csv_path, = tmp_dir.glob("Factory_Integrated_Log*.csv")
                with csv_path.open(encoding="utf-8-sig", newline="") as handle:
                    self.assertEqual([float(row["MainPress"]) for row in csv.DictReader(handle)], [30.0, 31.0])
                self.assertFalse(csv_path.with_suffix(".metadata.json").exists())
                self.assertFalse(service._csv_sidecar_recovery)
                self.assertEqual(settings_path.read_bytes(), original)

    def test_initial_config_fingerprint_reserves_before_render(self) -> None:
        from backend.FacilityData import spot_config_provenance as provenance

        with self.create_temp_dir() as tmp_dir:
            service = self.create_service(tmp_dir, True, csv_v1_enabled=False, csv_v2_enabled=True)
            service.apply_config(csv_v2_sidecar_enabled=True)
            settings_path = tmp_dir / "fingerprint.ini"
            settings_path.write_text("[SPOT]\nmodel = 온도🙂\npassword = excluded\n", encoding="utf-8")
            original_settings = settings_path.read_bytes()
            original_dumps, rendered = json.dumps, []

            def observe_render(value, *args, **kwargs):
                if isinstance(value, dict) and ("spot_config_revision" in value or "spot" in value):
                    rendered.append((value, service.get_runtime_state()["pending_payload_bytes"]))
                return original_dumps(value, *args, **kwargs)

            denied = tmp_dir / "denied-config.csv"
            original_csv = b"Time,Spot\n"
            denied.write_bytes(original_csv)
            limit = service.get_runtime_state()["pending_payload_byte_limit"]
            with patch.object(config, "CONFIG_PATH", settings_path), \
                    service._reserve_csv_output(limit), patch.object(json, "dumps", observe_render):
                service._write_v2_sidecar(denied)
                self.assertEqual(rendered, [], "settings fingerprint rendered before workspace admission")
                state = service.get_runtime_state()
                pending, = state["csv_sidecar_pending"]
                self.assertEqual(pending["last_error"], "CSVOutputBudgetExceeded")
                self.assertTrue(pending["manual_recovery_required"])
                self.assertEqual(state["pending_payload_bytes"], limit)
            self.assertFalse(denied.with_suffix(".metadata.json").exists())
            self.assertEqual(denied.read_bytes(), original_csv)
            self.assertEqual(service.get_runtime_state()["pending_payload_bytes"], 0)

            available = tmp_dir / "available-config.csv"
            available.write_bytes(original_csv)
            with patch.object(config, "CONFIG_PATH", settings_path), patch.object(json, "dumps", observe_render):
                service._write_v2_sidecar(available)
            self.assertEqual(len(rendered), 2)
            for payload, reserved in rendered:
                ascii_text = original_dumps(payload, sort_keys=True, separators=(",", ":"))
                self.assertGreaterEqual(reserved, 2 * len(ascii_text))
            snapshot = json.loads(available.with_suffix(".metadata.json").read_bytes())["spot_configuration_snapshot"]
            expected_settings = hashlib.sha256(original_dumps(
                {"spot": {"model": "온도🙂"}}, sort_keys=True, separators=(",", ":")
            ).encode("utf-8")).hexdigest()
            self.assertEqual(snapshot["settings_file_sha256"], expected_settings)
            expected_payload = provenance.build_spot_config_fingerprint_payload(
                config, runtime_git_commit=snapshot["build_git_commit"], settings_file_sha256=expected_settings)
            self.assertEqual(snapshot["spot_config_fingerprint_sha256"], hashlib.sha256(original_dumps(
                expected_payload, sort_keys=True, separators=(",", ":")
            ).encode("utf-8")).hexdigest())
            self.assertEqual(settings_path.read_bytes(), original_settings)
            self.assertEqual(available.read_bytes(), original_csv)
            self.assertEqual(service.get_runtime_state()["pending_payload_bytes"], 0)

    def test_initial_fact_hash_errors_release_workspace_and_keep_csv(self) -> None:
        from backend.FacilityData import changeover_candidate_resolution_fact as fact_module

        for fault in ("open", "read", "hash", "close"):
            with self.subTest(fault=fault), self.create_temp_dir() as tmp_dir:
                service = self.create_service(tmp_dir, True, csv_v1_enabled=False, csv_v2_enabled=True)
                service.apply_config(csv_v2_sidecar_enabled=True)
                fact_path = tmp_dir / "changeover_candidate_resolution_fact.csv"
                original = b"kind,value\nobserved,42\n"
                fact_path.write_bytes(original)
                original_open, original_sha = Path.open, fact_module.sha256
                views, readers, encountered = [], [], threading.Event()

                def fail():
                    encountered.set()
                    raise OSError("injected source hash " + fault)

                class Reader:
                    def __init__(self, handle):
                        self.handle = handle

                    def __enter__(self):
                        return self

                    def __exit__(self, *args):
                        self.handle.close()
                        if fault == "close":
                            fail()

                    def readinto(self, target):
                        self_reserved = service.get_runtime_state()["pending_payload_bytes"]
                        if self_reserved < len(target):
                            raise AssertionError("hash buffer credit released before read")
                        views.append(target)
                        if fault == "read":
                            fail()
                        return self.handle.readinto(target)

                class Hasher:
                    def __init__(self):
                        self.digest = original_sha()

                    def update(self, chunk):
                        if fault == "hash":
                            views.append(chunk)
                            fail()
                        self.digest.update(chunk)

                    def hexdigest(self):
                        return self.digest.hexdigest()

                def open_file(path, mode="r", *args, **kwargs):
                    if path == fact_path and mode == "rb":
                        self.assertEqual(kwargs.get("buffering"), 0)
                        if fault == "open":
                            fail()
                        reader = Reader(original_open(path, mode, *args, **kwargs))
                        readers.append(reader)
                        return reader
                    return original_open(path, mode, *args, **kwargs)

                with patch.object(Path, "open", open_file), patch.object(fact_module, "sha256", Hasher):
                    service.start()
                    try:
                        self.assertEqual(service.enqueue_detailed(
                            self.create_data("2026-03-09T07:20:25.000", 30.0))["status"], "ACCEPTED")
                        self.assertTrue(encountered.wait(5), "Real source hash fault was not reached")
                        self.assertEqual(service.enqueue_detailed(
                            self.create_data("2026-03-09T07:20:26.000", 31.0))["status"], "ACCEPTED")
                    finally:
                        self.assertFalse(service.stop(timeout_sec=5), "Missing metadata became clean closeout")
                for view in views:
                    with self.assertRaises(ValueError, msg="Hash view retained the byte buffer after failure"):
                        len(view)
                self.assertTrue(all(reader.handle.closed for reader in readers))
                state = service.get_runtime_state()
                self.assertEqual(state["pending_payload_bytes"], 0)
                self.assertEqual(state["pending_event_count"], 0)
                self.assertGreaterEqual(state["csv_sidecar_write_failure_count"], 1)
                pending, = state["csv_sidecar_pending"]
                self.assertTrue(pending["manual_recovery_required"])
                self.assertEqual(pending["last_error"], "OSError")
                csv_path, = tmp_dir.glob("Factory_Integrated_Log*.csv")
                with csv_path.open(encoding="utf-8-sig", newline="") as handle:
                    self.assertEqual([float(row["MainPress"]) for row in csv.DictReader(handle)], [30.0, 31.0])
                self.assertEqual(fact_path.read_bytes(), original)
                self.assertFalse(csv_path.with_suffix(".metadata.json").exists())
                self.assertFalse(service._csv_sidecar_recovery)

    def test_initial_fact_hash_uses_reserved_bounded_reads(self) -> None:
        with self.create_temp_dir() as tmp_dir:
            service = self.create_service(tmp_dir, True, csv_v1_enabled=False, csv_v2_enabled=True)
            service.apply_config(csv_v2_sidecar_enabled=True)
            source = b"Time,Spot\n"
            facts = {}
            for name in ("changeover_candidate_resolution_fact", "process_phase_event_fact"):
                path = tmp_dir / (name + ".csv")
                raw = b"kind,value\r\n" + b"observed,42\r\n" * 10000
                path.write_bytes(raw)
                facts[path] = (raw, hashlib.sha256(raw).hexdigest())
            original_open, reads = Path.open, []

            class Reader:
                def __init__(self, handle):
                    self.handle = handle

                def __getattr__(self, name):
                    return getattr(self.handle, name)

                def __enter__(self):
                    self.handle.__enter__()
                    return self

                def __exit__(self, *args):
                    return self.handle.__exit__(*args)

                def read(self, size=-1):
                    reads.append((size, service.get_runtime_state()["pending_payload_bytes"]))
                    return self.handle.read(size)

                def readinto(self, target):
                    reads.append((len(target), service.get_runtime_state()["pending_payload_bytes"]))
                    return self.handle.readinto(target)

            def open_file(path, mode="r", *args, **kwargs):
                handle = original_open(path, mode, *args, **kwargs)
                return Reader(handle) if path in facts and mode == "rb" else handle

            # Normal construction must reserve its actual hash read, before
            # the later aggregate metadata JSON reservation exists.
            csv_path = tmp_dir / "bounded-fact.csv"
            csv_path.write_bytes(source)
            with patch.object(Path, "open", open_file):
                service._write_v2_sidecar(csv_path)
            self.assertTrue(reads)
            for extent, reserved in reads:
                self.assertGreater(reserved, 0, "fact hash read started without CSV workspace")
                self.assertGreater(extent, 0)
                self.assertLessEqual(extent, io.DEFAULT_BUFFER_SIZE)
                self.assertLessEqual(extent, reserved)
            payload = json.loads(csv_path.with_suffix(".metadata.json").read_bytes())
            for path, (raw, digest) in facts.items():
                manifest = payload[path.stem + "_manifest"]
                self.assertEqual(manifest["row_count"], 10000)
                self.assertEqual(manifest["sha256"], digest)
                self.assertEqual(path.read_bytes(), raw)
            self.assertEqual(csv_path.read_bytes(), source)
            self.assertEqual(service.get_runtime_state()["pending_payload_bytes"], 0)

            denied = tmp_dir / "denied-fact.csv"
            denied.write_bytes(source)
            reads.clear()
            limit = service.get_runtime_state()["pending_payload_byte_limit"]
            with service._reserve_csv_output(limit), patch.object(Path, "open", open_file):
                service._write_v2_sidecar(denied)
                self.assertEqual(reads, [], "Denied hash workspace must not read file bytes")
                state = service.get_runtime_state()
                self.assertEqual(state["pending_payload_bytes"], limit)
                pending, = state["csv_sidecar_pending"]
                self.assertEqual(pending["last_error"], "CSVOutputBudgetExceeded")
                self.assertTrue(pending["manual_recovery_required"])
            self.assertEqual(service.get_runtime_state()["pending_payload_bytes"], 0)
            self.assertFalse(denied.with_suffix(".metadata.json").exists())
            self.assertEqual(denied.read_bytes(), source)
            for path, (raw, _) in facts.items():
                self.assertEqual(path.read_bytes(), raw)

    def test_registered_metadata_above_trace_segment_limit_closes_and_validates(self) -> None:
        from backend.FacilityData.persistence_trace import TRACE_SEGMENT_BYTE_LIMIT

        with self.create_temp_dir() as tmp_dir, patch.object(config, "SPOT_MODEL_INFO", "é" * (2 * 1024**2)):
            service = self.create_service(tmp_dir, True, csv_v1_enabled=False, csv_v2_enabled=True)
            service.apply_config(csv_v2_sidecar_enabled=True)
            service.start()
            try:
                receipt = service.enqueue_detailed(self.create_data("2026-03-09T07:20:25.000", 30.0))
                self.assertEqual(receipt["status"], "ACCEPTED")
            finally:
                stopped = service.stop(timeout_sec=15)
            files = list(tmp_dir.glob("Factory_Integrated_Log_v2_*.csv"))
            self.assertEqual(len(files), 1)
            metadata_path = files[0].with_suffix(".metadata.json")
            self.assertGreater(metadata_path.stat().st_size, TRACE_SEGMENT_BYTE_LIMIT)
            self.assertTrue(stopped, service.get_runtime_state())
            metadata = json.loads(metadata_path.read_bytes())
            self.assertEqual(metadata["spot_configuration_snapshot"]["spot_model_info"], config.SPOT_MODEL_INFO)
            self.assertTrue(metadata["csv_closeout"]["finalized"])
            with files[0].open(encoding="utf-8-sig", newline="") as handle:
                rows = list(csv.DictReader(handle))
            self.assertEqual(len(rows), 1)
            state = service.get_runtime_state()
            self.assertEqual(state["pending_payload_bytes"], 0)
            self.assertEqual(state["csv_sidecar_pending"], [])
            self.assertEqual(state["csv_sidecar_write_failure_count"], 0)
            traces = sorted(tmp_dir.rglob("*.trace.jsonl"))
            self.assertTrue(all(path.stat().st_size <= TRACE_SEGMENT_BYTE_LIMIT for path in traces))
            verified = validate_csv_persistence_trace(traces, data_roots=[tmp_dir])
            self.assertEqual(verified["issues"], [])
            self.assertEqual(verified["csv_integrity_status"], "VERIFIED")
            self.assertEqual(verified["checked_csv_rows"], 1)

    def test_existing_metadata_above_trace_limit_registers_without_rewriting(self) -> None:
        from backend.FacilityData.persistence_trace import TRACE_SEGMENT_BYTE_LIMIT

        with self.create_temp_dir() as tmp_dir, patch.object(config, "SPOT_MODEL_INFO", "é" * (2 * 1024**2)):
            original = self.create_service(tmp_dir, True, csv_v1_enabled=False, csv_v2_enabled=True)
            original.apply_config(csv_v2_sidecar_enabled=True)
            path = tmp_dir / "existing-large-metadata.csv"
            path.write_text("Time,Spot\n", encoding="utf-8")
            with path.open("r+", encoding="utf-8") as handle:
                original._write_v2_sidecar(path, csv_handle=handle)
            metadata_path = path.with_suffix(".metadata.json")
            original_metadata, original_csv = metadata_path.read_bytes(), path.read_bytes()
            self.assertGreater(len(original_metadata), TRACE_SEGMENT_BYTE_LIMIT)
            replacement = self.create_service(tmp_dir, True, csv_v1_enabled=False, csv_v2_enabled=True)
            replacement.apply_config(csv_v2_sidecar_enabled=True)
            with path.open("r+", encoding="utf-8") as handle:
                replacement._write_v2_sidecar(path, csv_handle=handle)
            self.assertEqual(metadata_path.read_bytes(), original_metadata)
            self.assertEqual(path.read_bytes(), original_csv)
            state = replacement.get_runtime_state()
            self.assertEqual(state["csv_sidecar_pending"], [])
            self.assertEqual(state["pending_payload_bytes"], 0)
            self.assertEqual(state["csv_sidecar_write_failure_count"], 0)
            receipt, = replacement._csv_sidecar_receipts.values()
            self.assertIsNone(receipt.registration)
            self.assertEqual(receipt.expected_bytes, len(original_metadata))
            self.assertEqual(receipt.expected_sha256, hashlib.sha256(original_metadata).hexdigest())

    def test_metadata_commit_read_fits_owned_workspace(self) -> None:
        with self.create_temp_dir() as tmp_dir:
            service = self.create_service(tmp_dir, True, csv_v1_enabled=False, csv_v2_enabled=True)
            service.apply_config(csv_v2_sidecar_enabled=True)
            original_commit, original_open = service._record_csv_metadata_commit, Path.open
            original_reserve = service._reserve_csv_output
            reading = threading.local()
            reads = []

            class Reader:
                def __init__(self, handle):
                    self.handle = handle

                def __getattr__(self, name):
                    return getattr(self.handle, name)

                def __enter__(self):
                    self.handle.__enter__()
                    return self

                def __exit__(self, *args):
                    return self.handle.__exit__(*args)

                def read(self, size=-1):
                    reads.append((size, service.get_runtime_state()["pending_payload_bytes"],
                                  reading.expected, reading.text_bytes, reading.stage_bytes))
                    return self.handle.read(size)

            def open_file(path, mode="r", *args, **kwargs):
                handle = original_open(path, mode, *args, **kwargs)
                if getattr(reading, "active", False) and path.name.endswith(".metadata.json") and mode == "rb":
                    return Reader(handle)
                return handle

            def record_commit(csv_path, metadata_path, owner):
                highest = 0 if owner.content.isascii() else ord(max(owner.content))
                width = 4 if highest > 0xFFFF else 2 if highest > 0xFF else 1
                reading.expected = owner.expected_bytes
                reading.text_bytes = len(owner.content) * width
                reading.stage_bytes = len(owner.content) * (width + 8) + 2 * io.DEFAULT_BUFFER_SIZE
                reading.active = True
                try:
                    return original_commit(csv_path, metadata_path, owner)
                finally:
                    reading.active = False

            def reserve_output(size, **kwargs):
                self.assertFalse(getattr(reading, "active", False),
                                 "Evidence read must reuse, not charge again for, its staged workspace")
                return original_reserve(size, **kwargs)

            with patch.object(service, "_record_csv_metadata_commit", record_commit), \
                    patch.object(service, "_reserve_csv_output", reserve_output), \
                    patch.object(Path, "open", open_file):
                service.start()
                try:
                    self.assertEqual(service.enqueue_detailed(
                        self.create_data("2026-03-09T07:20:25.000", 30.0))["status"], "ACCEPTED")
                finally:
                    self.assertTrue(service.stop(timeout_sec=5))
            self.assertTrue(reads, "Real closeout must read the final metadata")
            for requested, reserved, expected, text_bytes, stage_bytes in reads:
                self.assertGreater(requested, 0)
                self.assertLessEqual(requested + io.DEFAULT_BUFFER_SIZE, reserved,
                                     "metadata evidence requests more read workspace than reserved")
                self.assertEqual(requested, expected + 1)
                self.assertLessEqual(text_bytes + requested + io.DEFAULT_BUFFER_SIZE, stage_bytes)
                self.assertLessEqual(stage_bytes, reserved)
            paths = sorted(tmp_dir.rglob("*.trace.jsonl"))
            result = validate_csv_persistence_trace(paths, data_roots=[tmp_dir])
            self.assertEqual(result["issues"], [])
            self.assertEqual(result["csv_integrity_status"], "VERIFIED")
            self.assertEqual(result["checked_csv_rows"], 1)
            self.assertEqual(service.get_runtime_state()["pending_payload_bytes"], 0)

    def test_unregistered_reader_keeps_credit_for_uncertain_close(self) -> None:
        with self.create_temp_dir() as tmp_dir:
            producer = self.create_service(tmp_dir, True, csv_v1_enabled=False, csv_v2_enabled=True)
            producer.apply_config(csv_v2_sidecar_enabled=True)
            csv_path = tmp_dir / "offline-read-credit.csv"
            csv_path.write_text("Time,Spot\n", encoding="utf-8")
            producer._write_v2_sidecar(csv_path)
            metadata = csv_path.with_suffix(".metadata.json")
            payload = json.loads(metadata.read_bytes())
            payload["source_lifetime_probe"] = "온도🙂\n" * 10000
            metadata.write_text(json.dumps(payload, ensure_ascii=False, indent=2), encoding="utf-8")
            originals = {path: path.read_bytes() for path in (csv_path, metadata)}
            offline = self.create_service(tmp_dir, False)
            self.assertFalse(offline._csv_sidecar_receipts)
            self.assertFalse(offline._csv_sidecar_generations)
            original_open, readers, read_credit = Path.open, [], []

            class Reader:
                def __init__(self, handle):
                    self.handle = handle

                def __getattr__(self, name):
                    return getattr(self.handle, name)

                def read(self, size=-1):
                    read_credit.append(offline.get_runtime_state()["pending_payload_bytes"])
                    return self.handle.read(size)

                def close(self):
                    raise OSError("injected unregistered reader close uncertainty")

            def open_file(path, mode="r", *args, **kwargs):
                handle = original_open(path, mode, *args, **kwargs)
                if path == metadata and mode == "rb":
                    reader = Reader(handle)
                    readers.append(reader)
                    return reader
                return handle

            try:
                with patch.object(Path, "open", open_file):
                    self.assertIsNone(offline._suppress_spot_observation_fact_manifest_for_csv(csv_path))
                self.assertEqual(len(readers), 1)
                self.assertFalse(readers[0].closed)
                self.assertIs(offline._csv_metadata_read_failures[metadata], readers[0])
                self.assertGreaterEqual(offline.get_runtime_state()["pending_payload_bytes"], io.DEFAULT_BUFFER_SIZE,
                                        "unregistered metadata handle retained without workspace credit")
                self.assertEqual(len(read_credit), 1)
                self.assertGreaterEqual(read_credit[0], len(originals[metadata]) + io.DEFAULT_BUFFER_SIZE,
                                        "unregistered source read began without workspace credit")
                self.assertFalse(offline.stop())
                retained_credit = offline.get_runtime_state()["pending_payload_bytes"]
                self.assertIsNone(offline._suppress_spot_observation_fact_manifest_for_csv(csv_path))
                self.assertEqual(len(read_credit), 1)
                self.assertEqual(offline.get_runtime_state()["pending_payload_bytes"], retained_credit)
                self.assertFalse(offline._csv_sidecar_pending)
                self.assertFalse(offline._csv_sidecar_receipts)
                self.assertEqual({path: path.read_bytes() for path in originals}, originals)
            finally:
                for reader in readers:
                    reader.handle.close()

    def test_metadata_commit_failures_preserve_owned_evidence_and_retry(self) -> None:
        for fault in ("read", "boundary", "replace", "content", "short", "oversize", "close_before", "close_after"):
            with self.subTest(fault=fault), self.create_temp_dir() as tmp_dir:
                service = self.create_service(tmp_dir, True, csv_v1_enabled=False, csv_v2_enabled=True)
                service.apply_config(csv_v2_sidecar_enabled=True)
                original_commit = service._record_csv_metadata_commit
                original_boundary, original_open = service._append_csv_file_boundary, Path.open
                reading = threading.local()
                blocked, recovered = threading.Event(), threading.Event()
                blocked.set()
                handles, attempts, snapshots = [], [], []

                class Reader:
                    def __init__(self, handle):
                        self.handle = handle

                    def __getattr__(self, name):
                        return getattr(self.handle, name)

                    def read(self, size=-1):
                        if fault == "read" and blocked.is_set():
                            raise OSError("injected final evidence read failure")
                        return self.handle.read(size)

                    def close(self):
                        if fault.startswith("close") and blocked.is_set():
                            if fault == "close_after":
                                self.handle.close()
                            raise OSError("injected final evidence close failure")
                        self.handle.close()

                def open_file(path, mode="r", *args, **kwargs):
                    handle = original_open(path, mode, *args, **kwargs)
                    if getattr(reading, "active", False) and path.name.endswith(".metadata.json") and mode == "rb":
                        wrapped = Reader(handle)
                        handles.append(wrapped)
                        return wrapped
                    return handle

                def append_boundary(record):
                    if record.get("kind") == "csv_metadata_commit" and fault == "boundary" and blocked.is_set():
                        raise OSError("injected final evidence trace failure")
                    return original_boundary(record)

                def record_commit(csv_path, metadata_path, owner):
                    if not attempts:
                        before = metadata_path.read_bytes()
                        if fault == "replace":
                            metadata_path.rename(metadata_path.with_suffix(".preserved"))
                            metadata_path.write_bytes(before)
                        elif fault == "content":
                            metadata_path.write_bytes(b"[" + before[1:])
                        elif fault == "short":
                            metadata_path.write_bytes(before[:-1])
                        elif fault == "oversize":
                            metadata_path.write_bytes(before + b"x" * (1024 * 1024))
                        snapshots.append((csv_path.read_bytes(), metadata_path.read_bytes()))
                    attempts.append(time.monotonic())
                    reading.active = True
                    try:
                        original_commit(csv_path, metadata_path, owner)
                        recovered.set()
                    finally:
                        reading.active = False

                service.start()
                try:
                    self.assertEqual(service.enqueue_detailed(
                        self.create_data("2026-03-09T07:20:25.000", 30.0))["status"], "ACCEPTED")
                    deadline = time.monotonic() + 5
                    while service.get_runtime_state()["pending_event_count"] and time.monotonic() < deadline:
                        time.sleep(.01)
                    self.assertEqual(service.get_runtime_state()["pending_event_count"], 0)
                    csv_path, = tmp_dir.glob("Factory_Integrated_Log_v2_*.csv")
                    metadata_path = csv_path.with_suffix(".metadata.json")
                    with patch.object(service, "_record_csv_metadata_commit", record_commit), \
                            patch.object(service, "_append_csv_file_boundary", append_boundary), \
                            patch.object(Path, "open", open_file):
                        self.assertIsNone(service.refresh_spot_observation_fact_manifest_for_csv(csv_path))
                        self.assertEqual(len(attempts), 1)
                        state = service.get_runtime_state()
                        pending, = state["csv_sidecar_pending"]
                        retryable = fault in ("read", "boundary")
                        self.assertEqual(pending["manual_recovery_required"], not retryable)
                        self.assertGreater(pending["recovery_payload_bytes"], 0)
                        self.assertGreaterEqual(state["pending_payload_bytes"], pending["recovery_payload_bytes"])
                        owner, = service._csv_sidecar_recovery.values()
                        if fault == "close_before":
                            self.assertIs(owner.unclosed_handle, handles[-1])
                            self.assertFalse(owner.unclosed_handle.closed)
                        else:
                            self.assertIsNone(owner.unclosed_handle)
                        if retryable:
                            blocked.clear()
                            self.assertTrue(recovered.wait(5), "Evidence retry did not run without new arrivals")
                            self.assertGreaterEqual(len(attempts), 2)
                        self.assertEqual(metadata_path.read_bytes(), snapshots[0][1],
                                         "Evidence verification/retry must not rewrite its source")
                        self.assertFalse(service.stop(timeout_sec=5), "Past evidence failure must remain recorded")
                        self.assertEqual(csv_path.read_bytes(), snapshots[0][0])
                        state = service.get_runtime_state()
                        if retryable:
                            self.assertFalse(state["csv_sidecar_pending"])
                            self.assertEqual(state["pending_payload_bytes"], 0)
                            # This test requested closeout while the CSV handle
                            # was still active. Stop must not reuse that retired
                            # row range as a second verified closeout.
                            final = json.loads(metadata_path.read_bytes())
                            self.assertFalse(final["spot_observation_fact_closeout"]["finalized"])
                        else:
                            self.assertEqual(metadata_path.read_bytes(), snapshots[0][1])
                            self.assertTrue(state["csv_sidecar_pending"][0]["manual_recovery_required"])
                            self.assertGreater(state["pending_payload_bytes"], 0)
                            self.assertEqual(len(attempts), 1)
                            with self.assertRaisesRegex(RuntimeError, "metadata remains unresolved"):
                                service.start()
                finally:
                    service.stop(timeout_sec=5)
                    for handle in handles:
                        handle.handle.close()

    def test_unregistered_metadata_budget_denial_preserves_source_and_retries(self) -> None:
        from backend.FacilityData.repository import CSV_PENDING_PAYLOAD_BYTE_LIMIT

        with self.create_temp_dir() as tmp_dir:
            producer = self.create_service(tmp_dir, True, csv_v1_enabled=False, csv_v2_enabled=True)
            producer.apply_config(csv_v2_sidecar_enabled=True)
            csv_path = tmp_dir / "offline-budget.csv"
            csv_path.write_text("Time,Spot\n", encoding="utf-8")
            producer._write_v2_sidecar(csv_path)
            metadata = csv_path.with_suffix(".metadata.json")
            originals = {path: path.read_bytes() for path in (csv_path, metadata)}
            offline = self.create_service(tmp_dir, False)
            original_open, reads = Path.open, []

            def open_file(path, mode="r", *args, **kwargs):
                if path == metadata and mode == "rb":
                    reads.append(path)
                return original_open(path, mode, *args, **kwargs)

            pressure = CSV_PENDING_PAYLOAD_BYTE_LIMIT - io.DEFAULT_BUFFER_SIZE
            with offline._reserve_csv_output(pressure):
                competing_payload = bytearray(pressure)
                try:
                    self.assertEqual(len(competing_payload), pressure)
                    with patch.object(Path, "open", open_file):
                        self.assertIsNone(offline._suppress_spot_observation_fact_manifest_for_csv(csv_path))
                    self.assertEqual(reads, [], "Denied workspace must not open the source file")
                    self.assertEqual(offline.get_runtime_state()["pending_payload_bytes"], pressure)
                    self.assertFalse(offline._csv_metadata_read_failures)
                    self.assertFalse(offline._csv_metadata_read_reservations)
                    self.assertFalse(offline._csv_sidecar_pending)
                    self.assertFalse(offline._csv_sidecar_receipts)
                    self.assertEqual({path: path.read_bytes() for path in originals}, originals)
                finally:
                    del competing_payload
            self.assertEqual(offline.get_runtime_state()["pending_payload_bytes"], 0)
            self.assertEqual(offline._suppress_spot_observation_fact_manifest_for_csv(
                csv_path, reason="budget-retry"), metadata)
            self.assertEqual(json.loads(metadata.read_bytes())["spot_observation_fact_closeout"]["reason"], "budget-retry")
            self.assertEqual(csv_path.read_bytes(), originals[csv_path])
            self.assertEqual(offline.get_runtime_state()["pending_payload_bytes"], 0)
            self.assertTrue(offline.stop())

    def test_metadata_decode_failure_retains_credit_until_error_is_released(self) -> None:
        for operation, registered in ((op, owner) for op in ("refresh", "suppress") for owner in (True, False)):
            with self.subTest(operation=operation, registered=registered):
                self._assert_metadata_decode_failure_credit(operation=operation, registered=registered)

    def _assert_metadata_decode_failure_credit(self, *, operation: str, registered: bool) -> None:
        from logging.handlers import BufferingHandler, QueueHandler
        import weakref
        from backend.FacilityData.persistence_payload import decoded_string_bytes

        with self.create_temp_dir() as tmp_dir:
            service = self.create_service(tmp_dir, True, csv_v1_enabled=False, csv_v2_enabled=True)
            service.apply_config(csv_v2_sidecar_enabled=True)
            csv_path = tmp_dir / "read-error-lifetime.csv"
            csv_path.write_text("Time,Spot\n", encoding="utf-8")
            service._write_v2_sidecar(csv_path)
            metadata = csv_path.with_suffix(".metadata.json")
            fixture = json.loads(metadata.read_bytes())
            fixture["source_lifetime_probe"] = "온도🙂\n" * 10000
            original = json.dumps(fixture, ensure_ascii=False, indent=2).encode("utf-8")
            metadata.write_bytes(original)
            with csv_path.open("r+", encoding="utf-8") as handle:
                service._write_v2_sidecar(csv_path, csv_handle=handle)
            self.assertEqual(service.get_runtime_state()["pending_payload_bytes"], 0)
            receipt, = service._csv_sidecar_receipts.values()
            self.assertEqual(receipt.expected_sha256, hashlib.sha256(original).hexdigest())
            if not registered:
                service = self.create_service(tmp_dir, False)
            # Same-size external corruption reaches the real JSON decoder;
            # the registered identity/expected digest are not rewritten.
            corrupted = b"[" + original[1:]
            metadata.write_bytes(corrupted)
            observations, errors, releases = [], [], []
            original_reserve = service._reserve_csv_output
            original_format = json.JSONDecodeError.__str__

            def observe_format(error):
                errors.append(weakref.ref(error))
                observations.append((decoded_string_bytes(error.doc), service.get_runtime_state()["pending_payload_bytes"]))
                return original_format(error)

            @contextmanager
            def observe_release(size):
                with original_reserve(size):
                    try:
                        yield
                    finally:
                        releases.append(any(reference() is not None for reference in errors))

            retaining_handler = BufferingHandler(8)
            log_queue = queue.Queue()
            queued_handler = QueueHandler(log_queue)
            service.logger.addHandler(retaining_handler)
            service.logger.addHandler(queued_handler)
            try:
                with (patch.object(service, "_reserve_csv_output", observe_release),
                      patch.object(json.JSONDecodeError, "__str__", observe_format)):
                    update = (service.refresh_spot_observation_fact_manifest_for_csv if operation == "refresh"
                              else service._suppress_spot_observation_fact_manifest_for_csv)
                    result = update(csv_path)
                retained, = retaining_handler.buffer
            finally:
                service.logger.removeHandler(retaining_handler)
                service.logger.removeHandler(queued_handler)
                retaining_handler.close()
                queued_handler.close()
            self.assertIsNone(result)
            self.assertEqual(len(observations), 1)
            doc_bytes, reserved = observations[0]
            self.assertGreater(doc_bytes, 100000)
            self.assertGreaterEqual(reserved, doc_bytes,
                                    "metadata decode error outlived its read reservation")
            self.assertEqual(releases, [False], "Read credit returned while the decode error still held its source")
            self.assertTrue(all(reference() is None for reference in errors))
            self.assertIsInstance(retained.args[0], str)
            self.assertIsNone(retained.exc_info)
            queued = log_queue.get_nowait()
            self.assertIsNone(queued.args)
            self.assertIsNone(queued.exc_info)
            self.assertEqual(retained.getMessage(), queued.getMessage())
            self.assertIn("line", queued.getMessage())
            self.assertTrue(log_queue.empty())
            if registered:
                pending, = service.get_runtime_state()["csv_sidecar_pending"]
                self.assertTrue(pending["manual_recovery_required"])
                self.assertEqual(pending["last_error"], "JSONDecodeError")
            else:
                self.assertFalse(service._csv_sidecar_pending)
                self.assertFalse(service._csv_sidecar_receipts)
                self.assertFalse(service._csv_metadata_read_failures)
                self.assertTrue(service.stop())
            self.assertEqual(service.get_runtime_state()["pending_payload_bytes"], 0)
            self.assertEqual(receipt.expected_sha256, hashlib.sha256(original).hexdigest())
            self.assertIsNone(receipt.unclosed_handle)
            self.assertEqual(metadata.read_bytes(), corrupted)
            self.assertEqual(csv_path.read_text(encoding="utf-8"), "Time,Spot\n")
            self.assertFalse(metadata.with_name(metadata.name + ".tmp").exists())

    def test_metadata_source_stays_reserved_until_update_finishes(self) -> None:
        for fail_open, registered in ((fault, owner) for fault in (False, True) for owner in (True, False)):
            with self.subTest(fail_open=fail_open, registered=registered):
                self._assert_metadata_source_reservation_lifetime(fail_open=fail_open, registered=registered)

    def _assert_metadata_source_reservation_lifetime(self, *, fail_open: bool, registered: bool) -> None:
        from backend.FacilityData import repository as repository_module
        from backend.FacilityData.persistence_payload import decoded_string_bytes

        with self.create_temp_dir() as tmp_dir:
            service = self.create_service(tmp_dir, True, csv_v1_enabled=False, csv_v2_enabled=True)
            service.apply_config(csv_v2_sidecar_enabled=True)
            csv_path = tmp_dir / "read-lifetime.csv"
            csv_path.write_text("Time,Spot\n", encoding="utf-8")
            service._write_v2_sidecar(csv_path)
            metadata = csv_path.with_suffix(".metadata.json")
            fixture = json.loads(metadata.read_bytes())
            fixture["source_lifetime_probe"] = "온도🙂\n" * 10000
            metadata.write_text(json.dumps(fixture, ensure_ascii=False, indent=2), encoding="utf-8")
            # Register the actual existing bytes through the normal identity
            # checks, rather than inventing a receipt for the larger fixture.
            with csv_path.open("r+", encoding="utf-8") as handle:
                service._write_v2_sidecar(csv_path, csv_handle=handle)
            if not registered:
                service = self.create_service(tmp_dir, False)
            self.assertEqual(service.get_runtime_state()["csv_sidecar_pending"], [])
            self.assertEqual(service.get_runtime_state()["pending_payload_bytes"], 0)
            original_prepare = repository_module.prepare_json_payload
            original_reserve = service._reserve_csv_output
            original_open = Path.open
            original_metadata = metadata.read_bytes()
            observations = []
            owned_roots = []
            releases = []

            @contextmanager
            def observe_credit(size):
                with original_reserve(size):
                    try:
                        yield
                    finally:
                        if owned_roots:
                            releases.append((decoded_string_bytes(owned_roots[0]),
                                             service.get_runtime_state()["pending_payload_bytes"] - size))

            def open_file(path, mode="r", *args, **kwargs):
                if fail_open and path == metadata.with_name(metadata.name + ".tmp") and mode == "x":
                    raise PermissionError("injected source lifetime consumer failure")
                return original_open(path, mode, *args, **kwargs)

            def observe_source(value, *args, **kwargs):
                if isinstance(value, dict) and "source_lifetime_probe" in value:
                    owned_roots.append(value)
                    observations.append((decoded_string_bytes(value),
                                         service.get_runtime_state()["pending_payload_bytes"]))
                return original_prepare(value, *args, **kwargs)

            with patch.object(repository_module, "prepare_json_payload", observe_source), \
                    patch.object(service, "_reserve_csv_output", observe_credit), \
                    patch.object(Path, "open", open_file):
                result = service._suppress_spot_observation_fact_manifest_for_csv(
                    csv_path, reason="source-lifetime")
            self.assertEqual(len(observations), 1)
            source_bytes, reserved = observations[0]
            self.assertGreater(source_bytes, 100000)
            self.assertGreaterEqual(reserved, source_bytes,
                                    "metadata source strings outlived their read reservation")
            self.assertTrue(releases)
            for live_bytes, remaining_credit in releases:
                self.assertGreaterEqual(remaining_credit, live_bytes,
                                        "source credit returned before owned strings were cleared")
            self.assertEqual(releases[-1], (0, 0))
            self.assertEqual(owned_roots, [{}])
            result_payload = json.loads(metadata.read_bytes())
            self.assertEqual(result_payload["source_lifetime_probe"], fixture["source_lifetime_probe"])
            if fail_open:
                self.assertIsNone(result)
                self.assertEqual(metadata.read_bytes(), original_metadata)
                if registered:
                    pending, = service.get_runtime_state()["csv_sidecar_pending"]
                    self.assertTrue(pending["manual_recovery_required"])
                    self.assertEqual(pending["last_error"], "PermissionError")
                else:
                    self.assertFalse(service._csv_sidecar_pending)
                    self.assertFalse(service._csv_sidecar_receipts)
            else:
                self.assertEqual(result, metadata)
                self.assertEqual(result_payload["spot_observation_fact_closeout"]["reason"], "source-lifetime")
                self.assertEqual(service.get_runtime_state()["csv_sidecar_pending"], [])
            self.assertEqual(csv_path.read_text(encoding="utf-8"), "Time,Spot\n")
            self.assertEqual(service.get_runtime_state()["pending_payload_bytes"], 0)
            self.assertFalse(metadata.with_name(metadata.name + ".tmp").exists())

    def test_sidecar_conversion_cleanup_failure_retains_native_owner(self) -> None:
        import ctypes
        from ctypes import wintypes
        import msvcrt
        from types import SimpleNamespace

        api = ctypes.WinDLL("kernel32", use_last_error=True)
        api.CreateFileW.argtypes = [wintypes.LPCWSTR, wintypes.DWORD, wintypes.DWORD, ctypes.c_void_p,
                                   wintypes.DWORD, wintypes.DWORD, wintypes.HANDLE]
        api.CreateFileW.restype = wintypes.HANDLE
        api.CloseHandle.argtypes = [wintypes.HANDLE]
        api.CloseHandle.restype = wintypes.BOOL
        api.GetFileType.argtypes = [wintypes.HANDLE]
        api.GetFileType.restype = wintypes.DWORD
        real_open_fd, real_fdopen, real_close_fd = msvcrt.open_osfhandle, os.fdopen, os.close
        real_open = MetadataFile.open
        cases = [(target, stage, cleanup) for target in ("original", "staged")
                 for stage in ("native", "descriptor", "stream")
                 for cleanup in (("clean",) if stage == "native" else ("clean", "before", "after"))]
        for target, stage, cleanup in cases:
            with self.subTest(target=target, stage=stage, cleanup=cleanup), self.create_temp_dir() as tmp_dir:
                service = self.create_service(tmp_dir, True, csv_v1_enabled=False, csv_v2_enabled=True)
                service.apply_config(csv_v2_sidecar_enabled=True)
                service.start()
                owners, attempts, cleanup_calls = [], [], []
                native_paths, descriptor_handles = {}, {}
                actually_closed = set()
                faults_active = True

                def wait_for(predicate, message):
                    deadline = time.monotonic() + 6
                    while time.monotonic() < deadline:
                        with service._csv_sidecar_update_lock:
                            state = service.get_runtime_state()
                            if predicate(state):
                                return state
                        time.sleep(.01)
                    self.fail(message)

                def open_owner(owned):
                    owners.append(owned)
                    return real_open(owned)

                def create_file(*args):
                    path = Path(args[0])
                    attempts.append(path)
                    if faults_active and stage == "native" and path == target_path:
                        ctypes.set_last_error(5)
                        return ctypes.c_void_p(-1).value
                    handle = api.CreateFileW(*args)
                    if handle != ctypes.c_void_p(-1).value:
                        native_paths[handle] = path
                    return handle

                def open_fd(handle, flags):
                    if faults_active and stage == "descriptor" and native_paths[handle] == target_path:
                        raise OSError("injected descriptor allocation failure")
                    fd = real_open_fd(handle, flags)
                    descriptor_handles[fd] = handle
                    return fd

                def fdopen(fd, *args, **kwargs):
                    if (faults_active and stage == "stream" and fd in descriptor_handles
                            and native_paths[descriptor_handles[fd]] == target_path):
                        raise OSError("injected stream allocation failure")
                    return real_fdopen(fd, *args, **kwargs)

                def close_handle(handle):
                    cleanup_calls.append(("native", handle))
                    failed = faults_active and cleanup != "clean" and native_paths[handle] == target_path
                    if not failed or cleanup == "after":
                        self.assertTrue(api.CloseHandle(handle))
                        actually_closed.add(handle)
                    if failed:
                        ctypes.set_last_error(5)
                        return 0
                    return 1

                def close_fd(fd):
                    handle = descriptor_handles.get(fd)
                    if handle is None or native_paths[handle] != target_path:
                        return real_close_fd(fd)
                    cleanup_calls.append(("descriptor", handle))
                    failed = faults_active and cleanup != "clean"
                    if not failed or cleanup == "after":
                        real_close_fd(fd)
                        actually_closed.add(handle)
                    if failed:
                        raise OSError("injected descriptor close uncertainty")

                proxy = SimpleNamespace(CreateFileW=create_file, CloseHandle=close_handle,
                                        SetFileInformationByHandle=api.SetFileInformationByHandle)
                try:
                    self.assertEqual(service.enqueue_detailed(
                        self.create_data("2026-03-09T07:20:25.000", 30.0))["status"], "ACCEPTED")
                    initial = wait_for(lambda state: not state["pending_event_count"], "CSV row did not finish")
                    csv_path, = tmp_dir.glob("Factory_Integrated_Log*.csv")
                    metadata = csv_path.with_suffix(".metadata.json")
                    staged = metadata.with_name(metadata.name + ".tmp")
                    target_path = metadata if target == "original" else staged
                    originals = {csv_path: csv_path.read_bytes(), metadata: metadata.read_bytes()}
                    with service._csv_sidecar_update_lock, \
                            patch("backend.FacilityData.metadata_publication.ctypes.WinDLL", return_value=proxy), \
                            patch.object(MetadataFile, "open", open_owner), \
                            patch.object(msvcrt, "open_osfhandle", open_fd), \
                            patch.object(os, "fdopen", fdopen), patch.object(os, "close", close_fd):
                        self.assertIsNone(service._suppress_spot_observation_fact_manifest_for_csv(csv_path))
                        self.assertEqual(attempts, [metadata] if target == "original" else [metadata, staged])
                        state = service.get_runtime_state()
                        pending, = state["csv_sidecar_pending"]
                        recovery, = service._csv_sidecar_recovery.values()
                        self.assertEqual(pending["config_generation"], initial["csv_config_generation"])
                        self.assertGreater(pending["recovery_payload_bytes"], 0)
                        self.assertGreater(state["csv_sidecar_write_failure_count"], 0)
                        if cleanup == "clean":
                            self.assertEqual({p: p.read_bytes() for p in originals}, originals)
                            expected = json.loads(staged.read_bytes())
                            self.assertFalse(pending["manual_recovery_required"])
                            self.assertFalse(recovery.publication_handles)
                            self.assertTrue(all(owned.closed for owned in owners))
                        else:
                            self.assertTrue(pending["manual_recovery_required"])
                            owned, = recovery.publication_handles
                            self.assertIs(owned, owners[-1])
                            self.assertFalse(owned.closed)
                            self.assertTrue(all(item.closed for item in owners[:-1]))
                            self.assertEqual(len(cleanup_calls), 1)
                            if cleanup == "before":
                                self.assertEqual(api.GetFileType(owned._native), 1,
                                                 "The injected close must leave the real resource open")
                            else:
                                self.assertIn(owned._native, actually_closed)
                            before_retry = list(attempts), list(cleanup_calls)
                            self.assertIsNone(service._suppress_spot_observation_fact_manifest_for_csv(csv_path))
                            self.assertEqual((attempts, cleanup_calls), before_retry,
                                             "Unconfirmed resource was reacquired or reclosed")
                    faults_active = False
                    if cleanup == "clean":
                        # The actual background owner must retry without new arrivals.
                        recovered = wait_for(lambda state: not state["csv_sidecar_pending"],
                                             "Clean acquisition failure did not recover")
                        with service._csv_sidecar_update_lock:
                            self.assertEqual(json.loads(metadata.read_bytes()), expected)
                        self.assertGreaterEqual(recovered["csv_sidecar_write_failure_count"],
                                                state["csv_sidecar_write_failure_count"])
                    else:
                        if cleanup == "before":
                            owned.close()  # Explicit test cleanup, not automatic recovery.
                            self.assertTrue(owned.closed)
                        # After-close uncertainty deliberately retains an unconfirmed owner.
                        # Never reclose the numeric fd/handle: it may have been reused.
                        self.assertEqual({p: p.read_bytes() for p in originals}, originals)
                        self.assertTrue(staged.is_file())
                        self.assertEqual(hashlib.sha256(staged.read_bytes()).hexdigest(), recovery.expected_sha256)
                    self.assertEqual(csv_path.read_bytes(), originals[csv_path])
                    self.assertFalse(service.stop(timeout_sec=5), "Historical failure must survive recovery")
                    if cleanup != "clean":
                        with self.assertRaisesRegex(RuntimeError, "metadata remains unresolved"):
                            service.start()
                finally:
                    faults_active = False
                    # Only release resources still owned by this exact acquisition;
                    # do not probe/reclose old numeric handles after a confirmed close.
                    for owned in owners:
                        if not owned.closed and owned._native not in actually_closed:
                            owned.close()
                    if service.running:
                        service.stop(timeout_sec=5)

    def test_unregistered_metadata_reader_close_failure_remains_owned(self) -> None:
        for operation, fault, running in ((op, failure, active) for op in ("refresh", "suppress")
                                          for failure in ("close_before", "close_after") for active in (False, True)):
            with self.subTest(operation=operation, fault=fault, running=running), self.create_temp_dir() as tmp_dir:
                producer = self.create_service(tmp_dir, True, csv_v1_enabled=False, csv_v2_enabled=True)
                producer.apply_config(csv_v2_sidecar_enabled=True)
                producer.start()
                try:
                    self.assertEqual(producer.enqueue_detailed(
                        self.create_data("2026-03-09T07:20:25.000", 30.0))["status"], "ACCEPTED")
                finally:
                    self.assertTrue(producer.stop(timeout_sec=5))
                csv_path, = tmp_dir.glob("Factory_Integrated_Log*.csv")
                metadata = csv_path.with_suffix(".metadata.json")
                originals = {csv_path: csv_path.read_bytes(), metadata: metadata.read_bytes()}
                offline = self.create_service(tmp_dir, False)
                self.assertFalse(offline._csv_sidecar_generations)
                self.assertFalse(offline._csv_sidecar_receipts)
                self.assertIsNone(offline._persistence_trace)
                if running:
                    offline.start()
                readers = []
                original_open = Path.open

                class Reader:
                    def __init__(self, handle):
                        self.handle = handle
                        self.close_calls = 0

                    def __getattr__(self, name):
                        return getattr(self.handle, name)

                    def close(self):
                        self.close_calls += 1
                        if fault == "close_after":
                            self.handle.close()
                        raise OSError("injected unregistered metadata reader close failure")

                def open_file(path, mode="r", *args, **kwargs):
                    handle = original_open(path, mode, *args, **kwargs)
                    if path == metadata and mode == "rb":
                        reader = Reader(handle)
                        readers.append(reader)
                        return reader
                    return handle

                update = (offline.refresh_spot_observation_fact_manifest_for_csv if operation == "refresh"
                          else offline._suppress_spot_observation_fact_manifest_for_csv)
                try:
                    with patch.object(Path, "open", open_file):
                        self.assertIsNone(update(csv_path))
                        self.assertEqual(len(readers), 1)
                        self.assertEqual(readers[0].handle.closed, fault == "close_after")
                        self.assertFalse(offline.stop(), "An unresolved metadata reader was reported as stopped")
                        state = offline.get_runtime_state()
                        self.assertEqual(state["csv_metadata_read_unresolved_count"], 1)
                        self.assertEqual(state["csv_metadata_read_unclosed_handle_count"], int(fault == "close_before"))
                        self.assertIs(offline._csv_metadata_read_failures[metadata],
                                      readers[0] if fault == "close_before" else None)
                        if fault == "close_before":
                            self.assertGreaterEqual(state["pending_payload_bytes"], io.DEFAULT_BUFFER_SIZE)
                            self.assertIn(metadata, offline._csv_metadata_read_reservations)
                        else:
                            self.assertEqual(state["pending_payload_bytes"], 0)
                            self.assertFalse(offline._csv_metadata_read_reservations)
                        self.assertFalse(offline.stop(), "Repeated stop must not forget the cleanup failure")
                        self.assertIsNone(update(csv_path))
                        self.assertEqual(len(readers), 1, "Unconfirmed cleanup must block another read of this file")
                        with self.assertRaisesRegex(RuntimeError, "metadata reader cleanup"):
                            offline.start()
                        self.assertEqual(readers[0].close_calls, 1)
                    self.assertEqual({p: p.read_bytes() for p in originals}, originals)
                    self.assertFalse(offline._csv_sidecar_generations)
                    self.assertFalse(offline._csv_sidecar_pending)
                    self.assertFalse(offline._csv_sidecar_receipts)
                    self.assertEqual(offline.get_runtime_state()["csv_sidecar_write_failure_count"], 0)
                    self.assertEqual(offline.get_runtime_state()["pending_event_count"], 0)
                finally:
                    if offline.running:
                        offline.stop(timeout_sec=5)
                    for reader in readers:
                        reader.handle.close()

    def test_unregistered_metadata_read_errors_close_resources_and_allow_retry(self) -> None:
        for operation, fault in ((op, failure) for op in ("refresh", "suppress")
                                 for failure in ("open", "read", "json")):
            with self.subTest(operation=operation, fault=fault), self.create_temp_dir() as tmp_dir:
                producer = self.create_service(tmp_dir, True, csv_v1_enabled=False, csv_v2_enabled=True)
                producer.apply_config(csv_v2_sidecar_enabled=True)
                producer.start()
                try:
                    producer.enqueue_detailed(self.create_data("2026-03-09T07:20:25.000", 30.0))
                finally:
                    self.assertTrue(producer.stop(timeout_sec=5))
                csv_path, = tmp_dir.glob("Factory_Integrated_Log*.csv")
                metadata = csv_path.with_suffix(".metadata.json")
                originals = {csv_path: csv_path.read_bytes(), metadata: metadata.read_bytes()}
                offline = self.create_service(tmp_dir, False)
                original_open, readers = Path.open, []

                class Reader:
                    def __init__(self, handle):
                        self.handle = handle
                        self.close_calls = 0

                    def __getattr__(self, name):
                        return getattr(self.handle, name)

                    def read(self, size=-1):
                        if fault == "read":
                            raise OSError("injected offline metadata read failure")
                        raw = self.handle.read(size)
                        return b"[" + raw[1:]

                    def close(self):
                        self.close_calls += 1
                        self.handle.close()

                def open_file(path, mode="r", *args, **kwargs):
                    if path == metadata and mode == "rb":
                        if fault == "open":
                            raise PermissionError("injected offline metadata open failure")
                        reader = Reader(original_open(path, mode, *args, **kwargs))
                        readers.append(reader)
                        return reader
                    return original_open(path, mode, *args, **kwargs)

                update = (offline.refresh_spot_observation_fact_manifest_for_csv if operation == "refresh"
                          else offline._suppress_spot_observation_fact_manifest_for_csv)
                try:
                    with patch.object(Path, "open", open_file):
                        self.assertIsNone(update(csv_path))
                    self.assertEqual(len(readers), int(fault != "open"))
                    for reader in readers:
                        self.assertTrue(reader.handle.closed)
                        self.assertEqual(reader.close_calls, 1)
                    self.assertEqual({p: p.read_bytes() for p in originals}, originals)
                    self.assertTrue(offline.stop())
                    self.assertEqual(offline.get_runtime_state()["csv_metadata_read_unresolved_count"], 0)
                    self.assertFalse(offline._csv_sidecar_generations)
                    self.assertFalse(offline._csv_sidecar_pending)
                    self.assertFalse(offline._csv_sidecar_receipts)
                    self.assertEqual(update(csv_path), metadata)
                    self.assertEqual(csv_path.read_bytes(), originals[csv_path])
                    changed = json.loads(metadata.read_bytes())
                    if operation == "refresh":
                        self.assertEqual(changed["csv_closeout"]["final_persisted_sample_seq"], 1)
                    else:
                        self.assertFalse(changed["spot_observation_fact_closeout"]["finalized"])
                    self.assertTrue(offline.stop())
                    self.assertEqual(offline.get_runtime_state()["csv_sidecar_write_failure_count"], 0)
                finally:
                    for reader in readers:
                        reader.handle.close()

    def test_sidecar_final_publication_does_not_overwrite_a_foreign_destination(self) -> None:
        with self.create_temp_dir() as tmp_dir:
            service = self.create_service(tmp_dir, True, csv_v1_enabled=False, csv_v2_enabled=True)
            service.apply_config(csv_v2_sidecar_enabled=True)
            service.start()
            try:
                self.assertEqual(service.enqueue_detailed(
                    self.create_data("2026-03-09T07:20:25.000", 30.0))["status"], "ACCEPTED")
                deadline = time.monotonic() + 5
                while True:
                    initial = service.get_runtime_state()
                    if initial["pending_event_count"] == 0 and initial["pending_payload_bytes"] == 0:
                        break
                    if time.monotonic() >= deadline:
                        self.fail("CSV row did not finish")
                    time.sleep(.01)
                csv_path, = tmp_dir.glob("Factory_Integrated_Log*.csv")
                metadata = csv_path.with_suffix(".metadata.json")
                original_csv, original_metadata = csv_path.read_bytes(), metadata.read_bytes()
                foreign = b'{"external_owner":"preserve this file at its original path"}'
                original_rename = MetadataFile.rename_to
                injected = False

                def rename_file(source, destination):
                    nonlocal injected
                    if source.path.name.endswith(".metadata.json.tmp") and destination == metadata and not injected:
                        injected = True
                        self.assertFalse(metadata.exists(), "Original metadata was not preserved before publication")
                        metadata.write_bytes(foreign)
                    return original_rename(source, destination)

                with patch.object(MetadataFile, "rename_to", rename_file):
                    result = service._suppress_spot_observation_fact_manifest_for_csv(csv_path)
                    self.assertTrue(injected, "The actual final replacement was not exercised")
                    self.assertEqual(metadata.read_bytes(), foreign,
                                     "Final publication overwrote a foreign destination after its last check")
                    self.assertIsNone(result)
                    pending, = service.get_runtime_state()["csv_sidecar_pending"]
                    self.assertTrue(pending["manual_recovery_required"])
                    self.assertEqual(pending["config_generation"], initial["csv_config_generation"])
                    self.assertFalse(service.stop(timeout_sec=5))
                    self.assertEqual(metadata.read_bytes(), foreign)
                    saved, = tmp_dir.glob("*.metadata.json.previous-*")
                    self.assertEqual(saved.read_bytes(), original_metadata)
                    self.assertTrue(metadata.with_name(metadata.name + ".tmp").is_file())
                    self.assertEqual(csv_path.read_bytes(), original_csv)
            finally:
                if service.running:
                    service.stop(timeout_sec=5)

    def test_sidecar_publication_protects_owned_names_until_commit(self) -> None:
        with self.create_temp_dir() as tmp_dir:
            service = self.create_service(tmp_dir, True, csv_v1_enabled=False, csv_v2_enabled=True)
            service.apply_config(csv_v2_sidecar_enabled=True)
            service.start()
            try:
                self.assertEqual(service.enqueue_detailed(
                    self.create_data("2026-03-09T07:20:25.000", 30.0))["status"], "ACCEPTED")
                deadline = time.monotonic() + 5
                while service.get_runtime_state()["pending_event_count"]:
                    if time.monotonic() >= deadline:
                        self.fail("CSV row did not finish")
                    time.sleep(.01)
                csv_path, = tmp_dir.glob("Factory_Integrated_Log*.csv")
                metadata = csv_path.with_suffix(".metadata.json")
                staged = metadata.with_name(metadata.name + ".tmp")
                original_csv = csv_path.read_bytes()
                replacement = tmp_dir / "foreign.json"
                replacement.write_bytes(b"foreign bytes")
                original_rename = MetadataFile.rename_to
                protected = []

                def rename_file(source, destination):
                    if source.path == metadata and not protected:
                        for target in (metadata, staged):
                            with self.assertRaises(PermissionError):
                                os.replace(replacement, target)
                            with self.assertRaises(PermissionError):
                                target.unlink()
                            with self.assertRaises(PermissionError):
                                target.write_bytes(b"changed")
                            protected.append(target)
                    return original_rename(source, destination)

                with patch.object(MetadataFile, "rename_to", rename_file):
                    self.assertEqual(service._suppress_spot_observation_fact_manifest_for_csv(
                        csv_path, reason="protected-publication"), metadata)
                self.assertEqual(protected, [metadata, staged])
                self.assertEqual(json.loads(metadata.read_bytes())["spot_observation_fact_closeout"]["reason"],
                                 "protected-publication")
                self.assertEqual(csv_path.read_bytes(), original_csv)
                self.assertEqual(replacement.read_bytes(), b"foreign bytes")
                self.assertFalse(staged.exists())
                self.assertEqual(list(tmp_dir.glob("*.metadata.json.previous-*")), [])
                self.assertFalse(service.get_runtime_state()["csv_sidecar_pending"])
            finally:
                closed = service.stop(timeout_sec=5)
            self.assertTrue(closed)

    def test_sidecar_publication_close_uncertainty_retains_all_open_handles(self) -> None:
        for close_first in (False, True):
            with self.subTest(close_first=close_first), self.create_temp_dir() as tmp_dir:
                service = self.create_service(tmp_dir, True, csv_v1_enabled=False, csv_v2_enabled=True)
                service.apply_config(csv_v2_sidecar_enabled=True)
                service.start()
                handles = []
                original_close = MetadataFile.close
                try:
                    self.assertEqual(service.enqueue_detailed(
                        self.create_data("2026-03-09T07:20:25.000", 30.0))["status"], "ACCEPTED")
                    deadline = time.monotonic() + 5
                    while service.get_runtime_state()["pending_event_count"]:
                        if time.monotonic() >= deadline:
                            self.fail("CSV row did not finish")
                        time.sleep(.01)
                    csv_path, = tmp_dir.glob("Factory_Integrated_Log*.csv")
                    metadata = csv_path.with_suffix(".metadata.json")
                    csv_bytes = csv_path.read_bytes()

                    def close_file(owned):
                        handles.append(owned)
                        if close_first:
                            original_close(owned)
                        raise OSError("injected publication handle close uncertainty")

                    with patch.object(MetadataFile, "close", close_file):
                        self.assertIsNone(service._suppress_spot_observation_fact_manifest_for_csv(
                            csv_path, reason="publication-close-uncertain"))
                    self.assertEqual(len(handles), 2)
                    state = service.get_runtime_state()
                    pending, = state["csv_sidecar_pending"]
                    self.assertTrue(pending["manual_recovery_required"])
                    self.assertGreater(pending["recovery_payload_bytes"], 0)
                    recovery, = service._csv_sidecar_recovery.values()
                    self.assertEqual(set(recovery.publication_handles), set() if close_first else set(handles))
                    self.assertEqual([item.closed for item in handles], [close_first, close_first])
                    if close_first:
                        published = metadata.read_bytes()
                    else:
                        owned = next(item for item in handles if item.path == metadata)
                        owned.stream.seek(0)
                        published = owned.stream.read()
                    self.assertEqual(json.loads(published)["spot_observation_fact_closeout"]["reason"],
                                     "publication-close-uncertain")
                    self.assertEqual(csv_path.read_bytes(), csv_bytes)
                    self.assertFalse(service.stop(timeout_sec=5))
                    self.assertTrue(service.get_runtime_state()["csv_sidecar_pending"])
                    with self.assertRaises(RuntimeError):
                        service.start()
                finally:
                    for item in handles:
                        if not item.closed:
                            original_close(item)
                    if service.running:
                        service.stop(timeout_sec=5)

    def test_sidecar_interrupted_publication_is_preserved_on_fresh_logger_start(self) -> None:
        script = """
import hashlib, json, os, sys, time
from pathlib import Path
from backend.tests.test_csv_logger_service import CSVLoggerServiceTests
from backend.FacilityData.metadata_publication import MetadataFile
root = Path(sys.argv[1])
test = CSVLoggerServiceTests()
service = test.create_service(root, True, csv_v1_enabled=False, csv_v2_enabled=True)
service.apply_config(csv_v2_sidecar_enabled=True)
service.start()
assert service.enqueue_detailed(test.create_data('2026-03-09T07:20:25.000', 30.0))['status'] == 'ACCEPTED'
deadline = time.monotonic() + 5
while service.get_runtime_state()['pending_event_count']:
    assert time.monotonic() < deadline
    time.sleep(.01)
csv_path, = root.glob('Factory_Integrated_Log*.csv')
metadata = csv_path.with_suffix('.metadata.json')
(root/'before-exit.json').write_text(json.dumps({
    'csv': csv_path.name, 'csv_sha256': hashlib.sha256(csv_path.read_bytes()).hexdigest(),
    'metadata': metadata.name, 'metadata_sha256': hashlib.sha256(metadata.read_bytes()).hexdigest(),
}), encoding='utf-8')
original = MetadataFile.rename_to
def exit_after_retirement(source, destination):
    original(source, destination)
    if '.metadata.json.previous-' in destination.name:
        os._exit(23)
MetadataFile.rename_to = exit_after_retirement
service._suppress_spot_observation_fact_manifest_for_csv(csv_path, reason='interrupted-publication')
raise AssertionError('The actual retirement boundary was not reached')
"""
        with self.create_temp_dir() as tmp_dir:
            child = subprocess.run([sys.executable, "-X", "utf8", "-B", "-c", script, str(tmp_dir)],
                                   cwd=_TEST_ROOT, capture_output=True, text=True, timeout=20)
            self.assertEqual(child.returncode, 23, child.stdout + child.stderr)
            before = json.loads((tmp_dir / "before-exit.json").read_text(encoding="utf-8"))
            csv_path, metadata = tmp_dir / before["csv"], tmp_dir / before["metadata"]
            retired, = tmp_dir.glob("*.metadata.json.previous-*")
            staged = metadata.with_name(metadata.name + ".tmp")
            self.assertFalse(metadata.exists())
            self.assertEqual(hashlib.sha256(retired.read_bytes()).hexdigest(), before["metadata_sha256"])
            preserved = {path: path.read_bytes() for path in (csv_path, retired, staged)}
            service = self.create_service(tmp_dir, True, csv_v1_enabled=False, csv_v2_enabled=True)
            service.apply_config(csv_v2_sidecar_enabled=True)
            service.start()
            try:
                self.assertEqual(service.enqueue_detailed(
                    self.create_data("2026-03-10T07:20:25.000", 31.0))["status"], "ACCEPTED")
                deadline = time.monotonic() + 5
                while service.get_runtime_state()["pending_event_count"]:
                    if time.monotonic() >= deadline:
                        self.fail("Fresh logger did not account for its input")
                    time.sleep(.01)
                pending = service.get_runtime_state()["csv_sidecar_pending"]
                self.assertTrue(pending, "Interrupted publication was silently accepted as normal startup")
                self.assertTrue(all(item["manual_recovery_required"] for item in pending))
            finally:
                self.assertFalse(service.stop(timeout_sec=5))
            self.assertFalse(metadata.exists())
            self.assertEqual({path: path.read_bytes() for path in preserved}, preserved)
            self.assertEqual(hashlib.sha256(csv_path.read_bytes()).hexdigest(), before["csv_sha256"])

    def test_staged_sidecar_drops_text_before_releasing_failed_attempt(self) -> None:
        self._assert_staged_sidecar_text_lifetime("open-denied")

    def test_staged_sidecar_keeps_text_reserved_until_publication_or_recovery(self) -> None:
        for outcome in ("published", "retained"):
            with self.subTest(outcome=outcome):
                self._assert_staged_sidecar_text_lifetime(outcome)

    def _assert_staged_sidecar_text_lifetime(self, outcome: str) -> None:
        import weakref
        from backend.FacilityData.repository import _CSVSidecarUpdateRequest

        class ObservedText(str):
            __slots__ = ("__weakref__",)

        with self.create_temp_dir() as tmp_dir:
            service = self.create_service(tmp_dir, True, csv_v1_enabled=False, csv_v2_enabled=True)
            service.apply_config(csv_v2_sidecar_enabled=True)
            csv_path = tmp_dir / "stage-lifetime.csv"
            csv_path.write_text("Time,Spot\n", encoding="utf-8")
            with csv_path.open("r+", encoding="utf-8") as handle:
                service._write_v2_sidecar(csv_path, csv_handle=handle)
            metadata = csv_path.with_suffix(".metadata.json")
            before = metadata.read_bytes()
            request = _CSVSidecarUpdateRequest("suppress", "stage-lifetime")
            payload, stamp, digest = service._read_csv_metadata_update_source(metadata)
            payload["lifetime_probe"] = "온도🙂\n" * 10000
            original_dumps, original_open = json.dumps, Path.open
            original_rename = MetadataFile.rename_to
            original_reserve = service._reserve_csv_output
            text_refs, live_at_release, attempts = [], [], []

            def observe_render(value, *args, **kwargs):
                text = original_dumps(value, *args, **kwargs)
                if isinstance(value, dict) and "lifetime_probe" in value:
                    # Same real serializer output; the subclass only permits
                    # a weak reference that does not keep the text alive.
                    text = ObservedText(text)
                    text_refs.append(weakref.ref(text))
                return text

            @contextmanager
            def observe_reservation(size):
                with original_reserve(size):
                    try:
                        yield
                    finally:
                        live_at_release.append(any(ref() is not None for ref in text_refs))

            def deny_stage_open(path, *args, **kwargs):
                if outcome == "open-denied" and path == metadata.with_name(metadata.name + ".tmp"):
                    attempts.append(path)
                    raise PermissionError("staging-open-denied")
                return original_open(path, *args, **kwargs)

            def deny_publication(owned, destination):
                if outcome == "retained" and owned.path == metadata.with_name(metadata.name + ".tmp"):
                    attempts.append(owned.path)
                    raise PermissionError("staging-publication-denied")
                return original_rename(owned, destination)

            with patch.object(json, "dumps", observe_render), \
                    patch.object(service, "_reserve_csv_output", observe_reservation), \
                    patch.object(Path, "open", deny_stage_open), \
                    patch.object(MetadataFile, "rename_to", deny_publication):
                with ExitStack() as expected:
                    if outcome != "published":
                        expected.enter_context(self.assertRaisesRegex(PermissionError, "staging-.*-denied"))
                    with service._stage_csv_sidecar_update(csv_path, payload, stamp, digest, request=request) as update:
                        self.assertTrue(text_refs[0]() is not None)
                        self.assertGreater(service.get_runtime_state()["pending_payload_bytes"], 0)
                        self.assertEqual(json.loads(update.content), payload)
                        self.assertTrue(service._publish_csv_sidecar_update(metadata, update))
            self.assertEqual(len(text_refs), 1)
            self.assertEqual(len(attempts), int(outcome != "published"))
            if outcome == "retained":
                self.assertEqual(live_at_release, [], "Recovery text lost its reservation before retry")
                self.assertTrue(text_refs[0]() is not None)
                self.assertGreater(service.get_runtime_state()["pending_payload_bytes"], 0)
                pending, = service.get_runtime_state()["csv_sidecar_pending"]
                self.assertFalse(pending["manual_recovery_required"])
                self.assertEqual(metadata.read_bytes(), before)
                recovery, = service._csv_sidecar_recovery.values()
                recovery.next_retry_at = 0
                # Execute the real owner retry synchronously. The fixture only
                # opens its running gate; no background-loop claim is made.
                with patch.object(service, "running", True):
                    service._retry_csv_sidecar_once()
            self.assertEqual(live_at_release, [False],
                             "staged text remained live when its reservation was released")
            self.assertIsNone(text_refs[0]())
            if outcome == "open-denied":
                self.assertEqual(metadata.read_bytes(), before)
                pending, = service.get_runtime_state()["csv_sidecar_pending"]
                self.assertTrue(pending["manual_recovery_required"])
            else:
                self.assertEqual(json.loads(metadata.read_bytes()), payload)
                self.assertEqual(service.get_runtime_state()["csv_sidecar_pending"], [])
                self.assertEqual(service._csv_sidecar_recovery, {})
            self.assertEqual(csv_path.read_text(encoding="utf-8"), "Time,Spot\n")
            self.assertFalse(metadata.with_name(metadata.name + ".tmp").exists())
            self.assertEqual(service.get_runtime_state()["pending_payload_bytes"], 0)
            self.assertEqual(service.get_runtime_state()["csv_sidecar_write_failure_count"], int(outcome != "published"))

    def test_staged_sidecar_reserves_before_json_render(self) -> None:
        from backend.FacilityData.repository import CSVOutputBudgetExceeded, _CSVSidecarUpdateRequest

        with self.create_temp_dir() as tmp_dir:
            service = self.create_service(tmp_dir, True, csv_v1_enabled=False, csv_v2_enabled=True)
            service.apply_config(csv_v2_sidecar_enabled=True)
            csv_path = tmp_dir / "stage-budget.csv"
            csv_path.write_text("Time,Spot\n", encoding="utf-8")
            with csv_path.open("r+", encoding="utf-8") as handle:
                service._write_v2_sidecar(csv_path, csv_handle=handle)
            metadata = csv_path.with_suffix(".metadata.json")
            original_csv, original_metadata = csv_path.read_bytes(), metadata.read_bytes()
            request = _CSVSidecarUpdateRequest("suppress", "stage-reservation")
            payload, stamp, digest = service._read_csv_metadata_update_source(metadata)
            payload.pop("spot_observation_fact_manifest", None)
            payload["spot_observation_fact_closeout"] = {
                "finalized": False, "writes_drained": False, "reason": request.reason,
            }
            # A sizeable but valid source exercises counting without allocating
            # its aggregate string while a different consumer owns all capacity.
            payload["budget_probe"] = "온도🙂\n" * 10000
            original_dumps, rendered = json.dumps, []

            def observe_render(value, *args, **kwargs):
                if isinstance(value, dict) and "budget_probe" in value:
                    rendered.append(service.get_runtime_state()["pending_payload_bytes"])
                return original_dumps(value, *args, **kwargs)

            limit = service.get_runtime_state()["pending_payload_byte_limit"]
            with service._reserve_csv_output(limit), patch.object(json, "dumps", observe_render):
                with self.assertRaises(CSVOutputBudgetExceeded):
                    with service._stage_csv_sidecar_update(csv_path, payload, stamp, digest, request=request):
                        self.fail("Rejected stage reached publication")
                self.assertEqual(rendered, [], "staged metadata JSON rendered before workspace was reserved")
                pending, = service.get_runtime_state()["csv_sidecar_pending"]
                self.assertEqual(pending["last_error"], "CSVOutputBudgetExceeded")
                self.assertFalse(pending["manual_recovery_required"])
                self.assertEqual(service.get_runtime_state()["pending_payload_bytes"], limit)
                self.assertEqual(metadata.read_bytes(), original_metadata)
                self.assertEqual(csv_path.read_bytes(), original_csv)
                self.assertFalse(metadata.with_name(metadata.name + ".tmp").exists())
            self.assertEqual(service.get_runtime_state()["pending_payload_bytes"], 0)

            with patch.object(json, "dumps", observe_render):
                with service._stage_csv_sidecar_update(csv_path, payload, stamp, digest, request=request) as update:
                    self.assertTrue(service._publish_csv_sidecar_update(metadata, update))
            self.assertEqual(len(rendered), 1)
            self.assertGreater(rendered[0], 0)
            self.assertEqual(json.loads(metadata.read_bytes()), payload)
            self.assertEqual(csv_path.read_bytes(), original_csv)
            self.assertEqual(service.get_runtime_state()["pending_payload_bytes"], 0)
            self.assertEqual(service.get_runtime_state()["csv_sidecar_pending"], [])
            self.assertEqual(service.get_runtime_state()["csv_sidecar_write_failure_count"], 1)

    def test_sidecar_staging_budget_recovers_without_new_arrivals(self) -> None:
        for operation in ("refresh", "suppress"):
            for with_staged, retry_read in ((False, False), (True, False), (True, True)):
                with self.subTest(operation=operation, with_staged=with_staged, retry_read=retry_read):
                    self._assert_sidecar_staging_budget_recovery(
                        operation=operation, with_staged=with_staged, retry_read=retry_read)

    def _assert_sidecar_staging_budget_recovery(self, *, operation: str, with_staged: bool, retry_read: bool) -> None:
        from backend.FacilityData.drivers import spot_api
        from backend.FacilityData.spot_observation_fact import SpotObservationFactWriter
        from backend.FacilityData import repository as repository_module

        with self.create_temp_dir() as tmp_dir, ExitStack() as scenario:
            fact_path = tmp_dir / "spot_observation_fact.csv"
            writer = SpotObservationFactWriter(fact_path)
            self.assertTrue(writer.ensure_initialized())
            scenario.enter_context(patch.object(config, "SPOT_OBSERVATION_FACT_ENABLED", True))
            scenario.enter_context(patch.object(spot_api, "_spot_observation_fact_writer", writer))
            scenario.enter_context(patch.object(spot_api, "_spot_observation_queue", None))
            service = CSVLoggerService()
            service.fallback_log_dir = tmp_dir
            service.apply_config(log_path=tmp_dir, auto_save=True, csv_v1_enabled=False,
                                 csv_v2_enabled=True, csv_v2_sidecar_enabled=True)

            def wait_for(predicate, message):
                deadline = time.monotonic() + 6
                while time.monotonic() < deadline:
                    state = service.get_runtime_state()
                    if predicate(state):
                        return state
                    time.sleep(.01)
                self.fail(message)

            service.start()
            try:
                self.assertEqual(service.enqueue_detailed(
                    self.create_data("2026-03-09T07:20:25.000", 30.0))["status"], "ACCEPTED")
                initial = wait_for(lambda state: state["pending_event_count"] == 0
                                   and state["pending_payload_bytes"] == 0, "CSV row did not finish")
                csv_path, = tmp_dir.glob("Factory_Integrated_Log*.csv")
                metadata = csv_path.with_suffix(".metadata.json")
                original_csv, original_metadata = csv_path.read_bytes(), metadata.read_bytes()
                original_fact = fact_path.read_bytes()
                original_open, caller = Path.open, threading.get_ident()
                reads, owner_read = [], threading.Event()

                def open_file(path, mode="r", *args, **kwargs):
                    if path == metadata and mode == "rb":
                        reads.append(threading.get_ident())
                        if threading.get_ident() != caller:
                            owner_read.set()
                    return original_open(path, mode, *args, **kwargs)

                # A competing consumer fills the real budget after the source
                # read, immediately before the staged replacement reserves it.
                original_dumps = json.dumps
                original_prepare = repository_module.prepare_json_payload
                original_rename = MetadataFile.rename_to
                blocked = threading.Event()
                published_reasons = []
                staged = metadata.with_name(metadata.name + ".tmp")
                expected_reason = "staging-budget-recovery"

                def request(reason):
                    if operation == "refresh":
                        return service.refresh_spot_observation_fact_manifest_for_csv(csv_path, closeout_reason=reason)
                    return service._suppress_spot_observation_fact_manifest_for_csv(
                        csv_path, reason=reason, writes_drained=True)

                def payload_reason(payload):
                    return payload.get("csv_closeout", {}).get(
                        "closeout_reason", payload.get("spot_observation_fact_closeout", {}).get("reason"))

                def rename_metadata(source, destination):
                    if source.path == staged and destination == metadata:
                        if blocked.is_set():
                            raise PermissionError("injected previous publication failure")
                        source.stream.seek(0)
                        published_reasons.append(payload_reason(json.loads(source.stream.read())))
                    return original_rename(source, destination)

                with patch.object(Path, "open", open_file), patch.object(MetadataFile, "rename_to", rename_metadata):
                    with service._csv_sidecar_update_lock, ExitStack() as reservations:
                        staged_bytes = None
                        if with_staged:
                            blocked.set()
                            self.assertIsNone(service._suppress_spot_observation_fact_manifest_for_csv(
                                csv_path, reason="older-update", writes_drained=False))
                            blocked.clear()
                            self.assertFalse(service.get_runtime_state()["csv_sidecar_pending"][0][
                                "manual_recovery_required"])
                            staged_bytes = staged.read_bytes()
                            reads.clear()
                        previous_bytes = service.get_runtime_state()["pending_payload_bytes"]
                        pressure = []
                        rendered = []

                        def prepare(value, *args, **kwargs):
                            prepared = original_prepare(value, *args, **kwargs)
                            if isinstance(value, dict) and payload_reason(value) == "staging-budget-recovery":
                                # The source now owns credit until this request
                                # finishes. Compete for the remaining real space.
                                held = initial["pending_payload_byte_limit"] - service.get_runtime_state()["pending_payload_bytes"]
                                reservations.enter_context(service._reserve_csv_output(held))
                                pressure.append(bytearray(held))
                                self.assertEqual(service.get_runtime_state()["pending_payload_bytes"],
                                                 initial["pending_payload_byte_limit"])
                            return prepared

                        def serialize(value, *args, **kwargs):
                            if isinstance(value, dict) and payload_reason(value) == "staging-budget-recovery":
                                rendered.append(value)
                            return original_dumps(value, *args, **kwargs)

                        try:
                            # Keep the real preflight result and shared budget;
                            # only schedule competing allocation at its boundary.
                            with patch.object(repository_module, "prepare_json_payload", prepare), \
                                    patch.object(json, "dumps", serialize):
                                self.assertIsNone(request("staging-budget-recovery"))
                            self.assertEqual(rendered, [], "Staging budget denial must precede JSON rendering")
                            self.assertEqual(reads, [caller], "Source read did not reach the staging boundary")
                            failed = service.get_runtime_state()
                            pending, = failed["csv_sidecar_pending"]
                            self.assertEqual(pending["last_error"], "CSVOutputBudgetExceeded")
                            self.assertFalse(pending["manual_recovery_required"])
                            self.assertEqual(pending["config_generation"], initial["csv_config_generation"])
                            self.assertEqual(len(pressure), 1)
                            self.assertEqual(failed["pending_payload_bytes"], previous_bytes + len(pressure[0]))
                            self.assertEqual(metadata.read_bytes(), original_metadata)
                            if with_staged:
                                self.assertEqual(staged.read_bytes(), staged_bytes)
                            else:
                                self.assertFalse(staged.exists())
                            self.assertEqual(StoragePressureController().evaluate(
                                service.get_storage_pressure_samples(), now_monotonic=time.monotonic()
                            ).current_storage_availability, "blocked")
                            if retry_read:
                                expected_reason = "newest-after-staging-budget"
                                self.assertIsNone(request(expected_reason))
                                self.assertFalse(service.get_runtime_state()["csv_sidecar_pending"][0][
                                    "manual_recovery_required"])
                        finally:
                            pressure.clear()
                    self.assertTrue(owner_read.wait(6), "The owner did not retry without new arrivals")
                    recovered = wait_for(lambda state: not state["csv_sidecar_pending"]
                                         and state["pending_payload_bytes"] == 0,
                                         "Staging budget failure did not recover")
                    with service._csv_sidecar_update_lock:
                        published = json.loads(metadata.read_bytes())
                        if operation == "refresh":
                            closeout = published["csv_closeout"]
                            self.assertTrue(closeout["finalized"])
                            self.assertEqual(closeout["closeout_reason"], expected_reason)
                            self.assertEqual(closeout["final_persisted_sample_seq"], 1)
                            self.assertEqual(closeout["logger_service_instance_id"], service.logger_service_instance_id)
                            self.assertEqual(published["spot_observation_fact_manifest"]["sha256"],
                                             hashlib.sha256(original_fact).hexdigest())
                            self.assertNotIn("spot_observation_fact_closeout", published)
                        else:
                            self.assertEqual(published["spot_observation_fact_closeout"], {
                                "finalized": False, "writes_drained": True, "reason": expected_reason,
                            })
                            self.assertNotIn("csv_closeout", published)
                            self.assertNotIn("spot_observation_fact_manifest", published)
                        self.assertEqual(csv_path.read_bytes(), original_csv)
                        self.assertEqual(fact_path.read_bytes(), original_fact)
                    self.assertGreaterEqual(recovered["csv_sidecar_write_failure_count"],
                                            failed["csv_sidecar_write_failure_count"])
                    self.assertEqual(published_reasons, [expected_reason])
                self.assertFalse(service.stop(timeout_sec=5), "Recovery erased the failure history")
            finally:
                if service.running:
                    service.stop(timeout_sec=5)

    def test_sidecar_mixed_updates_recover_latest_request_after_budget_pressure(self) -> None:
        from backend.FacilityData.spot_observation_fact import SpotObservationFactWriter

        for latest in ("refresh", "suppress"):
            with self.subTest(latest=latest), self.create_temp_dir() as tmp_dir:
                fact_path = tmp_dir / "spot_observation_fact.csv"
                writer = SpotObservationFactWriter(fact_path)
                self.assertTrue(writer.ensure_initialized())
                service = CSVLoggerService(require_runtime_manifest_state=True)
                service.fallback_log_dir = tmp_dir
                service.apply_config(log_path=tmp_dir, auto_save=True, csv_v1_enabled=False,
                                     csv_v2_enabled=True, csv_v2_sidecar_enabled=True)

                def wait_for(predicate, message):
                    deadline = time.monotonic() + 6
                    while time.monotonic() < deadline:
                        state = service.get_runtime_state()
                        if predicate(state):
                            return state
                        time.sleep(.01)
                    self.fail(message)

                with self.closed_runtime_fact_owner(writer):
                    service.start()
                    try:
                        self.assertEqual(service.enqueue_detailed(
                            self.create_data("2026-03-09T07:20:25.000", 30.0))["status"], "ACCEPTED")
                        initial = wait_for(lambda state: state["pending_event_count"] == 0
                                           and state["pending_payload_bytes"] == 0, "CSV row did not finish")
                        csv_path, = tmp_dir.glob("Factory_Integrated_Log*.csv")
                        metadata = csv_path.with_suffix(".metadata.json")
                        original_csv, original_fact = csv_path.read_bytes(), fact_path.read_bytes()
                        original_metadata = metadata.read_bytes()
                        original_open, caller = Path.open, threading.get_ident()
                        reads, owner_read = [], threading.Event()

                        def open_file(path, mode="r", *args, **kwargs):
                            if path == metadata and mode == "rb":
                                reads.append(threading.get_ident())
                                if threading.get_ident() == caller:
                                    raise AssertionError("A blocked request or state query performed metadata I/O")
                                owner_read.set()
                            return original_open(path, mode, *args, **kwargs)

                        def request(operation, reason):
                            if operation == "refresh":
                                return service.refresh_spot_observation_fact_manifest_for_csv(
                                    csv_path, closeout_reason=reason)
                            return service._suppress_spot_observation_fact_manifest_for_csv(
                                csv_path, reason=reason, writes_drained=True)

                        with patch.object(Path, "open", open_file):
                            with service._reserve_csv_output(initial["pending_payload_byte_limit"]):
                                pressure = bytearray(initial["pending_payload_byte_limit"])
                                try:
                                    self.assertIsNone(request("suppress" if latest == "refresh" else "refresh", "first"))
                                    self.assertIsNone(request(latest, "latest"))
                                    failed = service.get_runtime_state()
                                    pending, = failed["csv_sidecar_pending"]
                                    self.assertEqual(pending["last_error"], "CSVOutputBudgetExceeded")
                                    self.assertFalse(pending["manual_recovery_required"])
                                    self.assertEqual(pending["config_generation"], initial["csv_config_generation"])
                                    self.assertEqual(reads, [], "Metadata read bypassed its workspace budget")
                                    self.assertEqual(failed["pending_payload_bytes"], initial["pending_payload_byte_limit"])
                                    self.assertEqual(StoragePressureController().evaluate(
                                        service.get_storage_pressure_samples(), now_monotonic=time.monotonic()
                                    ).current_storage_availability, "blocked")
                                    with original_open(metadata, "rb") as stream:
                                        self.assertEqual(stream.read(), original_metadata)
                                finally:
                                    del pressure
                            self.assertTrue(owner_read.wait(6), "The latest request did not resume without arrivals")
                            recovered = wait_for(lambda state: not state["csv_sidecar_pending"]
                                                 and state["pending_payload_bytes"] == 0,
                                                 "The latest mixed request was not published")
                            with original_open(metadata, "rb") as stream:
                                published = json.load(stream)
                            if latest == "refresh":
                                closeout = published["csv_closeout"]
                                self.assertTrue(closeout["finalized"])
                                self.assertEqual(closeout["closeout_reason"], "latest")
                                self.assertEqual(closeout["final_persisted_sample_seq"], 1)
                                self.assertEqual(closeout["logger_service_instance_id"], service.logger_service_instance_id)
                                self.assertEqual(published["spot_observation_fact_manifest"]["sha256"],
                                                 hashlib.sha256(original_fact).hexdigest())
                                self.assertNotIn("spot_observation_fact_closeout", published)
                            else:
                                self.assertEqual(published["spot_observation_fact_closeout"], {
                                    "finalized": False, "writes_drained": True, "reason": "latest",
                                })
                                self.assertNotIn("csv_closeout", published)
                                self.assertNotIn("spot_observation_fact_manifest", published)
                            self.assertGreaterEqual(recovered["csv_sidecar_write_failure_count"],
                                                    failed["csv_sidecar_write_failure_count"])
                            self.assertEqual(csv_path.read_bytes(), original_csv)
                            self.assertEqual(fact_path.read_bytes(), original_fact)
                        self.assertFalse(service.stop(timeout_sec=5), "Recovery erased the budget failure history")
                    finally:
                        if service.running:
                            service.stop(timeout_sec=5)

    def test_sidecar_update_read_uncertainty_preserves_original_owner(self) -> None:
        for operation in ("refresh", "suppress"):
            for fault in ("missing", "replaced", "invalid_json", "changed_json", "close_before", "close_after"):
                with self.subTest(operation=operation, fault=fault), self.create_temp_dir() as tmp_dir:
                    service = self.create_service(tmp_dir, True, csv_v1_enabled=False, csv_v2_enabled=True)
                    service.apply_config(csv_v2_sidecar_enabled=True)
                    readers = []
                    service.start()
                    try:
                        self.assertEqual(service.enqueue_detailed(
                            self.create_data("2026-03-09T07:20:25.000", 30.0))["status"], "ACCEPTED")
                        deadline = time.monotonic() + 5
                        while True:
                            initial = service.get_runtime_state()
                            if initial["pending_event_count"] == 0 and initial["pending_payload_bytes"] == 0:
                                break
                            if time.monotonic() >= deadline:
                                self.fail("CSV row did not finish")
                            time.sleep(.01)
                        csv_path, = tmp_dir.glob("Factory_Integrated_Log*.csv")
                        metadata = csv_path.with_suffix(".metadata.json")
                        saved_original = tmp_dir / "original-metadata.json"
                        csv_bytes, metadata_bytes = csv_path.read_bytes(), metadata.read_bytes()
                        expected_bytes = metadata_bytes
                        original_open, caller = Path.open, threading.get_ident()
                        accesses = []
                        injected = False
                        key = initial["csv_config_generation"], metadata
                        with service._runtime_lock:
                            receipt = service._csv_sidecar_receipts[key]
                            original_identity = receipt.created_identity

                        class Reader:
                            def __init__(self, handle):
                                self.handle = handle
                                self.close_calls = 0

                            def __getattr__(self, name):
                                return getattr(self.handle, name)

                            def close(self):
                                self.close_calls += 1
                                if fault == "close_after":
                                    self.handle.close()
                                raise OSError("injected update reader close failure")

                        def open_file(path, mode="r", *args, **kwargs):
                            nonlocal injected, expected_bytes
                            target = path == metadata and mode == "rb"
                            if target:
                                accesses.append(threading.get_ident())
                            if target and threading.get_ident() == caller and not injected:
                                injected = True
                                if fault in ("missing", "replaced"):
                                    metadata.rename(saved_original)
                                    if fault == "replaced":
                                        with original_open(metadata, "xb") as stream:
                                            stream.write(metadata_bytes)
                                elif fault in ("invalid_json", "changed_json"):
                                    expected_bytes = (b"[" + metadata_bytes[1:] if fault == "invalid_json"
                                                      else json.dumps({"changed": True}).encode())
                                    with original_open(metadata, "wb") as stream:
                                        stream.write(expected_bytes)
                                handle = original_open(path, mode, *args, **kwargs)
                                if fault.startswith("close_"):
                                    reader = Reader(handle)
                                    readers.append(reader)
                                    return reader
                                return handle
                            return original_open(path, mode, *args, **kwargs)

                        update = (service.refresh_spot_observation_fact_manifest_for_csv if operation == "refresh"
                                  else service._suppress_spot_observation_fact_manifest_for_csv)
                        with patch.object(Path, "open", open_file):
                            self.assertIsNone(update(csv_path))
                            self.assertTrue(injected, "The actual update read was not exercised")
                            failed = service.get_runtime_state()
                            pending, = failed["csv_sidecar_pending"]
                            self.assertTrue(pending["manual_recovery_required"])
                            self.assertEqual(pending["config_generation"], key[0])
                            self.assertEqual(pending["required_file_key"], hashlib.sha256(str(metadata).encode()).hexdigest())
                            self.assertEqual(receipt.created_identity, original_identity)
                            self.assertEqual(receipt.expected_sha256, hashlib.sha256(metadata_bytes).hexdigest())
                            self.assertEqual(StoragePressureController().evaluate(
                                service.get_storage_pressure_samples(), now_monotonic=time.monotonic()
                            ).current_storage_availability, "blocked")
                            reads_before_stop = len(accesses)
                            self.assertIsNone(update(csv_path))
                            self.assertFalse(service.stop(timeout_sec=5))
                            self.assertEqual(len(accesses), reads_before_stop, "Uncertain metadata was automatically reread")
                            after = service.get_runtime_state()
                            self.assertTrue(after["csv_sidecar_pending"][0]["manual_recovery_required"])
                            self.assertGreaterEqual(after["csv_sidecar_write_failure_count"],
                                                    failed["csv_sidecar_write_failure_count"])
                            self.assertEqual(csv_path.read_bytes(), csv_bytes)
                            self.assertEqual(metadata.exists(), fault != "missing")
                            if fault != "missing":
                                with original_open(metadata, "rb") as stream:
                                    self.assertEqual(stream.read(), expected_bytes)
                            if saved_original.exists():
                                self.assertEqual(saved_original.read_bytes(), metadata_bytes)
                            if fault == "close_before":
                                self.assertIs(receipt.unclosed_handle, readers[0])
                                self.assertGreater(after["pending_payload_bytes"], len(metadata_bytes))
                                self.assertEqual(after["pending_payload_bytes"], pending["recovery_payload_bytes"])
                            else:
                                self.assertIsNone(receipt.unclosed_handle)
                                self.assertEqual(after["pending_payload_bytes"], 0)
                            for reader in readers:
                                self.assertEqual(reader.close_calls, 1)
                                self.assertEqual(reader.handle.closed, fault == "close_after")
                            with self.assertRaisesRegex(RuntimeError, "metadata remains unresolved"):
                                service.start()
                    finally:
                        if service.running:
                            service.stop(timeout_sec=5)
                        for reader in readers:
                            reader.handle.close()

    def test_closed_csv_refresh_preserves_its_original_persisted_range(self) -> None:
        from datetime import datetime, timezone
        from backend.FacilityData.spot_observation_fact import SpotObservationFactWriter

        for transition in ("day", "config"):
            with self.subTest(transition=transition), self.create_temp_dir() as tmp_dir:
                fact_path = tmp_dir / "spot_observation_fact.csv"
                fact_writer = SpotObservationFactWriter(fact_path)
                self.assertTrue(fact_writer.ensure_initialized())
                service = CSVLoggerService(require_runtime_manifest_state=True)
                service.fallback_log_dir = tmp_dir
                service.apply_config(log_path=tmp_dir, auto_save=True, csv_v1_enabled=False,
                                     csv_v2_enabled=True, csv_v2_sidecar_enabled=True)

                def wait_for(predicate, message):
                    deadline = time.monotonic() + 6
                    while time.monotonic() < deadline:
                        state = service.get_runtime_state()
                        if predicate(state):
                            return state
                        time.sleep(.01)
                    self.fail(message)

                def rows_finished(state):
                    return state["pending_event_count"] == 0 and state["pending_payload_bytes"] == 0

                with self.closed_runtime_fact_owner(fact_writer):
                    service.start()
                    try:
                        self.assertEqual(service.enqueue_detailed(
                            self.create_data("2026-03-09T23:59:58.000", 30.0))["status"], "ACCEPTED")
                        initial = wait_for(rows_finished, "First CSV row did not finish")
                        first_finished_at = datetime.now(timezone.utc)
                        first_csv, = tmp_dir.glob("Factory_Integrated_Log_v2*.csv")
                        metadata = first_csv.with_suffix(".metadata.json")
                        original_metadata = metadata.read_bytes()
                        original_csv, original_fact = first_csv.read_bytes(), fact_path.read_bytes()
                        original_open = Path.open
                        blocked = threading.Event()
                        blocked.set()
                        denied = []

                        def open_file(path, mode="r", *args, **kwargs):
                            if path == metadata and mode == "rb" and blocked.is_set():
                                denied.append(path)
                                raise PermissionError("injected rollover metadata read denial")
                            return original_open(path, mode, *args, **kwargs)

                        with patch.object(Path, "open", open_file):
                            if transition == "config":
                                service.apply_config(csv_v1_enabled=True)
                            timestamp = ("2026-03-10T00:00:00.000" if transition == "day"
                                         else "2026-03-09T23:59:59.000")
                            self.assertEqual(service.enqueue_detailed(
                                self.create_data(timestamp, 40.0))["status"], "ACCEPTED")
                            failed = wait_for(rows_finished, "Second CSV row did not finish")
                            self.assertGreaterEqual(len(denied), 2)
                            pending, = failed["csv_sidecar_pending"]
                            self.assertEqual(pending["config_generation"], initial["csv_config_generation"])
                            self.assertEqual(pending["required_file_key"],
                                             hashlib.sha256(str(metadata).encode()).hexdigest())
                            self.assertFalse(pending["manual_recovery_required"])
                            with original_open(metadata, "rb") as stream:
                                self.assertEqual(stream.read(), original_metadata)
                            second_csv, = set(tmp_dir.glob("Factory_Integrated_Log_v2*.csv")) - {first_csv}
                            second_bytes = second_csv.read_bytes()
                            blocked.clear()
                            recovered = wait_for(lambda state: not state["csv_sidecar_pending"]
                                                 and rows_finished(state), "Old metadata update did not recover")
                            suppressed = json.loads(metadata.read_bytes())
                            self.assertEqual(suppressed["spot_observation_fact_closeout"]["reason"],
                                             "manifest-refresh-failed")
                            self.assertNotIn("csv_closeout", suppressed)

                            # Request a full closeout after the last suppression was
                            # actually published. A different file's range is not proof.
                            self.assertEqual(service.refresh_spot_observation_fact_manifest_for_csv(
                                first_csv, closeout_reason="recovered-original-closeout"), metadata,
                                "Closed CSV lost its original persisted range")
                            published = json.loads(metadata.read_bytes())
                            closeout = published["csv_closeout"]
                            self.assertEqual(closeout["final_persisted_sample_seq"], 1)
                            self.assertEqual(closeout["closeout_reason"], "recovered-original-closeout")
                            self.assertEqual(closeout["logger_service_instance_id"], service.logger_service_instance_id)
                            self.assertLessEqual(datetime.fromisoformat(closeout["persisted_at"].replace("Z", "+00:00")),
                                                 first_finished_at)
                            self.assertTrue(closeout["finalized"])
                            self.assertNotIn("spot_observation_fact_closeout", published)
                            self.assertEqual(published["spot_observation_fact_manifest"]["sha256"],
                                             hashlib.sha256(original_fact).hexdigest())
                            with service._runtime_lock:
                                self.assertNotIn(str(first_csv), service._v2_persisted_sample_seq_by_path,
                                                 "Verified closed CSV retained its completed range")
                                self.assertNotIn(str(first_csv), service._v2_persisted_at_by_path)
                                self.assertNotIn(first_csv, service._csv_sidecar_generations)
                                self.assertIn(str(second_csv), service._v2_persisted_sample_seq_by_path)
                            self.assertEqual(service.refresh_spot_observation_fact_manifest_for_csv(second_csv),
                                             second_csv.with_suffix(".metadata.json"))
                            second_closeout = json.loads(second_csv.with_suffix(".metadata.json").read_bytes())["csv_closeout"]
                            self.assertEqual(second_closeout["final_persisted_sample_seq"], 2)
                            self.assertEqual(first_csv.read_bytes(), original_csv)
                            self.assertEqual(second_csv.read_bytes(), second_bytes)
                            self.assertEqual(fact_path.read_bytes(), original_fact)
                            self.assertGreaterEqual(recovered["csv_sidecar_write_failure_count"],
                                                    failed["csv_sidecar_write_failure_count"])
                        self.assertFalse(service.stop(timeout_sec=5), "A later closeout erased historical failure")
                    finally:
                        if service.running:
                            service.stop(timeout_sec=5)

    def test_sidecar_refresh_read_failure_retries_bound_closeout_without_arrivals(self) -> None:
        from backend.FacilityData.spot_observation_fact import SpotObservationFactWriter

        with self.create_temp_dir() as tmp_dir:
            fact_path = tmp_dir / "spot_observation_fact.csv"
            writer = SpotObservationFactWriter(fact_path)
            self.assertTrue(writer.ensure_initialized())
            service = CSVLoggerService(require_runtime_manifest_state=True)
            service.fallback_log_dir = tmp_dir
            service.apply_config(log_path=tmp_dir, auto_save=True, csv_v1_enabled=False,
                                 csv_v2_enabled=True, csv_v2_sidecar_enabled=True)

            def wait_for(predicate, message):
                deadline = time.monotonic() + 5
                while time.monotonic() < deadline:
                    state = service.get_runtime_state()
                    if predicate(state):
                        return state
                    time.sleep(.01)
                self.fail(message)

            with self.closed_runtime_fact_owner(writer):
                service.start()
                try:
                    self.assertEqual(service.enqueue_detailed(
                        self.create_data("2026-03-09T07:20:25.000", 30.0))["status"], "ACCEPTED")
                    initial = wait_for(lambda state: state["pending_event_count"] == 0
                                       and state["pending_payload_bytes"] == 0, "CSV row did not finish")
                    csv_path, = tmp_dir.glob("Factory_Integrated_Log*.csv")
                    metadata = csv_path.with_suffix(".metadata.json")
                    original_csv, original_fact = csv_path.read_bytes(), fact_path.read_bytes()
                    original_metadata = metadata.read_bytes()
                    original_open, caller = Path.open, threading.get_ident()
                    denied, owner_read = [], threading.Event()

                    def open_file(path, mode="r", *args, **kwargs):
                        if path == metadata and mode == "rb":
                            if threading.get_ident() == caller:
                                denied.append(path)
                                raise PermissionError("injected closeout metadata read denial")
                            owner_read.set()
                        return original_open(path, mode, *args, **kwargs)

                    with patch.object(Path, "open", open_file):
                        self.assertIsNone(service.refresh_spot_observation_fact_manifest_for_csv(
                            csv_path, closeout_reason="first-closeout"))
                        self.assertIsNone(service.refresh_spot_observation_fact_manifest_for_csv(
                            csv_path, closeout_reason="latest-closeout"))
                        failed = service.get_runtime_state()
                        self.assertTrue(failed["csv_sidecar_pending"], "Refresh read failure was not published")
                        pending, = failed["csv_sidecar_pending"]
                        self.assertFalse(pending["manual_recovery_required"])
                        self.assertEqual(pending["config_generation"], initial["csv_config_generation"])
                        with original_open(metadata, "rb") as stream:
                            self.assertEqual(stream.read(), original_metadata)
                        self.assertEqual(len(denied), 2)
                        self.assertTrue(owner_read.wait(5), "Closeout did not retry on its owner")
                        recovered = wait_for(lambda state: not state["csv_sidecar_pending"]
                                             and state["pending_payload_bytes"] == 0,
                                             "Closeout update did not recover")
                        with original_open(metadata, "rb") as stream:
                            published = json.load(stream)
                        self.assertEqual(published.get("csv_closeout", {}).get("closeout_reason"),
                                         "latest-closeout", "A file-read probe lost the requested closeout")
                        self.assertTrue(published["csv_closeout"]["finalized"])
                        self.assertEqual(published["csv_closeout"]["final_persisted_sample_seq"], 1)
                        self.assertEqual(published["csv_closeout"]["logger_service_instance_id"],
                                         service.logger_service_instance_id)
                        self.assertNotIn("spot_observation_fact_closeout", published)
                        self.assertEqual(published["spot_observation_fact_manifest"]["sha256"],
                                         hashlib.sha256(original_fact).hexdigest())
                        self.assertEqual(csv_path.read_bytes(), original_csv)
                        self.assertEqual(fact_path.read_bytes(), original_fact)
                        self.assertGreaterEqual(recovered["csv_sidecar_write_failure_count"],
                                                failed["csv_sidecar_write_failure_count"])
                        self.assertEqual(len(denied), 2, "State query performed metadata I/O")
                    self.assertFalse(service.stop(timeout_sec=5), "Closeout recovery erased failure history")
                finally:
                    if service.running:
                        service.stop(timeout_sec=5)

    def test_sidecar_update_read_failure_recovers_latest_intent_without_arrivals(self) -> None:
        with self.create_temp_dir() as tmp_dir:
            service = self.create_service(tmp_dir, True, csv_v1_enabled=False, csv_v2_enabled=True)
            service.apply_config(csv_v2_sidecar_enabled=True)

            def wait_for(predicate, message):
                deadline = time.monotonic() + 5
                while time.monotonic() < deadline:
                    state = service.get_runtime_state()
                    if predicate(state):
                        return state
                    time.sleep(.01)
                self.fail(message)

            service.start()
            try:
                self.assertEqual(service.enqueue_detailed(
                    self.create_data("2026-03-09T07:20:25.000", 30.0))["status"], "ACCEPTED")
                initial = wait_for(lambda state: state["pending_event_count"] == 0
                                   and state["pending_payload_bytes"] == 0, "CSV row did not finish")
                csv_path, = tmp_dir.glob("Factory_Integrated_Log*.csv")
                metadata = csv_path.with_suffix(".metadata.json")
                original_csv, original_metadata = csv_path.read_bytes(), metadata.read_bytes()
                original_open = Path.open
                caller = threading.get_ident()
                denied, owner_read = [], threading.Event()

                def open_file(path, mode="r", *args, **kwargs):
                    if path == metadata and mode == "rb":
                        if threading.get_ident() == caller:
                            denied.append(path)
                            raise PermissionError("injected metadata update read denial")
                        owner_read.set()
                    return original_open(path, mode, *args, **kwargs)

                with patch.object(Path, "open", open_file):
                    self.assertIsNone(service._suppress_spot_observation_fact_manifest_for_csv(
                        csv_path, reason="first-request", writes_drained=False))
                    self.assertIsNone(service._suppress_spot_observation_fact_manifest_for_csv(
                        csv_path, reason="last-request", writes_drained=True))
                    failed = service.get_runtime_state()
                    self.assertTrue(failed["csv_sidecar_pending"], "Metadata update read failure was not published")
                    pending, = failed["csv_sidecar_pending"]
                    self.assertFalse(pending["manual_recovery_required"])
                    self.assertEqual(pending["config_generation"], initial["csv_config_generation"])
                    self.assertEqual(len(denied), 2)
                    self.assertEqual(StoragePressureController().evaluate(
                        service.get_storage_pressure_samples(), now_monotonic=time.monotonic()
                    ).current_storage_availability, "blocked")
                    self.assertEqual(csv_path.read_bytes(), original_csv)
                    with original_open(metadata, "rb") as stream:
                        self.assertEqual(stream.read(), original_metadata)
                    # Only the actual CSV owner can resume the failed read and
                    # publish the latest requested update; no new arrival.
                    self.assertTrue(owner_read.wait(5), "Pending update did not retry on its owner")
                    recovered = wait_for(lambda state: not state["csv_sidecar_pending"]
                                         and state["pending_payload_bytes"] == 0,
                                         "Metadata update intent did not recover")
                    with original_open(metadata, "rb") as stream:
                        updated = json.load(stream)
                    self.assertEqual(updated["spot_observation_fact_closeout"], {
                        "finalized": False, "writes_drained": True, "reason": "last-request",
                    }, "A file-read probe replaced the pending update instead of publishing it")
                    self.assertNotIn("csv_closeout", updated)
                    self.assertEqual(csv_path.read_bytes(), original_csv)
                    self.assertGreaterEqual(recovered["csv_sidecar_write_failure_count"],
                                            failed["csv_sidecar_write_failure_count"])
                    self.assertEqual(len(denied), 2, "State query performed metadata I/O")
                self.assertFalse(service.stop(timeout_sec=5), "Update recovery erased failure history")
            finally:
                if service.running:
                    service.stop(timeout_sec=5)

    def test_reopened_sidecar_registration_before_identity_preserves_original(self) -> None:
        for fault in ("csv_identity", "metadata_identity"):
            with self.subTest(fault=fault), self.create_temp_dir() as tmp_dir:
                first = self.create_service(tmp_dir, True, csv_v1_enabled=False, csv_v2_enabled=True)
                first.apply_config(csv_v2_sidecar_enabled=True)
                first.start()
                try:
                    self.assertEqual(first.enqueue_detailed(
                        self.create_data("2026-03-09T07:20:25.000", 30.0))["status"], "ACCEPTED")
                finally:
                    self.assertTrue(first.stop(timeout_sec=5))
                csv_path, = tmp_dir.glob("Factory_Integrated_Log*.csv")
                metadata = csv_path.with_suffix(".metadata.json")
                first_csv, metadata_bytes = csv_path.read_bytes(), metadata.read_bytes()
                service = self.create_service(tmp_dir, True, csv_v1_enabled=False, csv_v2_enabled=True)
                service.apply_config(csv_v2_sidecar_enabled=True)
                register = service._register_existing_csv_sidecar
                original_fstat, original_lstat = os.fstat, Path.lstat
                registered, repeated = threading.Event(), threading.Event()
                handles = []

                def register_file(path, handle, contract, generation):
                    handles.append(handle)
                    if len(handles) > 1:
                        repeated.set()

                    def fstat(fd):
                        if fault == "csv_identity" and fd == handle.fileno():
                            raise PermissionError("injected CSV identity inspection failure")
                        return original_fstat(fd)

                    def lstat(target, *args, **kwargs):
                        if fault == "metadata_identity" and target == metadata:
                            raise PermissionError("injected metadata identity inspection failure")
                        return original_lstat(target, *args, **kwargs)

                    with patch.object(os, "fstat", fstat), patch.object(Path, "lstat", lstat):
                        register(path, handle, contract, generation)
                    registered.set()

                with patch.object(service, "_register_existing_csv_sidecar", register_file):
                    service.start()
                    try:
                        self.assertEqual(service.enqueue_detailed(
                            self.create_data("2026-03-09T07:20:25.000", 40.0))["status"], "ACCEPTED")
                        self.assertTrue(registered.wait(5))
                        deadline = time.monotonic() + 5
                        while service.get_runtime_state()["pending_event_count"]:
                            if time.monotonic() >= deadline:
                                self.fail("CSV row did not finish after registration failure")
                            time.sleep(.01)
                        state = service.get_runtime_state()
                        pending, = state["csv_sidecar_pending"]
                        self.assertTrue(pending["manual_recovery_required"])
                        self.assertEqual(pending["config_generation"], state["csv_config_generation"])
                        self.assertFalse(service._csv_sidecar_receipts)
                        self.assertFalse(service._csv_sidecar_recovery)
                        self.assertFalse(repeated.wait(1.2), "unidentified file was silently registered again")
                        self.assertEqual(StoragePressureController().evaluate(
                            service.get_storage_pressure_samples(), now_monotonic=time.monotonic()
                        ).current_storage_availability, "blocked")
                        current_csv = csv_path.read_bytes()
                        self.assertTrue(current_csv.startswith(first_csv))
                        with csv_path.open(encoding="utf-8-sig", newline="") as stream:
                            self.assertEqual([float(row["MainPress"]) for row in csv.DictReader(stream)], [30.0, 40.0])
                        self.assertFalse(service.stop(timeout_sec=5))
                        after = service.get_runtime_state()
                        self.assertEqual(after["pending_payload_bytes"], 0)
                        self.assertTrue(after["csv_sidecar_pending"][0]["manual_recovery_required"])
                        self.assertGreaterEqual(after["csv_sidecar_write_failure_count"],
                                                state["csv_sidecar_write_failure_count"])
                        self.assertEqual(csv_path.read_bytes(), current_csv)
                        self.assertEqual(metadata.read_bytes(), metadata_bytes)
                        self.assertEqual(len(handles), 1)
                        self.assertTrue(handles[0].closed)
                        with self.assertRaisesRegex(RuntimeError, "metadata remains unresolved"):
                            service.start()
                    finally:
                        if service.running:
                            service.stop(timeout_sec=5)

    @contextmanager
    def _registration_io_scope(self, service: CSVLoggerService):
        # Faults for producer registration must not hit the new read-only
        # compatibility check that precedes registration of the same file.
        scope = threading.local()

        def scoped(operation):
            def invoke(*args, **kwargs):
                previous = getattr(scope, "active", False)
                scope.active = True
                try:
                    return operation(*args, **kwargs)
                finally:
                    scope.active = previous
            return invoke

        with patch.object(service, "_register_existing_csv_sidecar", scoped(service._register_existing_csv_sidecar)), \
                patch.object(service, "_verify_existing_csv_sidecar_registration", scoped(service._verify_existing_csv_sidecar_registration)):
            yield scope

    def test_reopened_sidecar_registration_recovers_after_budget_pressure(self) -> None:
        with self.create_temp_dir() as tmp_dir:
            first = self.create_service(tmp_dir, True, csv_v1_enabled=False, csv_v2_enabled=True)
            first.apply_config(csv_v2_sidecar_enabled=True)
            first.start()
            try:
                self.assertEqual(first.enqueue_detailed(
                    self.create_data("2026-03-09T07:20:25.000", 30.0))["status"], "ACCEPTED")
            finally:
                self.assertTrue(first.stop(timeout_sec=5))
            csv_path, = tmp_dir.glob("Factory_Integrated_Log*.csv")
            metadata = csv_path.with_suffix(".metadata.json")
            first_csv, metadata_bytes = csv_path.read_bytes(), metadata.read_bytes()
            service = self.create_service(tmp_dir, True, csv_v1_enabled=False, csv_v2_enabled=True)
            service.apply_config(csv_v2_sidecar_enabled=True)
            original_lstat, original_open = Path.lstat, Path.open
            reached, release, read = threading.Event(), threading.Event(), threading.Event()
            caller = threading.get_ident()

            def lstat(path, *args, **kwargs):
                result = original_lstat(path, *args, **kwargs)
                if (path == metadata and threading.get_ident() != caller
                        and getattr(registration, "active", False) and not reached.is_set()):
                    reached.set()
                    if not release.wait(5):
                        raise TimeoutError("Registration budget test did not release file inspection")
                return result

            def open_file(path, mode="r", *args, **kwargs):
                if path == metadata and mode == "rb":
                    if threading.get_ident() == caller:
                        raise AssertionError("State query performed metadata I/O")
                    if not getattr(registration, "active", False):
                        return original_open(path, mode, *args, **kwargs)
                    read.set()
                return original_open(path, mode, *args, **kwargs)

            def wait_for(predicate, message):
                deadline = time.monotonic() + 5
                while time.monotonic() < deadline:
                    state = service.get_runtime_state()
                    if predicate(state):
                        return state
                    time.sleep(.01)
                self.fail(message)

            with self._registration_io_scope(service) as registration, patch.object(Path, "lstat", lstat), patch.object(Path, "open", open_file):
                service.start()
                try:
                    self.assertEqual(service.enqueue_detailed(
                        self.create_data("2026-03-09T07:20:25.000", 40.0))["status"], "ACCEPTED")
                    self.assertTrue(reached.wait(4), "Existing metadata registration was not reached")
                    initial = service.get_runtime_state()
                    # Leave enough headroom for the admitted CSV row while
                    # denying the larger, documented metadata read workspace.
                    workspace = 9 * (len(metadata_bytes) + 1) + io.DEFAULT_BUFFER_SIZE
                    pressure_size = initial["pending_payload_byte_limit"] - initial["pending_payload_bytes"] - workspace + 1
                    self.assertGreater(pressure_size, 0)
                    with service._reserve_csv_output(pressure_size):
                        pressure = bytearray(pressure_size)
                        try:
                            release.set()
                            failed = wait_for(lambda state: bool(state["csv_sidecar_pending"]),
                                              "Registration budget failure was not published")
                            pending, = failed["csv_sidecar_pending"]
                            self.assertEqual(pending["last_error"], "CSVOutputBudgetExceeded")
                            self.assertFalse(pending["manual_recovery_required"])
                            self.assertEqual(pending["config_generation"], initial["csv_config_generation"])
                            self.assertFalse(read.is_set(), "Registration read bypassed the shared budget")
                            self.assertLessEqual(failed["pending_payload_bytes"], failed["pending_payload_byte_limit"])
                            self.assertGreaterEqual(failed["pending_payload_bytes"], pressure_size)
                            receipt, = service._csv_sidecar_receipts.values()
                            self.assertIsNotNone(receipt.registration)
                            self.assertEqual(StoragePressureController().evaluate(
                                service.get_storage_pressure_samples(), now_monotonic=time.monotonic()
                            ).current_storage_availability, "blocked")
                        finally:
                            del pressure
                    self.assertTrue(read.wait(5), "Registration did not retry after budget release without arrivals")
                    recovered = wait_for(lambda state: not state["csv_sidecar_pending"]
                                         and state["pending_event_count"] == 0 and state["pending_payload_bytes"] == 0,
                                         "Registration did not release pending state and reservations")
                    self.assertIsNone(receipt.registration)
                    self.assertEqual(receipt.expected_sha256, hashlib.sha256(metadata_bytes).hexdigest())
                    self.assertEqual(recovered["csv_config_generation"], pending["config_generation"])
                    self.assertGreaterEqual(recovered["csv_sidecar_write_failure_count"],
                                            failed["csv_sidecar_write_failure_count"])
                    with original_open(metadata, "rb") as stream:
                        self.assertEqual(stream.read(), metadata_bytes)
                    self.assertTrue(csv_path.read_bytes().startswith(first_csv))
                    with csv_path.open("r", encoding="utf-8-sig", newline="") as stream:
                        self.assertEqual([float(row["MainPress"]) for row in csv.DictReader(stream)], [30.0, 40.0])
                    wait_for(lambda state: StoragePressureController().evaluate(
                        service.get_storage_pressure_samples(), now_monotonic=time.monotonic()
                    ).current_storage_availability == "available", "Registration availability did not recover")
                    self.assertFalse(service.stop(timeout_sec=5), "Budget recovery erased failure history")
                finally:
                    release.set()
                    if service.running:
                        service.stop(timeout_sec=5)

    def test_reopened_sidecar_registration_rejects_changed_source(self) -> None:
        for fault in ("replace_before_open", "rewrite_after_read", "replace_after_close"):
            with self.subTest(fault=fault), self.create_temp_dir() as tmp_dir:
                first = self.create_service(tmp_dir, True, csv_v1_enabled=False, csv_v2_enabled=True)
                first.apply_config(csv_v2_sidecar_enabled=True)
                first.start()
                try:
                    self.assertEqual(first.enqueue_detailed(
                        self.create_data("2026-03-09T07:20:25.000", 30.0))["status"], "ACCEPTED")
                finally:
                    self.assertTrue(first.stop(timeout_sec=5))
                csv_path, = tmp_dir.glob("Factory_Integrated_Log*.csv")
                metadata = csv_path.with_suffix(".metadata.json")
                first_csv, metadata_bytes = csv_path.read_bytes(), metadata.read_bytes()
                original_stat = metadata.stat()
                replacement, preserved = tmp_dir / "replacement.json", tmp_dir / "original.json"
                replacement.write_bytes(metadata_bytes)
                expected_bytes = metadata_bytes + b" " if fault == "rewrite_after_read" else metadata_bytes
                original_open = Path.open
                caller = threading.get_ident()
                reached, repeated = threading.Event(), threading.Event()
                readers = []

                def change_source():
                    if reached.is_set():
                        return
                    if fault == "rewrite_after_read":
                        with original_open(metadata, "wb") as stream:
                            stream.write(expected_bytes)
                    else:
                        metadata.rename(preserved)
                        replacement.rename(metadata)
                    reached.set()

                class Reader:
                    def __init__(self, handle):
                        self.handle = handle

                    def __getattr__(self, name):
                        return getattr(self.handle, name)

                    def read(self, size):
                        raw = self.handle.read(size)
                        if fault == "rewrite_after_read":
                            change_source()
                        return raw

                    def close(self):
                        self.handle.close()
                        if fault == "replace_after_close":
                            change_source()

                def open_file(path, mode="r", *args, **kwargs):
                    if path == metadata and mode == "rb":
                        if threading.get_ident() == caller:
                            raise AssertionError("State query performed registration I/O")
                        if not getattr(registration, "active", False):
                            return original_open(path, mode, *args, **kwargs)
                        if fault == "replace_before_open":
                            change_source()
                        reader = Reader(original_open(path, mode, *args, **kwargs))
                        readers.append(reader)
                        if len(readers) > 1:
                            repeated.set()
                        return reader
                    return original_open(path, mode, *args, **kwargs)

                service = self.create_service(tmp_dir, True, csv_v1_enabled=False, csv_v2_enabled=True)
                service.apply_config(csv_v2_sidecar_enabled=True)
                with self._registration_io_scope(service) as registration, patch.object(Path, "open", open_file):
                    service.start()
                    try:
                        self.assertEqual(service.enqueue_detailed(
                            self.create_data("2026-03-09T07:20:25.000", 40.0))["status"], "ACCEPTED")
                        self.assertTrue(reached.wait(4), "Actual registration source change was not reached")
                        deadline = time.monotonic() + 5
                        while True:
                            state = service.get_runtime_state()
                            if state["pending_event_count"] == 0 and state["csv_sidecar_pending"]:
                                break
                            if time.monotonic() >= deadline:
                                self.fail("Changed registration source was accepted as healthy")
                            time.sleep(.01)
                        pending, = state["csv_sidecar_pending"]
                        self.assertTrue(pending["manual_recovery_required"])
                        self.assertEqual(pending["config_generation"], state["csv_config_generation"])
                        receipt, = service._csv_sidecar_receipts.values()
                        self.assertIsNotNone(receipt.registration)
                        self.assertEqual(receipt.created_identity, (original_stat.st_dev, original_stat.st_ino))
                        self.assertFalse(repeated.wait(1.5), "Changed file was silently adopted on retry")
                        self.assertEqual(StoragePressureController().evaluate(
                            service.get_storage_pressure_samples(), now_monotonic=time.monotonic()
                        ).current_storage_availability, "blocked")
                        csv_bytes = csv_path.read_bytes()
                        self.assertTrue(csv_bytes.startswith(first_csv))
                        self.assertFalse(service.stop(timeout_sec=5))
                        after = service.get_runtime_state()
                        self.assertTrue(after["csv_sidecar_pending"][0]["manual_recovery_required"])
                        self.assertGreaterEqual(after["csv_sidecar_write_failure_count"],
                                                state["csv_sidecar_write_failure_count"])
                        self.assertEqual(after["pending_payload_bytes"], 0)
                        self.assertEqual(len(readers), 1)
                        self.assertTrue(readers[0].handle.closed)
                        self.assertEqual(csv_path.read_bytes(), csv_bytes)
                        with csv_path.open("r", encoding="utf-8-sig", newline="") as stream:
                            self.assertEqual([float(row["MainPress"]) for row in csv.DictReader(stream)], [30.0, 40.0])
                        with original_open(metadata, "rb") as stream:
                            self.assertEqual(stream.read(), expected_bytes)
                        if fault == "rewrite_after_read":
                            self.assertEqual(metadata.stat().st_ino, original_stat.st_ino)
                        else:
                            self.assertNotEqual(metadata.stat().st_ino, original_stat.st_ino)
                            self.assertEqual(preserved.read_bytes(), metadata_bytes)
                        with self.assertRaisesRegex(RuntimeError, "metadata remains unresolved"):
                            service.start()
                    finally:
                        if service.running:
                            service.stop(timeout_sec=5)
                        for reader in readers:
                            reader.handle.close()

    def test_reopened_sidecar_registration_close_preserves_owner_and_original(self) -> None:
        for closed in (False, True):
            with self.subTest(closed=closed), self.create_temp_dir() as tmp_dir:
                first = self.create_service(tmp_dir, True, csv_v1_enabled=False, csv_v2_enabled=True)
                first.apply_config(csv_v2_sidecar_enabled=True)
                first.start()
                try:
                    self.assertEqual(first.enqueue_detailed(
                        self.create_data("2026-03-09T07:20:25.000", 30.0))["status"], "ACCEPTED")
                finally:
                    self.assertTrue(first.stop(timeout_sec=5))
                csv_path, = tmp_dir.glob("Factory_Integrated_Log*.csv")
                metadata = csv_path.with_suffix(".metadata.json")
                first_csv, metadata_bytes = csv_path.read_bytes(), metadata.read_bytes()
                original_stat = metadata.stat()
                service = self.create_service(tmp_dir, True, csv_v1_enabled=False, csv_v2_enabled=True)
                service.apply_config(csv_v2_sidecar_enabled=True)
                original_open = Path.open
                caller = threading.get_ident()
                readers = []
                reached, repeated = threading.Event(), threading.Event()

                class Reader:
                    def __init__(self, handle):
                        self.handle = handle
                        self.close_calls = 0

                    def __getattr__(self, name):
                        return getattr(self.handle, name)

                    def close(self):
                        self.close_calls += 1
                        if closed:
                            self.handle.close()
                        reached.set()
                        raise OSError("injected existing metadata registration close failure")

                def open_file(path, mode="r", *args, **kwargs):
                    if path == metadata and mode == "rb":
                        if threading.get_ident() == caller:
                            raise AssertionError("State query performed metadata registration I/O")
                        if not getattr(registration, "active", False):
                            return original_open(path, mode, *args, **kwargs)
                        reader = Reader(original_open(path, mode, *args, **kwargs))
                        readers.append(reader)
                        if len(readers) > 1:
                            repeated.set()
                        return reader
                    return original_open(path, mode, *args, **kwargs)

                with self._registration_io_scope(service) as registration, patch.object(Path, "open", open_file):
                    service.start()
                    try:
                        self.assertEqual(service.enqueue_detailed(
                            self.create_data("2026-03-09T07:20:25.000", 40.0))["status"], "ACCEPTED")
                        self.assertTrue(reached.wait(4), "Registration reader close was never reached")
                        deadline = time.monotonic() + 5
                        while True:
                            state = service.get_runtime_state()
                            if state["pending_event_count"] == 0 and state["csv_sidecar_pending"]:
                                break
                            if time.monotonic() >= deadline:
                                self.fail("Registration close uncertainty was not published")
                            time.sleep(.01)
                        pending, = state["csv_sidecar_pending"]
                        self.assertTrue(pending["manual_recovery_required"])
                        self.assertEqual(pending["config_generation"], state["csv_config_generation"])
                        receipt, = service._csv_sidecar_receipts.values()
                        self.assertIsNotNone(receipt.registration)
                        self.assertEqual(receipt.created_identity, (original_stat.st_dev, original_stat.st_ino))
                        reader, = readers
                        self.assertIs(receipt.unclosed_handle, None if closed else reader,
                                      "Registration close lost its actual reader owner")
                        self.assertEqual(reader.handle.closed, closed)
                        self.assertFalse(repeated.wait(1.5), "Uncertain registration was silently retried")
                        self.assertEqual(StoragePressureController().evaluate(
                            service.get_storage_pressure_samples(), now_monotonic=time.monotonic()
                        ).current_storage_availability, "blocked")
                        csv_bytes = csv_path.read_bytes()
                        self.assertTrue(csv_bytes.startswith(first_csv))
                        with csv_path.open("r", encoding="utf-8-sig", newline="") as stream:
                            self.assertEqual([float(row["MainPress"]) for row in csv.DictReader(stream)], [30.0, 40.0])
                        self.assertFalse(service.stop(timeout_sec=5))
                        after = service.get_runtime_state()
                        unresolved, = after["csv_sidecar_pending"]
                        self.assertTrue(unresolved["manual_recovery_required"])
                        self.assertGreaterEqual(after["csv_sidecar_write_failure_count"],
                                                state["csv_sidecar_write_failure_count"])
                        if closed:
                            reserved = 0
                            self.assertNotIn("recovery_payload_bytes", unresolved)
                            self.assertIsNone(receipt.reservation)
                        else:
                            reserved = unresolved["recovery_payload_bytes"]
                            self.assertGreater(reserved, len(metadata_bytes))
                            self.assertIsNotNone(receipt.reservation)
                        self.assertEqual(after["pending_payload_bytes"], reserved)
                        self.assertEqual(reader.close_calls, 1)
                        self.assertEqual(reader.handle.closed, closed)
                        self.assertEqual(len(readers), 1)
                        self.assertEqual(csv_path.read_bytes(), csv_bytes)
                        with original_open(metadata, "rb") as stream:
                            self.assertEqual(stream.read(), metadata_bytes)
                        with self.assertRaisesRegex(RuntimeError, "metadata remains unresolved"):
                            service.start()
                    finally:
                        if service.running:
                            service.stop(timeout_sec=5)
                        for reader in readers:
                            reader.handle.close()

    def test_reopened_sidecar_registration_retries_transient_read_failure(self) -> None:
        with self.create_temp_dir() as tmp_dir:
            first = self.create_service(tmp_dir, True, csv_v1_enabled=False, csv_v2_enabled=True)
            first.apply_config(csv_v2_sidecar_enabled=True)
            first.start()
            try:
                self.assertEqual(first.enqueue_detailed(
                    self.create_data("2026-03-09T07:20:25.000", 30.0))["status"], "ACCEPTED")
            finally:
                self.assertTrue(first.stop(timeout_sec=5))
            csv_path, = tmp_dir.glob("Factory_Integrated_Log*.csv")
            metadata = csv_path.with_suffix(".metadata.json")
            original_metadata = metadata.read_bytes()
            service = self.create_service(tmp_dir, True, csv_v1_enabled=False, csv_v2_enabled=True)
            service.apply_config(csv_v2_sidecar_enabled=True)
            original_open = Path.open
            blocked, reached, recovered_read = threading.Event(), threading.Event(), threading.Event()
            blocked.set()
            caller = threading.get_ident()

            def open_file(path, mode="r", *args, **kwargs):
                if path == metadata and mode == "rb":
                    if threading.get_ident() == caller:
                        raise AssertionError("State query performed registration I/O")
                    if not getattr(registration, "active", False):
                        return original_open(path, mode, *args, **kwargs)
                    reached.set()
                    if blocked.is_set():
                        raise PermissionError("injected existing metadata initial read denial")
                    recovered_read.set()
                return original_open(path, mode, *args, **kwargs)

            def wait_for(predicate, message):
                deadline = time.monotonic() + 5
                while time.monotonic() < deadline:
                    state = service.get_runtime_state()
                    if predicate(state):
                        return state
                    time.sleep(.01)
                self.fail(message)

            with self._registration_io_scope(service) as registration, patch.object(Path, "open", open_file):
                service.start()
                try:
                    self.assertEqual(service.enqueue_detailed(
                        self.create_data("2026-03-09T07:20:25.000", 40.0))["status"], "ACCEPTED")
                    self.assertTrue(reached.wait(4), "Existing metadata registration did not read its file")
                    failed = wait_for(lambda state: bool(state["csv_sidecar_pending"])
                                      and state["pending_event_count"] == 0, "Initial read failure was not published")
                    pending, = failed["csv_sidecar_pending"]
                    self.assertFalse(pending["manual_recovery_required"],
                                     "Existing metadata read failure was made permanently manual")
                    original_csv = csv_path.read_bytes()
                    blocked.clear()
                    self.assertTrue(recovered_read.wait(5), "Existing metadata initialization was not retried")
                    recovered = wait_for(lambda state: not state["csv_sidecar_pending"],
                                         "Existing metadata registration did not recover")
                    self.assertEqual(recovered["csv_config_generation"], pending["config_generation"])
                    self.assertGreaterEqual(recovered["csv_sidecar_write_failure_count"],
                                            failed["csv_sidecar_write_failure_count"])
                    self.assertEqual(csv_path.read_bytes(), original_csv)
                    with csv_path.open("r", encoding="utf-8-sig", newline="") as stream:
                        self.assertEqual([float(row["MainPress"]) for row in csv.DictReader(stream)], [30.0, 40.0])
                    with original_open(metadata, "rb") as stream:
                        self.assertEqual(stream.read(), original_metadata)
                    self.assertFalse(service.stop(timeout_sec=5), "Initial read recovery erased failure history")
                finally:
                    if service.running:
                        service.stop(timeout_sec=5)

    def test_reopened_sidecar_is_checked_without_arrivals(self) -> None:
        with self.create_temp_dir() as tmp_dir:
            first = self.create_service(tmp_dir, True, csv_v1_enabled=False, csv_v2_enabled=True)
            first.apply_config(csv_v2_sidecar_enabled=True)
            first.start()
            try:
                self.assertEqual(first.enqueue_detailed(
                    self.create_data("2026-03-09T07:20:25.000", 30.0))["status"], "ACCEPTED")
            finally:
                self.assertTrue(first.stop(timeout_sec=5))
            csv_path, = tmp_dir.glob("Factory_Integrated_Log*.csv")
            metadata = csv_path.with_suffix(".metadata.json")
            first_csv, original_metadata = csv_path.read_bytes(), metadata.read_bytes()
            service = self.create_service(tmp_dir, True, csv_v1_enabled=False, csv_v2_enabled=True)
            service.apply_config(csv_v2_sidecar_enabled=True)

            def wait_for(predicate, message):
                deadline = time.monotonic() + 5
                while time.monotonic() < deadline:
                    state = service.get_runtime_state()
                    if predicate(state):
                        return state
                    time.sleep(.01)
                self.fail(message)

            service.start()
            try:
                self.assertEqual(service.enqueue_detailed(
                    self.create_data("2026-03-09T07:20:25.000", 40.0))["status"], "ACCEPTED")
                initial = wait_for(lambda state: state["pending_event_count"] == 0, "Reopened CSV row did not finish")
                self.assertEqual(list(tmp_dir.glob("Factory_Integrated_Log*.csv")), [csv_path])
                original_csv = csv_path.read_bytes()
                self.assertTrue(original_csv.startswith(first_csv))
                with csv_path.open("r", encoding="utf-8-sig", newline="") as stream:
                    self.assertEqual(len(list(csv.DictReader(stream))), 2)
                self.assertEqual(metadata.read_bytes(), original_metadata)
                original_open = Path.open
                blocked, reached = threading.Event(), threading.Event()
                blocked.set()
                reads = []
                caller = threading.get_ident()

                def open_file(path, mode="r", *args, **kwargs):
                    if path == metadata and "r" in mode:
                        if threading.get_ident() == caller:
                            raise AssertionError("State query performed metadata I/O")
                        reads.append(mode)
                        reached.set()
                        if blocked.is_set():
                            raise PermissionError("injected reopened metadata read denial")
                    return original_open(path, mode, *args, **kwargs)

                with patch.object(Path, "open", open_file):
                    self.assertTrue(reached.wait(4), "Reopened metadata was never checked without arrivals")
                    failed = wait_for(lambda state: bool(state["csv_sidecar_pending"]),
                                      "Reopened metadata failure was not published")
                    pending, = failed["csv_sidecar_pending"]
                    self.assertEqual(pending["config_generation"], initial["csv_config_generation"])
                    self.assertFalse(pending["manual_recovery_required"])
                    blocked.clear()
                    recovered = wait_for(lambda state: not state["csv_sidecar_pending"],
                                         "Reopened metadata access did not recover")
                    self.assertGreaterEqual(len(reads), 2)
                    self.assertGreaterEqual(recovered["csv_sidecar_write_failure_count"],
                                            failed["csv_sidecar_write_failure_count"])
                self.assertEqual(csv_path.read_bytes(), original_csv)
                self.assertEqual(metadata.read_bytes(), original_metadata)
                self.assertFalse(service.stop(timeout_sec=5), "Reopened file recovery erased failure history")
            finally:
                if service.running:
                    service.stop(timeout_sec=5)

    def test_existing_sidecar_budget_pressure_recovers_without_arrivals(self) -> None:
        with self.create_temp_dir() as tmp_dir:
            service = self.create_service(tmp_dir, True, csv_v1_enabled=False, csv_v2_enabled=True)
            service.apply_config(csv_v2_sidecar_enabled=True)

            def wait_for(predicate, message):
                deadline = time.monotonic() + 6
                while time.monotonic() < deadline:
                    state = service.get_runtime_state()
                    if predicate(state):
                        return state
                    time.sleep(.01)
                self.fail(message)

            service.start()
            try:
                self.assertEqual(service.enqueue_detailed(
                    self.create_data("2026-03-09T07:20:25.000", 30.0))["status"], "ACCEPTED")
                initial = wait_for(lambda state: state["pending_event_count"] == 0
                                   and state["pending_payload_bytes"] == 0, "CSV row reservations did not finish")
                csv_path, = tmp_dir.glob("Factory_Integrated_Log*.csv")
                metadata = csv_path.with_suffix(".metadata.json")
                csv_bytes, metadata_bytes = csv_path.read_bytes(), metadata.read_bytes()
                original_open = Path.open
                reads = []
                read_reached = threading.Event()
                caller = threading.get_ident()

                def open_file(path, mode="r", *args, **kwargs):
                    if path == metadata and "r" in mode:
                        if threading.get_ident() == caller:
                            raise AssertionError("State query performed metadata I/O")
                        reads.append(mode)
                        read_reached.set()
                    return original_open(path, mode, *args, **kwargs)

                reserved = initial["pending_payload_byte_limit"] - initial["pending_payload_bytes"]
                with patch.object(Path, "open", open_file):
                    with service._reserve_csv_output(reserved):
                        # Real shared owner reservation and backing allocation;
                        # the metadata checker must not bypass its budget.
                        pressure = bytearray(reserved)
                        try:
                            failed = wait_for(lambda state: bool(state["csv_sidecar_pending"]),
                                              "Budget pressure did not publish metadata unavailability")
                            pending, = failed["csv_sidecar_pending"]
                            self.assertEqual(pending["last_error"], "CSVOutputBudgetExceeded")
                            self.assertFalse(pending["manual_recovery_required"])
                            self.assertEqual(pending["config_generation"], initial["csv_config_generation"])
                            self.assertEqual(failed["pending_payload_bytes"], failed["pending_payload_byte_limit"])
                            self.assertEqual(reads, [], "Metadata read bypassed the shared budget")
                            decision = StoragePressureController().evaluate(
                                service.get_storage_pressure_samples(), now_monotonic=time.monotonic())
                            self.assertEqual(decision.current_storage_availability, "blocked")
                        finally:
                            del pressure
                    # No arrivals or state reads trigger the first resumed I/O.
                    self.assertTrue(read_reached.wait(6), "Metadata read did not resume when budget recovered")
                    recovered = wait_for(lambda state: not state["csv_sidecar_pending"],
                                         "Metadata stayed pending after budget recovered")
                    self.assertGreaterEqual(len(reads), 1)
                    self.assertEqual(recovered["pending_payload_bytes"] - recovered["csv_probe_workspace_bytes"],
                                     initial["pending_payload_bytes"], "Metadata recovery retained payload credit")
                    self.assertGreaterEqual(recovered["csv_sidecar_write_failure_count"],
                                            failed["csv_sidecar_write_failure_count"])
                    wait_for(lambda state: StoragePressureController().evaluate(
                        service.get_storage_pressure_samples(), now_monotonic=time.monotonic()
                    ).current_storage_availability == "available", "Storage availability did not recover")
                self.assertEqual(csv_path.read_bytes(), csv_bytes)
                self.assertEqual(metadata.read_bytes(), metadata_bytes)
                self.assertFalse(service.stop(timeout_sec=5), "Budget recovery erased failure history")
            finally:
                if service.running:
                    service.stop(timeout_sec=5)

    def test_initial_sidecar_creation_race_preserves_foreign_file(self) -> None:
        with self.create_temp_dir() as tmp_dir:
            service = self.create_service(tmp_dir, True, csv_v1_enabled=False, csv_v2_enabled=True)
            service.apply_config(csv_v2_sidecar_enabled=True)
            original_open = Path.open
            installed = threading.Event()
            foreign = b'{"foreign_metadata":"created after existence check"}\n'
            write_attempts = []

            def open_file(path, mode="r", *args, **kwargs):
                if path.parent == tmp_dir and path.name.endswith(".metadata.json") and mode in ("w", "x"):
                    write_attempts.append(mode)
                    if not installed.is_set():
                        with original_open(path, "xb") as handle:
                            handle.write(foreign)
                        installed.set()
                return original_open(path, mode, *args, **kwargs)

            with patch.object(Path, "open", open_file):
                service.start()
                try:
                    self.assertEqual(service.enqueue_detailed(
                        self.create_data("2026-03-09T07:20:25.000", 30.0))["status"], "ACCEPTED")
                    self.assertTrue(installed.wait(5), "Initial metadata creation was not reached")
                    deadline = time.monotonic() + 5
                    while service.get_runtime_state()["pending_event_count"]:
                        if time.monotonic() >= deadline:
                            self.fail("CSV row did not finish")
                        time.sleep(.01)
                    csv_path, = tmp_dir.glob("Factory_Integrated_Log*.csv")
                    metadata = csv_path.with_suffix(".metadata.json")
                    self.assertEqual(metadata.read_bytes(), foreign, "Initial metadata creation overwrote a foreign file")
                    csv_bytes = csv_path.read_bytes()
                    with csv_path.open("r", encoding="utf-8-sig", newline="") as handle:
                        self.assertEqual(len(list(csv.DictReader(handle))), 1)
                    deadline = time.monotonic() + 5
                    while True:
                        state = service.get_runtime_state()
                        if state["csv_sidecar_pending"] and state["csv_sidecar_pending"][0]["manual_recovery_required"]:
                            break
                        if time.monotonic() >= deadline:
                            self.fail("Foreign metadata collision was not retained for manual recovery")
                        time.sleep(.01)
                    pending, = state["csv_sidecar_pending"]
                    self.assertGreaterEqual(pending["failure_count"], 1)
                    recovery, = service._csv_sidecar_recovery.values()
                    self.assertIsNone(recovery.created_identity)
                    self.assertIsNone(recovery.unclosed_handle)
                    attempts_before_stop = len(write_attempts)
                    self.assertFalse(service.stop(timeout_sec=5))
                    self.assertEqual(len(write_attempts), attempts_before_stop)
                    self.assertEqual(metadata.read_bytes(), foreign)
                    self.assertEqual(csv_path.read_bytes(), csv_bytes)
                    self.assertGreater(service.get_runtime_state()["pending_payload_bytes"], 0)
                    with self.assertRaisesRegex(RuntimeError, "metadata remains unresolved"):
                        service.start()
                finally:
                    if service.running:
                        service.stop(timeout_sec=5)

    def test_staged_sidecar_creation_collision_preserves_foreign_file(self) -> None:
        for owned in (False, True):
            with self.subTest(owned=owned), self.create_temp_dir() as tmp_dir:
                service = self.create_service(tmp_dir, True, csv_v1_enabled=False, csv_v2_enabled=True)
                service.apply_config(csv_v2_sidecar_enabled=True)
                service.start()
                try:
                    self.assertEqual(service.enqueue_detailed(
                        self.create_data("2026-03-09T07:20:25.000", 30.0))["status"], "ACCEPTED")
                    deadline = time.monotonic() + 5
                    while True:
                        initial = service.get_runtime_state()
                        if initial["pending_event_count"] == 0 and initial["pending_payload_bytes"] == 0:
                            break
                        if time.monotonic() >= deadline:
                            self.fail("CSV row did not finish")
                        time.sleep(.01)
                    csv_path, = tmp_dir.glob("Factory_Integrated_Log*.csv")
                    metadata = csv_path.with_suffix(".metadata.json")
                    staged = metadata.with_name(metadata.name + ".tmp")
                    original_csv, original_metadata = csv_path.read_bytes(), metadata.read_bytes()
                    original_open = Path.open
                    foreign = b'{"foreign_staging":"created immediately before open"}\n'
                    attempts = []
                    prior_path = tmp_dir / "prior-staging.json"
                    prior_bytes = b""
                    if owned:
                        original_rename = MetadataFile.rename_to

                        def deny_publish(source, destination):
                            if source.path == staged:
                                raise PermissionError("injected first staging publication failure")
                            return original_rename(source, destination)

                        with patch.object(MetadataFile, "rename_to", deny_publish):
                            self.assertIsNone(service._suppress_spot_observation_fact_manifest_for_csv(
                                csv_path, reason="pending-owned-update"))
                        prior_bytes = staged.read_bytes()
                        self.assertFalse(service.get_runtime_state()["csv_sidecar_pending"][0]["manual_recovery_required"])

                    def open_file(path, mode="r", *args, **kwargs):
                        if path == staged and mode in ("w", "x", "r+"):
                            if not attempts:
                                if owned:
                                    staged.rename(prior_path)
                                with original_open(path, "xb") as stream:
                                    stream.write(foreign)
                            attempts.append(mode)
                        return original_open(path, mode, *args, **kwargs)

                    with patch.object(Path, "open", open_file):
                        self.assertIsNone(service._suppress_spot_observation_fact_manifest_for_csv(
                            csv_path, writes_drained=True, reason="staging-collision"),
                            "Staging collision overwrote or published a foreign file")
                        failed = service.get_runtime_state()
                        pending, = failed["csv_sidecar_pending"]
                        self.assertTrue(pending["manual_recovery_required"])
                        self.assertEqual(pending["config_generation"], initial["csv_config_generation"])
                        self.assertEqual(pending["required_file_key"], hashlib.sha256(str(metadata).encode()).hexdigest())
                        self.assertGreaterEqual(pending["failure_count"], 1)
                        self.assertEqual(StoragePressureController().evaluate(
                            service.get_storage_pressure_samples(), now_monotonic=time.monotonic()
                        ).current_storage_availability, "blocked")
                        self.assertEqual(staged.read_bytes(), foreign)
                        self.assertEqual(metadata.read_bytes(), original_metadata)
                        self.assertEqual(csv_path.read_bytes(), original_csv)
                        self.assertFalse(service.stop(timeout_sec=5))
                        self.assertEqual(len(attempts), 1, "A foreign staging file was retried during stop")
                        self.assertEqual(staged.read_bytes(), foreign)
                        self.assertEqual(metadata.read_bytes(), original_metadata)
                        self.assertEqual(csv_path.read_bytes(), original_csv)
                        if owned:
                            self.assertEqual(prior_path.read_bytes(), prior_bytes)
                            self.assertGreater(service.get_runtime_state()["pending_payload_bytes"], 0)
                        else:
                            self.assertEqual(service.get_runtime_state()["pending_payload_bytes"], 0)
                        with self.assertRaisesRegex(RuntimeError, "metadata remains unresolved"):
                            service.start()
                finally:
                    if service.running:
                        service.stop(timeout_sec=5)

    def test_staged_sidecar_partial_write_and_flush_stay_uncertain(self) -> None:
        for fault in ("short_write", "write_error", "flush_error"):
            with self.subTest(fault=fault), self.create_temp_dir() as tmp_dir:
                service = self.create_service(tmp_dir, True, csv_v1_enabled=False, csv_v2_enabled=True)
                service.apply_config(csv_v2_sidecar_enabled=True)
                original_open = Path.open
                attempted, writers = [], []
                service.start()
                try:
                    self.assertEqual(service.enqueue_detailed(
                        self.create_data("2026-03-09T07:20:25.000", 30.0))["status"], "ACCEPTED")
                    deadline = time.monotonic() + 5
                    while service.get_runtime_state()["pending_event_count"]:
                        if time.monotonic() >= deadline:
                            self.fail("CSV row did not finish")
                        time.sleep(.01)
                    csv_path, = tmp_dir.glob("Factory_Integrated_Log*.csv")
                    metadata = csv_path.with_suffix(".metadata.json")
                    staged = metadata.with_name(metadata.name + ".tmp")
                    csv_bytes, metadata_bytes = csv_path.read_bytes(), metadata.read_bytes()

                    class Writer:
                        def __init__(self, handle):
                            self.handle = handle

                        def __getattr__(self, name):
                            return getattr(self.handle, name)

                        def write(self, text):
                            attempted.append(text)
                            if fault == "flush_error":
                                return self.handle.write(text)
                            count = self.handle.write(text[:23])
                            if fault == "write_error":
                                raise OSError("injected staging error after partial write")
                            return count

                        def flush(self):
                            self.handle.flush()
                            raise OSError("injected staging flush error")

                    def open_file(path, mode="r", *args, **kwargs):
                        handle = original_open(path, mode, *args, **kwargs)
                        if path == staged and mode in ("w", "x"):
                            writers.append(handle)
                            return Writer(handle)
                        return handle

                    with patch.object(Path, "open", open_file):
                        self.assertFalse(service.stop(timeout_sec=5))
                    self.assertEqual(len(attempted), 1, "Uncertain staging file was rewritten")
                    self.assertEqual(len(writers), 1)
                    self.assertTrue(writers[0].closed)
                    state = service.get_runtime_state()
                    pending, = state["csv_sidecar_pending"]
                    self.assertTrue(pending["manual_recovery_required"])
                    recovery, = service._csv_sidecar_recovery.values()
                    self.assertEqual(recovery.content, attempted[0])
                    self.assertIsNone(recovery.unclosed_handle)
                    self.assertIsNone(recovery.created_identity)
                    self.assertEqual(recovery.staged_stamp[:2], (staged.stat().st_dev, staged.stat().st_ino))
                    expected = attempted[0] if fault == "flush_error" else attempted[0][:23]
                    self.assertEqual(staged.read_bytes(), expected.encode("utf-8"))
                    self.assertEqual(metadata.read_bytes(), metadata_bytes)
                    self.assertEqual(csv_path.read_bytes(), csv_bytes)
                    self.assertEqual(state["pending_payload_bytes"], pending["recovery_payload_bytes"])
                    self.assertGreater(pending["recovery_payload_bytes"], len(attempted[0].encode("utf-8")))
                    with self.assertRaisesRegex(RuntimeError, "metadata remains unresolved"):
                        service.start()
                finally:
                    if service.running:
                        service.stop(timeout_sec=5)
                    for writer in writers:
                        writer.close()

    def test_owned_sidecar_reuse_io_failures_preserve_original_and_recovery(self) -> None:
        faults = ("read", "short_write", "write_error", "truncate", "flush", "close_before", "close_after")
        for fault in faults:
            with self.subTest(fault=fault), self.create_temp_dir() as tmp_dir:
                service = self.create_service(tmp_dir, True, csv_v1_enabled=False, csv_v2_enabled=True)
                service.apply_config(csv_v2_sidecar_enabled=True)
                original_open, original_rename = Path.open, MetadataFile.rename_to
                writers, attempted = [], []
                service.start()
                try:
                    self.assertEqual(service.enqueue_detailed(
                        self.create_data("2026-03-09T07:20:25.000", 30.0))["status"], "ACCEPTED")
                    deadline = time.monotonic() + 5
                    while service.get_runtime_state()["pending_event_count"]:
                        if time.monotonic() >= deadline:
                            self.fail("CSV row did not finish")
                        time.sleep(.01)
                    csv_path, = tmp_dir.glob("Factory_Integrated_Log*.csv")
                    metadata = csv_path.with_suffix(".metadata.json")
                    staged = metadata.with_name(metadata.name + ".tmp")
                    csv_bytes, metadata_bytes = csv_path.read_bytes(), metadata.read_bytes()

                    def deny_publication(source, destination):
                        if source.path == staged and destination == metadata:
                            raise PermissionError("injected first metadata publication failure")
                        return original_rename(source, destination)

                    class Writer:
                        def __init__(self, handle):
                            self.handle = handle
                            self.close_calls = 0

                        def __getattr__(self, name):
                            return getattr(self.handle, name)

                        def read(self, *args):
                            if fault == "read":
                                raise OSError("injected owned metadata read failure")
                            return self.handle.read(*args)

                        def write(self, text):
                            attempted.append(text)
                            if fault in ("short_write", "write_error"):
                                count = self.handle.write(text[:23])
                                if fault == "write_error":
                                    raise OSError("injected owned metadata partial write failure")
                                return count
                            return self.handle.write(text)

                        def truncate(self):
                            if fault == "truncate":
                                raise OSError("injected owned metadata truncate failure")
                            return self.handle.truncate()

                        def flush(self):
                            self.handle.flush()
                            if fault == "flush":
                                raise OSError("injected owned metadata flush failure")

                        def close(self):
                            self.close_calls += 1
                            self.handle.flush()
                            if fault != "close_before":
                                self.handle.close()
                            if fault.startswith("close_"):
                                raise OSError("injected owned metadata close failure")

                    def open_file(path, mode="r", *args, **kwargs):
                        handle = original_open(path, mode, *args, **kwargs)
                        if path == staged and mode == "r+":
                            writer = Writer(handle)
                            writers.append(writer)
                            return writer
                        return handle

                    with service._csv_sidecar_update_lock:
                        with patch.object(MetadataFile, "rename_to", deny_publication):
                            self.assertIsNone(service._suppress_spot_observation_fact_manifest_for_csv(
                                csv_path, reason="earlier-long-reason-" * 40))
                        previous, = service._csv_sidecar_recovery.values()
                        old_staged = staged.read_bytes()
                        failures = service.get_runtime_state()["csv_sidecar_write_failure_count"]
                        with patch.object(Path, "open", open_file):
                            self.assertIsNone(service._suppress_spot_observation_fact_manifest_for_csv(
                                csv_path, reason="latest"))
                        recovery, = service._csv_sidecar_recovery.values()
                        state = service.get_runtime_state()
                        pending, = state["csv_sidecar_pending"]
                        self.assertTrue(pending["manual_recovery_required"])
                        self.assertEqual(pending["config_generation"], state["csv_config_generation"])
                        self.assertGreater(state["csv_sidecar_write_failure_count"], failures)
                        self.assertEqual(len(writers), 1)
                        writer, = writers
                        self.assertEqual(writer.close_calls, 1)
                        self.assertEqual(writer.handle.closed, fault != "close_before")
                        self.assertIs(recovery.unclosed_handle, writer if fault == "close_before" else None)
                        if fault == "read":
                            self.assertIs(recovery, previous)
                            self.assertFalse(attempted)
                            expected = old_staged
                        else:
                            self.assertIsNot(recovery, previous)
                            self.assertEqual(previous.content, "")
                            self.assertEqual(len(attempted), 1)
                            self.assertEqual(recovery.content, attempted[0])
                            raw = attempted[0].encode("utf-8")
                            if fault in ("short_write", "write_error"):
                                prefix = attempted[0][:23].encode("utf-8")
                                expected = prefix + old_staged[len(prefix):]
                            elif fault == "truncate":
                                self.assertLess(len(raw), len(old_staged))
                                expected = raw + old_staged[len(raw):]
                            else:
                                expected = raw
                        self.assertEqual(staged.read_bytes(), expected)
                        self.assertEqual(state["pending_payload_bytes"] - state["csv_probe_workspace_bytes"],
                                         pending["recovery_payload_bytes"])
                    self.assertFalse(service.stop(timeout_sec=5))
                    self.assertEqual(len(writers), 1, "uncertain staging was automatically reopened")
                    self.assertEqual(writer.close_calls, 1)
                    self.assertEqual(staged.read_bytes(), expected)
                    self.assertEqual(metadata.read_bytes(), metadata_bytes)
                    self.assertEqual(csv_path.read_bytes(), csv_bytes)
                    self.assertEqual(service.get_runtime_state()["pending_payload_bytes"],
                                     pending["recovery_payload_bytes"])
                    with self.assertRaisesRegex(RuntimeError, "metadata remains unresolved"):
                        service.start()
                finally:
                    if service.running:
                        service.stop(timeout_sec=5)
                    for writer in writers:
                        writer.handle.close()

    def test_staged_sidecar_close_preserves_owner_and_original(self) -> None:
        for closed in (False, True):
            with self.subTest(closed=closed), self.create_temp_dir() as tmp_dir:
                service = self.create_service(tmp_dir, True, csv_v1_enabled=False, csv_v2_enabled=True)
                service.apply_config(csv_v2_sidecar_enabled=True)
                original_open = Path.open
                writers = []
                service.start()
                try:
                    self.assertEqual(service.enqueue_detailed(
                        self.create_data("2026-03-09T07:20:25.000", 30.0))["status"], "ACCEPTED")
                    deadline = time.monotonic() + 5
                    while service.get_runtime_state()["pending_event_count"]:
                        if time.monotonic() >= deadline:
                            self.fail("CSV row did not finish")
                        time.sleep(.01)
                    csv_path, = tmp_dir.glob("Factory_Integrated_Log*.csv")
                    metadata = csv_path.with_suffix(".metadata.json")
                    staged = metadata.with_name(metadata.name + ".tmp")
                    csv_bytes, metadata_bytes = csv_path.read_bytes(), metadata.read_bytes()

                    class Writer:
                        def __init__(self, handle):
                            self.handle = handle
                            self.close_calls = 0

                        def __getattr__(self, name):
                            return getattr(self.handle, name)

                        def __enter__(self):
                            return self

                        def __exit__(self, *args):
                            self.close()

                        def close(self):
                            self.close_calls += 1
                            self.handle.flush()
                            if closed:
                                self.handle.close()
                            raise OSError("injected staging metadata close failure")

                    def open_file(path, mode="r", *args, **kwargs):
                        handle = original_open(path, mode, *args, **kwargs)
                        if path == staged and mode in ("w", "x"):
                            writer = Writer(handle)
                            writers.append(writer)
                            return writer
                        return handle

                    with patch.object(Path, "open", open_file):
                        self.assertFalse(service.stop(timeout_sec=5))
                    self.assertEqual(len(writers), 1, "Uncertain staging file was retried during closeout")
                    self.assertEqual(writers[0].handle.closed, closed)
                    state = service.get_runtime_state()
                    pending, = state["csv_sidecar_pending"]
                    self.assertTrue(pending["manual_recovery_required"])
                    self.assertTrue(service._csv_sidecar_recovery, "Uncertain staging write lost its owner")
                    recovery, = service._csv_sidecar_recovery.values()
                    self.assertIs(recovery.unclosed_handle, None if closed else writers[0])
                    self.assertIsNone(recovery.created_identity, "Staging file was misidentified as published metadata")
                    self.assertEqual(recovery.staged_stamp[:2], (staged.stat().st_dev, staged.stat().st_ino))
                    self.assertEqual(staged.read_bytes(), recovery.content.encode("utf-8"))
                    self.assertEqual(csv_path.read_bytes(), csv_bytes)
                    self.assertEqual(metadata.read_bytes(), metadata_bytes)
                    self.assertGreater(pending["recovery_payload_bytes"], staged.stat().st_size)
                    self.assertEqual(state["pending_payload_bytes"], pending["recovery_payload_bytes"])
                    self.assertEqual(writers[0].close_calls, 1)
                    with self.assertRaisesRegex(RuntimeError, "metadata remains unresolved"):
                        service.start()
                finally:
                    if service.running:
                        service.stop(timeout_sec=5)
                    for writer in writers:
                        writer.handle.close()

    def test_initial_sidecar_partial_write_and_flush_stay_uncertain(self) -> None:
        for fault in ("short_write", "write_error", "flush_error"):
            with self.subTest(fault=fault), self.create_temp_dir() as tmp_dir:
                service = self.create_service(tmp_dir, True, csv_v1_enabled=False, csv_v2_enabled=True)
                service.apply_config(csv_v2_sidecar_enabled=True)
                original_open = Path.open
                reached = threading.Event()
                attempted, writers = [], []

                class Writer:
                    def __init__(self, handle):
                        self.handle = handle

                    def __getattr__(self, name):
                        return getattr(self.handle, name)

                    def write(self, text):
                        attempted.append(text)
                        if fault == "flush_error":
                            return self.handle.write(text)
                        count = self.handle.write(text[:23])
                        reached.set()
                        if fault == "write_error":
                            raise OSError("injected metadata error after partial write")
                        return count

                    def flush(self):
                        self.handle.flush()
                        reached.set()
                        raise OSError("injected metadata flush error")

                def open_file(path, mode="r", *args, **kwargs):
                    handle = original_open(path, mode, *args, **kwargs)
                    if path.parent == tmp_dir and path.name.endswith(".metadata.json") and mode in ("w", "x"):
                        writers.append(handle)
                        return Writer(handle)
                    return handle

                with patch.object(Path, "open", open_file):
                    service.start()
                    try:
                        self.assertEqual(service.enqueue_detailed(
                            self.create_data("2026-03-09T07:20:25.000", 30.0))["status"], "ACCEPTED")
                        self.assertTrue(reached.wait(5), "Actual metadata write/flush was not reached")
                        deadline = time.monotonic() + 5
                        while True:
                            state = service.get_runtime_state()
                            if state["pending_event_count"] == 0 and state["csv_sidecar_pending"]:
                                break
                            if time.monotonic() >= deadline:
                                self.fail("Uncertain metadata write did not settle into pending")
                            time.sleep(.01)
                        pending, = state["csv_sidecar_pending"]
                        self.assertTrue(pending["manual_recovery_required"])
                        self.assertEqual(len(attempted), 1)
                        self.assertEqual(len(writers), 1)
                        self.assertTrue(writers[0].closed)
                        csv_path, = tmp_dir.glob("Factory_Integrated_Log*.csv")
                        metadata = csv_path.with_suffix(".metadata.json")
                        expected = attempted[0] if fault == "flush_error" else attempted[0][:23]
                        self.assertEqual(metadata.read_bytes(), expected.encode("utf-8"))
                        csv_bytes = csv_path.read_bytes()
                        recovery, = service._csv_sidecar_recovery.values()
                        self.assertEqual(recovery.content, attempted[0])
                        self.assertIsNone(recovery.unclosed_handle)
                        self.assertFalse(service.stop(timeout_sec=5))
                        self.assertEqual(len(attempted), 1, "Uncertain metadata was rewritten during closeout")
                        self.assertEqual(metadata.read_bytes(), expected.encode("utf-8"))
                        self.assertEqual(csv_path.read_bytes(), csv_bytes)
                        self.assertEqual(service.get_runtime_state()["pending_payload_bytes"],
                                         pending["recovery_payload_bytes"])
                        with self.assertRaisesRegex(RuntimeError, "metadata remains unresolved"):
                            service.start()
                    finally:
                        if service.running:
                            service.stop(timeout_sec=5)
                        for writer in writers:
                            writer.close()

    def test_initial_sidecar_write_close_preserves_owner(self) -> None:
        for closed in (False, True):
            with self.subTest(closed=closed), self.create_temp_dir() as tmp_dir:
                service = self.create_service(tmp_dir, True, csv_v1_enabled=False, csv_v2_enabled=True)
                service.apply_config(csv_v2_sidecar_enabled=True)
                original_open = Path.open
                failed = threading.Event()
                writers = []

                class Writer:
                    def __init__(self, handle):
                        self.handle = handle
                        self.close_calls = 0

                    def __getattr__(self, name):
                        return getattr(self.handle, name)

                    def __enter__(self):
                        return self

                    def __exit__(self, *args):
                        self.close()

                    def close(self):
                        self.close_calls += 1
                        self.handle.flush()
                        if closed:
                            self.handle.close()
                        failed.set()
                        raise OSError("injected initial metadata writer close failure")

                def open_file(path, mode="r", *args, **kwargs):
                    handle = original_open(path, mode, *args, **kwargs)
                    if path.parent == tmp_dir and path.name.endswith(".metadata.json") and mode in ("w", "x"):
                        writer = Writer(handle)
                        writers.append(writer)
                        return writer
                    return handle

                with patch.object(Path, "open", open_file):
                    service.start()
                    try:
                        self.assertEqual(service.enqueue_detailed(
                            self.create_data("2026-03-09T07:20:25.000", 30.0))["status"], "ACCEPTED")
                        self.assertTrue(failed.wait(5), "Actual metadata writer close was never reached")
                        deadline = time.monotonic() + 5
                        while True:
                            state = service.get_runtime_state()
                            pending = state["csv_sidecar_pending"]
                            if (state["pending_event_count"] == 0 and pending
                                    and pending[0]["manual_recovery_required"]) or time.monotonic() >= deadline:
                                break
                            time.sleep(.01)
                        self.assertEqual(state["pending_event_count"], 0)
                        self.assertTrue(pending[0]["manual_recovery_required"])
                        self.assertEqual(len(writers), 1)
                        writer = writers[0]
                        self.assertEqual(writer.handle.closed, closed)
                        recovery, = service._csv_sidecar_recovery.values()
                        self.assertIs(recovery.unclosed_handle, None if closed else writer,
                                      "An unclosed metadata writer lost its actual owner")
                        csv_path, = tmp_dir.glob("Factory_Integrated_Log*.csv")
                        metadata = csv_path.with_suffix(".metadata.json")
                        csv_bytes, metadata_bytes = csv_path.read_bytes(), metadata.read_bytes()
                        self.assertEqual(recovery.created_identity, (metadata.stat().st_dev, metadata.stat().st_ino))
                        self.assertEqual(recovery.content.encode("utf-8"), metadata_bytes)
                        reserved = pending[0]["recovery_payload_bytes"]
                        self.assertGreater(reserved, len(metadata_bytes))
                        self.assertFalse(service.stop(timeout_sec=5))
                        self.assertEqual(writer.close_calls, 1, "Uncertain close must not be silently retried")
                        self.assertEqual(writer.handle.closed, closed)
                        self.assertEqual(csv_path.read_bytes(), csv_bytes)
                        self.assertEqual(metadata.read_bytes(), metadata_bytes)
                        self.assertEqual(service.get_runtime_state()["pending_payload_bytes"], reserved)
                        with self.assertRaisesRegex(RuntimeError, "metadata remains unresolved"):
                            service.start()
                    finally:
                        if service.running:
                            service.stop(timeout_sec=5)
                        for writer in writers:
                            writer.handle.close()

    def test_existing_sidecar_uncertainty_preserves_manual_recovery(self) -> None:
        for fault in ("missing", "corrupt", "replaced", "close_before", "close_after"):
            with self.subTest(fault=fault), self.create_temp_dir() as tmp_dir:
                service = self.create_service(tmp_dir, True, csv_v1_enabled=False, csv_v2_enabled=True)
                service.apply_config(csv_v2_sidecar_enabled=True)
                handles = []

                def wait_for(predicate, message):
                    deadline = time.monotonic() + 5
                    while time.monotonic() < deadline:
                        state = service.get_runtime_state()
                        if predicate(state):
                            return state
                        time.sleep(.01)
                    self.fail(message)

                service.start()
                try:
                    self.assertEqual(service.enqueue_detailed(
                        self.create_data("2026-03-09T07:20:25.000", 30.0))["status"], "ACCEPTED")
                    initial = wait_for(lambda state: state["pending_event_count"] == 0, "CSV row did not finish")
                    csv_path, = tmp_dir.glob("Factory_Integrated_Log*.csv")
                    metadata = csv_path.with_suffix(".metadata.json")
                    csv_bytes, metadata_bytes = csv_path.read_bytes(), metadata.read_bytes()
                    identity = metadata.stat().st_ino
                    original_open = Path.open
                    caller = threading.get_ident()

                    class Reader:
                        def __init__(self, handle):
                            self.handle = handle

                        def __getattr__(self, name):
                            return getattr(self.handle, name)

                        def close(self):
                            if fault == "close_after":
                                self.handle.close()
                            raise OSError("injected continuous metadata reader close failure")

                    def open_file(path, mode="r", *args, **kwargs):
                        handle = original_open(path, mode, *args, **kwargs)
                        if (path == metadata and mode == "rb" and fault.startswith("close")
                                and threading.get_ident() != caller):
                            handles.append(handle)
                            return Reader(handle)
                        return handle

                    if fault == "missing":
                        metadata.unlink()
                    elif fault == "corrupt":
                        metadata_bytes = b"[" + metadata_bytes[1:]
                        metadata.write_bytes(metadata_bytes)
                        self.assertEqual(metadata.stat().st_ino, identity)
                    elif fault == "replaced":
                        replacement = tmp_dir / "foreign.json"
                        replacement.write_bytes(metadata_bytes)
                        replacement.replace(metadata)
                        self.assertNotEqual(metadata.stat().st_ino, identity)

                    with patch.object(Path, "open", open_file):
                        failed = wait_for(
                            lambda state: bool(state["csv_sidecar_pending"])
                            and state["csv_sidecar_pending"][0]["manual_recovery_required"],
                            "Existing metadata uncertainty was not retained")
                        pending, = failed["csv_sidecar_pending"]
                        self.assertEqual(pending["config_generation"], initial["csv_config_generation"])
                        self.assertGreater(pending["failure_count"], 0)
                        pressure = StoragePressureController().evaluate(
                            service.get_storage_pressure_samples(), now_monotonic=time.monotonic())
                        self.assertEqual(pressure.current_storage_availability, "blocked")
                        self.assertFalse(service.stop(timeout_sec=5))
                    after = service.get_runtime_state()
                    self.assertTrue(after["csv_sidecar_pending"][0]["manual_recovery_required"])
                    self.assertGreaterEqual(after["csv_sidecar_write_failure_count"],
                                            failed["csv_sidecar_write_failure_count"])
                    self.assertEqual(csv_path.read_bytes(), csv_bytes)
                    self.assertEqual(metadata.exists(), fault != "missing")
                    if fault != "missing":
                        self.assertEqual(metadata.read_bytes(), metadata_bytes)
                    if fault.startswith("close"):
                        self.assertEqual(len(handles), 1)
                        self.assertEqual(handles[0].closed, fault == "close_after")
                    if fault == "close_before":
                        reserved = after["csv_sidecar_pending"][0]["recovery_payload_bytes"]
                        self.assertGreater(reserved, len(metadata_bytes))
                        self.assertEqual(after["pending_payload_bytes"], reserved)
                    with self.assertRaisesRegex(RuntimeError, "metadata remains unresolved"):
                        service.start()
                finally:
                    if service.running:
                        service.stop(timeout_sec=5)
                    for handle in handles:
                        handle.close()

    def test_existing_sidecar_access_recovers_without_arrivals(self) -> None:
        with self.create_temp_dir() as tmp_dir:
            service = self.create_service(tmp_dir, True, csv_v1_enabled=False, csv_v2_enabled=True)
            service.apply_config(csv_v2_sidecar_enabled=True)

            def wait_for(predicate, message):
                deadline = time.monotonic() + 5
                while time.monotonic() < deadline:
                    state = service.get_runtime_state()
                    if predicate(state):
                        return state
                    time.sleep(.01)
                self.fail(message)

            service.start()
            try:
                self.assertEqual(service.enqueue_detailed(
                    self.create_data("2026-03-09T07:20:25.000", 30.0))["status"], "ACCEPTED")
                initial = wait_for(lambda state: state["pending_event_count"] == 0, "CSV row did not finish")
                csv_path, = tmp_dir.glob("Factory_Integrated_Log*.csv")
                metadata = csv_path.with_suffix(".metadata.json")
                original_csv, original_metadata = csv_path.read_bytes(), metadata.read_bytes()
                original_open = Path.open
                blocked, reached = threading.Event(), threading.Event()
                blocked.set()
                caller = threading.get_ident()
                attempts = []

                def open_file(path, mode="r", *args, **kwargs):
                    if path == metadata and "r" in mode:
                        if threading.get_ident() == caller:
                            raise AssertionError("Runtime state query performed metadata I/O")
                        attempts.append(time.monotonic())
                        if blocked.is_set():
                            reached.set()
                            raise PermissionError("injected existing metadata read denial")
                    return original_open(path, mode, *args, **kwargs)

                with patch.object(Path, "open", open_file):
                    # Observe the actual owner read before any state/UI queries.
                    self.assertTrue(reached.wait(4), "Healthy CSV metadata was never checked without arrivals")
                    failed = wait_for(lambda state: bool(state["csv_sidecar_pending"]),
                                      "Metadata access denial did not publish required-file failure")
                    self.assertEqual(failed["csv_sidecar_pending"][0]["config_generation"],
                                     initial["csv_config_generation"])
                    self.assertFalse(failed["csv_sidecar_pending"][0]["manual_recovery_required"])
                    decision = StoragePressureController().evaluate(
                        service.get_storage_pressure_samples(), now_monotonic=time.monotonic())
                    self.assertEqual(decision.current_storage_availability, "blocked")
                    blocked.clear()
                    recovered = wait_for(lambda state: not state["csv_sidecar_pending"],
                                         "Existing metadata access did not recover without arrivals")
                    self.assertGreaterEqual(len(attempts), 2)
                    self.assertGreaterEqual(recovered["csv_sidecar_write_failure_count"],
                                            failed["csv_sidecar_write_failure_count"])
                self.assertEqual(csv_path.read_bytes(), original_csv)
                self.assertEqual(metadata.read_bytes(), original_metadata)
                self.assertFalse(service.stop(timeout_sec=5), "Access recovery erased failure history")
            finally:
                if service.running:
                    service.stop(timeout_sec=5)

    def test_sidecar_update_recovery_preserves_replaced_files(self) -> None:
        for boundary in ("destination", "staging"):
            with self.subTest(boundary=boundary), self.create_temp_dir() as tmp_dir:
                before, after = tmp_dir / "before", tmp_dir / "after"
                service = self.create_service(before, True, csv_v1_enabled=False, csv_v2_enabled=True)
                service.apply_config(csv_v2_sidecar_enabled=True)

                def wait_for(predicate, message):
                    deadline = time.monotonic() + 5
                    while time.monotonic() < deadline:
                        state = service.get_runtime_state()
                        if predicate(state):
                            return state
                        time.sleep(.01)
                    self.fail(message)

                service.start()
                observe_retry, retry_open, resume_retry = threading.Event(), threading.Event(), threading.Event()
                try:
                    self.assertEqual(service.enqueue_detailed(
                        self.create_data("2026-03-09T07:20:25.000", 30.0))["status"], "ACCEPTED")
                    initial = wait_for(lambda state: state["pending_event_count"] == 0, "A row did not finish")
                    generation = initial["csv_config_generation"]
                    csv_before, = before.glob("Factory_Integrated_Log*.csv")
                    metadata = csv_before.with_suffix(".metadata.json")
                    original_metadata = metadata.read_bytes()
                    staged = metadata.with_name(metadata.name + ".tmp")
                    original_rename = MetadataFile.rename_to
                    denied = []
                    blocked = threading.Event()
                    blocked.set()

                    def rename_file(source, destination):
                        if source.path == staged and destination == metadata and blocked.is_set():
                            source.stream.seek(0)
                            denied.append(source.stream.read())
                            if observe_retry.is_set():
                                retry_open.set()
                                if not resume_retry.wait(10):
                                    raise TimeoutError("Test did not release protected metadata retry")
                            raise PermissionError("injected metadata publication denial")
                        return original_rename(source, destination)

                    with patch.object(MetadataFile, "rename_to", rename_file):
                        service.apply_config(log_path=after)
                        self.assertEqual(service.enqueue_detailed(
                            self.create_data("2026-03-09T07:20:26.000", 40.0))["status"], "ACCEPTED")
                        pending = wait_for(lambda state: state["pending_event_count"] == 0, "B row did not finish")
                        observe_retry.set()
                        self.assertTrue(retry_open.wait(10), "Background retry did not reach protected staging file")
                        with self.assertRaises(PermissionError):
                            staged.read_bytes()  # The real publication handle still protects this name.
                        resume_retry.set()
                        with service._csv_sidecar_update_lock:
                            self.assertGreaterEqual(len(denied), 2)
                            self.assertEqual(staged.read_bytes(), denied[-1])
                            pending = service.get_runtime_state()
                            self.assertFalse(pending["csv_sidecar_pending"][0]["manual_recovery_required"])
                            csv_after, = after.glob("Factory_Integrated_Log*.csv")
                            csv_bytes = {path: path.read_bytes() for path in (csv_before, csv_after)}
                            foreign = b'{"external_owner":"preserve this replacement"}'
                            replacement = before / "external.json"
                            replacement.write_bytes(foreign)
                            target = metadata if boundary == "destination" else staged
                            os.replace(replacement, target)
                            blocked.clear()
                        recovered = wait_for(
                            lambda state: bool(state["csv_sidecar_pending"])
                            and state["csv_sidecar_pending"][0]["manual_recovery_required"],
                            "Update recovery did not quarantine a replaced file")
                        self.assertEqual(target.read_bytes(), foreign)
                        self.assertEqual(recovered["csv_sidecar_pending"][0]["config_generation"], generation)
                        self.assertGreater(recovered["csv_sidecar_write_failure_count"],
                                           pending["csv_sidecar_write_failure_count"])
                        self.assertGreater(recovered["csv_sidecar_pending"][0]["recovery_payload_bytes"], 0)
                        if boundary == "staging":
                            self.assertEqual(metadata.read_bytes(), original_metadata)
                        self.assertEqual({path: path.read_bytes() for path in csv_bytes}, csv_bytes)
                        self.assertFalse(service.stop(timeout_sec=5))
                        self.assertEqual(target.read_bytes(), foreign)
                        self.assertTrue(service.get_runtime_state()["csv_sidecar_pending"])
                finally:
                    resume_retry.set()
                    if service.running:
                        service.stop(timeout_sec=5)

    def test_sidecar_update_recovers_last_intent_without_arrivals(self) -> None:
        with self.create_temp_dir() as tmp_dir:
            before, after = tmp_dir / "before", tmp_dir / "after"
            service = self.create_service(before, True, csv_v1_enabled=False, csv_v2_enabled=True)
            service.apply_config(csv_v2_sidecar_enabled=True)

            def wait_for_rows():
                deadline = time.monotonic() + 5
                while time.monotonic() < deadline:
                    state = service.get_runtime_state()
                    if state["pending_event_count"] == 0:
                        return state
                    time.sleep(.01)
                self.fail("Accepted CSV rows did not finish")

            service.start()
            try:
                self.assertEqual(service.enqueue_detailed(
                    self.create_data("2026-03-09T07:20:25.000", 30.0))["status"], "ACCEPTED")
                original_generation = wait_for_rows()["csv_config_generation"]
                csv_before, = before.glob("Factory_Integrated_Log*.csv")
                metadata_before = csv_before.with_suffix(".metadata.json")
                initial_metadata = metadata_before.read_bytes()
                original_rename = MetadataFile.rename_to
                blocked = threading.Event()
                blocked.set()
                refused_updates = []
                observe_retry = threading.Event()
                retry_gap = threading.Event()
                resume_retry = threading.Event()

                def rename_metadata(source, destination):
                    if source.path.name.endswith(".metadata.json.tmp") and destination == metadata_before and blocked.is_set():
                        source.stream.seek(0)
                        refused_updates.append(json.loads(source.stream.read()))
                        if observe_retry.is_set():
                            retry_gap.set()
                            if not resume_retry.wait(10):
                                raise TimeoutError("test did not release metadata restoration")
                        raise PermissionError("injected previous metadata update denial")
                    return original_rename(source, destination)

                with patch.object(MetadataFile, "rename_to", rename_metadata):
                    service.apply_config(log_path=after)
                    self.assertEqual(service.enqueue_detailed(
                        self.create_data("2026-03-09T07:20:26.000", 40.0))["status"], "ACCEPTED")
                    state = wait_for_rows()
                    observe_retry.set()
                    self.assertTrue(retry_gap.wait(10), "independent metadata retry did not start")
                    self.assertGreaterEqual(len(refused_updates), 2)
                    expected = refused_updates[-1]
                    self.assertNotIn("csv_closeout", expected)
                    self.assertEqual(expected["spot_observation_fact_closeout"], {
                        "finalized": False, "writes_drained": True, "reason": "manifest-refresh-failed"})
                    # Two handle renames temporarily leave the public name empty.
                    # A row-completion snapshot does not synchronize publication.
                    with self.assertRaises(FileNotFoundError):
                        metadata_before.read_bytes()
                    retired, = before.glob(metadata_before.name + ".previous-*")
                    self.assertEqual(retired.stat().st_size, len(initial_metadata))
                    resume_retry.set()
                    with service._csv_sidecar_update_lock:
                        self.assertEqual(metadata_before.read_bytes(), initial_metadata)
                        self.assertFalse(retired.exists())
                        state = service.get_runtime_state()
                        pending = state["csv_sidecar_pending"]
                        self.assertEqual(len(pending), 1)
                        self.assertEqual(pending[0]["config_generation"], original_generation)
                        failures = state["csv_sidecar_write_failure_count"]
                        csv_after, = after.glob("Factory_Integrated_Log*.csv")
                        original_csv = {path: path.read_bytes() for path in (csv_before, csv_after)}
                        blocked.clear()
                    # File observation only: no arrivals or state/UI reads trigger recovery.
                    deadline = time.monotonic() + 6
                    actual = None
                    while time.monotonic() < deadline:
                        try:
                            # A plain Windows read denies the publisher's DELETE
                            # access. Do not let the observing test create a new
                            # sharing failure and extend the retry backoff.
                            with service._csv_sidecar_update_lock:
                                actual = json.loads(metadata_before.read_bytes())
                        except (OSError, ValueError):
                            pass
                        if actual == expected:
                            break
                        time.sleep(.01)
                    self.assertEqual(actual, expected,
                                     "Closed CSV metadata did not recover its latest update without arrivals")
                    deadline = time.monotonic() + 3
                    while time.monotonic() < deadline:
                        state = service.get_runtime_state()
                        if not state["csv_sidecar_pending"]:
                            break
                        time.sleep(.01)
                    self.assertFalse(state["csv_sidecar_pending"])
                    self.assertGreaterEqual(state["csv_sidecar_write_failure_count"], failures)
                    for path, content in original_csv.items():
                        self.assertEqual(path.read_bytes(), content)
                        with path.open(encoding="utf-8-sig", newline="") as stream:
                            self.assertEqual(len(list(csv.DictReader(stream))), 1)
            finally:
                resume_retry.set()
                closed = service.stop(timeout_sec=5)
            self.assertFalse(closed, "Update recovery must preserve the historical failure")

    def test_sidecar_recovery_readback_failures_preserve_pending(self) -> None:
        for fault in ("read", "close_before", "close_after"):
            with self.subTest(fault=fault), self.create_temp_dir() as tmp_dir:
                service = self.create_service(tmp_dir, True, csv_v1_enabled=False, csv_v2_enabled=True)
                service.apply_config(csv_v2_sidecar_enabled=True)
                original_open = Path.open
                initial_denied = threading.Event()
                failed = threading.Event()
                blocked = threading.Event()
                blocked.set()
                handles, read_attempts, creates = [], [], []

                class ReadbackFile:
                    def __init__(self, handle):
                        self.handle = handle

                    def __getattr__(self, name):
                        return getattr(self.handle, name)

                    def read(self, size=-1):
                        read_attempts.append(time.monotonic())
                        if fault == "read" and blocked.is_set():
                            failed.set()
                            raise PermissionError("injected metadata read denial")
                        return self.handle.read(size)

                    def close(self):
                        if fault.startswith("close"):
                            if fault == "close_after":
                                self.handle.close()
                            failed.set()
                            raise OSError("injected metadata read handle close failure")
                        self.handle.close()

                def open_metadata(path, mode="r", *args, **kwargs):
                    if path.parent == tmp_dir and path.name.endswith(".metadata.json"):
                        if mode in ("w", "x"):
                            if not initial_denied.is_set():
                                initial_denied.set()
                                raise PermissionError("injected initial metadata write denial")
                            creates.append(path)
                        if mode == "rb":
                            handle = original_open(path, mode, *args, **kwargs)
                            handles.append(handle)
                            return ReadbackFile(handle)
                    return original_open(path, mode, *args, **kwargs)

                with patch.object(Path, "open", open_metadata):
                    service.start()
                    try:
                        self.assertEqual(service.enqueue_detailed(
                            self.create_data("2026-03-09T07:20:25.000", 30.0))["status"], "ACCEPTED")
                        self.assertTrue(failed.wait(5), "Recovery never reached metadata readback")
                        deadline = time.monotonic() + 3
                        while True:
                            state = service.get_runtime_state()
                            pending = state["csv_sidecar_pending"]
                            if (state["pending_event_count"] == 0 and pending
                                    and pending[0]["failure_count"] >= 2) or time.monotonic() >= deadline:
                                break
                            time.sleep(.01)
                        self.assertEqual(state["pending_event_count"], 0)
                        self.assertEqual(len(pending), 1)
                        self.assertGreaterEqual(pending[0]["failure_count"], 2)
                        self.assertEqual(pending[0]["manual_recovery_required"], fault != "read")
                        reserved = pending[0]["recovery_payload_bytes"]
                        self.assertGreater(reserved, 0)
                        self.assertGreaterEqual(state["pending_payload_bytes"], reserved)
                        self.assertLessEqual(state["pending_payload_bytes"], state["pending_payload_byte_limit"])
                        csv_path, = tmp_dir.glob("Factory_Integrated_Log*.csv")
                        csv_content = csv_path.read_bytes()
                        metadata_path = csv_path.with_suffix(".metadata.json")
                        with original_open(metadata_path, "rb") as stream:
                            original_metadata = stream.read()
                        self.assertIn("schema_metadata", json.loads(original_metadata))
                        self.assertEqual(len(creates), 1)
                        if fault == "read":
                            blocked.clear()
                            deadline = time.monotonic() + 5
                            while time.monotonic() < deadline:
                                state = service.get_runtime_state()
                                if not state["csv_sidecar_pending"]:
                                    break
                                time.sleep(.01)
                            self.assertFalse(state["csv_sidecar_pending"], "Transient readback never recovered")
                            self.assertGreaterEqual(len(read_attempts), 2)
                            self.assertGreaterEqual(read_attempts[1] - read_attempts[0], 1.9)
                            self.assertEqual(state["pending_payload_bytes"], state["csv_probe_workspace_bytes"])
                            with original_open(metadata_path, "rb") as stream:
                                self.assertEqual(stream.read(), original_metadata)
                            self.assertEqual(len(creates), 1, "Readback retry recreated an already owned file")
                        self.assertFalse(service.stop(timeout_sec=5))
                        self.assertEqual(csv_path.read_bytes(), csv_content)
                        if fault != "read":
                            with original_open(metadata_path, "rb") as stream:
                                self.assertEqual(stream.read(), original_metadata)
                            after = service.get_runtime_state()
                            self.assertEqual(after["csv_sidecar_pending"][0]["recovery_payload_bytes"], reserved)
                            self.assertEqual(after["pending_payload_bytes"], reserved)
                            self.assertEqual(handles[0].closed, fault == "close_after")
                            with self.assertRaisesRegex(RuntimeError, "metadata remains unresolved"):
                                service.start()
                    finally:
                        service.stop(timeout_sec=5)
                        for handle in handles:
                            handle.close()

    def test_sidecar_recovery_preserves_foreign_file_through_stop(self) -> None:
        with self.create_temp_dir() as tmp_dir:
            service = self.create_service(tmp_dir, True, csv_v1_enabled=False, csv_v2_enabled=True)
            service.apply_config(csv_v2_sidecar_enabled=True)
            original_open = Path.open
            denied = threading.Event()
            foreign_installed = threading.Event()
            foreign_content = b'{"foreign_file":true,"purpose":"must remain unchanged"}\n'

            def open_metadata(path, mode="r", *args, **kwargs):
                if path.parent == tmp_dir and path.name.endswith(".metadata.json"):
                    if mode in ("w", "x") and not denied.is_set():
                        denied.set()
                        raise PermissionError("injected initial metadata access denial")
                    if mode in ("w", "x") and not foreign_installed.is_set():
                        # Another actor creates the file at the real retry-open
                        # boundary, before exclusive creation can succeed.
                        with original_open(path, "xb") as stream:
                            stream.write(foreign_content)
                        foreign_installed.set()
                return original_open(path, mode, *args, **kwargs)

            with patch.object(Path, "open", open_metadata):
                service.start()
                try:
                    self.assertTrue(service.enqueue_detailed(
                        self.create_data("2026-03-09T07:20:25.000", 30.0))["status"] == "ACCEPTED")
                    self.assertTrue(denied.wait(3))
                    deadline = time.perf_counter() + 6
                    while time.perf_counter() < deadline:
                        state = service.get_runtime_state()
                        if state["pending_event_count"] == 0 and state["csv_sidecar_pending"]:
                            break
                        time.sleep(.01)
                    self.assertEqual(state["pending_event_count"], 0)
                    self.assertTrue(state["csv_sidecar_pending"])
                    csv_path, = tmp_dir.glob("Factory_Integrated_Log*.csv")
                    csv_content = csv_path.read_bytes()
                    metadata_path = csv_path.with_suffix(".metadata.json")
                    self.assertTrue(foreign_installed.wait(4), "The retry did not reach the real file-open boundary")
                    deadline = time.perf_counter() + 4
                    while time.perf_counter() < deadline:
                        pending = service.get_runtime_state()["csv_sidecar_pending"]
                        if pending and pending[0]["manual_recovery_required"]:
                            break
                        time.sleep(.01)
                    self.assertTrue(pending[0]["manual_recovery_required"])
                    self.assertEqual(metadata_path.read_bytes(), foreign_content)
                finally:
                    closed = service.stop(timeout_sec=5)
                self.assertFalse(closed)
                self.assertEqual(metadata_path.read_bytes(), foreign_content,
                                 "Normal stop overwrote a foreign metadata file after recovery rejected it")
                self.assertIsNone(service.refresh_spot_observation_fact_manifest_for_csv(csv_path))
                self.assertEqual(metadata_path.read_bytes(), foreign_content,
                                 "Explicit refresh overwrote metadata held for manual recovery")
                self.assertEqual(csv_path.read_bytes(), csv_content)
                self.assertTrue(service.get_runtime_state()["csv_sidecar_pending"])

    def test_required_sidecar_recovers_without_arrivals(self) -> None:
        with self.create_temp_dir() as tmp_dir:
            service = self.create_service(tmp_dir, True, csv_v1_enabled=False, csv_v2_enabled=True)
            service.apply_config(csv_v2_sidecar_enabled=True)
            blocked = threading.Event()
            blocked.set()
            attempted = []
            original_dumps = json.dumps
            original_open = Path.open

            def open_metadata(path, mode="r", *args, **kwargs):
                if (path.parent == tmp_dir and path.name.endswith(".metadata.json")
                        and any(flag in mode for flag in "wax") and blocked.is_set()):
                    raise PermissionError("injected metadata access denial")
                return original_open(path, mode, *args, **kwargs)

            def render_metadata(data, *args, **kwargs):
                rendered = original_dumps(data, *args, **kwargs)
                if isinstance(data, dict) and "schema_metadata" in data:
                    attempted.append(rendered)
                return rendered

            with patch.object(json, "dumps", render_metadata), patch.object(Path, "open", open_metadata):
                service.start()
                try:
                    self.assertEqual(service.enqueue_detailed(self.create_data("2026-03-09T07:20:25.000", 30.0))["status"],
                                     "ACCEPTED")
                    deadline = time.perf_counter() + 5
                    while time.perf_counter() < deadline:
                        state = service.get_runtime_state()
                        if state["pending_event_count"] == 0 and state["csv_sidecar_pending"]:
                            break
                        time.sleep(.01)
                    self.assertEqual(state["pending_event_count"], 0)
                    self.assertTrue(state["csv_sidecar_pending"])
                    initial_content = attempted[0]
                    failures = state["csv_sidecar_write_failure_count"]
                    csv_path, = tmp_dir.glob("Factory_Integrated_Log*.csv")
                    original_csv = csv_path.read_bytes()
                    metadata_path = csv_path.with_suffix(".metadata.json")
                    self.assertFalse(metadata_path.exists())
                    service.apply_config(log_path=tmp_dir / "new-config", csv_v2_sidecar_enabled=False)
                    blocked.clear()
                    # No new producer event, pressure-reader call or UI request triggers this recovery.
                    deadline = time.perf_counter() + 5
                    recovered_content = None
                    while time.perf_counter() < deadline:
                        try:
                            recovered_content = metadata_path.read_text(encoding="utf-8")
                        except (OSError, UnicodeError):
                            pass
                        if recovered_content == initial_content:
                            break
                        time.sleep(.01)
                    self.assertEqual(recovered_content, initial_content,
                                     "Required metadata did not recover without new arrivals")
                    deadline = time.perf_counter() + 3
                    while time.perf_counter() < deadline:
                        state = service.get_runtime_state()
                        if not state["csv_sidecar_pending"]:
                            break
                        time.sleep(.01)
                    self.assertFalse(state["csv_sidecar_pending"])
                    self.assertGreaterEqual(state["csv_sidecar_write_failure_count"], failures)
                    self.assertEqual(csv_path.read_bytes(), original_csv)
                    with csv_path.open(encoding="utf-8-sig", newline="") as stream:
                        self.assertEqual([float(row["MainPress"]) for row in csv.DictReader(stream)], [30.0])
                    self.assertFalse(list((tmp_dir / "new-config").glob("*.metadata.json")))
                    reader_thread = threading.get_ident()

                    def read_only_state(path, *args, **kwargs):
                        if threading.get_ident() == reader_thread:
                            raise AssertionError("state reader must not perform I/O")
                        return original_open(path, *args, **kwargs)

                    # Metadata recovery and the new destination probe publish
                    # independently. Wait for both without blocking worker I/O.
                    deadline = time.perf_counter() + 3
                    with patch.object(Path, "open", read_only_state):
                        while True:
                            samples = service.get_storage_pressure_samples()
                            decision = StoragePressureController().evaluate(samples, now_monotonic=time.monotonic())
                            if decision.current_storage_availability == "available" or time.perf_counter() >= deadline:
                                break
                            time.sleep(.01)
                    self.assertEqual(decision.current_storage_availability, "available")
                finally:
                    closed = service.stop(timeout_sec=5)
                self.assertFalse(closed, "Recovery must not erase the historical incomplete-write result")

    def test_required_sidecar_refresh_failure_blocks_original_destination(self) -> None:
        for deny_refresh in (True, False):
            with self.subTest(deny_refresh=deny_refresh), self.create_temp_dir() as tmp_dir:
                before, after = tmp_dir / "before", tmp_dir / "after"
                service = self.create_service(before, True, csv_v1_enabled=False, csv_v2_enabled=True)
                service.apply_config(csv_v2_sidecar_enabled=True)

                def wait_for_rows():
                    deadline = time.perf_counter() + 5
                    while time.perf_counter() < deadline:
                        state = service.get_runtime_state()
                        destinations = state["csv_storage_destinations"]
                        if (state["pending_event_count"] == 0 and destinations
                                and all(item["probe_status"] == "available"
                                        and item["file_check_scope"] == "existing_csv_identity_and_access"
                                        for item in destinations)):
                            return state
                        time.sleep(.01)
                    self.fail("CSV rows and actual file probes did not settle")

                service.start()
                try:
                    self.assertEqual(service.enqueue_detailed(self.create_data("2026-03-09T07:20:25.000", 30.0))["status"],
                                     "ACCEPTED")
                    old_generation = wait_for_rows()["csv_config_generation"]
                    csv_before, = before.glob("Factory_Integrated_Log*.csv")
                    metadata_before = csv_before.with_suffix(".metadata.json")
                    original_metadata = metadata_before.read_bytes()
                    denied = []
                    original_rename = MetadataFile.rename_to

                    def rename_file(source, destination):
                        if source.path.name.endswith(".metadata.json.tmp") and destination == metadata_before and deny_refresh:
                            denied.append(Path(destination))
                            raise PermissionError("injected previous metadata refresh denial")
                        return original_rename(source, destination)

                    with patch.object(MetadataFile, "rename_to", rename_file):
                        service.apply_config(log_path=after)
                        self.assertEqual(service.enqueue_detailed(self.create_data("2026-03-09T07:20:26.000", 31.0))["status"],
                                         "ACCEPTED")
                        state = wait_for_rows()
                        csv_after, = after.glob("Factory_Integrated_Log*.csv")
                        for path, value in ((csv_before, 30.0), (csv_after, 31.0)):
                            with path.open(encoding="utf-8-sig", newline="") as stream:
                                rows = list(csv.DictReader(stream))
                            self.assertEqual([float(row["MainPress"]) for row in rows], [value])
                        self.assertTrue(csv_after.with_suffix(".metadata.json").exists())
                        self.assertEqual(bool(denied), deny_refresh)
                        if deny_refresh:
                            self.assertEqual(metadata_before.read_bytes(), original_metadata)
                        with patch.object(Path, "open", side_effect=AssertionError("state reader must not perform I/O")):
                            samples = service.get_storage_pressure_samples()
                        decision = StoragePressureController().evaluate(samples, now_monotonic=time.monotonic())
                        self.assertEqual(decision.current_storage_availability,
                                         "blocked" if deny_refresh else "available",
                                         "Old metadata failure was concealed after destination switch")
                        pending = state["csv_sidecar_pending"]
                        self.assertEqual(len(pending), int(deny_refresh))
                        if deny_refresh:
                            self.assertEqual(pending[0]["config_generation"], old_generation)
                            self.assertEqual(pending[0]["required_file_key"],
                                             hashlib.sha256(str(metadata_before).encode()).hexdigest())
                            self.assertFalse(pending[0]["enabled"])
                finally:
                    closed = service.stop(timeout_sec=5)
                self.assertEqual(closed, not deny_refresh)

    def test_required_sidecar_failure_blocks_storage_pressure(self) -> None:
        for v2, sidecar, deny_metadata in ((True, True, True), (True, True, False),
                                          (True, False, True), (False, True, True)):
            with self.subTest(v2=v2, sidecar=sidecar, deny_metadata=deny_metadata), self.create_temp_dir() as tmp_dir:
                service = self.create_service(tmp_dir, True, csv_v1_enabled=not v2, csv_v2_enabled=v2)
                service.apply_config(csv_v2_sidecar_enabled=sidecar)
                original_open = Path.open
                denied = []

                def open_file(path, mode="r", *args, **kwargs):
                    if (path.parent == tmp_dir and path.name.endswith(".metadata.json")
                            and any(flag in mode for flag in "wax") and deny_metadata):
                        denied.append(path)
                        raise PermissionError("injected required sidecar write denial")
                    return original_open(path, mode, *args, **kwargs)

                failure_expected = v2 and sidecar and deny_metadata
                with patch.object(Path, "open", open_file):
                    service.start()
                    try:
                        self.assertEqual(service.enqueue_detailed(self.create_data("2026-03-09T07:20:25.000", 30.0))["status"],
                                         "ACCEPTED")
                        deadline = time.perf_counter() + 5
                        while time.perf_counter() < deadline:
                            state = service.get_runtime_state()
                            destinations = state["csv_storage_destinations"]
                            if (state["pending_event_count"] == 0 and destinations
                                    and all(item["probe_status"] == "available"
                                            and item["file_check_scope"] == "existing_csv_identity_and_access"
                                            for item in destinations)):
                                break
                            time.sleep(.01)
                        self.assertEqual(state["pending_event_count"], 0)
                        csv_path, = tmp_dir.glob("Factory_Integrated_Log*.csv")
                        with csv_path.open(encoding="utf-8-sig", newline="") as stream:
                            rows = list(csv.DictReader(stream))
                        self.assertEqual(len(rows), 1)
                        self.assertEqual(float(rows[0]["MainPress"]), 30.0)
                        self.assertEqual(bool(denied), failure_expected)
                        self.assertEqual(csv_path.with_suffix(".metadata.json").exists(), v2 and sidecar and not deny_metadata)
                        with patch.object(Path, "open", side_effect=AssertionError("state reader must not perform I/O")):
                            samples = service.get_storage_pressure_samples()
                        decision = StoragePressureController().evaluate(samples, now_monotonic=time.monotonic())
                        self.assertEqual(decision.current_storage_availability,
                                         "blocked" if failure_expected else "available",
                                         "CSV data success concealed required metadata write failure")
                        failure_count = state.get("csv_sidecar_write_failure_count", 0)
                        if failure_expected:
                            self.assertGreaterEqual(failure_count, 1)  # Autonomous retries preserve every failed attempt.
                        else:
                            self.assertEqual(failure_count, 0)
                        if failure_expected:
                            self.assertEqual(decision.state, "PERSISTENCE_BLOCKED")
                    finally:
                        closed = service.stop(timeout_sec=5)
                self.assertEqual(closed, not failure_expected)

    def test_csv_persistence_cli_rejects_missing_trace_and_checks_real_files(self) -> None:
        with self.create_temp_dir() as tmp_dir:
            command = [sys.executable, str(_TEST_ROOT / "scripts" / "validate_csv_v2_shadow.py")]
            options = ["--persistence-data-root", str(tmp_dir), "--persistence-trace"]
            result = subprocess.run(command + options + [str(tmp_dir / "missing.trace.jsonl")],
                                    capture_output=True, text=True, timeout=30)
            self.assertEqual(result.returncode, 1, "the QA CLI ignored an unreadable persistence trace")
            self.assertEqual(json.loads(result.stdout)["csv_integrity_status"], "INCOMPLETE")
            service = self.create_service(tmp_dir, True, csv_v1_enabled=True, csv_v2_enabled=True)
            service.apply_config(csv_v2_sidecar_enabled=True)
            service.start()
            try:
                service.enqueue_detailed(self.create_data("2026-03-09T07:20:25.000", 30.0))
            finally:
                self.assertTrue(service.stop(timeout_sec=5))
            paths = sorted(tmp_dir.rglob("*.trace.jsonl"))
            originals = {path: path.read_bytes() for path in tmp_dir.rglob("*") if path.is_file()}
            result = subprocess.run(command + options + [str(path) for path in reversed(paths)],
                                    capture_output=True, text=True, timeout=30)
            self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
            output = json.loads(result.stdout)
            self.assertEqual(output["csv_integrity_status"], "VERIFIED")
            self.assertEqual(output["csv_integrity_scope"], "CSV_CURRENT_PRODUCER_OWNED_RANGES")
            self.assertEqual(output["data_integrity_status"], "NOT_EVALUATED")
            self.assertEqual(output["checked_csv_rows"], 2)
            self.assertEqual({path: path.read_bytes() for path in originals}, originals)
            csv_path, = tmp_dir.glob("Factory_Integrated_Log_v2_*.csv")
            trace_arguments = [str(path) for path in paths]
            for arguments in (["--persistence-trace", *trace_arguments],
                              ["--persistence-data-root", str(tmp_dir)],
                              options + trace_arguments + ["--v2", str(csv_path)]):
                with self.subTest(arguments=arguments):
                    result = subprocess.run(command + arguments, capture_output=True, text=True, timeout=30)
                    self.assertEqual(result.returncode, 2)
            for path in paths:
                records = [json.loads(line) for line in originals[path].splitlines()]
                for record in records:
                    if record.get("kind") == "admission_summary":
                        record.pop("runtime_closeout")
                path.write_text("".join(json.dumps(record) + "\n" for record in records), encoding="utf-8")
            result = subprocess.run(command + options + trace_arguments, capture_output=True, text=True, timeout=30)
            self.assertEqual(result.returncode, 1, "legacy closeout evidence must not silently pass the new QA mode")
            self.assertEqual(json.loads(result.stdout)["csv_integrity_status"], "NOT_EVALUATED")
            for path in paths:
                path.write_bytes(originals[path])
            csv_path.write_bytes(csv_path.read_bytes() + b"unexpected bytes")
            result = subprocess.run(command + options + [str(path) for path in paths],
                                    capture_output=True, text=True, timeout=30)
            self.assertEqual(result.returncode, 1)
            self.assertEqual(json.loads(result.stdout)["csv_integrity_status"], "INCOMPLETE")

    def test_csv_integrity_does_not_hide_accounted_rejections(self) -> None:
        for reject_input in (True, False):
            with self.subTest(reject_input=reject_input), self.create_temp_dir() as tmp_dir:
                service = self.create_service(tmp_dir, True, csv_v1_enabled=True, csv_v2_enabled=True)
                service.apply_config(csv_v2_sidecar_enabled=True)
                service.start()
                try:
                    if reject_input:
                        invalid = self.create_data("2026-03-09T07:20:25.000", 30.0)
                        invalid.Press = float("nan")
                        self.assertEqual(service.enqueue_detailed(invalid)["status"], "INVALID")
                    self.assertEqual(service.enqueue_detailed(
                        self.create_data("2026-03-09T07:20:26.000", 31.0))["status"], "ACCEPTED")
                finally:
                    self.assertTrue(service.stop(timeout_sec=5))
                paths = sorted(tmp_dir.rglob("*.trace.jsonl"))
                result = validate_csv_persistence_trace(paths, data_roots=[tmp_dir])
                self.assertEqual(result["issues"], [], "accounting evidence itself is complete in both runs")
                self.assertEqual(result.get("csv_integrity_status"), "INCOMPLETE" if reject_input else "VERIFIED",
                                 "accounted rejection is still an unsaved producer observation")
                self.assertEqual(result["csv_integrity_issues"], ["csv_admissions_rejected"] if reject_input else [])
                self.assertEqual(result["data_integrity_status"], "NOT_EVALUATED")
                if not reject_input:
                    self.assertEqual(validate_csv_persistence_trace(paths)["csv_integrity_status"], "NOT_EVALUATED")
                else:
                    with self.create_temp_dir() as audit_dir:
                        command = [sys.executable, str(_TEST_ROOT / "scripts/validate_persistence_outputs.py"),
                                   "--csv-root", str(tmp_dir), "--output-dir", str(audit_dir / "result")]
                        for path in paths:
                            command.extend(("--csv-trace", str(path)))
                        result = subprocess.run(command, capture_output=True, text=True, check=False, timeout=30)
                        self.assertEqual(result.returncode, 1, result.stderr)
                        report = json.loads((audit_dir / "result/summary.json").read_text(encoding="utf-8"))
                        self.assertEqual(report["status"], "FAIL")
                        self.assertEqual(report["gates"]["csv"], "FAIL")
                        self.assertIn("csv_admissions_rejected", report["csv"]["csv_integrity_issues"])

    def test_validator_rejects_metadata_bytes_changed_after_close(self) -> None:
        with self.create_temp_dir() as tmp_dir:
            service = self.create_service(tmp_dir, True, csv_v1_enabled=False, csv_v2_enabled=True)
            service.apply_config(csv_v2_sidecar_enabled=True)
            service.start()
            try:
                service.enqueue_detailed(self.create_data("2026-03-09T07:20:25.000", 30.0))
            finally:
                self.assertTrue(service.stop(timeout_sec=5))
            paths = sorted(tmp_dir.rglob("*.trace.jsonl"))
            metadata_path, = tmp_dir.glob("Factory_Integrated_Log*.metadata.json")
            original = metadata_path.read_bytes()
            metadata = json.loads(original)
            sensor = next(item for item in metadata["sensor_metadata"] if item["column_name"] == "MainPress")
            sensor["unit"] = "changed after closeout"
            metadata_path.write_text(json.dumps(metadata), encoding="utf-8")
            amended = metadata_path.read_bytes()
            result = validate_csv_persistence_trace(paths, data_roots=[tmp_dir])
            self.assertIn("csv_metadata_hash_mismatch", result["issues"],
                          "metadata bytes no longer match the runtime closeout proof")
            self.assertEqual(result["metadata_bytes_status"], "INCOMPLETE")
            self.assertEqual(metadata_path.read_bytes(), amended)
            with self.create_temp_dir() as audit_dir:
                command = [sys.executable, str(_TEST_ROOT / "scripts/validate_persistence_outputs.py"),
                           "--csv-root", str(tmp_dir), "--output-dir", str(audit_dir / "result")]
                for path in paths:
                    command.extend(("--csv-trace", str(path)))
                compared = subprocess.run(command, capture_output=True, text=True, check=False, timeout=30)
                self.assertEqual(compared.returncode, 1, compared.stderr)
                storage_report = audit_dir / "result/summary.json"
                summary = json.loads(storage_report.read_bytes())
                self.assertEqual(summary["status"], "FAIL")
                self.assertEqual(summary["gates"]["csv"], "FAIL")
                assessment = subprocess.run([
                    sys.executable, str(_TEST_ROOT / "scripts/field-v1028/assess_persistence_operation.py"),
                    "--storage-audit", str(storage_report), "--storage-audit-sha256",
                    hashlib.sha256(storage_report.read_bytes()).hexdigest(), "--out", str(audit_dir / "assessment.json"),
                ], capture_output=True, text=True, check=False, timeout=30)
                self.assertEqual(assessment.returncode, 1, assessment.stderr)
                assessed = json.loads((audit_dir / "assessment.json").read_bytes())
                self.assertEqual((assessed["operational_performance"], assessed["storage_gates"]["csv"]),
                                 ("NOT_EVALUATED", "FAIL"))
            metadata_path.write_bytes(original)
            result = validate_csv_persistence_trace(paths, data_roots=[tmp_dir])
            self.assertEqual(result["issues"], [])
            self.assertEqual(result["metadata_bytes_status"], "VERIFIED")
            traces = {path: path.read_bytes() for path in paths}
            for field, value, issue in ((None, None, "missing_csv_metadata_commit"),
                                        ("metadata_sha256", "0" * 64, "csv_metadata_hash_mismatch"),
                                        ("metadata_bytes", True, "invalid_csv_metadata_commit"),
                                        ("metadata_path", str(tmp_dir / "other.json"), "csv_metadata_hash_mismatch")):
                with self.subTest(field=field):
                    for path, content in traces.items():
                        amended_records = []
                        for line in content.splitlines(keepends=True):
                            record = json.loads(line)
                            if record.get("kind") == "csv_metadata_commit":
                                if field is None:
                                    continue
                                record[field] = value
                                line = (json.dumps(record) + "\n").encode()
                            amended_records.append(line)
                        path.write_bytes(b"".join(amended_records))
                    result = validate_csv_persistence_trace(list(reversed(paths)), data_roots=[tmp_dir])
                    self.assertIn(issue, result["issues"])
                    self.assertEqual(result["metadata_bytes_status"], "INCOMPLETE")
                    self.assertEqual(metadata_path.read_bytes(), original)

    def test_validator_rejects_stale_metadata_closeout(self) -> None:
        with self.create_temp_dir() as tmp_dir:
            service = self.create_service(tmp_dir, True, csv_v1_enabled=False, csv_v2_enabled=True)
            service.apply_config(csv_v2_sidecar_enabled=True)
            service.start()
            try:
                for second in range(2):
                    service.enqueue_detailed(self.create_data(f"2026-03-09T07:20:{25 + second}.000", 30.0))
            finally:
                self.assertTrue(service.stop(timeout_sec=5))
            paths = sorted(tmp_dir.rglob("*.trace.jsonl"))
            metadata_path, = tmp_dir.glob("Factory_Integrated_Log*.metadata.json")
            original = metadata_path.read_bytes()
            metadata = json.loads(original)
            self.assertEqual(metadata["csv_closeout"]["final_persisted_sample_seq"], 2)
            metadata["csv_closeout"]["final_persisted_sample_seq"] = 1
            metadata_path.write_text(json.dumps(metadata), encoding="utf-8")
            amended = metadata_path.read_bytes()
            result = validate_csv_persistence_trace(paths, data_roots=[tmp_dir])
            self.assertIn("csv_metadata_closeout_mismatch", result["issues"],
                          "metadata finalized the first row while the actual CSV ends at the second")
            self.assertEqual(result["metadata_contract_status"], "INCOMPLETE")
            self.assertEqual(result["metadata_read_status"], "VERIFIED")
            self.assertEqual(result["row_bytes_status"], "VERIFIED")
            self.assertEqual(metadata_path.read_bytes(), amended)
            metadata_path.write_bytes(original)
            result = validate_csv_persistence_trace(paths, data_roots=[tmp_dir])
            self.assertEqual(result["issues"], [])
            self.assertEqual(result["metadata_contract_status"], "VERIFIED")
            self.assertEqual(result["data_integrity_status"], "NOT_EVALUATED")

            cases = [("schema_metadata", "active_schema_version", "future", "csv_metadata_schema_mismatch"),
                     ("schema_metadata", "active_column_hash", "0" * 64, "csv_metadata_schema_mismatch"),
                     ("schema_metadata", "v2_columns", [], "csv_metadata_schema_mismatch"),
                     ("csv_closeout", "finalized", False, "csv_metadata_closeout_unfinalized"),
                     ("csv_closeout", "csv_file_name", "another.csv", "csv_metadata_closeout_mismatch"),
                     ("csv_closeout", "logger_service_instance_id", "another", "csv_metadata_closeout_mismatch"),
                     ("csv_closeout", "final_persisted_sample_seq", 3, "csv_metadata_closeout_mismatch"),
                     ("csv_closeout", "final_persisted_sample_seq", True, "csv_metadata_closeout_mismatch"),
                     ("csv_closeout", "persisted_at", "", "csv_metadata_closeout_mismatch"),
                     ("csv_closeout", "closeout_reason", "", "csv_metadata_closeout_mismatch")]
            for section, key, value, issue in cases:
                with self.subTest(section=section, key=key, value=value):
                    amended_metadata = json.loads(original)
                    amended_metadata[section][key] = value
                    metadata_path.write_text(json.dumps(amended_metadata), encoding="utf-8")
                    changed_bytes = metadata_path.read_bytes()
                    result = validate_csv_persistence_trace(paths, data_roots=[tmp_dir])
                    self.assertIn(issue, result["issues"])
                    self.assertEqual(result["metadata_contract_status"], "INCOMPLETE")
                    self.assertEqual(metadata_path.read_bytes(), changed_bytes)
            metadata_path.write_bytes(original)

    def test_validator_requires_actual_csv_metadata(self) -> None:
        from backend.FacilityData.persistence_validation import CSV_METADATA_READ_LIMIT

        with self.create_temp_dir() as tmp_dir:
            service = self.create_service(tmp_dir, True, csv_v1_enabled=False, csv_v2_enabled=True)
            service.apply_config(csv_v2_sidecar_enabled=True)
            service.start()
            try:
                for second in range(2):
                    service.enqueue_detailed(self.create_data(f"2026-03-09T07:20:{25 + second}.000", 30.0))
            finally:
                self.assertTrue(service.stop(timeout_sec=5))
            paths = sorted(tmp_dir.rglob("*.trace.jsonl"))
            self.assertEqual(validate_csv_persistence_trace(paths, data_roots=[tmp_dir])["issues"], [])
            metadata_path, = tmp_dir.glob("Factory_Integrated_Log*.metadata.json")
            original = metadata_path.read_bytes()
            metadata_path.unlink()
            traces = {path: path.read_bytes() for path in paths}
            result = validate_csv_persistence_trace(paths, data_roots=[tmp_dir])
            self.assertIn("csv_metadata_missing", result["issues"],
                          "a closed v2 file without its actual metadata was ignored")
            self.assertEqual(result["metadata_read_status"], "INCOMPLETE")
            self.assertEqual(result["row_bytes_status"], "VERIFIED")
            self.assertEqual(result["file_extent_status"], "VERIFIED")
            self.assertEqual(result["runtime_closeout_status"], "VERIFIED")
            self.assertEqual({path: path.read_bytes() for path in paths}, traces)
            metadata_path.write_bytes(original)
            result = validate_csv_persistence_trace(paths, data_roots=[tmp_dir])
            self.assertEqual(result["issues"], [])
            self.assertEqual(result["metadata_read_status"], "VERIFIED")
            self.assertEqual(result["checked_csv_metadata"], 1)
            self.assertEqual(result["data_integrity_status"], "NOT_EVALUATED")
            self.assertEqual(validate_csv_persistence_trace(paths)["metadata_read_status"], "NOT_EVALUATED")
            for content, issue in ((b"{", "invalid_csv_metadata"), (b"[]", "invalid_csv_metadata"),
                                   (b"\xff", "invalid_csv_metadata"),
                                   (b'{"schema_metadata":{},"schema_metadata":{}}', "invalid_csv_metadata"),
                                   (b" " * (CSV_METADATA_READ_LIMIT + 1), "csv_metadata_byte_limit")):
                with self.subTest(issue=issue, size=len(content)):
                    metadata_path.write_bytes(content)
                    result = validate_csv_persistence_trace(paths, data_roots=[tmp_dir])
                    self.assertIn(issue, result["issues"])
                    self.assertEqual(result["metadata_read_status"], "INCOMPLETE")
                    self.assertEqual(metadata_path.read_bytes(), content)
            metadata_path.write_bytes(original)
            original_open = Path.open

            def deny_metadata(path, mode="r", *args, **kwargs):
                if path == metadata_path and mode == "rb":
                    raise PermissionError("injected metadata read denial")
                return original_open(path, mode, *args, **kwargs)

            with patch.object(Path, "open", deny_metadata):
                result = validate_csv_persistence_trace(paths, data_roots=[tmp_dir])
            self.assertIn("csv_metadata_read_error", result["issues"])
            self.assertEqual(metadata_path.read_bytes(), original)

    def test_validator_preserves_metadata_closeout_failure(self) -> None:
        with self.create_temp_dir() as tmp_dir:
            original_rename = MetadataFile.rename_to
            failures = []

            def fail_final_metadata(source, destination):
                if source.path.name.endswith(".metadata.json.tmp"):
                    source.stream.seek(0)
                    metadata = json.loads(source.stream.read())
                    if metadata.get("csv_closeout", {}).get("finalized") is True:
                        failures.append(str(source.path))
                        raise OSError("injected metadata closeout replacement failure")
                return original_rename(source, destination)

            service = self.create_service(tmp_dir, True, csv_v1_enabled=True, csv_v2_enabled=True)
            service.apply_config(csv_v2_sidecar_enabled=True)
            with patch.object(MetadataFile, "rename_to", fail_final_metadata):
                service.start()
                try:
                    self.assertEqual(service.enqueue_detailed(
                        self.create_data("2026-03-09T07:20:25.000", 30.0))["status"], "ACCEPTED")
                finally:
                    self.assertFalse(service.stop(timeout_sec=5))
            self.assertTrue(failures, "the actual sidecar replacement did not fail")
            paths = sorted(tmp_dir.rglob("*.trace.jsonl"))
            originals = {path: path.read_bytes() for path in paths}
            result = validate_csv_persistence_trace(paths, data_roots=[tmp_dir])
            self.assertIn("csv_runtime_closeout_failed", result["issues"],
                          "metadata closeout failed after CSV data but the independent audit ignored it")
            self.assertEqual(result["runtime_closeout_status"], "INCOMPLETE")
            self.assertEqual(result["row_bytes_status"], "VERIFIED")
            self.assertEqual(result["file_extent_status"], "VERIFIED")
            self.assertEqual({path: path.read_bytes() for path in paths}, originals)

        with self.create_temp_dir() as tmp_dir:
            service = self.create_service(tmp_dir, True)
            service.start()
            try:
                service.enqueue_detailed(self.create_data("2026-03-09T07:20:25.000", 30.0))
            finally:
                self.assertTrue(service.stop(timeout_sec=5))
            paths = sorted(tmp_dir.rglob("*.trace.jsonl"))
            originals = {path: path.read_bytes() for path in paths}
            result = validate_csv_persistence_trace(paths, data_roots=[tmp_dir])
            self.assertEqual(result["issues"], [])
            self.assertEqual(result["runtime_closeout_status"], "VERIFIED")
            cases = [({"data_closeout_succeeded": False}, "csv_runtime_closeout_failed"),
                     ({"runtime_write_failure_observed": True}, "csv_runtime_closeout_failed"),
                     ({"csv_write_failure_count": 1}, "recorded_csv_write_failure"),
                     ({"processing_failure_count": 1}, "recorded_csv_write_failure"),
                     ({"pending_event_count": 1}, "csv_shutdown_pending_count_mismatch"),
                     ({"unresolved_file_owner_count": 1}, "unresolved_csv_shutdown_state"),
                     ({"unclosed_handle_count": 1}, "unresolved_csv_shutdown_state"),
                     ({"pending_event_count": True}, "invalid_csv_closeout_state"),
                     ({"csv_write_failure_count": -1}, "invalid_csv_closeout_state"),
                     ({"data_closeout_succeeded": "true"}, "invalid_csv_closeout_state"),
                     ({"contract_version": "future"}, "unsupported_csv_closeout_contract"),
                     ("trace", "csv_trace_history_incomplete"), ("missing", None)]
            for change, issue in cases:
                with self.subTest(change=change):
                    for path, content in originals.items():
                        amended = []
                        for line in content.splitlines(keepends=True):
                            record = json.loads(line)
                            if record.get("kind") == "admission_summary":
                                if change == "missing":
                                    record.pop("runtime_closeout")
                                elif change == "trace":
                                    record["trace_failure_count"] = 1
                                else:
                                    record["runtime_closeout"].update(change)
                                line = (json.dumps(record) + "\n").encode()
                            amended.append(line)
                        path.write_bytes(b"".join(amended))
                    result = validate_csv_persistence_trace(paths)
                    if issue:
                        self.assertIn(issue, result["issues"])
                    self.assertEqual(result["runtime_closeout_status"], "INCOMPLETE" if issue else "NOT_EVALUATED")
                    self.assertEqual(result["data_integrity_status"], "NOT_EVALUATED")

    def test_validator_accepts_successive_file_owners(self) -> None:
        with self.create_temp_dir() as tmp_dir:
            service = self.create_service(tmp_dir / "first", True, csv_v1_enabled=True, csv_v2_enabled=True)
            service.start()
            try:
                for directory in ("first", "second", "first"):
                    service.apply_config(log_path=tmp_dir / directory)
                    self.assertEqual(service.enqueue_detailed(
                        self.create_data("2026-03-09T07:20:25.000", 30.0))["status"], "ACCEPTED")
            finally:
                self.assertTrue(service.stop(timeout_sec=5))
            paths = sorted(tmp_dir.rglob("*.trace.jsonl"))
            files = {path: path.read_bytes() for path in tmp_dir.rglob("*.csv")}
            self.assertEqual(len(files), 4)
            result = validate_csv_persistence_trace(list(reversed(paths)), data_roots=[tmp_dir])
            self.assertEqual(result["issues"], [], "valid successive owners of one CSV were rejected")
            self.assertEqual(result["file_extent_status"], "VERIFIED")
            self.assertEqual(result["checked_csv_files"], 4)
            self.assertEqual(result["checked_csv_rows"], 6)
            self.assertEqual({path: path.read_bytes() for path in files}, files)
            originals = {path: path.read_bytes() for path in paths}
            starts = [record for content in originals.values() for line in content.splitlines()
                      if (record := json.loads(line)).get("kind") == "csv_file_start"
                      and record["sink_id"] == "csv_v1" and Path(record["file_path"]).parent == tmp_dir / "first"]
            self.assertEqual(len(starts), 2)
            reopened = max(starts, key=lambda record: record["start_byte"])
            for delta, issue in ((-1, "csv_file_owner_overlap"), (1, "csv_file_owner_gap")):
                with self.subTest(delta=delta):
                    for path, content in originals.items():
                        amended = []
                        for line in content.splitlines(keepends=True):
                            record = json.loads(line)
                            if (record.get("kind") in ("csv_file_start", "csv_file_end")
                                    and record["file_extent_id"] == reopened["file_extent_id"]):
                                line = (json.dumps(dict(record, start_byte=record["start_byte"] + delta)) + "\n").encode()
                            amended.append(line)
                        path.write_bytes(b"".join(amended))
                    result = validate_csv_persistence_trace(paths, data_roots=[tmp_dir])
                    self.assertIn(issue, result["issues"])
                    self.assertEqual(result["file_extent_status"], "INCOMPLETE")
                    self.assertEqual(result["row_bytes_status"], "VERIFIED")

    def test_validator_rejects_unaccounted_csv_file_ranges(self) -> None:
        with self.create_temp_dir() as tmp_dir:
            service = self.create_service(tmp_dir, True, csv_v1_enabled=True, csv_v2_enabled=True)
            service.start()
            try:
                for second in range(3):
                    self.assertEqual(service.enqueue_detailed(self.create_data(
                        f"2026-03-09T07:20:{25 + second}.000", 30.0))["status"], "ACCEPTED")
            finally:
                self.assertTrue(service.stop(timeout_sec=5))
            paths = sorted(tmp_dir.rglob("*.trace.jsonl"))
            self.assertEqual(validate_csv_persistence_trace(paths, data_roots=[tmp_dir])["issues"], [])
            originals = {path: path.read_bytes() for path in paths}
            data_files = {path: path.read_bytes() for path in tmp_dir.glob("*.csv")}
            for path, content in originals.items():
                path.write_bytes(b"".join(line for line in content.splitlines(keepends=True)
                                         if not ((record := json.loads(line)).get("kind") == "csv_row_data"
                                                 and record["sink_id"] == "csv_v1" and record["producer_seq"] == 2)))
            amended = {path: path.read_bytes() for path in paths}
            result = validate_csv_persistence_trace(list(reversed(paths)), data_roots=[tmp_dir])
            self.assertIn("csv_file_coverage_gap", result["issues"],
                          "an unaccounted physical row inside the owned file range was ignored")
            self.assertEqual(result["file_extent_status"], "INCOMPLETE")
            self.assertEqual(result["row_bytes_status"], "VERIFIED")
            self.assertEqual({path: path.read_bytes() for path in paths}, amended)
            self.assertEqual({path: path.read_bytes() for path in data_files}, data_files)
            cases = [("first-row", "csv_file_coverage_gap"), ("last-row", "csv_file_coverage_gap"),
                     ("all-rows", "csv_file_coverage_gap"), ("start", "missing_csv_file_boundary"),
                     ("end", "missing_csv_file_boundary"), ("duplicate", "ambiguous_csv_file_boundary"),
                     ({"closed": False}, "invalid_csv_file_boundary"),
                     ({"end_byte": True}, "invalid_csv_file_boundary"),
                     ({"end_byte": -1}, "invalid_csv_file_boundary"),
                     ({"config_generation": 999}, "csv_file_boundary_contract_mismatch")]
            for change, issue in cases:
                with self.subTest(change=change):
                    for path, content in originals.items():
                        amended_lines = []
                        for line in content.splitlines(keepends=True):
                            record = json.loads(line)
                            kind = record.get("kind")
                            if record.get("sink_id") == "csv_v1":
                                if kind == "csv_row_data" and (change == "all-rows"
                                        or change == "first-row" and record["producer_seq"] == 1
                                        or change == "last-row" and record["producer_seq"] == 3):
                                    continue
                                if ((kind == "csv_file_start" and change == "start")
                                        or (kind == "csv_file_end" and change == "end")):
                                    continue
                                if kind == "csv_file_end":
                                    if change == "duplicate":
                                        amended_lines.append(line)
                                    elif isinstance(change, dict):
                                        line = (json.dumps(dict(record, **change)) + "\n").encode()
                            amended_lines.append(line)
                        path.write_bytes(b"".join(amended_lines))
                    result = validate_csv_persistence_trace(paths, data_roots=[tmp_dir])
                    self.assertIn(issue, result["issues"])
                    self.assertEqual(result["file_extent_status"], "INCOMPLETE")
            for path, content in originals.items():
                path.write_bytes(content)
            result = validate_csv_persistence_trace(paths, data_roots=[tmp_dir])
            self.assertEqual(result["issues"], [])
            self.assertEqual(result["file_extent_status"], "VERIFIED")
            self.assertEqual(result["checked_csv_files"], 2)
            self.assertEqual(result["data_integrity_status"], "NOT_EVALUATED")
            self.assertEqual(validate_csv_persistence_trace(paths)["file_extent_status"], "NOT_EVALUATED")
            file_path = next(iter(data_files))
            file_path.write_bytes(data_files[file_path] + b"unowned trailing bytes\n")
            result = validate_csv_persistence_trace(paths, data_roots=[tmp_dir])
            self.assertIn("csv_file_end_size_mismatch", result["issues"])
            self.assertEqual(result["file_extent_status"], "INCOMPLETE")
            self.assertEqual(result["row_bytes_status"], "VERIFIED")

    def test_csv_file_extents_preserve_append_and_rollover(self) -> None:
        with self.create_temp_dir() as tmp_dir:
            prior = self.create_service(tmp_dir, True)
            prior.start()
            try:
                self.assertEqual(prior.enqueue_detailed(
                    self.create_data("2026-03-09T07:20:25.000", 29.0))["status"], "ACCEPTED")
            finally:
                self.assertTrue(prior.stop(timeout_sec=5))
            existing = {str(path): path.read_bytes() for path in tmp_dir.glob("*.csv")}
            service = self.create_service(tmp_dir, True, csv_v1_enabled=True, csv_v2_enabled=True)
            service.start()
            try:
                for stamp in ("2026-03-09T07:20:25.000", "2026-03-10T07:20:26.000"):
                    self.assertEqual(service.enqueue_detailed(self.create_data(stamp, 30.0))["status"], "ACCEPTED")
            finally:
                self.assertTrue(service.stop(timeout_sec=5))
            paths = sorted((tmp_dir / ".sfl_trace" / service.logger_service_instance_id).glob("*.trace.jsonl"))
            records = [json.loads(line) for path in paths for line in path.read_bytes().splitlines()[1:]]
            starts = [record for record in records if record.get("kind") == "csv_file_start"]
            ends = [record for record in records if record.get("kind") == "csv_file_end"]
            self.assertEqual((len(starts), len(ends)), (4, 4),
                             "four CSV files require independent start and end receipts")
            self.assertEqual(records[-1]["kind"], "admission_summary")
            for start in starts:
                end, = [record for record in ends if record["file_extent_id"] == start["file_extent_id"]]
                file_path = Path(start["file_path"])
                content = file_path.read_bytes()
                self.assertEqual(start["contract_version"], "CSV_FILE_EXTENT_V1")
                for field in ("file_path", "file_device", "file_id", "sink_id", "config_generation", "start_byte"):
                    self.assertEqual(start[field], end[field])
                self.assertTrue(end["closed"])
                self.assertEqual(end["end_byte"], len(content))
                prefix = existing.get(str(file_path))
                if prefix is not None:
                    self.assertEqual(start["start_byte"], len(prefix))
                    self.assertTrue(content.startswith(prefix))
                else:
                    self.assertEqual(start["start_byte"], content.index(b"\n") + 1)
                rows = [record for record in records if record.get("kind") == "csv_row_data"
                        and record["file_extent_id"] == start["file_extent_id"]]
                self.assertEqual(len(rows), 1)
                self.assertEqual(rows[0]["row_byte_offset"], start["start_byte"])
                self.assertEqual(rows[0]["row_byte_offset"] + rows[0]["row_byte_length"], end["end_byte"])

    def test_validator_rejects_config_interval_mismatch(self) -> None:
        with self.create_temp_dir() as tmp_dir:
            service = self.create_service(tmp_dir / "before", True)
            service.start()
            try:
                first = service.enqueue_detailed(self.create_data("2026-03-09T07:20:25.000", 30.0))
                service.apply_config(log_path=tmp_dir / "after", csv_v1_enabled=False, csv_v2_enabled=True)
                second = service.enqueue_detailed(self.create_data("2026-03-09T07:20:26.000", 31.0))
                self.assertEqual([first["status"], second["status"]], ["ACCEPTED", "ACCEPTED"])
            finally:
                self.assertTrue(service.stop(timeout_sec=5))
            paths = sorted(tmp_dir.rglob("*.trace.jsonl"))
            self.assertEqual(validate_csv_persistence_trace(list(reversed(paths)), data_roots=[tmp_dir])["issues"], [])
            originals = {path: path.read_bytes() for path in paths}
            for path, contents in originals.items():
                amended = []
                for line in contents.splitlines(keepends=True):
                    record = json.loads(line)
                    if record.get("kind") == "config_activated" and record["config_generation"] == second["config_generation"]:
                        line = (json.dumps(dict(record, effective_from_producer_seq=second["producer_seq"] + 1)) + "\n").encode()
                    amended.append(line)
                path.write_bytes(b"".join(amended))
            before = {path: path.read_bytes() for path in paths}
            result = validate_csv_persistence_trace(list(reversed(paths)), data_roots=[tmp_dir])
            self.assertIn("csv_config_interval_mismatch", result["issues"],
                          "admission was accepted before its configuration became effective")
            self.assertEqual(result["configuration_status"], "INCOMPLETE")
            self.assertEqual(result["row_bytes_status"], "VERIFIED")
            self.assertEqual(result["destination_status"], "VERIFIED")
            self.assertEqual({path: path.read_bytes() for path in paths}, before)
            cases = [({"effective_from_producer_seq": True}, "invalid_csv_config_activation"),
                     ({"effective_from_producer_seq": 0}, "invalid_csv_config_activation"),
                     ({"config_generation": first["config_generation"]}, "duplicate_csv_config_generation"),
                     ({"effective_from_producer_seq": first["producer_seq"]}, "ambiguous_csv_config_boundary"),
                     ({"admitted_log_dir": "relative"}, "invalid_csv_config_activation"),
                     ({"required_sinks": ["csv_v1"]}, "csv_config_contract_mismatch"),
                     ({"csv_v2_schema_version": "future"}, "csv_config_contract_mismatch"),
                     ({"admitted_log_dir": str(tmp_dir / "before")}, "csv_config_contract_mismatch"),
                     ("missing", "missing_csv_config_activation"),
                     ("missing-contracts", "missing_csv_admission_contract"),
                     ("duplicate", "duplicate_csv_config_generation")]
            for changes, issue in cases:
                with self.subTest(changes=changes):
                    for path, contents in originals.items():
                        amended = []
                        for line in contents.splitlines(keepends=True):
                            record = json.loads(line)
                            if changes == "missing-contracts" and record.get("kind") in {"csv_admission", "config_activated"}:
                                continue
                            if record.get("kind") == "config_activated":
                                if changes == "missing":
                                    continue
                                if record["config_generation"] == second["config_generation"]:
                                    if changes == "duplicate":
                                        amended.append(line)
                                    else:
                                        line = (json.dumps(dict(record, **changes)) + "\n").encode()
                            amended.append(line)
                        path.write_bytes(b"".join(amended))
                    result = validate_csv_persistence_trace(list(reversed(paths)), data_roots=[tmp_dir])
                    self.assertIn(issue, result["issues"])
                    self.assertEqual(result["configuration_status"], "INCOMPLETE",
                                     "missing admission/config evidence was marked verified")
            for path, contents in originals.items():
                path.write_bytes(contents)
            result = validate_csv_persistence_trace(list(reversed(paths)), data_roots=[tmp_dir])
            self.assertEqual(result["issues"], [])
            self.assertEqual(result["configuration_status"], "VERIFIED")
            self.assertEqual(result["data_integrity_status"], "NOT_EVALUATED")
            self.assertEqual(validate_csv_persistence_trace(paths)["configuration_status"], "NOT_EVALUATED")

    def test_validator_rejects_unadmitted_csv_header(self) -> None:
        with self.create_temp_dir() as tmp_dir:
            service = self.create_service(tmp_dir, True, csv_v1_enabled=True, csv_v2_enabled=True)
            service.start()
            try:
                self.assertEqual(service.enqueue_detailed(
                    self.create_data("2026-03-09T07:20:25.000", 30.0))["status"], "ACCEPTED")
            finally:
                self.assertTrue(service.stop(timeout_sec=5))
            paths = sorted(tmp_dir.rglob("*.trace.jsonl"))
            self.assertEqual(validate_csv_persistence_trace(paths, data_roots=[tmp_dir])["issues"], [])
            originals = {path: path.read_bytes() for path in paths}
            data_files = {path: path.read_bytes() for path in tmp_dir.rglob("*.csv")}
            for path, contents in originals.items():
                amended = []
                for line in contents.splitlines(keepends=True):
                    record = json.loads(line)
                    if record.get("kind") == "csv_admission":
                        line = (json.dumps(dict(record, csv_v2_column_hash="0" * 64)) + "\n").encode()
                    amended.append(line)
                path.write_bytes(b"".join(amended))
            altered = {path: path.read_bytes() for path in paths}
            result = validate_csv_persistence_trace(paths, data_roots=[tmp_dir])
            self.assertIn("csv_header_contract_mismatch", result["issues"],
                          "actual CSV header was not compared with the admitted contract")
            self.assertEqual(result["status"], "INCOMPLETE")
            self.assertEqual(result["row_bytes_status"], "VERIFIED")
            self.assertEqual(result["output_content_status"], "INCOMPLETE")
            self.assertEqual({path: path.read_bytes() for path in paths}, altered)
            self.assertEqual({path: path.read_bytes() for path in data_files}, data_files)
            records = [json.loads(line) for contents in originals.values() for line in contents.splitlines()]
            admission = next(record for record in records if record.get("kind") == "csv_admission")
            changed_columns = list(admission["csv_v1_columns"])
            changed_columns[0] = "unadmitted_header"
            for changes, issue in [({"csv_v1_columns": changed_columns}, "csv_header_contract_mismatch"),
                                   ({"csv_v1_columns": "not-a-list"}, "invalid_csv_format_contract"),
                                   ({"csv_v2_column_hash": True}, "invalid_csv_format_contract"),
                                   ({"csv_v2_schema_version": None}, "invalid_csv_format_contract"),
                                   ({"csv_v2_schema_version": "future"}, "unsupported_csv_schema"),
                                   ({"csv_v2_schema_version": "2.4.2"}, "csv_schema_version_mismatch")]:
                with self.subTest(changes=changes):
                    for path, contents in originals.items():
                        amended = []
                        for line in contents.splitlines(keepends=True):
                            record = json.loads(line)
                            if record == admission:
                                line = (json.dumps(dict(record, **changes)) + "\n").encode()
                            amended.append(line)
                        path.write_bytes(b"".join(amended))
                    result = validate_csv_persistence_trace(paths, data_roots=[tmp_dir])
                    self.assertIn(issue, result["issues"])
                    self.assertEqual(result["row_bytes_status"], "VERIFIED")
            for path, contents in originals.items():
                path.write_bytes(contents)
            result = validate_csv_persistence_trace(paths, data_roots=[tmp_dir])
            self.assertEqual(result["issues"], [])
            self.assertEqual(result["output_content_status"], "VERIFIED")
        for operational, hardening, schema in [(True, False, "2.4.2"), (True, True, "2.5.2")]:
            with self.subTest(schema=schema), self.create_temp_dir() as tmp_dir:
                service = self.create_service(tmp_dir, True, csv_v2_enabled=True)
                service.apply_config(csv_v2_operational_fields_enabled=operational,
                                     csv_v2_temperature_hardening_enabled=hardening)
                service.start()
                try:
                    self.assertEqual(service.enqueue_detailed(
                        self.create_data("2026-03-09T07:20:25.000", 30.0))["status"], "ACCEPTED")
                finally:
                    self.assertTrue(service.stop(timeout_sec=5))
                paths = sorted(tmp_dir.rglob("*.trace.jsonl"))
                records = [json.loads(line) for path in paths for line in path.read_bytes().splitlines()]
                self.assertEqual(next(record["csv_v2_schema_version"] for record in records
                                      if record.get("kind") == "csv_admission"), schema)
                result = validate_csv_persistence_trace(paths, data_roots=[tmp_dir])
                self.assertEqual(result["issues"], [])
                self.assertEqual(result["output_content_status"], "VERIFIED")

    def test_validator_rejects_wrong_admitted_destination(self) -> None:
        with self.create_temp_dir() as tmp_dir:
            before, after = tmp_dir / "before", tmp_dir / "after"
            service = self.create_service(before, True, csv_v1_enabled=True, csv_v2_enabled=True)
            service.start()
            try:
                first = service.enqueue_detailed(self.create_data("2026-03-09T07:20:25.000", 30.0))
                service.apply_config(log_path=after)
                second = service.enqueue_detailed(self.create_data("2026-03-09T07:20:26.000", 31.0))
                self.assertEqual([first["status"], second["status"]], ["ACCEPTED", "ACCEPTED"])
            finally:
                self.assertTrue(service.stop(timeout_sec=5))
            paths = sorted(tmp_dir.rglob("*.trace.jsonl"))
            self.assertGreater(len(paths), 1)
            self.assertEqual(validate_csv_persistence_trace(list(reversed(paths)), data_roots=[tmp_dir])["issues"], [])
            originals = {path: path.read_bytes() for path in paths}
            data_files = {path: path.read_bytes() for path in tmp_dir.rglob("*.csv")}
            for path, contents in originals.items():
                amended = []
                for line in contents.splitlines(keepends=True):
                    record = json.loads(line)
                    if record.get("kind") == "csv_admission" and record["producer_seq"] == first["producer_seq"]:
                        line = (json.dumps(dict(record, admitted_log_dir=str(after))) + "\n").encode()
                    amended.append(line)
                path.write_bytes(b"".join(amended))
            altered = {path: path.read_bytes() for path in paths}
            result = validate_csv_persistence_trace(list(reversed(paths)), data_roots=[tmp_dir])
            self.assertIn("csv_destination_contract_mismatch", result["issues"],
                          "a row outside its admitted destination was accepted")
            self.assertEqual(result["status"], "INCOMPLETE")
            self.assertEqual(result["row_bytes_status"], "VERIFIED")
            self.assertEqual(result["destination_status"], "INCOMPLETE")
            self.assertEqual({path: path.read_bytes() for path in paths}, altered)
            self.assertEqual({path: path.read_bytes() for path in data_files}, data_files)
            cases = [({"admitted_log_dir": None}, "invalid_csv_destination_contract"),
                     ({"admitted_log_dir": "relative"}, "invalid_csv_destination_contract"),
                     ({"admitted_log_dir": str(after), "fallback_log_dir": str(before)}, "csv_destination_contract_mismatch"),
                     ("missing", "missing_csv_admission_contract"),
                     ("duplicate", "ambiguous_csv_admission_contract")]
            for changes, issue in cases:
                with self.subTest(changes=changes):
                    for path, contents in originals.items():
                        amended = []
                        for line in contents.splitlines(keepends=True):
                            record = json.loads(line)
                            if record.get("kind") == "csv_admission" and record["producer_seq"] == first["producer_seq"]:
                                if changes == "missing":
                                    continue
                                if changes == "duplicate":
                                    amended.append(line)
                                else:
                                    line = (json.dumps(dict(record, **changes)) + "\n").encode()
                            amended.append(line)
                        path.write_bytes(b"".join(amended))
                    result = validate_csv_persistence_trace(list(reversed(paths)), data_roots=[tmp_dir])
                    self.assertIn(issue, result["issues"])
                    self.assertEqual(result["destination_status"], "INCOMPLETE")
                    self.assertEqual({path: path.read_bytes() for path in data_files}, data_files)
            for path, contents in originals.items():
                path.write_bytes(contents)
            result = validate_csv_persistence_trace(list(reversed(paths)), data_roots=[tmp_dir])
            self.assertEqual(result["issues"], [])
            self.assertEqual(result["checked_csv_rows"], 4)
            self.assertEqual(result["destination_status"], "VERIFIED")
            self.assertEqual(validate_csv_persistence_trace(paths)["destination_status"], "NOT_EVALUATED")

    def test_validator_rejects_overlapping_csv_row_locations(self) -> None:
        with self.create_temp_dir() as tmp_dir:
            service = self.create_service(tmp_dir, True, csv_v1_enabled=True, csv_v2_enabled=True)
            service.start()
            try:
                for _ in range(2):
                    self.assertEqual(service.enqueue_detailed(
                        self.create_data("2026-03-09T07:20:25.000", 30.0))["status"], "ACCEPTED")
            finally:
                self.assertTrue(service.stop(timeout_sec=5))
            paths = sorted(tmp_dir.rglob("*.trace.jsonl"))
            self.assertEqual(validate_csv_persistence_trace(paths, data_roots=[tmp_dir])["issues"], [])
            originals = {path: path.read_bytes() for path in paths}
            rows = [record for contents in originals.values() for line in contents.splitlines()
                    if (record := json.loads(line)).get("kind") == "csv_row_data" and record["sink_id"] == "csv_v1"]
            rows.sort(key=lambda row: row["producer_seq"])
            self.assertEqual(len(rows), 2)
            self.assertEqual(rows[0]["output_bytes_sha256"], rows[1]["output_bytes_sha256"])
            self.assertNotEqual(rows[0]["row_byte_offset"], rows[1]["row_byte_offset"])
            data_files = {path: path.read_bytes() for path in tmp_dir.glob("*.csv")}
            for path, contents in originals.items():
                amended = []
                for line in contents.splitlines(keepends=True):
                    record = json.loads(line)
                    if record == rows[1]:
                        line = (json.dumps(dict(record, row_byte_offset=rows[0]["row_byte_offset"])) + "\n").encode()
                    amended.append(line)
                path.write_bytes(b"".join(amended))
            amended_traces = {path: path.read_bytes() for path in paths}
            result = validate_csv_persistence_trace(paths, data_roots=[tmp_dir])
            self.assertIn("overlapping_csv_row_locations", result["issues"],
                          "one physical row was accepted for two admissions")
            self.assertEqual(result["row_bytes_status"], "VERIFIED")
            self.assertEqual(result["output_content_status"], "VERIFIED")
            self.assertEqual(result["status"], "INCOMPLETE")
            self.assertEqual({path: path.read_bytes() for path in paths}, amended_traces)
            self.assertEqual({path: path.read_bytes() for path in data_files}, data_files)
            self.assertIn("overlapping_csv_row_locations", validate_csv_persistence_trace(paths)["issues"])
            length = rows[0]["row_byte_length"]
            for shift, expected_overlap in [(1, True), (length - 1, True), (length, False)]:
                with self.subTest(shift=shift):
                    # Metadata-only inspection must not narrow file offsets to
                    # SQLite's signed 64-bit integer range or depend on paths'
                    # input order. Actual byte proof remains NOT_EVALUATED.
                    for path, contents in originals.items():
                        amended = []
                        for line in contents.splitlines(keepends=True):
                            record = json.loads(line)
                            if record in rows:
                                offset = 2**80 + (shift if record == rows[1] else 0)
                                line = (json.dumps(dict(record, row_byte_offset=offset)) + "\n").encode()
                            amended.append(line)
                        path.write_bytes(b"".join(amended))
                    result = validate_csv_persistence_trace(list(reversed(paths)))
                    self.assertEqual("overlapping_csv_row_locations" in result["issues"], expected_overlap)
                    self.assertEqual(result["row_bytes_status"], "NOT_EVALUATED")

    def test_validator_rejects_canonical_output_mismatch(self) -> None:
        with self.create_temp_dir() as tmp_dir:
            service = self.create_service(tmp_dir, True, csv_v1_enabled=True, csv_v2_enabled=True)
            service.start()
            try:
                data = self.create_data("2026-03-09T07:20:25.000", 30.0)
                data.Die_ID = '금형,"A"\n😀'
                self.assertEqual(service.enqueue_detailed(data)["status"], "ACCEPTED")
            finally:
                self.assertTrue(service.stop(timeout_sec=5))
            paths = sorted(tmp_dir.rglob("*.trace.jsonl"))
            self.assertEqual(validate_csv_persistence_trace(paths, data_roots=[tmp_dir])["issues"], [])
            originals = {path: path.read_bytes() for path in paths}
            data_files = {path: path.read_bytes() for path in tmp_dir.glob("*.csv")}
            for path, contents in originals.items():
                amended = []
                for line in contents.splitlines(keepends=True):
                    record = json.loads(line)
                    if record.get("kind") == "csv_row_data" and record["sink_id"] == "csv_v2":
                        line = (json.dumps(dict(record, output_payload_hash="0" * 64)) + "\n").encode()
                    amended.append(line)
                path.write_bytes(b"".join(amended))
            amended_traces = {path: path.read_bytes() for path in paths}
            result = validate_csv_persistence_trace(paths, data_roots=[tmp_dir])
            self.assertEqual(result["status"], "INCOMPLETE", "canonical output mismatch was not rejected")
            self.assertIn("csv_output_content_hash_mismatch", result["issues"])
            self.assertEqual(result["row_bytes_status"], "VERIFIED")
            self.assertEqual(result["output_content_status"], "INCOMPLETE")
            self.assertEqual({path: path.read_bytes() for path in paths}, amended_traces)
            self.assertEqual({path: path.read_bytes() for path in data_files}, data_files)
            records = (json.loads(line) for contents in originals.values() for line in contents.splitlines())
            row = next(record for record in records
                       if record.get("kind") == "csv_row_data" and record["sink_id"] == "csv_v2")

            def amend_receipt(changes):
                for path, contents in originals.items():
                    lines = []
                    for line in contents.splitlines(keepends=True):
                        record = json.loads(line)
                        if record == row:
                            line = (json.dumps(dict(record, **changes)) + "\n").encode()
                        lines.append(line)
                    path.write_bytes(b"".join(lines))

            for changes, issue in [({"output_contract_version": "future"}, "unsupported_csv_output_contract"),
                                   ({"output_payload_hash": None}, "invalid_csv_output_hash"),
                                   ({"output_payload_hash": "G" * 64}, "invalid_csv_output_hash")]:
                with self.subTest(changes=changes):
                    amend_receipt(changes)
                    result = validate_csv_persistence_trace(paths, data_roots=[tmp_dir])
                    self.assertIn(issue, result["issues"])
                    self.assertEqual(result["row_bytes_status"], "VERIFIED")
            amend_receipt({})
            csv_path = Path(row["file_path"])
            original = csv_path.read_bytes()
            offset, length = row["row_byte_offset"], row["row_byte_length"]
            changed_header = original[:offset].replace(b"sample_seq", b"sample_seQ", 1)
            self.assertNotEqual(changed_header, original[:offset])
            csv_path.write_bytes(changed_header + original[offset:])
            result = validate_csv_persistence_trace(paths, data_roots=[tmp_dir])
            self.assertIn("csv_output_content_hash_mismatch", result["issues"])
            self.assertEqual(result["row_bytes_status"], "VERIFIED")
            actual_row = original[offset:offset + length]
            previous_field_limit = csv.field_size_limit()
            for bad_row in (actual_row * 2, b"\xff\r\n", b'"unterminated\r\n', b"single-column\r\n"):
                with self.subTest(row=bad_row[:20]):
                    csv_path.write_bytes(original[:offset] + bad_row + original[offset + length:])
                    amend_receipt({"row_byte_length": len(bad_row),
                                   "output_bytes_sha256": hashlib.sha256(bad_row).hexdigest()})
                    result = validate_csv_persistence_trace(paths, data_roots=[tmp_dir])
                    self.assertIn("invalid_csv_output_record", result["issues"])
                    self.assertEqual(result["row_bytes_status"], "VERIFIED")
                    self.assertEqual(csv.field_size_limit(), previous_field_limit)
            csv_path.write_bytes(original)
            amend_receipt({})
            result = validate_csv_persistence_trace(paths, data_roots=[tmp_dir])
            self.assertEqual(result["issues"], [])
            self.assertEqual(result["output_content_status"], "VERIFIED")
            self.assertEqual(result["data_integrity_status"], "NOT_EVALUATED")
            self.assertEqual(validate_csv_persistence_trace(paths)["output_content_status"], "NOT_EVALUATED")

    def test_validator_reads_large_csv_rows_in_bounded_chunks(self) -> None:
        previous_field_limit = csv.field_size_limit()
        with self.create_temp_dir() as tmp_dir:
            service = self.create_service(tmp_dir, True, csv_v1_enabled=True, csv_v2_enabled=True)
            service.start()
            try:
                data = self.create_data("2026-03-09T07:20:25.000", 30.0)
                data.Die_ID = "x" * (1024**2 + 1024)
                self.assertEqual(service.enqueue_detailed(data)["status"], "ACCEPTED")
            finally:
                closed = service.stop(timeout_sec=10)
                state = service.get_runtime_state()
                self.assertTrue(closed, {key: state.get(key) for key in ("last_processing_failure_reason",
                                    "last_csv_write_failure_reason", "persistence_trace", "csv_manual_recovery_required")})
            self.assertEqual(csv.field_size_limit(), previous_field_limit)
            paths = sorted(tmp_dir.rglob("*.trace.jsonl"))
            original_open = Path.open
            read_sizes = []

            class BoundedReader:
                def __init__(self, handle):
                    self.handle = handle

                def __getattr__(self, name):
                    return getattr(self.handle, name)

                def __enter__(self):
                    return self

                def __exit__(self, *args):
                    return self.handle.__exit__(*args)

                def read(self, count=-1):
                    read_sizes.append(count)
                    if not 0 < count <= 4096:
                        raise AssertionError("validator requested an unbounded CSV read")
                    return self.handle.read(count)

            def open_file(path, mode="r", *args, **kwargs):
                handle = original_open(path, mode, *args, **kwargs)
                return BoundedReader(handle) if mode == "rb" and path.suffix == ".csv" else handle

            with patch.object(Path, "open", open_file):
                result = validate_csv_persistence_trace(paths, data_roots=[tmp_dir])
            self.assertEqual(result["issues"], [])
            self.assertEqual(result["row_bytes_status"], "VERIFIED")
            self.assertEqual(result["checked_csv_rows"], 2)
            self.assertGreater(len(read_sizes), 512)
            # Offline closeout must scan the same admitted row, not rely on
            # the live writer's last-sequence cache. The parser limit is local
            # in duration even when the underlying file cannot be opened.
            records = (json.loads(line) for path in paths for line in path.read_bytes().splitlines())
            csv_path = Path(next(record["file_path"] for record in records
                                 if record.get("kind") == "csv_row_data" and record["sink_id"] == "csv_v2"))
            service._v2_persisted_sample_seq_by_path.clear()
            service._v2_persisted_at_by_path.clear()
            metadata_path = service.refresh_spot_observation_fact_manifest_for_csv(csv_path)
            self.assertIsNotNone(metadata_path)
            metadata = json.loads(metadata_path.read_text(encoding="utf-8"))
            self.assertEqual(metadata["csv_closeout"]["final_persisted_sample_seq"], 1)
            self.assertEqual(csv.field_size_limit(), previous_field_limit)
            csv_path.unlink()
            self.assertIsNone(service.refresh_spot_observation_fact_manifest_for_csv(csv_path))
            self.assertEqual(csv.field_size_limit(), previous_field_limit)

    def test_validator_detects_changed_csv_row_bytes(self) -> None:
        with self.create_temp_dir() as tmp_dir:
            service = self.create_service(tmp_dir, True, csv_v1_enabled=True, csv_v2_enabled=True)
            service.start()
            try:
                data = self.create_data("2026-03-09T07:20:25.000", 30.0)
                data.Die_ID = '금형,"A"\n😀'
                service.enqueue_detailed(data)
            finally:
                self.assertTrue(service.stop(timeout_sec=5))
            paths = sorted(tmp_dir.rglob("*.trace.jsonl"))
            self.assertEqual(validate_csv_persistence_trace(paths, data_roots=[tmp_dir])["issues"], [])
            traces = {path: path.read_bytes() for path in paths}
            records = [json.loads(line) for contents in traces.values() for line in contents.splitlines()]
            row = next(record for record in records if record.get("kind") == "csv_row_data")
            csv_path = Path(row["file_path"])
            original = csv_path.read_bytes()
            offset = row["row_byte_offset"]
            changed = original[:offset] + b"9" + original[offset + 1:]
            self.assertNotEqual(changed, original)
            csv_path.write_bytes(changed)
            result = validate_csv_persistence_trace(paths, data_roots=[tmp_dir])
            self.assertEqual(result["status"], "INCOMPLETE", "changed CSV row bytes were not rejected")
            self.assertIn("csv_row_bytes_mismatch", result["issues"])
            self.assertEqual(csv_path.read_bytes(), changed)
            self.assertEqual({path: path.read_bytes() for path in paths}, traces)
            self.assertEqual(result["row_bytes_status"], "INCOMPLETE")
            self.assertEqual(validate_csv_persistence_trace(paths)["row_bytes_status"], "NOT_EVALUATED")
            csv_path.write_bytes(original)
            for changes, issue in [({"row_byte_offset": -1}, "invalid_csv_row_location"),
                                   ({"row_byte_length": 64 * 1024**2 + 1}, "invalid_csv_row_location"),
                                   ({"row_byte_offset": len(original)}, "csv_row_truncated"),
                                   ({"file_id": row["file_id"] + 1}, "csv_file_identity_mismatch"),
                                   ({"file_path": "relative.csv"}, "csv_path_outside_allowed_roots")]:
                with self.subTest(changes=changes):
                    for path, contents in traces.items():
                        amended = []
                        for line in contents.splitlines(keepends=True):
                            record = json.loads(line)
                            if record == row:
                                line = (json.dumps(dict(record, **changes)) + "\n").encode()
                            amended.append(line)
                        path.write_bytes(b"".join(amended))
                    result = validate_csv_persistence_trace(paths, data_roots=[tmp_dir])
                    self.assertIn(issue, result["issues"])
                    self.assertEqual(csv_path.read_bytes(), original)
            for path, contents in traces.items():
                path.write_bytes(contents)
            with self.create_temp_dir() as outside:
                result = validate_csv_persistence_trace(paths, data_roots=[outside])
                self.assertIn("csv_path_outside_allowed_roots", result["issues"])
            csv_path.write_bytes(original[:-1])
            self.assertIn("csv_row_truncated", validate_csv_persistence_trace(paths, data_roots=[tmp_dir])["issues"])
            csv_path.write_bytes(original)
            original_open = Path.open

            class ChangingReader:
                def __init__(self, handle):
                    self.handle = handle

                def __getattr__(self, name):
                    return getattr(self.handle, name)

                def __enter__(self):
                    return self

                def __exit__(self, *args):
                    return self.handle.__exit__(*args)

                def read(self, count=-1):
                    value = self.handle.read(count)
                    with original_open(csv_path, "ab") as other:
                        other.write(b"\n")
                    return value

            def open_changing_file(path, mode="r", *args, **kwargs):
                handle = original_open(path, mode, *args, **kwargs)
                return ChangingReader(handle) if mode == "rb" and path == csv_path else handle

            with patch.object(Path, "open", open_changing_file):
                result = validate_csv_persistence_trace(paths, data_roots=[tmp_dir])
            self.assertIn("csv_file_changed_during_validation", result["issues"])

    def test_validator_rejects_terminal_sink_count_mismatch(self) -> None:
        with self.create_temp_dir() as tmp_dir:
            service = self.create_service(tmp_dir, True, csv_v1_enabled=True, csv_v2_enabled=True)
            service.start()
            try:
                service.enqueue_detailed(self.create_data("2026-03-09T07:20:25.000", 30.0))
            finally:
                self.assertTrue(service.stop(timeout_sec=5))
            paths = sorted(tmp_dir.rglob("*.trace.jsonl"))
            self.assertEqual(validate_csv_persistence_trace(paths)["issues"], [])
            original = {path: path.read_bytes() for path in paths}
            changed = 0
            for path in paths:
                records = [json.loads(line) for line in path.read_text(encoding="utf-8").splitlines()]
                for record in records:
                    if record.get("kind") == "admission_summary":
                        totals = record["required_sink_outcomes"]
                        totals["fully_committed_event_count"] -= 1
                        totals["outstanding_event_count"] += 1
                        totals["sinks"]["csv_v2"]["committed_count"] -= 1
                        totals["sinks"]["csv_v2"]["outstanding_count"] += 1
                        self.assertTrue(totals["counts_reconciled"])
                        changed += 1
                path.write_text("".join(json.dumps(record) + "\n" for record in records), encoding="utf-8", newline="")
            self.assertEqual(changed, 1)
            before = {path: path.read_bytes() for path in paths}
            result = validate_csv_persistence_trace(paths)
            self.assertEqual(result["status"], "INCOMPLETE", "terminal sink counts were not reconciled")
            self.assertIn("terminal_output_counts_mismatch", result["issues"])
            self.assertEqual({path: path.read_bytes() for path in paths}, before)
            for changes, issue in [({"fully_committed_event_count": True}, "invalid_terminal_output_counts"),
                                   ({"failed_event_count": -1}, "invalid_terminal_output_counts"),
                                   ({"sinks": {}}, "invalid_terminal_output_counts"),
                                   ({"coverage": "unknown"}, "missing_or_unsupported_terminal_output_summary"),
                                   ({"counts_reconciled": False}, "terminal_output_counts_mismatch")]:
                with self.subTest(changes=changes):
                    for path, contents in original.items():
                        records = [json.loads(line) for line in contents.splitlines()]
                        for record in records:
                            if record.get("kind") == "admission_summary":
                                record["required_sink_outcomes"].update(changes)
                        path.write_bytes(b"".join((json.dumps(record) + "\n").encode() for record in records))
                    result = validate_csv_persistence_trace(paths)
                    self.assertEqual(result["status"], "INCOMPLETE")
                    self.assertIn(issue, result["issues"])

    def test_validator_requires_each_admitted_sink_result(self) -> None:
        with self.create_temp_dir() as tmp_dir:
            service = self.create_service(tmp_dir, True, csv_v1_enabled=True, csv_v2_enabled=True)
            service.start()
            try:
                self.assertEqual(service.enqueue_detailed(self.create_data("2026-03-09T07:20:25.000", 30.0))["status"],
                                 "ACCEPTED")
            finally:
                self.assertTrue(service.stop(timeout_sec=5))
            paths = sorted(tmp_dir.rglob("*.trace.jsonl"))
            self.assertEqual(validate_csv_persistence_trace(paths)["issues"], [])
            original = {path: path.read_bytes() for path in paths}
            removed = 0
            for path in paths:
                retained = []
                for line in path.read_bytes().splitlines(keepends=True):
                    record = json.loads(line)
                    if record.get("kind") == "csv_row_data" and record["sink_id"] == "csv_v2":
                        removed += 1
                    else:
                        retained.append(line)
                path.write_bytes(b"".join(retained))
            self.assertEqual(removed, 1)
            before = {path: path.read_bytes() for path in paths}
            result = validate_csv_persistence_trace(paths)
            self.assertEqual(result["status"], "INCOMPLETE", "missing required sink evidence was not rejected")
            self.assertIn("missing_required_sink_evidence", result["issues"])
            self.assertEqual({path: path.read_bytes() for path in paths}, before)
            for changes, issue in [({"source_payload_hash": "f" * 64}, "sink_evidence_contract_mismatch"),
                                   ({"config_generation": 999}, "sink_evidence_contract_mismatch"),
                                   ({"producer_seq": 999}, "unadmitted_sink_evidence"),
                                   ({"record_version": True}, "unsupported_csv_row_evidence")]:
                with self.subTest(changes=changes):
                    for path, contents in original.items():
                        lines = []
                        for line in contents.splitlines(keepends=True):
                            record = json.loads(line)
                            if record.get("kind") == "csv_row_data" and record["sink_id"] == "csv_v2":
                                line = (json.dumps(dict(record, **changes)) + "\n").encode()
                            lines.append(line)
                        path.write_bytes(b"".join(lines))
                    result = validate_csv_persistence_trace(paths)
                    self.assertEqual(result["status"], "INCOMPLETE")
                    self.assertIn(issue, result["issues"])
            for path, contents in original.items():
                path.write_bytes(contents)
            records = [json.loads(line) for path in paths for line in path.read_bytes().splitlines()]
            admission = next(record for record in records if record.get("kind") == "csv_admission")
            failure = dict(admission, kind="csv_processing_failure", contract_version="CSV_PROCESSING_FAILURE_V1",
                           sink_id="csv_v2", status="FAILED", reason="fixture_decode_failure")
            for path, contents in original.items():
                path.write_bytes(b"".join((json.dumps(failure) + "\n").encode()
                                          if json.loads(line).get("kind") == "csv_row_data"
                                          and json.loads(line).get("sink_id") == "csv_v2" else line
                                          for line in contents.splitlines(keepends=True)))
            result = validate_csv_persistence_trace(paths)
            self.assertIn("recorded_csv_processing_failure", result["issues"])
            self.assertNotIn("missing_required_sink_evidence", result["issues"])
            for path, contents in original.items():
                path.write_bytes(contents)
            row = next(record for record in records if record.get("kind") == "csv_row_data")
            with paths[-1].open("ab") as handle:
                handle.write((json.dumps(row) + "\n").encode())
            self.assertIn("multiple_sink_outcomes", validate_csv_persistence_trace(paths)["issues"])

    def test_validator_rejects_missing_admission_identity(self) -> None:
        with self.create_temp_dir() as tmp_dir:
            service = self.create_service(tmp_dir, True)
            service.start()
            try:
                receipts = [service.enqueue_detailed(self.create_data(f"2026-03-09T07:20:2{i}.000", 30.0 + i))
                            for i in range(3)]
                self.assertTrue(all(receipt["status"] == "ACCEPTED" for receipt in receipts))
            finally:
                self.assertTrue(service.stop(timeout_sec=5))
            paths = sorted(tmp_dir.rglob("*.trace.jsonl"))
            self.assertEqual(validate_csv_persistence_trace(paths)["issues"], [])
            removed = 0
            for path in paths:
                retained = []
                for line in path.read_bytes().splitlines(keepends=True):
                    record = json.loads(line)
                    if record.get("kind") == "csv_admission" and record["producer_seq"] == receipts[1]["producer_seq"]:
                        removed += 1
                    else:
                        retained.append(line)
                path.write_bytes(b"".join(retained))
            self.assertEqual(removed, 1)
            before = {path: path.read_bytes() for path in paths}
            result = validate_csv_persistence_trace(paths)
            self.assertEqual(result["status"], "INCOMPLETE", "missing admission identity was not rejected")
            self.assertIn("admission_identity_totals_mismatch", result["issues"])
            self.assertIn("missing_admission_identities", result["issues"])
            self.assertEqual({path: path.read_bytes() for path in paths}, before)

    def test_persistence_validation_requires_producer_boundaries(self) -> None:
        with self.create_temp_dir() as tmp_dir:
            service = self.create_service(tmp_dir, True)
            service.start()
            try:
                service.enqueue_detailed(self.create_data("2026-03-09T07:20:25.000", 30.0))
            finally:
                self.assertTrue(service.stop(timeout_sec=5))
            paths = sorted(tmp_dir.rglob("*.trace.jsonl"))
            self.assertTrue(paths)
            original = {path: path.read_bytes() for path in paths}
            self.assertEqual(validate_csv_persistence_trace(paths)["issues"], [])
            removed = 0
            for path, contents in original.items():
                kept = []
                for line in contents.splitlines(keepends=True):
                    if json.loads(line).get("kind") == "producer_start":
                        removed += 1
                    else:
                        kept.append(line)
                path.write_bytes(b"".join(kept))
            self.assertEqual(removed, 1)
            before = {path: path.read_bytes() for path in paths}
            result = validate_csv_persistence_trace(paths)
            self.assertEqual(result["status"], "INCOMPLETE", "missing producer boundary was not rejected")
            self.assertIn("missing_producer_start", result["issues"])
            self.assertEqual(result["data_integrity_status"], "NOT_EVALUATED")
            self.assertEqual({path: path.read_bytes() for path in paths}, before)

    def test_persistence_validation_rejects_inconsistent_admission_totals(self) -> None:
        with self.create_temp_dir() as tmp_dir:
            service = self.create_service(tmp_dir, True)
            service.start()
            try:
                service.enqueue_detailed(self.create_data("2026-03-09T07:20:25.000", 30.0))
            finally:
                self.assertTrue(service.stop(timeout_sec=5))
            paths = sorted(tmp_dir.rglob("*.trace.jsonl"))
            changed = 0
            for path in paths:
                records = [json.loads(line) for line in path.read_text(encoding="utf-8").splitlines()]
                for record in records:
                    if record.get("kind") == "admission_summary":
                        record["accepted_count"] += 1
                        changed += 1
                path.write_text("".join(json.dumps(record) + "\n" for record in records), encoding="utf-8", newline="")
            self.assertEqual(changed, 1)
            result = validate_csv_persistence_trace(paths)
            self.assertEqual(result["status"], "INCOMPLETE", "inconsistent admission totals were not rejected")
            self.assertIn("admission_totals_mismatch", result["issues"])
            self.assertEqual(result["data_integrity_status"], "NOT_EVALUATED")

    def test_persistence_validation_rejects_missing_terminal_summary(self) -> None:
        with self.create_temp_dir() as tmp_dir:
            service = self.create_service(tmp_dir, True)
            service.start()
            try:
                receipt = service.enqueue_detailed(self.create_data("2026-03-09T07:20:25.000", 30.0))
                self.assertEqual(receipt["status"], "ACCEPTED")
            finally:
                self.assertTrue(service.stop(timeout_sec=5))
            paths = sorted(tmp_dir.rglob("*.trace.jsonl"))
            self.assertTrue(paths)
            removed = 0
            for path in paths:
                retained = []
                for line in path.read_bytes().splitlines(keepends=True):
                    if json.loads(line).get("kind") == "admission_summary":
                        removed += 1
                    else:
                        retained.append(line)
                path.write_bytes(b"".join(retained))
            self.assertEqual(removed, 1)
            before = {path: path.read_bytes() for path in paths}
            result = validate_csv_persistence_trace(paths)
            self.assertEqual(result["status"], "INCOMPLETE", "missing terminal evidence was not classified incomplete")
            self.assertIn("missing_admission_summary", result["issues"])
            self.assertEqual(result["data_integrity_status"], "NOT_EVALUATED")
            self.assertEqual({path: path.read_bytes() for path in paths}, before)

    VALID_GIT_COMMIT = "1234567890abcdef1234567890abcdef12345678"

    def test_pretty_json_preflight_matches_rendered_sizes(self) -> None:
        from backend.FacilityData.persistence_payload import PayloadBudgetExceeded, prepare_json_payload

        shared = "온도🙂\n\t\\\"" * 500
        values = [None, True, 0, -1234, 1.25, float("nan"), float("inf"),
                  "", [], {}, {False: None, 12: True},
                  {"left": shared, "right": shared},
                  {"nested": [{"ascii": "x", "accent": "é"}, [], {"wide": shared}],
                   "controls": "".join(chr(code) for code in range(32))}]
        for indent in (None, 0, 2, 4):
            for index, value in enumerate(values):
                with self.subTest(indent=indent, case=index):
                    prepared, size, characters, width = prepare_json_payload(
                        value, 64 * 1024**2, indent=indent, allow_nan=True)
                    rendered = json.dumps(prepared, ensure_ascii=False, indent=indent)
                    self.assertEqual(rendered, json.dumps(value, ensure_ascii=False, indent=indent))
                    self.assertEqual(size, len(rendered.encode("utf-8")))
                    self.assertEqual(characters, len(rendered))
                    self.assertIn(width, (1, 2, 4))
                    limit = size + characters * width
                    self.assertEqual(prepare_json_payload(
                        value, limit, indent=indent, allow_nan=True)[1:], (size, characters, width))
                    with self.assertRaises(PayloadBudgetExceeded):
                        prepare_json_payload(value, limit - 1, indent=indent, allow_nan=True)
                    if isinstance(value, dict) and "left" in value:
                        self.assertIs(prepared["left"], shared)
                        self.assertIs(prepared["right"], shared)
                        self.assertIsNot(prepared, value)
        with self.assertRaises(ValueError):
            prepare_json_payload(float("nan"), 1024)
        with self.assertRaises(ValueError):
            prepare_json_payload({}, 1024, indent=-1)

    def test_pretty_json_preflight_matches_lean_vectors(self) -> None:
        from backend.FacilityData.persistence_payload import prepare_json_payload

        # Fixed outputs of lean/Model/MetadataJsonPadding.lean's emitVector.
        # Python int and Lean Nat are unbounded; huge padding is counted only.
        vectors = [
            (0, 0, 0, 0), (0, 0, 1, 2), (0, 0, 3, 2),
            (0, 1, 0, 0), (0, 1, 1, 2), (0, 1, 3, 2),
            (0, 3, 0, 0), (0, 3, 1, 2), (0, 3, 3, 2),
            (2, 0, 0, 0), (2, 0, 1, 4), (2, 0, 3, 8),
            (2, 1, 0, 0), (2, 1, 1, 8), (2, 1, 3, 16),
            (2, 3, 0, 0), (2, 3, 1, 16), (2, 3, 3, 32),
            (4, 0, 0, 0), (4, 0, 1, 6), (4, 0, 3, 14),
            (4, 1, 0, 0), (4, 1, 1, 14), (4, 1, 3, 30),
            (4, 3, 0, 0), (4, 3, 1, 30), (4, 3, 3, 62),
            (None, 0, 0, 0), (None, 0, 1, 0), (None, 0, 3, 0),
            (None, 1, 0, 0), (None, 1, 1, 0), (None, 1, 3, 0),
            (None, 3, 0, 0), (None, 3, 1, 0), (None, 3, 3, 0),
            (8, 1000, 1000, 8016002), (4096, 0, 1, 4098),
            (4096, 3, 5, 94210), (1048576, 1048576, 3, 4398049656834),
            (2, 0, 4096, 8194),
        ]
        for indent, depth, count, padding in vectors:
            for value in (list(range(count)), {f"k{i}": i for i in range(count)}):
                with self.subTest(indent=indent, depth=depth, count=count, kind=type(value).__name__):
                    baseline = json.dumps(value, ensure_ascii=False)
                    _, size, characters, _ = prepare_json_payload(
                        value, 2**64, indent=indent, _depth=depth)
                    self.assertEqual((size, characters),
                                     (len(baseline.encode("utf-8")) + padding, len(baseline) + padding),
                                     "Lean padding vector mismatch")

    def test_initial_sidecar_reserves_before_json_render(self) -> None:
        with self.create_temp_dir() as tmp_dir:
            service = self.create_service(tmp_dir, True, csv_v1_enabled=False, csv_v2_enabled=True)
            service.apply_config(csv_v2_sidecar_enabled=True)
            csv_path = tmp_dir / "budget.csv"
            csv_path.write_text("Time,Spot\n", encoding="utf-8")
            original_csv = csv_path.read_bytes()
            original_dumps, rendered = json.dumps, []

            def observe_render(value, *args, **kwargs):
                if isinstance(value, dict) and "schema_metadata" in value:
                    rendered.append(service.get_runtime_state()["pending_payload_bytes"])
                return original_dumps(value, *args, **kwargs)

            limit = service.get_runtime_state()["pending_payload_byte_limit"]
            with service._reserve_csv_output(limit), patch.object(json, "dumps", observe_render):
                service._write_v2_sidecar(csv_path)
                self.assertEqual(rendered, [], "metadata JSON rendered before workspace was reserved")
                state = service.get_runtime_state()
                pending, = state["csv_sidecar_pending"]
                self.assertEqual(pending["last_error"], "CSVOutputBudgetExceeded")
                self.assertTrue(pending["manual_recovery_required"])
                self.assertEqual(state["pending_payload_bytes"], limit)
            self.assertEqual(service.get_runtime_state()["pending_payload_bytes"], 0)
            self.assertFalse(csv_path.with_suffix(".metadata.json").exists())
            self.assertEqual(csv_path.read_bytes(), original_csv)

            available = tmp_dir / "available.csv"
            available.write_bytes(original_csv)
            with patch.object(json, "dumps", observe_render):
                service._write_v2_sidecar(available)
            self.assertEqual(len(rendered), 1)
            self.assertGreater(rendered[0], 0)
            metadata = json.loads(available.with_suffix(".metadata.json").read_bytes())
            self.assertEqual(metadata["schema_metadata"]["logger_service_instance_id"],
                             service.logger_service_instance_id)
            self.assertEqual(available.read_bytes(), original_csv)
            self.assertEqual(service.get_runtime_state()["pending_payload_bytes"], 0)
            self.assertEqual(service.get_runtime_state()["csv_sidecar_write_failure_count"], 1)

    def test_initial_sidecar_budget_failure_preserves_admission_and_blocks_completion(self) -> None:
        for change_generation in (False, True):
            with self.subTest(change_generation=change_generation), self.create_temp_dir() as tmp_dir:
                service = self.create_service(tmp_dir, True, csv_v1_enabled=False, csv_v2_enabled=True)
                service.apply_config(csv_v2_sidecar_enabled=True)
                failed, resume, idle_checked = threading.Event(), threading.Event(), threading.Event()
                original_dumps, original_warning = json.dumps, service.logger.warning
                original_exists = Path.exists
                original_retry = service._retry_csv_sidecar_if_due
                attempts, pressure = [], []
                reservations = ExitStack()
                pressure_applied = threading.Event()

                def render_metadata(value, *args, **kwargs):
                    content = original_dumps(value, *args, **kwargs)
                    if isinstance(value, dict) and "schema_metadata" in value:
                        attempts.append(content)
                    return content

                def metadata_exists(path):
                    if (path.parent == tmp_dir and path.name.endswith(".metadata.json")
                            and not pressure_applied.is_set()):
                        # Fill the actual shared budget before JSON preflight.
                        # Rendering is now protected by the reservation itself.
                        state = service.get_runtime_state()
                        held = state["pending_payload_byte_limit"] - state["pending_payload_bytes"]
                        reservations.enter_context(service._reserve_csv_output(held))
                        pressure.append(bytearray(held))
                        pressure_applied.set()
                    return original_exists(path)

                def record_warning(message, *args, **kwargs):
                    original_warning(message, *args, **kwargs)
                    if message == "Failed to write CSV v2 sidecar metadata: %s":
                        failed.set()
                        resume.wait(8)

                def retry_sidecar():
                    original_retry()
                    if resume.is_set():
                        idle_checked.set()

                with patch.object(json, "dumps", render_metadata), \
                        patch.object(Path, "exists", metadata_exists), \
                        patch.object(service.logger, "warning", record_warning), \
                        patch.object(service, "_retry_csv_sidecar_if_due", retry_sidecar):
                    service.start()
                    try:
                        admission = service.enqueue_detailed(self.create_data("2026-03-09T07:20:25.000", 30.0))
                        self.assertEqual(admission["status"], "ACCEPTED")
                        self.assertTrue(failed.wait(8), "The real initial sidecar reservation did not fail")
                        self.assertTrue(pressure_applied.is_set())
                        blocked = service.get_runtime_state()
                        pending, = blocked["csv_sidecar_pending"]
                        generation = pending["config_generation"]
                        self.assertEqual(generation, blocked["csv_config_generation"])
                        self.assertEqual(pending["last_error"], "CSVOutputBudgetExceeded")
                        self.assertTrue(pending["manual_recovery_required"])
                        self.assertEqual(blocked["pending_payload_bytes"], blocked["pending_payload_byte_limit"])
                        self.assertFalse(service._csv_sidecar_recovery,
                                         "An unreserved initial payload must not be retained for retry")
                        self.assertEqual(StoragePressureController().evaluate(
                            service.get_storage_pressure_samples(), now_monotonic=time.monotonic()
                        ).current_storage_availability, "blocked")
                        csv_path, = tmp_dir.glob("Factory_Integrated_Log*.csv")
                        metadata = csv_path.with_suffix(".metadata.json")
                        self.assertFalse(metadata.exists())
                        pressure.clear()
                        reservations.close()
                        if change_generation:
                            service.apply_config(log_path=tmp_dir / "later-config", csv_v2_sidecar_enabled=False)
                        resume.set()
                        self.assertTrue(idle_checked.wait(6), "The owner did not resume its real idle check")
                        deadline = time.monotonic() + 6
                        while time.monotonic() < deadline:
                            state = service.get_runtime_state()
                            if state["pending_event_count"] == 0 and state["pending_payload_bytes"] == 0:
                                break
                            time.sleep(.01)
                        self.assertEqual(state["pending_event_count"], 0, "Original admitted CSV row did not finish")
                        self.assertEqual(state["pending_payload_bytes"], 0)
                        self.assertEqual(state["csv_sidecar_pending"][0]["config_generation"], generation)
                        self.assertTrue(state["csv_sidecar_pending"][0]["manual_recovery_required"])
                        self.assertEqual(state["csv_sidecar_pending"][0]["enabled"], not change_generation)
                        self.assertFalse(metadata.exists(), "Memory recovery fabricated original metadata")
                        self.assertEqual(attempts, [], "Budget denial must precede JSON rendering")
                        self.assertFalse(service.stop(timeout_sec=5), "Missing required metadata became clean shutdown")
                    finally:
                        pressure.clear()
                        reservations.close()
                        resume.set()
                        if service.running:
                            service.stop(timeout_sec=5)
                self.assertIsNone(service.thread)
                self.assertFalse(metadata.exists())
                self.assertFalse(list((tmp_dir / "later-config").glob("*.metadata.json")))
                original_csv = csv_path.read_bytes()
                with csv_path.open(encoding="utf-8-sig", newline="") as handle:
                    self.assertEqual([float(row["MainPress"]) for row in csv.DictReader(handle)], [30.0])
                paths = sorted(tmp_dir.rglob("*.trace.jsonl"))
                records = [json.loads(line) for path in paths
                           for line in path.read_text(encoding="utf-8").splitlines()[1:]]
                admitted, = [record for record in records if record["kind"] == "csv_admission"]
                written, = [record for record in records if record["kind"] == "csv_row_data"]
                for record in (admitted, written):
                    self.assertEqual(record["producer_seq"], admission["producer_seq"])
                    self.assertEqual(record["source_payload_hash"], admission["source_payload_hash"])
                    self.assertEqual(record["config_generation"], generation)
                summary, = [record for record in records if record["kind"] == "admission_summary"]
                self.assertFalse(summary["runtime_closeout"]["data_closeout_succeeded"])
                self.assertTrue(summary["runtime_closeout"]["runtime_write_failure_observed"])
                result = validate_csv_persistence_trace(paths, data_roots=[tmp_dir])
                self.assertIn("csv_metadata_missing", result["issues"])
                self.assertEqual(result["metadata_bytes_status"], "INCOMPLETE")
                self.assertEqual(result["csv_integrity_status"], "INCOMPLETE")
                self.assertEqual(result["runtime_closeout_status"], "INCOMPLETE")
                with self.assertRaisesRegex(RuntimeError, "CSV metadata remains unresolved"):
                    service.start()
                self.assertEqual(csv_path.read_bytes(), original_csv)
                self.assertGreaterEqual(service.get_runtime_state()["csv_sidecar_write_failure_count"],
                                        blocked["csv_sidecar_write_failure_count"])

    def test_sidecar_retry_cap_and_stop_preserve_original_failure(self) -> None:
        from backend.FacilityData.persistence_trace import PersistenceTraceWriter

        for operation in ("initial", "periodic", "update"):
            with self.subTest(operation=operation), self.create_temp_dir() as tmp_dir:
                clock = [100.0]
                blocked, checked = threading.Event(), threading.Event()
                attempts = []
                original_open = Path.open

                def open_metadata(path, mode="r", *args, **kwargs):
                    if (blocked.is_set() and path.parent == tmp_dir and path.name.endswith(".metadata.json")
                            and mode == ("x" if operation == "initial" else "rb")):
                        attempts.append((clock[0], threading.get_ident()))
                        raise PermissionError("injected persistent sidecar access denial")
                    return original_open(path, mode, *args, **kwargs)

                # The real trace writer's default clock was bound at import;
                # give both owners the same controlled scheduling clock.
                with patch("backend.FacilityData.repository.time.monotonic", side_effect=lambda: clock[0]), \
                        patch("backend.FacilityData.repository.create_persistence_trace_writer",
                              side_effect=lambda *a, stream, application_scope, **kw:
                              PersistenceTraceWriter(*a, clock=lambda: clock[0], **kw)), \
                        patch.object(Path, "open", open_metadata):
                    service = self.create_service(tmp_dir, True, csv_v1_enabled=False, csv_v2_enabled=True)
                    service.apply_config(csv_v2_sidecar_enabled=True)
                    retry = service._retry_csv_sidecar_if_due

                    def observe_retry():
                        with service._csv_sidecar_update_lock:
                            retry()
                            checked.set()

                    def wait_for(predicate, message):
                        deadline = time.perf_counter() + 5
                        while time.perf_counter() < deadline:
                            with service._csv_sidecar_update_lock:
                                if predicate():
                                    return
                            time.sleep(.01)
                        self.fail(message)

                    if operation == "initial":
                        blocked.set()
                    with patch.object(service, "_retry_csv_sidecar_if_due", observe_retry):
                        service.start()
                        try:
                            admitted = service.enqueue_detailed(self.create_data("2026-03-09T07:20:25.000", 30.0))
                            self.assertEqual(admitted["status"], "ACCEPTED")
                            wait_for(lambda: bool(service._csv_sidecar_recovery if operation == "initial"
                                                  else service._csv_sidecar_receipts), "Initial metadata was not handled")
                            csv_path, = tmp_dir.glob("Factory_Integrated_Log*.csv")
                            metadata = csv_path.with_suffix(".metadata.json")
                            if operation != "initial":
                                clock[0] = 101.0
                                wait_for(lambda: service.get_runtime_state()["last_write_at"] is not None,
                                         "Initial CSV bytes did not flush")
                                # The next owner flush also reconciles the real
                                # trace receipt emitted by the data flush.
                                clock[0] = 102.0
                                wait_for(lambda: service.get_runtime_state()["pending_event_count"] == 0,
                                         "Initial CSV row did not flush")
                                with service._csv_sidecar_update_lock:
                                    blocked.set()
                                    if operation == "update":
                                        self.assertIsNone(service._suppress_spot_observation_fact_manifest_for_csv(
                                            csv_path, reason="retry-cap-update", writes_drained=False))
                            with service._csv_sidecar_update_lock:
                                owners = (service._csv_sidecar_recovery if operation == "initial"
                                          else service._csv_sidecar_receipts)
                                key, = owners
                                bound = owners[key]
                            for expected_delay in (2.0, 4.0, 8.0, 16.0, 30.0, 30.0):
                                with service._csv_sidecar_update_lock:
                                    due = (bound.next_retry_at if operation == "initial" else bound.next_check_at)
                                    before = list(attempts)
                                    clock[0] = due - .01
                                    checked.clear()
                                self.assertTrue(checked.wait(3), "CSV owner did not check the early deadline")
                                self.assertEqual(attempts, before, "Retry ran before its own deadline")
                                clock[0] = due
                                wait_for(lambda: bound.retry_delay == expected_delay
                                         and (bound.next_retry_at if operation == "initial" else bound.next_check_at)
                                         == due + expected_delay, "Retry delay did not advance or cap at 30 seconds")
                                self.assertEqual(len(attempts), len(before) + 1)
                                self.assertEqual(attempts[-1], (due, service.thread.ident))
                                pending, = service.get_runtime_state()["csv_sidecar_pending"]
                                self.assertEqual(pending["config_generation"], key[0])
                                self.assertFalse(pending["manual_recovery_required"])
                            before_stop = service.get_runtime_state()
                            self.assertEqual(before_stop["pending_event_count"], 0)
                            csv_bytes = csv_path.read_bytes()
                            self.assertFalse(service.stop(timeout_sec=5))
                            stopped_attempts = list(attempts)
                            clock[0] += 1000
                            service._retry_csv_sidecar_if_due()
                            self.assertEqual(attempts, stopped_attempts, "Stopped owner continued sidecar retries")
                            self.assertIsNone(service.thread)
                            state = service.get_runtime_state()
                            self.assertTrue(state["csv_sidecar_pending"])
                            self.assertGreaterEqual(state["csv_sidecar_write_failure_count"],
                                                    before_stop["csv_sidecar_write_failure_count"])
                            self.assertEqual(csv_path.read_bytes(), csv_bytes)
                            with self.assertRaisesRegex(RuntimeError, "metadata remains unresolved"):
                                service.start()
                            if operation == "initial":
                                self.assertFalse(metadata.exists())
                                self.assertGreater(state["pending_payload_bytes"], 0,
                                                   "Unresolved initial bytes lost their reservation")
                        finally:
                            service.stop(timeout_sec=5)

    def test_sidecar_runtime_and_validator_agree_after_file_transition(self) -> None:
        for transition in ("configuration", "date"):
            for fault in (None, "missing", "corrupt", "replacement"):
                with self.subTest(transition=transition, fault=fault), self.create_temp_dir() as tmp_dir:
                    first_dir, second_dir = tmp_dir / "first", tmp_dir / "second"
                    service = self.create_service(first_dir, True, csv_v1_enabled=False, csv_v2_enabled=True)
                    service.apply_config(csv_v2_sidecar_enabled=True)

                    def wait_for(predicate, message):
                        deadline = time.monotonic() + 6
                        while time.monotonic() < deadline:
                            state = service.get_runtime_state()
                            if predicate(state):
                                return state
                            time.sleep(.01)
                        self.fail(message)

                    service.start()
                    try:
                        first = service.enqueue_detailed(self.create_data("2026-03-09T23:59:59.900", 30.0))
                        self.assertEqual(first["status"], "ACCEPTED")
                        original_generation = wait_for(lambda s: s["pending_event_count"] == 0,
                                                       "First CSV did not finish")["csv_config_generation"]
                        first_csv = service._current_v2_csv_path
                        if transition == "configuration":
                            service.apply_config(log_path=second_dir)
                        second = service.enqueue_detailed(self.create_data(
                            "2026-03-09T23:59:59.950" if transition == "configuration"
                            else "2026-03-10T00:00:00.100", 40.0))
                        self.assertEqual(second["status"], "ACCEPTED")
                        state = wait_for(lambda s: s["pending_event_count"] == 0,
                                         "Second CSV did not finish")
                        current_csv = service._current_v2_csv_path
                        self.assertNotEqual(first_csv, current_csv)
                        generation = state["csv_config_generation"]
                        self.assertEqual(generation == original_generation, transition == "date")
                        originals = {p: p.read_bytes() for p in (first_csv, current_csv)}
                        metadata = current_csv.with_suffix(".metadata.json")
                        displaced = metadata.with_name(metadata.name + ".original")
                        with service._csv_sidecar_update_lock:
                            original_metadata = metadata.read_bytes()
                            original_identity = service._sidecar_file_identity(metadata.stat())
                            if fault == "missing":
                                metadata.unlink()
                            elif fault == "corrupt":
                                metadata.write_bytes(original_metadata + b"!")
                            elif fault == "replacement":
                                metadata.rename(displaced)
                                metadata.write_bytes(original_metadata)
                                self.assertNotEqual(service._sidecar_file_identity(metadata.stat()), original_identity)
                        if fault:
                            state = wait_for(lambda s: bool(s["csv_sidecar_pending"]),
                                             "Owner did not detect the current metadata mutation")
                            pending, = state["csv_sidecar_pending"]
                            self.assertEqual(pending["config_generation"], generation)
                            self.assertEqual(pending["required_file_key"],
                                             hashlib.sha256(str(metadata).encode()).hexdigest())
                            self.assertTrue(pending["manual_recovery_required"])
                            self.assertEqual(StoragePressureController().evaluate(
                                service.get_storage_pressure_samples(), now_monotonic=time.monotonic()
                            ).current_storage_availability, "blocked")
                        else:
                            self.assertFalse(state["csv_sidecar_pending"])
                        self.assertEqual(service.stop(timeout_sec=5), fault is None)
                    finally:
                        if service.running:
                            service.stop(timeout_sec=5)
                    self.assertEqual({p: p.read_bytes() for p in originals}, originals)
                    if fault == "missing":
                        self.assertFalse(metadata.exists())
                    elif fault == "corrupt":
                        self.assertEqual(metadata.read_bytes(), original_metadata + b"!")
                    elif fault == "replacement":
                        self.assertEqual(metadata.read_bytes(), original_metadata)
                        self.assertEqual(displaced.read_bytes(), original_metadata)
                    paths = sorted(tmp_dir.rglob("*.trace.jsonl"))
                    preserved = {p: p.read_bytes() for p in tmp_dir.rglob("*") if p.is_file()}
                    result = validate_csv_persistence_trace(paths, data_roots=[tmp_dir])
                    self.assertEqual(result["checked_csv_metadata"], 2)
                    self.assertEqual(result["checked_csv_rows"], 2)
                    self.assertEqual(result["row_bytes_status"], "VERIFIED")
                    self.assertEqual(result["csv_integrity_status"], "INCOMPLETE" if fault else "VERIFIED")
                    self.assertEqual(result["runtime_closeout_status"], "INCOMPLETE" if fault else "VERIFIED")
                    if fault == "missing":
                        self.assertIn("csv_metadata_missing", result["issues"])
                    elif fault == "corrupt":
                        self.assertIn("invalid_csv_metadata", result["issues"])
                    elif fault == "replacement":
                        self.assertEqual(result["metadata_bytes_status"], "INCOMPLETE")
                    else:
                        self.assertEqual(result["issues"], [])
                        self.assertEqual(result["metadata_contract_status"], "VERIFIED")
                    self.assertEqual({p: p.read_bytes() for p in preserved}, preserved)
                    records = [json.loads(line) for p in paths for line in p.read_text(encoding="utf-8").splitlines()[1:]]
                    rows = [r for r in records if r["kind"] == "csv_row_data"]
                    self.assertEqual(len(rows), 2)
                    for row, admission in zip(sorted(rows, key=lambda r: r["producer_seq"]), (first, second)):
                        self.assertEqual(row["producer_seq"], admission["producer_seq"])
                        self.assertEqual(row["source_payload_hash"], admission["source_payload_hash"])
                        self.assertEqual(row["config_generation"], admission["config_generation"])
                    self.assertEqual(result["data_integrity_status"], "NOT_EVALUATED")

    def test_csv_settings_identity_matches_public_response_and_recorded_generation(self) -> None:
        from starlette.testclient import TestClient
        from backend import app as backend_app
        from backend.FacilityData import service as plc_service_module
        from backend.FacilityData.drivers import spot_api

        with self.create_temp_dir() as tmp_dir, patch.object(spot_api, "_SPOT_RUNTIME_GIT_COMMIT", "a" * 40):
            root = tmp_dir / "data"
            next_root = tmp_dir / "changed-data"
            service = self.create_service(root, True, csv_v1_enabled=False, csv_v2_enabled=True)
            service.apply_config(csv_v2_sidecar_enabled=True)
            service.start()
            responses = []
            try:
                with (patch.object(backend_app, "logger_service", service),
                      patch.object(plc_service_module, "logger_service", service)):
                    client = TestClient(backend_app.app)
                    try:
                        for index in range(2):
                            if index:
                                self.assertTrue(service.apply_config(log_path=next_root, csv_v1_enabled=True))
                            config_response = client.get("/api/spot/config")
                            health_response = client.get("/health")
                            self.assertEqual(config_response.status_code, 200)
                            self.assertEqual(health_response.status_code, 200)
                            identity = config_response.json()["csv_settings_identity"]
                            self.assertEqual(identity, health_response.json()["csv_settings_identity"])
                            responses.append(identity)
                            receipt = service.enqueue_detailed(self.create_data(f"2026-03-09T07:20:{25 + index}.000", 30.0))
                            self.assertEqual(receipt["status"], "ACCEPTED")
                    finally:
                        client.close()
            finally:
                self.assertTrue(service.stop(timeout_sec=6))
            roots = [root, next_root]
            for destination, response in zip(roots, responses, strict=True):
                [metadata] = list(destination.glob("*.metadata.json"))
                recorded = json.loads(metadata.read_text(encoding="utf-8-sig"))["csv_settings_identity"]
                self.assertEqual(response, recorded)
            first, latest = responses
            self.assertLess(first["config_generation"], latest["config_generation"])
            self.assertNotEqual(first["settings_fingerprint_sha256"], latest["settings_fingerprint_sha256"])
            traces = sorted(tmp_dir.rglob("*.trace.jsonl"))
            result = validate_csv_persistence_trace(traces, data_roots=roots)["csv_settings_identity"]
            self.assertEqual(result, {"status": "VERIFIED", "latest": latest, "issues": []})
            audit_dir = tmp_dir / "audit"
            audit_script = _TEST_ROOT / "scripts" / "validate_persistence_outputs.py"
            command = [sys.executable, str(audit_script), "--output-dir", str(audit_dir)]
            for root in roots:
                command.extend(("--csv-root", str(root)))
            for trace in traces:
                command.extend(("--csv-trace", str(trace)))
            audit = subprocess.run(command, capture_output=True, check=False, timeout=30)
            self.assertEqual(audit.returncode, 1, audit.stderr)
            report = json.loads((audit_dir / "summary.json").read_text(encoding="utf-8"))
            self.assertEqual(report["status"], "INCOMPLETE")
            self.assertEqual(report["csv_settings_identity"], result)
            self.assertEqual(report["settings_identity"], {"status": "INCOMPLETE", "gates": {
                "csv": "VERIFIED", "temperature": "NOT_EVALUATED", "images": "NOT_EVALUATED"}})
            self.assertEqual(report["contract_version"], "PERSISTENCE_OUTPUT_AUDIT_V1")
            self.assertEqual(report["tool_sha256"], hashlib.sha256(audit_script.read_bytes()).hexdigest())

            for scenario in ("wrong_build", "legacy_missing"):
                with self.subTest(scenario=scenario):
                    copy_dir = tmp_dir / scenario
                    copy_dir.mkdir()
                    copies = []
                    modified = 0
                    for number, source in enumerate(traces):
                        copy_path = copy_dir / f"{number}-{source.name}"
                        lines = [json.loads(line) for line in source.read_text(encoding="utf-8").splitlines()]
                        for line in lines:
                            if line.get("kind") == "config_activated":
                                if scenario == "wrong_build":
                                    line["csv_settings_identity"]["build_git_commit"] = "b" * 40
                                else:
                                    del line["csv_settings_identity"]
                                modified += 1
                        copy_path.write_bytes(b"".join(json.dumps(line).encode("utf-8") + b"\n" for line in lines))
                        copies.append(copy_path)
                    self.assertEqual(modified, 2)
                    result = validate_csv_persistence_trace(copies, data_roots=roots)["csv_settings_identity"]
                    self.assertEqual(result["status"], "FAIL" if scenario == "wrong_build" else "NOT_EVALUATED")
                    if scenario == "wrong_build":
                        self.assertIn("csv_settings_identity_manifest_mismatch", result["issues"])

    def test_csv_settings_identity_without_build_stays_not_evaluated(self) -> None:
        from backend.FacilityData.drivers import spot_api

        with self.create_temp_dir() as root, patch.object(spot_api, "_SPOT_RUNTIME_GIT_COMMIT", None):
            service = self.create_service(root, True, csv_v1_enabled=False, csv_v2_enabled=True)
            service.apply_config(csv_v2_sidecar_enabled=True)
            service.start()
            try:
                receipt = service.enqueue_detailed(self.create_data("2026-03-09T07:20:25.000", 30.0))
                self.assertEqual(receipt["status"], "ACCEPTED")
            finally:
                self.assertTrue(service.stop(timeout_sec=6))
            identity = service.get_csv_settings_identity()
            self.assertIsNone(identity["build_git_commit"])
            result = validate_csv_persistence_trace(sorted(root.rglob("*.trace.jsonl")), data_roots=[root])
            self.assertEqual(result["metadata_contract_status"], "VERIFIED")
            self.assertEqual(result["csv_settings_identity"], {"status": "NOT_EVALUATED", "latest": identity, "issues": []})

    def test_optional_sidecar_runtime_success_is_not_metadata_verification(self) -> None:
        from backend.FacilityData.drivers import spot_api

        for v2 in (False, True):
            with (self.subTest(v2=v2), self.create_temp_dir() as tmp_dir,
                  patch.object(spot_api, "_SPOT_RUNTIME_GIT_COMMIT", "a" * 40)):
                service = self.create_service(tmp_dir, True, csv_v1_enabled=not v2, csv_v2_enabled=v2)
                service.apply_config(csv_v2_sidecar_enabled=False)
                service.start()
                try:
                    admission = service.enqueue_detailed(self.create_data("2026-03-09T07:20:25.000", 30.0))
                    self.assertEqual(admission["status"], "ACCEPTED")
                    deadline = time.monotonic() + 5
                    while time.monotonic() < deadline:
                        state = service.get_runtime_state()
                        if state["pending_event_count"] == 0 and state["csv_storage_destinations"]:
                            break
                        time.sleep(.01)
                    self.assertEqual(state["pending_event_count"], 0)
                    self.assertFalse(state["csv_sidecar_pending"])
                    self.assertEqual(state["csv_sidecar_write_failure_count"], 0)
                    self.assertEqual(StoragePressureController().evaluate(
                        service.get_storage_pressure_samples(), now_monotonic=time.monotonic()
                    ).current_storage_availability, "available")
                    self.assertTrue(service.stop(timeout_sec=5))
                finally:
                    if service.running:
                        service.stop(timeout_sec=5)
                self.assertEqual(list(tmp_dir.rglob("*.metadata.json")), [])
                preserved = {p: p.read_bytes() for p in tmp_dir.rglob("*") if p.is_file()}
                result = validate_csv_persistence_trace(sorted(tmp_dir.rglob("*.trace.jsonl")), data_roots=[tmp_dir])
                self.assertEqual(result["checked_csv_rows"], 1)
                self.assertEqual(result["row_bytes_status"], "VERIFIED")
                self.assertEqual(result["runtime_closeout_status"], "VERIFIED")
                self.assertEqual(result["csv_settings_identity"]["status"], "NOT_EVALUATED")
                # The existing strict v2 validator cannot certify absent metadata.
                # That evidence gap must not fabricate a runtime write failure.
                self.assertEqual(result["metadata_contract_status"], "INCOMPLETE" if v2 else "NOT_EVALUATED")
                self.assertEqual(result["csv_integrity_status"], "INCOMPLETE" if v2 else "VERIFIED")
                self.assertEqual(result["issues"], ["csv_metadata_missing"] if v2 else [])
                self.assertEqual(result["data_integrity_status"], "NOT_EVALUATED")
                self.assertEqual({p: p.read_bytes() for p in preserved}, preserved)

    @contextmanager
    def create_temp_dir(self) -> Path:
        if not _TEMP_ROOT_READY:
            self.skipTest(_TEMP_ROOT_REASON)
        temp_dir = _TEST_TEMP_ROOT / f"case_{int(time.time() * 1000)}_{uuid4().hex[:8]}"
        try:
            temp_dir.mkdir(parents=True, exist_ok=False)
            probe_path = temp_dir / ".probe_write.txt"
            probe_path.write_text("ok", encoding="utf-8")
            probe_path.unlink(missing_ok=True)
        except PermissionError as exc:
            self.skipTest(f"temp dir permission denied: {exc}")
        except OSError as exc:
            self.skipTest(f"temp dir not writable: {exc}")
        try:
            yield temp_dir
        finally:
            resolved_temp_root = _TEST_TEMP_ROOT.resolve(strict=False)
            resolved_temp_dir = temp_dir.resolve(strict=False)
            if resolved_temp_root not in resolved_temp_dir.parents:
                raise RuntimeError(f"temp dir outside test root: {resolved_temp_dir}")
            if temp_dir.exists():
                shutil.rmtree(temp_dir, onexc=_remove_readonly_test_artifact)

    def create_service(
        self,
        log_dir: Path,
        auto_save: bool,
        *,
        csv_v1_enabled: bool = True,
        csv_v2_enabled: bool = False,
    ) -> CSVLoggerService:
        service = CSVLoggerService()
        service.fallback_log_dir = log_dir
        service.apply_config(
            log_path=log_dir,
            auto_save=auto_save,
            csv_v1_enabled=csv_v1_enabled,
            csv_v2_enabled=csv_v2_enabled,
            csv_header="Date,Time,Temperature,MainPress,BilletLength,Temp_F,Temp_B,Count,Speed,EndPos,Mold1,Mold2,Mold3,Mold4,Mold5,Mold6,Billet_Temp,At_Pre,At_Temp,DIE_ID,Billet_CycleID",
        )
        return service

    def create_data(self, timestamp_text: str, press_value: float) -> FactoryData:
        return FactoryData(
            Time=timestamp_text,
            Status="Running",
            Press=press_value,
            Spot=100.0,
            Billet_Length=1.0,
            Temp_F=2.0,
            Temp_B=3.0,
            Count=1,
            Speed=4.0,
            EndPos=5.0,
            Mold1=6.0,
            Mold2=7.0,
            Mold3=8.0,
            Mold4=9.0,
            Mold5=10.0,
            Mold6=11.0,
            Billet_Temp=12.0,
            At_Pre=13.0,
            At_Temp=14.0,
            Die_ID="D1",
            Billet_Cycle_ID="C1",
        )

    def capture_partial_csv_batch(self, change_file=None, *, v2=False, seed_existing=False, row_count=20):
        with self.create_temp_dir() as tmp_dir:
            service = self.create_service(tmp_dir, True, csv_v1_enabled=not v2, csv_v2_enabled=v2)
            original_open = Path.open
            entered, release = threading.Event(), threading.Event()
            failed = False
            writes = 0
            rows_at_failure = []
            header_at_failure = []
            failure_bytes = b""

            class PartialBatchFile:
                def __init__(self, handle, path):
                    self.handle, self.path = handle, path

                def __getattr__(self, name):
                    return getattr(self.handle, name)

                def write(self, text):
                    nonlocal failed, writes, failure_bytes
                    writes += 1
                    if writes == 9 + int(seed_existing) and not failed:
                        failed = True
                        self.handle.flush()
                        with original_open(self.path, "r", newline="", encoding="utf-8-sig") as reader:
                            records = list(csv.reader(reader))
                            header_at_failure.extend(records[0])
                            rows_at_failure.extend(records[1:])
                        if change_file is not None:
                            change_file(self.path)
                        failure_bytes = self.path.read_bytes()
                        raise OSError("synthetic CSV write failure after seven rows")
                    return self.handle.write(text)

            def partial_open(path, mode="r", *args, **kwargs):
                handle = original_open(path, mode, *args, **kwargs)
                if path.suffix == ".csv" and mode == "a" and path.name.startswith("Factory_Integrated_Log"):
                    entered.set()
                    if not release.wait(5):
                        handle.close()
                        raise TimeoutError("CSV partial batch test did not release writer")
                    return PartialBatchFile(handle, path)
                return handle

            with patch.object(Path, "open", partial_open):
                service.start()
                try:
                    if seed_existing:
                        release.set()
                        seed = service.enqueue_detailed(self.create_data("2026-03-09T07:20:24.000", 99.0))
                        self.assertEqual(seed["status"], "ACCEPTED")
                        deadline = time.monotonic() + 5
                        while service.get_runtime_state()["pending_event_count"] and time.monotonic() < deadline:
                            time.sleep(.01)
                        self.assertEqual(service.get_runtime_state()["pending_event_count"], 0)
                    receipts = [service.enqueue_detailed(self.create_data("2026-03-09T07:20:25.000", 0.0))]
                    self.assertTrue(entered.wait(2))
                    receipts.extend(service.enqueue_detailed(self.create_data(
                        f"2026-03-09T07:20:25.{index:03d}", float(index))) for index in range(1, row_count))
                finally:
                    release.set()
                    closed = service.stop(timeout_sec=10)
            self.assertTrue(all(receipt["status"] == "ACCEPTED" for receipt in receipts))
            press_index = header_at_failure.index("MainPress")
            self.assertEqual([float(row[press_index]) for row in rows_at_failure],
                             ([99] if seed_existing else []) + list(range(7)))
            files = list(tmp_dir.glob("Factory_Integrated_Log*.csv"))
            self.assertEqual(len(files), 1)
            rows = self.read_rows(files[0])[1:]
            return {"rows": rows, "header": header_at_failure, "prefix": rows_at_failure, "closed": closed,
                    "state": service.get_runtime_state(), "before_retry": failure_bytes,
                    "after_retry": files[0].read_bytes()}

    def test_partial_csv_batch_retry_preserves_each_row_once(self) -> None:
        for v2 in (False, True):
            with self.subTest(v2=v2):
                result = self.capture_partial_csv_batch(v2=v2)
                press_index = result["header"].index("MainPress")
                self.assertEqual([float(row[press_index]) for row in result["rows"]], list(range(20)),
                                 "partial CSV batch retry duplicated persisted rows")
                self.assertEqual(result["rows"][:7], result["prefix"])
                if v2:
                    sequence_index = result["header"].index("sample_seq")
                    self.assertEqual([int(row[sequence_index]) for row in result["rows"]], list(range(1, 21)))
                self.assertFalse(result["closed"], "recovery must not erase the write failure")
                state = result["state"]
                self.assertEqual(state["pending_event_count"], 0)
                self.assertEqual(state["pending_payload_bytes"], 0)
                self.assertEqual(state["csv_write_failure_count"], 1)
                self.assertEqual(state["last_csv_write_failure_reason"], "csv_write_or_readback_failed")

    def test_final_csv_batch_retry_preserves_preexisting_rows_and_failure_verdict(self) -> None:
        # Ten rows are below the regular batch threshold. With the time-based
        # flush held, the controlled eighth-row write failure occurs in stop().
        with patch("backend.FacilityData.repository.CSV_FLUSH_INTERVAL_SECONDS", 120):
            for v2 in (False, True):
                with self.subTest(v2=v2):
                    result = self.capture_partial_csv_batch(v2=v2, row_count=10)
                    press = result["header"].index("MainPress")
                    self.assertEqual([float(row[press]) for row in result["rows"]], list(range(10)))
                    self.assertEqual(result["rows"][:7], result["prefix"])
                    self.assertTrue(result["after_retry"].startswith(result["before_retry"]))
                    self.assertFalse(result["closed"], "Retry must preserve the shutdown failure verdict")
                    state = result["state"]
                    self.assertEqual(state["pending_event_count"], 0)
                    self.assertEqual(state["pending_payload_bytes"], 0)
                    self.assertEqual(state["csv_write_failure_count"], 1)

    def test_csv_retry_preserves_uncertain_file_bytes(self) -> None:
        # Regression guards for the readback checks introduced by the real
        # 7/20-row failure; these are not separate claimed RED/GREEN changes.
        def damage_file(path, mode):
            with path.open("r+b") as handle:
                if mode == "partial_tail":
                    handle.seek(0, 2)
                    handle.write(b"2026-03-09,INCOMPLETE")
                else:
                    handle.readline()
                    handle.write(b"X")

        for mode in ("partial_tail", "changed_record"):
            with self.subTest(mode=mode):
                result = self.capture_partial_csv_batch(lambda path: damage_file(path, mode))
                self.assertEqual(result["after_retry"], result["before_retry"])
                self.assertFalse(result["closed"])
                self.assertEqual(result["state"]["pending_event_count"], 20)
                self.assertEqual(result["state"]["uncertain_csv_file_count"], 1)
                outcomes = result["state"]["csv_persistence_outcomes"]
                self.assertTrue(outcomes["current_state_counts_reconciled"])
                states = outcomes["current_state_counts"]["csv_v1"]
                self.assertGreater(states["UNCERTAIN"], 0)
                self.assertEqual((states["COMMITTED"], states["DATA_WRITTEN_EVIDENCE_PENDING"], states["FAILED"]),
                                 (0, 0, 0))
                self.assertEqual(sum(states.values()), 20)

    def test_csv_retry_reopens_file_started_by_an_earlier_committed_batch(self) -> None:
        for v2 in (False, True):
            with self.subTest(v2=v2):
                result = self.capture_partial_csv_batch(v2=v2, seed_existing=True)
                press = result["header"].index("MainPress")
                self.assertEqual([float(row[press]) for row in result["rows"]], [99] + list(range(20)))
                self.assertEqual(result["state"]["pending_event_count"], 0)
                self.assertFalse(result["state"]["csv_manual_recovery_required"])
                self.assertFalse(result["closed"], "historical write failure must remain visible")

    def test_v2_csv_write_retry_keeps_first_row_after_temperature_expires(self) -> None:
        for append_before_failure in (False, True):
            with self.subTest(append_before_failure=append_before_failure):
                self.check_v2_csv_write_retry_after_temperature_expiry(append_before_failure=append_before_failure)

    def check_v2_csv_write_retry_after_temperature_expiry(self, *, append_before_failure: bool) -> None:
        from backend.FacilityData.freshness import clock_domain_id

        with self.create_temp_dir() as root, patch.object(config, "SPOT_REFRESH_INTERVAL", 1.0):
            service = self.create_service(root, True, csv_v1_enabled=False, csv_v2_enabled=True)
            service.apply_config(csv_v2_sidecar_enabled=True, csv_v2_operational_fields_enabled=True,
                                 csv_v2_temperature_hardening_enabled=True)
            original_open = Path.open
            original_write = service._write_csv_record
            before_and_retry = []
            retry_written = threading.Event()
            source_monotonic = time.monotonic()
            threshold_seconds = 3.0

            class DelayedWriteFailure:
                def __init__(self, handle):
                    self.handle = handle

                def __getattr__(self, name):
                    return getattr(self.handle, name)

                def write(self, text):
                    if len(before_and_retry) != 1 or text.encode("utf-8") != before_and_retry[0][1]:
                        return self.handle.write(text)
                    if append_before_failure:
                        self.handle.write(text)
                        self.handle.flush()
                    time.sleep(max(0.0, source_monotonic + threshold_seconds + 0.05 - time.monotonic()))
                    raise OSError("injected delayed write failure after first row serialization")

            def delayed_open(path, mode="r", *args, **kwargs):
                handle = original_open(path, mode, *args, **kwargs)
                if path.parent == root and path.suffix == ".csv" and mode == "a":
                    return DelayedWriteFailure(handle)
                return handle

            def observe_write(handle, path, row, text, columns, values):
                if "sample_seq" not in columns or values[columns.index("sample_seq")] != "1":
                    return original_write(handle, path, row, text, columns, values)
                before_and_retry.append((time.monotonic() - source_monotonic, text.encode("utf-8")))
                written = original_write(handle, path, row, text, columns, values)
                retry_written.set()
                return written

            sample = self.create_data("2026-03-09T07:20:25.000", 30.0).model_copy(update={
                "Count": 20, "process_phase_candidate": "production_stable",
                "plc_source_age_ms": 0.0, "plc_source_error": False, "plc_source_usable": True,
                "plc_source_freshness_threshold_ms": 5000.0,
                "plc_source_completed_monotonic": source_monotonic, "plc_sample_monotonic": source_monotonic,
                "plc_clock_domain_id": clock_domain_id(), "spot_clock_domain_id": clock_domain_id(),
                "spot_last_poll_completed_monotonic": source_monotonic,
                "spot_last_valid_value_monotonic": source_monotonic,
                "spot_poll_status": "success", "spot_raw_validity": "valid_temperature",
                "spot_source_freshness": "fresh", "temperature_value_origin": "current_observation",
            })
            with patch.object(Path, "open", delayed_open), patch.object(service, "_write_csv_record", observe_write):
                service.start()
                try:
                    first = service.enqueue_detailed(sample)
                    self.assertTrue(retry_written.wait(12), "CSV did not retry the failed data write")
                    control = service.enqueue_detailed(sample.model_copy(update={
                        "Time": "2026-03-09T07:20:26.000", "plc_source_usable": False,
                    }))
                finally:
                    closed = service.stop(timeout_sec=10)

            self.assertEqual([first["status"], control["status"]], ["ACCEPTED", "ACCEPTED"])
            self.assertGreaterEqual(len(before_and_retry), 2)
            (first_age, first_bytes), (retry_age, retry_bytes) = before_and_retry[:2]
            self.assertLess(first_age, threshold_seconds)
            for age, serialized in before_and_retry[1:]:
                self.assertGreater(age, threshold_seconds)
                self.assertEqual(first_bytes, serialized)
            path, = self.list_v2_files(root)
            with path.open(encoding="utf-8-sig", newline="") as handle:
                saved, later = list(csv.DictReader(handle, strict=True))
            self.assertEqual(path.read_bytes().splitlines(keepends=True)[1], first_bytes)
            comparison = ("sample_seq", "spot_effective_freshness_at_row", "temperature_output_status",
                          "process_phase_candidate")
            self.assertEqual(tuple(saved[key] for key in comparison), ("1", "fresh", "valid", "production_stable"))
            self.assertEqual(tuple(later[key] for key in comparison), ("2", "stale", "stale", "unknown"))
            self.assertEqual(float(saved["Temperature"]), 100.0)
            self.assertEqual(later["Temperature"], "")
            self.assertLess(float(saved["spot_effective_age_ms_at_row"]), 3000.0)
            self.assertGreater(float(later["spot_effective_age_ms_at_row"]), 3000.0)
            state = service.get_runtime_state()
            self.assertFalse(closed, "successful retry must preserve the original write failure")
            self.assertEqual(state["pending_event_count"], 0)
            self.assertEqual(state["csv_write_failure_count"], 1)
            traces = sorted(root.rglob("*.trace.jsonl"))
            entries = [json.loads(line) for trace in traces for line in trace.read_text(encoding="utf-8").splitlines()]
            starts = [entry for entry in entries if entry.get("kind") == "csv_file_start"]
            outputs = [entry for entry in entries if entry.get("kind") == "csv_row_data"]
            self.assertEqual(len(starts), 2)
            self.assertEqual([entry["producer_seq"] for entry in outputs],
                             [first["producer_seq"], control["producer_seq"]])
            self.assertEqual(outputs[0]["file_extent_id"], starts[0 if append_before_failure else 1]["file_extent_id"])
            self.assertEqual(outputs[1]["file_extent_id"], starts[1]["file_extent_id"])
            audit = validate_csv_persistence_trace(traces, data_roots=[root])
            self.assertEqual(audit["checked_csv_rows"], 2, audit["issues"])
            self.assertEqual(audit["file_extent_status"], "VERIFIED", audit["issues"])
            self.assertEqual(audit["runtime_closeout_status"], "INCOMPLETE", audit["issues"])
            (root / "first-attempt.row").write_bytes(first_bytes)
            (root / "retry-attempt.row").write_bytes(retry_bytes)
            (root / "rv06.json").write_text(json.dumps({
                "first_age_ms": first_age * 1000.0, "retry_age_ms": retry_age * 1000.0,
                "threshold_ms": threshold_seconds * 1000.0, "receipts": [first, control],
                "serialized_attempts": len(before_and_retry),
                "appended_before_failure": append_before_failure,
                "closed": closed, "pending_events": state["pending_event_count"],
                "write_failures": state["csv_write_failure_count"],
            }, indent=2) + "\n", encoding="utf-8")

    def test_csv_retry_does_not_restore_unexpectedly_removed_rows(self) -> None:
        def remove_written_rows(path):
            with path.open("r+b") as handle:
                header_length = len(handle.readline())
                handle.truncate(header_length)

        result = self.capture_partial_csv_batch(remove_written_rows)
        self.assertEqual(result["after_retry"], result["before_retry"],
                         "CSV retry silently restored unexpectedly removed rows")
        self.assertFalse(result["closed"])
        self.assertEqual(result["state"]["pending_event_count"], 20)

    def test_csv_close_failure_prevents_clean_shutdown(self) -> None:
        original_open = Path.open

        class CloseFailure:
            def __init__(self, handle):
                self.handle = handle

            def __getattr__(self, name):
                return getattr(self.handle, name)

            def close(self):
                if not leave_open:
                    self.handle.close()
                raise OSError("synthetic CSV close failure")

        def failing_open(path, mode="r", *args, **kwargs):
            handle = original_open(path, mode, *args, **kwargs)
            if mode == "a" and path.name.startswith("Factory_Integrated_Log") and path.suffix == ".csv":
                opened.append(handle)
                return CloseFailure(handle)
            return handle

        for v2, leave_open in ((False, False), (True, False), (False, True), (True, True)):
            with self.subTest(v2=v2, leave_open=leave_open), self.create_temp_dir() as tmp_dir:
                opened = []
                service = self.create_service(tmp_dir, True, csv_v1_enabled=not v2, csv_v2_enabled=v2)
                try:
                    with patch.object(Path, "open", failing_open):
                        service.start()
                        service.enqueue_detailed(self.create_data("2026-03-09T07:20:25.000", 30.0))
                        service.enqueue_detailed(self.create_data("2026-03-09T07:20:25.100", 31.0))
                        closed = service.stop(timeout_sec=5)
                    files = list(tmp_dir.glob("Factory_Integrated_Log*.csv"))
                    self.assertEqual(len(files), 1)
                    self.assertEqual(len(self.read_rows(files[0])), 3)
                    self.assertFalse(closed, "CSV close failure was reported as clean shutdown")
                    state = service.get_runtime_state()
                    self.assertEqual(state["last_csv_write_failure_reason"], "csv_close_failed")
                    self.assertGreaterEqual(state["csv_write_failure_count"], 1)
                    self.assertEqual(state["uncertain_csv_file_count"], 1)
                    self.assertEqual(state["unclosed_csv_handle_count"], int(leave_open))
                    records = [json.loads(line) for path in tmp_dir.rglob("*.trace.jsonl")
                               for line in path.read_bytes().splitlines()[1:]]
                    self.assertEqual(sum(record.get("kind") == "csv_file_start" for record in records), 1)
                    self.assertFalse(any(record.get("kind") == "csv_file_end" for record in records),
                                     "failed close must not publish a successful file-end receipt")
                    validation = validate_csv_persistence_trace(sorted(tmp_dir.rglob("*.trace.jsonl")), data_roots=[tmp_dir])
                    self.assertIn("missing_csv_file_boundary", validation["issues"])
                    self.assertEqual(validation["file_extent_status"], "INCOMPLETE")
                    with self.assertRaisesRegex(RuntimeError, "CSV file state"):
                        service.start()
                finally:
                    for handle in opened:
                        handle.close()

    def test_csv_close_uncertainty_blocks_rollover_and_new_admission(self) -> None:
        original_open = Path.open
        for v2 in (False, True):
            for change in ("date", "destination"):
                for leave_open in (False, True):
                    with self.subTest(v2=v2, change=change, leave_open=leave_open), self.create_temp_dir() as tmp_dir:
                        old_dir, new_dir = tmp_dir / "old", tmp_dir / "new"
                        old_dir.mkdir()
                        new_dir.mkdir()
                        entered, release, failed = threading.Event(), threading.Event(), threading.Event()
                        opened = []
                        opened_paths = []
                        service = self.create_service(old_dir, True, csv_v1_enabled=not v2, csv_v2_enabled=v2)

                        class CloseFailure:
                            def __init__(self, handle):
                                self.handle = handle

                            def __getattr__(self, name):
                                return getattr(self.handle, name)

                            def close(self):
                                if not leave_open:
                                    self.handle.close()
                                failed.set()
                                raise OSError("synthetic close uncertainty at rollover")

                        def held_open(path, mode="r", *args, **kwargs):
                            handle = original_open(path, mode, *args, **kwargs)
                            if mode == "a" and path.name.startswith("Factory_Integrated_Log") and path.suffix == ".csv":
                                opened.append(handle)
                                opened_paths.append(path)
                                if len(opened_paths) == 1:
                                    entered.set()
                                    if not release.wait(5):
                                        handle.close()
                                        raise TimeoutError("CSV rollover fixture was not released")
                                    return CloseFailure(handle)
                            return handle

                        try:
                            with patch.object(Path, "open", held_open):
                                service.start()
                                try:
                                    first = service.enqueue_detailed(self.create_data("2026-03-09T07:20:25.000", 30.0))
                                    self.assertTrue(entered.wait(2))
                                    if change == "destination":
                                        service.apply_config(log_path=new_dir)
                                    timestamp = "2026-03-10T07:20:25.000" if change == "date" else "2026-03-09T07:20:26.000"
                                    second = service.enqueue_detailed(self.create_data(timestamp, 31.0))
                                    queued = [second, *(service.enqueue_detailed(self.create_data(timestamp, value))
                                                        for value in (32.0, 33.0))]
                                    release.set()
                                    self.assertTrue(failed.wait(2))
                                    deadline = time.monotonic() + 2
                                    while (not service.get_runtime_state().get("csv_manual_recovery_required")
                                           and len(opened_paths) == 1 and time.monotonic() < deadline):
                                        time.sleep(.01)
                                    late = service.enqueue_detailed(self.create_data(timestamp, 32.0))
                                finally:
                                    release.set()
                                    closed = service.stop(timeout_sec=5)
                            self.assertEqual(first["status"], "ACCEPTED")
                            self.assertTrue(all(receipt["status"] == "ACCEPTED" for receipt in queued))
                            self.assertEqual(len(opened_paths), 1, "CSV rollover bypassed unresolved close ownership")
                            self.assertEqual(len(list(tmp_dir.rglob("Factory_Integrated_Log*.csv"))), 1)
                            self.assertEqual(len(self.read_rows(opened_paths[0])), 2)
                            self.assertEqual(late["status"], "REJECTED_UNAVAILABLE")
                            self.assertEqual(late["reason"], "csv_owner_requires_manual_recovery")
                            self.assertFalse(closed)
                            state = service.get_runtime_state()
                            self.assertTrue(state["csv_manual_recovery_required"])
                            self.assertEqual(state["pending_event_count"], len(queued))
                            self.assertEqual(state["unclosed_csv_handle_count"], int(leave_open))
                            records = [json.loads(line) for path in tmp_dir.rglob("*.trace.jsonl")
                                       for line in path.read_text(encoding="utf-8").splitlines()[1:]]
                            admissions = [record for record in records if record.get("kind") == "csv_admission"]
                            self.assertEqual({record["producer_seq"] for record in admissions},
                                             {receipt["producer_seq"] for receipt in (first, *queued)},
                                             "terminal trace lost accepted IDs blocked before writer adoption")
                            self.assertEqual(len(admissions), len(queued) + 1)
                            retained = next(record for record in admissions if record["producer_seq"] == second["producer_seq"])
                            self.assertEqual(retained["config_generation"], second["config_generation"])
                            self.assertEqual(Path(retained["admitted_log_dir"]), new_dir if change == "destination" else old_dir)
                            summary = next(record for record in records if record.get("kind") == "admission_summary")
                            self.assertEqual(summary["required_sink_outcomes"]["outstanding_event_count"], len(queued))
                            self.assertEqual(summary["data_integrity_status"], "NOT_EVALUATED")
                        finally:
                            for handle in opened:
                                handle.close()

    def test_trace_publish_failure_prevents_clean_csv_shutdown(self) -> None:
        with self.create_temp_dir() as tmp_dir:
            service = self.create_service(tmp_dir, auto_save=True)
            original_replace = Path.replace

            def fail_trace(source, target):
                if str(target).endswith(".trace.jsonl"):
                    self.assertGreater(source.stat().st_size, 0)
                    raise OSError("synthetic trace publication failure")
                return original_replace(source, target)

            with patch.object(Path, "replace", fail_trace):
                service.start()
                first = service.enqueue_detailed(self.create_data("2026-03-09T07:20:25.000", 30.0))
                last = service.enqueue_detailed(self.create_data("2026-03-09T07:20:25.100", 31.0))
                closed = service.stop(timeout_sec=5)
            self.assertFalse(closed, "CSV shutdown ignored missing producer trace evidence")
            rows = self.read_rows(self.list_v1_files(tmp_dir)[0])
            self.assertEqual([float(row[3]) for row in rows[1:]], [30.0, 31.0])
            runtime = service.get_runtime_state()
            self.assertEqual(runtime["pending_event_count"], 2,
                             "CSV events completed before their row evidence was committed")
            self.assertEqual(runtime["csv_data_written_evidence_pending_count"], 2)
            self.assertEqual(runtime["csv_evidence_pending_by_sink"], {"csv_v1": 2, "csv_v2": 0})
            state = runtime["persistence_trace"]
            self.assertGreaterEqual(state["failure_count"], 1)
            self.assertGreaterEqual(state["pending_records"], 2)
            self.assertEqual(list(tmp_dir.rglob("*.trace.jsonl")), [])
            pending = list(tmp_dir.rglob("*.pending"))
            self.assertEqual(len(pending), 1)
            records = [json.loads(line) for line in pending[0].read_text(encoding="utf-8").splitlines()]
            self.assertEqual(records[0]["producer_instance_id"], first["producer_instance_id"])
            boundaries = [record for record in records[1:] if record["kind"] in {"producer_start", "producer_stop"}]
            self.assertEqual([record["kind"] for record in boundaries], ["producer_start", "producer_stop"])
            self.assertEqual(boundaries[0]["after_producer_seq"], first["producer_seq"] - 1)
            self.assertEqual(boundaries[1]["final_producer_seq"], last["producer_seq"])

    def test_csv_reports_trace_manual_recovery_as_unavailable(self) -> None:
        original_replace = Path.replace
        damaged = threading.Event()
        with self.create_temp_dir() as tmp_dir:
            service = self.create_service(tmp_dir, True)

            def damage_pending(source, target):
                if (str(target).endswith(".trace.jsonl") and not damaged.is_set()
                        and b'"kind":"csv_row_data"' in source.read_bytes()):
                    source.write_bytes(b"uncertain trace bytes\n")
                    damaged.set()
                    raise OSError("injected interrupted trace publication")
                return original_replace(source, target)

            with patch.object(Path, "replace", damage_pending):
                service.start()
                try:
                    self.assertEqual(service.enqueue_detailed(
                        self.create_data("2026-03-09T07:20:25.000", 30.0))["status"], "ACCEPTED")
                    self.assertTrue(damaged.wait(5))
                    for _ in range(300):
                        trace = service.get_runtime_state()["persistence_trace"]
                        if trace["manual_recovery_required"]:
                            break
                        time.sleep(.01)
                    self.assertTrue(trace["manual_recovery_required"])
                    files = {path: path.read_bytes() for path in tmp_dir.rglob("*.pending")}
                    self.assertTrue(files)
                    result = service.enqueue_detailed(self.create_data("2026-03-09T07:20:26.000", 31.0))
                    self.assertEqual(result["status"], "REJECTED_UNAVAILABLE",
                                     "uncertain trace was misclassified as capacity pressure")
                    self.assertEqual(result["reason"], "trace_manual_recovery")
                    self.assertEqual(service.get_runtime_state()["pending_event_count"], 1)
                finally:
                    closed = service.stop(timeout_sec=5)
            self.assertFalse(closed)
            self.assertEqual({path: path.read_bytes() for path in files}, files)
            self.assertEqual(sum(len(self.read_rows(path)) - 1 for path in self.list_v1_files(tmp_dir)), 1)

    def test_csv_evidence_retry_preserves_written_rows(self) -> None:
        for v2, recover in ((False, True), (True, True), (True, False)):
            with self.subTest(v2=v2, recover=recover), self.create_temp_dir() as tmp_dir:
                service = self.create_service(tmp_dir, True, csv_v2_enabled=v2)
                allow_publish, failed = threading.Event(), threading.Event()
                original_replace = Path.replace

                def fail_row_evidence(source, target):
                    if (str(target).endswith(".trace.jsonl") and not allow_publish.is_set()
                            and b'"kind":"csv_row_data"' in source.read_bytes()):
                        failed.set()
                        raise OSError("injected CSV row evidence publication failure")
                    return original_replace(source, target)

                with patch.object(Path, "replace", fail_row_evidence):
                    service.start()
                    try:
                        if not recover:
                            deadline = time.monotonic() + 5
                            while time.monotonic() < deadline and not list(tmp_dir.rglob("*.trace.jsonl")):
                                time.sleep(.01)
                            self.assertTrue(list(tmp_dir.rglob("*.trace.jsonl")), "producer start was not published")
                        receipts = [service.enqueue_detailed(self.create_data(
                            f"2026-03-09T07:20:25.{index}00", 30.0 + index)) for index in range(2)]
                        self.assertTrue(failed.wait(5), "CSV row evidence failure was not exercised")
                        expected_rows = 4 if v2 else 2
                        deadline = time.monotonic() + 5
                        while time.monotonic() < deadline:
                            before = service.get_runtime_state()
                            if before["csv_data_written_evidence_pending_count"] == expected_rows:
                                break
                            time.sleep(.01)
                        self.assertEqual(before["pending_event_count"], 2)
                        self.assertEqual(before["csv_data_written_evidence_pending_count"], expected_rows)
                        self.assertEqual(before["csv_pending_data_stages"], [],
                                         "written data was still counted in the data stage")
                        self.assertGreater(before["persistence_trace"]["pending_records"], 0)
                        outcomes = before["csv_persistence_outcomes"]
                        self.assertEqual(outcomes["accepted_event_count"], 2)
                        self.assertEqual(outcomes["fully_committed_event_count"], 0)
                        self.assertEqual(outcomes["outstanding_event_count"], 2)
                        self.assertEqual(outcomes["sinks"]["csv_v1"]["committed_count"], 0)
                        self.assertEqual(outcomes["sinks"]["csv_v2"]["committed_count"], 0)
                        self.assertTrue(outcomes["counts_reconciled"])
                        self.assertEqual(outcomes["current_state_contract"], "REQUIRED_SINK_CURRENT_STATES_V1")
                        self.assertTrue(outcomes["current_state_counts_reconciled"])
                        for sink in ("csv_v1", "csv_v2"):
                            selected = sink == "csv_v1" or v2
                            self.assertEqual(outcomes["current_state_counts"][sink], {
                                "COMMITTED": 0, "DATA_WRITTEN_EVIDENCE_PENDING": 2 if selected else 0,
                                "RECOVERY_PENDING": 0, "UNCERTAIN": 0, "PENDING": 0, "FAILED": 0,
                            })
                        before_bytes = {path: path.read_bytes() for path in tmp_dir.glob("*.csv")}
                        self.assertEqual(len(before_bytes), 2 if v2 else 1)
                        from backend.FacilityData.persistence_pressure import storage_pressure_report

                        public = storage_pressure_report(samples=service.get_storage_pressure_samples())
                        counts = {item["sink_id"]: item["output_states"]["counts"] for item in public["destinations"]
                                  if item["sink_id"] in ("csv_v1", "csv_v2")}
                        self.assertEqual(counts, {sink: outcomes["current_state_counts"][sink]
                                                  for sink in ("csv_v1", "csv_v2") if sink == "csv_v1" or v2})
                        self.assertTrue(all(len(self.read_rows(path)) == 3 for path in before_bytes))
                        if recover:
                            allow_publish.set()
                            deadline = time.monotonic() + 5
                            while time.monotonic() < deadline:
                                after = service.get_runtime_state()
                                if after["pending_event_count"] == 0:
                                    break
                                time.sleep(.01)
                            self.assertEqual(after["pending_event_count"], 0, "recovered evidence did not release CSV events")
                            self.assertEqual(after["csv_data_written_evidence_pending_count"], 0)
                            outcomes = after["csv_persistence_outcomes"]
                            self.assertTrue(outcomes["current_state_counts_reconciled"])
                            for sink in ("csv_v1", "csv_v2"):
                                selected = sink == "csv_v1" or v2
                                self.assertEqual(outcomes["current_state_counts"][sink], {
                                    "COMMITTED": 2 if selected else 0, "DATA_WRITTEN_EVIDENCE_PENDING": 0,
                                    "RECOVERY_PENDING": 0, "UNCERTAIN": 0, "PENDING": 0, "FAILED": 0,
                                })
                            self.assertEqual(after["pending_source_payload_bytes"], 0)
                            with service._runtime_lock:
                                self.assertEqual(service._pending_decoded_payloads, {},
                                                 "released events still own decoded payload reservations")
                    finally:
                        if recover:
                            allow_publish.set()
                        closed = service.stop(timeout_sec=5)
                self.assertFalse(closed, "CSV stop reported success after a trace publication failure")
                self.assertIsNone(service.thread)
                final = service.get_runtime_state()
                self.assertGreaterEqual(final["persistence_trace"]["failure_count"], 1)
                # Live sidecar checks also use the aggregate budget. Check its
                # complete release only after the worker has stopped.
                if recover:
                    self.assertEqual(final["pending_payload_bytes"], 0,
                                     "stopped worker still owns payload reservations")
                else:
                    self.assertEqual(final["pending_event_count"], 2)
                    self.assertEqual(final["csv_data_written_evidence_pending_count"], expected_rows)
                    self.assertGreater(final["persistence_trace"]["pending_records"], 0)
                    self.assertEqual(final["csv_persistence_outcomes"]["fully_committed_event_count"], 0)
                    with self.assertRaisesRegex(RuntimeError, "CSV trace evidence remains unresolved"):
                        service.start()
                self.assertEqual({path: path.read_bytes() for path in before_bytes}, before_bytes)
                traces = sorted(tmp_dir.rglob("*.trace.jsonl"))
                records = [json.loads(line) for path in traces
                           for line in path.read_text(encoding="utf-8").splitlines()[1:]]
                evidence = [record for record in records if record["kind"] == "csv_row_data"]
                sinks = {"csv_v1", "csv_v2"} if v2 else {"csv_v1"}
                expected = {(receipt["producer_seq"], sink) for receipt in receipts for sink in sinks} if recover else set()
                self.assertEqual(len(evidence), len(expected))
                self.assertEqual({(record["producer_seq"], record["sink_id"]) for record in evidence}, expected)
                for record in evidence:
                    receipt = next(receipt for receipt in receipts if receipt["producer_seq"] == record["producer_seq"])
                    self.assertEqual(record["source_payload_hash"], receipt["source_payload_hash"])
                    self.assertEqual(record["config_generation"], receipt["config_generation"])
                    path = Path(record["file_path"])
                    offset, length = record["row_byte_offset"], record["row_byte_length"]
                    self.assertEqual(hashlib.sha256(before_bytes[path][offset:offset + length]).hexdigest(),
                                     record["output_bytes_sha256"])
                    info = path.stat()
                    self.assertEqual((record["file_device"], record["file_id"]), (info.st_dev, info.st_ino))
                if not recover:
                    self.assertFalse(any(record["kind"] == "admission_summary" for record in records))
                audit = validate_csv_persistence_trace(traces, data_roots=[tmp_dir])
                self.assertEqual(audit["csv_integrity_status"], "INCOMPLETE")
                self.assertEqual(audit["checked_csv_rows"], expected_rows if recover else 0)
                if recover:
                    self.assertEqual(audit["row_bytes_status"], "VERIFIED")
                    self.assertIn("csv_trace_history_incomplete", audit["csv_integrity_issues"])
                else:
                    self.assertEqual(audit["runtime_closeout_status"], "NOT_EVALUATED")
                (tmp_dir / "rv05.json").write_text(json.dumps({
                    "recover": recover, "v2": v2, "receipts": receipts,
                    "pending_before_stop": before["csv_persistence_outcomes"],
                    "pending_after_stop": final["csv_persistence_outcomes"], "stop_succeeded": closed,
                    "data_sha256_before_retry": {path.name: hashlib.sha256(data).hexdigest()
                                                  for path, data in before_bytes.items()}, "csv_audit": audit,
                }, indent=2) + "\n", encoding="utf-8")

    def test_csv_trace_binds_canonical_output_content(self) -> None:
        with self.create_temp_dir() as tmp_dir:
            service = self.create_service(tmp_dir, True, csv_v2_enabled=True)
            service.start()
            try:
                receipts = []
                for index in range(2):
                    data = self.create_data(f"2026-03-09T07:20:25.{index}00", 30.0 + index)
                    data.Die_ID = '금형,"A"\n😀'
                    receipts.append(service.enqueue_detailed(data))
            finally:
                closed = service.stop(timeout_sec=5)
            self.assertTrue(closed)
            records = [json.loads(line) for path in tmp_dir.rglob("*.trace.jsonl")
                       for line in path.read_text(encoding="utf-8").splitlines()[1:]]
            evidence = [record for record in records if record["kind"] == "csv_row_data"]
            self.assertEqual(len(evidence), 4)
            for record in evidence:
                path = Path(record["file_path"])
                contents = path.read_bytes()
                start, length = record["row_byte_offset"], record["row_byte_length"]
                values = list(csv.reader(io.StringIO(contents[start:start + length].decode("utf-8-sig"))))
                self.assertEqual(len(values), 1)
                canonical = {"contract_version": "CSV_ROW_CONTENT_V1",
                             "columns": self.read_rows(path)[0], "values": values[0]}
                expected = hashlib.sha256(json.dumps(canonical, ensure_ascii=False, allow_nan=False,
                                                    sort_keys=True, separators=(",", ":")).encode("utf-8")).hexdigest()
                self.assertEqual(record.get("output_payload_hash"), expected,
                                 "CSV evidence lacks the canonical output column/value identity")
                self.assertEqual(record.get("output_contract_version"), "CSV_ROW_CONTENT_V1")
                receipt = next(item for item in receipts if item["producer_seq"] == record["producer_seq"])
                self.assertEqual(record["source_payload_hash"], receipt["source_payload_hash"])
                self.assertNotEqual(record["source_payload_hash"], record["output_payload_hash"])

    def test_application_container_csv_seals_and_restores_verified_legacy_segments(self) -> None:
        from scripts.persistence_trace_container import iter_sealed_frames
        with self.create_temp_dir() as tmp_dir, _override_test_env(
                "SFL_PERSISTENCE_TRACE_FORMAT", "container-v2"):
            service = self.create_service(tmp_dir, True, csv_v2_enabled=True)
            service.start()
            try:
                for index in range(3):
                    result = service.enqueue_detailed(self.create_data(f"2026-03-09T07:20:25.{index}00", 30.0 + index))
                    self.assertEqual(result["status"], "ACCEPTED")
            finally:
                self.assertTrue(service.stop(timeout_sec=5))
            trace = service._persistence_trace
            self.assertEqual(trace.snapshot()["trace_format"], "container-v2")
            self.assertFalse((trace.root / ".container-owner").exists())
            self.assertEqual(list(trace.root.glob("*.open")), [])
            recovery_dir = tmp_dir / "restored"
            recovery_dir.mkdir()
            restored = []
            for path in sorted(trace.root.glob("*.tracepack")):
                for ordinal, payload in iter_sealed_frames(path):
                    target = recovery_dir / f"{ordinal:08}.trace.jsonl"
                    target.write_bytes(payload)
                    restored.append(target)
            self.assertTrue(restored)
            verdict = validate_csv_persistence_trace(restored, data_roots=[tmp_dir])
            self.assertEqual(verdict["csv_integrity_status"], "VERIFIED", verdict)
            direct = validate_csv_persistence_trace(sorted(trace.root.glob("*.tracepack")), data_roots=[tmp_dir])
            self.assertEqual(direct, verdict)

    def test_application_container_csv_seal_failure_prevents_clean_restart(self) -> None:
        from scripts.persistence_trace_container import TraceContainerWriter
        with self.create_temp_dir() as tmp_dir, _override_test_env(
                "SFL_PERSISTENCE_TRACE_FORMAT", "container-v2"):
            service = self.create_service(tmp_dir, True)
            service.start()
            self.assertEqual(service.enqueue_detailed(
                self.create_data("2026-03-09T07:20:25.000", 30.0))["status"], "ACCEPTED")
            with patch.object(TraceContainerWriter, "_seal_file", side_effect=OSError("synthetic seal failure")):
                self.assertFalse(service.stop(timeout_sec=5))
            trace = service._persistence_trace
            self.assertTrue(trace.snapshot()["manual_recovery_required"])
            self.assertEqual(len(list(trace.root.glob("*.open"))), 1)
            self.assertTrue((trace.root/".container-owner").exists())
            with self.assertRaises(RuntimeError):
                service.start()

    def test_application_container_csv_checkpoint_failure_keeps_written_row_pending(self) -> None:
        from scripts import persistence_trace_container as container
        original_confirm = container.TraceContainerWriter._confirm_publication
        original_write = container._write_all
        failed = threading.Event()

        def fail_slot(handle, body):
            if Path(handle.name).name == '.container-owner':
                failed.set()
                raise OSError('synthetic csv evidence checkpoint failure')
            return original_write(handle, body)

        def confirm_publication(trace, segment, publication):
            if any(json.loads(record).get('kind') == 'csv_row_data' for record in segment.records):
                with patch.object(container, '_write_all', fail_slot):
                    return original_confirm(trace, segment, publication)
            return original_confirm(trace, segment, publication)

        with self.create_temp_dir() as tmp_dir, _override_test_env(
                "SFL_PERSISTENCE_TRACE_FORMAT", "container-v2"):
            service = self.create_service(tmp_dir, True)
            with patch.object(container.TraceContainerWriter, '_confirm_publication', confirm_publication):
                service.start()
                self.assertEqual(service.enqueue_detailed(
                    self.create_data('2026-03-09T07:20:25.000', 30.0))['status'], 'ACCEPTED')
                self.assertFalse(service.stop(timeout_sec=5))
            self.assertTrue(failed.is_set())
            rows = self.read_rows(self.list_v1_files(tmp_dir)[0])
            self.assertEqual([float(row[3]) for row in rows[1:]], [30.0])
            state = service.get_runtime_state()
            self.assertEqual(state['pending_event_count'], 1)
            self.assertEqual(state['csv_persistence_outcomes']['fully_committed_event_count'], 0)
            self.assertEqual(state['csv_persistence_outcomes']['outstanding_event_count'], 1)
            self.assertGreaterEqual(state['persistence_trace']['pending_records'], 1)
            self.assertTrue(state['persistence_trace']['manual_recovery_required'])

    def test_application_container_csv_worker_exception_releases_unsealed_handle(self) -> None:
        with self.create_temp_dir() as tmp_dir, _override_test_env(
                "SFL_PERSISTENCE_TRACE_FORMAT", "container-v2"):
            service = self.create_service(tmp_dir, True)
            service._begin_persistence_trace(service._write_settings())
            trace = service._persistence_trace
            self.assertTrue(trace.flush(force=True))
            active, = trace.root.glob("*.open")
            before = active.read_bytes()
            with patch.object(service, "_run_csv_loop", side_effect=RuntimeError("synthetic worker exception")):
                with self.assertRaisesRegex(RuntimeError, "synthetic worker exception"):
                    service._loop()
            self.assertTrue(service._trace_boundary_failed)
            self.assertFalse(service._shutdown_flush_succeeded)
            self.assertTrue(trace.snapshot()["manual_recovery_required"])
            self.assertIsNone(trace._held_handle)
            self.assertEqual(active.read_bytes(), before)
            self.assertTrue((trace.root/".container-owner").exists())

    def test_restart_refuses_unresolved_csv_outputs(self) -> None:
        with self.create_temp_dir() as tmp_dir:
            service = self.create_service(tmp_dir, True)
            original_open = Path.open

            class FailedDataFile:
                def __init__(self, handle):
                    self.handle = handle
                    self.writes = 0

                def __getattr__(self, name):
                    return getattr(self.handle, name)

                def write(self, text):
                    self.writes += 1
                    if self.writes > 1:
                        raise OSError("injected permanent CSV data write failure")
                    return self.handle.write(text)

            def open_file(path, mode="r", *args, **kwargs):
                handle = original_open(path, mode, *args, **kwargs)
                if mode == "a" and path.suffix == ".csv" and path.name.startswith("Factory_Integrated_Log"):
                    return FailedDataFile(handle)
                return handle

            with patch.object(Path, "open", open_file):
                service.start()
                try:
                    service.enqueue_detailed(self.create_data("2026-03-09T07:20:25.000", 33.0))
                    self.assertFalse(service.stop(timeout_sec=5))
                    before = service.get_runtime_state()
                    self.assertEqual(before["pending_event_count"], 1)
                    self.assertEqual(before["persistence_trace"]["pending_records"], 0)
                    with self.assertRaisesRegex(RuntimeError, "CSV.*unresolved",
                                                msg="restart accepted unresolved CSV outputs"):
                        service.start()
                    after = service.get_runtime_state()
                    self.assertEqual(after["admission_summary"], before["admission_summary"])
                    self.assertEqual(after["csv_persistence_outcomes"], before["csv_persistence_outcomes"])
                    self.assertEqual(after["pending_payload_bytes"], before["pending_payload_bytes"])
                finally:
                    service.stop(timeout_sec=5)

    def test_csv_sink_outcomes_do_not_complete_a_partially_saved_event(self) -> None:
        with self.create_temp_dir() as tmp_dir:
            service = self.create_service(tmp_dir, True, csv_v2_enabled=True)
            allow_v2, failed = threading.Event(), threading.Event()
            original_open = Path.open

            class FailingV2File:
                def __init__(self, handle):
                    self.handle = handle

                def __getattr__(self, name):
                    return getattr(self.handle, name)

                def write(self, text):
                    # A retry can reopen a file whose header is already present.
                    if self.handle.tell() > 0 and not allow_v2.is_set():
                        failed.set()
                        raise OSError("injected v2-only write failure")
                    return self.handle.write(text)

            def open_file(path, mode="r", *args, **kwargs):
                handle = original_open(path, mode, *args, **kwargs)
                if mode == "a" and path.suffix == ".csv" and path.name.startswith("Factory_Integrated_Log_v2"):
                    return FailingV2File(handle)
                return handle

            with patch.object(Path, "open", open_file):
                service.start()
                try:
                    receipt = service.enqueue_detailed(self.create_data("2026-03-09T07:20:25.000", 33.0))
                    self.assertEqual(receipt["required_sinks"], ("csv_v1", "csv_v2"))
                    self.assertTrue(failed.wait(5))
                    deadline = time.monotonic() + 5
                    committed_v1 = []
                    while time.monotonic() < deadline:
                        records = [json.loads(line) for path in tmp_dir.rglob("*.trace.jsonl")
                                   for line in path.read_text(encoding="utf-8").splitlines()]
                        committed_v1 = [record for record in records if record.get("kind") == "csv_row_data"
                                        and record["sink_id"] == "csv_v1"]
                        if committed_v1 and not service.get_runtime_state()["csv_evidence_pending_by_sink"]["csv_v1"]:
                            break
                        time.sleep(.01)
                    self.assertEqual(len(committed_v1), 1)
                    v1_path, = self.list_v1_files(tmp_dir)
                    self.assertEqual(len(self.read_rows(v1_path)), 2)
                    v1_before_recovery = v1_path.read_bytes()
                    outcomes = service.get_runtime_state().get("csv_persistence_outcomes")
                    self.assertIsNotNone(outcomes, "partially saved CSV outputs have no separate outcome accounting")
                    self.assertEqual(outcomes["accepted_event_count"], 1)
                    self.assertEqual(outcomes["fully_committed_event_count"], 0)
                    self.assertEqual(outcomes["outstanding_event_count"], 1)
                    self.assertEqual(outcomes["sinks"]["csv_v1"],
                                     {"accepted_count": 1, "committed_count": 1, "failed_count": 0, "outstanding_count": 0})
                    self.assertEqual(outcomes["sinks"]["csv_v2"],
                                     {"accepted_count": 1, "committed_count": 0, "failed_count": 0, "outstanding_count": 1})
                    self.assertTrue(outcomes["counts_reconciled"])
                    self.assertTrue(outcomes["current_state_counts_reconciled"])
                    self.assertEqual(outcomes["current_state_counts"]["csv_v1"], {
                        "COMMITTED": 1, "DATA_WRITTEN_EVIDENCE_PENDING": 0, "RECOVERY_PENDING": 0,
                        "UNCERTAIN": 0, "PENDING": 0, "FAILED": 0,
                    })
                    self.assertEqual(outcomes["current_state_counts"]["csv_v2"], {
                        "COMMITTED": 0, "DATA_WRITTEN_EVIDENCE_PENDING": 0, "RECOVERY_PENDING": 1,
                        "UNCERTAIN": 0, "PENDING": 0, "FAILED": 0,
                    })
                    partial = outcomes
                finally:
                    allow_v2.set()
                    closed = service.stop(timeout_sec=5)
            self.assertFalse(closed, "recovery erased the prior v2 write failure")
            outcomes = service.get_runtime_state()["csv_persistence_outcomes"]
            self.assertEqual(outcomes["fully_committed_event_count"], 1)
            self.assertEqual(outcomes["failed_event_count"], 0)
            self.assertEqual(outcomes["outstanding_event_count"], 0)
            self.assertTrue(outcomes["counts_reconciled"])
            for sink in ("csv_v1", "csv_v2"):
                self.assertEqual(outcomes["sinks"][sink],
                                 {"accepted_count": 1, "committed_count": 1, "failed_count": 0, "outstanding_count": 0})
                self.assertEqual(outcomes["current_state_counts"][sink], {
                    "COMMITTED": 1, "DATA_WRITTEN_EVIDENCE_PENDING": 0, "RECOVERY_PENDING": 0,
                    "UNCERTAIN": 0, "PENDING": 0, "FAILED": 0,
                })
            self.assertEqual(self.list_v1_files(tmp_dir), [v1_path])
            self.assertEqual(v1_path.read_bytes(), v1_before_recovery)
            v2_path, = self.list_v2_files(tmp_dir)
            self.assertEqual(len(self.read_rows(v2_path)), 2)
            traces = sorted(tmp_dir.rglob("*.trace.jsonl"))
            saved = [record for path in traces for record in map(json.loads, path.read_text(encoding="utf-8").splitlines())
                     if record.get("kind") == "csv_row_data"]
            self.assertCountEqual([(record["producer_seq"], record["sink_id"]) for record in saved],
                                  [(receipt["producer_seq"], "csv_v1"), (receipt["producer_seq"], "csv_v2")])
            with self.create_temp_dir() as audit_dir:
                output = audit_dir / "audit"
                command = [sys.executable, str(_TEST_ROOT / "scripts/validate_persistence_outputs.py"),
                           "--csv-root", str(tmp_dir), "--output-dir", str(output)]
                for path in traces:
                    command.extend(("--csv-trace", str(path)))
                independent = subprocess.run(command, capture_output=True, text=True, check=False, timeout=30)
                self.assertEqual(independent.returncode, 1, independent.stderr)
                report = json.loads((output / "summary.json").read_bytes())
            self.assertEqual((report["status"], report["gates"]["csv"]), ("FAIL", "FAIL"))
            self.assertIn("recorded_csv_write_failure", report["csv"]["csv_integrity_issues"])
            self.assertEqual(report["csv"]["checked_csv_rows"], 2)
            self.assertEqual(report["csv"]["row_bytes_status"], "VERIFIED")
            (tmp_dir / "rv03.json").write_text(json.dumps({
                "receipt": receipt, "partial": partial, "after_retry": outcomes, "stop_succeeded": closed,
                "v1_sha256_before_retry": hashlib.sha256(v1_before_recovery).hexdigest(),
                "validator_command": command, "validator_exit": independent.returncode,
                "validator_report": report,
            }, indent=2) + "\n", encoding="utf-8")

    def test_rejection_only_activation_keeps_its_original_trace_destination(self) -> None:
        with self.create_temp_dir() as tmp_dir:
            original_dir, later_dir = tmp_dir / "original", tmp_dir / "later"
            service = self.create_service(original_dir, False)
            invalid = self.create_data("2026-03-09T07:20:25.000", 30.0)
            invalid.Press = float("nan")
            service.start()
            try:
                # Allow the initially disabled worker to enter its idle queue wait.
                time.sleep(.3)
                self.assertIsNone(service.get_runtime_state()["persistence_trace"])
                service.apply_config(auto_save=True)
                refused = service.enqueue_detailed(invalid)
                service.apply_config(auto_save=False, log_path=later_dir)
            finally:
                closed = service.stop(timeout_sec=5)
            records = [json.loads(line) for path in original_dir.rglob("*.trace.jsonl")
                       for line in path.read_text(encoding="utf-8").splitlines()]
            ranges = [record for record in records if record.get("kind") == "admission_rejection_range"]
            self.assertEqual(len(ranges), 1, "rejection-only activation lost its original trace destination")
            self.assertTrue(closed)
            self.assertEqual(ranges[0]["first_producer_seq"], refused["producer_seq"])
            self.assertEqual(ranges[0]["config_generation"], refused["config_generation"])
            self.assertFalse(list(later_dir.rglob("*.trace.jsonl")))
            self.assertFalse(self.list_v1_files(original_dir))
            summary = next(record for record in records if record.get("kind") == "admission_summary")
            self.assertEqual(summary["committed_rejection_count"], 1)
            self.assertEqual(summary["pending_rejection_count"], 0)

    def test_csv_shutdown_preserves_incomplete_admission_summary(self) -> None:
        with self.create_temp_dir() as tmp_dir:
            service = self.create_service(tmp_dir, True)
            invalid = self.create_data("2026-03-09T07:20:25.000", 30.0)
            invalid.Press = float("nan")
            with patch("backend.FacilityData.persistence_trace.ADMISSION_REJECTION_RANGE_LIMIT", 1), \
                 patch("backend.FacilityData.persistence_trace.TRACE_FLUSH_INTERVAL_SEC", 3600):
                service.start()
                try:
                    receipts = []
                    for _ in range(3):
                        service.apply_config(auto_save=True)
                        receipts.append(service.enqueue_detailed(invalid))
                finally:
                    closed = service.stop(timeout_sec=5)
            records = [json.loads(line) for path in sorted(tmp_dir.rglob("*.trace.jsonl"))
                       for line in path.read_text(encoding="utf-8").splitlines()]
            summaries = [record for record in records if record.get("kind") == "admission_summary"]
            self.assertEqual(len(summaries), 1, "CSV shutdown did not persist its incomplete admission summary")
            summary = summaries[0]
            self.assertFalse(closed)
            self.assertEqual(summary["contract_version"], "CSV_ADMISSION_SUMMARY_V1")
            self.assertEqual(summary["coverage"], "PRODUCER_ADMISSION_COUNTS_ONLY")
            self.assertEqual(summary["admission_evidence_status"], "INCOMPLETE")
            self.assertEqual(summary["produced_count"], 3)
            self.assertEqual(summary["rejected_count"], 3)
            self.assertEqual(summary["accepted_count"], 0)
            self.assertEqual(summary["excluded_count"], 0)
            self.assertEqual(summary["pending_rejection_count"], 0)
            self.assertEqual(summary["committed_rejection_count"], 1)
            self.assertEqual(summary["omitted_rejection_count"], 2)
            self.assertEqual(summary["first_omitted_producer_seq"], receipts[1]["producer_seq"])
            self.assertEqual(summary["last_omitted_producer_seq"], receipts[2]["producer_seq"])
            self.assertTrue(summary["details_incomplete"])
            self.assertEqual(records[-1]["kind"], "admission_summary")
            self.assertEqual(len([record for record in records if record.get("kind") == "admission_rejection_range"]), 1)

    def test_rejected_csv_admissions_survive_trace_failure_and_commit_once(self) -> None:
        with self.create_temp_dir() as tmp_dir:
            service = self.create_service(tmp_dir, True)
            invalid = self.create_data("2026-03-09T07:20:25.000", 30.0)
            invalid.Press = float("nan")
            allow_publish = threading.Event()
            original_replace = Path.replace

            def replace(path, target):
                if str(target).endswith(".trace.jsonl") and not allow_publish.is_set():
                    raise OSError("injected rejection evidence publication failure")
                return original_replace(path, target)

            with patch.object(Path, "replace", replace):
                service.start()
                try:
                    receipts = [service.enqueue_detailed(invalid), service.enqueue_detailed(invalid)]
                    deadline = time.monotonic() + 5
                    while time.monotonic() < deadline:
                        state = service.get_runtime_state()
                        if state["persistence_trace"] and state["persistence_trace"]["failure_count"]:
                            break
                        time.sleep(.01)
                    self.assertGreater(state["persistence_trace"]["failure_count"], 0)
                    self.assertEqual(state["admission_summary"]["pending_rejection_count"], 2)
                    self.assertEqual(state["admission_summary"]["committed_rejection_count"], 0)
                    allow_publish.set()
                    deadline = time.monotonic() + 5
                    while time.monotonic() < deadline:
                        state = service.get_runtime_state()
                        if state["admission_summary"]["committed_rejection_count"] == 2:
                            break
                        time.sleep(.01)
                    self.assertEqual(state["admission_summary"]["committed_rejection_count"], 2,
                                     "rejected admission evidence was not committed after storage recovered")
                    receipts.append(service.enqueue_detailed(invalid))
                finally:
                    allow_publish.set()
                    closed = service.stop(timeout_sec=5)
            self.assertFalse(closed, "recovery erased the prior trace failure")
            summary = service.get_runtime_state()["admission_summary"]
            self.assertEqual(summary["pending_rejection_count"], 0)
            self.assertEqual(summary["committed_rejection_count"], 3)
            records = [json.loads(line) for path in tmp_dir.rglob("*.trace.jsonl")
                       for line in path.read_text(encoding="utf-8").splitlines()]
            ranges = [record for record in records if record.get("kind") == "admission_rejection_range"]
            saved = {sequence: record for record in ranges
                     for sequence in range(record["first_producer_seq"], record["last_producer_seq"] + 1)}
            self.assertEqual(sorted(saved), [receipt["producer_seq"] for receipt in receipts])
            self.assertEqual(sum(record["last_producer_seq"] - record["first_producer_seq"] + 1
                                 for record in ranges), len(receipts))
            for receipt in receipts:
                self.assertEqual(saved[receipt["producer_seq"]]["status"], receipt["status"])
                self.assertEqual(saved[receipt["producer_seq"]]["reason"], receipt["reason"])
                self.assertEqual(saved[receipt["producer_seq"]]["config_generation"], receipt["config_generation"])

    def test_policy_exclusion_evidence_waits_for_publish_and_preserves_failures(self) -> None:
        for recover in (False, True):
            with self.subTest(recover=recover), self.create_temp_dir() as tmp_dir:
                service = self.create_service(tmp_dir, True)
                release, failed = threading.Event(), threading.Event()
                original_replace = Path.replace

                def blocked_publish(path, target):
                    if str(target).endswith(".trace.jsonl") and not release.is_set():
                        failed.set()
                        raise OSError("policy exclusion evidence unavailable")
                    return original_replace(path, target)

                with patch.object(Path, "replace", blocked_publish):
                    service.start()
                    try:
                        deadline = time.monotonic() + 5
                        while service.get_runtime_state()["persistence_trace"] is None and time.monotonic() < deadline:
                            time.sleep(.01)
                        self.assertIsNotNone(service.get_runtime_state()["persistence_trace"])
                        service.apply_config(auto_save=False)
                        receipts = [service.enqueue_detailed(self.create_data("2026-03-09T07:20:25.000", value))
                                    for value in (30.0, 31.0)]
                        self.assertEqual([receipt["status"] for receipt in receipts], ["DISABLED", "DISABLED"])
                        self.assertTrue(failed.wait(5))
                        waiting = service.get_runtime_state()["admission_summary"]
                        self.assertEqual(waiting["pending_exclusion_count"], 2)
                        self.assertEqual(waiting["committed_exclusion_count"], 0)
                        self.assertEqual(waiting["rejected_count"], 0)
                        if recover:
                            release.set()
                            deadline = time.monotonic() + 5
                            while time.monotonic() < deadline:
                                if service.get_runtime_state()["admission_summary"]["pending_exclusion_count"] == 0:
                                    break
                                time.sleep(.01)
                            self.assertEqual(service.get_runtime_state()["admission_summary"]["committed_exclusion_count"], 2)
                        self.assertFalse(service.stop(timeout_sec=5))
                        if not recover:
                            with self.assertRaises(RuntimeError):
                                service.start()
                    finally:
                        release.set()
                        service.stop(timeout_sec=5)
                records = [json.loads(line) for path in tmp_dir.rglob("*.trace.jsonl")
                           for line in path.read_text(encoding="utf-8").splitlines()[1:]]
                exclusions = [record for record in records if record.get("kind") == "admission_exclusion_range"]
                self.assertFalse(any(record.get("kind") == "admission_rejection_range" for record in records))
                self.assertFalse(list(tmp_dir.rglob("*.csv")))
                if recover:
                    self.assertEqual(sum(record["last_producer_seq"] - record["first_producer_seq"] + 1
                                         for record in exclusions), 2)
                    ids = {seq for record in exclusions for seq in range(record["first_producer_seq"], record["last_producer_seq"] + 1)}
                    self.assertEqual(ids, {receipt["producer_seq"] for receipt in receipts})
                    summary = next(record for record in records if record.get("kind") == "admission_summary")
                    self.assertEqual(summary["committed_exclusion_count"], 2)
                    self.assertEqual(summary["committed_rejection_count"], 0)
                    self.assertGreater(summary["trace_failure_count"], 0)
                    self.assertEqual(summary["data_integrity_status"], "NOT_EVALUATED")
                else:
                    self.assertEqual(exclusions, [])
                    self.assertFalse(any(record.get("kind") == "admission_summary" for record in records))
                    self.assertEqual(service.get_runtime_state()["admission_summary"]["pending_exclusion_count"], 2)

    def test_admission_summary_tracks_only_active_producer_generation(self) -> None:
        with self.create_temp_dir() as tmp_dir:
            service = self.create_service(tmp_dir, False)
            valid = self.create_data("2026-03-09T07:20:25.000", 33.0)
            invalid = self.create_data("2026-03-09T07:20:25.000", 30.0)
            invalid.Press = float("nan")
            before = service.enqueue_detailed(valid)
            self.assertEqual(before["status"], "REJECTED_CLOSED")
            service.start()
            try:
                receipts = [service.enqueue_detailed(valid), service.enqueue_detailed(valid)]
                service.apply_config(auto_save=True)
                receipts.extend([service.enqueue_detailed(invalid), service.enqueue_detailed(invalid),
                                 service.enqueue_detailed(valid), service.enqueue_detailed(invalid),
                                 service.enqueue_detailed(self.create_data("2026-03-09T07:20:26.000", 34.0))])
            finally:
                service.stop(timeout_sec=5)
            after = service.enqueue_detailed(valid)
            self.assertEqual(after["status"], "REJECTED_CLOSED")
            records = [json.loads(line) for path in tmp_dir.rglob("*.trace.jsonl")
                       for line in path.read_text(encoding="utf-8").splitlines()[1:]]
            exclusions = [record for record in records if record.get("kind") == "admission_exclusion_range"]
            self.assertEqual(len(exclusions), 1, "policy exclusions have no durable producer-ID range")
            self.assertEqual(exclusions[0]["first_producer_seq"], receipts[0]["producer_seq"])
            self.assertEqual(exclusions[0]["last_producer_seq"], receipts[1]["producer_seq"])
            self.assertEqual(exclusions[0]["status"], "DISABLED")
            self.assertEqual(exclusions[0]["reason"], "auto_save_disabled")
            self.assertEqual(exclusions[0]["config_generation"], receipts[0]["config_generation"])
            summary = service.get_runtime_state().get("admission_summary", {})
            self.assertEqual(summary.get("produced_count"), 7,
                             "active admission outcomes were not accounted by producer generation")
            self.assertEqual(summary["accepted_count"], 2)
            self.assertEqual(summary["excluded_count"], 2)
            self.assertEqual(summary["rejected_count"], 3)
            self.assertEqual(summary["outcome_counts"], {"DISABLED": 2, "INVALID": 3, "ACCEPTED": 2})
            self.assertEqual(summary["after_producer_seq"], before["producer_seq"])
            self.assertEqual(summary["last_producer_seq"], receipts[-1]["producer_seq"])
            self.assertEqual(summary["rejection_range_count"], 0)
            self.assertEqual(summary["pending_rejection_count"], 0)
            self.assertEqual(summary["committed_rejection_count"], 3)
            self.assertEqual(summary["committed_exclusion_count"], 2)
            self.assertEqual(summary["pending_exclusion_count"], 0)
            self.assertFalse(summary["details_incomplete"])
            outcomes = service.get_runtime_state()["csv_persistence_outcomes"]
            self.assertEqual(outcomes["accepted_event_count"], 2)
            self.assertEqual(outcomes["fully_committed_event_count"], 2)
            self.assertEqual(outcomes["sinks"]["csv_v2"],
                             {"accepted_count": 0, "committed_count": 0, "failed_count": 0, "outstanding_count": 0})
            self.assertTrue(outcomes["counts_reconciled"])
            rows = [row for path in self.list_v1_files(tmp_dir) for row in self.read_rows(path)[1:]]
            self.assertEqual([float(row[3]) for row in rows], [33., 34.])
            service.start()
            try:
                resumed = service.enqueue_detailed(valid)
            finally:
                service.stop(timeout_sec=5)
            current = service.get_runtime_state()["admission_summary"]
            self.assertEqual(current["produced_count"], 1)
            self.assertEqual(current["outcome_counts"], {"ACCEPTED": 1})
            self.assertEqual(current["after_producer_seq"], after["producer_seq"])
            self.assertEqual(current["last_producer_seq"], resumed["producer_seq"])
            self.assertEqual(current["rejection_range_count"], 0)
            self.assertEqual(summary["produced_count"], 7)
            outcomes = service.get_runtime_state()["csv_persistence_outcomes"]
            self.assertEqual(outcomes["accepted_event_count"], 1)
            self.assertEqual(outcomes["fully_committed_event_count"], 1)
            self.assertEqual(outcomes["sinks"]["csv_v1"]["committed_count"], 1)
            self.assertTrue(outcomes["counts_reconciled"])

    def test_trace_capacity_blocks_new_csv_admission_until_recovered(self) -> None:
        with self.create_temp_dir() as tmp_dir:
            service = self.create_service(tmp_dir, True)
            entered, release, allow_publish = threading.Event(), threading.Event(), threading.Event()
            original_open, original_replace = Path.open, Path.replace

            def held_open(path, mode="r", *args, **kwargs):
                if path.suffix == ".csv" and mode == "a":
                    entered.set()
                    if not release.wait(5):
                        raise TimeoutError("trace capacity test did not release CSV initialization")
                return original_open(path, mode, *args, **kwargs)

            def fail_trace(source, target):
                if str(target).endswith(".trace.jsonl") and not allow_publish.is_set():
                    raise OSError("injected full trace publication failure")
                return original_replace(source, target)

            with patch("backend.FacilityData.persistence_trace.TRACE_SEGMENT_RECORD_LIMIT", 4), \
                    patch.object(Path, "open", held_open), patch.object(Path, "replace", fail_trace):
                service.start()
                try:
                    receipts = [service.enqueue_detailed(self.create_data("2026-03-09T07:20:25.000", 30.0))]
                    self.assertTrue(entered.wait(2))
                    for index in range(1, 6):
                        receipts.append(service.enqueue_detailed(self.create_data(
                            f"2026-03-09T07:20:25.{index}00", 30.0 + index)))
                    self.assertTrue(all(receipt["status"] == "ACCEPTED" for receipt in receipts))
                    release.set()
                    deadline = time.monotonic() + 5
                    while time.monotonic() < deadline:
                        state = service.get_runtime_state()
                        if (state["persistence_trace"]["pending_segments"] == 2
                                and state["persistence_trace"]["admission_blocked_reason"] == "trace_segments_full"
                                and state["persistence_trace"]["failure_count"] >= 1):
                            break
                        time.sleep(.01)
                    trace_state = state["persistence_trace"]
                    self.assertEqual(trace_state["pending_segments"], 2)
                    self.assertEqual(trace_state["admission_blocked_reason"], "trace_segments_full")
                    self.assertGreaterEqual(trace_state["failure_count"], 1,
                                            "trace publication fault was never exercised")
                    # The owner may attempt the producer-start segment before
                    # four records accumulate. A publication failure seals that
                    # partial segment, so both slots can be occupied at fewer
                    # than eight records. Check the retained first segment and
                    # the full second slot while still asserting actual refusal.
                    pending_files = list(tmp_dir.rglob("*.pending"))
                    self.assertEqual(len(pending_files), 1)
                    records = [json.loads(line) for line in pending_files[0].read_text(encoding="utf-8").splitlines()]
                    self.assertEqual(records[0]["segment_id"], 1)
                    self.assertEqual(records[1]["kind"], "producer_start")
                    first_segment_records = len(records) - 1
                    self.assertGreaterEqual(first_segment_records, 1)
                    self.assertLessEqual(first_segment_records, 4)
                    self.assertEqual(trace_state["pending_records"], first_segment_records + 4)
                    self.assertEqual(state["pending_event_count"], 6)
                    refused = service.enqueue_detailed(self.create_data("2026-03-09T07:20:26.000", 40.0))
                    self.assertEqual(refused["status"], "REJECTED_LIMIT",
                                     "CSV admission ignored saturated persistence evidence")
                    self.assertEqual(refused["reason"], "trace_segments_full")
                    self.assertEqual(service.get_runtime_state()["pending_event_count"], 6)
                    allow_publish.set()
                    deadline = time.monotonic() + 5
                    while service.get_runtime_state()["pending_event_count"] and time.monotonic() < deadline:
                        time.sleep(.01)
                    self.assertEqual(service.get_runtime_state()["pending_event_count"], 0)
                    resumed = service.enqueue_detailed(self.create_data("2026-03-09T07:20:27.000", 50.0))
                    self.assertEqual(resumed["status"], "ACCEPTED")
                    self.assertGreater(resumed["producer_seq"], refused["producer_seq"])
                finally:
                    release.set()
                    allow_publish.set()
                    closed = service.stop(timeout_sec=5)
            self.assertFalse(closed, "trace recovery erased earlier persistence failures")
            self.assertEqual([float(row[3]) for row in self.read_rows(self.list_v1_files(tmp_dir)[0])[1:]],
                             [30., 31., 32., 33., 34., 35., 50.])
            state = service.get_runtime_state()
            self.assertEqual(state["pending_event_count"], 0)
            self.assertEqual(state["pending_payload_bytes"], 0)
            self.assertGreaterEqual(state["persistence_trace"]["failure_count"], 1)

    def test_producer_stop_boundary_excludes_post_stop_rejections(self) -> None:
        with self.create_temp_dir() as tmp_dir:
            service = self.create_service(tmp_dir, auto_save=True)
            entered, release = threading.Event(), threading.Event()
            original_open = Path.open
            stop_results = []

            def delayed_open(path, mode="r", *args, **kwargs):
                if path.suffix == ".csv" and mode == "a":
                    entered.set()
                    if not release.wait(5):
                        raise TimeoutError("CSV boundary test did not release writer")
                return original_open(path, mode, *args, **kwargs)

            with patch.object(Path, "open", delayed_open):
                service.start()
                first = service.enqueue_detailed(self.create_data("2026-03-09T07:20:25.000", 30.0))
                self.assertTrue(entered.wait(2))
                stopper = threading.Thread(target=lambda: stop_results.append(service.stop(timeout_sec=5)))
                stopper.start()
                try:
                    deadline = time.monotonic() + 2
                    while service.running and time.monotonic() < deadline:
                        time.sleep(.01)
                    self.assertFalse(service.running)
                    late = service.enqueue_detailed(self.create_data("2026-03-09T07:20:25.100", 31.0))
                    self.assertEqual(late["status"], "REJECTED_CLOSED")
                finally:
                    release.set()
                    stopper.join(6)
            self.assertEqual(stop_results, [True])
            first_records = [json.loads(line) for path in tmp_dir.rglob("*.trace.jsonl")
                             for line in path.read_text(encoding="utf-8").splitlines()[1:]]
            stop = next(record for record in first_records if record["kind"] == "producer_stop")
            self.assertEqual(stop["final_producer_seq"], first["producer_seq"],
                             "post-stop rejection changed the closed producer interval")
            service.start()
            second = service.enqueue_detailed(self.create_data("2026-03-09T07:21:25.000", 32.0))
            self.assertTrue(service.stop(timeout_sec=5))
            all_records = [json.loads(line) for path in tmp_dir.rglob("*.trace.jsonl")
                           for line in path.read_text(encoding="utf-8").splitlines()[1:]]
            self.assertEqual(sorted(record["after_producer_seq"] for record in all_records
                                    if record["kind"] == "producer_start"), [0, late["producer_seq"]])
            self.assertEqual(sorted(record["final_producer_seq"] for record in all_records
                                    if record["kind"] == "producer_stop"), [first["producer_seq"], second["producer_seq"]])
            stored = [row for path in self.list_v1_files(tmp_dir) for row in self.read_rows(path)[1:]]
            self.assertEqual(sorted(float(row[3]) for row in stored), [30.0, 32.0])

    def read_rows(self, path: Path) -> list[list[str]]:
        with path.open("r", encoding="utf-8-sig", newline="") as handle:
            return list(csv.reader(handle))

    def list_v1_files(self, log_dir: Path) -> list[Path]:
        return sorted(
            path for path in log_dir.glob("Factory_Integrated_Log_*.csv") if "_v2_" not in path.name
        )

    def list_v2_files(self, log_dir: Path) -> list[Path]:
        return sorted(log_dir.glob("Factory_Integrated_Log_v2_*.csv"))

    def wait_for_processing(self) -> None:
        time.sleep(0.6)

    def test_csv_flush_deadline_ignores_wall_clock_rollback(self) -> None:
        entered, release = threading.Event(), threading.Event()
        original_open = Path.open
        clock, wall = [100.0], [2000.0]
        with self.create_temp_dir() as tmp_dir:
            service = self.create_service(tmp_dir, True)

            def blocked_open(path, mode="r", *args, **kwargs):
                if path.parent == tmp_dir and path.suffix == ".csv" and mode == "a":
                    entered.set()
                    if not release.wait(5):
                        raise TimeoutError("CSV clock test did not release file open")
                return original_open(path, mode, *args, **kwargs)

            with patch.object(Path, "open", blocked_open), \
                    patch("backend.FacilityData.repository.time.monotonic", side_effect=lambda: clock[0]), \
                    patch("backend.FacilityData.repository.time.time", side_effect=lambda: wall[0]):
                service.start()
                try:
                    self.assertEqual(service.enqueue_detailed(
                        self.create_data("2026-03-09T07:20:25.000", 30.0))["status"], "ACCEPTED")
                    self.assertTrue(entered.wait(2))
                    wall[0] = 1000.0
                    clock[0] = 101.0
                    release.set()
                    for _ in range(200):
                        state = service.get_runtime_state()
                        if state["last_write_at"] is not None:
                            break
                        time.sleep(.01)
                    self.assertEqual(state["last_write_at"], 1000.0,
                                     "wall-clock rollback delayed a due CSV write")
                    self.assertEqual(sum(len(self.read_rows(path)) - 1 for path in self.list_v1_files(tmp_dir)), 1)
                finally:
                    release.set()
                    closed = service.stop(timeout_sec=5)
            self.assertTrue(closed)

    def test_csv_probe_tracks_current_and_admitted_destinations(self) -> None:
        from backend.FacilityData import repository

        entered, release = threading.Event(), threading.Event()
        hold_probe, probe_entered = threading.Event(), threading.Event()
        probe_release, probe_finished = threading.Event(), threading.Event()
        original_open = Path.open
        original_probe = repository._probe_storage_directory
        with self.create_temp_dir() as tmp_dir:
            old_dir, new_dir = tmp_dir / "old", tmp_dir / "new"
            service = self.create_service(old_dir, True)

            def open_file(path, mode="r", *args, **kwargs):
                if path.parent == old_dir and path.suffix == ".csv" and mode == "a":
                    entered.set()
                    if not release.wait(5):
                        raise TimeoutError("CSV generation test did not release file open")
                return original_open(path, mode, *args, **kwargs)

            def probe_directory(directory):
                if directory == new_dir and hold_probe.is_set():
                    probe_entered.set()
                    if not probe_release.wait(5):
                        raise TimeoutError("CSV disable test did not release the directory probe")
                return original_probe(directory)

            refresh_probe = service._refresh_csv_storage_probe

            def observed_refresh():
                refresh_probe()
                if probe_entered.is_set():
                    probe_finished.set()

            with (patch.object(Path, "open", open_file),
                  patch.object(repository, "_probe_storage_directory", probe_directory),
                  patch.object(service, "_refresh_csv_storage_probe", observed_refresh)):
                service.start()
                try:
                    receipt = service.enqueue_detailed(self.create_data("2026-03-09T07:20:25.000", 30.0))
                    self.assertTrue(entered.wait(3))
                    service.apply_config(log_path=new_dir, auto_save=False)
                    retained, = service.get_runtime_state()["csv_storage_destinations"]
                    self.assertEqual(retained["config_generation"], receipt["config_generation"])
                    service.apply_config(auto_save=True, csv_v1_enabled=False, csv_v2_enabled=True)
                    states = service.get_runtime_state()["csv_storage_destinations"]
                    self.assertEqual(len(states), 2)
                    old, new = sorted(states, key=lambda state: state["config_generation"])
                    self.assertEqual(old["config_generation"], receipt["config_generation"])
                    self.assertEqual((old["sink_id"], new["sink_id"]), ("csv_v1", "csv_v2"))
                    self.assertNotEqual(old["destination_key"], new["destination_key"])
                    self.assertEqual(new["current_storage_availability"], "unknown")
                    self.assertFalse(new_dir.exists(), "configuration reader performed owner I/O")
                    release.set()
                    deadline = time.perf_counter() + 5
                    while time.perf_counter() < deadline:
                        runtime = service.get_runtime_state()
                        states = runtime["csv_storage_destinations"]
                        if (runtime["pending_event_count"] == 0 and len(states) == 1
                                and states[0]["current_storage_availability"] == "available"):
                            break
                        time.sleep(.01)
                    self.assertEqual(runtime["pending_event_count"], 0)
                    self.assertEqual(len(states), 1)
                    self.assertEqual(states[0]["config_generation"], new["config_generation"])
                    self.assertEqual(states[0]["probe_status"], "available")
                    self.assertEqual(list(new_dir.glob("*.csv")), [], "probe created synthetic CSV observations")
                    hold_probe.set()
                    self.assertTrue(probe_entered.wait(3), "new destination probe did not start")
                    service.apply_config(auto_save=False)
                    runtime = service.get_runtime_state()
                    retained, = runtime["csv_storage_destinations"]
                    self.assertEqual(
                        (retained["config_generation"], retained["sink_id"], retained["destination_key"]),
                        (new["config_generation"], new["sink_id"], new["destination_key"]),
                    )
                    self.assertEqual(runtime["csv_probe_workspace_bytes"], 128)
                    self.assertEqual(runtime["pending_event_count"], 0)
                    probe_release.set()
                    self.assertTrue(probe_finished.wait(3), "active probe did not finish")
                    runtime = service.get_runtime_state()
                    self.assertEqual(runtime["csv_storage_destinations"], [])
                    self.assertEqual(runtime["csv_probe_workspace_bytes"], 0)
                finally:
                    release.set()
                    probe_release.set()
                    closed = service.stop(timeout_sec=5)
            self.assertTrue(closed)
            csv_path, = old_dir.glob("*.csv")
            self.assertEqual(len(self.read_rows(csv_path)), 2)

    def test_csv_probe_success_does_not_clear_pending_write_recovery(self) -> None:
        original_open = Path.open
        retry_entered, release = threading.Event(), threading.Event()
        fail_write = [True]
        append_count = [0]
        with self.create_temp_dir() as tmp_dir:
            service = self.create_service(tmp_dir, True)

            class WriteFailure:
                def __init__(self, handle):
                    self.handle = handle

                def __getattr__(self, name):
                    return getattr(self.handle, name)

                def write(self, text):
                    if text.startswith("2026-") and fail_write[0]:
                        fail_write[0] = False
                        raise OSError("injected CSV failure before data bytes")
                    return self.handle.write(text)

            def open_file(path, mode="r", *args, **kwargs):
                if path.parent == tmp_dir and path.suffix == ".csv" and mode == "a":
                    append_count[0] += 1
                    if append_count[0] == 2:
                        retry_entered.set()
                        if not release.wait(5):
                            raise TimeoutError("CSV recovery test did not release retry")
                    return WriteFailure(original_open(path, mode, *args, **kwargs))
                return original_open(path, mode, *args, **kwargs)

            with patch.object(Path, "open", open_file):
                service.start()
                try:
                    for index in range(20):
                        service.enqueue(self.create_data("2026-03-09T07:20:25.000", float(index)))
                    self.assertTrue(retry_entered.wait(5))
                    failed, = service.get_runtime_state()["csv_storage_destinations"]
                    self.assertEqual(failed.get("pending_recovery_count", 0), 20,
                                     "successful directory probe erased pending CSV write recovery")
                    self.assertEqual(failed["probe_status"], "available")
                    self.assertEqual(failed["current_storage_availability"], "blocked")
                    self.assertEqual(failed["recovery_reason"], "csv_data_write_failed")
                    release.set()
                    deadline = time.perf_counter() + 5
                    while time.perf_counter() < deadline:
                        runtime = service.get_runtime_state()
                        recovered, = runtime["csv_storage_destinations"]
                        if runtime["pending_event_count"] == 0 and recovered["current_storage_availability"] == "available":
                            break
                        time.sleep(.01)
                    self.assertEqual(runtime["pending_event_count"], 0)
                    self.assertEqual(recovered["pending_recovery_count"], 0)
                    self.assertIsNone(recovered["recovery_reason"])
                    self.assertGreaterEqual(runtime["csv_write_failure_count"], 1)
                finally:
                    release.set()
                    closed = service.stop(timeout_sec=5)
            self.assertFalse(closed, "recovery erased the historical write failure")
            csv_path, = tmp_dir.glob("Factory_Integrated_Log_*.csv")
            self.assertEqual(len(self.read_rows(csv_path)), 21)

    def test_csv_file_access_failure_is_not_hidden_by_directory_probe(self) -> None:
        blocked = [False]
        attempts = []
        original_open = Path.open
        with self.create_temp_dir() as tmp_dir:
            service = self.create_service(tmp_dir, True)

            def open_file(path, mode="r", *args, **kwargs):
                if path.parent == tmp_dir and path.suffix == ".csv" and mode == "r+b":
                    attempts.append(threading.current_thread().name)
                    if blocked[0]:
                        raise PermissionError("injected existing CSV access denial")
                return original_open(path, mode, *args, **kwargs)

            def await_availability(expected):
                deadline = time.perf_counter() + 5
                state = {}
                while time.perf_counter() < deadline:
                    states = service.get_runtime_state().get("csv_storage_destinations", [])
                    state = states[0] if states else {}
                    if state.get("current_storage_availability") == expected:
                        return state
                    time.sleep(0.01)
                self.fail(f"required CSV file availability did not become {expected}: {state}")

            with patch.object(Path, "open", open_file):
                service.start()
                try:
                    for index in range(20):
                        service.enqueue(self.create_data("2026-03-09T07:20:25.000", float(index)))
                    deadline = time.perf_counter() + 5
                    while service.get_runtime_state()["pending_event_count"] and time.perf_counter() < deadline:
                        time.sleep(0.01)
                    self.assertEqual(service.get_runtime_state()["pending_event_count"], 0)
                    csv_path, = tmp_dir.glob("Factory_Integrated_Log_*.csv")
                    original = csv_path.read_bytes()
                    blocked[0] = True
                    failed = await_availability("blocked")
                    self.assertEqual(failed["probe_status"], "available")
                    self.assertEqual(failed["file_check_error"], "PermissionError")
                    self.assertGreaterEqual(failed["file_check_failure_count"], 1)
                    self.assertFalse(failed["manual_recovery_required"])
                    blocked[0] = False
                    recovered = await_availability("available")
                    self.assertEqual(recovered["file_check_scope"], "existing_csv_identity_and_access")
                    self.assertIsNone(recovered["file_check_error"])
                    self.assertGreaterEqual(recovered["file_check_failure_count"], failed["file_check_failure_count"])
                    self.assertEqual(recovered["required_file_key"], failed["required_file_key"])
                    self.assertEqual(csv_path.read_bytes(), original)
                    self.assertEqual(set(attempts), {"CSVLogger"})
                finally:
                    blocked[0] = False
                    closed = service.stop(timeout_sec=5)
            self.assertTrue(closed)
            self.assertEqual(len(self.read_rows(csv_path)), 21)

    def test_csv_probe_file_uncertainty_stays_held(self) -> None:
        original_open, original_lstat = Path.open, Path.lstat
        for fault in ("replacement", "deletion", "close"):
            with self.subTest(fault=fault), self.create_temp_dir() as tmp_dir:
                active = [False]
                service = self.create_service(tmp_dir, True)

                class CloseFailure:
                    def __init__(self, handle):
                        self.handle = handle

                    def __getattr__(self, name):
                        return getattr(self.handle, name)

                    def close(self):
                        self.handle.close()
                        raise OSError("injected CSV probe close failure")

                def open_file(path, mode="r", *args, **kwargs):
                    handle = original_open(path, mode, *args, **kwargs)
                    if active[0] and fault == "close" and path.suffix == ".csv" and mode == "r+b":
                        return CloseFailure(handle)
                    return handle

                def lstat(path, *args, **kwargs):
                    if active[0] and path.parent == tmp_dir and path.suffix == ".csv":
                        if fault == "deletion":
                            raise FileNotFoundError("injected missing CSV")
                        if fault == "replacement":
                            fields = list(original_lstat(path, *args, **kwargs))
                            fields[1] += 1
                            return os.stat_result(fields)
                    return original_lstat(path, *args, **kwargs)

                with patch.object(Path, "open", open_file), patch.object(Path, "lstat", lstat):
                    service.start()
                    try:
                        for index in range(20):
                            service.enqueue(self.create_data("2026-03-09T07:20:25.000", float(index)))
                        deadline = time.perf_counter() + 5
                        while service.get_runtime_state()["pending_event_count"] and time.perf_counter() < deadline:
                            time.sleep(.01)
                        self.assertEqual(service.get_runtime_state()["pending_event_count"], 0)
                        csv_path, = tmp_dir.glob("Factory_Integrated_Log_*.csv")
                        original = csv_path.read_bytes()
                        active[0] = True
                        deadline = time.perf_counter() + 4
                        while not service.get_runtime_state()["csv_manual_recovery_required"] and time.perf_counter() < deadline:
                            time.sleep(.01)
                        self.assertTrue(service.get_runtime_state()["csv_manual_recovery_required"])
                        active[0] = False
                        time.sleep(1.2)
                        state, = service.get_runtime_state()["csv_storage_destinations"]
                        self.assertEqual(state["current_storage_availability"], "blocked")
                        self.assertTrue(state["manual_recovery_required"])
                        self.assertEqual(csv_path.read_bytes(), original)
                        service.apply_config(auto_save=False, log_path=tmp_dir / "disabled")
                        for _ in range(2):
                            retained = service.get_runtime_state()["csv_storage_destinations"]
                            self.assertEqual(len(retained), 1, "disabled CSV lost its unresolved destination")
                            self.assertEqual(retained[0]["destination_key"], state["destination_key"])
                            self.assertEqual(retained[0]["config_generation"], state["config_generation"])
                            self.assertTrue(retained[0]["manual_recovery_required"])
                            self.assertEqual(retained[0]["current_storage_availability"], "blocked")
                            time.sleep(.25)
                        self.assertFalse((tmp_dir / "disabled").exists())
                    finally:
                        active[0] = False
                        closed = service.stop(timeout_sec=5)
                self.assertFalse(closed, "probe uncertainty was reported as a clean stop")

    def test_csv_arrivals_do_not_bypass_failed_probe_deadline(self) -> None:
        clock, attempts = [100.0], []
        original_replace = os.replace
        blocked = [True]
        with self.create_temp_dir() as tmp_dir:
            log_dir = tmp_dir / "csv"
            log_dir.mkdir()
            service = self.create_service(log_dir, True)

            def replace(source, target, *args, **kwargs):
                if Path(source).parent == log_dir and Path(source).name.startswith(".sfl-storage-probe-"):
                    attempts.append(clock[0])
                    if blocked[0]:
                        raise PermissionError("CSV probe denied while ordinary writes remain possible")
                return original_replace(source, target, *args, **kwargs)

            def wait_for(predicate):
                deadline = time.perf_counter() + 3
                while time.perf_counter() < deadline:
                    state = service.get_runtime_state()
                    if predicate(state):
                        return state
                    time.sleep(.01)
                self.fail(f"CSV state did not reach the expected boundary: {state}")

            with patch.object(os, "replace", replace), \
                    patch("backend.FacilityData.repository.time.monotonic", side_effect=lambda: clock[0]):
                service.start()
                try:
                    wait_for(lambda state: state["csv_probe_failure_count"] == 1)
                    for index in range(20):
                        service.enqueue(self.create_data("2026-03-09T07:20:25.000", 30.0 + index))
                    wait_for(lambda state: state["csv_persistence_outcomes"]["fully_committed_event_count"] == 20)
                    time.sleep(.25)
                    self.assertEqual(attempts, [100.0], "new CSV arrivals bypassed the failed probe deadline")
                    state = service.get_runtime_state()["csv_storage_destinations"][0]
                    self.assertEqual(state["next_probe_monotonic"], 101.0)
                    self.assertEqual(state["current_storage_availability"], "blocked")
                    clock[0] = 101.0
                    wait_for(lambda state: state["csv_probe_failure_count"] == 2)
                    state = service.get_runtime_state()["csv_storage_destinations"][0]
                    self.assertEqual(state["next_probe_monotonic"], 103.0)
                    blocked[0] = False
                    clock[0] = 103.0
                    final = wait_for(lambda state: state["csv_storage_destinations"][0]
                                     ["current_storage_availability"] == "available")
                    self.assertEqual(attempts, [100.0, 101.0, 103.0])
                    self.assertEqual(final["csv_probe_failure_count"], 2)
                    self.assertEqual(final["pending_event_count"], 0)
                finally:
                    blocked[0] = False
                    closed = service.stop(timeout_sec=5)
            self.assertTrue(closed)
            with next(log_dir.glob("Factory_Integrated_Log_*.csv")).open(encoding="utf-8-sig", newline="") as stream:
                rows = list(csv.DictReader(stream))
            self.assertEqual(len(rows), 20)

    def test_trace_pressure_binding_survives_csv_configuration_change(self) -> None:
        with self.create_temp_dir() as tmp_dir:
            service = self.create_service(tmp_dir / "original", True)
            service.start()
            try:
                deadline = time.perf_counter() + 4
                while time.perf_counter() < deadline:
                    state = service.get_runtime_state()["persistence_trace"]
                    if state is not None and state["current_storage_availability"] == "available":
                        break
                    time.sleep(.01)
                self.assertIsNotNone(state)
                self.assertEqual(state["current_storage_availability"], "available")
                trace = service._persistence_trace
                self.assertIsNotNone(trace)
                sample = trace.storage_pressure_sample(writer_alive=service.thread.is_alive())
                decision = StoragePressureController().evaluate([sample], now_monotonic=time.monotonic())
                self.assertEqual(decision.state, "NORMAL", "live CSV trace did not provide its bound storage state")
                records = [json.loads(line) for path in trace.root.glob("*.trace.jsonl")
                           for line in path.read_text(encoding="utf-8").splitlines()]
                start, = [record for record in records if record.get("kind") == "producer_start"]
                expected_key = hashlib.sha256(os.fsencode(os.path.normcase(os.path.abspath(trace.root)))).hexdigest()
                self.assertEqual(sample.config_generation, start["config_generation"])
                self.assertEqual(sample.destination_key, expected_key)
                self.assertEqual(sample.sink_id, "csv_trace")
                self.assertTrue(sample.enabled)
                original_binding = sample.config_generation, sample.destination_key
                service.apply_config(log_path=tmp_dir / "new-setting")
                current = service.get_runtime_state()["csv_storage_destinations"]
                self.assertTrue(any(item["config_generation"] != sample.config_generation for item in current))
                reader = threading.current_thread()
                original_open, original_stat = Path.open, Path.stat

                def read_guard(operation):
                    def guarded(path, *args, **kwargs):
                        if threading.current_thread() is reader:
                            raise AssertionError("pressure sample performed filesystem I/O")
                        return operation(path, *args, **kwargs)
                    return guarded

                with patch.object(Path, "open", read_guard(original_open)), \
                        patch.object(Path, "stat", read_guard(original_stat)):
                    changed = trace.storage_pressure_sample(writer_alive=True)
                self.assertEqual((changed.config_generation, changed.destination_key), original_binding)
                self.assertEqual(changed.count_limit, 2000)
                self.assertEqual(changed.byte_limit, 2*1024**2)
            finally:
                closed = service.stop(timeout_sec=5)
            self.assertTrue(closed)
            self.assertEqual(list((tmp_dir / "new-setting").rglob("*.trace.jsonl")), [])

    def test_trace_destination_recovers_without_data_or_ui_requests(self) -> None:
        original_replace = os.replace
        blocked, attempts = [False], []
        with self.create_temp_dir() as tmp_dir:
            service = self.create_service(tmp_dir, True)

            def replace(source, target, *args, **kwargs):
                path = Path(source)
                if path.parent.parent.name == ".sfl_trace" and path.name.startswith(".sfl-storage-probe-"):
                    attempts.append(threading.current_thread().name)
                    if blocked[0]:
                        raise PermissionError("injected trace directory replacement denial")
                return original_replace(source, target, *args, **kwargs)

            def wait_for(predicate):
                state = None
                deadline = time.perf_counter() + 4
                while time.perf_counter() < deadline:
                    state = service.get_runtime_state()["persistence_trace"]
                    if state is not None and predicate(state):
                        break
                    time.sleep(.01)
                return state

            with patch.object(os, "replace", replace):
                service.start()
                try:
                    initial = wait_for(lambda state: state["committed_segment_seq"] >= 1
                                       and state["pending_records"] == 0)
                    self.assertIsNotNone(initial)
                    self.assertEqual(initial["current_storage_availability"], "available")
                    originals = {path: path.read_bytes() for path in tmp_dir.rglob("*.trace.jsonl")}
                    self.assertTrue(originals)
                    blocked[0] = True
                    failed = wait_for(lambda state: state["current_storage_availability"] == "blocked")
                    self.assertEqual(failed["current_storage_availability"], "blocked",
                                     "idle trace destination loss was not detected")
                    self.assertEqual(failed["pending_records"], 0)
                    self.assertEqual(failed["availability_scope"], "directory_probe")
                    self.assertGreaterEqual(failed["probe_failure_count"], 1)
                    blocked[0] = False
                    recovered = wait_for(lambda state: state["current_storage_availability"] == "available")
                    self.assertEqual(recovered["current_storage_availability"], "available")
                    self.assertEqual(recovered["probe_failure_count"], failed["probe_failure_count"])
                    self.assertEqual(recovered["probe_status"], "available")
                    self.assertEqual(recovered["last_probe_error"], "PermissionError")
                    self.assertEqual(recovered["last_success_monotonic"], initial["last_success_monotonic"],
                                     "directory probe was reported as trace publication")
                    self.assertEqual(recovered["committed_segment_seq"], initial["committed_segment_seq"])
                    self.assertEqual({path: path.read_bytes() for path in originals}, originals)
                    self.assertEqual(set(attempts), {"CSVLogger"})
                    self.assertEqual(service.get_runtime_state()["pending_event_count"], 0)
                finally:
                    blocked[0] = False
                    closed = service.stop(timeout_sec=5)
            self.assertTrue(closed)
            completed_attempts = len(attempts)
            with patch.object(Path, "open", side_effect=AssertionError("snapshot opened a file")):
                self.assertEqual(service.get_runtime_state()["persistence_trace"]["pending_records"], 0)
            time.sleep(.25)
            self.assertEqual(len(attempts), completed_attempts)
            self.assertEqual(list(tmp_dir.rglob(".sfl-storage-probe-*")), [])

    def test_csv_idle_probe_pressure_keeps_original_destination_and_deadline(self) -> None:
        entered, release = threading.Event(), threading.Event()
        clock, hold = [100.0], [False]
        original_replace = os.replace
        with self.create_temp_dir() as tmp_dir:
            log_dir = tmp_dir / "csv"
            service = self.create_service(log_dir, True)

            def held_replace(source, target, *args, **kwargs):
                if hold[0] and Path(source).parent == log_dir and Path(source).name.startswith(".sfl-storage-probe-"):
                    entered.set()
                    if not release.wait(5):
                        raise TimeoutError("test did not release CSV probe")
                return original_replace(source, target, *args, **kwargs)

            with patch.object(os, "replace", held_replace), \
                    patch("backend.FacilityData.repository.time.monotonic", side_effect=lambda: clock[0]):
                service.start()
                try:
                    deadline = time.perf_counter() + 3
                    while time.perf_counter() < deadline:
                        destinations = service.get_runtime_state()["csv_storage_destinations"]
                        if destinations and destinations[0]["current_storage_availability"] == "available":
                            break
                        time.sleep(.01)
                    self.assertEqual(destinations[0]["current_storage_availability"], "available")
                    hold[0], clock[0] = True, 101.0
                    self.assertTrue(entered.wait(3))
                    sample, = [s for s in service.get_storage_pressure_samples() if s.sink_id == "csv_v1"]
                    controller = StoragePressureController()
                    self.assertEqual(controller.evaluate([sample], now_monotonic=101.25).state, "NORMAL")
                    clock[0] = 103.0
                    delayed = controller.evaluate(service.get_storage_pressure_samples()[:1], now_monotonic=103.0)
                    self.assertEqual(delayed.state, "PRESSURED", "idle CSV probe lost its original stage deadline")
                    self.assertEqual(delayed.max_stage_overdue_seconds, 2.0)
                    service.apply_config(auto_save=False, log_path=tmp_dir / "disabled")
                    with patch.object(Path, "open", side_effect=AssertionError("pressure sample opened a file")), \
                            patch.object(Path, "stat", side_effect=AssertionError("pressure sample statted a file")):
                        retained, = [s for s in service.get_storage_pressure_samples() if s.sink_id == "csv_v1"]
                    self.assertEqual((retained.config_generation, retained.destination_key),
                                     (sample.config_generation, sample.destination_key))
                    self.assertFalse(retained.enabled)
                    self.assertEqual(retained.pending_bytes, 128)
                    self.assertEqual(retained.oldest_pending_monotonic, 101.0)
                    self.assertEqual(retained.stage_due_monotonic, 101.0)
                finally:
                    release.set()
                    closed = service.stop(timeout_sec=5)
            self.assertTrue(closed)
            self.assertEqual(service.get_runtime_state()["csv_probe_workspace_bytes"], 0)
            self.assertFalse((tmp_dir / "disabled").exists())

    def test_csv_probe_cleanup_failure_requires_manual_recovery(self) -> None:
        original_unlink = Path.unlink
        clock, retained = [100.0], []
        with self.create_temp_dir() as tmp_dir:
            log_dir = tmp_dir / "csv"
            log_dir.mkdir()
            historical = log_dir / "retained.csv"
            historical.write_bytes(b"original historical bytes\n")
            service = self.create_service(log_dir, True)

            def failed_cleanup(path, *args, **kwargs):
                if path.parent == log_dir and path.name.startswith(".sfl-storage-probe-"):
                    retained.append(path)
                    raise PermissionError("injected CSV probe cleanup denial")
                return original_unlink(path, *args, **kwargs)

            with patch.object(Path, "unlink", failed_cleanup), \
                    patch("backend.FacilityData.repository.time.monotonic", side_effect=lambda: clock[0]):
                service.start()
                try:
                    deadline = time.perf_counter() + 3
                    while time.perf_counter() < deadline:
                        state = service.get_runtime_state()
                        if state["csv_probe_failure_count"]:
                            break
                        time.sleep(.01)
                    self.assertTrue(state["csv_manual_recovery_required"],
                                    "unremoved CSV probes must require manual recovery")
                    destination = state["csv_storage_destinations"][0]
                    self.assertTrue(destination["manual_recovery_required"])
                    self.assertIsNone(destination["next_probe_monotonic"])
                    receipt = service.enqueue_detailed(self.create_data("2026-03-09T07:20:25.000", 30.0))
                    self.assertEqual(receipt["status"], "REJECTED_UNAVAILABLE")
                    self.assertEqual(state["pending_event_count"], 0)
                    self.assertEqual(state["csv_probe_workspace_bytes"], 0)
                    self.assertEqual(len(retained), 1)
                    before = tuple(retained)
                    # No pending CSV file exists: the failed directory itself
                    # must survive disabling persistence and changing generation.
                    service.apply_config(auto_save=False, log_path=tmp_dir / "next")
                    clock[0] = 1000.0
                    time.sleep(.5)
                    final = service.get_runtime_state()
                    self.assertEqual(final["csv_storage_destinations"], [destination])
                    self.assertEqual(final["csv_probe_failure_count"], 1)
                    self.assertEqual(tuple(retained), before, "manual recovery generated another probe")
                    self.assertTrue(retained[0].exists())
                    self.assertEqual(historical.read_bytes(), b"original historical bytes\n")
                finally:
                    closed = service.stop(timeout_sec=5)
            self.assertFalse(closed, "unresolved probe ownership was reported as clean shutdown")
            with self.assertRaisesRegex(RuntimeError, "manual recovery"):
                service.start()

    def test_csv_storage_probe_recovers_without_arrivals(self) -> None:
        clock = [100.0]
        attempts = []
        original_replace = os.replace
        blocked = [True]
        with self.create_temp_dir() as tmp_dir:
            log_dir = tmp_dir / "csv"
            log_dir.mkdir()
            original_file = log_dir / "retained.csv"
            original_file.write_bytes(b"original historical bytes\n")
            service = self.create_service(log_dir, True)

            def replace(source, target, *args, **kwargs):
                if Path(source).parent == log_dir and Path(source).name.startswith(".sfl-storage-probe-"):
                    attempts.append((clock[0], threading.current_thread().name))
                    if blocked[0]:
                        raise PermissionError("injected CSV directory replacement denial")
                return original_replace(source, target, *args, **kwargs)

            def state_matching(predicate):
                deadline = time.perf_counter() + 3
                destinations = []
                while time.perf_counter() < deadline:
                    destinations = service.get_runtime_state().get("csv_storage_destinations", [])
                    if len(destinations) == 1 and predicate(destinations[0]):
                        return destinations[0]
                    time.sleep(0.01)
                self.fail(f"CSV destination state missing or not updated: {destinations}")

            with patch.object(os, "replace", replace), \
                    patch("backend.FacilityData.repository.time.monotonic", side_effect=lambda: clock[0]):
                service.start()
                try:
                    failed = state_matching(lambda state: state["probe_status"] == "blocked")
                    self.assertEqual(failed["next_probe_monotonic"], 101.0)
                    self.assertEqual(failed["probe_failure_count"], 1)
                    self.assertEqual(failed["sink_id"], "csv_v1")
                    self.assertEqual(failed["probe_scope"], "directory_only")
                    self.assertEqual(attempts, [(100.0, "CSVLogger")])
                    blocked[0] = False
                    clock[0] = 100.5
                    time.sleep(0.25)
                    self.assertEqual(len(attempts), 1, "probe bypassed its retry deadline")
                    clock[0] = 101.0
                    recovered = state_matching(lambda state: state["probe_status"] == "available")
                    self.assertEqual(recovered["probe_failure_count"], 1)
                    self.assertEqual(recovered["last_probe_success_monotonic"], 101.0)
                    self.assertEqual(recovered["retry_delay_sec"], 1.0)
                    with patch.object(Path, "open", side_effect=AssertionError("snapshot opened a file")), \
                            patch.object(Path, "stat", side_effect=AssertionError("snapshot stated a file")):
                        self.assertEqual(service.get_runtime_state()["csv_storage_destinations"], [recovered])
                    self.assertEqual(service.get_runtime_state()["pending_event_count"], 0)
                finally:
                    closed = service.stop(timeout_sec=5)
            self.assertTrue(closed)
            self.assertEqual(original_file.read_bytes(), b"original historical bytes\n")
            self.assertEqual(list(log_dir.glob(".sfl-storage-probe-*")), [])

    def test_csv_pending_deadline_survives_queue_and_config_change(self) -> None:
        entered, release = threading.Event(), threading.Event()
        original_open = Path.open
        clock = [100.0]
        with self.create_temp_dir() as tmp_dir:
            old_dir, new_dir = tmp_dir / "before", tmp_dir / "after"
            old_dir.mkdir()
            new_dir.mkdir()
            service = self.create_service(old_dir, True)
            service.queue.maxsize = 3

            def blocked_open(path, mode="r", *args, **kwargs):
                if path.parent == old_dir and path.suffix == ".csv" and mode == "a":
                    entered.set()
                    if not release.wait(5):
                        raise TimeoutError("CSV deadline test did not release file open")
                return original_open(path, mode, *args, **kwargs)

            with patch.object(Path, "open", blocked_open), \
                    patch("backend.FacilityData.repository.time.monotonic", side_effect=lambda: clock[0]):
                service.start()
                try:
                    first = service.enqueue_detailed(self.create_data("2026-03-09T07:20:25.000", 30.0))
                    self.assertTrue(entered.wait(2))
                    clock[0] = 100.5
                    second = service.enqueue_detailed(self.create_data("2026-03-09T07:20:25.100", 31.0))
                    service.apply_config(log_path=new_dir)
                    clock[0] = 100.75
                    third = service.enqueue_detailed(self.create_data("2026-03-09T07:20:25.200", 32.0))
                    self.assertTrue(all(item["status"] == "ACCEPTED" for item in (first, second, third)))
                    # A health read must not open/stat files or wait for the held writer.
                    with patch.object(Path, "open", side_effect=AssertionError("snapshot performed file I/O")):
                        stages = service.get_runtime_state().get("csv_pending_data_stages", [])
                    self.assertEqual(len(stages), 2, "CSV data-stage clocks are missing")
                    old, new = sorted(stages, key=lambda item: item["config_generation"])
                    self.assertEqual(old["config_generation"], first["config_generation"])
                    self.assertEqual((old["pending_count"], old["oldest_pending_monotonic"],
                                      old["stage_due_monotonic"]), (2, 100.0, 101.0))
                    self.assertEqual(new["config_generation"], third["config_generation"])
                    self.assertEqual((new["pending_count"], new["oldest_pending_monotonic"],
                                      new["stage_due_monotonic"]), (1, 100.75, 101.0))
                    self.assertNotEqual(old["configured_destination_key"], new["configured_destination_key"])
                    self.assertEqual(old["sink_id"], "csv_v1")
                    self.assertTrue(old["clock_domain"])
                    samples = service.get_storage_pressure_samples()
                    decision = StoragePressureController().evaluate(samples, now_monotonic=100.75)
                    self.assertEqual(decision.max_occupancy_ratio, 1.0,
                                     "CSV shared capacity was split across destination generations")
                    self.assertIn("budget_exhausted", decision.reasons)
                    csv_samples = sorted((s for s in samples if s.sink_id == "csv_v1"),
                                         key=lambda s: s.config_generation)
                    self.assertEqual(len(csv_samples), 2)
                    self.assertEqual([s.pending_count for s in csv_samples], [2, 1])
                    self.assertEqual([s.oldest_pending_monotonic for s in csv_samples], [100.0, 100.75])
                    self.assertEqual([s.stage_due_monotonic for s in csv_samples], [101.0, 101.0])
                    self.assertEqual([s.enabled for s in csv_samples], [False, True])
                    destinations = service.get_runtime_state()["csv_storage_destinations"]
                    by_generation = {d["config_generation"]: d["destination_key"] for d in destinations}
                    self.assertEqual([s.destination_key for s in csv_samples],
                                     [by_generation[s.config_generation] for s in csv_samples])
                    fourth = service.enqueue_detailed(self.create_data("2026-03-09T07:20:25.300", 33.0))
                    self.assertEqual(fourth["status"], "REJECTED_LIMIT")
                    clock[0] = 110.0
                    self.assertEqual(service.get_runtime_state()["csv_pending_data_stages"], stages,
                                     "observation or new configuration postponed an existing deadline")
                finally:
                    release.set()
                    closed = service.stop(timeout_sec=5)
            self.assertTrue(closed)
            self.assertEqual(service.get_runtime_state()["csv_pending_data_stages"], [])
            row_count = 0
            for path in tmp_dir.rglob("Factory_Integrated_Log_*.csv"):
                with path.open(encoding="utf-8-sig") as handle:
                    row_count += len(list(csv.reader(handle))) - 1
            self.assertEqual(row_count, 3)

    def test_admission_freezes_payload_and_identity(self) -> None:
        started, release = threading.Event(), threading.Event()
        original_open = Path.open
        with self.create_temp_dir() as tmp_dir:
            service = self.create_service(tmp_dir, True)

            def blocked_open(path, mode="r", *args, **kwargs):
                if path.parent == tmp_dir and path.suffix == ".csv" and mode == "a":
                    started.set()
                    if not release.wait(5):
                        raise TimeoutError("test did not release CSV file open")
                return original_open(path, mode, *args, **kwargs)

            with patch.object(Path, "open", blocked_open):
                service.start()
                try:
                    first = service.enqueue_detailed(self.create_data("2026-03-09T07:20:25.000", 30.0))
                    self.assertTrue(started.wait(2))
                    data = self.create_data("2026-03-09T07:20:25.100", 31.0)
                    data.plc_source_age_ms = 42.0
                    expected_payload = json.dumps(dict(data), ensure_ascii=False,
                                                  sort_keys=True, separators=(",", ":")).encode("utf-8")
                    second = service.enqueue_detailed(data)
                    data.Press = 999.0
                finally:
                    release.set()
                    self.assertTrue(service.stop(timeout_sec=5))
            rows = self.read_rows(self.list_v1_files(tmp_dir)[0])
            self.assertEqual([float(row[3]) for row in rows[1:]], [30.0, 31.0])
            self.assertEqual(first["status"], "ACCEPTED")
            self.assertEqual(second["status"], "ACCEPTED")
            self.assertEqual(first["producer_instance_id"], service.logger_service_instance_id)
            self.assertEqual(second["producer_instance_id"], first["producer_instance_id"])
            self.assertEqual([first["producer_seq"], second["producer_seq"]], [1, 2])
            self.assertEqual(second["source_payload_hash"], hashlib.sha256(expected_payload).hexdigest())

    def test_queued_records_keep_admitted_sink_after_config_change(self) -> None:
        started, release = threading.Event(), threading.Event()
        original_open = Path.open
        with self.create_temp_dir() as tmp_dir:
            old_dir, new_dir = tmp_dir / "before", tmp_dir / "after"
            old_dir.mkdir()
            new_dir.mkdir()
            service = self.create_service(old_dir, True)

            def blocked_open(path, mode="r", *args, **kwargs):
                if path.parent == old_dir and path.suffix == ".csv" and mode == "a":
                    started.set()
                    if not release.wait(5):
                        raise TimeoutError("test did not release old CSV destination")
                return original_open(path, mode, *args, **kwargs)

            with patch.object(Path, "open", blocked_open):
                service.start()
                try:
                    first = service.enqueue_detailed(self.create_data("2026-03-09T07:20:25.000", 30.0))
                    self.assertTrue(started.wait(2))
                    second = service.enqueue_detailed(self.create_data("2026-03-09T07:20:26.000", 31.0))
                    service.apply_config(auto_save=False)
                    excluded = service.enqueue_detailed(self.create_data("2026-03-09T07:20:27.000", 99.0))
                    service.apply_config(auto_save=True, log_path=new_dir, csv_v1_enabled=False, csv_v2_enabled=True,
                                         csv_v2_sidecar_enabled=True)
                    third = service.enqueue_detailed(self.create_data("2026-03-09T07:20:28.000", 32.0))
                    self.assertEqual([first["status"], second["status"], excluded["status"], third["status"]],
                                     ["ACCEPTED", "ACCEPTED", "DISABLED", "ACCEPTED"])
                    outcomes = service.get_runtime_state()["csv_persistence_outcomes"]
                    self.assertTrue(outcomes["current_state_counts_reconciled"])
                    for sink, count in (("csv_v1", 2), ("csv_v2", 1)):
                        self.assertEqual(outcomes["current_state_counts"][sink], {
                            "COMMITTED": 0, "DATA_WRITTEN_EVIDENCE_PENDING": 0, "RECOVERY_PENDING": 0,
                            "UNCERTAIN": 0, "PENDING": count, "FAILED": 0,
                        }, "queued output must retain its admitted sink across the configuration change")
                finally:
                    release.set()
                    self.assertTrue(service.stop(timeout_sec=5))
            old_rows = self.read_rows(self.list_v1_files(old_dir)[0])
            self.assertEqual([float(row[3]) for row in old_rows[1:]], [30.0, 31.0])
            new_rows = self.read_rows(self.list_v2_files(new_dir)[0])
            self.assertEqual([float(row[new_rows[0].index("MainPress")]) for row in new_rows[1:]], [32.0])
            self.assertEqual(self.list_v2_files(old_dir), [])
            self.assertEqual(self.list_v1_files(new_dir), [])
            self.assertEqual(first["config_generation"], second["config_generation"])
            self.assertLess(second["config_generation"], excluded["config_generation"])
            self.assertLess(excluded["config_generation"], third["config_generation"])
            self.assertEqual(second["required_sinks"], ("csv_v1",))
            self.assertEqual(third["required_sinks"], ("csv_v2",))
            traces = sorted(tmp_dir.rglob("*.trace.jsonl"))
            trace_records = [json.loads(line) for path in traces
                             for line in path.read_text(encoding="utf-8").splitlines()[1:]]
            admissions = [record for record in trace_records if record["kind"] == "csv_admission"]
            self.assertEqual(len(admissions), 3, "CSV trace omitted per-ID accepted contracts")
            for record, receipt, destination in zip(admissions, (first, second, third), (old_dir, old_dir, new_dir)):
                self.assertEqual(record["status"], "ACCEPTED")
                self.assertEqual(record["producer_instance_id"], receipt["producer_instance_id"])
                self.assertEqual(record["producer_seq"], receipt["producer_seq"])
                self.assertEqual(record["source_payload_hash"], receipt["source_payload_hash"])
                self.assertEqual(record["config_generation"], receipt["config_generation"])
                self.assertEqual(record["required_sinks"], list(receipt["required_sinks"]))
                self.assertEqual(Path(record["admitted_log_dir"]), destination)
            activations = [record for record in trace_records if record["kind"] == "config_activated"]
            self.assertEqual(len(activations), 2, "CSV trace omitted admitted configuration intervals")
            self.assertEqual([record["effective_from_producer_seq"] for record in activations],
                             [first["producer_seq"], third["producer_seq"]])
            self.assertEqual([record["config_generation"] for record in activations],
                             [first["config_generation"], third["config_generation"]])
            self.assertEqual([record["required_sinks"] for record in activations], [["csv_v1"], ["csv_v2"]])
            self.assertEqual([Path(record["admitted_log_dir"]) for record in activations], [old_dir, new_dir])
            self.assertEqual(activations[1]["csv_v2_schema_version"], "2.3.1")
            exclusions = [record for record in trace_records if record["kind"] == "admission_exclusion_range"]
            self.assertEqual(len(exclusions), 1)
            exclusion = exclusions[0]
            self.assertEqual((exclusion["first_producer_seq"], exclusion["last_producer_seq"]),
                             (excluded["producer_seq"], excluded["producer_seq"]))
            self.assertEqual(exclusion["config_generation"], excluded["config_generation"])
            self.assertEqual((exclusion["status"], exclusion["reason"]), ("DISABLED", "auto_save_disabled"))
            audit = validate_csv_persistence_trace(traces, data_roots=[tmp_dir])
            self.assertEqual(audit["checked_csv_rows"], 3, audit["issues"])
            self.assertEqual(audit["csv_integrity_status"], "VERIFIED", audit["issues"])
            self.assertEqual(audit["runtime_closeout_status"], "VERIFIED", audit["issues"])
            state = service.get_runtime_state()["persistence_trace"]
            self.assertEqual(state["pending_records"], 0)
            self.assertEqual(state["failure_count"], 0)

            outcomes = service.get_runtime_state()["csv_persistence_outcomes"]
            self.assertTrue(outcomes["current_state_counts_reconciled"])
            self.assertEqual(outcomes["fully_committed_event_count"], 3)
            for sink, count in (("csv_v1", 2), ("csv_v2", 1)):
                self.assertEqual(outcomes["current_state_counts"][sink], {
                    "COMMITTED": count, "DATA_WRITTEN_EVIDENCE_PENDING": 0, "RECOVERY_PENDING": 0,
                    "UNCERTAIN": 0, "PENDING": 0, "FAILED": 0,
                })

    def test_config_flush_error_preserves_next_generation_event(self) -> None:
        started, release, failed = threading.Event(), threading.Event(), threading.Event()
        original_open = Path.open

        class FailFirstDataWrite:
            def __init__(self, handle):
                self.handle = handle

            def write(self, value):
                if value.startswith("2026-03-09") and not failed.is_set():
                    failed.set()
                    raise OSError("injected pre-write failure at generation handoff")
                return self.handle.write(value)

            def __getattr__(self, name):
                return getattr(self.handle, name)

        with self.create_temp_dir() as tmp_dir:
            old_dir, new_dir = tmp_dir / "before", tmp_dir / "after"
            old_dir.mkdir()
            new_dir.mkdir()
            service = self.create_service(old_dir, True)

            def blocked_open(path, mode="r", *args, **kwargs):
                if path.parent == old_dir and path.suffix == ".csv" and mode == "a":
                    started.set()
                    if not release.wait(5):
                        raise TimeoutError("test did not release old CSV destination")
                    return FailFirstDataWrite(original_open(path, mode, *args, **kwargs))
                return original_open(path, mode, *args, **kwargs)

            with patch.object(Path, "open", blocked_open):
                service.start()
                try:
                    service.enqueue_detailed(self.create_data("2026-03-09T07:20:25.000", 30.0))
                    self.assertTrue(started.wait(2))
                    service.apply_config(log_path=new_dir)
                    service.enqueue_detailed(self.create_data("2026-03-09T07:20:26.000", 31.0))
                finally:
                    release.set()
                    self.assertFalse(service.stop(timeout_sec=5), "recovery must retain the original write failure")
            self.assertTrue(failed.is_set())
            self.assertEqual(len(self.list_v1_files(new_dir)), 1)
            old_rows = self.read_rows(self.list_v1_files(old_dir)[0])
            new_rows = self.read_rows(self.list_v1_files(new_dir)[0])
            self.assertEqual([float(row[3]) for row in old_rows[1:]], [30.0])
            self.assertEqual([float(row[3]) for row in new_rows[1:]], [31.0])
            self.assertEqual(service.get_runtime_state()["csv_write_failure_count"], 1)
            self.assertEqual(service.get_runtime_state()["pending_payload_bytes"], 0)

    def test_csv_pending_limit_includes_inflight_and_both_outputs(self) -> None:
        started, release = threading.Event(), threading.Event()
        original_open = Path.open
        with self.create_temp_dir() as tmp_dir:
            service = self.create_service(tmp_dir, True, csv_v2_enabled=True)
            service.queue = queue.Queue(maxsize=2)

            def blocked_open(path, mode="r", *args, **kwargs):
                if path.parent == tmp_dir and path.name.startswith("Factory_Integrated_Log_v2_") and mode == "a":
                    started.set()
                    if not release.wait(5):
                        raise TimeoutError("test did not release v2 file open")
                return original_open(path, mode, *args, **kwargs)

            with patch.object(Path, "open", blocked_open):
                service.start()
                try:
                    first = service.enqueue_detailed(self.create_data("2026-03-09T07:20:25.000", 30.0))
                    self.assertTrue(started.wait(2))
                    second = service.enqueue_detailed(self.create_data("2026-03-09T07:20:26.000", 31.0))
                    rejected = service.enqueue_detailed(self.create_data("2026-03-09T07:20:27.000", 32.0))
                    self.assertEqual(rejected["status"], "REJECTED_LIMIT")
                    self.assertEqual(rejected["reason"], "pending_item_limit")
                    self.assertEqual(rejected["producer_seq"], 3)
                    self.assertEqual([first["status"], second["status"]], ["ACCEPTED", "ACCEPTED"])
                    self.assertEqual(service.get_runtime_state()["pending_event_count"], 2)
                finally:
                    release.set()
                    self.assertTrue(service.stop(timeout_sec=5))
            self.assertEqual(service.get_runtime_state()["pending_event_count"], 0)
            for path in self.list_v1_files(tmp_dir) + self.list_v2_files(tmp_dir):
                rows = self.read_rows(path)
                self.assertEqual([float(row[rows[0].index("MainPress")]) for row in rows[1:]], [30.0, 31.0])
            self.assertEqual(len(self.list_v1_files(tmp_dir)) + len(self.list_v2_files(tmp_dir)), 2)

    def test_csv_serialization_shares_pending_budget_before_allocation(self) -> None:
        started, release = threading.Event(), threading.Event()
        original_open = Path.open
        budget = 64 * 1024**2
        with self.create_temp_dir() as tmp_dir:
            service = self.create_service(tmp_dir, True)
            first_data = self.create_data("2026-03-09T07:20:25.000", 30.0)
            first_data.Status = "x" * (20 * 1024**2)
            large = self.create_data("2026-03-09T07:20:26.000", 31.0)
            large.Status = "y" * (24 * 1024**2)

            def blocked_open(path, mode="r", *args, **kwargs):
                if path.parent == tmp_dir and path.suffix == ".csv" and mode == "a":
                    started.set()
                    if not release.wait(60):
                        raise TimeoutError("test did not release CSV serialization-budget writer")
                return original_open(path, mode, *args, **kwargs)

            with patch.object(Path, "open", blocked_open):
                service.start()
                try:
                    first = service.enqueue_detailed(first_data)
                    self.assertEqual(first["status"], "ACCEPTED")
                    self.assertTrue(started.wait(5))
                    before = service.get_runtime_state()
                    pending = before["pending_source_payload_bytes"]
                    self.assertGreater(pending, 20 * 1024**2)
                    tracemalloc.start()
                    try:
                        rejected = service.enqueue_detailed(large)
                        _, peak = tracemalloc.get_traced_memory()
                    finally:
                        tracemalloc.stop()
                    self.assertEqual(rejected["status"], "REJECTED_LIMIT")
                    self.assertEqual(rejected["reason"], "pending_byte_limit")
                    self.assertEqual(rejected["producer_seq"], 2)
                    self.assertIsNone(rejected["source_payload_hash"])
                    self.assertLess(peak, budget - pending)
                    state = service.get_runtime_state()
                    self.assertEqual(state["pending_source_payload_bytes"], pending)
                    self.assertEqual(state["pending_processing_payload_bytes"], before["pending_processing_payload_bytes"])
                    self.assertEqual(state["pending_payload_bytes"], before["pending_payload_bytes"])
                    self.assertEqual(state["pending_event_count"], 1)
                    self.assertEqual(state["drop_count"], 1)
                    small = self.create_data("2026-03-09T07:20:27.000", 32.0)
                    accepted = service.enqueue_detailed(small)
                    self.assertEqual(accepted["status"], "ACCEPTED")
                    self.assertEqual(accepted["producer_seq"], 3)
                finally:
                    release.set()
                    self.assertTrue(service.stop(timeout_sec=10))
            rows = self.read_rows(self.list_v1_files(tmp_dir)[0])
            self.assertEqual([float(row[3]) for row in rows[1:]], [30.0, 32.0])
            self.assertEqual(service.get_runtime_state()["pending_source_payload_bytes"], 0)
            self.assertEqual(service.get_runtime_state()["pending_processing_payload_bytes"], 0)
            self.assertEqual(service.get_runtime_state()["pending_payload_bytes"], 0)

    def test_csv_output_budget_failure_keeps_identity_and_later_rows(self) -> None:
        with self.create_temp_dir() as tmp_dir:
            service = self.create_service(tmp_dir, True, csv_v2_enabled=True)
            large = self.create_data("2026-03-09T07:20:25.000", 30.0)
            large.Die_ID = "D" * (5 * 1024**2)
            with self.assertLogs(service.logger, level="ERROR") as captured:
                service.start()
                try:
                    first = service.enqueue_detailed(large)
                    second = service.enqueue_detailed(self.create_data("2026-03-09T07:20:26.000", 31.0))
                    self.assertEqual([first["status"], second["status"]], ["ACCEPTED", "ACCEPTED"])
                    self.assertFalse(service.stop(timeout_sec=30))
                    self.assertEqual(service.get_runtime_state()["processing_failure_count"], 1)
                finally:
                    service.stop(timeout_sec=30)
            state = service.get_runtime_state()
            self.assertEqual(state["processing_failure_count"], 1)
            self.assertEqual(state["last_processing_failure_seq"], first["producer_seq"])
            self.assertEqual(state["last_processing_failure_reason"], "csv_output_byte_limit")
            outcomes = state["csv_persistence_outcomes"]
            self.assertEqual(outcomes["accepted_event_count"], 2)
            self.assertEqual(outcomes["fully_committed_event_count"], 1)
            self.assertEqual(outcomes["failed_event_count"], 1)
            self.assertEqual(outcomes["outstanding_event_count"], 0)
            for sink in ("csv_v1", "csv_v2"):
                self.assertEqual(outcomes["sinks"][sink],
                                 {"accepted_count": 2, "committed_count": 1, "failed_count": 1, "outstanding_count": 0})
                self.assertEqual(outcomes["current_state_counts"][sink], {
                    "COMMITTED": 1, "DATA_WRITTEN_EVIDENCE_PENDING": 0, "RECOVERY_PENDING": 0,
                    "UNCERTAIN": 0, "PENDING": 0, "FAILED": 1,
                })
            self.assertTrue(outcomes["counts_reconciled"])
            self.assertEqual(state["pending_event_count"], 0)
            self.assertEqual(state["pending_payload_bytes"], 0)
            records = [json.loads(line) for path in tmp_dir.rglob("*.trace.jsonl")
                       for line in path.read_text(encoding="utf-8").splitlines()]
            failed_outputs = [record for record in records if record.get("kind") == "csv_processing_failure"]
            self.assertEqual(len(failed_outputs), 2, "failed CSV outputs have no durable per-ID evidence")
            self.assertEqual({record["sink_id"] for record in failed_outputs}, {"csv_v1", "csv_v2"})
            for record in failed_outputs:
                self.assertEqual(record["producer_instance_id"], first["producer_instance_id"])
                self.assertEqual(record["producer_seq"], first["producer_seq"])
                self.assertEqual(record["source_payload_hash"], first["source_payload_hash"])
                self.assertEqual(record["config_generation"], first["config_generation"])
                self.assertEqual(record["required_sinks"], list(first["required_sinks"]))
                self.assertEqual(record["reason"], "csv_output_byte_limit")
                self.assertEqual(record["status"], "FAILED")
                self.assertEqual(record["admitted_log_dir"], str(tmp_dir))
            summary = next(record for record in records if record.get("kind") == "admission_summary")
            saved_outcomes = summary.get("required_sink_outcomes")
            self.assertIsNotNone(saved_outcomes, "terminal trace omitted required-sink outcomes")
            expected_outcomes = dict(outcomes, coverage="TERMINAL_REQUIRED_SINK_COUNTS")
            self.assertEqual(saved_outcomes, expected_outcomes)
            self.assertEqual(saved_outcomes["data_integrity_status"], "NOT_EVALUATED")
            failures = [record for record in captured.records if record.getMessage() == "CSV processing failed"]
            self.assertEqual({record.sink_id for record in failures}, {"csv_v1", "csv_v2"})
            for record in failures:
                self.assertEqual(record.producer_instance_id, first["producer_instance_id"])
                self.assertEqual(record.producer_seq, first["producer_seq"])
                self.assertEqual(record.source_payload_hash, first["source_payload_hash"])
            files = self.list_v1_files(tmp_dir) + self.list_v2_files(tmp_dir)
            self.assertEqual(len(files), 2)
            for path in files:
                rows = self.read_rows(path)
                self.assertEqual([float(row[rows[0].index("MainPress")]) for row in rows[1:]], [31.0])

    def test_csv_failure_evidence_survives_publish_error(self) -> None:
        # Regression guards for retained failure evidence: recoverable and persistent I/O failure.
        for recover in (False, True):
            with self.subTest(recover=recover), self.create_temp_dir() as tmp_dir:
                service = self.create_service(tmp_dir, True, csv_v2_enabled=True)
                blocked, release = threading.Event(), threading.Event()
                original_replace = Path.replace

                def failed_publish(path, target):
                    if str(target).endswith(".trace.jsonl") and not release.is_set():
                        blocked.set()
                        raise OSError("failure receipt publish unavailable")
                    return original_replace(path, target)

                data = self.create_data("2026-03-09T07:20:25.000", 30.0)
                data.Die_ID = "D" * (5 * 1024**2)
                with self.assertLogs(service.logger, level="ERROR"), patch.object(Path, "replace", failed_publish):
                    service.start()
                    try:
                        # The producer_start segment may fail before any CSV
                        # output is processed. Exercise that ordering explicitly.
                        self.assertTrue(blocked.wait(10), "initial trace publish was not attempted")
                        receipt = service.enqueue_detailed(data)
                        self.assertEqual(receipt["status"], "ACCEPTED")
                        self.assertTrue(blocked.wait(10), "failure evidence publish was not attempted")
                        state = service.get_runtime_state()
                        deadline = time.monotonic() + 10
                        while (time.monotonic() < deadline
                               and state["csv_processing_failure_evidence_pending_count"] != 2):
                            time.sleep(0.02)
                            state = service.get_runtime_state()
                        self.assertEqual(state["csv_processing_failure_evidence_pending_count"], 2)
                        self.assertEqual(state["pending_event_count"], 1)
                        self.assertGreater(state["pending_payload_bytes"], 0)
                        self.assertEqual(state["csv_persistence_outcomes"]["failed_event_count"], 0)
                        outcomes = state["csv_persistence_outcomes"]
                        self.assertTrue(outcomes["current_state_counts_reconciled"])
                        for sink in ("csv_v1", "csv_v2"):
                            self.assertEqual(outcomes["current_state_counts"][sink], {
                                "COMMITTED": 0, "DATA_WRITTEN_EVIDENCE_PENDING": 0, "RECOVERY_PENDING": 0,
                                "UNCERTAIN": 0, "PENDING": 0, "FAILED": 1,
                            })
                        if recover:
                            release.set()
                            deadline = time.monotonic() + 10
                            while time.monotonic() < deadline and service.get_runtime_state()["pending_event_count"]:
                                time.sleep(0.02)
                            self.assertEqual(service.get_runtime_state()["pending_event_count"], 0)
                        self.assertFalse(service.stop(timeout_sec=10))
                        if not recover:
                            with self.assertRaises(RuntimeError):
                                service.start()
                    finally:
                        release.set()
                        service.stop(timeout_sec=10)
                records = [json.loads(line) for path in tmp_dir.rglob("*.trace.jsonl")
                           for line in path.read_text(encoding="utf-8").splitlines()]
                failures = [record for record in records if record.get("kind") == "csv_processing_failure"]
                state = service.get_runtime_state()
                self.assertGreaterEqual(state["persistence_trace"]["failure_count"], 1)
                if recover:
                    self.assertEqual(len(failures), 2)
                    self.assertEqual({record["sink_id"] for record in failures}, {"csv_v1", "csv_v2"})
                    self.assertEqual({record["producer_seq"] for record in failures}, {receipt["producer_seq"]})
                    self.assertEqual({record["source_payload_hash"] for record in failures}, {receipt["source_payload_hash"]})
                    self.assertEqual(state["csv_processing_failure_evidence_pending_count"], 0)
                    self.assertEqual(state["pending_payload_bytes"], 0)
                    self.assertEqual(state["csv_persistence_outcomes"]["failed_event_count"], 1)
                else:
                    self.assertEqual(failures, [])
                    self.assertFalse(any(record.get("kind") == "admission_summary" for record in records))
                    self.assertEqual(state["csv_processing_failure_evidence_pending_count"], 2)
                    self.assertEqual(state["pending_event_count"], 1)

    def test_csv_ema_workspace_reuses_serialization_reservation(self) -> None:
        started, release = threading.Event(), threading.Event()
        original_open = Path.open
        budget = 64 * 1024**2
        with self.create_temp_dir() as tmp_dir:
            service = self.create_service(tmp_dir, True)
            first_data = self.create_data("2026-03-09T07:20:25.000", 30.0)
            first_data.Status = "x" * (11 * 1024**2)
            next_data = self.create_data("2026-03-09T07:20:26.000", 31.0)
            next_data.Status = "y" * (17 * 1024**2)
            expected_ema = len(first_data.model_dump_json()) * 2 * 0.8 + len(next_data.model_dump_json()) * 2 * 0.2

            def blocked_open(path, mode="r", *args, **kwargs):
                if path.parent == tmp_dir and path.suffix == ".csv" and mode == "a":
                    started.set()
                    if not release.wait(60):
                        raise TimeoutError("test did not release CSV EMA-budget writer")
                return original_open(path, mode, *args, **kwargs)

            with patch.object(Path, "open", blocked_open):
                service.start()
                try:
                    self.assertEqual(service.enqueue_detailed(first_data)["status"], "ACCEPTED")
                    self.assertTrue(started.wait(5))
                    before = service.get_runtime_state()
                    available = budget - before["pending_payload_bytes"]
                    tracemalloc.start()
                    try:
                        admitted = service.enqueue_detailed(next_data)
                        _, peak = tracemalloc.get_traced_memory()
                    finally:
                        tracemalloc.stop()
                    self.assertEqual(admitted["status"], "ACCEPTED")
                    self.assertLessEqual(peak, available, "CSV EMA serialization exceeded available payload budget")
                    state = service.get_runtime_state()
                    self.assertAlmostEqual(state["payload_bytes_ema"], expected_ema)
                    self.assertLessEqual(state["pending_payload_bytes"], budget)
                    self.assertEqual(state["pending_event_count"], 2)
                    self.assertEqual(state["pending_processing_payload_bytes"], before["pending_processing_payload_bytes"])
                    small = service.enqueue_detailed(self.create_data("2026-03-09T07:20:27.000", 32.0))
                    self.assertEqual(small["status"], "ACCEPTED")
                    self.assertEqual(small["producer_seq"], 3)
                finally:
                    release.set()
                    self.assertTrue(service.stop(timeout_sec=20))
            rows = self.read_rows(self.list_v1_files(tmp_dir)[0])
            self.assertEqual([float(row[3]) for row in rows[1:]], [30.0, 31.0, 32.0])
            state = service.get_runtime_state()
            self.assertEqual(state["pending_payload_bytes"], 0)
            self.assertEqual(state["processing_failure_count"], 0)

    def test_csv_decode_budget_failure_preserves_admitted_identity(self) -> None:
        started, release = threading.Event(), threading.Event()
        original_open = Path.open
        with self.create_temp_dir() as tmp_dir:
            service = self.create_service(tmp_dir, True)
            large = self.create_data("2026-03-09T07:20:26.000", 31.0)
            large.Status = "x" * (20 * 1024**2)
            filler = self.create_data("2026-03-09T07:20:27.000", 32.0)
            filler.Status = "y" * (384 * 1024)

            def blocked_open(path, mode="r", *args, **kwargs):
                if path.parent == tmp_dir and path.suffix == ".csv" and mode == "a":
                    started.set()
                    if not release.wait(60):
                        raise TimeoutError("test did not release CSV decode-budget writer")
                return original_open(path, mode, *args, **kwargs)

            with patch.object(Path, "open", blocked_open), self.assertLogs(service.logger, level="ERROR") as captured:
                service.start()
                try:
                    first = service.enqueue_detailed(self.create_data("2026-03-09T07:20:25.000", 30.0))
                    self.assertEqual(first["status"], "ACCEPTED")
                    self.assertTrue(started.wait(5))
                    large_receipt = service.enqueue_detailed(large)
                    self.assertEqual(large_receipt["status"], "ACCEPTED")
                    for index in range(96):
                        filler.Press = float(32 + index)
                        self.assertEqual(service.enqueue_detailed(filler)["status"], "ACCEPTED")
                    state = service.get_runtime_state()
                    self.assertGreater(state["pending_source_payload_bytes"], 56 * 1024**2)
                    self.assertLessEqual(state["pending_payload_bytes"], 64 * 1024**2)
                finally:
                    release.set()
                    clean_stop = service.stop(timeout_sec=30)
                self.assertFalse(clean_stop)
            failures = [entry for entry in captured.records if entry.msg == "CSV processing failed"]
            self.assertEqual(len(failures), 1)
            self.assertEqual(failures[0].producer_instance_id, large_receipt["producer_instance_id"])
            self.assertEqual(failures[0].producer_seq, large_receipt["producer_seq"])
            self.assertEqual(failures[0].source_payload_hash, large_receipt["source_payload_hash"])
            self.assertEqual(failures[0].reason, "decode_byte_limit")
            state = service.get_runtime_state()
            self.assertEqual(state["processing_failure_count"], 1)
            self.assertEqual(state["last_processing_failure_seq"], 2)
            self.assertEqual(state["last_processing_failure_reason"], "decode_byte_limit")
            self.assertEqual(state["pending_event_count"], 0)
            self.assertEqual(state["pending_payload_bytes"], 0)
            rows = self.read_rows(self.list_v1_files(tmp_dir)[0])
            self.assertEqual([float(row[3]) for row in rows[1:]], [30.0, *range(32, 128)])
            # A later successful run must not erase the same owner's failure.
            service.start()
            try:
                self.assertEqual(service.enqueue_detailed(
                    self.create_data("2026-03-09T07:20:28.000", 999.0))["status"], "ACCEPTED")
            finally:
                self.assertFalse(service.stop(timeout_sec=5))
            self.assertEqual(service.get_runtime_state()["processing_failure_count"], 1)
            self.assertEqual(service.get_runtime_state()["last_processing_failure_seq"], 2)
            self.assertEqual(service.get_runtime_state()["pending_payload_bytes"], 0)
            values = [float(row[3]) for path in self.list_v1_files(tmp_dir) for row in self.read_rows(path)[1:]]
            self.assertEqual(values, [30.0, *range(32, 128), 999.0])

    def test_csv_decode_validation_failure_preserves_identity(self) -> None:
        with self.create_temp_dir() as tmp_dir:
            service = self.create_service(tmp_dir, True)
            malformed = self.create_data("2026-03-09T07:20:25.000", 30.0)
            malformed.Status = {"unexpected": "object"}  # JSON-safe mutation after model validation.
            with self.assertLogs(service.logger, level="ERROR") as captured:
                service.start()
                try:
                    bad_receipt = service.enqueue_detailed(malformed)
                    self.assertEqual(bad_receipt["status"], "ACCEPTED")
                    good_receipt = service.enqueue_detailed(self.create_data("2026-03-09T07:20:26.000", 31.0))
                    self.assertEqual(good_receipt["status"], "ACCEPTED")
                finally:
                    self.assertFalse(service.stop(timeout_sec=5))
            state = service.get_runtime_state()
            self.assertEqual(state["processing_failure_count"], 1)
            self.assertEqual(state["last_processing_failure_seq"], bad_receipt["producer_seq"])
            self.assertEqual(state["last_processing_failure_reason"], "decode_invalid_payload")
            self.assertEqual(state["pending_event_count"], 0)
            self.assertEqual(state["pending_payload_bytes"], 0)
            failures = [entry for entry in captured.records if entry.msg == "CSV processing failed"]
            self.assertEqual(len(failures), 1)
            self.assertEqual(failures[0].producer_instance_id, bad_receipt["producer_instance_id"])
            self.assertEqual(failures[0].producer_seq, bad_receipt["producer_seq"])
            self.assertEqual(failures[0].source_payload_hash, bad_receipt["source_payload_hash"])
            self.assertEqual(failures[0].reason, "decode_invalid_payload")
            rows = self.read_rows(self.list_v1_files(tmp_dir)[0])
            self.assertEqual([float(row[3]) for row in rows[1:]], [31.0])

    def test_bounded_temperature_text_avoids_full_raw_copies(self) -> None:
        service = CSVLoggerService()
        raw = "=" + "한\r\n둘\r" * (512 * 1024)
        expected = "'" + raw.replace("\r\n", "\n").replace("\r", "\n")[:256]
        tracemalloc.start()
        try:
            actual = service._bounded_csv_text(raw, 256)
            _, peak = tracemalloc.get_traced_memory()
        finally:
            tracemalloc.stop()
        self.assertLessEqual(peak, 128 * 1024, "bounded CSV text copied the full raw input")
        self.assertEqual(actual, (expected, True))
        for value in (None, "", "\r\n", "\r\r\n", "=\r\n한🙂\rB", "A\r\n" * 300):
            for limit in (-1, 0, 1, 2, 3, 7, 256):
                normalized = (value or "").replace("\r\n", "\n").replace("\r", "\n")
                truncated = len(normalized) > limit if value is not None else False
                text = normalized[:limit] if truncated else normalized
                if text and text[0] in ("=", "+", "-", "@"):
                    text = "'" + text
                self.assertEqual(service._bounded_csv_text(value, limit), (text, truncated))

    def test_csv_escaped_row_copy_remains_in_pending_budget(self) -> None:
        started, release = threading.Event(), threading.Event()
        original_open = Path.open
        previous_field_limit = csv.field_size_limit(4 * 1024**2)
        self.addCleanup(csv.field_size_limit, previous_field_limit)
        with self.create_temp_dir() as tmp_dir:
            service = self.create_service(tmp_dir, True, csv_v2_enabled=True)
            data = self.create_data("2026-03-09T07:20:25.000", 30.0)
            data.Die_ID = "=" + "D" * (2 * 1024**2)

            def blocked_open(path, mode="r", *args, **kwargs):
                if path.parent == tmp_dir and path.suffix == ".csv" and mode == "a":
                    started.set()
                    if not release.wait(30):
                        raise TimeoutError("test did not release escaped-row CSV writer")
                return original_open(path, mode, *args, **kwargs)

            with patch.object(Path, "open", blocked_open):
                service.start()
                tracemalloc.start()
                try:
                    receipt = service.enqueue_detailed(data)
                    self.assertEqual(receipt["status"], "ACCEPTED")
                    self.assertTrue(started.wait(5))
                    allocated, _ = tracemalloc.get_traced_memory()
                    pending = service.get_runtime_state()["pending_payload_bytes"]
                finally:
                    tracemalloc.stop()
                    release.set()
                    stopped = service.stop(timeout_sec=30)
            # Object/thread overhead is separate from the payload byte budget.
            self.assertLessEqual(allocated, pending + 1024**2, "escaped CSV row copy is outside the pending budget")
            self.assertTrue(stopped)
            self.assertEqual(service.get_runtime_state()["pending_payload_bytes"], 0)
            files = self.list_v1_files(tmp_dir) + self.list_v2_files(tmp_dir)
            self.assertEqual(len(files), 2)
            for path in files:
                rows = self.read_rows(path)
                self.assertEqual(len(rows), 2)
                self.assertEqual(rows[1][rows[0].index("DIE_ID")], "'" + data.Die_ID)

    def test_csv_joined_metadata_remains_in_pending_budget(self) -> None:
        started, release = threading.Event(), threading.Event()
        original_open = Path.open
        previous_field_limit = csv.field_size_limit(8 * 1024**2)
        self.addCleanup(csv.field_size_limit, previous_field_limit)
        with self.create_temp_dir() as tmp_dir:
            service = self.create_service(tmp_dir, True, csv_v2_enabled=True)
            # This test measures admission/join ownership, not the separate
            # closeout reader's workspace limit (covered explicitly above).
            service.apply_config(csv_v2_sidecar_enabled=False)
            data = self.create_data("2026-03-09T07:20:25.000", 30.0)
            fields = ["product_" + "X" * (2 * 1024**2), "mold_" + "Y" * (2 * 1024**2)]
            data.operator_metadata_missing_fields = fields

            def blocked_open(path, mode="r", *args, **kwargs):
                if path.parent == tmp_dir and path.suffix == ".csv" and mode == "a":
                    started.set()
                    if not release.wait(30):
                        raise TimeoutError("test did not release joined-metadata CSV writer")
                return original_open(path, mode, *args, **kwargs)

            with patch.object(Path, "open", blocked_open):
                service.start()
                tracemalloc.start()
                try:
                    receipt = service.enqueue_detailed(data)
                    self.assertEqual(receipt["status"], "ACCEPTED")
                    self.assertTrue(started.wait(5))
                    allocated, _ = tracemalloc.get_traced_memory()
                    pending = service.get_runtime_state()["pending_payload_bytes"]
                finally:
                    tracemalloc.stop()
                    release.set()
                    stopped = service.stop(timeout_sec=30)
            self.assertLessEqual(allocated, pending + 1024**2, "joined CSV metadata is outside the pending budget")
            self.assertTrue(stopped)
            self.assertEqual(service.get_runtime_state()["pending_payload_bytes"], 0)
            files = self.list_v2_files(tmp_dir)
            self.assertEqual(len(files), 1)
            rows = self.read_rows(files[0])
            self.assertEqual(len(rows), 2)
            self.assertEqual(rows[1][rows[0].index("operator_metadata_missing_fields")], ",".join(fields))

    def test_csv_header_pressure_does_not_strand_admitted_rows(self) -> None:
        started, release = threading.Event(), threading.Event()
        original_open = Path.open
        with self.create_temp_dir() as tmp_dir:
            service = self.create_service(tmp_dir, True)
            data = self.create_data("2026-03-09T07:20:25.000", 1.0)
            data.Die_ID = "D" * (64 * 1024)

            def blocked_open(path, mode="r", *args, **kwargs):
                if path.parent == tmp_dir and path.suffix == ".csv" and mode == "a":
                    started.set()
                    if not release.wait(30):
                        raise TimeoutError("test did not release CSV header-pressure writer")
                return original_open(path, mode, *args, **kwargs)

            with patch.object(Path, "open", blocked_open), self.assertLogs(service.logger, level="ERROR") as captured:
                service.start()
                try:
                    first = service.enqueue_detailed(data)
                    self.assertEqual(first["status"], "ACCEPTED")
                    admitted = {first["producer_seq"]: first}
                    self.assertTrue(started.wait(5))
                    for number in range(2, 2048):
                        data.Press = float(number)
                        receipt = service.enqueue_detailed(data)
                        if receipt["status"] != "ACCEPTED":
                            break
                        admitted[receipt["producer_seq"]] = receipt
                    self.assertEqual(receipt["status"], "REJECTED_LIMIT")
                    self.assertEqual(receipt["reason"], "pending_byte_limit")
                finally:
                    release.set()
                    stopped = service.stop(timeout_sec=30)
            state = service.get_runtime_state()
            self.assertFalse(state["pending_event_count"], "admitted CSV events remained after header budget exhaustion")
            self.assertFalse(stopped)
            self.assertEqual(state["pending_payload_bytes"], 0)
            failures = [record for record in captured.records if record.getMessage() == "CSV processing failed"]
            failed = {record.producer_seq for record in failures}
            self.assertTrue(failed)
            for record in failures:
                self.assertEqual(record.producer_instance_id, admitted[record.producer_seq]["producer_instance_id"])
                self.assertEqual(record.source_payload_hash, admitted[record.producer_seq]["source_payload_hash"])
                self.assertTrue(record.reason.endswith("byte_limit"))
            persisted = []
            for path in self.list_v1_files(tmp_dir):
                with path.open("r", encoding="utf-8-sig", newline="") as handle:
                    rows = csv.DictReader(handle)
                    persisted.extend(int(float(row["MainPress"])) for row in rows)
            self.assertEqual(len(persisted), len(set(persisted)))
            self.assertFalse(set(persisted) & failed)
            self.assertEqual(set(persisted) | failed, set(admitted))
            self.assertEqual(state["processing_failure_count"], len(failed))
            service.start()
            try:
                self.assertEqual(service.enqueue_detailed(self.create_data("2026-03-09T07:20:26.000", 9999.0))["status"], "ACCEPTED")
            finally:
                self.assertFalse(service.stop(timeout_sec=10))
            self.assertEqual(service.get_runtime_state()["pending_payload_bytes"], 0)
            last = []
            for path in self.list_v1_files(tmp_dir):
                with path.open("r", encoding="utf-8-sig", newline="") as handle:
                    last.extend(float(row["MainPress"]) for row in csv.DictReader(handle))
            self.assertEqual(last.count(9999.0), 1)

    def test_csv_source_budget_includes_inflight_payloads(self) -> None:
        started, release = threading.Event(), threading.Event()
        original_open = Path.open
        budget = 64 * 1024**2
        with self.create_temp_dir() as tmp_dir:
            service = self.create_service(tmp_dir, True)
            data = self.create_data("2026-03-09T07:20:25.000", 30.0)
            data.Status = "x" * (128 * 1024)
            payload_size = len(json.dumps(dict(data), ensure_ascii=False, allow_nan=False,
                                          sort_keys=True, separators=(",", ":")).encode("utf-8"))

            def blocked_open(path, mode="r", *args, **kwargs):
                if path.parent == tmp_dir and path.suffix == ".csv" and mode == "a":
                    started.set()
                    if not release.wait(30):
                        raise TimeoutError("test did not release CSV byte-budget writer")
                return original_open(path, mode, *args, **kwargs)

            with patch.object(Path, "open", blocked_open):
                service.start()
                try:
                    first = service.enqueue_detailed(data)
                    self.assertEqual(first["status"], "ACCEPTED")
                    self.assertTrue(started.wait(2))
                    accepted = 1
                    for _ in range(budget // payload_size):
                        receipt = service.enqueue_detailed(data)
                        if receipt["status"] != "ACCEPTED":
                            break
                        accepted += 1
                    self.assertEqual(receipt["status"], "REJECTED_LIMIT")
                    self.assertEqual(receipt["reason"], "pending_byte_limit")
                    state = service.get_runtime_state()
                    self.assertEqual(state["pending_source_payload_bytes"], accepted * payload_size)
                    self.assertLessEqual(state["pending_source_payload_bytes"], budget)
                    self.assertEqual(state["pending_event_count"], accepted)
                finally:
                    release.set()
                    self.assertTrue(service.stop(timeout_sec=30))
            rows = self.read_rows(self.list_v1_files(tmp_dir)[0])
            self.assertEqual(len(rows) - 1, accepted)
            self.assertEqual(service.get_runtime_state()["pending_source_payload_bytes"], 0)

    def test_invalid_csv_payload_keeps_producer_identity(self) -> None:
        with self.create_temp_dir() as tmp_dir:
            service = self.create_service(tmp_dir, True)
            invalid = self.create_data("2026-03-09T07:20:25.000", 30.0)
            invalid.Press = float("nan")  # Mutation after initial Pydantic validation.
            service.start()
            try:
                rejected = service.enqueue_detailed(invalid)
                self.assertEqual(rejected["status"], "INVALID")
                self.assertEqual(rejected["reason"], "snapshot_serialization_failed")
                self.assertEqual(rejected["producer_instance_id"], service.logger_service_instance_id)
                self.assertEqual(rejected["producer_seq"], 1)
                self.assertIsNone(rejected["source_payload_hash"])
                self.assertEqual(service.get_runtime_state()["pending_event_count"], 0)
                self.assertEqual(service.get_runtime_state()["pending_source_payload_bytes"], 0)
                accepted = service.enqueue_detailed(self.create_data("2026-03-09T07:20:26.000", 31.0))
                self.assertEqual(accepted["status"], "ACCEPTED")
                self.assertEqual(accepted["producer_seq"], 2)
            finally:
                service.stop(timeout_sec=5)
            rows = self.read_rows(self.list_v1_files(tmp_dir)[0])
            self.assertEqual([float(row[3]) for row in rows[1:]], [31.0])

    def test_same_date_rows_stay_in_one_file(self) -> None:
        with self.create_temp_dir() as tmp_dir:
            log_dir = tmp_dir
            service = self.create_service(log_dir, True)
            service.start()

            try:
                service.enqueue(self.create_data("2026-03-09T07:20:25.000", 30.0))
                service.enqueue(self.create_data("2026-03-09T07:20:25.100", 31.0))
                service.enqueue(self.create_data("2026-03-09T07:20:25.200", 32.0))
                self.wait_for_processing()
            finally:
                service.stop()

            files = self.list_v1_files(log_dir)
            self.assertEqual(len(files), 1)
            rows = self.read_rows(files[0])
            self.assertEqual([row[0] for row in rows[1:]], ["2026-03-09", "2026-03-09", "2026-03-09"])

    def test_midnight_boundary_rolls_over_to_new_file(self) -> None:
        with self.create_temp_dir() as tmp_dir:
            log_dir = tmp_dir
            service = self.create_service(log_dir, True)
            service.start()

            try:
                service.enqueue(self.create_data("2026-03-09T23:59:59.900", 30.0))
                service.enqueue(self.create_data("2026-03-10T00:00:00.100", 30.0))
                self.wait_for_processing()
            finally:
                service.stop()

            files = self.list_v1_files(log_dir)
            self.assertEqual([path.name for path in files], [
                "Factory_Integrated_Log_20260309_235959.csv",
                "Factory_Integrated_Log_20260310_000000.csv",
            ])
            first_rows = self.read_rows(files[0])
            second_rows = self.read_rows(files[1])
            self.assertEqual([row[0] for row in first_rows[1:]], ["2026-03-09"])
            self.assertEqual([row[0] for row in second_rows[1:]], ["2026-03-10"])

    def test_multiple_dates_roll_over_to_daily_files(self) -> None:
        with self.create_temp_dir() as tmp_dir:
            log_dir = tmp_dir
            service = self.create_service(log_dir, True)
            service.start()

            try:
                service.enqueue(self.create_data("2026-03-09T07:20:25.000", 30.0))
                service.enqueue(self.create_data("2026-03-10T07:20:25.000", 30.0))
                service.enqueue(self.create_data("2026-03-11T07:20:25.000", 30.0))
                self.wait_for_processing()
            finally:
                service.stop()

            files = self.list_v1_files(log_dir)
            self.assertEqual([path.name for path in files], [
                "Factory_Integrated_Log_20260309_072025.csv",
                "Factory_Integrated_Log_20260310_072025.csv",
                "Factory_Integrated_Log_20260311_072025.csv",
            ])
            self.assertEqual([self.read_rows(path)[1][0] for path in files], [
                "2026-03-09",
                "2026-03-10",
                "2026-03-11",
            ])

    def test_v2_midnight_boundary_rolls_over_with_sidecar(self) -> None:
        with self.create_temp_dir() as tmp_dir:
            log_dir = tmp_dir
            service = self.create_service(log_dir, True, csv_v1_enabled=True, csv_v2_enabled=True)
            service.start()

            try:
                service.enqueue(self.create_data("2026-03-09T23:59:59.900", 30.0))
                service.enqueue(self.create_data("2026-03-10T00:00:00.100", 30.0))
                self.wait_for_processing()
            finally:
                service.stop()

            v1_files = self.list_v1_files(log_dir)
            v2_files = self.list_v2_files(log_dir)
            self.assertEqual([path.name for path in v1_files], [
                "Factory_Integrated_Log_20260309_235959.csv",
                "Factory_Integrated_Log_20260310_000000.csv",
            ])
            self.assertEqual([path.name for path in v2_files], [
                "Factory_Integrated_Log_v2_20260309_235959.csv",
                "Factory_Integrated_Log_v2_20260310_000000.csv",
            ])
            self.assertTrue(v2_files[0].with_suffix(".metadata.json").exists())
            self.assertTrue(v2_files[1].with_suffix(".metadata.json").exists())

            first_rows = self.read_rows(v2_files[0])
            second_rows = self.read_rows(v2_files[1])
            sample_seq_index = first_rows[0].index("sample_seq")
            timestamp_index = first_rows[0].index("Date")
            self.assertEqual(first_rows[1][sample_seq_index], "1")
            self.assertEqual(second_rows[1][sample_seq_index], "2")
            self.assertEqual(first_rows[1][timestamp_index], "2026-03-09")
            self.assertEqual(second_rows[1][timestamp_index], "2026-03-10")

    def test_billet_transition_stays_in_current_file(self) -> None:
        with self.create_temp_dir() as tmp_dir:
            log_dir = tmp_dir
            service = self.create_service(log_dir, True)
            service.start()

            try:
                service.enqueue(self.create_data("2026-03-09T10:00:00.000", 30.0))
                service.enqueue(self.create_data("2026-03-09T10:00:01.000", 0.0))
                time.sleep(0.15)
                service.enqueue(self.create_data("2026-03-09T10:00:02.000", 0.0))
                service.enqueue(self.create_data("2026-03-09T10:00:03.000", 30.0))
                self.wait_for_processing()
            finally:
                service.stop()

            files = self.list_v1_files(log_dir)
            self.assertEqual(len(files), 1)

            rows = self.read_rows(files[0])[1:]
            self.assertEqual(
                [row[1] for row in rows],
                ["10:00:00.000", "10:00:01.000", "10:00:02.000", "10:00:03.000"],
            )

    def test_invalid_timestamp_logs_warning_and_uses_fallback(self) -> None:
        with self.create_temp_dir() as tmp_dir:
            log_dir = tmp_dir
            service = self.create_service(log_dir, True)
            service.start()

            try:
                with self.assertLogs("SmartFactoryLoggerV2", level="WARNING") as logs:
                    service.enqueue(self.create_data("bad-timestamp", 30.0))
                    self.wait_for_processing()
            finally:
                service.stop()

            self.assertTrue(any("CSV timestamp invalid" in message for message in logs.output))
            files = self.list_v1_files(log_dir)
            self.assertEqual(len(files), 1)

    def test_auto_save_disabled_creates_no_files(self) -> None:
        with self.create_temp_dir() as tmp_dir:
            log_dir = tmp_dir
            service = self.create_service(log_dir, False)
            service.start()

            try:
                service.enqueue(self.create_data("2026-03-09T07:20:25.000", 30.0))
                self.wait_for_processing()
            finally:
                service.stop()

            files = self.list_v1_files(log_dir)
            self.assertEqual(files, [])

    def test_csv_inactive_admission_skips_large_payload_work(self) -> None:
        with self.create_temp_dir() as tmp_dir:
            service = self.create_service(tmp_dir, False)
            large = self.create_data("2026-03-09T07:20:25.000", 30.0)
            large.Status = "x" * (40 * 1024**2)
            service.start()
            try:
                tracemalloc.start()
                try:
                    disabled = service.enqueue_detailed(large)
                    _, peak = tracemalloc.get_traced_memory()
                finally:
                    tracemalloc.stop()
                self.assertEqual(disabled["status"], "DISABLED")
                self.assertEqual(disabled["reason"], "auto_save_disabled")
                self.assertEqual(disabled["required_sinks"], ())
                self.assertIsNone(disabled["source_payload_hash"])
                self.assertLess(peak, 1024**2)
            finally:
                self.assertTrue(service.stop(timeout_sec=5))
            closed = service.enqueue_detailed(large)
            self.assertEqual(closed["status"], "REJECTED_CLOSED")
            self.assertEqual(closed["reason"], "persistence_closed")
            self.assertIsNone(closed["source_payload_hash"])
            self.assertEqual([disabled["producer_seq"], closed["producer_seq"]], [1, 2])
            state = service.get_runtime_state()
            self.assertEqual(state["pending_event_count"], 0)
            self.assertEqual(state["pending_payload_bytes"], 0)
            self.assertEqual(state["drop_count"], 0)
            self.assertEqual(list(tmp_dir.iterdir()), [])
            service.apply_config(auto_save=True)
            service.start()
            try:
                accepted = service.enqueue_detailed(self.create_data("2026-03-09T07:20:26.000", 31.0))
                self.assertEqual(accepted["status"], "ACCEPTED")
                self.assertEqual(accepted["producer_seq"], 3)
            finally:
                self.assertTrue(service.stop(timeout_sec=5))
            rows = self.read_rows(self.list_v1_files(tmp_dir)[0])
            self.assertEqual([float(row[3]) for row in rows[1:]], [31.0])
            self.assertEqual(service.get_runtime_state()["pending_payload_bytes"], 0)

    def test_disabled_admission_has_no_pending_work(self) -> None:
        with self.create_temp_dir() as tmp_dir:
            service = self.create_service(tmp_dir, False)
            service.start()
            try:
                result = service.enqueue_detailed(self.create_data("2026-03-09T07:20:25.000", 30.0))
                self.assertEqual(result["status"], "DISABLED")
                self.assertEqual(result["reason"], "auto_save_disabled")
                self.assertEqual(result["producer_seq"], 1)
                self.assertEqual(result["producer_instance_id"], service.logger_service_instance_id)
                self.assertEqual(result["required_sinks"], ())
                self.assertEqual(service.get_runtime_state()["queue_size"], 0)
                self.assertEqual(service.get_runtime_state()["drop_count"], 0)
            finally:
                self.assertTrue(service.stop(timeout_sec=5))
            self.assertEqual(list(tmp_dir.iterdir()), [])

    def test_v1_enabled_v2_disabled_creates_v1_only(self) -> None:
        with self.create_temp_dir() as tmp_dir:
            service = self.create_service(tmp_dir, True, csv_v1_enabled=True, csv_v2_enabled=False)
            service.start()

            try:
                service.enqueue(self.create_data("2026-03-09T07:20:25.000", 30.0))
                self.wait_for_processing()
            finally:
                service.stop()

            self.assertEqual(len(self.list_v1_files(tmp_dir)), 1)
            self.assertEqual(self.list_v2_files(tmp_dir), [])

    def test_v1_enabled_v2_enabled_creates_both_files(self) -> None:
        with self.create_temp_dir() as tmp_dir:
            service = self.create_service(tmp_dir, True, csv_v1_enabled=True, csv_v2_enabled=True)
            service.start()

            try:
                service.enqueue(self.create_data("2026-03-09T07:20:25.000", 30.0))
                self.wait_for_processing()
            finally:
                service.stop()

            self.assertEqual(len(self.list_v1_files(tmp_dir)), 1)
            v2_files = self.list_v2_files(tmp_dir)
            self.assertEqual(len(v2_files), 1)
            metadata = json.loads(v2_files[0].with_suffix(".metadata.json").read_text(encoding="utf-8"))
            self.assertTrue(metadata["schema_metadata"]["v1_csv_enabled"])

    def test_v1_disabled_v2_enabled_creates_v2_only(self) -> None:
        with self.create_temp_dir() as tmp_dir:
            service = self.create_service(tmp_dir, True, csv_v1_enabled=False, csv_v2_enabled=True)
            service.start()

            try:
                service.enqueue(self.create_data("2026-03-09T07:20:25.000", 30.0))
                self.wait_for_processing()
            finally:
                service.stop()

            self.assertEqual(self.list_v1_files(tmp_dir), [])
            v2_files = self.list_v2_files(tmp_dir)
            self.assertEqual(len(v2_files), 1)
            rows = self.read_rows(v2_files[0])
            self.assertIn("schema_version", rows[0])
            self.assertEqual(len(rows), 2)
            metadata = json.loads(v2_files[0].with_suffix(".metadata.json").read_text(encoding="utf-8"))
            self.assertFalse(metadata["schema_metadata"]["v1_csv_enabled"])

    def test_resolve_clean_git_commit_returns_valid_head_for_clean_checkout(self) -> None:
        clean_status = subprocess.CompletedProcess(["git", "status"], 0, stdout="", stderr="")
        valid_head = subprocess.CompletedProcess(
            ["git", "rev-parse"],
            0,
            stdout=f"{self.VALID_GIT_COMMIT}\n",
            stderr="",
        )

        def run(command, **kwargs):
            result = clean_status if command[1] == "status" else valid_head
            kwargs["stdout"].write(result.stdout.encode("ascii"))
            return result

        with patch("backend.version.subprocess.run", side_effect=run) as git_run:
            commit = backend_version.resolve_clean_git_commit(Path("repo"))

        self.assertEqual(commit, self.VALID_GIT_COMMIT)
        self.assertEqual(git_run.call_count, 2)

    def test_git_commit_validation_requires_exact_lowercase_sha(self) -> None:
        self.assertEqual(backend_version.validate_git_commit(self.VALID_GIT_COMMIT), self.VALID_GIT_COMMIT)
        self.assertIsNone(backend_version.validate_git_commit(f" {self.VALID_GIT_COMMIT}"))
        self.assertIsNone(backend_version.validate_git_commit(self.VALID_GIT_COMMIT.upper()))
        self.assertIsNone(backend_version.validate_git_commit("abc123"))
        self.assertIsNone(backend_version.validate_git_commit(None))

    def test_build_provenance_uses_real_clean_git_head_and_rejects_real_dirty_tree(self) -> None:
        with self.create_temp_dir() as tmp_dir:
            repo_dir = tmp_dir / "repo"
            bundle_path = tmp_dir / "bundle" / backend_version.BUILD_PROVENANCE_FILENAME
            repo_dir.mkdir()

            def run_git(*args: str) -> str:
                result = subprocess.run(
                    ["git", *args],
                    cwd=repo_dir,
                    capture_output=True,
                    text=True,
                    timeout=10.0,
                    check=True,
                )
                return result.stdout.strip()

            run_git("init")
            run_git("config", "user.email", "build-provenance@example.invalid")
            run_git("config", "user.name", "Build Provenance Test")
            tracked_path = repo_dir / "tracked.txt"
            tracked_path.write_text("clean\n", encoding="utf-8")
            run_git("add", "tracked.txt")
            run_git("commit", "-m", "fixture")
            expected_commit = run_git("rev-parse", "HEAD")

            commit = backend_version.write_build_provenance_file(repo_dir, bundle_path)

            self.assertRegex(expected_commit, r"^[0-9a-f]{40}$")
            self.assertEqual(commit, expected_commit)
            self.assertEqual(backend_version.read_bundled_git_commit(bundle_path), expected_commit)

            tracked_path.write_text("dirty\n", encoding="utf-8")
            self.assertIsNone(backend_version.resolve_clean_git_commit(repo_dir))

    def test_resolve_clean_git_commit_rejects_dirty_source(self) -> None:
        dirty_status = subprocess.CompletedProcess(
            ["git", "status"],
            0,
            stdout=" M backend/version.py\n",
            stderr="",
        )

        def run(command, **kwargs):
            kwargs["stdout"].write(dirty_status.stdout.encode("ascii"))
            return dirty_status

        with patch("backend.version.subprocess.run", side_effect=run) as git_run:
            commit = backend_version.resolve_clean_git_commit(Path("repo"))

        self.assertIsNone(commit)
        self.assertEqual(git_run.call_count, 1)

    def test_resolve_clean_git_commit_rejects_invalid_or_missing_head(self) -> None:
        clean_status = subprocess.CompletedProcess(["git", "status"], 0, stdout="", stderr="")
        invalid_head = subprocess.CompletedProcess(["git", "rev-parse"], 0, stdout="abc123\n", stderr="")

        def run(command, **kwargs):
            result = clean_status if command[1] == "status" else invalid_head
            kwargs["stdout"].write(result.stdout.encode("ascii"))
            return result

        with patch("backend.version.subprocess.run", side_effect=run):
            self.assertIsNone(backend_version.resolve_clean_git_commit(Path("repo")))
        with patch("backend.version.subprocess.run", side_effect=FileNotFoundError):
            self.assertIsNone(backend_version.resolve_clean_git_commit(Path("repo")))

    def test_build_provenance_file_round_trips_valid_commit(self) -> None:
        with self.create_temp_dir() as tmp_dir:
            provenance_path = tmp_dir / "backend" / backend_version.BUILD_PROVENANCE_FILENAME
            with patch("backend.version.resolve_clean_git_commit", return_value=self.VALID_GIT_COMMIT):
                commit = backend_version.write_build_provenance_file(tmp_dir, provenance_path)

            payload = json.loads(provenance_path.read_text(encoding="utf-8"))
            self.assertEqual(commit, self.VALID_GIT_COMMIT)
            self.assertEqual(payload["git_commit"], self.VALID_GIT_COMMIT)
            self.assertEqual(payload["schema_version"], backend_version.BUILD_PROVENANCE_SCHEMA_VERSION)
            self.assertEqual(payload["source"], backend_version.BUILD_PROVENANCE_SOURCE)
            self.assertEqual(backend_version.read_bundled_git_commit(provenance_path), self.VALID_GIT_COMMIT)

    def test_build_provenance_file_refuses_unverified_source(self) -> None:
        with self.create_temp_dir() as tmp_dir:
            provenance_path = tmp_dir / backend_version.BUILD_PROVENANCE_FILENAME
            with patch("backend.version.resolve_clean_git_commit", return_value=None):
                with self.assertRaisesRegex(RuntimeError, "clean Git worktree"):
                    backend_version.write_build_provenance_file(tmp_dir, provenance_path)

            self.assertFalse(provenance_path.exists())

    def test_build_source_verification_rejects_dirty_or_changed_commit(self) -> None:
        with patch("backend.version.resolve_clean_git_commit", return_value=self.VALID_GIT_COMMIT):
            self.assertEqual(
                backend_version.verify_build_source_commit(Path("repo"), self.VALID_GIT_COMMIT),
                self.VALID_GIT_COMMIT,
            )

        for actual_commit in (None, "abcdef1234567890abcdef1234567890abcdef12"):
            with self.subTest(actual_commit=actual_commit):
                with patch("backend.version.resolve_clean_git_commit", return_value=actual_commit):
                    with self.assertRaisesRegex(RuntimeError, "Build source changed"):
                        backend_version.verify_build_source_commit(Path("repo"), self.VALID_GIT_COMMIT)

    def test_bundled_git_commit_rejects_missing_or_invalid_payload(self) -> None:
        with self.create_temp_dir() as tmp_dir:
            provenance_path = tmp_dir / backend_version.BUILD_PROVENANCE_FILENAME
            self.assertIsNone(backend_version.read_bundled_git_commit(provenance_path))

            invalid_payloads = [
                {},
                {
                    "git_commit": "abc123",
                    "schema_version": backend_version.BUILD_PROVENANCE_SCHEMA_VERSION,
                    "source": backend_version.BUILD_PROVENANCE_SOURCE,
                },
                {
                    "git_commit": self.VALID_GIT_COMMIT,
                    "schema_version": "invalid",
                    "source": backend_version.BUILD_PROVENANCE_SOURCE,
                },
                {
                    "git_commit": self.VALID_GIT_COMMIT,
                    "schema_version": backend_version.BUILD_PROVENANCE_SCHEMA_VERSION,
                    "source": "untrusted",
                },
            ]
            for payload in invalid_payloads:
                with self.subTest(payload=payload):
                    provenance_path.write_text(json.dumps(payload), encoding="utf-8")
                    self.assertIsNone(backend_version.read_bundled_git_commit(provenance_path))

            provenance_path.write_text("{invalid", encoding="utf-8")
            self.assertIsNone(backend_version.read_bundled_git_commit(provenance_path))

    def test_runtime_commit_uses_bundled_sha_when_frozen_without_git(self) -> None:
        with self.create_temp_dir() as tmp_dir:
            provenance_path = tmp_dir / "backend" / backend_version.BUILD_PROVENANCE_FILENAME
            provenance_path.parent.mkdir(parents=True, exist_ok=True)
            provenance_path.write_text(
                json.dumps(
                    {
                        "git_commit": self.VALID_GIT_COMMIT,
                        "schema_version": backend_version.BUILD_PROVENANCE_SCHEMA_VERSION,
                        "source": backend_version.BUILD_PROVENANCE_SOURCE,
                    }
                ),
                encoding="utf-8",
            )

            with (
                patch.object(backend_version.sys, "frozen", True, create=True),
                patch.object(backend_version, "__file__", str(provenance_path.with_name("version.py"))),
                patch("backend.version.subprocess.run", side_effect=AssertionError("Git must not run")) as git_run,
            ):
                commit = backend_version.resolve_runtime_git_commit()

            self.assertEqual(commit, self.VALID_GIT_COMMIT)
            git_run.assert_not_called()

    def test_runtime_commit_keeps_clean_dev_checkout_behavior(self) -> None:
        with (
            patch.object(backend_version.sys, "frozen", False, create=True),
            patch("backend.version.resolve_clean_git_commit", return_value=self.VALID_GIT_COMMIT) as clean_git,
        ):
            commit = backend_version.resolve_runtime_git_commit(project_root=Path("repo"))

        self.assertEqual(commit, self.VALID_GIT_COMMIT)
        clean_git.assert_called_once_with(Path("repo"), payload_reservation=None, payload_byte_limit=sys.maxsize)

    def test_v2_sidecar_records_runtime_identity_and_shadow_metadata(self) -> None:
        with self.create_temp_dir() as tmp_dir:
            service = self.create_service(tmp_dir, True, csv_v1_enabled=False, csv_v2_enabled=True)

            with patch.object(service, "_resolve_clean_git_commit", return_value=self.VALID_GIT_COMMIT):
                handle, writer = service._open_v2_log_file(
                    "20260309_072025",
                    "Factory_Integrated_Log_v2",
                )

            self.assertIsNotNone(handle)
            self.assertIsNotNone(writer)
            assert handle is not None
            handle.close()

            v2_path = tmp_dir / "Factory_Integrated_Log_v2_20260309_072025.csv"
            metadata = json.loads(v2_path.with_suffix(".metadata.json").read_text(encoding="utf-8"))
            schema_metadata = metadata["schema_metadata"]
            shadow_metadata = metadata["spot_temperature_shadow_metadata"]

            self.assertEqual(
                schema_metadata["logger_service_instance_id"],
                service.logger_service_instance_id,
            )
            self.assertEqual(
                schema_metadata["logger_service_started_at"],
                service.logger_service_started_at,
            )
            self.assertEqual(schema_metadata["git_commit"], self.VALID_GIT_COMMIT)
            self.assertEqual(schema_metadata["row_unique_key"], ["logger_service_instance_id", "sample_seq"])
            self.assertIn("spot_observation_fact", schema_metadata["spot_observation_key_scope"])
            self.assertEqual(shadow_metadata["sentinel_map"]["server_pc_verified"], False)
            self.assertEqual(shadow_metadata["sentinel_map"]["verified_no_target_values"], [])
            self.assertEqual(shadow_metadata["poll_freshness_threshold_status"], "candidate_unverified_server_pc")
            self.assertIn("v2.4.0", shadow_metadata["v2_3_policy"])

    def test_v2_sidecar_frozen_runtime_records_bundled_commit_without_git(self) -> None:
        with self.create_temp_dir() as tmp_dir:
            provenance_path = tmp_dir / "bundle" / "backend" / backend_version.BUILD_PROVENANCE_FILENAME
            provenance_path.parent.mkdir(parents=True, exist_ok=True)
            provenance_path.write_text(
                json.dumps(
                    {
                        "git_commit": self.VALID_GIT_COMMIT,
                        "schema_version": backend_version.BUILD_PROVENANCE_SCHEMA_VERSION,
                        "source": backend_version.BUILD_PROVENANCE_SOURCE,
                    }
                ),
                encoding="utf-8",
            )
            service = self.create_service(tmp_dir, True, csv_v1_enabled=False, csv_v2_enabled=True)

            with (
                patch.object(backend_version.sys, "frozen", True, create=True),
                patch.object(backend_version, "__file__", str(provenance_path.with_name("version.py"))),
                patch("backend.version.subprocess.run", side_effect=AssertionError("Git must not run")) as git_run,
            ):
                handle, writer = service._open_v2_log_file(
                    "20260309_072025",
                    "Factory_Integrated_Log_v2",
                )

            self.assertIsNotNone(handle)
            self.assertIsNotNone(writer)
            assert handle is not None
            handle.close()
            git_run.assert_not_called()

            metadata_path = tmp_dir / "Factory_Integrated_Log_v2_20260309_072025.metadata.json"
            metadata = json.loads(metadata_path.read_text(encoding="utf-8"))
            self.assertEqual(metadata["schema_metadata"]["git_commit"], self.VALID_GIT_COMMIT)

    def test_v2_sidecar_rejects_invalid_git_commit_at_metadata_boundary(self) -> None:
        with self.create_temp_dir() as tmp_dir:
            service = self.create_service(tmp_dir, True, csv_v1_enabled=False, csv_v2_enabled=True)

            with patch.object(service, "_resolve_clean_git_commit", return_value="abc123"):
                handle, writer = service._open_v2_log_file(
                    "20260309_072025",
                    "Factory_Integrated_Log_v2",
                )

            self.assertIsNotNone(handle)
            self.assertIsNotNone(writer)
            assert handle is not None
            handle.close()

            metadata_path = tmp_dir / "Factory_Integrated_Log_v2_20260309_072025.metadata.json"
            metadata = json.loads(metadata_path.read_text(encoding="utf-8"))
            self.assertIsNone(metadata["schema_metadata"]["git_commit"])

    def _seed_v2_compatibility_metadata(self, root: Path, model_info: str = "") -> tuple[CSVLoggerService, Path, Path]:
        from backend.FacilityData.temperature_operational import TEMPERATURE_OPERATIONAL_RULE_VERSION

        service = self.create_service(root, True, csv_v1_enabled=False, csv_v2_enabled=True)
        service.apply_config(csv_v2_operational_fields_enabled=True, csv_v2_sidecar_enabled=True)
        contract = service._get_active_v2_contract()
        path = root / "Factory_Integrated_Log_v2_20260309_072025.csv"
        with path.open("w", encoding="utf-8-sig", newline="") as handle:
            writer = csv.writer(handle)
            writer.writerow(contract.columns)
            writer.writerow([contract.schema_version] + [""] * (len(contract.columns) - 1))
        metadata = path.with_suffix(".metadata.json")
        metadata.write_text(json.dumps({"schema_metadata": {
            "schema_version": contract.schema_version,
            "temperature_operational_rule_version": TEMPERATURE_OPERATIONAL_RULE_VERSION,
        }, "spot_configuration_snapshot": {"spot_model_info": model_info}}, ensure_ascii=False), encoding="utf-8")
        return service, path, metadata

    def test_compatibility_metadata_pressure_refuses_before_content_read(self) -> None:
        from backend.FacilityData.repository import CSV_PENDING_PAYLOAD_BYTE_LIMIT, CSVOutputBudgetExceeded

        with self.create_temp_dir() as root:
            service, path, metadata = self._seed_v2_compatibility_metadata(root, "é" * (2 * 1024**2))
            original = {file: file.read_bytes() for file in (path, metadata)}
            metadata_opens = []
            original_open = Path.open

            def observed_open(file, mode="r", *args, **kwargs):
                if file == metadata and "r" in mode:
                    metadata_opens.append(mode)
                return original_open(file, mode, *args, **kwargs)

            with service._reserve_csv_output(CSV_PENDING_PAYLOAD_BYTE_LIMIT), patch.object(Path, "open", observed_open):
                with self.assertRaises(CSVOutputBudgetExceeded):
                    service._v2_header_matches_current_schema(path)
            self.assertEqual(metadata_opens, [])
            self.assertEqual(service.get_runtime_state()["pending_payload_bytes"], 0)
            self.assertTrue(service._v2_header_matches_current_schema(path))
            self.assertEqual({file: file.read_bytes() for file in original}, original)

    def test_compatibility_metadata_extent_read_is_reserved_and_preserves_large_input(self) -> None:
        with self.create_temp_dir() as root:
            service, path, metadata = self._seed_v2_compatibility_metadata(root, "é" * (2 * 1024**2))
            original = metadata.read_bytes()
            expected_workspace = 9 * (len(original) + 1) + io.DEFAULT_BUFFER_SIZE
            original_open = Path.open
            reads = []

            class Reader:
                def __init__(self, handle):
                    self.handle = handle

                def __getattr__(self, name):
                    return getattr(self.handle, name)

                def __enter__(self):
                    return self

                def __exit__(self, *_args):
                    self.handle.close()

                def read(self, size=-1):
                    reads.append((size, service.get_runtime_state()["pending_payload_bytes"]))
                    return self.handle.read(size)

            def observed_open(file, mode="r", *args, **kwargs):
                handle = original_open(file, mode, *args, **kwargs)
                return Reader(handle) if file == metadata and "r" in mode else handle

            with patch.object(Path, "open", observed_open):
                self.assertTrue(service._v2_header_matches_current_schema(path))
            self.assertEqual(reads, [(len(original) + 1, expected_workspace)])
            self.assertEqual(service.get_runtime_state()["pending_payload_bytes"], 0)
            self.assertEqual(metadata.read_bytes(), original)
            self.assertFalse(service._csv_metadata_read_failures)

    def test_compatibility_metadata_pressure_keeps_admitted_row_until_retry(self) -> None:
        from backend.FacilityData.repository import CSVOutputBudgetExceeded

        with self.create_temp_dir() as root:
            producer = self.create_service(root, True, csv_v1_enabled=False, csv_v2_enabled=True)
            producer.apply_config(csv_v2_sidecar_enabled=True)
            producer.start()
            try:
                producer.enqueue(self.create_data("2026-03-09T07:20:25.000", 30.0))
            finally:
                self.assertTrue(producer.stop(timeout_sec=5))
            path, = root.glob("Factory_Integrated_Log*.csv")
            metadata = path.with_suffix(".metadata.json")
            original_csv, original_metadata = path.read_bytes(), metadata.read_bytes()
            service = self.create_service(root, True, csv_v1_enabled=False, csv_v2_enabled=True)
            service.apply_config(csv_v2_sidecar_enabled=True)
            reached, release, denied, retained = (threading.Event() for _ in range(4))
            check = service._v2_metadata_matches_current_schema
            flush = service._flush_v2_buffer

            def gated_check(*args, **kwargs):
                if not reached.is_set():
                    reached.set()
                    if not release.wait(5):
                        raise TimeoutError("Compatibility pressure test did not release the actual reader")
                try:
                    return check(*args, **kwargs)
                except CSVOutputBudgetExceeded:
                    denied.set()
                    raise

            def observed_flush(writer, handle, rows):
                result = flush(writer, handle, rows)
                if writer is None and handle is None and not result:
                    retained.set()
                return result

            with patch.object(service, "_v2_metadata_matches_current_schema", gated_check), \
                    patch.object(service, "_flush_v2_buffer", observed_flush):
                service.start()
                try:
                    receipt = service.enqueue_detailed(self.create_data("2026-03-09T07:20:25.000", 40.0))
                    self.assertEqual(receipt["status"], "ACCEPTED")
                    self.assertTrue(reached.wait(4))
                    initial = service.get_runtime_state()
                    workspace = 9 * (len(original_metadata) + 1) + io.DEFAULT_BUFFER_SIZE
                    # Keep the precheck denied even after the worker refunds
                    # its decoded-row scratch. A snapshot-relative hold can
                    # accidentally free this read while still blocking output.
                    pressure_size = initial["pending_payload_byte_limit"] - workspace + 1
                    self.assertGreater(pressure_size, 0)
                    self.assertLessEqual(initial["pending_payload_bytes"] + pressure_size,
                                         initial["pending_payload_byte_limit"])
                    with service._reserve_csv_output(pressure_size):
                        pressure = bytearray(pressure_size)
                        try:
                            release.set()
                            self.assertTrue(denied.wait(4), "The actual precheck did not encounter shared pressure")
                            self.assertTrue(retained.wait(4), "An unavailable writer did not retain its admitted row")
                            busy = service.get_runtime_state()
                            self.assertEqual(busy["pending_event_count"], 1)
                            self.assertEqual(busy["processing_failure_count"], 0)
                            self.assertEqual(path.read_bytes(), original_csv)
                        finally:
                            del pressure
                    deadline = time.monotonic() + 5
                    while service.get_runtime_state()["pending_event_count"]:
                        self.assertLess(time.monotonic(), deadline, "The same row did not recover without new arrivals")
                        time.sleep(.01)
                    self.assertEqual(service.get_runtime_state()["processing_failure_count"], 0)
                    self.assertEqual(metadata.read_bytes(), original_metadata)
                    with path.open(encoding="utf-8-sig", newline="") as handle:
                        rows = list(csv.DictReader(handle))
                    self.assertEqual([float(row["MainPress"]) for row in rows], [30.0, 40.0])
                    self.assertEqual(rows[1]["logger_service_instance_id"], receipt["producer_instance_id"])
                    self.assertEqual(rows[1]["sample_seq"], "1")
                    self.assertTrue(service.stop(timeout_sec=5))
                    self.assertEqual(service.get_runtime_state()["pending_payload_bytes"], 0)
                finally:
                    release.set()
                    if service.running:
                        service.stop(timeout_sec=5)

    def test_compatibility_metadata_uncertain_close_keeps_ownership_and_blocks_restart(self) -> None:
        for after_close in (False, True):
            with self.subTest(after_close=after_close), self.create_temp_dir() as root:
                service, path, metadata = self._seed_v2_compatibility_metadata(root)
                original = {file: file.read_bytes() for file in (path, metadata)}
                original_open = Path.open
                readers = []

                class Reader:
                    def __init__(self, handle):
                        self.handle = handle
                        self.close_calls = 0

                    def __getattr__(self, name):
                        return getattr(self.handle, name)

                    def __enter__(self):
                        return self

                    def __exit__(self, *_args):
                        self.close()

                    def close(self):
                        self.close_calls += 1
                        if after_close:
                            self.handle.close()
                        raise OSError("injected compatibility reader close uncertainty")

                def observed_open(file, mode="r", *args, **kwargs):
                    handle = original_open(file, mode, *args, **kwargs)
                    if file == metadata and "r" in mode:
                        reader = Reader(handle)
                        readers.append(reader)
                        return reader
                    return handle

                try:
                    with patch.object(Path, "open", observed_open):
                        with self.assertRaises(OSError):
                            service._v2_header_matches_current_schema(path)
                        self.assertFalse(service.stop(), "Unconfirmed reader cleanup must prevent a clean stop")
                        state = service.get_runtime_state()
                        self.assertEqual(state["csv_metadata_read_unresolved_count"], 1)
                        self.assertEqual(state["csv_metadata_read_unclosed_handle_count"], int(not after_close))
                        self.assertEqual(state["csv_sidecar_write_failure_count"], 0)
                        self.assertIs(service._csv_metadata_read_failures[metadata], None if after_close else readers[0])
                        self.assertEqual(metadata in service._csv_metadata_read_reservations, not after_close)
                        self.assertEqual(state["pending_payload_bytes"] > 0, not after_close)
                        with self.assertRaises(OSError):
                            service._v2_header_matches_current_schema(path)
                        self.assertEqual(len(readers), 1)
                        self.assertEqual(readers[0].close_calls, 1)
                        with self.assertRaisesRegex(RuntimeError, "metadata reader cleanup"):
                            service.start()
                    self.assertEqual({file: file.read_bytes() for file in original}, original)
                    self.assertFalse(service._csv_sidecar_generations)
                    self.assertFalse(service._csv_sidecar_receipts)
                finally:
                    for reader in readers:
                        reader.handle.close()

    def test_compatibility_metadata_parse_error_drops_doc_before_credit_refund(self) -> None:
        import gc
        import weakref

        with self.create_temp_dir() as root:
            service, path, metadata = self._seed_v2_compatibility_metadata(root, "é" * (2 * 1024**2))
            original = metadata.read_bytes()
            reserve = service._reserve_csv_output
            metadata_check = service._v2_metadata_matches_current_schema
            reading_metadata = False
            documents = []
            refunds = []
            parse_charges = []

            class Document(str):
                pass

            def failed_parse(raw):
                document = Document(raw.decode("utf-8-sig") if isinstance(raw, bytes) else raw)
                documents.append(weakref.ref(document))
                parse_charges.append(service.get_runtime_state()["pending_payload_bytes"])
                raise json.JSONDecodeError("injected metadata decode failure", document, 0)

            def observed_metadata_check(*args, **kwargs):
                nonlocal reading_metadata
                reading_metadata = True
                try:
                    return metadata_check(*args, **kwargs)
                finally:
                    reading_metadata = False

            @contextmanager
            def observed_reserve(size, **kwargs):
                with reserve(size, **kwargs):
                    try:
                        yield
                    finally:
                        # The CSV prefix now has its own earlier reservations.
                        # Keep this observer on the actual metadata call only.
                        if reading_metadata:
                            gc.collect()
                            refunds.append(all(document() is None for document in documents))

            with patch.object(json, "loads", failed_parse), patch.object(service, "_reserve_csv_output", observed_reserve), \
                    patch.object(service, "_v2_metadata_matches_current_schema", observed_metadata_check):
                with self.assertRaises((OSError, json.JSONDecodeError)) as failure:
                    service._v2_header_matches_current_schema(path)
            self.assertEqual(parse_charges, [9 * (len(original) + 1) + io.DEFAULT_BUFFER_SIZE])
            self.assertEqual(refunds, [True], "The JSON error document escaped its source reservation")
            self.assertIsNone(failure.exception.__context__)
            self.assertIsNone(failure.exception.__cause__)
            self.assertEqual(service.get_runtime_state()["pending_payload_bytes"], 0)
            self.assertEqual(metadata.read_bytes(), original)
            self.assertTrue(service._v2_header_matches_current_schema(path))

    def test_compatibility_metadata_replacement_before_read_preserves_foreign_bytes(self) -> None:
        with self.create_temp_dir() as root:
            service, path, metadata = self._seed_v2_compatibility_metadata(root)
            original_csv = path.read_bytes()
            original_metadata = metadata.read_bytes()
            foreign = original_metadata + b"\n"
            parked = root / "original.metadata.json"
            original_open = Path.open
            replaced = False

            def replaced_open(file, mode="r", *args, **kwargs):
                nonlocal replaced
                if file == metadata and "r" in mode and not replaced:
                    replaced = True
                    metadata.replace(parked)
                    metadata.write_bytes(foreign)
                return original_open(file, mode, *args, **kwargs)

            with patch.object(Path, "open", replaced_open):
                with self.assertRaises(OSError):
                    service._v2_header_matches_current_schema(path)
            self.assertTrue(replaced)
            self.assertEqual(path.read_bytes(), original_csv)
            self.assertEqual(metadata.read_bytes(), foreign)
            self.assertEqual(parked.read_bytes(), original_metadata)
            self.assertEqual(service.get_runtime_state()["pending_payload_bytes"], 0)

    def test_v2_metadata_read_uncertainty_does_not_select_schema_rollover(self) -> None:
        from backend.FacilityData.temperature_operational import TEMPERATURE_OPERATIONAL_RULE_VERSION

        cases = (("permission", PermissionError("metadata temporarily locked"), None),
                 ("read", OSError("metadata transient read error"), None),
                 ("invalid_json", None, b"{"), ("invalid_utf8", None, b"\xff"))
        for name, failure, damaged in cases:
            with self.subTest(failure=name), self.create_temp_dir() as tmp_dir:
                service = self.create_service(tmp_dir, True, csv_v1_enabled=False, csv_v2_enabled=True)
                service.apply_config(csv_v2_operational_fields_enabled=True, csv_v2_sidecar_enabled=True)
                contract = service._get_active_v2_contract()
                path = tmp_dir / "Factory_Integrated_Log_v2_20260309_072025.csv"
                with path.open("w", encoding="utf-8-sig", newline="") as handle:
                    writer = csv.writer(handle)
                    writer.writerow(contract.columns)
                    writer.writerow([contract.schema_version, *[""] * (len(contract.columns) - 1)])
                metadata_path = path.with_suffix(".metadata.json")
                metadata_text = json.dumps({"schema_metadata": {
                    "schema_version": contract.schema_version,
                    "temperature_operational_rule_version": TEMPERATURE_OPERATIONAL_RULE_VERSION,
                }})
                metadata_path.write_text(metadata_text, encoding="utf-8")
                if damaged is not None:
                    metadata_path.write_bytes(damaged)
                original = {file: file.read_bytes() for file in tmp_dir.iterdir()}
                open_file = Path.open

                def temporarily_locked(file, mode="r", *args, **kwargs):
                    if file == metadata_path and "r" in mode and failure is not None:
                        raise failure
                    return open_file(file, mode, *args, **kwargs)

                with patch.object(Path, "open", temporarily_locked):
                    handle, writer = service._open_v2_log_file("20260309_072025", "Factory_Integrated_Log_v2")
                    if handle is not None:
                        handle.close()
                self.assertEqual(set(tmp_dir.iterdir()), set(original),
                                 "An unreadable current contract must not create a schema rollover")
                for file, content in original.items():
                    self.assertEqual(file.read_bytes(), content)
                self.assertIsNone(handle)
                self.assertIsNone(writer)
                if damaged is not None:
                    # Explicit fixture repair is separate from the product's
                    # refusal; the open operation must not rewrite bad data.
                    metadata_path.write_text(metadata_text, encoding="utf-8")
                    original[metadata_path] = metadata_path.read_bytes()
                handle, writer = service._open_v2_log_file("20260309_072025", "Factory_Integrated_Log_v2")
                try:
                    self.assertIsNotNone(handle)
                    self.assertIsNotNone(writer)
                    self.assertEqual(service._current_v2_csv_path, path)
                finally:
                    if handle is not None:
                        handle.close()
                self.assertEqual({file: file.read_bytes() for file in tmp_dir.iterdir()}, original)

    def test_v2_writer_refuses_append_when_existing_header_mismatches_schema(self) -> None:
        with self.create_temp_dir() as tmp_dir:
            service = self.create_service(tmp_dir, True, csv_v1_enabled=False, csv_v2_enabled=True)
            v2_path = tmp_dir / "Factory_Integrated_Log_v2_20260309_072025.csv"
            with v2_path.open("w", encoding="utf-8-sig", newline="") as handle:
                writer = csv.writer(handle)
                writer.writerow(V2_CSV_COLUMNS[:-1])

            with self.assertLogs("SmartFactoryLoggerV2", level="ERROR") as logs:
                handle, writer = service._open_v2_log_file(
                    "20260309_072025",
                    "Factory_Integrated_Log_v2",
                )

            self.assertIsNone(handle)
            self.assertIsNone(writer)
            self.assertTrue(any("schema mismatch" in message for message in logs.output))
            self.assertEqual(self.read_rows(v2_path)[0], V2_CSV_COLUMNS[:-1])
            self.assertFalse(v2_path.with_suffix(".metadata.json").exists())

    def test_v1_disabled_v2_disabled_falls_back_to_v1(self) -> None:
        with self.create_temp_dir() as tmp_dir:
            with self.assertLogs("SmartFactoryLoggerV2", level="WARNING") as logs:
                service = self.create_service(tmp_dir, True, csv_v1_enabled=False, csv_v2_enabled=False)

            self.assertTrue(service.csv_v1_enabled)
            self.assertTrue(any("cannot disable both v1 and v2 writers" in message for message in logs.output))
            service.start()

            try:
                service.enqueue(self.create_data("2026-03-09T07:20:25.000", 30.0))
                self.wait_for_processing()
            finally:
                service.stop()

            self.assertEqual(len(self.list_v1_files(tmp_dir)), 1)
            self.assertEqual(self.list_v2_files(tmp_dir), [])

    def test_runtime_state_reports_logging_config(self) -> None:
        with self.create_temp_dir() as tmp_dir:
            service = self.create_service(tmp_dir, True)

            runtime_state = service.get_runtime_state()

            self.assertTrue(runtime_state["auto_save"])
            self.assertEqual(runtime_state["log_path"], str(tmp_dir))

    def test_rows_are_retained_until_file_open_succeeds(self) -> None:
        with self.create_temp_dir() as tmp_dir:
            service = self.create_service(tmp_dir, True)
            original_open = service._open_log_file
            attempts = {"count": 0}

            def delayed_open(timestamp_str: str, prefix: str):
                attempts["count"] += 1
                if attempts["count"] <= 3:
                    return None, None
                return original_open(timestamp_str, prefix)

            with patch.object(service, "_open_log_file", side_effect=delayed_open):
                service.start()
                try:
                    service.enqueue(self.create_data("2026-03-09T07:20:25.000", 30.0))
                    service.enqueue(self.create_data("2026-03-09T07:20:25.100", 31.0))
                    time.sleep(1.2)
                finally:
                    service.stop()

            files = self.list_v1_files(tmp_dir)
            self.assertEqual(len(files), 1)
            rows = self.read_rows(files[0])
            self.assertEqual([row[1] for row in rows[1:]], ["07:20:25.000", "07:20:25.100"])

    def test_health_exposes_runtime_identifiers(self) -> None:
        if backend_app is None:
            payload = get_runtime_info()
            self.assertEqual(payload["app_version"], __version__)
            self.assertIn(payload["runtime_kind"], {"dev", "frozen"})
            self.assertTrue(payload["executable_path"])
            self.assertIn("executable_mtime", payload)
            return

        payload = asyncio.run(backend_app.health(Request({"type": "http", "headers": []}), Response()))
        self.assertEqual(payload["app_version"], __version__)
        self.assertIn(payload["runtime_kind"], {"dev", "frozen"})
        self.assertTrue(payload["executable_path"])
        self.assertIn("executable_mtime", payload)

    def test_env_float_parses_float_value(self) -> None:
        with _override_test_env("SFL_RUNTIME_FLOAT", "1.5"):
            self.assertEqual(config._env_float("SFL_RUNTIME_FLOAT", 3.0), 1.5)

if __name__ == "__main__":
    unittest.main()
