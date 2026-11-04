import csv
import io
import json
import random
import unittest
from pathlib import Path
from unittest.mock import patch

from backend.FacilityData.persistence_payload import (
    encode_image_snapshot_payload,
    csv_record_sizes,
    decoded_string_bytes,
    detach_json_source,
    image_snapshot_encoding_workspace,
    PayloadBudgetExceeded,
    prepare_json_payload,
)


class ImageSnapshotEncodingTests(unittest.TestCase):
    def test_canonical_bytes_match_for_full_values_and_chunk_boundaries(self):
        atoms = [None, True, False, 0, -7, 1.25, -0.0, 1e100, '', 'a"\\\n', '한😀é\x00']
        rng = random.Random(747)

        def tree(depth):
            if not depth or rng.randrange(3) == 0:
                return rng.choice(atoms)
            if rng.randrange(2):
                return [tree(depth - 1) for _ in range(rng.randrange(5))]
            return {str(i): tree(depth - 1) for i in range(rng.randrange(5))}

        shared = ['same', {'nested': '한😀'}]
        values = atoms + [tree(4) for _ in range(200)]
        values += [{None: 'null key'}, {True: 1, False: 2}, {-2.5: 1, 1: 2}, [shared, shared], (1, 'two')]
        for count in (4095, 4096, 4097, 16383, 16384, 16385, 32769):
            for char in ('x', 'é', '한', '😀', '"', '\\', '\x00'):
                values.append({'key': char * count})
                values.append({char * count: 'value'})
        for index, value in enumerate(values):
            with self.subTest(case=index):
                expected = json.dumps(value, sort_keys=True, separators=(',', ':'),
                                      ensure_ascii=False, allow_nan=False).encode('utf-8')
                prepared, _, _, _ = prepare_json_payload(value, 128 * 1024 * 1024, text_copies=2)
                actual = encode_image_snapshot_payload(prepared)
                self.assertIsInstance(actual, bytes)
                self.assertEqual(actual, expected)
                self.assertEqual(json.loads(actual), json.loads(expected))
                self.assertEqual(json.dumps(value, sort_keys=True, separators=(',', ':'),
                                            ensure_ascii=False, allow_nan=False).encode('utf-8'), expected)

    def test_invalid_inputs_preserve_json_failure_classes(self):
        cyclic = []
        cyclic.append(cyclic)
        for value in (b'bytes', {1, 2}, object(), float('nan'), float('inf'), '\ud800',
                      {('invalid',): 1}, {'mixed': 1, None: 2}, cyclic):
            with self.subTest(kind=type(value).__name__):
                try:
                    json.dumps(value, sort_keys=True, separators=(',', ':'),
                               ensure_ascii=False, allow_nan=False).encode('utf-8')
                except (TypeError, ValueError) as expected:
                    with self.assertRaises(type(expected)):
                        encode_image_snapshot_payload(value)
                else:
                    self.fail('invalid fixture unexpectedly encoded')

    def test_workspace_rejects_invalid_dimensions(self):
        for dimensions in ((-1, 1, 1), (1, -1, 1), (1, 1, 0)):
            with self.subTest(dimensions=dimensions), self.assertRaises(ValueError):
                image_snapshot_encoding_workspace(*dimensions)

    def test_workspace_matches_lean_arbitrary_precision_vectors(self):
        # ImageSnapshotEncodingBudget's evaluated vectors; arithmetic only,
        # including dimensions larger than an actual128MiB admission can accept.
        vectors = [
            (4097,4095,1,28669), (4098,4096,1,28676), (4099,4097,1,28681),
            (4097,4095,2,49144), (4098,4096,2,49156), (4099,4097,2,49164),
            (4097,4095,4,90094), (4098,4096,4,90116), (4099,4097,4,90130),
            (24572,4095,1,69619), (24578,4096,1,69636), (24584,4097,1,69645),
            (0,0,1,0), (1,0,1,2), (0,1,1,5), (2,2,1,14), (17,7,2,104), (31,7,4,202),
            (16385,16383,1,90111), (16386,16384,1,90116), (16387,16385,1,90121),
            (16385,16383,2,147452), (16386,16384,2,147460), (16387,16385,2,147468),
            (16385,16383,4,262134), (16386,16384,4,262148), (16387,16385,4,262162),
            (98300,16383,1,196600), (98306,16384,1,196612), (98312,16385,1,196624),
            (294914,49152,1,589828), (0,1048576,4,8388608), (1048579,1048576,4,8388608),
            (52428802,52428802,1,104939530), (52428802,52428802,4,419430416),
            (4294967296,4294967296,4,34359738368),
            (18446744073709551617,18446744073709551617,4,147573952589676412936),
        ]
        self.assertEqual(len(vectors), 37)
        for byte_bound, characters, width, expected in vectors:
            with self.subTest(dimensions=(byte_bound, characters, width)):
                self.assertEqual(image_snapshot_encoding_workspace(byte_bound, characters, width), expected)


