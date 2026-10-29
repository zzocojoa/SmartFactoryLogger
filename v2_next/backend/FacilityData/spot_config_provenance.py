from __future__ import annotations

import configparser
from contextlib import ExitStack, nullcontext
from datetime import datetime, timezone
import hashlib
import hmac
import io
import json
import math
from pathlib import Path
import re
import sys
import traceback
from typing import Any, Callable, ContextManager, Mapping

from backend.FacilityData.persistence_payload import PayloadBudgetExceeded, prepare_json_payload
from backend.version import validate_git_commit


SPOT_CONFIG_REVISION = "spot-config-provenance-v1"
DEVICE_CONFIG_READBACK_STATUSES = frozenset(
    {"matched", "mismatch", "partial", "not_supported", "not_attempted", "error"}
)
CONFIG_ATTESTATION_STATUSES = frozenset(
    {
        "verified",
        "not_requested",
        "invalid_metadata",
        "fingerprint_mismatch",
        "device_readback_blocked",
    }
)
CONFIG_DRIFT_FIELDS = frozenset(
    {
        "config_attestation_metadata",
        "build_git_commit",
        "spot_config_fingerprint_sha256",
        "device_config_readback_status",
    }
)
_BLOCKING_READBACK_STATUSES = frozenset({"mismatch", "partial", "not_attempted", "error"})
_SHA256_PATTERN = re.compile(r"[0-9a-f]{64}", re.ASCII)
_OPERATOR_ID_PATTERN = re.compile(r"[A-Za-z0-9][A-Za-z0-9._-]{0,127}", re.ASCII)
_SENSITIVE_CONFIG_KEY_PARTS = (
    "api_key",
    "apikey",
    "auth_header",
    "authorization",
    "credential",
    "password",
    "secret",
    "token",
)
_ATTESTATION_CONFIG_KEYS = frozenset(
    {
        ("spot", "config_operator_verified"),
        ("spot", "config_verified_at"),
        ("spot", "config_verified_by"),
        ("spot", "config_verified_fingerprint_sha256"),
    }
)


class _SnapshotTextSource:
    """Borrow stable text references while other configuration retains its API."""

    def __init__(self, source: object, texts: dict[str, str]) -> None:
        self.source = source
        self.texts = texts

    def __getattr__(self, name: str) -> Any:
        if name in self.texts:
            return self.texts[name]
        return getattr(self.source, name)


def _snapshot_content_capacity(
    config_source: object, device_readback_status: str,
    device_fingerprint_sha256: str | None, captured_at: str | None,
) -> tuple[object, int]:
    # Strings already in config are borrowed. Only transformations that can
    # create new contents need capacity. Freeze those references before checking
    # admission so a later config replacement cannot exceed the checked bound.
    defaults = {
        "SPOT_IP": "", "SPOT_MODEL_INFO": "", "SPOT_APP_MODE": "",
        "SPOT_LOW_SIGNAL_COMPARATOR": "", "SPOT_LOW_SIGNAL_CONFIG_SOURCE": "",
        "SPOT_CONFIG_VERIFIED_AT": "", "SPOT_CONFIG_VERIFIED_BY": "",
        "SPOT_CONFIG_VERIFIED_FINGERPRINT_SHA256": "",
        "SPOT_DIAGNOSTICS_COLLECTION_MODE": "async_fact_only",
    }
    texts: dict[str, str] = {}

    def text_value(value: object, default: str = "") -> str:
        if value is None:
            return default
        if type(value) is not str:
            # Arbitrary __str__ code cannot have a pre-allocation content bound.
            raise ValueError("snapshot_text_requires_plain_string")
        return value or default

    def strip_capacity(value: str) -> int:
        return 4 * len(value) if value and (value[0].isspace() or value[-1].isspace()) else 0

    for name, default in defaults.items():
        texts[name] = text_value(getattr(config_source, name, default), default)
    status = text_value(device_readback_status, "not_attempted")
    device_hash = text_value(device_fingerprint_sha256)
    text_value(captured_at)
    capacity = 128  # Two distinct 64-character SHA256 outputs, shared thereafter.
    capacity += sum(strip_capacity(value) for value in texts.values())
    capacity += strip_capacity(status) + strip_capacity(device_hash)
    # CPython Unicode lower can expand to three code points, four bytes each.
    capacity += 12 * (len(texts["SPOT_LOW_SIGNAL_COMPARATOR"]) + len(status))
    # UTC normalization: slice/concat and isoformat/replace, plus conservative
    # invalid-fromisoformat diagnostic repr/message contents (<=10 chars/input).
    # Object headers, allocator scratch and RSS are deliberately not claimed.
    capacity += 96 * len(texts["SPOT_CONFIG_VERIFIED_AT"]) + 512
    if not captured_at:
        capacity += 64  # Two <=32-character datetime isoformat/replace strings.
    return _SnapshotTextSource(config_source, texts), capacity


