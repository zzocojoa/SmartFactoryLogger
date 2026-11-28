from __future__ import annotations

import csv
import codecs
import hashlib
import json
import math
import os
import sqlite3
import stat
import threading
import time
import traceback
from datetime import datetime, timezone
from fnmatch import fnmatch
import re
from collections import Counter
from collections.abc import Iterable, Mapping
from contextlib import ExitStack, contextmanager, nullcontext
from dataclasses import InitVar, dataclass, field
import io
from pathlib import Path
from typing import Any, Callable, ContextManager, Iterator, Literal, NoReturn, Optional
from uuid import uuid4

from backend.FacilityData.metadata_publication import MetadataFile
from backend.FacilityData.fact_output_content import fact_output_payload_digest
from backend.FacilityData.persistence_identity import (
    TEMPERATURE_PERSISTENCE_IDENTITY_ROW_KEY, temperature_persistence_identity, temperature_persistence_identity_digest,
)
from backend.FacilityData.persistence_payload import PayloadBudgetExceeded, csv_parser_field_limit, encode_json_payload, prepare_json_payload
from backend.FacilityData.persistence_payload import csv_record_sizes as _csv_record_sizes
from backend.FacilityData.spot_low_signal import (
    LOW_SIGNAL_ALARM_BIT,
    LOW_SIGNAL_COMPARATORS,
    derive_low_signal_evidence,
)
from backend.FacilityData.spot_diagnostics import (
    SPOT_DIAGNOSTIC_OUTPUT_FIELDS,
    parse_diagnostics_field_status,
    parse_diagnostics_missing_fields,
)


from backend.FacilityData.freshness import (
    clock_domain_id, finite_number, spot_poll_duration_output, spot_poll_duration_metadata,
)

SPOT_OBSERVATION_FACT_SCHEMA_VERSION = "1.4.0"
SPOT_OBSERVATION_FACT_V1_3_0_SCHEMA_VERSION = "1.3.0"
SPOT_OBSERVATION_FACT_V1_2_1_SCHEMA_VERSION = "1.2.1"
SPOT_OBSERVATION_FACT_FILENAME = "spot_observation_fact.csv"
_FACT_SEGMENT_FILENAME = re.compile(r"spot_observation_fact\.part-([0-9]{8})\.csv")
FACT_STARTUP_SEGMENT_BYTES = 16 * 1024**2
_SPOT_OBSERVATION_FACT_FILE_LOCK = threading.Lock()
_MANIFEST_SQL_BATCH_SIZE = 4096
FACT_SPOOL_RECOVERY_ROW_LIMIT = 20
FACT_SPOOL_RECOVERY_BYTE_LIMIT = 1024**2
FACT_SPOOL_PENDING_BYTE_LIMIT = 64 * 1024**2
FACT_SPOOL_SEGMENT_BYTE_LIMIT = 4 * 1024**2
FACT_DIGEST_BUFFER_BYTES = 4096
_SUMMARY_UTF8_ENCODING = "utf-8"
_SUMMARY_UTF8_ERROR_REASONS = {
    "invalid start byte": "invalid start byte",
    "invalid continuation byte": "invalid continuation byte",
    "unexpected end of data": "unexpected end of data",
}
_SUMMARY_UTF8_INPUT_RELEASED_NOTE = (
    "Runtime summary decoder input released; positions refer to its decoder chunk; original CSV retained."
)


class FactPayloadBudgetExceeded(RuntimeError):
    def __init__(self, reason: str):
        super().__init__(reason)
        self.reason = reason


