"""Public identity for an applied CSV writer configuration."""

import hashlib
import json
import re
from dataclasses import dataclass
from typing import Any, Mapping

from backend.FacilityData.freshness import finite_number
from backend.version import validate_git_commit


CSV_PERSISTENCE_IDENTITY_VERSION = "CSV_PERSISTENCE_IDENTITY_V1"
CSV_PERSISTENCE_SETTINGS_SOURCE = "applied_csv_writer_config"
CSV_PERSISTENCE_IDENTITY_WORKSPACE = 4096
TEMPERATURE_PERSISTENCE_IDENTITY_VERSION = "SPOT_TEMPERATURE_PERSISTENCE_IDENTITY_V1"
TEMPERATURE_PERSISTENCE_IDENTITY_SOURCE = "applied_temperature_observation_config"
TEMPERATURE_PERSISTENCE_IDENTITY_ROW_KEY = "temperature_persistence_identity_sha256"
_TEMPERATURE_BOOLEAN_SETTINGS = ("low_signal_alarm_enabled", "low_signal_comparator_verified")
_TEMPERATURE_NUMERIC_SETTINGS = ("low_signal_threshold_pc", "spot_range_min_c", "spot_range_max_c")
_TEMPERATURE_SETTINGS_FIELDS = {*_TEMPERATURE_BOOLEAN_SETTINGS, *_TEMPERATURE_NUMERIC_SETTINGS, "low_signal_comparator"}
_TEMPERATURE_IDENTITY_FIELDS = {"contract_version", "settings_source", "build_git_commit",
                                "observation_key", "settings_fingerprint_sha256", "settings"}
_OBSERVATION_KEY = re.compile(r"[A-Za-z0-9_.-]{1,80}:[1-9][0-9]{0,18}")
IMAGE_PERSISTENCE_IDENTITY_VERSION = "SPOT_IMAGE_PERSISTENCE_IDENTITY_V1"
IMAGE_PERSISTENCE_IDENTITY_SOURCE = "applied_image_capture_config"
IMAGE_PERSISTENCE_IDENTITY_WORKSPACE = 4096
_IMAGE_IDENTITY_FIELDS = {"contract_version", "settings_source", "build_git_commit", "capture_id",
                          "config_generation", "settings_fingerprint_sha256", "settings"}
_IMAGE_SETTINGS_FIELDS = {"mode", "max_bytes", "min_interval_sec", "retention_days",
                          "link_to_observation", "link_stale_threshold_ms"}
_SETTINGS_FIELDS = {
    "auto_save", "required_sinks", "sidecar_enabled", "v1_header_sha256",
    "v2_schema_version", "v2_column_sha256", "v2_operational_fields_enabled",
    "v2_temperature_hardening_enabled", "flush_interval_ms",
}
_IDENTITY_FIELDS = {
    "contract_version", "settings_source", "producer_instance_id", "config_generation",
    "build_git_commit", "settings_fingerprint_sha256", "settings",
}
_SHA256 = re.compile(r"[0-9a-f]{64}")
_LABEL = re.compile(r"[A-Za-z0-9_.-]{1,80}")


def _fingerprint(value: Any) -> str:
    return hashlib.sha256(json.dumps(value, sort_keys=True, separators=(",", ":"), allow_nan=False).encode()).hexdigest()


