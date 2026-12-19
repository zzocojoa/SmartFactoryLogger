import asyncio
import sys
import os
import stat
import secrets
from pathlib import Path
from typing import Annotated, Optional

# Important: Add the directory containing the 'backend' folder to sys.path
# This ensures that 'from backend.Observability...' works in all environments.
current_dir = Path(__file__).resolve().parent
project_root = current_dir.parent
if str(project_root) not in sys.path:
    sys.path.insert(0, str(project_root))

from fastapi import FastAPI, Header, HTTPException, Query, Request
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import FileResponse, JSONResponse, Response
from pydantic import BaseModel, Field
from contextlib import asynccontextmanager
import atexit
from datetime import datetime, timezone
import base64
import json
import logging
import ipaddress
import math
import re
from logging.handlers import RotatingFileHandler
import time
import contextvars
import queue
from logging.handlers import QueueHandler, QueueListener
from pythonjsonlogger import jsonlogger
import uuid
from urllib.parse import urlsplit

trace_id_var: contextvars.ContextVar[str] = contextvars.ContextVar("trace_id", default="")

class CustomJsonFormatter(jsonlogger.JsonFormatter):
    def add_fields(self, log_record, record, message_dict):
        super().add_fields(log_record, record, message_dict)
        if hasattr(record, "trace_id"):
            log_record["trace_id"] = record.trace_id
        # Process-local synchronization objects must never enter JSON output.
        log_record.pop("_shutdown_log_ack", None)

class TraceIDFilter(logging.Filter):
    def filter(self, record):
        record.trace_id = trace_id_var.get()
        return True

class SafeRotatingFileHandler(RotatingFileHandler):
    """
    RotatingFileHandler that catches PermissionError/OSError during rollover (common on Windows)
    and continues logging to the same file instead of crashing.
    """
    def emit(self, record):
        ack = getattr(record, "_shutdown_log_ack", None)
        try:
            super().emit(record)
        except Exception:
            if ack is not None:
                ack["failed"] = True
            raise
        finally:
            if ack is not None:
                # StreamHandler.emit includes flush. A swallowed write/flush
                # exception is recorded by handleError before acknowledging.
                ack["done"].set()

    def handleError(self, record):
        ack = getattr(record, "_shutdown_log_ack", None)
        if ack is not None:
            ack["failed"] = True
        super().handleError(record)

    def doRollover(self):
        try:
            super().doRollover()
        except (PermissionError, OSError) as e:
            # If rotation fails (file locked), reopen the current file and continue
            # The file will grow larger than maxBytes, but we avoid a crash.
            # We can log a localized error to stderr or just ignore it.
            try:
                if self.stream is None:
                    self.stream = self._open()
            except Exception:
                pass
import socket
import subprocess
import tempfile
import threading
import traceback
import time
import uvicorn
from typing import Any, Callable, NamedTuple, TypedDict

# Import Service Layer using absolute imports
from backend.Observability.csv_lock_trace import close_csv_lock_trace, csv_lock_trace_session
from backend.Observability.persistence_timing import close_persistence_timing, persistence_timing_session
from backend.Observability.health_detail import TIMING_HEADER as DETAIL_TIMING_HEADER, capture_health_detail
from backend.FacilityData.operator_metadata import operator_metadata_store
from backend.FacilityData.schemas import (
    FactoryData,
    FactoryDataHistoryResponse,
    OperatorMetadata,
    OperatorMetadataUpdate,
)
from backend.FacilityData.service import PLCService, plc_service
from backend.FacilityData.shutdown_evidence import ShutdownEvidenceAttempt
from backend.FacilityData.repository import logger_service
from backend.Observability.metrics_logger import comm_metrics_logger_service
from backend.Observability.memory_service import estimate_size_bytes, memory_service
from backend.Observability.service import observability_service
from backend.Observability.health_timing import (
    ENTRY_TIMING_HEADER, HealthTiming, TIMING_HEADER, capture_plc_health_waits, start_health_entry_timing, start_health_timing,
)
from backend.Observability.image_timing import IMAGE_TIMING_HEADER, start_image_timing
from backend.Observability.health_clock import capture_health_clock
from backend.Observability.poll_schedule_timing import snapshot_poll_schedule
from backend.Observability.spot_device_timing import CURSOR_HEADER, snapshot as snapshot_spot_device_timing
from backend.Configuration.Configuration_DB_Manager import config_manager
from backend.launcher_policy import is_embedded_electron
from backend.Configuration.Configuration_Logic_Layout import (
    delete_layout_slot,
    get_active_layout,
    get_layout_meta,
    list_layouts,
    restore_layout_backup,
    restore_layout_slot,
    save_layout_slot
)
from backend.Configuration.service import (
    apply_pending_config,
    clear_pending_config,
    get_config_snapshot,
    set_override_enabled,
    update_config,
    restore_defaults,
    restore_backup,
)
from backend.Configuration.Configuration_Logic_Sync import config_sync_agent
from backend.Configuration.Configuration_Logic_Watch import config_watch_service
from backend.Configuration.Configuration_Structure import ConfigUpdate, OverrideToggle, SettingsConfig
from backend.FacilityData.drivers import spot_api as spot_control, spot_live_delivery
from backend.Observability.Observability_Logic_Verification import compare_with_reference
from backend import config
from backend.core import ai_tools_dispatcher
from backend.version import get_runtime_info

class ConnectionTarget(BaseModel):
    ip: str | None = None
    port: int | None = None
    url: str | None = None


class ConnectionTestPayload(BaseModel):
    extruder: ConnectionTarget | None = None
    ls_plc: ConnectionTarget | None = None
    spot: ConnectionTarget | None = None


class PathCheckItem(BaseModel):
    key: str
    path: str


class PathHealthRequest(BaseModel):
    paths: list[PathCheckItem]


class PathCreateRequest(BaseModel):
    path: str


class FolderBrowseRequest(BaseModel):
    initial_dir: str | None = None
    title: str | None = None


class VerificationCompareRequest(BaseModel):
    reference_csv_path: str
    sample_count: int = 50
    interval_sec: float | None = None


class SpotActuatorRequest(BaseModel):
    step: int


class ShutdownRequest(BaseModel):
    reason: str | None = None


class ControlHealthResponse(BaseModel):
    running: bool
    backend_process_id: int
    backend_generation_id: str
    backend_session_id: str
    started_at: str
    image_capture_shutdown: dict[str, Any] = Field(default_factory=dict)
    shutdown_evidence: dict[str, Any] = Field(default_factory=dict)


class FrontendErrorPayload(BaseModel):
    time: float
    type: str
    message: str
    detail: str | None = None
    stack: str | None = None


class ObservabilityExportRequest(BaseModel):
    include_errors: bool = True
    front_errors: list[FrontendErrorPayload] | None = None
    tolerance_abs: dict[str, float] | None = None
    tolerance_pct: dict[str, float] | None = None


class MemoryExportRequest(BaseModel):
    frontend: dict[str, Any] | None = None


class SnapshotRequest(BaseModel):
    image_base64: str
    name: str | None = None
    format: str | None = None


class LayoutSaveRequest(BaseModel):
    layout: dict[str, dict[str, Any]]
    cols: str | int | None = None
    version: str | None = None


class LayoutSlotSaveRequest(BaseModel):
    name: str
    layout: dict[str, dict[str, Any]]
    cols: str | int | None = None
    version: str | None = None
    slot_id: str | None = None


class LayoutSlotRestoreRequest(BaseModel):
    slot_id: str



class LayoutSlotDeleteRequest(BaseModel):
    slot_id: str



_lock_fd = None
_lock_path: Path | None = None
_log_dir: Path | None = None
_app_start_time = time.time()
_app_started_at_iso = datetime.now(timezone.utc).isoformat(timespec="seconds")
_app_session_id = uuid.uuid4().hex[:12]
_backend_generation_id = os.environ.get("SFL_BACKEND_GENERATION_ID", "") or _app_session_id
_shutdown_evidence_lock = threading.Lock()
_shutdown_evidence_status: dict[str, dict[str, Any]] = {}
_shutdown_evidence_attempts: dict[str, ShutdownEvidenceAttempt] = {}
# Evidence is ancillary: do not extend any existing service/transport timeout.
# Each pending receipt gets at most this much additional observation time.
_SHUTDOWN_EVIDENCE_WAIT_SEC = 1.0
_stats_lock = threading.Lock()
_stats_total_requests = 0
_stats_total_latency_ms = 0.0
_stats_last_latency_ms: int | None = None
_stats_last_path: str | None = None
_stats_last_status: int | None = None
_stats_last_time: float | None = None
_stats_error_count = 0
_last_observability_export_path: Path | None = None
_last_memory_export_path: Path | None = None
_access_log_lock = threading.Lock()
_quiet_access_state: dict[tuple[str, str, int], dict[str, float | int]] = {}
_QUIET_ACCESS_PATHS = {
    "/api/spot/image.jpg",
    "/api/spot/live_image.jpg",
    "/api/data",
    "/health",
    "/stats",
    "/api/observability/export/latest",
    "/api/memory/state",
    "/api/memory/details",
    "/api/memory/export/latest",
    "/api/memory/gc",
    "/api/memory/profiler/start",
    "/api/memory/profiler/stop",
    "/api/config",
    "/api/config/central-status",
    "/api/config/verify-password",
    "/api/logs/comm-metrics",
    "/api/spot/config",
    "/api/control/path-health",
}
_QUIET_ACCESS_PREFIXES = (
    "/assets/",
    "/api/layouts/client/",
)
_ACCESS_LOG_SAMPLE_SEC = 5.0

_INVALID_PATH_CHARS = set('<>:"|?*')
_NETWORK_WARN_MS = 200
_SPOT_IMAGE_PATH = "/api/spot/image.jpg"
_SPOT_LIVE_IMAGE_PATH = "/api/spot/live_image.jpg"
_SPOT_IMAGE_PATHS = {_SPOT_IMAGE_PATH, _SPOT_LIVE_IMAGE_PATH}
_SPOT_PAYLOAD_REJECTION_CODES = {"invalid-image-html", "invalid-image-payload", "empty-body"}
_SPOT_FOCUS_CONFIG_ERROR = "SPOT_FOCUS_URL is not configured"
_SPOT_IMAGE_AT_HEADER = "X-Spot-Image-At"
_SPOT_IMAGE_SOURCE_HEADER = "X-Spot-Image-Source"
_SPOT_IMAGE_LATENCY_HEADER = "X-Spot-Image-Latency-Ms"
_SPOT_IMAGE_AGE_HEADER = "X-Spot-Image-Age-Ms"
_SPOT_IMAGE_PROFILE_HEADER = "X-Spot-Image-Profile"
_SPOT_IMAGE_TRANSPORT_HEADER = "X-Spot-Image-Transport"
_SPOT_INTERNAL_TEMPERATURE_HEADER = "X-Spot-Internal-Temperature"
_SPOT_INTERNAL_TEMPERATURE_AT_HEADER = "X-Spot-Internal-Temperature-At"
_SPOT_INTERNAL_TEMPERATURE_STATUS_HEADER = "X-Spot-Internal-Temperature-Status"


def _finite_float(value: Any) -> float | None:
    if isinstance(value, bool):
        return None
    try:
        parsed = float(value)
    except (TypeError, ValueError):
        return None
    return parsed if math.isfinite(parsed) else None


def _spot_internal_temperature_headers() -> dict[str, str]:
    try:
        diagnostics = spot_control.get_spot_internal_temperature_diagnostics()
        raw_status = diagnostics.get("internal_temperature_cache_status")
        status = str(raw_status or "missing").strip().lower() or "missing"
        headers = {_SPOT_INTERNAL_TEMPERATURE_STATUS_HEADER: status}
        if status != "ok":
            return headers

        temperature = _finite_float(diagnostics.get("internal_temperature"))
        measured_at = _finite_float(diagnostics.get("internal_temperature_at"))
        if temperature is None or measured_at is None or measured_at <= 0.0:
            headers[_SPOT_INTERNAL_TEMPERATURE_STATUS_HEADER] = "missing"
            return headers

        headers[_SPOT_INTERNAL_TEMPERATURE_HEADER] = f"{temperature:.3f}"
        headers[_SPOT_INTERNAL_TEMPERATURE_AT_HEADER] = str(int(measured_at * 1000))
        return headers
    except Exception as exc:
        _logger.warning(
            "SPOT internal temperature metadata unavailable",
            extra={"error_type": exc.__class__.__name__},
        )
        return {_SPOT_INTERNAL_TEMPERATURE_STATUS_HEADER: "error"}


def _url_host(url: str) -> str | None:
    try:
        host = urlsplit(url).hostname
    except ValueError:
        return None
    if host is None:
        return None
    return host.strip() or None


def _spot_focus_diagnostics() -> dict[str, Any]:
    focus_url = str(config.SPOT_FOCUS_URL or "").strip()
    actuator_url = str(config.SPOT_ACTUATOR_URL or "").strip()
    spot_ip = str(config.SPOT_IP or "").strip()
    actuator_ip = str(config.SPOT_ACTUATOR_IP or "").strip()
    focus_host = _url_host(focus_url)
    actuator_host = _url_host(actuator_url)
    return {
        "focus_points_to_spot_ip": focus_host == spot_ip if focus_host and spot_ip else None,
        "focus_points_to_actuator_ip": focus_host == actuator_ip if focus_host and actuator_ip else None,
        "actuator_url_points_to_actuator_ip": actuator_host == actuator_ip if actuator_host and actuator_ip else None,
    }


_SPOT_PUBLIC_DIAGNOSTIC_FIELDS = frozenset({
    "image_status", "image_source", "failure_count", "last_error_at", "last_error_code", "last_success_at",
    "image_request_policy_version", "image_refresh_interval_sec_effective",
    "snapshot_image_refresh_interval_sec_effective", "live_image_refresh_interval_sec_effective",
    "live_image_max_fps_effective", "image_cache_present", "image_cache_fresh", "live_image_cache_fresh",
    "image_cache_age_ms", "image_refresh_in_flight", "image_accepting_requests", "image_preparation_pending",
    "image_preparation_in_flight", "image_downstream_request_count", "image_snapshot_downstream_request_count",
    "image_live_downstream_request_count", "image_upstream_request_count", "image_http_dispatch_count",
    "image_storage_suppressed_task_count", "image_cache_hit_count", "image_singleflight_leader_count",
    "image_upstream_dispatch", "image_upstream_suppressed", "suppression_reason", "retry_after_sec",
    "image_coalesced_waiter_count", "image_refresh_success_count", "image_refresh_failure_count",
    "image_cache_clock_anomaly_count", "image_last_upstream_started_at", "image_last_upstream_completed_at",
    "image_url_configured", "diagnostics_refresh_interval_sec_effective", "diagnostics_refresh_in_flight",
    "diagnostics_sweep_started_count", "diagnostics_upstream_request_count", "diagnostics_http_dispatch_count",
    "diagnostic_dispatch_attempt_count", "image_dispatch_attempt_count", "pre_dispatch_suppressed_count",
    "diagnostics_storage_suppressed_request_count", "diagnostics_storage_suppressed_poll_count",
    "diagnostics_suppressed_poll_count", "diagnostics_inflight_suppressed_count", "diagnostics_last_started_at",
    "diagnostics_last_completed_at", "temperature_url_configured", "temperature_cache_status",
    "temperature_cache_age_sec", "temperature_last_success_at", "temperature_last_error_at",
    "temperature_last_error_code", "temperature_last_upstream_status", "spot_poll_seq", "spot_observation_seq",
    "spot_poll_status", "spot_raw_validity", "spot_source_freshness", "temperature_status_shadow",
    "spot_temperature_effective_c", "spot_temperature_observed_c", "spot_value_age_ms", "spot_snapshot_age_ms",
    "spot_poll_freshness_threshold_sec", "spot_cache_expiry_threshold_sec", "cache_fallback_allowed",
    "internal_temperature", "internal_temperature_at", "internal_temperature_cache_status",
    "internal_temperature_cache_age_sec", "internal_temperature_last_error_code",
    "request_budget_policy_version", "request_budget_target_max_per_sec", "request_budget_image_max_per_sec",
    "request_budget_temperature_max_per_sec", "request_budget_internal_temperature_max_per_sec",
    "request_budget_diagnostics_max_per_sec", "request_budget_total_background_max_per_sec",
    "request_budget_within_target", "source_port_transport_started_count", "source_port_transport_success_count",
    "source_port_transport_failure_count", "source_port_bind_collision_count",
    "source_port_bind_retry_exhaustion_count", "source_port_transport_pending_count",
})

_SPOT_PUBLIC_JOURNAL_FIELDS = frozenset({
    "schema_version", "retention_policy", "event_count_total", "event_count_retained", "event_drop_count",
    "failure_count_total", "failure_count_retained", "failure_drop_count", "pre_dispatch_suppressed_count",
    "active_request_count", "accepting_persistence", "invalid_transition_count", "write_failure_count",
    "persist_queue_drop_count", "routine_drop_count", "successful_terminal_drop_count", "failure_terminal_drop_count",
    "pending_persist_count", "last_write_error_class", "last_write_success_at_utc", "last_write_duration_ms",
    "rotation_count", "journal_instance_id", "recovered_event_count", "recovered_failure_count",
    "recovered_incomplete_request_count", "recovered_incomplete_synthesized_count", "recovery_invalid_line_count",
    "recovery_truncated_byte_count", "recovery_repaired_newline_count", "recovery_skipped_byte_count",
    "state_counts", "outcome_counts", "recent_events", "failure_events",
})


def _spot_public_diagnostics() -> dict[str, Any]:
    """Expose status without returning upstream addresses or response bodies."""
    from backend.FacilityData.spot_diagnostics import DIAGNOSTICS_CAPTURE_STATUSES, parse_diagnostics_field_status

    diagnostics = spot_control.get_spot_diagnostics()
    public = {key: value for key, value in diagnostics.items()
              if key in _SPOT_PUBLIC_DIAGNOSTIC_FIELDS
              and (value is None or type(value) in (bool, int, float)
                   or (isinstance(value, str) and re.fullmatch(r"[A-Za-z0-9_.-]{1,80}", value)))}
    journal = diagnostics.get("diagnostic_request_journal")
    if isinstance(journal, dict) and "schema_version" in journal:
        # The journal validates event fields at creation and recovery.
        public["diagnostic_request_journal"] = {
            key: value for key, value in journal.items() if key in _SPOT_PUBLIC_JOURNAL_FIELDS
        }
    sweep = diagnostics.get("latest_diagnostic_sweep")
    if isinstance(sweep, dict):
        capture = sweep.get("capture_status")
        public["latest_diagnostic_sweep"] = {
            "capture_status": capture if isinstance(capture, str) and capture in DIAGNOSTICS_CAPTURE_STATUSES else None,
            "field_status": parse_diagnostics_field_status(sweep.get("field_status")),
        }
    return public