def validate_sha256(value: Any) -> str | None:
    if not isinstance(value, str):
        return None
    normalized = value.strip()
    if _SHA256_PATTERN.fullmatch(normalized) is None:
        return None
    return normalized


def compute_settings_file_sha256(
    path: Path | str | None, *,
    payload_reservation: Callable[[int], ContextManager[None]] | None = None,
    payload_byte_limit: int = sys.maxsize,
) -> str:
    """Hash canonical settings while excluding the attestation fields themselves.

    Excluding attestation keys prevents a circular fingerprint: writing the approved
    fingerprint into config.ini must not alter the value being approved.

    When budgeted, reserve the bounded read and decoded source text before
    opening the file. Canonical normalization has its own workspace and shares
    repeated DEFAULT keys/values. Parser text, including malformed-input
    diagnostics, has a separate conservative workspace. Python object and
    decoder/allocator overhead remain outside these content reservations.
    """
    if path is None:
        return ""
    config_path = Path(path)
    raw = b""
    text: str | None = None
    parser: configparser.ConfigParser | None = None
    canonical: dict[str, dict[str, str]] = {}
    sort_keys: dict[str, str] = {}
    normalized_keys: dict[str, str] = {}
    normalized_values: dict[str, str] = {}
    values: dict[str, str] = {}
    section = key = value = normalized_section = normalized_key = ""
    with ExitStack() as workspace:
        try:
            if payload_reservation is not None:
                try:
                    source_size = config_path.stat().st_size
                except OSError:
                    return ""
                # One extra byte detects growth without an unbounded read.
                # The supported decoders produce <= one code point per input
                # byte; Python character contents use at most four bytes.
                source_workspace = 5 * (source_size + 1)
                if source_workspace > payload_byte_limit:
                    raise PayloadBudgetExceeded("settings_source_byte_limit")
                workspace.enter_context(payload_reservation(source_workspace))
            try:
                if payload_reservation is None:
                    raw = config_path.read_bytes()
                else:
                    with config_path.open("rb", buffering=0) as source:
                        raw = source.read(source_size + 1)
                    if len(raw) != source_size:
                        raise ValueError("settings_source_size_changed")
            except OSError:
                return ""  # Preserve the existing unreadable-settings contract.

            for encoding in ("utf-8-sig", "utf-8", "cp949", "euc-kr"):
                try:
                    text = raw.decode(encoding)
                    break
                except UnicodeDecodeError:
                    continue
            if text is None:
                return ""

            if payload_reservation is not None:
                # CPython ConfigParser, interpolation disabled: up to twelve
                # text-sized string/buffer contents at four bytes/character.
                # Diagnostics can retain repr lines plus three message copies.
                # repr expands a character by <=10; line framing adds quotes,
                # punctuation and the decimal line number. This is capacity,
                # not measured RSS; keep it until parser/frame cleanup finishes.
                parser_lines = text.count("\n") + 1
                diagnostic_chars = 128 + 10 * len(text) + (len(str(parser_lines)) + 14) * parser_lines
                parser_workspace = 48 * len(text) + 16 * diagnostic_chars
                if parser_workspace > payload_byte_limit:
                    raise PayloadBudgetExceeded("settings_parser_byte_limit")
                workspace.enter_context(payload_reservation(parser_workspace))
            parser = configparser.ConfigParser(interpolation=None)
            parser.optionxform = str
            try:
                with io.StringIO(text) as settings_source:
                    parser.read_file(settings_source, source="<string>")
            except configparser.Error as exc:
                # Invalid input may leave parser/StringIO aliases in a finished
                # frame. Do not wait for cyclic GC to release those contents.
                traceback.clear_frames(exc.__traceback__)
                return ""

            if payload_reservation is not None:
                # Per unique source character: two casefold copies <= 12 bytes
                # each, plus a strip temporary <= 4. Values need at most 4.
                # Cache DEFAULT normalization so inherited references do not
                # turn the source-linear bound into sections * defaults.
                normalization_workspace = 28 * len(text)
                if normalization_workspace > payload_byte_limit:
                    raise PayloadBudgetExceeded("settings_normalization_byte_limit")
                workspace.enter_context(payload_reservation(normalization_workspace))
            for section in parser.sections():
                if section not in sort_keys:
                    sort_keys[section] = section.casefold()
                    normalized_keys[section] = section.strip().casefold()
                for key, value in parser.items(section, raw=True):
                    if key not in sort_keys:
                        sort_keys[key] = key.casefold()
                        normalized_keys[key] = key.strip().casefold()
            for section in sorted(parser.sections(), key=sort_keys.__getitem__):
                normalized_section = normalized_keys[section]
                values = {}
                for key, value in sorted(parser.items(section, raw=True), key=lambda item: sort_keys[item[0]]):
                    normalized_key = normalized_keys[key]
                    if (normalized_section, normalized_key) in _ATTESTATION_CONFIG_KEYS:
                        continue
                    if any(part in normalized_key for part in _SENSITIVE_CONFIG_KEY_PARTS):
                        continue
                    if value not in normalized_values:
                        normalized_values[value] = str(value).strip()
                    values[normalized_key] = normalized_values[value]
                canonical[normalized_section] = values
            return compute_spot_config_fingerprint(
                canonical, payload_reservation=payload_reservation, payload_byte_limit=payload_byte_limit)
        except Exception as exc:
            # A downstream preflight/hash error can retain detached containers
            # in finished frames. Drop those references before returning credit.
            traceback.clear_frames(exc.__traceback__)
            raise
        finally:
            # Ordinary downstream errors may retain this frame. Release our
            # raw/text references before ExitStack returns their reservation.
            raw = b""
            text = None
            canonical.clear()
            sort_keys.clear()
            normalized_keys.clear()
            normalized_values.clear()
            values.clear()
            section = key = value = normalized_section = normalized_key = ""
            if parser is not None:
                # SectionProxy objects form cycles with the parser. Its public
                # clear() excludes DEFAULT, so both stores need explicit cleanup.
                parser.clear()
                parser[parser.default_section].clear()
                parser = None


