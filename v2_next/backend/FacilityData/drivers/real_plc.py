import struct
import time
import select
import threading
import logging
from datetime import datetime
from typing import Optional, List, Dict, Any
import socket

print(">>> REAL DRIVER V5 (NON-BLOCKING/SELECT) LOADED <<<")  # VERSION CHECK

import httpx

from .base import BasePLCDriver
from .spot_api import get_cached_spot_temp, get_spot_diagnostics
from backend.Observability.health_timing import finish_plc_health_wait, start_plc_health_wait
from backend.FacilityData.freshness import clock_domain_id, finite_number, plc_required_input_status, plc_source_age_at_sample
from backend.FacilityData.schemas import FactoryData
from backend import config
from ..processor import LogicProcessor
from backend.Observability.service import observability_service
from backend import constants

PROCESS_STATE_ONLINE_RULE_VERSION = "process-state-online-v1"
TEMPERATURE_STATUS_RULE_VERSION = "temperature-status-shadow-v1"
LABEL_VALIDATION_STATE_SHADOW = "shadow"
PROCESS_STATE_ENTER_DWELL_SEC = 0.4
PROCESS_STATE_EXIT_DWELL_SEC = 0.4
RECENT_EXTRUSION_WINDOW_SEC = 300.0
IDLE_CANDIDATE_MIN_SEC = 600.0


class MelsecResponseError(ValueError):
    pass


def _melsec_response_error(addr: str, count: int, raw: bytes, chunk: str, offset: int, reason: str) -> MelsecResponseError:
    return MelsecResponseError(
        f"MELSEC response parse failed addr={addr} count={count} raw={raw!r} "
        f"chunk={chunk!r} offset={offset} reason={reason}"
    )


def _parse_melsec_values(addr: str, count: int, raw: bytes, response: str) -> List[int]:
    if "OK" not in response:
        raise _melsec_response_error(addr, count, raw, "", 0, "missing OK marker")

    hex_data = response.split("OK", 1)[1]
    values: List[int] = []
    for offset in range(0, len(hex_data), 4):
        chunk = hex_data[offset : offset + 4]
        if len(chunk) != 4:
            raise _melsec_response_error(addr, count, raw, chunk, offset, "incomplete hex word")
        try:
            values.append(int(chunk, 16))
        except ValueError as exc:
            raise _melsec_response_error(addr, count, raw, chunk, offset, "invalid hex word") from exc

    if len(values) < count:
        raise _melsec_response_error(addr, count, raw, "", len(hex_data), "short response")

    return values