def _spot_focus_response(result: dict[str, Any]) -> dict[str, Any]:
    before_readback = result.get("current")
    target_value = result.get("new")
    after_readback = result.get("after_readback")
    if after_readback is None:
        after_readback = result.get("readback")
    if after_readback is None:
        after_readback = result.get("verified")
    response = dict(result)
    response["diagnostics"] = {
        **_spot_focus_diagnostics(),
        "before_readback": before_readback,
        "target_value": target_value,
        "after_readback": after_readback,
        "readback_verified": after_readback == target_value
        if after_readback is not None and target_value is not None
        else None,
    }
    return response


def _lifecycle_log_fields() -> str:
    return f"session={_app_session_id} pid={os.getpid()} started_at={_app_started_at_iso}"


_EMBEDDED_STARTUP_PROGRESS_PREFIX = "SFL_STARTUP_PROGRESS "
_EMBEDDED_STARTUP_PROGRESS_TOKEN_PATTERN = re.compile(r"^[0-9a-f]{64}$")
_EMBEDDED_STARTUP_PROGRESS_STAGES = frozenset(
    {
        "lifespan_begin",
        "csv_logger_ready",
        "config_sync_ready",
        "config_watch_ready",
        "plc_service_ready",
        "comm_metrics_ready",
        "memory_service_ready",
        "spot_poll_ready",
        "lifespan_complete",
    }
)


def _emit_embedded_startup_progress(stage: str) -> None:
    """Emit a bounded machine-readable startup milestone to the Electron host."""
    if not is_embedded_electron() or stage not in _EMBEDDED_STARTUP_PROGRESS_STAGES:
        return

    progress_path_value = os.environ.get("SFL_STARTUP_PROGRESS_PATH", "")
    progress_token = os.environ.get("SFL_STARTUP_PROGRESS_TOKEN", "")
    if progress_path_value and _EMBEDDED_STARTUP_PROGRESS_TOKEN_PATTERN.fullmatch(progress_token):
        progress_path = Path(progress_path_value)
        if progress_path.is_absolute() and progress_path.suffix.lower() == ".jsonl":
            authenticated_payload = json.dumps(
                {"stage": stage, "token": progress_token},
                ensure_ascii=False,
                separators=(",", ":"),
            )
            try:
                with progress_path.open("a", encoding="utf-8", newline="\n") as progress_file:
                    progress_file.write(
                        f"{_EMBEDDED_STARTUP_PROGRESS_PREFIX}{authenticated_payload}\n"
                    )
                    progress_file.flush()
            except OSError:
                _logger.warning(
                    "Embedded startup progress file write failed stage=%s %s",
                    stage,
                    _lifecycle_log_fields(),
                )

    stdout_payload = json.dumps(
        {"stage": stage}, ensure_ascii=False, separators=(",", ":")
    )
    try:
        print(f"{_EMBEDDED_STARTUP_PROGRESS_PREFIX}{stdout_payload}", flush=True)
    except (AttributeError, OSError, ValueError):
        # PyInstaller console=False can replace stdout with None. The private
        # authenticated file channel above remains the packaged transport.
        pass


def _run_lifespan_start_stage(stage: str, starter: Callable[[], Any]) -> None:
    started_perf = time.perf_counter()
    starter()
    _logger.info(
        "[Main] Lifespan startup stage complete stage=%s elapsed_ms=%.1f %s",
        stage,
        (time.perf_counter() - started_perf) * 1000.0,
        _lifecycle_log_fields(),
    )
    _emit_embedded_startup_progress(f"{stage}_ready")


async def _run_lifespan_stop_stage(stage: str, stopper: Callable[[], Any]) -> bool:
    started_perf = time.perf_counter()
    try:
        result = await asyncio.to_thread(stopper)
        succeeded = result is not False
    except Exception as exc:
        succeeded = False
        _logger.warning(
            "[Main] Lifespan shutdown stage failed stage=%s error_type=%s %s",
            stage,
            type(exc).__name__,
            _lifecycle_log_fields(),
        )
    _logger.info(
        "[Main] Lifespan shutdown stage complete stage=%s success=%s elapsed_ms=%.1f %s",
        stage,
        succeeded,
        (time.perf_counter() - started_perf) * 1000.0,
        _lifecycle_log_fields(),
    )
    return succeeded


def _probe_spot_observation_fact_drained(shutdown_kind: str) -> bool:
    try:
        return bool(spot_control.spot_observation_fact_writes_drained())
    except Exception as exc:
        _logger.warning(
            "[Main] %s SPOT observation drain probe failed error_type=%s %s",
            shutdown_kind,
            type(exc).__name__,
            _lifecycle_log_fields(),
        )
        return False


async def _wait_for_spot_observation_fact_drain(shutdown_kind: str) -> bool:
    try:
        drained = await spot_control.wait_for_spot_observation_fact_writes_drain()
    except Exception as exc:
        _logger.warning(
            "[Main] %s SPOT observation drain probe failed error_type=%s %s",
            shutdown_kind,
            type(exc).__name__,
            _lifecycle_log_fields(),
        )
        return False
    _logger.info(
        "[Main] %s SPOT observation final drain complete=%s %s",
        shutdown_kind,
        drained,
        _lifecycle_log_fields(),
    )
    return drained


def _probe_spot_poll_shutdown_drained(
    shutdown_kind: str,
    initial_result: bool,
) -> bool:
    if initial_result:
        return True
    try:
        status = spot_control.get_spot_poll_shutdown_status()
    except (AttributeError, TypeError):
        return initial_result
    except Exception as exc:
        _logger.warning(
            "[Main] %s SPOT poll shutdown probe failed error_type=%s %s",
            shutdown_kind,
            type(exc).__name__,
            _lifecycle_log_fields(),
        )
        return False
    _logger.info(
        "[Main] %s SPOT poll shutdown final complete=%s tasks=%s "
        "observation_drained=%s image_refresh_stopped=%s transport_stopped=%s %s",
        shutdown_kind,
        bool(status.get("complete")),
        json.dumps(status.get("tasks", {}), sort_keys=True),
        bool(status.get("observation_fact_drained")),
        bool(status.get("image_refresh_stopped")),
        bool(status.get("transport_stopped")),
        _lifecycle_log_fields(),
    )
    return bool(status.get("complete"))


def _probe_spot_poll_producers_settled(
    shutdown_kind: str,
    successful_shutdown: bool,
) -> bool:
    if successful_shutdown:
        return True
    try:
        status = spot_control.get_spot_poll_shutdown_status()
    except Exception as exc:
        _logger.warning(
            "[Main] %s SPOT producer settlement probe failed error_type=%s %s",
            shutdown_kind,
            type(exc).__name__,
            _lifecycle_log_fields(),
        )
        return False
    return bool(status.get("tasks_settled"))


def _log_backend_access_urls() -> None:
    """Resolve local addresses outside the readiness-critical lifespan path."""
    try:
        hostname = socket.gethostname()
        local_ips = socket.gethostbyname_ex(hostname)[2]
        _logger.info(
            "[Main] Resolved backend access URLs: %s %s",
            ", ".join([f"http://{ip}:{config.BACKEND_PORT}" for ip in local_ips]),
            _lifecycle_log_fields(),
        )
    except Exception as exc:
        _logger.warning("[Main] Failed to log local IPs: %s", exc)


def _start_backend_access_log_thread() -> threading.Thread:
    thread = threading.Thread(
        target=_log_backend_access_urls,
        name="BackendAccessUrlLogger",
        daemon=True,
    )
    thread.start()
    return thread


def _is_quiet_access_path(path: str) -> bool:
    if path in _QUIET_ACCESS_PATHS:
        return True
    if path == "/api/log/status":
        return True
    return any(path.startswith(prefix) for prefix in _QUIET_ACCESS_PREFIXES)


def _should_log_access_start(path: str) -> bool:
    return not _is_quiet_access_path(path)


def _consume_quiet_access_sample(path: str, client_host: str, status_code: int, now: float) -> tuple[bool, int]:
    key = (path, client_host, status_code)
    with _access_log_lock:
        state = _quiet_access_state.get(key)
        if state is None:
            _quiet_access_state[key] = {
                "last_logged_at": now,
                "suppressed_count": 0,
            }
            return True, 0

        last_logged_at = float(state.get("last_logged_at") or 0.0)
        suppressed_count = int(state.get("suppressed_count") or 0)
        if now - last_logged_at >= _ACCESS_LOG_SAMPLE_SEC:
            state["last_logged_at"] = now
            state["suppressed_count"] = 0
            return True, suppressed_count

        state["suppressed_count"] = suppressed_count + 1
        return False, suppressed_count + 1


def _log_access_completion(path: str, client_host: str, status_code: int, elapsed_ms: float) -> None:
    if _is_quiet_access_path(path) and status_code < 400:
        return

    _logger.info(f"[Access] DONE: {client_host} -> {path} (Status: {status_code}, {elapsed_ms:.1f}ms)")


def _is_valid_segment(segment: str) -> bool:
    if not segment:
        return False
    return not any(ch in _INVALID_PATH_CHARS for ch in segment)


def _is_valid_path(path_str: str) -> bool:
    if not path_str:
        return False
    # Absolute UNC path
    if path_str.startswith("\\\\"):
        parts = [part for part in path_str.split("\\") if part]
        if len(parts) < 2:
            return False
        return all(_is_valid_segment(part) for part in parts)
    # Absolute Windows path
    if len(path_str) >= 3 and path_str[1] == ":" and (path_str[2] == "\\" or path_str[2] == "/") and path_str[0].isalpha():
        tail = path_str[3:]
        if not tail:
            return True
        # Handle both separators
        segments = [s for s in tail.replace("/", "\\").split("\\") if s]
        return all(_is_valid_segment(part) for part in segments)
    # Relative path (e.g. "logs", "./data")
    if not path_str.startswith("/") and not path_str.startswith("\\"):
        segments = [s for s in path_str.replace("/", "\\").split("\\") if s]
        return all(_is_valid_segment(part) for part in segments)
    
    return False


def _is_nas_drive(path_str: str) -> bool:
    return len(path_str) >= 2 and path_str[1] == ":" and path_str[0].upper() == "Z"


def _is_network_path(path_str: str) -> bool:
    return path_str.startswith("\\\\") or _is_nas_drive(path_str)


def _ensure_dir(path: Path) -> bool:
    try:
        path.mkdir(parents=True, exist_ok=True)
        return True
    except Exception:
        return False


def _resolve_log_dir() -> Path:
    """Resolve log directory for system logs (server.log, crash.log)."""
    global _log_dir
    if _log_dir:
        return _log_dir
    base_dir = config.APP_DATA_DIR
    # System logs go to 'system' subdirectory
    candidates = [
        base_dir / "logs" / "system",
        Path(tempfile.gettempdir()) / "SmartFactoryLogger" / "logs" / "system",
        Path.cwd() / "logs" / "system",
    ]
    for candidate in candidates:
        if _ensure_dir(candidate):
            _log_dir = candidate
            return candidate
    _log_dir = Path.cwd()
    return _log_dir


def _observability_state_path() -> Path:
    return _resolve_log_dir() / "observability_last_export.json"


def _memory_state_path() -> Path:
    return _resolve_log_dir() / "memory_last_export.json"


def _persist_observability_export_state(path: Path) -> None:
    try:
        payload = {
            "path": str(path),
            "updated_at": datetime.now(timezone.utc).isoformat(timespec="seconds"),
        }
        _observability_state_path().write_text(
            json.dumps(payload, ensure_ascii=True, indent=2),
            encoding="utf-8",
        )
    except Exception:
        pass


def _persist_memory_export_state(path: Path) -> None:
    try:
        payload = {
            "path": str(path),
            "updated_at": datetime.now(timezone.utc).isoformat(timespec="seconds"),
        }
        _memory_state_path().write_text(
            json.dumps(payload, ensure_ascii=True, indent=2),
            encoding="utf-8",
        )
    except Exception:
        pass


def _load_observability_export_state() -> tuple[Path | None, str | None]:
    state_path = _observability_state_path()
    if not state_path.exists():
        return None, None
    try:
        raw = json.loads(state_path.read_text(encoding="utf-8"))
    except Exception:
        return None, None
    path_str = raw.get("path")
    if not path_str:
        return None, raw.get("updated_at")
    return Path(path_str), raw.get("updated_at")


def _load_memory_export_state() -> tuple[Path | None, str | None]:
    state_path = _memory_state_path()
    if not state_path.exists():
        return None, None
    try:
        raw = json.loads(state_path.read_text(encoding="utf-8"))
    except Exception:
        return None, None
    path_str = raw.get("path")
    if not path_str:
        return None, raw.get("updated_at")
    return Path(path_str), raw.get("updated_at")


def _latest_observability_snapshot(log_dir: Path) -> Path | None:
    try:
        candidates = sorted(
            log_dir.glob("observability_snapshot_*.json"),
            key=lambda item: item.stat().st_mtime,
            reverse=True,
        )
        return candidates[0] if candidates else None
    except Exception:
        return None


def _latest_memory_snapshot(log_dir: Path) -> Path | None:
    try:
        candidates = sorted(
            log_dir.glob("memory_snapshot_*.json"),
            key=lambda item: item.stat().st_mtime,
            reverse=True,
        )
        return candidates[0] if candidates else None
    except Exception:
        return None


def _resolve_last_observability_export() -> tuple[Path | None, str | None]:
    global _last_observability_export_path
    if _last_observability_export_path and _last_observability_export_path.exists():
        return _last_observability_export_path, None
    state_path, updated_at = _load_observability_export_state()
    if state_path and state_path.exists():
        _last_observability_export_path = state_path
        return state_path, updated_at
    latest = _latest_observability_snapshot(_resolve_log_dir())
    if latest:
        _last_observability_export_path = latest
        return latest, None
    return None, updated_at


def _resolve_last_memory_export() -> tuple[Path | None, str | None]:
    global _last_memory_export_path
    if _last_memory_export_path and _last_memory_export_path.exists():
        return _last_memory_export_path, None
    state_path, updated_at = _load_memory_export_state()
    if state_path and state_path.exists():
        _last_memory_export_path = state_path
        return state_path, updated_at
    return None, updated_at


def _test_tcp(ip: str | None, port: int | None, timeout: float = 1.5) -> dict:
    if not ip or not port:
        return {"ok": False, "latency_ms": None, "message": "IP/Port missing"}
    start = time.perf_counter()
    try:
        with socket.create_connection((ip, port), timeout=timeout):
            pass
        latency_ms = int((time.perf_counter() - start) * 1000)
        return {"ok": True, "latency_ms": latency_ms, "message": "connected"}
    except Exception as exc:
        latency_ms = int((time.perf_counter() - start) * 1000)
        return {"ok": False, "latency_ms": latency_ms, "message": str(exc)}


def _check_path(path_str: str) -> dict:
    start = time.perf_counter()
    try:
        normalized = path_str.strip()
        is_network = _is_network_path(normalized)
        
        # Validation of format
        if not _is_valid_path(normalized):
            latency_ms = int((time.perf_counter() - start) * 1000)
            return {
                "status": "ERROR",
                "exists": False,
                "writable": False,
                "is_dir": False,
                "is_network": is_network,
                "latency_ms": latency_ms,
                "message": "Invalid path format",
            }
            
        # Resolve path - if relative, use APP_DATA_DIR
        path = Path(normalized)
        if not path.is_absolute():
            path = config.APP_DATA_DIR / normalized
            
        if _is_nas_drive(normalized) and not Path("Z:\\").exists():
            latency_ms = int((time.perf_counter() - start) * 1000)
            return {
                "status": "ERROR",
                "exists": False,
                "writable": False,
                "is_dir": False,
                "is_network": True,
                "latency_ms": latency_ms,
                "message": "Network drive unavailable",
            }

        exists = path.exists()
        is_dir = path.is_dir() if exists else False
        if not exists:
            latency_ms = int((time.perf_counter() - start) * 1000)
            return {
                "status": "WARN",
                "exists": False,
                "writable": False,
                "is_dir": False,
                "is_network": is_network,
                "latency_ms": latency_ms,
                "message": "Path not found (creatable)",
            }
        if not is_dir:
            latency_ms = int((time.perf_counter() - start) * 1000)
            return {
                "status": "ERROR",
                "exists": True,
                "writable": False,
                "is_dir": False,
                "is_network": is_network,
                "latency_ms": latency_ms,
                "message": "Not a directory",
            }
        writable = False
        test_file = path / f".sfl_write_test_{os.getpid()}"
        try:
            test_file.write_text("", encoding="utf-8")
            writable = True
        except Exception:
            writable = False
        finally:
            try:
                if test_file.exists():
                    test_file.unlink()
            except Exception:
                pass
        latency_ms = int((time.perf_counter() - start) * 1000)
        if writable:
            if is_network and latency_ms >= _NETWORK_WARN_MS:
                return {
                    "status": "WARN",
                    "exists": True,
                    "writable": True,
                    "is_dir": True,
                    "is_network": is_network,
                    "latency_ms": latency_ms,
                    "message": "Network path latency",
                }
            return {
                "status": "OK",
                "exists": True,
                "writable": True,
                "is_dir": True,
                "is_network": is_network,
                "latency_ms": latency_ms,
                "message": "OK",
            }
        return {
            "status": "ERROR",
            "exists": True,
            "writable": False,
            "is_dir": True,
            "is_network": is_network,
            "latency_ms": latency_ms,
            "message": "Write permission denied",
        }
    except Exception as exc:
        latency_ms = int((time.perf_counter() - start) * 1000)
        return {
            "status": "ERROR",
            "exists": False,
            "writable": False,
            "is_dir": False,
            "is_network": _is_network_path(path_str.strip()),
            "latency_ms": latency_ms,
            "message": str(exc),
        }


