from __future__ import annotations

from pathlib import Path
from contextlib import ExitStack, contextmanager, nullcontext
import configparser
import gc
import hashlib
import inspect
import json
import re
import sys
from types import SimpleNamespace
import tempfile
import unittest
import weakref
from unittest.mock import patch

from backend.FacilityData.persistence_payload import (
    PayloadBudgetExceeded, decoded_string_bytes, prepare_json_payload,
)
from backend.FacilityData import spot_config_provenance as provenance
from backend.FacilityData.spot_config_provenance import (
    build_spot_configuration_snapshot,
    compute_settings_file_sha256,
    compute_spot_config_fingerprint,
)


BUILD_COMMIT = "a" * 40
VERIFIED_AT = "2026-07-11T01:02:03Z"
VERIFIED_BY = "operator-01"


def config_namespace(**overrides: object) -> SimpleNamespace:
    values: dict[str, object] = {
        "CONFIG_PATH": None,
        "SPOT_IP": "10.1.10.50",
        "SPOT_MODEL_INFO": "SPOT+ AL",
        "SPOT_APP_MODE": "App1: AL E",
        "SPOT_RANGE_MIN_C": 200.0,
        "SPOT_RANGE_MAX_C": 900.0,
        "SPOT_ANALOG_4MA_C": 200.0,
        "SPOT_ANALOG_20MA_C": 800.0,
        "SPOT_LOW_SIGNAL_ALARM_ENABLED": True,
        "SPOT_LOW_SIGNAL_THRESHOLD_PC": 2.0,
        "SPOT_LOW_SIGNAL_COMPARATOR": "lt",
        "SPOT_LOW_SIGNAL_COMPARATOR_VERIFIED": True,
        "SPOT_LOW_SIGNAL_CONFIG_SOURCE": "spot_web_server_alarms_screen",
        "SPOT_CONFIG_OPERATOR_VERIFIED": False,
        "SPOT_CONFIG_VERIFIED_AT": "",
        "SPOT_CONFIG_VERIFIED_BY": "",
        "SPOT_CONFIG_VERIFIED_FINGERPRINT_SHA256": "",
        "SPOT_PEAK_PICKER_ENABLED": False,
        "SPOT_LIMITER_ENABLED": False,
        "SPOT_AVERAGER_ENABLED": False,
        "SPOT_MODEMASTER_ENABLED": False,
        "SPOT_RATIO_RAW_ENABLED": False,
        "SPOT_WINDOW_OBSCURATION_PC": 12.0,
        "SPOT_FOCUS_MM": 6071,
        "SPOT_DIAGNOSTICS_COLLECTION_MODE": "async_fact_only",
    }
    values.update(overrides)
    return SimpleNamespace(**values)


def attest(config: SimpleNamespace, fingerprint: str) -> SimpleNamespace:
    values = vars(config).copy()
    values.update(
        {
            "SPOT_CONFIG_OPERATOR_VERIFIED": True,
            "SPOT_CONFIG_VERIFIED_AT": VERIFIED_AT,
            "SPOT_CONFIG_VERIFIED_BY": VERIFIED_BY,
            "SPOT_CONFIG_VERIFIED_FINGERPRINT_SHA256": fingerprint,
        }
    )
    return SimpleNamespace(**values)


