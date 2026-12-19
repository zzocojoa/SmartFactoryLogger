import csv
from collections import Counter
from contextlib import ExitStack, contextmanager, nullcontext
from dataclasses import dataclass
import hashlib
import io
import json
import logging
import math
import os
import queue
import stat
import threading
import time
import traceback
from datetime import date, datetime, timezone
from pathlib import Path
from typing import Any, BinaryIO, Callable, ContextManager, Optional, Iterable, Iterator, Literal, Mapping, Protocol, TextIO, Tuple, cast
from uuid import uuid4
from pydantic import ValidationError

from .. import config
from .. import constants
from backend.Observability.csv_lock_trace import (
    csv_admission_detail,
    csv_admission_queue,
    observed_csv_lock,
    put_csv_admission,
)
from backend.Observability.health_detail import detail_lock
from backend.FacilityData.changeover_candidate_resolution_fact import (
    CHANGEOVER_CANDIDATE_RESOLUTION_FACT_FILENAME,
    PROCESS_PHASE_EVENT_FACT_FILENAME,
    build_changeover_candidate_resolution_fact_manifest,
    build_process_phase_event_fact_manifest,
)
from backend.FacilityData.schemas import FactoryData
from backend.FacilityData.metadata_publication import MetadataFile
from backend.FacilityData.persistence_payload import (
    NativeCsvSizingError, PayloadBudgetExceeded, csv_parser_field_limit, csv_record_sizes,
    decoded_string_bytes, encode_json_payload, prepare_json_payload,
)
from backend.FacilityData.persistence_pressure import StoragePressureSample, storage_output_counts
from backend.FacilityData.persistence_outcomes import (
    CURRENT_STATE_CONTRACT, PendingOutputState, build_sink_state_counts, pending_output_state,
)
from backend.FacilityData.persistence_trace import (
    AdmissionRejectionLedger, PersistenceTraceWriter, TRACE_SEGMENT_BYTE_LIMIT, TRACE_SEGMENT_RECORD_LIMIT,
    create_persistence_trace_writer,
)
from backend.FacilityData.spot_observation import (
    SPOT_INVALID_SENTINEL_MEANINGS,
    SPOT_INVALID_SENTINEL_VALUES,
    SPOT_TEMPERATURE_MAX_C,
    SPOT_TEMPERATURE_MIN_C,
)
from backend.FacilityData.spot_diagnostics import (
    DIAGNOSTICS_BINDING_STATUSES,
    DIAGNOSTICS_CAPTURE_STATUSES,
    DIAGNOSTICS_SUPPRESSION_REASONS,
    configured_diagnostics_max_age_ms,
    parse_diagnostics_field_status,
    parse_diagnostics_missing_fields,
)
from backend.version import get_runtime_info, resolve_runtime_git_commit, validate_git_commit
from backend.FacilityData.process_phase import (
    PROCESS_PHASE_RULE_VERSION,
    ProcessPhaseDecision,
    ProcessPhaseInput,
    derive_process_phase_candidate,
)
from backend.FacilityData.spot_observation_fact import (
    SPOT_OBSERVATION_FACT_FILENAME,
    build_spot_observation_fact_manifest,
    build_spot_observation_key,
    parse_spot_diagnostic_evidence_codes,
    _summary_fact_reader,
    FACT_DIGEST_BUFFER_BYTES,
    _summary_csv_record_profile,
    _summary_csv_utf8_profile,
    _realtime_csv_workspace,
    _realtime_utf8_csv_workspace,
    _SummaryCsvPrefixRaw,
    _SummaryAsciiRaw,
    _SummaryUtf8Raw,
    _SummaryPhysicalLines,
    _SummaryRecordReader,
)
from backend.FacilityData.spot_config_provenance import build_spot_configuration_snapshot
from backend.FacilityData.persistence_identity import (
    CSV_PERSISTENCE_IDENTITY_WORKSPACE, IMAGE_PERSISTENCE_IDENTITY_WORKSPACE, build_csv_persistence_identity,
)
from backend.FacilityData.spot_image_fact import (
    SPOT_IMAGE_FACT_FILENAME,
    SPOT_IMAGE_FACT_FINAL_MANIFEST_FILENAME,
    SpotImageManifestSnapshot,
    _probe_storage_directory,
    build_spot_image_fact_manifest,
)
from backend.FacilityData.temperature_operational import (
    SPOT_ROW_FRESHNESS_RULE_VERSION,
    TEMPERATURE_OPERATIONAL_RULE_VERSION,
    TemperatureOperationalDecision,
    TemperatureOperationalInput,
    derive_temperature_operational_fields,
)


CSV_SCHEMA_VERSION_V2_3 = "2.3.1"
CSV_SCHEMA_VERSION_V2_4 = "2.4.2"
CSV_SCHEMA_VERSION_V2_5 = "2.5.2"
DERIVATION_VERSION = "cycle-heuristic-v1"
PROCESS_STATE_ONLINE_RULE_VERSION = "process-state-online-v1"
OPERATOR_METADATA_VERSION = "1.0.0"
TEMPERATURE_STATUS_RULE_VERSION = "temperature-status-shadow-v1"
SPOT_FRESHNESS_RULE_VERSION = "spot-freshness-shadow-v1"
SPOT_SENTINEL_MAP_VERSION = "spot-sentinel-ametek-rest-v1"
SPOT_VERIFIED_NO_TARGET_VALUES: tuple[str, ...] = ()
# Canonical SHA256 of the fixed sentinel_map returned below (sorted compact
# JSON, default ensure_ascii=True, UTF-8). Update with any contract change;
# test_fixed_sentinel_digest_reuses_verified_contract_without_rendering checks
# the full exported map. Sharing this immutable digest avoids per-sidecar
# unreserved JSON/UTF-8 temporaries and a freshly allocated hex string.
SPOT_SENTINEL_MAP_SHA256 = "9993c36a5595e2b4b992937d42871a760a602af95ae93585a350c72647b38d18"
from backend.FacilityData.freshness import (
    SPOT_CACHE_EXPIRY_THRESHOLD_SEC, cache_rejection_reason, clock_domain_id, finite_number,
    plc_source_is_usable,
    monotonic_age_ms,
    spot_poll_duration_output, spot_poll_duration_metadata,
)
from backend.FacilityData.spot_observation_queue import FactPersistencePending
SPOT_TEMPERATURE_RAW_MAX_LENGTH = 256
TEMPERATURE_QUALITY_MAPPING_VERSION = "temperature-quality-operational-v1"

SPOT_TEMPERATURE_SHADOW_COLUMNS = [
    "logger_service_instance_id",
    "logger_service_started_at",
    "extruder_process_state_online",
    "process_state_online_rule_version",
    "spot_target_state_observed_shadow",
    "spot_target_state_observed_source",
    "label_validation_state",
    "temperature_status_shadow",
    "temperature_status_rule_version",
    "spot_poll_status",
    "spot_raw_validity",
    "spot_cache_status",
    "spot_source_freshness",
    "temperature_value_origin",
    "cache_fallback_allowed",
    "spot_service_instance_id",
    "spot_service_started_at",
    "spot_poll_seq",
    "spot_observation_seq",
    "spot_temperature_observed_c",
    "spot_temperature_raw",
    "spot_temperature_raw_truncated",
    "spot_raw_payload_hash",
    "spot_raw_payload_encoding",
    "spot_http_status_code",
    "spot_device_status_code",
    "spot_error_code",
    "spot_poll_duration_ms",
    "spot_poll_duration_status",
    "spot_response_content_length",
    "spot_last_poll_started_at",
    "spot_last_poll_completed_at",
    "spot_last_response_at",
    "spot_last_valid_value_at",
    "spot_snapshot_age_ms",
    "spot_value_age_ms",
]

V1_CSV_COLUMNS = [
    "Date",
    "Time",
    "Temperature",
    "MainPress",
    "BilletLength",
    "Temp_F",
    "Temp_B",
    "Count",
    "Speed",
    "EndPos",
    "Mold1",
    "Mold2",
    "Mold3",
    "Mold4",
    "Mold5",
    "Mold6",
    "Billet_Temp",
    "At_Pre",
    "At_Temp",
    "DIE_ID",
    "Billet_CycleID",
]

V1_CSV_HEADER_ALIASES = {
    "Date": frozenset({"Date", "날짜"}),
    "Time": frozenset({"Time", "시간"}),
    "Temperature": frozenset({"Temperature", "Spot", "SPOT", "스팟온도"}),
    "MainPress": frozenset({"MainPress", "Press", "메인압력"}),
    "BilletLength": frozenset({"BilletLength", "Billet_Length", "빌렛길이"}),
    "Temp_F": frozenset({"Temp_F", "콘테이너온도 앞쪽"}),
    "Temp_B": frozenset({"Temp_B", "콘테이너온도 뒷쪽"}),
    "Count": frozenset({"Count", "생산카운터"}),
    "Speed": frozenset({"Speed", "현재속도"}),
    "EndPos": frozenset({"EndPos", "압출종료 위치", "압출 종료 위치"}),
    "Mold1": frozenset({"Mold1"}),
    "Mold2": frozenset({"Mold2"}),
    "Mold3": frozenset({"Mold3"}),
    "Mold4": frozenset({"Mold4"}),
    "Mold5": frozenset({"Mold5"}),
    "Mold6": frozenset({"Mold6"}),
    "Billet_Temp": frozenset({"Billet_Temp", "빌렛온도"}),
    "At_Pre": frozenset({"At_Pre", "대기압"}),
    "At_Temp": frozenset({"At_Temp", "대기온도"}),
    "DIE_ID": frozenset({"DIE_ID"}),
    "Billet_CycleID": frozenset({"Billet_CycleID"}),
}

V2_3_CSV_COLUMNS = [
    "schema_version",
    "sample_seq",
    "timestamp_local",
    "timestamp_utc",
    "ingest_timestamp",
    "captured_at_extruder",
    "captured_at_ls",
    "captured_at_spot",
    "Product_No_operator",
    "Mold_No_operator",
    "operator_metadata_valid",
    "operator_metadata_missing_fields",
    "operator_metadata_updated_at",
    *V1_CSV_COLUMNS,
    "MainRamPosition_D0010",
    "ContainerPosition_D0012",
    "MainPress_quality",
    "MainPress_missing_reason",
    "MainPress_unit",
    "Temperature_quality",
    "Temperature_missing_reason",
    "Temperature_unit",
    "Speed_quality",
    "Speed_missing_reason",
    "Speed_unit",
    "BilletLength_quality",
    "BilletLength_missing_reason",
    "BilletLength_unit",
    "DIE_ID_derived",
    "Billet_CycleID_derived",
    "derivation_version",
    "cycle_confidence",
    "cycle_state",
    *SPOT_TEMPERATURE_SHADOW_COLUMNS,
]

V2_4_OPERATIONAL_COLUMNS = [
    "temperature_output_status",
    "temperature_unavailable_reason",
    "temperature_expectedness_candidate",
    "temperature_under_range_cause_candidate",
    "temperature_cause_confidence",
    "temperature_cause_evidence_codes",
    "spot_effective_age_ms_at_row",
    "spot_effective_freshness_at_row",
    "spot_effective_value_age_ms_at_row",
    "spot_row_age_clock_status",
    "process_phase_candidate",
    "process_phase_rule_version",
    "phase_confirmation_state",
    "process_segment_id",
    "changeover_candidate_id",
    "spot_observation_key",
    "spot_image_capture_id_nearest",
    "spot_image_path_nearest",
    "spot_image_link_status_nearest",
    "spot_image_link_age_ms_nearest",
]

V2_4_CSV_COLUMNS = [
    *V2_3_CSV_COLUMNS,
    *V2_4_OPERATIONAL_COLUMNS,
]

V2_5_OPERATIONAL_HARDENING_COLUMNS = [
    "spot_value_age_clock_status",
]

V2_5_CSV_COLUMNS = [
    *V2_4_CSV_COLUMNS,
    *V2_5_OPERATIONAL_HARDENING_COLUMNS,
]

V2_CSV_COLUMNS = V2_3_CSV_COLUMNS

CSV_INJECTION_PREFIXES = ("=", "+", "-", "@")


_CHANGEOVER_LIFECYCLE_PHASES = {
    "setup_candidate",
    "pre_changeover_hold_candidate",
    "die_change_candidate",
    "setup_alignment_candidate",
    "changeover_candidate",
}
_CHANGEOVER_TERMINAL_EVIDENCE_PHASES = {
    "setup_candidate",
    "die_change_candidate",
    "setup_alignment_candidate",
    "changeover_candidate",
}
_PROCESS_SEGMENT_PHASES = {
    "production_stable",
    "production_stabilizing",
    "stopped_after_production_candidate",
    "possible_pre_changeover_hold",
    "idle_candidate",
    "unknown",
}

# Caller-supplied realtime hold candidates are weak until post-hoc evidence confirms them.
_EXTERNALLY_SUPPLIED_WEAK_PHASES = {
    "pre_changeover_hold_candidate": "stopped_after_production_candidate",
    "possible_pre_changeover_hold": "stopped_after_production_candidate",
}


@dataclass(frozen=True)
class V2CsvContract:
    schema_version: str
    columns: tuple[str, ...]
    operational_fields_enabled: bool
    temperature_hardening_enabled: bool
    column_hash: str


@dataclass
class _ProcessPhaseRuntimeState:
    committed_product_no: Optional[str] = None
    committed_mold_no: Optional[str] = None
    count_value: Optional[int] = None
    count_first_observed_at: Optional[datetime] = None
    count_recent_production_motion: bool = False
    active_changeover_candidate_id: Optional[str] = None
    active_changeover_start_sample_seq: Optional[int] = None
    active_changeover_terminal_eligible: bool = False
    process_segment_id: Optional[str] = None
    process_segment_phase: Optional[str] = None
    process_segment_start_sample_seq: Optional[int] = None


def _v2_column_hash(columns: Iterable[str]) -> str:
    return hashlib.sha256(
        json.dumps(list(columns), separators=(",", ":")).encode("utf-8")
    ).hexdigest()


CSV_PENDING_EVENT_LIMIT = 5000
CSV_FLUSH_INTERVAL_SECONDS = 1.0
CSV_PENDING_PAYLOAD_BYTE_LIMIT = 64 * 1024**2


class _CSVWriter(Protocol):
    def writerow(self, row: Iterable[Any], /) -> Any: ...

    def writerows(self, rows: Iterable[Iterable[Any]], /) -> None: ...


def _clear_completed_error_frames(exc: BaseException) -> None:
    errors = [exc]
    cleared = set()
    while errors:
        error = errors.pop()
        if id(error) in cleared:
            continue
        cleared.add(id(error))
        traceback.clear_frames(error.__traceback__)
        errors.extend(cause for cause in (error.__cause__, error.__context__) if cause is not None)


def _image_manifest_content_capacity(log_path: Path, raw_capture_path: str) -> int:
    # Returned path contents, stripped capture text, two distinct runtime
    # digests (stats and health), and the normalized mode (at most 'interval').
    # Source/config strings are borrowed; Path normalization/objects are separate.
    log_chars = max(1, sum(len(part) + 1 for part in log_path.parts))
    capture_chars = max(len(raw_capture_path), len("spot_images"))
    return 4 * (len(raw_capture_path) + 2 * (log_chars + 1)
                + capture_chars + len("spot_image_fact.part-00000000.csv")) + 128 + 8 + 64


class CSVOutputBudgetExceeded(RuntimeError):
    pass


class _CSVRecordUncertain(OSError):
    """An admitted row cannot safely be appended or considered persisted."""


CSV_ROW_READBACK_BYTES = 4096
CSV_ROW_DIGEST_BYTES = 32
CSV_ROW_RECEIPT_BYTES = 2 * CSV_ROW_DIGEST_BYTES
CSV_OUTPUT_CONTENT_CONTRACT = "CSV_ROW_CONTENT_V1"


@dataclass
class _CSVRowLocation:
    path: Path
    device: int
    inode: int
    offset: int
    length: int
    digest: bytes
    output_digest: bytes
    write_completed: bool = False
    data_reported: bool = False
    sink_id: Optional[str] = None
    evidence_sequence: Optional[int] = None
    file_extent_id: Optional[str] = None


class _CSVRecordOutput:
    def __init__(self, owner: "CSVLoggerService", handle: TextIO, path: Path, row: Iterable[Any],
                 columns: tuple[str, ...], values: tuple[str, ...]):
        self.owner, self.handle, self.path, self.row = owner, handle, path, row
        self.columns, self.values = columns, values

    def write(self, text: str) -> int:
        try:
            return self.owner._write_csv_record(self.handle, self.path, self.row, text, self.columns, self.values)
        finally:
            # Exception tracebacks must not outlive the output reservation with
            # an extra serialized row still attached to this frame.
            text = ""


