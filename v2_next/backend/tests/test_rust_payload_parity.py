"""Compare installed native kernels through the actual payload entry points."""

import csv
import importlib
import io
import json
import os
from pathlib import Path
import subprocess
import sys
import unittest
from unittest.mock import patch

from backend.FacilityData import persistence_payload as python_payload
from backend.tests import test_image_snapshot_encoding as python_vectors


class RustPayloadParityTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.engine = os.environ.get("SFL_PAYLOAD_ENGINE", "python")
        if cls.engine == "rust":
            try:
                cls.native = importlib.import_module("sfl_payload_native")
            except ImportError as error:
                raise RuntimeError("Forced Rust requires the sfl_payload_native extension") from error
        elif cls.engine == "python":
            cls.native = None
        else:
            raise ValueError(f"Unknown test engine: {cls.engine!r}")

    def test_unicode_profile(self):
        reference = python_payload._unicode_string_profile
        chosen = self.native.unicode_string_profile if self.native else reference
        cases = (
            ("", (0, 1, False, 0)),
            ('a"\n\\\x00', (5, 1, False, 0)),
            ("\x7e\x7f\x80\xff", (6, 1, False, 15)),
            ("\u0100\u07ff\u0800\ud7ff\ue000\uffff", (16, 2, False, 30)),
            ("\ud800x\udfff", (7, 2, True, 10)),
            ("\ud800\udc00\U00010000\U0010ffff", (14, 4, True, 32)),
            ("é가😀" * 8193, (9 * 8193, 4, False, 21 * 8193)),
        )
        for value, expected in cases:
            with self.subTest(characters=len(value), prefix=ascii(value[:6])):
                self.assertEqual(reference(value), expected)
                self.assertEqual(chosen(value), expected)

    def test_json_preflight_matches_frozen_vectors(self):
        baseline = python_vectors.StringPreflightScanTests
        frozen = baseline.test_preflight_matches_frozen_lean_unicode_and_range_vectors
        exact_quota = baseline.test_json_sizes_and_exact_quota_match_standard_encoder
        surrogate_order = baseline.test_unicode_budget_rejection_precedes_surrogate_error
        if self.native is None:
            frozen(self)
            return
        self.assertIs(python_payload._native_payload, self.native)
        with (
            patch.object(self.native, "unicode_string_profile",
                         wraps=self.native.unicode_string_profile) as profile,
            patch.object(self.native, "json_string_escape_extra",
                         wraps=self.native.json_string_escape_extra) as escapes,
            patch.object(self.native, "string_storage_width",
                         wraps=self.native.string_storage_width) as width,
        ):
            frozen(self)
            exact_quota(self)
            surrogate_order(self)
            for length in (65535, 65536, 65537):
                value = "x" * (length - 5) + '가😀"\\\v'
                for ensure_ascii in (False, True):
                    expected = json.dumps(value, ensure_ascii=ensure_ascii)
                    byte_count = len(expected.encode("utf-8"))
                    expected_width = 1 if ensure_ascii else 4
                    quota = byte_count + len(expected) * expected_width
                    with self.subTest(length=length, ascii=ensure_ascii):
                        for limit in (quota, quota + 1):
                            self.assertEqual(
                                python_payload.prepare_json_payload(value, limit, ensure_ascii=ensure_ascii),
                                (value, byte_count, len(expected), expected_width),
                            )
                        with self.assertRaises(python_payload.PayloadBudgetExceeded):
                            python_payload.prepare_json_payload(value, quota - 1, ensure_ascii=ensure_ascii)
        for native in (profile, escapes, width):
            self.assertGreater(native.call_count, 0)

    def test_process_default_and_missing_forced_extension(self):
        code = """
import sys
sys.path.append(sys.argv[1])
sys.modules["sfl_payload_native"] = None
from backend.FacilityData import persistence_payload
assert persistence_payload._native_payload is None
"""
        command = [sys.executable, "-I", "-B", "-c", code, str(Path(__file__).resolve().parents[2])]
        env = os.environ.copy()
        env.pop("SFL_PAYLOAD_ENGINE", None)
        default = subprocess.run(command, env=env, capture_output=True, text=True)
        self.assertEqual(default.returncode, 0, default.stderr)
        env["SFL_PAYLOAD_ENGINE"] = "rust"
        forced = subprocess.run(command, env=env, capture_output=True, text=True)
        self.assertNotEqual(forced.returncode, 0)
        self.assertIn("SFL_PAYLOAD_ENGINE=rust requires a loadable sfl_payload_native extension",
                      forced.stderr)

    def test_production_dispatch_preserves_shared_leaves_and_string_subclasses(self):
        if self.native is None:
            self.skipTest("Applies to the production Rust dispatch")
        leaf = 'é😀"\\'
        tree = {"one": [leaf], "two": leaf}
        with patch.object(python_payload, "_native_payload", None):
            expected = python_payload.prepare_json_payload(tree, 1024)
        value = python_vectors.StringPreflightScanTests.Counted("é가😀")
        with patch.object(self.native, "unicode_string_profile",
                          wraps=self.native.unicode_string_profile) as profile:
            actual = python_payload.prepare_json_payload(tree, 1024)
            self.assertEqual(actual, expected)
            self.assertIs(actual[0]["one"][0], leaf)
            self.assertIs(actual[0]["two"], leaf)
            self.assertEqual(profile.call_count, 2)
            profile.reset_mock()
            self.assertIs(python_payload.prepare_json_payload(value, 1024)[0], value)
            self.assertEqual(python_payload.decoded_string_bytes(value), 12)
            profile.assert_not_called()
            self.assertTrue(value.spans)

    def test_production_budget_and_native_errors_keep_original_order(self):
        if self.native is None:
            self.skipTest("Applies to the production Rust dispatch")
        invalid = "\uD800" + "x" * 65535 + "😀"
        with patch.object(self.native, "unicode_string_profile",
                          wraps=self.native.unicode_string_profile) as profile:
            for limit in (10, 5 * (len(invalid) + 2) - 1):
                with self.assertRaises(python_payload.PayloadBudgetExceeded):
                    python_payload.prepare_json_payload(invalid, limit)
            profile.assert_not_called()
            with self.assertRaises(ValueError) as error:
                python_payload.prepare_json_payload(invalid, 5 * (len(invalid) + 2))
            self.assertIs(type(error.exception), ValueError)
            profile.assert_called_once_with(invalid)
        injected = OverflowError("native size error")
        with (
            patch.object(self.native, "unicode_string_profile", side_effect=injected),
            patch.object(python_payload, "_unicode_string_profile") as fallback,
            self.assertRaises(OverflowError) as error,
        ):
            python_payload.prepare_json_payload("é", 1024)
        self.assertIs(error.exception, injected)
        fallback.assert_not_called()

    def test_native_string_width_and_escapes(self):
        if self.native is None:
            self.skipTest("Applies to the native scan")
        for length in (65535, 65536, 65537):
            for suffix in ("\x7f", "é\x00", "가\uD800", '😀\b\t\n\v\r\f"\\'):
                value = "x" * (length - len(suffix)) + suffix
                with self.subTest(length=length, suffix=ascii(suffix)):
                    self.assertEqual(self.native.string_storage_width(value),
                                     python_payload._string_storage_width(value))
                    self.assertEqual(self.native.json_string_escape_extra(value),
                                     python_payload._json_string_escape_extra(value))

    def test_native_ascii_escapes_match_python_for_short_strings(self):
        if self.native is None:
            self.skipTest("Applies to the native ASCII scan")
        ascii_values = tuple(map(chr, range(128)))
        for value in ("", *ascii_values, "".join(ascii_values), 'a\x00"\\\tb'):
            with self.subTest(value=ascii(value)):
                self.assertEqual(self.native.json_string_escape_extra(value),
                                 python_payload._json_string_escape_extra(value))

    def test_csv_record_sizes_and_writer_contract(self):
        reference = python_payload.csv_record_sizes
        chosen = self.native.csv_record_sizes if self.native else reference
        records = (
            (), ("",), ("", ""), ("x",), ('str""ing',), ("comma,", "\r", "\n"),
            ("가😀", "é", "\x00"), ('ab\n"' * 8193, "é😀"),
        )
        for record in records:
            with self.subTest(fields=len(record), characters=sum(map(len, record))):
                with patch.object(python_payload, "_native_payload", None):
                    expected = reference(record)
                self.assertEqual(chosen(record), expected)
                self.assertEqual(chosen(list(record)), expected)
                output = io.StringIO(newline="")
                csv.writer(output, dialect="excel").writerow(record)
                rendered = output.getvalue()
                if record == ("",):
                    self.assertEqual(expected, (2, 2, 1))
                    self.assertEqual(rendered, '""\r\n')
                else:
                    self.assertEqual(expected[:2], (len(rendered), len(rendered.encode("utf-8"))))
        for sizes in (reference, chosen):
            with self.assertRaisesRegex(ValueError, "^Unpaired surrogate in fact CSV output$"):
                sizes(("ok", "\ud800"))

    def test_production_csv_accepts_only_existing_exact_fields(self):
        if self.native is None:
            self.skipTest("Applies to the production Rust dispatch")

        class SinglePass:
            calls = 0

            def __iter__(self):
                self.calls += 1
                if self.calls != 1:
                    raise AssertionError("Single-pass CSV input consumed twice")
                yield from ("plain", "é,\r\n")

        class CustomList(list):
            calls = 0

            def __iter__(self):
                self.calls += 1
                yield from super().__iter__()

        scan = self.native.csv_record_sizes_if_exact
        with patch.object(self.native, "csv_record_sizes_if_exact", wraps=scan) as used:
            for length in (32767, 32768, 32769):
                fields = ("x" * (length - 2) + "가😀", ',\n"')
                with patch.object(python_payload, "_native_payload", None):
                    expected = python_payload.csv_record_sizes(fields)
                for shape in (tuple, list):
                    row = shape(fields)
                    with self.subTest(length=length, shape=shape.__name__):
                        self.assertEqual(python_payload.csv_record_sizes(row), expected)
                        self.assertIs(used.call_args.args[0], row)
            used.reset_mock()
            row = SinglePass()
            self.assertEqual(python_payload.csv_record_sizes(row), scan(("plain", "é,\r\n")))
            self.assertEqual(row.calls, 1)
            custom = CustomList(["é"])
            self.assertEqual(python_payload.csv_record_sizes(custom), scan(("é",)))
            self.assertEqual(custom.calls, 1)
            used.assert_not_called()

            custom_string = python_vectors.StringPreflightScanTests.Counted("é😀")
            mixed = [custom_string, "x"]
            self.assertIsNone(scan(mixed))
            self.assertEqual(custom_string.spans, [])
            self.assertEqual(python_payload.csv_record_sizes(mixed), scan(("é😀", "x")))
            used.assert_called_once_with(mixed)
            self.assertTrue(custom_string.spans)
        with self.assertRaisesRegex(ValueError, "^Unpaired surrogate in fact CSV output$") as error:
            python_payload.csv_record_sizes(("\uD800",))
        self.assertIs(type(error.exception), ValueError)

    def test_native_inputs_are_exact_existing_python_values(self):
        if self.native is None:
            self.skipTest("Applies to the native boundary")

        class TextSubclass(str):
            pass

        class ListSubclass(list):
            pass

        with self.assertRaisesRegex(TypeError, "exact str"):
            self.native.unicode_string_profile(TextSubclass("a"))
        with self.assertRaisesRegex(TypeError, "exact str"):
            self.native.csv_record_sizes((TextSubclass("a"),))
        for value in (ListSubclass(["a"]), iter(["a"]), "a"):
            with self.subTest(input_type=type(value).__name__), self.assertRaisesRegex(
                TypeError, "exact list or tuple"
            ):
                self.native.csv_record_sizes(value)