def _decode_snapshot_payload(payload: str) -> tuple[bytes, str]:
    raw = payload.strip()
    if raw.startswith("data:"):
        header, encoded = raw.split(",", 1)
        content_type = header.split(";")[0]
        ext = content_type.split("/")[-1] if "/" in content_type else "png"
        data = base64.b64decode(encoded)
        return data, ext
    data = base64.b64decode(raw)
    return data, "png"


def _open_path(path: Path) -> None:
    if sys.platform.startswith("win"):
        os.startfile(path)  # type: ignore[attr-defined]
        return
    if sys.platform == "darwin":
        subprocess.run(["open", str(path)], check=False)
        return
    subprocess.run(["xdg-open", str(path)], check=False)


def _memory_result(
    name: str,
    kind: str,
    bytes_value: int,
    *,
    items: int | None = None,
    note: str | None = None,
    exactness: str = "estimated",
) -> dict[str, Any]:
    return {
        "name": name,
        "kind": kind,
        "exactness": exactness,
        "bytes": max(0, int(bytes_value)),
        "items": items,
        "note": note,
    }


def _estimate_text_bytes(value: Any) -> int:
    if value is None:
        return 0
    return len(str(value)) * 2


def _estimate_mapping_bytes(value: dict[str, Any]) -> int:
    total = 0
    for key, item in value.items():
        total += _estimate_text_bytes(key)
        if isinstance(item, bool):
            total += 8
        elif isinstance(item, int):
            total += 8
        elif isinstance(item, float):
            total += 8
        elif item is None:
            total += 0
        else:
            total += _estimate_text_bytes(item)
    return total


def _collect_observability_requests() -> dict[str, Any]:
    storage_summary = observability_service.get_request_storage_summary()
    return _memory_result(
        "observability.requests",
        "summary",
        int(storage_summary["estimated_bytes"]),
        items=int(storage_summary["detail_count"]),
        note=(
            f"window={storage_summary['request_count']} "
            f"detail={storage_summary['detail_count']} "
            f"polling={storage_summary['polling_count']}"
        ),
    )


def _collect_observability_errors() -> dict[str, Any]:
    error_items = list(observability_service._errors)
    return _memory_result(
        "observability.errors",
        "deque",
        estimate_size_bytes(error_items),
        items=len(error_items),
        note="recent runtime errors",
    )


def _collect_plc_state() -> dict[str, Any]:
    with plc_service.lock:
        current_data = plc_service.current_data
        last_update = plc_service.last_update
    payload = {
        "Time": getattr(current_data, "Time", None),
        "Status": getattr(current_data, "Status", None),
        "Speed": getattr(current_data, "Speed", None),
        "Press": getattr(current_data, "Press", None),
        "Spot": getattr(current_data, "Spot", None),
        "Count": getattr(current_data, "Count", None),
        "Computed": getattr(current_data, "Computed", None),
        "last_update": last_update,
        "mode": plc_service.mode,
    }
    return _memory_result(
        "facility.plc_state",
        "snapshot",
        _estimate_mapping_bytes(payload),
        items=len(payload),
        note="latest plc scalar summary",
    )


def _collect_plc_history() -> dict[str, Any]:
    summary = plc_service.get_history_memory_summary(sample_size=128)
    return _memory_result(
        "facility.plc_history",
        "deque",
        int(summary["estimated_bytes"]),
        items=int(summary["count"]),
        note=(
            f"count={summary['count']} max={summary['max_samples']} "
            f"fill={summary['fill_ratio']:.2f} "
            f"avg={summary['avg_bytes_per_sample']:.0f}B"
        ),
    )


def _collect_csv_logger() -> dict[str, Any]:
    runtime_state = logger_service.get_runtime_state()
    queue_size = int(runtime_state.get("queue_size") or 0)
    queue_maxsize = int(runtime_state.get("queue_maxsize") or 0)
    buffer_size = int(runtime_state.get("buffer_size") or 0)
    estimated_queue_bytes = int(runtime_state.get("estimated_queue_bytes") or 0)
    writer_lag_sec = runtime_state.get("writer_lag_sec")
    lag_note = f"{float(writer_lag_sec):.1f}s" if writer_lag_sec is not None else "n/a"
    payload = {
        "queue_size": queue_size,
        "queue_maxsize": queue_maxsize,
        "queue_ratio": runtime_state.get("queue_ratio"),
        "drop_count": runtime_state.get("drop_count"),
        "last_drop_at": runtime_state.get("last_drop_at"),
        "last_enqueue_at": runtime_state.get("last_enqueue_at"),
        "last_write_at": runtime_state.get("last_write_at"),
        "writer_lag_sec": writer_lag_sec,
        "payload_bytes_ema": runtime_state.get("payload_bytes_ema"),
        "estimated_queue_bytes": estimated_queue_bytes,
        "buffer_size": buffer_size,
        "auto_save": runtime_state.get("auto_save"),
        "log_path": runtime_state.get("log_path"),
    }
    result = _memory_result(
        "facility.csv_logger",
        "queue",
        estimated_queue_bytes + _estimate_mapping_bytes(payload),
        items=queue_size + buffer_size,
        note=f"queue={queue_size}/{queue_maxsize} drop={runtime_state.get('drop_count')} lag={lag_note}",
    )
    result["items_ratio"] = runtime_state.get("queue_ratio")
    result["items_capacity"] = queue_maxsize
    return result


def _collect_config_manager() -> dict[str, Any]:
    snapshot = config_manager.get_snapshot()
    flat_items = dict(config_manager._flat)
    pending_keys = list(config_manager._pending_keys)
    last_apply = dict(config_manager._last_apply)
    payload = {
        "config_path": snapshot.get("config_path"),
        "encoding": snapshot.get("encoding"),
        "restart_required": snapshot.get("restart_required"),
        "flat_count": len(flat_items),
        "pending_count": len(pending_keys),
        "applied_count": len(last_apply.get("applied") or []),
        "pending_apply_count": len(last_apply.get("pending") or []),
    }
    return _memory_result(
        "configuration.snapshot",
        "snapshot",
        _estimate_mapping_bytes(payload),
        items=len(flat_items),
        note="config summary and pending counters",
    )


def _format_memory_note_timestamp(value: Any) -> str:
    if value is None:
        return "none"
    try:
        return f"{float(value):.3f}"
    except (TypeError, ValueError):
        return "none"


def _collect_spot_image_state() -> dict[str, Any]:
    summary = spot_control.get_image_state_summary()
    note = (
        f"fail={summary.get('image_failure_count')} "
        f"last_success_at={_format_memory_note_timestamp(summary.get('image_last_success_at'))} "
        f"url_present={bool(summary.get('image_url_present'))}"
    )
    return _memory_result(
        "spot.image_state",
        "state",
        0,
        items=0,
        note=note,
        exactness="exact",
    )


def _register_memory_collectors() -> None:
    memory_service.register_collector("observability.requests", _collect_observability_requests)
    memory_service.register_collector("observability.errors", _collect_observability_errors)
    memory_service.register_collector("facility.plc_state", _collect_plc_state)
    memory_service.register_collector("facility.plc_history", _collect_plc_history)
    memory_service.register_collector("facility.csv_logger", _collect_csv_logger)
    memory_service.register_collector("configuration.snapshot", _collect_config_manager)
    memory_service.register_collector("spot.image_state", _collect_spot_image_state)


_log_queue_listeners = []

def _setup_logging() -> tuple[logging.Logger, logging.Logger]:
    log_dir = _resolve_log_dir()
    
    # JSON Formatter for Files (Agent Parsing)
    json_formatter = CustomJsonFormatter(
        "%(asctime)s %(levelname)s %(name)s %(trace_id)s %(message)s",
        datefmt="%Y-%m-%d %H:%M:%S"
    )
    
    # Console Formatter (Human Readable)
    console_formatter = logging.Formatter(
        "[%(asctime)s] [%(levelname)s] [%(trace_id)s] %(message)s", 
        datefmt="%Y-%m-%d %H:%M:%S"
    )

    logger = logging.getLogger("SmartFactoryLoggerV2")
    if not logger.handlers:
        logger.setLevel(logging.INFO)
        
        # Async Queue Handler
        log_queue = queue.Queue(-1)
        queue_handler = QueueHandler(log_queue)
        queue_handler.addFilter(TraceIDFilter())
        logger.addHandler(queue_handler)

        system_log = log_dir / "system.log"
        file_handler = SafeRotatingFileHandler(
            system_log,
            maxBytes=10 * 1024 * 1024,
            backupCount=5,
            encoding="utf-8",
        )
        file_handler.setFormatter(json_formatter)

        console_handler = logging.StreamHandler()
        console_handler.setLevel(logging.ERROR)
        console_handler.setFormatter(console_formatter)

        listener = QueueListener(log_queue, file_handler, console_handler, respect_handler_level=True)
        listener.start()
        _log_queue_listeners.append(listener)

    crash_logger = logging.getLogger("SmartFactoryLoggerV2.Crash")
    if not crash_logger.handlers:
        crash_logger.setLevel(logging.ERROR)
        
        crash_queue = queue.Queue(-1)
        crash_queue_handler = QueueHandler(crash_queue)
        crash_queue_handler.addFilter(TraceIDFilter())
        crash_logger.addHandler(crash_queue_handler)
        
        crash_log = log_dir / "crash.log"
        crash_handler = SafeRotatingFileHandler(
            crash_log,
            maxBytes=10 * 1024 * 1024,
            backupCount=5,
            encoding="utf-8",
        )
        crash_handler.setFormatter(json_formatter)
        
        crash_listener = QueueListener(crash_queue, crash_handler, respect_handler_level=True)
        crash_listener.start()
        _log_queue_listeners.append(crash_listener)

    return logger, crash_logger

_logger, _crash_logger = _setup_logging()
_register_memory_collectors()


class FrontendResolutionCandidateSpec(NamedTuple):
    source: str
    origin: str
    path: Path


class FrontendResolutionCandidate(TypedDict):
    priority: int
    source: str
    origin: str
    path: str
    exists: bool
    missing_assets: list[str]
    is_ready: bool


def build_frontend_resolution_candidate(
    priority: int,
    spec: FrontendResolutionCandidateSpec,
) -> FrontendResolutionCandidate:
    try:
        # Resolve the path and use one status check for its type. pathlib's
        # non-strict resolve normally adds another status check for loops.
        resolved_path = Path(os.path.realpath(spec.path, strict=False))
        try:
            exists = stat.S_ISDIR(resolved_path.stat().st_mode)
        except (FileNotFoundError, NotADirectoryError):
            exists = False
    except (OSError, ValueError):
        # Keep pathlib's handling of unusual paths, including resolution loops.
        resolved_path = spec.path.resolve(strict=False)
        exists = resolved_path.is_dir()
    missing_assets = get_frontend_missing_assets(resolved_path) if exists else []
    return {
        "priority": priority,
        "source": spec.source,
        "origin": spec.origin,
        "path": str(resolved_path),
        "exists": exists,
        "missing_assets": missing_assets,
        "is_ready": exists and not missing_assets,
    }


def get_frontend_resolution_candidates(
    candidate_specs: list[FrontendResolutionCandidateSpec],
) -> list[FrontendResolutionCandidate]:
    return [
        build_frontend_resolution_candidate(
            priority=index,
            spec=spec,
        )
        for index, spec in enumerate(candidate_specs, start=1)
    ]


def get_frozen_frontend_candidate_specs() -> list[FrontendResolutionCandidateSpec]:
    executable_dir = Path(sys.executable).resolve().parent
    candidate_specs: list[FrontendResolutionCandidateSpec] = [
        FrontendResolutionCandidateSpec("sidecar", "executable_dir", executable_dir / "frontend" / "dist"),
        FrontendResolutionCandidateSpec("resources", "executable_parent", executable_dir.parent / "frontend" / "dist"),
        FrontendResolutionCandidateSpec("resources", "executable_grandparent", executable_dir.parent.parent / "frontend" / "dist"),
    ]

    if hasattr(sys, "_MEIPASS"):
        candidate_specs.append(
            FrontendResolutionCandidateSpec("meipass", "pyinstaller_temp", Path(sys._MEIPASS) / "frontend" / "dist")
        )

    unique_specs: list[FrontendResolutionCandidateSpec] = []
    seen_paths: set[str] = set()
    for spec in candidate_specs:
        normalized_path = str(spec.path.resolve(strict=False))
        if normalized_path in seen_paths:
            continue
        seen_paths.add(normalized_path)
        unique_specs.append(spec)

    return unique_specs


def resolve_frontend_dist() -> tuple[Path, str, str, str, str, list[FrontendResolutionCandidateSpec]]:
    if getattr(sys, "frozen", False):
        candidate_specs = get_frozen_frontend_candidate_specs()
        candidates = get_frontend_resolution_candidates(candidate_specs)
        for candidate in candidates:
            if candidate["is_ready"]:
                resolution_reason = f"selected_ready_{candidate['source']}_{candidate['origin']}"
                return (
                    Path(candidate["path"]),
                    "frozen",
                    candidate["source"],
                    candidate["origin"],
                    resolution_reason,
                    candidate_specs,
                )

        for candidate in candidates:
            if candidate["exists"]:
                return (
                    Path(candidate["path"]),
                    "frozen",
                    candidate["source"],
                    candidate["origin"],
                    f"selected_existing_incomplete_{candidate['source']}_{candidate['origin']}",
                    candidate_specs,
                )

        fallback_path = candidate_specs[0].path.resolve(strict=False)
        return (
            fallback_path,
            "frozen",
            candidate_specs[0].source,
            candidate_specs[0].origin,
            "no_frontend_dist_candidate_exists",
            candidate_specs,
        )

    development_dist = Path(__file__).resolve().parent.parent / "frontend" / "dist"
    development_candidate_specs = [
        FrontendResolutionCandidateSpec(
            "project",
            "project_root",
            development_dist,
        )
    ]
    return (
        development_dist,
        "development",
        "project",
        "project_root",
        "selected_ready_project_project_root",
        development_candidate_specs,
    )


_FRONTEND_REQUIRED_EXACT_PATHS: tuple[str, ...] = (
    "index.html",
    "manifest.json",
    "favicon.ico",
    "logo192.png",
    "logo512.png",
    "assets/logo_white.png",
    "assets/logo_color.png",
)
_FRONTEND_REQUIRED_GLOB_PATTERNS: tuple[str, ...] = (
    "assets/index-*.js",
    "assets/index-*.css",
)
_FRONTEND_PUBLIC_FILENAMES: tuple[str, ...] = (
    "manifest.json",
    "favicon.ico",
    "logo192.png",
    "logo512.png",
)
_FRONTEND_ENTRY_ASSET_PATTERN = re.compile(r'(?:src|href)="\./(assets/[^"]+\.(?:js|css))"')
_FRONTEND_IMMUTABLE_ASSET_NAME_PATTERN = re.compile(r".+-[A-Za-z0-9_-]{6,}\.[A-Za-z0-9]+$")
_FRONTEND_NO_CACHE_HEADERS: dict[str, str] = {
    "Cache-Control": "no-store, no-cache, must-revalidate, max-age=0",
    "Pragma": "no-cache",
    "Expires": "0",
}
_FRONTEND_IMMUTABLE_CACHE_HEADERS: dict[str, str] = {
    "Cache-Control": "public, max-age=31536000, immutable",
}


def frontend_file_response(path: Path) -> FileResponse:
    headers = (
        _FRONTEND_IMMUTABLE_CACHE_HEADERS
        if is_frontend_immutable_asset(path)
        else _FRONTEND_NO_CACHE_HEADERS
    )
    return FileResponse(path, headers=headers)


def is_frontend_immutable_asset(path: Path) -> bool:
    return "assets" in path.parts and bool(_FRONTEND_IMMUTABLE_ASSET_NAME_PATTERN.fullmatch(path.name))


def get_frontend_runtime_class(frontend_mode: str, frontend_source: str) -> str:
    if frontend_mode == "development":
        return "development"
    if frontend_source == "sidecar":
        return "portable-sidecar"
    if frontend_source == "resources":
        return "packaged-resources"
    if frontend_source == "meipass":
        return "legacy-one-file"
    return "unknown"


def get_frontend_runtime_warning(frontend_source: str, frontend_missing_assets: list[str]) -> str:
    if frontend_missing_assets:
        if "index.html" in frontend_missing_assets:
            return "missing_index"
        return "missing_assets"
    if frontend_source == "meipass":
        return "legacy_meipass"
    return "none"


def get_frontend_required_entry_assets(
    frontend_dist_path: Path,
    *,
    index_is_file: bool | None = None,
) -> list[str]:
    index_path = frontend_dist_path / "index.html"
    if index_is_file is None:
        index_is_file = index_path.is_file()
    if not index_is_file:
        return []

    try:
        index_html = index_path.read_text(encoding="utf-8")
    except UnicodeDecodeError:
        index_html = index_path.read_text(encoding="utf-8", errors="ignore")

    return sorted(set(_FRONTEND_ENTRY_ASSET_PATTERN.findall(index_html)))


def get_frontend_missing_assets(frontend_dist_path: Path) -> list[str]:
    missing_assets: list[str] = []
    index_is_file = None
    for relative_path in _FRONTEND_REQUIRED_EXACT_PATHS:
        is_file = (frontend_dist_path / relative_path).is_file()
        if relative_path == "index.html":
            index_is_file = is_file
        if not is_file:
            missing_assets.append(relative_path)

    required_entry_assets = get_frontend_required_entry_assets(
        frontend_dist_path,
        index_is_file=index_is_file,
    )
    if required_entry_assets:
        for relative_path in required_entry_assets:
            if not (frontend_dist_path / relative_path).is_file():
                missing_assets.append(relative_path)
    else:
        for relative_pattern in _FRONTEND_REQUIRED_GLOB_PATTERNS:
            if not any(candidate.is_file() for candidate in frontend_dist_path.glob(relative_pattern)):
                missing_assets.append(relative_pattern)

    return sorted(missing_assets)