def build_csv_persistence_identity(
    *, producer: str, generation: int, build_commit: str | None, auto_save: bool,
    required_sinks: tuple[str, ...], sidecar_enabled: bool, v1_header: tuple[str, ...],
    v2_schema_version: str, v2_column_sha256: str, v2_operational_fields_enabled: bool,
    v2_temperature_hardening_enabled: bool, flush_interval_ms: int,
) -> dict[str, Any]:
    writes_v2 = "csv_v2" in required_sinks
    settings = {
        "auto_save": auto_save,
        "required_sinks": list(required_sinks),
        "sidecar_enabled": sidecar_enabled,
        "v1_header_sha256": _fingerprint(v1_header) if "csv_v1" in required_sinks else None,
        "v2_schema_version": v2_schema_version if writes_v2 else None,
        "v2_column_sha256": v2_column_sha256 if writes_v2 else None,
        "v2_operational_fields_enabled": v2_operational_fields_enabled if writes_v2 else None,
        "v2_temperature_hardening_enabled": v2_temperature_hardening_enabled if writes_v2 else None,
        "flush_interval_ms": flush_interval_ms,
    }
    return {
        "contract_version": CSV_PERSISTENCE_IDENTITY_VERSION,
        "settings_source": CSV_PERSISTENCE_SETTINGS_SOURCE,
        "producer_instance_id": producer,
        "config_generation": generation,
        "build_git_commit": validate_git_commit(build_commit),
        "settings_fingerprint_sha256": _fingerprint(settings),
        "settings": settings,
    }


def _is_sha256(value: Any) -> bool:
    return isinstance(value, str) and _SHA256.fullmatch(value) is not None


def temperature_persistence_identity(snapshot: Mapping[str, Any]) -> dict[str, Any] | None:
    """Project only settings captured with this observation, never live config."""
    producer, sequence = snapshot.get("spot_service_instance_id"), snapshot.get("spot_poll_seq")
    if (snapshot.get("config_source") != "runtime_config_attestation"
            or not _TEMPERATURE_SETTINGS_FIELDS <= snapshot.keys()
            or not isinstance(producer, str) or _LABEL.fullmatch(producer) is None
            or type(sequence) is not int or not 0 < sequence < 10**19):
        return None
    settings = {field: snapshot[field] for field in _TEMPERATURE_SETTINGS_FIELDS}
    if settings["low_signal_comparator"] not in ("lt", "lte"):
        settings["low_signal_comparator"] = None
    if not _valid_temperature_settings(settings):
        return None
    return {
        "contract_version": TEMPERATURE_PERSISTENCE_IDENTITY_VERSION,
        "settings_source": TEMPERATURE_PERSISTENCE_IDENTITY_SOURCE,
        "build_git_commit": validate_git_commit(snapshot.get("build_git_commit")),
        "observation_key": f"{producer}:{sequence}",
        "settings_fingerprint_sha256": _fingerprint(settings),
        "settings": settings,
    }


def _valid_temperature_settings(settings: Any) -> bool:
    return (
        isinstance(settings, dict) and set(settings) == _TEMPERATURE_SETTINGS_FIELDS
        and all(type(settings[field]) is bool for field in _TEMPERATURE_BOOLEAN_SETTINGS)
        and all(value is None or (type(value) in (int, float) and finite_number(value) is not None)
                for value in (settings[field] for field in _TEMPERATURE_NUMERIC_SETTINGS))
        and settings["low_signal_comparator"] in (None, "lt", "lte")
    )


def temperature_persistence_identity_digest(value: Any) -> str | None:
    if (not isinstance(value, dict) or set(value) != _TEMPERATURE_IDENTITY_FIELDS
            or value["contract_version"] != TEMPERATURE_PERSISTENCE_IDENTITY_VERSION
            or value["settings_source"] != TEMPERATURE_PERSISTENCE_IDENTITY_SOURCE
            or not isinstance(value["observation_key"], str)
            or _OBSERVATION_KEY.fullmatch(value["observation_key"]) is None
            or not _valid_temperature_settings(value["settings"])):
        return None
    commit = value["build_git_commit"]
    if commit is not None and (not isinstance(commit, str) or validate_git_commit(commit) != commit):
        return None
    if value["settings_fingerprint_sha256"] != _fingerprint(value["settings"]):
        return None
    return _fingerprint(value)