def build_spot_config_fingerprint_payload(
    config_source: object,
    *,
    runtime_git_commit: str | None,
    settings_file_sha256: str,
) -> dict[str, Any]:
    return {
        "spot_config_revision": SPOT_CONFIG_REVISION,
        "build_git_commit": validate_git_commit(runtime_git_commit) or "",
        "settings_file_sha256": validate_sha256(settings_file_sha256) or "",
        "spot_ip": _text_attr(config_source, "SPOT_IP"),
        "spot_model_info": _text_attr(config_source, "SPOT_MODEL_INFO"),
        "spot_app_mode": _text_attr(config_source, "SPOT_APP_MODE"),
        "spot_range_min_c": _finite_float_attr(config_source, "SPOT_RANGE_MIN_C"),
        "spot_range_max_c": _finite_float_attr(config_source, "SPOT_RANGE_MAX_C"),
        "spot_analog_4ma_c": _finite_float_attr(config_source, "SPOT_ANALOG_4MA_C"),
        "spot_analog_20ma_c": _finite_float_attr(config_source, "SPOT_ANALOG_20MA_C"),
        "low_signal_alarm_enabled": _bool_attr(config_source, "SPOT_LOW_SIGNAL_ALARM_ENABLED"),
        "low_signal_threshold_pc": _finite_float_attr(config_source, "SPOT_LOW_SIGNAL_THRESHOLD_PC"),
        "low_signal_comparator": _text_attr(config_source, "SPOT_LOW_SIGNAL_COMPARATOR").lower(),
        "low_signal_comparator_configured_verified": _bool_attr(
            config_source, "SPOT_LOW_SIGNAL_COMPARATOR_VERIFIED"
        ),
        "peak_picker_enabled": _bool_attr(config_source, "SPOT_PEAK_PICKER_ENABLED"),
        "limiter_enabled": _bool_attr(config_source, "SPOT_LIMITER_ENABLED"),
        "averager_enabled": _bool_attr(config_source, "SPOT_AVERAGER_ENABLED"),
        "modemaster_enabled": _bool_attr(config_source, "SPOT_MODEMASTER_ENABLED"),
        "ratio_raw_enabled": _bool_attr(config_source, "SPOT_RATIO_RAW_ENABLED"),
        "window_obscuration_pc": _finite_float_attr(config_source, "SPOT_WINDOW_OBSCURATION_PC"),
        "focus_mm": _finite_float_attr(config_source, "SPOT_FOCUS_MM"),
        "diagnostics_collection_mode": _text_attr(
            config_source, "SPOT_DIAGNOSTICS_COLLECTION_MODE", "async_fact_only"
        ),
    }