def get_frontend_static_status(
    frontend_dist_path: Path,
    frontend_mode: str,
    frontend_source: str,
    frontend_source_origin: str,
    selected_resolution_reason: str,
    candidate_specs: list[FrontendResolutionCandidateSpec],
) -> dict[str, Any]:
    index_path = frontend_dist_path / "index.html"
    assets_path = frontend_dist_path / "assets"
    frontend_dist_exists = frontend_dist_path.exists()
    frontend_index_exists = index_path.exists()
    frontend_assets_exists = assets_path.exists()
    frontend_resolution_candidates = get_frontend_resolution_candidates(candidate_specs)
    selected_path = str(frontend_dist_path)
    selected_missing_assets = next(
        (
            candidate["missing_assets"]
            for candidate in frontend_resolution_candidates
            if candidate["exists"] and candidate["path"] == selected_path
        ),
        None,
    )
    frontend_missing_assets = (
        selected_missing_assets.copy()
        if selected_missing_assets is not None
        else get_frontend_missing_assets(frontend_dist_path)
    )

    return {
        "frontend_mode": frontend_mode,
        "frontend_source": frontend_source,
        "frontend_source_origin": frontend_source_origin,
        "frontend_runtime_class": get_frontend_runtime_class(frontend_mode, frontend_source),
        "frontend_runtime_warning": get_frontend_runtime_warning(frontend_source, frontend_missing_assets),
        "frontend_dist_path": str(frontend_dist_path),
        "frontend_resolution_reason": selected_resolution_reason,
        "frontend_resolution_candidates": frontend_resolution_candidates,
        "frontend_dist_exists": frontend_dist_exists,
        "frontend_index_exists": frontend_index_exists,
        "frontend_assets_exists": frontend_assets_exists,
        "frontend_missing_assets": frontend_missing_assets,
        "frontend_static_ready": frontend_dist_exists and not frontend_missing_assets,
    }


def resolve_frontend_file(base_dir: Path, relative_path: str) -> Path | None:
    try:
        resolved_base_dir = base_dir.resolve(strict=False)
        resolved_target = (base_dir / relative_path).resolve(strict=False)
    except OSError:
        return None

    try:
        resolved_target.relative_to(resolved_base_dir)
    except ValueError:
        return None

    return resolved_target


def resolve_nested_frontend_file(frontend_dist_path: Path, full_path: str) -> Path | None:
    normalized_path = full_path.lstrip("/")
    if "/assets/" in normalized_path:
        asset_suffix = normalized_path.rsplit("/assets/", 1)[1]
        if asset_suffix:
            asset_path = resolve_frontend_file(frontend_dist_path / "assets", asset_suffix)
            if asset_path is not None:
                return asset_path

    for public_filename in _FRONTEND_PUBLIC_FILENAMES:
        if normalized_path == public_filename or normalized_path.endswith(f"/{public_filename}"):
            public_path = resolve_frontend_file(frontend_dist_path, public_filename)
            if public_path is not None:
                return public_path

    return None


def is_frontend_file_request(full_path: str) -> bool:
    normalized_path = full_path.lstrip("/")
    if "/assets/" in normalized_path:
        return True
    last_segment = normalized_path.rsplit("/", 1)[-1]
    if last_segment in _FRONTEND_PUBLIC_FILENAMES:
        return True
    return "." in last_segment


def is_api_route_request(full_path: str) -> bool:
    normalized_path = full_path.strip("/")
    return normalized_path == "api" or normalized_path.startswith("api/")


def get_frontend_file_request_status(frontend_status: dict[str, Any], full_path: str) -> int:
    normalized_path = full_path.lstrip("/")
    if "/assets/" in normalized_path and not frontend_status["frontend_assets_exists"]:
        return 503
    if not frontend_status["frontend_dist_exists"]:
        return 503
    return 404


def build_frontend_error_response(status_code: int, detail: str) -> JSONResponse:
    frontend_status = get_frontend_static_status(
        frontend_dist,
        frontend_mode,
        frontend_source,
        frontend_source_origin,
        frontend_resolution_reason,
        frontend_resolution_candidate_specs,
    )
    payload: dict[str, Any] = {
        "detail": detail,
        "status_code": status_code,
        **frontend_status,
    }
    return JSONResponse(status_code=status_code, content=payload)


frontend_dist, frontend_mode, frontend_source, frontend_source_origin, frontend_resolution_reason, frontend_resolution_candidate_specs = resolve_frontend_dist()
frontend_status_snapshot = get_frontend_static_status(
    frontend_dist,
    frontend_mode,
    frontend_source,
    frontend_source_origin,
    frontend_resolution_reason,
    frontend_resolution_candidate_specs,
)
_logger.info(
    "Frontend static root resolved",
    extra={
        **frontend_status_snapshot,
        "frontend_sys_executable": sys.executable,
        "frontend_sys_meipass": getattr(sys, "_MEIPASS", None),
        "frontend_app_project_root": str(project_root),
    },
)
if frontend_status_snapshot["frontend_runtime_warning"] != "none":
    _logger.warning(
        "Frontend runtime warning",
        extra={
            **frontend_status_snapshot,
            "frontend_sys_executable": sys.executable,
            "frontend_sys_meipass": getattr(sys, "_MEIPASS", None),
            "frontend_app_project_root": str(project_root),
        },
    )


def get_frontend_log_context() -> dict[str, Any]:
    return {
        "frontend_mode": frontend_mode,
        "frontend_source": frontend_source,
        "frontend_source_origin": frontend_source_origin,
        "frontend_dist_path": str(frontend_dist),
        "frontend_resolution_reason": frontend_resolution_reason,
    }



def _write_crash_log(title: str, exc_type, exc_value, tb) -> None:
    if _crash_logger:
        _crash_logger.error(title, exc_info=(exc_type, exc_value, tb))
        return
    log_dir = _resolve_log_dir()
    crash_log = log_dir / "crash.log"
    timestamp = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
    try:
        with crash_log.open("a", encoding="utf-8") as handle:
            handle.write(f"\n{'=' * 40}\n[{timestamp}] {title}\n{'=' * 40}\n")
            handle.write("".join(traceback.format_exception(exc_type, exc_value, tb)))
            handle.write("-" * 80 + "\n")
    except Exception as exc:
        print(f"[Main] Failed to write crash log: {exc}", file=sys.stderr)


def _exception_hook(exc_type, exc_value, tb) -> None:
    if issubclass(exc_type, KeyboardInterrupt):
        sys.__excepthook__(exc_type, exc_value, tb)
        return
    _write_crash_log("UNHANDLED EXCEPTION", exc_type, exc_value, tb)
    sys.__excepthook__(exc_type, exc_value, tb)


def _thread_exception_hook(args: threading.ExceptHookArgs) -> None:
    _write_crash_log(
        f"UNHANDLED THREAD EXCEPTION: {getattr(args.thread, 'name', 'unknown')}",
        args.exc_type,
        args.exc_value,
        args.exc_traceback,
    )
    if hasattr(threading, "__excepthook__"):
        threading.__excepthook__(args)
    else:
        sys.__excepthook__(args.exc_type, args.exc_value, args.exc_traceback)


sys.excepthook = _exception_hook
threading.excepthook = _thread_exception_hook


def _pid_is_alive(pid: int) -> bool:
    if pid <= 0:
        return False
    try:
        os.kill(pid, 0)
    except ProcessLookupError:
        return False
    except PermissionError:
        return True
    except Exception:
        return False
    return True


def _get_lock_path() -> Path:
    global _lock_path
    if _lock_path:
        return _lock_path
    base_dir = None
    if config.CONFIG_PATH and config.CONFIG_PATH.parent:
        base_dir = config.CONFIG_PATH.parent
    if base_dir is None:
        appdata = os.getenv("APPDATA")
        base_dir = Path(appdata) / "SmartFactoryLogger" if appdata else Path.cwd()
    _lock_path = base_dir / "sfl_v2.lock"
    return _lock_path


def release_single_instance_lock() -> None:
    global _lock_fd
    lock_path = _get_lock_path()
    try:
        if _lock_fd is not None:
            os.close(_lock_fd)
            _lock_fd = None
    except Exception:
        pass
    try:
        if lock_path.exists():
            lock_path.unlink()
    except Exception:
        pass


def acquire_single_instance_lock() -> bool:
    global _lock_fd
    lock_path = _get_lock_path()
    try:
        lock_path.parent.mkdir(parents=True, exist_ok=True)
    except Exception:
        pass
    try:
        _lock_fd = os.open(str(lock_path), os.O_CREAT | os.O_EXCL | os.O_WRONLY)
        os.write(_lock_fd, str(os.getpid()).encode("ascii", errors="ignore"))
        atexit.register(release_single_instance_lock)
        return True
    except FileExistsError:
        existing_pid = 0
        try:
            raw = lock_path.read_text(encoding="ascii", errors="ignore").strip()
            if raw.isdigit():
                existing_pid = int(raw)
        except Exception:
            existing_pid = 0

        if existing_pid and _pid_is_alive(existing_pid):
            print(f"[Main] Another instance is already running (pid={existing_pid}).")
            return False

        try:
            lock_path.unlink()
        except Exception:
            print("[Main] Stale lock detected but could not remove it.")
            return False
        return acquire_single_instance_lock()
    except Exception as exc:
        print(f"[Main] Failed to acquire single instance lock: {exc}")
        return True

# Lifecycle Manager (Startup/Shutdown)
@asynccontextmanager
async def lifespan(app: FastAPI):
    # Startup
    if not acquire_single_instance_lock():
        raise RuntimeError("Instance already running")
    started_services: set[str] = set()
    spot_start_attempted = False
    try:
        _logger.info("[Main] Lifespan startup begin %s", _lifecycle_log_fields())
        _emit_embedded_startup_progress("lifespan_begin")
        print("[Main] Starting CSV Logger...")
        started_services.add("csv_logger")
        _run_lifespan_start_stage("csv_logger", logger_service.start)
        print("[Main] Starting Config Sync Agent...")
        started_services.add("config_sync")
        _run_lifespan_start_stage("config_sync", config_sync_agent.start)
        print("[Main] Starting Config Watcher...")
        started_services.add("config_watch")
        _run_lifespan_start_stage("config_watch", config_watch_service.start)
        print("[Main] Starting PLC Service...")
        started_services.add("plc_service")
        _run_lifespan_start_stage("plc_service", plc_service.start)
        print("[Main] Starting Comm Metrics Logger...")
        started_services.add("comm_metrics")
        _run_lifespan_start_stage("comm_metrics", comm_metrics_logger_service.start)
        print("[Main] Starting Memory Service...")
        started_services.add("memory_service")
        _run_lifespan_start_stage("memory_service", memory_service.start)

        # Start SPOT temperature and diagnostics polling.
        print("[Main] Starting SPOT temperature and diagnostics polling...")
        spot_started_perf = time.perf_counter()
        spot_start_attempted = True
        await spot_control.start_spot_poll_loop(
            storage_sample_provider=lambda: logger_service.get_storage_pressure_samples(),
        )
        _logger.info(
            "[Main] Lifespan startup stage complete stage=spot_poll elapsed_ms=%.1f %s",
            (time.perf_counter() - spot_started_perf) * 1000.0,
            _lifecycle_log_fields(),
        )
        _emit_embedded_startup_progress("spot_poll_ready")

        # Address discovery is diagnostic-only. Some Windows hosts take tens of
        # seconds to resolve their own hostname, so it must not gate Uvicorn
        # readiness.
        _start_backend_access_log_thread()
        _logger.info("[Main] Lifespan startup complete %s", _lifecycle_log_fields())
        _emit_embedded_startup_progress("lifespan_complete")

        yield
    finally:
        try:
            _logger.info("[Main] Lifespan shutdown begin %s", _lifecycle_log_fields())
            shutdown_has_primary_error = sys.exc_info()[0] is not None
            shutdown_failures: list[str] = []
            shutdown_evidence = await _begin_shutdown_evidence("lifespan")
            image_capture_drained = True
            observation_fact_drained = True
            if spot_start_attempted:
                print("[Main] Stopping SPOT temperature and diagnostics polling...")
                spot_stop_raised = False
                try:
                    spot_poll_stopped = await spot_control.stop_spot_poll_loop()
                except Exception as exc:
                    spot_stop_raised = True
                    spot_poll_stopped = False
                    _logger.warning(
                        "[Main] Lifespan SPOT poll shutdown failed error_type=%s %s",
                        type(exc).__name__,
                        _lifecycle_log_fields(),
                    )
                if not spot_poll_stopped:
                    _logger.warning(
                        "SPOT poll or transport missed the initial lifespan shutdown deadline"
                    )
                observation_fact_drained = (
                    await _wait_for_spot_observation_fact_drain("Lifespan")
                )
                if not observation_fact_drained:
                    _logger.warning(
                        "SPOT observation fact writes did not drain before lifespan "
                        "shutdown; closeout will recheck before finalizing"
                    )
                try:
                    image_capture_drained = await asyncio.to_thread(
                        spot_control.stop_spot_image_capture_for_shutdown,
                        timeout_sec=config.SPOT_IMAGE_CAPTURE_SHUTDOWN_TIMEOUT_SEC,
                    )
                except Exception as exc:
                    image_capture_drained = False
                    _logger.warning(
                        "[Main] Lifespan image capture shutdown failed error_type=%s %s",
                        type(exc).__name__,
                        _lifecycle_log_fields(),
                    )
                if not image_capture_drained:
                    shutdown_failures.append("spot_image_capture")
                    _logger.error(
                        "SPOT image capture shutdown did not complete cleanly; "
                        "the final image fact manifest will be suppressed"
                    )
            if "comm_metrics" in started_services:
                print("[Main] Stopping Comm Metrics Logger...")
                if not await _run_lifespan_stop_stage(
                    "comm_metrics",
                    comm_metrics_logger_service.stop,
                ):
                    shutdown_failures.append("comm_metrics")
            if "memory_service" in started_services:
                print("[Main] Stopping Memory Service...")
                if not await _run_lifespan_stop_stage(
                    "memory_service",
                    memory_service.stop,
                ):
                    shutdown_failures.append("memory_service")
            if "plc_service" in started_services:
                print("[Main] Stopping PLC Service...")
                if not await _run_lifespan_stop_stage(
                    "plc_service",
                    plc_service.stop,
                ):
                    shutdown_failures.append("plc_service")
            if "config_sync" in started_services:
                print("[Main] Stopping Config Sync Agent...")
                if not await _run_lifespan_stop_stage(
                    "config_sync",
                    config_sync_agent.stop,
                ):
                    shutdown_failures.append("config_sync")
            if "config_watch" in started_services:
                print("[Main] Stopping Config Watcher...")
                if not await _run_lifespan_stop_stage(
                    "config_watch",
                    config_watch_service.stop,
                ):
                    shutdown_failures.append("config_watch")
            if "csv_logger" in started_services:
                print("[Main] Stopping CSV Logger...")
                if not await _run_lifespan_stop_stage(
                    "csv_logger",
                    lambda: logger_service.stop(
                        timeout_sec=config.CSV_LOGGER_CONTROL_SHUTDOWN_TIMEOUT_SEC,
                        finalize_spot_image_manifest=image_capture_drained,
                        finalize_spot_observation_manifest=observation_fact_drained,
                    ),
                ):
                    shutdown_failures.append("csv_logger")
                    _logger.warning(
                        "CSV logger did not stop cleanly during lifespan shutdown"
                    )
            if spot_start_attempted:
                observation_fact_drained = _probe_spot_observation_fact_drained(
                    "Lifespan final"
                )
                spot_poll_stopped = not spot_stop_raised and _probe_spot_poll_shutdown_drained(
                    "Lifespan final",
                    spot_poll_stopped,
                )
                spot_producers_settled = _probe_spot_poll_producers_settled(
                    "Lifespan final",
                    spot_poll_stopped,
                )
                if not spot_poll_stopped:
                    shutdown_failures.append("spot_poll")
                    _logger.error(
                        "SPOT poll or transport did not drain before lifespan shutdown"
                    )
                if not observation_fact_drained:
                    shutdown_failures.append("spot_observation_fact")
                    _logger.error(
                        "SPOT observation fact writes did not drain before lifespan shutdown"
                    )
                if spot_producers_settled:
                    print("[Main] Stopping SPOT diagnostic request journal...")
                    if not await _run_lifespan_stop_stage(
                        "spot_diagnostic_journal",
                        spot_control.stop_spot_diagnostic_request_journal,
                    ):
                        shutdown_failures.append("spot_diagnostic_journal")
            if not await _finish_shutdown_evidence(
                "lifespan", shutdown_evidence,
                stages={
                    "started_services": sorted(started_services),
                    "spot_start_attempted": spot_start_attempted,
                    "failed_stages": list(shutdown_failures),
                    "primary_error": shutdown_has_primary_error,
                },
                stage_exit_code=2 if shutdown_failures or shutdown_has_primary_error else 0,
            ):
                shutdown_failures.append("shutdown_evidence")
            if not _all_shutdown_evidence_verified():
                shutdown_failures.append("shutdown_evidence_peers")
            if shutdown_failures and not shutdown_has_primary_error:
                raise RuntimeError(
                    "lifespan shutdown incomplete: "
                    + ", ".join(shutdown_failures)
                )
            if shutdown_failures:
                _logger.error(
                    "[Main] Lifespan shutdown incomplete while preserving primary "
                    "error stages=%s %s",
                    ",".join(shutdown_failures),
                    _lifecycle_log_fields(),
                )
        finally:
            release_single_instance_lock()

# --- App Definition ---
@asynccontextmanager
async def lifespan_with_csv_lock_trace(application: FastAPI):
    with csv_lock_trace_session(), persistence_timing_session():
        async with lifespan(application):
            yield


app = FastAPI(
    title="Smart Factory Logger V2 API",
    description="Backend API for Smart Factory Logger V2 (Web Tech)",
    version=config.APP_VERSION,
    lifespan=lifespan_with_csv_lock_trace
)

# Register Routers
app.include_router(ai_tools_dispatcher.router, prefix="/api", tags=["AI Tool Calling"])