@dataclass(frozen=True, slots=True)
class ImagePersistenceIdentity:
    capture_id: str
    config_generation: int
    build_git_commit: str | None
    mode: str
    max_bytes: int
    min_interval_sec: float
    retention_days: int
    link_to_observation: bool
    link_stale_threshold_ms: float

    def public_fields(self) -> dict[str, Any]:
        settings = {name: getattr(self, name) for name in _IMAGE_SETTINGS_FIELDS}
        return {"contract_version": IMAGE_PERSISTENCE_IDENTITY_VERSION,
                "settings_source": IMAGE_PERSISTENCE_IDENTITY_SOURCE,
                "capture_id": self.capture_id, "config_generation": self.config_generation,
                "build_git_commit": validate_git_commit(self.build_git_commit),
                "settings_fingerprint_sha256": _fingerprint(settings), "settings": settings}


def image_persistence_identity_digest(value: Any) -> str | None:
    if (not isinstance(value, dict) or set(value) != _IMAGE_IDENTITY_FIELDS
            or value["contract_version"] != IMAGE_PERSISTENCE_IDENTITY_VERSION
            or value["settings_source"] != IMAGE_PERSISTENCE_IDENTITY_SOURCE
            or not isinstance(value["capture_id"], str) or _LABEL.fullmatch(value["capture_id"]) is None
            or type(value["config_generation"]) is not int or not 0 < value["config_generation"] < 2**63):
        return None
    commit = value["build_git_commit"]
    if commit is not None and (not isinstance(commit, str) or validate_git_commit(commit) != commit):
        return None
    settings = value["settings"]
    if (not isinstance(settings, dict) or set(settings) != _IMAGE_SETTINGS_FIELDS
            or settings["mode"] not in ("all", "event", "interval")
            or type(settings["max_bytes"]) is not int or not 0 < settings["max_bytes"] < 2**63
            or type(settings["retention_days"]) is not int or not 0 <= settings["retention_days"] < 2**63
            or type(settings["link_to_observation"]) is not bool
            or any(type(number) not in (int, float) or finite_number(number) is None or number < 0
                   for number in (settings["min_interval_sec"], settings["link_stale_threshold_ms"]))
            or value["settings_fingerprint_sha256"] != _fingerprint(settings)):
        return None
    return _fingerprint(value)


def is_csv_persistence_identity(value: Any) -> bool:
    if (not isinstance(value, dict) or set(value) != _IDENTITY_FIELDS
            or value["contract_version"] != CSV_PERSISTENCE_IDENTITY_VERSION
            or value["settings_source"] != CSV_PERSISTENCE_SETTINGS_SOURCE
            or not isinstance(value["producer_instance_id"], str)
            or _LABEL.fullmatch(value["producer_instance_id"]) is None
            or type(value["config_generation"]) is not int or value["config_generation"] < 0):
        return False
    commit = value["build_git_commit"]
    if commit is not None and (not isinstance(commit, str) or validate_git_commit(commit) != commit):
        return False
    settings = value["settings"]
    if (not isinstance(settings, dict) or set(settings) != _SETTINGS_FIELDS
            or type(settings["auto_save"]) is not bool or type(settings["sidecar_enabled"]) is not bool
            or type(settings["flush_interval_ms"]) is not int or settings["flush_interval_ms"] <= 0
            or settings["required_sinks"] not in ([], ["csv_v1"], ["csv_v2"], ["csv_v1", "csv_v2"])):
        return False
    sinks = settings["required_sinks"]
    if bool(sinks) != settings["auto_save"]:
        return False
    if "csv_v1" in sinks:
        if not _is_sha256(settings["v1_header_sha256"]):
            return False
    elif settings["v1_header_sha256"] is not None:
        return False
    schema, columns = settings["v2_schema_version"], settings["v2_column_sha256"]
    operational, hardening = settings["v2_operational_fields_enabled"], settings["v2_temperature_hardening_enabled"]
    if "csv_v2" in sinks:
        if (not isinstance(schema, str) or _LABEL.fullmatch(schema) is None
                or not _is_sha256(columns) or type(operational) is not bool or type(hardening) is not bool):
            return False
    elif any(field is not None for field in (schema, columns, operational, hardening)):
        return False
    return value["settings_fingerprint_sha256"] == _fingerprint(settings)