def _csv_output_reservation(fact: Mapping[str, str]) -> int:
    row = _csv_record_sizes(fact.get(column, "") for column in SPOT_OBSERVATION_FACT_COLUMNS)
    header = _csv_record_sizes(SPOT_OBSERVATION_FACT_COLUMNS)
    # CPython 3.12 _csv.c grows a UCS4 record in 32768-character blocks.
    # Cover the old/new buffer during growth, the final Unicode record and
    # UTF-8 encoding/BOM copies. Header bytes may still be buffered by the file.
    record_buffer = max((characters // 32768 + 1) * 32768 * 4
                        for characters, _, _ in (row, header))
    text_and_encoded = max(characters * width + 2 * encoded
                           for characters, encoded, width in (row, header))
    return 2 * record_buffer + text_and_encoded + header[1] + 3 + io.DEFAULT_BUFFER_SIZE
FACT_SPOOL_STORAGE_VERSION = 1
LOW_SIGNAL_ALARM_BIT_MASK = LOW_SIGNAL_ALARM_BIT
SPOT_DIAGNOSTIC_EVIDENCE_CODES = frozenset(
    {
        "actuator_position_changed",
        "actuator_scanning",
        "alarm_low_signal",
        "detector_below_measurement_range",
        "measurement_range_configured",
        "peak_picker_off_mode_reset_configured",
        "signal_at_or_above_configured_threshold",
        "signal_below_configured_threshold_alarm_disabled",
        "signal_below_threshold",
        "signalpc_present_comparator_unverified",
        "signalpc_present_threshold_unknown",
        "target_absent_verified",
        "target_out_of_fov_evidence",
    }
)
SPOT_DIAGNOSTIC_FACT_FIELDS = (
    "alarmstatus",
    "signalpc",
    "d1temperature",
    "d2temperature",
    "e1out",
    "e2out",
    "itemperature",
    "appnumber",
    "instrument_info",
    "peak_picker_enabled",
    "peak_picker_threshold",
    "peak_picker_off_delay_ms",
    "peak_picker_off_mode",
    "actuator_position",
    "actuator_scan_state",
    "actuator_peak_found",
)
SPOT_OBSERVATION_FACT_V1_2_1_COLUMNS = [
    "spot_observation_fact_schema_version",
    "spot_observation_key",
    "spot_service_instance_id",
    "spot_poll_seq",
    "spot_observation_seq",
    "spot_poll_status",
    "spot_raw_validity",
    "spot_device_status_code",
    "spot_temperature_raw",
    "spot_raw_payload_hash",
    "spot_error_code",
    "spot_http_status_code",
    "spot_response_length_bytes",
    "spot_raw_payload_truncated",
    "spot_raw_payload_encoding",
    "spot_last_poll_started_at",
    "spot_last_poll_completed_at",
    "spot_poll_duration_ms",
    "diagnostics_captured_at",
    "diagnostics_capture_status",
    "diagnostics_age_ms",
    "spot_diagnostic_evidence_codes",
    "alarmstatus",
    "signalpc",
    "d1temperature",
    "d2temperature",
    "e1out",
    "e2out",
    "itemperature",
    "appnumber",
    "instrument_info",
    "peak_picker_enabled",
    "peak_picker_threshold",
    "peak_picker_off_delay_ms",
    "peak_picker_off_mode",
    "actuator_position",
    "actuator_scan_state",
    "actuator_peak_found",
    "low_signal_alarm_enabled",
    "low_signal_threshold_pc",
    "low_signal_comparator",
    "low_signal_comparator_verified",
    "spot_app_mode",
    "spot_range_min_c",
    "spot_range_max_c",
    "window_obscuration_pc",
    "focus_mm",
]
_SPOT_OBSERVATION_FACT_EVIDENCE_INDEX = SPOT_OBSERVATION_FACT_V1_2_1_COLUMNS.index(
    "spot_diagnostic_evidence_codes"
)
SPOT_OBSERVATION_FACT_V1_3_0_COLUMNS = [
    *SPOT_OBSERVATION_FACT_V1_2_1_COLUMNS[:_SPOT_OBSERVATION_FACT_EVIDENCE_INDEX],
    "diagnostics_snapshot_id",
    "diagnostics_source_poll_seq",
    "diagnostics_binding_status",
    "diagnostics_missing_fields",
    "diagnostics_field_status_json",
    "diagnostics_source",
    SPOT_OBSERVATION_FACT_V1_2_1_COLUMNS[_SPOT_OBSERVATION_FACT_EVIDENCE_INDEX],
    "evidence_provenance_json",
    *SPOT_OBSERVATION_FACT_V1_2_1_COLUMNS[_SPOT_OBSERVATION_FACT_EVIDENCE_INDEX + 1 :],
]
_DURATION_INDEX = SPOT_OBSERVATION_FACT_V1_3_0_COLUMNS.index("spot_poll_duration_ms") + 1
SPOT_OBSERVATION_FACT_COLUMNS = [*SPOT_OBSERVATION_FACT_V1_3_0_COLUMNS[:_DURATION_INDEX],
                                 "spot_poll_duration_status", *SPOT_OBSERVATION_FACT_V1_3_0_COLUMNS[_DURATION_INDEX:]]
SPOT_OBSERVATION_FACT_MANIFEST_DIAGNOSTIC_FIELDS = {
    "alarmstatus": "alarmstatus_nonblank_count",
    "signalpc": "signalpc_nonblank_count",
    "d1temperature": "d1temperature_nonblank_count",
    "d2temperature": "d2temperature_nonblank_count",
    "e1out": "e1out_nonblank_count",
    "e2out": "e2out_nonblank_count",
}
SPOT_DIAGNOSTIC_EVIDENCE_FIELDS = {
    "alarm_low_signal": "alarmstatus",
    "signal_at_or_above_configured_threshold": "signalpc",
    "signal_below_configured_threshold_alarm_disabled": "signalpc",
    "signal_below_threshold": "signalpc",
    "signalpc_present_comparator_unverified": "signalpc",
    "signalpc_present_threshold_unknown": "signalpc",
    "peak_picker_off_mode_reset_configured": "peak_picker_off_mode",
    "actuator_position_changed": "actuator_position",
    "actuator_scanning": "actuator_scan_state",
    "target_absent_verified": "target_absent_verified",
    "target_out_of_fov_evidence": "target_out_of_fov_evidence",
    "measurement_range_configured": "spot_range_min_c",
    "detector_below_measurement_range": "spot_device_status_code",
}


@dataclass(frozen=True)
class _FactAppendLocation:
    key: str
    path: Path
    device: int
    inode: int
    offset: int
    length: int
    digest: bytes
    includes_header: bool


class _FactDigestWriter:
    """Hash the exact CSV bytes without retaining another complete row copy."""

    def __init__(self, *, include_bom: bool) -> None:
        prefix = b"\xef\xbb\xbf" if include_bom else b""
        self.digest = hashlib.sha256(prefix)
        self.length = len(prefix)

    def write(self, text: str) -> int:
        payload = b""
        try:
            payload = text.encode("utf-8")
            self.digest.update(payload)
            self.length += len(payload)
            return len(text)
        finally:
            payload = b""


def _fact_content_digest(row: Mapping[str, Any]) -> bytes:
    fingerprint = _FactDigestWriter(include_bom=False)
    encoder = csv.writer(fingerprint)
    try:
        encoder.writerow(_text(row.get(column)) for column in SPOT_OBSERVATION_FACT_COLUMNS)
        return fingerprint.digest.digest()
    finally:
        del encoder


@dataclass(frozen=True, slots=True)
class FactWriteOutcome:
    """One synchronous data result, not trace/whole-event commitment.

    The successful fact and 32-byte digest share the writer's existing objects.
    Callers own this transient result under their existing payload reservation;
    the writer does not retain a last-result registry. ALREADY_COMMITTED is a
    matching-key confirmation, separate from a newly appended observation.
    NO_OUTPUT preserves the existing startup/missing-observation exclusion; it
    cannot satisfy an admitted event's required output.
    """
    state: Literal['DATA_WRITTEN', 'ALREADY_COMMITTED', 'RECOVERY_PENDING', 'UNCERTAIN', 'FAILED', 'NO_OUTPUT']
    observation_key: str
    fact: dict[str, str] | None = field(default=None, repr=False)
    content_digest: bytes | None = field(default=None, repr=False)
    output_payload_digest: bytes | None = field(default=None, repr=False)


@dataclass
class SpotObservationFactWriter:
    output_path: Path
    spool_path: Optional[Path] = None
    load_existing_keys: bool = True
    failure_count: int = 0
    write_last_error_code: str | None = field(default=None, init=False)
    spool_failure_count: int = 0
    spool_last_error_code: Optional[str] = None
    existing_fact_hash_ms: float = 0.0
    existing_fact_index_ms: float = 0.0
    payload_reservation: Callable[[int, str], ContextManager[int | None]] | None = field(default=None, repr=False)
    spool_output_recovery: Callable[[dict[str, Any]], Callable[[Mapping[str, str], bytes], None]] | None = field(
        default=None, repr=False, init=False)
    defer_initial_read: InitVar[bool] = field(default=False, kw_only=True)
    _seen_keys: dict[str, bytes] = field(default_factory=dict)
    _seen_poll_sequences: set[int] = field(default_factory=set, init=False, repr=False)
    _polls_by_service: dict[str, set[int]] = field(default_factory=dict, init=False, repr=False)
    _poll_bounds_by_service: dict[str, tuple[int, int]] = field(default_factory=dict, init=False, repr=False)
    _duplicate_key_count: int = field(default=0, init=False, repr=False)
    _invalid_identity_count: int = field(default=0, init=False, repr=False)
    invalid_input_count: int = 0
    _manifest_digest: Any = field(default_factory=hashlib.sha256, init=False, repr=False)
    _manifest_state_ready: bool = field(default=True, init=False, repr=False)
    _manifest_tracked_size: int = field(default=0, init=False, repr=False)
    _manifest_row_count: int = field(default=0, init=False, repr=False)
    _capture_status_counts: Counter[str] = field(
        default_factory=Counter,
        init=False,
        repr=False,
    )
    _binding_status_counts: Counter[str] = field(
        default_factory=Counter,
        init=False,
        repr=False,
    )
    _missing_field_counts: Counter[str] = field(
        default_factory=Counter,
        init=False,
        repr=False,
    )
    _diagnostic_field_counts: Counter[str] = field(
        default_factory=Counter,
        init=False,
        repr=False,
    )
    _evidence_code_count: int = field(default=0, init=False, repr=False)
    _provenance_code_count: int = field(default=0, init=False, repr=False)
    _spool_pending_count_cache: int | None = field(
        default=None,
        init=False,
        repr=False,
    )
    _spool_state_lock: threading.RLock = field(
        default_factory=threading.RLock,
        init=False,
        repr=False,
    )
    _spool_read_offsets: dict[Path, int] = field(default_factory=dict, init=False, repr=False)
    _spool_file_stamps: dict[Path, tuple[int, int, int, int]] = field(default_factory=dict, init=False, repr=False)
    _spool_timed_paths: set[Path] = field(default_factory=set, init=False, repr=False)
    _active_spool_segment: Path | None = field(default=None, init=False, repr=False)
    _uncertain_spool_path: Path | None = field(default=None, init=False, repr=False)
    _spool_cleanup_owner: MetadataFile | None = field(default=None, init=False, repr=False)
    _initial_read_pending: bool = field(default=False, init=False, repr=False)
    _initial_read_retryable: bool = field(default=False, init=False, repr=False)
    _initial_read_identity_known: bool = field(default=False, init=False, repr=False)
    _initial_read_identity: tuple[int, int, int, int] | None = field(default=None, init=False, repr=False)
    initialization_manual_recovery: bool = field(default=False, init=False)
    _pending_append: _FactAppendLocation | None = field(default=None, init=False, repr=False)
    _append_manual_recovery: bool = field(default=False, init=False, repr=False)

    @property
    def initialization_retryable(self) -> bool:
        return self._initial_read_retryable and not self.initialization_manual_recovery

    def __post_init__(self, defer_initial_read: bool) -> None:
        self._initial_read_pending = self.load_existing_keys and defer_initial_read
        if self._initial_read_pending:
            # Runtime owners attach their shared budget before ensure_initialized.
            self._manifest_state_ready = False
        elif self.load_existing_keys:
            self._load_manifest_state_from_output()

    def ensure_initialized(self) -> bool:
        """Create a current-schema header even when no observation has been emitted yet."""
        if self.initialization_manual_recovery:
            return False
        if self._initial_read_pending or self._initial_read_retryable:
            self._load_manifest_state_from_output()
            if self._initial_read_retryable or self.initialization_manual_recovery:
                return False
        try:
            self.output_path.parent.mkdir(parents=True, exist_ok=True)
            with _SPOT_OBSERVATION_FACT_FILE_LOCK:
                if (
                    self._manifest_state_ready
                    and self._output_size() != self._manifest_tracked_size
                ):
                    self._manifest_state_ready = False
                write_header = self._prepare_output_file_for_append()
                if write_header:
                    previous_size = self._output_size()
                    with self.output_path.open("a", encoding="utf-8-sig", newline="") as handle:
                        csv.DictWriter(handle, fieldnames=SPOT_OBSERVATION_FACT_COLUMNS).writeheader()
                    self._extend_manifest_digest(previous_size)
                return (
                    self._manifest_state_ready
                    and self._output_size() == self._manifest_tracked_size
                )
        except Exception:
            self.failure_count += 1
            return False

    def write_fact(
        self, snapshot: Mapping[str, Any], *, defer_to_spool: bool = False,
        admission: tuple[float, str] | None = None,
    ) -> Optional[dict[str, str]]:
        # Preserve the established caller contract, including None for both a
        # matching duplicate and retained recovery. New handovers use details.
        return self.write_fact_detailed(snapshot, defer_to_spool=defer_to_spool, admission=admission).fact

    def write_fact_detailed(
        self, snapshot: Mapping[str, Any], *, defer_to_spool: bool = False,
        admission: tuple[float, str] | None = None,
        output_context: Mapping[str, Any] | None = None,
    ) -> FactWriteOutcome:
        if _poll_identity(snapshot) is None and not _is_startup_pending_snapshot(snapshot):
            self.invalid_input_count += 1
            self.failure_count += 1
            return FactWriteOutcome('FAILED', '')
        fact = build_spot_observation_fact(snapshot)
        key = fact["spot_observation_key"]
        if not key:
            return FactWriteOutcome('NO_OUTPUT', key)
        try:
            output_digest = self._known_fact_payload_digest(fact)
            if output_digest is not None:
                digest = self._seen_keys.get(key)
                return FactWriteOutcome('ALREADY_COMMITTED' if digest is not None else 'UNCERTAIN',
                                        key, content_digest=digest, output_payload_digest=output_digest)
            if defer_to_spool:
                # Keep the existing recovery schedule for new arrivals.
                retained = self._spool_fact(fact, admission=admission, output_context=output_context)
                return self._spooled_write_outcome(key, retained)
            self.output_path.parent.mkdir(parents=True, exist_ok=True)
            self._flush_spool()
            output_digest = self._known_fact_payload_digest(fact)
            if output_digest is not None:
                digest = self._seen_keys.get(key)
                return FactWriteOutcome('ALREADY_COMMITTED' if digest is not None else 'UNCERTAIN',
                                        key, content_digest=digest, output_payload_digest=output_digest)
            output_digest = self._append_fact(fact)
            digest = self._seen_keys.get(key)
            return FactWriteOutcome('DATA_WRITTEN' if digest is not None and output_digest is not None else 'UNCERTAIN',
                                    key, fact, digest, output_digest)
        except FactPayloadBudgetExceeded:
            # No disk write was attempted by the refused allocation. The owner
            # records terminal failure under the admitted observation identity.
            raise
        except Exception:
            self.failure_count += 1
            retained = self._spool_fact(fact, admission=admission, output_context=output_context)
            return self._spooled_write_outcome(key, retained)

    def _spooled_write_outcome(self, key: str, retained: bool) -> FactWriteOutcome:
        # A closed spool does not confirm an uncertain main-file append. A
        # recovery may also have recorded this key before a later error; without
        # this command's content comparison, do not borrow that cached receipt.
        uncertain = (self._uncertain_spool_path is not None or self._pending_append is not None
                     or self._append_manual_recovery or key in self._seen_keys)
        if uncertain:
            return FactWriteOutcome('UNCERTAIN', key)
        return FactWriteOutcome('RECOVERY_PENDING' if retained else 'FAILED', key)

    def _known_fact_matches(self, fact: Mapping[str, str]) -> bool:
        return self._known_fact_payload_digest(fact) is not None

    def _known_fact_payload_digest(self, fact: Mapping[str, str]) -> bytes | None:
        expected = self._seen_keys.get(fact["spot_observation_key"])
        if expected is None:
            return None
        reservation = (self.payload_reservation(_csv_output_reservation(fact), "csv_output_byte_limit")
                       if self.payload_reservation is not None else nullcontext())
        with reservation:
            matches = _fact_content_digest(fact) == expected
            if matches:
                return fact_output_payload_digest(SPOT_OBSERVATION_FACT_COLUMNS, fact)
        self.write_last_error_code = "fact_content_conflict"
        self._append_manual_recovery = True
        raise RuntimeError("observation fact same ID has conflicting content")

    def _append_fact(self, fact: Mapping[str, str]) -> bytes:
        reservation = (self.payload_reservation(_csv_output_reservation(fact), "csv_output_byte_limit")
                       if self.payload_reservation is not None else nullcontext())
        with reservation:
            # The minimum existing CSV workspace covers this bounded canonical
            # hash. Compute it before writing, while the final fact is fixed.
            output_digest = fact_output_payload_digest(SPOT_OBSERVATION_FACT_COLUMNS, fact)
            with _SPOT_OBSERVATION_FACT_FILE_LOCK:
                if self._append_manual_recovery:
                    raise RuntimeError("observation fact append requires manual recovery")
                self._append_reserved_fact(fact)
            return output_digest

    def _append_reserved_fact(self, fact: Mapping[str, str]) -> None:
        location = self._pending_append
        write_header = (location.includes_header if location is not None
                        else self._prepare_output_file_for_append())
        offset = location.offset if location is not None else self._output_size()
        fingerprint = _FactDigestWriter(include_bom=offset == 0)
        encoder = None
        try:
            encoder = csv.DictWriter(fingerprint, fieldnames=SPOT_OBSERVATION_FACT_COLUMNS)
            if write_header:
                encoder.writeheader()
            encoder.writerow(fact)
        finally:
            # Release the first CSV record buffer before rendering to the file.
            encoder = None
        digest = fingerprint.digest.digest()
        try:
            if location is not None:
                if (location.key != fact["spot_observation_key"] or location.path != self.output_path
                        or location.length != fingerprint.length or location.digest != digest):
                    self._append_manual_recovery = True
                    raise RuntimeError("observation fact retry content or destination changed")
                # The encoder has been released; no append handle is open yet.
                # Reuse the CSV reservation's I/O allowance for this read.
                if self._read_pending_fact(location, min(FACT_DIGEST_BUFFER_BYTES, io.DEFAULT_BUFFER_SIZE)):
                    self._finish_fact_append(fact, location)
                    return
            handle = None
            try:
                with self.output_path.open("a", encoding="utf-8-sig", newline="") as handle:
                    opened = os.fstat(handle.fileno())
                    identity = self._initial_fact_identity()
                    if (not opened.st_ino or identity is None or identity[:2] != (opened.st_dev, opened.st_ino)
                            or opened.st_size != offset):
                        self._append_manual_recovery = True
                        raise RuntimeError("observation fact append position or identity changed")
                    if location is None:
                        location = _FactAppendLocation(fact["spot_observation_key"], self.output_path,
                                                       opened.st_dev, opened.st_ino, offset, fingerprint.length,
                                                       digest, write_header)
                        self._pending_append = location
                    elif (opened.st_dev, opened.st_ino) != (location.device, location.inode):
                        self._append_manual_recovery = True
                        raise RuntimeError("observation fact retry file changed")
                    encoder = csv.DictWriter(handle, fieldnames=SPOT_OBSERVATION_FACT_COLUMNS)
                    try:
                        if write_header:
                            encoder.writeheader()
                        encoder.writerow(fact)
                    finally:
                        encoder = None
            except Exception:
                # A raised close is recoverable only when the actual handle is
                # closed. Otherwise future reads cannot prove a stable tail.
                if handle is not None and not handle.closed:
                    self._append_manual_recovery = True
                raise
            assert location is not None
            closed = self._initial_fact_identity()
            if (closed is None or closed[:2] != (location.device, location.inode)
                    or closed[2] != location.offset + location.length):
                self._append_manual_recovery = True
                raise RuntimeError("observation fact changed after append")
            self._finish_fact_append(fact, location)
        finally:
            encoder = None

    def _pending_fact_exists(self, location: _FactAppendLocation) -> bool:
        scratch = min(FACT_DIGEST_BUFFER_BYTES, max(location.offset, location.length))
        reservation = (self.payload_reservation(scratch, "fact_digest_byte_limit")
                       if self.payload_reservation is not None else nullcontext())
        # Idle access probes have no enclosing CSV workspace. Reserve before
        # opening the file so a denied read remains safe to retry later.
        with reservation as granted:
            return self._read_pending_fact(location, scratch if granted is None else granted)

    def _read_pending_fact(self, location: _FactAppendLocation, scratch: int) -> bool:
        reader = None
        block = None
        try:
            expected = self._initial_fact_identity()
            if expected is None or expected[:2] != (location.device, location.inode):
                raise RuntimeError("observation fact retry file changed")
            with location.path.open("rb", buffering=0) as reader:
                opened = os.fstat(reader.fileno())
                if _spool_file_stamp(opened) != expected:
                    raise RuntimeError("observation fact changed during retry read")
                if opened.st_size not in (location.offset, location.offset + location.length):
                    raise RuntimeError("observation fact partial or changed retry extent")
                if not self._manifest_state_ready or self._manifest_tracked_size != location.offset:
                    raise RuntimeError("observation fact retry prefix is unverified")
                prefix_digest = hashlib.sha256()
                remaining = location.offset
                while remaining:
                    block = reader.read(min(remaining, scratch))
                    if not block:
                        raise RuntimeError("observation fact retry prefix read incomplete")
                    prefix_digest.update(block)
                    remaining -= len(block)
                    block = None
                if prefix_digest.digest() != self._manifest_digest.digest():
                    raise RuntimeError("observation fact retry prefix changed")
                present = opened.st_size != location.offset
                digest = hashlib.sha256()
                remaining = location.length if present else 0
                while remaining:
                    block = reader.read(min(remaining, scratch))
                    if not block:
                        raise RuntimeError("observation fact retry read incomplete")
                    digest.update(block)
                    remaining -= len(block)
                    block = None
                if ((present and digest.digest() != location.digest)
                        or _spool_file_stamp(os.fstat(reader.fileno())) != expected):
                    raise RuntimeError("observation fact retry bytes changed")
            if self._initial_fact_identity() != expected:
                raise RuntimeError("observation fact changed after retry read")
            return present
        except Exception as exc:
            if isinstance(exc, RuntimeError) or (reader is not None and not reader.closed):
                self._append_manual_recovery = True
            raise
        finally:
            # Tracebacks may retain this frame; release bytes before the caller
            # returns the reservation even when reading or hashing raises.
            block = None

    def verify_recovery_file_identity(
        self, expected: tuple[int, int, int, int] | None,
    ) -> tuple[int, int, int, int] | None:
        """Verify an owner's unconfirmed append before accepting its new extent."""
        if self._append_manual_recovery:
            raise RuntimeError("observation fact append requires manual recovery")
        location = self._pending_append
        if location is None:
            return expected
        if expected is None or expected[:3] != (location.device, location.inode, location.offset):
            raise RuntimeError("observation fact pending append belongs to another file extent")
        before = self._initial_fact_identity()
        self._pending_fact_exists(location)
        if self._initial_fact_identity() != before:
            raise RuntimeError("observation fact changed after recovery verification")
        return before

    def _finish_fact_append(self, fact: Mapping[str, str], location: _FactAppendLocation) -> None:
        # Both callers still own the CSV workspace, with encoder/file buffers
        # already closed or released before this unbuffered hash read.
        self._extend_manifest_digest(
            location.offset, reserved_scratch=min(FACT_DIGEST_BUFFER_BYTES, io.DEFAULT_BUFFER_SIZE))
        self._record_manifest_row(fact)
        self._pending_append = None

    def _prepare_output_file_for_append(self) -> bool:
        if self._initial_read_pending or self._initial_read_retryable or self.initialization_manual_recovery:
            raise RuntimeError("observation fact initial history is unverified")
        if not self.output_path.exists() or self.output_path.stat().st_size == 0:
            return True
        if self._existing_header_matches_current_schema():
            return False
        self._archive_mismatched_output_file()
        return True

    def _existing_header_matches_current_schema(self) -> bool:
        # A failed read is not evidence of a different schema. Let the owner
        # retain the original and report/spool the failed write for recovery.
        with self.output_path.open("r", encoding="utf-8-sig", newline="") as handle:
            existing_header = next(csv.reader(handle), [])
        return existing_header == SPOT_OBSERVATION_FACT_COLUMNS

    def _archive_mismatched_output_file(self) -> None:
        archive_path = self._next_schema_mismatch_archive_path(self.output_path)
        self.output_path.rename(archive_path)
        self._reset_manifest_state()

    def _next_schema_mismatch_archive_path(self, source_path: Path) -> Path:
        timestamp = datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%S%fZ")
        suffix = source_path.suffix or ".csv"
        archive_stem = f"{source_path.stem}.{timestamp}.schema-mismatch"
        candidate = source_path.with_name(f"{archive_stem}{suffix}")
        for index in range(1, 1000):
            if not candidate.exists():
                return candidate
            candidate = source_path.with_name(f"{archive_stem}.{index}{suffix}")
        raise FileExistsError(f"Could not allocate archive path for {source_path}")

    def _flush_spool(self) -> None:
        with self._spool_state_lock:
            if self._initial_read_pending or self.initialization_manual_recovery or self._initial_read_retryable:
                raise RuntimeError("observation fact initial history is unverified")
            if self._append_manual_recovery:
                raise RuntimeError("observation fact append requires manual recovery")
            if self._uncertain_spool_path is not None:
                raise ValueError(f"UNCERTAIN spool write requires manual recovery: {self._uncertain_spool_path}")
            self.spool_storage_usage()
            spool_path = next((path for path in self._spool_recoverable_paths()
                               if path.exists() and (
                                   path.stat().st_size > self._spool_read_offsets.get(path, 0)
                                   or (path != self._effective_spool_path() and path in self._spool_read_offsets))), None)
            if spool_path is None:
                return
            with ExitStack() as recovered_payloads:
                pending: list[tuple[dict[str, str], int, dict[str, Any] | None]] = []
                fact = None
                recovered = None
                try:
                    end_offset = self._spool_read_offsets.get(spool_path, 0)
                    if end_offset != self._spool_file_stamps[spool_path][2]:
                        pending, end_offset = self._read_spool_batch(spool_path, recovered_payloads)
                    for fact, row_end, output_context in pending:
                        recovered = None
                        if output_context is not None and self.spool_output_recovery is not None:
                            # Validate original scope BEFORE any data append.
                            recovered = self.spool_output_recovery(output_context)
                        key = fact["spot_observation_key"]
                        output_digest = self._known_fact_payload_digest(fact) if key else None
                        if key and output_digest is None:
                            output_digest = self._append_fact(fact)
                        if recovered is not None:
                            if output_digest is None:
                                raise RuntimeError('Recovered output has no confirmed content hash')
                            recovered(fact, output_digest)
                            recovered = None
                        self._spool_read_offsets[spool_path] = row_end
                        if self._spool_pending_count_cache is not None:
                            self._spool_pending_count_cache = max(0, self._spool_pending_count_cache - 1)
                    self._spool_read_offsets[spool_path] = end_offset
                    if end_offset == spool_path.stat().st_size and spool_path != self._effective_spool_path():
                        self._delete_recovered_spool(spool_path)
                        self._spool_file_stamps.pop(spool_path, None)
                        self._spool_timed_paths.discard(spool_path)
                        self._spool_read_offsets.pop(spool_path, None)
                        if spool_path == self._active_spool_segment:
                            self._active_spool_segment = None
                finally:
                    # Drop recovered strings before returning their reservations.
                    pending.clear()
                    fact = None
                    recovered = None

    def _delete_recovered_spool(self, path: Path) -> None:
        expected = self._spool_file_stamps[path]
        owner = MetadataFile(path)
        self._spool_cleanup_owner = owner
        try:
            owner.open()
            self._require_spool_stamp(path, expected, os.fstat(owner.stream.fileno()))
            self._require_spool_stamp(path, expected, path.stat())
            # Delete the verified opened file, never a subsequently resolved path.
            owner.delete_on_close()
        finally:
            try:
                owner.close()
                if not owner.closed:
                    raise RuntimeError("Spool cleanup handle remains open")
            except Exception:
                self._uncertain_spool_path = path
                self.spool_last_error_code = "spool_cleanup_close_uncertain"
                raise
            self._spool_cleanup_owner = None

    def _reserve_recovery_payload(self, size: int) -> ContextManager[int | None]:
        return (self.payload_reservation(size, "spool_recovery_byte_limit")
                if self.payload_reservation is not None else nullcontext())

    def _read_spool_batch(
        self, spool_path: Path, recovered_payloads: ExitStack,
    ) -> tuple[list[tuple[dict[str, str], int, dict[str, Any] | None]], int]:
        expected = self._spool_file_stamps.get(spool_path)
        if expected is None:
            expected = _spool_file_stamp(spool_path.stat())
        offset = self._spool_read_offsets.get(spool_path, 0)
        read_limit = min(FACT_SPOOL_RECOVERY_BYTE_LIMIT, max(0, spool_path.stat().st_size - offset))
        # The byte batch plus readline/strip copies and the file buffer. Freeze
        # the extent so an external append cannot exceed the reserved read size.
        with self._reserve_recovery_payload(2 * read_limit + io.DEFAULT_BUFFER_SIZE):
            pending: list[tuple[dict[str, str], int, dict[str, Any] | None]] = []
            spool_lines: list[tuple[bytes, int]] = []
            line = b""
            raw = None
            completed = False
            try:
                with spool_path.open("rb") as handle:
                    self._require_spool_stamp(spool_path, expected, os.fstat(handle.fileno()))
                    handle.seek(offset)
                    end_offset = handle.tell()
                    remaining_bytes = read_limit
                    for _ in range(FACT_SPOOL_RECOVERY_ROW_LIMIT):
                        if remaining_bytes == 0:
                            break
                        line = handle.readline(remaining_bytes)
                        if not line:
                            break
                        if (len(line) == remaining_bytes and not line.endswith(b"\n")
                                and handle.tell() < spool_path.stat().st_size):
                            if remaining_bytes == FACT_SPOOL_RECOVERY_BYTE_LIMIT:
                                raise ValueError(
                                    f"UNCERTAIN spool-row-too-large: {spool_path} offset={end_offset}"
                                )
                            break  # Retry the whole row, including any split UTF-8 character.
                        remaining_bytes -= len(line)
                        spool_lines.append((line, handle.tell()))
                        end_offset = handle.tell()
                    self._require_spool_stamp(spool_path, expected, os.fstat(handle.fileno()))
                self._require_spool_stamp(spool_path, expected, spool_path.stat())
                for line, row_end in spool_lines:
                    line = line.strip()
                    if not line:
                        continue
                    # At most four bytes per input byte for retained Unicode
                    # facts; separately cover JSON text and decoded values while
                    # building them. Object/index overhead is measured separately.
                    recovered_payloads.enter_context(self._reserve_recovery_payload(4 * len(line)))
                    with self._reserve_recovery_payload(8 * len(line)):
                        try:
                            parse_error = None
                            try:
                                raw = json.loads(line)
                            except json.JSONDecodeError as exc:
                                # Keep the location, not JSONDecodeError.doc and
                                # its traceback's unbudgeted full decoded text.
                                parse_error = ValueError(str(exc))
                            if parse_error is not None:
                                self._reject_invalid_spool(spool_path, "malformed-json", parse_error)
                            if not isinstance(raw, dict):
                                self._reject_invalid_spool(spool_path, "non-object-row")
                            if (raw.get("spot_observation_fact_schema_version")
                                    != SPOT_OBSERVATION_FACT_SCHEMA_VERSION
                                    or not set(SPOT_OBSERVATION_FACT_COLUMNS).issubset(raw)):
                                self._reject_invalid_spool(spool_path, "schema-mismatch")
                            if any(isinstance(raw.get(column), (dict, list))
                                   for column in SPOT_OBSERVATION_FACT_COLUMNS):
                                # Legacy non-scalar fields use repr via str().
                                # Escaped quotes can double their characters;
                                # reserve that additional retained copy first.
                                recovered_payloads.enter_context(
                                    self._reserve_recovery_payload(4 * len(line)))
                            context = raw.get('_sfl_output_v1')
                            if context is not None and not isinstance(context, dict):
                                self._reject_invalid_spool(spool_path, 'invalid-output-context')
                            pending.append(({column: _text(raw.get(column))
                                             for column in SPOT_OBSERVATION_FACT_COLUMNS}, row_end, context))
                        finally:
                            raw = None
                completed = True
                return pending, end_offset
            finally:
                spool_lines.clear()
                line = b""
                raw = None
                if not completed:
                    pending.clear()

    def _require_spool_stamp(
        self, path: Path, expected: tuple[int, int, int, int], actual: os.stat_result,
    ) -> None:
        if _spool_file_stamp(actual) != expected:
            self._uncertain_spool_path = path
            self._reject_invalid_spool(path, "changed-file")

    def _reject_invalid_spool(
        self,
        spool_path: Path,
        reason: str,
        cause: Exception | None = None,
    ) -> NoReturn:
        self.spool_last_error_code = f"spool_{reason}"
        error = ValueError(
            f"UNCERTAIN invalid SPOT observation fact spool: {reason}: {spool_path} "
            f"offset={self._spool_read_offsets.get(spool_path, 0)}"
        )
        if cause is not None:
            raise error from cause
        raise error

    def _spool_fact(self, fact: Mapping[str, str], *, admission: tuple[float, str] | None = None,
                    output_context: Mapping[str, Any] | None = None) -> bool:
        writing_path: Path | None = None
        try:
            with self._spool_state_lock:
                if self._uncertain_spool_path is not None:
                    self.spool_failure_count += 1
                    self.spool_last_error_code = "spool_write_uncertain"
                    return False
                timed = (admission is not None and finite_number(admission[0]) is not None
                         and 0 <= admission[0] <= time.monotonic() and admission[1] == clock_domain_id())
                serialized: dict[str, Any] = dict(fact)
                if output_context is not None:
                    serialized['_sfl_output_v1'] = {**output_context,
                        'state': self._spooled_write_outcome(fact['spot_observation_key'], True).state}
                if timed:
                    assert admission is not None
                    serialized['_sfl_admission_v1'] = {'monotonic': admission[0], 'clock_domain': admission[1]}
                try:
                    # Any valid row can need at most 1x UTF-8 bytes plus 4x
                    # Unicode character contents. Reject before rendering it.
                    source, payload_size, text_characters, text_width = prepare_json_payload(
                        serialized, 5 * FACT_SPOOL_RECOVERY_BYTE_LIMIT)
                except PayloadBudgetExceeded:
                    self.spool_failure_count += 1
                    self.spool_last_error_code = "spool_row_too_large"
                    return False
                payload_size += 1  # newline
                if payload_size > FACT_SPOOL_RECOVERY_BYTE_LIMIT:
                    self.spool_failure_count += 1
                    self.spool_last_error_code = "spool_row_too_large"
                    return False
                pending_bytes, _ = self.spool_storage_usage()
                if pending_bytes + payload_size > FACT_SPOOL_PENDING_BYTE_LIMIT:
                    self.spool_failure_count += 1
                    self.spool_last_error_code = "spool_byte_limit"
                    return False
                text_size = (text_characters + 1) * text_width
                # Join JSON chunks and the newline in one text allocation;
                # then encode within the larger two-copy workspace phase.
                scratch = max(2 * text_size, text_size + payload_size) + io.DEFAULT_BUFFER_SIZE
                reservation = (self.payload_reservation(scratch, "spool_memory_byte_limit")
                               if self.payload_reservation is not None else nullcontext())
                with reservation:
                    payload = b""
                    try:
                        payload = encode_json_payload(source, sort_keys=True, newline=True)
                        if len(payload) != payload_size:
                            raise ValueError("Spool payload size changed after preflight")
                        spool_path, mode = self._spool_append_target(len(payload))
                        with spool_path.open(mode) as handle:
                            if mode == "xb":
                                writing_path = spool_path  # Creation already changed disk state.
                            opened = os.fstat(handle.fileno())
                            expected = (self._spool_file_stamps[spool_path] if mode == "ab"
                                        else _spool_file_stamp(opened))
                            self._require_spool_stamp(spool_path, expected, opened)
                            self._require_spool_stamp(spool_path, expected, spool_path.stat())
                            writing_path = spool_path
                            if handle.write(payload) != len(payload):
                                raise OSError("Incomplete SPOT observation spool write")
                        closed = spool_path.stat()
                        if (_spool_file_stamp(closed)[:2] != expected[:2]
                                or closed.st_size != expected[2] + len(payload)):
                            self._uncertain_spool_path = spool_path
                            self._reject_invalid_spool(spool_path, "changed-file")
                        self._active_spool_segment = spool_path
                        self._spool_file_stamps[spool_path] = _spool_file_stamp(closed)
                        if timed and mode == 'xb':
                            self._spool_timed_paths.add(spool_path)
                        elif not timed:
                            self._spool_timed_paths.discard(spool_path)
                        if self._spool_pending_count_cache is not None:
                            self._spool_pending_count_cache += 1
                    finally:
                        payload = b""
                return True
        except FactPayloadBudgetExceeded as exc:
            with self._spool_state_lock:
                self.spool_failure_count += 1
                self.spool_last_error_code = exc.reason
        except Exception:
            with self._spool_state_lock:
                self.spool_failure_count += 1
                if writing_path is not None:
                    self._uncertain_spool_path = writing_path
                    self._spool_pending_count_cache = None
                    self.spool_last_error_code = "spool_write_uncertain"
                else:
                    self.spool_last_error_code = "spool_write_failed"
        return False

    def _effective_spool_path(self) -> Path:
        if self.spool_path is not None:
            return self.spool_path
        return _fact_spool_path(self.output_path)

    @property
    def spool_write_directory(self) -> Path:
        """Actual destination for new recovery segments; no filesystem access."""
        return _spool_segment_directory(self._effective_spool_path())

    def _spool_append_target(self, payload_size: int) -> tuple[Path, str]:
        if payload_size > FACT_SPOOL_SEGMENT_BYTE_LIMIT:
            raise ValueError("spool row exceeds segment capacity")
        active = self._active_spool_segment
        if active is not None and active.stat().st_size + payload_size <= FACT_SPOOL_SEGMENT_BYTE_LIMIT:
            return active, "ab"
        directory = _spool_segment_directory(self._effective_spool_path())
        directory.mkdir(parents=True, exist_ok=True)
        existing = _spool_segment_paths(self._effective_spool_path())
        sequence = max((int(path.name.split("-")[1]) for path in existing), default=0) + 1
        return directory / f"segment-{sequence:020d}-{uuid4().hex}.jsonl", "xb"

    def _spool_recoverable_paths(self) -> list[Path]:
        spool_path = self._effective_spool_path()
        return [spool_path, *_spool_segment_paths(spool_path)]

    def _spool_pending_paths(self) -> list[Path]:
        return _spool_pending_paths(self._effective_spool_path())

    def spool_storage_usage(self) -> tuple[int, int]:
        """Owner-only I/O: remaining recovery bytes and all retained bytes."""
        with self._spool_state_lock:
            if self._uncertain_spool_path is not None:
                raise ValueError(f"UNCERTAIN spool requires manual recovery: {self._uncertain_spool_path}")
            pending = retained = 0
            present: dict[Path, tuple[int, int, int, int]] = {}
            for path in self._spool_pending_paths():
                try:
                    info = path.stat()
                except FileNotFoundError:
                    if path == self._effective_spool_path() and path not in self._spool_file_stamps:
                        continue  # The optional legacy spool need not exist initially.
                    self._uncertain_spool_path = path
                    self._reject_invalid_spool(path, "missing-file")
                stamp = _spool_file_stamp(info)
                previous = self._spool_file_stamps.get(path)
                if previous is not None and stamp != previous:
                    self._uncertain_spool_path = path
                    self._reject_invalid_spool(path, "changed-file")
                present[path] = stamp
                retained += info.st_size
                pending += max(0, info.st_size - self._spool_read_offsets.get(path, 0))
            missing = self._spool_file_stamps.keys() - present.keys()
            if missing:
                self._uncertain_spool_path = next(iter(missing))
                self._reject_invalid_spool(self._uncertain_spool_path, "missing-file")
            self._spool_file_stamps.update(present)
            return pending, retained

    def spool_cleanup_usage(self) -> tuple[int, int]:
        """Owner's verified, fully recovered segments still awaiting deletion."""
        with self._spool_state_lock:
            count = size = 0
            for path, stamp in self._spool_file_stamps.items():
                if path != self._effective_spool_path() and self._spool_read_offsets.get(path, -1) == stamp[2]:
                    count += 1
                    size += stamp[2]
            return count, size

    def spool_oldest_pending_monotonic(self) -> float | None:
        """Read bounded head rows on the owner; legacy/replaced-owner clocks remain unknown."""
        with self._spool_state_lock:
            self.spool_storage_usage()
            oldest = None
            for path in self._spool_pending_paths():
                stamp = self._spool_file_stamps.get(path)
                offset = self._spool_read_offsets.get(path, 0)
                if stamp is None:
                    continue
                if stamp[2] <= offset:
                    if path == self._effective_spool_path() or path not in self._spool_read_offsets:
                        continue
                    offset = 0  # Cleanup retains this segment's original admission deadline.
                if path not in self._spool_timed_paths:
                    return None
                admitted = self._read_spool_admission_time(path, stamp, offset)
                if admitted is None:
                    return None
                oldest = admitted if oldest is None else min(oldest, admitted)
            return oldest

    def _read_spool_admission_time(
        self, path: Path, expected: tuple[int, int, int, int], offset: int,
    ) -> float | None:
        limit = min(FACT_SPOOL_RECOVERY_BYTE_LIMIT, expected[2] - offset)
        with self._reserve_recovery_payload(2 * limit + io.DEFAULT_BUFFER_SIZE):
            line = b''
            try:
                with path.open('rb') as handle:
                    self._require_spool_stamp(path, expected, os.fstat(handle.fileno()))
                    handle.seek(offset)
                    line = handle.readline(limit)
                    self._require_spool_stamp(path, expected, os.fstat(handle.fileno()))
                self._require_spool_stamp(path, expected, path.stat())
                if not line.endswith(b'\n'):
                    return None
                with self._reserve_recovery_payload(12 * len(line)):
                    row = metadata = None
                    try:
                        try:
                            row = json.loads(line)
                        except (ValueError, UnicodeError):
                            return None
                        metadata = row.get('_sfl_admission_v1') if isinstance(row, dict) else None
                        if not isinstance(metadata, dict) or metadata.get('clock_domain') != clock_domain_id():
                            return None
                        admitted = finite_number(metadata.get('monotonic'))
                        return admitted if admitted is not None and 0 <= admitted <= time.monotonic() else None
                    finally:
                        row = metadata = None
            finally:
                line = b''

    def spool_pending_count(self) -> int:
        with self._spool_state_lock:
            if self._spool_pending_count_cache is not None:
                return self._spool_pending_count_cache
            pending_count = 0
            for pending_path in self._spool_pending_paths():
                if (
                    not pending_path.exists()
                    or pending_path.stat().st_size == 0
                ):
                    continue
                pending_count += _count_spool_rows(
                    pending_path, self._spool_read_offsets.get(pending_path, 0)
                )
            self._spool_pending_count_cache = pending_count
            return pending_count

    def manifest_summary(
        self,
        *,
        realtime_rows: Iterable[Mapping[str, Any]] | None = None,
    ) -> dict[str, Any]:
        with _SPOT_OBSERVATION_FACT_FILE_LOCK:
            if self._pending_append is not None or self._append_manual_recovery:
                raise RuntimeError("SPOT observation fact append is unconfirmed")
            if (
                self._manifest_state_ready
                and self._output_size() != self._manifest_tracked_size
            ):
                self._manifest_state_ready = False
            if not self._manifest_state_ready:
                raise RuntimeError(
                    "SPOT observation fact runtime manifest state is unavailable"
                )
            realtime_row_count = 0
            linked_rows = 0
            for row in realtime_rows or ():
                key = _text(row.get("spot_observation_key")).strip()
                if not key:
                    continue
                realtime_row_count += 1
                if key in self._seen_keys:
                    linked_rows += 1
            first_poll_seq = min((bounds[0] for bounds in self._poll_bounds_by_service.values()), default=None)
            last_poll_seq = max((bounds[1] for bounds in self._poll_bounds_by_service.values()), default=None)
            per_service = {
                service: {"first_poll_seq": self._poll_bounds_by_service[service][0],
                          "last_poll_seq": self._poll_bounds_by_service[service][1],
                          "distinct_poll_count": len(polls),
                          "poll_seq_gap_count": self._poll_bounds_by_service[service][1]-self._poll_bounds_by_service[service][0]+1-len(polls)}
                for service, polls in sorted(self._polls_by_service.items())
            }
            poll_seq_gap_count = sum(item["poll_seq_gap_count"] for item in per_service.values())
            missing_rows = realtime_row_count - linked_rows
            link_coverage_pct = (
                linked_rows / realtime_row_count * 100.0
                if realtime_row_count
                else 0.0
            )
            missing_provenance_count = max(
                0,
                self._evidence_code_count - self._provenance_code_count,
            )
            provenance_coverage_pct = (
                self._provenance_code_count
                / self._evidence_code_count
                * 100.0
                if self._evidence_code_count
                else 100.0
            )
            return {
                "header": list(SPOT_OBSERVATION_FACT_COLUMNS),
                "row_count": self._manifest_row_count,
                "distinct_observation_key_count": len(self._seen_keys),
                "first_poll_seq": first_poll_seq,
                "last_poll_seq": last_poll_seq,
                "poll_seq_gap_count": max(0, poll_seq_gap_count),
                "poll_completeness_rule_version": "spot-poll-completeness-v2",
                "per_service_poll_ranges": per_service,
                "duplicate_observation_key_count": self._duplicate_key_count,
                "invalid_poll_identity_count": self._invalid_identity_count,
                "sha256": self._manifest_digest.copy().hexdigest(),
                "link_coverage": {
                    "realtime_rows_with_observation_key": realtime_row_count,
                    "linked_rows": linked_rows,
                    "missing_fact_key_rows": missing_rows,
                    "coverage_pct": round(link_coverage_pct, 6),
                },
                "diagnostic_field_coverage": {
                    manifest_key: self._diagnostic_field_counts[fact_column]
                    for fact_column, manifest_key in (
                        SPOT_OBSERVATION_FACT_MANIFEST_DIAGNOSTIC_FIELDS.items()
                    )
                },
                "diagnostics_capture_status_counts": dict(
                    sorted(self._capture_status_counts.items())
                ),
                "diagnostics_binding_status_counts": dict(
                    sorted(self._binding_status_counts.items())
                ),
                "diagnostics_missing_field_counts": dict(
                    sorted(self._missing_field_counts.items())
                ),
                "evidence_provenance_coverage": {
                    "evidence_code_count": self._evidence_code_count,
                    "provenance_code_count": self._provenance_code_count,
                    "missing_provenance_count": missing_provenance_count,
                    "coverage_pct": round(provenance_coverage_pct, 6),
                },
            }

    def _initial_fact_identity(self) -> tuple[int, int, int, int] | None:
        try:
            info = self.output_path.lstat()
        except FileNotFoundError:
            return None
        if not stat.S_ISREG(info.st_mode) or not info.st_ino:
            raise RuntimeError("observation fact initial identity unavailable")
        return info.st_dev, info.st_ino, info.st_size, info.st_mtime_ns

    @contextmanager
    def _initial_fact_reader(self, mode: str, **kwargs: Any) -> Iterator[Any]:
        handle = self.output_path.open(mode, **kwargs)
        try:
            opened = os.fstat(handle.fileno())
            identity = (opened.st_dev, opened.st_ino, opened.st_size, opened.st_mtime_ns)
            if identity != self._initial_read_identity or self._initial_fact_identity() != identity:
                raise RuntimeError("observation fact changed during initial read")
            yield handle
        finally:
            try:
                handle.close()
            except Exception as exc:
                raise RuntimeError("observation fact initial reader close is uncertain") from exc
        if self._initial_fact_identity() != identity:
            raise RuntimeError("observation fact changed after initial read")

    def _load_manifest_state_from_output(self) -> None:
        if self.initialization_manual_recovery:
            return
        self._initial_read_pending = False
        try:
            identity = self._initial_fact_identity()
            if self._initial_read_identity_known and identity != self._initial_read_identity:
                raise RuntimeError("observation fact changed between initial read attempts")
            self._initial_read_identity, self._initial_read_identity_known = identity, True
            self._initial_read_retryable = False
            # A failed partial scan must not retain its row/index counters on
            # retry. This reset is confined to initialization, never append I/O.
            self._reset_manifest_state()
            if identity is None or identity[2] == 0:
                self._initial_read_identity_known = False
                return
            expected_size = identity[2]
            self._manifest_state_ready = False
            hash_started = time.monotonic()
            with self._initial_fact_reader("rb", buffering=0) as handle:
                last_byte = self._read_manifest_digest(handle, expected_size)
            self.existing_fact_hash_ms = (time.monotonic() - hash_started) * 1000.0
            index_started = time.monotonic()
            with self._initial_fact_reader("r", encoding="utf-8-sig", newline="") as handle:
                reader = csv.DictReader(handle, strict=True)
                if list(reader.fieldnames or []) != SPOT_OBSERVATION_FACT_COLUMNS:
                    self._manifest_state_ready = False
                    return
                if last_byte != ord("\n"):
                    raise RuntimeError("observation fact final record is unterminated")
                for row in reader:
                    if None in row or any(value is None for value in row.values()):
                        raise RuntimeError("observation fact row column count is invalid")
                    self._record_manifest_row(row)
            self.existing_fact_index_ms = (time.monotonic() - index_started) * 1000.0
            self._manifest_tracked_size = expected_size
            self._manifest_state_ready = True
            self._initial_read_identity_known = False
        except (OSError, FactPayloadBudgetExceeded):
            # Closed reads refused by the shared budget can retry the same
            # original. Changed identity or uncertain close still fails closed.
            self.failure_count += 1
            self._initial_read_retryable = True
            self._manifest_state_ready = False
        except (UnicodeError, csv.Error, RuntimeError):
            self.failure_count += 1
            self.initialization_manual_recovery = True
            self._initial_read_retryable = False
            self._manifest_state_ready = False

    def _record_manifest_row(self, row: Mapping[str, Any]) -> None:
        self._manifest_row_count += 1
        key = _text(row.get("spot_observation_key")).strip()
        if key:
            self._duplicate_key_count += int(key in self._seen_keys)
            self._seen_keys.setdefault(key, _fact_content_digest(row))
        identity = _poll_identity(row, check_key=True)
        if identity is not None:
            service, poll_sequence = identity
            self._seen_poll_sequences.add(poll_sequence)
            self._polls_by_service.setdefault(service, set()).add(poll_sequence)
            lower, upper = self._poll_bounds_by_service.get(service, (poll_sequence, poll_sequence))
            self._poll_bounds_by_service[service] = (min(lower, poll_sequence), max(upper, poll_sequence))
        else:
            self._invalid_identity_count += 1
        self._capture_status_counts[
            _text(row.get("diagnostics_capture_status")).strip() or "missing"
        ] += 1
        self._binding_status_counts[
            _text(row.get("diagnostics_binding_status")).strip() or "missing"
        ] += 1
        self._missing_field_counts.update(
            parse_diagnostics_missing_fields(row.get("diagnostics_missing_fields"))
        )
        for fact_column in SPOT_OBSERVATION_FACT_MANIFEST_DIAGNOSTIC_FIELDS:
            if _text(row.get(fact_column)).strip():
                self._diagnostic_field_counts[fact_column] += 1
        evidence_codes = set(
            parse_spot_diagnostic_evidence_codes(
                row.get("spot_diagnostic_evidence_codes")
            )
        )
        provenance = _json_object(row.get("evidence_provenance_json"))
        self._evidence_code_count += len(evidence_codes)
        self._provenance_code_count += len(
            evidence_codes.intersection(provenance)
        )

    def _output_size(self) -> int:
        try:
            return self.output_path.stat().st_size
        except FileNotFoundError:
            return 0

    def _read_manifest_digest(self, handle: Any, size: int, *, reserved_scratch: int = 0) -> int | None:
        scratch = min(FACT_DIGEST_BUFFER_BYTES, size)
        # A caller may lend its live CSV I/O allowance after releasing its
        # previous buffers. The same bytes must not be charged a second time.
        reservation = (nullcontext(min(scratch, reserved_scratch)) if reserved_scratch > 0
                       else self.payload_reservation(scratch, "fact_digest_byte_limit")
                       if self.payload_reservation is not None else nullcontext())
        last_byte = None
        # Unbuffered callers own one reusable byte buffer. Release every view,
        # including on read/hash errors, before returning the shared reservation.
        with reservation as granted:
            # Existing standalone callbacks grant the full request with None.
            # Runtime owners may atomically grant a smaller hash-only window.
            if granted is not None:
                scratch = granted
            with memoryview(bytearray(scratch)) as window:
                remaining = size
                while remaining:
                    with window[:min(scratch, remaining)] as target:
                        count = handle.readinto(target)
                        if not count:
                            raise OSError("SPOT observation fact digest read was truncated")
                        with target[:count] as chunk:
                            self._manifest_digest.update(chunk)
                            last_byte = chunk[-1]
                        remaining -= count
        return last_byte

    def _extend_manifest_digest(self, previous_size: int, *, reserved_scratch: int = 0) -> None:
        if not self._manifest_state_ready:
            return
        try:
            current_size = self._output_size()
            if previous_size != self._manifest_tracked_size or current_size < previous_size:
                self._manifest_state_ready = False
                return
            with self.output_path.open("rb", buffering=0) as handle:
                handle.seek(previous_size)
                self._read_manifest_digest(handle, current_size - previous_size,
                                           reserved_scratch=reserved_scratch)
            if self._output_size() != current_size:
                self._manifest_state_ready = False
                return
        except (OSError, FactPayloadBudgetExceeded):
            # The CSV append already succeeded. Keep deduplication state current,
            # but fail manifest closeout closed instead of spooling a duplicate.
            self._manifest_state_ready = False
            return
        self._manifest_tracked_size = current_size

    def _reset_manifest_state(self) -> None:
        self._seen_keys.clear()
        self._seen_poll_sequences.clear()
        self._polls_by_service.clear()
        self._poll_bounds_by_service.clear()
        self._duplicate_key_count = 0
        self._invalid_identity_count = 0
        self._manifest_digest = hashlib.sha256()
        self._manifest_state_ready = True
        self._manifest_tracked_size = 0
        self._manifest_row_count = 0
        self._capture_status_counts.clear()
        self._binding_status_counts.clear()
        self._missing_field_counts.clear()
        self._diagnostic_field_counts.clear()
        self._evidence_code_count = 0
        self._provenance_code_count = 0


def build_spot_observation_fact_manifest(
    *,
    fact_path: Path,
    enabled: bool,
    write_failure_count: int = 0,
    spool_pending_count: int | None = None,
    realtime_rows: Iterable[Mapping[str, Any]] | None = None,
    path: str | None = None,
    summary: Mapping[str, Any] | None = None,
) -> dict[str, Any]:
    resolved_summary = (
        dict(summary)
        if summary is not None
        else summarize_spot_observation_fact(
            fact_path=fact_path,
            realtime_rows=realtime_rows,
        )
    )
    header = resolved_summary.get("header") or list(SPOT_OBSERVATION_FACT_COLUMNS)
    historical_version = (SPOT_OBSERVATION_FACT_V1_3_0_SCHEMA_VERSION if header == SPOT_OBSERVATION_FACT_V1_3_0_COLUMNS
                          else SPOT_OBSERVATION_FACT_V1_2_1_SCHEMA_VERSION if header == SPOT_OBSERVATION_FACT_V1_2_1_COLUMNS else None)
    return {
        "enabled": bool(enabled),
        "schema_version": historical_version or SPOT_OBSERVATION_FACT_SCHEMA_VERSION,
        **({"spot_poll_duration": spot_poll_duration_metadata()} if historical_version is None else {}),
        "path": path or resolved_summary.get("_persistence_fact_filename") or fact_path.name,
        "row_count": resolved_summary["row_count"],
        "distinct_observation_key_count": resolved_summary[
            "distinct_observation_key_count"
        ],
        "first_poll_seq": resolved_summary["first_poll_seq"],
        "last_poll_seq": resolved_summary["last_poll_seq"],
        "poll_seq_gap_count": resolved_summary["poll_seq_gap_count"],
        "poll_completeness_rule_version": "spot-poll-completeness-v2",
        "per_service_poll_ranges": resolved_summary.get("per_service_poll_ranges", {}),
        "duplicate_observation_key_count": resolved_summary.get("duplicate_observation_key_count", 0),
        "invalid_poll_identity_count": resolved_summary.get("invalid_poll_identity_count", 0),
        "sha256": resolved_summary["sha256"],
        "write_failure_count": int(write_failure_count),
        "spool_pending_count": (
            int(spool_pending_count)
            if spool_pending_count is not None
            else _spool_pending_count(fact_path.with_name(f"{fact_path.name}.failed.jsonl"))
        ),
        "required_columns": list(header),
        "link_coverage": resolved_summary["link_coverage"],
        "diagnostic_field_coverage": resolved_summary["diagnostic_field_coverage"],
        "diagnostics_capture_status_counts": resolved_summary[
            "diagnostics_capture_status_counts"
        ],
        "diagnostics_binding_status_counts": resolved_summary[
            "diagnostics_binding_status_counts"
        ],
        "diagnostics_missing_field_counts": resolved_summary[
            "diagnostics_missing_field_counts"
        ],
        "evidence_provenance_coverage": resolved_summary[
            "evidence_provenance_coverage"
        ],
    }


def _summary_csv_workspace(record_bytes: int) -> int:
    # CPython 3.12: a UCS4 field starts at 4096 characters, then doubles.
    # 8N covers physical-line construction / returned cells. During field
    # growth the old/new buffers coexist, but the growing field reduces the
    # other returned contents; that phase is also bounded by 8N + 4P.
    # The fixed allowance covers small decoder/read windows, not object/RSS
    # overhead, nested JSON parsing or the retained history/control indexes.
    capacity = 1 << max(12, (max(1, record_bytes) - 1).bit_length())
    return 8 * record_bytes + 4 * capacity + 256 * 1024


def _realtime_csv_workspace(record_bytes: int, header_bytes: int, *, ascii_only: bool) -> int:
    # This consumer also retains its header and previous row while next() runs.
    # ASCII is enforced on raw chunks before decoding, not merely preflighted.
    capacity = 1 << max(12, (max(1, record_bytes) - 1).bit_length())
    if ascii_only:
        # Physical-line construction or current/previous returned contents,
        # plus the header and the full old/new UCS4 growth buffers.
        return 3 * record_bytes + header_bytes + 6 * capacity + 256 * 1024
    # The generic physical/parse phase has three four-byte record contents.
    # During growth, prefix+current<=N and actual p<=2*current bound 6p
    # together with the prefix by 4N+4p. Header contents remain independent.
    return 12 * record_bytes + 4 * header_bytes + 4 * capacity + 256 * 1024


def _realtime_utf8_csv_workspace(record_chars: int, record_storage: int, header_storage: int,
                                 record_growth: int) -> int:
    # Character limits and the raw width guard enforce these retained contents.
    # UTF-8 sizing below uses fixed chunks, never another whole encoded line.
    capacity = 1 << max(12, (max(1, record_chars) - 1).bit_length())
    # Cache capacity can come from another row. A growing C buffer instead
    # coexists with this row's own contents, not an unrelated global maximum.
    return record_storage + max(2 * record_storage + 4 * capacity, record_growth) + header_storage + 256 * 1024


def _summary_json_workspace(record_bytes: int, array_chars: int, provenance_chars: int) -> int:
    # Reuse the CSV lease's 4N beyond returned cells and the C field buffer.
    # CPython's JSON UnicodeWriter may hold two 1.5x character buffers on
    # Windows: <=12 bytes per source character at four-byte width. Array
    # parsing also allows a four-byte strip copy. Parsed non-string
    # entries cannot be diagnostic names and are never rendered with repr.
    # Containers/scalars/RSS are separate from these character contents.
    return max(0, 16 * array_chars + 12 * provenance_chars - 4 * record_bytes)


def _summary_diagnostic_counts(
    row: Any, record_bytes: int,
    payload_reservation: Callable[[int, str], ContextManager[int | None]] | None,
) -> tuple[tuple[str, ...], int, int]:
    arrays = sum(len(value) for name in ("diagnostics_missing_fields", "spot_diagnostic_evidence_codes")
                 if isinstance(value := row.get(name), str))
    provenance_chars = len(value) if isinstance(value := row.get("evidence_provenance_json"), str) else 0
    value = None
    workspace = _summary_json_workspace(record_bytes, arrays, provenance_chars)
    reservation = (payload_reservation(workspace, "fact_summary_json_byte_limit")
                   if payload_reservation is not None and workspace else nullcontext())
    missing = evidence_codes = provenance = None
    try:
        with reservation as granted:
            if granted is not None and granted < workspace:
                raise FactPayloadBudgetExceeded("fact_summary_json_byte_limit")
            try:
                missing = parse_diagnostics_missing_fields(row.get("diagnostics_missing_fields"))
                evidence_codes = set(parse_spot_diagnostic_evidence_codes(row.get("spot_diagnostic_evidence_codes")))
                provenance = _json_object(row.get("evidence_provenance_json"))
                # Only canonical module strings and counts cross the lease.
                return (tuple(field for field in SPOT_DIAGNOSTIC_OUTPUT_FIELDS if field in missing),
                        len(evidence_codes), len(evidence_codes.intersection(provenance)))
            except Exception as error:
                if payload_reservation is not None:
                    traceback.clear_frames(error.__traceback__)
                raise
            finally:
                row = missing = evidence_codes = provenance = None
    finally:
        # Also cover a denied/short __enter__, before any interpretation.
        row = None


def _summary_csv_record_bytes(raw: Any) -> int:
    return _summary_csv_record_profile(raw)[0]


def _summary_csv_record_profile(raw: Any, *, max_records: int | None = None) -> tuple[int, int, bool, bool]:
    """Size excel logical records without constructing decoded rows.

    Only default DictReader syntax is used here: comma, double quotes,
    doublequote=True, no escapechar/skipinitialspace, strict=False. Values are
    still parsed by stdlib csv; this scan only sizes their raw record boundary.
    A prefix scan leaves raw at the end of its last required record. At most
    one fixed window is read ahead; consuming decoders must use that extent.
    """
    if max_records is not None and max_records < 1:
        raise ValueError("CSV prefix requires at least one record")
    signature = raw.read(3)
    has_bom = signature == b"\xef\xbb\xbf"
    record = 3 if has_bom else 0
    if not record:
        raw.seek(0)
    signature = None
    largest = 0
    header = None
    ascii_only = True
    state = 0  # field start / unquoted / quoted / after closing quote
    pending_cr = False
    completed = 0
    with memoryview(bytearray(FACT_DIGEST_BUFFER_BYTES)) as window:
        while True:
            start = raw.tell()
            count = raw.readinto(window)
            if not count:
                break
            for index in range(count):
                value = window[index]
                if pending_cr:
                    pending_cr = False
                    if value == 10:
                        largest = max(largest, record + 1)
                        if header is None:
                            header = record + 1
                        record = state = 0
                        completed += 1
                        if completed == max_records:
                            raw.seek(start + index + 1)
                            return largest, header, ascii_only, has_bom
                        continue
                    largest = max(largest, record)
                    if header is None:
                        header = record
                    record = state = 0
                    completed += 1
                    if completed == max_records:
                        # This byte belongs to the next record, not the CR.
                        raw.seek(start + index)
                        return largest, header, ascii_only, has_bom
                ascii_only = ascii_only and value < 128
                record += 1
                if state == 2:
                    if value == 34:
                        state = 3
                elif value == 13:
                    pending_cr = True
                elif value == 10:
                    largest = max(largest, record)
                    if header is None:
                        header = record
                    record = state = 0
                    completed += 1
                    if completed == max_records:
                        raw.seek(start + index + 1)
                        return largest, header, ascii_only, has_bom
                elif state == 3:
                    state = 2 if value == 34 else (0 if value == 44 else 1)
                elif state == 0:
                    state = 2 if value == 34 else (0 if value == 44 else 1)
                elif value == 44:
                    state = 0
    return max(largest, record), record if header is None else header, ascii_only, has_bom


class _SummaryCsvPrefixRaw(io.RawIOBase):
    """A seekable extent-limited view; the caller retains the actual file."""

    def __init__(self, raw: Any, extent: int):
        self.raw = raw
        self.extent = extent
        self.name = getattr(raw, "name", None)

    def readable(self) -> bool:
        return True

    def seekable(self) -> bool:
        return True

    def tell(self) -> int:
        return self.raw.tell()

    def seek(self, offset: int, whence: int = io.SEEK_SET) -> int:
        position = offset + (self.tell() if whence == io.SEEK_CUR else self.extent if whence == io.SEEK_END else 0)
        if whence not in (io.SEEK_SET, io.SEEK_CUR, io.SEEK_END) or not 0 <= position <= self.extent:
            raise ValueError("seek outside CSV prefix")
        return self.raw.seek(position)

    def readinto(self, target: Any) -> int:
        if self.closed:
            raise ValueError("read of closed CSV prefix")
        remaining = self.extent - self.tell()
        if remaining < 0:
            raise csv.Error("CSV prefix position changed")
        with memoryview(target).cast("B") as view:
            return self.raw.readinto(view[:min(len(view), remaining)]) or 0

    def close(self) -> None:
        # TextIO/BufferedReader may close this view, never the actual file.
        # The owner confirms that file's close before refunding its leases.
        self.raw = None
        super().close()


class _SummaryAsciiRaw(io.RawIOBase):
    """Reject a changed ASCII/BOM profile before any raw chunk is decoded."""

    def __init__(self, raw: Any, has_bom: bool):
        self.raw = raw
        self.name = getattr(raw, "name", None)
        self.prefix_remaining = 3 if has_bom else 0

    def readable(self) -> bool:
        return True

    def readinto(self, target: Any) -> int:
        if self.closed:
            raise ValueError("read of closed CSV profile guard")
        count = self.raw.readinto(target) or 0
        if not count and self.prefix_remaining:
            raise csv.Error("CSV ASCII profile BOM changed after preflight")
        with memoryview(target).cast("B") as view:
            prefix = min(count, self.prefix_remaining)
            for index in range(prefix):
                if view[index] != b"\xef\xbb\xbf"[3 - self.prefix_remaining + index]:
                    raise csv.Error("CSV ASCII profile BOM changed after preflight")
            self.prefix_remaining -= prefix
            if any(value > 127 for value in view[prefix:count]):
                raise csv.Error("CSV ASCII profile changed after preflight")
        return count

    def close(self) -> None:
        try:
            if self.raw is not None:
                self.raw.close()
        finally:
            self.raw = None
            super().close()


class _SummaryUtf8Records:
    """Scalar CSV record sizing shared by Unicode preflight and the raw guard."""

    def __init__(self, storage_limits: tuple[int, int, int] | None = None):
        self.storage_limits = storage_limits
        self.record = self.largest = self.storage = self.state = 0
        self.growth = 0
        self.capacity = 4096
        self.header: int | None = None
        self.header_storage: int | None = None
        self.width = self.record_width = 1
        self.pending_cr = False

    def _add(self, value: str) -> None:
        code = ord(value)
        width = 1 if code <= 255 else 2 if code <= 65535 else 4
        self.record_width = max(self.record_width, width)
        self.width = max(self.width, width)
        self.record += 1
        if self.record > self.capacity:
            self.capacity *= 2
        if self.storage_limits is not None:
            limit = self.storage_limits[1] if self.header is None else self.storage_limits[0]
            if self.record * self.record_width > limit:
                raise csv.Error("CSV Unicode record storage changed after preflight")
            if 2 * self.record * self.record_width + 6 * self.capacity > self.storage_limits[2]:
                raise csv.Error("CSV Unicode record growth workspace changed after preflight")

    def _complete(self) -> None:
        storage = self.record * self.record_width
        self.largest, self.storage = max(self.largest, self.record), max(self.storage, storage)
        self.growth = max(self.growth, 2 * storage + 6 * self.capacity)
        if self.header is None:
            self.header, self.header_storage = self.record, storage
        self.record = self.state = 0
        self.record_width = 1
        self.capacity = 4096

    def feed(self, decoded: str) -> None:
        for value in decoded:
            if self.pending_cr:
                self.pending_cr = False
                if value == "\n":
                    self._add(value)
                    self._complete()
                    continue
                self._complete()
            self._add(value)
            if self.state == 2:
                if value == '"':
                    self.state = 3
                continue
            if value == "\r":
                self.pending_cr = True
            elif value == "\n":
                self._complete()
            elif self.state == 3:
                self.state = 2 if value == '"' else (0 if value == "," else 1)
            elif self.state == 0:
                self.state = 2 if value == '"' else (0 if value == "," else 1)
            elif value == ",":
                self.state = 0

    def finish(self) -> tuple[int, int, int, int, int, int]:
        self._complete()
        return self.largest, self.header or 0, self.width, self.storage, self.header_storage or 0, self.growth


def _summary_csv_utf8_profile(raw: Any) -> tuple[int, int, int, int, int, int] | None:
    """Size decoded logical records in fixed windows; invalid UTF-8 is unprofiled."""
    decoder: Any = codecs.getincrementaldecoder("utf-8-sig")()
    records = _SummaryUtf8Records()
    decoded = None
    raw.seek(0)
    try:
        with memoryview(bytearray(FACT_DIGEST_BUFFER_BYTES)) as window:
            while True:
                count = raw.readinto(window) or 0
                decoded = decoder.decode(window[:count], final=not count)
                records.feed(decoded)
                decoded = None
                if not count:
                    break
        return records.finish()
    except UnicodeDecodeError as error:
        traceback.clear_frames(error.__traceback__)
        return None
    finally:
        decoded = decoder = None


class _SummaryUtf8Raw(io.RawIOBase):
    """Check bounded decoded chunks before the consuming decoder sees raw bytes."""

    def __init__(self, raw: Any, width: int, record_storage: int, header_storage: int, record_growth: int):
        self.raw = raw
        self.name = getattr(raw, "name", None)
        self.width = width
        self.decoder: Any = codecs.getincrementaldecoder("utf-8-sig")()
        self.records: Any = _SummaryUtf8Records((record_storage, header_storage, record_growth))

    def readable(self) -> bool:
        return True

    def readinto(self, target: Any) -> int:
        if self.closed:
            raise ValueError("read of closed CSV Unicode guard")
        count = self.raw.readinto(target) or 0
        with memoryview(target).cast("B") as view:
            decoded = self.decoder.decode(view[:count], final=not count)
            maximum = max(map(ord, decoded), default=0)
            if maximum > (255 if self.width == 1 else 65535 if self.width == 2 else 0x10ffff):
                raise csv.Error("CSV Unicode width changed after preflight")
            # A wide value in a different small record must not widen the
            # budget of a large ASCII record. Bound each prefix before TextIO.
            self.records.feed(decoded)
            if not count:
                self.records.finish()
        return count

    def close(self) -> None:
        try:
            if self.raw is not None:
                self.raw.close()
        finally:
            self.raw = self.decoder = self.records = None
            super().close()


def _summary_utf8_line_bytes(line: str) -> int:
    # Avoid a second whole line whose UTF-8 allocation can exceed its width.
    return sum(len(line[start:start + io.DEFAULT_BUFFER_SIZE].encode("utf-8"))
               for start in range(0, len(line), io.DEFAULT_BUFFER_SIZE))


class _SummaryPhysicalLines:
    def __init__(self, handle: Any, record_bytes: int, *, record_chars: int | None = None):
        self.handle = handle
        self.remaining = record_bytes
        self.remaining_chars = record_chars

    def __iter__(self) -> _SummaryPhysicalLines:
        return self

    def __next__(self) -> str:
        # The +1 detects growth without an unbounded readline. UTF-8 bytes,
        # not Python characters, consume the preflight record allowance.
        line = None
        try:
            try:
                limit = self.remaining + 1
                if self.remaining_chars is not None:
                    limit = min(limit, self.remaining_chars + 1)
                line = self.handle.readline(limit)
            except UnicodeDecodeError as error:
                # Keep the same failure and its chunk-relative positions, but
                # not its input through object, args or completed codec frames
                # after the parser lease returns. Foreign context is preserved.
                error.encoding = _SUMMARY_UTF8_ENCODING
                error.reason = _SUMMARY_UTF8_ERROR_REASONS.get(error.reason, "invalid UTF-8 input")
                error.object = b""
                error.args = (error.encoding, b"", error.start, error.end, error.reason)
                error.add_note(_SUMMARY_UTF8_INPUT_RELEASED_NOTE)
                traceback.clear_frames(error.__traceback__)
                raise
            if not line:
                raise StopIteration
            if self.remaining_chars is not None and len(line) > self.remaining_chars:
                raise csv.Error("SPOT summary CSV record exceeds its preflight character workspace")
            size = _summary_utf8_line_bytes(line) if self.remaining_chars is not None else len(line.encode("utf-8"))
            if size > self.remaining:
                raise csv.Error("SPOT summary CSV record exceeds its preflight workspace")
            self.remaining -= size
            if self.remaining_chars is not None:
                self.remaining_chars -= len(line)
            return line
        finally:
            line = None


class _SummaryRecordReader:
    def __init__(self, reader: Any, lines: _SummaryPhysicalLines, record_bytes: int,
                 *, first_record_bytes: int | None = None, record_chars: int | None = None,
                 first_record_chars: int | None = None):
        self.reader, self.lines, self.record_bytes = reader, lines, record_bytes
        self.first_record_bytes = first_record_bytes
        self.record_chars, self.first_record_chars = record_chars, first_record_chars

    @property
    def line_num(self) -> int:
        return self.reader.line_num

    def __next__(self) -> list[str]:
        # Reset for each C csv record, including blank rows skipped internally
        # by DictReader. A quoted multiline field consumes one shared allowance.
        self.lines.remaining = self.record_bytes if self.first_record_bytes is None else self.first_record_bytes
        self.first_record_bytes = None
        self.lines.remaining_chars = self.record_chars if self.first_record_chars is None else self.first_record_chars
        self.first_record_chars = None
        return next(self.reader)

    def close(self) -> None:
        # Error tracebacks can retain these wrapper frames. Detach their
        # content-bearing resources as well as the caller's DictReader link.
        self.reader = None
        self.lines.handle = None


@contextmanager
def _summary_fact_reader(
    path: Path,
    payload_reservation: Callable[[int, str], ContextManager[int | None]] | None,
    *, retain_consumer_row: bool = False,
) -> Iterator[Any]:
    if payload_reservation is None:
        # Explicit offline compatibility; this is not an owner-budgeted scan.
        with path.open("r", encoding="utf-8-sig", newline="") as handle:
            yield csv.DictReader(handle)
        return

    with path.open("rb", buffering=0) as raw:
        with payload_reservation(FACT_DIGEST_BUFFER_BYTES + 3, "fact_summary_csv_preflight_byte_limit") as granted:
            if granted is not None and granted < FACT_DIGEST_BUFFER_BYTES + 3:
                raise FactPayloadBudgetExceeded("fact_summary_csv_preflight_byte_limit")
            if retain_consumer_row:
                record_bytes, header_bytes, ascii_only, has_bom = _summary_csv_record_profile(raw)
            else:
                record_bytes = _summary_csv_record_bytes(raw)
                header_bytes, ascii_only, has_bom = 0, False, False
        utf8_profile = None
        if retain_consumer_row and not ascii_only:
            # One raw window, bounded decoder outputs and at most a split prefix.
            with payload_reservation(64 * 1024, "fact_summary_csv_utf8_preflight_byte_limit") as granted:
                if granted is not None and granted < 64 * 1024:
                    raise FactPayloadBudgetExceeded("fact_summary_csv_utf8_preflight_byte_limit")
                utf8_profile = _summary_csv_utf8_profile(raw)
        raw.seek(0)
        workspace = (_realtime_utf8_csv_workspace(utf8_profile[0], utf8_profile[3], utf8_profile[4], utf8_profile[5])
                     if utf8_profile is not None else
                     _realtime_csv_workspace(record_bytes, header_bytes, ascii_only=ascii_only)
                     if retain_consumer_row else _summary_csv_workspace(record_bytes))
        with payload_reservation(workspace, "fact_summary_csv_byte_limit") as granted:
            if granted is not None and granted < workspace:
                raise FactPayloadBudgetExceeded("fact_summary_csv_byte_limit")
            text = lines = None
            transport: Any = None
            reader: Any = None
            try:
                if utf8_profile is not None:
                    transport = io.BufferedReader(_SummaryUtf8Raw(raw, utf8_profile[2], utf8_profile[3], utf8_profile[4], utf8_profile[5]),
                                                  buffer_size=io.DEFAULT_BUFFER_SIZE)
                elif ascii_only:
                    transport = io.BufferedReader(_SummaryAsciiRaw(raw, has_bom), buffer_size=io.DEFAULT_BUFFER_SIZE)
                text = io.TextIOWrapper(transport if transport is not None else raw, encoding="utf-8-sig", newline="")
                lines = _SummaryPhysicalLines(text, record_bytes)
                reader = csv.DictReader(lines)
                reader.reader = _SummaryRecordReader(
                    reader.reader, lines, record_bytes,
                    first_record_bytes=header_bytes if retain_consumer_row else None,
                    record_chars=utf8_profile[0] if utf8_profile is not None else None,
                    first_record_chars=utf8_profile[1] if utf8_profile is not None else None)
                with csv_parser_field_limit(max(1, record_bytes)):
                    yield reader
            except Exception as error:
                if retain_consumer_row:
                    # Entry failures can precede the repository consumer's
                    # error handler; drop completed constructor/read roots too.
                    traceback.clear_frames(error.__traceback__)
                raise
            finally:
                # The caller also owns DictReader until its with exits. Detach
                # the C reader here, before refunding its field-buffer lease.
                if reader is not None:
                    reader.reader.close()
                    reader.reader = None
                reader = lines = None
                try:
                    if text is not None:
                        text.close()
                finally:
                    try:
                        if transport is not None:
                            transport.close()
                    finally:
                        text = transport = None


def summarize_spot_observation_fact(
    *,
    fact_path: Path,
    realtime_rows: Iterable[Mapping[str, Any]] | None = None,
    payload_reservation: Callable[[int, str], ContextManager[int | None]] | None = None,
    expected_sha256: str | None = None,
) -> dict[str, Any]:
    realtime_row_count = 0
    linked_rows = 0
    header: list[str] = []
    row_count = 0
    distinct_observation_key_count = 0
    distinct_poll_sequence_count = 0
    first_poll_seq: int | None = None
    last_poll_seq: int | None = None
    capture_status_counts: Counter[str] = Counter()
    binding_status_counts: Counter[str] = Counter()
    missing_field_counts: Counter[str] = Counter()
    diagnostic_field_counts: Counter[str] = Counter()
    evidence_code_count = 0
    provenance_code_count = 0
    per_service: dict[str, dict[str, int]] = {}
    invalid_identity_count = 0
    nonblank_key_count = 0

    reader = handle = row = key = identity = None
    missing: tuple[str, ...] | None = None
    distinct_state: sqlite3.Connection | None = None
    try:
        distinct_state = sqlite3.connect("")
        distinct_state.execute("PRAGMA journal_mode=OFF")
        distinct_state.execute("PRAGMA synchronous=OFF")
        distinct_state.execute("PRAGMA temp_store=FILE")
        distinct_state.execute(
            "CREATE TABLE observation_keys (value TEXT PRIMARY KEY) WITHOUT ROWID"
        )
        distinct_state.execute(
            "CREATE TABLE poll_sequences (service TEXT, value INTEGER, PRIMARY KEY(service, value)) WITHOUT ROWID"
        )
        distinct_state.execute(
            "CREATE TABLE realtime_keys "
            "(value TEXT PRIMARY KEY, occurrence_count INTEGER NOT NULL) WITHOUT ROWID"
        )
        observation_key_batch: list[tuple[str]] = []
        poll_sequence_batch: list[tuple[str, int]] = []
        realtime_key_batch: list[tuple[str, int]] = []

        def flush_distinct_state() -> None:
            if observation_key_batch:
                distinct_state.executemany(
                    "INSERT OR IGNORE INTO observation_keys(value) VALUES (?)",
                    observation_key_batch,
                )
                observation_key_batch.clear()
            if poll_sequence_batch:
                distinct_state.executemany(
                    "INSERT OR IGNORE INTO poll_sequences(service, value) VALUES (?, ?)",
                    poll_sequence_batch,
                )
                poll_sequence_batch.clear()
            if realtime_key_batch:
                distinct_state.executemany(
                    "INSERT INTO realtime_keys(value, occurrence_count) VALUES (?, ?) "
                    "ON CONFLICT(value) DO UPDATE SET "
                    "occurrence_count = occurrence_count + excluded.occurrence_count",
                    realtime_key_batch,
                )
                realtime_key_batch.clear()

        for row in realtime_rows or ():
            key = _text(row.get("spot_observation_key")).strip()
            if not key:
                continue
            realtime_row_count += 1
            realtime_key_batch.append((key, 1))
            if len(realtime_key_batch) >= _MANIFEST_SQL_BATCH_SIZE:
                flush_distinct_state()
        flush_distinct_state()

        if fact_path.exists() and fact_path.stat().st_size > 0:
            with _summary_fact_reader(fact_path, payload_reservation) as reader:
                try:
                    record_bytes = reader.reader.record_bytes if payload_reservation is not None else 0
                    header = list(reader.fieldnames or [])
                    for row in reader:
                        row_count += 1
                        key = _text(row.get("spot_observation_key")).strip()
                        if key:
                            nonblank_key_count += 1
                            observation_key_batch.append((key,))
                        identity = _poll_identity(row, check_key=True)
                        if identity is not None:
                            poll_sequence_batch.append(identity)
                        else:
                            invalid_identity_count += 1
                        if (
                            len(observation_key_batch) >= _MANIFEST_SQL_BATCH_SIZE
                            or len(poll_sequence_batch) >= _MANIFEST_SQL_BATCH_SIZE
                        ):
                            flush_distinct_state()
                        capture_status_counts[
                            _text(row.get("diagnostics_capture_status")).strip() or "missing"
                        ] += 1
                        binding_status_counts[
                            _text(row.get("diagnostics_binding_status")).strip() or "missing"
                        ] += 1
                        for fact_column in (
                            SPOT_OBSERVATION_FACT_MANIFEST_DIAGNOSTIC_FIELDS
                        ):
                            if _text(row.get(fact_column)).strip():
                                diagnostic_field_counts[fact_column] += 1
                        missing, codes, provenance_codes = _summary_diagnostic_counts(
                            row, record_bytes, payload_reservation)
                        missing_field_counts.update(missing)
                        evidence_code_count += codes
                        provenance_code_count += provenance_codes
                        row = key = identity = missing = None
                finally:
                    # These caller roots must be dropped before the helper
                    # closes its reader and returns the parser reservation.
                    row = key = identity = missing = None

        # Parsing is finished. Do not retain the last row, decoded provenance
        # or CSV reader's field buffer through SQL aggregation and hashing.
        reader = handle = row = key = identity = missing = None
        flush_distinct_state()
        distinct_observation_key_count = int(
            distinct_state.execute(
                "SELECT COUNT(*) FROM observation_keys"
            ).fetchone()[0]
        )
        poll_sequence_summary = distinct_state.execute(
            "SELECT MIN(value), MAX(value), COUNT(*) FROM poll_sequences"
        ).fetchone()
        if poll_sequence_summary is not None:
            first_poll_seq = poll_sequence_summary[0]
            last_poll_seq = poll_sequence_summary[1]
            distinct_poll_sequence_count = int(poll_sequence_summary[2])
        for service, first, last, count in distinct_state.execute(
            "SELECT service, MIN(value), MAX(value), COUNT(*) FROM poll_sequences GROUP BY service ORDER BY service"
        ):
            per_service[service] = {"first_poll_seq": first, "last_poll_seq": last,
                                    "distinct_poll_count": count, "poll_seq_gap_count": last-first+1-count}
        linked_summary = distinct_state.execute(
            "SELECT COALESCE(SUM(realtime_keys.occurrence_count), 0) "
            "FROM realtime_keys "
            "INNER JOIN observation_keys "
            "ON observation_keys.value = realtime_keys.value"
        ).fetchone()
        if linked_summary is not None:
            linked_rows = int(linked_summary[0] or 0)
    finally:
        # A retained error may keep this frame; clear our consumed roots even
        # when parsing failed. Other/caller traceback frames remain separate.
        reader = handle = row = key = identity = missing = None
        if distinct_state is not None:
            distinct_state.close()

    poll_seq_gap_count = sum(item["poll_seq_gap_count"] for item in per_service.values())
    missing_provenance_count = max(0, evidence_code_count - provenance_code_count)
    provenance_coverage_pct = (
        provenance_code_count / evidence_code_count * 100.0 if evidence_code_count else 100.0
    )
    missing_rows = realtime_row_count - linked_rows
    link_coverage_pct = (
        linked_rows / realtime_row_count * 100.0 if realtime_row_count else 0.0
    )
    return {
        "header": header,
        "row_count": row_count,
        "distinct_observation_key_count": distinct_observation_key_count,
        "first_poll_seq": first_poll_seq,
        "last_poll_seq": last_poll_seq,
        "poll_seq_gap_count": max(0, poll_seq_gap_count),
        "poll_completeness_rule_version": "spot-poll-completeness-v2",
        "per_service_poll_ranges": per_service,
        "duplicate_observation_key_count": nonblank_key_count-distinct_observation_key_count,
        "invalid_poll_identity_count": invalid_identity_count,
        "sha256": _file_sha256(fact_path, payload_reservation=payload_reservation,
                               expected_sha256=expected_sha256),
        "link_coverage": {
            "realtime_rows_with_observation_key": realtime_row_count,
            "linked_rows": linked_rows,
            "missing_fact_key_rows": missing_rows,
            "coverage_pct": round(link_coverage_pct, 6),
        },
        "diagnostic_field_coverage": {
            manifest_key: diagnostic_field_counts[fact_column]
            for fact_column, manifest_key in SPOT_OBSERVATION_FACT_MANIFEST_DIAGNOSTIC_FIELDS.items()
        },
        "diagnostics_capture_status_counts": dict(sorted(capture_status_counts.items())),
        "diagnostics_binding_status_counts": dict(sorted(binding_status_counts.items())),
        "diagnostics_missing_field_counts": dict(sorted(missing_field_counts.items())),
        "evidence_provenance_coverage": {
            "evidence_code_count": evidence_code_count,
            "provenance_code_count": provenance_code_count,
            "missing_provenance_count": missing_provenance_count,
            "coverage_pct": round(provenance_coverage_pct, 6),
        },
    }


def _file_sha256(path: Path, *,
                 payload_reservation: Callable[[int, str], ContextManager[int | None]] | None = None,
                 expected_sha256: str | None = None) -> str:
    if not path.exists() or not path.is_file():
        return ""
    digest = _file_sha256_digest(path, payload_reservation=payload_reservation)
    if expected_sha256 is not None:
        if not _sha256_matches(digest, expected_sha256, payload_reservation):
            raise RuntimeError("retired observation fact does not match its captured manifest")
        # The runtime caller already owns this immutable string. A newly
        # rendered digest never escapes its temporary comparison lease.
        return expected_sha256
    return digest.hexdigest()  # Legacy standalone/offline result ownership.


def _sha256_matches(
    digest: Any, expected: str,
    payload_reservation: Callable[[int, str], ContextManager[int | None]] | None,
) -> bool:
    # SHA256 renders exactly 64 ASCII characters. Hash-state, object and
    # allocator overhead are separate from these character contents.
    reservation = (payload_reservation(64, "fact_summary_hex_byte_limit")
                   if payload_reservation is not None else nullcontext())
    actual = None
    with reservation as granted:
        if granted is not None and granted < 64:
            raise FactPayloadBudgetExceeded("fact_summary_hex_byte_limit")
        try:
            return (actual := digest.hexdigest()) == expected
        except Exception as error:
            if payload_reservation is not None:
                traceback.clear_frames(error.__traceback__)
            raise
        finally:
            actual = None


def _file_sha256_digest(path: Path, *,
                        payload_reservation: Callable[[int, str], ContextManager[int | None]] | None = None) -> Any:
    digest = hashlib.sha256()
    reservation = (payload_reservation(FACT_DIGEST_BUFFER_BYTES, "fact_summary_hash_byte_limit")
                   if payload_reservation is not None else nullcontext())
    with reservation as granted:
        # One content buffer, including EOF reads. Unbuffered I/O avoids a
        # hidden read buffer; released views cannot retain it in a traceback
        # after the reservation is returned. Offline callers keep compatibility.
        scratch = FACT_DIGEST_BUFFER_BYTES if granted is None else granted
        if not 0 < scratch <= FACT_DIGEST_BUFFER_BYTES:
            raise ValueError("SPOT summary hash reservation must grant a positive bounded window")
        with memoryview(bytearray(scratch)) as window:
            with path.open("rb", buffering=0) as handle:
                while count := handle.readinto(window):
                    with window[:count] as chunk:
                        digest.update(chunk)
    return digest


def _fact_spool_path(fact_path: Path) -> Path:
    return fact_path.with_name(f"{fact_path.name}.failed.jsonl")


def _spool_file_stamp(info: os.stat_result) -> tuple[int, int, int, int]:
    return info.st_dev, info.st_ino, info.st_size, info.st_mtime_ns


def _spool_segment_directory(spool_path: Path) -> Path:
    return spool_path.with_name(f"{spool_path.name}.segments-v{FACT_SPOOL_STORAGE_VERSION}")


def _spool_segment_paths(spool_path: Path) -> list[Path]:
    return _matching_spool_paths(_spool_segment_directory(spool_path), "segment-*.jsonl")


def _matching_spool_paths(directory: Path, pattern: str) -> list[Path]:
    # Path.glob suppresses access errors; unavailable storage is not empty.
    try:
        with os.scandir(directory) as entries:
            return sorted(directory / entry.name for entry in entries if fnmatch(entry.name, pattern))
    except FileNotFoundError:
        return []  # No segment directory is needed before the first spool write.


def _count_spool_rows(spool_path: Path, offset: int = 0) -> int:
    """Count physical nonblank rows without allocating an unbounded line."""
    count = 0
    row_has_content = False
    with spool_path.open("rb") as handle:
        handle.seek(offset)
        while chunk := handle.readline(min(64 * 1024, FACT_SPOOL_RECOVERY_BYTE_LIMIT)):
            row_has_content = row_has_content or bool(chunk.strip())
            if chunk.endswith(b"\n"):
                count += int(row_has_content)
                row_has_content = False
    return count + int(row_has_content)


def _spool_pending_paths(spool_path: Path) -> list[Path]:
    archive_pattern = f"{spool_path.stem}.*.schema-mismatch{spool_path.suffix}"
    return [spool_path, *_spool_segment_paths(spool_path), *_matching_spool_paths(spool_path.parent, archive_pattern)]


def _has_retained_fact_spool(fact_path: Path) -> bool:
    for path in _spool_pending_paths(_fact_spool_path(fact_path)):
        try:
            info = path.lstat()
        except FileNotFoundError:
            continue
        if not stat.S_ISREG(info.st_mode) or info.st_size:
            return True
    return False


def is_spot_observation_fact_filename(name: str) -> bool:
    segment = _FACT_SEGMENT_FILENAME.fullmatch(name)
    return name == SPOT_OBSERVATION_FACT_FILENAME or (segment is not None and int(segment[1]) > 0)


def select_spot_observation_fact_segment(canonical_path: Path) -> Path:
    """Bind a new runtime owner without rewriting any prior fact or manifest.

    The caller serializes owner creation. A new sibling is published by exclusive
    creation only; a restart before its header was written reuses the empty file.
    Prior recovery must stay with its original CSV and duplicate checks.
    """
    newest = canonical_path
    sequence = 0
    recovery_owners = set()
    try:
        with os.scandir(canonical_path.parent) as entries:
            for entry in entries:
                match = _FACT_SEGMENT_FILENAME.fullmatch(entry.name)
                if match is not None and int(match[1]) > sequence:
                    sequence = int(match[1])
                    newest = canonical_path.with_name(entry.name)
                fact_name, separator, _ = entry.name.partition(".failed")
                if separator and is_spot_observation_fact_filename(fact_name):
                    recovery_owners.add(fact_name)
    except FileNotFoundError:
        return canonical_path

    # An older build or a restored directory can leave recovery at another
    # segment. The latest writer cannot replay it against a different CSV.
    for fact_name in recovery_owners - {newest.name}:
        if _has_retained_fact_spool(canonical_path.with_name(fact_name)):
            raise RuntimeError("earlier observation fact segment has retained recovery")
    try:
        before = newest.lstat()
    except FileNotFoundError:
        if sequence:
            raise RuntimeError("selected observation fact segment disappeared") from None
        return canonical_path
    if not stat.S_ISREG(before.st_mode) or not before.st_ino or before.st_nlink != 1:
        raise RuntimeError("observation fact segment identity unavailable")
    if before.st_size < FACT_STARTUP_SEGMENT_BYTES or _has_retained_fact_spool(newest):
        return newest

    # Check the schema and terminal byte without parsing historic rows. This
    # permits a new independent CSV; it does not certify the historical CSV.
    stamp = _spool_file_stamp(before)
    with newest.open("rb") as handle:
        if _spool_file_stamp(os.fstat(handle.fileno())) != stamp:
            raise RuntimeError("observation fact segment changed before inspection")
        prefix = handle.readline(io.DEFAULT_BUFFER_SIZE)
        handle.seek(-1, os.SEEK_END)
        terminated = handle.read(1) == b"\n"
        if _spool_file_stamp(os.fstat(handle.fileno())) != stamp:
            raise RuntimeError("observation fact segment changed during inspection")
    if _spool_file_stamp(newest.lstat()) != stamp:
        raise RuntimeError("observation fact segment changed after inspection")
    if not terminated or not prefix.endswith(b"\n"):
        return newest
    try:
        header = next(csv.reader([prefix.decode("utf-8-sig")], strict=True))
    except (UnicodeError, csv.Error):
        return newest
    if header != SPOT_OBSERVATION_FACT_COLUMNS or _has_retained_fact_spool(newest):
        return newest
    if sequence == 99_999_999:
        raise RuntimeError("observation fact segment sequence exhausted")
    successor = canonical_path.with_name(f"{canonical_path.stem}.part-{sequence + 1:08d}.csv")
    with successor.open("xb"):
        pass
    return successor


def _spool_pending_count(spool_path: Path) -> int:
    return sum(_count_spool_rows(path) for path in _spool_pending_paths(spool_path)
               if path.exists() and path.stat().st_size)


def _positive_int_or_none(value: Any) -> int | None:
    if value is None or isinstance(value, bool):
        return None
    try:
        parsed = int(str(value).strip())
    except (TypeError, ValueError):
        return None
    return parsed if parsed > 0 else None


def build_spot_observation_key(snapshot: Mapping[str, Any]) -> str:
    identity = _poll_identity(snapshot)
    completed_at = _text(snapshot.get("spot_last_poll_completed_at"))
    if identity is None or not completed_at or _is_startup_pending_snapshot(snapshot):
        return ""
    service_id, poll_seq = identity
    return f"{service_id}:{poll_seq}"


def _poll_identity(snapshot: Mapping[str, Any], *, check_key: bool = False) -> tuple[str, int] | None:
    service = snapshot.get("spot_service_instance_id")
    seq = snapshot.get("spot_poll_seq")
    if not isinstance(service, str) or not service.strip() or service != service.strip() or ":" in service:
        return None
    if isinstance(seq, bool) or not isinstance(seq, (str, int)) or not re.fullmatch(r"[1-9][0-9]*", str(seq)):
        return None
    number = int(seq)
    if number > 2**63-1:
        return None
    if check_key and snapshot.get("spot_observation_key") != f"{service}:{number}":
        return None
    return service, number


def _positive_poll_seq_text(value: Any) -> str:
    if value is None or isinstance(value, bool):
        return ""
    try:
        parsed = int(str(value).strip())
    except (TypeError, ValueError):
        return ""
    if parsed <= 0:
        return ""
    return str(parsed)


def _is_startup_pending_snapshot(snapshot: Mapping[str, Any]) -> bool:
    return (
        _text(snapshot.get("spot_poll_status")) == "not_attempted"
        or _text(snapshot.get("temperature_output_status")) == "startup_pending"
        or _text(snapshot.get("temperature_status_shadow")) == "startup_pending"
    )


def _diagnostics_field_status_for_fact(snapshot: Mapping[str, Any]) -> dict[str, str]:
    parsed = parse_diagnostics_field_status(snapshot.get("diagnostics_field_status"))
    if parsed:
        return {
            field: parsed.get(field, "missing") for field in SPOT_DIAGNOSTIC_OUTPUT_FIELDS
        }
    return {
        field: "success" if _diagnostic_value_present(snapshot.get(field)) else "missing"
        for field in SPOT_DIAGNOSTIC_OUTPUT_FIELDS
    }


def _diagnostic_value_for_fact(snapshot: Mapping[str, Any], field: str) -> str:
    validated_value = _text(snapshot.get(field))
    if validated_value:
        return validated_value
    raw_values = snapshot.get("diagnostics_raw_values")
    if not isinstance(raw_values, Mapping):
        return ""
    return _text(raw_values.get(field))


def _build_evidence_provenance_json(
    snapshot: Mapping[str, Any],
    evidence_codes: Iterable[str],
    field_status: Mapping[str, str],
) -> str:
    captured_at = _text(snapshot.get("diagnostics_captured_at"))
    age_ms = _finite_non_negative_float_or_none(snapshot.get("diagnostics_age_ms"))
    max_age_ms = _finite_non_negative_float_or_none(snapshot.get("diagnostics_max_age_ms"))
    source = _text(snapshot.get("diagnostics_source")) or "unknown"
    collection_mode = _text(snapshot.get("diagnostics_collection_mode")) or "async_fact_only"
    snapshot_id = _text(snapshot.get("diagnostics_snapshot_id"))
    source_poll_seq = _positive_int_or_none(snapshot.get("diagnostics_source_poll_seq"))
    binding_status = _text(snapshot.get("diagnostics_binding_status")) or "missing"
    provenance: dict[str, Any] = {}
    for code in evidence_codes:
        field_name = SPOT_DIAGNOSTIC_EVIDENCE_FIELDS.get(code)
        if not field_name:
            continue
        provenance[code] = {
            "captured_at": captured_at,
            "age_ms": age_ms,
            "max_age_ms": max_age_ms,
            "source": source,
            "collection_mode": collection_mode,
            "field": field_name,
            "field_status": field_status.get(
                field_name,
                "success" if _diagnostic_value_present(snapshot.get(field_name)) else "missing",
            ),
            "snapshot_id": snapshot_id,
            "source_poll_seq": source_poll_seq,
            "binding_status": binding_status,
        }
    settings = temperature_persistence_identity(snapshot)
    if settings is not None:
        provenance[TEMPERATURE_PERSISTENCE_IDENTITY_ROW_KEY] = temperature_persistence_identity_digest(settings)
    if not provenance:
        return ""
    return json.dumps(provenance, ensure_ascii=False, separators=(",", ":"), sort_keys=True)


def build_spot_observation_fact(snapshot: Mapping[str, Any]) -> dict[str, str]:
    completed_at = _text(snapshot.get("spot_last_poll_completed_at"))
    diagnostics_present = _has_diagnostic_payload(snapshot)
    diagnostics_capture_status = _text(snapshot.get("diagnostics_capture_status"))
    if not diagnostics_capture_status:
        diagnostics_capture_status = "async_partial" if diagnostics_present else "missing"
    diagnostics_captured_at = _text(snapshot.get("diagnostics_captured_at")) or completed_at
    diagnostics_age_ms = _text(snapshot.get("diagnostics_age_ms"))
    diagnostics_binding_status = _text(snapshot.get("diagnostics_binding_status"))
    if not diagnostics_binding_status:
        diagnostics_binding_status = "unbound" if diagnostics_present else "missing"
    diagnostics_collection_mode = (
        _text(snapshot.get("diagnostics_collection_mode")) or "async_fact_only"
    )
    diagnostics_field_status = _diagnostics_field_status_for_fact(snapshot)
    diagnostics_missing_fields = parse_diagnostics_missing_fields(
        snapshot.get("diagnostics_missing_fields")
    )
    if not diagnostics_missing_fields:
        diagnostics_missing_fields = tuple(
            field for field, status in diagnostics_field_status.items() if status != "success"
        )
    evidence_codes = encode_spot_diagnostic_evidence_codes(snapshot)
    parsed_evidence_codes = parse_spot_diagnostic_evidence_codes(evidence_codes)
    return {
        "spot_observation_fact_schema_version": SPOT_OBSERVATION_FACT_SCHEMA_VERSION,
        "spot_observation_key": build_spot_observation_key(snapshot),
        "spot_service_instance_id": _text(snapshot.get("spot_service_instance_id")),
        "spot_poll_seq": _text(snapshot.get("spot_poll_seq")),
        "spot_observation_seq": _text(snapshot.get("spot_observation_seq")),
        "spot_poll_status": _text(snapshot.get("spot_poll_status")),
        "spot_raw_validity": _text(snapshot.get("spot_raw_validity")),
        "spot_device_status_code": _text(snapshot.get("spot_device_status_code")),
        "spot_temperature_raw": _text(snapshot.get("spot_raw_value_text")),
        "spot_raw_payload_hash": _text(snapshot.get("spot_raw_payload_hash")),
        "spot_error_code": _text(snapshot.get("spot_error_code")),
        "spot_http_status_code": _text(snapshot.get("spot_http_status_code")),
        "spot_response_length_bytes": _text(snapshot.get("spot_response_content_length")),
        "spot_raw_payload_truncated": "false",
        "spot_raw_payload_encoding": "utf-8-replace" if snapshot.get("spot_raw_value_text") is not None else "",
        "spot_last_poll_started_at": _text(snapshot.get("spot_last_poll_started_at")),
        "spot_last_poll_completed_at": completed_at,
        "spot_poll_duration_ms": _text(spot_poll_duration_output(snapshot.get("spot_poll_duration_ms"), snapshot.get("spot_poll_duration_status"))[0]),
        "spot_poll_duration_status": spot_poll_duration_output(snapshot.get("spot_poll_duration_ms"), snapshot.get("spot_poll_duration_status"))[1],
        "diagnostics_captured_at": diagnostics_captured_at,
        "diagnostics_capture_status": diagnostics_capture_status,
        "diagnostics_age_ms": diagnostics_age_ms,
        "diagnostics_snapshot_id": _text(snapshot.get("diagnostics_snapshot_id")),
        "diagnostics_source_poll_seq": _text(snapshot.get("diagnostics_source_poll_seq")),
        "diagnostics_binding_status": diagnostics_binding_status,
        "diagnostics_missing_fields": json.dumps(
            list(diagnostics_missing_fields), ensure_ascii=False, separators=(",", ":")
        ),
        "diagnostics_field_status_json": json.dumps(
            diagnostics_field_status, ensure_ascii=False, separators=(",", ":"), sort_keys=True
        ),
        "diagnostics_source": diagnostics_collection_mode,
        "spot_diagnostic_evidence_codes": evidence_codes,
        "evidence_provenance_json": _build_evidence_provenance_json(
            snapshot,
            parsed_evidence_codes,
            diagnostics_field_status,
        ),
        "alarmstatus": _diagnostic_value_for_fact(snapshot, "alarmstatus"),
        "signalpc": _diagnostic_value_for_fact(snapshot, "signalpc"),
        "d1temperature": _diagnostic_value_for_fact(snapshot, "d1temperature"),
        "d2temperature": _diagnostic_value_for_fact(snapshot, "d2temperature"),
        "e1out": _diagnostic_value_for_fact(snapshot, "e1out"),
        "e2out": _diagnostic_value_for_fact(snapshot, "e2out"),
        "itemperature": _diagnostic_value_for_fact(snapshot, "itemperature"),
        "appnumber": _diagnostic_value_for_fact(snapshot, "appnumber"),
        "instrument_info": _text(snapshot.get("instrument_info")),
        "peak_picker_enabled": _text(snapshot.get("peak_picker_enabled")),
        "peak_picker_threshold": _text(snapshot.get("peak_picker_threshold")),
        "peak_picker_off_delay_ms": _text(snapshot.get("peak_picker_off_delay_ms")),
        "peak_picker_off_mode": _text(snapshot.get("peak_picker_off_mode")),
        "actuator_position": _text(snapshot.get("actuator_position")),
        "actuator_scan_state": _text(snapshot.get("actuator_scan_state")),
        "actuator_peak_found": _text(snapshot.get("actuator_peak_found")),
        "low_signal_alarm_enabled": _text(snapshot.get("low_signal_alarm_enabled")),
        "low_signal_threshold_pc": _text(snapshot.get("low_signal_threshold_pc")),
        "low_signal_comparator": _text(snapshot.get("low_signal_comparator")),
        "low_signal_comparator_verified": _text(snapshot.get("low_signal_comparator_verified")),
        "spot_app_mode": _text(snapshot.get("spot_app_mode")),
        "spot_range_min_c": _text(snapshot.get("spot_range_min_c")),
        "spot_range_max_c": _text(snapshot.get("spot_range_max_c")),
        "window_obscuration_pc": _text(snapshot.get("window_obscuration_pc")),
        "focus_mm": _text(snapshot.get("focus_mm")),
    }


def encode_spot_diagnostic_evidence_codes(snapshot: Mapping[str, Any]) -> str:
    codes = derive_spot_diagnostic_evidence_codes(snapshot)
    if not codes and not _has_diagnostic_payload(snapshot) and not snapshot.get("spot_diagnostic_evidence_codes"):
        return ""
    return json.dumps(list(codes), ensure_ascii=False, separators=(",", ":"))


def derive_spot_diagnostic_evidence_codes(snapshot: Mapping[str, Any]) -> tuple[str, ...]:
    evidence = set(parse_spot_diagnostic_evidence_codes(snapshot.get("spot_diagnostic_evidence_codes")))
    evidence.difference_update(
        {
            "signal_below_threshold",
            "signal_below_configured_threshold_alarm_disabled",
            "signal_at_or_above_configured_threshold",
            "signalpc_present_comparator_unverified",
        }
    )
    if _truthy(snapshot.get("target_absent_verified")):
        evidence.add("target_absent_verified")
    if _truthy(snapshot.get("target_out_of_fov_evidence")):
        evidence.add("target_out_of_fov_evidence")
    if _truthy(snapshot.get("actuator_position_changed")):
        evidence.add("actuator_position_changed")
    if _truthy(snapshot.get("measurement_range_configured")):
        evidence.add("measurement_range_configured")
    if _truthy(snapshot.get("detector_below_measurement_range")):
        evidence.add("detector_below_measurement_range")
    if not _truthy(snapshot.get("low_signal_alarm_enabled")):
        evidence.discard("signal_below_threshold")

    alarmstatus = _alarmstatus_byte_or_none(snapshot.get("alarmstatus"))
    low_signal = derive_low_signal_evidence(
        alarmstatus=alarmstatus,
        signalpc=_signal_percent_or_none(snapshot.get("signalpc")),
        low_signal_alarm_enabled=_truthy(snapshot.get("low_signal_alarm_enabled")),
        low_signal_threshold_pc=_signal_percent_or_none(snapshot.get("low_signal_threshold_pc")),
        low_signal_comparator=_low_signal_comparator_or_none(snapshot.get("low_signal_comparator")),
        low_signal_comparator_verified=_truthy(snapshot.get("low_signal_comparator_verified")),
    )
    evidence.update(str(code) for code in low_signal["evidence_codes"])

    if alarmstatus is None and _alarmstatus_low_signal_active(snapshot.get("alarmstatus")):
        evidence.add("alarm_low_signal")

    actuator_scan_state = _normalize_token(snapshot.get("actuator_scan_state"))
    if actuator_scan_state in {"active", "in_progress", "moving", "scan", "scanning"}:
        evidence.add("actuator_scanning")

    peak_picker_off_mode = _normalize_token(snapshot.get("peak_picker_off_mode"))
    if _truthy(snapshot.get("peak_picker_enabled")) and peak_picker_off_mode in {
        "reset",
        "reset_output",
        "resetting",
        "off_mode_reset",
    }:
        evidence.add("peak_picker_off_mode_reset_configured")

    return tuple(sorted(code for code in evidence if code in SPOT_DIAGNOSTIC_EVIDENCE_CODES))


def parse_spot_diagnostic_evidence_codes(value: Any) -> tuple[str, ...]:
    if value is None or value == "":
        return ()
    raw_values: Iterable[Any]
    json_array = False
    if isinstance(value, str):
        stripped = value.strip()
        if not stripped:
            return ()
        if stripped.startswith("["):
            json_array = True
            try:
                parsed = json.loads(stripped)
            except json.JSONDecodeError:
                parsed = []
            raw_values = parsed if isinstance(parsed, list) else []
        else:
            raw_values = re.split(r"[,;|\s]+", stripped)
    elif isinstance(value, Iterable) and not isinstance(value, Mapping):
        raw_values = value
    else:
        raw_values = ()
    return tuple(sorted({str(code) for code in raw_values
                         if (not json_array or isinstance(code, str)) and str(code) in SPOT_DIAGNOSTIC_EVIDENCE_CODES}))


def _has_diagnostic_payload(snapshot: Mapping[str, Any]) -> bool:
    return any(_diagnostic_value_present(snapshot.get(field)) for field in SPOT_DIAGNOSTIC_FACT_FIELDS)


def _diagnostic_value_present(value: Any) -> bool:
    if value is None:
        return False
    if isinstance(value, bool):
        return value
    return bool(_text(value).strip())


def _truthy(value: Any) -> bool:
    if isinstance(value, bool):
        return value
    if value is None:
        return False
    return str(value).strip().lower() in {"1", "true", "yes", "y", "on", "enabled"}


def _signalpc_below_configured_threshold(snapshot: Mapping[str, Any]) -> Optional[bool]:
    signalpc = _signal_percent_or_none(snapshot.get("signalpc"))
    threshold = _signal_percent_or_none(snapshot.get("low_signal_threshold_pc"))
    comparator = _low_signal_comparator_or_none(snapshot.get("low_signal_comparator"))
    if signalpc is None or threshold is None or comparator is None:
        return None
    if comparator == "lt":
        return signalpc < threshold
    return signalpc <= threshold


def _signal_percent_or_none(value: Any) -> Optional[float]:
    if value is None or isinstance(value, bool):
        return None
    if isinstance(value, (float, int)):
        parsed = float(value)
    else:
        text = str(value).strip()
        if not text:
            return None
        if text.endswith("%"):
            text = text[:-1].strip()
        try:
            parsed = float(text)
        except ValueError:
            return None
    if not math.isfinite(parsed) or parsed < 0.0 or parsed > 100.0:
        return None
    return parsed


def _low_signal_comparator_or_none(value: Any) -> Optional[str]:
    raw = _text(value).strip().lower()
    if raw in LOW_SIGNAL_COMPARATORS:
        return raw
    if raw == "<":
        return "lt"
    if raw in {"<=", "le"}:
        return "lte"
    return None


def _alarmstatus_low_signal_active(value: Any) -> bool:
    alarmstatus = _alarmstatus_byte_or_none(value)
    if alarmstatus is not None:
        return bool(alarmstatus & LOW_SIGNAL_ALARM_BIT_MASK)
    normalized = _normalize_token(value)
    return "low_signal" in normalized or "lowsignal" in normalized


def _alarmstatus_byte_or_none(value: Any) -> Optional[int]:
    if value is None or isinstance(value, bool):
        return None
    if isinstance(value, int):
        parsed = value
    else:
        text = str(value).strip()
        if not text:
            return None
        try:
            parsed = int(text, 0)
        except ValueError:
            return None
    if parsed < 0 or parsed > 255:
        return None
    return parsed


def _finite_non_negative_float_or_none(value: Any) -> float | None:
    if value is None or isinstance(value, bool):
        return None
    try:
        parsed = float(value)
    except (TypeError, ValueError):
        return None
    if not math.isfinite(parsed) or parsed < 0:
        return None
    return parsed


def _json_object(value: Any) -> dict[str, Any]:
    raw: object = value
    if isinstance(value, str):
        try:
            raw = json.loads(value)
        except json.JSONDecodeError:
            return {}
    if not isinstance(raw, Mapping):
        return {}
    return {str(key): item for key, item in raw.items()}


def _normalize_token(value: Any) -> str:
    return re.sub(r"[^a-z0-9]+", "_", _text(value).strip().lower()).strip("_")


def _text(value: Any) -> str:
    if value is None:
        return ""
    return str(value)