# CORS (Allow Frontend Access)
app.add_middleware(
    CORSMiddleware,
    allow_origins=["*"],
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
    expose_headers=[
        _SPOT_IMAGE_AT_HEADER,
        _SPOT_IMAGE_SOURCE_HEADER,
        _SPOT_IMAGE_LATENCY_HEADER,
        _SPOT_IMAGE_AGE_HEADER,
        _SPOT_IMAGE_PROFILE_HEADER,
        _SPOT_IMAGE_TRANSPORT_HEADER,
        *spot_live_delivery.DELIVERY_HEADERS,
        "X-Spot-Image-Upstream-Suppressed",
        "X-Spot-Image-Upstream-Dispatch",
        "X-Spot-Image-Suppression-Reason",
        "Retry-After",
        _SPOT_INTERNAL_TEMPERATURE_HEADER,
        _SPOT_INTERNAL_TEMPERATURE_AT_HEADER,
        _SPOT_INTERNAL_TEMPERATURE_STATUS_HEADER,
    ],
)


_CONTROL_SHUTDOWN_REQUIRED_STATUS_KEYS = (
    "spot_poll_loop_stopped",
    "spot_diagnostic_journal_stopped",
    "spot_observation_fact_drained",
    "spot_image_capture_drained",
    "plc_service_stopped",
    "logger_service_stopped",
    "comm_metrics_logger_service_stopped",
    "memory_service_stopped",
    "config_sync_agent_stopped",
    "config_watch_service_stopped",
)
_control_shutdown_tasks: set[asyncio.Task[None]] = set()
_spot_connection_test_lock = asyncio.Lock()
_spot_connection_test_next_allowed_at = 0.0
_SPOT_CONNECTION_TEST_COOLDOWN_SECONDS = 30.0


def _run_control_shutdown_stage(
    *,
    stage: str,
    status_key: str,
    stopper: Callable[[], Any],
    status: dict[str, Any],
) -> bool:
    started_perf = time.perf_counter()
    _logger.info(
        "[Main] Control shutdown stage begin stage=%s %s",
        stage,
        _lifecycle_log_fields(),
    )
    try:
        result = stopper()
        succeeded = result is True
    except Exception as exc:
        succeeded = False
        _logger.warning(
            "[Main] Control shutdown stage failed stage=%s error_type=%s %s",
            stage,
            type(exc).__name__,
            _lifecycle_log_fields(),
        )

    elapsed_ms = round((time.perf_counter() - started_perf) * 1000.0, 1)
    status[status_key] = succeeded
    status[f"{stage}_elapsed_ms"] = elapsed_ms
    _logger.info(
        "[Main] Control shutdown stage complete stage=%s success=%s elapsed_ms=%.1f %s",
        stage,
        succeeded,
        elapsed_ms,
        _lifecycle_log_fields(),
    )
    return succeeded


async def _run_async_control_shutdown_stage(
    *,
    stage: str,
    status_key: str,
    stopper: Callable[[], Any],
    status: dict[str, Any],
) -> bool:
    started_perf = time.perf_counter()
    _logger.info(
        "[Main] Control shutdown stage begin stage=%s %s",
        stage,
        _lifecycle_log_fields(),
    )
    try:
        result = await stopper()
        succeeded = result is True
    except Exception as exc:
        succeeded = False
        status[f"{stage}_error_type"] = type(exc).__name__
        _logger.warning(
            "[Main] Control shutdown stage failed stage=%s error_type=%s %s",
            stage,
            type(exc).__name__,
            _lifecycle_log_fields(),
        )

    elapsed_ms = round((time.perf_counter() - started_perf) * 1000.0, 1)
    status[status_key] = succeeded
    status[f"{stage}_elapsed_ms"] = elapsed_ms
    _logger.info(
        "[Main] Control shutdown stage complete stage=%s success=%s elapsed_ms=%.1f %s",
        stage,
        succeeded,
        elapsed_ms,
        _lifecycle_log_fields(),
    )
    return succeeded


def _stop_services_for_control_shutdown(
    *,
    observation_fact_drained: bool,
) -> dict[str, Any]:
    status: dict[str, Any] = {
        "spot_observation_fact_drained": observation_fact_drained,
    }
    shutdown_started_perf = time.perf_counter()

    image_capture_drained = _run_control_shutdown_stage(
        stage="spot_image_capture",
        status_key="spot_image_capture_drained",
        stopper=lambda: spot_control.stop_spot_image_capture_for_shutdown(
            timeout_sec=config.SPOT_IMAGE_CAPTURE_SHUTDOWN_TIMEOUT_SEC
        ),
        status=status,
    )
    if not image_capture_drained:
        _logger.warning(
            "SPOT image capture shutdown did not complete cleanly; "
            "review pending writes and recorded write failures"
        )

    _run_control_shutdown_stage(
        stage="plc_service",
        status_key="plc_service_stopped",
        stopper=plc_service.stop,
        status=status,
    )

    logger_service_stopped = _run_control_shutdown_stage(
        stage="logger_service",
        status_key="logger_service_stopped",
        stopper=lambda: logger_service.stop(
            timeout_sec=config.CSV_LOGGER_CONTROL_SHUTDOWN_TIMEOUT_SEC,
            finalize_spot_image_manifest=image_capture_drained,
            finalize_spot_observation_manifest=observation_fact_drained,
        ),
        status=status,
    )
    if not logger_service_stopped:
        _logger.warning(
            "CSV logger did not stop within %.1f seconds before control shutdown",
            config.CSV_LOGGER_CONTROL_SHUTDOWN_TIMEOUT_SEC,
        )

    _run_control_shutdown_stage(
        stage="comm_metrics_logger_service",
        status_key="comm_metrics_logger_service_stopped",
        stopper=comm_metrics_logger_service.stop,
        status=status,
    )
    _run_control_shutdown_stage(
        stage="memory_service",
        status_key="memory_service_stopped",
        stopper=memory_service.stop,
        status=status,
    )
    _run_control_shutdown_stage(
        stage="config_sync_agent",
        status_key="config_sync_agent_stopped",
        stopper=config_sync_agent.stop,
        status=status,
    )
    _run_control_shutdown_stage(
        stage="config_watch_service",
        status_key="config_watch_service_stopped",
        stopper=config_watch_service.stop,
        status=status,
    )

    status["spot_observation_fact_drained"] = (
        _probe_spot_observation_fact_drained("Control shutdown final")
    )
    status["total_elapsed_ms"] = round(
        (time.perf_counter() - shutdown_started_perf) * 1000.0,
        1,
    )
    return status


def _control_shutdown_exit_code(status: dict[str, Any]) -> int:
    all_stages_stopped = all(
        status.get(key) is True for key in _CONTROL_SHUTDOWN_REQUIRED_STATUS_KEYS
    )
    return 0 if all_stages_stopped else 2


@app.middleware("http")
async def record_request_stats(request: Request, call_next):
    entry = start_health_entry_timing(request) if request.scope.get("path") == "/health" else None
    trace_id = str(uuid.uuid4())
    token = trace_id_var.set(trace_id)
    
    global _stats_total_requests
    global _stats_total_latency_ms
    global _stats_last_latency_ms
    global _stats_last_path
    global _stats_last_status
    global _stats_last_time
    global _stats_error_count
    start = time.perf_counter()
    status_code = 500
    client_host = request.client.host if request.client else "unknown"
    is_spot_payload_rejection = False
    response = None
    try:
        if _should_log_access_start(request.url.path):
            _logger.info(f"[Access] INCOMING: {client_host} -> {request.method} {request.url.path}")
        
        if entry is not None:
            entry.mark("dispatch")
        response = await call_next(request)
        status_code = response.status_code
        
        is_spot_payload_rejection = _is_spot_payload_rejection_response(
            request.url.path,
            status_code,
            dict(response.headers),
        )

        is_spot_image_route = request.url.path in _SPOT_IMAGE_PATHS
        if status_code >= 500 and not is_spot_payload_rejection and not is_spot_image_route:
            try:
                observability_service.record_error(
                    "api",
                    f"HTTP {status_code}",
                    path=request.url.path,
                    status_code=status_code,
                    error_type="http_5xx",
                )
            except Exception:
                pass
        return response
    except Exception as exc:
        try:
            observability_service.record_error(
                "api",
                str(exc),
                path=request.url.path,
                status_code=500,
                error_type=exc.__class__.__name__,
            )
        except Exception:
            pass
        raise
    finally:
        elapsed_ms = (time.perf_counter() - start) * 1000
        _log_access_completion(request.url.path, client_host, status_code, elapsed_ms)
        
        if response is not None:
            response.headers["X-Trace-ID"] = trace_id
            
        try:
            observability_service.record_request(request.url.path, status_code, elapsed_ms, client_host)
        except Exception:
            pass
        with _stats_lock:
            _stats_total_requests += 1
            _stats_total_latency_ms += elapsed_ms
            _stats_last_latency_ms = int(elapsed_ms)
            _stats_last_path = request.url.path
            _stats_last_status = status_code
            _stats_last_time = time.time()
            if status_code >= 400 and not is_spot_payload_rejection:
                _stats_error_count += 1
        trace_id_var.reset(token)

@app.get("/")
def read_root():
    frontend_status = get_frontend_static_status(
        frontend_dist,
        frontend_mode,
        frontend_source,
        frontend_source_origin,
        frontend_resolution_reason,
        frontend_resolution_candidate_specs,
    )
    if frontend_status["frontend_static_ready"]:
        index_path = frontend_dist / "index.html"
        if frontend_status["frontend_index_exists"]:
            return frontend_file_response(index_path)

    _logger.error(
        "Frontend index unavailable for root request",
        extra={
            **get_frontend_log_context(),
            "frontend_missing_assets": frontend_status["frontend_missing_assets"],
        },
    )
    return build_frontend_error_response(503, "Frontend bundle is incomplete.")

@app.get("/api/data", response_model=FactoryData)
async def get_data():
    """Get latest snapshot from PLC Service (Memory)"""
    return plc_service.get_latest_data()


@app.get("/api/data/history", response_model=FactoryDataHistoryResponse)
async def get_data_history(
    since_ms: Annotated[int, Query(ge=0)],
    limit: Annotated[int, Query(ge=1, le=PLCService.HISTORY_MAX_SAMPLES)] = 36000,
    cursor: Annotated[str | None, Query(max_length=49)] = None,
):
    try:
        body = await asyncio.to_thread(plc_service.get_data_history_json, since_ms, limit, cursor)
        return Response(content=body, media_type="application/json")
    except ValueError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc


def _netloc_from_header(value: str | None) -> str:
    if not value:
        return ""
    return value.strip().lower()


def _hostname_from_netloc(value: str | None) -> str:
    if not value:
        return ""
    parsed = urlsplit(f"//{value.strip()}")
    return (parsed.hostname or "").lower()


def _is_loopback_hostname(hostname: str) -> bool:
    if hostname == "localhost":
        return True
    try:
        return ipaddress.ip_address(hostname).is_loopback
    except ValueError:
        return False


def _is_trusted_request_source(source: str, host_header: str | None) -> bool:
    parsed = urlsplit(source)
    if parsed.scheme not in {"http", "https"}:
        return False

    source_netloc = _netloc_from_header(parsed.netloc)
    request_netloc = _netloc_from_header(host_header)
    if source_netloc and source_netloc == request_netloc:
        return True

    source_host = (parsed.hostname or "").lower()
    request_host = _hostname_from_netloc(host_header)
    return _is_loopback_hostname(source_host) and _is_loopback_hostname(request_host)


def _require_operator_metadata_write_access(request: Request) -> None:
    origin = request.headers.get("origin")
    host_header = request.headers.get("host")
    if origin:
        if origin.strip().lower() == "null":
            client_host = request.client.host if request.client else ""
            if _is_loopback_hostname(client_host):
                return
        elif _is_trusted_request_source(origin, host_header):
            return
        raise HTTPException(status_code=403, detail="Operator metadata updates require a trusted origin")

    referer = request.headers.get("referer")
    if referer:
        if _is_trusted_request_source(referer, host_header):
            return
        raise HTTPException(status_code=403, detail="Operator metadata updates require a trusted origin")

    client_host = request.client.host if request.client else ""
    if _is_loopback_hostname(client_host):
        return
    raise HTTPException(status_code=403, detail="Operator metadata updates require a local request")


def _require_embedded_control_token(control_token: str | None) -> None:
    expected_token = os.environ.get("SFL_CONTROL_TOKEN", "")
    if (
        not expected_token
        or control_token is None
        or not secrets.compare_digest(control_token, expected_token)
    ):
        raise HTTPException(status_code=403, detail="Invalid embedded control token")


def _require_local_control_access(
    request: Request,
    control_token: str | None,
    action: str,
) -> None:
    client_host = request.client.host if request.client else ""
    if not _is_loopback_hostname(client_host):
        raise HTTPException(
            status_code=403,
            detail=f"{action} require a local request",
        )
    if is_embedded_electron():
        _require_embedded_control_token(control_token)
        return
    origin = request.headers.get("origin", "").strip()
    referer = request.headers.get("referer", "").strip()
    origin_host = urlsplit(origin).hostname if origin else None
    referer_host = urlsplit(referer).hostname if referer else None
    if origin and not _is_loopback_hostname(origin_host or ""):
        raise HTTPException(
            status_code=403,
            detail=f"{action} require a local development origin",
        )
    if referer and not _is_loopback_hostname(referer_host or ""):
        raise HTTPException(
            status_code=403,
            detail=f"{action} require a local development origin",
        )


def _require_connection_test_access(
    request: Request,
    control_token: str | None,
) -> None:
    _require_local_control_access(request, control_token, "Connection tests")


def _require_control_shutdown_access(
    request: Request,
    control_token: str | None,
) -> None:
    _require_local_control_access(request, control_token, "Control shutdown requests")


def _require_control_health_access(
    request: Request,
    control_token: str | None,
) -> None:
    _require_local_control_access(request, control_token, "Control health requests")


@app.get("/api/facility/operator-metadata", response_model=OperatorMetadata)
async def get_operator_metadata():
    return operator_metadata_store.get()


@app.put("/api/facility/operator-metadata", response_model=OperatorMetadata)
def update_operator_metadata(payload: OperatorMetadataUpdate, request: Request):
    _require_operator_metadata_write_access(request)
    try:
        metadata = operator_metadata_store.update(payload)
        _logger.info(
            "Operator metadata updated",
            extra={
                "operator_metadata_valid": metadata.valid,
                "operator_metadata_missing_fields": ",".join(metadata.missing_fields),
            },
        )
        return metadata
    except Exception as exc:
        _logger.error("Operator metadata save failed: %s", exc)
        raise HTTPException(status_code=500, detail="Operator metadata save failed") from exc


@app.delete("/api/facility/operator-metadata", response_model=OperatorMetadata)
def reset_operator_metadata(request: Request):
    _require_operator_metadata_write_access(request)
    try:
        metadata = operator_metadata_store.reset()
        _logger.info(
            "Operator metadata reset",
            extra={
                "operator_metadata_valid": metadata.valid,
                "operator_metadata_missing_fields": ",".join(metadata.missing_fields),
            },
        )
        return metadata
    except Exception as exc:
        _logger.error("Operator metadata reset failed: %s", exc)
        raise HTTPException(status_code=500, detail="Operator metadata reset failed") from exc


HEALTH_SLOW_RESPONSE_THRESHOLD_MS = 500.0


def build_health_payload(*, diagnostic: HealthTiming | None = None) -> dict[str, Any]:
    started_perf = time.perf_counter()

    if diagnostic is None:
        plc_health = plc_service.get_health()
    else:
        with capture_plc_health_waits(diagnostic), capture_health_detail(diagnostic.detail):
            plc_health = plc_service.get_health()
        diagnostic.mark("plc_done")
    plc_completed_perf = time.perf_counter()

    runtime_info = get_runtime_info()
    if diagnostic is not None:
        diagnostic.mark("runtime_done")
    runtime_completed_perf = time.perf_counter()

    frontend_status = get_frontend_static_status(
        frontend_dist,
        frontend_mode,
        frontend_source,
        frontend_source_origin,
        frontend_resolution_reason,
        frontend_resolution_candidate_specs,
    )
    completed_perf = time.perf_counter()
    if diagnostic is not None:
        diagnostic.mark("frontend_done")

    total_ms = (completed_perf - started_perf) * 1000.0
    if total_ms >= HEALTH_SLOW_RESPONSE_THRESHOLD_MS:
        _logger.warning(
            "[Health] Slow response",
            extra={
                "health_total_ms": round(total_ms, 1),
                "health_plc_service_ms": round(
                    (plc_completed_perf - started_perf) * 1000.0,
                    1,
                ),
                "health_runtime_info_ms": round(
                    (runtime_completed_perf - plc_completed_perf) * 1000.0,
                    1,
                ),
                "health_frontend_static_ms": round(
                    (completed_perf - runtime_completed_perf) * 1000.0,
                    1,
                ),
                "session": _app_session_id,
                "pid": os.getpid(),
                "started_at": _app_started_at_iso,
            },
        )

    return {
        **plc_health,
        **runtime_info,
        **frontend_status,
    }


@app.get("/health")
async def health(request: Request, response: Response):
    diagnostic = start_health_timing(request)
    if diagnostic is None:
        return await asyncio.to_thread(build_health_payload)

    def build_timed_health():
        diagnostic.worker_tid = threading.get_native_id()
        diagnostic.mark("worker_enter")
        diagnostic.native["worker_begin"] = capture_health_clock()
        payload = build_health_payload(diagnostic=diagnostic)
        diagnostic.mark("worker_exit")
        diagnostic.native["worker_end"] = capture_health_clock()
        return payload

    diagnostic.mark("submitted")
    payload = await asyncio.to_thread(build_timed_health)
    diagnostic.mark("route_resume")
    diagnostic.native["loop_end"] = capture_health_clock()
    # Serialization, middleware completion and socket writes occur after this point.
    response.headers[TIMING_HEADER] = diagnostic.header()
    if diagnostic.detail is not None:
        detail_header = diagnostic.detail.header(diagnostic.worker_tid)
        if detail_header is not None:
            response.headers[DETAIL_TIMING_HEADER] = detail_header
    if diagnostic.entry is not None:
        entry_header = diagnostic.entry.header()
        if entry_header is not None:
            response.headers[ENTRY_TIMING_HEADER] = entry_header
    if (schedule := snapshot_poll_schedule()) is not None:
        payload['spot_poll_schedule'] = schedule
    if (device_stages := snapshot_spot_device_timing(request.headers.get(CURSOR_HEADER))) is not None:
        payload['spot_device_stages'] = device_stages
    return payload