def compute_spot_config_fingerprint(
    payload: Mapping[str, Any], *,
    payload_reservation: Callable[[int], ContextManager[None]] | None = None,
    payload_byte_limit: int = sys.maxsize,
) -> str:
    """Preserve canonical bytes while reserving JSON text and UTF-8 contents.

    Source strings remain shared; parser/container/encoder allocator overhead
    is separate from this serialized-payload reservation.
    """
    prepared = dict(payload)
    reserved_bytes = 0
    if payload_reservation is not None:
        prepared, _, characters, _ = prepare_json_payload(
            prepared, payload_byte_limit, allow_nan=True, ensure_ascii=True)
        # Default separators used by preflight are at least as long as the
        # compact canonical separators. Both generated copies are ASCII.
        reserved_bytes = 2 * characters
    reservation = payload_reservation(reserved_bytes) if payload_reservation is not None else nullcontext()
    content = ""
    encoded = b""
    with reservation:
        try:
            content = json.dumps(prepared, sort_keys=True, separators=(",", ":"))
            encoded = content.encode("utf-8")
            return hashlib.sha256(encoded).hexdigest()
        finally:
            # Clear owned payloads before returning credit, including ordinary
            # errors whose traceback may keep this frame alive in the caller.
            content = ""
            encoded = b""