def _csv_output_workspace(values: tuple[str, ...]) -> int:
    characters, encoded, width = csv_record_sizes(values)
    # A single empty field is quoted by the excel dialect.
    if values == ("",):
        characters += 2
        encoded += 2
    record_buffer = (characters // 32768 + 1) * 32768 * 4
    return (2 * record_buffer + characters * width + 2 * encoded + 3 + io.DEFAULT_BUFFER_SIZE
            + CSV_ROW_READBACK_BYTES + 3 * CSV_ROW_DIGEST_BYTES)


class _ReservedCSVWriter:
    """Keep a file open without retaining an unaccounted C CSV record buffer."""

    def __init__(self, owner: "CSVLoggerService", handle: TextIO, path: Path, columns: tuple[str, ...]):
        self._owner = owner
        self._handle = handle
        self._path = path
        self._columns = columns

    def writerow(self, row: Iterable[Any], /) -> Any:
        values = tuple("" if value is None else str(value) for value in row)
        with self._owner._reserve_csv_output(_csv_output_workspace(values)):
            writer = csv.writer(_CSVRecordOutput(self._owner, self._handle, self._path, row, self._columns, values))
            try:
                result = writer.writerow(values)
                self._handle.flush()
                self._owner._mark_csv_record_write_completed(row)
                return result
            finally:
                # csv.writer retains its largest UCS4 record until destroyed.
                # Drop it before releasing the reservation, including errors.
                del writer

    def writerows(self, rows: Iterable[Iterable[Any]], /) -> None:
        for row in rows:
            self.writerow(row)


@dataclass(frozen=True)
class CSVWriteConfig:
    generation: int
    log_dir: Path
    fallback_log_dir: Path
    auto_save: bool
    v1_enabled: bool
    v2_enabled: bool
    sidecar_enabled: bool
    v1_header: tuple[str, ...]
    v2_contract: V2CsvContract

    @property
    def required_sinks(self) -> tuple[str, ...]:
        if not self.auto_save:
            return ()
        return tuple(name for name, enabled in (("csv_v1", self.v1_enabled), ("csv_v2", self.v2_enabled))
                     if enabled)

    @property
    def header_workspace_bytes(self) -> int:
        # Headers are written sequentially. Leave room for the larger one so
        # accepted inputs cannot prevent an empty destination from being opened.
        headers = []
        if self.auto_save and self.v1_enabled and self.v1_header:
            headers.append(_csv_output_workspace(self.v1_header))
        if self.auto_save and self.v2_enabled:
            headers.append(_csv_output_workspace(self.v2_contract.columns))
        return max(headers, default=0)


@dataclass(frozen=True)
class CSVEventEnvelope:
    producer_instance_id: str
    producer_seq: int
    payload: bytes
    source_payload_hash: str
    write_config: CSVWriteConfig
    text_storage_bytes: int
    enqueued_monotonic: float
    data_due_monotonic: float
    clock_domain: str


@dataclass
class _CSVSidecarRecovery:
    csv_path: Path
    csv_identity: tuple[int, int]
    content: str
    expected_bytes: int
    expected_sha256: str
    reservation: ContextManager[None]
    next_retry_at: float
    retry_delay: float = 1.0
    created_identity: Optional[tuple[int, int]] = None
    unclosed_handle: TextIO | BinaryIO | None = None
    source_stamp: Optional[tuple[int, int, int, int]] = None
    source_sha256: Optional[str] = None
    staged_path: Optional[Path] = None
    staged_stamp: Optional[tuple[int, int, int, int]] = None
    closeout_summary: Optional[dict[str, Any]] = None
    publication_handles: tuple[MetadataFile, ...] = ()
    retired_path: Optional[Path] = None


@dataclass(frozen=True)
class _CSVSidecarUpdateRequest:
    operation: Literal["refresh", "suppress"]
    reason: str
    writes_drained: bool = False


@dataclass
class _CSVSidecarReceipt:
    csv_path: Path
    csv_identity: tuple[int, int]
    expected_bytes: int
    expected_sha256: str
    created_identity: tuple[int, int]
    next_check_at: float
    retry_delay: float = 1.0
    unclosed_handle: TextIO | BinaryIO | None = None
    reservation: Optional[ContextManager[None]] = None
    registration: Optional[tuple[tuple[int, int, int, int], V2CsvContract]] = None
    update_request: Optional[_CSVSidecarUpdateRequest] = None


class CSVLoggerService:
    def __init__(self, *, require_runtime_manifest_state: bool = False) -> None:
        self.running = False
        self.thread: Optional[threading.Thread] = None
        self.queue: queue.Queue[Optional[CSVEventEnvelope]] = csv_admission_queue(CSV_PENDING_EVENT_LIMIT)
        self._pending_events: dict[int, tuple[CSVEventEnvelope, set[str]]] = {}
        self._csv_admission_tokens: dict[int, int] = {}
        self._pending_row_events: dict[int, tuple[list, int, str]] = {}
        # Locations live only while the admitted rows remain pending. Paths are
        # shared with their writer; retained digest bytes have an explicit charge.
        self._pending_csv_locations: dict[int, _CSVRowLocation] = {}
        # Only the current v1/v2 handles own live extent records. Committed
        # boundaries reside in bounded trace segments, not a file-history list.
        self._csv_file_extents: dict[int, dict[str, Any]] = {}
        # Only current and still-admitted generations retain probe metadata.
        self._csv_storage_probes: dict[tuple[int, str], dict[str, Any]] = {}
        # A probe can leave resources without ever opening a CSV. Retain that
        # destination until manual recovery, even after OFF/config replacement.
        self._csv_probe_manual_targets: dict[tuple[int, str], Path] = {}
        self._csv_probe_files: dict[tuple[int, str], dict[str, Any]] = {}
        self._csv_sidecar_generations: dict[Path, int] = {}
        self._csv_sidecar_pending: dict[tuple[int, Path], dict[str, Any]] = {}
        self._csv_sidecar_recovery: dict[tuple[int, Path], _CSVSidecarRecovery] = {}
        self._csv_sidecar_receipts: dict[tuple[int, Path], _CSVSidecarReceipt] = {}
        self._csv_sidecar_update_lock = threading.RLock()
        self._csv_sidecar_write_failure_count = 0
        # Offline/compatibility reads have no admitted producer generation.
        # Keep uncertain cleanup separately; do not invent a required output.
        self._csv_metadata_read_failures: dict[Path, BinaryIO | None] = {}
        self._csv_metadata_read_reservations: dict[Path, ContextManager[None]] = {}
        self._csv_prefix_read_failures: dict[Path, tuple[Any, ...] | None] = {}
        self._csv_prefix_read_reservations: dict[Path, ExitStack] = {}
        self._csv_recovery_sinks: set[tuple[int, str]] = set()
        self._csv_probe_failure_count = 0
        self._csv_probe_workspace_bytes = 0
        self._csv_active_probe: Optional[tuple[int, str, Path, float]] = None
        self._uncertain_csv_paths: set[Path] = set()
        self._unclosed_csv_handles: dict[int, TextIO] = {}
        self._csv_manual_recovery_required = False
        self._csv_write_failure_count = 0
        self._last_csv_write_failure_reason: Optional[str] = None
        self._pending_row_copies: dict[int, list[str]] = {}
        self._pending_source_payload_bytes = 0
        self._pending_processing_payload_bytes = 0
        self._pending_decoded_payloads: dict[int, tuple[int, set[int]]] = {}
        self._completed_event_sequences: set[int] = set()
        self._processing_failure_count = 0
        self._last_processing_failure_seq: Optional[int] = None
        self._last_processing_failure_reason: Optional[str] = None
        self._failed_pending_sequences: set[int] = set()
        # At most one receipt per required sink of each retained admitted event.
        self._pending_csv_failure_evidence: dict[tuple[int, str], tuple[str, Optional[int]]] = {}
        self.logger = logging.getLogger("SmartFactoryLoggerV2")
        self._config_lock = threading.Lock()
        self._status_config_lock = threading.Lock()
        self._config_version = 0
        self._writer_context = threading.local()
        # CSV data logs path (User configured)
        self.active_log_dir = Path(config.LOG_PATH)
        self.fallback_log_dir = config.APP_DATA_DIR / "logs" / "data"
        self.auto_save = bool(config.AUTO_SAVE)
        self.csv_v1_enabled = bool(getattr(config, "CSV_V1_ENABLED", True))
        self.csv_v2_enabled = bool(getattr(config, "CSV_V2_ENABLED", False))
        self.csv_v2_sidecar_enabled = bool(getattr(config, "CSV_V2_SIDECAR_ENABLED", True))
        self.csv_v2_operational_fields_enabled = bool(
            getattr(config, "CSV_V2_OPERATIONAL_FIELDS_ENABLED", False)
        )
        self.csv_v2_temperature_hardening_enabled = bool(
            getattr(config, "CSV_V2_TEMPERATURE_HARDENING_ENABLED", False)
        )
        self._validate_temperature_hardening_contract(
            operational_fields_enabled=self.csv_v2_operational_fields_enabled,
            temperature_hardening_enabled=self.csv_v2_temperature_hardening_enabled,
        )
        self._active_v2_contract: Optional[V2CsvContract] = None
        self._ensure_csv_writer_enabled()
        self.csv_header = self._parse_header(config.CSV_HEADER)
        self._status_config = self._capture_write_config_locked()
        self._logpath_warned = False
        self._buffer_size = 0
        self._last_batch_size = 0
        self._drop_count = 0
        self._last_drop_at: Optional[float] = None
        self._last_enqueue_at: Optional[float] = None
        self._last_row_build_duration_ms: Optional[float] = None
        self._last_csv_flush_duration_ms: Optional[float] = None
        self._last_write_at: Optional[float] = None
        self._payload_bytes_ema: Optional[float] = None
        self._runtime_lock = threading.Lock()
        self._storage_failure_counts_lock = threading.Lock()
        self._csv_next_flush_monotonic: Optional[float] = None
        self._lifecycle_lock = threading.Lock()
        self._sample_seq = 0
        self._producer_seq = 0
        self._admission_ledger = AdmissionRejectionLedger()
        self._sink_accepted_counts: Counter[str] = Counter()
        self._sink_committed_counts: Counter[str] = Counter()
        self._sink_failed_counts: Counter[str] = Counter()
        self._fully_committed_event_count = 0
        self._terminal_failed_event_count = 0
        self._trace_start_seq = 0
        self._trace_stop_seq: Optional[int] = None
        self._trace_stop_recorded = False
        self._trace_config_generation: Optional[int] = None
        self._persistence_trace: Optional[PersistenceTraceWriter] = None
        self._trace_requested_settings: Optional[CSVWriteConfig] = None
        self._trace_boundary_failed = False
        self.logger_service_instance_id = str(uuid4())
        self.logger_service_started_at = datetime.now(timezone.utc).isoformat().replace("+00:00", "Z")
        self._sidecar_paths_written: set[str] = set()
        self._process_phase_runtime_state = _ProcessPhaseRuntimeState()
        self._v2_4_operational_lock = threading.Lock()
        self._v2_4_operational_rows_total = 0
        self._v2_4_temperature_output_status_counts: Counter[str] = Counter()
        self._v2_4_temperature_unavailable_reason_counts: Counter[str] = Counter()
        self._v2_4_sentinel_device_status_counts: Counter[str] = Counter()
        self._v2_4_process_phase_candidate_counts: Counter[str] = Counter()
        self._v2_4_stale_threshold_breach_count = 0
        self._v2_4_observation_fact_link_failure_count = 0
        self._v2_4_cached_fallback_accepted_count = 0
        self._v2_4_cached_fallback_rejected_count = 0
        self._v2_4_cached_fallback_rejected_reason_counts: Counter[str] = Counter()
        self._v2_4_origin_decision_mismatch_count = 0
        self._v2_4_comparator_unverified_count = 0
        self._v2_4_diagnostics_capture_status_counts: Counter[str] = Counter()
        self._v2_4_diagnostics_binding_status_counts: Counter[str] = Counter()
        self._v2_4_diagnostics_cause_suppressed_count = 0
        self._v2_4_diagnostics_cause_suppressed_reason_counts: Counter[str] = Counter()
        self._v2_4_unsupported_evidence_suppressed_count = 0
        self._v2_4_value_age_clock_anomaly_count = 0
        self._v2_4_last_sample_seq: Optional[int] = None
        self._v2_4_last_updated_at: Optional[str] = None
        self._current_v2_csv_path: Optional[Path] = None
        self._v2_persisted_sample_seq_by_path: dict[str, int] = {}
        self._v2_persisted_at_by_path: dict[str, str] = {}
        self._deferred_observation_closeouts: dict[Path, str] = {}
        self._shutdown_flush_succeeded: Optional[bool] = None
        self._runtime_write_failure_observed = False
        self._finalize_spot_image_manifest_on_stop = True
        self._finalize_spot_observation_manifest_on_stop = True
        self._allow_spot_observation_late_drain_on_stop = False
        self._require_runtime_manifest_state = bool(require_runtime_manifest_state)

    def start(self) -> None:
        with self._lifecycle_lock:
            existing_thread = self.thread
            if self.running:
                if existing_thread is None or not existing_thread.is_alive():
                    raise RuntimeError(
                        "CSV logger is marked running without a live worker thread."
                    )
                return
            if existing_thread is not None:
                raise RuntimeError(
                    "CSV logger cannot start until the previous worker generation "
                    "has completed stop()."
                )
            if self._persistence_trace is not None and (
                self._persistence_trace.snapshot()["pending_records"] or self._trace_boundary_failed
            ):
                raise RuntimeError("CSV trace evidence remains unresolved for the previous generation.")
            with observed_csv_lock(self._runtime_lock, "runtime", "start", 714):
                if self._csv_manual_recovery_required or self._uncertain_csv_paths or self._unclosed_csv_handles:
                    raise RuntimeError("CSV file state requires manual recovery before restart.")
                if self._pending_events:
                    raise RuntimeError("CSV output evidence remains unresolved for the previous generation.")
                if self._csv_sidecar_pending:
                    raise RuntimeError("CSV metadata remains unresolved for the previous generation.")
                if self._csv_metadata_read_failures:
                    raise RuntimeError("CSV metadata reader cleanup requires manual recovery before restart.")
                if self._csv_prefix_read_failures:
                    raise RuntimeError("CSV prefix reader cleanup requires manual recovery before restart.")
                admission = self._admission_ledger.snapshot()
                if (admission["pending_rejection_count"]
                        or (self._persistence_trace is not None and admission["pending_exclusion_count"])):
                    raise RuntimeError("CSV admission evidence remains unresolved for the previous generation.")
                self._trace_start_seq = self._producer_seq
                self._admission_ledger = AdmissionRejectionLedger(after_sequence=self._producer_seq)
                self._sink_accepted_counts.clear()
                self._sink_committed_counts.clear()
                self._sink_failed_counts.clear()
                self._fully_committed_event_count = 0
                self._terminal_failed_event_count = 0
                self._trace_requested_settings = None
            self._trace_stop_seq = None
            self._trace_stop_recorded = False
            self._trace_config_generation = None
            self._persistence_trace = None
            self._trace_boundary_failed = False
            self.thread = None
            self._shutdown_flush_succeeded = False
            self._runtime_write_failure_observed = False
            self._finalize_spot_image_manifest_on_stop = True
            self._finalize_spot_observation_manifest_on_stop = True
            self._allow_spot_observation_late_drain_on_stop = False
            with observed_csv_lock(self._runtime_lock, "runtime", "start", 748):
                self._csv_next_flush_monotonic = time.monotonic() + CSV_FLUSH_INTERVAL_SECONDS
                self._csv_storage_probes.clear()
                self._csv_probe_files.clear()
                self._csv_recovery_sinks.clear()
            self.running = True
            self.thread = threading.Thread(target=self._loop, name="CSVLogger", daemon=True)
            self.thread.start()

    def stop(
        self,
        *,
        timeout_sec: Optional[float] = 2.0,
        finalize_spot_image_manifest: bool = True,
        finalize_spot_observation_manifest: bool = True,
    ) -> bool:
        with self._lifecycle_lock:
            retiring_thread = self.thread
            if (
                retiring_thread is not None
                and retiring_thread.is_alive()
                and not finalize_spot_image_manifest
            ):
                # Once closeout is unsafe for a logger generation, a repeated
                # stop must not re-enable its final manifest.
                self._finalize_spot_image_manifest_on_stop = False
            if (
                retiring_thread is not None
                and retiring_thread.is_alive()
                and not finalize_spot_observation_manifest
            ):
                self._finalize_spot_observation_manifest_on_stop = False
                self._allow_spot_observation_late_drain_on_stop = True
            if self.running:
                # Admission uses the same lifecycle lock; later CLOSED requests
                # must not extend this producer generation's observed interval.
                self._trace_stop_seq = self._producer_seq
                with observed_csv_lock(self._runtime_lock, "runtime", "stop", 785):
                    self._admission_ledger.close(self._producer_seq)
                self.running = False
                try:
                    self.queue.put_nowait(None)
                except queue.Full:
                    pass
        if retiring_thread:
            retiring_thread.join(timeout=timeout_sec)
            stopped = not retiring_thread.is_alive()
            if not stopped:
                self.logger.warning("CSV logger thread did not stop within %.1f seconds.", timeout_sec)
            elif self._shutdown_flush_succeeded is not True:
                self.logger.warning("CSV logger stopped without a durable final flush.")
            if stopped:
                with self._lifecycle_lock:
                    flush_succeeded = self._shutdown_flush_succeeded is True
                    if self.thread is retiring_thread:
                        self.thread = None
            else:
                flush_succeeded = False
            with observed_csv_lock(self._runtime_lock, "runtime", "stop", 806):
                return (stopped and flush_succeeded and not self._csv_metadata_read_failures
                        and not self._csv_prefix_read_failures)
        with self._lifecycle_lock, observed_csv_lock(self._runtime_lock, "runtime", "stop", 809):
            if self._csv_metadata_read_failures or self._csv_prefix_read_failures:
                return False
            if self._shutdown_flush_succeeded is None:
                return True
            return self._shutdown_flush_succeeded is True

    def enqueue_detailed(self, data: FactoryData) -> dict[str, Any]:
        now = time.time()
        with self._lifecycle_lock, observed_csv_lock(self._config_lock, "config", "enqueue_detailed", 818):
            result = self._admit_csv_locked(data, now)
            if self.running:
                with observed_csv_lock(self._runtime_lock, "runtime", "enqueue_detailed", 821):
                    if (result["status"] not in ("ACCEPTED", "DISABLED") and self._persistence_trace is None
                            and self._trace_requested_settings is None):
                        self._trace_requested_settings = self._capture_write_config_locked()
                    self._admission_ledger.record(result["producer_seq"], result["status"],
                                                  result["reason"], result["config_generation"])
            return result

    def _admit_csv_locked(self, data: FactoryData, now: float) -> dict[str, Any]:
        # The public entry point holds lifecycle/config locks through accounting.
        self._producer_seq += 1
        write_config = self._capture_write_config_locked()
        result: dict[str, Any] = {
            "status": "ACCEPTED", "reason": None,
            "producer_instance_id": self.logger_service_instance_id,
            "producer_seq": self._producer_seq,
            "source_payload_hash": None,
            "config_generation": write_config.generation,
            "required_sinks": write_config.required_sinks,
        }
        if not self.running:
            return {**result, "status": "REJECTED_CLOSED", "reason": "persistence_closed"}
        if not write_config.auto_save:
            return {**result, "status": "DISABLED", "reason": "auto_save_disabled"}
        with observed_csv_lock(self._runtime_lock, "runtime", "_admit_csv_locked", 845):
            if self._csv_manual_recovery_required:
                self._drop_count += 1
                self._last_drop_at = now
                return {**result, "status": "REJECTED_UNAVAILABLE",
                        "reason": "csv_owner_requires_manual_recovery"}
        trace = self._persistence_trace
        blocked_reason = trace.snapshot()["admission_blocked_reason"] if trace is not None else None
        if blocked_reason is not None:
            with observed_csv_lock(self._runtime_lock, "runtime", "_admit_csv_locked", 854):
                self._drop_count += 1
                self._last_drop_at = now
            status = "REJECTED_UNAVAILABLE" if blocked_reason == "trace_manual_recovery" else "REJECTED_LIMIT"
            return {**result, "status": status, "reason": blocked_reason}
        reserved_bytes = 0
        payload = None
        envelope = None
        snapshot = None
        try:
            try:
                header_workspace = write_config.header_workspace_bytes
                with observed_csv_lock(self._runtime_lock, "runtime", "_admit_csv_locked", 866):
                    available = (CSV_PENDING_PAYLOAD_BYTE_LIMIT - self._pending_source_payload_bytes
                                 - self._pending_processing_payload_bytes - header_workspace)
                # Include internal clock/provenance fields. Default JSON
                # separators give a conservative bound for compact output.
                snapshot, encoded_size, characters, width = prepare_json_payload(dict(data), available)
                text_bytes = characters * width
                # iterencode chunks and their joined text coexist, then
                # the joined text and UTF-8 output coexist. Reserve the
                # larger phase, including wide Unicode text storage.
                required_bytes = max(2 * text_bytes, encoded_size + text_bytes)
                with observed_csv_lock(self._runtime_lock, "runtime", "_admit_csv_locked", 877):
                    if (self._pending_source_payload_bytes + self._pending_processing_payload_bytes
                            + required_bytes + header_workspace > CSV_PENDING_PAYLOAD_BYTE_LIMIT):
                        raise PayloadBudgetExceeded
                    self._pending_processing_payload_bytes += required_bytes
                    reserved_bytes = required_bytes
                # EMA serializes to UTF-8 bytes and then Python text. Use
                # this reserved workspace before retaining canonical bytes,
                # and size the same detached input rather than the caller's
                # potentially mutable model. The temporary model and JSON
                # copies are released when the estimator returns.
                payload_bytes = self._estimate_factory_data_bytes(FactoryData.model_construct(**snapshot))
                payload = encode_json_payload(snapshot, sort_keys=True, compact=True)
            except PayloadBudgetExceeded:
                with observed_csv_lock(self._runtime_lock, "runtime", "_admit_csv_locked", 891):
                    self._drop_count += 1
                    self._last_drop_at = now
                return {**result, "status": "REJECTED_LIMIT", "reason": "pending_byte_limit"}
            except (TypeError, ValueError, OverflowError):
                return {**result, "status": "INVALID", "reason": "snapshot_serialization_failed"}
            result["source_payload_hash"] = hashlib.sha256(payload).hexdigest()
            snapshot = None
            admission_detail = csv_admission_detail()
            with observed_csv_lock(self._runtime_lock, "runtime", "_admit_csv_locked", 899,
                                   detail=admission_detail):
                queue_limit = self.queue.maxsize
                pending_limit = min(queue_limit, CSV_PENDING_EVENT_LIMIT) if queue_limit > 0 else CSV_PENDING_EVENT_LIMIT
                if self.queue.full():
                    self._drop_count += 1
                    self._last_drop_at = now
                    return {**result, "status": "REJECTED_FULL", "reason": "queue_full"}
                if len(self._pending_events) >= pending_limit:
                    self._drop_count += 1
                    self._last_drop_at = now
                    return {**result, "status": "REJECTED_LIMIT", "reason": "pending_item_limit"}
                # Serialization has finished. Release scratch before
                # publishing so the worker can reserve decoding space.
                self._pending_processing_payload_bytes -= reserved_bytes - len(payload)
                reserved_bytes = len(payload)
                enqueued_at = time.monotonic()
                next_flush = self._csv_next_flush_monotonic
                due_at = max(enqueued_at, next_flush if next_flush is not None
                             else enqueued_at + CSV_FLUSH_INTERVAL_SECONDS)
                envelope = CSVEventEnvelope(self.logger_service_instance_id, self._producer_seq,
                                            payload, result["source_payload_hash"], write_config, characters * width,
                                            enqueued_at, due_at, clock_domain_id())
                try:
                    put_csv_admission(self.queue, envelope, admission_detail)
                except queue.Full:
                    self._drop_count += 1
                    self._last_drop_at = now
                    return {**result, "status": "REJECTED_FULL", "reason": "queue_full"}
                self._pending_events[envelope.producer_seq] = (envelope, set(write_config.required_sinks))
                self._sink_accepted_counts.update(write_config.required_sinks)
                # Transfer the retained bytes out of the serialization
                # reservation without briefly charging the payload twice.
                self._pending_source_payload_bytes += len(payload)
                self._pending_processing_payload_bytes -= len(payload)
                reserved_bytes -= len(payload)
                self._last_enqueue_at = now
                if self._payload_bytes_ema is None:
                    self._payload_bytes_ema = float(payload_bytes)
                else:
                    self._payload_bytes_ema = (self._payload_bytes_ema * 0.8) + (float(payload_bytes) * 0.2)
                if admission_detail is not None:
                    admission_detail.mark("accounting_end")
            return result
        finally:
            payload = envelope = snapshot = None
            if reserved_bytes:
                with observed_csv_lock(self._runtime_lock, "runtime", "_admit_csv_locked", 943):
                    self._pending_processing_payload_bytes -= reserved_bytes

    def enqueue(self, data: FactoryData) -> None:
        """Compatibility entry point; production callers can inspect the receipt."""
        result = self.enqueue_detailed(data)
        if result["status"] not in {"ACCEPTED", "DISABLED", "REJECTED_CLOSED"}:
            self.logger.warning("CSV persistence rejected an event.", extra=result)

    def _bind_pending_row(self, row: list, envelope: CSVEventEnvelope, sink: str) -> None:
        with observed_csv_lock(self._runtime_lock, "runtime", "_bind_pending_row", 953):
            # Retain the row itself: an id must not be reused while its binding exists.
            self._pending_row_events[id(row)] = (row, envelope.producer_seq, sink)

    def _complete_pending_rows(self, rows: list[Tuple[list, datetime]], sink: str) -> None:
        with observed_csv_lock(self._runtime_lock, "runtime", "_complete_pending_rows", 958):
            for row, _ in rows:
                location = self._pending_csv_locations.pop(id(row), None)
                if location is not None:
                    del location
                    self._pending_processing_payload_bytes -= CSV_ROW_RECEIPT_BYTES
                binding = self._pending_row_events.pop(id(row), None)
                if binding is None:
                    continue  # Direct legacy flush callers have no admitted envelope.
                sequence = binding[1]
                pending = self._pending_events.get(sequence)
                if pending is not None:
                    if sink in pending[1]:
                        pending[1].remove(sink)
                        self._sink_committed_counts[sink] += 1
                    if not pending[1]:
                        # Caller buffers and the current decoded item may still
                        # refer to the payload until this iteration finishes.
                        self._completed_event_sequences.add(sequence)

    def _decode_csv_event(self, envelope: CSVEventEnvelope) -> Optional[FactoryData]:
        sequence = envelope.producer_seq
        reservation = 2 * envelope.text_storage_bytes
        with observed_csv_lock(self._runtime_lock, "runtime", "_decode_csv_event", 981):
            available = (CSV_PENDING_PAYLOAD_BYTE_LIMIT - self._pending_source_payload_bytes
                         - self._pending_processing_payload_bytes - envelope.write_config.header_workspace_bytes)
            if reservation > available:
                failed = True
            else:
                self._pending_processing_payload_bytes += reservation
                self._pending_decoded_payloads[sequence] = (reservation, set())
                failed = False
        if failed:
            self._record_csv_processing_failure(envelope, "decode_byte_limit")
            return None
        data = None
        try:
            data = FactoryData.model_validate_json(envelope.payload)
        except ValidationError:
            # Drop the exception's input references before returning its budget.
            pass
        if data is None:
            self._record_csv_processing_failure(envelope, "decode_invalid_payload")
            return None
        identities: set[int] = set()
        retained = decoded_string_bytes(data.__dict__, identities)
        if retained > reservation:
            raise RuntimeError("CSV decoded strings exceeded their reserved bound")
        with observed_csv_lock(self._runtime_lock, "runtime", "_decode_csv_event", 1006):
            self._pending_processing_payload_bytes -= reservation - retained
            self._pending_decoded_payloads[sequence] = (retained, identities)
        self._writer_context.decoded_sequence = sequence
        return data

    @contextmanager
    def _reserve_csv_output(self, size: int, *, probe: Optional[tuple[int, str, Path]] = None) -> Iterator[None]:
        with observed_csv_lock(self._runtime_lock, "runtime", "_reserve_csv_output", 1014):
            if (self._pending_source_payload_bytes + self._pending_processing_payload_bytes
                    + size > CSV_PENDING_PAYLOAD_BYTE_LIMIT):
                raise CSVOutputBudgetExceeded("csv_output_byte_limit")
            self._pending_processing_payload_bytes += size
            if probe:
                self._csv_probe_workspace_bytes += size
                self._csv_active_probe = (*probe, time.monotonic())
        try:
            yield
        finally:
            with observed_csv_lock(self._runtime_lock, "runtime", "_reserve_csv_output", 1025):
                self._pending_processing_payload_bytes -= size
                if probe:
                    self._csv_probe_workspace_bytes -= size
                    self._csv_active_probe = None

    def _record_csv_processing_failure(self, envelope: CSVEventEnvelope, reason: str,
                                       sink: Optional[str] = None) -> None:
        with observed_csv_lock(self._runtime_lock, "runtime", "_record_csv_processing_failure", 1033):
            if envelope.producer_seq not in self._failed_pending_sequences:
                with self._storage_failure_counts_lock:
                    self._processing_failure_count += 1
                self._failed_pending_sequences.add(envelope.producer_seq)
            self._last_processing_failure_seq = envelope.producer_seq
            self._last_processing_failure_reason = reason
            self._runtime_write_failure_observed = True
            pending = self._pending_events[envelope.producer_seq][1]
            failed_sinks = set(pending) if sink is None else pending.intersection((sink,))
            self._sink_failed_counts.update(failed_sinks)
            for failed_sink in failed_sinks:
                self._pending_csv_failure_evidence[(envelope.producer_seq, failed_sink)] = (reason, None)
            if sink is None:
                pending.clear()
            else:
                pending.discard(sink)
            if not pending:
                self._completed_event_sequences.add(envelope.producer_seq)
        self.logger.error("CSV processing failed", extra={
            "producer_instance_id": envelope.producer_instance_id,
            "producer_seq": envelope.producer_seq,
            "source_payload_hash": envelope.source_payload_hash,
            "reason": reason, "sink_id": sink,
        })

    def _finish_csv_decode(self, sequence: Optional[int]) -> None:
        """Call only after dropping decoded-item and local row references."""
        self._writer_context.decoded_sequence = None
        with observed_csv_lock(self._runtime_lock, "runtime", "_finish_csv_decode", 1061):
            # Bound rows retain their copies; discard temporary-only copies
            # before returning any string reservation. Keeping them until here
            # prevents their identities from being reused during row building.
            if sequence is not None:
                self._pending_row_copies.pop(sequence, None)
            reservation = self._pending_decoded_payloads.get(sequence) if sequence is not None else None
            if reservation is not None:
                rows = [binding[0] for binding in self._pending_row_events.values() if binding[1] == sequence]
                row_ids: set[int] = set()
                decoded_string_bytes(rows, row_ids)
                # Retain original or explicitly reserved derived strings still
                # referenced by output rows, sharing v1/v2 references once.
                retained = decoded_string_bytes(rows, row_ids - reservation[1])
                self._pending_processing_payload_bytes -= reservation[0] - retained
                assert sequence is not None
                if retained:
                    self._pending_decoded_payloads[sequence] = (retained, row_ids & reservation[1])
                else:
                    del self._pending_decoded_payloads[sequence]
            bound_sequences = {binding[1] for binding in self._pending_row_events.values()}
            failure_evidence_sequences = {key[0] for key in self._pending_csv_failure_evidence}
            for completed in tuple(self._completed_event_sequences):
                if completed in bound_sequences or completed in failure_evidence_sequences:
                    continue  # Retain ownership until row references and failure evidence settle.
                pending = self._pending_events.pop(completed)
                self._csv_admission_tokens.pop(completed, None)
                if completed in self._failed_pending_sequences:
                    self._terminal_failed_event_count += 1
                else:
                    self._fully_committed_event_count += 1
                source_size = len(pending[0].payload)
                del pending
                self._pending_source_payload_bytes -= source_size
                self._pending_processing_payload_bytes -= self._pending_decoded_payloads.pop(completed, (0, set()))[0]
                self._failed_pending_sequences.discard(completed)
                self._completed_event_sequences.discard(completed)

    def _capture_write_config_locked(self) -> CSVWriteConfig:
        return CSVWriteConfig(
            generation=self._config_version, log_dir=self.active_log_dir.absolute(),
            fallback_log_dir=self.fallback_log_dir.absolute(), auto_save=self.auto_save,
            v1_enabled=self.csv_v1_enabled, v2_enabled=self.csv_v2_enabled,
            sidecar_enabled=self.csv_v2_sidecar_enabled, v1_header=tuple(self.csv_header),
            v2_contract=self._resolve_v2_contract(),
        )

    def _write_settings(self) -> CSVWriteConfig:
        settings = getattr(self._writer_context, "settings", None)
        if settings is not None:
            return settings
        with detail_lock("csv_settings_lock", observed_csv_lock(self._config_lock, "config", "_write_settings", 1112)):
            return self._capture_write_config_locked()

    def get_csv_status_config(self) -> CSVWriteConfig:
        with detail_lock("csv_operational_config_lock", self._status_config_lock):
            return self._status_config

    def get_csv_settings_identity(self, settings: CSVWriteConfig | None = None) -> dict[str, Any]:
        return self._csv_settings_identity(settings if settings is not None else self._write_settings())

    def _csv_settings_identity(self, settings: CSVWriteConfig) -> dict[str, Any]:
        from backend.FacilityData.drivers import spot_api

        return build_csv_persistence_identity(
            producer=self.logger_service_instance_id, generation=settings.generation,
            build_commit=spot_api._SPOT_RUNTIME_GIT_COMMIT, auto_save=settings.auto_save,
            required_sinks=settings.required_sinks, sidecar_enabled=settings.sidecar_enabled,
            v1_header=settings.v1_header, v2_schema_version=settings.v2_contract.schema_version,
            v2_column_sha256=settings.v2_contract.column_hash,
            v2_operational_fields_enabled=settings.v2_contract.operational_fields_enabled,
            v2_temperature_hardening_enabled=settings.v2_contract.temperature_hardening_enabled,
            flush_interval_ms=round(CSV_FLUSH_INTERVAL_SECONDS * 1000),
        )

    def _estimate_factory_data_bytes(self, data: FactoryData) -> int:
        try:
            return max(0, len(data.model_dump_json()) * 2)
        except Exception:
            return 1024

    def apply_config(
        self,
        *,
        log_path: Optional[Path] = None,
        auto_save: Optional[bool] = None,
        csv_header: Optional[str] = None,
        csv_v1_enabled: Optional[bool] = None,
        csv_v2_enabled: Optional[bool] = None,
        csv_v2_sidecar_enabled: Optional[bool] = None,
        csv_v2_operational_fields_enabled: Optional[bool] = None,
        csv_v2_temperature_hardening_enabled: Optional[bool] = None,
    ) -> bool:
        changed = False
        with observed_csv_lock(self._config_lock, "config", "apply_config", 1151):
            next_operational_enabled = (
                self.csv_v2_operational_fields_enabled
                if csv_v2_operational_fields_enabled is None
                else bool(csv_v2_operational_fields_enabled)
            )
            next_hardening_enabled = (
                self.csv_v2_temperature_hardening_enabled
                if csv_v2_temperature_hardening_enabled is None
                else bool(csv_v2_temperature_hardening_enabled)
            )
            self._validate_temperature_hardening_contract(
                operational_fields_enabled=next_operational_enabled,
                temperature_hardening_enabled=next_hardening_enabled,
            )
            if log_path is not None:
                self.active_log_dir = Path(log_path)
                changed = True
            if auto_save is not None:
                self.auto_save = bool(auto_save)
                changed = True
            if csv_header is not None:
                self.csv_header = self._parse_header(csv_header)
                changed = True
            if csv_v1_enabled is not None:
                self.csv_v1_enabled = bool(csv_v1_enabled)
                changed = True
            if csv_v2_enabled is not None:
                self.csv_v2_enabled = bool(csv_v2_enabled)
                changed = True
            if (
                next_operational_enabled != self.csv_v2_operational_fields_enabled
                or next_hardening_enabled != self.csv_v2_temperature_hardening_enabled
            ):
                self.csv_v2_operational_fields_enabled = next_operational_enabled
                self.csv_v2_temperature_hardening_enabled = next_hardening_enabled
                self._active_v2_contract = None
                changed = True
            if csv_v2_sidecar_enabled is not None:
                self.csv_v2_sidecar_enabled = bool(csv_v2_sidecar_enabled)
                changed = True
            if changed:
                self._ensure_csv_writer_enabled()
            if changed:
                self._config_version += 1
                settings = self._capture_write_config_locked()
                with self._status_config_lock:
                    self._status_config = settings
        return changed

    @staticmethod
    def _validate_temperature_hardening_contract(
        *,
        operational_fields_enabled: bool,
        temperature_hardening_enabled: bool,
    ) -> None:
        if temperature_hardening_enabled and not operational_fields_enabled:
            raise ValueError(
                "csv_v2_temperature_hardening_enabled requires "
                "csv_v2_operational_fields_enabled=true"
            )

    def _ensure_csv_writer_enabled(self) -> None:
        if not self.auto_save:
            return
        if self.csv_v1_enabled or self.csv_v2_enabled:
            return
        self.csv_v1_enabled = True
        self.logger.warning(
            "CSV logging cannot disable both v1 and v2 writers while auto_save is enabled. "
            "Forcing csv_v1_enabled=True."
        )

    def _parse_header(self, header: str) -> list[str]:
        if not header:
            return list(V1_CSV_COLUMNS)
        parsed = [item.strip() for item in header.split(",") if item.strip()]
        if len(parsed) != len(V1_CSV_COLUMNS):
            self.logger.warning(
                "CSV header ignored because column count does not match v1 contract. expected=%s actual=%s",
                len(V1_CSV_COLUMNS),
                len(parsed),
            )
            return list(V1_CSV_COLUMNS)
        if not self._is_valid_v1_header_contract(parsed):
            return list(V1_CSV_COLUMNS)
        return parsed

    def _is_valid_v1_header_contract(self, parsed: list[str]) -> bool:
        for index, (canonical, label) in enumerate(zip(V1_CSV_COLUMNS, parsed), start=1):
            allowed = V1_CSV_HEADER_ALIASES.get(canonical, frozenset({canonical}))
            if label not in allowed:
                self.logger.warning(
                    (
                        "CSV header ignored because label does not match v1 position contract. "
                        "index=%s canonical=%s label=%s allowed=%s"
                    ),
                    index,
                    canonical,
                    label,
                    sorted(allowed),
                )
                return False
        return True

    def _ensure_dir(self, path: Path) -> bool:
        try:
            path.mkdir(parents=True, exist_ok=True)
            return True
        except Exception:
            return False

    def _get_log_dir(self) -> Path:
        admitted = getattr(self._writer_context, "settings", None)
        if admitted is not None:
            # An admitted generation cannot silently change its destination.
            self._ensure_dir(admitted.log_dir)
            return admitted.log_dir
        with observed_csv_lock(self._config_lock, "config", "_get_log_dir", 1266):
            active_dir = self.active_log_dir
            fallback_dir = self.fallback_log_dir
            warned = self._logpath_warned
        if self._ensure_dir(active_dir):
            return active_dir
        if active_dir != fallback_dir:
            if not warned:
                self.logger.warning(
                    "LOG_PATH not usable: %s. Using fallback: %s",
                    active_dir,
                    fallback_dir,
                )
                warned = True
            active_dir = fallback_dir
            self._ensure_dir(active_dir)
            with observed_csv_lock(self._config_lock, "config", "_get_log_dir", 1282):
                self.active_log_dir = active_dir
                self._logpath_warned = warned
        return active_dir

    def _open_log_file(self, timestamp_str: str, prefix: str) -> Tuple[Optional[TextIO], Optional[_CSVWriter]]:
        settings = self._write_settings()
        if not settings.auto_save or not settings.v1_enabled:
            return None, None
        return self._open_v1_log_file_unchecked(timestamp_str, prefix)

    def _open_v1_log_file_for_drain(
        self,
        timestamp_str: str,
        prefix: str,
    ) -> Tuple[Optional[TextIO], Optional[_CSVWriter]]:
        if not self._write_settings().auto_save:
            return None, None
        return self._open_v1_log_file_unchecked(timestamp_str, prefix)

    def _open_v1_log_file_unchecked(
        self,
        timestamp_str: str,
        prefix: str,
    ) -> Tuple[Optional[TextIO], Optional[_CSVWriter]]:
        if self._csv_needs_manual_recovery():
            return None, None
        filename = f"{prefix}_{timestamp_str}.csv"
        settings = self._write_settings()
        log_dir = self._get_log_dir()
        full_path = log_dir / filename
        self._remember_csv_probe_file("csv_v1", full_path)
        handle = None
        try:
            handle = full_path.open("a", newline="", encoding="utf-8-sig")
            writer = _ReservedCSVWriter(self, handle, full_path, settings.v1_header)
            if handle.tell() == 0 and settings.v1_header:
                writer.writerow(settings.v1_header)
                handle.flush()
            self._begin_csv_file_extent(handle, full_path, "csv_v1")
            self.logger.info("CSV log file opened: %s", full_path)
            return handle, writer
        except Exception as exc:
            self._close_file(handle)
            self.logger.error("Failed to open CSV log file: %s", exc)
            if (getattr(self._writer_context, "settings", None) is None
                    and log_dir != settings.fallback_log_dir):
                fallback_path = settings.fallback_log_dir / filename
                try:
                    self._ensure_dir(settings.fallback_log_dir)
                    handle = fallback_path.open("a", newline="", encoding="utf-8-sig")
                    writer = _ReservedCSVWriter(self, handle, fallback_path, settings.v1_header)
                    if handle.tell() == 0 and settings.v1_header:
                        writer.writerow(settings.v1_header)
                        handle.flush()
                    self._begin_csv_file_extent(handle, fallback_path, "csv_v1")
                    self.logger.warning("CSV log fallback path used: %s", fallback_path)
                    self.active_log_dir = settings.fallback_log_dir
                    return handle, writer
                except Exception as exc2:
                    self.logger.error("Failed to open CSV log file (fallback): %s", exc2)
        return None, None

    def _resolve_v2_contract(self) -> V2CsvContract:
        operational_enabled = bool(self.csv_v2_operational_fields_enabled)
        hardening_enabled = bool(self.csv_v2_temperature_hardening_enabled)
        if hardening_enabled:
            columns = tuple(V2_5_CSV_COLUMNS)
            schema_version = CSV_SCHEMA_VERSION_V2_5
        elif operational_enabled:
            columns = tuple(V2_4_CSV_COLUMNS)
            schema_version = CSV_SCHEMA_VERSION_V2_4
        else:
            columns = tuple(V2_3_CSV_COLUMNS)
            schema_version = CSV_SCHEMA_VERSION_V2_3
        return V2CsvContract(
            schema_version=schema_version,
            columns=columns,
            operational_fields_enabled=operational_enabled,
            temperature_hardening_enabled=hardening_enabled,
            column_hash=_v2_column_hash(columns),
        )

    def _get_active_v2_contract(self) -> V2CsvContract:
        admitted = getattr(self._writer_context, "settings", None)
        if admitted is not None:
            return admitted.v2_contract
        if self._active_v2_contract is None:
            self._active_v2_contract = self._resolve_v2_contract()
        return self._active_v2_contract

    def _v2_rollover_path_for_contract(self, csv_path: Path, contract: V2CsvContract) -> Path:
        schema_suffix = contract.schema_version.replace(".", "_")
        schema_path = csv_path.with_name(f"{csv_path.stem}_{schema_suffix}{csv_path.suffix}")
        if contract.operational_fields_enabled:
            same_columns = self._v2_csv_prefix_summary(csv_path, contract, read_first_row=False)[1]
            if same_columns or (
                schema_path.exists()
                and schema_path.stat().st_size > 0
                and not self._v2_header_matches_current_schema(schema_path, contract)
            ):
                # The base or an earlier schema rollover may carry an older rule.
                schema_suffix += "_" + TEMPERATURE_OPERATIONAL_RULE_VERSION.replace("-", "_")
        candidate = csv_path.with_name(f"{csv_path.stem}_{schema_suffix}{csv_path.suffix}")
        if candidate == csv_path:
            return csv_path
        return candidate

    def _open_v2_log_file(self, timestamp_str: str, prefix: str) -> Tuple[Optional[TextIO], Optional[_CSVWriter]]:
        if self._csv_needs_manual_recovery():
            return None, None
        settings = self._write_settings()
        if not settings.auto_save or not settings.v2_enabled:
            return None, None
        contract = self._get_active_v2_contract()
        filename = f"{prefix}_{timestamp_str}.csv"
        log_dir = self._get_log_dir()
        full_path = log_dir / filename
        self._remember_csv_probe_file("csv_v2", full_path)
        handle = None
        try:
            if full_path.exists() and full_path.stat().st_size > 0:
                if not self._v2_header_matches_current_schema(full_path, contract):
                    if not self._v2_header_matches_known_schema(full_path):
                        self.logger.error(
                            "CSV v2 schema mismatch. Refusing append to existing file: %s",
                            full_path,
                        )
                        return None, None
                    rollover_path = self._v2_rollover_path_for_contract(full_path, contract)
                    self.logger.info(
                        "CSV v2 schema rollover selected: previous=%s next=%s schema=%s",
                        full_path,
                        rollover_path,
                        contract.schema_version,
                    )
                    full_path = rollover_path
                    self._remember_csv_probe_file("csv_v2", full_path)
                    if full_path.exists() and full_path.stat().st_size > 0:
                        if not self._v2_header_matches_current_schema(full_path, contract):
                            self.logger.error(
                                "CSV v2 rollover target schema mismatch. Refusing append: %s",
                                full_path,
                            )
                            return None, None

            handle = full_path.open("a", newline="", encoding="utf-8-sig")
            writer = _ReservedCSVWriter(self, handle, full_path, contract.columns)
            if handle.tell() == 0:
                writer.writerow(list(contract.columns))
                handle.flush()
            self._write_v2_sidecar(full_path, contract, csv_handle=handle)
            self._current_v2_csv_path = full_path
            self._begin_csv_file_extent(handle, full_path, "csv_v2")
            self.logger.info("CSV v2 log file opened: %s", full_path)
            return handle, writer
        except Exception as exc:
            self._close_file(handle)
            self.logger.warning("Failed to open CSV v2 log file: %s", exc)
            return None, None

    def _v2_header_matches_known_schema(self, csv_path: Path) -> bool:
        return self._v2_csv_prefix_summary(csv_path, self._get_active_v2_contract(), read_first_row=False)[0]

    def _v2_csv_prefix_summary(
        self, path: Path, contract: V2CsvContract, *, read_first_row: bool = True,
    ) -> tuple[bool, bool, int, bool, bool]:
        # No decoded content crosses this method. The view bounds read-ahead
        # to the profiled prefix, rather than profiling historical rows again.
        with self._csv_sidecar_update_lock:
            with observed_csv_lock(self._runtime_lock, "runtime", "_v2_csv_prefix_summary", 1452):
                if path in self._csv_prefix_read_failures:
                    raise _CSVRecordUncertain("csv_prefix_cleanup_unconfirmed")
            resources = ExitStack()
            raw: Any = None
            prefix: Any = None
            transport: Any = None
            text: Any = None
            reader: Any = None
            lines: Any = None
            header = first_row = None
            failure_name: Optional[str] = None
            cleanup_failed = False
            summary = (False, False, 0, False, True)
            try:
                resources.enter_context(self._reserve_csv_output(FACT_DIGEST_BUFFER_BYTES + 3))
                stamp = self._sidecar_file_stamp(path.lstat())
                raw = path.open("rb", buffering=0)
                if self._sidecar_file_stamp(os.fstat(raw.fileno())) != stamp:
                    raise _CSVRecordUncertain("csv_prefix_source_changed")
                record_bytes, header_bytes, ascii_only, has_bom = _summary_csv_record_profile(
                    raw, max_records=2 if read_first_row else 1)
                prefix = _SummaryCsvPrefixRaw(raw, raw.tell())
                utf8_profile = None
                if not ascii_only:
                    resources.enter_context(self._reserve_csv_output(64 * 1024))
                    utf8_profile = _summary_csv_utf8_profile(prefix)
                workspace = (_realtime_utf8_csv_workspace(
                    utf8_profile[0], utf8_profile[3], utf8_profile[4], utf8_profile[5])
                    if utf8_profile is not None else
                    _realtime_csv_workspace(record_bytes, header_bytes, ascii_only=ascii_only))
                resources.enter_context(self._reserve_csv_output(workspace))
                prefix.seek(0)
                if utf8_profile is not None:
                    transport = io.BufferedReader(_SummaryUtf8Raw(
                        prefix, utf8_profile[2], utf8_profile[3], utf8_profile[4], utf8_profile[5]),
                        buffer_size=io.DEFAULT_BUFFER_SIZE)
                elif ascii_only:
                    transport = io.BufferedReader(_SummaryAsciiRaw(prefix, has_bom), buffer_size=io.DEFAULT_BUFFER_SIZE)
                text = io.TextIOWrapper(transport if transport is not None else prefix, encoding="utf-8-sig", newline="")
                lines = _SummaryPhysicalLines(text, record_bytes)
                reader = _SummaryRecordReader(
                    csv.reader(lines), lines, record_bytes, first_record_bytes=header_bytes,
                    record_chars=utf8_profile[0] if utf8_profile is not None else None,
                    first_record_chars=utf8_profile[1] if utf8_profile is not None else None)
                with csv_parser_field_limit(max(1, record_bytes)):
                    header = next(reader, None)
                    first_row = next(reader, None) if read_first_row else None
                    known_headers = (V2_3_CSV_COLUMNS, V2_4_CSV_COLUMNS, V2_5_CSV_COLUMNS)
                    legacy_headers = tuple([column for column in columns if column != "spot_poll_duration_status"]
                                           for columns in known_headers)
                    known = (header in (*known_headers, *legacy_headers)
                             or bool(header and header[:len(V2_3_CSV_COLUMNS)] == V2_3_CSV_COLUMNS))
                    summary = (known, header == list(contract.columns), len(header or []),
                               bool(first_row), not first_row or first_row[0] == contract.schema_version)
                if self._sidecar_file_stamp(os.fstat(raw.fileno())) != stamp:
                    raise _CSVRecordUncertain("csv_prefix_source_changed")
            except Exception as exc:
                failure_name = type(exc).__name__
                _clear_completed_error_frames(exc)
            finally:
                header = first_row = None
                if reader is not None:
                    reader.reader = None
                if lines is not None:
                    lines.handle = None
                reader = lines = None
                # A failed close before closed=True leaves the entire chain
                # with its owner. Do not retry or independently close a child.
                handles = (text, transport, prefix, raw)
                for handle in handles:
                    if handle is not None and not handle.closed:
                        try:
                            handle.close()
                        except Exception as exc:
                            cleanup_failed = True
                            failure_name = type(exc).__name__
                            _clear_completed_error_frames(exc)
                        if not handle.closed:
                            break
                unclosed = any(handle is not None and not handle.closed for handle in handles)
                if unclosed and failure_name is None:
                    failure_name = "UnclosedResource"
                if cleanup_failed or unclosed:
                    with observed_csv_lock(self._runtime_lock, "runtime", "_v2_csv_prefix_summary", 1536):
                        self._csv_prefix_read_failures[path] = handles if unclosed else None
                        if unclosed:
                            self._csv_prefix_read_reservations[path] = resources
                # All parser roots are detached before any credit is returned.
                raw = prefix = transport = text = None
                del handles, handle
                if not unclosed:
                    resources.close()
            if failure_name is not None:
                if failure_name == "CSVOutputBudgetExceeded":
                    raise CSVOutputBudgetExceeded("csv_output_byte_limit")
                raise _CSVRecordUncertain("csv_prefix_" + failure_name)
            if self._sidecar_file_stamp(path.lstat()) != stamp:
                raise _CSVRecordUncertain("csv_prefix_source_replaced")
            return summary

    def _v2_metadata_matches_current_schema(self, path: Path, contract: V2CsvContract) -> bool:
        # Only scalar results may outlive this source workspace. In particular,
        # JSONDecodeError.doc and chained frames must not escape with refunded
        # credit; the original file remains the diagnostic source of truth.
        with self._csv_sidecar_update_lock:
            with observed_csv_lock(self._runtime_lock, "runtime", "_v2_metadata_matches_current_schema", 1558):
                if path in self._csv_metadata_read_failures:
                    raise _CSVRecordUncertain("metadata_reader_cleanup_unconfirmed")
            stamp = self._sidecar_file_stamp(path.lstat())
            reservation = self._reserve_csv_output(9 * (stamp[2] + 1) + io.DEFAULT_BUFFER_SIZE)
            reservation.__enter__()
            payload = schema = None
            failure_name: Optional[str] = None
            matched = False
            try:
                try:
                    payload, _, _ = self._read_csv_metadata_update_source(path, expected_stamp=stamp)
                    if not isinstance(payload, dict):
                        raise _CSVRecordUncertain("metadata_compatibility_invalid_object")
                    schema = payload.get("schema_metadata", {})
                    if not isinstance(schema, dict):
                        raise _CSVRecordUncertain("metadata_compatibility_invalid_schema")
                    matched = schema.get("schema_version") == contract.schema_version and (
                        not contract.operational_fields_enabled
                        or schema.get("temperature_operational_rule_version") == TEMPERATURE_OPERATIONAL_RULE_VERSION)
                except Exception as exc:
                    failure_name = type(exc).__name__
                    _clear_completed_error_frames(exc)
                finally:
                    payload = schema = None
            finally:
                with observed_csv_lock(self._runtime_lock, "runtime", "_v2_metadata_matches_current_schema", 1584):
                    retained = self._csv_metadata_read_failures.get(path) is not None
                    if retained:
                        self._csv_metadata_read_reservations[path] = reservation
                if not retained:
                    reservation.__exit__(None, None, None)
            # This raise is outside the old except scope: no implicit context
            # can keep the original decoded document after its credit is gone.
            if failure_name is not None:
                raise _CSVRecordUncertain("metadata_compatibility_" + failure_name)
            return matched

    def _v2_header_matches_current_schema(
        self,
        csv_path: Path,
        contract: Optional[V2CsvContract] = None,
    ) -> bool:
        active_contract = contract or self._get_active_v2_contract()
        try:
            _, header_matches, actual_count, has_first_row, first_row_matches = self._v2_csv_prefix_summary(
                csv_path, active_contract)
            sidecar_path = csv_path.with_suffix(".metadata.json")
            if sidecar_path.exists():
                if not self._v2_metadata_matches_current_schema(sidecar_path, active_contract):
                    return False
            elif has_first_row and active_contract.operational_fields_enabled:
                # A populated file without a rule identity cannot be relabelled as v6.
                return False
            if not first_row_matches:
                return False
        except Exception as exc:
            self.logger.warning("Failed to read CSV v2 header for compatibility check: %s", exc)
            # An unreadable contract is not evidence of a schema mismatch.
            # Let the opener refuse this attempt instead of choosing a new file.
            raise
        if not header_matches:
            expected_count = len(active_contract.columns)
            self.logger.error(
                "CSV v2 header mismatch: expected_columns=%s actual_columns=%s path=%s",
                expected_count,
                actual_count,
                csv_path,
            )
            return False
        return True

    def _spot_temperature_shadow_metadata(self, contract: Optional[V2CsvContract] = None) -> dict:
        sentinel_payload = {
            "version": SPOT_SENTINEL_MAP_VERSION,
            "verified_no_target_values": list(SPOT_VERIFIED_NO_TARGET_VALUES),
            "invalid_sentinel_values": list(SPOT_INVALID_SENTINEL_VALUES),
            "invalid_sentinel_meanings": dict(SPOT_INVALID_SENTINEL_MEANINGS),
            "documented_temperature_sentinels": {
                "under_range": "6553.4",
                "over_range": "6553.5",
            },
            "documentation_reference": "docs/reference/ametek_land_spot.pdf",
            "document_title": "SPOT+ Family REST API User Guide",
            "document_issue": "2",
            "repository_relative_path": "docs/reference/ametek_land_spot.pdf",
            "document_sha256": "c8d315fafd796075545558afcca894e0f1855fc3ba6ebc2f875e95ca1d39bf22",
            "page_numbers": [7],
            "verified_at": "2026-06-24",
            "verification_method": "local_pdf_text_extraction_pypdf",
            "pdf_verified": True,
            "verified_no_target_server_pc_verified": False,
            "server_pc_verified": False,
        }
        active_contract = contract or self._get_active_v2_contract()
        row_freshness_threshold_ms = self._spot_row_freshness_threshold_ms()
        return {
            "schema_version": active_contract.schema_version,
            "shadow_columns": SPOT_TEMPERATURE_SHADOW_COLUMNS,
            "temperature_status_rule_version": TEMPERATURE_STATUS_RULE_VERSION,
            "process_state_online_rule_version": PROCESS_STATE_ONLINE_RULE_VERSION,
            "spot_freshness_rule_version": SPOT_FRESHNESS_RULE_VERSION,
            "spot_poll_duration": spot_poll_duration_metadata(),
            "spot_temperature_min_c": SPOT_TEMPERATURE_MIN_C,
            "spot_temperature_max_c": SPOT_TEMPERATURE_MAX_C,
            "cache_expiry_threshold_sec": SPOT_CACHE_EXPIRY_THRESHOLD_SEC,
            "poll_freshness_threshold_sec": (
                row_freshness_threshold_ms / 1000.0
                if row_freshness_threshold_ms is not None else None
            ),
            "poll_freshness_threshold_status": "candidate_unverified_server_pc",
            "raw_payload_realtime_csv_policy": "temporary validation-period repetition; long-term storage belongs in spot_observation_fact",
            "spot_temperature_raw_max_length": SPOT_TEMPERATURE_RAW_MAX_LENGTH,
            "sentinel_map": sentinel_payload,
            "sentinel_map_sha256": SPOT_SENTINEL_MAP_SHA256,
            "v2_3_policy": "instrumentation_shadow_only; operational truth requires v2.4.0+ operational fields",
        }

    def _spot_configuration_snapshot(
        self, runtime_git_commit: str | None, *, content_resources: ExitStack | None = None,
    ) -> dict[str, Any]:
        return build_spot_configuration_snapshot(
            config,
            runtime_git_commit=runtime_git_commit,
            device_readback_status="not_supported",
            payload_reservation=self._reserve_csv_output,
            payload_byte_limit=CSV_PENDING_PAYLOAD_BYTE_LIMIT,
            content_resources=content_resources,
        )

    def _spot_image_fact_manifest(
        self, log_path: Path, *, wait_for_manifest: bool = True,
        content_resources: ExitStack | None = None,
    ) -> dict[str, Any]:
        raw_capture_path = str(getattr(config, "SPOT_IMAGE_CAPTURE_PATH", "spot_images") or "spot_images")
        if content_resources is not None:
            content_resources.enter_context(self._reserve_csv_output(
                _image_manifest_content_capacity(log_path, raw_capture_path)))
        capture_root = runtime_stats = health = mode = None
        try:
            raw_capture_path = raw_capture_path.strip()
            capture_root = Path(raw_capture_path or "spot_images")
            if not capture_root.is_absolute():
                capture_root = log_path / capture_root
            try:
                from backend.FacilityData.drivers import spot_api

                runtime_stats = spot_api.get_spot_image_capture_manifest_stats(
                    fact_path=log_path / SPOT_IMAGE_FACT_FILENAME,
                    wait_for_manifest=wait_for_manifest,
                )
                health = spot_api.get_spot_image_capture_health(wait_for_manifest=wait_for_manifest)
            except FactPersistencePending:
                raise
            except Exception as exc:
                if self._require_runtime_manifest_state:
                    raise RuntimeError(
                        "SPOT image fact runtime manifest state is unavailable"
                    ) from exc
                _clear_completed_error_frames(exc)
                health = {}
                runtime_stats = None
            if runtime_stats is None and self._require_runtime_manifest_state:
                raise RuntimeError(
                    "SPOT image fact runtime manifest path does not match closeout path"
                )
            mode = str(health.get("mode") or getattr(config, "SPOT_IMAGE_CAPTURE_MODE", "off") or "off")
            enabled = bool(health.get("enabled", getattr(config, "SPOT_IMAGE_CAPTURE_ENABLED", False)))
            return build_spot_image_fact_manifest(
                log_path=log_path,
                capture_root=capture_root,
                enabled=enabled,
                mode=mode,
                health=health,
                runtime_stats=runtime_stats,
            )
        except Exception as exc:
            _clear_completed_error_frames(exc)
            raise
        finally:
            raw_capture_path = ""
            capture_root = runtime_stats = health = mode = None

    def write_spot_image_fact_final_manifest(
        self, log_path: Optional[Path] = None, *,
        snapshot: SpotImageManifestSnapshot | None = None, shutdown_id: str | None = None,
        health: Mapping[str, Any] | None = None,
    ) -> Path:
        target_dir = (snapshot.fact_path.parent if snapshot is not None
                      else Path(log_path) if log_path is not None else self._get_log_dir())
        self._ensure_dir(target_dir)
        resources = ExitStack()
        manifest = prepared = None
        content = ""
        try:
            if snapshot is None:
                manifest = self._spot_image_fact_manifest(target_dir, content_resources=resources)
                if "segments" in manifest:
                    raise RuntimeError("Segmented closeout requires a confirmed shutdown receipt")
            else:
                from backend.FacilityData.drivers import spot_api

                if shutdown_id is None or snapshot.sha256 is None or snapshot.identity is None:
                    raise RuntimeError("SPOT image fact final manifest is unconfirmed")
                resources.enter_context(self._reserve_csv_output(
                    _image_manifest_content_capacity(target_dir, str(snapshot.capture_root)) + 4 * len(shutdown_id)))
                manifest = build_spot_image_fact_manifest(
                    log_path=target_dir, capture_root=snapshot.capture_root, enabled=True, mode=snapshot.mode,
                    fact_filename=snapshot.fact_path.name,
                    health=health, runtime_stats={"fact_manifest_state_ready": True,
                                                "fact_row_count": snapshot.row_count,
                                                "fact_sha256": snapshot.sha256},
                )
                manifest["image_shutdown_id"] = shutdown_id
                if snapshot.part_count:
                    manifest["segments"] = {"file": "spot_image_fact.parts.json",
                                            "sha256": snapshot.catalog_sha256,
                                            "count": snapshot.part_count, "total_rows": snapshot.total_rows}
                if snapshot.settings_identity is not None:
                    resources.enter_context(self._reserve_csv_output(IMAGE_PERSISTENCE_IDENTITY_WORKSPACE))
                    manifest["image_settings_identity"] = snapshot.settings_identity.public_fields()
            final_path = target_dir / SPOT_IMAGE_FACT_FINAL_MANIFEST_FILENAME
            suffix = f".{uuid4().hex}.tmp" if snapshot is not None else ".tmp"
            temp_path = final_path.with_name(final_path.name + suffix)
            try:
                prepared, _, characters, width = prepare_json_payload(
                    manifest, CSV_PENDING_PAYLOAD_BYTE_LIMIT, indent=2, allow_nan=True)
            except PayloadBudgetExceeded as exc:
                raise CSVOutputBudgetExceeded("csv_output_byte_limit") from exc
            # Separate aggregate/chunk, Windows newline and UTF-8 workspace.
            workspace = characters * (3 * width + 8) + 2 * io.DEFAULT_BUFFER_SIZE
            with self._reserve_csv_output(workspace):
                try:
                    content = json.dumps(prepared, ensure_ascii=False, indent=2, sort_keys=True)
                    temp_path.write_text(content, encoding="utf-8")
                    if snapshot is None:
                        temp_path.replace(final_path)
                    else:
                        # The snapshot branch requires a shutdown ID before opening the staging file.
                        spot_api.publish_spot_image_manifest(cast(str, shutdown_id), snapshot, temp_path, final_path)
                except Exception as exc:
                    _clear_completed_error_frames(exc)
                    raise
                finally:
                    content = ""
                    prepared = None
                    if snapshot is not None:
                        temp_path.unlink(missing_ok=True)
            return final_path
        except Exception as exc:
            _clear_completed_error_frames(exc)
            raise
        finally:
            manifest = prepared = None
            resources.close()

    def _write_spot_image_fact_final_manifest_safely(
        self,
        log_path: Optional[Path] = None,
    ) -> bool:
        try:
            from backend.FacilityData.drivers import spot_api

            shutdown_id, snapshots = spot_api.get_spot_image_manifest_snapshots()
            if not snapshots:
                self.write_spot_image_fact_final_manifest(log_path)
                return True
            active_dir = (Path(log_path) if log_path is not None else self._get_log_dir()).absolute()
            current_published = False
            for snapshot in snapshots:
                current = snapshot.fact_path.parent == active_dir
                health = spot_api.get_spot_image_capture_health(wait_for_manifest=False) if current else None
                self.write_spot_image_fact_final_manifest(snapshot=snapshot, shutdown_id=shutdown_id, health=health)
                current_published = current_published or current
            if not current_published:
                self.write_spot_image_fact_final_manifest(log_path)
        except Exception as exc:
            self.logger.warning("Failed to write SPOT image fact final manifest: %s", exc)
            return False
        return True

    def _changeover_candidate_resolution_fact_manifest(
        self, log_path: Path, *, content_resources: Optional[ExitStack] = None,
    ) -> dict[str, Any]:
        return build_changeover_candidate_resolution_fact_manifest(
            fact_path=log_path / CHANGEOVER_CANDIDATE_RESOLUTION_FACT_FILENAME,
            payload_reservation=self._reserve_csv_output,
            content_resources=content_resources,
        )

    def _process_phase_event_fact_manifest(
        self, log_path: Path, *, content_resources: Optional[ExitStack] = None,
    ) -> dict[str, Any]:
        return build_process_phase_event_fact_manifest(
            fact_path=log_path / PROCESS_PHASE_EVENT_FACT_FILENAME,
            payload_reservation=self._reserve_csv_output,
            content_resources=content_resources,
        )

    def _spot_observation_fact_manifest(self, log_path: Path) -> dict[str, Any]:
        spot_api_module: Any | None = None
        try:
            from backend.FacilityData.drivers import spot_api as imported_spot_api

            spot_api_module = imported_spot_api
            health = spot_api_module.get_spot_observation_fact_health()
        except Exception:
            health = {}
        enabled = bool(health.get("enabled", getattr(config, "SPOT_OBSERVATION_FACT_ENABLED", False)))
        fact_path = log_path / SPOT_OBSERVATION_FACT_FILENAME
        initialization_failure_count = self._ensure_spot_observation_fact_file(
            fact_path,
            enabled=enabled,
        )
        runtime_summary = (
            spot_api_module.get_spot_observation_fact_manifest_summary(
                fact_path=fact_path,
                allow_offline_rebuild=not self._require_runtime_manifest_state,
            )
            if spot_api_module is not None
            else None
        )
        if runtime_summary is None and self._require_runtime_manifest_state:
            raise RuntimeError(
                "SPOT observation fact runtime manifest state is unavailable"
            )
        return build_spot_observation_fact_manifest(
            fact_path=fact_path,
            enabled=enabled,
            write_failure_count=(
                int(health.get("write_failure_count", 0) or 0) + initialization_failure_count
            ),
            spool_pending_count=int(health.get("spool_pending_count", 0) or 0),
            summary=runtime_summary,
        )

    def _ensure_spot_observation_fact_file(self, fact_path: Path, *, enabled: bool) -> int:
        if not enabled:
            return 0
        try:
            from backend.FacilityData.drivers import spot_api

            initialized = spot_api.ensure_spot_observation_fact_initialized(
                fact_path=fact_path,
                allow_offline_rebuild=not self._require_runtime_manifest_state,
            )
            if initialized:
                return 0
        except FactPersistencePending:
            raise
        except Exception as exc:
            self.logger.warning(
                "Failed to initialize enabled SPOT observation fact: %s",
                exc,
            )
            return 1
        self.logger.warning("Failed to initialize enabled SPOT observation fact: %s", fact_path.name)
        return 1

    def _csv_sidecar_requires_manual_recovery(self, metadata_path: Path) -> bool:
        with observed_csv_lock(self._runtime_lock, "runtime", "_csv_sidecar_requires_manual_recovery", 1911):
            return (metadata_path in self._csv_metadata_read_failures
                    or any(path == metadata_path and state["manual_recovery_required"]
                           for (_, path), state in self._csv_sidecar_pending.items()))

    @contextmanager
    def _manifest_csv_reader(self, csv_path: Path) -> Iterator[Any]:
        # Keep the bounded CSV workspace through the whole consumer scope:
        # iteration ending alone does not release DictReader's C field buffer.
        with _summary_fact_reader(csv_path, lambda size, _reason: self._reserve_csv_output(size),
                                  retain_consumer_row=True) as reader, \
                csv_parser_field_limit(CSV_PENDING_PAYLOAD_BYTE_LIMIT):
            try:
                yield reader
            except Exception as error:
                traceback.clear_frames(error.__traceback__)
                raise
            finally:
                # The caller may still hold this DictReader object. Detach its
                # header contents before the inner helper drops its C reader.
                reader.fieldnames = None
                reader = None

    def refresh_spot_observation_fact_manifest_for_csv(
        self,
        csv_path: Path,
        *,
        closeout_reason: str = "runtime-close",
    ) -> Optional[Path]:
        metadata_path = csv_path.with_suffix(".metadata.json")
        if self._csv_sidecar_requires_manual_recovery(metadata_path):
            return None
        with ExitStack() as resources:
            with observed_csv_lock(self._runtime_lock, "runtime", "refresh_spot_observation_fact_manifest_for_csv", 1944):
                source_generation = self._csv_sidecar_generations.get(csv_path)
                source_receipt = (self._csv_sidecar_receipts.get((source_generation, metadata_path))
                                  if source_generation is not None else None)
            try:
                payload, metadata_stamp, metadata_hash = self._read_csv_metadata_for_update(
                    csv_path, _CSVSidecarUpdateRequest("refresh", closeout_reason), resources=resources)
            except (OSError, RuntimeError, json.JSONDecodeError, UnicodeError) as exc:
                # A retained LogRecord must not hold the decoded source after its reservation ends.
                self.logger.warning("Failed to read CSV v2 sidecar for observation fact refresh: %s", str(exc))
                return None
            spot_api_module: Any | None = None
            try:
                from backend.FacilityData.drivers import spot_api as imported_spot_api

                spot_api_module = imported_spot_api
                health = spot_api_module.get_spot_observation_fact_health()
            except Exception:
                health = {}
            enabled = bool(health.get("enabled", getattr(config, "SPOT_OBSERVATION_FACT_ENABLED", False)))
            fact_path = csv_path.parent / SPOT_OBSERVATION_FACT_FILENAME
            persistence = health.get("persistence")
            if enabled and persistence is not None and (
                not health.get("writes_drained") or persistence.get("accepting") or persistence.get("writer_alive")
            ):
                self._suppress_spot_observation_fact_manifest_for_csv(csv_path, reason="observation-persistence-pending")
                return None
            initialization_failure_count = self._ensure_spot_observation_fact_file(
                fact_path,
                enabled=enabled,
            )
            try:
                if spot_api_module is None:
                    raise RuntimeError(
                        "SPOT observation fact runtime summary is unavailable"
                    )
                with self._manifest_csv_reader(csv_path) as reader:
                    runtime_summary = (
                        spot_api_module.get_spot_observation_fact_manifest_summary(
                            fact_path=fact_path,
                            realtime_rows=reader,
                            allow_offline_rebuild=not self._require_runtime_manifest_state,
                        )
                    )
                    observation_fact_manifest = build_spot_observation_fact_manifest(
                        fact_path=fact_path,
                        enabled=enabled,
                        write_failure_count=(
                            int(health.get("write_failure_count", 0) or 0)
                            + initialization_failure_count
                        ),
                        spool_pending_count=int(
                            health.get("spool_pending_count", 0) or 0
                        ),
                        summary=runtime_summary,
                    )
            except Exception as exc:
                if isinstance(exc, CSVOutputBudgetExceeded) and source_receipt is not None and source_generation is not None:
                    # Reader pressure happens after the metadata read, before
                    # staging can retain this intent. Retry only against that
                    # same registered source; never borrow a newer receipt.
                    with self._csv_sidecar_update_lock, observed_csv_lock(self._runtime_lock, "runtime", "refresh_spot_observation_fact_manifest_for_csv", 2005):
                        if (self._csv_sidecar_generations.get(csv_path) == source_generation
                                and self._csv_sidecar_receipts.get((source_generation, metadata_path)) is source_receipt
                                and source_receipt.created_identity == metadata_stamp[:2]
                                and source_receipt.expected_bytes == metadata_stamp[2]
                                and source_receipt.expected_sha256 == metadata_hash):
                            self._record_csv_sidecar_write_failure_locked(
                                csv_path, metadata_path, exc, generation=source_generation, recovering=True)
                            source_receipt.update_request = _CSVSidecarUpdateRequest("refresh", closeout_reason)
                            source_receipt.next_check_at = time.monotonic() + source_receipt.retry_delay
                self.logger.warning(
                    "Failed to build refreshed CSV v2 observation fact manifest: %s",
                    exc,
                )
                return None
            csv_path_key = str(csv_path)
            with observed_csv_lock(self._runtime_lock, "runtime", "refresh_spot_observation_fact_manifest_for_csv", 2021):
                final_persisted_sample_seq = self._v2_persisted_sample_seq_by_path.get(
                    csv_path_key
                )
                persisted_at = self._v2_persisted_at_by_path.get(csv_path_key)
            if (
                (final_persisted_sample_seq is None or persisted_at is None)
                and not self._require_runtime_manifest_state
            ):
                try:
                    with self._manifest_csv_reader(csv_path) as reader:
                        final_row: Optional[dict[str, str]] = None
                        try:
                            for final_row in reader:
                                pass
                            if final_row is not None:
                                final_persisted_sample_seq = int(final_row["sample_seq"])
                                persisted_at = datetime.fromtimestamp(
                                    csv_path.stat().st_mtime,
                                    timezone.utc,
                                ).isoformat().replace("+00:00", "Z")
                        finally:
                            final_row = None
                except (KeyError, OSError, TypeError, ValueError, CSVOutputBudgetExceeded):
                    final_persisted_sample_seq = None
                    persisted_at = None
            if final_persisted_sample_seq is None or persisted_at is None:
                self.logger.warning(
                    "Refusing CSV v2 closeout without a file-specific persisted sample: %s",
                    csv_path.name,
                )
                return None
            payload.pop("spot_observation_fact_closeout", None)
            payload["spot_observation_fact_manifest"] = observation_fact_manifest
            payload["csv_closeout"] = {
                "finalized": True,
                "closeout_reason": closeout_reason,
                "csv_file_name": csv_path.name,
                "logger_service_instance_id": self.logger_service_instance_id,
                "final_persisted_sample_seq": final_persisted_sample_seq,
                "persisted_at": persisted_at,
            }
            try:
                with self._stage_csv_sidecar_update(csv_path, payload, metadata_stamp, metadata_hash,
                                                    request=_CSVSidecarUpdateRequest("refresh", closeout_reason),
                                                    closeout_summary=runtime_summary) as update:
                    if not self._publish_csv_sidecar_update(metadata_path, update):
                        self._suppress_spot_observation_fact_manifest_for_csv(
                            csv_path, reason="observation-persistence-pending", previous_update=update)
                        return None
                    self._record_csv_metadata_commit(csv_path, metadata_path, update)
            except (OSError, RuntimeError) as exc:
                self.logger.warning("Failed to write refreshed CSV v2 observation fact manifest: %s", exc)
                return None
            return metadata_path

    def _record_csv_metadata_commit(
        self, csv_path: Path, metadata_path: Path, recovery: _CSVSidecarRecovery,
    ) -> None:
        if self._persistence_trace is None:
            return  # Compatibility/offline refresh has no producer trace.
        # The trace records an extent/hash, not the metadata body. This read
        # reuses the stage's reserved workspace under the CSV payload budget.
        if recovery.expected_bytes > CSV_PENDING_PAYLOAD_BYTE_LIMIT:
            raise _CSVRecordUncertain("metadata_update_exceeds_readback_limit")
        # The stage already owns text plus its bounded readback workspace.
        # Reuse that extent and owner, including uncertain-close retention;
        # a fixed 1MiB read could allocate more than a small stage reserved.
        self._verify_csv_sidecar_recovery_file(metadata_path, recovery, recovery.created_identity)
        self._append_csv_file_boundary({
            "kind": "csv_metadata_commit", "contract_version": "CSV_METADATA_COMMIT_V1",
            "file_path": str(csv_path.absolute()), "file_device": recovery.csv_identity[0],
            "file_id": recovery.csv_identity[1],
            "metadata_path": str(metadata_path.absolute()), "metadata_bytes": recovery.expected_bytes,
            "metadata_sha256": recovery.expected_sha256,
        })

    def _suppress_spot_observation_fact_manifest_for_csv(
        self,
        csv_path: Path,
        *,
        writes_drained: bool = False,
        reason: str = "shutdown-write-drain-timeout",
        previous_update: Optional[_CSVSidecarRecovery] = None,
    ) -> Optional[Path]:
        metadata_path = csv_path.with_suffix(".metadata.json")
        if self._csv_sidecar_requires_manual_recovery(metadata_path):
            return None
        with ExitStack() as resources:
            try:
                payload, metadata_stamp, metadata_hash = self._read_csv_metadata_for_update(
                    csv_path, _CSVSidecarUpdateRequest("suppress", reason, writes_drained), resources=resources)
            except (OSError, RuntimeError, json.JSONDecodeError, UnicodeError) as exc:
                self.logger.warning(
                    "Failed to read CSV v2 sidecar for observation fact suppression: %s",
                    str(exc),
                )
                return None
            payload.pop("spot_observation_fact_manifest", None)
            payload.pop("csv_closeout", None)
            payload["spot_observation_fact_closeout"] = {
                "finalized": False,
                "writes_drained": writes_drained,
                "reason": reason,
            }
            try:
                with self._stage_csv_sidecar_update(
                    csv_path, payload, metadata_stamp, metadata_hash, previous_update=previous_update,
                    request=_CSVSidecarUpdateRequest("suppress", reason, writes_drained),
                ) as update:
                    self._publish_csv_sidecar_update(metadata_path, update)
            except (OSError, RuntimeError) as exc:
                self.logger.warning(
                    "Failed to suppress unsafe CSV v2 observation fact manifest: %s",
                    exc,
                )
                return None
            return metadata_path

    def _read_csv_metadata_for_update(
        self, csv_path: Path, request: _CSVSidecarUpdateRequest, *, resources: ExitStack,
    ) -> tuple[dict[str, Any], tuple[int, int, int, int], str]:
        path = csv_path.with_suffix(".metadata.json")
        reservation = None
        reserved = retained = False
        transferred = False
        with self._csv_sidecar_update_lock:
            with observed_csv_lock(self._runtime_lock, "runtime", "_read_csv_metadata_for_update", 2148):
                if path in self._csv_metadata_read_failures:
                    raise _CSVRecordUncertain("metadata_reader_cleanup_unconfirmed")
                generation = self._csv_sidecar_generations.get(csv_path)
                receipt = self._csv_sidecar_receipts.get((generation, path)) if generation is not None else None
            if generation is None or receipt is None:
                # Compatibility/offline calls have no registered owner identity.
                # Bound the existing reader's maximum input, including its
                # buffer, before opening a file without a trusted receipt size.
                reservation = self._reserve_csv_output(9 * (TRACE_SEGMENT_BYTE_LIMIT + 1) + io.DEFAULT_BUFFER_SIZE)
                reservation.__enter__()
                try:
                    payload, stamp, digest = self._read_csv_metadata_update_source(path)
                finally:
                    with observed_csv_lock(self._runtime_lock, "runtime", "_read_csv_metadata_for_update", 2162):
                        if self._csv_metadata_read_failures.get(path) is not None:
                            self._csv_metadata_read_reservations[path] = reservation
                        else:
                            resources.callback(reservation.__exit__, None, None, None)
                if isinstance(payload, dict):
                    resources.callback(payload.clear)
                return payload, stamp, digest
            try:
                if receipt.registration is not None:
                    raise _CSVRecordUncertain("metadata_update_before_registration")
                workspace = 9 * (receipt.expected_bytes + 1) + io.DEFAULT_BUFFER_SIZE
                reservation = self._reserve_csv_output(workspace)
                reservation.__enter__()
                reserved = True
                payload, stamp, digest = self._read_csv_metadata_update_source(path, receipt)
                if (stamp[:2] != receipt.created_identity or digest != receipt.expected_sha256
                        or self._sidecar_file_identity(csv_path.lstat()) != receipt.csv_identity
                        or not isinstance(payload, dict)):
                    raise _CSVRecordUncertain("metadata_update_source_identity_changed")
                # The caller keeps these strings through manifest work and
                # staging. Drop its owned root before returning this credit.
                resources.callback(reservation.__exit__, None, None, None)
                resources.callback(payload.clear)
                transferred = True
                return payload, stamp, digest
            except Exception as exc:
                # The receipt queues this intent before releasing the update
                # lock; its older staged payload must wait for that newer work.
                self._record_csv_sidecar_write_failure(csv_path, exc, generation=generation, recovering=True)
                with observed_csv_lock(self._runtime_lock, "runtime", "_read_csv_metadata_for_update", 2192):
                    state = self._csv_sidecar_pending[(generation, path)]
                    state["manual_recovery_required"] |= (
                        not isinstance(exc, (OSError, CSVOutputBudgetExceeded))
                        or isinstance(exc, (FileNotFoundError, _CSVRecordUncertain)))
                    receipt.update_request = request
                    receipt.next_check_at = time.monotonic() + receipt.retry_delay
                    if reserved and receipt.unclosed_handle is not None:
                        receipt.reservation = reservation
                        state["recovery_payload_bytes"] = workspace
                        retained = True
                if reserved and not retained and reservation is not None:
                    # The raised error can retain raw/decoded source in its
                    # traceback or JSONDecodeError.doc through the caller catch.
                    resources.callback(reservation.__exit__, None, None, None)
                    transferred = True
                raise
            finally:
                if reserved and not retained and not transferred and reservation is not None:
                    reservation.__exit__(None, None, None)

    @classmethod
    def _sidecar_file_stamp(cls, info: os.stat_result) -> tuple[int, int, int, int]:
        return *cls._sidecar_file_identity(info), info.st_size, info.st_mtime_ns

    def _read_csv_metadata_update_source(
        self, path: Path, recovery: _CSVSidecarRecovery | _CSVSidecarReceipt | None = None,
        *, expected_stamp: tuple[int, int, int, int] | None = None,
    ) -> tuple[dict[str, Any], tuple[int, int, int, int], str]:
        handle = path.open("rb")
        try:
            stamp = self._sidecar_file_stamp(os.fstat(handle.fileno()))
            if expected_stamp is not None and stamp != expected_stamp:
                raise _CSVRecordUncertain("metadata_update_source_changed")
            read_limit = (expected_stamp[2] if expected_stamp is not None else
                          recovery.expected_bytes if isinstance(recovery, _CSVSidecarReceipt) else TRACE_SEGMENT_BYTE_LIMIT)
            raw = handle.read(read_limit + 1)
            if (len(raw) > read_limit or len(raw) != stamp[2]
                    or self._sidecar_file_stamp(os.fstat(handle.fileno())) != stamp):
                raise _CSVRecordUncertain("metadata_update_source_changed")
        finally:
            if recovery is None:
                try:
                    handle.close()
                except Exception as exc:
                    with observed_csv_lock(self._runtime_lock, "runtime", "_read_csv_metadata_update_source", 2237):
                        self._csv_metadata_read_failures[path] = None if handle.closed else handle
                    raise _CSVRecordUncertain("metadata_reader_cleanup_unconfirmed") from exc
            else:
                self._close_sidecar_recovery_handle(recovery, handle)
        if self._sidecar_file_stamp(path.lstat()) != stamp:
            raise _CSVRecordUncertain("metadata_update_source_replaced")
        return json.loads(raw), stamp, hashlib.sha256(raw).hexdigest()

    @contextmanager
    def _stage_csv_sidecar_update(
        self, csv_path: Path, payload: dict[str, Any], source_stamp: tuple[int, int, int, int], source_hash: str,
        *, request: _CSVSidecarUpdateRequest, closeout_summary: Optional[dict[str, Any]] = None,
        previous_update: Optional[_CSVSidecarRecovery] = None,
    ) -> Iterator[_CSVSidecarRecovery]:
        path = csv_path.with_suffix(".metadata.json")
        reservation = None
        update = None
        reserved = retained = False
        content = ""
        raw = b""
        with self._csv_sidecar_update_lock:
            with observed_csv_lock(self._runtime_lock, "runtime", "_stage_csv_sidecar_update", 2259):
                generation = self._csv_sidecar_generations.get(csv_path)
                if previous_update is None and generation is not None:
                    previous_update = self._csv_sidecar_recovery.get((generation, path))
            try:
                if self._csv_sidecar_requires_manual_recovery(path):
                    raise _CSVRecordUncertain("metadata_update_requires_manual_recovery")
                try:
                    prepared, _, characters, width = prepare_json_payload(
                        payload, CSV_PENDING_PAYLOAD_BYTE_LIMIT, indent=2, allow_nan=True)
                except PayloadBudgetExceeded as exc:
                    raise CSVOutputBudgetExceeded("csv_output_byte_limit") from exc
                size = characters * (width + 8) + 2 * io.DEFAULT_BUFFER_SIZE
                reservation = self._reserve_csv_output(size)
                reservation.__enter__()
                reserved = True
                content = json.dumps(prepared, ensure_ascii=False, indent=2, sort_keys=True)
                raw = content.encode("utf-8")
                if len(raw) > CSV_PENDING_PAYLOAD_BYTE_LIMIT:
                    raise _CSVRecordUncertain("metadata_update_exceeds_readback_limit")
                update = _CSVSidecarRecovery(
                    csv_path, self._sidecar_file_identity(csv_path.lstat()), content, len(raw),
                    hashlib.sha256(raw).hexdigest(), reservation, time.monotonic() + 1.0,
                    source_stamp=source_stamp, source_sha256=source_hash,
                    staged_path=path.with_name(f"{path.name}.tmp"), closeout_summary=closeout_summary)
                raw = b""
                if self._sidecar_file_stamp(path.lstat()) != source_stamp:
                    raise _CSVRecordUncertain("metadata_update_source_replaced")
                assert update.staged_path is not None
                self._write_owned_csv_sidecar(update.staged_path, update,
                                             mode="r+" if previous_update is not None else "x",
                                             previous=previous_update)
                yield update
            except Exception as exc:
                self._record_csv_sidecar_write_failure(csv_path, exc, recovering=True)
                if generation is not None:
                    key = generation, path
                    previous = None
                    with observed_csv_lock(self._runtime_lock, "runtime", "_stage_csv_sidecar_update", 2297):
                        state = self._csv_sidecar_pending[key]
                        receipt = self._csv_sidecar_receipts.get(key)
                        retry_budget = (isinstance(exc, CSVOutputBudgetExceeded) and not reserved
                                        and receipt is not None
                                        and not state["manual_recovery_required"])
                        if (update is not None and (update.staged_stamp is not None or update.unclosed_handle is not None)
                                and not state["manual_recovery_required"]):
                            previous = self._csv_sidecar_recovery.get(key)
                            self._csv_sidecar_recovery[key] = update
                            state["recovery_payload_bytes"] = size
                            retained = True
                        if retry_budget:
                            # This attempt staged no bytes. Keep any older owned
                            # stage until the newer small intent can replace it.
                            assert receipt is not None
                            receipt.update_request = request
                            receipt.next_check_at = time.monotonic() + receipt.retry_delay
                        elif not retained or isinstance(exc, _CSVRecordUncertain):
                            state["manual_recovery_required"] = True
                    if previous is not None:
                        previous.content = ""
                        previous.reservation.__exit__(None, None, None)
                raise
            else:
                if generation is not None and update is not None and update.created_identity is not None:
                    self._complete_csv_sidecar_recovery((generation, path), update)
            finally:
                content = ""
                raw = b""
                if update is not None and not retained:
                    update.content = ""
                if reserved and not retained and reservation is not None:
                    reservation.__exit__(None, None, None)

    def _publish_csv_sidecar_update(self, path: Path, update: _CSVSidecarRecovery) -> bool:
        assert update.staged_path is not None and update.staged_stamp is not None
        assert update.source_stamp is not None and update.source_sha256 is not None
        if update.publication_handles or update.retired_path is not None:
            raise _CSVRecordUncertain("metadata_publication_unresolved")
        if self._sidecar_file_identity(update.csv_path.lstat()) != update.csv_identity:
            raise _CSVRecordUncertain("metadata_csv_replaced")
        from backend.FacilityData.drivers import spot_api

        guard = (spot_api.spot_observation_fact_closeout_guard(update.closeout_summary)
                 if update.closeout_summary is not None else nullcontext(True))
        files: list[MetadataFile] = []
        try:
            for source in (path, update.staged_path):
                files.append(MetadataFile(source))
                update.publication_handles = tuple(files)
                files[-1].open()
            original, staged = files
            self._verify_metadata_publication_handle(original, update.source_stamp, update.source_sha256)
            self._verify_metadata_publication_handle(staged, update.staged_stamp, update.expected_sha256)
            retired = path.with_name(f"{path.name}.previous-{uuid4().hex}")
            with guard as current_generation:
                if not current_generation:
                    return False
                try:
                    original.rename_to(retired)
                    update.retired_path = retired
                    staged.rename_to(path)
                    update.created_identity = update.staged_stamp[:2]
                    self._verify_metadata_publication_handle(staged, update.staged_stamp, update.expected_sha256)
                    if self._sidecar_file_identity(update.csv_path.lstat()) != update.csv_identity:
                        raise _CSVRecordUncertain("metadata_csv_replaced")
                except BaseException:
                    if original.path == retired:
                        update.retired_path = retired
                        if staged.path != path:
                            try:
                                original.rename_to(path)
                                update.retired_path = None
                            except Exception as exc:
                                raise _CSVRecordUncertain("metadata_original_restore_unconfirmed") from exc
                        else:
                            raise _CSVRecordUncertain("metadata_publication_unconfirmed")
                    raise
                # Both links are still protected and the successor's bytes and
                # original CSV identity have been verified. Delete by handle.
                try:
                    original.delete_on_close()
                except Exception as exc:
                    raise _CSVRecordUncertain("metadata_retired_file_cleanup_unconfirmed") from exc
        except NotImplementedError as exc:
            raise _CSVRecordUncertain("metadata_publication_platform_unsupported") from exc
        finally:
            close_error = None
            for item in reversed(files):
                try:
                    item.close()
                except Exception as exc:
                    close_error = exc
            update.publication_handles = tuple(item for item in files if not item.closed)
            if close_error is not None:
                raise _CSVRecordUncertain("metadata_publication_close_unconfirmed") from close_error
        update.retired_path = None
        return True

    def _verify_metadata_publication_handle(
        self, owned: MetadataFile, stamp: tuple[int, int, int, int], digest: str,
    ) -> None:
        handle = owned.stream
        if self._sidecar_file_stamp(os.fstat(handle.fileno())) != stamp:
            raise _CSVRecordUncertain("metadata_publication_identity_changed")
        handle.seek(0)
        raw = handle.read(stamp[2] + 1)
        if (len(raw) != stamp[2] or hashlib.sha256(raw).hexdigest() != digest
                or self._sidecar_file_stamp(os.fstat(handle.fileno())) != stamp
                or self._sidecar_file_stamp(owned.path.lstat()) != stamp):
            raise _CSVRecordUncertain("metadata_publication_content_changed")

    def _complete_csv_sidecar_recovery(
        self, key: tuple[int, Path], update: Optional[_CSVSidecarRecovery] = None,
    ) -> None:
        with observed_csv_lock(self._runtime_lock, "runtime", "_complete_csv_sidecar_recovery", 2413):
            state = self._csv_sidecar_pending.get(key)
            if state is not None and state["manual_recovery_required"]:
                return
            self._sidecar_paths_written.add(str(key[1]))
            self._csv_sidecar_pending.pop(key, None)
            previous = self._csv_sidecar_recovery.pop(key, None)
            verified = update or previous
            if verified is not None and verified.created_identity is not None:
                self._csv_sidecar_receipts[key] = _CSVSidecarReceipt(
                    verified.csv_path, verified.csv_identity, verified.expected_bytes, verified.expected_sha256,
                    verified.created_identity, time.monotonic() + 1.0)
                if (verified.closeout_summary is not None
                        and self._current_v2_csv_path != verified.csv_path
                        and verified.csv_path not in self._uncertain_csv_paths
                        and self._csv_sidecar_generations.get(verified.csv_path) == key[0]):
                    # Only a verified full closeout retires a closed file's
                    # range. Suppression and another generation do not.
                    self._v2_persisted_sample_seq_by_path.pop(str(verified.csv_path), None)
                    self._v2_persisted_at_by_path.pop(str(verified.csv_path), None)
                    self._csv_sidecar_generations.pop(verified.csv_path, None)
        if previous is not None:
            previous.content = ""
            previous.reservation.__exit__(None, None, None)


    def _resolve_clean_git_commit(self) -> Optional[str]:
        return resolve_runtime_git_commit(
            payload_reservation=self._reserve_csv_output, payload_byte_limit=CSV_PENDING_PAYLOAD_BYTE_LIMIT)

    def _verify_existing_csv_sidecar_registration(self, path: Path, receipt: _CSVSidecarReceipt) -> None:
        assert receipt.registration is not None
        stamp, contract = receipt.registration
        payload = schema = None
        try:
            payload, read_stamp, digest = self._read_csv_metadata_update_source(path, receipt)
            if (read_stamp != stamp
                    or self._sidecar_file_identity(receipt.csv_path.lstat()) != receipt.csv_identity):
                raise _CSVRecordUncertain("metadata_existing_identity_changed")
            schema = payload.get("schema_metadata") if isinstance(payload, dict) else None
            if (not isinstance(schema, dict) or schema.get("schema_version") != contract.schema_version
                    or (contract.operational_fields_enabled and schema.get("temperature_operational_rule_version")
                        != TEMPERATURE_OPERATIONAL_RULE_VERSION)):
                raise _CSVRecordUncertain("metadata_existing_contract_changed")
            if receipt.expected_sha256 and receipt.expected_sha256 != digest:
                raise _CSVRecordUncertain("metadata_existing_receipt_changed")
            receipt.expected_sha256 = digest
            receipt.registration = None
        finally:
            payload = schema = None

    def _register_existing_csv_sidecar(
        self, csv_path: Path, csv_handle: TextIO, contract: V2CsvContract, generation: int,
    ) -> None:
        path = csv_path.with_suffix(".metadata.json")
        key = generation, path
        receipt = reservation = None
        reserved = retained = False
        with self._csv_sidecar_update_lock:
            try:
                csv_identity = self._sidecar_file_identity(os.fstat(csv_handle.fileno()))
                stamp = self._sidecar_file_stamp(path.lstat())
                if stamp[2] > CSV_PENDING_PAYLOAD_BYTE_LIMIT:
                    raise _CSVRecordUncertain("metadata_existing_exceeds_readback_limit")
                with observed_csv_lock(self._runtime_lock, "runtime", "_register_existing_csv_sidecar", 2477):
                    previous = self._csv_sidecar_receipts.get(key)
                if previous is not None and (previous.csv_identity != csv_identity
                                            or previous.created_identity != stamp[:2]):
                    raise _CSVRecordUncertain("metadata_existing_receipt_changed")
                receipt = _CSVSidecarReceipt(
                    csv_path, csv_identity, stamp[2], previous.expected_sha256 if previous else "",
                    stamp[:2], time.monotonic() + 1.0, registration=(stamp, contract))
                # Raw bytes, decoded JSON text/string contents and buffered I/O.
                # Container/scalar overhead remains part of the U05 accounting.
                workspace = 9 * (stamp[2] + 1) + io.DEFAULT_BUFFER_SIZE
                reservation = self._reserve_csv_output(workspace)
                reservation.__enter__()
                reserved = True
                self._verify_existing_csv_sidecar_registration(path, receipt)
                with observed_csv_lock(self._runtime_lock, "runtime", "_register_existing_csv_sidecar", 2492):
                    self._csv_sidecar_receipts[key] = receipt
            except Exception as exc:
                self._record_csv_sidecar_write_failure(csv_path, exc, generation=generation)
                with observed_csv_lock(self._runtime_lock, "runtime", "_register_existing_csv_sidecar", 2496):
                    state = self._csv_sidecar_pending[key]
                    retryable = (receipt is not None and isinstance(exc, (OSError, CSVOutputBudgetExceeded))
                                 and not isinstance(exc, (FileNotFoundError, _CSVRecordUncertain)))
                    state["manual_recovery_required"] = not retryable
                    if receipt is not None:
                        self._csv_sidecar_receipts[key] = receipt
                    if reserved and receipt is not None and receipt.unclosed_handle is not None:
                        receipt.reservation = reservation
                        state["recovery_payload_bytes"] = workspace
                        retained = True
                self.logger.warning("Failed to register existing CSV metadata: %s", exc)
            finally:
                if reserved and not retained and reservation is not None:
                    reservation.__exit__(None, None, None)

    def _write_v2_sidecar(
        self, csv_path: Path, contract: Optional[V2CsvContract] = None, *, csv_handle: Optional[TextIO] = None,
    ) -> None:
        settings = self._write_settings()
        if not settings.sidecar_enabled:
            return
        sidecar_path = csv_path.with_suffix(".metadata.json")
        with observed_csv_lock(self._runtime_lock, "runtime", "_write_v2_sidecar", 2519):
            if any(path == sidecar_path for _, path in self._csv_sidecar_pending):
                return  # A later configuration must not replace an unresolved original intent.
            self._csv_sidecar_generations[csv_path] = settings.generation
        active_contract = contract or self._get_active_v2_contract()
        sidecar_key = str(sidecar_path)
        try:
            # A process may have exited after retiring the original metadata.
            # Do not silently adopt/create a fresh sidecar in that destination.
            with os.scandir(sidecar_path.parent) as entries:
                if any(".metadata.json.previous-" in entry.name for entry in entries):
                    raise _CSVRecordUncertain("metadata_interrupted_publication_requires_recovery")
        except OSError as exc:
            self._record_csv_sidecar_write_failure(csv_path, exc, generation=settings.generation)
            with observed_csv_lock(self._runtime_lock, "runtime", "_write_v2_sidecar", 2533):
                self._csv_sidecar_pending[settings.generation, sidecar_path]["manual_recovery_required"] = True
            return
        if sidecar_key in self._sidecar_paths_written or sidecar_path.exists():
            if csv_handle is not None:
                self._register_existing_csv_sidecar(csv_path, csv_handle, active_contract, settings.generation)
            self._sidecar_paths_written.add(sidecar_key)
            return
        content = ""
        reservation = None
        reserved = retained = False
        csv_identity = None
        recovery = None
        provenance_resources = ExitStack()
        runtime_git_commit = prepared = None
        payload: dict[str, Any] | None = None
        try:
            # A validated commit is 40 ASCII characters, shared by the schema
            # and configuration snapshot. Source/parsing workspace is separate.
            provenance_resources.enter_context(self._reserve_csv_output(40))
            runtime_git_commit = self._resolve_clean_git_commit()
            if runtime_git_commit is None:
                provenance_resources.close()
            # ISO datetime: date/time26 + signed timezone offset16 at most.
            # Hold newly created timestamp contents through caller cleanup.
            provenance_resources.enter_context(self._reserve_csv_output(42))
            provenance_resources.enter_context(self._reserve_csv_output(CSV_PERSISTENCE_IDENTITY_WORKSPACE))
            payload = {
                "csv_settings_identity": self._csv_settings_identity(settings),
                "schema_metadata": {
                    "schema_version": active_contract.schema_version,
                    "active_schema_version": active_contract.schema_version,
                    "active_column_hash": active_contract.column_hash,
                    "csv_v2_operational_fields_enabled": active_contract.operational_fields_enabled,
                    "csv_v2_temperature_hardening_enabled": active_contract.temperature_hardening_enabled,
                    "temperature_operational_rule_version": TEMPERATURE_OPERATIONAL_RULE_VERSION,
                    "temperature_quality_mapping_version": TEMPERATURE_QUALITY_MAPPING_VERSION,
                    "spot_row_freshness_rule_version": SPOT_ROW_FRESHNESS_RULE_VERSION,
                    "spot_row_freshness_policy": {
                        "evaluation_time": "ingest_timestamp (row decision), not sampled_at or persisted_at",
                        "clock": "same-process monotonic; UTC decision-minus-source only when domain absent",
                        "foreign_domain": "unknown; no monotonic or wall fallback",
                        "invalid_or_missing_clock": "unknown; never reuse snapshot ages",
                        "cache_ttl": "finite nonnegative value age, clock ok, age <= configured TTL",
                    },
                    "process_phase_rule_version": PROCESS_PHASE_RULE_VERSION,
                    "plc_phase_source_policy": "same-process/domain monotonic source completion to integrated sample adoption; frozen age, no consumer-time or epoch fallback; usable=true, error=false, finite age within configured source grace; current Count/Speed/Press complete and finite (Count nonnegative integer, zero valid); otherwise freeze lifecycle and phase unknown; optional inputs and transport health are separate",
                    "posthoc_fact_manifests": [
                        "changeover_candidate_resolution_fact_manifest",
                        "process_phase_event_fact_manifest",
                    ],
                    "authoritative_fact_manifests": [
                        "spot_observation_fact_manifest",
                    ],
                    "promotion_bundle_required_flags": {
                        "CSV_V2_OPERATIONAL_FIELDS_ENABLED": True,
                        "SPOT_OBSERVATION_FACT_ENABLED": True,
                        "PROCESS_PHASE_EVENT_FACT_ENABLED": True,
                    },
                    "operator_metadata_version": OPERATOR_METADATA_VERSION,
                    "logger_service_instance_id": self.logger_service_instance_id,
                    "logger_service_started_at": self.logger_service_started_at,
                    "git_commit": validate_git_commit(runtime_git_commit),
                    "runtime_info": get_runtime_info(
                        payload_reservation=self._reserve_csv_output, content_resources=provenance_resources),
                    "v1_compatibility": True,
                    "v1_csv_enabled": settings.v1_enabled,
                    "v1_columns": V1_CSV_COLUMNS,
                    "v2_columns": list(active_contract.columns),
                    "header_policy": (
                        "HEADERS.csv may rename v1 columns only when the column count and each "
                        "position-specific label match the v1 contract aliases."
                    ),
                    "position_read_feature_flag": "EXTRUDER.position_read_enabled or POSITION_READ_ENABLED",
                    "v1_header_aliases": {
                        column: sorted(aliases) for column, aliases in V1_CSV_HEADER_ALIASES.items()
                    },
                    "writer": "CSVLoggerService",
                    "created_at": datetime.now().astimezone().isoformat(),
                    "row_unique_key": ["logger_service_instance_id", "sample_seq"],
                    "spot_observation_key_scope": (
                        "spot_service_instance_id and spot_poll_seq/spot_observation_seq are unique "
                        "only in spot_observation_fact, not realtime CSV rows."
                    ),
                    "spot_image_linkage_policy": {
                        "realtime_columns": [
                            "spot_image_capture_id_nearest",
                            "spot_image_path_nearest",
                            "spot_image_link_status_nearest",
                            "spot_image_link_age_ms_nearest",
                        ],
                        "realtime_semantics": "spot_image_*_nearest columns are best-effort live hints.",
                        "authoritative_linkage": (
                            "Authoritative linkage is post-hoc join via spot_image_fact.csv "
                            "and spot_observation_key."
                        ),
                        "authoritative_fact_file": "spot_image_fact.csv",
                        "authoritative_join_key": "spot_observation_key",
                        "realtime_csv_completeness": "best_effort_not_guaranteed",
                    },
                    "compatibility_statement": (
                        "Append-compatible for tolerant column-name consumers; strict backward "
                        "compatibility is not guaranteed for exact-column-count consumers."
                    ),
                },
                "spot_temperature_shadow_metadata": self._spot_temperature_shadow_metadata(active_contract),
                "spot_configuration_snapshot": self._spot_configuration_snapshot(
                    runtime_git_commit, content_resources=provenance_resources),
                "changeover_candidate_resolution_fact_manifest": (
                    self._changeover_candidate_resolution_fact_manifest(
                        sidecar_path.parent, content_resources=provenance_resources)
                ),
                "process_phase_event_fact_manifest": self._process_phase_event_fact_manifest(
                    sidecar_path.parent, content_resources=provenance_resources),
                "sensor_metadata": [
                    {
                        "column_name": "Product_No_operator",
                        "field_name": "product_no",
                        "physical_meaning": "Operator-entered numeric product number",
                        "source_system": "Operator input",
                        "device_id": "operator_console",
                        "plc_address": "",
                        "unit": "",
                        "mapping_status": "operator_entered_required",
                        "semantic_group": "operator_metadata",
                        "required": True,
                        "validation_rule": "1-40 digits only",
                        "not_replacement_for": "%DW PLC address",
                    },
                    {
                        "column_name": "Mold_No_operator",
                        "field_name": "operator_mold_no",
                        "physical_meaning": "Operator-entered mold number",
                        "source_system": "Operator input",
                        "device_id": "operator_console",
                        "plc_address": "",
                        "unit": "",
                        "mapping_status": "operator_entered_required",
                        "semantic_group": "operator_metadata",
                        "required": True,
                        "validation_rule": "1-32 digits only",
                        "not_replacement_for": "DIE_ID",
                        "note": "DIE_ID remains the derived cycle identifier from Count/Speed/state.",
                    },
                    {
                        "column_name": "MainPress",
                        "field_name": "Press",
                        "source_system": "Extruder PLC",
                        "device_id": "extruder",
                        "plc_address": "D0023 via D0020[3]",
                        "unit": "bar",
                        "mapping_status": "verified_by_code_and_device_doc",
                    },
                    {
                        "column_name": "Temperature",
                        "field_name": "Spot",
                        "source_system": "SPOT",
                        "device_id": "spot",
                        "plc_address": "",
                        "unit": "degC",
                        "mapping_status": "runtime_source",
                    },
                    {
                        "column_name": "Speed",
                        "field_name": "Speed",
                        "source_system": "Extruder PLC",
                        "device_id": "extruder",
                        "plc_address": "B1502",
                        "unit": "mm/s",
                        "mapping_status": "verified_by_code_and_device_doc",
                    },
                    {
                        "column_name": "BilletLength",
                        "field_name": "BilletLength",
                        "source_system": "Extruder PLC",
                        "device_id": "extruder",
                        "source_address": "D1911",
                        "plc_address": "D1911 via D1900[11]",
                        "unit": "mm",
                        "mapping_status": "hmi_confirmed",
                        "note": (
                            "HMI field observation confirmed D1911 is BilletLength in mm. "
                            "It records 0 during billet preheat/idle phases, then 600-690 mm while "
                            "the billet is loaded, and returns to 0 after loading completes. "
                            "B1880 Float32 LH matches the separate HMI Butt Length value, not this v1 column."
                        ),
                    },
                    {
                        "field_name": "ButtLength_HMI_B1880",
                        "physical_meaning": "HMI 버트 길이",
                        "type": "float",
                        "unit": "mm",
                        "source_system": "Extruder PLC",
                        "device_id": "extruder",
                        "source_address": "B1880",
                        "data_type": "Float32",
                        "word_order": "LH",
                        "mapping_status": "hmi_confirmed_separate_field",
                        "semantic_group": "butt_length",
                        "not_replacement_for": "BilletLength",
                        "related_v1_field": "BilletLength",
                        "quality_rule": {
                            "none": "missing",
                            "plc_read_failure": "source_error",
                            "empty_value": "source_missing",
                            "less_than_or_equal_zero": "invalid_candidate",
                            "range_10_to_200": "ok",
                            "outside_range": "invalid_candidate",
                        },
                        "missing_rule": {
                            "None": "missing",
                            "PLC read failure": "source_error",
                            "No value": "source_missing",
                        },
                        "notes": (
                            "B1880 Float32 LH is HMI butt length and must not be treated as "
                            "v1 BilletLength replacement."
                        ),
                    },
                    {
                        "column_name": "EndPos",
                        "field_name": "EndPos",
                        "source_system": "Extruder PLC",
                        "device_id": "extruder",
                        "plc_address": "D0421 via D0420[1]",
                        "unit": "mm",
                        "mapping_status": "hmi_confirmed_setting_value",
                        "note": (
                            "HMI field observation confirmed D0421 / 10.0 is the extrusion end "
                            "position setting value, not the moving actual position. D0010 / 10.0 "
                            "is the real-time main ram position, and D0012 / 10.0 is the real-time "
                            "container position."
                        ),
                    },
                    {
                        "column_name": "MainRamPosition_D0010",
                        "field_name": "MainRamPosition_D0010",
                        "physical_meaning": "Main ram actual position",
                        "source_system": "Extruder PLC",
                        "device_id": "extruder",
                        "source_address": "D0010",
                        "plc_address": "D0010 / 10.0",
                        "unit": "mm",
                        "mapping_status": "hmi_confirmed_actual_position",
                        "semantic_group": "position",
                        "read_feature_flag": "POSITION_READ_ENABLED",
                        "note": "HMI field observation confirmed this is the real-time main ram position.",
                    },
                    {
                        "column_name": "ContainerPosition_D0012",
                        "field_name": "ContainerPosition_D0012",
                        "physical_meaning": "Container actual position",
                        "source_system": "Extruder PLC",
                        "device_id": "extruder",
                        "source_address": "D0012",
                        "plc_address": "D0012 / 10.0",
                        "unit": "mm",
                        "mapping_status": "hmi_confirmed_actual_position",
                        "semantic_group": "position",
                        "read_feature_flag": "POSITION_READ_ENABLED",
                        "note": (
                            "HMI field observation confirmed this is the real-time container position. "
                            "It changes with billet loading and production motion."
                        ),
                    },
                ],
                "derivation_metadata": {
                    "DIE_ID": {
                        "derived": True,
                        "derivation_version": DERIVATION_VERSION,
                        "inputs": ["Count", "Speed", "Time", "state.json"],
                        "logic_summary": "Local heuristic increments DIE_ID when Count decreases.",
                    },
                    "Billet_CycleID": {
                        "derived": True,
                        "derivation_version": DERIVATION_VERSION,
                        "inputs": ["Count", "Speed", "state.json"],
                        "logic_summary": "Local heuristic emits Count when Speed is above CYCLE_SPEED_THRESHOLD.",
                    },
                },
                "quality_rule_metadata": {
                    "quality_values": ["unknown", "ok", "idle", "missing", "stale", "invalid", "mapping_unverified"],
                    "mapping_status_values": [
                        "runtime_source",
                        "verified_by_code_and_device_doc",
                        "hmi_confirmed",
                        "hmi_confirmed_setting_value",
                        "hmi_confirmed_actual_position",
                        "hmi_confirmed_separate_field",
                        "operator_entered_required",
                        "mapping_unverified",
                    ],
                    "missing_reason_values": [
                        "not_missing",
                        "source_missing",
                        "source_error",
                        "stale_snapshot",
                        "mapping_unverified",
                        "invalid_value",
                    ],
                },
                "operator_metadata": {
                    "version": OPERATOR_METADATA_VERSION,
                    "source": "operator_input_api",
                    "required_fields": ["product_no", "operator_mold_no"],
                    "csv_columns": [
                        "Product_No_operator",
                        "Mold_No_operator",
                        "operator_metadata_valid",
                        "operator_metadata_missing_fields",
                        "operator_metadata_updated_at",
                    ],
                    "missing_policy": (
                        "The backend records invalid operator metadata state in v2 rows instead of "
                        "dropping PLC telemetry. UI should gate work start until required fields are valid."
                    ),
                },
            }
            runtime_manifests = (
                (
                    "spot_observation_fact_manifest",
                    "spot_observation_fact_closeout",
                    lambda: self._spot_observation_fact_manifest(sidecar_path.parent),
                    "observation-persistence-pending-at-open",
                ),
                (
                    "spot_image_fact_manifest",
                    "spot_image_fact_closeout",
                    lambda: self._spot_image_fact_manifest(
                        sidecar_path.parent,
                        wait_for_manifest=not self._require_runtime_manifest_state,
                        content_resources=provenance_resources,
                    ),
                    "image-persistence-pending-at-open",
                ),
            )
            if os.path.lexists(sidecar_path.with_name("spot_image_fact.parts.json")):
                # A startup sidecar can precede the first image and its final path.
                # Refer readers to all parts, including when the worker is pending.
                payload["schema_metadata"]["spot_image_linkage_policy"].update(
                    authoritative_fact_file="spot_image_fact.parts.json",
                    authoritative_linkage="Join each closed image part on spot_observation_key.",
                )
            for manifest_key, closeout_key, build_manifest, pending_reason in runtime_manifests:
                try:
                    payload[manifest_key] = build_manifest()
                except FactPersistencePending:
                    payload[closeout_key] = {
                        "finalized": False, "writes_drained": False,
                        "reason": pending_reason,
                    }
                except Exception as exc:
                    # A runtime fact writer can remain bound to the previous configured
                    # directory while the CSV logger has already selected its durable
                    # fallback or a newly configured LogPath. Preserve the realtime CSV
                    # in that situation, but make the incomplete fact closeout explicit
                    # and reject a clean shutdown until the manifests can be reconciled.
                    self._runtime_write_failure_observed = True
                    payload[closeout_key] = {
                        "finalized": False,
                        "writes_drained": False,
                        "reason": "runtime-manifest-unavailable-at-open",
                        "error_type": exc.__class__.__name__,
                    }
                    self.logger.warning(
                        "CSV v2 logging will continue without %s: %s",
                        manifest_key,
                        exc,
                    )
            try:
                prepared, _, characters, width = prepare_json_payload(
                    payload, CSV_PENDING_PAYLOAD_BYTE_LIMIT, indent=2, allow_nan=True)
            except PayloadBudgetExceeded as exc:
                raise CSVOutputBudgetExceeded("csv_output_byte_limit") from exc
            # Retained text, UTF-8 write/readback copies and buffered I/O share
            # the CSV budget. Payload construction is tracked separately in U05.
            reserved_bytes = characters * (width + 8) + 2 * io.DEFAULT_BUFFER_SIZE
            reservation = self._reserve_csv_output(reserved_bytes)
            reservation.__enter__()
            reserved = True
            content = json.dumps(prepared, ensure_ascii=False, indent=2)
            if csv_handle is not None:
                csv_identity = self._sidecar_file_identity(os.fstat(csv_handle.fileno()))
                if self._sidecar_file_identity(csv_path.lstat()) != csv_identity:
                    raise _CSVRecordUncertain("metadata_csv_identity_changed")
                raw = content.encode("utf-8")
                recovery = _CSVSidecarRecovery(csv_path, csv_identity, content, len(raw),
                                               hashlib.sha256(raw).hexdigest(), reservation,
                                               time.monotonic() + 1.0)
                raw = b""
                self._write_owned_csv_sidecar(sidecar_path, recovery, mode="x")
                self._verify_csv_sidecar_recovery_file(sidecar_path, recovery, recovery.created_identity)
            else:
                sidecar_path.write_text(content, encoding="utf-8", newline="\n")
            self._sidecar_paths_written.add(sidecar_key)
            if recovery is not None and recovery.created_identity is not None:
                receipt = _CSVSidecarReceipt(
                    csv_path, recovery.csv_identity, recovery.expected_bytes, recovery.expected_sha256,
                    recovery.created_identity, time.monotonic() + 1.0)
                with observed_csv_lock(self._runtime_lock, "runtime", "_write_v2_sidecar", 2924):
                    self._csv_sidecar_receipts[settings.generation, sidecar_path] = receipt
        except Exception as exc:
            self._record_csv_sidecar_write_failure(csv_path, exc)
            key = settings.generation, sidecar_path
            if reserved and recovery is not None:
                with observed_csv_lock(self._runtime_lock, "runtime", "_write_v2_sidecar", 2930):
                    self._csv_sidecar_recovery[key] = recovery
                    self._csv_sidecar_pending[key]["recovery_payload_bytes"] = reserved_bytes
                retained = True
            if not retained or isinstance(exc, _CSVRecordUncertain):
                with observed_csv_lock(self._runtime_lock, "runtime", "_write_v2_sidecar", 2935):
                    self._csv_sidecar_pending[key]["manual_recovery_required"] = True
            self.logger.warning("Failed to write CSV v2 sidecar metadata: %s", exc)
            # A chained preflight/serialization error can keep a shared commit
            # in completed frames even after the caller drops its root dict.
            _clear_completed_error_frames(exc)
        finally:
            runtime_git_commit = payload = prepared = None
            content = ""
            if recovery is not None and not retained:
                recovery.content = ""
            try:
                if reserved and not retained and reservation is not None:
                    reservation.__exit__(None, None, None)
            finally:
                provenance_resources.close()

    def _record_csv_sidecar_write_failure(
        self, csv_path: Path, exc: Exception, *, generation: Optional[int] = None, recovering: bool = False,
    ) -> None:
        sidecar_path = csv_path.with_suffix(".metadata.json")
        with observed_csv_lock(self._runtime_lock, "runtime", "_record_csv_sidecar_write_failure", 2956):
            self._record_csv_sidecar_write_failure_locked(
                csv_path, sidecar_path, exc, generation=generation, recovering=recovering)

    def _record_csv_sidecar_write_failure_locked(
        self, csv_path: Path, sidecar_path: Path, exc: Exception, *,
        generation: Optional[int] = None, recovering: bool = False,
    ) -> None:
        # The caller owns the non-reentrant runtime lock. This also lets a
        # reader failure validate its receipt and queue its intent atomically.
        generation = self._csv_sidecar_generations.get(csv_path) if generation is None else generation
        if generation is None:
            return  # Offline metadata without an admitted output has no generation proof.
        key = generation, sidecar_path
        state = self._csv_sidecar_pending.get(key)
        if state is None:
            state = {
                "config_generation": generation,
                "destination_key": hashlib.sha256(str(sidecar_path.parent).encode("utf-8")).hexdigest(),
                "required_file_key": hashlib.sha256(str(sidecar_path).encode("utf-8")).hexdigest(),
                "oldest_pending_monotonic": time.monotonic(), "clock_domain": clock_domain_id(),
                "failure_count": 0, "manual_recovery_required": False,
            }
            self._csv_sidecar_pending[key] = state
        if not recovering and (generation, sidecar_path) in self._csv_sidecar_recovery:
            # A refresh/suppression failure is a different intent. Do not
            # publish an older initial snapshot as recovery of that update.
            state["manual_recovery_required"] = True
        state.update(last_error=type(exc).__name__, failure_count=state["failure_count"] + 1)
        with self._storage_failure_counts_lock:
            self._csv_sidecar_write_failure_count += 1
        self._runtime_write_failure_observed = True

    @staticmethod
    def _sidecar_file_identity(info: os.stat_result) -> tuple[int, int]:
        if not stat.S_ISREG(info.st_mode) or not info.st_ino:
            raise _CSVRecordUncertain("metadata_file_identity_unavailable")
        return info.st_dev, info.st_ino

    def _close_sidecar_recovery_handle(
        self, recovery: _CSVSidecarRecovery | _CSVSidecarReceipt, handle: TextIO | BinaryIO,
    ) -> None:
        try:
            handle.close()
        except Exception as exc:
            if not handle.closed:
                recovery.unclosed_handle = handle
            raise _CSVRecordUncertain("metadata_close_unconfirmed") from exc

    def _write_owned_csv_sidecar(
        self, path: Path, recovery: _CSVSidecarRecovery, *, mode: Literal["w", "x", "r+"],
        previous: Optional[_CSVSidecarRecovery] = None,
    ) -> None:
        handle = path.open(mode, encoding="utf-8", newline="\n")
        try:
            opened = os.fstat(handle.fileno())
            if mode == "r+":
                # Open without truncation. Only the same owned staging bytes may
                # be replaced, and writes stay on this verified handle.
                if (previous is None or previous.unclosed_handle is not None
                        or previous.publication_handles or previous.retired_path is not None
                        or path != previous.staged_path or previous.csv_identity != recovery.csv_identity
                        or self._sidecar_file_stamp(opened) != previous.staged_stamp):
                    raise _CSVRecordUncertain("metadata_staging_owner_changed")
                raw = handle.read(previous.expected_bytes + 1).encode("utf-8")
                if (len(raw) != previous.expected_bytes or hashlib.sha256(raw).hexdigest() != previous.expected_sha256
                        or self._sidecar_file_stamp(os.fstat(handle.fileno())) != previous.staged_stamp):
                    raise _CSVRecordUncertain("metadata_staging_content_changed")
                raw = b""
                handle.seek(0)
            if path == recovery.staged_path:
                # A staging file is owned evidence, not yet published metadata.
                recovery.staged_stamp = self._sidecar_file_stamp(opened)
            else:
                recovery.created_identity = self._sidecar_file_identity(opened)
            if handle.write(recovery.content) != len(recovery.content):
                raise OSError("metadata_write_incomplete")
            if mode == "r+":
                handle.truncate()
            handle.flush()
            if path == recovery.staged_path:
                recovery.staged_stamp = self._sidecar_file_stamp(os.fstat(handle.fileno()))
        except Exception as exc:
            raise _CSVRecordUncertain("metadata_write_unconfirmed") from exc
        finally:
            self._close_sidecar_recovery_handle(recovery, handle)

    def _retry_csv_sidecar_if_due(self) -> None:
        with self._csv_sidecar_update_lock:
            self._retry_csv_sidecar_once()
            self._check_csv_sidecar_if_due()

    def _check_csv_sidecar_if_due(self) -> None:
        # This runs on the existing CSV owner, never on a status/API reader.
        with observed_csv_lock(self._runtime_lock, "runtime", "_check_csv_sidecar_if_due", 3049):
            if not self.running:
                return
            for key, receipt in list(self._csv_sidecar_receipts.items()):
                if (key not in self._csv_sidecar_pending
                        and self._csv_sidecar_generations.get(receipt.csv_path) != key[0]):
                    del self._csv_sidecar_receipts[key]
            due = [(key, item) for key, item in self._csv_sidecar_receipts.items()
                   if item.next_check_at <= time.monotonic()
                   and (key not in self._csv_sidecar_recovery or item.update_request is not None)
                   and not self._csv_sidecar_pending.get(key, {}).get("manual_recovery_required", False)]
            if not due:
                return
            key, receipt = min(due, key=lambda pair: pair[1].next_check_at)
        generation, path = key
        if receipt.update_request is not None:
            request = receipt.update_request
            if request.operation == "refresh":
                result = self.refresh_spot_observation_fact_manifest_for_csv(
                    receipt.csv_path, closeout_reason=request.reason)
            else:
                result = self._suppress_spot_observation_fact_manifest_for_csv(
                    receipt.csv_path, writes_drained=request.writes_drained, reason=request.reason)
            if result is None:
                with observed_csv_lock(self._runtime_lock, "runtime", "_check_csv_sidecar_if_due", 3073):
                    receipt.retry_delay = min(30.0, receipt.retry_delay * 2.0)
                    receipt.next_check_at = time.monotonic() + receipt.retry_delay
            # Publishing the requested update, not a successful read probe,
            # is what clears its pending state and replaces this receipt.
            return
        workspace = (9 if receipt.registration is not None else 1) * (receipt.expected_bytes + 1) + io.DEFAULT_BUFFER_SIZE
        reservation = self._reserve_csv_output(workspace)
        reserved = retained = False
        try:
            reservation.__enter__()
            reserved = True
            if receipt.registration is not None:
                self._verify_existing_csv_sidecar_registration(path, receipt)
            else:
                self._verify_csv_sidecar_recovery_file(path, receipt, receipt.created_identity)
        except Exception as exc:
            self._record_csv_sidecar_write_failure(receipt.csv_path, exc, generation=generation, recovering=True)
            with observed_csv_lock(self._runtime_lock, "runtime", "_check_csv_sidecar_if_due", 3091):
                state = self._csv_sidecar_pending[key]
                if isinstance(exc, (FileNotFoundError, _CSVRecordUncertain, json.JSONDecodeError, UnicodeError)):
                    state["manual_recovery_required"] = True
                if reserved and receipt.unclosed_handle is not None:
                    # Do not forget a live read handle or release its buffer's budget.
                    receipt.reservation = reservation
                    state["recovery_payload_bytes"] = workspace
                    retained = True
                receipt.retry_delay = min(30.0, receipt.retry_delay * 2.0)
                receipt.next_check_at = time.monotonic() + receipt.retry_delay
        else:
            self._complete_csv_sidecar_recovery(key)
            receipt.retry_delay = 1.0
            receipt.next_check_at = time.monotonic() + 1.0
        finally:
            if reserved and not retained:
                reservation.__exit__(None, None, None)

    def _retry_csv_sidecar_once(self) -> None:
        with observed_csv_lock(self._runtime_lock, "runtime", "_retry_csv_sidecar_once", 3111):
            if not self.running:
                return
            due = [(key, item) for key, item in self._csv_sidecar_recovery.items()
                   if item.next_retry_at <= time.monotonic()
                   and not (self._csv_sidecar_receipts.get(key) is not None
                            and self._csv_sidecar_receipts[key].update_request is not None)
                   and not self._csv_sidecar_pending[key]["manual_recovery_required"]]
            if not due:
                return
            key, recovery = min(due, key=lambda pair: pair[1].next_retry_at)
        generation, path = key
        try:
            if self._sidecar_file_identity(recovery.csv_path.lstat()) != recovery.csv_identity:
                raise _CSVRecordUncertain("metadata_csv_replaced")
            if recovery.created_identity is None and recovery.source_stamp is not None:
                if not self._publish_csv_sidecar_update(path, recovery):
                    raise _CSVRecordUncertain("metadata_closeout_generation_changed")
            elif recovery.created_identity is None:
                # Exclusive create never truncates another file or an uncertain
                # partial initial write. Such files need explicit reconciliation.
                self._write_owned_csv_sidecar(path, recovery, mode="x")
            self._verify_csv_sidecar_recovery_file(path, recovery, recovery.created_identity)
            if recovery.closeout_summary is not None:
                self._record_csv_metadata_commit(recovery.csv_path, path, recovery)
        except Exception as exc:
            self._record_csv_sidecar_write_failure(recovery.csv_path, exc, generation=generation, recovering=True)
            with observed_csv_lock(self._runtime_lock, "runtime", "_retry_csv_sidecar_once", 3138):
                if isinstance(exc, (FileExistsError, FileNotFoundError, _CSVRecordUncertain, json.JSONDecodeError)):
                    self._csv_sidecar_pending[key]["manual_recovery_required"] = True
                recovery.retry_delay = min(30.0, recovery.retry_delay * 2)
                recovery.next_retry_at = time.monotonic() + recovery.retry_delay
            return
        self._complete_csv_sidecar_recovery(key)

    def _verify_csv_sidecar_recovery_file(
        self, path: Path, recovery: _CSVSidecarRecovery | _CSVSidecarReceipt, identity: Optional[tuple[int, int]],
    ) -> None:
        if self._sidecar_file_identity(path.lstat()) != identity:
            raise _CSVRecordUncertain("metadata_replaced")
        read_handle = path.open("rb")
        raw = b""
        try:
            before = os.fstat(read_handle.fileno())
            if self._sidecar_file_identity(before) != identity:
                raise _CSVRecordUncertain("metadata_opened_file_replaced")
            raw = read_handle.read(recovery.expected_bytes + 1)
            after = os.fstat(read_handle.fileno())
            if (len(raw) != recovery.expected_bytes or hashlib.sha256(raw).hexdigest() != recovery.expected_sha256
                    or (before.st_size, before.st_mtime_ns) != (after.st_size, after.st_mtime_ns)):
                raise _CSVRecordUncertain("metadata_content_changed")
        finally:
            raw = b""
            self._close_sidecar_recovery_handle(recovery, read_handle)
        current = path.lstat()
        if (self._sidecar_file_identity(current) != identity
                or (current.st_size, current.st_mtime_ns) != (after.st_size, after.st_mtime_ns)
                or self._sidecar_file_identity(recovery.csv_path.lstat()) != recovery.csv_identity):
            raise _CSVRecordUncertain("metadata_identity_changed_after_close")

    def _build_row(self, data: FactoryData, timestamp: datetime) -> list:
        local_timestamp = self._to_local_timestamp(timestamp)
        date_s = local_timestamp.strftime("%Y-%m-%d")
        time_s = local_timestamp.strftime("%H:%M:%S.%f")[:-3]
        press_value = self._to_float(data.Press)
        row = [
            date_s,
            time_s,
            self._fmt(data.Spot),
            self._fmt(press_value),
            self._fmt(data.Billet_Length),
            self._fmt(data.Temp_F),
            self._fmt(data.Temp_B),
            self._fmt(data.Count),
            self._fmt(data.Speed),
            self._fmt(data.EndPos),
            self._fmt(data.Mold1),
            self._fmt(data.Mold2),
            self._fmt(data.Mold3),
            self._fmt(data.Mold4),
            self._fmt(data.Mold5),
            self._fmt(data.Mold6),
            self._fmt(data.Billet_Temp),
            self._fmt(data.At_Pre),
            self._fmt(data.At_Temp),
            self._escape_csv_text(data.Die_ID or ""),
            self._escape_csv_text(data.Billet_Cycle_ID or ""),
        ]
        return row

    def _derive_process_phase_decision(
        self,
        data: FactoryData,
        timestamp: datetime,
        sample_seq: int,
    ) -> ProcessPhaseDecision:
        if not plc_source_is_usable(data.plc_source_usable, data.plc_source_age_ms,
                                     data.plc_source_freshness_threshold_ms, data.plc_source_error,
                                     count=data.Count, speed=data.Speed, press=data.Press,
                                     source_completed_monotonic=data.plc_source_completed_monotonic,
                                     sample_monotonic=data.plc_sample_monotonic,
                                     source_clock_domain=data.plc_clock_domain_id):
            # Freeze lifecycle/context; never confirm or open a candidate from stale PLC.
            # Clear dwell evidence so outage duration is not counted as observed hold.
            state = self._process_phase_runtime_state
            state.count_value = None
            state.count_first_observed_at = None
            state.count_recent_production_motion = False
            return ProcessPhaseDecision(process_phase_candidate="unknown")
        phase_input = self._process_phase_input_for_row(data, timestamp)
        if data.process_phase_candidate and not (
            data.Count is not None and 0 <= data.Count <= 2
            and data.process_phase_candidate in {"production_stable", "production_stabilizing"}
        ):
            process_phase_candidate = self._normalize_external_process_phase_candidate(
                data.process_phase_candidate,
            )
            decision = ProcessPhaseDecision(
                process_phase_candidate=process_phase_candidate,
                process_phase_rule_version=data.process_phase_rule_version or PROCESS_PHASE_RULE_VERSION,
                phase_confirmation_state=data.phase_confirmation_state or "realtime_candidate",
            )
        else:
            decision = derive_process_phase_candidate(phase_input)
        decision = self._assign_process_phase_ids(decision, sample_seq)
        self._commit_process_phase_operator_context(data, decision)
        return decision

    @staticmethod
    def _normalize_external_process_phase_candidate(process_phase_candidate: str) -> str:
        return _EXTERNALLY_SUPPLIED_WEAK_PHASES.get(process_phase_candidate, process_phase_candidate)

    def _process_phase_input_for_row(self, data: FactoryData, timestamp: datetime) -> ProcessPhaseInput:
        state = self._process_phase_runtime_state
        previous_product_no = state.committed_product_no
        previous_mold_no = state.committed_mold_no
        production_motion = self._has_process_phase_production_motion(data)
        count_held_sec, recent_production_motion = self._observe_process_phase_count(
            data,
            timestamp,
            production_motion,
        )
        return ProcessPhaseInput(
            plc_source_age_ms=data.plc_source_age_ms,
            plc_source_freshness_threshold_ms=data.plc_source_freshness_threshold_ms,
            plc_source_error=data.plc_source_error,
            plc_source_usable=data.plc_source_usable,
            plc_source_completed_monotonic=data.plc_source_completed_monotonic,
            plc_sample_monotonic=data.plc_sample_monotonic,
            plc_clock_domain_id=data.plc_clock_domain_id,
            speed=data.Speed,
            press=data.Press,
            count=data.Count,
            extruder_process_state_online=data.extruder_process_state_online,
            product_no=data.Product_No_operator,
            mold_no=data.Mold_No_operator,
            previous_product_no=previous_product_no,
            previous_mold_no=previous_mold_no,
            count_held_sec=count_held_sec,
            recent_production_motion=recent_production_motion,
        )

    def _observe_process_phase_count(
        self,
        data: FactoryData,
        timestamp: datetime,
        production_motion: bool,
    ) -> tuple[Optional[float], bool]:
        state = self._process_phase_runtime_state
        count = self._optional_int(data.Count)
        if count is None:
            state.count_value = None
            state.count_first_observed_at = None
            state.count_recent_production_motion = False
            return None, production_motion

        if state.count_value != count:
            state.count_value = count
            state.count_first_observed_at = timestamp
            state.count_recent_production_motion = production_motion
        else:
            if state.count_first_observed_at is None:
                state.count_first_observed_at = timestamp
            if production_motion:
                state.count_recent_production_motion = True

        return (
            self._elapsed_seconds(state.count_first_observed_at, timestamp),
            state.count_recent_production_motion,
        )

    def _commit_process_phase_operator_context(
        self,
        data: FactoryData,
        decision: ProcessPhaseDecision,
    ) -> None:
        if (
            decision.process_phase_candidate != "production_stable"
            and not self._has_process_phase_production_motion(data)
        ):
            return
        if data.operator_metadata_valid is False:
            return
        product_no = self._normalized_operator_text(data.Product_No_operator)
        mold_no = self._normalized_operator_text(data.Mold_No_operator)
        if not product_no or not mold_no:
            return
        self._process_phase_runtime_state.committed_product_no = product_no
        self._process_phase_runtime_state.committed_mold_no = mold_no

    def _assign_process_phase_ids(
        self,
        decision: ProcessPhaseDecision,
        sample_seq: int,
    ) -> ProcessPhaseDecision:
        phase = decision.process_phase_candidate or "unknown"
        process_segment_id = ""
        changeover_candidate_id = ""
        close_changeover_after_row = False
        state = self._process_phase_runtime_state

        if phase == "production_stabilizing" and state.active_changeover_candidate_id:
            changeover_candidate_id = state.active_changeover_candidate_id
            close_changeover_after_row = True
        elif phase == "production_stable" and state.active_changeover_candidate_id:
            if state.active_changeover_terminal_eligible:
                phase = "production_stabilizing"
                changeover_candidate_id = state.active_changeover_candidate_id
                close_changeover_after_row = True
            else:
                self._clear_active_changeover_candidate()
                process_segment_id = self._process_segment_id_for_phase(phase, sample_seq)
        elif phase in _CHANGEOVER_LIFECYCLE_PHASES:
            self._clear_active_process_segment()
            changeover_candidate_id = self._changeover_candidate_id_for_row(sample_seq)
            if phase in _CHANGEOVER_TERMINAL_EVIDENCE_PHASES:
                state.active_changeover_terminal_eligible = True
        else:
            process_segment_id = self._process_segment_id_for_phase(phase, sample_seq)

        assigned = ProcessPhaseDecision(
            process_phase_candidate=phase,
            process_phase_rule_version=decision.process_phase_rule_version,
            phase_confirmation_state=decision.phase_confirmation_state,
            process_segment_id=process_segment_id,
            changeover_candidate_id=changeover_candidate_id,
        )
        if close_changeover_after_row:
            self._clear_active_changeover_candidate()
        return assigned

    def _changeover_candidate_id_for_row(self, sample_seq: int) -> str:
        state = self._process_phase_runtime_state
        if not state.active_changeover_candidate_id:
            state.active_changeover_start_sample_seq = sample_seq
            state.active_changeover_terminal_eligible = False
            state.active_changeover_candidate_id = self._row_scoped_id(
                "chg",
                str(self.logger_service_instance_id),
                str(sample_seq),
            )
        return state.active_changeover_candidate_id

    def _clear_active_process_segment(self) -> None:
        state = self._process_phase_runtime_state
        state.process_segment_id = None
        state.process_segment_phase = None
        state.process_segment_start_sample_seq = None

    def _clear_active_changeover_candidate(self) -> None:
        state = self._process_phase_runtime_state
        state.active_changeover_candidate_id = None
        state.active_changeover_start_sample_seq = None
        state.active_changeover_terminal_eligible = False

    def _process_segment_id_for_phase(self, phase: str, sample_seq: int) -> str:
        segment_phase = phase if phase in _PROCESS_SEGMENT_PHASES else "unknown"
        state = self._process_phase_runtime_state
        if state.process_segment_id and state.process_segment_phase == segment_phase:
            return state.process_segment_id
        state.process_segment_phase = segment_phase
        state.process_segment_start_sample_seq = sample_seq
        state.process_segment_id = self._row_scoped_id(
            "seg",
            str(self.logger_service_instance_id),
            segment_phase,
            str(sample_seq),
        )
        return state.process_segment_id

    def _row_scoped_id(self, prefix: str, *parts: str) -> str:
        return prefix + "_" + hashlib.sha256("|".join(parts).encode("utf-8")).hexdigest()[:16]

    def _has_process_phase_production_motion(self, data: FactoryData) -> bool:
        online_state = (data.extruder_process_state_online or "").strip()
        speed = self._optional_float(data.Speed)
        return online_state == "extruding" or (
            speed is not None and speed > constants.CYCLE_SPEED_THRESHOLD
        )

    def _elapsed_seconds(self, start: Optional[datetime], end: datetime) -> Optional[float]:
        if start is None:
            return None
        try:
            return max(0.0, (end - start).total_seconds())
        except TypeError:
            start_naive = start.replace(tzinfo=None)
            end_naive = end.replace(tzinfo=None)
            return max(0.0, (end_naive - start_naive).total_seconds())

    def _normalized_operator_text(self, value: Optional[str]) -> str:
        return str(value or "").strip()

    def _optional_float(self, value: Optional[float]) -> Optional[float]:
        if value is None or isinstance(value, bool):
            return None
        try:
            return float(value)
        except (TypeError, ValueError):
            return None

    def _optional_int(self, value: Optional[int]) -> Optional[int]:
        if value is None or isinstance(value, bool):
            return None
        try:
            return int(value)
        except (TypeError, ValueError):
            return None

    def _optional_alarmstatus(self, value: Optional[str]) -> Optional[int]:
        if value is None or isinstance(value, bool):
            return None
        try:
            return int(str(value).strip(), 0)
        except (TypeError, ValueError):
            return None

    def _optional_bool(self, value: Optional[bool], default: bool) -> bool:
        if isinstance(value, bool):
            return value
        if value is None:
            return default
        return str(value).strip().lower() in {"1", "true", "yes", "y", "on", "enabled"}

    def _spot_row_freshness_threshold_ms(self) -> Optional[float]:
        interval = finite_number(getattr(config, "SPOT_REFRESH_INTERVAL", 3.0))
        return interval * 3000.0 if interval is not None and interval > 0 else None

    def _timestamp_age_ms_at_row(self, row_timestamp: datetime, source_timestamp: Optional[str]) -> Optional[float]:
        source_dt = self._parse_utc_timestamp_text(source_timestamp)
        if source_dt is None:
            return None
        row_dt = row_timestamp
        if row_dt.tzinfo is None:
            row_dt = row_dt.replace(tzinfo=timezone.utc)
        age_ms = (row_dt.astimezone(timezone.utc) - source_dt.astimezone(timezone.utc)).total_seconds() * 1000.0
        return age_ms

    def _monotonic_age_ms_at_row(
        self,
        *,
        row_created_monotonic: Optional[float],
        source_completed_monotonic: Optional[float],
    ) -> Optional[float]:
        if row_created_monotonic is None or source_completed_monotonic is None:
            return None
        if isinstance(row_created_monotonic, bool) or isinstance(source_completed_monotonic, bool):
            return None
        try:
            row_clock = float(row_created_monotonic)
            source_clock = float(source_completed_monotonic)
        except (TypeError, ValueError):
            return None
        if not math.isfinite(row_clock) or not math.isfinite(source_clock) or source_clock <= 0:
            return None
        return (row_clock - source_clock) * 1000.0

    def _parse_utc_timestamp_text(self, value: Optional[str]) -> Optional[datetime]:
        if not value:
            return None
        text = str(value).strip()
        if not text:
            return None
        try:
            if text.endswith("Z"):
                text = f"{text[:-1]}+00:00"
            parsed = datetime.fromisoformat(text)
        except ValueError:
            return None
        if parsed.tzinfo is None:
            parsed = parsed.replace(tzinfo=timezone.utc)
        return parsed

    def _effective_age_ms_at_row(
        self,
        *,
        row_timestamp: datetime,
        row_created_monotonic: Optional[float],
        explicit_age_ms: Optional[float],
        source_completed_monotonic: Optional[float],
        source_timestamp: Optional[str],
        fallback_age_ms: Optional[float],
        row_freshness_threshold_ms: Optional[float] = None,
    ) -> Optional[float]:
        monotonic_age = self._monotonic_age_ms_at_row(
            row_created_monotonic=row_created_monotonic,
            source_completed_monotonic=source_completed_monotonic,
        )
        # row_timestamp is the decision/ingest time, never sampled_at. A threshold
        # cannot choose a clock domain. Snapshot ages cannot measure queue residence.
        if source_completed_monotonic is not None:
            return monotonic_age
        return self._timestamp_age_ms_at_row(row_timestamp, source_timestamp)

    def _effective_value_age_ms_at_row(
        self,
        *,
        row_timestamp: datetime,
        row_created_monotonic: Optional[float],
        source_completed_monotonic: Optional[float],
        source_timestamp: Optional[str],
    ) -> tuple[Optional[float], str]:
        if source_completed_monotonic is not None:
            return monotonic_age_ms(row_created_monotonic, source_completed_monotonic)

        timestamp_age = self._timestamp_age_ms_at_row(row_timestamp, source_timestamp)
        if timestamp_age is None:
            return None, "unknown"
        if not math.isfinite(timestamp_age) or timestamp_age < 0:
            return None, "clock_anomaly"
        return timestamp_age, "ok"

    def _derive_temperature_operational_decision(
        self,
        data: FactoryData,
        process_phase_candidate: str,
        row_timestamp: datetime,
        row_created_monotonic: Optional[float],
        temperature_hardening_enabled: bool,
    ):
        row_freshness_threshold_ms = self._spot_row_freshness_threshold_ms()
        same_clock = data.spot_clock_domain_id == clock_domain_id()
        foreign_clock = bool(data.spot_clock_domain_id and not same_clock)
        if foreign_clock or (same_clock and data.spot_last_valid_value_monotonic is None):
            effective_value_age_ms, value_age_clock_status = None, "unknown"
        else:
            effective_value_age_ms, value_age_clock_status = self._effective_value_age_ms_at_row(
                row_timestamp=row_timestamp,
                row_created_monotonic=row_created_monotonic,
                source_completed_monotonic=data.spot_last_valid_value_monotonic if same_clock else None,
                source_timestamp=data.spot_last_valid_value_at,
            )
        return derive_temperature_operational_fields(
            TemperatureOperationalInput(
                poll_status=data.spot_poll_status or "not_attempted",
                raw_validity=data.spot_raw_validity or "not_received",
                source_freshness=data.spot_source_freshness or "unknown",
                cache_fallback_allowed=bool(data.cache_fallback_allowed),
                has_ttl_valid_cache=(
                    data.spot_cache_status in {"fresh", "reused", "available_not_used"}
                    and not cache_rejection_reason(
                        effective_value_age_ms, value_age_clock_status,
                        (data.spot_cache_expiry_threshold_sec
                         if data.spot_cache_expiry_threshold_sec is not None
                         else SPOT_CACHE_EXPIRY_THRESHOLD_SEC) * 1000.0,
                    )
                ),
                has_previous_valid_value=bool(data.spot_last_valid_value_at),
                first_poll_completed=bool(data.spot_poll_status and data.spot_poll_status != "not_attempted"),
                temperature_value_origin=data.temperature_value_origin or "none",
                spot_device_status_code=data.spot_device_status_code,
                spot_error_code=data.spot_error_code,
                # Recompute row freshness at CSV write time. Snapshot-provided
                # row age can be stale by the time this row is emitted.
                spot_effective_age_ms_at_row=None if (
                    foreign_clock or (same_clock and data.spot_last_poll_completed_monotonic is None)
                ) else self._effective_age_ms_at_row(
                    row_timestamp=row_timestamp,
                    row_created_monotonic=row_created_monotonic,
                    explicit_age_ms=None,
                    source_completed_monotonic=data.spot_last_poll_completed_monotonic if same_clock else None,
                    source_timestamp=data.spot_last_poll_completed_at,
                    fallback_age_ms=data.spot_snapshot_age_ms,
                    row_freshness_threshold_ms=row_freshness_threshold_ms,
                ),
                spot_effective_value_age_ms_at_row=effective_value_age_ms,
                spot_value_age_clock_status=value_age_clock_status,
                spot_cache_ttl_ms=(data.spot_cache_expiry_threshold_sec
                    if data.spot_cache_expiry_threshold_sec is not None
                    else SPOT_CACHE_EXPIRY_THRESHOLD_SEC) * 1000.0,
                spot_row_freshness_threshold_ms=row_freshness_threshold_ms,
                process_phase_candidate=process_phase_candidate,
                evidence_codes=parse_spot_diagnostic_evidence_codes(data.spot_diagnostic_evidence_codes),
                alarmstatus=self._optional_alarmstatus(data.alarmstatus),
                signalpc=self._optional_float(data.signalpc),
                low_signal_alarm_enabled=self._optional_bool(
                    data.low_signal_alarm_enabled,
                    bool(getattr(config, "SPOT_LOW_SIGNAL_ALARM_ENABLED", False)),
                ),
                low_signal_threshold_pc=self._optional_float(data.low_signal_threshold_pc)
                if data.low_signal_threshold_pc is not None
                else self._optional_float(getattr(config, "SPOT_LOW_SIGNAL_THRESHOLD_PC", None)),
                low_signal_comparator=str(
                    data.low_signal_comparator
                    if data.low_signal_comparator is not None
                    else getattr(config, "SPOT_LOW_SIGNAL_COMPARATOR", "")
                ),
                low_signal_comparator_verified=self._optional_bool(
                    data.low_signal_comparator_verified,
                    False,
                ),
                diagnostics_current_poll_seq=self._optional_int(data.spot_poll_seq),
                diagnostics_current_service_instance_id=data.spot_service_instance_id,
                diagnostics_snapshot_id=data.diagnostics_snapshot_id,
                diagnostics_source_poll_seq=self._optional_int(data.diagnostics_source_poll_seq),
                diagnostics_capture_status=data.diagnostics_capture_status or "missing",
                diagnostics_collection_mode=data.diagnostics_collection_mode or "async_fact_only",
                diagnostics_binding_status=data.diagnostics_binding_status or "missing",
                diagnostics_age_ms=self._optional_float(data.diagnostics_age_ms),
                diagnostics_max_age_ms=configured_diagnostics_max_age_ms(
                    getattr(config, "SPOT_REFRESH_INTERVAL", 1.0)
                ),
                diagnostics_missing_fields=parse_diagnostics_missing_fields(data.diagnostics_missing_fields),
                diagnostics_field_status=parse_diagnostics_field_status(data.diagnostics_field_status),
                peak_picker_enabled=self._optional_bool(
                    data.peak_picker_enabled,
                    bool(getattr(config, "SPOT_PEAK_PICKER_ENABLED", False)),
                ),
                peak_picker_off_mode=data.peak_picker_off_mode,
            )
        )

    def _spot_observation_key_for_data(self, data: FactoryData) -> str:
        built_key = build_spot_observation_key(
            {
                "spot_service_instance_id": data.spot_service_instance_id,
                "spot_poll_seq": data.spot_poll_seq,
                "spot_last_poll_completed_at": data.spot_last_poll_completed_at,
                "spot_poll_status": data.spot_poll_status,
                "temperature_output_status": data.temperature_output_status,
                "temperature_status_shadow": data.temperature_status_shadow,
            }
        )
        if not built_key:
            return ""
        return built_key

    def _spot_image_link_for_row(self, data: FactoryData, spot_observation_key: str) -> dict[str, str]:
        explicit = {
            "spot_image_capture_id_nearest": self._escape_csv_text(data.spot_image_capture_id_nearest or ""),
            "spot_image_path_nearest": self._escape_csv_text(data.spot_image_path_nearest or ""),
            "spot_image_link_status_nearest": self._escape_csv_text(data.spot_image_link_status_nearest or ""),
            "spot_image_link_age_ms_nearest": self._fmt(data.spot_image_link_age_ms_nearest),
        }
        if any(explicit.values()):
            return explicit
        if not spot_observation_key:
            return {
                "spot_image_capture_id_nearest": "",
                "spot_image_path_nearest": "",
                "spot_image_link_status_nearest": "",
                "spot_image_link_age_ms_nearest": "",
            }
        try:
            from backend.FacilityData.drivers import spot_api

            fact = spot_api.get_latest_spot_image_capture_fact()
        except Exception:
            fact = {}
        if fact.get("spot_image_linked_observation_key") != spot_observation_key:
            return {
                "spot_image_capture_id_nearest": "",
                "spot_image_path_nearest": "",
                "spot_image_link_status_nearest": "",
                "spot_image_link_age_ms_nearest": "",
            }
        return {
            "spot_image_capture_id_nearest": self._escape_csv_text(fact.get("spot_image_capture_id", "")),
            "spot_image_path_nearest": self._escape_csv_text(fact.get("spot_image_path", "")),
            "spot_image_link_status_nearest": self._escape_csv_text(fact.get("spot_image_link_status", "")),
            "spot_image_link_age_ms_nearest": self._escape_csv_text(fact.get("spot_image_link_age_ms", "")),
        }

    def _record_v2_4_operational_counters(
        self,
        *,
        operational_decision: TemperatureOperationalDecision,
        process_phase_decision: ProcessPhaseDecision,
        data: FactoryData,
        sample_seq: int,
        spot_observation_key: str,
    ) -> None:
        output_status = str(operational_decision.temperature_output_status or "unknown")
        unavailable_reason = str(operational_decision.temperature_unavailable_reason or "").strip()
        device_status = str(data.spot_device_status_code or "").strip()
        process_phase = str(process_phase_decision.process_phase_candidate or "unknown")
        row_freshness = str(operational_decision.spot_effective_freshness_at_row or "unknown")
        fact_link_expected = bool(getattr(config, "SPOT_OBSERVATION_FACT_ENABLED", False)) and bool(
            build_spot_observation_key(
                {
                    "spot_service_instance_id": data.spot_service_instance_id or "__missing_service_id__",
                    "spot_poll_seq": data.spot_poll_seq,
                    "spot_last_poll_completed_at": data.spot_last_poll_completed_at,
                    "spot_poll_status": data.spot_poll_status,
                    "temperature_output_status": data.temperature_output_status,
                    "temperature_status_shadow": data.temperature_status_shadow,
                }
            )
        )
        updated_at = datetime.now(timezone.utc).isoformat().replace("+00:00", "Z")

        with self._v2_4_operational_lock:
            self._v2_4_operational_rows_total += 1
            self._v2_4_temperature_output_status_counts[output_status] += 1
            if unavailable_reason:
                self._v2_4_temperature_unavailable_reason_counts[unavailable_reason] += 1
            if device_status:
                self._v2_4_sentinel_device_status_counts[device_status] += 1
            self._v2_4_process_phase_candidate_counts[process_phase] += 1
            if output_status == "stale" or row_freshness == "stale":
                self._v2_4_stale_threshold_breach_count += 1
            if fact_link_expected and not spot_observation_key:
                self._v2_4_observation_fact_link_failure_count += 1
            if operational_decision.cached_fallback_accepted:
                self._v2_4_cached_fallback_accepted_count += 1
            if operational_decision.cached_fallback_rejected_reason:
                self._v2_4_cached_fallback_rejected_count += 1
                self._v2_4_cached_fallback_rejected_reason_counts[
                    operational_decision.cached_fallback_rejected_reason
                ] += 1
            if operational_decision.origin_decision_mismatch:
                self._v2_4_origin_decision_mismatch_count += 1
            if "signalpc_present_comparator_unverified" in parse_spot_diagnostic_evidence_codes(
                operational_decision.temperature_cause_evidence_codes
            ):
                self._v2_4_comparator_unverified_count += 1
            capture_status = str(data.diagnostics_capture_status or "missing")
            if capture_status not in DIAGNOSTICS_CAPTURE_STATUSES:
                capture_status = "error"
            binding_status = str(data.diagnostics_binding_status or "missing")
            if binding_status not in DIAGNOSTICS_BINDING_STATUSES:
                binding_status = "unbound"
            self._v2_4_diagnostics_capture_status_counts[capture_status] += 1
            self._v2_4_diagnostics_binding_status_counts[binding_status] += 1
            if operational_decision.diagnostics_cause_suppressed:
                self._v2_4_diagnostics_cause_suppressed_count += 1
                suppression_reason = operational_decision.diagnostics_cause_suppressed_reason
                if suppression_reason in DIAGNOSTICS_SUPPRESSION_REASONS:
                    self._v2_4_diagnostics_cause_suppressed_reason_counts[suppression_reason] += 1
            if operational_decision.unsupported_evidence_suppressed:
                self._v2_4_unsupported_evidence_suppressed_count += 1
            if operational_decision.spot_value_age_clock_status == "clock_anomaly":
                self._v2_4_value_age_clock_anomaly_count += 1
            self._v2_4_last_sample_seq = sample_seq
            self._v2_4_last_updated_at = updated_at

    def get_v2_4_operational_summary(self, settings: CSVWriteConfig | None = None) -> dict[str, Any]:
        settings = settings if settings is not None else self.get_csv_status_config()
        operational_fields_enabled = settings.v2_contract.operational_fields_enabled
        temperature_hardening_enabled = settings.v2_contract.temperature_hardening_enabled
        with detail_lock("csv_operational_state_lock", self._v2_4_operational_lock):
            return {
                "enabled": bool(settings.v2_enabled and operational_fields_enabled),
                "schema_version": (
                    CSV_SCHEMA_VERSION_V2_5
                    if temperature_hardening_enabled
                    else CSV_SCHEMA_VERSION_V2_4
                ),
                "logger_service_instance_id": self.logger_service_instance_id,
                "logger_service_started_at": self.logger_service_started_at,
                "current_v2_csv_file_name": (
                    self._current_v2_csv_path.name
                    if self._current_v2_csv_path is not None
                    else None
                ),
                "temperature_hardening_enabled": temperature_hardening_enabled,
                "rows_total": self._v2_4_operational_rows_total,
                "rows_by_temperature_output_status": dict(self._v2_4_temperature_output_status_counts),
                "rows_by_temperature_unavailable_reason": dict(
                    self._v2_4_temperature_unavailable_reason_counts
                ),
                "sentinel_counts_by_spot_device_status_code": dict(
                    self._v2_4_sentinel_device_status_counts
                ),
                "stale_threshold_breach_count": self._v2_4_stale_threshold_breach_count,
                "observation_fact_link_failure_count": self._v2_4_observation_fact_link_failure_count,
                "cached_fallback_accepted_count": self._v2_4_cached_fallback_accepted_count,
                "cached_fallback_rejected_count": self._v2_4_cached_fallback_rejected_count,
                "cached_fallback_rejected_reason_counts": dict(
                    self._v2_4_cached_fallback_rejected_reason_counts
                ),
                "origin_decision_mismatch_count": self._v2_4_origin_decision_mismatch_count,
                "comparator_unverified_count": self._v2_4_comparator_unverified_count,
                "diagnostics_capture_status_counts": dict(
                    self._v2_4_diagnostics_capture_status_counts
                ),
                "diagnostics_binding_status_counts": dict(
                    self._v2_4_diagnostics_binding_status_counts
                ),
                "diagnostics_cause_suppressed_count": self._v2_4_diagnostics_cause_suppressed_count,
                "diagnostics_cause_suppressed_reason_counts": dict(
                    self._v2_4_diagnostics_cause_suppressed_reason_counts
                ),
                "unsupported_evidence_suppressed_count": (
                    self._v2_4_unsupported_evidence_suppressed_count
                ),
                "value_age_clock_anomaly_count": self._v2_4_value_age_clock_anomaly_count,
                "process_phase_candidate_counts": dict(self._v2_4_process_phase_candidate_counts),
                "last_sample_seq": self._v2_4_last_sample_seq,
                "last_updated_at": self._v2_4_last_updated_at,
            }

    def _build_v2_row(
        self,
        data: FactoryData,
        timestamp: datetime,
        ingest_timestamp: datetime,
        sample_seq: int,
        v1_row: list,
    ) -> list:
        row_build_started = time.perf_counter()
        duration_ms, duration_status = spot_poll_duration_output(data.spot_poll_duration_ms, data.spot_poll_duration_status)
        local_timestamp = self._to_local_timestamp(timestamp)
        utc_timestamp = local_timestamp.astimezone(timezone.utc)
        contract = self._get_active_v2_contract()
        mainpress_quality, mainpress_reason = self._quality_for_mainpress(data)
        temperature_quality, temperature_reason = self._quality_for_temperature(data)
        speed_quality, speed_reason = self._quality_for_speed(data)
        billet_quality, billet_reason = self._quality_for_billet_length(data)
        cycle_state = self._cycle_state(data)
        cycle_confidence = self._cycle_confidence(data, cycle_state)
        spot_temperature_raw, spot_temperature_raw_truncated = self._bounded_csv_text(
            data.spot_temperature_raw,
            SPOT_TEMPERATURE_RAW_MAX_LENGTH,
        )
        process_phase_decision = self._derive_process_phase_decision(data, timestamp, sample_seq)
        row_created_monotonic = time.monotonic()
        operational_decision = self._derive_temperature_operational_decision(
            data,
            process_phase_decision.process_phase_candidate,
            ingest_timestamp,
            row_created_monotonic,
            contract.temperature_hardening_enabled,
        )
        if contract.temperature_hardening_enabled:
            temperature_quality, temperature_reason = self._quality_for_temperature_operational_status(
                operational_decision.temperature_output_status
            )
        v1_values = list(v1_row)
        temperature_value_origin = data.temperature_value_origin or ""
        if contract.operational_fields_enabled:
            temperature_value_origin = operational_decision.temperature_value_origin
            if operational_decision.temperature_output_status != "valid":
                v1_values[V1_CSV_COLUMNS.index("Temperature")] = ""
        base_row = [
            contract.schema_version,
            sample_seq,
            local_timestamp.isoformat(),
            utc_timestamp.isoformat().replace("+00:00", "Z"),
            ingest_timestamp.isoformat(),
            self._epoch_to_iso(data.captured_at_extruder),
            self._epoch_to_iso(data.captured_at_ls),
            self._epoch_to_iso(data.captured_at_spot),
            self._escape_csv_text(data.Product_No_operator or ""),
            self._escape_csv_text(data.Mold_No_operator or ""),
            self._fmt_bool(bool(data.operator_metadata_valid)),
            self._escape_csv_text(self._join_csv_text(data.operator_metadata_missing_fields or [])),
            self._escape_csv_text(data.operator_metadata_updated_at or ""),
            *v1_values,
            self._fmt(data.MainRamPosition_D0010),
            self._fmt(data.ContainerPosition_D0012),
            mainpress_quality,
            mainpress_reason,
            "bar",
            temperature_quality,
            temperature_reason,
            "degC",
            speed_quality,
            speed_reason,
            "mm/s",
            billet_quality,
            billet_reason,
            "mm",
            self._fmt_bool(data.Die_ID_derived if data.Die_ID_derived is not None else bool(data.Die_ID)),
            self._fmt_bool(
                data.Billet_Cycle_ID_derived
                if data.Billet_Cycle_ID_derived is not None
                else bool(data.Billet_Cycle_ID)
            ),
            self._escape_csv_text(data.derivation_version or DERIVATION_VERSION),
            self._fmt(cycle_confidence),
            cycle_state,
            self._escape_csv_text(self.logger_service_instance_id),
            self._escape_csv_text(self.logger_service_started_at),
            self._escape_csv_text(data.extruder_process_state_online or "unknown"),
            self._escape_csv_text(data.process_state_online_rule_version or PROCESS_STATE_ONLINE_RULE_VERSION),
            self._escape_csv_text(data.spot_target_state_observed_shadow or ""),
            self._escape_csv_text(data.spot_target_state_observed_source or ""),
            self._escape_csv_text(data.label_validation_state or "shadow"),
            self._escape_csv_text(data.temperature_status_shadow or ""),
            self._escape_csv_text(data.temperature_status_rule_version or TEMPERATURE_STATUS_RULE_VERSION),
            self._escape_csv_text(data.spot_poll_status or ""),
            self._escape_csv_text(data.spot_raw_validity or ""),
            self._escape_csv_text(data.spot_cache_status or ""),
            self._escape_csv_text(data.spot_source_freshness or ""),
            self._escape_csv_text(temperature_value_origin),
            self._fmt_optional_bool(data.cache_fallback_allowed, default=False),
            self._escape_csv_text(data.spot_service_instance_id or ""),
            self._escape_csv_text(data.spot_service_started_at or ""),
            self._fmt_int(data.spot_poll_seq),
            self._fmt_int(data.spot_observation_seq),
            self._fmt(data.spot_temperature_observed_c),
            spot_temperature_raw,
            self._fmt_bool(bool(data.spot_temperature_raw_truncated or spot_temperature_raw_truncated)),
            self._escape_csv_text(data.spot_raw_payload_hash or ""),
            self._escape_csv_text(data.spot_raw_payload_encoding or ""),
            self._fmt_int(data.spot_http_status_code),
            self._escape_csv_text(data.spot_device_status_code or ""),
            self._escape_csv_text(data.spot_error_code or ""),
            self._fmt(duration_ms),
            duration_status,
            self._fmt_int(data.spot_response_content_length),
            self._escape_csv_text(data.spot_last_poll_started_at or ""),
            self._escape_csv_text(data.spot_last_poll_completed_at or ""),
            self._escape_csv_text(data.spot_last_response_at or ""),
            self._escape_csv_text(data.spot_last_valid_value_at or ""),
            self._fmt(data.spot_snapshot_age_ms),
            self._fmt(data.spot_value_age_ms),
        ]
        if not contract.operational_fields_enabled:
            return base_row
        spot_observation_key = self._spot_observation_key_for_data(data)
        spot_image_link = self._spot_image_link_for_row(data, spot_observation_key)
        self._record_v2_4_operational_counters(
            operational_decision=operational_decision,
            process_phase_decision=process_phase_decision,
            data=data,
            sample_seq=sample_seq,
            spot_observation_key=spot_observation_key,
        )
        operational_row = [
            *base_row,
            self._escape_csv_text(operational_decision.temperature_output_status),
            self._escape_csv_text(operational_decision.temperature_unavailable_reason),
            self._escape_csv_text(operational_decision.temperature_expectedness_candidate),
            self._escape_csv_text(operational_decision.temperature_under_range_cause_candidate),
            self._fmt(operational_decision.temperature_cause_confidence),
            self._escape_csv_text(operational_decision.temperature_cause_evidence_codes),
            self._fmt(operational_decision.spot_effective_age_ms_at_row),
            self._escape_csv_text(operational_decision.spot_effective_freshness_at_row),
            self._fmt(operational_decision.spot_effective_value_age_ms_at_row),
            self._escape_csv_text(operational_decision.spot_row_age_clock_status),
            self._escape_csv_text(process_phase_decision.process_phase_candidate),
            self._escape_csv_text(process_phase_decision.process_phase_rule_version),
            self._escape_csv_text(process_phase_decision.phase_confirmation_state),
            self._escape_csv_text(process_phase_decision.process_segment_id),
            self._escape_csv_text(process_phase_decision.changeover_candidate_id),
            self._escape_csv_text(spot_observation_key),
            spot_image_link["spot_image_capture_id_nearest"],
            spot_image_link["spot_image_path_nearest"],
            spot_image_link["spot_image_link_status_nearest"],
            spot_image_link["spot_image_link_age_ms_nearest"],
        ]
        if contract.temperature_hardening_enabled:
            operational_row.append(
                self._escape_csv_text(operational_decision.spot_value_age_clock_status)
            )
        self._last_row_build_duration_ms = (time.perf_counter() - row_build_started) * 1000.0
        return operational_row

    def _parse_timestamp(self, data: FactoryData) -> datetime:
        timestamp_text = data.Time or ""
        try:
            if timestamp_text:
                return datetime.fromisoformat(timestamp_text)
            self.logger.warning(
                "CSV timestamp missing. Falling back to current time.",
                extra={"csv_time_value": timestamp_text},
            )
        except Exception as exc:
            self.logger.warning(
                "CSV timestamp invalid. Falling back to current time.",
                extra={"csv_time_value": timestamp_text, "csv_time_error": str(exc)},
            )
        return datetime.now()

    def _fmt(self, value: Optional[float]) -> str:
        if value is None:
            return ""
        try:
            if isinstance(value, (int, float)):
                if not isinstance(value, bool):
                    return str(value)
        except Exception:
            return ""
        return ""

    def _fmt_bool(self, value: bool) -> str:
        return "true" if value else "false"

    def _fmt_optional_bool(self, value: Optional[bool], *, default: Optional[bool] = None) -> str:
        if value is None:
            if default is None:
                return ""
            return self._fmt_bool(default)
        return self._fmt_bool(bool(value))

    def _fmt_int(self, value: Optional[int]) -> str:
        if value is None or isinstance(value, bool):
            return ""
        try:
            return str(int(value))
        except Exception:
            return ""

    def _bounded_csv_text(self, value: Optional[str], max_length: int) -> tuple[str, bool]:
        if value is None:
            return "", False
        text = str(value)
        if max_length >= 0:
            # Each normalized character consumes at most two source characters
            # (CRLF). One extra character proves truncation without copying the
            # complete raw response. Keep legacy negative-slice semantics.
            text = text[:2 * (max_length + 1)]
        text = text.replace("\r\n", "\n").replace("\r", "\n")
        truncated = len(text) > max_length
        if truncated:
            text = text[:max_length]
        return self._escape_csv_text(text), truncated

    def _make_csv_row_text(self, required: int, build: Callable[[], str]) -> str:
        sequence = getattr(self._writer_context, "decoded_sequence", None)
        if sequence is None:
            return build()  # Legacy direct formatting has no owner.
        header_workspace = self._write_settings().header_workspace_bytes
        with observed_csv_lock(self._runtime_lock, "runtime", "_make_csv_row_text", 4047):
            if (self._pending_source_payload_bytes + self._pending_processing_payload_bytes
                    + required + header_workspace > CSV_PENDING_PAYLOAD_BYTE_LIMIT):
                raise CSVOutputBudgetExceeded("csv_row_byte_limit")
            reserved, identities = self._pending_decoded_payloads[sequence]
            self._pending_processing_payload_bytes += required
            self._pending_decoded_payloads[sequence] = (reserved + required, identities)
        result = build()
        with observed_csv_lock(self._runtime_lock, "runtime", "_make_csv_row_text", 4055):
            identities.add(id(result))
            self._pending_row_copies.setdefault(sequence, []).append(result)
        return result

    def _join_csv_text(self, values: list[str]) -> str:
        if not values:
            return ""
        if len(values) == 1:
            return values[0]  # str.join shares the original in this case.
        characters = len(values) - 1
        width = 1
        for value in values:
            characters += len(value)
            if value:
                width = max(width, decoded_string_bytes(value) // len(value))
        return self._make_csv_row_text(characters * width, lambda: ",".join(values))

    def _escape_csv_text(self, value: str) -> str:
        if value and value[0] in CSV_INJECTION_PREFIXES:
            width = decoded_string_bytes(value) // len(value)
            return self._make_csv_row_text((len(value) + 1) * width, lambda: "'" + value)
        return value

    def _to_local_timestamp(self, timestamp: datetime) -> datetime:
        if timestamp.tzinfo is not None:
            return timestamp.astimezone()
        return timestamp.replace(tzinfo=datetime.now().astimezone().tzinfo)

    def _epoch_to_iso(self, value: Optional[float]) -> str:
        if value is None:
            return ""
        try:
            return datetime.fromtimestamp(float(value)).astimezone().isoformat()
        except Exception:
            return ""

    def _quality_for_mainpress(self, data: FactoryData) -> tuple[str, str]:
        if data.Press is None:
            reason = "source_error" if data.extruder_snapshot_error else "source_missing"
            return "missing", reason
        if data.captured_at_extruder is None:
            return "stale", "stale_snapshot"
        if data.Press <= constants.PRESS_IDLE_MAX:
            return "idle", "not_missing"
        return "ok", "not_missing"

    def _quality_for_temperature(self, data: FactoryData) -> tuple[str, str]:
        if data.Spot is None:
            reason = "source_error" if data.spot_snapshot_error else "source_missing"
            return "missing", reason
        if data.captured_at_spot is None:
            return "stale", "stale_snapshot"
        if data.Spot <= 0:
            return "missing", "source_missing"
        return "ok", "not_missing"

    def _quality_for_temperature_operational_status(self, output_status: str) -> tuple[str, str]:
        return {
            "valid": ("ok", "not_missing"),
            "under_range": ("invalid", "invalid_value"),
            "over_range": ("invalid", "invalid_value"),
            "stale": ("stale", "stale_snapshot"),
            "source_error": ("missing", "source_error"),
            "startup_pending": ("missing", "source_missing"),
            "unknown": ("unknown", "source_missing"),
        }.get(str(output_status or "unknown"), ("unknown", "source_missing"))

    def _quality_for_speed(self, data: FactoryData) -> tuple[str, str]:
        if data.Speed is None:
            reason = "source_error" if data.extruder_snapshot_error else "source_missing"
            return "missing", reason
        if data.captured_at_extruder is None:
            return "stale", "stale_snapshot"
        if data.Speed <= constants.SPEED_IDLE_MAX:
            return "idle", "not_missing"
        return "ok", "not_missing"

    def _quality_for_billet_length(self, data: FactoryData) -> tuple[str, str]:
        if data.Billet_Length is None:
            reason = "source_error" if data.extruder_snapshot_error else "source_missing"
            return "missing", reason
        if data.Billet_Length <= 0:
            return "idle", "not_missing"
        return "ok", "not_missing"

    def _cycle_state(self, data: FactoryData) -> str:
        if data.cycle_state:
            return self._escape_csv_text(data.cycle_state)
        if data.Speed is None:
            return "unknown"
        if data.Speed > constants.CYCLE_SPEED_THRESHOLD:
            return "active"
        return "idle"

    def _cycle_confidence(self, data: FactoryData, cycle_state: str) -> Optional[float]:
        if data.cycle_confidence is not None:
            return data.cycle_confidence
        if cycle_state == "active" and data.Billet_Cycle_ID:
            return 0.5
        return None

    def _to_float(self, value: Optional[float]) -> float:
        try:
            return float(value) if value is not None else 0.0
        except Exception:
            return 0.0

    def _log_file_date(self, timestamp: datetime) -> date:
        return self._to_local_timestamp(timestamp).date()

    def _filename_timestamp(self, timestamp: datetime) -> str:
        return self._to_local_timestamp(timestamp).strftime("%Y%m%d_%H%M%S")

    def _mark_csv_record_write_completed(self, row: Iterable[Any]) -> None:
        with observed_csv_lock(self._runtime_lock, "runtime", "_mark_csv_record_write_completed", 4170):
            location = self._pending_csv_locations.get(id(row))
            if location is not None:
                location.write_completed = True

    def _csv_record_exists(self, location: _CSVRowLocation, handle: TextIO) -> bool:
        current = os.fstat(handle.fileno())
        identity = (location.device, location.inode)
        if (current.st_dev, current.st_ino) != identity:
            raise _CSVRecordUncertain("csv_file_identity_changed")
        with location.path.open("rb", buffering=0) as reader:
            before = os.fstat(reader.fileno())
            if (before.st_dev, before.st_ino) != identity:
                raise _CSVRecordUncertain("csv_file_identity_changed")
            if before.st_size == location.offset:
                if location.write_completed:
                    raise _CSVRecordUncertain("csv_previously_written_record_missing")
                return False  # Confirmed absent, with no partial bytes to overwrite.
            if before.st_size < location.offset + location.length:
                raise _CSVRecordUncertain("csv_partial_or_missing_record")
            reader.seek(location.offset)
            digest = hashlib.sha256()
            remaining = location.length
            while remaining:
                block = reader.read(min(remaining, CSV_ROW_READBACK_BYTES))
                if not block:
                    raise _CSVRecordUncertain("csv_record_read_incomplete")
                digest.update(block)
                remaining -= len(block)
                del block
            after = os.fstat(reader.fileno())
            if (before.st_size, before.st_mtime_ns) != (after.st_size, after.st_mtime_ns):
                raise _CSVRecordUncertain("csv_file_changed_during_readback")
            if digest.digest() != location.digest:
                raise _CSVRecordUncertain("csv_record_content_changed")
        return True

    def _csv_output_content_digest(self, columns: tuple[str, ...], values: tuple[str, ...]) -> bytes:
        source = prepared = payload = None
        try:
            source = {"contract_version": CSV_OUTPUT_CONTENT_CONTRACT, "columns": columns, "values": values}
            prepared, byte_bound, characters, width = prepare_json_payload(source, CSV_PENDING_PAYLOAD_BYTE_LIMIT)
            text_bytes = (characters + 1) * width
            with self._reserve_csv_output(max(2 * text_bytes, text_bytes + byte_bound)):
                try:
                    payload = encode_json_payload(prepared, sort_keys=True, compact=True)
                    return hashlib.sha256(payload).digest()
                finally:
                    source = prepared = payload = None
        except PayloadBudgetExceeded as exc:
            raise CSVOutputBudgetExceeded("csv_output_content_byte_limit") from exc
        finally:
            source = prepared = payload = None
            columns = values = ()

    def _write_csv_record(self, handle: TextIO, path: Path, row: Iterable[Any], text: str,
                          columns: tuple[str, ...], values: tuple[str, ...]) -> int:
        row_key = id(row)
        with observed_csv_lock(self._runtime_lock, "runtime", "_write_csv_record", 4228):
            admitted = row_key in self._pending_row_events
            location = self._pending_csv_locations.get(row_key)
        payload = digest = output_digest = None
        reserved = False
        try:
            if path in self._uncertain_csv_paths:
                raise _CSVRecordUncertain("csv_path_requires_manual_recovery")
            if admitted:
                if location is None:
                    handle.flush()
                    offset = handle.tell()
                    info = os.fstat(handle.fileno())
                    if offset != info.st_size or not info.st_ino:
                        raise _CSVRecordUncertain("csv_append_position_unconfirmed")
                    with observed_csv_lock(self._runtime_lock, "runtime", "_write_csv_record", 4243):
                        if (self._pending_source_payload_bytes + self._pending_processing_payload_bytes
                                + CSV_ROW_RECEIPT_BYTES > CSV_PENDING_PAYLOAD_BYTE_LIMIT):
                            raise CSVOutputBudgetExceeded("csv_row_digest_byte_limit")
                        self._pending_processing_payload_bytes += CSV_ROW_RECEIPT_BYTES
                        reserved = True
                else:
                    offset = location.offset
                payload = text.encode("utf-8-sig" if offset == 0 else "utf-8")
                digest = hashlib.sha256(payload).digest()
                output_digest = self._csv_output_content_digest(columns, values)
                if location is None:
                    location = _CSVRowLocation(path, info.st_dev, info.st_ino, offset, len(payload), digest, output_digest)
                    extent = self._csv_file_extents.get(id(handle))
                    if extent is not None:
                        location.file_extent_id = extent["file_extent_id"]
                    with observed_csv_lock(self._runtime_lock, "runtime", "_write_csv_record", 4259):
                        self._pending_csv_locations[row_key] = location
                    reserved = False  # The pending row now owns this charge.
                else:
                    if location.path != path:
                        raise _CSVRecordUncertain("csv_row_destination_changed")
                    if (len(payload), digest, output_digest) != (location.length, location.digest, location.output_digest):
                        raise _CSVRecordUncertain("csv_row_content_conflict")
                    if self._csv_record_exists(location, handle):
                        return len(text)
                    # A proven absent row belongs to the handle that appends it.
                    # Readback of existing bytes retains their original owner.
                    extent = self._csv_file_extents.get(id(handle))
                    location.file_extent_id = extent["file_extent_id"] if extent is not None else None
            written = handle.write(text)
            if written != len(text):
                raise _CSVRecordUncertain("csv_short_write")
            return written
        except _CSVRecordUncertain:
            with observed_csv_lock(self._runtime_lock, "runtime", "_write_csv_record", 4278):
                self._uncertain_csv_paths.add(path)
                self._csv_manual_recovery_required = True
            raise
        finally:
            payload = digest = output_digest = None
            text = ""
            columns = values = ()
            if reserved:
                with observed_csv_lock(self._runtime_lock, "runtime", "_write_csv_record", 4287):
                    self._pending_processing_payload_bytes -= CSV_ROW_RECEIPT_BYTES

    def _write_csv_rows(self, writer: _CSVWriter, rows: list[Tuple[list, datetime]],
                        sink: str) -> list[Tuple[list, datetime]]:
        written = []
        for row, timestamp in rows:
            with observed_csv_lock(self._runtime_lock, "runtime", "_write_csv_rows", 4294):
                binding = self._pending_row_events.get(id(row))
                if binding is not None and sink not in self._pending_events[binding[1]][1]:
                    continue  # Already terminally failed during an earlier flush.
            try:
                writer.writerow(row)
            except (CSVOutputBudgetExceeded, NativeCsvSizingError) as error:
                with observed_csv_lock(self._runtime_lock, "runtime", "_write_csv_rows", 4301):
                    binding = self._pending_row_events.get(id(row))
                    envelope = self._pending_events[binding[1]][0] if binding is not None else None
                    if isinstance(error, NativeCsvSizingError) and id(row) in self._pending_csv_locations:
                        # An earlier flush may have appended the bytes. Preserve
                        # its receipt so recovery can distinguish present and absent.
                        raise
                if envelope is None:
                    raise  # Legacy direct callers have no admitted identity.
                reason = str(error) if isinstance(error, NativeCsvSizingError) else "csv_output_byte_limit"
                self._record_csv_processing_failure(envelope, reason, sink)
            except (OSError, ValueError) as exc:
                with observed_csv_lock(self._runtime_lock, "runtime", "_write_csv_rows", 4308):
                    self._runtime_write_failure_observed = True
                    with self._storage_failure_counts_lock:
                        self._csv_write_failure_count += 1
                    self._last_csv_write_failure_reason = (
                        str(exc) if isinstance(exc, _CSVRecordUncertain) else "csv_write_or_readback_failed")
                raise
            else:
                written.append((row, timestamp))
        return written

    def _unreported_csv_rows(self, rows: list[Tuple[list, datetime]], sink: str) -> list[Tuple[list, datetime]]:
        with observed_csv_lock(self._runtime_lock, "runtime", "_unreported_csv_rows", 4319):
            result = []
            for row, timestamp in rows:
                binding = self._pending_row_events.get(id(row))
                if binding is not None and sink not in self._pending_events[binding[1]][1]:
                    continue
                location = self._pending_csv_locations.get(id(row))
                if location is None or not location.data_reported:
                    result.append((row, timestamp))
            return result

    def _report_csv_data(self, rows: list[Tuple[list, datetime]], sink: str) -> None:
        with observed_csv_lock(self._runtime_lock, "runtime", "_report_csv_data", 4331):
            for row, _ in rows:
                location = self._pending_csv_locations.get(id(row))
                if location is not None:
                    location.data_reported = True
                    location.sink_id = sink

    def _reconcile_csv_evidence(self, rows: list[Tuple[list, datetime]],
                                buffer: Iterable[Tuple[list, datetime]], sink: str) -> bool:
        trace = self._persistence_trace
        envelope: Optional[CSVEventEnvelope] = None
        for row, _ in rows:
            with observed_csv_lock(self._runtime_lock, "runtime", "_reconcile_csv_evidence", 4343):
                binding = self._pending_row_events.get(id(row))
                location = self._pending_csv_locations.get(id(row))
                if binding is None or location is None:
                    continue
                envelope, required = self._pending_events[binding[1]]
                needs_evidence = (sink in required and location.data_reported
                                  and location.evidence_sequence is None)
            if trace is None or not needs_evidence:
                continue
            record = None
            try:
                # The trace owner reserves its serialization and queued bytes.
                # Account separately for the temporary hex digest created here.
                with self._reserve_csv_output(4 * CSV_ROW_DIGEST_BYTES):
                    try:
                        record = {
                            "kind": "csv_row_data", "record_version": 1,
                            "producer_seq": envelope.producer_seq, "sink_id": sink,
                            "config_generation": envelope.write_config.generation,
                            "source_payload_hash": envelope.source_payload_hash,
                            "file_path": str(location.path), "file_device": location.device,
                            "file_extent_id": location.file_extent_id,
                            "file_id": location.inode, "row_byte_offset": location.offset,
                            "row_byte_length": location.length, "output_bytes_sha256": location.digest.hex(),
                            "output_contract_version": CSV_OUTPUT_CONTENT_CONTRACT,
                            "output_payload_hash": location.output_digest.hex(),
                        }
                        sequence = trace.append(record)
                        with observed_csv_lock(self._runtime_lock, "runtime", "_reconcile_csv_evidence", 4372):
                            location.evidence_sequence = sequence
                    finally:
                        record = None
            except CSVOutputBudgetExceeded:
                # Data already exists. Keep its original receipt for a later
                # evidence attempt; never convert this to a terminal row failure.
                continue
        # Normal evidence waits for its original deadline. Shutdown may force
        # publication, but neither path repeats an already accepted trace record.
        if trace is not None:
            if not self.running:
                self._record_persistence_trace_stop()
            trace.flush(force=not self.running)
            committed = trace.snapshot()["committed_segment_seq"]
        else:
            committed = 0
        complete: list[Tuple[list, datetime]] = []
        pending: list[Tuple[list, datetime]] = []
        with observed_csv_lock(self._runtime_lock, "runtime", "_reconcile_csv_evidence", 4391):
            for row, timestamp in rows:
                binding = self._pending_row_events.get(id(row))
                location = self._pending_csv_locations.get(id(row))
                ready = binding is None or sink not in self._pending_events[binding[1]][1]
                if not ready and location is not None:
                    ready = (location.evidence_sequence is not None
                             and location.evidence_sequence <= committed
                             and location.path not in self._uncertain_csv_paths)
                (complete if ready else pending).append((row, timestamp))
        # Release references before the next decode accounting boundary. A
        # production buffer is a list; direct legacy iterable callers remain
        # all-or-nothing so completed rows cannot become unbound retry inputs.
        location = envelope = record = None
        if isinstance(buffer, list) or not pending:
            self._complete_pending_rows(complete, sink)
            if isinstance(buffer, list):
                buffer[:] = pending
        return not pending

    @contextmanager
    def _csv_data_attempt(self, sink: str) -> Iterator[None]:
        settings = getattr(self._writer_context, "settings", None)
        key = (settings.generation, sink) if settings is not None else None
        try:
            yield
        except Exception:
            if key is not None:
                with observed_csv_lock(self._runtime_lock, "runtime", "_csv_data_attempt", 4419):
                    self._csv_recovery_sinks.add(key)
                    self._runtime_write_failure_observed = True
            raise
        else:
            if key is not None:
                with observed_csv_lock(self._runtime_lock, "runtime", "_csv_data_attempt", 4425):
                    self._csv_recovery_sinks.discard(key)

    def _flush_buffer(
        self,
        writer: Optional[_CSVWriter],
        handle: Optional[TextIO],
        buffer: Iterable[Tuple[list, datetime]],
    ) -> bool:
        rows = list(buffer)
        self._last_batch_size = len(rows)
        if not rows:
            return True
        if writer is None or handle is None:
            return False
        with self._csv_data_attempt("csv_v1"):
            written = self._write_csv_rows(writer, rows, "csv_v1")
            handle.flush()
            new_rows = self._unreported_csv_rows(written, "csv_v1")
            if new_rows:
                self._mark_write_completed()
                self._report_csv_data(new_rows, "csv_v1")
        return self._reconcile_csv_evidence(rows, buffer, "csv_v1")

    def _flush_v2_buffer(
        self,
        writer: Optional[_CSVWriter],
        handle: Optional[TextIO],
        buffer: Iterable[Tuple[list, datetime]],
    ) -> bool:
        rows = list(buffer)
        if not rows:
            return True
        if writer is None or handle is None:
            return False
        with self._csv_data_attempt("csv_v2"):
            new_rows = self._unreported_csv_rows(rows, "csv_v2")
            if new_rows:
                self._prepare_v2_rows_persisted(new_rows)  # Validate new data before any write.
            flush_started = time.perf_counter()
            written = self._write_csv_rows(writer, rows, "csv_v2")
            handle.flush()
            self._last_csv_flush_duration_ms = (time.perf_counter() - flush_started) * 1000.0
            new_rows = self._unreported_csv_rows(written, "csv_v2")
            if new_rows:
                self._commit_v2_rows_persisted(self._prepare_v2_rows_persisted(new_rows))
                self._mark_write_completed()
                self._report_csv_data(new_rows, "csv_v2")
        return self._reconcile_csv_evidence(rows, buffer, "csv_v2")

    def _flush_final_csv_batch(
        self,
        flush: Callable[[Optional[_CSVWriter], Optional[TextIO], Iterable[Tuple[list, datetime]]], bool],
        writer: Optional[_CSVWriter],
        handle: Optional[TextIO],
        buffer: list[Tuple[list, datetime]],
    ) -> bool:
        failures_before = self._csv_write_failure_count
        try:
            return flush(writer, handle, buffer)
        except OSError as exc:
            if (isinstance(exc, _CSVRecordUncertain) or self._csv_needs_manual_recovery()
                    or handle is None or handle.closed or self._csv_write_failure_count != failures_before + 1
                    or self._last_csv_write_failure_reason != "csv_write_or_readback_failed"):
                raise
            extent = self._csv_file_extents.get(id(handle))
            if extent is None:
                raise
            current = Path(extent["file_path"]).lstat()
            opened = os.fstat(handle.fileno())
            identity = (extent["file_device"], extent["file_id"])
            if (not stat.S_ISREG(current.st_mode) or (current.st_dev, current.st_ino) != identity
                    or (opened.st_dev, opened.st_ino) != identity):
                raise
            self.logger.warning("CSV final batch retry after row I/O failure: %s", exc)
            # Empty any buffered writes before the original row receipts decide
            # which rows are intact, absent or uncertain. Never reopen a path.
            handle.flush()
            if flush(writer, handle, buffer):
                self.logger.info("CSV final batch retained its data and evidence after one retry.")
            raise  # The observed failure must still block clean shutdown.

    def _prepare_v2_rows_persisted(
        self,
        rows: list[Tuple[list, datetime]],
    ) -> tuple[str, int, str]:
        csv_path = self._current_v2_csv_path
        if csv_path is None:
            raise RuntimeError("CSV v2 persisted rows have no active file identity.")
        sample_seq_index = self._get_active_v2_contract().columns.index("sample_seq")
        try:
            persisted_sample_seqs = [
                int(row[sample_seq_index])
                for row, _ in rows
            ]
        except (IndexError, TypeError, ValueError) as exc:
            raise RuntimeError("CSV v2 persisted rows have an invalid sample_seq.") from exc
        if any(
            current <= previous
            for previous, current in zip(
                persisted_sample_seqs,
                persisted_sample_seqs[1:],
            )
        ):
            raise RuntimeError(
                "CSV v2 persisted sample_seq is not strictly increasing."
            )
        persisted_sample_seq = persisted_sample_seqs[-1]
        csv_path_key = str(csv_path)
        persisted_at = datetime.now(timezone.utc).isoformat().replace("+00:00", "Z")
        with observed_csv_lock(self._runtime_lock, "runtime", "_prepare_v2_rows_persisted", 4535):
            previous_sample_seq = self._v2_persisted_sample_seq_by_path.get(csv_path_key)
            if (
                previous_sample_seq is not None
                and persisted_sample_seqs[0] <= previous_sample_seq
            ):
                raise RuntimeError(
                    "CSV v2 persisted sample_seq did not advance for the active file."
                )
        return csv_path_key, persisted_sample_seq, persisted_at

    def _commit_v2_rows_persisted(
        self,
        persistence: tuple[str, int, str],
    ) -> None:
        csv_path_key, persisted_sample_seq, persisted_at = persistence
        with observed_csv_lock(self._runtime_lock, "runtime", "_commit_v2_rows_persisted", 4551):
            self._v2_persisted_sample_seq_by_path[csv_path_key] = (
                persisted_sample_seq
            )
            self._v2_persisted_at_by_path[csv_path_key] = persisted_at

    def _mark_write_completed(self) -> None:
        with observed_csv_lock(self._runtime_lock, "runtime", "_mark_write_completed", 4558):
            self._last_write_at = time.time()

    def _csv_needs_manual_recovery(self) -> bool:
        with observed_csv_lock(self._runtime_lock, "runtime", "_csv_needs_manual_recovery", 4562):
            return self._csv_manual_recovery_required or bool(self._csv_prefix_read_failures)

    def _append_csv_file_boundary(self, record: dict[str, Any]) -> None:
        trace = self._persistence_trace
        if trace is None:
            return
        token = trace.append(record)
        if token is None and trace.flush(force=True):
            token = trace.append(record)
        if token is None:
            self._trace_boundary_failed = True
            raise RuntimeError("CSV file boundary could not be retained.")

    def _begin_csv_file_extent(self, handle: TextIO, path: Path, sink: str) -> None:
        if self._persistence_trace is None:
            return  # Compatibility writes without a producer have no ID proof.
        if len(self._csv_file_extents) >= 2:
            raise RuntimeError("CSV file ownership is still unresolved.")
        handle.flush()
        info = os.fstat(handle.fileno())
        if not info.st_ino or handle.tell() != info.st_size:
            raise _CSVRecordUncertain("csv_file_start_position_unconfirmed")
        extent = {"contract_version": "CSV_FILE_EXTENT_V1", "file_extent_id": str(uuid4()),
                  "file_path": str(path), "file_device": info.st_dev, "file_id": info.st_ino,
                  "sink_id": sink, "config_generation": self._write_settings().generation,
                  "start_byte": info.st_size}
        self._append_csv_file_boundary(dict(extent, kind="csv_file_start"))
        self._csv_file_extents[id(handle)] = extent
        self._remember_csv_probe_file(sink, path, identity=(info.st_dev, info.st_ino))

    def _close_file(self, handle: Optional[TextIO]) -> bool:
        if handle is None:
            return True
        try:
            extent = self._csv_file_extents.get(id(handle))
            if extent is not None:
                handle.flush()
                info = os.fstat(handle.fileno())
                if (info.st_dev, info.st_ino) != (extent["file_device"], extent["file_id"]):
                    raise _CSVRecordUncertain("csv_file_end_identity_changed")
            handle.close()
            if extent is not None:
                current = Path(extent["file_path"]).stat()
                if ((info.st_dev, info.st_ino, info.st_size, info.st_mtime_ns)
                        != (current.st_dev, current.st_ino, current.st_size, current.st_mtime_ns)):
                    raise _CSVRecordUncertain("csv_file_changed_while_closing")
                self._append_csv_file_boundary(dict(extent, kind="csv_file_end", end_byte=info.st_size, closed=True))
                self._csv_file_extents.pop(id(handle))
            with observed_csv_lock(self._runtime_lock, "runtime", "_close_file", 4611):
                self._unclosed_csv_handles.pop(id(handle), None)
            return True
        except Exception as exc:
            with observed_csv_lock(self._runtime_lock, "runtime", "_close_file", 4615):
                self._runtime_write_failure_observed = True
                self._csv_manual_recovery_required = True
                with self._storage_failure_counts_lock:
                    self._csv_write_failure_count += 1
                self._last_csv_write_failure_reason = "csv_close_failed"
                name = getattr(handle, "name", None)
                if isinstance(name, (str, os.PathLike)):
                    self._uncertain_csv_paths.add(Path(name))
                if not handle.closed:
                    # Preserve ownership if close did not release the resource.
                    self._unclosed_csv_handles[id(handle)] = handle
            self.logger.warning("Failed to close CSV log file handle: %s", exc)
            return False

    def _close_v2_file(
        self,
        handle: Optional[TextIO],
        *,
        closeout_reason: str = "runtime-close",
        finalize_closeout: bool = True,
    ) -> bool:
        csv_path = self._current_v2_csv_path
        closeout_succeeded = True
        if handle is not None:
            try:
                handle.flush()
            except Exception as exc:
                closeout_succeeded = False
                self.logger.warning("Failed to flush CSV v2 log file before close: %s", exc)
        if not self._close_file(handle):
            closeout_succeeded = False
        observation_manifest_ready = self._finalize_spot_observation_manifest_on_stop
        if (
            not observation_manifest_ready
            and self._allow_spot_observation_late_drain_on_stop
        ):
            try:
                from backend.FacilityData.drivers import spot_api

                observation_manifest_ready = bool(
                    spot_api.spot_observation_fact_writes_drained()
                )
            except Exception as exc:
                self.logger.warning(
                    "Failed to recheck late SPOT observation drain: %s",
                    exc,
                )
                observation_manifest_ready = False
            if observation_manifest_ready:
                self.logger.info(
                    "SPOT observation writes drained after the initial shutdown "
                    "deadline; finalizing the manifest."
                )
        if csv_path is not None and self._write_settings().sidecar_enabled:
            from backend.FacilityData.drivers import spot_api

            defer_closeout = (
                closeout_succeeded and finalize_closeout
                and closeout_reason in {"daily-rollover", "config-change"}
                and spot_api.spot_observation_fact_closeout_deferred(csv_path.parent / SPOT_OBSERVATION_FACT_FILENAME)
            )
            if defer_closeout:
                suppressed = self._suppress_spot_observation_fact_manifest_for_csv(
                    csv_path, reason="active-observation-writer-deferred-until-shutdown")
                if suppressed is None:
                    closeout_succeeded = False
                else:
                    self._deferred_observation_closeouts[csv_path] = closeout_reason
            elif (
                closeout_succeeded
                and finalize_closeout
                and observation_manifest_ready
            ):
                refreshed_path = self.refresh_spot_observation_fact_manifest_for_csv(
                    csv_path,
                    closeout_reason=closeout_reason,
                )
                if refreshed_path is None:
                    closeout_succeeded = False
                    suppressed_path = self._suppress_spot_observation_fact_manifest_for_csv(
                        csv_path,
                        writes_drained=True,
                        reason="manifest-refresh-failed",
                    )
                    if suppressed_path is None:
                        self.logger.warning(
                            "Failed to invalidate stale SPOT observation fact manifest."
                        )
                    else:
                        self.logger.warning(
                            "Invalidated stale SPOT observation fact manifest after refresh failure."
                        )
            else:
                suppression_reason = (
                    "close-flush-failed"
                    if not closeout_succeeded
                    else (
                        "closeout-not-finalized"
                        if not finalize_closeout
                        else "shutdown-write-drain-timeout"
                    )
                )
                suppressed_path = self._suppress_spot_observation_fact_manifest_for_csv(
                    csv_path,
                    writes_drained=(
                        closeout_succeeded
                        if not finalize_closeout
                        else observation_manifest_ready
                    ),
                    reason=suppression_reason,
                )
                if suppressed_path is None:
                    closeout_succeeded = False
                if finalize_closeout and not observation_manifest_ready:
                    # A later drain probe cannot retroactively restore the
                    # manifest once this logger generation has closed.
                    closeout_succeeded = False
                self.logger.warning(
                    "Skipped SPOT observation fact manifest because writes did not drain."
                )
        if (closeout_succeeded and csv_path is not None
                and csv_path not in self._deferred_observation_closeouts):
            csv_path_key = str(csv_path)
            with observed_csv_lock(self._runtime_lock, "runtime", "_close_v2_file", 4738):
                # A failed closeout still owns its original persisted range.
                # A later refresh must not reconstruct it from another file
                # or from a changed filesystem timestamp.
                self._v2_persisted_sample_seq_by_path.pop(csv_path_key, None)
                self._v2_persisted_at_by_path.pop(csv_path_key, None)
                self._csv_sidecar_generations.pop(csv_path, None)
        self._current_v2_csv_path = None
        if not closeout_succeeded:
            self._runtime_write_failure_observed = True
        return closeout_succeeded

    def _finalize_deferred_observation_closeouts(self, *, safe: bool) -> bool:
        succeeded = True
        for csv_path, reason in list(self._deferred_observation_closeouts.items()):
            if not safe or self.refresh_spot_observation_fact_manifest_for_csv(
                csv_path, closeout_reason=reason
            ) is None:
                self._suppress_spot_observation_fact_manifest_for_csv(csv_path, reason="shutdown-deferred-closeout-incomplete")
                succeeded = False
                continue
            del self._deferred_observation_closeouts[csv_path]
            with observed_csv_lock(self._runtime_lock, "runtime", "_finalize_deferred_observation_closeouts", 4760):
                self._v2_persisted_sample_seq_by_path.pop(str(csv_path), None)
                self._v2_persisted_at_by_path.pop(str(csv_path), None)
                self._csv_sidecar_generations.pop(csv_path, None)
        return succeeded

    def _begin_persistence_trace(self, settings: CSVWriteConfig) -> None:
        if self._persistence_trace is not None:
            return
        with observed_csv_lock(self._runtime_lock, "runtime", "_begin_persistence_trace", 4769):
            settings = self._trace_requested_settings or settings
        if not settings.auto_save:
            return
        trace = create_persistence_trace_writer(settings.log_dir / ".sfl_trace" / self.logger_service_instance_id,
                                                self.logger_service_instance_id, stream="csv",
                                                config_generation=settings.generation, application_scope=True)
        token = trace.append({
            "kind": "producer_start", "after_producer_seq": self._trace_start_seq,
            "config_generation": settings.generation, "required_sinks": settings.required_sinks,
            "coverage": "PRODUCER_AND_CONFIG_BOUNDARIES",
        })
        self._trace_boundary_failed |= token is None
        self._persistence_trace = trace

    def _record_trace_config(self, envelope: CSVEventEnvelope) -> None:
        settings = envelope.write_config
        self._begin_persistence_trace(settings)
        trace = self._persistence_trace
        if trace is None or self._trace_config_generation == settings.generation:
            return
        token = trace.append({
            "kind": "config_activated", "effective_from_producer_seq": envelope.producer_seq,
            "config_generation": settings.generation, "required_sinks": settings.required_sinks,
            "admitted_log_dir": str(settings.log_dir),
            "csv_v2_schema_version": settings.v2_contract.schema_version if settings.v2_enabled else None,
            "csv_v2_column_hash": settings.v2_contract.column_hash if settings.v2_enabled else None,
            "csv_settings_identity": self._csv_settings_identity(settings),
        })
        self._trace_boundary_failed |= token is None
        self._trace_config_generation = settings.generation

    def _record_csv_admission(self, envelope: CSVEventEnvelope) -> bool:
        with observed_csv_lock(self._runtime_lock, "runtime", "_record_csv_admission", 4801):
            if envelope.producer_seq in self._csv_admission_tokens:
                return True
        trace = self._persistence_trace
        if trace is None:
            return False
        settings = envelope.write_config
        token = trace.append({
            "kind": "csv_admission", "contract_version": "CSV_ADMISSION_EVENT_V1", "status": "ACCEPTED",
            "producer_instance_id": envelope.producer_instance_id, "producer_seq": envelope.producer_seq,
            "source_payload_hash": envelope.source_payload_hash, "config_generation": settings.generation,
            "required_sinks": settings.required_sinks, "admitted_log_dir": str(settings.log_dir),
            "fallback_log_dir": str(settings.fallback_log_dir),
            "csv_v1_columns": settings.v1_header if settings.v1_enabled else None,
            "csv_v2_schema_version": settings.v2_contract.schema_version if settings.v2_enabled else None,
            "csv_v2_column_hash": settings.v2_contract.column_hash if settings.v2_enabled else None,
        })
        if token is None:
            trace.flush()  # A later worker turn retries the same event after capacity returns.
            return False
        with observed_csv_lock(self._runtime_lock, "runtime", "_record_csv_admission", 4821):
            self._csv_admission_tokens[envelope.producer_seq] = token
        return True

    def _record_persistence_trace_stop(self) -> None:
        trace = self._persistence_trace
        if trace is None or self._trace_stop_recorded:
            return
        with observed_csv_lock(self._runtime_lock, "runtime", "_record_persistence_trace_stop", 4829):
            final_sequence = self._trace_stop_seq if self._trace_stop_seq is not None else self._producer_seq
            pending_events = len(self._pending_events)
        token = trace.append({"kind": "producer_stop", "final_producer_seq": final_sequence,
                              "pending_event_count_at_stop": pending_events,
                              "coverage": "PRODUCER_AND_CONFIG_BOUNDARIES"})
        self._trace_boundary_failed |= token is None
        self._trace_stop_recorded = True

    def _drain_admission_rejections(self, *, force: bool = False) -> bool:
        if self._persistence_trace is None:
            self._begin_persistence_trace(self._write_settings())
        trace = self._persistence_trace
        if trace is None:
            return True
        committed = trace.snapshot()["committed_segment_seq"]
        with observed_csv_lock(self._runtime_lock, "runtime", "_drain_admission_rejections", 4845):
            self._admission_ledger.acknowledge_committed(committed)
            count = self._admission_ledger.snapshot()["outcome_range_count"]
        # Limit one worker turn even while the producer keeps rejecting inputs.
        for _ in range(min(count, TRACE_SEGMENT_RECORD_LIMIT)):
            with observed_csv_lock(self._runtime_lock, "runtime", "_drain_admission_rejections", 4850):
                claimed = self._admission_ledger.claim_range()
            if claimed is None:
                break
            excluded = claimed.status == "DISABLED"
            token = trace.append({"kind": "admission_exclusion_range" if excluded else "admission_rejection_range",
                                  "contract_version": "CSV_ADMISSION_EXCLUSIONS_V1" if excluded else "CSV_ADMISSION_REJECTIONS_V1",
                                  "first_producer_seq": claimed.first_sequence,
                                  "last_producer_seq": claimed.last_sequence,
                                  "status": claimed.status, "reason": claimed.reason,
                                  "config_generation": claimed.config_generation})
            if token is None:
                break  # The same frozen range remains claimed for the next attempt.
            with observed_csv_lock(self._runtime_lock, "runtime", "_drain_admission_rejections", 4863):
                self._admission_ledger.stage_range(claimed, token)
        # File I/O stays outside the producer's lifecycle/config/runtime locks.
        flushed = trace.flush(force=force)
        committed = trace.snapshot()["committed_segment_seq"]
        with observed_csv_lock(self._runtime_lock, "runtime", "_drain_admission_rejections", 4868):
            self._admission_ledger.acknowledge_committed(committed)
        return flushed

    def _drain_csv_processing_failures(self, *, force: bool = False) -> bool:
        with observed_csv_lock(self._runtime_lock, "runtime", "_drain_csv_processing_failures", 4873):
            keys = tuple(self._pending_csv_failure_evidence)[:TRACE_SEGMENT_RECORD_LIMIT]
        if not keys:
            return True
        trace = self._persistence_trace
        if trace is None:
            return False
        for sequence, sink in keys:
            with observed_csv_lock(self._runtime_lock, "runtime", "_drain_csv_processing_failures", 4881):
                reason, token = self._pending_csv_failure_evidence[(sequence, sink)]
            if token is not None:
                continue
            with observed_csv_lock(self._runtime_lock, "runtime", "_drain_csv_processing_failures", 4885):
                envelope = self._pending_events[sequence][0]
            settings = envelope.write_config
            token = trace.append({
                "kind": "csv_processing_failure", "contract_version": "CSV_PROCESSING_FAILURE_V1",
                "producer_instance_id": envelope.producer_instance_id, "producer_seq": sequence,
                "source_payload_hash": envelope.source_payload_hash, "config_generation": settings.generation,
                "required_sinks": settings.required_sinks, "sink_id": sink,
                "admitted_log_dir": str(settings.log_dir), "status": "FAILED", "reason": reason,
            })
            del envelope  # Drop the temporary payload owner before acknowledging committed receipts.
            if token is None:
                break  # Keep the same identity and reason when the segment budget is full.
            with observed_csv_lock(self._runtime_lock, "runtime", "_drain_csv_processing_failures", 4898):
                self._pending_csv_failure_evidence[(sequence, sink)] = (reason, token)
        # Only the worker performs I/O, outside the producer's runtime lock.
        flushed = trace.flush(force=force)
        committed = trace.snapshot()["committed_segment_seq"]
        with observed_csv_lock(self._runtime_lock, "runtime", "_drain_csv_processing_failures", 4903):
            for key, (_, token) in tuple(self._pending_csv_failure_evidence.items()):
                if token is not None and token <= committed:
                    del self._pending_csv_failure_evidence[key]
        self._finish_csv_decode(None)
        return flushed

    def _finish_persistence_trace(self, *, data_closeout_succeeded: bool) -> bool:
        if self._persistence_trace is None:
            self._begin_persistence_trace(self._write_settings())
        trace = self._persistence_trace
        if trace is None:
            return True
        self._record_persistence_trace_stop()
        with observed_csv_lock(self._runtime_lock, "runtime", "_finish_persistence_trace", 4917):
            retained_envelopes = tuple(event for event, _ in self._pending_events.values())
        # Close/rollover uncertainty may prevent an already accepted event from
        # ever reaching the row builder. Preserve its contract without writing data.
        for envelope in retained_envelopes:
            while True:
                previous_commit = trace.snapshot()["committed_segment_seq"]
                if self._record_csv_admission(envelope):
                    break
                if not trace.flush(force=True):
                    return False
                if trace.snapshot()["committed_segment_seq"] == previous_commit:
                    return False  # An unpublishable record must not spin at shutdown.
        if retained_envelopes:
            del envelope
        del retained_envelopes  # Failure receipt commits may retire these payload reservations next.
        while True:
            previous_commit = trace.snapshot()["committed_segment_seq"]
            if not self._drain_csv_processing_failures(force=True):
                break
            if not self._drain_admission_rejections(force=True):
                break
            state = trace.snapshot()
            with observed_csv_lock(self._runtime_lock, "runtime", "_finish_persistence_trace", 4940):
                pending = self._admission_ledger.snapshot()["pending_outcome_count"]
                pending += len(self._pending_csv_failure_evidence)
            if not state["pending_records"] and not pending:
                break
            if state["committed_segment_seq"] == previous_commit:
                break  # Preserve unresolved ranges instead of spinning at shutdown.
        state = trace.snapshot()
        with observed_csv_lock(self._runtime_lock, "runtime", "_finish_persistence_trace", 4948):
            admission = self._admission_ledger.snapshot()
            sink_outcomes = self._csv_persistence_outcomes_locked()
            sink_outcomes["coverage"] = "TERMINAL_REQUIRED_SINK_COUNTS"
            failure_evidence_pending = bool(self._pending_csv_failure_evidence)
            closeout = {"contract_version": "CSV_SHUTDOWN_STATE_V1",
                        "data_closeout_succeeded": data_closeout_succeeded,
                        "runtime_write_failure_observed": self._runtime_write_failure_observed,
                        "csv_write_failure_count": self._csv_write_failure_count,
                        "processing_failure_count": self._processing_failure_count,
                        "pending_event_count": len(self._pending_events),
                        "unresolved_file_owner_count": len(self._csv_file_extents),
                        "unclosed_handle_count": len(self._unclosed_csv_handles)}
        if state["pending_records"] or admission["pending_outcome_count"] or failure_evidence_pending:
            return False  # A terminal summary must not precede its retained ranges.
        summary = dict(admission, kind="admission_summary", contract_version="CSV_ADMISSION_SUMMARY_V1",
                       after_producer_seq=self._trace_start_seq, coverage="PRODUCER_ADMISSION_COUNTS_ONLY",
                       admission_evidence_status="INCOMPLETE" if admission["details_incomplete"] else "RECORDED",
                       data_integrity_status="NOT_EVALUATED", trace_failure_count=state["failure_count"],
                       trace_incomplete=state["incomplete"], trace_boundary_failed=self._trace_boundary_failed,
                       required_sink_outcomes=sink_outcomes, runtime_closeout=closeout)
        summary_token = trace.append(summary)
        if summary_token is None:
            self._trace_boundary_failed = True
            return False
        while trace.snapshot()["pending_records"]:
            if not trace.flush(force=True):
                break
        if not trace.seal():
            self._trace_boundary_failed = True
        state = trace.snapshot()
        return not (self._trace_boundary_failed or state["pending_records"]
                    or state["failure_count"] or state["incomplete"]
                    or state["committed_segment_seq"] < summary_token
                    or not sink_outcomes["counts_reconciled"]
                    or admission["pending_outcome_count"] or admission["details_incomplete"])

    def _csv_persistence_outcomes_locked(self) -> dict[str, Any]:
        accepted = self._admission_ledger.snapshot()["accepted_count"]
        outstanding = Counter(sink for _, required in self._pending_events.values() for sink in required)
        sinks = {sink: {"accepted_count": self._sink_accepted_counts[sink],
                        "committed_count": self._sink_committed_counts[sink],
                        "failed_count": self._sink_failed_counts[sink],
                        "outstanding_count": outstanding[sink]} for sink in ("csv_v1", "csv_v2")}
        reconciled = (accepted == self._fully_committed_event_count + self._terminal_failed_event_count
                      + len(self._pending_events)
                      and all(counts["accepted_count"] == counts["committed_count"]
                              + counts["failed_count"] + counts["outstanding_count"] for counts in sinks.values()))
        # This temporary index contains only original scalar IDs, never rows or
        # payload copies. It is bounded by the already accepted required outputs
        # (at most two per pending event) and does not outlive this snapshot.
        row_ids: dict[tuple[int, str], Optional[int]] = {}
        for row_id, (_, sequence, sink) in self._pending_row_events.items():
            pending = self._pending_events.get(sequence)
            if pending is not None and sink in pending[1]:
                key = sequence, sink
                # Multiple row identities for one output cannot be borrowed as
                # proof of the original row; retain an uncertain classification.
                row_ids[key] = None if key in row_ids else row_id

        def pending_states(sink: str) -> Iterator[PendingOutputState]:
            for envelope, required in self._pending_events.values():
                if sink not in required:
                    continue
                key = envelope.producer_seq, sink
                row_id = row_ids.get(key)
                location = self._pending_csv_locations.get(row_id) if row_id is not None else None
                uncertain = (key in row_ids and row_id is None) or (
                    location is not None and (location.path in self._uncertain_csv_paths
                        or (location.data_reported and location.sink_id != sink)))
                yield pending_output_state(
                    uncertain=uncertain,
                    data_written=location is not None and location.data_reported and location.sink_id == sink,
                    recovery_pending=(envelope.write_config.generation, sink) in self._csv_recovery_sinks)

        state_counts = {sink: build_sink_state_counts(counts["committed_count"], counts["failed_count"],
                                                     pending_states(sink)) for sink, counts in sinks.items()}
        state_reconciled = reconciled and all(
            sinks[sink]["accepted_count"] == sum(counts.values()) and all(n >= 0 for n in counts.values())
            for sink, counts in state_counts.items())
        return {"contract_version": "CSV_PERSISTENCE_OUTCOMES_V1", "coverage": "IN_MEMORY_REQUIRED_SINK_COUNTS",
                "accepted_event_count": accepted, "fully_committed_event_count": self._fully_committed_event_count,
                "failed_event_count": self._terminal_failed_event_count,
                "outstanding_event_count": len(self._pending_events), "sinks": sinks,
                "counts_reconciled": reconciled, "data_integrity_status": "NOT_EVALUATED",
                "current_state_contract": CURRENT_STATE_CONTRACT, "current_state_counts": state_counts,
                "current_state_counts_reconciled": state_reconciled}

    def _csv_storage_targets_locked(self, current: CSVWriteConfig) -> dict[tuple[int, str], Path]:
        targets = {(current.generation, sink): current.log_dir for sink in current.required_sinks}
        targets.update(self._csv_probe_manual_targets)
        if self._csv_active_probe is not None:
            generation, sink, directory, _ = self._csv_active_probe
            targets[(generation, sink)] = directory
        for envelope, sinks in self._pending_events.values():
            for sink in sinks:
                targets[(envelope.write_config.generation, sink)] = envelope.write_config.log_dir
        if self._csv_manual_recovery_required:
            # Disabling new writes does not resolve an already uncertain file.
            # Keep its original generation/destination visible to the monitor.
            for key, required in self._csv_probe_files.items():
                targets.setdefault(key, required["directory"])
        return targets

    @staticmethod
    def _new_csv_probe_state(generation: int, sink: str, directory: Path) -> dict[str, Any]:
        return {"sink_id": sink, "config_generation": generation,
                "destination_key": hashlib.sha256(str(directory).encode("utf-8")).hexdigest(),
                "probe_scope": "directory_only", "probe_status": "unknown", "probe_error": None,
                "probe_failure_count": 0, "last_probe_monotonic": None,
                "last_probe_success_monotonic": None, "next_probe_monotonic": 0.0,
                "retry_delay_sec": 1.0, "clock_domain": clock_domain_id(),
                "required_file_key": None, "file_check_scope": "not_checked", "file_check_error": None,
                "file_check_failure_count": 0, "manual_recovery_required": False,
                "pending_recovery_count": 0, "recovery_reason": None,
                "current_storage_availability": "unknown"}

    def _remember_csv_probe_file(self, sink: str, path: Path,
                                 identity: Optional[tuple[int, int]] = None) -> None:
        settings = getattr(self._writer_context, "settings", None)
        if settings is None:
            return  # Legacy direct file access has no running owner contract.
        key = settings.generation, sink
        with observed_csv_lock(self._runtime_lock, "runtime", "_remember_csv_probe_file", 5069):
            self._csv_probe_files[key] = {"path": path, "identity": identity, "directory": settings.log_dir}
            state = self._csv_storage_probes.get(key)
            if state is not None:
                if (state["probe_status"] == "blocked" or state["file_check_error"] is not None
                        or state["manual_recovery_required"]):
                    # Opening or confirming a file does not retry a failed
                    # directory/file probe or shorten its existing backoff.
                    state["current_storage_availability"] = "blocked"
                else:
                    state.update(current_storage_availability="unknown", next_probe_monotonic=0.0)

    def _check_csv_probe_file(self, key: tuple[int, str]) -> str:
        """Confirm access without appending, truncating or replacing the CSV."""
        required = self._csv_probe_files.get(key)
        if required is None:
            return "no_current_file"
        path, identity = required["path"], required["identity"]
        if identity is None:
            raise OSError("csv_file_initialization_unconfirmed")

        def file_identity(info: os.stat_result) -> tuple[int, int]:
            if not stat.S_ISREG(info.st_mode) or not info.st_ino:
                raise _CSVRecordUncertain("csv_probe_file_identity_unavailable")
            return info.st_dev, info.st_ino

        try:
            before = path.lstat()
            if file_identity(before) != identity:
                raise _CSVRecordUncertain("csv_probe_file_replaced")
            handle = path.open("r+b", buffering=0)
            try:
                opened = os.fstat(handle.fileno())
                if file_identity(opened) != identity:
                    raise _CSVRecordUncertain("csv_probe_opened_file_replaced")
                handle.read(1)
                after = os.fstat(handle.fileno())
                if (opened.st_size, opened.st_mtime_ns) != (after.st_size, after.st_mtime_ns):
                    raise _CSVRecordUncertain("csv_probe_file_changed_during_read")
            finally:
                try:
                    handle.close()
                except Exception as exc:
                    with observed_csv_lock(self._runtime_lock, "runtime", "_check_csv_probe_file", 5112):
                        if not handle.closed:
                            self._unclosed_csv_handles[id(handle)] = handle
                    raise _CSVRecordUncertain("csv_probe_close_unconfirmed") from exc
            current = path.lstat()
            if (file_identity(current) != identity
                    or (after.st_size, after.st_mtime_ns) != (current.st_size, current.st_mtime_ns)):
                raise _CSVRecordUncertain("csv_probe_file_changed_after_close")
        except (FileNotFoundError, _CSVRecordUncertain):
            with observed_csv_lock(self._runtime_lock, "runtime", "_check_csv_probe_file", 5121):
                self._uncertain_csv_paths.add(path)
                self._csv_manual_recovery_required = True
            raise
        return "existing_csv_identity_and_access"

    def _csv_storage_snapshot_locked(self, current: CSVWriteConfig) -> list[dict[str, Any]]:
        results = [dict(self._csv_storage_probes.get(key) or self._new_csv_probe_state(*key, directory))
                   for key, directory in self._csv_storage_targets_locked(current).items()]
        pending = {(item["config_generation"], item["sink_id"]): item["pending_count"]
                   for item in self._csv_pending_data_stages_locked()} if self._csv_recovery_sinks else {}
        for state in results:
            key = state["config_generation"], state["sink_id"]
            if key in self._csv_recovery_sinks:
                state.update(current_storage_availability="blocked", pending_recovery_count=max(1, pending.get(key, 0)),
                             recovery_reason="csv_data_write_failed")
        if self._csv_manual_recovery_required:
            for state in results:
                state.update(current_storage_availability="blocked", manual_recovery_required=True)
        return results

    def _refresh_csv_storage_probe(self) -> None:
        """One bounded directory probe on the existing writer, never on readers."""
        if not self.running:
            return
        with observed_csv_lock(self._config_lock, "config", "_refresh_csv_storage_probe", 5146):
            current = self._capture_write_config_locked()
        now = time.monotonic()
        with observed_csv_lock(self._runtime_lock, "runtime", "_refresh_csv_storage_probe", 5149):
            if self._csv_manual_recovery_required:
                return  # Unresolved probe/file ownership is not an access retry.
            targets = self._csv_storage_targets_locked(current)
            self._csv_probe_files = {key: value for key, value in self._csv_probe_files.items() if key in targets}
            self._csv_recovery_sinks.intersection_update(targets)
            self._csv_storage_probes = {key: self._csv_storage_probes.get(key)
                                       or self._new_csv_probe_state(*key, directory)
                                       for key, directory in targets.items()}
            # Reopening an old file can make its check due again immediately.
            # Among eligible destinations, check the least recently seen first.
            due = [(state["last_probe_monotonic"] if state["last_probe_monotonic"] is not None else -1.0, key)
                   for key, state in self._csv_storage_probes.items()
                   if now >= state["next_probe_monotonic"]]
            if not due:
                return
            _, key = min(due)
            state = dict(self._csv_storage_probes[key])
        error = file_error = None
        file_scope = "not_checked"
        try:
            with self._reserve_csv_output(128, probe=(*key, targets[key])):
                try:
                    _probe_storage_directory(targets[key])
                except RuntimeError:
                    with observed_csv_lock(self._runtime_lock, "runtime", "_refresh_csv_storage_probe", 5174):
                        self._csv_probe_manual_targets[key] = targets[key]
                        self._csv_manual_recovery_required = True
                    raise
        except Exception as exc:
            error = type(exc).__name__
        required = self._csv_probe_files.get(key)
        if error is None and not self._csv_needs_manual_recovery():
            try:
                with self._reserve_csv_output(128, probe=(*key, targets[key])):
                    file_scope = self._check_csv_probe_file(key)
            except Exception as exc:
                file_error = type(exc).__name__
        finished = time.monotonic()
        manual = self._csv_needs_manual_recovery()
        state.update(last_probe_monotonic=finished, probe_error=error,
                     probe_status="blocked" if error else "available",
                     required_file_key=(hashlib.sha256(str(required["path"]).encode("utf-8")).hexdigest()
                                        if required is not None else None),
                     file_check_scope=file_scope, file_check_error=file_error,
                     manual_recovery_required=manual,
                     current_storage_availability="blocked" if error or file_error or manual else "available")
        state["probe_failure_count"] += int(error is not None)
        state["file_check_failure_count"] += int(file_error is not None)
        if manual:
            state["next_probe_monotonic"] = None
        elif error or file_error:
            state["next_probe_monotonic"] = finished + state["retry_delay_sec"]
            state["retry_delay_sec"] = min(30.0, state["retry_delay_sec"] * 2)
        else:
            state.update(last_probe_success_monotonic=finished, retry_delay_sec=1.0,
                         next_probe_monotonic=finished + 1.0)
        with observed_csv_lock(self._runtime_lock, "runtime", "_refresh_csv_storage_probe", 5206):
            self._csv_storage_probes[key] = state
            self._csv_probe_failure_count += int(error is not None or file_error is not None)

    def _csv_pending_data_stages_locked(self) -> list[dict[str, Any]]:
        """In-memory data-stage clocks, independent of later evidence confirmation.

        The destination key identifies the admitted directory choices, not a
        successful open or the ultimately selected fallback file.
        """
        data_written = {
            (self._pending_row_events[row_id][1], location.sink_id)
            for row_id, location in self._pending_csv_locations.items()
            if (location.data_reported and location.path not in self._uncertain_csv_paths
                and row_id in self._pending_row_events)
        }
        stages: dict[tuple[int, str], dict[str, Any]] = {}
        for envelope, pending_sinks in self._pending_events.values():
            settings = envelope.write_config
            for sink in sorted(pending_sinks):
                if (envelope.producer_seq, sink) in data_written:
                    continue
                key = settings.generation, sink
                if key not in stages:
                    directories = str(settings.log_dir) + "\0" + str(settings.fallback_log_dir)
                    stages[key] = {
                        "sink_id": sink, "config_generation": settings.generation,
                        "configured_destination_key": hashlib.sha256(directories.encode("utf-8")).hexdigest(),
                        "pending_count": 0, "oldest_pending_monotonic": envelope.enqueued_monotonic,
                        "stage_due_monotonic": envelope.data_due_monotonic, "clock_domain": envelope.clock_domain,
                    }
                stage = stages[key]
                stage["pending_count"] += 1
                stage["oldest_pending_monotonic"] = min(stage["oldest_pending_monotonic"], envelope.enqueued_monotonic)
                stage["stage_due_monotonic"] = min(stage["stage_due_monotonic"], envelope.data_due_monotonic)
        return list(stages.values())

    def get_storage_pressure_samples(self) -> tuple[StoragePressureSample, ...]:
        """Join owner-published destinations and data stages without file I/O.

        Destination stages retain their own admitted deadlines. The shared
        CSV budget is repeated for max-occupancy evaluation, never summed.
        Evidence-only records consume that budget but age in the trace stage.
        """
        state = self.get_runtime_state()
        stages = {(s["config_generation"], s["sink_id"]): s for s in state["csv_pending_data_stages"]}
        thread = self.thread
        alive = thread is not None and thread.is_alive()
        limit = min(state["queue_maxsize"], CSV_PENDING_EVENT_LIMIT) if state["queue_maxsize"] > 0 else CSV_PENDING_EVENT_LIMIT
        samples = []
        for destination in state["csv_storage_destinations"]:
            key = destination["config_generation"], destination["sink_id"]
            stage = stages.get(key, {})
            probe = state["csv_probe_stage"]
            probe_bytes = 0
            oldest, due = stage.get("oldest_pending_monotonic"), stage.get("stage_due_monotonic")
            if probe is not None and (probe["config_generation"], probe["sink_id"]) == key:
                probe_bytes = state["csv_probe_workspace_bytes"]
                oldest = probe["started_monotonic"] if oldest is None else min(oldest, probe["started_monotonic"])
                due = probe["started_monotonic"] if due is None else min(due, probe["started_monotonic"])
            enabled = (key[0] == state["csv_config_generation"] and key[1] in state["csv_required_sinks"])
            samples.append(StoragePressureSample(
                key[1], key[0], destination["destination_key"], enabled,
                destination["current_storage_availability"], pending_count=stage.get("pending_count", 0),
                pending_bytes=probe_bytes,
                count_limit=limit, byte_limit=CSV_PENDING_PAYLOAD_BYTE_LIMIT,
                budget_pending_count=state["pending_event_count"], budget_pending_bytes=state["pending_payload_bytes"],
                pending_recovery=destination["pending_recovery_count"],
                oldest_pending_monotonic=oldest, stage_due_monotonic=due,
                clock_domain=stage.get("clock_domain", destination["clock_domain"]), writer_alive=alive,
                manual_recovery_required=destination["manual_recovery_required"],
                probe_status=destination["probe_status"], probe_checked_monotonic=destination["last_probe_monotonic"],
                last_probe_success_monotonic=destination["last_probe_success_monotonic"],
                last_error_code=destination["file_check_error"] or destination["probe_error"],
                output_counts=storage_output_counts(state["csv_persistence_outcomes"], key[1], scope="runtime_sink"),
            ))
        trace = self._persistence_trace
        for metadata in state["csv_sidecar_pending"]:
            samples.append(StoragePressureSample(
                "csv_v2_metadata", metadata["config_generation"], metadata["destination_key"],
                metadata["enabled"], "blocked", pending_recovery=1,
                oldest_pending_monotonic=metadata["oldest_pending_monotonic"],
                stage_due_monotonic=metadata["oldest_pending_monotonic"],
                clock_domain=metadata["clock_domain"], writer_alive=alive,
                pending_bytes=metadata.get("recovery_payload_bytes", 0), byte_limit=CSV_PENDING_PAYLOAD_BYTE_LIMIT,
                budget_pending_bytes=state["pending_payload_bytes"],
                manual_recovery_required=metadata["manual_recovery_required"],
                last_error_code=metadata.get("last_error"),
            ))
        if trace is not None:
            samples.append(trace.storage_pressure_sample(enabled=bool(state["csv_required_sinks"]), writer_alive=alive))
        return tuple(samples)

    def get_storage_failure_counts(self) -> dict[str, int | None]:
        trace = self._persistence_trace
        trace_failures = trace.snapshot()["failure_count"] if trace is not None else None
        with detail_lock("csv_failure_state_lock", self._storage_failure_counts_lock):
            return {"write_failure_count": self._csv_write_failure_count,
                    "processing_failure_count": self._processing_failure_count,
                    "metadata_failure_count": self._csv_sidecar_write_failure_count,
                    "trace_failure_count": trace_failures}

    def get_runtime_state(self) -> dict[str, Any]:
        with observed_csv_lock(self._config_lock, "config", "get_runtime_state", 5309):
            current_settings = self._capture_write_config_locked()
            auto_save = self.auto_save
            csv_v1_enabled = self.csv_v1_enabled
            log_path = str(self.active_log_dir)
            csv_v2_enabled = self.csv_v2_enabled
            csv_v2_operational_fields_enabled = self.csv_v2_operational_fields_enabled
            csv_v2_temperature_hardening_enabled = self.csv_v2_temperature_hardening_enabled
        queue_size = self.queue.qsize()
        queue_maxsize = self.queue.maxsize
        with observed_csv_lock(self._runtime_lock, "runtime", "get_runtime_state", 5319):
            drop_count = self._drop_count
            last_drop_at = self._last_drop_at
            last_enqueue_at = self._last_enqueue_at
            last_write_at = self._last_write_at
            payload_bytes_ema = self._payload_bytes_ema
            pending_event_count = len(self._pending_events)
            csv_storage_destinations = self._csv_storage_snapshot_locked(current_settings)
            csv_probe_failure_count = self._csv_probe_failure_count
            csv_sidecar_pending = [dict(item, enabled=(item["config_generation"] == current_settings.generation
                                  and "csv_v2" in current_settings.required_sinks and current_settings.sidecar_enabled))
                                  for item in self._csv_sidecar_pending.values()]
            csv_sidecar_write_failure_count = self._csv_sidecar_write_failure_count
            csv_metadata_read_unresolved_count = len(self._csv_metadata_read_failures)
            csv_metadata_read_unclosed_handle_count = sum(
                handle is not None and not handle.closed for handle in self._csv_metadata_read_failures.values())
            csv_prefix_read_unresolved_count = len(self._csv_prefix_read_failures)
            csv_prefix_read_unclosed_source_count = sum(
                handles is not None and any(handle is not None and not handle.closed for handle in handles)
                for handles in self._csv_prefix_read_failures.values())
            csv_probe_workspace_bytes = self._csv_probe_workspace_bytes
            probe = self._csv_active_probe
            csv_probe_stage = ({"config_generation": probe[0], "sink_id": probe[1], "started_monotonic": probe[3]}
                               if probe is not None else None)
            csv_pending_data_stages = self._csv_pending_data_stages_locked()
            pending_source_payload_bytes = self._pending_source_payload_bytes
            pending_processing_payload_bytes = self._pending_processing_payload_bytes
            processing_failure_count = self._processing_failure_count
            processing_failure_evidence_pending_count = len(self._pending_csv_failure_evidence)
            last_processing_failure_seq = self._last_processing_failure_seq
            last_processing_failure_reason = self._last_processing_failure_reason
            csv_write_failure_count = self._csv_write_failure_count
            last_csv_write_failure_reason = self._last_csv_write_failure_reason
            uncertain_csv_file_count = len(self._uncertain_csv_paths)
            unclosed_csv_handle_count = len(self._unclosed_csv_handles)
            csv_manual_recovery_required = self._csv_manual_recovery_required
            csv_evidence_pending_by_sink = {"csv_v1": 0, "csv_v2": 0}
            admission_summary = self._admission_ledger.snapshot()
            persistence_outcomes = self._csv_persistence_outcomes_locked()
            admission_summary.update(after_producer_seq=self._trace_start_seq,
                                     contract_version="CSV_ADMISSION_SUMMARY_V1", coverage="IN_MEMORY_RECEIPTS")
            for location in self._pending_csv_locations.values():
                if (location.data_reported and location.sink_id in csv_evidence_pending_by_sink
                        and location.path not in self._uncertain_csv_paths):
                    csv_evidence_pending_by_sink[location.sink_id] += 1
        now = time.time()
        queue_ratio = queue_size / queue_maxsize if queue_maxsize > 0 else 0.0
        writer_lag_sec = (now - last_write_at) if last_write_at is not None else None
        estimated_queue_bytes = int(queue_size * payload_bytes_ema) if payload_bytes_ema is not None else 0
        trace = self._persistence_trace
        return {
            "queue_size": queue_size,
            "queue_maxsize": queue_maxsize,
            "queue_ratio": queue_ratio,
            "drop_count": drop_count,
            "last_drop_at": last_drop_at,
            "last_enqueue_at": last_enqueue_at,
            "last_row_build_duration_ms": self._last_row_build_duration_ms,
            "last_csv_flush_duration_ms": self._last_csv_flush_duration_ms,
            "last_write_at": last_write_at,
            "writer_lag_sec": writer_lag_sec,
            "payload_bytes_ema": payload_bytes_ema,
            "estimated_queue_bytes": estimated_queue_bytes,
            "pending_event_count": pending_event_count,
            "csv_storage_destinations": csv_storage_destinations,
            "csv_config_generation": current_settings.generation,
            "csv_required_sinks": current_settings.required_sinks,
            "csv_probe_failure_count": csv_probe_failure_count,
            "csv_sidecar_pending": csv_sidecar_pending,
            "csv_sidecar_write_failure_count": csv_sidecar_write_failure_count,
            "csv_metadata_read_unresolved_count": csv_metadata_read_unresolved_count,
            "csv_metadata_read_unclosed_handle_count": csv_metadata_read_unclosed_handle_count,
            "csv_prefix_read_unresolved_count": csv_prefix_read_unresolved_count,
            "csv_prefix_read_unclosed_source_count": csv_prefix_read_unclosed_source_count,
            "csv_probe_workspace_bytes": csv_probe_workspace_bytes,
            "csv_probe_stage": csv_probe_stage,
            "csv_pending_data_stages": csv_pending_data_stages,
            "admission_summary": admission_summary,
            "csv_persistence_outcomes": persistence_outcomes,
            "csv_processing_failure_evidence_pending_count": processing_failure_evidence_pending_count,
            "pending_source_payload_bytes": pending_source_payload_bytes,
            "pending_processing_payload_bytes": pending_processing_payload_bytes,
            "pending_payload_bytes": pending_source_payload_bytes + pending_processing_payload_bytes,
            "processing_failure_count": processing_failure_count,
            "last_processing_failure_seq": last_processing_failure_seq,
            "last_processing_failure_reason": last_processing_failure_reason,
            "csv_write_failure_count": csv_write_failure_count,
            "last_csv_write_failure_reason": last_csv_write_failure_reason,
            "uncertain_csv_file_count": uncertain_csv_file_count,
            "unclosed_csv_handle_count": unclosed_csv_handle_count,
            "csv_manual_recovery_required": csv_manual_recovery_required,
            "csv_data_written_evidence_pending_count": sum(csv_evidence_pending_by_sink.values()),
            "csv_evidence_pending_by_sink": csv_evidence_pending_by_sink,
            "csv_row_evidence_contract": "CSV_ROW_BYTE_LOCATIONS_V1",
            "pending_payload_byte_limit": CSV_PENDING_PAYLOAD_BYTE_LIMIT,
            "persistence_trace": trace.snapshot() if trace is not None else None,
            "persistence_trace_coverage": "PRODUCER_AND_CONFIG_BOUNDARIES" if trace is not None else "NOT_EVALUATED",
            "buffer_size": self._buffer_size,
            "last_batch_size": self._last_batch_size,
            "running": self.running,
            "auto_save": auto_save,
            "csv_v1_enabled": csv_v1_enabled,
            "csv_v2_enabled": csv_v2_enabled,
            "csv_v2_operational_fields_enabled": csv_v2_operational_fields_enabled,
            "csv_v2_temperature_hardening_enabled": csv_v2_temperature_hardening_enabled,
            "log_path": log_path,
            "v2_4_operational": self.get_v2_4_operational_summary(),
        }

    def _loop(self) -> None:
        try:
            self._run_csv_loop()
        finally:
            trace = self._persistence_trace
            if trace is not None:
                released = False
                try:
                    released = trace.release_resources()
                finally:
                    if not released:
                        self._trace_boundary_failed = True
                        self._shutdown_flush_succeeded = False

    def _run_csv_loop(self) -> None:
        buffer: list[Tuple[list, datetime]] = []
        v2_buffer: list[Tuple[list, datetime]] = []
        batch_size = 20
        with observed_csv_lock(self._runtime_lock, "runtime", "_loop", 5432):
            if self._csv_next_flush_monotonic is None:
                self._csv_next_flush_monotonic = time.monotonic() + CSV_FLUSH_INTERVAL_SECONDS
        file_prefix = "Factory_Integrated_Log"
        v2_file_prefix = "Factory_Integrated_Log_v2"

        f_handle = None
        writer = None
        v2_handle = None
        v2_writer = None
        current_config_version = -1
        current_file_date: Optional[date] = None
        v1_file_timestamp: str | None = None
        v2_file_timestamp: str | None = None
        deferred_item: Optional[CSVEventEnvelope] = None
        settings = self._write_settings()
        self._writer_context.settings = settings
        auto_save, csv_v1_enabled, csv_v2_enabled = settings.auto_save, settings.v1_enabled, settings.v2_enabled
        self._begin_persistence_trace(settings)

        # A failed batch may start later than the row that named the open
        # file. Keep each sink's established name while its rows are pending.
        def open_v1(timestamp: datetime, *, drain: bool = False) -> Tuple[Optional[TextIO], Optional[_CSVWriter]]:
            nonlocal v1_file_timestamp
            suffix = v1_file_timestamp or self._filename_timestamp(timestamp)
            opener = self._open_v1_log_file_for_drain if drain else self._open_log_file
            handle, csv_writer = opener(suffix, prefix=file_prefix)
            if handle is not None:
                v1_file_timestamp = suffix
            return handle, csv_writer

        def open_v2(timestamp: datetime) -> Tuple[Optional[TextIO], Optional[_CSVWriter]]:
            nonlocal v2_file_timestamp
            suffix = v2_file_timestamp or self._filename_timestamp(timestamp)
            handle, csv_writer = self._open_v2_log_file(suffix, prefix=v2_file_prefix)
            if handle is not None:
                v2_file_timestamp = suffix
            return handle, csv_writer

        while True:
            decoded_sequence: Optional[int] = None
            row = None
            v2_row = None
            try:
                self._retry_csv_sidecar_if_due()
                self._refresh_csv_storage_probe()
                self._drain_csv_processing_failures()
                self._drain_admission_rejections()
                if self.running and self._persistence_trace is not None:
                    self._persistence_trace.probe_storage()
                item: Optional[FactoryData] = None
                envelope: Optional[CSVEventEnvelope] = None
                if deferred_item is not None:
                    envelope, deferred_item = deferred_item, None
                else:
                    try:
                        envelope = self.queue.get(timeout=0.2)
                    except queue.Empty:
                        pass

                if self._csv_needs_manual_recovery():
                    # Keep the next admitted envelope, but do not create a new
                    # file/contract to bypass uncertain ownership. The source
                    # collector is independent and can continue updating its cache.
                    if envelope is not None:
                        deferred_item = envelope
                    if not self.running:
                        break
                    time.sleep(0.2)
                    continue

                if envelope is not None and envelope.write_config.generation != current_config_version:
                    # Finish the old generation with its admitted settings,
                    # before adopting a later event's output contract.
                    switch_ready = True
                    if buffer:
                        if auto_save and (f_handle is None or writer is None):
                            f_handle, writer = open_v1(buffer[0][1], drain=True)
                        if auto_save and self._flush_buffer(writer, f_handle, buffer):
                            buffer.clear()
                            self._buffer_size = 0
                        else:
                            switch_ready = False
                            self.logger.warning("CSV v1 buffer retained during config change.")
                    if v2_buffer:
                        if auto_save and csv_v2_enabled and (v2_handle is None or v2_writer is None):
                            v2_handle, v2_writer = open_v2(v2_buffer[0][1])
                        if csv_v2_enabled and self._flush_v2_buffer(v2_writer, v2_handle, v2_buffer):
                            v2_buffer.clear()
                        else:
                            switch_ready = False
                            self.logger.warning("CSV v2 buffer retained during config change.")
                    if not switch_ready:
                        deferred_item = envelope
                        if not self.running:
                            break
                        time.sleep(0.2)
                        continue
                    self._close_file(f_handle)
                    self._close_v2_file(
                        v2_handle,
                        closeout_reason="config-change",
                    )
                    f_handle = None
                    writer = None
                    v2_handle = None
                    v2_writer = None
                    if self._csv_needs_manual_recovery():
                        deferred_item = envelope
                        if not self.running:
                            break
                        continue
                    current_file_date = None
                    v1_file_timestamp = v2_file_timestamp = None
                    settings = envelope.write_config
                    self._writer_context.settings = settings
                    current_config_version = settings.generation
                    auto_save = settings.auto_save
                    csv_v1_enabled, csv_v2_enabled = settings.v1_enabled, settings.v2_enabled

                if envelope is not None:
                    self._record_trace_config(envelope)
                    if not self._record_csv_admission(envelope):
                        deferred_item = envelope
                        if not self.running:
                            break
                        time.sleep(0.2)
                        continue
                    decoded_sequence = envelope.producer_seq
                    item = self._decode_csv_event(envelope)
                    if item is None:
                        continue  # Explicit failure; drain later events even during stop.

                if item is None:
                    if not self.running:
                        break
                else:
                    # A decoded item exists only when its admitted envelope exists.
                    assert envelope is not None
                    timestamp = self._parse_timestamp(item)
                    if not auto_save:
                        continue

                    item_file_date = self._log_file_date(timestamp)
                    if current_file_date is not None and item_file_date != current_file_date:
                        rollover_ready = True
                        if buffer:
                            if f_handle is None or writer is None:
                                f_handle, writer = open_v1(buffer[0][1], drain=True)
                            if self._flush_buffer(writer, f_handle, buffer):
                                buffer.clear()
                                self._buffer_size = 0
                            else:
                                rollover_ready = False
                                self.logger.warning(
                                    "CSV v1 daily rollover delayed because pending rows could not be flushed."
                                )
                        if v2_buffer:
                            if csv_v2_enabled and (v2_handle is None or v2_writer is None):
                                v2_handle, v2_writer = open_v2(v2_buffer[0][1])
                            if csv_v2_enabled and self._flush_v2_buffer(v2_writer, v2_handle, v2_buffer):
                                v2_buffer.clear()
                            else:
                                rollover_ready = False
                                self.logger.warning(
                                    "CSV v2 daily rollover delayed because pending rows could not be flushed."
                                )
                        if rollover_ready:
                            self._close_file(f_handle)
                            self._close_v2_file(
                                v2_handle,
                                closeout_reason="daily-rollover",
                            )
                            f_handle = None
                            writer = None
                            v2_handle = None
                            v2_writer = None
                            if self._csv_needs_manual_recovery():
                                deferred_item = envelope
                                if not self.running:
                                    break
                                continue
                            self.logger.info(
                                "CSV daily rollover completed: %s -> %s",
                                current_file_date.isoformat(),
                                item_file_date.isoformat(),
                            )
                            current_file_date = None
                            v1_file_timestamp = v2_file_timestamp = None
                        else:
                            if not self.running:
                                deferred_item = envelope
                                self._buffer_size = len(buffer)
                                break
                            deferred_item = envelope
                            self._buffer_size = len(buffer)
                            time.sleep(0.2)
                            continue

                    row = self._build_row(item, timestamp)
                    v2_row = None
                    if csv_v2_enabled:
                        self._sample_seq += 1
                        v2_row = self._build_v2_row(
                            item,
                            timestamp,
                            datetime.now().astimezone(),
                            self._sample_seq,
                            row,
                        )

                    if csv_v1_enabled and (f_handle is None or writer is None):
                        f_handle, writer = open_v1(timestamp)
                    if csv_v2_enabled and (v2_handle is None or v2_writer is None):
                        v2_handle, v2_writer = open_v2(timestamp)
                    if current_file_date is None:
                        current_file_date = item_file_date

                    if csv_v1_enabled:
                        self._bind_pending_row(row, envelope, "csv_v1")
                        buffer.append((row, timestamp))
                    if v2_row is not None:
                        self._bind_pending_row(v2_row, envelope, "csv_v2")
                        v2_buffer.append((v2_row, timestamp))
                    self._buffer_size = len(buffer)

                    # The buffers now own the row values. Release the decoded
                    # input and formatting-only strings before a same-iteration
                    # flush competes for their memory reservation.
                    item = row = v2_row = None
                    self._finish_csv_decode(decoded_sequence)
                    decoded_sequence = None

                now = time.monotonic()
                with observed_csv_lock(self._runtime_lock, "runtime", "_loop", 5666):
                    next_flush = self._csv_next_flush_monotonic
                pending_rows = len(buffer) + len(v2_buffer)
                if pending_rows and (pending_rows >= batch_size or (next_flush is not None and now >= next_flush)):
                    if buffer and auto_save and (not f_handle or not writer):
                        f_handle, writer = open_v1(buffer[0][1], drain=True)

                    if buffer and auto_save and self._flush_buffer(writer, f_handle, buffer):
                        buffer.clear()
                        self._buffer_size = 0
                    elif not auto_save:
                        buffer.clear()
                        self._buffer_size = 0
                    elif buffer:
                        self.logger.warning("CSV v1 buffer retained because v1 writer is unavailable.")
                    if v2_buffer:
                        if auto_save and csv_v2_enabled and (not v2_handle or not v2_writer):
                            v2_handle, v2_writer = open_v2(v2_buffer[0][1])
                        if auto_save and csv_v2_enabled and self._flush_v2_buffer(v2_writer, v2_handle, v2_buffer):
                            v2_buffer.clear()
                        elif auto_save and csv_v2_enabled:
                            self.logger.warning("CSV v2 buffer retained because v2 writer is unavailable.")
                        else:
                            self._runtime_write_failure_observed = True
                            self.logger.warning(
                                "CSV v2 buffer dropped after persistence was disabled; clean shutdown will be rejected."
                            )
                            v2_buffer.clear()
                    with observed_csv_lock(self._runtime_lock, "runtime", "_loop", 5694):
                        self._csv_next_flush_monotonic = now + CSV_FLUSH_INTERVAL_SECONDS
            except CSVOutputBudgetExceeded:
                if envelope is not None:
                    self._record_csv_processing_failure(envelope, "csv_row_byte_limit")
            except Exception as exc:
                self.logger.error("Error in CSV logger loop: %s", exc)
                if envelope is not None and envelope.write_config.generation != current_config_version:
                    # The old generation failed before this event was adopted.
                    # Retain the same immutable event for the next handoff.
                    deferred_item = envelope
                if item is not None and current_file_date is not None:
                    try:
                        item_file_date = self._log_file_date(self._parse_timestamp(item))
                    except Exception:
                        item_file_date = current_file_date
                    if item_file_date != current_file_date and deferred_item is None:
                        deferred_item = envelope
                        self.logger.warning(
                            "CSV daily rollover delayed because flush raised an exception. "
                            "Current row deferred to preserve daily file boundary."
                        )
                self._close_file(f_handle)
                self._close_v2_file(
                    v2_handle,
                    closeout_reason="runtime-error",
                )
                f_handle, writer = None, None
                v2_handle, v2_writer = None, None
                if not buffer:
                    v1_file_timestamp = None
                if not v2_buffer:
                    v2_file_timestamp = None
                self._buffer_size = len(buffer)
                if buffer:
                    current_file_date = self._log_file_date(buffer[0][1])
                elif v2_buffer:
                    current_file_date = self._log_file_date(v2_buffer[0][1])
                else:
                    current_file_date = None
                time.sleep(0.5)
            finally:
                item = envelope = row = v2_row = None
                self._finish_csv_decode(decoded_sequence)

        shutdown_flush_succeeded = (not self._runtime_write_failure_observed and self._processing_failure_count == 0
                                    and not self._csv_needs_manual_recovery())
        if buffer:
            try:
                if auto_save and (f_handle is None or writer is None):
                    f_handle, writer = open_v1(buffer[0][1], drain=True)
                if self._flush_final_csv_batch(self._flush_buffer, writer, f_handle, buffer):
                    buffer.clear()
                else:
                    shutdown_flush_succeeded = False
                    self.logger.warning("CSV v1 final flush failed because writer is unavailable.")
            except Exception as exc:
                shutdown_flush_succeeded = False
                self.logger.warning("CSV v1 final flush failed: %s", exc)
        if v2_buffer:
            try:
                if csv_v2_enabled and (v2_handle is None or v2_writer is None):
                    v2_handle, v2_writer = open_v2(v2_buffer[0][1])
                if self._flush_final_csv_batch(self._flush_v2_buffer, v2_writer, v2_handle, v2_buffer):
                    v2_buffer.clear()
                else:
                    shutdown_flush_succeeded = False
                    self.logger.warning("CSV v2 final flush failed because writer is unavailable.")
            except Exception as exc:
                shutdown_flush_succeeded = False
                self.logger.warning("CSV v2 final flush failed: %s", exc)
        if deferred_item is not None:
            if self._csv_needs_manual_recovery():
                shutdown_flush_succeeded = False
                self.logger.warning("CSV deferred row retained because file ownership requires manual recovery.")
            elif buffer or v2_buffer:
                shutdown_flush_succeeded = False
                self.logger.warning(
                    "CSV deferred shutdown row was not written because previous-day final flush failed."
                )
            elif deferred_item.write_config.auto_save:
                self._close_file(f_handle)
                if not self._close_v2_file(
                    v2_handle,
                    closeout_reason="daily-rollover",
                    finalize_closeout=shutdown_flush_succeeded,
                ):
                    shutdown_flush_succeeded = False
                f_handle, writer = None, None
                v2_handle, v2_writer = None, None
                deferred_data = None
                deferred_sequence = deferred_item.producer_seq
                try:
                    settings = deferred_item.write_config
                    self._writer_context.settings = settings
                    csv_v1_enabled, csv_v2_enabled = settings.v1_enabled, settings.v2_enabled
                    self._record_trace_config(deferred_item)
                    if not self._record_csv_admission(deferred_item):
                        raise RuntimeError("CSV deferred admission evidence is unavailable")
                    deferred_data = self._decode_csv_event(deferred_item)
                    if deferred_data is None:
                        raise RuntimeError("CSV deferred decode failed")
                    timestamp = self._parse_timestamp(deferred_data)
                    row = self._build_row(deferred_data, timestamp)
                    if csv_v1_enabled:
                        self._bind_pending_row(row, deferred_item, "csv_v1")
                        f_handle, writer = self._open_log_file(
                            self._filename_timestamp(timestamp),
                            prefix=file_prefix,
                        )
                        if self._flush_buffer(writer, f_handle, [(row, timestamp)]):
                            self.logger.info("CSV deferred shutdown v1 row handled after final rollover flush.")
                        else:
                            shutdown_flush_succeeded = False
                            self.logger.warning("CSV deferred shutdown v1 row was not written.")
                    if csv_v2_enabled:
                        self._sample_seq += 1
                        v2_row = self._build_v2_row(
                            deferred_data,
                            timestamp,
                            datetime.now().astimezone(),
                            self._sample_seq,
                            row,
                        )
                        self._bind_pending_row(v2_row, deferred_item, "csv_v2")
                        v2_handle, v2_writer = self._open_v2_log_file(
                            self._filename_timestamp(timestamp),
                            prefix=v2_file_prefix,
                        )
                        if self._flush_v2_buffer(v2_writer, v2_handle, [(v2_row, timestamp)]):
                            self.logger.info("CSV deferred shutdown v2 row handled after final rollover flush.")
                        else:
                            shutdown_flush_succeeded = False
                            self.logger.warning("CSV deferred shutdown v2 row was not written.")
                except CSVOutputBudgetExceeded:
                    shutdown_flush_succeeded = False
                    self._record_csv_processing_failure(deferred_item, "csv_row_byte_limit")
                except Exception as exc:
                    shutdown_flush_succeeded = False
                    self.logger.warning("CSV deferred shutdown row write failed: %s", exc)
                finally:
                    deferred_data = deferred_item = row = v2_row = None
                    self._finish_csv_decode(deferred_sequence)
        self._finish_csv_decode(None)
        self._buffer_size = 0
        with observed_csv_lock(self._runtime_lock, "runtime", "_loop", 5839):
            if self._pending_events or self._processing_failure_count:
                shutdown_flush_succeeded = False
        if not self._close_file(f_handle):
            shutdown_flush_succeeded = False
        if not self._close_v2_file(
            v2_handle,
            closeout_reason="shutdown",
            finalize_closeout=shutdown_flush_succeeded,
        ):
            shutdown_flush_succeeded = False
        if not self._finalize_deferred_observation_closeouts(safe=shutdown_flush_succeeded):
            shutdown_flush_succeeded = False
        if (
            csv_v2_enabled
            and settings.sidecar_enabled
            and self._finalize_spot_image_manifest_on_stop
        ):
            if not self._write_spot_image_fact_final_manifest_safely():
                shutdown_flush_succeeded = False
        elif csv_v2_enabled and settings.sidecar_enabled:
            self.logger.warning(
                "Skipped SPOT image fact final manifest because image capture did not drain."
            )
        if not self._finish_persistence_trace(data_closeout_succeeded=shutdown_flush_succeeded):
            shutdown_flush_succeeded = False
        self._shutdown_flush_succeeded = (shutdown_flush_succeeded and not self._runtime_write_failure_observed
                                           and not self._csv_needs_manual_recovery() and not self._csv_sidecar_pending)
        del self._writer_context.settings
        self.logger.info("CSV logger thread stopped.")


logger_service = CSVLoggerService(require_runtime_manifest_state=True)