@app.get("/stats")
async def stats():
    data = observability_service.get_stats()
    data["uptime_sec"] = int(time.time() - _app_start_time)
    return data

@app.get("/api/observability/errors")
async def list_observability_errors(limit: int = 50):
    try:
        items = observability_service.get_errors(limit)
        summary = observability_service.get_error_summary()
        return {"items": items, "summary": summary}
    except Exception as exc:
        _logger.error("Observability errors fetch failed: %s", exc)
        raise HTTPException(status_code=500, detail=str(exc)) from exc

@app.post("/api/observability/errors/clear")
def clear_observability_errors():
    try:
        observability_service.clear_errors()
        return {"ok": True}
    except Exception as exc:
        _logger.error("Observability errors clear failed: %s", exc)
        raise HTTPException(status_code=500, detail=str(exc)) from exc

@app.post("/api/observability/export")
async def export_observability(payload: ObservabilityExportRequest):
    global _last_observability_export_path
    try:
        # Vercel Guidelines: Run independent tasks concurrently
        health_task = asyncio.to_thread(plc_service.get_health)
        stats_task = asyncio.to_thread(observability_service.get_stats)
        errors_task = asyncio.to_thread(observability_service.get_errors, 200) if payload.include_errors else asyncio.to_thread(lambda: [])
        
        health_snapshot, stats_snapshot, errors_snapshot = await asyncio.gather(
            health_task, stats_task, errors_task
        )

        front_errors_payload: list[dict[str, Any]] = []
        if payload.front_errors:
            for item in payload.front_errors:
                data = item.dict()
                ts_value = data.get("time")
                ts_sec: float | None = None
                ts_ms: int | None = None
                if isinstance(ts_value, (int, float)):
                    ts_sec = float(ts_value)
                    if ts_sec > 1_000_000_000_000:
                        ts_ms = int(ts_sec)
                        ts_sec = ts_sec / 1000.0
                    else:
                        ts_ms = int(ts_sec * 1000)
                    data["time"] = ts_sec
                    data["time_ms"] = ts_ms
                    data["time_iso"] = datetime.fromtimestamp(ts_sec, tz=timezone.utc).isoformat(
                        timespec="seconds"
                    )
                front_errors_payload.append(data)
        snapshot = {
            "generated_at": datetime.now().isoformat(timespec="seconds"),
            "health": health_snapshot,
            "stats": stats_snapshot,
            "errors": errors_snapshot,
            "front_errors": front_errors_payload,
            "front_error_count": len(front_errors_payload),
        }
        log_dir = _resolve_log_dir()
        filename = f"observability_snapshot_{datetime.now().strftime('%Y%m%d_%H%M%S')}.json"
        
        # Vercel Guidelines: Use non-blocking disk I/O when possible or offload
        def _write_and_persist():
            path = log_dir / filename
            path.write_text(json.dumps(snapshot, ensure_ascii=True, indent=2), encoding="utf-8")
            _persist_observability_export_state(path)
            return path
            
        path = await asyncio.to_thread(_write_and_persist)
        _last_observability_export_path = path
        return {"ok": True, "path": str(path), "size": path.stat().st_size}
    except Exception as exc:
        _logger.error("Observability export failed: %s", exc)
        raise HTTPException(status_code=500, detail=str(exc)) from exc

@app.post("/api/observability/export/open-file")
def open_observability_export_file():
    try:
        path, _ = _resolve_last_observability_export()
        if not path or not path.exists():
            raise HTTPException(status_code=404, detail="Export file missing")
        _open_path(path)
        return {"ok": True, "path": str(path)}
    except HTTPException:
        raise
    except Exception as exc:
        _logger.error("Open export file failed: %s", exc)
        raise HTTPException(status_code=500, detail=str(exc)) from exc

@app.post("/api/observability/export/open-folder")
def open_observability_export_folder():
    try:
        path, _ = _resolve_last_observability_export()
        if not path or not path.exists():
            raise HTTPException(status_code=404, detail="Export file missing")
        _open_path(path.parent)
        return {"ok": True, "path": str(path.parent)}
    except HTTPException:
        raise
    except Exception as exc:
        _logger.error("Open export folder failed: %s", exc)
        raise HTTPException(status_code=500, detail=str(exc)) from exc

@app.get("/api/observability/export/latest")
def get_observability_export_latest():
    path, updated_at = _resolve_last_observability_export()
    return {
        "path": str(path) if path else None,
        "updated_at": updated_at,
    }


@app.get("/api/memory/state")
def get_memory_state():
    try:
        return memory_service.get_summary_state()
    except Exception as exc:
        _logger.error("Memory state fetch failed: %s", exc)
        raise HTTPException(status_code=500, detail=str(exc)) from exc


@app.get("/api/memory/details")
def get_memory_details():
    try:
        return memory_service.get_details_state()
    except Exception as exc:
        _logger.error("Memory details fetch failed: %s", exc)
        raise HTTPException(status_code=500, detail=str(exc)) from exc


@app.post("/api/memory/profiler/start")
def start_memory_profiler():
    try:
        return memory_service.start_profiler()
    except Exception as exc:
        _logger.error("Memory profiler start failed: %s", exc)
        raise HTTPException(status_code=500, detail=str(exc)) from exc


@app.post("/api/memory/profiler/stop")
def stop_memory_profiler():
    try:
        return memory_service.stop_profiler()
    except Exception as exc:
        _logger.error("Memory profiler stop failed: %s", exc)
        raise HTTPException(status_code=500, detail=str(exc)) from exc


@app.post("/api/memory/snapshot")
def capture_memory_snapshot():
    try:
        return memory_service.capture_snapshot()
    except Exception as exc:
        _logger.error("Memory snapshot failed: %s", exc)
        raise HTTPException(status_code=500, detail=str(exc)) from exc


@app.post("/api/memory/gc")
def capture_memory_gc_snapshot():
    try:
        return memory_service.capture_gc_snapshot()
    except Exception as exc:
        _logger.error("Memory GC snapshot failed: %s", exc)
        raise HTTPException(status_code=500, detail=str(exc)) from exc


@app.post("/api/memory/export")
async def export_memory_snapshot(payload: MemoryExportRequest):
    global _last_memory_export_path
    try:
        snapshot = await asyncio.to_thread(memory_service.build_export_payload, payload.frontend or {})
        log_dir = _resolve_log_dir()
        filename = f"memory_snapshot_{datetime.now().strftime('%Y%m%d_%H%M%S')}.json"

        def _write_and_persist() -> Path:
            path = log_dir / filename
            path.write_text(json.dumps(snapshot, ensure_ascii=True, indent=2), encoding="utf-8")
            _persist_memory_export_state(path)
            return path

        path = await asyncio.to_thread(_write_and_persist)
        _last_memory_export_path = path
        return {"ok": True, "path": str(path), "size": path.stat().st_size}
    except Exception as exc:
        _logger.error("Memory export failed: %s", exc)
        raise HTTPException(status_code=500, detail=str(exc)) from exc


@app.get("/api/memory/export/latest")
def get_memory_export_latest():
    path, updated_at = _resolve_last_memory_export()
    return {
        "path": str(path) if path else None,
        "updated_at": updated_at,
    }


@app.post("/api/memory/export/open-file")
def open_memory_export_file():
    try:
        path, _ = _resolve_last_memory_export()
        if not path or not path.exists():
            raise HTTPException(status_code=404, detail="Export file missing")
        _open_path(path)
        return {"ok": True, "path": str(path)}
    except HTTPException:
        raise
    except Exception as exc:
        _logger.error("Open memory export file failed: %s", exc)
        raise HTTPException(status_code=500, detail=str(exc)) from exc


@app.post("/api/memory/export/open-folder")
def open_memory_export_folder():
    try:
        path, _ = _resolve_last_memory_export()
        if not path or not path.exists():
            raise HTTPException(status_code=404, detail="Export file missing")
        _open_path(path.parent)
        return {"ok": True, "path": str(path.parent)}
    except HTTPException:
        raise
    except Exception as exc:
        _logger.error("Open memory export folder failed: %s", exc)
        raise HTTPException(status_code=500, detail=str(exc)) from exc

@app.get("/api/logs/comm-metrics")
def comm_metrics_log_info():
    try:
        return {"path": comm_metrics_logger_service.get_log_path()}
    except Exception as exc:
        _logger.error("Comm metrics log path failed: %s", exc)
        raise HTTPException(status_code=500, detail=str(exc)) from exc

@app.post("/api/logs/comm-metrics/open")
def open_comm_metrics_log():
    try:
        log_path = comm_metrics_logger_service.get_log_path()
        if not log_path:
            raise HTTPException(status_code=404, detail="Comm metrics log not available")
        target = Path(log_path).parent
        _open_path(target)
        return {"ok": True, "path": str(target)}
    except HTTPException:
        raise
    except Exception as exc:
        _logger.error("Open comm metrics log failed: %s", exc)
        raise HTTPException(status_code=500, detail=str(exc)) from exc

@app.post("/api/logs/comm-metrics/open-file")
def open_comm_metrics_log_file():
    try:
        log_path = comm_metrics_logger_service.get_log_path()
        if not log_path:
            raise HTTPException(status_code=404, detail="Comm metrics log not available")
        target = Path(log_path)
        _open_path(target)
        return {"ok": True, "path": str(target)}
    except HTTPException:
        raise
    except Exception as exc:
        _logger.error("Open comm metrics log file failed: %s", exc)
        raise HTTPException(status_code=500, detail=str(exc)) from exc

@app.get("/api/config")
async def get_config():
    try:
        return get_config_snapshot()
    except Exception as exc:
        _logger.error("Config load failed: %s", exc)
        raise HTTPException(status_code=500, detail="Config load failed") from exc


@app.post("/api/config")
def save_config(payload: ConfigUpdate):
    """Save configuration settings. Requires override enabled for local changes."""
    try:
        return update_config(payload, source="local")
    except PermissionError as exc:
        _logger.warning("Config save permission error: %s", exc)
        raise HTTPException(status_code=403, detail=str(exc)) from exc
    except ValueError as exc:
        _logger.warning("Config save validation error: %s", exc)
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    except Exception as exc:
        _logger.error("Config save failed: %s", exc)
        raise HTTPException(status_code=500, detail="Config save failed") from exc

class NoticeUpdateRequest(BaseModel):
    content: str


@app.get("/api/config/notice")
async def get_notice():
    return {"content": config.CUSTOM_NOTICE}


@app.post("/api/config/notice")
async def save_notice(payload: NoticeUpdateRequest):
    try:
        config.CUSTOM_NOTICE = payload.content
        update_payload = ConfigUpdate(settings=SettingsConfig(custom_notice=payload.content))
        update_config(update_payload, source="notice_widget")
        return {"status": "ok"}
    except Exception as exc:
        _logger.error("Notice save failed: %s", exc)
        raise HTTPException(status_code=500, detail=str(exc)) from exc


@app.post("/api/config/override")
def update_override(payload: OverrideToggle):
    try:
        return set_override_enabled(payload.enabled, payload.password, payload.actor)
    except PermissionError as exc:
        raise HTTPException(status_code=403, detail=str(exc)) from exc
    except Exception as exc:
        _logger.error("Override update failed: %s", exc)
        raise HTTPException(status_code=500, detail=str(exc)) from exc


class PasswordVerifyRequest(BaseModel):
    password: str


@app.post("/api/config/verify-password")
def verify_password(payload: PasswordVerifyRequest):
    """Verify the settings access password."""
    import configparser

    try:
        # Check if password is set using the already-imported get_config_snapshot
        snapshot = get_config_snapshot()
        password_set = snapshot.get("values", {}).get("settings", {}).get("password_set", False)
        
        if not password_set:
            # No password set, allow access
            return {"ok": True, "message": "비밀번호가 설정되지 않았습니다."}
        
        # Read actual password from config file
        config_path_str = snapshot.get("config_path", "")
        config_path = Path(config_path_str) if config_path_str else None
        
        if not config_path or not config_path.exists():
            return {"ok": True, "message": "설정 파일이 없습니다."}
        
        parser = configparser.ConfigParser()
        parser.optionxform = str
        parser.read(str(config_path), encoding="utf-8-sig")
        
        stored_password = ""
        if parser.has_option("SETTINGS", "password"):
            stored_password = parser.get("SETTINGS", "password").strip()
        
        if not stored_password:
            return {"ok": True, "message": "비밀번호가 설정되지 않았습니다."}
        
        if payload.password == stored_password:
            return {"ok": True, "message": "인증 성공"}
        else:
            raise HTTPException(status_code=403, detail="비밀번호가 일치하지 않습니다.")
    except HTTPException:
        raise
    except Exception as exc:
        _logger.error("Password verification failed: %s", exc)
        raise HTTPException(status_code=500, detail=str(exc)) from exc

@app.post("/api/config/restore-defaults")
def restore_config_defaults():
    try:
        return restore_defaults()
    except PermissionError as exc:
        raise HTTPException(status_code=403, detail=str(exc)) from exc
    except Exception as exc:
        _logger.error("Restore defaults failed: %s", exc)
        raise HTTPException(status_code=500, detail=str(exc)) from exc


@app.post("/api/config/restore-backup")
def restore_config_backup():
    try:
        return restore_backup()
    except FileNotFoundError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc
    except PermissionError as exc:
        raise HTTPException(status_code=403, detail=str(exc)) from exc
    except Exception as exc:
        _logger.error("Restore backup failed: %s", exc)
        raise HTTPException(status_code=500, detail=str(exc)) from exc


@app.post("/api/config/pending/apply")
def apply_pending():
    try:
        return apply_pending_config()
    except FileNotFoundError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc
    except PermissionError as exc:
        raise HTTPException(status_code=403, detail=str(exc)) from exc
    except Exception as exc:
        _logger.error("Pending config apply failed: %s", exc)
        raise HTTPException(status_code=500, detail=str(exc)) from exc


@app.post("/api/config/pending/clear")
def clear_pending():
    try:
        return clear_pending_config()
    except FileNotFoundError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc
    except Exception as exc:
        _logger.error("Pending config clear failed: %s", exc)
        raise HTTPException(status_code=500, detail=str(exc)) from exc

@app.get("/api/layout")
def get_layout():
    try:
        data = get_active_layout()
        if not data:
            raise HTTPException(status_code=404, detail="Layout not found")
        return data
    except HTTPException:
        raise
    except Exception as exc:
        _logger.error("Layout load failed: %s", exc)
        raise HTTPException(status_code=500, detail=str(exc)) from exc


@app.get("/api/layout/meta")
def layout_meta():
    try:
        return get_layout_meta()
    except Exception as exc:
        _logger.error("Layout meta failed: %s", exc)
        raise HTTPException(status_code=500, detail=str(exc)) from exc


@app.get("/api/layouts")
def get_layouts():
    try:
        return list_layouts()
    except Exception as exc:
        _logger.error("Layout list failed: %s", exc)
        raise HTTPException(status_code=500, detail=str(exc)) from exc


@app.post("/api/layouts")
def save_layout_slot_api(payload: LayoutSlotSaveRequest):
    try:
        return save_layout_slot(payload.name, payload.layout, payload.cols, payload.version, payload.slot_id)
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    except PermissionError as exc:
        raise HTTPException(status_code=403, detail=str(exc)) from exc
    except Exception as exc:
        _logger.error("Layout slot save failed: %s", exc)
        raise HTTPException(status_code=500, detail=str(exc)) from exc


@app.post("/api/layouts/restore")
def restore_layout_slot_api(payload: LayoutSlotRestoreRequest):
    try:
        return restore_layout_slot(payload.slot_id)
    except FileNotFoundError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    except PermissionError as exc:
        raise HTTPException(status_code=403, detail=str(exc)) from exc
    except Exception as exc:
        _logger.error("Layout slot restore failed: %s", exc)
        raise HTTPException(status_code=500, detail=str(exc)) from exc


@app.post("/api/layouts/delete")
def delete_layout_slot_api(payload: LayoutSlotDeleteRequest):
    try:
        return delete_layout_slot(payload.slot_id)
    except FileNotFoundError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    except PermissionError as exc:
        raise HTTPException(status_code=403, detail=str(exc)) from exc
    except Exception as exc:
        _logger.error("Layout slot delete failed: %s", exc)
        raise HTTPException(status_code=500, detail=str(exc)) from exc


@app.post("/api/layout")
def save_layout_api(payload: LayoutSaveRequest):
    try:
        return save_layout_slot("레이아웃", payload.layout, payload.cols, payload.version, None)
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    except PermissionError as exc:
        raise HTTPException(status_code=403, detail=str(exc)) from exc
    except Exception as exc:
        _logger.error("Layout save failed: %s", exc)
        raise HTTPException(status_code=500, detail=str(exc)) from exc


@app.post("/api/layout/restore")
def restore_layout_api():
    try:
        return restore_layout_backup()
    except FileNotFoundError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc
    except PermissionError as exc:
        raise HTTPException(status_code=403, detail=str(exc)) from exc
    except Exception as exc:
        _logger.error("Layout restore failed: %s", exc)
        raise HTTPException(status_code=500, detail=str(exc)) from exc


# --- Client-Specific Layout Storage ---
# Each client has a unique UUID; layouts are stored in AppData/Roaming/SmartFactoryLogger/layouts/

_CLIENT_LAYOUTS_DIR: Path | None = None


def _get_client_layouts_dir() -> Path:
    """Get the directory for storing client-specific layouts."""
    global _CLIENT_LAYOUTS_DIR
    if _CLIENT_LAYOUTS_DIR is not None:
        return _CLIENT_LAYOUTS_DIR
    
    # Use APPDATA on Windows, or a fallback for other systems
    appdata = os.environ.get("APPDATA")
    if appdata:
        base_dir = Path(appdata) / "SmartFactoryLogger"
    else:
        # Fallback for non-Windows systems
        base_dir = Path.home() / ".smartfactorylogger"
    
    layouts_dir = base_dir / "layouts"
    layouts_dir.mkdir(parents=True, exist_ok=True)
    _CLIENT_LAYOUTS_DIR = layouts_dir
    _logger.info(f"[ClientLayout] Storage directory: {layouts_dir}")
    return layouts_dir


def _validate_client_id(client_id: str) -> bool:
    """Validate that client_id is a safe UUID-like string."""
    import re
    # Accept UUID format or simple alphanumeric with dashes
    pattern = r'^[a-zA-Z0-9\-]{8,64}$'
    return bool(re.match(pattern, client_id))


