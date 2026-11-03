import csv
import hashlib
import io
import itertools
import json
import os
import sys
import tempfile
import tracemalloc
import unittest
from contextlib import ExitStack, contextmanager, nullcontext
from pathlib import Path
from unittest.mock import MagicMock, patch

from backend.FacilityData.spot_observation_fact import (
    SPOT_OBSERVATION_FACT_COLUMNS,
    SPOT_OBSERVATION_FACT_SCHEMA_VERSION,
    SPOT_OBSERVATION_FACT_V1_2_1_COLUMNS,
    SPOT_OBSERVATION_FACT_V1_2_1_SCHEMA_VERSION,
    FactPayloadBudgetExceeded,
    SpotObservationFactWriter,
    build_spot_observation_fact,
    build_spot_observation_fact_manifest,
    build_spot_observation_key,
    derive_spot_diagnostic_evidence_codes,
    encode_spot_diagnostic_evidence_codes,
    _file_sha256_digest,
)
from backend.FacilityData.spot_diagnostics import SPOT_DIAGNOSTIC_OUTPUT_FIELDS
from scripts.validate_csv_v2_shadow import validate_spot_observation_fact_invariants


class SpotObservationFactTests(unittest.TestCase):
    def test_realtime_csv_profile_workspace_agrees_with_lean_vectors(self):
        from backend.FacilityData.spot_observation_fact import _realtime_csv_workspace

        # Printed by the independently checked RealtimeCsvProfileBudget model.
        # N=0/1 retain duplicate H choices: 120 comparisons, 114 unique inputs.
        vectors = [
            (0, 0, False, 278528),
            (0, 0, True, 286720),
            (0, 0, False, 278528),
            (0, 0, True, 286720),
            (0, 0, False, 278528),
            (0, 0, True, 286720),
            (1, 0, False, 278540),
            (1, 0, True, 286723),
            (1, 1, False, 278544),
            (1, 1, True, 286724),
            (1, 1, False, 278544),
            (1, 1, True, 286724),
            (4095, 0, False, 327668),
            (4095, 0, True, 299005),
            (4095, 17, False, 327736),
            (4095, 17, True, 299022),
            (4095, 4095, False, 344048),
            (4095, 4095, True, 303100),
            (4096, 0, False, 327680),
            (4096, 0, True, 299008),
            (4096, 17, False, 327748),
            (4096, 17, True, 299025),
            (4096, 4096, False, 344064),
            (4096, 4096, True, 303104),
            (4097, 0, False, 344076),
            (4097, 0, True, 323587),
            (4097, 17, False, 344144),
            (4097, 17, True, 323604),
            (4097, 4097, False, 360464),
            (4097, 4097, True, 327684),
            (8191, 0, False, 393204),
            (8191, 0, True, 335869),
            (8191, 17, False, 393272),
            (8191, 17, True, 335886),
            (8191, 8191, False, 425968),
            (8191, 8191, True, 344060),
            (8192, 0, False, 393216),
            (8192, 0, True, 335872),
            (8192, 17, False, 393284),
            (8192, 17, True, 335889),
            (8192, 8192, False, 425984),
            (8192, 8192, True, 344064),
            (8193, 0, False, 425996),
            (8193, 0, True, 385027),
            (8193, 17, False, 426064),
            (8193, 17, True, 385044),
            (8193, 8193, False, 458768),
            (8193, 8193, True, 393220),
            (1048575, 0, False, 17039348),
            (1048575, 0, True, 9699325),
            (1048575, 17, False, 17039416),
            (1048575, 17, True, 9699342),
            (1048575, 1048575, False, 21233648),
            (1048575, 1048575, True, 10747900),
            (1048576, 0, False, 17039360),
            (1048576, 0, True, 9699328),
            (1048576, 17, False, 17039428),
            (1048576, 17, True, 9699345),
            (1048576, 1048576, False, 21233664),
            (1048576, 1048576, True, 10747904),
            (1048577, 0, False, 21233676),
            (1048577, 0, True, 15990787),
            (1048577, 17, False, 21233744),
            (1048577, 17, True, 15990804),
            (1048577, 1048577, False, 25427984),
            (1048577, 1048577, True, 17039364),
            (4194303, 0, False, 67370996),
            (4194303, 0, True, 38010877),
            (4194303, 17, False, 67371064),
            (4194303, 17, True, 38010894),
            (4194303, 4194303, False, 84148208),
            (4194303, 4194303, True, 42205180),
            (4194304, 0, False, 67371008),
            (4194304, 0, True, 38010880),
            (4194304, 17, False, 67371076),
            (4194304, 17, True, 38010897),
            (4194304, 4194304, False, 84148224),
            (4194304, 4194304, True, 42205184),
            (4194305, 0, False, 84148236),
            (4194305, 0, True, 63176707),
            (4194305, 17, False, 84148304),
            (4194305, 17, True, 63176724),
            (4194305, 4194305, False, 100925456),
            (4194305, 4194305, True, 67371012),
            (4294967295, 0, False, 68719738868),
            (4294967295, 0, True, 38654967805),
            (4294967295, 17, False, 68719738936),
            (4294967295, 17, True, 38654967822),
            (4294967295, 4294967295, False, 85899608048),
            (4294967295, 4294967295, True, 42949935100),
            (4294967296, 0, False, 68719738880),
            (4294967296, 0, True, 38654967808),
            (4294967296, 17, False, 68719738948),
            (4294967296, 17, True, 38654967825),
            (4294967296, 4294967296, False, 85899608064),
            (4294967296, 4294967296, True, 42949935104),
            (4294967297, 0, False, 85899608076),
            (4294967297, 0, True, 64424771587),
            (4294967297, 17, False, 85899608144),
            (4294967297, 17, True, 64424771604),
            (4294967297, 4294967297, False, 103079477264),
            (4294967297, 4294967297, True, 68719738884),
            (18446744073709551615, 0, False, 295147905179353087988),
            (18446744073709551615, 0, True, 166020696663386226685),
            (18446744073709551615, 17, False, 295147905179353088056),
            (18446744073709551615, 17, True, 166020696663386226702),
            (18446744073709551615, 18446744073709551615, False, 368934881474191294448),
            (18446744073709551615, 18446744073709551615, True, 184467440737095778300),
            (18446744073709551616, 0, False, 295147905179353088000),
            (18446744073709551616, 0, True, 166020696663386226688),
            (18446744073709551616, 17, False, 295147905179353088068),
            (18446744073709551616, 17, True, 166020696663386226705),
            (18446744073709551616, 18446744073709551616, False, 368934881474191294464),
            (18446744073709551616, 18446744073709551616, True, 184467440737095778304),
            (18446744073709551617, 0, False, 368934881474191294476),
            (18446744073709551617, 0, True, 276701161105643536387),
            (18446744073709551617, 17, False, 368934881474191294544),
            (18446744073709551617, 17, True, 276701161105643536404),
            (18446744073709551617, 18446744073709551617, False, 442721857769029500944),
            (18446744073709551617, 18446744073709551617, True, 295147905179353088004),
        ]
        self.assertEqual(len(vectors), 120)
        self.assertEqual(len({(n, h, ascii_only) for n, h, ascii_only, _ in vectors}), 114)
        for size, header, ascii_only, expected in vectors:
            with self.subTest(N=size, H=header, ASCII=ascii_only):
                self.assertEqual(_realtime_csv_workspace(size, header, ascii_only=ascii_only), expected)

    def test_realtime_csv_profile_matches_csv_oracle_across_raw_chunks(self):
        from backend.FacilityData import spot_observation_fact as fact_module

        sources = [b"", b"\xef\xbb\xbf", b"\n1,2\n", b'a,b\n"unclosed\nrow',
                   b'a,b\n"a"suffix,b\r\n', b'a,b\r\n"a""b",x\r\n', b'a\r',
                   b'"header\nmultiline",value\r\nx,y\r\n', b"\xef\xbb\xbf\n1,2\n",
                   '"헤더🙂\r\n다음",value\n1,2\n'.encode("utf-8")]
        for newline in ("\n", "\r", "\r\n"):
            for fields in (("plain", "x" * 4097), ("😀", "line\nquoted\"value"), ("\x00", "é\r\nx")):
                stream = io.StringIO(newline="")
                writer = csv.writer(stream, lineterminator=newline)
                writer.writerow(["sample_seq", "value"])
                writer.writerow([1, fields[0]])
                writer.writerow([2, fields[1]])
                sources.extend((stream.getvalue().encode("utf-8"), b"\xef\xbb\xbf" + stream.getvalue().encode("utf-8")))

        class Chunked(io.BytesIO):
            def __init__(self, value, chunk):
                super().__init__(value)
                self.chunk = chunk

            def readinto(self, target):
                with memoryview(target) as view:
                    return super().readinto(view[:min(len(view), self.chunk)])

        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "profile.csv"
            for original in sources:
                decoded = original.decode("utf-8-sig")
                text = io.StringIO(decoded, newline="")
                native = csv.reader(text)
                lengths, previous = [], 0
                for _ in native:
                    position = text.tell()
                    lengths.append(len(decoded[previous:position].encode("utf-8")))
                    previous = position
                bom = original.startswith(b"\xef\xbb\xbf")
                if lengths:
                    lengths[0] += 3 if bom else 0
                else:
                    lengths = [len(original)]
                expected = max(lengths), lengths[0], decoded.isascii(), bom
                for chunk in (1, 2, 3, 7, 8192):
                    with self.subTest(original=original[:70], chunk=chunk):
                        self.assertEqual(fact_module._summary_csv_record_profile(Chunked(original, chunk)), expected)
                        self.assertEqual(fact_module._summary_csv_record_bytes(Chunked(original, chunk)), expected[0])
                path.write_bytes(original)
                with fact_module._summary_fact_reader(path, lambda *_: nullcontext(), retain_consumer_row=True) as reader:
                    self.assertEqual(list(reader), list(csv.DictReader(io.StringIO(decoded, newline=""))))
                self.assertEqual(path.read_bytes(), original)

    def test_realtime_ascii_guard_rejects_changed_profile_before_decode(self):
        from backend.FacilityData import spot_observation_fact as fact_module

        base = b"name\n" + b"x" * 8192 + b"\n"
        cases = ((base, base.replace(b"xxxx", "😀".encode(), 1)),
                 (base, base[:-5] + "😀".encode() + base[-1:]),
                 (base, base.replace(b"name", "😀".encode(), 1)),
                 (b"a\n" + b"x" * 4096 + b"\n", b"longer-header\n" + b"x" * 4096 + b"\n"),
                 (base, base + b"y" * 16384 + b"\n"),
                 (b"\xef\xbb\xbf" + base, b"abc" + base),
                 (b"\xef\xbb\xbf" + base, b"\xef\xbb"))
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "changed.csv"
            for original, changed in cases:
                with self.subTest(changed=changed[:30]):
                    path.write_bytes(original)
                    active = 0

                    @contextmanager
                    def reserve(size, reason):
                        nonlocal active
                        active += size
                        try:
                            if reason == "fact_summary_csv_byte_limit":
                                path.write_bytes(changed)
                            yield None
                        finally:
                            active -= size

                    with self.assertRaises(csv.Error):
                        with fact_module._summary_fact_reader(path, reserve, retain_consumer_row=True) as reader:
                            list(reader)
                    self.assertEqual(active, 0)
                    self.assertEqual(path.read_bytes(), changed)

        for bom in (False, True):
            original = (b"\xef\xbb\xbf" if bom else b"") + b"header\r\nvalue\r\n"
            for chunk in (1, 2, 3, 7, 8192):
                with self.subTest(bom=bom, chunk=chunk):
                    raw = io.BytesIO(original)
                    # Feed the guard one small target at a time, including BOM splits.
                    guard = fact_module._SummaryAsciiRaw(raw, bom)
                    result = bytearray()
                    target = bytearray(chunk)
                    while count := guard.readinto(target):
                        result.extend(target[:count])
                    self.assertEqual(result, original)
                    guard.close()
                    self.assertTrue(raw.closed)
                    self.assertTrue(guard.closed)
                    self.assertIsNone(guard.raw)

    def test_summary_sha_comparison_grants_and_error_cleanup(self):
        from backend.FacilityData import spot_observation_fact as fact_module

        expected = hashlib.sha256(b"original fact").hexdigest()
        self.assertEqual(hashlib.sha256().digest_size * 2, 64)
        for mode in (None, 64, 63, 0, -1, "denied", "error", "mismatch"):
            with self.subTest(mode=mode):
                active, calls, releases = 0, [], []
                injected, cause = OSError("injected hex failure"), OSError("original unrelated cause")
                injected.__cause__ = cause

                @contextmanager
                def reserve(size, reason):
                    nonlocal active
                    self.assertEqual((size, reason), (64, "fact_summary_hex_byte_limit"))
                    if mode == "denied":
                        raise FactPayloadBudgetExceeded(reason)
                    active = size
                    try:
                        yield mode if mode in (None, 64, 63, 0, -1) else size
                    finally:
                        frame = sys._getframe()
                        try:
                            while frame and frame.f_code.co_name != "_sha256_matches":
                                frame = frame.f_back
                            self.assertIsNotNone(frame)
                            self.assertIsNone(frame.f_locals.get("actual"))
                        finally:
                            del frame
                        if mode == "error":
                            self.assertIs(sys.exception(), injected)
                            trace = injected.__traceback__
                            while trace:
                                if trace.tb_frame.f_code.co_name == "hexdigest":
                                    self.assertIsNone(trace.tb_frame.f_locals.get("rendered"))
                                trace = trace.tb_next
                        releases.append(active)
                        active = 0

                class Digest:
                    def hexdigest(inner):
                        self.assertEqual(active, 64)
                        calls.append("hex")
                        rendered = expected.encode("ascii").decode("ascii")
                        if mode == "error":
                            raise injected
                        return "0" * 64 if mode == "mismatch" else rendered

                if mode in (63, 0, -1, "denied"):
                    with self.assertRaises(FactPayloadBudgetExceeded) as caught:
                        fact_module._sha256_matches(Digest(), expected, reserve)
                    self.assertEqual(caught.exception.reason, "fact_summary_hex_byte_limit")
                    self.assertEqual(calls, [])
                elif mode == "error":
                    with self.assertRaises(OSError) as caught:
                        fact_module._sha256_matches(Digest(), expected, reserve)
                    self.assertIs(caught.exception, injected)
                    self.assertIs(caught.exception.__cause__, cause)
                else:
                    self.assertIs(fact_module._sha256_matches(Digest(), expected, reserve), mode != "mismatch")
                    self.assertEqual(calls, ["hex"])
                self.assertEqual(active, 0)
                self.assertEqual(releases, [] if mode == "denied" else [64])

    def test_summary_expected_hash_reuses_owned_string_and_keeps_legacy_output(self):
        from backend.FacilityData import spot_observation_fact as fact_module

        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "fact.csv"
            content = b"original bytes" * 4097
            path.write_bytes(content)
            expected = hashlib.sha256(content).hexdigest()
            active, requested = {}, []

            @contextmanager
            def reserve(size, reason):
                if reason == "fact_summary_hex_byte_limit":
                    self.assertEqual(active.get("fact_summary_hash_byte_limit", 0), 0)
                active[reason] = size
                requested.append((size, reason))
                try:
                    yield size
                finally:
                    active[reason] = 0

            actual = fact_module._file_sha256(path, expected_sha256=expected, payload_reservation=reserve)
            self.assertIs(actual, expected)
            self.assertEqual(requested, [(4096, "fact_summary_hash_byte_limit"), (64, "fact_summary_hex_byte_limit")])
            self.assertFalse(any(active.values()))
            with self.assertRaisesRegex(RuntimeError, "captured manifest"):
                fact_module._file_sha256(path, expected_sha256="0" * 64, payload_reservation=reserve)
            self.assertFalse(any(active.values()))
            self.assertEqual(fact_module._file_sha256(path), expected)
            requested.clear()
            self.assertEqual(fact_module._file_sha256(path, payload_reservation=reserve), expected)
            self.assertEqual(requested, [(4096, "fact_summary_hash_byte_limit")],
                             "legacy standalone output has no captured runtime result to borrow")
            requested.clear()
            self.assertEqual(fact_module._file_sha256(path.with_name("missing"),
                             expected_sha256=expected, payload_reservation=reserve), "")
            self.assertEqual(requested, [])
            self.assertEqual(path.read_bytes(), content)

    def test_summary_json_workspace_agrees_with_lean_vectors(self):
        from backend.FacilityData.spot_observation_fact import _summary_csv_workspace, _summary_json_workspace

        # Fixed outputs printed by Model/SummaryJsonBudget.lean. Large values
        # are arithmetic-only; no buffer is allocated for these vectors.
        vectors = [
            (0, 0, 0, 0, 278528), (0, 1, 0, 16, 278544), (0, 0, 1, 12, 278540),
            (1, 0, 0, 0, 278536), (1, 1, 0, 12, 278548), (1, 0, 1, 8, 278544),
            (1, 1, 1, 24, 278560), (2, 0, 1, 4, 278548), (3, 1, 0, 4, 278556),
            (5, 1, 1, 8, 278576), (4, 1, 1, 12, 278572), (6, 1, 1, 4, 278580),
            (8, 2, 1, 12, 278604), (7, 2, 1, 16, 278600), (9, 2, 1, 8, 278608),
            (4096, 1024, 512, 6144, 317440), (4095, 1024, 512, 6148, 317436),
            (4097, 1024, 512, 6140, 333828),
            (1048576, 262144, 131072, 1572864, 14417920),
            (1048575, 262144, 131072, 1572868, 14417916),
            (1048577, 262144, 131072, 1572860, 18612228),
            (1048576, 1048576, 0, 12582912, 25427968), (1048576, 0, 1048576, 8388608, 21233664),
            (4294967296, 1073741824, 536870912, 6442450944, 57982320640),
            (4294967295, 1073741824, 536870912, 6442450948, 57982320636),
            (4294967297, 1073741824, 536870912, 6442450940, 75162189828),
            (18446744073709551616, 4611686018427387904, 2305843009213693952,
             27670116110564327424, 249031044995079208960),
            (18446744073709551615, 4611686018427387904, 2305843009213693952,
             27670116110564327428, 249031044995079208956),
            (18446744073709551617, 4611686018427387904, 2305843009213693952,
             27670116110564327420, 322818021289917415428),
            (18446744073709551617, 18446744073709551617, 0,
             221360928884514619404, 516508834063867707412),
            (18446744073709551617, 0, 18446744073709551617,
             147573952589676412936, 442721857769029500944),
            (18446744073709551617, 18446744073709551617, 18446744073709551617,
             442721857769029238808, 737869762948382326816),
        ]
        self.assertEqual(len(vectors), 32)
        for size, arrays, provenance, extra, combined in vectors:
            with self.subTest(size=size, arrays=arrays, provenance=provenance):
                actual = _summary_json_workspace(size, arrays, provenance)
                self.assertEqual(actual, extra)
                self.assertEqual(_summary_csv_workspace(size) + actual, combined)

    def test_summary_json_grants_cleanup_and_offline_compatibility(self):
        from backend.FacilityData import spot_observation_fact as fact_module

        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "fact.csv"
            provenance = json.dumps({"alarm_low_signal": "😀" + "x" * 8192 + "\n" + "y" * 8192},
                                    ensure_ascii=False)
            with path.open("w", encoding="utf-8-sig", newline="") as handle:
                writer = csv.DictWriter(handle, fieldnames=SPOT_OBSERVATION_FACT_COLUMNS)
                writer.writeheader()
                writer.writerow({"spot_observation_key": "grant:1", "spot_service_instance_id": "grant",
                                 "spot_poll_seq": "1", "evidence_provenance_json": provenance,
                                 "diagnostics_missing_fields": '["e1out"]',
                                 "spot_diagnostic_evidence_codes": '["alarm_low_signal"]'})
            original = path.read_bytes()
            expected = fact_module.summarize_spot_observation_fact(fact_path=path)
            for mode in (0, -1, "short", "denied", None, "exact", "error"):
                with self.subTest(mode=mode):
                    active, calls = {}, []
                    injected = OSError("JSON interpretation failed")
                    original_loads = json.loads

                    @contextmanager
                    def reserve(size, reason):
                        if reason == "fact_summary_json_byte_limit" and mode == "denied":
                            raise FactPayloadBudgetExceeded(reason)
                        active[reason] = size
                        try:
                            yield (size if mode == "exact" or mode == "error" else size - 1 if mode == "short"
                                   else mode) if reason == "fact_summary_json_byte_limit" else size
                        finally:
                            if reason == "fact_summary_json_byte_limit":
                                frame = sys._getframe()
                                try:
                                    while frame and frame.f_code.co_name != "_summary_diagnostic_counts":
                                        frame = frame.f_back
                                    self.assertIsNotNone(frame)
                                    self.assertTrue(all(frame.f_locals.get(name) is None for name in
                                                        ("missing", "evidence_codes", "provenance", "value")))
                                finally:
                                    del frame
                                if mode == "error":
                                    error = sys.exception()
                                    self.assertIs(error, injected)
                                    trace = error.__traceback__
                                    while trace:
                                        if trace.tb_frame.f_code.co_name == "observed_loads":
                                            self.assertIsNone(trace.tb_frame.f_locals.get("decoded"))
                                        trace = trace.tb_next
                            active[reason] = 0

                    def observed_loads(value, *args, **kwargs):
                        calls.append(value)
                        decoded = original_loads(value, *args, **kwargs)
                        if value == provenance and mode == "error":
                            raise injected
                        return decoded

                    with patch.object(fact_module.json, "loads", observed_loads):
                        if mode in (None, "exact"):
                            self.assertEqual(fact_module.summarize_spot_observation_fact(
                                fact_path=path, payload_reservation=reserve), expected)
                            self.assertGreaterEqual(len(calls), 3)
                        elif mode == "error":
                            with self.assertRaises(OSError) as caught:
                                fact_module.summarize_spot_observation_fact(fact_path=path, payload_reservation=reserve)
                            self.assertIs(caught.exception, injected)
                        else:
                            with self.assertRaises(FactPayloadBudgetExceeded) as caught:
                                fact_module.summarize_spot_observation_fact(fact_path=path, payload_reservation=reserve)
                            self.assertEqual(caught.exception.reason, "fact_summary_json_byte_limit")
                            self.assertEqual(calls, [], "a short or denied grant reached JSON interpretation")
                    self.assertFalse(any(active.values()))
                    self.assertEqual(path.read_bytes(), original)

            def unexpected_reservation(*_):
                self.fail("JSON without an extra content requirement requested another reservation")

            row = {"diagnostics_missing_fields": '["e1out"]',
                   "spot_diagnostic_evidence_codes": '["alarm_low_signal"]',
                   "evidence_provenance_json": '{"alarm_low_signal": {}}'}
            missing, codes, matched = fact_module._summary_diagnostic_counts(row, 1024**2, unexpected_reservation)
            self.assertEqual((missing, codes, matched), (("e1out",), 1, 1))
            self.assertTrue(any(missing[0] is field for field in fact_module.SPOT_DIAGNOSTIC_OUTPUT_FIELDS))

    def test_json_diagnostic_arrays_skip_nonstring_rendering_and_keep_iterable_contract(self):
        from backend.FacilityData import spot_observation_fact as fact_module
        from backend.FacilityData.spot_diagnostics import parse_diagnostics_missing_fields

        missing_values = [None, False, 123, 1.5, {}, [], {"e1out": "x" * 8192},
                          ["e1out", "😀" * 8192], " e1out ", "alarm_low_signal", "signalpc"]
        for first in missing_values:
            for last in (None, "e1out", "alarm_low_signal"):
                values = [first, last]
                source = " \n" + json.dumps(values, ensure_ascii=False) + "\r "
                expected_missing = tuple(sorted({str(value).strip() for value in values
                                                  if str(value).strip() in fact_module.SPOT_DIAGNOSTIC_OUTPUT_FIELDS}))
                expected_codes = tuple(sorted({str(value) for value in values
                                               if str(value) in fact_module.SPOT_DIAGNOSTIC_EVIDENCE_CODES}))
                self.assertEqual(parse_diagnostics_missing_fields(source), expected_missing)
                self.assertEqual(fact_module.parse_spot_diagnostic_evidence_codes(source), expected_codes)

        class DoNotRender:
            def __str__(self):
                raise AssertionError("a decoded non-string entry was rendered")

        with patch.object(fact_module.json, "loads", return_value=[DoNotRender(), "e1out", "alarm_low_signal"]):
            self.assertEqual(parse_diagnostics_missing_fields('[{}, "e1out"]'), ("e1out",))
            self.assertEqual(fact_module.parse_spot_diagnostic_evidence_codes('[{}, "alarm_low_signal"]'),
                             ("alarm_low_signal",))

        class LegacyName:
            def __init__(self, text):
                self.text = text

            def __str__(self):
                return self.text

        self.assertEqual(parse_diagnostics_missing_fields([LegacyName("e1out")]), ("e1out",))
        self.assertEqual(fact_module.parse_spot_diagnostic_evidence_codes([LegacyName("alarm_low_signal")]),
                         ("alarm_low_signal",))

    def test_runtime_summary_reserves_json_before_interpretation(self):
        from backend.FacilityData import spot_observation_fact as fact_module

        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "fact.csv"
            provenance = json.dumps({"alarm_low_signal": "😀" + "x" * 131072 + "\n" + "y" * 131072},
                                    ensure_ascii=False)
            values = {"spot_observation_key": "json:1", "spot_service_instance_id": "json", "spot_poll_seq": "1",
                      "diagnostics_missing_fields": '["e1out"]',
                      "spot_diagnostic_evidence_codes": '["alarm_low_signal"]',
                      "evidence_provenance_json": provenance}
            with path.open("w", encoding="utf-8-sig", newline="") as handle:
                writer = csv.DictWriter(handle, fieldnames=SPOT_OBSERVATION_FACT_COLUMNS)
                writer.writeheader()
                writer.writerow(values)
            original = path.read_bytes()
            record_bytes = fact_module._summary_csv_record_bytes(io.BytesIO(original))
            arrays = len(values["diagnostics_missing_fields"]) + len(values["spot_diagnostic_evidence_codes"])
            expected_extra = max(0, 16 * arrays + 12 * len(provenance) - 4 * record_bytes)
            self.assertGreater(expected_extra, 0)
            active, events = {}, []
            original_loads = json.loads

            @contextmanager
            def reserve(size, reason):
                active[reason] = size
                events.append((size, reason))
                try:
                    yield size
                finally:
                    active[reason] = 0

            def observed_loads(value, *args, **kwargs):
                if value == provenance:
                    self.assertGreaterEqual(active.get("fact_summary_json_byte_limit", 0), expected_extra,
                                            "nested JSON was interpreted without its extra workspace")
                return original_loads(value, *args, **kwargs)

            with patch.object(fact_module.json, "loads", observed_loads):
                result = fact_module.summarize_spot_observation_fact(fact_path=path, payload_reservation=reserve)
            self.assertIn((expected_extra, "fact_summary_json_byte_limit"), events)
            self.assertEqual(result["row_count"], 1)
            self.assertEqual(result["diagnostics_missing_field_counts"], {"e1out": 1})
            self.assertEqual(result["evidence_provenance_coverage"]["provenance_code_count"], 1)
            self.assertEqual(result["sha256"], hashlib.sha256(original).hexdigest())
            self.assertFalse(any(active.values()))
            self.assertEqual(path.read_bytes(), original)

    def test_runtime_decode_error_releases_input_aliases_before_credit_return(self):
        from backend.FacilityData import spot_observation_fact as fact_module

        original_wrapper = io.TextIOWrapper
        retained = []

        def decoder_input_bytes(error):
            contents = [error.object, *error.args]
            trace = error.__traceback__
            while trace is not None:
                frame = trace.tb_frame
                if "codecs" in frame.f_code.co_filename or frame.f_code.co_filename.endswith("utf_8_sig.py"):
                    contents.extend(frame.f_locals.values())
                    decoder = frame.f_locals.get("self")
                    contents.append(getattr(decoder, "buffer", b""))
                trace = trace.tb_next
            return sum(len(value) for value in {id(value): value for value in contents
                                               if isinstance(value, (bytes, bytearray))}.values())

        for bom in (False, True):
            for late in (False, True):
                for kind, invalid in (("start", b"\xff" * 10000),
                                      ("continuation", b"\xe1x" * 5000),
                                      ("truncated", b"x" * 9999 + b"\xe1")):
                    with self.subTest(bom=bom, late=late, kind=kind), tempfile.TemporaryDirectory() as tmp:
                        path = Path(tmp) / "fact.csv"
                        original = (b"\xef\xbb\xbf" if bom else b"") + b"a,b\r\n" + (
                            b"v,z\r\n" * (1800 if late else 0)) + invalid
                        path.write_bytes(original)
                        observed, exits = [], []
                        active = 0
                        primary = RuntimeError("existing primary failure")
                        primary_cause = ValueError("earlier cause")
                        primary.__cause__ = primary_cause

                        class ObservedText:
                            def __init__(self, stream):
                                self.stream = stream

                            def __getattr__(self, name):
                                return getattr(self.stream, name)

                            def readline(self, limit):
                                try:
                                    return self.stream.readline(limit)
                                except UnicodeDecodeError as error:
                                    observed.append((error, error.encoding, error.start, error.end, error.reason,
                                                     decoder_input_bytes(error)))
                                    raise

                        @contextmanager
                        def reserve(size, reason):
                            nonlocal active
                            active += size
                            try:
                                yield size
                            finally:
                                if reason == "fact_summary_csv_byte_limit":
                                    error = sys.exception()
                                    self.assertIsInstance(error, UnicodeDecodeError)
                                    exits.append(decoder_input_bytes(error))
                                active -= size

                        with patch.object(fact_module.io, "TextIOWrapper",
                                          side_effect=lambda *args, **kwargs: ObservedText(original_wrapper(*args, **kwargs))):
                            try:
                                raise primary
                            except RuntimeError:
                                try:
                                    with fact_module._summary_fact_reader(path, reserve) as reader:
                                        list(reader)
                                except UnicodeDecodeError as error:
                                    self.assertEqual(len(observed), 1)
                                    before, encoding, start, end, reason, before_bytes = observed[0]
                                    self.assertIs(error, before)
                                    self.assertEqual((error.encoding, error.start, error.end, error.reason),
                                                     (encoding, start, end, reason))
                                    self.assertIs(error.__context__, primary)
                                    self.assertIsNone(error.__cause__)
                                    self.assertIs(primary.__cause__, primary_cause)
                                    self.assertGreater(before_bytes, 0)
                                    trace = error.__traceback__
                                    codec_trace_present = False
                                    while trace is not None:
                                        codec_trace_present |= trace.tb_frame.f_code.co_filename.endswith("utf_8_sig.py")
                                        trace = trace.tb_next
                                    self.assertTrue(codec_trace_present, "the diagnostic stack was discarded")
                                    retained.append(error)
                                else:
                                    self.fail("invalid UTF-8 was accepted")
                        self.assertEqual(active, 0)
                        self.assertEqual(path.read_bytes(), original)
                        self.assertEqual(exits, [0], "decoder input aliases survived the parser credit return")
                        self.assertEqual(retained[-1].object, b"")
                        self.assertEqual(decoder_input_bytes(retained[-1]), 0)
                        self.assertIn("original CSV", " ".join(retained[-1].__notes__))
        self.assertEqual(len(retained), 12)
        self.assertEqual(len({id(error.encoding) for error in retained}), 1)
        self.assertEqual(len({id(error.__notes__[0]) for error in retained}), 1)
        for reason in {error.reason for error in retained}:
            self.assertEqual(len({id(error.reason) for error in retained if error.reason == reason}), 1)

    def test_decode_cleanup_keeps_offline_and_foreign_errors_unchanged(self):
        from backend.FacilityData import spot_observation_fact as fact_module

        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "fact.csv"
            original = b"a,b\n\xff,1\n"
            path.write_bytes(original)
            try:
                with fact_module._summary_fact_reader(path, None) as reader:
                    list(reader)
            except UnicodeDecodeError as error:
                self.assertIn(b"\xff", error.object)
                self.assertEqual(error.args[1], error.object)
                self.assertFalse(getattr(error, "__notes__", []))
            else:
                self.fail("offline reader must still fail on invalid UTF-8")
            self.assertEqual(path.read_bytes(), original)
            path.write_bytes(b"a,b\nc,d\n")
            foreign = UnicodeDecodeError("ascii", b"foreign body input", 1, 2, "caller-defined reason")
            try:
                with fact_module._summary_fact_reader(path, lambda *_: nullcontext()) as reader:
                    raise foreign
            except UnicodeDecodeError as error:
                self.assertIs(error, foreign)
                self.assertEqual(error.object, b"foreign body input")
                self.assertEqual(error.args, ("ascii", b"foreign body input", 1, 2, "caller-defined reason"))
                self.assertFalse(getattr(error, "__notes__", []))
            else:
                self.fail("caller error was swallowed")

            original_wrapper = io.TextIOWrapper

            class FailingText:
                def __init__(self, stream, error):
                    self.stream, self.error = stream, error

                def readline(self, _limit):
                    raise self.error

                def close(self):
                    self.stream.close()

            failures = (UnicodeDecodeError("utf-8", b"x" * 10000, 9, 10, "custom reason " * 1000),
                        OSError("unrelated read error"))
            for failure in failures:
                with self.subTest(failure=type(failure).__name__):
                    with patch.object(fact_module.io, "TextIOWrapper", side_effect=lambda *args, **kwargs:
                                      FailingText(original_wrapper(*args, **kwargs), failure)):
                        try:
                            with fact_module._summary_fact_reader(path, lambda *_: nullcontext()) as reader:
                                list(reader)
                        except Exception as error:
                            self.assertIs(error, failure)
                            if isinstance(error, UnicodeDecodeError):
                                self.assertEqual((error.object, error.start, error.end, error.reason),
                                                 (b"", 9, 10, "invalid UTF-8 input"))
                            else:
                                self.assertEqual(error.args, ("unrelated read error",))
                                self.assertFalse(getattr(error, "__notes__", []))
                        else:
                            self.fail("the injected reader error was swallowed")

    def test_summary_csv_workspace_agrees_with_lean_vectors(self):
        from backend.FacilityData.spot_observation_fact import _summary_csv_workspace

        # Independent outputs printed by Model/SummaryCsvBudget.lean; large
        # values are arithmetic-only and never request these allocations.
        vectors = [(0, 278528), (1, 278536), (2, 278544), (3, 278552), (7, 278584),
                   (8, 278592), (9, 278600), (4095, 311288), (4096, 311296),
                   (4097, 327688), (8191, 360440), (8192, 360448), (8193, 393224),
                   (16383, 458744), (16384, 458752), (16385, 524296),
                   (65535, 1048568), (65536, 1048576), (65537, 1310728),
                   (1048575, 12845048), (1048576, 12845056), (1048577, 17039368),
                   (4294967295, 51539869688), (4294967296, 51539869696),
                   (4294967297, 68719738888),
                   (18446744073709551615, 221360928884514881528),
                   (18446744073709551616, 221360928884514881536),
                   (18446744073709551617, 295147905179353088008)]
        self.assertEqual(len(vectors), 28)
        for size, expected in vectors:
            with self.subTest(size=size):
                self.assertEqual(_summary_csv_workspace(size), expected)

    def test_summary_csv_accepts_large_row_and_checks_full_grants(self):
        from backend.FacilityData import spot_observation_fact as fact_module

        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "fact.csv"
            size = 1024**2
            original = b'a,b\r\n"' + b"x" * (size - 10) + "😀".encode("utf-8") + b'",c\r\n'
            path.write_bytes(original)
            events, active = [], {}

            @contextmanager
            def reserve(amount, reason):
                self.assertLessEqual(sum(active.values()) + amount, 16 * 1024**2)
                active[reason] = amount
                events.append((reason, amount))
                try:
                    yield amount
                finally:
                    active[reason] = 0

            with fact_module._summary_fact_reader(path, reserve) as reader:
                rows = list(reader)
            self.assertEqual(rows, [{"a": "x" * (size - 10) + "😀", "b": "c"}])
            self.assertEqual(events, [("fact_summary_csv_preflight_byte_limit", 4099),
                                      ("fact_summary_csv_byte_limit", 12845056)])
            self.assertFalse(any(active.values()))
            self.assertEqual(path.read_bytes(), original)

            path.write_bytes(b"a,b\nc,d\n")
            for stage in ("fact_summary_csv_preflight_byte_limit", "fact_summary_csv_byte_limit"):
                for grant in (0, -1, "short", None, "exact"):
                    with self.subTest(stage=stage, grant=grant):
                        calls = []

                        @contextmanager
                        def partial(amount, reason):
                            calls.append(reason)
                            yield (amount if grant == "exact" else amount - 1 if grant == "short" else grant) if reason == stage else amount

                        if grant in (None, "exact"):
                            with fact_module._summary_fact_reader(path, partial) as reader:
                                self.assertEqual(list(reader), [{"a": "c", "b": "d"}])
                        else:
                            with self.assertRaises(FactPayloadBudgetExceeded) as caught:
                                with fact_module._summary_fact_reader(path, partial) as reader:
                                    self.fail("a partial grant reached decoded CSV")
                            self.assertEqual(caught.exception.reason, stage)
                        if stage.endswith("preflight_byte_limit") and grant not in (None, "exact"):
                            self.assertEqual(calls, [stage])

    def test_runtime_summary_csv_matches_default_dialect_boundaries(self):
        from backend.FacilityData import spot_observation_fact as fact_module

        cases = ("".join(parts) for length in range(5)
                 for parts in itertools.product(('a', ',', '"', '\r', '\n', ' ', '😀'), repeat=length))
        checked = 0
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "fact.csv"
            for text in cases:
                for bom in (False, True):
                    original = (b"\xef\xbb\xbf" if bom else b"") + text.encode("utf-8")
                    physical = list(io.StringIO(text, newline=""))
                    oracle = csv.reader(physical)
                    offset, maximum = 0, 3 if bom else 0
                    for _ in oracle:
                        size = sum(len(line.encode("utf-8")) for line in physical[offset:oracle.line_num])
                        if offset == 0 and bom:
                            size += 3
                        maximum = max(maximum, size)
                        offset = oracle.line_num
                    actual = fact_module._summary_csv_record_bytes(io.BytesIO(original))
                    self.assertEqual(actual, maximum, (text, bom))
                    path.write_bytes(original)
                    with fact_module._summary_fact_reader(path, lambda *_: nullcontext()) as reader:
                        header = reader.fieldnames
                        rows = list(reader)
                    expected = csv.DictReader(io.StringIO(text, newline=""))
                    self.assertEqual((header, rows), (expected.fieldnames, list(expected)), (text, bom))
                    self.assertEqual(path.read_bytes(), original)
                    checked += 1
            self.assertEqual(checked, 5602)

    def test_runtime_summary_csv_detects_growth_and_releases_parser(self):
        from backend.FacilityData import spot_observation_fact as fact_module

        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "fact.csv"
            original = b"a,b\r\nc,d\r\n"
            path.write_bytes(original)
            active = {}
            readers = []
            original_scan = fact_module._summary_csv_record_bytes

            @contextmanager
            def reserve(size, reason):
                active[reason] = size
                try:
                    yield size
                finally:
                    if reason == "fact_summary_csv_byte_limit":
                        for reader, record_reader in readers:
                            self.assertIsNone(reader.reader)
                            self.assertIsNone(record_reader.reader)
                            self.assertIsNone(record_reader.lines.handle)
                    active[reason] = 0

            def grow(raw):
                result = original_scan(raw)
                with path.open("ab") as handle:
                    handle.write("😀".encode("utf-8") * 10000)
                return result

            with patch.object(fact_module, "_summary_csv_record_bytes", grow):
                with self.assertRaisesRegex(csv.Error, "preflight workspace"):
                    with fact_module._summary_fact_reader(path, reserve) as reader:
                        readers.append((reader, reader.reader))
                        list(reader)
            self.assertFalse(any(active.values()))
            self.assertEqual(path.read_bytes(), original + "😀".encode("utf-8") * 10000)

    def test_runtime_summary_reserves_csv_before_decoding_and_refunds_on_error(self):
        from backend.FacilityData import spot_observation_fact as fact_module

        for mode in ("success", "denied", "parse-error"):
            with self.subTest(mode=mode), tempfile.TemporaryDirectory() as tmp:
                path = Path(tmp) / "fact.csv"
                with path.open("w", encoding="utf-8-sig", newline="") as handle:
                    writer = csv.DictWriter(handle, fieldnames=SPOT_OBSERVATION_FACT_COLUMNS)
                    writer.writeheader()
                    writer.writerow({"spot_observation_key": "budget:1",
                                     "spot_service_instance_id": "budget", "spot_poll_seq": 1,
                                     "instrument_info": '한글, "camera"\r\n' + "x" * 7000})
                original = path.read_bytes()
                leases, events, readers = {}, [], []
                original_reader = csv.DictReader

                @contextmanager
                def reserve(size, reason):
                    events.append((reason, size))
                    if reason == "fact_summary_csv_byte_limit" and mode == "denied":
                        raise FactPayloadBudgetExceeded(reason)
                    leases[reason] = leases.get(reason, 0) + size
                    try:
                        yield size
                    finally:
                        if reason == "fact_summary_csv_byte_limit":
                            self.assertTrue(all(item.reader is None for item in readers),
                                            "caller still owns the C field buffer when its lease is refunded")
                            frame = sys._getframe()
                            try:
                                while frame and frame.f_code is not fact_module.summarize_spot_observation_fact.__code__:
                                    frame = frame.f_back
                                self.assertIsNotNone(frame)
                                self.assertTrue(all(frame.f_locals.get(name) is None for name in
                                                    ("row", "key", "identity", "evidence_codes", "provenance")),
                                                "consumed row roots outlive their workspace lease")
                            finally:
                                del frame
                        leases[reason] -= size

                def observed_reader(*args, **kwargs):
                    self.assertGreater(leases.get("fact_summary_csv_byte_limit", 0), len(original),
                                       "CSV decoding started without the parser workspace reservation")
                    result = original_reader(*args, **kwargs)
                    readers.append(result)
                    return result

                with patch.object(fact_module.csv, "DictReader", observed_reader):
                    if mode == "denied":
                        with self.assertRaises(FactPayloadBudgetExceeded) as caught:
                            fact_module.summarize_spot_observation_fact(fact_path=path, payload_reservation=reserve)
                        self.assertEqual(caught.exception.reason, "fact_summary_csv_byte_limit")
                    elif mode == "parse-error":
                        with patch.object(fact_module, "_poll_identity", side_effect=OSError("injected CSV interpretation")):
                            with self.assertRaisesRegex(OSError, "injected CSV interpretation"):
                                fact_module.summarize_spot_observation_fact(fact_path=path, payload_reservation=reserve)
                    else:
                        result = fact_module.summarize_spot_observation_fact(fact_path=path, payload_reservation=reserve)
                        self.assertEqual(result["row_count"], 1)
                        self.assertEqual(result["sha256"], hashlib.sha256(original).hexdigest())
                self.assertTrue(any(reason == "fact_summary_csv_byte_limit" for reason, _ in events))
                self.assertFalse(any(leases.values()), leases)
                self.assertEqual(path.read_bytes(), original)

    def test_summary_releases_finished_parse_roots_before_hash_and_on_failure(self):
        from backend.FacilityData import spot_observation_fact as fact_module

        roots = ("reader", "handle", "row", "key", "identity", "evidence_codes", "provenance")
        for mode in ("normal", "parse-failure"):
            with self.subTest(mode=mode), tempfile.TemporaryDirectory() as tmp:
                path = Path(tmp) / "fact.csv"
                wide = "\U0001f642" * 16384
                with path.open("w", encoding="utf-8-sig", newline="") as handle:
                    writer = csv.DictWriter(handle, fieldnames=SPOT_OBSERVATION_FACT_COLUMNS)
                    writer.writeheader()
                    for sequence in (1, 2):
                        writer.writerow({"spot_observation_key": f"release:{sequence}",
                                         "spot_service_instance_id": "release", "spot_poll_seq": sequence,
                                         "instrument_info": wide,
                                         "spot_diagnostic_evidence_codes": '["alarm_low_signal"]',
                                         "evidence_provenance_json": json.dumps({"alarm_low_signal": wide}, ensure_ascii=False)})
                original = path.read_bytes()
                observed = []
                original_hash = fact_module._file_sha256

                def observe_hash(*args, **kwargs):
                    parent = sys._getframe(1)
                    self.assertIs(parent.f_code, fact_module.summarize_spot_observation_fact.__code__)
                    observed.append({name: parent.f_locals.get(name) is not None for name in roots})
                    del parent
                    return original_hash(*args, **kwargs)

                def fail_identity(*args, **kwargs):
                    raise OSError("injected summary parse failure")

                with patch.object(fact_module, "_file_sha256", observe_hash):
                    if mode == "normal":
                        summary = fact_module.summarize_spot_observation_fact(
                            fact_path=path, realtime_rows=[{"spot_observation_key": "release:1"},
                                                          {"spot_observation_key": "release:missing"}])
                        self.assertEqual(summary["row_count"], 2)
                        self.assertEqual(summary["sha256"], hashlib.sha256(original).hexdigest())
                        self.assertEqual(summary["evidence_provenance_coverage"]["provenance_code_count"], 2)
                        self.assertEqual(summary["link_coverage"]["linked_rows"], 1)
                        self.assertEqual(summary["link_coverage"]["missing_fact_key_rows"], 1)
                    else:
                        with patch.object(fact_module, "_poll_identity", fail_identity):
                            try:
                                fact_module.summarize_spot_observation_fact(fact_path=path)
                            except OSError as exc:
                                self.assertIn("injected summary", str(exc))
                                traceback = exc.__traceback__
                                while traceback is not None:
                                    frame = traceback.tb_frame
                                    if frame.f_code is fact_module.summarize_spot_observation_fact.__code__:
                                        observed.append({name: frame.f_locals.get(name) is not None for name in roots})
                                    traceback = traceback.tb_next
                            else:
                                self.fail("the injected parse failure was swallowed")
                self.assertEqual(path.read_bytes(), original)
                self.assertEqual(observed, [dict.fromkeys(roots, False)],
                                 "finished parsing roots remain through hashing or in the failed summary frame")

    def test_summary_hash_uses_granted_window_and_rejects_invalid_grants(self):
        original_open = Path.open
        for grant in (None, 1, 4095, 4096, 0, -1, 4097):
            with self.subTest(grant=grant), tempfile.TemporaryDirectory() as tmp:
                path = Path(tmp) / "fact.csv"
                content = bytes(index % 251 for index in range(8201))
                path.write_bytes(content)
                valid = grant is None or 0 < grant <= 4096
                scratch = 4096 if grant is None else grant
                live = opens = releases = 0
                views, requests = [], []

                @contextmanager
                def reserve(size, reason):
                    nonlocal live, releases
                    self.assertEqual((size, reason), (4096, "fact_summary_hash_byte_limit"))
                    live = scratch if valid else size
                    try:
                        yield grant
                    finally:
                        for view in views:
                            with self.assertRaises(ValueError):
                                _ = view.obj
                        live = 0
                        releases += 1

                class Reader:
                    def __init__(self, stream):
                        self.stream = stream

                    def __enter__(self):
                        return self

                    def __exit__(self, *args):
                        return self.stream.__exit__(*args)

                    def readinto(self, target):
                        self_case.assertEqual(len(target), live)
                        views.append(target)
                        requests.append(len(target))
                        return self.stream.readinto(target)

                self_case = self

                def observed_open(target, mode="r", *args, **kwargs):
                    nonlocal opens
                    self.assertTrue(valid)
                    self.assertEqual((live, mode, kwargs.get("buffering")), (scratch, "rb", 0))
                    opens += 1
                    return Reader(original_open(target, mode, *args, **kwargs))

                with patch.object(Path, "open", observed_open):
                    if valid:
                        digest = _file_sha256_digest(path, payload_reservation=reserve)
                        self.assertEqual(digest.hexdigest(), hashlib.sha256(content).hexdigest())
                        self.assertTrue(requests)
                        self.assertEqual(set(requests), {scratch})
                    else:
                        with self.assertRaisesRegex(ValueError, "positive bounded window"):
                            _file_sha256_digest(path, payload_reservation=reserve)
                        self.assertEqual(opens, 0)
                        self.assertEqual(requests, [])
                self.assertEqual((live, releases), (0, 1))
                self.assertEqual(path.read_bytes(), content)

    def test_closeout_hash_reuses_one_reserved_buffer_and_preserves_bytes(self):
        original_open = Path.open
        for length in (0, 1, 4095, 4096, 4097, 16401):
            with self.subTest(length=length), tempfile.TemporaryDirectory() as tmp:
                path = Path(tmp) / "fact.csv"
                content = bytes(index % 251 for index in range(length))
                path.write_bytes(content)
                live = 0
                views, buffer_ids, grants = [], [], []

                @contextmanager
                def reserve(size, reason):
                    nonlocal live
                    self.assertEqual((size, reason), (4096, "fact_summary_hash_byte_limit"))
                    grants.append(size)
                    live += size
                    try:
                        yield size
                    finally:
                        self.assertTrue(views)
                        for view in views:
                            with self.assertRaises(ValueError):
                                _ = view.obj
                        live -= size

                class ShortReader:
                    def __init__(self, stream):
                        self.stream = stream

                    def __enter__(self):
                        return self

                    def __exit__(self, *args):
                        return self.stream.__exit__(*args)

                    def readinto(self, target):
                        self_test.assertEqual(live, len(target))
                        views.append(target)
                        buffer_ids.append(id(target.obj))
                        with target[:137] as short:
                            return self.stream.readinto(short)

                self_test = self

                def observed_open(target, mode="r", *args, **kwargs):
                    self.assertEqual((mode, kwargs.get("buffering"), live), ("rb", 0, 4096))
                    return ShortReader(original_open(target, mode, *args, **kwargs))

                with patch.object(Path, "open", observed_open):
                    digest = _file_sha256_digest(path, payload_reservation=reserve)
                self.assertEqual(digest.hexdigest(), hashlib.sha256(content).hexdigest())
                self.assertEqual(len(set(buffer_ids)), 1)
                self.assertEqual(grants, [4096])
                self.assertEqual(live, 0)
                self.assertEqual(path.read_bytes(), content)

    def test_closeout_hash_errors_release_views_before_budget_even_with_retained_exception(self):
        original_open, original_sha = Path.open, hashlib.sha256
        for failure in ("open", "read", "hash", "close"):
            with self.subTest(failure=failure), tempfile.TemporaryDirectory() as tmp:
                path = Path(tmp) / "fact.csv"
                path.write_bytes(b"preserve me" * 500)
                original = path.read_bytes()
                live = releases = 0
                views = []

                @contextmanager
                def reserve(size, reason):
                    nonlocal live, releases
                    live += size
                    try:
                        yield
                    finally:
                        for view in views:
                            with self.assertRaises(ValueError):
                                _ = view.obj
                        live -= size
                        releases += 1

                class Reader:
                    def __init__(self, stream):
                        self.stream = stream

                    def __enter__(self):
                        return self

                    def __exit__(self, *args):
                        self.stream.__exit__(*args)
                        if failure == "close":
                            raise OSError("injected close")

                    def readinto(self, target):
                        views.append(target)
                        if failure == "read":
                            raise OSError("injected read")
                        return self.stream.readinto(target)

                class Digest:
                    def __init__(self):
                        self.digest = original_sha()

                    def update(self, chunk):
                        views.append(chunk)
                        if failure == "hash":
                            raise OSError("injected hash")
                        self.digest.update(chunk)

                def observed_open(target, mode="r", *args, **kwargs):
                    self.assertEqual(live, 4096)
                    if failure == "open":
                        raise OSError("injected open")
                    return Reader(original_open(target, mode, *args, **kwargs))

                retained = None
                with patch.object(Path, "open", observed_open), patch.object(hashlib, "sha256", Digest):
                    try:
                        _file_sha256_digest(path, payload_reservation=reserve)
                    except OSError as exc:
                        retained = exc
                self.assertIsNotNone(retained)
                self.assertEqual(str(retained), "injected " + failure)
                self.assertIsNotNone(retained.__traceback__)
                self.assertEqual((live, releases), (0, 1))
                frame = retained.__traceback__
                while frame:
                    if frame.tb_frame.f_code.co_name == "_file_sha256_digest":
                        for value in frame.tb_frame.f_locals.values():
                            if isinstance(value, memoryview):
                                with self.assertRaises(ValueError):
                                    _ = value.obj
                    frame = frame.tb_next
                self.assertEqual(path.read_bytes(), original)

    def test_post_append_hash_read_error_keeps_confirmed_row(self) -> None:
        live = 0
        failed = []
        original_open = Path.open

        @contextmanager
        def reserve(size, reason):
            nonlocal live
            live += size
            try:
                yield
            finally:
                live -= size

        class FailedHashRead:
            def __init__(self, stream):
                self.stream = stream

            def __getattr__(self, name):
                return getattr(self.stream, name)

            def __enter__(self):
                return self

            def __exit__(self, *args):
                return self.stream.__exit__(*args)

            def readinto(self, target):
                failed.append(len(target))
                raise PermissionError("injected hash read failure after confirmed append")

        snapshot = {"spot_service_instance_id": "append-budget", "spot_poll_seq": 1,
                    "spot_poll_status": "success", "spot_raw_value_text": "455.0",
                    "spot_last_poll_completed_at": "2026-10-29T00:00:00Z"}
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "facts.csv"
            writer = SpotObservationFactWriter(path)
            self.assertIsNotNone(writer.write_fact(snapshot))
            original = path.read_bytes()
            writer.payload_reservation = reserve
            second = {**snapshot, "spot_poll_seq": 2}

            def fail_hash_read(target, mode="r", *args, **kwargs):
                stream = original_open(target, mode, *args, **kwargs)
                return FailedHashRead(stream) if target == path and mode == "rb" else stream

            with patch.object(Path, "open", fail_hash_read):
                self.assertIsNotNone(writer.write_fact(second))
            confirmed = path.read_bytes()
            self.assertTrue(confirmed.startswith(original))
            self.assertEqual(len(failed), 1)
            self.assertGreater(failed[0], 0)
            self.assertEqual(live, 0)
            self.assertIsNone(writer.write_fact(second))
            self.assertEqual(path.read_bytes(), confirmed)
            self.assertIsNotNone(writer.write_fact({**snapshot, "spot_poll_seq": 3}))
            self.assertEqual(live, 0)
            self.assertEqual(writer.spool_pending_count(), 0)
            with self.assertRaisesRegex(RuntimeError, "manifest state is unavailable"):
                writer.manifest_summary()
            # Restoring reads cannot silently restore an unverified digest.
            writer.payload_reservation = None
            self.assertIsNone(writer.write_fact(second))
            with self.assertRaisesRegex(RuntimeError, "manifest state is unavailable"):
                writer.manifest_summary()
            content = path.read_bytes()
            self.assertTrue(content.startswith(confirmed))
            with path.open(encoding="utf-8-sig", newline="") as handle:
                rows = list(csv.DictReader(handle))
            self.assertEqual([row["spot_observation_key"] for row in rows],
                             ["append-budget:1", "append-budget:2", "append-budget:3"])
            self.assertTrue(all(row["spot_temperature_raw"] == "455.0" for row in rows))
            reopened = SpotObservationFactWriter(path)
            self.assertTrue(reopened.ensure_initialized())
            self.assertIsNone(reopened.write_fact(second))
            self.assertEqual(path.read_bytes(), content)
            self.assertEqual(reopened.manifest_summary()["sha256"], hashlib.sha256(content).hexdigest())

    def test_manifest_hash_reads_reserve_bounded_scratch(self) -> None:
        original_open = Path.open
        reserved = 0
        reads = []
        reservations = []

        @contextmanager
        def reserve(size, reason):
            nonlocal reserved
            if reason == "fact_digest_byte_limit":
                self.assertLessEqual(size, 4096)
                reservations.append(size)
            reserved += size
            try:
                yield
            finally:
                reserved -= size

        class ObservedReader:
            def __init__(self, stream):
                self.stream = stream

            def __getattr__(self, name):
                return getattr(self.stream, name)

            def __enter__(self):
                return self

            def __exit__(self, *args):
                return self.stream.__exit__(*args)

            def read(self, size=-1):
                reads.append((size, reserved))
                return self.stream.read(size)

            def readinto(self, target):
                reads.append((len(target), reserved))
                return self.stream.readinto(target)

        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "facts.csv"
            snapshot = {"spot_service_instance_id": "scratch", "spot_poll_seq": 1,
                        "spot_poll_status": "success", "spot_raw_value_text": "455.0",
                        "spot_last_poll_completed_at": "2026-10-29T00:00:00Z",
                        "instrument_info": "x" * 65536}
            seed = SpotObservationFactWriter(path)
            for seq in range(1, 21):
                self.assertIsNotNone(seed.write_fact({**snapshot, "spot_poll_seq": seq}))
            original = path.read_bytes()
            self.assertGreater(len(original), 1024**2)

            def observed_open(target, mode="r", *args, **kwargs):
                stream = original_open(target, mode, *args, **kwargs)
                return ObservedReader(stream) if target == path and mode == "rb" else stream

            with patch.object(Path, "open", observed_open):
                writer = SpotObservationFactWriter(path, payload_reservation=reserve)
                self.assertTrue(writer.ensure_initialized())
                initial_reads = len(reads)
                self.assertIsNone(writer.write_fact(snapshot))
                self.assertIsNotNone(writer.write_fact({**snapshot, "spot_poll_seq": 21}))
            self.assertGreater(initial_reads, 1)
            self.assertGreater(len(reads), initial_reads)
            for size, live in reads:
                self.assertGreaterEqual(live, size, "hash read exceeded its live scratch reservation")
            self.assertTrue(reservations)
            self.assertEqual(reserved, 0)
            content = path.read_bytes()
            self.assertTrue(content.startswith(original))
            with path.open(encoding="utf-8-sig", newline="") as handle:
                rows = list(csv.DictReader(handle))
            self.assertEqual([row["spot_observation_key"] for row in rows],
                             [f"scratch:{seq}" for seq in range(1, 22)])
            self.assertTrue(all(row["spot_temperature_raw"] == "455.0" for row in rows))
            self.assertEqual(writer.manifest_summary()["sha256"], hashlib.sha256(content).hexdigest())

    def diagnostics_metadata(
        self,
        poll_seq: int,
        *,
        success_fields: tuple[str, ...] = SPOT_DIAGNOSTIC_OUTPUT_FIELDS,
        collection_mode: str = "async_same_poll",
    ) -> dict[str, object]:
        success = set(success_fields)
        field_status = {
            field: "success" if field in success else "missing"
            for field in SPOT_DIAGNOSTIC_OUTPUT_FIELDS
        }
        missing_fields = [
            field for field in SPOT_DIAGNOSTIC_OUTPUT_FIELDS if field not in success
        ]
        return {
            "diagnostics_snapshot_id": f"svc-1:diag:{poll_seq}",
            "diagnostics_source_poll_seq": poll_seq,
            "diagnostics_captured_at": "2026-06-26T00:00:00Z",
            "diagnostics_capture_status": (
                "async_complete" if not missing_fields else "async_partial"
            ),
            "diagnostics_collection_mode": collection_mode,
            "diagnostics_source": "spot_output_parameter_get",
            "diagnostics_binding_status": "same_poll",
            "diagnostics_age_ms": 10.0,
            "diagnostics_max_age_ms": 6000.0,
            "diagnostics_field_status": field_status,
            "diagnostics_missing_fields": missing_fields,
        }

    def current_fact_row(self, poll_seq: int = 9, **overrides: object) -> dict[str, object]:
        snapshot: dict[str, object] = {
            "spot_service_instance_id": "svc-1",
            "spot_poll_seq": poll_seq,
            "spot_observation_seq": poll_seq,
            "spot_poll_status": "success",
            "spot_raw_validity": "valid_temperature",
            "spot_raw_value_text": "450.0",
            "spot_last_poll_completed_at": "2026-06-26T00:00:00Z",
            "alarmstatus": "0",
            "signalpc": "6.0",
            "low_signal_alarm_enabled": False,
            "low_signal_threshold_pc": "2.0",
            "low_signal_comparator": "lt",
            "low_signal_comparator_verified": False,
            "peak_picker_enabled": False,
            **self.diagnostics_metadata(poll_seq),
        }
        snapshot.update(overrides)
        return build_spot_observation_fact(snapshot)

    def test_observation_key_is_service_instance_and_poll_seq(self) -> None:
        snapshot = {
            "spot_service_instance_id": "svc-1",
            "spot_poll_seq": 42,
            "spot_last_poll_completed_at": "2026-06-26T00:00:00Z",
        }

        self.assertEqual(build_spot_observation_key(snapshot), "svc-1:42")

    def test_observation_key_requires_positive_poll_seq_completed_at_and_non_startup_state(self) -> None:
        base = {
            "spot_service_instance_id": "svc-1",
            "spot_poll_seq": 42,
            "spot_last_poll_completed_at": "2026-06-26T00:00:00Z",
            "spot_poll_status": "success",
        }

        self.assertEqual(build_spot_observation_key({**base, "spot_poll_seq": 0}), "")
        self.assertEqual(build_spot_observation_key({**base, "spot_poll_seq": -1}), "")
        self.assertEqual(build_spot_observation_key({**base, "spot_last_poll_completed_at": ""}), "")
        self.assertEqual(build_spot_observation_key({**base, "spot_poll_status": "not_attempted"}), "")
        self.assertEqual(build_spot_observation_key({**base, "temperature_output_status": "startup_pending"}), "")
        self.assertEqual(build_spot_observation_key({**base, "temperature_status_shadow": "startup_pending"}), "")

    def test_writer_is_idempotent_per_poll_key(self) -> None:
        snapshot = {
            "spot_service_instance_id": "svc-1",
            "spot_poll_seq": 42,
            "spot_observation_seq": 42,
            "spot_poll_status": "success",
            "spot_raw_validity": "valid_temperature",
            "spot_raw_value_text": "450.0",
            "spot_last_poll_completed_at": "2026-06-26T00:00:00Z",
        }
        with tempfile.TemporaryDirectory() as tmp:
            output_path = Path(tmp) / "spot_observation_fact.csv"
            writer = SpotObservationFactWriter(output_path)

            first = writer.write_fact(snapshot)
            second = writer.write_fact(snapshot)

            self.assertIsNotNone(first)
            self.assertIsNone(second)
            rows = output_path.read_text(encoding="utf-8-sig").splitlines()
            self.assertEqual(len(rows), 2)

    def test_fact_close_failure_does_not_append_same_observation_twice(self) -> None:
        snapshot = {
            "spot_service_instance_id": "audit",
            "spot_poll_seq": 1,
            "spot_observation_seq": 1,
            "spot_poll_status": "success",
            "spot_raw_validity": "valid_temperature",
            "spot_raw_value_text": "450.0",
            "spot_last_poll_completed_at": "2026-06-26T00:00:00Z",
        }
        with tempfile.TemporaryDirectory() as tmp:
            output = Path(tmp) / "facts.csv"
            writer = SpotObservationFactWriter(output)
            self.assertTrue(writer.ensure_initialized())
            original_open = Path.open

            class FailedClose:
                def __init__(self, handle):
                    self.handle = handle

                def __enter__(self):
                    return self.handle

                def __exit__(self, *args):
                    self.handle.close()
                    raise OSError("injected close failure after actual fact write")

            def failing_open(path, mode="r", *args, **kwargs):
                handle = original_open(path, mode, *args, **kwargs)
                return FailedClose(handle) if path == output and mode == "a" else handle

            with patch.object(Path, "open", failing_open):
                self.assertIsNone(writer.write_fact(snapshot))
            self.assertEqual(writer.spool_pending_count(), 1)
            second = {**snapshot, "spot_poll_seq": 2, "spot_observation_seq": 2}
            self.assertIsNotNone(writer.write_fact(second))
            with output.open("r", encoding="utf-8-sig", newline="") as handle:
                rows = list(csv.DictReader(handle))
            self.assertEqual([row["spot_observation_key"] for row in rows], ["audit:1", "audit:2"])
            self.assertEqual(rows, [build_spot_observation_fact(snapshot), build_spot_observation_fact(second)])
            self.assertEqual(writer.spool_pending_count(), 0)
            self.assertEqual(writer.failure_count, 1)

    def test_pending_fact_read_reuses_live_csv_allowance(self) -> None:
        original_open = Path.open
        snapshot = {"spot_service_instance_id": "csv-credit", "spot_poll_seq": 1,
                    "spot_poll_status": "success", "spot_raw_value_text": "450.0",
                    "spot_last_poll_completed_at": "2026-10-29T00:00:00Z"}
        limit = 16 * 1024**2
        live, csv_workspace, reads = [0], [0], []

        @contextmanager
        def reserve(size, reason):
            if live[0] + size > limit:
                raise FactPayloadBudgetExceeded(reason)
            live[0] += size
            peer = 0
            if reason == "csv_output_byte_limit":
                csv_workspace[0] = size
                peer = limit - live[0]
                live[0] += peer
            try:
                yield size
            finally:
                live[0] -= peer + size
                if reason == "csv_output_byte_limit":
                    csv_workspace[0] = 0

        class FailedClose:
            def __init__(self, handle):
                self.handle = handle

            def __enter__(self):
                return self.handle

            def __exit__(self, *args):
                self.handle.close()
                raise OSError("closed append requires verification")

        class ObservedRead:
            def __init__(self, handle):
                self.handle = handle

            def __getattr__(self, name):
                return getattr(self.handle, name)

            def __enter__(self):
                return self

            def __exit__(self, *args):
                return self.handle.__exit__(*args)

            def read(self, size=-1):
                reads.append((size, csv_workspace[0], live[0]))
                return self.handle.read(size)

            def readinto(self, target):
                reads.append((len(target), csv_workspace[0], live[0]))
                return self.handle.readinto(target)

        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "facts.csv"
            writer = SpotObservationFactWriter(path)
            for seq in range(1, 7):
                self.assertIsNotNone(writer.write_fact({**snapshot, "spot_poll_seq": seq}))
            prefix = path.read_bytes()
            self.assertGreater(len(prefix), 4096)

            def fail_close(target, mode="r", *args, **kwargs):
                handle = original_open(target, mode, *args, **kwargs)
                return FailedClose(handle) if target == path and mode == "a" else handle

            with patch.object(Path, "open", fail_close):
                self.assertIsNone(writer.write_fact({**snapshot, "spot_poll_seq": 7}))
            before = path.read_bytes()
            self.assertEqual(writer.spool_pending_count(), 1)
            writer.payload_reservation = reserve

            def observe_read(target, mode="r", *args, **kwargs):
                handle = original_open(target, mode, *args, **kwargs)
                return ObservedRead(handle) if target == path and mode == "rb" else handle

            with patch.object(Path, "open", observe_read):
                writer._flush_spool()
            self.assertEqual(live[0], 0)
            self.assertEqual(csv_workspace[0], 0)
            self.assertTrue(reads)
            self.assertTrue(all(0 < size <= 4096 <= csv and total == limit for size, csv, total in reads))
            self.assertEqual(writer.spool_pending_count(), 0)
            self.assertEqual(path.read_bytes(), before)
            self.assertTrue(before.startswith(prefix))
            self.assertEqual(writer.failure_count, 1)
            self.assertEqual(writer.manifest_summary()["row_count"], 7)
            self.assertEqual(writer.manifest_summary()["sha256"], hashlib.sha256(before).hexdigest())
            with path.open(encoding="utf-8-sig", newline="") as handle:
                self.assertEqual([row["spot_observation_key"] for row in csv.DictReader(handle)],
                                 [f"csv-credit:{seq}" for seq in range(1, 8)])

    def test_recovery_read_uses_partial_grant_and_releases_on_error(self) -> None:
        original_open = Path.open
        snapshot = {"spot_service_instance_id": "audit", "spot_poll_seq": 1,
                    "spot_observation_seq": 1, "spot_poll_status": "success",
                    "spot_raw_validity": "valid_temperature", "spot_raw_value_text": "450.0",
                    "spot_last_poll_completed_at": "2026-06-26T00:00:00Z"}
        for capacity, fail_read in ((1, False), (4095, False), (4096, False), (1, True)):
            with self.subTest(capacity=capacity, fail_read=fail_read), tempfile.TemporaryDirectory() as tmp:
                output = Path(tmp) / "facts.csv"
                writer = SpotObservationFactWriter(output)
                for seq in range(1, 7):
                    self.assertIsNotNone(writer.write_fact(
                        {**snapshot, "spot_poll_seq": seq, "spot_observation_seq": seq}))
                expected = writer._initial_fact_identity()
                self.assertGreater(expected[2], 4096)

                class FailedClose:
                    def __init__(self, handle):
                        self.handle = handle

                    def __enter__(self):
                        return self.handle

                    def __exit__(self, *args):
                        self.handle.close()
                        raise OSError("closed append requires verification")

                def fail_close(path, mode="r", *args, **kwargs):
                    handle = original_open(path, mode, *args, **kwargs)
                    return FailedClose(handle) if path == output and mode == "a" else handle

                with patch.object(Path, "open", fail_close):
                    self.assertIsNone(writer.write_fact({**snapshot, "spot_poll_seq": 7, "spot_observation_seq": 7}))
                before = output.read_bytes()
                live, reads, released, failed = [0], [], [], [False]

                @contextmanager
                def reserve(size, reason):
                    self.assertEqual(reason, "fact_digest_byte_limit")
                    self.assertEqual(live[0], 0)
                    self.assertEqual(size, 4096)
                    live[0] = min(size, capacity)
                    try:
                        yield live[0]
                    except Exception as exc:
                        trace = exc.__traceback__
                        while trace is not None:
                            if trace.tb_frame.f_code.co_name == "_read_pending_fact":
                                self.assertIsNone(trace.tb_frame.f_locals["block"])
                            trace = trace.tb_next
                        raise
                    finally:
                        released.append(live[0])
                        live[0] = 0

                class ReadWindow:
                    def __init__(self, handle):
                        self.handle = handle

                    def __getattr__(self, name):
                        return getattr(self.handle, name)

                    def __enter__(self):
                        return self

                    def __exit__(self, *args):
                        return self.handle.__exit__(*args)

                    def read(self, size=-1):
                        reads.append((size, live[0]))
                        if fail_read and len(reads) == 2 and not failed[0]:
                            failed[0] = True
                            raise PermissionError("retry read failed after one chunk")
                        return self.handle.read(size)

                def observe_read(path, mode="r", *args, **kwargs):
                    handle = original_open(path, mode, *args, **kwargs)
                    return ReadWindow(handle) if path == output and mode == "rb" else handle

                writer.payload_reservation = reserve
                with patch.object(Path, "open", observe_read):
                    if fail_read:
                        with self.assertRaises(PermissionError):
                            writer.verify_recovery_file_identity(expected)
                        self.assertEqual(live[0], 0)
                        self.assertFalse(writer._append_manual_recovery)
                    self.assertEqual(writer.verify_recovery_file_identity(expected), writer._initial_fact_identity())
                writer.payload_reservation = None
                self.assertTrue(reads)
                self.assertTrue(all(0 < size <= reserved <= capacity for size, reserved in reads))
                self.assertEqual(released, [capacity] * (2 if fail_read else 1))
                self.assertEqual(live[0], 0)
                self.assertEqual(output.read_bytes(), before)
                self.assertEqual(writer.spool_pending_count(), 1)
                writer._flush_spool()
                self.assertEqual(writer.spool_pending_count(), 0)
                self.assertEqual(output.read_bytes(), before)
                self.assertEqual(writer.manifest_summary()["row_count"], 7)
                self.assertEqual(writer.manifest_summary()["sha256"], hashlib.sha256(before).hexdigest())

    def test_fact_retry_reader_close_failure_stays_unconfirmed(self) -> None:
        snapshot = {
            "spot_service_instance_id": "audit", "spot_poll_seq": 1,
            "spot_observation_seq": 1, "spot_poll_status": "success",
            "spot_raw_validity": "valid_temperature", "spot_raw_value_text": "450.0",
            "spot_last_poll_completed_at": "2026-06-26T00:00:00Z",
        }
        with tempfile.TemporaryDirectory() as tmp:
            output = Path(tmp) / "facts.csv"
            writer = SpotObservationFactWriter(output)
            self.assertTrue(writer.ensure_initialized())
            original_open = Path.open
            held_readers = []

            class FailedClose:
                def __init__(self, handle, leave_open):
                    self.handle, self.leave_open = handle, leave_open

                def __getattr__(self, name):
                    return getattr(self.handle, name)

                def __enter__(self):
                    return self

                def __exit__(self, *args):
                    if not self.leave_open:
                        self.handle.close()
                    raise OSError("injected unconfirmed close")

            def fail_append_close(path, mode="r", *args, **kwargs):
                handle = original_open(path, mode, *args, **kwargs)
                return FailedClose(handle, False) if path == output and mode == "a" else handle

            def fail_reader_close(path, mode="r", *args, **kwargs):
                handle = original_open(path, mode, *args, **kwargs)
                if path == output and mode == "rb" and kwargs.get("buffering") == 0:
                    held_readers.append(handle)
                    return FailedClose(handle, True)
                return handle

            try:
                with patch.object(Path, "open", fail_append_close):
                    self.assertIsNone(writer.write_fact(snapshot))
                original = output.read_bytes()
                with patch.object(Path, "open", fail_reader_close):
                    with self.assertRaisesRegex(OSError, "unconfirmed close"):
                        writer._flush_spool()
                self.assertTrue(held_readers)
                self.assertFalse(held_readers[0].closed)
                with self.assertRaisesRegex(RuntimeError, "manual recovery"):
                    writer._flush_spool()
                self.assertEqual(output.read_bytes(), original)
                self.assertEqual(writer.spool_pending_count(), 1)
                with self.assertRaises(RuntimeError):
                    writer.manifest_summary()
            finally:
                for handle in held_readers:
                    handle.close()

    def test_failed_fact_write_preserves_fixed_row_or_uncertain_tail(self) -> None:
        snapshot = {
            "spot_service_instance_id": "audit", "spot_poll_seq": 1,
            "spot_observation_seq": 1, "spot_poll_status": "success",
            "spot_raw_validity": "valid_temperature", "spot_raw_value_text": "450.0",
            "spot_last_poll_completed_at": "2026-06-26T00:00:00Z",
            "instrument_info": '금형,"확인"\n🌡',
        }
        for fault in ("partial_raise", "short_write", "flush_after_complete", "before_write", "unclosed"):
            with self.subTest(fault=fault), tempfile.TemporaryDirectory() as tmp:
                output = Path(tmp) / "facts.csv"
                writer = SpotObservationFactWriter(output)
                self.assertTrue(writer.ensure_initialized())
                original_open = Path.open
                held = []

                class FaultyAppend:
                    def __init__(self, handle):
                        self.handle = handle

                    def __getattr__(self, name):
                        return getattr(self.handle, name)

                    def __enter__(self):
                        return self

                    def __exit__(self, *args):
                        if fault == "unclosed":
                            held.append(self.handle)
                            raise OSError("injected unclosed writer")
                        self.handle.close()

                    def write(self, text):
                        if fault == "before_write":
                            raise OSError("injected before write")
                        if fault in ("partial_raise", "short_write"):
                            written = self.handle.write(text[:len(text) // 2])
                            if fault == "short_write":
                                return written
                            raise OSError("injected partial write")
                        written = self.handle.write(text)
                        self.handle.flush()
                        if fault == "flush_after_complete":
                            raise OSError("injected after flush")
                        return written

                def fail_write(path, mode="r", *args, **kwargs):
                    handle = original_open(path, mode, *args, **kwargs)
                    return FaultyAppend(handle) if path == output and mode == "a" else handle

                try:
                    with patch.object(Path, "open", fail_write):
                        self.assertIsNone(writer.write_fact(snapshot))
                    original = output.read_bytes()
                    self.assertEqual(writer.spool_pending_count(), 1)
                    if fault in ("partial_raise", "short_write", "unclosed"):
                        with self.assertRaises(RuntimeError):
                            writer._flush_spool()
                        self.assertEqual(output.read_bytes(), original)
                        self.assertEqual(writer.spool_pending_count(), 1)
                        with self.assertRaises(RuntimeError):
                            writer.manifest_summary()
                    else:
                        writer._flush_spool()
                        with output.open("r", encoding="utf-8-sig", newline="") as handle:
                            self.assertEqual(list(csv.DictReader(handle)), [build_spot_observation_fact(snapshot)])
                        self.assertEqual(writer.spool_pending_count(), 0)
                        self.assertEqual(writer.manifest_summary()["row_count"], 1)
                        if fault == "flush_after_complete":
                            self.assertEqual(output.read_bytes(), original)
                    self.assertEqual(writer.failure_count, 1)
                finally:
                    for handle in held:
                        handle.close()

    def test_same_fact_key_with_different_content_is_rejected(self) -> None:
        snapshot = {
            "spot_service_instance_id": "audit", "spot_poll_seq": 1,
            "spot_observation_seq": 1, "spot_poll_status": "success",
            "spot_raw_validity": "valid_temperature", "spot_raw_value_text": "450.0",
            "spot_last_poll_completed_at": "2026-06-26T00:00:00Z",
        }
        for restart in (False, True):
            with self.subTest(restart=restart), tempfile.TemporaryDirectory() as tmp:
                output = Path(tmp) / "facts.csv"
                writer = SpotObservationFactWriter(output)
                self.assertIsNotNone(writer.write_fact(snapshot))
                original = output.read_bytes()
                if restart:
                    writer = SpotObservationFactWriter(output)
                self.assertIsNone(writer.write_fact(snapshot))
                self.assertEqual(writer.failure_count, 0)
                self.assertIsNone(writer.write_fact({**snapshot, "spot_raw_value_text": "451.0"}))
                self.assertEqual(writer.failure_count, 1)
                self.assertEqual(writer.write_last_error_code, "fact_content_conflict")
                self.assertEqual(output.read_bytes(), original)
                with self.assertRaises(RuntimeError):
                    writer.manifest_summary()

    def test_spool_replay_compares_existing_fact_content(self) -> None:
        snapshot = {
            "spot_service_instance_id": "audit", "spot_poll_seq": 1,
            "spot_observation_seq": 1, "spot_poll_status": "success",
            "spot_raw_validity": "valid_temperature", "spot_raw_value_text": "450.0",
            "spot_last_poll_completed_at": "2026-06-26T00:00:00Z",
        }
        for value in ("450.0", "451.0"):
            with self.subTest(value=value), tempfile.TemporaryDirectory() as tmp:
                output, spool = Path(tmp) / "facts.csv", Path(tmp) / "pending.jsonl"
                writer = SpotObservationFactWriter(output, spool_path=spool)
                self.assertIsNotNone(writer.write_fact(snapshot))
                original = output.read_bytes()
                pending = build_spot_observation_fact({**snapshot, "spot_raw_value_text": value})
                spool.write_text(json.dumps(pending, ensure_ascii=False) + "\n", encoding="utf-8")
                original_spool = spool.read_bytes()
                writer = SpotObservationFactWriter(output, spool_path=spool)
                self.assertEqual(writer.spool_pending_count(), 1)
                if value == "450.0":
                    writer._flush_spool()
                    self.assertEqual(writer.spool_pending_count(), 0)
                    self.assertEqual(writer.manifest_summary()["row_count"], 1)
                else:
                    with self.assertRaisesRegex(RuntimeError, "conflicting content"):
                        writer._flush_spool()
                    self.assertEqual(writer.write_last_error_code, "fact_content_conflict")
                    self.assertEqual(writer.spool_pending_count(), 1)
                    with self.assertRaisesRegex(RuntimeError, "manual recovery"):
                        writer._flush_spool()
                    with self.assertRaises(RuntimeError):
                        writer.manifest_summary()
                self.assertEqual(output.read_bytes(), original)
                self.assertEqual(spool.read_bytes(), original_spool)

    def test_restart_rejects_incomplete_fact_rows(self) -> None:
        snapshot = {
            "spot_service_instance_id": "audit", "spot_poll_seq": 1,
            "spot_observation_seq": 1, "spot_poll_status": "success",
            "spot_raw_validity": "valid_temperature", "spot_raw_value_text": "450.0",
            "spot_last_poll_completed_at": "2026-06-26T00:00:00Z",
            "instrument_info": '금형,"확인"\n🌡',
        }
        for fault in ("missing_terminator", "missing_columns", "extra_columns", "unclosed_quote"):
            with self.subTest(fault=fault), tempfile.TemporaryDirectory() as tmp:
                output, spool = Path(tmp) / "facts.csv", Path(tmp) / "pending.jsonl"
                writer = SpotObservationFactWriter(output, spool_path=spool)
                self.assertIsNotNone(writer.write_fact(snapshot))
                self.assertTrue(SpotObservationFactWriter(output).ensure_initialized())
                valid = output.read_bytes()
                damaged = {
                    "missing_terminator": valid[:-2],
                    "missing_columns": valid + b"audit:2,audit,2\r\n",
                    "extra_columns": valid[:-2] + b",unexpected\r\n",
                    "unclosed_quote": valid + b'"audit:2,audit,2\r\n',
                }[fault]
                output.write_bytes(damaged)
                spool.write_text(json.dumps(build_spot_observation_fact(snapshot)) + "\n", encoding="utf-8")
                pending = spool.read_bytes()
                writer = SpotObservationFactWriter(output, spool_path=spool)
                self.assertTrue(writer.initialization_manual_recovery, "incomplete history was accepted")
                self.assertFalse(writer.ensure_initialized())
                self.assertFalse(writer.initialization_retryable)
                self.assertGreater(writer.failure_count, 0)
                with self.assertRaises(RuntimeError):
                    writer._flush_spool()
                with self.assertRaises(RuntimeError):
                    writer.manifest_summary()
                self.assertEqual(writer.spool_pending_count(), 1)
                self.assertEqual(output.read_bytes(), damaged)
                self.assertEqual(spool.read_bytes(), pending)
                self.assertEqual(list(Path(tmp).glob("*.schema-mismatch.*")), [])

    def test_writer_initializes_header_only_fact_before_first_poll(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            output_path = Path(tmp) / "spot_observation_fact.csv"
            writer = SpotObservationFactWriter(output_path)

            self.assertTrue(writer.ensure_initialized())
            self.assertTrue(writer.ensure_initialized())

            with output_path.open("r", encoding="utf-8-sig", newline="") as handle:
                rows = list(csv.reader(handle))
            self.assertEqual(rows, [SPOT_OBSERVATION_FACT_COLUMNS])

    def test_writer_loads_existing_key_index_after_restart(self) -> None:
        snapshot = {
            "spot_service_instance_id": "svc-1",
            "spot_poll_seq": 42,
            "spot_observation_seq": 42,
            "spot_poll_status": "success",
            "spot_raw_validity": "valid_temperature",
            "spot_raw_value_text": "450.0",
            "spot_last_poll_completed_at": "2026-06-26T00:00:00Z",
        }
        with tempfile.TemporaryDirectory() as tmp:
            output_path = Path(tmp) / "spot_observation_fact.csv"
            first_writer = SpotObservationFactWriter(output_path)
            self.assertIsNotNone(first_writer.write_fact(snapshot))

            restarted_writer = SpotObservationFactWriter(output_path)
            self.assertIsNone(restarted_writer.write_fact(snapshot))

            rows = output_path.read_text(encoding="utf-8-sig").splitlines()
            self.assertEqual(len(rows), 2)

    def test_fact_manifest_summarizes_file_and_realtime_link_coverage(self) -> None:
        base_snapshot = {
            "spot_service_instance_id": "svc-1",
            "spot_observation_seq": 1,
            "spot_poll_status": "success",
            "spot_raw_validity": "valid_temperature",
            "spot_raw_value_text": "450.0",
            "spot_last_poll_completed_at": "2026-06-26T00:00:00Z",
            "alarmstatus": "0",
            "signalpc": "3.2",
            "d1temperature": "31.0",
            "d2temperature": "31.1",
            "e1out": "1.0",
            "e2out": "1.1",
        }
        with tempfile.TemporaryDirectory() as tmp:
            output_path = Path(tmp) / "spot_observation_fact.csv"
            writer = SpotObservationFactWriter(output_path)
            success_fields = (
                "alarmstatus",
                "signalpc",
                "d1temperature",
                "d2temperature",
                "e1out",
                "e2out",
            )
            self.assertIsNotNone(
                writer.write_fact(
                    {
                        **base_snapshot,
                        "spot_poll_seq": 1,
                        **self.diagnostics_metadata(1, success_fields=success_fields),
                    }
                )
            )
            self.assertIsNotNone(
                writer.write_fact(
                    {
                        **base_snapshot,
                        "spot_poll_seq": 3,
                        **self.diagnostics_metadata(3, success_fields=success_fields),
                    }
                )
            )

            manifest = build_spot_observation_fact_manifest(
                fact_path=output_path,
                enabled=True,
                write_failure_count=0,
                spool_pending_count=0,
                realtime_rows=[
                    {"spot_observation_key": "svc-1:1"},
                    {"spot_observation_key": "svc-1:3"},
                    {"spot_observation_key": "svc-1:99"},
                ],
            )

        self.assertTrue(manifest["enabled"])
        self.assertEqual(manifest["schema_version"], "1.4.0")
        self.assertEqual(manifest["row_count"], 2)
        self.assertEqual(manifest["distinct_observation_key_count"], 2)
        self.assertEqual(manifest["first_poll_seq"], 1)
        self.assertEqual(manifest["last_poll_seq"], 3)
        self.assertEqual(manifest["poll_seq_gap_count"], 1)
        self.assertRegex(manifest["sha256"], r"^[a-f0-9]{64}$")
        self.assertEqual(manifest["link_coverage"]["realtime_rows_with_observation_key"], 3)
        self.assertEqual(manifest["link_coverage"]["linked_rows"], 2)
        self.assertEqual(manifest["link_coverage"]["missing_fact_key_rows"], 1)
        self.assertEqual(manifest["diagnostic_field_coverage"]["signalpc_nonblank_count"], 2)
        self.assertEqual(manifest["diagnostics_capture_status_counts"], {"async_partial": 2})
        self.assertEqual(manifest["diagnostics_binding_status_counts"], {"same_poll": 2})

    def test_spool_recovery_processes_at_most_twenty_rows(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            output = Path(tmp) / "facts.csv"
            spool = Path(tmp) / "facts.failed.jsonl"
            spool.write_text("".join(json.dumps(self.current_fact_row(seq)) + "\n"
                                     for seq in range(1, 24)), encoding="utf-8")
            writer = SpotObservationFactWriter(output, spool_path=spool)
            self.assertEqual(writer.spool_pending_count(), 23)
            writer._flush_spool()
            with output.open(encoding="utf-8-sig", newline="") as handle:
                rows = list(csv.DictReader(handle))
            self.assertEqual(len(rows), 20)
            self.assertEqual(writer.spool_pending_count(), 3)
            self.assertEqual([row["spot_observation_key"] for row in rows],
                             [f"svc-1:{seq}" for seq in range(1, 21)])
            writer._flush_spool()
            with output.open(encoding="utf-8-sig", newline="") as handle:
                rows = list(csv.DictReader(handle))
            self.assertEqual([row["spot_observation_key"] for row in rows],
                             [f"svc-1:{seq}" for seq in range(1, 24)])
            self.assertEqual(writer.spool_pending_count(), 0)
            self.assertEqual(writer.manifest_summary()["row_count"], 23)

    def test_spool_recovery_read_budget_preserves_utf8_rows(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            output = Path(tmp) / "facts.csv"
            spool = Path(tmp) / "facts.failed.jsonl"
            info = "온" * 120000
            spool.write_text("".join(json.dumps(self.current_fact_row(seq, instrument_info=info),
                                               ensure_ascii=False) + "\n"
                                     for seq in range(1, 4)), encoding="utf-8")
            self.assertGreater(spool.stat().st_size, 1024**2)
            writer = SpotObservationFactWriter(output, spool_path=spool)
            original_open = Path.open
            read_totals = []

            class ObservedReader:
                def __init__(self, handle):
                    self.handle = handle
                    self.read_bytes = 0

                def __getattr__(self, name):
                    return getattr(self.handle, name)

                def __enter__(self):
                    return self

                def __exit__(self, *args):
                    read_totals.append(self.read_bytes)
                    self.handle.close()

                def readline(self, size=-1):
                    data = self.handle.readline(size)
                    self.read_bytes += len(data)
                    return data

            def observe_open(path, mode="r", *args, **kwargs):
                handle = original_open(path, mode, *args, **kwargs)
                return ObservedReader(handle) if path == spool and mode == "rb" else handle

            with patch.object(Path, "open", observe_open):
                writer._flush_spool()
                with output.open(encoding="utf-8-sig", newline="") as handle:
                    first = list(csv.DictReader(handle))
                self.assertEqual(len(first), 2)
                self.assertLessEqual(read_totals[-1], 1024**2)
                self.assertEqual(writer.spool_pending_count(), 1)
                writer._flush_spool()
            self.assertTrue(all(0 < size <= 1024**2 for size in read_totals))
            with output.open(encoding="utf-8-sig", newline="") as handle:
                rows = list(csv.DictReader(handle))
            self.assertEqual([row["spot_observation_key"] for row in rows],
                             ["svc-1:1", "svc-1:2", "svc-1:3"])
            self.assertEqual([row["instrument_info"] for row in rows], [info] * 3)
            self.assertEqual(writer.spool_pending_count(), 0)

    def test_oversized_spool_row_is_preserved_and_rejected(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            output = Path(tmp) / "facts.csv"
            spool = Path(tmp) / "facts.failed.jsonl"
            first = (json.dumps(self.current_fact_row(1)) + "\n").encode("utf-8")
            large = (json.dumps(self.current_fact_row(2, instrument_info="x" * 1024**2))
                     + "\n").encode("utf-8")
            original = first + large
            spool.write_bytes(original)
            writer = SpotObservationFactWriter(output, spool_path=spool)
            writer._flush_spool()
            for _ in range(2):
                with self.assertRaisesRegex(ValueError, "UNCERTAIN.*spool-row-too-large") as error:
                    writer._flush_spool()
                self.assertIn(str(spool), str(error.exception))
                self.assertIn(f"offset={len(first)}", str(error.exception))
                self.assertEqual(spool.read_bytes(), original)
            with output.open(encoding="utf-8-sig", newline="") as handle:
                rows = list(csv.DictReader(handle))
            self.assertEqual([row["spot_observation_key"] for row in rows], ["svc-1:1"])
            self.assertEqual(writer.spool_pending_count(), 1)
            self.assertEqual(writer.manifest_summary()["row_count"], 1)
            self.assertEqual(list(Path(tmp).glob("*.schema-mismatch.*")), [])

    def test_spool_pending_count_uses_bounded_reads(self) -> None:
        from backend.FacilityData.spot_observation_fact import _spool_pending_count

        with tempfile.TemporaryDirectory() as tmp:
            output = Path(tmp) / "facts.csv"
            spool = Path(tmp) / "facts.failed.jsonl"
            archive = Path(tmp) / "facts.failed.20261027T000000Z.schema-mismatch.jsonl"
            spool.write_bytes(b"\n \t\n" + b"x" * (1024**2 + 100) + b"\nlast-row")
            archive.write_bytes(b"legacy-row\n" + b"\t" * (1024**2 + 100) + b"\n")
            writer = SpotObservationFactWriter(output, spool_path=spool)
            original_open = Path.open
            reads = []

            def bounded_open(path, mode="r", *args, **kwargs):
                handle = original_open(path, mode, *args, **kwargs)
                if path not in (spool, archive) or "r" not in mode:
                    return handle
                guarded = MagicMock(wraps=handle)
                guarded.__enter__.return_value = guarded
                guarded.__exit__.side_effect = lambda *args: handle.close()
                guarded.__iter__.side_effect = AssertionError("unbounded spool count read")

                def readline(size=-1):
                    self.assertTrue(0 < size <= 1024**2, "unbounded spool count read")
                    data = handle.readline(size)
                    reads.append(len(data))
                    return data

                guarded.readline.side_effect = readline
                return guarded

            with patch.object(Path, "open", bounded_open):
                self.assertEqual(writer.spool_pending_count(), 3)
                self.assertEqual(_spool_pending_count(spool), 3)
            self.assertGreater(len(reads), 4)
            with patch.object(Path, "open", side_effect=AssertionError("cached count performed I/O")):
                self.assertEqual(writer.spool_pending_count(), 3)

    def test_manifest_rejects_unreadable_spool(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            output = Path(tmp) / "facts.csv"
            spool = output.with_name(output.name + ".failed.jsonl")
            original = (json.dumps(self.current_fact_row(1)) + "\n").encode("utf-8")
            spool.write_bytes(original)
            original_open = Path.open

            def unreadable_open(path, mode="r", *args, **kwargs):
                if path == spool and mode == "rb":
                    raise PermissionError("injected unreadable spool")
                return original_open(path, mode, *args, **kwargs)

            with patch.object(Path, "open", unreadable_open):
                with self.assertRaisesRegex(OSError, "unreadable spool"):
                    build_spot_observation_fact_manifest(fact_path=output, enabled=True)
            manifest = build_spot_observation_fact_manifest(fact_path=output, enabled=True)
            self.assertEqual(manifest["spool_pending_count"], 1)
            self.assertEqual(manifest["row_count"], 0)
            self.assertEqual(spool.read_bytes(), original)

    def test_manifest_counts_unresolved_spool_archives(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            output = Path(tmp) / "facts.csv"
            spool = output.with_name(output.name + ".failed.jsonl")
            archive = spool.with_name(spool.stem + ".20261027T000000Z.schema-mismatch.jsonl")
            original = (json.dumps(self.current_fact_row(1)) + "\n").encode("utf-8")
            spool.write_bytes(original)
            archive.write_bytes(b"unresolved-legacy-row\n")
            writer = SpotObservationFactWriter(output, spool_path=spool)
            writer._spool_fact(self.current_fact_row(2))
            self.assertEqual(writer.spool_pending_count(), 3)
            manifest = build_spot_observation_fact_manifest(fact_path=output, enabled=True)
            self.assertEqual(manifest["spool_pending_count"], 3)
            original_open = Path.open

            def unreadable_open(path, mode="r", *args, **kwargs):
                if path == archive and mode == "rb":
                    raise PermissionError("injected unreadable archived spool")
                return original_open(path, mode, *args, **kwargs)

            with patch.object(Path, "open", unreadable_open):
                with self.assertRaisesRegex(OSError, "unreadable archived spool"):
                    build_spot_observation_fact_manifest(fact_path=output, enabled=True)
            self.assertEqual(spool.read_bytes(), original)
            self.assertEqual(archive.read_bytes(), b"unresolved-legacy-row\n")
            self.assertFalse(output.exists())

    def test_spool_byte_limit_preserves_existing_pending_files(self) -> None:
        from backend.FacilityData import spot_observation_fact as fact_module

        with tempfile.TemporaryDirectory() as tmp:
            spool = Path(tmp) / "facts.failed.jsonl"
            archive = Path(tmp) / "facts.failed.20261027T000000Z.schema-mismatch.jsonl"
            first = (json.dumps(self.current_fact_row(1), sort_keys=True, ensure_ascii=False)
                     + "\n").encode("utf-8")
            second = (json.dumps(self.current_fact_row(2), sort_keys=True, ensure_ascii=False)
                      + "\n").encode("utf-8")
            spool.write_bytes(first)
            archive.write_bytes(b"unresolved-legacy-row\n")
            archive_before = archive.read_bytes()
            writer = SpotObservationFactWriter(Path(tmp) / "facts.csv", spool_path=spool)
            self.assertEqual(writer.spool_pending_count(), 2)
            budget = len(first) + len(archive_before) + len(second) - 1
            with patch.object(fact_module, "FACT_SPOOL_PENDING_BYTE_LIMIT", budget, create=True):
                writer._spool_fact(self.current_fact_row(2))
            self.assertEqual(writer.spool_failure_count, 1)
            self.assertEqual(writer.spool_last_error_code, "spool_byte_limit")
            self.assertEqual(spool.read_bytes(), first)
            self.assertEqual(archive.read_bytes(), archive_before)
            self.assertEqual(writer.spool_pending_count(), 2)

    def test_spool_rejects_rows_above_recovery_limit(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            output = Path(tmp) / "facts.csv"
            spool = Path(tmp) / "facts.failed.jsonl"
            directory = spool.with_name(spool.name + ".segments-v1")
            limit = 1024**2
            fact = self.current_fact_row(1, instrument_info="")
            overhead = len((json.dumps(fact, sort_keys=True, ensure_ascii=False) + "\n").encode("utf-8"))
            fact["instrument_info"] = "x" * (limit - overhead)
            payload = (json.dumps(fact, sort_keys=True, ensure_ascii=False) + "\n").encode("utf-8")
            self.assertEqual(len(payload), limit)
            writer = SpotObservationFactWriter(output, spool_path=spool)
            writer._spool_fact(fact)
            first = list(directory.glob("*.jsonl"))
            self.assertEqual(len(first), 1)
            self.assertEqual(first[0].read_bytes(), payload)
            large = self.current_fact_row(2, instrument_info=fact["instrument_info"] + "x")
            writer._spool_fact(large)
            self.assertEqual(writer.spool_failure_count, 1)
            self.assertEqual(writer.spool_last_error_code, "spool_row_too_large")
            self.assertEqual(first[0].read_bytes(), payload)
            self.assertEqual(writer.spool_pending_count(), 1)
            writer._spool_fact(self.current_fact_row(3))
            self.assertEqual(writer.spool_pending_count(), 2)
            writer._flush_spool()
            self.assertEqual(writer.spool_pending_count(), 1)
            writer._flush_spool()
            self.assertEqual(writer.spool_pending_count(), 0)
            self.assertEqual(writer.spool_failure_count, 1)
            self.assertEqual(list(directory.glob("*.jsonl")), [])
            previous_limit = csv.field_size_limit(limit * 2)
            try:
                with output.open(encoding="utf-8-sig", newline="") as handle:
                    rows = list(csv.DictReader(handle))
            finally:
                csv.field_size_limit(previous_limit)
            self.assertEqual([row["spot_observation_key"] for row in rows], ["svc-1:1", "svc-1:3"])
            self.assertEqual(rows[0]["instrument_info"], fact["instrument_info"])

    def test_oversized_spool_rejects_before_serialization(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            output = Path(tmp) / "facts.csv"
            spool = Path(tmp) / "facts.failed.jsonl"
            writer = SpotObservationFactWriter(output, spool_path=spool)
            writer._spool_fact(self.current_fact_row(1))
            directory = spool.with_name(spool.name + ".segments-v1")
            segment = next(directory.glob("*.jsonl"))
            original = segment.read_bytes()
            oversized = self.current_fact_row(2, instrument_info="x" * (12 * 1024**2))
            # Input creation is outside the measurement: inspect only the new
            # allocations made while rejecting the unsupported spool row.
            self.assertFalse(tracemalloc.is_tracing())
            tracemalloc.start()
            try:
                writer._spool_fact(oversized)
                _, peak = tracemalloc.get_traced_memory()
            finally:
                tracemalloc.stop()
            self.assertLessEqual(peak, 16 * 1024**2, "oversized row must be rejected before serialization copies")
            self.assertEqual(writer.spool_failure_count, 1)
            self.assertEqual(writer.spool_last_error_code, "spool_row_too_large")
            self.assertEqual(segment.read_bytes(), original)
            self.assertEqual(writer.spool_pending_count(), 1)
            writer._spool_fact(self.current_fact_row(3))
            writer._flush_spool()
            self.assertEqual(writer.spool_pending_count(), 0)
            self.assertEqual(writer.spool_failure_count, 1)
            with output.open(encoding="utf-8-sig", newline="") as handle:
                rows = list(csv.DictReader(handle))
            self.assertEqual([row["spot_observation_key"] for row in rows], ["svc-1:1", "svc-1:3"])

    def test_spool_encoder_growth_stays_within_two_copy_budget(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            output = Path(tmp) / "facts.csv"
            spool = Path(tmp) / "facts.failed.jsonl"
            writer = SpotObservationFactWriter(output, spool_path=spool)
            writer._spool_fact(self.current_fact_row(1))
            segment = next(spool.with_name(spool.name + ".segments-v1").glob("*.jsonl"))
            original = segment.read_bytes()
            fact = self.current_fact_row(2, instrument_info="x" * 900000)
            expected = (json.dumps(fact, sort_keys=True, ensure_ascii=False) + "\n").encode("utf-8")
            self.assertLess(len(expected), 1024**2)
            tracemalloc.start()
            try:
                writer._spool_fact(fact)
                _, peak = tracemalloc.get_traced_memory()
            finally:
                tracemalloc.stop()
            # Allow bounded path/container/file overhead in addition to the
            # two payload copies. Input and expected bytes predate measurement.
            self.assertLessEqual(peak, 2 * len(expected) + 64 * 1024,
                                 "Spool JSON encoding exceeded two-copy budget")
            self.assertEqual(segment.read_bytes(), original + expected)
            self.assertEqual(writer.spool_failure_count, 0)
            writer._spool_fact(self.current_fact_row(3))
            writer._flush_spool()
            self.assertEqual(writer.spool_pending_count(), 0)
            previous_limit = csv.field_size_limit(1024**2)
            try:
                with output.open(encoding="utf-8-sig", newline="") as handle:
                    rows = list(csv.DictReader(handle))
            finally:
                csv.field_size_limit(previous_limit)
            self.assertEqual([row["spot_observation_key"] for row in rows], ["svc-1:1", "svc-1:2", "svc-1:3"])
            self.assertEqual(rows[1]["instrument_info"], fact["instrument_info"])

    def test_recovery_reserves_expanded_container_text(self) -> None:
        reserved = 0

        @contextmanager
        def reserve(size, reason):
            nonlocal reserved
            self.assertEqual(reason, "spool_recovery_byte_limit")
            reserved += size
            try:
                yield
            finally:
                reserved -= size

        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "facts.csv"
            writer = SpotObservationFactWriter(path)
            self.assertTrue(writer.ensure_initialized())
            fact = build_spot_observation_fact({"spot_service_instance_id": "legacy",
                                                "spot_poll_seq": 1, "spot_poll_status": "success",
                                                "spot_last_poll_completed_at": "2026-06-26T00:00:00Z"})
            self.assertEqual(fact["spot_observation_key"], "legacy:1")
            value = {"nested": "'" * 40000 + '\"\U0001f600'}
            fact["instrument_info"] = value
            writer._spool_fact(fact)
            spool = writer._active_spool_segment
            self.assertIsNotNone(spool)
            writer.payload_reservation = reserve
            with ExitStack() as retained:
                rows, end = writer._read_spool_batch(spool, retained)
                self.assertEqual(len(rows), 1)
                text = rows[0][0]["instrument_info"]
                self.assertEqual(text, str(value))
                self.assertEqual(end, spool.stat().st_size)
                self.assertGreaterEqual(reserved, len(text.encode("utf-32-le")),
                                        "recovered text exceeds retained payload reservation")
                rows.clear()
                text = None
            self.assertEqual(reserved, 0)
            writer.payload_reservation = None
            writer._flush_spool()
            with path.open(encoding="utf-8-sig", newline="") as handle:
                stored = list(csv.DictReader(handle))
            self.assertEqual([row["instrument_info"] for row in stored], [str(value)])
            self.assertEqual(writer.spool_pending_count(), 0)

    def test_segmented_spool_rotates_and_preserves_legacy_source(self) -> None:
        from backend.FacilityData.spot_observation_fact import _spool_pending_count

        with tempfile.TemporaryDirectory() as tmp:
            output = Path(tmp) / "facts.csv"
            spool = Path(tmp) / "facts.failed.jsonl"
            legacy = (json.dumps(self.current_fact_row(1)) + "\n").encode("utf-8")
            spool.write_bytes(legacy)
            writer = SpotObservationFactWriter(output, spool_path=spool)
            info = "온" * 120000
            for seq in range(2, 14):
                writer._spool_fact(self.current_fact_row(seq, instrument_info=info))
            self.assertEqual(spool.stat().st_size, len(legacy))
            self.assertEqual(spool.read_bytes(), legacy)
            segments_dir = spool.with_name(spool.name + ".segments-v1")
            segments = sorted(segments_dir.glob("*.jsonl"))
            self.assertEqual(len(segments), 2)
            self.assertTrue(all(0 < path.stat().st_size <= 4 * 1024**2 for path in segments))
            stored_keys = []
            for path in segments:
                stored_keys.extend(json.loads(line)["spot_observation_key"]
                                   for line in path.read_text(encoding="utf-8").splitlines())
            self.assertEqual(stored_keys, [f"svc-1:{seq}" for seq in range(2, 14)])
            self.assertEqual(writer.spool_failure_count, 0)
            self.assertEqual(writer.spool_pending_count(), 13)
            self.assertEqual(_spool_pending_count(spool), 13)
            for _ in range(20):
                if not writer.spool_pending_count():
                    break
                writer._flush_spool()
            self.assertEqual(writer.spool_pending_count(), 0)
            self.assertEqual(spool.read_bytes(), legacy)
            self.assertEqual(list(segments_dir.glob("*.jsonl")), [])
            with output.open(encoding="utf-8-sig", newline="") as handle:
                rows = list(csv.DictReader(handle))
            self.assertEqual([row["spot_observation_key"] for row in rows],
                             [f"svc-1:{seq}" for seq in range(1, 14)])
            self.assertEqual([row["instrument_info"] for row in rows[1:]], [info] * 12)
            restarted = SpotObservationFactWriter(output, spool_path=spool)
            restarted._flush_spool()
            self.assertEqual(restarted.spool_pending_count(), 0)
            self.assertEqual(restarted.manifest_summary()["row_count"], 13)
            self.assertEqual(spool.read_bytes(), legacy)

    def test_spool_replacement_before_delete_preserves_both_files(self) -> None:
        from backend.FacilityData.metadata_publication import MetadataFile

        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            output = root / 'facts.csv'
            writer = SpotObservationFactWriter(output)
            self.assertTrue(writer.ensure_initialized())
            writer._spool_fact(self.current_fact_row(1))
            spool = writer._active_spool_segment
            original = spool.read_bytes()
            stamp = writer._spool_file_stamps[spool]
            self.assertEqual(writer.spool_pending_count(), 1)
            retained, replacement = root / 'original.jsonl', root / 'replacement.jsonl'
            replacement.write_bytes(original)
            os.utime(replacement, ns=(spool.stat().st_atime_ns, stamp[3]))
            changed = []
            original_unlink, original_open = Path.unlink, MetadataFile.open

            def replace():
                if not changed:
                    spool.rename(retained)
                    replacement.rename(spool)
                    changed.append(True)

            def replaced_unlink(path, *args, **kwargs):
                if path == spool:
                    replace()
                return original_unlink(path, *args, **kwargs)

            def replaced_open(owner):
                if owner.path == spool:
                    replace()
                return original_open(owner)

            error = None
            with patch.object(Path, 'unlink', replaced_unlink), patch.object(MetadataFile, 'open', replaced_open):
                try:
                    writer._flush_spool()
                except ValueError as exc:
                    error = exc
            self.assertEqual(changed, [True], 'delete acquisition boundary was not exercised')
            self.assertTrue(spool.exists(), 'cleanup deleted a different file at the original path')
            self.assertEqual(spool.read_bytes(), original)
            self.assertEqual(retained.read_bytes(), original)
            self.assertNotEqual(spool.stat().st_ino, retained.stat().st_ino)
            self.assertIsNotNone(error)
            self.assertIn('UNCERTAIN', str(error))
            self.assertEqual(writer._uncertain_spool_path, spool)
            self.assertEqual(writer._spool_file_stamps[spool], stamp)
            self.assertEqual(writer._spool_read_offsets[spool], len(original))
            self.assertEqual(writer.spool_pending_count(), 0)
            with output.open(encoding='utf-8-sig', newline='') as handle:
                self.assertEqual([row['spot_observation_key'] for row in csv.DictReader(handle)], ['svc-1:1'])
            saved = output.read_bytes()
            with self.assertRaisesRegex(ValueError, 'UNCERTAIN'):
                writer._flush_spool()
            writer._spool_fact(self.current_fact_row(2))
            self.assertEqual(output.read_bytes(), saved)
            self.assertEqual(spool.read_bytes(), original)
            self.assertEqual(retained.read_bytes(), original)
            self.assertEqual(list(spool.parent.glob('*.jsonl')), [spool])

    def test_spool_delete_failure_retries_original_without_rewriting_rows(self) -> None:
        from backend.FacilityData.metadata_publication import MetadataFile

        with tempfile.TemporaryDirectory() as tmp:
            writer = SpotObservationFactWriter(Path(tmp) / 'facts.csv')
            self.assertTrue(writer.ensure_initialized())
            writer._spool_fact(self.current_fact_row(1))
            spool = writer._active_spool_segment
            original = spool.read_bytes()
            stamp = writer._spool_file_stamps[spool]
            attempts = []
            original_delete = MetadataFile.delete_on_close

            def denied(owner):
                attempts.append(owner)
                self.assertEqual(owner.path, spool)
                raise PermissionError('injected delete-only denial')

            with patch.object(MetadataFile, 'delete_on_close', denied):
                with self.assertRaisesRegex(PermissionError, 'delete-only denial'):
                    writer._flush_spool()
            self.assertEqual(len(attempts), 1)
            self.assertTrue(attempts[0].closed)
            self.assertIsNone(writer._spool_cleanup_owner)
            self.assertIsNone(writer._uncertain_spool_path)
            self.assertEqual(spool.read_bytes(), original)
            self.assertEqual(writer._spool_file_stamps[spool], stamp)
            self.assertEqual(writer._spool_read_offsets[spool], len(original))
            self.assertEqual(writer.spool_pending_count(), 0)
            self.assertEqual(writer.spool_storage_usage(), (0, len(original)))
            saved = writer.output_path.read_bytes()
            self.assertEqual(writer.manifest_summary()['row_count'], 1)

            def retry(owner):
                self.assertEqual(owner.path, spool)
                self.assertEqual(writer._spool_file_stamps[spool], stamp)
                attempts.append(owner)
                return original_delete(owner)

            with patch.object(MetadataFile, 'delete_on_close', retry):
                writer._flush_spool()
            self.assertEqual(len(attempts), 2, 'fully read segment was not retried for deletion')
            self.assertTrue(attempts[1].closed)
            self.assertFalse(spool.exists())
            self.assertNotIn(spool, writer._spool_file_stamps)
            self.assertNotIn(spool, writer._spool_read_offsets)
            self.assertIsNone(writer._active_spool_segment)
            self.assertEqual(writer.spool_storage_usage(), (0, 0))
            self.assertEqual(writer.output_path.read_bytes(), saved)
            writer._flush_spool()
            self.assertEqual(writer.output_path.read_bytes(), saved)

    def test_spool_completed_cleanup_needs_no_row_read_workspace(self) -> None:
        from backend.FacilityData.metadata_publication import MetadataFile

        with tempfile.TemporaryDirectory() as tmp:
            writer = SpotObservationFactWriter(Path(tmp) / 'facts.csv')
            self.assertTrue(writer.ensure_initialized())
            writer._spool_fact(self.current_fact_row(1))
            spool = writer._active_spool_segment
            with patch.object(MetadataFile, 'delete_on_close', side_effect=PermissionError('delete denied')):
                with self.assertRaises(PermissionError):
                    writer._flush_spool()
            saved = writer.output_path.read_bytes()
            reservations = []

            def unavailable(size, reason):
                reservations.append((size, reason))
                raise FactPayloadBudgetExceeded(reason)

            writer.payload_reservation = unavailable
            writer._flush_spool()
            self.assertFalse(spool.exists())
            self.assertEqual(reservations, [])
            self.assertEqual(writer.spool_cleanup_usage(), (0, 0))
            self.assertEqual(writer.spool_storage_usage(), (0, 0))
            self.assertEqual(writer.output_path.read_bytes(), saved)

    def test_spool_delete_holds_original_identity_through_native_deletion(self) -> None:
        from backend.FacilityData.metadata_publication import MetadataFile

        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            writer = SpotObservationFactWriter(root / 'facts.csv')
            self.assertTrue(writer.ensure_initialized())
            writer._spool_fact(self.current_fact_row(1))
            spool = writer._active_spool_segment
            original = spool.read_bytes()
            replacement = root / 'replacement.jsonl'
            replacement.write_bytes(b'foreign replacement')
            original_delete = MetadataFile.delete_on_close
            attempts, owners = [], []

            def protected_delete(owner):
                self.assertEqual(owner.path, spool)
                self.assertIs(writer._spool_cleanup_owner, owner)
                self.assertFalse(owner.closed)
                for name, operation in (
                    ('replace', lambda: replacement.replace(spool)),
                    ('rename', lambda: spool.rename(root / 'moved.jsonl')),
                    ('unlink', spool.unlink),
                    ('write', lambda: spool.write_bytes(b'changed')),
                ):
                    with self.assertRaises(PermissionError, msg=name):
                        operation()
                    attempts.append(name)
                owner.stream.seek(0)
                self.assertEqual(owner.stream.read(), original)
                owners.append(owner)
                return original_delete(owner)

            with patch.object(MetadataFile, 'delete_on_close', protected_delete):
                writer._flush_spool()
            self.assertEqual(attempts, ['replace', 'rename', 'unlink', 'write'])
            self.assertEqual(len(owners), 1)
            self.assertTrue(owners[0].closed)
            self.assertIsNone(writer._spool_cleanup_owner)
            self.assertIsNone(writer._uncertain_spool_path)
            self.assertFalse(spool.exists())
            self.assertEqual(replacement.read_bytes(), b'foreign replacement')
            self.assertEqual(writer.spool_pending_count(), 0)
            self.assertEqual(writer.spool_storage_usage(), (0, 0))
            saved = writer.output_path.read_bytes()
            writer._flush_spool()
            self.assertEqual(writer.output_path.read_bytes(), saved)
            self.assertEqual(writer.manifest_summary()['row_count'], 1)

    def test_spool_delete_close_uncertainty_keeps_cleanup_owner(self) -> None:
        from backend.FacilityData.metadata_publication import MetadataFile

        for close_first in (False, True):
            with self.subTest(close_first=close_first), tempfile.TemporaryDirectory() as tmp:
                writer = SpotObservationFactWriter(Path(tmp) / 'facts.csv')
                self.assertTrue(writer.ensure_initialized())
                writer._spool_fact(self.current_fact_row(1))
                spool = writer._active_spool_segment
                original = spool.read_bytes()
                stamp = writer._spool_file_stamps[spool]
                calls = []
                original_close = MetadataFile.close

                def uncertain_close(owner):
                    calls.append(owner)
                    if close_first:
                        original_close(owner)
                    raise OSError('injected spool cleanup close uncertainty')

                try:
                    with patch.object(MetadataFile, 'close', uncertain_close):
                        with self.assertRaisesRegex(OSError, 'cleanup close uncertainty'):
                            writer._flush_spool()
                    self.assertEqual(len(calls), 1)
                    self.assertIs(writer._spool_cleanup_owner, calls[0])
                    self.assertEqual(calls[0].closed, close_first)
                    self.assertEqual(writer._uncertain_spool_path, spool)
                    self.assertEqual(writer.spool_last_error_code, 'spool_cleanup_close_uncertain')
                    self.assertEqual(writer._spool_file_stamps[spool], stamp)
                    self.assertEqual(writer._spool_read_offsets[spool], len(original))
                    if not close_first:
                        calls[0].stream.seek(0)
                        self.assertEqual(calls[0].stream.read(), original)
                    saved = writer.output_path.read_bytes()
                    with self.assertRaisesRegex(ValueError, 'UNCERTAIN'):
                        writer._flush_spool()
                    writer._spool_fact(self.current_fact_row(2))
                    self.assertEqual(writer.output_path.read_bytes(), saved)
                    self.assertIs(writer._spool_cleanup_owner, calls[0])
                    self.assertEqual(writer.manifest_summary()['row_count'], 1)
                finally:
                    for owner in calls:
                        if not owner.closed:
                            original_close(owner)
                self.assertEqual(writer._uncertain_spool_path, spool)

    def test_spool_replacement_before_append_preserves_both_files(self) -> None:
        self.assert_spool_replacement_before_append(same_bytes=False)

    def test_spool_same_bytes_replacement_before_append_is_not_adopted(self) -> None:
        self.assert_spool_replacement_before_append(same_bytes=True)

    def assert_spool_replacement_before_append(self, *, same_bytes) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            writer = SpotObservationFactWriter(root / 'facts.csv')
            writer._spool_fact(self.current_fact_row(1))
            spool = writer._active_spool_segment
            self.assertIsNotNone(spool)
            original = spool.read_bytes()
            original_stamp = writer._spool_file_stamps[spool]
            self.assertEqual(writer.spool_pending_count(), 1)
            retained = root / 'original-spool.jsonl'
            replacement = root / 'replacement.jsonl'
            replacement_bytes = original if same_bytes else b'unrelated file must not receive an observation\n'
            replacement.write_bytes(replacement_bytes)
            if same_bytes:
                os.utime(replacement, ns=(spool.stat().st_atime_ns, original_stamp[3]))
                self.assertEqual(replacement.stat().st_size, original_stamp[2])
                self.assertEqual(replacement.stat().st_mtime_ns, original_stamp[3])
            original_open = Path.open
            replaced = []

            def replace_before_open(path, mode='r', *args, **kwargs):
                if path == spool and mode == 'ab' and not replaced:
                    spool.rename(retained)
                    replacement.rename(spool)
                    replaced.append(True)
                return original_open(path, mode, *args, **kwargs)

            with patch.object(Path, 'open', replace_before_open):
                writer._spool_fact(self.current_fact_row(2))
            self.assertEqual(replaced, [True])
            self.assertNotEqual(spool.stat().st_ino, retained.stat().st_ino)
            self.assertEqual(spool.read_bytes(), replacement_bytes,
                             'a replaced file received an admitted observation')
            self.assertEqual(retained.read_bytes(), original)
            self.assertEqual(writer._spool_file_stamps[spool], original_stamp)
            self.assertEqual(writer._uncertain_spool_path, spool)
            self.assertEqual(writer.spool_failure_count, 1)
            self.assertEqual(writer.spool_pending_count(), 1)
            with self.assertRaisesRegex(ValueError, 'UNCERTAIN'):
                writer._flush_spool()
            writer._spool_fact(self.current_fact_row(3))
            self.assertEqual(writer.spool_failure_count, 2)
            self.assertEqual(list(spool.parent.glob('*.jsonl')), [spool])
            self.assertEqual(spool.read_bytes(), replacement_bytes)
            self.assertEqual(retained.read_bytes(), original)
            self.assertFalse(writer.output_path.exists())

    def test_spool_replacement_after_append_is_not_adopted(self) -> None:
        self.assert_spool_replacement_after_close(append=True)

    def test_new_spool_replacement_after_close_is_not_adopted(self) -> None:
        self.assert_spool_replacement_after_close(append=False)

    def assert_spool_replacement_after_close(self, *, append) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            writer = SpotObservationFactWriter(root / 'facts.csv')
            if append:
                writer._spool_fact(self.current_fact_row(1))
            spool = writer._active_spool_segment
            original_stamp = writer._spool_file_stamps.get(spool)
            retained = root / 'written-spool.jsonl'
            replacement = root / 'replacement.jsonl'
            replacement_bytes = b'unrelated file after original writer closed\n'
            replacement.write_bytes(replacement_bytes)
            original_open = Path.open
            replaced = []

            class ReplaceAfterClose:
                def __init__(self, handle):
                    self.handle = handle

                def __enter__(self):
                    return self.handle

                def __exit__(self, *args):
                    result = self.handle.__exit__(*args)
                    spool.rename(retained)
                    replacement.rename(spool)
                    replaced.append(True)
                    return result

            def changed_open(path, mode='r', *args, **kwargs):
                nonlocal spool
                handle = original_open(path, mode, *args, **kwargs)
                if path.parent == writer.spool_write_directory and mode == ('ab' if append else 'xb'):
                    spool = path
                    return ReplaceAfterClose(handle)
                return handle

            with patch.object(Path, 'open', changed_open):
                writer._spool_fact(self.current_fact_row(2 if append else 1))
            self.assertEqual(replaced, [True])
            self.assertEqual(spool.read_bytes(), replacement_bytes)
            written = retained.read_bytes()
            self.assertEqual([json.loads(line)['spot_observation_key'] for line in written.splitlines()],
                             ['svc-1:1', 'svc-1:2'] if append else ['svc-1:1'])
            self.assertEqual(writer._uncertain_spool_path, spool,
                             'replacement after close was silently adopted as the recovery source')
            self.assertEqual(writer._spool_file_stamps.get(spool), original_stamp)
            self.assertEqual(writer.spool_failure_count, 1)
            with self.assertRaisesRegex(ValueError, 'UNCERTAIN'):
                writer._flush_spool()
            writer._spool_fact(self.current_fact_row(3))
            self.assertEqual(writer.spool_failure_count, 2)
            self.assertEqual(list(spool.parent.glob('*.jsonl')), [spool])
            self.assertEqual(spool.read_bytes(), replacement_bytes)
            self.assertEqual(retained.read_bytes(), written)

    def test_spool_close_failure_blocks_later_segments(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            output = Path(tmp) / "facts.csv"
            spool = Path(tmp) / "facts.failed.jsonl"
            directory = spool.with_name(spool.name + ".segments-v1")
            writer = SpotObservationFactWriter(output, spool_path=spool)
            self.assertEqual(writer.spool_pending_count(), 0)
            original_open = Path.open

            class FailedClose:
                def __init__(self, handle):
                    self.handle = handle

                def __enter__(self):
                    return self.handle

                def __exit__(self, *args):
                    self.handle.close()
                    raise OSError("injected close failure after actual spool write")

            def failing_open(path, mode="r", *args, **kwargs):
                handle = original_open(path, mode, *args, **kwargs)
                return FailedClose(handle) if path.parent == directory and mode == "xb" else handle

            with patch.object(Path, "open", failing_open):
                writer._spool_fact(self.current_fact_row(1))
            first = list(directory.glob("*.jsonl"))
            self.assertEqual(len(first), 1)
            original = first[0].read_bytes()
            self.assertEqual(json.loads(original)["spot_observation_key"], "svc-1:1")
            writer._spool_fact(self.current_fact_row(2))
            self.assertEqual(len(list(directory.glob("*.jsonl"))), 1)
            self.assertEqual(first[0].read_bytes(), original)
            self.assertEqual(writer.spool_failure_count, 2)
            self.assertEqual(writer.spool_last_error_code, "spool_write_uncertain")
            with self.assertRaisesRegex(ValueError, "UNCERTAIN.*spool"):
                writer._flush_spool()
            self.assertFalse(output.exists())
            self.assertEqual(writer.spool_pending_count(), 1)

    def test_short_spool_write_blocks_retry(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            output = Path(tmp) / "facts.csv"
            spool = Path(tmp) / "facts.failed.jsonl"
            directory = spool.with_name(spool.name + ".segments-v1")
            writer = SpotObservationFactWriter(output, spool_path=spool)
            self.assertEqual(writer.spool_pending_count(), 0)
            original_open = Path.open
            fact = self.current_fact_row(1, instrument_info="온도")
            payload = (json.dumps(fact, sort_keys=True, ensure_ascii=False) + "\n").encode("utf-8")

            class ShortWrite:
                def __init__(self, handle):
                    self.handle = handle

                def __enter__(self):
                    return self

                def fileno(self):
                    return self.handle.fileno()

                def write(self, data):
                    return self.handle.write(data[:len(data) // 2])

                def __exit__(self, *args):
                    self.handle.close()

            def short_open(path, mode="r", *args, **kwargs):
                handle = original_open(path, mode, *args, **kwargs)
                return ShortWrite(handle) if path.parent == directory and mode == "xb" else handle

            with patch.object(Path, "open", short_open):
                writer._spool_fact(fact)
            self.assertEqual(writer.spool_failure_count, 1)
            self.assertEqual(writer.spool_last_error_code, "spool_write_uncertain")
            segments = list(directory.glob("*.jsonl"))
            self.assertEqual(len(segments), 1)
            self.assertEqual(segments[0].read_bytes(), payload[:len(payload) // 2])
            writer._spool_fact(self.current_fact_row(2))
            self.assertEqual(writer.spool_failure_count, 2)
            self.assertEqual(list(directory.glob("*.jsonl")), segments)
            self.assertEqual(segments[0].read_bytes(), payload[:len(payload) // 2])
            with self.assertRaisesRegex(ValueError, "UNCERTAIN.*spool"):
                writer._flush_spool()
            self.assertFalse(output.exists())
            self.assertEqual(writer.spool_pending_count(), 1)

    def test_failed_write_spools_and_next_success_flushes_pending_fact(self) -> None:
        failed_snapshot = {
            "spot_service_instance_id": "svc-1",
            "spot_poll_seq": 7,
            "spot_observation_seq": 7,
            "spot_poll_status": "timeout",
            "spot_raw_validity": "not_received",
            "spot_last_poll_completed_at": "2026-06-26T00:00:00Z",
        }
        success_snapshot = {
            "spot_service_instance_id": "svc-1",
            "spot_poll_seq": 8,
            "spot_observation_seq": 8,
            "spot_poll_status": "success",
            "spot_raw_validity": "valid_temperature",
            "spot_raw_value_text": "455.0",
            "spot_last_poll_completed_at": "2026-06-26T00:00:01Z",
        }
        with tempfile.TemporaryDirectory() as tmp:
            tmp_path = Path(tmp)
            invalid_parent = tmp_path / "not_a_dir"
            invalid_parent.write_text("occupied", encoding="utf-8")
            spool_path = tmp_path / "spot_observation_fact.failed.jsonl"

            failing_writer = SpotObservationFactWriter(
                invalid_parent / "spot_observation_fact.csv",
                spool_path=spool_path,
            )
            self.assertIsNone(failing_writer.write_fact(failed_snapshot))
            self.assertEqual(failing_writer.failure_count, 1)
            segments = spool_path.with_name(spool_path.name + ".segments-v1")
            self.assertFalse(spool_path.exists())
            self.assertEqual(len(list(segments.glob("*.jsonl"))), 1)

            output_path = tmp_path / "spot_observation_fact.csv"
            retrying_writer = SpotObservationFactWriter(output_path, spool_path=spool_path)
            self.assertIsNotNone(retrying_writer.write_fact(success_snapshot))

            rows = output_path.read_text(encoding="utf-8-sig").splitlines()
            self.assertEqual(len(rows), 3)
            self.assertIn("svc-1:7", rows[1])
            self.assertIn("svc-1:8", rows[2])
            self.assertFalse(spool_path.exists())
            self.assertEqual(list(segments.glob("*.jsonl")), [])

    def test_initial_hash_budget_denial_recovers_without_changing_history(self) -> None:
        allow_hash = False
        denied = 0
        live = 0

        @contextmanager
        def reserve(size, reason):
            nonlocal denied, live
            if reason == "fact_digest_byte_limit" and not allow_hash:
                denied += 1
                raise FactPayloadBudgetExceeded(reason)
            live += size
            try:
                yield
            finally:
                live -= size

        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "facts.csv"
            snapshot = {"spot_service_instance_id": "budget-retry", "spot_poll_seq": 1,
                        "spot_poll_status": "success", "spot_raw_value_text": "455.0",
                        "spot_last_poll_completed_at": "2026-10-29T00:00:00Z"}
            seed = SpotObservationFactWriter(path)
            self.assertIsNotNone(seed.write_fact(snapshot))
            before = path.read_bytes()
            writer = SpotObservationFactWriter(path, payload_reservation=reserve)
            self.assertTrue(writer.initialization_retryable,
                            "temporary hash budget denial must remain retryable")
            for _ in range(2):
                self.assertFalse(writer.ensure_initialized())
                self.assertTrue(writer.initialization_retryable)
                self.assertFalse(writer.initialization_manual_recovery)
                self.assertEqual(path.read_bytes(), before)
                self.assertEqual(live, 0)
            self.assertEqual(denied, 3)
            allow_hash = True
            self.assertTrue(writer.ensure_initialized())
            self.assertFalse(writer.initialization_retryable)
            self.assertFalse(writer.initialization_manual_recovery)
            self.assertIsNone(writer.write_fact(snapshot))
            self.assertEqual(path.read_bytes(), before)
            self.assertIsNotNone(writer.write_fact({**snapshot, "spot_poll_seq": 2}))
            after = path.read_bytes()
            self.assertTrue(after.startswith(before))
            with path.open(encoding="utf-8-sig", newline="") as handle:
                rows = list(csv.DictReader(handle))
            self.assertEqual([row["spot_observation_key"] for row in rows],
                             ["budget-retry:1", "budget-retry:2"])
            self.assertEqual(writer.manifest_summary()["sha256"], hashlib.sha256(after).hexdigest())
            self.assertEqual(writer.failure_count, 3)
            self.assertEqual(live, 0)
            self.assertEqual(list(Path(tmp).glob("*.schema-mismatch.*")), [])

    def test_initial_read_retry_rebuilds_partial_index_without_duplicates(self) -> None:
        original_open = Path.open
        snapshot = {"spot_service_instance_id": "initial-read", "spot_poll_seq": 1,
                    "spot_observation_seq": 1, "spot_poll_status": "success",
                    "spot_raw_validity": "valid_temperature", "spot_raw_value_text": "455.0",
                    "spot_last_poll_completed_at": "2026-06-26T00:00:00Z"}
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "facts.csv"
            seed = SpotObservationFactWriter(path)
            self.assertIsNotNone(seed.write_fact(snapshot))
            self.assertIsNotNone(seed.write_fact({**snapshot, "spot_poll_seq": 2, "spot_observation_seq": 2}))
            before = path.read_bytes()

            class InterruptedRows:
                def __init__(self, stream):
                    self.stream, self.lines = stream, 0

                def __getattr__(self, name):
                    return getattr(self.stream, name)

                def __enter__(self):
                    return self

                def __exit__(self, *args):
                    self.stream.close()

                def __iter__(self):
                    return self

                def __next__(self):
                    if self.lines == 2:
                        raise OSError("synthetic interrupted history read")
                    self.lines += 1
                    return next(self.stream)

            def interrupted_open(target, mode="r", *args, **kwargs):
                stream = original_open(target, mode, *args, **kwargs)
                return InterruptedRows(stream) if target == path and mode == "r" else stream

            with patch.object(Path, "open", interrupted_open):
                writer = SpotObservationFactWriter(path)
                self.assertFalse(writer.ensure_initialized())
            self.assertTrue(writer.ensure_initialized(), "the same readable original must recover its initial index")
            self.assertEqual(writer.manifest_summary()["row_count"], 2)
            self.assertEqual(writer.manifest_summary()["duplicate_observation_key_count"], 0)
            self.assertGreater(writer.failure_count, 0)
            self.assertIsNone(writer.write_fact(snapshot))
            self.assertEqual(path.read_bytes(), before)
            self.assertEqual(list(Path(tmp).glob("*.schema-mismatch.*")), [])

    def test_initial_read_recovery_holds_replaced_deleted_and_unclosed_files(self) -> None:
        original_open = Path.open
        for failure in ("replace", "delete", "close", "invalid_utf8"):
            with self.subTest(failure=failure), tempfile.TemporaryDirectory() as tmp:
                path = Path(tmp) / "facts.csv"
                seed = SpotObservationFactWriter(path)
                self.assertTrue(seed.ensure_initialized())
                before = path.read_bytes()

                class FailedClose:
                    def __init__(self, stream):
                        self.stream = stream

                    def __getattr__(self, name):
                        return getattr(self.stream, name)

                    def close(self):
                        self.stream.close()
                        raise OSError("synthetic initial reader close failure")

                def failed_open(target, mode="r", *args, **kwargs):
                    if target == path and mode == "rb":
                        if failure == "close":
                            return FailedClose(original_open(target, mode, *args, **kwargs))
                        raise PermissionError("synthetic initial open failure")
                    return original_open(target, mode, *args, **kwargs)

                if failure == "invalid_utf8":
                    path.write_bytes(before + b"\xff\n")
                    writer = SpotObservationFactWriter(path)
                else:
                    with patch.object(Path, "open", failed_open):
                        writer = SpotObservationFactWriter(path)
                if failure == "replace":
                    replacement = path.with_suffix(".replacement")
                    replacement.write_bytes(before)
                    replacement.replace(path)
                elif failure == "delete":
                    path.unlink()
                retained = path.read_bytes() if path.exists() else None
                self.assertFalse(writer.ensure_initialized())
                self.assertTrue(writer.initialization_manual_recovery)
                self.assertFalse(writer.initialization_retryable)
                self.assertEqual(path.read_bytes() if path.exists() else None, retained)
                self.assertEqual(list(Path(tmp).glob("*.schema-mismatch.*")), [])
                # An external repair does not silently clear the uncertainty.
                path.write_bytes(before)
                self.assertFalse(writer.ensure_initialized())
                self.assertEqual(path.read_bytes(), before)

    def test_header_read_failure_preserves_original_and_recovers_pending_fact(self) -> None:
        snapshot = {"spot_service_instance_id": "header-read", "spot_poll_seq": 1,
                    "spot_observation_seq": 1, "spot_poll_status": "success",
                    "spot_raw_validity": "valid_temperature", "spot_raw_value_text": "455.0",
                    "spot_last_poll_completed_at": "2026-06-26T00:00:00Z"}
        original_open = Path.open
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "facts.csv"
            writer = SpotObservationFactWriter(path)
            self.assertIsNotNone(writer.write_fact(snapshot))
            before = path.read_bytes()
            identity = path.stat().st_ino

            def locked_header(target, mode="r", *args, **kwargs):
                if target == path and mode == "r":
                    raise PermissionError("synthetic header read failure")
                return original_open(target, mode, *args, **kwargs)

            with patch.object(Path, "open", locked_header):
                result = writer.write_fact({**snapshot, "spot_poll_seq": 2, "spot_observation_seq": 2})
            self.assertEqual(path.read_bytes(), before, "unreadable header must not replace the original fact")
            self.assertEqual(path.stat().st_ino, identity)
            self.assertEqual(list(Path(tmp).glob("*.schema-mismatch.*")), [])
            self.assertIsNone(result)
            self.assertEqual(writer.failure_count, 1)
            self.assertEqual(writer.spool_pending_count(), 1)
            writer._flush_spool()
            self.assertEqual(writer.spool_pending_count(), 0)
            self.assertEqual(writer.failure_count, 1)
            with path.open(encoding="utf-8-sig", newline="") as handle:
                rows = list(csv.DictReader(handle))
            self.assertEqual([row["spot_observation_key"] for row in rows], ["header-read:1", "header-read:2"])

    def test_writer_archives_existing_fact_when_header_mismatches_current_schema(self) -> None:
        snapshot = {
            "spot_service_instance_id": "svc-current",
            "spot_poll_seq": 10,
            "spot_observation_seq": 10,
            "spot_poll_status": "success",
            "spot_raw_validity": "valid_temperature",
            "spot_raw_value_text": "455.0",
            "spot_last_poll_completed_at": "2026-06-26T00:00:00Z",
        }
        with tempfile.TemporaryDirectory() as tmp:
            output_path = Path(tmp) / "spot_observation_fact.csv"
            old_columns = SPOT_OBSERVATION_FACT_V1_2_1_COLUMNS
            with output_path.open("w", encoding="utf-8-sig", newline="") as handle:
                writer = csv.writer(handle)
                writer.writerow(old_columns)
                writer.writerow(["legacy"] * len(old_columns))

            writer = SpotObservationFactWriter(output_path)
            fact = writer.write_fact(snapshot)

            self.assertIsNotNone(fact)
            archives = list(output_path.parent.glob("spot_observation_fact.*.schema-mismatch.csv"))
            self.assertEqual(len(archives), 1)
            with archives[0].open("r", encoding="utf-8-sig", newline="") as handle:
                archived_rows = list(csv.reader(handle))
            self.assertEqual(archived_rows[0], old_columns)
            self.assertEqual(len(archived_rows[1]), len(old_columns))

            with output_path.open("r", encoding="utf-8-sig", newline="") as handle:
                rows = list(csv.reader(handle))
            self.assertEqual(rows[0], SPOT_OBSERVATION_FACT_COLUMNS)
            self.assertEqual(len(rows), 2)
            self.assertEqual(len(rows[1]), len(SPOT_OBSERVATION_FACT_COLUMNS))
            self.assertIn("svc-current:10", rows[1])

    def test_spool_flush_archives_mismatched_existing_fact_before_writing_pending_rows(self) -> None:
        pending_snapshot = {
            "spot_service_instance_id": "svc-spooled",
            "spot_poll_seq": 11,
            "spot_observation_seq": 11,
            "spot_poll_status": "timeout",
            "spot_raw_validity": "not_received",
            "spot_last_poll_completed_at": "2026-06-26T00:00:00Z",
        }
        success_snapshot = {
            "spot_service_instance_id": "svc-current",
            "spot_poll_seq": 12,
            "spot_observation_seq": 12,
            "spot_poll_status": "success",
            "spot_raw_validity": "valid_temperature",
            "spot_raw_value_text": "456.0",
            "spot_last_poll_completed_at": "2026-06-26T00:00:01Z",
        }
        with tempfile.TemporaryDirectory() as tmp:
            tmp_path = Path(tmp)
            output_path = tmp_path / "spot_observation_fact.csv"
            spool_path = tmp_path / "spot_observation_fact.failed.jsonl"
            old_columns = SPOT_OBSERVATION_FACT_V1_2_1_COLUMNS
            with output_path.open("w", encoding="utf-8-sig", newline="") as handle:
                writer = csv.writer(handle)
                writer.writerow(old_columns)
                writer.writerow(["legacy"] * len(old_columns))
            spool_path.write_text(
                json.dumps(build_spot_observation_fact(pending_snapshot), ensure_ascii=False) + "\n",
                encoding="utf-8",
            )
            original_spool = spool_path.read_bytes()

            writer = SpotObservationFactWriter(output_path, spool_path=spool_path)
            fact = writer.write_fact(success_snapshot)

            self.assertIsNotNone(fact)
            self.assertEqual(spool_path.read_bytes(), original_spool)
            archives = list(output_path.parent.glob("spot_observation_fact.*.schema-mismatch.csv"))
            self.assertEqual(len(archives), 1)
            with output_path.open("r", encoding="utf-8-sig", newline="") as handle:
                rows = list(csv.reader(handle))
            self.assertEqual(rows[0], SPOT_OBSERVATION_FACT_COLUMNS)
            self.assertEqual(len(rows), 3)
            self.assertTrue(all(len(row) == len(SPOT_OBSERVATION_FACT_COLUMNS) for row in rows[1:]))
            self.assertIn("svc-spooled:11", rows[1])
            self.assertIn("svc-current:12", rows[2])

    def test_spool_flush_preserves_legacy_schema_without_rewriting_it_as_current(self) -> None:
        success_snapshot = {
            "spot_service_instance_id": "svc-current",
            "spot_poll_seq": 12,
            "spot_observation_seq": 12,
            "spot_poll_status": "success",
            "spot_raw_validity": "valid_temperature",
            "spot_raw_value_text": "456.0",
            "spot_last_poll_completed_at": "2026-06-26T00:00:01Z",
        }
        legacy_fact = {column: "" for column in SPOT_OBSERVATION_FACT_V1_2_1_COLUMNS}
        legacy_fact.update(
            {
                "spot_observation_fact_schema_version": SPOT_OBSERVATION_FACT_V1_2_1_SCHEMA_VERSION,
                "spot_observation_key": "svc-legacy:11",
            }
        )
        with tempfile.TemporaryDirectory() as tmp:
            tmp_path = Path(tmp)
            output_path = tmp_path / "spot_observation_fact.csv"
            spool_path = tmp_path / "spot_observation_fact.failed.jsonl"
            spool_path.write_text(json.dumps(legacy_fact) + "\n", encoding="utf-8")
            original_spool = spool_path.read_bytes()

            writer = SpotObservationFactWriter(output_path, spool_path=spool_path)
            fact = writer.write_fact(success_snapshot)

            self.assertIsNone(fact)
            self.assertEqual(writer.failure_count, 1)
            self.assertTrue(spool_path.exists())
            archives = list(
                tmp_path.glob("spot_observation_fact.failed.*.schema-mismatch.jsonl")
            )
            self.assertEqual(archives, [])
            self.assertEqual(spool_path.read_bytes(), original_spool)
            segments = list(spool_path.with_name(spool_path.name + ".segments-v1").glob("*.jsonl"))
            self.assertEqual(len(segments), 1)
            self.assertIn("svc-current:12", segments[0].read_text(encoding="utf-8"))
            self.assertFalse(output_path.exists())
            restarted_writer = SpotObservationFactWriter(
                output_path,
                spool_path=spool_path,
            )
            self.assertEqual(restarted_writer.spool_pending_count(), 2)

    def test_spool_pending_count_caches_archives_and_tracks_active_spool(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            tmp_path = Path(tmp)
            output_path = tmp_path / "spot_observation_fact.csv"
            spool_path = tmp_path / "spot_observation_fact.failed.jsonl"
            archive_path = (
                tmp_path
                / "spot_observation_fact.failed.20260731T000000Z.schema-mismatch.jsonl"
            )
            first_fact = self.current_fact_row(1)
            second_fact = self.current_fact_row(2)
            spool_path.write_text(
                json.dumps(first_fact) + "\n",
                encoding="utf-8",
            )
            archive_path.write_text("legacy-one\nlegacy-two\n", encoding="utf-8")
            writer = SpotObservationFactWriter(
                output_path,
                spool_path=spool_path,
            )

            self.assertEqual(writer.spool_pending_count(), 3)
            with patch.object(
                Path,
                "open",
                side_effect=AssertionError("cached health read rescanned spool files"),
            ):
                self.assertEqual(writer.spool_pending_count(), 3)

            writer._spool_fact(second_fact)
            self.assertEqual(writer.spool_pending_count(), 4)
            writer._flush_spool()
            self.assertEqual(writer.spool_pending_count(), 3)
            writer._flush_spool()
            self.assertEqual(writer.spool_pending_count(), 2)

    def test_spool_flush_preserves_invalid_rows_and_fails_closed(self) -> None:
        success_snapshot = {
            "spot_service_instance_id": "svc-current",
            "spot_poll_seq": 12,
            "spot_observation_seq": 12,
            "spot_poll_status": "success",
            "spot_raw_validity": "valid_temperature",
            "spot_raw_value_text": "456.0",
            "spot_last_poll_completed_at": "2026-06-26T00:00:01Z",
        }
        invalid_rows = {
            "malformed-json": '{"spot_observation_key":"truncated"',
            "non-object-json": '["not", "a", "fact"]',
        }
        for label, invalid_row in invalid_rows.items():
            with self.subTest(label=label), tempfile.TemporaryDirectory() as tmp:
                tmp_path = Path(tmp)
                output_path = tmp_path / "spot_observation_fact.csv"
                spool_path = tmp_path / "spot_observation_fact.failed.jsonl"
                spool_path.write_text(f"{invalid_row}\n", encoding="utf-8")

                writer = SpotObservationFactWriter(
                    output_path,
                    spool_path=spool_path,
                )
                fact = writer.write_fact(success_snapshot)

                self.assertIsNone(fact)
                self.assertEqual(writer.failure_count, 1)
                archives = list(
                    tmp_path.glob(
                        "spot_observation_fact.failed.*.schema-mismatch.jsonl"
                    )
                )
                self.assertEqual(archives, [])
                self.assertEqual(spool_path.read_text(encoding="utf-8").strip(), invalid_row)
                self.assertTrue(spool_path.exists())
                segments = list(spool_path.with_name(spool_path.name + ".segments-v1").glob("*.jsonl"))
                self.assertEqual(len(segments), 1)
                self.assertIn(
                    "svc-current:12",
                    segments[0].read_text(encoding="utf-8"),
                )

                restarted_writer = SpotObservationFactWriter(
                    output_path,
                    spool_path=spool_path,
                )
                self.assertEqual(restarted_writer.failure_count, 0)
                self.assertEqual(restarted_writer.spool_pending_count(), 2)

    def test_build_fact_uses_missing_diagnostics_status(self) -> None:
        fact = build_spot_observation_fact(
            {
                "spot_service_instance_id": "svc-1",
                "spot_poll_seq": 1,
                "spot_poll_status": "timeout",
                "spot_raw_validity": "not_received",
                "spot_last_poll_completed_at": "2026-06-26T00:00:00Z",
            }
        )

        self.assertEqual(fact["diagnostics_capture_status"], "missing")
        self.assertEqual(fact["spot_observation_key"], "svc-1:1")

    def test_build_fact_preserves_diagnostics_and_derives_evidence_codes(self) -> None:
        snapshot = {
            "spot_service_instance_id": "svc-1",
            "spot_poll_seq": 2,
            "spot_poll_status": "success",
            "spot_raw_validity": "invalid_sentinel",
            "spot_last_poll_completed_at": "2026-06-26T00:00:00Z",
            "alarmstatus": "LOW SIGNAL",
            "signalpc": "3.2",
            "peak_picker_enabled": True,
            "peak_picker_off_mode": "reset",
            "actuator_scan_state": "scanning",
            "spot_diagnostic_evidence_codes": '["target_absent_verified"]',
            **self.diagnostics_metadata(
                2,
                success_fields=("alarmstatus", "signalpc"),
            ),
        }

        fact = build_spot_observation_fact(snapshot)
        evidence_codes = derive_spot_diagnostic_evidence_codes(snapshot)

        self.assertEqual(fact["diagnostics_capture_status"], "async_partial")
        self.assertEqual(fact["diagnostics_binding_status"], "same_poll")
        self.assertEqual(fact["diagnostics_age_ms"], "10.0")
        self.assertEqual(fact["diagnostics_source"], "async_same_poll")
        self.assertTrue(json.loads(fact["evidence_provenance_json"]))
        self.assertIn("alarm_low_signal", fact["spot_diagnostic_evidence_codes"])
        self.assertEqual(fact["alarmstatus"], "LOW SIGNAL")
        self.assertEqual(fact["signalpc"], "3.2")
        self.assertEqual(fact["peak_picker_off_mode"], "reset")
        self.assertEqual(fact["actuator_scan_state"], "scanning")
        self.assertEqual(
            set(evidence_codes),
            {
                "actuator_scanning",
                "alarm_low_signal",
                "peak_picker_off_mode_reset_configured",
                "signalpc_present_threshold_unknown",
                "target_absent_verified",
            },
        )
        self.assertEqual(
            encode_spot_diagnostic_evidence_codes(snapshot),
            '["actuator_scanning","alarm_low_signal","peak_picker_off_mode_reset_configured","signalpc_present_threshold_unknown","target_absent_verified"]',
        )

    def test_build_fact_preserves_parse_failure_raw_value_without_using_it_as_evidence(self) -> None:
        metadata = self.diagnostics_metadata(
            3,
            success_fields=tuple(
                field for field in SPOT_DIAGNOSTIC_OUTPUT_FIELDS if field != "signalpc"
            ),
        )
        field_status = dict(metadata["diagnostics_field_status"])
        field_status["signalpc"] = "parse_error"
        metadata["diagnostics_field_status"] = field_status
        snapshot = {
            "spot_service_instance_id": "svc-1",
            "spot_poll_seq": 3,
            "spot_poll_status": "success",
            "spot_raw_validity": "valid_temperature",
            "spot_last_poll_completed_at": "2026-06-26T00:00:00Z",
            "diagnostics_raw_values": {"signalpc": "6553.4"},
            "low_signal_alarm_enabled": False,
            "low_signal_threshold_pc": "2.0",
            "low_signal_comparator": "lt",
            "low_signal_comparator_verified": False,
            **metadata,
        }

        fact = build_spot_observation_fact(snapshot)

        self.assertNotIn("signalpc", snapshot)
        self.assertEqual(fact["signalpc"], "6553.4")
        self.assertEqual(
            json.loads(fact["diagnostics_field_status_json"])["signalpc"],
            "parse_error",
        )
        self.assertEqual(fact["spot_diagnostic_evidence_codes"], "")
        self.assertEqual(fact["evidence_provenance_json"], "")
        with tempfile.TemporaryDirectory() as tmp:
            output_path = Path(tmp) / "spot_observation_fact.csv"
            writer = SpotObservationFactWriter(output_path)
            self.assertIsNotNone(writer.write_fact(snapshot))
            self.assertEqual(validate_spot_observation_fact_invariants(output_path), [])

    def test_numeric_alarmstatus_bit_four_derives_alarm_low_signal(self) -> None:
        self.assertEqual(
            derive_spot_diagnostic_evidence_codes({"alarmstatus": "16"}),
            ("alarm_low_signal",),
        )
        self.assertEqual(
            derive_spot_diagnostic_evidence_codes({"alarmstatus": "0x10"}),
            ("alarm_low_signal",),
        )
        self.assertEqual(derive_spot_diagnostic_evidence_codes({"alarmstatus": "0"}), ())

    def test_signalpc_with_configured_lte_threshold_derives_signal_below_threshold_when_alarm_enabled(self) -> None:
        snapshot = {
            "signalpc": "3.2",
            "low_signal_alarm_enabled": True,
            "low_signal_threshold_pc": "5.0",
            "low_signal_comparator": "lte",
            "low_signal_comparator_verified": True,
        }

        self.assertEqual(derive_spot_diagnostic_evidence_codes(snapshot), ("signal_below_threshold",))
        self.assertEqual(encode_spot_diagnostic_evidence_codes(snapshot), '["signal_below_threshold"]')

    def test_signalpc_below_threshold_alarm_disabled_records_non_causal_evidence(self) -> None:
        snapshot = {
            "signalpc": "1.5",
            "low_signal_alarm_enabled": False,
            "low_signal_threshold_pc": "2.0",
            "low_signal_comparator": "lt",
            "low_signal_comparator_verified": True,
        }

        self.assertEqual(
            derive_spot_diagnostic_evidence_codes(snapshot),
            ("signal_below_configured_threshold_alarm_disabled",),
        )

    def test_signalpc_threshold_edge_respects_lt_and_lte_comparators(self) -> None:
        lte_snapshot = {
            "signalpc": "5.0",
            "low_signal_alarm_enabled": True,
            "low_signal_threshold_pc": "5.0",
            "low_signal_comparator": "lte",
            "low_signal_comparator_verified": True,
        }
        lt_snapshot = {
            "signalpc": "5.0",
            "low_signal_alarm_enabled": True,
            "low_signal_threshold_pc": "5.0",
            "low_signal_comparator": "lt",
            "low_signal_comparator_verified": True,
        }

        self.assertEqual(derive_spot_diagnostic_evidence_codes(lte_snapshot), ("signal_below_threshold",))
        self.assertEqual(
            derive_spot_diagnostic_evidence_codes(lt_snapshot),
            ("signal_at_or_above_configured_threshold",),
        )

    def test_signalpc_without_threshold_records_threshold_unknown(self) -> None:
        self.assertEqual(
            derive_spot_diagnostic_evidence_codes({"signalpc": "3.2"}),
            ("signalpc_present_threshold_unknown",),
        )

    def test_signalpc_at_or_above_configured_threshold_records_non_low_evidence(self) -> None:
        snapshot = {
            "signalpc": "6.0",
            "low_signal_alarm_enabled": False,
            "low_signal_threshold_pc": "2.0",
            "low_signal_comparator": "lt",
            "low_signal_comparator_verified": True,
        }

        self.assertEqual(
            derive_spot_diagnostic_evidence_codes(snapshot),
            ("signal_at_or_above_configured_threshold",),
        )

    def test_signalpc_with_unverified_comparator_records_non_causal_evidence(self) -> None:
        snapshot = {
            "signalpc": "1.5",
            "low_signal_alarm_enabled": True,
            "low_signal_threshold_pc": "2.0",
            "low_signal_comparator": "lt",
            "low_signal_comparator_verified": False,
            "spot_diagnostic_evidence_codes": '["signal_below_threshold"]',
        }

        self.assertEqual(
            derive_spot_diagnostic_evidence_codes(snapshot),
            ("signalpc_present_comparator_unverified",),
        )

    def test_invalid_signalpc_value_does_not_set_low(self) -> None:
        cases = [
            {"signalpc": "not-a-number", "low_signal_threshold_pc": "5.0", "low_signal_comparator": "lte"},
            {"signalpc": "nan", "low_signal_threshold_pc": "5.0", "low_signal_comparator": "lte"},
            {"signalpc": "101", "low_signal_threshold_pc": "5.0", "low_signal_comparator": "lte"},
        ]

        for snapshot in cases:
            with self.subTest(snapshot=snapshot):
                self.assertEqual(derive_spot_diagnostic_evidence_codes(snapshot), ())

    def test_valid_signalpc_with_invalid_threshold_records_threshold_unknown(self) -> None:
        self.assertEqual(
            derive_spot_diagnostic_evidence_codes(
                {"signalpc": "3.2", "low_signal_threshold_pc": "nan", "low_signal_comparator": "lte"}
            ),
            ("signalpc_present_threshold_unknown",),
        )

    def test_peak_picker_disabled_does_not_emit_reset_evidence(self) -> None:
        snapshot = {"peak_picker_enabled": False, "peak_picker_off_mode": "reset"}

        self.assertEqual(derive_spot_diagnostic_evidence_codes(snapshot), ())

    def test_spot_observation_fact_validator_accepts_alarmstatus_bit4_with_evidence(self) -> None:
        snapshot = {
            "spot_service_instance_id": "svc-1",
            "spot_poll_seq": 9,
            "spot_observation_seq": 9,
            "spot_poll_status": "success",
            "spot_raw_validity": "invalid_sentinel",
            "spot_last_poll_completed_at": "2026-06-26T00:00:00Z",
            "alarmstatus": "0x10",
            "signalpc": "6.0",
            "low_signal_alarm_enabled": False,
            "low_signal_threshold_pc": "2.0",
            "low_signal_comparator": "lt",
            "low_signal_comparator_verified": False,
            "peak_picker_enabled": False,
            **self.diagnostics_metadata(9),
        }
        with tempfile.TemporaryDirectory() as tmp:
            output_path = Path(tmp) / "spot_observation_fact.csv"
            writer = SpotObservationFactWriter(output_path)
            fact = writer.write_fact(snapshot)

            self.assertIsNotNone(fact)
            assert fact is not None
            self.assertIn("spot_diagnostic_evidence_codes", fact)
            self.assertIn("alarm_low_signal", fact["spot_diagnostic_evidence_codes"])
            self.assertEqual(validate_spot_observation_fact_invariants(output_path), [])

    def test_validator_rejects_numeric_evidence_when_comparator_is_unverified(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            output_path = Path(tmp) / "spot_observation_fact.csv"
            row = self.current_fact_row(
                signalpc="1.5",
                low_signal_alarm_enabled=True,
            )
            row.update(
                {
                    "spot_diagnostic_evidence_codes": '["signal_below_threshold"]',
                }
            )
            with output_path.open("w", encoding="utf-8-sig", newline="") as handle:
                writer = csv.DictWriter(handle, fieldnames=SPOT_OBSERVATION_FACT_COLUMNS)
                writer.writeheader()
                writer.writerow(row)

            failures = validate_spot_observation_fact_invariants(output_path)

        self.assertTrue(any("numeric low-signal evidence is forbidden" in failure for failure in failures))

    def test_spot_observation_fact_validator_rejects_row_length_mismatch(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            output_path = Path(tmp) / "spot_observation_fact.csv"
            with output_path.open("w", encoding="utf-8-sig", newline="") as handle:
                writer = csv.writer(handle)
                writer.writerow(SPOT_OBSERVATION_FACT_COLUMNS)
                writer.writerow([""] * (len(SPOT_OBSERVATION_FACT_COLUMNS) - 1))

            failures = validate_spot_observation_fact_invariants(output_path)

        self.assertTrue(any("columns, expected" in failure for failure in failures))

    def test_spot_observation_fact_validator_rejects_alarmstatus_bit4_without_evidence(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            output_path = Path(tmp) / "spot_observation_fact.csv"
            row = self.current_fact_row(alarmstatus="16")
            row.update(
                {
                    "spot_diagnostic_evidence_codes": "[]",
                }
            )
            with output_path.open("w", encoding="utf-8-sig", newline="") as handle:
                writer = csv.DictWriter(handle, fieldnames=SPOT_OBSERVATION_FACT_COLUMNS)
                writer.writeheader()
                writer.writerow(row)

            failures = validate_spot_observation_fact_invariants(output_path)

        self.assertTrue(any("alarmstatus bit4 requires alarm_low_signal" in failure for failure in failures))

    def test_historical_v1_2_1_fact_schema_remains_valid(self) -> None:
        row = {column: "" for column in SPOT_OBSERVATION_FACT_V1_2_1_COLUMNS}
        row.update(
            {
                "spot_observation_fact_schema_version": SPOT_OBSERVATION_FACT_V1_2_1_SCHEMA_VERSION,
                "spot_poll_seq": "9",
                "diagnostics_capture_status": "async_enriched",
                "diagnostics_age_ms": "10.0",
                "spot_diagnostic_evidence_codes": "[]",
                "low_signal_alarm_enabled": "false",
                "low_signal_comparator_verified": "false",
                "peak_picker_enabled": "false",
            }
        )
        with tempfile.TemporaryDirectory() as tmp:
            output_path = Path(tmp) / "spot_observation_fact-v1.2.1.csv"
            with output_path.open("w", encoding="utf-8-sig", newline="") as handle:
                writer = csv.DictWriter(
                    handle,
                    fieldnames=SPOT_OBSERVATION_FACT_V1_2_1_COLUMNS,
                )
                writer.writeheader()
                writer.writerow(row)

            failures = validate_spot_observation_fact_invariants(output_path)

        self.assertEqual(failures, [])


if __name__ == "__main__":
    unittest.main()
