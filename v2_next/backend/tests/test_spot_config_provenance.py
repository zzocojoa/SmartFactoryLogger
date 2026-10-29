from __future__ import annotations

from pathlib import Path
from contextlib import contextmanager
import hashlib
import inspect
import json
from types import SimpleNamespace
import tempfile
import unittest
from unittest.mock import patch

from backend.FacilityData.persistence_payload import PayloadBudgetExceeded, prepare_json_payload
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
                            self.assertEqual(len(held), 2)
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