class ClientLayoutSaveRequest(BaseModel):
    layout: dict[str, dict[str, Any]]
    cols: str | int | None = None
    version: str | None = None
    name: str | None = None


def _get_client_dir(client_id: str) -> Path:
    """Get (and create if needed) the directory for a specific client layout slots."""
    if not _validate_client_id(client_id):
        raise ValueError("Invalid client ID")
    
    # layouts/{client_id}/
    root = _get_client_layouts_dir()
    client_dir = root / client_id
    client_dir.mkdir(parents=True, exist_ok=True)
    return client_dir

def _make_safe_filename(name: str) -> str:
    """Convert a layout name to a safe filename."""
    # Replace invalid chars with underscore
    safe = "".join(c if c.isalnum() or c in ('-', '_') else '_' for c in name)
    return safe.strip('_') or "layout"

@app.get("/api/layouts/client/{client_id}/list")
def list_client_layouts(client_id: str):
    """List all layout slots for a specific client."""
    try:
        client_dir = _get_client_dir(client_id)
        files = list(client_dir.glob("*.json"))
        results = []
        
        for f in files:
            # Skip special file
            if f.name == "last_active.json":
                continue
                
            try:
                content = json.loads(f.read_text(encoding="utf-8"))
                results.append({
                    "id": f.stem, # safe filename as ID
                    "name": content.get("name", f.stem),
                    "updated_at": content.get("updated_at", ""),
                })
            except Exception:
                continue
                
        # Sort by updated_at desc
        results.sort(key=lambda x: x.get("updated_at", ""), reverse=True)
        return results

    except Exception as exc:
        _logger.error("Client layout list failed: %s", exc)
        raise HTTPException(status_code=500, detail=str(exc)) from exc


@app.get("/api/layouts/client/{client_id}/latest")
def get_client_latest_layout(client_id: str) -> dict[str, Any] | None:
    """Get the 'last active' layout for automatic restoration."""
    try:
        client_dir = _get_client_dir(client_id)
        active_path = client_dir / "last_active.json"
        
        if not active_path.exists():
            # 저장된 레이아웃이 없는 새 클라이언트는 정상 빈 상태로 응답한다.
            legacy_path = _get_client_layouts_dir() / f"{client_id}.json"
            if legacy_path.exists():
                return json.loads(legacy_path.read_text(encoding="utf-8"))
            return None
            
        data = json.loads(active_path.read_text(encoding="utf-8"))
        return data
    except HTTPException:
        raise
    except Exception as exc:
        _logger.error("Client latest layout load failed: %s", exc)
        raise HTTPException(status_code=500, detail=str(exc)) from exc


@app.get("/api/layouts/client/{client_id}/{slot_id}")
def get_client_layout_slot(client_id: str, slot_id: str):
    """Get a specific layout slot."""
    try:
        client_dir = _get_client_dir(client_id)
        # Security check: ensure slot_id is safe path component
        if not all(c.isalnum() or c in ('-', '_') for c in slot_id):
             raise HTTPException(status_code=400, detail="Invalid slot ID")
             
        file_path = client_dir / f"{slot_id}.json"
        
        if not file_path.exists():
            raise HTTPException(status_code=404, detail="Layout slot not found")
        
        data = json.loads(file_path.read_text(encoding="utf-8"))
        return data
    except HTTPException:
        raise
    except Exception as exc:
        _logger.error("Client layout slot load failed: %s", exc)
        raise HTTPException(status_code=500, detail=str(exc)) from exc


@app.post("/api/layouts/client/{client_id}")
def save_client_layout(client_id: str, payload: ClientLayoutSaveRequest):
    """
    Save layout for a specific client.
    Updates 'last_active.json' AND creates a named slot if 'name' is provided.
    """
    try:
        client_dir = _get_client_dir(client_id)
        
        data = {
            "layout": payload.layout,
            "cols": str(payload.cols) if payload.cols else "60",
            "version": payload.version or "v2",
            "name": payload.name or "Client Layout",
            "updated_at": datetime.now().isoformat(timespec="seconds"),
            "client_id": client_id,
        }
        
        json_data = json.dumps(data, ensure_ascii=False, indent=2)
        
        # 1. Always update last_active
        (client_dir / "last_active.json").write_text(json_data, encoding="utf-8")
        
        # 2. Save as named slot
        safe_name = _make_safe_filename(payload.name or "unnamed")
        slot_path = client_dir / f"{safe_name}.json"
        
        # Avoid overwriting if name collision? No, overwrite is expected for same name.
        slot_path.write_text(json_data, encoding="utf-8")
        
        _logger.info(f"[ClientLayout] Saved layout '{payload.name}' for client: {client_id}")
        
        return {"ok": True, "path": str(slot_path), "slot_id": safe_name}
    except HTTPException:
        raise
    except Exception as exc:
        _logger.error("Client layout save failed: %s", exc)
        raise HTTPException(status_code=500, detail=str(exc)) from exc


@app.delete("/api/layouts/client/{client_id}/{slot_id}")
def delete_client_layout(client_id: str, slot_id: str):
    """Delete a specific layout slot."""
    try:
        client_dir = _get_client_dir(client_id)
        # Security check
        if not all(c.isalnum() or c in ('-', '_') for c in slot_id):
             raise HTTPException(status_code=400, detail="Invalid slot ID")
             
        file_path = client_dir / f"{slot_id}.json"
        
        if not file_path.exists():
            raise HTTPException(status_code=404, detail="Layout slot not found")
        
        file_path.unlink()
        _logger.info(f"[ClientLayout] Deleted slot '{slot_id}' for client: {client_id}")
        
        return {"ok": True, "slot_id": slot_id}
    except HTTPException:
        raise
    except Exception as exc:
        _logger.error("Client layout delete failed: %s", exc)
        raise HTTPException(status_code=500, detail=str(exc)) from exc

@app.get("/api/config/central-status")
def central_status():
    try:
        return config_sync_agent.get_status()
    except Exception as exc:
        _logger.error("Central status failed: %s", exc)
        raise HTTPException(status_code=500, detail=str(exc)) from exc

@app.post("/api/config/sync")
def sync_central_config():
    try:
        return config_sync_agent.sync_now()
    except Exception as exc:
        _logger.error("Central sync failed: %s", exc)
        raise HTTPException(status_code=500, detail=str(exc)) from exc

@app.post("/api/control/reconnect")
def reconnect():
    try:
        if plc_service.stop() is not True:
            raise RuntimeError("Previous PLC workers/resources have not stopped")
        plc_service.start()
        return {"ok": True, "running": plc_service.running}
    except Exception as exc:
        _logger.error("Reconnect failed: %s", exc)
        raise HTTPException(status_code=500, detail=str(exc)) from exc


@app.post("/api/control/test-connection")
async def test_connection(
    payload: ConnectionTestPayload,
    request: Request,
    control_token: Annotated[str | None, Header(alias="X-SFL-Control-Token")] = None,
):
    global _spot_connection_test_next_allowed_at

    _require_connection_test_access(request, control_token)
    spot_probe_admitted = False
    if payload.spot is not None:
        now = time.monotonic()
        retry_after = max(
            1,
            math.ceil(_spot_connection_test_next_allowed_at - now),
        )
        if (
            _spot_connection_test_lock.locked()
            or now < _spot_connection_test_next_allowed_at
        ):
            raise HTTPException(
                status_code=429,
                detail="SPOT connection test is busy or cooling down",
                headers={"Retry-After": str(retry_after)},
            )
        await _spot_connection_test_lock.acquire()
        spot_probe_admitted = True
    try:
        result_keys: list[str] = []
        probes = []
        if payload.extruder is not None:
            result_keys.append("extruder")
            probes.append(
                asyncio.to_thread(
                    _test_tcp,
                    payload.extruder.ip,
                    payload.extruder.port,
                )
            )
        if payload.ls_plc is not None:
            result_keys.append("ls_plc")
            probes.append(
                asyncio.to_thread(
                    _test_tcp,
                    payload.ls_plc.ip,
                    payload.ls_plc.port,
                )
            )
        if payload.spot is not None:
            result_keys.append("spot")
            probes.append(
                spot_control.test_spot_http_connection(payload.spot.url)
            )
        if not probes:
            raise HTTPException(status_code=400, detail="No targets provided")
        probe_results = await asyncio.gather(*probes)
        results = dict(zip(result_keys, probe_results, strict=True))
        return {"results": results}
    except HTTPException:
        raise
    except Exception as exc:
        _logger.error("Connection test failed: %s", exc)
        raise HTTPException(status_code=500, detail=str(exc)) from exc
    finally:
        if spot_probe_admitted:
            _spot_connection_test_next_allowed_at = (
                time.monotonic() + _SPOT_CONNECTION_TEST_COOLDOWN_SECONDS
            )
            _spot_connection_test_lock.release()


@app.post("/api/control/path-health")
def path_health(payload: PathHealthRequest):
    try:
        results: dict[str, dict] = {}
        for item in payload.paths:
            results[item.key] = _check_path(item.path)
        return {"results": results}
    except Exception as exc:
        _logger.error("Path health failed: %s", exc)
        raise HTTPException(status_code=500, detail=str(exc)) from exc


@app.post("/api/control/path-create")
def path_create(payload: PathCreateRequest):
    try:
        path = Path(payload.path)
        path.mkdir(parents=True, exist_ok=True)
        return {"ok": True, "message": "created"}
    except Exception as exc:
        _logger.error("Path create failed: %s", exc)
        raise HTTPException(status_code=500, detail=str(exc)) from exc


@app.post("/api/control/folder-browse")
def folder_browse(payload: FolderBrowseRequest):
    """Open Windows folder browser dialog and return selected path."""
    try:
        import tkinter as tk
        from tkinter import filedialog
        
        root = tk.Tk()
        root.withdraw()  # Hide the main window
        root.attributes('-topmost', True)  # Bring to front
        
        initial = payload.initial_dir if payload.initial_dir and Path(payload.initial_dir).exists() else None
        title = payload.title or "폴더 선택"
        
        selected = filedialog.askdirectory(
            parent=root,
            initialdir=initial,
            title=title
        )
        
        root.destroy()
        
        if selected:
            return {"ok": True, "path": selected}
        else:
            return {"ok": False, "path": None, "message": "cancelled"}
    except Exception as exc:
        _logger.error("Folder browse failed: %s", exc)
        raise HTTPException(status_code=500, detail=str(exc)) from exc

@app.post("/api/control/snapshot")
def save_snapshot(payload: SnapshotRequest):
    try:
        snapshot_dir = Path(config.SNAPSHOT_PATH)
        snapshot_dir.mkdir(parents=True, exist_ok=True)
        data, ext = _decode_snapshot_payload(payload.image_base64)
        ext_value = (payload.format or ext or "png").lower().strip(".")
        if ext_value not in {"png", "jpg", "jpeg"}:
            ext_value = "png"
        base_name = (payload.name or "snapshot").strip()
        safe_name = "".join(ch for ch in base_name if ch.isalnum() or ch in {"-", "_"}).strip("_-")
        if not safe_name:
            safe_name = "snapshot"
        ts = datetime.now().strftime("%Y%m%d_%H%M%S")
        filename = f"{safe_name}_{ts}.{ext_value}"
        file_path = snapshot_dir / filename
        file_path.write_bytes(data)
        return {"ok": True, "path": str(file_path), "filename": filename}
    except Exception as exc:
        _logger.error("Snapshot save failed: %s", exc)
        raise HTTPException(status_code=500, detail=str(exc)) from exc

@app.post("/api/verify/compare")
def verify_compare(payload: VerificationCompareRequest):
    try:
        sample_count = max(int(payload.sample_count), 1)
        interval_sec = payload.interval_sec
        if interval_sec is None or interval_sec <= 0:
            interval_sec = config.INTERVAL_SEC
        return compare_with_reference(
            payload.reference_csv_path,
            sample_count,
            float(interval_sec),
            payload.tolerance_abs,
            payload.tolerance_pct,
        )
    except FileNotFoundError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc
    except Exception as exc:
        _logger.error("Verify compare failed: %s", exc)
        raise HTTPException(status_code=500, detail=str(exc)) from exc

@app.get("/api/spot/config")
def spot_config():
    image_capture = spot_control.get_spot_image_capture_health(wait_for_manifest=False)
    return {
        "image_url": _SPOT_LIVE_IMAGE_PATH,
        "snapshot_image_url": _SPOT_IMAGE_PATH,
        "image_refresh_interval": spot_control.get_spot_live_image_refresh_interval_sec(),
        "refresh_interval": config.SPOT_REFRESH_INTERVAL,
        "crosshair_x": config.SPOT_CROSSHAIR_X,
        "crosshair_y": config.SPOT_CROSSHAIR_Y,
        "crosshair_color": config.SPOT_CROSSHAIR_COLOR,
        "crosshair_thickness": config.SPOT_CROSSHAIR_THICKNESS,
        "crosshair_size": config.SPOT_CROSSHAIR_SIZE,
        "crosshair_gap": config.SPOT_CROSSHAIR_GAP,
        "widget_width": config.SPOT_WIDGET_WIDTH,
        "widget_height": config.SPOT_WIDGET_HEIGHT,
        "focus_step": config.SPOT_FOCUS_STEP,
        "actuator_step": config.SPOT_ACTUATOR_STEP,
        "focus_enabled": bool(config.SPOT_ACTUATOR_URL),
        "focus_diagnostics": _spot_focus_diagnostics(),
        "image": _spot_public_diagnostics(),
        "image_capture": image_capture,
        "storage_persistence": plc_service.get_storage_persistence_status(image_capture=image_capture),
        "csv_settings_identity": logger_service.get_csv_settings_identity(),
        "temperature_settings_identity": spot_control.get_spot_temperature_settings_identity(),
    }

@app.post("/api/spot/focus")
async def spot_focus(steps: int = 0):
    try:
        return _spot_focus_response(await spot_control.move_focus_serialized(steps))
    except spot_control.SpotFocusControlError as exc:
        raise _spot_control_error("focus", exc.upstream_status) from exc
    except RuntimeError as exc:
        if str(exc).strip() == _SPOT_FOCUS_CONFIG_ERROR:
            raise HTTPException(status_code=404, detail=_SPOT_FOCUS_CONFIG_ERROR) from exc
        raise _spot_control_error("focus") from exc
    except ValueError as exc:
        raise _spot_control_error("focus") from exc
    except Exception as exc:
        raise HTTPException(status_code=500, detail="Unexpected SPOT focus error.") from exc


@app.post("/api/spot/actuator")
async def spot_actuator(payload: SpotActuatorRequest):
    try:
        return await spot_control.move_actuator_serialized(payload.step)
    except spot_control.SpotActuatorControlError as exc:
        raise _spot_control_error("actuator", exc.upstream_status) from exc
    except RuntimeError as exc:
        if str(exc).strip() == "SPOT_ACTUATOR_URL is not configured":
            raise HTTPException(status_code=404, detail="SPOT_ACTUATOR_URL is not configured") from exc
        raise _spot_control_error("actuator") from exc
    except ValueError as exc:
        raise _spot_control_error("actuator") from exc
    except Exception as exc:
        raise HTTPException(status_code=500, detail="Unexpected SPOT actuator error.") from exc


def _spot_control_error(control: str, upstream_status: int | None = None) -> HTTPException:
    suffix = f" (HTTP {upstream_status})" if type(upstream_status) is int else ""
    return HTTPException(status_code=upstream_status if upstream_status in {401, 403} else 502,
                         detail=f"SPOT {control} upstream response failed{suffix}.")


def _is_spot_payload_rejection_headers(headers: dict[str, str] | None) -> bool:
    if headers is None:
        return False
    for header_name, header_value in headers.items():
        if header_name.lower() != "x-spot-payload-rejection":
            continue
        return str(header_value).strip() == "1"
    return False


def _is_spot_payload_rejection_response(
    path: str,
    status_code: int,
    headers: dict[str, str] | None,
) -> bool:
    if path not in _SPOT_IMAGE_PATHS:
        return False
    if status_code != 502:
        return False
    return _is_spot_payload_rejection_headers(headers)