class RealPLCDriver(BasePLCDriver):
    def __init__(self):
        super().__init__()
        # Extruder (Melsec) Socket
        self.sock_ext: Optional[socket.socket] = None
        self.ext_retry_interval = constants.DRIVER_RETRY_INTERVAL
        self.ext_retry_max = constants.DRIVER_RETRY_MAX
        self.ext_next_retry = 0.0
        self.ext_timeout = constants.DRIVER_TIMEOUT
        self.ext_merge_blocks = True
        self.ext_merge_failures = 0
        self.ext_merge_fail_threshold = constants.DRIVER_MERGE_FAIL_THRESHOLD
        self.ext_merge_retry_successes = constants.DRIVER_MERGE_RETRY_SUCCESSES
        self.ext_merge_retry_current = self.ext_merge_retry_successes
        self.ext_merge_retry_growth = constants.DRIVER_MERGE_RETRY_GROWTH
        self.ext_merge_retry_pending = False
        self.ext_split_success_count = 0
        self.ext_skip_counter = 0
        self.ext_connect_attempts = 0
        self.ext_connect_failures = 0
        self.ext_read_failures = 0
        self.ext_invalid_responses = 0
        self.ext_skipped_reads = 0
        self.ext_backoff_count = 0
        self.ext_last_error: Optional[str] = None
        self.ext_last_error_time: Optional[float] = None
        self.ext_last_success_time: Optional[float] = None
        self.ext_last_recovery_sec: Optional[float] = None
        self.ext_recovery_count = 0
        self.ext_total_downtime_sec = 0.0
        self.ext_last_disconnect_time: Optional[float] = None
        self.ext_last_recovery_at: Optional[float] = None
        self.ext_error_started: Optional[float] = None
        self.ext_in_error = False

        # LS (Temp) Socket
        self.sock_ls: Optional[socket.socket] = None
        self.ls_retry_interval = constants.DRIVER_RETRY_INTERVAL
        self.ls_retry_max = constants.DRIVER_RETRY_MAX
        self.ls_next_retry = 0.0
        self.ls_timeout = constants.DRIVER_TIMEOUT
        self.ls_connect_attempts = 0
        self.ls_connect_failures = 0
        self.ls_read_failures = 0
        self.ls_invalid_responses = 0
        self.ls_backoff_count = 0
        self.ls_last_error: Optional[str] = None
        self.ls_last_error_time: Optional[float] = None
        self.ls_last_success_time: Optional[float] = None
        self.ls_last_recovery_sec: Optional[float] = None
        self.ls_recovery_count = 0
        self.ls_total_downtime_sec = 0.0
        self.ls_last_disconnect_time: Optional[float] = None
        self.ls_last_recovery_at: Optional[float] = None
        self.ls_error_started: Optional[float] = None
        self.ls_in_error = False

        self.spot_timeout = config.SPOT_TIMEOUT
        self.last_spot: Optional[float] = 0.0
        self.spot_read_failures = 0
        self.spot_last_error_time: Optional[float] = None
        self.spot_last_success_time: Optional[float] = None
        self.logic = LogicProcessor()
        self._snapshot_lock = threading.Lock()
        self._worker_stop = threading.Event()
        self._worker_threads: list[threading.Thread] = []
        # Control callers only. Workers never acquire this lock, including I/O
        # reconnect and snapshot publication, so bounded join cannot block them.
        self._lifecycle_lock = threading.RLock()
        self._close_incomplete = False
        self._ext_snapshot: Dict[str, float] = {}
        self._ext_snapshot_at: Optional[float] = None
        self._ext_snapshot_monotonic: Optional[float] = None
        self._ext_snapshot_clock_domain: Optional[str] = None
        self._ext_snapshot_error: Optional[str] = None
        self._ls_snapshot: Dict[str, float] = {}
        self._ls_snapshot_at: Optional[float] = None
        self._ls_snapshot_error: Optional[str] = None
        self._spot_snapshot: Optional[float] = None
        self._spot_snapshot_at: Optional[float] = None
        self._spot_snapshot_error: Optional[str] = None
        self._spot_snapshot_metadata: Dict[str, Any] = {}
        self._process_state_online = "unknown"
        self._process_last_extruding_at: Optional[float] = None
        self._process_low_speed_since: Optional[float] = None
        self._process_high_speed_since: Optional[float] = None
        self._connected_state = False
        self._connected_failure_count = 0
        self._connected_recovery_count = 0

    def _backoff_ext(self):
        self.ext_next_retry = time.time() + self.ext_retry_interval
        self.ext_retry_interval = min(self.ext_retry_interval * 2, self.ext_retry_max)
        self.ext_backoff_count += 1

    def _backoff_ls(self):
        self.ls_next_retry = time.time() + self.ls_retry_interval
        self.ls_retry_interval = min(self.ls_retry_interval * 2, self.ls_retry_max)
        self.ls_backoff_count += 1

    def _mark_ext_error(self, message: str, count_read_failure: bool = True) -> None:
        now = time.time()
        if not self.ext_in_error:
            self.ext_error_started = now
            self.ext_last_disconnect_time = now
        self.ext_in_error = True
        self.ext_last_error = message
        self.ext_last_error_time = now
        if count_read_failure:
            self.ext_read_failures += 1
        try:
            observability_service.record_error(
                "extruder",
                message,
                detail=f"{config.EXTRUDER_IP}:{config.EXTRUDER_PORT}",
            )
        except Exception:
            pass

    def _mark_ext_success(self) -> None:
        now = time.time()
        self.ext_last_success_time = now
        if self.ext_in_error and self.ext_error_started is not None:
            recovery_sec = now - self.ext_error_started
            self.ext_last_recovery_sec = recovery_sec
            self.ext_last_recovery_at = now
            self.ext_recovery_count += 1
            self.ext_total_downtime_sec += recovery_sec
        self.ext_in_error = False
        self.ext_error_started = None

    def _mark_ls_error(self, message: str, count_read_failure: bool = True) -> None:
        now = time.time()
        if not self.ls_in_error:
            self.ls_error_started = now
            self.ls_last_disconnect_time = now
        self.ls_in_error = True
        self.ls_last_error = message
        self.ls_last_error_time = now
        if count_read_failure:
            self.ls_read_failures += 1
        try:
            observability_service.record_error(
                "ls_plc",
                message,
                detail=f"{config.LS_IP}:{config.LS_PORT}",
            )
        except Exception:
            pass

    def _mark_ls_success(self) -> None:
        now = time.time()
        self.ls_last_success_time = now
        if self.ls_in_error and self.ls_error_started is not None:
            recovery_sec = now - self.ls_error_started
            self.ls_last_recovery_sec = recovery_sec
            self.ls_last_recovery_at = now
            self.ls_recovery_count += 1
            self.ls_total_downtime_sec += recovery_sec
        self.ls_in_error = False
        self.ls_error_started = None

    def _mark_spot_error(self, message: str | None = None) -> None:
        self.spot_read_failures += 1
        now = time.time()
        self.spot_last_error_time = now
        try:
            observability_service.record_error(
                "spot",
                message or "SPOT read error",
                detail=config.SPOT_URL,
            )
        except Exception:
            pass

    def _mark_spot_success(self) -> None:
        self.spot_last_success_time = time.time()

    def connect(self) -> bool:
        """Connect to both PLCs."""
        with self._lifecycle_lock:
            self._check_worker_restart()
            if self._worker_threads:
                return self.connected
            ok_ext = self._connect_extruder()
            ok_ls = self._connect_ls()
            self.connected = ok_ext or ok_ls
            self._connected_state = self.connected
            self._connected_failure_count = 0
            self._connected_recovery_count = 0
            self._start_workers()
            # False still means offline PLCs, not lifecycle rejection. Workers
            # continue the existing retry policy; lifecycle rejection raises.
            return self.connected

    def apply_connection_config(self) -> None:
        with self._lifecycle_lock:
            self._check_worker_restart()
            self._apply_connection_config()

    def _apply_connection_config(self) -> None:
        # Force reconnect on next read with updated config values.
        if self.sock_ext:
            try:
                self.sock_ext.close()
            except Exception:
                pass
            self.sock_ext = None
        if self.sock_ls:
            try:
                self.sock_ls.close()
            except Exception:
                pass
            self.sock_ls = None
        self.connected = False
        self._connected_state = False
        self._connected_failure_count = 0
        self._connected_recovery_count = 0

    def _connect_extruder(self) -> bool:
        now = time.time()
        if now < self.ext_next_retry:
            return False
        try:
            self.ext_connect_attempts += 1
            if self.sock_ext:
                try:
                    self.sock_ext.close()
                except Exception:
                    pass
            self.sock_ext = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
            self.sock_ext.setsockopt(socket.IPPROTO_TCP, socket.TCP_NODELAY, 1)

            # Non-Blocking Connect (Force Timeout)
            self.sock_ext.setblocking(False)
            err = self.sock_ext.connect_ex((config.EXTRUDER_IP, config.EXTRUDER_PORT))

            if err != 0:
                # Wait for writeability (connection success)
                _, writable, _ = select.select([], [self.sock_ext], [], self.ext_timeout)
                if not writable:
                    raise socket.timeout("Connect timeout (Non-Blocking)")

                # Check for socket errors
                err = self.sock_ext.getsockopt(socket.SOL_SOCKET, socket.SO_ERROR)
                if err != 0:
                    raise OSError(err, "Connect failed")

            # CRITICAL: Keep Non-Blocking Mode permanently!
            # self.sock_ext.setblocking(True)  <-- REMOVED
            # self.sock_ext.settimeout(...)    <-- REMOVED

            self.ext_retry_interval = 1.0
            self.ext_next_retry = 0.0
            # print(f"[RealDriver] Connected to Extruder ({config.EXTRUDER_IP})")
            return True
        except Exception as e:
            self.sock_ext = None
            self.ext_connect_failures += 1
            self._mark_ext_error(str(e), count_read_failure=False)
            self._backoff_ext()
            print(f"[RealDriver] Extruder Connection Failed: {e}")
            return False

    def _connect_ls(self) -> bool:
        now = time.time()
        if now < self.ls_next_retry:
            return False
        try:
            self.ls_connect_attempts += 1
            if self.sock_ls:
                try:
                    self.sock_ls.close()
                except Exception:
                    pass
            self.sock_ls = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
            self.sock_ls.settimeout(self.ls_timeout)
            self.sock_ls.connect((config.LS_IP, config.LS_PORT))
            self.ls_retry_interval = 1.0
            self.ls_next_retry = 0.0
            print(f"[RealDriver] Connected to LS PLC ({config.LS_IP})")
            return True
        except Exception as e:
            self.sock_ls = None
            self.ls_connect_failures += 1
            self._mark_ls_error(str(e), count_read_failure=False)
            self._backoff_ls()
            print(f"[RealDriver] LS PLC Connection Failed: {e}")
            return False

    def close(self) -> bool:
        with self._lifecycle_lock:
            self._worker_stop.set()
            self._close_incomplete = True
            for thread in self._worker_threads:
                # A failed start may leave a constructed but unstarted thread.
                if thread.ident is not None and thread is not threading.current_thread():
                    thread.join(timeout=1.0)
            self._worker_threads = [thread for thread in self._worker_threads if thread.is_alive()]
            self.connected = False
            self._connected_state = False
            self._connected_failure_count = 0
            self._connected_recovery_count = 0
            if self._worker_threads:
                # An in-flight read may still publish a socket after join times
                # out. Keep that generation's resources until its workers exit;
                # racing socket cleanup here could falsely report full closure.
                logging.getLogger('SmartFactoryLoggerV2').warning(
                    'RealPLC close incomplete: live_workers=%s',
                    [thread.name for thread in self._worker_threads])
                return False
            close_failed = False
            for attr in ('sock_ext', 'sock_ls'):
                sock = getattr(self, attr)
                if sock is not None:
                    try:
                        sock.close()
                    except Exception:
                        close_failed = True
                        logging.getLogger('SmartFactoryLoggerV2').warning(
                            'RealPLC resource close failed: %s', attr, exc_info=True)
                    else:
                        setattr(self, attr, None)
            self._close_incomplete = close_failed
            return not close_failed

    def _safe_float(self, value: Any) -> Optional[float]:
        if isinstance(value, bool) or value is None:
            return None
        if isinstance(value, (int, float)):
            return float(value)
        return None

    def _ext_snapshot_grace_sec(self) -> float:
        return max(self._connector_poll_interval_sec() * 3.0, self.ext_timeout * 2.0, 1.0)

    @staticmethod
    def _ext_required_input_status(payload: Dict[str, float]) -> Dict[str, str]:
        """Proof for this payload only; never fill missing inputs from an older cycle.

        Count, Speed and Press are required by phase/metadata decisions. Zero is
        valid. Count must also be a nonnegative integer; physical thresholds are
        deliberately not part of this acquisition contract.
        """
        return plc_required_input_status(count=payload.get("Count"), speed=payload.get("Speed"),
                                         press=payload.get("Press"))

    @classmethod
    def _ext_required_input_error(cls, payload: Dict[str, float]) -> Optional[str]:
        failed = [f"{key}:{value}" for key, value in cls._ext_required_input_status(payload).items()
                  if value != "valid"]
        return "required_input_incomplete:" + ",".join(failed) if failed else None

    def _is_ext_snapshot_usable(
        self,
        ext_snapshot_at: Optional[float],
        ext_snapshot_error: Optional[str],
        now_epoch: float,
        *,
        source_completed_monotonic: Optional[float] = None,
        sample_monotonic: Optional[float] = None,
        source_clock_domain: Optional[str] = None,
    ) -> bool:
        if ext_snapshot_error:
            return False
        if finite_number(ext_snapshot_at) is None or finite_number(now_epoch) is None:
            return False
        age, status = plc_source_age_at_sample(source_completed_monotonic, sample_monotonic, source_clock_domain)
        return status == "ok" and age is not None and age <= self._ext_snapshot_grace_sec() * 1000.0

    def _derive_extruder_process_state_online(
        self,
        ext_data: Dict[str, float],
        ext_snapshot_at: Optional[float],
        ext_snapshot_error: Optional[str],
        now_epoch: float,
        *,
        source_completed_monotonic: Optional[float] = None,
        sample_monotonic: Optional[float] = None,
        source_clock_domain: Optional[str] = None,
    ) -> str:
        if (self._ext_required_input_error(ext_data) or
                not self._is_ext_snapshot_usable(ext_snapshot_at, ext_snapshot_error, now_epoch,
                                                source_completed_monotonic=source_completed_monotonic,
                                                sample_monotonic=sample_monotonic, source_clock_domain=source_clock_domain)):
            self._process_state_online = "unknown"
            self._process_low_speed_since = None
            self._process_high_speed_since = None
            return self._process_state_online

        speed = self._safe_float(ext_data.get("Speed"))
        if speed is None:
            self._process_state_online = "unknown"
            return self._process_state_online

        if speed > constants.CYCLE_SPEED_THRESHOLD:
            if self._process_high_speed_since is None:
                self._process_high_speed_since = now_epoch
            self._process_low_speed_since = None
            if (
                self._process_state_online == "extruding"
                or now_epoch - self._process_high_speed_since >= PROCESS_STATE_ENTER_DWELL_SEC
            ):
                self._process_last_extruding_at = now_epoch
                self._process_state_online = "extruding"
            else:
                self._process_state_online = "unknown"
            return self._process_state_online

        self._process_high_speed_since = None
        if self._process_low_speed_since is None:
            self._process_low_speed_since = now_epoch

        low_speed_duration = now_epoch - self._process_low_speed_since
        recent_extrusion = (
            self._process_last_extruding_at is not None
            and now_epoch - self._process_last_extruding_at <= RECENT_EXTRUSION_WINDOW_SEC
        )
        if recent_extrusion:
            if self._process_state_online == "extruding" and low_speed_duration < PROCESS_STATE_EXIT_DWELL_SEC:
                return "extruding"
            if low_speed_duration >= PROCESS_STATE_EXIT_DWELL_SEC:
                self._process_state_online = "stopped"
            else:
                self._process_state_online = "unknown"
            return self._process_state_online

        press = self._safe_float(ext_data.get("Press"))
        if (
            press is not None
            and press <= constants.PRESS_IDLE_MAX
            and low_speed_duration >= IDLE_CANDIDATE_MIN_SEC
        ):
            self._process_state_online = "idle_candidate"
        else:
            self._process_state_online = "unknown"
        return self._process_state_online

    def _spot_metadata_to_factory_fields(self, metadata: Dict[str, Any]) -> Dict[str, Any]:
        passthrough_keys = (
            "spot_target_state_observed_shadow",
            "spot_target_state_observed_source",
            "temperature_status_shadow",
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
            "spot_raw_payload_hash",
            "spot_http_status_code",
            "spot_device_status_code",
            "spot_error_code",
            "spot_poll_duration_ms",
            "spot_poll_duration_status",
            "spot_response_content_length",
            "spot_last_poll_started_at",
            "spot_last_poll_completed_at",
            "spot_last_poll_completed_monotonic",
            "spot_last_valid_value_at",
            "spot_last_valid_value_monotonic",
            "spot_clock_domain_id",
            "spot_cache_expiry_threshold_sec",
            "spot_snapshot_age_ms",
            "spot_value_age_ms",
            "diagnostics_snapshot_id",
            "diagnostics_source_poll_seq",
            "diagnostics_captured_at",
            "diagnostics_capture_status",
            "diagnostics_collection_mode",
            "diagnostics_source",
            "diagnostics_binding_status",
            "diagnostics_age_ms",
            "diagnostics_max_age_ms",
            "diagnostics_missing_fields",
            "diagnostics_field_status",
            "spot_diagnostic_evidence_codes",
            "alarmstatus",
            "signalpc",
            "low_signal_alarm_enabled",
            "low_signal_threshold_pc",
            "low_signal_comparator",
            "low_signal_comparator_verified",
            "peak_picker_enabled",
            "peak_picker_off_mode",
        )
        fields = {key: metadata.get(key) for key in passthrough_keys}
        if fields.get("spot_last_poll_completed_monotonic") is None:
            fields["spot_last_poll_completed_monotonic"] = metadata.get("_spot_last_poll_completed_monotonic")
        raw_value_text = metadata.get("spot_raw_value_text")
        fields["spot_temperature_raw"] = raw_value_text if raw_value_text is not None else None
        fields["spot_temperature_raw_truncated"] = False
        if raw_value_text is not None:
            fields["spot_raw_payload_encoding"] = "utf-8-replace"
        elif metadata.get("spot_raw_payload_hash"):
            fields["spot_raw_payload_encoding"] = "raw-bytes"
        else:
            fields["spot_raw_payload_encoding"] = None
        poll_status = fields.get("spot_poll_status")
        if poll_status not in {"timeout", "connection_error", "config_missing", "not_attempted"}:
            fields["spot_last_response_at"] = metadata.get("spot_last_poll_completed_at")
        else:
            fields["spot_last_response_at"] = None
        fields["label_validation_state"] = LABEL_VALIDATION_STATE_SHADOW
        fields["temperature_status_rule_version"] = TEMPERATURE_STATUS_RULE_VERSION
        return fields

    def read_data(self) -> FactoryData:
        (
            ext_data,
            ls_data,
            spot_val,
            ext_snapshot_at,
            ls_snapshot_at,
            spot_snapshot_at,
            ext_snapshot_error,
            ls_snapshot_error,
            spot_snapshot_error,
            spot_snapshot_metadata,
            ext_completed_monotonic,
            ext_clock_domain,
            sample_monotonic,
        ) = self._read_cached_snapshot_with_metadata()

        now_epoch = time.time()
        self.connected = self._update_connected_state(now_epoch)
        extruder_process_state_online = self._derive_extruder_process_state_online(
            ext_data,
            ext_snapshot_at,
            ext_snapshot_error,
            now_epoch,
            source_completed_monotonic=ext_completed_monotonic,
            sample_monotonic=sample_monotonic,
            source_clock_domain=ext_clock_domain,
        )
        spot_factory_fields = self._spot_metadata_to_factory_fields(spot_snapshot_metadata)
        plc_source_error = bool(ext_snapshot_error or self._ext_required_input_error(ext_data))
        plc_source_usable = not plc_source_error and self._is_ext_snapshot_usable(
            ext_snapshot_at, ext_snapshot_error, now_epoch,
            source_completed_monotonic=ext_completed_monotonic,
            sample_monotonic=sample_monotonic,
            source_clock_domain=ext_clock_domain,
        )
        plc_source_age_ms, _ = plc_source_age_at_sample(ext_completed_monotonic, sample_monotonic, ext_clock_domain)

        now = datetime.now()

        # Partial raw values must not advance derived IDs or their persisted state.
        die_id, billet_cycle_id = "", ""
        if plc_source_usable:
            die_id, billet_cycle_id = self.logic.update(
                ext_data.get("Count"),
                ext_data.get("Press"),
                ext_data.get("Speed"),
                now,
            )

        return FactoryData(
            Time=now.isoformat(),
            Status="Running" if self.connected else "Offline",

            # From Extruder
            Speed=ext_data.get("Speed"),
            Press=ext_data.get("Press"),
            Count=ext_data.get("Count"),
            EndPos=ext_data.get("EndPos"),
            MainRamPosition_D0010=ext_data.get("MainRamPosition_D0010"),
            ContainerPosition_D0012=ext_data.get("ContainerPosition_D0012"),
            Billet_Length=ext_data.get("Billet"),
            Die_ID=die_id,
            Billet_Cycle_ID=billet_cycle_id,
            Die_ID_derived=True,
            Billet_Cycle_ID_derived=True,
            derivation_version="cycle-heuristic-v1",
            cycle_confidence=0.5 if billet_cycle_id else None,
            cycle_state="active" if billet_cycle_id else "idle",
            Temp_F=ext_data.get("Temp_F"),
            Temp_B=ext_data.get("Temp_B"),

            # From LS
            Mold1=ls_data.get("Mold1"),
            Mold2=ls_data.get("Mold2"),
            Mold3=ls_data.get("Mold3"),
            Mold4=ls_data.get("Mold4"),
            Mold5=ls_data.get("Mold5"),
            Mold6=ls_data.get("Mold6"),
            Billet_Temp=ls_data.get("Billet_Temp"),
            At_Temp=ls_data.get("At_Temp"),
            At_Pre=ls_data.get("At_Pre"),

            # From SPOT
            Spot=spot_val,
            extruder_process_state_online=extruder_process_state_online,
            process_state_online_rule_version=PROCESS_STATE_ONLINE_RULE_VERSION,
            **spot_factory_fields,

            # Source snapshot metadata
            captured_at_extruder=ext_snapshot_at,
            captured_at_ls=ls_snapshot_at,
            captured_at_spot=spot_snapshot_at,
            extruder_snapshot_error=ext_snapshot_error,
            plc_source_age_ms=plc_source_age_ms,
            plc_source_freshness_threshold_ms=self._ext_snapshot_grace_sec() * 1000.0,
            plc_source_error=plc_source_error,
            plc_source_usable=plc_source_usable,
            plc_source_completed_monotonic=ext_completed_monotonic,
            plc_sample_monotonic=sample_monotonic,
            plc_clock_domain_id=ext_clock_domain,
            ls_snapshot_error=ls_snapshot_error,
            spot_snapshot_error=spot_snapshot_error,
        )

    def _check_worker_restart(self) -> None:
        # Caller holds _lifecycle_lock. Check before any reconnect or Event clear.
        self._worker_threads = [thread for thread in self._worker_threads if thread.is_alive()]
        if self._close_incomplete or (self._worker_stop.is_set() and self._worker_threads):
            raise RuntimeError('Previous RealPLC workers/resources have not stopped')

    def _start_workers(self) -> None:
        with self._lifecycle_lock:
            self._check_worker_restart()
            if self._worker_threads:
                return
            self._worker_stop.clear()
            try:
                for target, name in (
                    (self._ext_worker_loop, 'RealPLC-Extruder'),
                    (self._ls_worker_loop, 'RealPLC-LS'),
                    (self._spot_worker_loop, 'RealPLC-SPOT'),
                ):
                    thread = threading.Thread(target=target, name=name, daemon=True)
                    self._worker_threads.append(thread)
                    thread.start()
            except BaseException:
                self._worker_stop.set()
                self._close_incomplete = True
                self.connected = False
                raise

    def _connector_poll_interval_sec(self) -> float:
        return max(0.25, float(config.INTERVAL_SEC))

    def _spot_poll_interval_sec(self) -> float:
        return max(0.5, float(config.SPOT_REFRESH_INTERVAL or 1.0))

    def _sleep_until_next_cycle(self, started_monotonic: float, interval_sec: float) -> None:
        elapsed_sec = time.monotonic() - started_monotonic
        sleep_sec = max(0.0, interval_sec - elapsed_sec)
        if sleep_sec > 0:
            self._worker_stop.wait(sleep_sec)

    def _update_ext_snapshot(self, payload: Dict[str, float], captured_at: float) -> None:
        completed = time.monotonic()
        completed = finite_number(completed) if isinstance(completed, (int, float)) else None
        with self._snapshot_lock:
            self._ext_snapshot = dict(payload)
            self._ext_snapshot_at = captured_at
            self._ext_snapshot_monotonic = completed
            self._ext_snapshot_clock_domain = clock_domain_id()
            # Snapshot error is the phase-input failure; optional transport errors
            # remain observable through ext_in_error/last_error/read_failures.
            self._ext_snapshot_error = self._ext_required_input_error(payload)

    def _update_ls_snapshot(self, payload: Dict[str, float], captured_at: float) -> None:
        with self._snapshot_lock:
            self._ls_snapshot = dict(payload)
            self._ls_snapshot_at = captured_at
            self._ls_snapshot_error = None

    def _update_spot_snapshot(
        self,
        value: Optional[float],
        captured_at: float,
        metadata: Optional[Dict[str, Any]] = None,
    ) -> None:
        with self._snapshot_lock:
            self._spot_snapshot = value
            self._spot_snapshot_at = captured_at
            self._spot_snapshot_error = None
            self._spot_snapshot_metadata = dict(metadata or {})

    def _record_ext_snapshot_error(self, message: str) -> None:
        with self._snapshot_lock:
            self._ext_snapshot_error = message

    def _record_ls_snapshot_error(self, message: str) -> None:
        with self._snapshot_lock:
            self._ls_snapshot_error = message

    def _record_spot_snapshot_error(self, message: str) -> None:
        with self._snapshot_lock:
            self._spot_snapshot_error = message

    def _read_cached_snapshot(self) -> tuple[Dict[str, float], Dict[str, float], Optional[float]]:
        ext_data, ls_data, spot_val, *_ = self._read_cached_snapshot_with_metadata()
        return ext_data, ls_data, spot_val

    def _read_cached_snapshot_with_metadata(
        self,
    ) -> tuple[
        Dict[str, float],
        Dict[str, float],
        Optional[float],
        Optional[float],
        Optional[float],
        Optional[float],
        Optional[str],
        Optional[str],
        Optional[str],
        Dict[str, Any],
        Optional[float],
        Optional[str],
        Optional[float],
    ]:
        with self._snapshot_lock:
            ext_data = dict(self._ext_snapshot)
            ls_data = dict(self._ls_snapshot)
            spot_val = self._spot_snapshot
            ext_snapshot_at = self._ext_snapshot_at
            ls_snapshot_at = self._ls_snapshot_at
            spot_snapshot_at = self._spot_snapshot_at
            ext_snapshot_error = self._ext_snapshot_error
            ls_snapshot_error = self._ls_snapshot_error
            spot_snapshot_error = self._spot_snapshot_error
            spot_snapshot_metadata = dict(self._spot_snapshot_metadata)
            ext_completed_monotonic = self._ext_snapshot_monotonic
            ext_clock_domain = self._ext_snapshot_clock_domain
            # The integrated sample is adopted here, under the snapshot lock.
            # This endpoint travels unchanged through service and the CSV queue.
            adopted = time.monotonic()
            sample_monotonic = finite_number(adopted) if isinstance(adopted, (int, float)) else None
        if spot_val is not None:
            self.last_spot = spot_val
        return (
            ext_data,
            ls_data,
            spot_val,
            ext_snapshot_at,
            ls_snapshot_at,
            spot_snapshot_at,
            ext_snapshot_error,
            ls_snapshot_error,
            spot_snapshot_error,
            spot_snapshot_metadata,
            ext_completed_monotonic,
            ext_clock_domain,
            sample_monotonic,
        )

    def _connected_grace_sec(self) -> float:
        poll_interval_sec = self._connector_poll_interval_sec()
        timeout_sec = max(self.ext_timeout, self.ls_timeout, 1.0)
        return max(poll_interval_sec * 3.0, timeout_sec * 2.0)

    def _has_recent_snapshot(self, snapshot_at: Optional[float], now: float, grace_sec: float) -> bool:
        if snapshot_at is None:
            return False
        return max(0.0, now - snapshot_at) <= grace_sec

    def _compute_connected(self, now: float) -> bool:
        if self.sock_ext is not None or self.sock_ls is not None:
            return True
        with self._snapshot_lock:
            ext_snapshot_at = self._ext_snapshot_at
            ls_snapshot_at = self._ls_snapshot_at
        grace_sec = self._connected_grace_sec()
        return self._has_recent_snapshot(ext_snapshot_at, now, grace_sec) or self._has_recent_snapshot(ls_snapshot_at, now, grace_sec)

    def _update_connected_state(self, now: float) -> bool:
        candidate_connected = self._compute_connected(now)
        if candidate_connected:
            self._connected_failure_count = 0
            if self._connected_state:
                self._connected_recovery_count = 0
                return True
            self._connected_recovery_count += 1
            if self._connected_recovery_count >= 2:
                self._connected_state = True
                self._connected_recovery_count = 0
            return self._connected_state

        self._connected_recovery_count = 0
        if not self._connected_state:
            self._connected_failure_count = 0
            return False
        self._connected_failure_count += 1
        if self._connected_failure_count >= 2:
            self._connected_state = False
            self._connected_failure_count = 0
        return self._connected_state

    def _ext_worker_loop(self) -> None:
        while not self._worker_stop.is_set():
            started_monotonic = time.monotonic()
            io_deadline_epoch = time.time() + max(self.ext_timeout, 1.0)
            skipped = self.ext_skip_counter > 0
            try:
                payload = self._read_extruder(io_deadline_epoch)
                if payload:
                    self._update_ext_snapshot(payload, time.time())
                elif not skipped:
                    self._record_ext_snapshot_error(self.ext_last_error or "required_input_not_collected")
            except Exception as exc:
                self._record_ext_snapshot_error(str(exc))
            self._sleep_until_next_cycle(started_monotonic, self._connector_poll_interval_sec())

    def _ls_worker_loop(self) -> None:
        while not self._worker_stop.is_set():
            started_monotonic = time.monotonic()
            io_deadline_epoch = time.time() + max(self.ls_timeout, 1.0)
            try:
                payload = self._read_ls(io_deadline_epoch)
                if payload:
                    self._update_ls_snapshot(payload, time.time())
                elif self.ls_last_error:
                    self._record_ls_snapshot_error(self.ls_last_error)
            except Exception as exc:
                self._record_ls_snapshot_error(str(exc))
            self._sleep_until_next_cycle(started_monotonic, self._connector_poll_interval_sec())

    def _spot_worker_loop(self) -> None:
        while not self._worker_stop.is_set():
            started_monotonic = time.monotonic()
            try:
                spot_val = self._read_spot()
                if spot_val <= 0.0 and self.spot_last_error_time is not None:
                    self._record_spot_snapshot_error("spot_read_failed")
            except Exception as exc:
                self._record_spot_snapshot_error(str(exc))
            self._sleep_until_next_cycle(started_monotonic, self._spot_poll_interval_sec())

    def _read_spot(self) -> float:
        get_cached_spot_temp()
        try:
            metadata = get_spot_diagnostics()
        except Exception as exc:
            metadata = {"spot_error_code": f"spot-diagnostics-error:{exc}"}
        captured_at = time.time()
        effective_value = self._safe_float(metadata.get("spot_temperature_effective_c"))
        if effective_value is not None:
            self.last_spot = effective_value
            if (
                metadata.get("spot_poll_status") == "success"
                and metadata.get("temperature_value_origin") == "current_observation"
            ):
                self._mark_spot_success()
            self._update_spot_snapshot(effective_value, captured_at, metadata)
            return effective_value
        self._update_spot_snapshot(None, captured_at, metadata)
        return 0.0

    def _remaining_timeout(self, deadline: float, base_timeout: float, context: str) -> float:
        remaining = deadline - time.time()
        if remaining <= 0 or base_timeout <= 0:
            raise socket.timeout(f"{context} timeout")
        return min(base_timeout, remaining)

    def _read_extruder(self, deadline: float) -> Dict[str, float]:
        if time.time() >= deadline:
            self._mark_ext_error("Extruder cycle timeout", count_read_failure=False)
            return {}
        if self.ext_skip_counter > 0:
            self.ext_skip_counter -= 1
            self.ext_skipped_reads += 1
            return {}
        if not self.sock_ext:
            if not self._connect_extruder():
                return {}

        data: Dict[str, float] = {}
        read_failures_before = self.ext_read_failures
        try:
            if self.ext_merge_blocks:
                merged = self._read_extruder_merged(deadline)
                if merged is not None:
                    data.update(merged)
                if merged is not None and not self._ext_required_input_error(merged):
                    self.ext_merge_failures = 0
                    self.ext_merge_retry_pending = False
                    self.ext_merge_retry_current = self.ext_merge_retry_successes
                    self.ext_split_success_count = 0
                    if self.ext_read_failures == read_failures_before:
                        self._mark_ext_success()
                    return data
                self.ext_merge_failures += 1
                if self.ext_merge_failures >= self.ext_merge_fail_threshold:
                    self.ext_merge_blocks = False
                    if self.ext_merge_retry_pending:
                        self.ext_merge_retry_current *= self.ext_merge_retry_growth
                    self.ext_merge_retry_pending = False
                    self.ext_merge_failures = 0
                    self.ext_split_success_count = 0
                    print(
                        f"[RealDriver] Block merge disabled after {self.ext_merge_fail_threshold} failures. "
                        f"Retry after {self.ext_merge_retry_current} successful split cycles."
                    )

            if not self.sock_ext:
                return data

            # A fallback split read is a new attempt. Do not mix a partial merged
            # response with fields from this attempt.
            data = {}

            b1 = self._melsec_read("D0020", 20, deadline)
            if len(b1) > 14:
                data["Press"] = b1[3] / 10.0
                data["Temp_F"] = b1[11]
                data["Temp_B"] = b1[12]

            b_spd = self._melsec_read("B1502", 1, deadline)
            if b_spd:
                data["Speed"] = b_spd[0] / 10.0

            b3 = self._melsec_read("D1500", 20, deadline)
            if len(b3) > 10:
                data["Count"] = b3[10]

            b2 = self._melsec_read("D0420", 10, deadline)
            if len(b2) > 1:
                data["EndPos"] = b2[1] / 10.0

            b4 = self._melsec_read("D1900", 20, deadline)
            if len(b4) > 11:
                data["Billet"] = b4[11]

            data.update(self._read_extruder_positions(deadline))

            split_ok = (not self._ext_required_input_error(data)
                        and self.ext_read_failures == read_failures_before)
            if split_ok:
                self._mark_ext_success()

            if not self.ext_merge_blocks:
                if split_ok:
                    self.ext_split_success_count += 1
                    if self.ext_split_success_count >= self.ext_merge_retry_current:
                        self.ext_merge_blocks = True
                        self.ext_merge_retry_pending = True
                        self.ext_split_success_count = 0
                        self.ext_merge_failures = 0
                        print(
                            f"[RealDriver] Block merge retry enabled after {self.ext_merge_retry_current} successful split cycles."
                        )
                else:
                    self.ext_split_success_count = 0


        except Exception as e:
            print(f"[RealDriver] Extruder Read Error: {e}")
            self._mark_ext_error(str(e))
            self._backoff_ext()
            self.ext_skip_counter = 5

        return data

    def _recv_until(self, terminator: bytes, max_bytes: int, deadline: float, context: str) -> bytes:
        if not self.sock_ext:
            return b""
        data = bytearray()
        start_time = time.time()
        loop_count = 0
        while len(data) < max_bytes:
            loop_count += 1
            elapsed = time.time() - start_time
            remaining = self._remaining_timeout(deadline, self.ext_timeout - elapsed, "Extruder recv")

            if elapsed > 0.3:
                msg = (
                    f"[recv_until] context={context}, loop={loop_count}, elapsed_sec={elapsed:.3f}, "
                    f"remaining_sec={remaining:.3f}, bytes={len(data)}, max_bytes={max_bytes}"
                )
                print(msg)
                config._config_log("WARNING", msg)

            try:
                t_select_start = time.time()
                r, _, _ = select.select([self.sock_ext], [], [], remaining)
                t_select_end = time.time()

                if not r:
                    msg = (
                        f"[recv_until] context={context}, select_timeout=true, loop={loop_count}, "
                        f"waited_sec={t_select_end - t_select_start:.3f}, bytes={len(data)}, max_bytes={max_bytes}"
                    )
                    print(msg)
                    config._config_log("WARNING", msg)
                    raise socket.timeout("Select timeout (Recv Guard)")

                t_recv_start = time.time()
                chunk = self.sock_ext.recv(4096)
                t_recv_end = time.time()

                recv_duration = t_recv_end - t_recv_start
                if recv_duration > 0.1:
                    msg = (
                        f"[recv_until] context={context}, recv_blocked_sec={recv_duration:.3f}, "
                        f"loop={loop_count}, chunk_len={len(chunk)}, bytes_before={len(data)}"
                    )
                    print(msg)
                    config._config_log("WARNING", msg)

            except socket.timeout:
                msg = (
                    f"[recv_until] context={context}, socket_timeout=true, loop={loop_count}, "
                    f"elapsed_sec={time.time() - start_time:.3f}, bytes={len(data)}"
                )
                print(msg)
                config._config_log("WARNING", msg)
                raise

            if not chunk:
                break
            data.extend(chunk)
            if terminator in data:
                break
        return bytes(data)

    def _send_with_timeout(self, data: bytes, deadline: float) -> None:
        if not self.sock_ext:
            raise ConnectionError("No socket")

        total_sent = 0
        total_len = len(data)
        start_time = time.time()

        while total_sent < total_len:
            elapsed = time.time() - start_time
            remaining = self._remaining_timeout(deadline, self.ext_timeout - elapsed, "Extruder send")

            try:
                _, writable, _ = select.select([], [self.sock_ext], [], remaining)
                if not writable:
                    raise socket.timeout("Select timeout (Send Guard)")

                sent = self.sock_ext.send(data[total_sent:])
                if sent == 0:
                    raise ConnectionResetError("Socket connection broken (send returned 0)")
                total_sent += sent
            except BlockingIOError:
                continue

    def _melsec_read(self, addr: str, count: int, deadline: float) -> List[int]:
        if not self.sock_ext:
            return []
        cmd = f"01WRD{addr} {count:02}\r\n".encode()
        t_start = time.time()
        t_after_send = t_start
        t_after_recv = t_start
        raw_len = 0
        result_status = "OK"
        try:
            self._send_with_timeout(cmd, deadline)
            t_after_send = time.time()
            t_after_recv = t_after_send
            raw = self._recv_until(b"\r\n", 8192, deadline, f"MELSEC addr={addr} count={count}")
            t_after_recv = time.time()
            raw_len = len(raw)
            if not raw:
                self.ext_invalid_responses += 1
                result_status = "EMPTY"
                raise ConnectionResetError("Empty response")

            try:
                resp_str = raw.decode("ascii").strip()
            except UnicodeDecodeError as exc:
                self.ext_invalid_responses += 1
                result_status = "DECODE_ERR"
                raise _melsec_response_error(addr, count, raw, "", 0, "non-ascii response") from exc

            try:
                values = _parse_melsec_values(addr, count, raw, resp_str)
            except MelsecResponseError:
                self.ext_invalid_responses += 1
                result_status = "PARSE_ERR"
                raise
            return values
        except (ConnectionError, OSError, MelsecResponseError) as e:
            result_status = f"ERR:{type(e).__name__}"
            print(f"[RealDriver] Extruder Read Error: {e}")
            self._mark_ext_error(str(e))
            self.sock_ext = None
            self._backoff_ext()
            self.ext_skip_counter = 5
            return []
        finally:
            elapsed = time.time() - t_start
            if elapsed > 0.3:
                try:
                    t_send = t_after_send - t_start
                    t_recv = t_after_recv - t_after_send
                    t_parse = elapsed - t_send - t_recv
                    msg = (
                        f"[MelsecRead] addr={addr}, count={count}, elapsed_sec={elapsed:.2f}, "
                        f"send_sec={t_send:.2f}, recv_sec={t_recv:.2f}, parse_sec={t_parse:.2f}, "
                        f"raw_len={raw_len}, status={result_status}"
                    )
                    print(f"[WARNING] {msg}")
                    config._config_log("WARNING", msg)
                except OSError:
                    pass

    def _read_extruder_merged(self, deadline: float) -> Optional[Dict[str, float]]:
        # Preserve already received raw values when a later block fails. The
        # caller validates required fields instead of treating a nonempty dict
        # as proof of a complete collection.
        data: Dict[str, float] = {}
        b1 = self._melsec_read("D0020", 16, deadline)
        if len(b1) <= 12:
            return data
        data.update(Press=b1[3] / 10.0, Temp_F=b1[11], Temp_B=b1[12])
        b2 = self._melsec_read("D0420", 6, deadline)
        if len(b2) > 1:
            data["EndPos"] = b2[1] / 10.0
        b3 = self._melsec_read("D1500", 16, deadline)
        if len(b3) > 10:
            data["Count"] = b3[10]
        b4 = self._melsec_read("D1900", 16, deadline)
        if len(b4) > 11:
            data["Billet"] = b4[11]
        b_spd = self._melsec_read("B1502", 1, deadline)
        if b_spd:
            data["Speed"] = b_spd[0] / 10.0
        data.update(self._read_extruder_positions(deadline))
        return data

    def _read_extruder_positions(self, deadline: float) -> Dict[str, float]:
        if not bool(getattr(config, "POSITION_READ_ENABLED", False)):
            return {}
        b_pos = self._melsec_read("D0010", 3, deadline)
        if len(b_pos) > 2:
            return {
                "MainRamPosition_D0010": b_pos[0] / 10.0,
                "ContainerPosition_D0012": b_pos[2] / 10.0,
            }
        return {}

    def _read_ls(self, deadline: float) -> Dict[str, float]:
        if time.time() >= deadline:
            self._mark_ls_error("LS cycle timeout", count_read_failure=False)
            return {}
        if not self.sock_ls:
            if not self._connect_ls():
                return {}

        data: Dict[str, float] = {}
        try:
            targets = [t[0] for t in config.LS_TARGETS]
            self.sock_ls.settimeout(self._remaining_timeout(deadline, self.ls_timeout, "LS send"))
            req = self._ls_create_packet(targets)
            self.sock_ls.sendall(req)

            header = self._ls_recv_exact(20, deadline)
            if not header:
                raise ConnectionResetError("No Header")

            body_len = struct.unpack("<H", header[16:18])[0]
            if body_len > 8192:
                raise ValueError("Body too large")

            body = self._ls_recv_exact(body_len, deadline)
            if not body:
                raise ConnectionResetError("No Body")

            values = self._ls_parse_body(body)
            if not values:
                self.ls_invalid_responses += 1
            elif len(values) != len(config.LS_TARGETS):
                self.ls_invalid_responses += 1
            else:
                for i, (addr, key) in enumerate(config.LS_TARGETS):
                    val = values[i]
                    if val is not None:
                        if key in ["At_Temp", "At_Pre"]:
                            data[key] = val / 100.0
                        else:
                            data[key] = val
                if data:
                    self._mark_ls_success()

        except Exception as e:
            print(f"[RealDriver] LS Read Error: {e}")
            self._mark_ls_error(str(e))
            self.sock_ls = None
            self._backoff_ls()

        return data

    def _ls_create_packet(self, var_names: List[str]) -> bytes:
        body = bytearray()
        body += b"\x54\x00"  # Cmd
        body += b"\x02\x00"  # DataType
        body += b"\x00\x00"
        body += struct.pack("<H", len(var_names))

        for name in var_names:
            vb = name.encode("ascii")
            body += struct.pack("<H", len(vb)) + vb

        header = bytearray(b"LSIS-XGT")
        header += b"\x00\x00" * 2
        header += b"\xA0\x33\x00\x01"
        header += struct.pack("<H", len(body))
        header += b"\x00\x00"

        return header + body

    def _ls_recv_exact(self, size: int, deadline: float) -> Optional[bytes]:
        if not self.sock_ls:
            return None
        data = bytearray()
        while len(data) < size:
            try:
                self.sock_ls.settimeout(self._remaining_timeout(deadline, self.ls_timeout, "LS recv"))
                chunk = self.sock_ls.recv(size - len(data))
            except socket.timeout:
                return None
            if not chunk:
                return None
            data.extend(chunk)
        return bytes(data)

    def _ls_parse_body(self, body: bytes) -> List[Optional[int]]:
        if len(body) < 10:
            return []

        block_cnt = struct.unpack("<H", body[8:10])[0]
        values: List[Optional[int]] = []
        offset = 10

        for _ in range(block_cnt):
            if offset + 2 > len(body):
                break
            d_len = struct.unpack("<H", body[offset : offset + 2])[0]
            offset += 2

            if offset + d_len > len(body):
                break
            raw = body[offset : offset + d_len]
            if len(raw) == 2:
                values.append(struct.unpack("<H", raw)[0])
            else:
                values.append(None)
            offset += d_len
        return values

    def get_comm_metrics(self) -> Dict[str, Dict[str, object]]:
        now = time.time()
        ext_current_downtime_sec = 0.0
        if self.ext_in_error and self.ext_error_started is not None:
            ext_current_downtime_sec = max(0.0, now - self.ext_error_started)
        ls_current_downtime_sec = 0.0
        if self.ls_in_error and self.ls_error_started is not None:
            ls_current_downtime_sec = max(0.0, now - self.ls_error_started)
        wait_started = start_plc_health_wait()
        with self._snapshot_lock:
            finish_plc_health_wait("driver_snapshot", wait_started)
            ext_snapshot_at = self._ext_snapshot_at
            ext_snapshot_error = self._ext_snapshot_error
            ext_process_input_status = self._ext_required_input_status(self._ext_snapshot)
            ls_snapshot_at = self._ls_snapshot_at
            ls_snapshot_error = self._ls_snapshot_error
            spot_snapshot_at = self._spot_snapshot_at
            spot_snapshot_error = self._spot_snapshot_error
        return {
            "extruder": {
                "connected": self.sock_ext is not None,
                "connect_attempts": self.ext_connect_attempts,
                "connect_failures": self.ext_connect_failures,
                "read_failures": self.ext_read_failures,
                "invalid_responses": self.ext_invalid_responses,
                "skipped_reads": self.ext_skipped_reads,
                "backoff_count": self.ext_backoff_count,
                "backoff_sec": self.ext_retry_interval,
                "next_retry_at": self.ext_next_retry,
                "last_error": self.ext_last_error,
                "last_error_time": self.ext_last_error_time,
                "last_success_time": self.ext_last_success_time,
                "last_recovery_sec": self.ext_last_recovery_sec,
                "recovery_count": self.ext_recovery_count,
                "total_downtime_sec": self.ext_total_downtime_sec,
                "current_downtime_sec": ext_current_downtime_sec,
                "last_disconnect_time": self.ext_last_disconnect_time,
                "last_recovery_at": self.ext_last_recovery_at,
                "merge_blocks": self.ext_merge_blocks,
                "merge_failures": self.ext_merge_failures,
                "snapshot_at": ext_snapshot_at,
                "snapshot_age_sec": max(0.0, now - ext_snapshot_at) if ext_snapshot_at is not None else None,
                "snapshot_error": ext_snapshot_error,
                "process_input_status": ext_process_input_status,
            },
            "ls_plc": {
                "connected": self.sock_ls is not None,
                "connect_attempts": self.ls_connect_attempts,
                "connect_failures": self.ls_connect_failures,
                "read_failures": self.ls_read_failures,
                "invalid_responses": self.ls_invalid_responses,
                "backoff_count": self.ls_backoff_count,
                "backoff_sec": self.ls_retry_interval,
                "next_retry_at": self.ls_next_retry,
                "last_error": self.ls_last_error,
                "last_error_time": self.ls_last_error_time,
                "last_success_time": self.ls_last_success_time,
                "last_recovery_sec": self.ls_last_recovery_sec,
                "recovery_count": self.ls_recovery_count,
                "total_downtime_sec": self.ls_total_downtime_sec,
                "current_downtime_sec": ls_current_downtime_sec,
                "last_disconnect_time": self.ls_last_disconnect_time,
                "last_recovery_at": self.ls_last_recovery_at,
                "snapshot_at": ls_snapshot_at,
                "snapshot_age_sec": max(0.0, now - ls_snapshot_at) if ls_snapshot_at is not None else None,
                "snapshot_error": ls_snapshot_error,
            },
            "spot": {
                "last_value": self.last_spot,
                "read_failures": self.spot_read_failures,
                "last_error_time": self.spot_last_error_time,
                "last_success_time": self.spot_last_success_time,
                "timeout_sec": self.spot_timeout,
                "snapshot_at": spot_snapshot_at,
                "snapshot_age_sec": max(0.0, now - spot_snapshot_at) if spot_snapshot_at is not None else None,
                "snapshot_error": spot_snapshot_error,
            },
        }