def build_spot_configuration_snapshot(
    config_source: object,
    *,
    runtime_git_commit: str | None,
    captured_at: str | None = None,
    device_readback_status: str = "not_supported",
    device_fingerprint_sha256: str | None = None,
    payload_reservation: Callable[[int], ContextManager[None]] | None = None,
    payload_byte_limit: int = sys.maxsize,
    content_resources: ExitStack | None = None,
) -> dict[str, Any]:
    """Build the snapshot, optionally keeping new text credit in the caller.

    A content_resources owner must drop snapshot/container/exception aliases
    before closing its stack. Without it, the existing callback covers helper
    workspace only, not returned contents or an API consumer's lifetime.
    """
    if content_resources is not None:
        if payload_reservation is None:
            raise ValueError("snapshot_content_reservation_required")
        config_source, content_capacity = _snapshot_content_capacity(
            config_source, device_readback_status, device_fingerprint_sha256, captured_at)
        if content_capacity > payload_byte_limit:
            raise PayloadBudgetExceeded("snapshot_content_byte_limit")
        content_resources.enter_context(payload_reservation(content_capacity))
    settings_hash = compute_settings_file_sha256(
        getattr(config_source, "CONFIG_PATH", None), payload_reservation=payload_reservation,
        payload_byte_limit=payload_byte_limit)
    fingerprint_payload = build_spot_config_fingerprint_payload(
        config_source,
        runtime_git_commit=runtime_git_commit,
        settings_file_sha256=settings_hash,
    )
    fingerprint = compute_spot_config_fingerprint(
        fingerprint_payload, payload_reservation=payload_reservation, payload_byte_limit=payload_byte_limit)
    requested = _bool_attr(config_source, "SPOT_CONFIG_OPERATOR_VERIFIED")
    verified_at = _valid_utc_timestamp(_text_attr(config_source, "SPOT_CONFIG_VERIFIED_AT"))
    verified_by = _valid_operator_id(_text_attr(config_source, "SPOT_CONFIG_VERIFIED_BY"))
    verified_fingerprint = validate_sha256(
        getattr(config_source, "SPOT_CONFIG_VERIFIED_FINGERPRINT_SHA256", None)
    )
    readback_status = str(device_readback_status or "not_attempted").strip().lower()
    if readback_status not in DEVICE_CONFIG_READBACK_STATUSES:
        readback_status = "error"
    device_fingerprint = validate_sha256(device_fingerprint_sha256)
    if readback_status == "matched":
        if device_fingerprint is None:
            readback_status = "partial"
        elif not hmac.compare_digest(device_fingerprint, fingerprint):
            readback_status = "mismatch"

    fingerprint_matches = bool(
        verified_fingerprint and hmac.compare_digest(verified_fingerprint, fingerprint)
    )
    build_commit_valid = bool(fingerprint_payload["build_git_commit"])
    attestation_metadata_valid = bool(
        verified_at and verified_by and verified_fingerprint and build_commit_valid
    )
    readback_allows_verification = readback_status not in _BLOCKING_READBACK_STATUSES
    effective_verified = bool(
        requested
        and attestation_metadata_valid
        and fingerprint_matches
        and readback_allows_verification
    )

    drift_fields: list[str] = []
    if requested and not (verified_at and verified_by and verified_fingerprint):
        drift_fields.append("config_attestation_metadata")
    if requested and not build_commit_valid:
        drift_fields.append("build_git_commit")
    elif requested and verified_fingerprint and not fingerprint_matches:
        drift_fields.append("spot_config_fingerprint_sha256")
    if readback_status in _BLOCKING_READBACK_STATUSES:
        drift_fields.append("device_config_readback_status")

    if effective_verified:
        attestation_status = "verified"
    elif not requested:
        attestation_status = "not_requested"
    elif not attestation_metadata_valid:
        attestation_status = "invalid_metadata"
    elif not fingerprint_matches:
        attestation_status = "fingerprint_mismatch"
    else:
        attestation_status = "device_readback_blocked"

    snapshot = dict(fingerprint_payload)
    snapshot.update(
        {
            "low_signal_comparator_verified": bool(
                fingerprint_payload["low_signal_comparator_configured_verified"]
                and effective_verified
            ),
            "low_signal_config_source": _text_attr(config_source, "SPOT_LOW_SIGNAL_CONFIG_SOURCE"),
            "config_source": "runtime_config_attestation",
            "config_captured_at": captured_at or _utc_now_iso(),
            "config_operator_verified_requested": requested,
            "config_operator_verified": effective_verified,
            "config_attestation_status": attestation_status,
            "spot_config_fingerprint_sha256": fingerprint,
            "spot_config_verified_at": verified_at,
            "spot_config_verified_by": verified_by,
            "spot_config_verified_fingerprint_sha256": verified_fingerprint or "",
            "device_config_readback_status": readback_status,
            "device_config_fingerprint_sha256": device_fingerprint or "",
            "config_drift_detected": bool(drift_fields),
            "config_drift_fields": drift_fields,
            "spot_ratio_raw_enabled": fingerprint_payload["ratio_raw_enabled"],
        }
    )
    return snapshot


def _text_attr(config_source: object, name: str, default: str = "") -> str:
    return str(getattr(config_source, name, default) or default).strip()


def _bool_attr(config_source: object, name: str) -> bool:
    return bool(getattr(config_source, name, False))


def _finite_float_attr(config_source: object, name: str) -> float | None:
    value = getattr(config_source, name, None)
    if value is None or isinstance(value, bool):
        return None
    try:
        parsed = float(value)
    except (TypeError, ValueError):
        return None
    return parsed if math.isfinite(parsed) else None


def _valid_utc_timestamp(value: str) -> str:
    if not value:
        return ""
    candidate = value[:-1] + "+00:00" if value.endswith("Z") else value
    try:
        parsed = datetime.fromisoformat(candidate)
    except ValueError:
        return ""
    if parsed.tzinfo is None or parsed.utcoffset() != timezone.utc.utcoffset(parsed):
        return ""
    return parsed.astimezone(timezone.utc).isoformat().replace("+00:00", "Z")


def _valid_operator_id(value: str) -> str:
    if _OPERATOR_ID_PATTERN.fullmatch(value) is None:
        return ""
    return value


def _utc_now_iso() -> str:
    return datetime.now(timezone.utc).isoformat().replace("+00:00", "Z")