class SpotConfigProvenanceTests(unittest.TestCase):
    def test_snapshot_content_capacity_and_borrowed_references(self) -> None:
        shared = "온도🙂" * 4096
        for model, timestamp, comparator in (
            (shared, VERIFIED_AT, "lt"),
            (" " + shared + " ", " " + VERIFIED_AT + " ", " İ "),
            ("AL", "\x00🙂" * 1024, "LT"),
        ):
            with self.subTest(timestamp_length=len(timestamp), padded=model.startswith(" ")):
                cfg = config_namespace(SPOT_MODEL_INFO=model, SPOT_APP_MODE=shared,
                                       SPOT_CONFIG_VERIFIED_AT=timestamp, SPOT_LOW_SIGNAL_COMPARATOR=comparator)
                baseline = self.snapshot(cfg)
                frozen, capacity = provenance._snapshot_content_capacity(cfg, "not_supported", None,
                                                                          "2026-07-11T01:03:00Z")
                active, calls = 0, []

                @contextmanager
                def reserve(size):
                    nonlocal active
                    active += size
                    calls.append(size)
                    # Only the first admission changes the global source. The
                    # preflight must have pinned the strings actually used.
                    if len(calls) == 1:
                        cfg.SPOT_MODEL_INFO = "replacement" * 100000
                    try:
                        yield
                    finally:
                        active -= size

                with ExitStack() as resources:
                    snapshot = self.snapshot(cfg, payload_reservation=reserve, content_resources=resources)
                    self.assertEqual(snapshot, baseline)
                    self.assertEqual(active, capacity)
                    self.assertEqual(calls[0], capacity)
                    self.assertIs(snapshot["spot_app_mode"], shared)
                    if model is shared:
                        self.assertIs(snapshot["spot_model_info"], shared)
                    snapshot.clear()
                self.assertEqual(active, 0)
                self.assertIs(frozen.SPOT_MODEL_INFO, model)
        a = config_namespace(SPOT_MODEL_INFO=shared, SPOT_APP_MODE=shared)
        b = config_namespace(SPOT_MODEL_INFO="x", SPOT_APP_MODE="y")
        self.assertEqual(provenance._snapshot_content_capacity(a, "not_supported", None, VERIFIED_AT)[1],
                         provenance._snapshot_content_capacity(b, "not_supported", None, VERIFIED_AT)[1],
                         "borrowed unchanged strings must not be charged again")

    def test_snapshot_content_denial_precedes_settings_and_normalization(self) -> None:
        cfg = config_namespace(SPOT_MODEL_INFO=" " + "x" * 10000 + " ")
        capacity = provenance._snapshot_content_capacity(cfg, "not_supported", None,
                                                        "2026-07-11T01:03:00Z")[1]
        entered = []

        @contextmanager
        def reserve(size):
            entered.append(size)
            yield

        with ExitStack() as resources, patch.object(Path, "open", side_effect=AssertionError("early settings read")):
            with self.assertRaisesRegex(PayloadBudgetExceeded, "snapshot_content_byte_limit"):
                self.snapshot(cfg, payload_reservation=reserve, content_resources=resources,
                              payload_byte_limit=capacity - 1)
            self.assertEqual(entered, [])
            snapshot = self.snapshot(cfg, payload_reservation=reserve, content_resources=resources,
                                     payload_byte_limit=capacity)
            self.assertEqual(snapshot["spot_model_info"], "x" * 10000)
            snapshot.clear()
        self.assertEqual(entered[0], capacity)

    def test_budgeted_snapshot_rejects_unbounded_custom_text_conversion(self) -> None:
        conversions = []

        class UnboundedText:
            def __str__(self):
                conversions.append(True)
                return "x" * 100000

        with ExitStack() as resources:
            with self.assertRaisesRegex(ValueError, "snapshot_text_requires_plain_string"):
                self.snapshot(config_namespace(SPOT_MODEL_INFO=UnboundedText()),
                              content_resources=resources, payload_reservation=lambda size: nullcontext())
        self.assertEqual(conversions, [])

    def test_settings_parser_budget_limits_and_observed_contents(self) -> None:
        cases = ["", "[DEFAULT]\nkey = value\n[SPOT]\nmodel = AL\n",
                 "[SPOT]\nvalue = " + "x" * 100000 + "\n",
                 "[SPOT]\nvalue = first\n" + ("  " + "內容😀" * 256 + "\n") * 24,
                 "[SPOT]\n" + ("bad😀\U000e0001" * 12 + "\n") * 48,
                 "missing😀\U000e0001" * 256 + "\n",
                 "[SPOT]\n" + ("key😀\U000e0001" * 128 + " = value\n") * 2,
                 ("[Section😀\U000e0001" + "s" * 1024 + "]\n") * 2,
                 "[SPOT]\n" + "bad😀\U000e0001\n" * 48 + ("key😀\U000e0001" * 128 + " = value\n") * 2]
        previous = sys.gettrace()
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "parser-contents.ini"
            for ini in cases:
                with self.subTest(characters=len(ini)):
                    path.write_text(ini, encoding="utf-8", newline="\n")
                    expected = compute_settings_file_sha256(path)
                    lines = ini.count("\n") + 1
                    parser_budget = 48 * len(ini) + 16 * (
                        128 + 10 * len(ini) + (len(str(lines)) + 14) * lines)
                    held, observed = [], []

                    @contextmanager
                    def reserve(amount):
                        if len(held) == 1:
                            self.assertEqual(amount, parser_budget)
                        held.append(amount)
                        try:
                            yield
                        finally:
                            held.pop()

                    def trace_contents(frame, event, arg):
                        if frame.f_code.co_filename != configparser.__file__ or len(held) < 2:
                            return trace_contents
                        owner = frame
                        frames = []
                        while owner and owner.f_code.co_name != "compute_settings_file_sha256":
                            frames.append(owner)
                            owner = owner.f_back
                        if owner is None:
                            return trace_contents
                        seen = {id(owner.f_locals["text"])}

                        def contents(value):
                            identity = id(value)
                            if identity in seen:
                                return 0
                            if isinstance(value, str):
                                return decoded_string_bytes(value, seen)
                            seen.add(identity)
                            if isinstance(value, dict):
                                return sum(contents(key) + contents(item) for key, item in value.items())
                            if isinstance(value, (list, tuple, set)):
                                return sum(contents(item) for item in value)
                            if isinstance(value, configparser.ConfigParser):
                                return contents(getattr(value, "_sections", None)) + contents(
                                    getattr(value, "_defaults", None))
                            if isinstance(value, configparser.Error):
                                return contents(vars(value)) + contents(value.args)
                            if isinstance(value, re.Match):
                                return contents(value.string)
                            return 0

                        live = sum(contents(value) for item in frames for value in item.f_locals.values())
                        stream = owner.f_locals.get("settings_source")
                        if stream is not None and not stream.closed:
                            live += 4 * len(ini)  # logical StringIO content; not allocator/RSS
                        observed.append(live)
                        self.assertLessEqual(live, held[1], "parser contents exceeded admitted capacity")
                        return trace_contents

                    try:
                        sys.settrace(trace_contents)
                        self.assertEqual(compute_settings_file_sha256(
                            path, payload_reservation=reserve, payload_byte_limit=parser_budget), expected)
                    finally:
                        sys.settrace(previous)
                    self.assertTrue(observed)
                    self.assertEqual(held, [])
                    with self.assertRaisesRegex(PayloadBudgetExceeded, "settings_parser_byte_limit"):
                        compute_settings_file_sha256(
                            path, payload_reservation=reserve, payload_byte_limit=parser_budget - 1)
                    self.assertEqual(held, [])
                    self.assertEqual(path.read_text(encoding="utf-8"), ini)

    def test_settings_parser_admission_precedes_parsing(self) -> None:
        ini = "[DEFAULT]\nshared = inherited\n[SPOT]\nmodel = 온도😀\n"
        expected = hashlib.sha256(json.dumps(
            {"spot": {"shared": "inherited", "model": "온도😀"}},
            sort_keys=True, separators=(",", ":")).encode()).hexdigest()
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "parser-budget.ini"
            path.write_text(ini, encoding="utf-8", newline="\n")
            original = path.read_bytes()
            source_charge = 5 * (len(original) + 1)
            held, parsed = [], []
            capacity = source_charge

            @contextmanager
            def reserve(amount):
                if sum(held) + amount > capacity:
                    raise PayloadBudgetExceeded("aggregate workspace exhausted")
                held.append(amount)
                try:
                    yield
                finally:
                    held.pop()

            previous = sys.getprofile()

            def observe_parser(frame, event, arg):
                if event == "call" and frame.f_code is configparser.ConfigParser._read.__code__:
                    parsed.append(sum(held))

            try:
                sys.setprofile(observe_parser)
                with self.assertRaisesRegex(PayloadBudgetExceeded, "aggregate workspace exhausted"):
                    compute_settings_file_sha256(path, payload_reservation=reserve)
                self.assertEqual(parsed, [], "settings parser started before workspace admission")
                self.assertEqual(held, [])
                capacity = 64 * 1024 * 1024
                self.assertEqual(compute_settings_file_sha256(path, payload_reservation=reserve), expected)
                self.assertEqual(len(parsed), 1)
                self.assertGreater(parsed[0], source_charge)
                self.assertEqual(held, [])
                self.assertEqual(path.read_bytes(), original)
            finally:
                sys.setprofile(previous)

    def test_settings_parser_contents_released_without_gc(self) -> None:
        ini = "[DEFAULT]\nshared = " + "내용😀" * 500 + "\n[SPOT]\nmodel = AL\n"
        expected = hashlib.sha256(json.dumps(
            {"spot": {"shared": "내용😀" * 500, "model": "AL"}},
            sort_keys=True, separators=(",", ":")).encode()).hexdigest()
        held, parser_refs = [], []

        @contextmanager
        def reserve(amount):
            frame = inspect.currentframe().f_back
            while frame and frame.f_code.co_name != "compute_settings_file_sha256":
                frame = frame.f_back
            parser = frame.f_locals.get("parser")
            if parser is not None:
                parser_refs.append(weakref.ref(parser))
            parser = frame = None
            held.append(amount)
            try:
                yield
            finally:
                held.pop()

        enabled = gc.isenabled()
        try:
            gc.disable()
            with tempfile.TemporaryDirectory() as directory:
                path = Path(directory) / "parser-lifetime.ini"
                path.write_text(ini, encoding="utf-8", newline="\n")
                self.assertEqual(compute_settings_file_sha256(path, payload_reservation=reserve), expected)
                self.assertEqual(held, [])
                self.assertTrue(parser_refs)
                for parser_ref in parser_refs:
                    parser = parser_ref()
                    if parser is not None:
                        self.assertEqual(decoded_string_bytes([parser._sections, parser.defaults()]), 0,
                                         "parser retained source strings after reservation release")
                self.assertEqual(path.read_text(encoding="utf-8"), ini)
        finally:
            if enabled:
                gc.enable()
            gc.collect()

    def test_settings_parser_cleanup_on_all_ordinary_exits(self) -> None:
        valid = "[DEFAULT]\nshared = 내용😀\n[SPOT]\nmodel = AL\n"
        expected = hashlib.sha256(json.dumps(
            {"spot": {"shared": "내용😀", "model": "AL"}},
            sort_keys=True, separators=(",", ":")).encode()).hexdigest()
        empty_hash = hashlib.sha256(b"{}").hexdigest()
        cases = [
            ("", "none", empty_hash),
            ("[DEFAULT]\nonly = value\n", "none", empty_hash),
            (valid, "none", expected),
            ("missing section\n", "none", ""),
            (valid + "bad line\n", "none", ""),
            (valid + "model = duplicate\n", "none", ""),
            (valid + "[SPOT]\n", "none", ""),
            (valid, "denied", None),
            (valid, "hash", None),
        ]
        enabled, previous_trace = gc.isenabled(), sys.gettrace()
        try:
            gc.disable()
            with tempfile.TemporaryDirectory() as directory:
                path = Path(directory) / "parser-exits.ini"
                for budgeted in (False, True):
                    for ini, fault, expected_hash in cases:
                        if fault == "denied" and not budgeted:
                            continue
                        for repeat in range(3):
                            with self.subTest(budgeted=budgeted, fault=fault, ini=ini, repeat=repeat):
                                parsers, streams, error_frames, held = [], [], [], []
                                path.write_text(ini, encoding="utf-8", newline="\n")

                                def trace_parser(frame, event, arg):
                                    if frame.f_code is configparser.ConfigParser._read.__code__:
                                        if event == "call":
                                            parsers.append(weakref.ref(frame.f_locals["self"]))
                                            streams.append(frame.f_locals["fp"])
                                        elif event == "exception" and isinstance(arg[1], configparser.Error):
                                            error_frames.append(frame)
                                    return trace_parser

                                def assert_cleaned():
                                    self.assertTrue(parsers)
                                    self.assertTrue(all(stream.closed for stream in streams))
                                    for reference in parsers:
                                        parser = reference()
                                        if parser is not None:
                                            self.assertEqual(parser.sections(), [])
                                            self.assertEqual(parser.defaults(), {})
                                    for frame in error_frames:
                                        self.assertEqual(frame.f_locals, {}, "caught parser frame retained input")

                                @contextmanager
                                def reserve(amount):
                                    if len(held) == 2 and fault == "denied":
                                        raise PayloadBudgetExceeded("injected normalization denial")
                                    source_lease = not held
                                    held.append(amount)
                                    try:
                                        yield
                                    finally:
                                        if source_lease:
                                            assert_cleaned()
                                        held.pop()

                                hash_fault = patch.object(
                                    hashlib, "sha256", side_effect=OSError("injected parser caller hash failure")
                                ) if fault == "hash" else nullcontext()
                                saved_error = None
                                sys.settrace(trace_parser)
                                try:
                                    with hash_fault:
                                        try:
                                            actual = compute_settings_file_sha256(
                                                path, payload_reservation=reserve if budgeted else None)
                                        except (PayloadBudgetExceeded, OSError) as exc:
                                            saved_error = exc
                                finally:
                                    sys.settrace(previous_trace)
                                if fault == "none":
                                    self.assertIsNone(saved_error)
                                    self.assertEqual(actual, expected_hash)
                                else:
                                    self.assertIsInstance(saved_error,
                                                          PayloadBudgetExceeded if fault == "denied" else OSError)
                                    current = saved_error.__traceback__
                                    while current:
                                        if current.tb_frame.f_code.co_name == "compute_settings_file_sha256":
                                            self.assertIsNone(current.tb_frame.f_locals["parser"])
                                            self.assertIsNone(current.tb_frame.f_locals["text"])
                                            self.assertEqual(current.tb_frame.f_locals["raw"], b"")
                                        current = current.tb_next
                                assert_cleaned()
                                self.assertEqual(held, [])
                                self.assertEqual(path.read_text(encoding="utf-8"), ini)
        finally:
            sys.settrace(previous_trace)
            if enabled:
                gc.enable()
            gc.collect()

    def test_settings_normalization_limits_compatibility_and_error_cleanup(self) -> None:
        inputs = [
            "", "# comment\n", "bad\n", "[empty]\n",
            "[DEFAULT]\nKEY = inherited\n[ SPOT ]\nMODEL = value\n[spot]\nmodel = final\n",
            "[SPOT]\nA = first\na = second\nPASSWORD = secret\nconfig_verified_by = excluded\n",
            "[ß]\nİ = title\nﬃ = ligature\n[SS]\nİ = second\n",
            "[DEFAULT]\nword = first\n  continuation\n\n  final\n[One]\n[Two]\nword = override\n",
            "[SPOT]\n😀 = nonbmp\nkey =  a\tb\n",
        ]

        def legacy_hash(text):
            parser = configparser.ConfigParser(interpolation=None)
            parser.optionxform = str
            try:
                parser.read_string(text)
            except configparser.Error:
                return ""
            canonical = {}
            for section in sorted(parser.sections(), key=str.casefold):
                normalized_section = section.strip().casefold()
                values = {}
                for key, value in sorted(parser.items(section, raw=True), key=lambda item: item[0].casefold()):
                    normalized_key = key.strip().casefold()
                    if (normalized_section, normalized_key) in provenance._ATTESTATION_CONFIG_KEYS:
                        continue
                    if any(part in normalized_key for part in provenance._SENSITIVE_CONFIG_KEY_PARTS):
                        continue
                    values[normalized_key] = str(value).strip()
                canonical[normalized_section] = values
            return hashlib.sha256(json.dumps(canonical, sort_keys=True, separators=(",", ":")).encode()).hexdigest()

        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "normalization.ini"
            for ini in inputs:
                held = []

                @contextmanager
                def reserve(amount):
                    frame = inspect.currentframe().f_back
                    while frame and frame.f_code.co_name != "compute_settings_file_sha256":
                        frame = frame.f_back
                    source_lease = not held
                    held.append(amount)
                    try:
                        yield
                    finally:
                        if source_lease:
                            for name in ("canonical", "sort_keys", "normalized_keys", "normalized_values", "values"):
                                self.assertFalse(frame.f_locals[name], name)
                        held.pop()
                        frame = None

                with self.subTest(ini=ini):
                    path.write_text(ini, encoding="utf-8")
                    self.assertEqual(compute_settings_file_sha256(path, payload_reservation=reserve), legacy_hash(ini))
                    self.assertEqual(held, [])
            ini = "[SPOT]\nmodel = " + "ßﬃİ" * 40 + "\n"
            path.write_text(ini, encoding="utf-8")
            # The earlier parser capacity now dominates this per-call limit;
            # the ordinary-exits test still exercises aggregate normalization denial.
            with self.assertRaisesRegex(PayloadBudgetExceeded, "settings_parser_byte_limit"):
                compute_settings_file_sha256(path, payload_reservation=reserve, payload_byte_limit=28 * len(ini) - 1)
            self.assertEqual(held, [])
            # A saved ordinary hash failure must not retain detached canonical
            # containers in finished frames after their reservation is returned.
            saved = None
            with patch.object(hashlib, "sha256", side_effect=OSError("normalization hash failure")):
                try:
                    compute_settings_file_sha256(path, payload_reservation=reserve)
                except OSError as exc:
                    saved = exc
            self.assertIsNotNone(saved)
            self.assertEqual(held, [])
            current = saved.__traceback__
            while current:
                if current.tb_frame.f_code.co_name == "compute_spot_config_fingerprint":
                    self.assertEqual(current.tb_frame.f_locals, {})
                current = current.tb_next
            self.assertEqual(path.read_text(encoding="utf-8"), ini)

    def test_settings_normalization_reserves_shared_defaults(self) -> None:
        common_key = "COMMON_" + "KEY" * 700
        ini = f"[DEFAULT]\n{common_key} = inherited value\n" + "".join(
            f"[Section_{index}]\n" for index in range(100))
        expected = hashlib.sha256(json.dumps(
            {f"section_{index}": {common_key.casefold(): "inherited value"} for index in range(100)},
            sort_keys=True, separators=(",", ":")).encode()).hexdigest()
        held, observed = [], []

        @contextmanager
        def reserve(amount):
            frame = inspect.currentframe().f_back
            while frame and frame.f_code.co_name != "compute_spot_config_fingerprint":
                frame = frame.f_back
            if frame is not None:
                canonical = frame.f_locals["payload"]
                contents = decoded_string_bytes(canonical)
                self.assertLessEqual(contents, sum(held), "canonical settings outgrew reserved workspace")
                keys = [next(iter(values)) for values in canonical.values()]
                self.assertEqual(len({id(key) for key in keys}), 1, "inherited key was normalized repeatedly")
                observed.append(contents)
            frame = None
            held.append(amount)
            try:
                yield
            finally:
                held.pop()

        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "shared-defaults.ini"
            path.write_text(ini, encoding="utf-8")
            self.assertEqual(compute_settings_file_sha256(path, payload_reservation=reserve), expected)
            self.assertEqual(path.read_text(encoding="utf-8"), ini)
        self.assertEqual(len(observed), 1)
        self.assertEqual(held, [])

    def test_settings_source_budget_preserves_encodings_and_cleans_up(self) -> None:
        ini = "[DEFAULT]\nshared = inherited\n[SPOT]\nMODEL = 온도\npassword = excluded\n"
        inputs = [b"", b"# empty settings\n", b"invalid\n", b"\xff\xff"]
        inputs += [ini.encode(encoding) for encoding in ("utf-8", "utf-8-sig", "cp949", "euc-kr")]
        inputs.append("[SPOT]\nmodel = 🙂\n".encode())
        expected = hashlib.sha256(json.dumps(
            {"spot": {"model": "온도", "shared": "inherited"}},
            sort_keys=True, separators=(",", ":")).encode()).hexdigest()
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "source.ini"
            for raw in inputs:
                with self.subTest(raw=raw[:24]):
                    path.write_bytes(raw)
                    legacy = compute_settings_file_sha256(path)
                    if raw in inputs[4:8]:
                        self.assertEqual(legacy, expected)
                    source_charge = 5 * (len(raw) + 1)
                    held, history = [], []

                    @contextmanager
                    def reserve(amount):
                        source_lease = not held
                        frame = inspect.currentframe()
                        while frame and frame.f_code.co_name != "compute_settings_file_sha256":
                            frame = frame.f_back
                        self.assertIsNotNone(frame)
                        if source_lease:
                            self.assertEqual(amount, source_charge)
                        else:
                            self.assertEqual(held[0], source_charge)
                            self.assertEqual(frame.f_locals["raw"], raw)
                            self.assertIsInstance(frame.f_locals["text"], str)
                        held.append(amount)
                        history.append(sum(held))
                        try:
                            yield
                        finally:
                            if source_lease:
                                self.assertEqual(frame.f_locals["raw"], b"")
                                self.assertIsNone(frame.f_locals["text"])
                            held.pop()
                            frame = None

                    self.assertEqual(compute_settings_file_sha256(
                        path, payload_reservation=reserve, payload_byte_limit=100000), legacy)
                    self.assertTrue(history)
                    self.assertEqual(held, [])
                    self.assertEqual(path.read_bytes(), raw)
                    with patch.object(Path, "open", side_effect=AssertionError("Denied source was opened")):
                        with self.assertRaisesRegex(PayloadBudgetExceeded, "settings_source_byte_limit"):
                            compute_settings_file_sha256(
                                path, payload_reservation=reserve, payload_byte_limit=source_charge - 1)
                    self.assertEqual(held, [])
            # Missing and absent paths retain their original blank-hash contract.
            with patch.object(Path, "open", side_effect=AssertionError("Missing source was opened")):
                self.assertEqual(compute_settings_file_sha256(None, payload_reservation=reserve), "")
                self.assertEqual(compute_settings_file_sha256(
                    Path(directory) / "missing.ini", payload_reservation=reserve), "")
            # Exact source-only budget: invalid encoding returns before JSON.
            raw = b"\xff"
            source_charge = 5 * (len(raw) + 1)
            path.write_bytes(raw)
            self.assertEqual(compute_settings_file_sha256(
                path, payload_reservation=reserve, payload_byte_limit=source_charge), "")
            self.assertEqual(held, [])

    def test_settings_source_changes_and_io_failures_are_bounded(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "source.ini"
            original = b"[SPOT]\nmodel = original\n"
            path.write_bytes(original)
            original_open, original_sha = Path.open, hashlib.sha256
            for fault in ("none", "open", "read", "close", "grow", "shrink", "hash"):
                with self.subTest(fault=fault):
                    held, reads, handles, frames = [], [], [], []

                    @contextmanager
                    def reserve(amount):
                        source_lease = not held
                        held.append(amount)
                        try:
                            yield
                        finally:
                            if source_lease:
                                for frame in frames:
                                    self.assertEqual(frame.f_locals["raw"], b"")
                                    self.assertIsNone(frame.f_locals["text"])
                            held.pop()

                    class Reader:
                        def __init__(self, handle):
                            self.handle = handle

                        def __enter__(self):
                            return self

                        def __exit__(self, *args):
                            self.handle.close()
                            if fault == "close":
                                raise OSError("injected source close")

                        def read(self, limit):
                            frames.append(inspect.currentframe().f_back)
                            reads.append(limit)
                            self_outer.assertEqual(limit, len(original) + 1)
                            self_outer.assertGreaterEqual(sum(held), 5 * limit)
                            if fault == "read":
                                raise OSError("injected source read")
                            raw = self.handle.read(limit)
                            return raw + b"x" if fault == "grow" else raw[:-1] if fault == "shrink" else raw

                    self_outer = self

                    def open_file(target, mode="r", *args, **kwargs):
                        self.assertEqual(target, path)
                        self.assertEqual((mode, kwargs.get("buffering")), ("rb", 0))
                        self.assertEqual(held, [5 * (len(original) + 1)])
                        if fault == "open":
                            raise OSError("injected source open")
                        reader = Reader(original_open(target, mode, *args, **kwargs))
                        handles.append(reader.handle)
                        return reader

                    def hash_bytes(raw):
                        if fault == "hash":
                            self.assertEqual(len(held), 4)
                            raise OSError("injected downstream hash")
                        return original_sha(raw)

                    with patch.object(Path, "open", open_file), patch.object(hashlib, "sha256", hash_bytes):
                        if fault in ("grow", "shrink"):
                            with self.assertRaisesRegex(ValueError, "settings_source_size_changed"):
                                compute_settings_file_sha256(path, payload_reservation=reserve)
                        elif fault == "hash":
                            with self.assertRaisesRegex(OSError, "injected downstream hash"):
                                compute_settings_file_sha256(path, payload_reservation=reserve)
                        else:
                            result = compute_settings_file_sha256(path, payload_reservation=reserve)
                            expected = original_sha(b'{"spot":{"model":"original"}}').hexdigest()
                            self.assertEqual(result, expected if fault == "none" else "")
                    self.assertEqual(held, [])
                    self.assertTrue(all(handle.closed for handle in handles))
                    self.assertEqual(reads, [] if fault == "open" else [len(original) + 1])
                    self.assertEqual(path.read_bytes(), original)
                    frames.clear()

    def test_ascii_preflight_matches_json_and_budget_boundaries(self) -> None:
        shared = "온도🙂é\u007f\ud800\udfff\n\t\\\"" * 300
        values = [chr(code) for code in range(256)]
        values += [chr(code) for code in (0x7ff, 0x800, 0xd7ff, 0xd800, 0xdfff, 0xe000,
                                         0xffff, 0x10000, 0x10ffff)]
        values += [None, True, -1000, 1.25, float("nan"), float("inf"), [], {},
                   {"a": shared, "b": shared, "nested": [[], {"x": "값"}]},
                   {None: None, False: False, 123: True}]
        for indent in (None, 0, 2):
            for value in values:
                with self.subTest(indent=indent, value=repr(value)[:50]):
                    rendered = json.dumps(value, ensure_ascii=True, indent=indent)
                    size = len(rendered)
                    prepared, byte_count, characters, width = prepare_json_payload(
                        value, 2 * size, indent=indent, ensure_ascii=True, allow_nan=True)
                    self.assertEqual((byte_count, characters, width), (size, size, 1))
                    self.assertEqual(json.dumps(prepared, ensure_ascii=True, indent=indent), rendered)
                    with self.assertRaises(PayloadBudgetExceeded):
                        prepare_json_payload(value, 2 * size - 1, indent=indent,
                                             ensure_ascii=True, allow_nan=True)
                    if isinstance(value, dict) and "a" in value:
                        self.assertIs(prepared["a"], shared)
                        self.assertIs(prepared["b"], shared)

    def test_preflight_rejects_impossible_string_before_scanning_contents(self) -> None:
        class UnscannedString(str):
            def isascii(self):
                raise AssertionError("An impossible payload reached the content scan")

            def count(self, *args):
                raise AssertionError("An impossible payload reached the escape scan")

        for ensure_ascii in (False, True):
            for value in ("", "x", "x" * 129, "온도🙂", "\n\t\\\""):
                with self.subTest(ensure_ascii=ensure_ascii, value=value[:20]):
                    source = UnscannedString(value)
                    with self.assertRaises(PayloadBudgetExceeded):
                        prepare_json_payload(source, 2 * (len(source) + 2) - 1,
                                             ensure_ascii=ensure_ascii)

    def test_string_preflight_matches_lean_lower_bound_vectors(self) -> None:
        # lean/Model/StringPreflightLowerBound.lean emits these 21 vectors.
        # Both Python int and Lean Nat use arbitrary precision arithmetic.
        vectors = [
            (0, 3, True), (0, 4, False), (0, 5, False),
            (1, 5, True), (1, 6, False), (1, 7, False),
            (2, 7, True), (2, 8, False), (2, 9, False),
            (31, 65, True), (31, 66, False), (31, 67, False),
            (129, 261, True), (129, 262, False), (129, 263, False),
            (65536, 131075, True), (65536, 131076, False), (65536, 131077, False),
            (68157440, 136314883, True), (68157440, 136314884, False),
            (68157440, 136314885, False),
        ]
        for length, limit, rejected in vectors:
            with self.subTest(length=length, limit=limit):
                value = "x" * length
                if rejected:
                    with self.assertRaises(PayloadBudgetExceeded):
                        prepare_json_payload(value, limit)
                else:
                    prepared, size, characters, width = prepare_json_payload(value, limit)
                    self.assertIs(prepared, value)
                    self.assertEqual((size, characters, width), (length + 2, length + 2, 1))
                    del prepared
                del value

    def test_json_preflight_counts_requested_text_copies_at_exact_budget(self) -> None:
        values = ["", "plain", "온도🙂", "é\n\t\\\"", ["a", {"wide": "값🙂"}],
                  {"nested": [True, 2, None], "controls": "".join(map(chr, range(32)))}]
        for copies in (1, 2):
            for ensure_ascii in (False, True):
                for value in values:
                    with self.subTest(copies=copies, ensure_ascii=ensure_ascii, value=value):
                        rendered = json.dumps(value, ensure_ascii=ensure_ascii)
                        highest = max(map(ord, rendered), default=0)
                        width = 4 if highest > 0xffff else 2 if highest > 0xff else 1
                        byte_count, characters = len(rendered.encode("utf-8")), len(rendered)
                        limit = byte_count + copies * characters * width
                        prepared, size, chars, actual_width = prepare_json_payload(
                            value, limit, ensure_ascii=ensure_ascii, text_copies=copies)
                        self.assertEqual((size, chars, actual_width), (byte_count, characters, width))
                        self.assertEqual(json.dumps(prepared, ensure_ascii=ensure_ascii), rendered)
                        with self.assertRaises(PayloadBudgetExceeded):
                            prepare_json_payload(value, limit - 1, ensure_ascii=ensure_ascii,
                                                 text_copies=copies)
        for invalid in (0, -1, 1.5):
            with self.assertRaises(ValueError):
                prepare_json_payload("", 100, text_copies=invalid)

    def test_json_preflight_matches_lean_decode_copy_vectors(self) -> None:
        # ImageDecodeBudget.lean JSON_VECTOR outputs; Python int / Lean Nat.
        vectors = [
            (0, 1, 1, 3, True), (0, 1, 1, 4, False), (0, 1, 1, 5, False),
            (0, 1, 2, 5, True), (0, 1, 2, 6, False), (0, 1, 2, 7, False),
            (31, 2, 2, 226, True), (31, 2, 2, 227, False), (31, 2, 2, 228, False),
            (129, 4, 2, 1565, True), (129, 4, 2, 1566, False), (129, 4, 2, 1567, False),
            (65536, 1, 1, 131075, True), (65536, 1, 1, 131076, False), (65536, 1, 1, 131077, False),
            (52428800, 1, 2, 157286405, True), (52428800, 1, 2, 157286406, False),
            (52428800, 1, 2, 157286407, False),
        ]
        for length, width, copies, limit, rejected in vectors:
            with self.subTest(length=length, width=width, copies=copies, limit=limit):
                value = {1: 'x', 2: '한', 4: '🙂'}[width] * length
                if rejected:
                    with self.assertRaises(PayloadBudgetExceeded):
                        prepare_json_payload(value, limit, text_copies=copies)
                else:
                    prepared, size, characters, actual_width = prepare_json_payload(value, limit, text_copies=copies)
                    rendered = json.dumps(value, ensure_ascii=False)
                    self.assertEqual((size, characters, actual_width),
                                     (len(rendered.encode('utf-8')), len(rendered), width))
                    del prepared, rendered
                del value

    def test_fingerprint_workspace_preserves_bytes_and_clears_error_copies(self) -> None:
        shared = "온도🙂\ud800\n" * 1000
        payload = {"a": shared, "b": shared}
        original_dumps = json.dumps
        expected = hashlib.sha256(original_dumps(
            payload, sort_keys=True, separators=(",", ":")).encode("utf-8")).hexdigest()
        size = 2 * len(original_dumps(payload))
        credits, frames = [], []

        @contextmanager
        def reserve(amount):
            self.assertEqual(amount, size, "Source strings were charged as new serialization copies")
            credits.append(amount)
            try:
                yield
            finally:
                for frame in frames:
                    self.assertEqual(frame.f_locals["content"], "")
                    self.assertEqual(frame.f_locals["encoded"], b"")
                credits.pop()

        self.assertEqual(compute_spot_config_fingerprint(
            payload, payload_reservation=reserve, payload_byte_limit=size), expected)
        self.assertEqual(compute_spot_config_fingerprint(payload), expected)
        with self.assertRaises(PayloadBudgetExceeded):
            compute_spot_config_fingerprint(payload, payload_reservation=reserve, payload_byte_limit=size - 1)
        self.assertEqual(credits, [])
        for fault in ("render", "encode", "hash"):
            with self.subTest(fault=fault):
                frames.clear()

                def fail():
                    self.assertEqual(credits, [size])
                    raise OSError("injected fingerprint " + fault)

                class Text(str):
                    def encode(self, *args, **kwargs):
                        if fault == "encode":
                            frames.append(inspect.currentframe().f_back)
                            fail()
                        return super().encode(*args, **kwargs)

                def render(value, *args, **kwargs):
                    if isinstance(value, dict):
                        if fault == "render":
                            frames.append(inspect.currentframe().f_back)
                            fail()
                        return Text(original_dumps(value, *args, **kwargs))
                    return original_dumps(value, *args, **kwargs)

                def hash_bytes(value):
                    frames.append(inspect.currentframe().f_back)
                    self.assertGreater(len(value), 0)
                    fail()

                with patch.object(json, "dumps", render), patch.object(provenance.hashlib, "sha256", hash_bytes):
                    with self.assertRaisesRegex(OSError, "injected fingerprint " + fault):
                        compute_spot_config_fingerprint(
                            payload, payload_reservation=reserve, payload_byte_limit=size)
                self.assertTrue(frames)
                self.assertEqual(credits, [])
        frames.clear()
        self.assertIs(payload["a"], shared)
        self.assertIs(payload["b"], shared)

    def snapshot(self, config: SimpleNamespace, **overrides: object) -> dict[str, object]:
        return build_spot_configuration_snapshot(
            config,
            runtime_git_commit=str(overrides.pop("runtime_git_commit", BUILD_COMMIT)),
            captured_at="2026-07-11T01:03:00Z",
            **overrides,
        )

    def test_new_deploy_is_unverified_and_disables_numeric_comparator(self) -> None:
        snapshot = self.snapshot(config_namespace())

        self.assertFalse(snapshot["config_operator_verified"])
        self.assertFalse(snapshot["low_signal_comparator_verified"])
        self.assertEqual(snapshot["config_attestation_status"], "not_requested")
        self.assertFalse(snapshot["config_drift_detected"])

    def test_exact_attestation_enables_operator_and_comparator_verification(self) -> None:
        initial = self.snapshot(config_namespace())
        snapshot = self.snapshot(
            attest(config_namespace(), str(initial["spot_config_fingerprint_sha256"]))
        )

        self.assertTrue(snapshot["config_operator_verified"])
        self.assertTrue(snapshot["low_signal_comparator_verified"])
        self.assertEqual(snapshot["config_attestation_status"], "verified")
        self.assertEqual(snapshot["config_drift_fields"], [])

    def test_spot_ip_change_invalidates_attestation(self) -> None:
        initial = self.snapshot(config_namespace())
        changed = attest(
            config_namespace(SPOT_IP="10.1.10.51"),
            str(initial["spot_config_fingerprint_sha256"]),
        )

        snapshot = self.snapshot(changed)

        self.assertFalse(snapshot["config_operator_verified"])
        self.assertEqual(snapshot["config_attestation_status"], "fingerprint_mismatch")
        self.assertIn("spot_config_fingerprint_sha256", snapshot["config_drift_fields"])

    def test_operational_config_changes_invalidate_attestation(self) -> None:
        initial = self.snapshot(config_namespace())
        fingerprint = str(initial["spot_config_fingerprint_sha256"])
        cases = {
            "SPOT_APP_MODE": "App2: AL E",
            "SPOT_LOW_SIGNAL_THRESHOLD_PC": 3.0,
            "SPOT_LOW_SIGNAL_COMPARATOR": "lte",
            "SPOT_PEAK_PICKER_ENABLED": True,
        }

        for key, value in cases.items():
            with self.subTest(key=key):
                snapshot = self.snapshot(attest(config_namespace(**{key: value}), fingerprint))
                self.assertFalse(snapshot["config_operator_verified"])
                self.assertTrue(snapshot["config_drift_detected"])

    def test_build_commit_change_invalidates_attestation(self) -> None:
        initial = self.snapshot(config_namespace())
        attested = attest(config_namespace(), str(initial["spot_config_fingerprint_sha256"]))

        snapshot = self.snapshot(attested, runtime_git_commit="b" * 40)

        self.assertFalse(snapshot["config_operator_verified"])
        self.assertTrue(snapshot["config_drift_detected"])

    def test_missing_or_invalid_build_commit_cannot_be_attested(self) -> None:
        initial = self.snapshot(config_namespace())
        attested = attest(config_namespace(), str(initial["spot_config_fingerprint_sha256"]))

        snapshot = self.snapshot(attested, runtime_git_commit=None)

        self.assertFalse(snapshot["config_operator_verified"])
        self.assertIn("build_git_commit", snapshot["config_drift_fields"])

    def test_semantic_settings_change_invalidates_but_attestation_keys_do_not(self) -> None:
        with tempfile.TemporaryDirectory() as temp_dir:
            config_path = Path(temp_dir) / "config.ini"
            config_path.write_text(
                "[SPOT]\nappmode = App1: AL E\npassword = placeholder-a\n"
                "config_operator_verified = false\n",
                encoding="utf-8",
            )
            base_config = config_namespace(CONFIG_PATH=config_path)
            initial = self.snapshot(base_config)
            initial_settings_hash = compute_settings_file_sha256(config_path)
            fingerprint = str(initial["spot_config_fingerprint_sha256"])

            config_path.write_text(
                "[SPOT]\nappmode = App1: AL E\npassword = placeholder-b\n"
                "config_operator_verified = true\n"
                f"config_verified_fingerprint_sha256 = {fingerprint}\n",
                encoding="utf-8",
            )
            self.assertEqual(compute_settings_file_sha256(config_path), initial_settings_hash)
            self.assertTrue(self.snapshot(attest(base_config, fingerprint))["config_operator_verified"])

            config_path.write_text(
                "[SPOT]\nappmode = App2: AL E\npassword = placeholder-b\n"
                "config_operator_verified = true\n"
                f"config_verified_fingerprint_sha256 = {fingerprint}\n",
                encoding="utf-8",
            )
            changed = self.snapshot(attest(base_config, fingerprint))
            self.assertFalse(changed["config_operator_verified"])
            self.assertTrue(changed["config_drift_detected"])

    def test_readback_mismatch_and_error_fail_closed(self) -> None:
        initial = self.snapshot(config_namespace())
        attested = attest(config_namespace(), str(initial["spot_config_fingerprint_sha256"]))

        for status in ("mismatch", "error", "partial", "not_attempted"):
            with self.subTest(status=status):
                snapshot = self.snapshot(attested, device_readback_status=status)
                self.assertFalse(snapshot["config_operator_verified"])
                self.assertIn("device_config_readback_status", snapshot["config_drift_fields"])


if __name__ == "__main__":
    unittest.main()