@app.get(_SPOT_IMAGE_PATH)
@app.get(_SPOT_LIVE_IMAGE_PATH)
async def spot_image(request: Request):
    """Return a profile-shaped JPEG from the one official upstream resource."""
    route_path = request.url.path
    profile = "operator_live" if route_path == _SPOT_LIVE_IMAGE_PATH else "snapshot"
    timing = start_image_timing(request) if profile == "operator_live" else None
    headers: dict[str, str] = {
        "Cache-Control": "no-store, no-cache, must-revalidate, max-age=0",
        "Pragma": "no-cache",
        "Expires": "0",
        _SPOT_IMAGE_PROFILE_HEADER: profile,
    }
    try:
        after = (request.query_params.get("after")
                 if profile == "operator_live" and request.scope.get("query_string") else None)
        if after:
            data, meta = await spot_live_delivery.fetch_live_after(
                after, record_wait=timing.note_refresh_wait if timing else None,
            )
            headers.update(meta.get("delivery_headers", {}))
        elif timing is None:
            data, meta = await spot_control.fetch_image_async(profile=profile)
        else:
            data, meta = await spot_control.fetch_image_async(
                profile=profile, record_wait=timing.note_refresh_wait,
            )
        captured_at = meta.get("captured_at") or 0.0
        if captured_at:
            headers[_SPOT_IMAGE_AT_HEADER] = str(int(float(captured_at) * 1000))
        if meta.get("source"):
            headers[_SPOT_IMAGE_SOURCE_HEADER] = str(meta["source"])
        if meta.get("image_transport"):
            headers[_SPOT_IMAGE_TRANSPORT_HEADER] = str(meta["image_transport"])
        if meta.get("latency_ms") is not None:
            headers[_SPOT_IMAGE_LATENCY_HEADER] = f"{float(meta['latency_ms']):.1f}"
        if meta.get("age_ms") is not None:
            headers[_SPOT_IMAGE_AGE_HEADER] = f"{float(meta['age_ms']):.1f}"
        if meta.get("image_upstream_suppressed") is not None:
            headers["X-Spot-Image-Upstream-Suppressed"] = "1" if meta["image_upstream_suppressed"] else "0"
        if meta.get("image_upstream_dispatch") in ("dispatched", "coalesced", "not_dispatched"):
            headers["X-Spot-Image-Upstream-Dispatch"] = meta["image_upstream_dispatch"]
        if meta.get("image_upstream_suppressed"):
            headers["X-Spot-Image-Suppression-Reason"] = "storage_pressure"
            headers["Retry-After"] = str(meta["retry_after_sec"])
        headers.update(_spot_internal_temperature_headers())
        observability_service.record_spot_image_result(200, path=route_path)
        if timing is not None:
            headers[IMAGE_TIMING_HEADER] = timing.header()
        return Response(content=data, media_type="image/jpeg", headers=headers)
    except spot_control.SpotStoragePressureError as exc:
        headers.update({"X-Spot-Image-Upstream-Suppressed": "1",
                        "X-Spot-Image-Upstream-Dispatch": "not_dispatched",
                        "X-Spot-Image-Suppression-Reason": "storage_pressure",
                        "Retry-After": str(exc.retry_after_sec)})
        observability_service.record_spot_image_result(503, path=route_path)
        raise HTTPException(status_code=503, detail={"code": "storage_pressure",
                            "message": "Image acquisition is waiting for storage recovery."}, headers=headers) from exc
    except spot_control.SpotImageConfigError as exc:
        diagnostics = _spot_public_diagnostics()
        observability_service.record_spot_image_result(404, path=route_path)
        raise HTTPException(
            status_code=404,
            detail={
                "code": "config-missing",
                "message": "SPOT IP is not configured.",
                "diagnostics": diagnostics,
            },
            headers=headers,
        ) from exc
    except spot_control.SpotImageFetchError as exc:
        diagnostics = _spot_public_diagnostics()
        request_elapsed_ms = round(exc.request_elapsed_ms, 1) if exc.request_elapsed_ms is not None else None
        observability_error_type = exc.transport_error_type or exc.code
        if exc.code in _SPOT_PAYLOAD_REJECTION_CODES:
            headers["X-Spot-Payload-Rejection"] = "1"
        observability_service.record_error(
            "spot_image",
            "SPOT image upstream failure",
            detail=str({
                "code": exc.code,
                "upstream_status": exc.upstream_status,
                "transport_error_type": exc.transport_error_type,
                "transport_os_error_code": exc.transport_os_error_code,
                "transport_correlation_id": exc.transport_correlation_id,
                "request_elapsed_ms": request_elapsed_ms,
                "payload_rejection": exc.code in _SPOT_PAYLOAD_REJECTION_CODES,
            }),
            path=route_path,
            status_code=502,
            error_type=observability_error_type,
            level="warning" if exc.code in _SPOT_PAYLOAD_REJECTION_CODES else "error",
        )
        observability_service.record_spot_image_result(502, path=route_path)
        raise HTTPException(
            status_code=502,
            detail={
                "code": exc.code,
                "message": "SPOT image upstream request failed.",
                "upstream_status": exc.upstream_status,
                "transport_error_type": exc.transport_error_type,
                "transport_os_error_code": exc.transport_os_error_code,
                "transport_correlation_id": exc.transport_correlation_id,
                "request_elapsed_ms": request_elapsed_ms,
                "diagnostics": diagnostics,
            },
            headers=headers,
        ) from exc
    except Exception as exc:
        diagnostics = _spot_public_diagnostics()
        observability_service.record_error(
            "spot_image",
            "SPOT image unexpected failure",
            detail=str({
                "code": "unknown",
                "error_type": exc.__class__.__name__,
            }),
            path=route_path,
            status_code=502,
            error_type=exc.__class__.__name__,
        )
        observability_service.record_spot_image_result(502, path=route_path)
        raise HTTPException(
            status_code=502,
            detail={
                "code": "unknown",
                "message": "Unexpected SPOT image bridge error.",
                "diagnostics": diagnostics,
            },
            headers=headers,
        ) from exc


# --- Frontend Status Logging ---
class StatusLogRequest(BaseModel):
    previous: str
    current: str
    reason: Optional[str] = None


_status_log_lock = threading.Lock()


def _get_status_log_path() -> Path:
    """Get the path for status log file."""
    log_dir = _resolve_log_dir()
    return log_dir / "status.log"


@app.post("/api/log/status")
async def log_status_change(payload: StatusLogRequest):
    """Log frontend status badge changes (Running/Warning/Offline)."""
    try:
        log_path = _get_status_log_path()
        timestamp = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
        reason_str = f" reason='{payload.reason}'" if payload.reason else ""
        log_line = (
            f"[{timestamp}] STATUS_CHANGE {payload.previous} -> {payload.current}"
            f" session='{_app_session_id}' pid={os.getpid()} started_at='{_app_started_at_iso}'"
            f"{reason_str}\n"
        )
        
        with _status_log_lock:
            with log_path.open("a", encoding="utf-8") as f:
                f.write(log_line)
        
        return {"ok": True}
    except Exception as e:
        return {"ok": False, "error": str(e)}


def _get_shutdown_evidence_status() -> dict[str, Any]:
    with _shutdown_evidence_lock:
        latest = {
            key: _shutdown_evidence_attempts[value["attempt_id"]].status()
            for key, value in _shutdown_evidence_status.items()
        }
        latest["pending_writers"] = [
            attempt.status() for attempt in _shutdown_evidence_attempts.values()
            if attempt.status()["writer_alive"]
        ]
        states = [attempt.status() for attempt in _shutdown_evidence_attempts.values()]
        latest["all_attempts_verified"] = bool(states) and all(
            state["receipt_verified"] and not state["writer_alive"] for state in states
        )
        latest["failed_attempts"] = [state for state in states if state["error_phase"] is not None]
        return latest


def _all_shutdown_evidence_verified() -> bool:
    # This process can have overlapping control and ASGI cleanup. An attempt's
    # successful receipt cannot certify another owned writer or erase its error.
    with _shutdown_evidence_lock:
        states = [attempt.status() for attempt in _shutdown_evidence_attempts.values()]
        return bool(states) and all(
            state["receipt_verified"] and not state["writer_alive"] for state in states
        )


def _publish_shutdown_evidence_status(entrypoint: str, attempt: ShutdownEvidenceAttempt) -> None:
    with _shutdown_evidence_lock:
        _shutdown_evidence_attempts[attempt.attempt_id] = attempt
        _shutdown_evidence_status[entrypoint] = attempt.status()


async def _begin_shutdown_evidence(entrypoint: str) -> ShutdownEvidenceAttempt:
    # Freeze before awaiting poll/transport or filesystem work, including when
    # control shutdown and ASGI lifespan cleanup overlap.
    image = spot_control.begin_spot_image_capture_shutdown()
    attempt = ShutdownEvidenceAttempt(
        Path(config.APP_DATA_DIR) / "shutdown_evidence",
        entrypoint=entrypoint,
        identity={
            "backend_process_id": os.getpid(),
            "backend_generation_id": _backend_generation_id,
            "backend_session_id": _app_session_id,
            "started_at": _app_started_at_iso,
            "app_version": config.APP_VERSION,
            "runtime_kind": "frozen" if getattr(sys, "frozen", False) else "dev",
            "git_commit": spot_control._SPOT_RUNTIME_GIT_COMMIT,
        },
        image=image,
    )
    _publish_shutdown_evidence_status(entrypoint, attempt)
    # A dedicated owned thread avoids a stalled fsync blocking either cleanup
    # startup or asyncio's default-executor teardown. Daemon != completion;
    # a still-live writer always invalidates successful closeout.
    if not attempt.start_begin():
        _logger.error("Shutdown begin evidence failed entrypoint=%s", entrypoint)
    _publish_shutdown_evidence_status(entrypoint, attempt)
    return attempt


async def _finish_shutdown_evidence(
    entrypoint: str, attempt: ShutdownEvidenceAttempt, *, stages: dict[str, Any], stage_exit_code: int,
) -> bool:
    async def wait_for_writer(phase: str) -> bool:
        deadline = time.monotonic() + _SHUTDOWN_EVIDENCE_WAIT_SEC
        try:
            while attempt.status()["writer_alive"]:
                remaining = deadline - time.monotonic()
                if remaining <= 0:
                    attempt.invalidate(phase, "EvidenceWriteTimeout")
                    return False
                await asyncio.sleep(min(.01, remaining))
        except asyncio.CancelledError:
            # All service cleanup precedes this wait. Cancellation cannot turn
            # unverified evidence into exit 0 or abandon the closeout decision.
            attempt.invalidate(phase, "EvidenceWaitCancelled")
            return False
        return True

    verified = False
    if await wait_for_writer("begin"):
        image = spot_control.get_spot_image_capture_shutdown_status()
        if attempt.start_finish(image=image, stages=stages, stage_exit_code=stage_exit_code):
            if await wait_for_writer("final"):
                verified = bool(attempt.status()["receipt_verified"])
    _publish_shutdown_evidence_status(entrypoint, attempt)
    if not verified:
        state = attempt.status()
        _logger.error(
            "Shutdown final evidence failed entrypoint=%s attempt=%s phase=%s error_type=%s writer_alive=%s",
            entrypoint, attempt.attempt_id, state["error_phase"], state["error_type"], state["writer_alive"],
        )
    return verified


async def _run_control_shutdown(reason: str) -> None:
    shutdown_started_perf = time.perf_counter()
    shutdown_evidence = await _begin_shutdown_evidence("control")
    try:
        _logger.info("Shutdown requested: reason=%s %s", reason, _lifecycle_log_fields())
    except Exception:
        pass

    status: dict[str, Any] = {}

    async def _stop_spot_poll_loop() -> bool:
        return await spot_control.stop_spot_poll_loop()

    await _run_async_control_shutdown_stage(
        stage="spot_poll_loop",
        status_key="spot_poll_loop_stopped",
        stopper=_stop_spot_poll_loop,
        status=status,
    )
    observation_fact_drained = await _wait_for_spot_observation_fact_drain(
        "Control shutdown"
    )
    status["spot_observation_fact_drained"] = observation_fact_drained
    status.update(
        await asyncio.to_thread(
            _stop_services_for_control_shutdown,
            observation_fact_drained=observation_fact_drained,
        )
    )
    # A timeout may settle during closeout. An exception in this attempt must
    # remain a failure even if a previous attempt left a complete snapshot.
    if "spot_poll_loop_error_type" not in status:
        status["spot_poll_loop_stopped"] = _probe_spot_poll_shutdown_drained(
            "Control shutdown final",
            bool(status.get("spot_poll_loop_stopped")),
        )
    spot_producers_settled = _probe_spot_poll_producers_settled(
        "Control shutdown final",
        bool(status.get("spot_poll_loop_stopped")),
    )
    if spot_producers_settled:
        async def _stop_spot_diagnostic_journal() -> bool:
            return await asyncio.to_thread(
                spot_control.stop_spot_diagnostic_request_journal
            )

        await _run_async_control_shutdown_stage(
            stage="spot_diagnostic_journal",
            status_key="spot_diagnostic_journal_stopped",
            stopper=_stop_spot_diagnostic_journal,
            status=status,
        )
    else:
        status["spot_diagnostic_journal_stopped"] = False
        _logger.warning(
            "[Main] Control shutdown left SPOT diagnostic journal open because "
            "a producer is not settled %s",
            _lifecycle_log_fields(),
        )
    status["total_elapsed_ms"] = round(
        (time.perf_counter() - shutdown_started_perf) * 1000.0,
        1,
    )
    exit_code = _control_shutdown_exit_code(status)
    if not await _finish_shutdown_evidence(
        "control", shutdown_evidence, stages=status, stage_exit_code=exit_code,
    ):
        exit_code = 2
    # Share the previous final 0.2-second delay between overlapping receipt
    # writers and the actual log write. A pending peer is not a failed receipt.
    # Do not stop/join QueueListener: a stalled sink must not hang process exit.
    log_deadline = time.monotonic() + 0.2
    try:
        while exit_code == 0:
            evidence_state = _get_shutdown_evidence_status()
            if evidence_state["all_attempts_verified"]:
                break
            remaining = log_deadline - time.monotonic()
            if evidence_state["failed_attempts"] or remaining <= 0:
                exit_code = 2
                break
            await asyncio.sleep(min(0.005, remaining))
    except (Exception, asyncio.CancelledError):
        exit_code = 2
    for revision in (1, 2):
        if not _all_shutdown_evidence_verified():
            exit_code = 2
        logged_code = exit_code
        status["total_elapsed_ms"] = round((time.perf_counter() - shutdown_started_perf) * 1000.0, 1)
        ack = {"done": threading.Event(), "failed": False}
        try:
            if time.monotonic() >= log_deadline:
                exit_code = 2
                break
            _logger.info(
                "[Main] Control shutdown complete success=%s exit_code=%d total_elapsed_ms=%.1f %s",
                logged_code == 0,
                logged_code,
                float(status.get("total_elapsed_ms", 0.0)),
                _lifecycle_log_fields(),
                extra={"_shutdown_log_ack": ack, "shutdown_log_revision": revision},
            )
            while not ack["done"].is_set():
                remaining = log_deadline - time.monotonic()
                if remaining <= 0:
                    break
                await asyncio.sleep(min(0.005, remaining))
            if not ack["done"].is_set() or ack["failed"] or time.monotonic() > log_deadline:
                exit_code = 2
        except (Exception, asyncio.CancelledError):
            exit_code = 2
        # A peer receipt can start/fail while we yield for the log sink. Keep
        # failure sticky and, if time remains, append one corrected decision.
        if not _all_shutdown_evidence_verified():
            exit_code = 2
        if exit_code == logged_code:
            break
    try:
        close_csv_lock_trace()
        close_persistence_timing()
    finally:
        os._exit(exit_code)


def _schedule_control_shutdown(reason: str) -> None:
    if _control_shutdown_tasks:
        return
    task = asyncio.create_task(_run_control_shutdown(reason))
    _control_shutdown_tasks.add(task)
    task.add_done_callback(_control_shutdown_tasks.discard)


@app.post("/api/control/shutdown")
async def shutdown(
    payload: ShutdownRequest,
    request: Request,
    control_token: Annotated[str | None, Header(alias="X-SFL-Control-Token")] = None,
    generation_id: Annotated[str | None, Header(alias="X-SFL-Backend-Generation")] = None,
):
    _require_control_shutdown_access(request, control_token)
    if generation_id is not None and generation_id != _backend_generation_id:
        raise HTTPException(status_code=409, detail="Backend generation changed")

    _schedule_control_shutdown(payload.reason or "api_request")
    return {"ok": True}


@app.get(
    "/api/control/health",
    response_model=ControlHealthResponse,
    responses={403: {"description": "Local control access denied"}},
)
async def control_health(
    request: Request,
    control_token: Annotated[str | None, Header(alias="X-SFL-Control-Token")] = None,
):
    _require_control_health_access(request, control_token)
    return {
        "running": True,
        "backend_process_id": os.getpid(),
        "backend_generation_id": _backend_generation_id,
        "backend_session_id": _app_session_id,
        "started_at": _app_started_at_iso,
        "image_capture_shutdown": spot_control.get_spot_image_capture_shutdown_status(),
        "shutdown_evidence": _get_shutdown_evidence_status(),
    }

# --- Static File Serving (Frontend) ---
@app.get("/assets/{asset_path:path}")
async def serve_frontend_asset(asset_path: str):
    frontend_status = get_frontend_static_status(
        frontend_dist,
        frontend_mode,
        frontend_source,
        frontend_source_origin,
        frontend_resolution_reason,
        frontend_resolution_candidate_specs,
    )
    assets_dir = frontend_dist / "assets"
    if not frontend_status["frontend_assets_exists"]:
        _logger.error(
            "Frontend assets directory unavailable",
            extra={
                **get_frontend_log_context(),
                "asset_path": asset_path,
            },
        )
        return build_frontend_error_response(503, "Frontend assets directory is unavailable.")

    asset_file = resolve_frontend_file(assets_dir, asset_path)
    if asset_file is None or not asset_file.exists() or not asset_file.is_file():
        _logger.warning(
            "Frontend asset not found",
            extra={
                **get_frontend_log_context(),
                "asset_path": asset_path,
            },
        )
        return build_frontend_error_response(404, "Frontend asset was not found.")

    return frontend_file_response(asset_file)


@app.get("/{full_path:path}")
async def serve_spa(full_path: str):
    frontend_status = get_frontend_static_status(
        frontend_dist,
        frontend_mode,
        frontend_source,
        frontend_source_origin,
        frontend_resolution_reason,
        frontend_resolution_candidate_specs,
    )
    requested_file = resolve_frontend_file(frontend_dist, full_path)
    if requested_file is not None and requested_file.exists() and requested_file.is_file():
        return frontend_file_response(requested_file)

    nested_file = resolve_nested_frontend_file(frontend_dist, full_path)
    if nested_file is not None and nested_file.exists() and nested_file.is_file():
        return frontend_file_response(nested_file)

    if is_api_route_request(full_path):
        return JSONResponse(status_code=404, content={"detail": "API route not found"})

    if is_frontend_file_request(full_path):
        error_status = get_frontend_file_request_status(frontend_status, full_path)
        _logger.warning(
            "Frontend file request not found",
            extra={
                **get_frontend_log_context(),
                "request_path": full_path,
                "frontend_missing_assets": frontend_status["frontend_missing_assets"],
            },
        )
        return build_frontend_error_response(error_status, "Requested frontend file was not found.")

    if not frontend_status["frontend_static_ready"]:
        _logger.error(
            "Frontend bundle incomplete for SPA request",
            extra={
                **get_frontend_log_context(),
                "request_path": full_path,
                "frontend_missing_assets": frontend_status["frontend_missing_assets"],
            },
        )
        return build_frontend_error_response(503, "Frontend bundle is incomplete.")

    index_path = frontend_dist / "index.html"
    if frontend_status["frontend_index_exists"]:
        return frontend_file_response(index_path)

    _logger.error(
        "Frontend index unavailable for SPA request",
        extra={
            **get_frontend_log_context(),
            "request_path": full_path,
        },
    )
    return build_frontend_error_response(503, "Frontend index is unavailable.")


if __name__ == "backend.app" or __name__ == "app":
    # Ensure app is defined if imported
    pass