class StringPreflightScanTests(unittest.TestCase):
    def test_width_budget_refuses_before_full_unicode_profile(self):
        from backend.FacilityData import persistence_payload as payload_module

        for value, factor in (("😀" + "x" * 65536, 4),
                              ("한" + "x" * 65536, 2),
                              ("\ud800" + "x" * 65536 + "😀", 4)):
            with self.subTest(factor=factor, length=len(value)), patch.object(
                    payload_module, "_unicode_string_profile",
                    side_effect=AssertionError("full profile preceded a sufficient width refusal")):
                with self.assertRaises(PayloadBudgetExceeded):
                    prepare_json_payload(value, factor * (len(value) + 2))

    def test_unicode_profile_and_rejection_order_match_frozen_lean_vectors(self):
        from backend.FacilityData import persistence_payload as payload_module

        fixture = json.loads(Path(__file__).with_name("unicode_run_profile_vectors.json").read_text(encoding="utf-8"))
        self.assertEqual(fixture["model"], "UnicodeRunProfile")
        self.assertEqual((len(fixture["vectors"]), len(fixture["recipes"])), (216, 21))
        for index, case in enumerate(fixture["vectors"]):
            value = "".join(map(chr, case["codepoints"]))
            with self.subTest(vector=index):
                self.assertEqual(list(payload_module._unicode_string_profile(value)), case["profile"])
                self.assertEqual(decoded_string_bytes(value), len(value) * case["profile"][1])
                try:
                    prepared, size, characters, width = prepare_json_payload(
                        value, case["quota"], text_copies=case["copies"], ensure_ascii=case["asciiFlag"])
                except PayloadBudgetExceeded:
                    status = "BUDGET"
                except ValueError as error:
                    self.assertIs(type(error), ValueError)
                    status = "INVALID"
                else:
                    status = "OK"
                    self.assertIs(prepared, value)
                    self.assertEqual([size, characters, width], case["dimensions"])
                self.assertEqual(status, case["status"])
        for index, case in enumerate(fixture["recipes"]):
            value = chr(case["codepoint"]) * case["count"]
            with self.subTest(recipe=index):
                self.assertEqual(list(payload_module._unicode_string_profile(value)), case["profile"])
                self.assertEqual(decoded_string_bytes(value), len(value) * case["profile"][1])

    def test_unicode_regex_scans_are_bounded_and_never_copy_matched_content(self):
        from contextlib import ExitStack
        from backend.FacilityData import persistence_payload as payload_module

        value = self.Counted("x" * 65535 + "é한😀\x7f" + "x" * 65536)
        ranges = []

        class OffsetsOnly:
            def __init__(self, match):
                self.match = match

            def start(self):
                return self.match.start()

            def end(self):
                return self.match.end()

            def group(self, *args):
                raise AssertionError("preflight copied matched source content")

            __getitem__ = group

        class BoundedPattern:
            def __init__(self, pattern):
                self.pattern = pattern

            def check(self, source, start, end):
                self_case.assertIs(source, value)
                self_case.assertIsNotNone(end, "native search omitted its bounded end")
                self_case.assertLessEqual(end - start, 65536)
                ranges.append((start, end))

            def finditer(self, source, start=0, end=None):
                self.check(source, start, end)
                for match in self.pattern.finditer(source, start, end):
                    yield OffsetsOnly(match)

            def search(self, source, start=0, end=None):
                self.check(source, start, end)
                match = self.pattern.search(source, start, end)
                return None if match is None else OffsetsOnly(match)

        self_case = self
        expected = json.dumps(value, ensure_ascii=False).encode("utf-8")
        with ExitStack() as stack:
            stack.enter_context(patch.object(payload_module, "_UNICODE_RUN_PATTERNS", tuple(
                BoundedPattern(pattern) for pattern in payload_module._UNICODE_RUN_PATTERNS)))
            for name in ("_WIDE_TEXT", "_NONBMP_TEXT"):
                stack.enter_context(patch.object(payload_module, name, BoundedPattern(getattr(payload_module, name))))
            prepared, size, _, width = prepare_json_payload(value, 16 * 1024**2)
            self.assertIs(prepared, value)
            self.assertEqual((size, width), (len(expected), 4))
            self.assertEqual(decoded_string_bytes(value), len(value) * 4)
            self.assertEqual(csv_record_sizes([value]), (len(value) + 2, len(value.encode("utf-8")) + 2, 4))
        self.assertTrue(ranges)
        self.assertEqual({end for start, end in ranges}, {65536, 131072, len(value)})
        self.assertTrue(value.spans)
        self.assertLessEqual(max(value.spans), 65536)

    def test_unicode_paths_do_not_run_python_codepoint_folds(self):
        from backend.FacilityData import persistence_payload as payload_module

        value = "é" * 65535 + "한😀\x7f"
        text = json.dumps(value, ensure_ascii=False)
        expected_bytes = len(text.encode("utf-8"))
        for kind in ("json", "ascii_json", "csv", "decoded"):
            with self.subTest(kind=kind), patch.object(
                    payload_module, "ord", side_effect=AssertionError("per-codepoint Python fold"), create=True):
                if kind == "json":
                    prepared, size, characters, width = prepare_json_payload(value, 16 * 1024**2, text_copies=2)
                    self.assertIs(prepared, value)
                    self.assertEqual((size, characters, width), (expected_bytes, len(text), 4))
                elif kind == "ascii_json":
                    ascii_text = json.dumps(value, ensure_ascii=True)
                    _, size, characters, width = prepare_json_payload(value, 16 * 1024**2, ensure_ascii=True)
                    self.assertEqual((size, characters, width), (len(ascii_text), len(ascii_text), 1))
                elif kind == "csv":
                    output = io.StringIO(newline="")
                    csv.writer(output).writerow([value])
                    record = output.getvalue()
                    self.assertEqual(csv_record_sizes([value]), (len(record), len(record.encode("utf-8")), 4))
                else:
                    self.assertEqual(decoded_string_bytes(value), len(value) * 4)

    class Counted(str):
        def __new__(cls, value):
            result = super().__new__(cls, value)
            result.spans = []
            return result

        def count(self, sub, start=0, end=None):
            self.spans.append((len(self) if end is None else end) - start)
            return super().count(sub, start, len(self) if end is None else end)

        def find(self, sub, start=0, end=None):
            self.spans.append((len(self) if end is None else end) - start)
            return super().find(sub, start, len(self) if end is None else end)

        def __contains__(self, item):
            self.spans.append(len(self))
            return super().__contains__(item)

        def __getitem__(self, index):
            if isinstance(index, slice):
                raise AssertionError('preflight allocated a source slice before reservation')
            return super().__getitem__(index)

    def test_preflight_count_and_find_use_bounded_source_ranges(self):
        for kind in ('json', 'csv'):
            value = self.Counted('x' * (2 * 1024 * 1024))
            with self.subTest(kind=kind):
                if kind == 'json':
                    prepared, size, characters, width = prepare_json_payload(value, 12 * 1024 * 1024, text_copies=2)
                    self.assertIs(prepared, value)
                    self.assertEqual((size, characters, width), (len(value) + 2, len(value) + 2, 1))
                else:
                    self.assertEqual(csv_record_sizes(['', value]), (len(value) + 3, len(value) + 3, 1))
                self.assertTrue(value.spans)
                self.assertLessEqual(max(value.spans), 65536, 'preflight performed one whole-string C scan')

    def test_width_paths_do_not_use_whole_string_max(self):
        value = '가' * 70000 + '😀'
        original = max

        def bounded_max(*args, **kwargs):
            if len(args) == 1 and isinstance(args[0], str) and len(args[0]) > 65536:
                raise AssertionError('whole-string max monopolizes the worker')
            return original(*args, **kwargs)

        for kind in ('json', 'csv', 'decoded'):
            with self.subTest(kind=kind), patch('builtins.max', bounded_max):
                if kind == 'json':
                    _, size, characters, width = prepare_json_payload(value, 8 * 1024 * 1024, text_copies=2)
                    self.assertEqual((size, characters, width), (len(value.encode('utf-8')) + 2, len(value) + 2, 4))
                elif kind == 'csv':
                    self.assertEqual(csv_record_sizes([value, '']), (len(value) + 3, len(value.encode('utf-8')) + 3, 4))
                else:
                    self.assertEqual(decoded_string_bytes({'a': value, 'b': value}), len(value) * 4 + 2)

    def test_json_sizes_and_exact_quota_match_standard_encoder(self):
        codes = [0,1,8,9,10,12,13,31,32,34,92,127,128,255,256,2047,2048,0xD7FF,0xE000,0xFFFF,0x10000,0x10FFFF]
        samples = ['', ''.join(map(chr, codes)), ''.join(map(chr, reversed(codes)))]
        samples += [chr(code) * 3 for code in codes]
        samples += ['x' * count + '가😀' for count in (65535, 65536, 65537)]
        for value in samples:
            for ascii_only in (False, True):
                text = json.dumps(value, ensure_ascii=ascii_only, allow_nan=False)
                encoded = text.encode('utf-8')
                highest = max(map(ord, value), default=0)
                width = 1 if ascii_only or highest <= 0xFF else 2 if highest <= 0xFFFF else 4
                for copies in (1, 2):
                    quota = len(encoded) + copies * len(text) * width
                    with self.subTest(length=len(value), ascii=ascii_only, copies=copies):
                        prepared, size, characters, actual_width = prepare_json_payload(
                            value, quota, text_copies=copies, ensure_ascii=ascii_only)
                        self.assertIs(prepared, value)
                        self.assertEqual((size, characters, actual_width), (len(encoded), len(text), width))
                        with self.assertRaises(PayloadBudgetExceeded):
                            prepare_json_payload(value, quota - 1, text_copies=copies, ensure_ascii=ascii_only)

    def test_unicode_budget_rejection_precedes_surrogate_error(self):
        for value in ('\ud800' + 'x' * 70000 + '😀', '😀' + 'x' * 70000 + '\ud800'):
            for copies in (1, 2):
                lower = (len(value) + 2) * (1 + copies * 4)
                with self.subTest(surrogate_first=value[0] == '\ud800', copies=copies):
                    with self.assertRaises(PayloadBudgetExceeded):
                        prepare_json_payload(value, lower - 1, text_copies=copies)
                    with self.assertRaises(ValueError) as error:
                        prepare_json_payload(value, lower, text_copies=copies)
                    self.assertIs(type(error.exception), ValueError)

    def test_ascii_lower_bound_rejects_before_any_scan(self):
        value = self.Counted('x' * (2 * 1024 * 1024))
        with self.assertRaises(PayloadBudgetExceeded):
            prepare_json_payload(value, 1024, text_copies=2)
        self.assertEqual(value.spans, [])

    def test_fixed_schema_csv_sizes_match_writer(self):
        samples = ['', ',', '"', '\r\n', '\\', 'é', '가😀', 'a' * 65536 + '"']
        for value in samples:
            fields = ['', value, 'end']
            output = io.StringIO(newline='')
            csv.writer(output).writerow(fields)
            text = output.getvalue()
            highest = max(map(ord, text), default=0)
            width = 1 if highest <= 0xFF else 2 if highest <= 0xFFFF else 4
            with self.subTest(value_length=len(value)):
                self.assertEqual(csv_record_sizes(fields), (len(text), len(text.encode('utf-8')), width))

    def test_preflight_matches_frozen_lean_unicode_and_range_vectors(self):
        fixture = json.loads(Path(__file__).with_name('string_scan_vectors.json').read_text(encoding='utf-8'))
        vectors = fixture['string_scan_vectors']
        self.assertEqual(fixture['model'], 'BoundedStringScan')
        self.assertEqual(len(vectors), 260)
        self.assertEqual({case['expected']['status'] for case in vectors}, {'OK', 'BUDGET', 'INVALID'})
        for index, case in enumerate(vectors):
            if 'segments' in case:
                value = ''.join(chr(code) * count for code, count in case['segments'])
            else:
                value = ''.join(map(chr, case['codepoints']))
            with self.subTest(vector=index):
                try:
                    prepared, size, characters, width = prepare_json_payload(
                        value, case['quota'], text_copies=case['copies'], ensure_ascii=case['asciiFlag'])
                except PayloadBudgetExceeded:
                    actual = dict(status='BUDGET', size=None, chars=None, width=None)
                except ValueError as error:
                    self.assertIs(type(error), ValueError)
                    actual = dict(status='INVALID', size=None, chars=None, width=None)
                else:
                    self.assertIs(prepared, value)
                    actual = dict(status='OK', size=size, chars=characters, width=width)
                    if not case['asciiFlag']:
                        self.assertEqual(decoded_string_bytes(value), len(value) * width)
                self.assertEqual(actual, case['expected'])

    def test_source_detachment_preserves_nested_values_and_shared_string_leaves(self):
        shared = 'é가😀' * 70000
        value = {'nested': [shared, {'key': shared}], None: (True, 7, 1.25)}
        expected = json.dumps(value, ensure_ascii=False, allow_nan=False)
        frozen, minimum = detach_json_source(value, 16 * 1024**2)
        self.assertIs(frozen['nested'][0], shared)
        self.assertIs(frozen['nested'][1]['key'], shared)
        value['nested'][1]['key'] = 'changed'
        value['nested'].append('later')
        self.assertEqual(json.dumps(frozen, ensure_ascii=False, allow_nan=False), expected)
        self.assertLessEqual(minimum, len(expected))

    def test_source_character_bound_keeps_original_workspace_singletons(self):
        samples = ['', 'quote"\n\\', 'é가😀', '\x00\b\t', None, True, 17, -1.25,
                   [1, 'plain', {'nested': 'é가😀'}], {None: [False, 'value'], 1.25: 'x', 'key': ()}]
        for index, value in enumerate(samples):
            with self.subTest(case=index):
                text = json.dumps(value, ensure_ascii=False, allow_nan=False)
                _, size, characters, width = prepare_json_payload(value, 16 * 1024**2)
                workspace = max(2 * characters * width, size + characters * width)
                frozen, minimum = detach_json_source(value, workspace)
                self.assertLessEqual(2 * minimum, workspace)
                self.assertEqual(json.dumps(frozen, ensure_ascii=False, allow_nan=False), text)
        value = {'key': [1, 'plain']}
        exact = 2 * len(json.dumps(value))
        _, minimum = detach_json_source(value, exact)
        self.assertEqual(2 * minimum, exact)
        with self.assertRaises(PayloadBudgetExceeded):
            detach_json_source(value, exact - 1)

    def test_source_binding_does_not_scan_or_slice_large_strings(self):
        value = self.Counted('é' * (2 * 1024**2))
        frozen, minimum = detach_json_source({'key': value}, 16 * 1024**2)
        self.assertIs(frozen['key'], value)
        self.assertEqual(minimum, len(value) + len('{"key": ""}'))
        self.assertEqual(value.spans, [])
        cyclic = []
        cyclic.append(cyclic)
        for invalid in (cyclic, {('invalid',): 1}, b'bytes', float('nan')):
            with self.subTest(kind=type(invalid).__name__), self.assertRaises((TypeError, ValueError)):
                detach_json_source(invalid, 16 * 1024**2)

    def test_source_fold_matches_frozen_lean_vectors_and_standard_json(self):
        fixture = json.loads(Path(__file__).with_name('fact_admission_source_vectors.json').read_text(encoding='utf-8'))
        self.assertEqual(fixture['model'], 'FactAdmissionSourceBound')
        self.assertEqual(len(fixture['source_vectors']), 215)

        def expand(node, tuples):
            tag, *args = node
            if tag == 's':
                return ''.join(chr(code) * count for code, count in args[0])
            if tag == 'v':
                scalar = json.loads(args[0])
                self.assertEqual(json.dumps(scalar, allow_nan=False), args[0])
                return scalar
            if tag == 'n':
                return () if tuples else []
            if tag == 'c':
                values = [expand(args[0], tuples), *expand(args[1], tuples)]
                return tuple(values) if tuples else values
            if tag == 'e':
                return {}
            self.assertEqual(tag, 'f')
            return {expand(args[0], tuples): expand(args[1], tuples), **expand(args[2], tuples)}

        for case in fixture['source_vectors']:
            with self.subTest(vector=case['index']):
                source = expand(case['source'], case['tuple_arrays'])
                if case['detach_rejected']:
                    with self.assertRaises(PayloadBudgetExceeded):
                        detach_json_source(source, case['limit'])
                else:
                    frozen, minimum = detach_json_source(source, case['limit'])
                    self.assertEqual(minimum, case['minimum'])
                    self.assertEqual(json.dumps(frozen, ensure_ascii=False, allow_nan=False),
                                     json.dumps(source, ensure_ascii=False, allow_nan=False))

                try:
                    prepare_json_payload(source, case['limit'])
                except PayloadBudgetExceeded:
                    actual = 'limit'
                except ValueError as error:
                    self.assertIs(type(error), ValueError)
                    actual = 'invalid'
                else:
                    actual = 'ok'
                self.assertEqual(actual, case['prepare_expected'])
                if actual == 'invalid':
                    continue
                # Independently compare every valid vector's full dimensions,
                # including those refused by its smaller boundary quota.
                text = json.dumps(source, ensure_ascii=False, allow_nan=False)
                encoded = text.encode('utf-8')
                _, size, characters, width = prepare_json_payload(source, case['old_workspace'])
                highest = max(map(ord, text), default=0)
                expected_width = 1 if highest <= 255 else 2 if highest <= 65535 else 4
                self.assertEqual((size, characters, width),
                                 (case['json_bytes'], case['json_characters'], case['json_width']))
                self.assertEqual((size, characters, width), (len(encoded), len(text), expected_width))
                self.assertEqual(size + characters * width, case['old_workspace'])
                self.assertEqual(max(2 * characters * width, size + characters * width), case['current_workspace'])
