from collections import deque
from io import BytesIO
import json
import logging
import re
from pathlib import Path
from typing import Optional, Dict, Any, NamedTuple
import threading
import time
import uuid
from backend.Observability.health_detail import detail_call
from backend.Observability.health_timing import finish_plc_health_wait, start_plc_health_wait
from backend.FacilityData.schemas import FactoryData, FactoryDataHistoryResponse, FactoryDataHistorySample
from backend.FacilityData.freshness import finite_number, plc_source_age_at_sample, plc_source_is_usable
from .drivers.base import BasePLCDriver
from .drivers.mock_plc import MockPLCDriver
from .drivers.real_plc import RealPLCDriver
from .. import config
from backend.FacilityData.operator_metadata import operator_metadata_store
from backend.FacilityData.repository import CSVWriteConfig, logger_service
from backend.Configuration.Configuration_DB_Manager import config_manager
from backend.Observability.Observability_Logic_Status import StatusEvaluator
from backend.Observability.memory_service import estimate_size_bytes
from backend.Observability.service import observability_service

OPERATOR_METADATA_RUNTIME_STATE_VERSION = "1.0.0"
OPERATOR_METADATA_RUNTIME_STATE_WRITE_INTERVAL_SEC = 60.0


class _StoredHistorySample(NamedTuple):
    """Keep the public snapshot immutable without retaining its model graph."""

    timestamp_ms: int
    sequence: int
    recorded_monotonic: float
    data_json: str

    def to_sample(self) -> FactoryDataHistorySample:
        # These bytes came from our published model, never an external input.
        # Revalidation could normalize a historical value a second time.
        data = FactoryData.model_construct(**json.loads(self.data_json))
        sample = FactoryDataHistorySample(
            timestamp_ms=self.timestamp_ms, sequence=self.sequence, data=data,
        )
        sample._recorded_monotonic = self.recorded_monotonic
        return sample


class _HistoryPage(NamedTuple):
    samples: list[_StoredHistorySample]
    metadata: dict[str, Any]


class PLCService:
    HISTORY_MAX_AGE_MS = 60 * 60 * 1000
    HISTORY_MAX_SAMPLES = 36_000

    def __init__(self, use_mock: bool = True, operator_metadata_runtime_state_path: Optional[Path] = None):
        self._logger = logging.getLogger("SmartFactoryLoggerV2")
        if use_mock:
            import os
            mode_env = os.getenv("V2_MODE", "MOCK").upper()
            if mode_env == "CSV":
                print("[PLCService] Mode: CSV (Replay)")
                from .drivers.csv_replay import CsvReplayDriver
                csv_path = os.getenv("V2_CSV_PATH", "data.csv")
                self.driver: BasePLCDriver = CsvReplayDriver(csv_path)
                self.mode = "CSV"
            else:
                print("[PLCService] Mode: MOCK (Simulation)")
                self.driver: BasePLCDriver = MockPLCDriver()
                self.mode = "MOCK"
        else:
            print("[PLCService] Mode: REAL (Hardware Connection)")
            self.driver: BasePLCDriver = RealPLCDriver()
            self.mode = "REAL"

        self.running = False
        self.thread: Optional[threading.Thread] = None
        self.driver_thread: Optional[threading.Thread] = None
        self._lifecycle_lock = threading.Lock()
        self._stop_event = threading.Event()
        self.lock = threading.Lock()
        self.driver_state_lock = threading.Lock()
        self.interval_lock = threading.Lock()
        self.history_lock = threading.Lock()
        self.history: deque[_StoredHistorySample] = deque(maxlen=self.HISTORY_MAX_SAMPLES)
        self.history_instance_id = uuid.uuid4().hex
        self._history_sequence = 0
        self.last_update: Optional[float] = None
        self.interval_sec = float(config.INTERVAL_SEC)
        self.status_evaluator = StatusEvaluator()
        self.driver_last_data: Optional[FactoryData] = None
        self.driver_last_data_at: Optional[float] = None
        self.driver_last_data_seq = 0
        self.driver_last_error: Optional[str] = None
        self.driver_last_error_at: Optional[float] = None
        self.last_processed_driver_data_at: Optional[float] = None
        self.last_processed_driver_data_seq = 0
        self.operator_metadata_runtime_state_path = (
            operator_metadata_runtime_state_path
            or (config.APP_DATA_DIR / "operator_metadata_runtime_state.json")
        )
        self.operator_metadata_state_lock = threading.Lock()
        self.operator_metadata_previous_count: Optional[int] = None
        self.operator_metadata_last_normal_sample_at = self._load_operator_metadata_last_sample_at()
        self.operator_metadata_last_state_write_at = self.operator_metadata_last_normal_sample_at
        self._process_operator_context: Optional[tuple[str, str]] = None

        self.current_data: FactoryData = FactoryData(
            Time="", Speed=0, Press=0, Count=0, EndPos=0, Billet_Length=0,
            Spot=0, Temp_F=0, Temp_B=0, Billet_Temp=0,
            Mold1=0, Mold2=0, Mold3=0, Mold4=0, Mold5=0, Mold6=0,
            At_Temp=0, At_Pre=0, Status="Initializing"
        )

    def start(self):
        with self._lifecycle_lock:
            if self.running:
                return
            if any(worker is not None and worker.is_alive() for worker in (self.driver_thread, self.thread)):
                raise RuntimeError("Previous PLC service threads have not stopped")
            # Driver rejection must precede even the service's Event clear.
            # connect=False means temporarily offline, with worker retry active.
            try:
                self.driver.connect()
                self._stop_event.clear()
                with self.driver_state_lock:
                    self.driver_last_data = None
                    self.driver_last_data_at = None
                self.running = True
                self.driver_thread = threading.Thread(target=self._driver_loop, daemon=True)
                self.driver_thread.start()
                self.thread = threading.Thread(target=self._loop, daemon=True)
                self.thread.start()
            except BaseException:
                self.running = False
                self._stop_event.set()
                self._stop_owned_work()
                raise
            print("[PLCService] Background Thread Started.")

    def stop(self) -> bool:
        with self._lifecycle_lock:
            self.running = False
            self._stop_event.set()
            return self._stop_owned_work()

    def _stop_owned_work(self) -> bool:
        # Lifecycle caller holds the lock; neither service loop acquires it.
        for worker in (self.driver_thread, self.thread):
            if worker is not None and worker.ident is not None and worker is not threading.current_thread():
                worker.join(timeout=1.0)
        try:
            driver_stopped = self.driver.close() is True
        except Exception:
            self._logger.warning('PLC driver close failed', exc_info=True)
            driver_stopped = False
        return driver_stopped and not any(
            worker is not None and worker.is_alive() for worker in (self.driver_thread, self.thread)
        )

    def apply_interval(self, interval_sec: float) -> float:
        clamped = max(config.MIN_INTERVAL_SEC, min(config.MAX_INTERVAL_SEC, interval_sec))
        with self.interval_lock:
            self.interval_sec = clamped
        return clamped

    def apply_connection_config(self) -> bool:
        with self._lifecycle_lock:
            if self._stop_event.is_set() and any(
                worker is not None and worker.is_alive() for worker in (self.driver_thread, self.thread)
            ):
                return False
            try:
                if hasattr(self.driver, "apply_connection_config"):
                    self.driver.apply_connection_config()
                return True
            except Exception:
                return False

    def _current_interval(self) -> float:
        with self.interval_lock:
            return self.interval_sec

    def _driver_loop(self) -> None:
        while self.running:
            started_monotonic = time.monotonic()
            try:
                next_data = self.driver.read_data()
                captured_at = time.time()
                with self.driver_state_lock:
                    self.driver_last_data = next_data
                    self.driver_last_data_at = captured_at
                    self.driver_last_data_seq += 1
                    self.driver_last_error = None
                    self.driver_last_error_at = None
            except Exception as exc:
                with self.driver_state_lock:
                    self.driver_last_error = str(exc)
                    self.driver_last_error_at = time.time()
                try:
                    observability_service.record_error("plc_driver", str(exc))
                except Exception:
                    pass
                self._stop_event.wait(1.0)
                continue

            sleep_sec = max(0.0, self._current_interval() - (time.monotonic() - started_monotonic))
            self._stop_event.wait(sleep_sec)

    def _get_driver_snapshot(self) -> tuple[Optional[FactoryData], Optional[float], int]:
        with self.driver_state_lock:
            return self.driver_last_data, self.driver_last_data_at, self.driver_last_data_seq

    def _operator_metadata_downtime_reset_hours(self) -> int:
        fallback = getattr(config, "DEFAULT_OPERATOR_METADATA_DOWNTIME_RESET_HOURS", 8)
        minimum = getattr(config, "MIN_OPERATOR_METADATA_DOWNTIME_RESET_HOURS", 1)
        maximum = getattr(config, "MAX_OPERATOR_METADATA_DOWNTIME_RESET_HOURS", 72)
        try:
            value = int(getattr(config, "OPERATOR_METADATA_DOWNTIME_RESET_HOURS", fallback))
        except Exception:
            value = fallback
        return max(minimum, min(maximum, value))

    def _load_operator_metadata_last_sample_at(self) -> Optional[float]:
        try:
            if not self.operator_metadata_runtime_state_path.exists():
                return None
            payload = json.loads(self.operator_metadata_runtime_state_path.read_text(encoding="utf-8"))
            last_sample_at = payload.get("last_normal_sample_at")
            if isinstance(last_sample_at, (int, float)) and last_sample_at >= 0:
                return float(last_sample_at)
        except Exception as exc:
            self._logger.warning("Operator metadata runtime state load failed: %s", exc)
        return None

    def _persist_operator_metadata_runtime_state(
        self,
        *,
        sample_at_sec: float,
        raw_data: FactoryData,
        force: bool = False,
    ) -> None:
        if not self._plc_source_at_sample(raw_data, sample_at_sec)[1]:
            return
        with self.operator_metadata_state_lock:
            previous_write_at = self.operator_metadata_last_state_write_at
            if (
                not force
                and previous_write_at is not None
                and sample_at_sec - previous_write_at < OPERATOR_METADATA_RUNTIME_STATE_WRITE_INTERVAL_SEC
            ):
                return

            payload = {
                "operator_metadata_runtime_state_version": OPERATOR_METADATA_RUNTIME_STATE_VERSION,
                "last_normal_sample_at": sample_at_sec,
                "last_count": raw_data.Count,
            }
            temp_path = self.operator_metadata_runtime_state_path.with_name(
                f"{self.operator_metadata_runtime_state_path.name}.tmp"
            )
            try:
                self.operator_metadata_runtime_state_path.parent.mkdir(parents=True, exist_ok=True)
                temp_path.write_text(json.dumps(payload, ensure_ascii=False, indent=2), encoding="utf-8")
                temp_path.replace(self.operator_metadata_runtime_state_path)
                self.operator_metadata_last_state_write_at = sample_at_sec
            except Exception as exc:
                try:
                    temp_path.unlink(missing_ok=True)
                except Exception:
                    pass
                self._logger.warning("Operator metadata runtime state persist failed: %s", exc)

    def _apply_operator_metadata_auto_reset(self, raw_data: FactoryData, captured_at_sec: float) -> None:
        if not self._plc_source_at_sample(raw_data, captured_at_sec)[1]:
            return
        count = raw_data.Count
        if count is None:
            return

        reset_reason: Optional[str] = None
        previous_count = self.operator_metadata_previous_count
        if previous_count is not None and previous_count > 0 and count == 0:
            reset_reason = "count_transition_to_zero"
        else:
            last_sample_at = self.operator_metadata_last_normal_sample_at
            threshold_sec = self._operator_metadata_downtime_reset_hours() * 60 * 60
            if last_sample_at is not None and captured_at_sec - last_sample_at >= threshold_sec:
                reset_reason = "downtime_threshold"

        if reset_reason:
            _, did_reset = operator_metadata_store.reset_if_valid(source=f"auto_{reset_reason}")
            if did_reset:
                self._logger.info(
                    "Operator metadata auto reset applied: reason=%s count=%s",
                    reset_reason,
                    count,
                )

        self.operator_metadata_previous_count = count
        self.operator_metadata_last_normal_sample_at = captured_at_sec
        self._persist_operator_metadata_runtime_state(
            sample_at_sec=captured_at_sec,
            raw_data=raw_data,
            force=reset_reason is not None,
        )

    def _derive_metadata_process_state_candidate(
        self,
        raw_data: FactoryData,
        operator_metadata: Any,
        captured_at_sec: float,
    ) -> str:
        if not self._plc_source_at_sample(raw_data, captured_at_sec)[1]:
            return "unknown"
        state = raw_data.extruder_process_state_online or "unknown"
        context = (operator_metadata.product_no or "", operator_metadata.operator_mold_no or "")
        previous_context = self._process_operator_context
        self._process_operator_context = context
        if previous_context is None or previous_context == context:
            return state
        if state not in {"stopped", "idle_candidate"}:
            return state
        if not operator_metadata.valid or not context[0] or not context[1]:
            return state
        return "changeover_candidate"

    @staticmethod
    def _plc_source_at_sample(raw_data: FactoryData, captured_at_sec: float) -> tuple[Optional[float], bool]:
        # read_data adopts the integrated sample once. Service/writer residence
        # must neither rejuvenate the source nor age this already adopted sample.
        age, _ = plc_source_age_at_sample(raw_data.plc_source_completed_monotonic,
                                         raw_data.plc_sample_monotonic, raw_data.plc_clock_domain_id)
        usable = plc_source_is_usable(raw_data.plc_source_usable, age,
                                      raw_data.plc_source_freshness_threshold_ms, raw_data.plc_source_error,
                                      count=raw_data.Count, speed=raw_data.Speed, press=raw_data.Press,
                                      source_completed_monotonic=raw_data.plc_source_completed_monotonic,
                                      sample_monotonic=raw_data.plc_sample_monotonic,
                                      source_clock_domain=raw_data.plc_clock_domain_id)
        usable = (usable and finite_number(raw_data.captured_at_extruder) is not None
                  and finite_number(captured_at_sec) is not None)
        return age, usable

    def _compose_data(self, raw_data: FactoryData, captured_at_sec: Optional[float] = None) -> FactoryData:
        sample_at_sec = captured_at_sec if captured_at_sec is not None else time.time()
        plc_age_ms, plc_usable = self._plc_source_at_sample(raw_data, sample_at_sec)
        if plc_usable:
            self._apply_operator_metadata_auto_reset(raw_data, sample_at_sec)
        operator_metadata = operator_metadata_store.get()
        extruder_process_state_online = (
            self._derive_metadata_process_state_candidate(raw_data, operator_metadata, sample_at_sec)
            if plc_usable else "unknown"
        )
        snapshot = config_manager.get_snapshot()
        values = snapshot.get("values", {})
        thresholds_cfg = values.get("thresholds", {})
        status_cfg = values.get("status", {})
        jam_press_threshold = status_cfg.get("jam_press_threshold", config.JAM_PRESS_THRESHOLD)
        computed = self.status_evaluator.evaluate(
            raw_data,
            thresholds_cfg,
            float(jam_press_threshold),
        )
        return raw_data.model_copy(update={
            "plc_source_age_ms": plc_age_ms,
            "plc_source_usable": plc_usable,
            "Computed": computed,
            "Product_No_operator": operator_metadata.product_no,
            "Mold_No_operator": operator_metadata.operator_mold_no,
            "operator_metadata_valid": operator_metadata.valid,
            "operator_metadata_missing_fields": operator_metadata.missing_fields,
            "operator_metadata_updated_at": operator_metadata.updated_at,
            "extruder_process_state_online": extruder_process_state_online,
        })

    def _with_timestamp_ms(self, data: FactoryData, timestamp_ms: int) -> FactoryData:
        return data.model_copy(update={"timestamp_ms": timestamp_ms})

    def _prune_history_locked(self, now_monotonic: float) -> None:
        max_age_sec = self.HISTORY_MAX_AGE_MS / 1000
        while self.history and self.history[0].recorded_monotonic + max_age_sec < now_monotonic:
            self.history.popleft()

    def _record_history_sample(self, data: FactoryData, captured_at_sec: float) -> FactoryData:
        timestamp_ms = int(captured_at_sec * 1000)
        with self.history_lock:
            now = time.monotonic()
            self._prune_history_locked(now)
            self._history_sequence += 1
            published = data.model_copy(update={
                "timestamp_ms": timestamp_ms,
                "history_instance_id": self.history_instance_id,
                "history_sequence": self._history_sequence,
            })
            sample = _StoredHistorySample(
                timestamp_ms=timestamp_ms, sequence=self._history_sequence,
                recorded_monotonic=now, data_json=published.model_dump_json(),
            )
            self.history.append(sample)
            return published

    def get_data_history(self, since_ms: int, limit: int, cursor: Optional[str] = None) -> FactoryDataHistoryResponse:
        page = self._select_history_page(since_ms, limit, cursor)
        return FactoryDataHistoryResponse(
            samples=[sample.to_sample() for sample in page.samples], **page.metadata,
        )

    def get_data_history_json(self, since_ms: int, limit: int, cursor: Optional[str] = None) -> bytes:
        page = self._select_history_page(since_ms, limit, cursor)
        # The model serializer produced data_json when the observation was stored.
        # Reuse that immutable JSON instead of rebuilding thousands of models.
        metadata = json.dumps(page.metadata, ensure_ascii=False, separators=(',', ':'), allow_nan=False)
        with BytesIO() as output:
            output.write(b'{"samples":[')
            for index, sample in enumerate(page.samples):
                if index:
                    output.write(b',')
                output.write(
                    f'{{"timestamp_ms":{sample.timestamp_ms},"sequence":{sample.sequence},"data":'.encode('ascii')
                )
                output.write(sample.data_json.encode('utf-8'))
                output.write(b'}')
            output.write(b'],')
            output.write(metadata[1:].encode('utf-8'))
            return output.getvalue()

    def _select_history_page(self, since_ms: int, limit: int, cursor: Optional[str]) -> _HistoryPage:
        if not 1 <= limit <= self.HISTORY_MAX_SAMPLES or since_ms < 0:
            raise ValueError("Invalid history range")
        cursor_instance, after_sequence = None, 0
        if cursor is not None:
            if not re.fullmatch(r"[0-9a-f]{32}:(0|[1-9][0-9]{0,15})", cursor):
                raise ValueError("Invalid history cursor")
            cursor_instance, sequence = cursor.split(":")
            after_sequence = int(sequence)
            if after_sequence > 9_007_199_254_740_991:
                raise ValueError("Invalid history cursor")
        with self.history_lock:
            self._prune_history_locked(time.monotonic())
            oldest_timestamp_ms = min((s.timestamp_ms for s in self.history), default=None)
            newest_timestamp_ms = max((s.timestamp_ms for s in self.history), default=None)
            reset_required = False
            has_more = False
            if cursor is not None:
                oldest_sequence = self.history[0].sequence if self.history else self._history_sequence + 1
                reset_required = (cursor_instance != self.history_instance_id
                                  or after_sequence > self._history_sequence
                                  or after_sequence < oldest_sequence - 1)
                if reset_required:
                    after_sequence = oldest_sequence - 1
                eligible = [s for s in self.history if s.sequence > after_sequence]
                samples = eligible[:limit]
                has_more = len(eligible) > limit
                truncated = reset_required
            else:
                # Keep the legacy UTC filter/latest-tail contract. New clients use cursor mode.
                eligible = [s for s in self.history if s.timestamp_ms > since_ms]
                samples = eligible[-limit:]
                truncated = ((since_ms > 0 if oldest_timestamp_ms is None else since_ms < oldest_timestamp_ms)
                             or len(eligible) > limit)
            next_sequence = samples[-1].sequence if samples else self._history_sequence
            history_instance_id = self.history_instance_id
        # The immutable records remain valid even if the producer clears history.
        return _HistoryPage(samples, {
            "oldest_timestamp_ms": oldest_timestamp_ms,
            "newest_timestamp_ms": newest_timestamp_ms,
            "history_instance_id": history_instance_id,
            "truncated": truncated,
            "next_cursor": f"{history_instance_id}:{next_sequence}",
            "has_more": has_more,
            "reset_required": reset_required,
        })

    def get_history_memory_summary(self, sample_size: int = 128) -> dict[str, Any]:
        bounded_sample_size = max(1, int(sample_size))
        with self.history_lock:
            count = len(self.history)
            max_samples = self.HISTORY_MAX_SAMPLES
            oldest_timestamp_ms = min((s.timestamp_ms for s in self.history), default=None)
            newest_timestamp_ms = max((s.timestamp_ms for s in self.history), default=None)
            if count <= bounded_sample_size:
                sample_items = list(self.history)
            else:
                step = max(1, count // bounded_sample_size)
                sample_items = [
                    item
                    for idx, item in enumerate(self.history)
                    if idx % step == 0
                ][:bounded_sample_size]

        sample_count = len(sample_items)
        sampled_bytes = estimate_size_bytes(sample_items) if sample_count else 0
        avg_bytes_per_sample = sampled_bytes / max(sample_count, 1)
        estimated_bytes = int(avg_bytes_per_sample * count)

        return {
            "count": count,
            "max_samples": max_samples,
            "oldest_timestamp_ms": oldest_timestamp_ms,
            "newest_timestamp_ms": newest_timestamp_ms,
            "sample_size": sample_count,
            "sampled_bytes": sampled_bytes,
            "estimated_bytes": estimated_bytes,
            "avg_bytes_per_sample": avg_bytes_per_sample,
            "fill_ratio": count / max(max_samples, 1),
        }

    def clear_data_history(self) -> None:
        with self.history_lock:
            self.history.clear()
            self.history_instance_id = uuid.uuid4().hex
            self._history_sequence = 0

    def _loop(self):
        while self.running:
            try:
                raw_data, driver_data_at, driver_data_seq = self._get_driver_snapshot()
                if raw_data is not None and driver_data_at is not None and driver_data_seq != self.last_processed_driver_data_seq:
                    next_data = self._compose_data(raw_data, driver_data_at)
                    current_data = self._record_history_sample(next_data, driver_data_at)
                    with self.lock:
                        self.current_data = current_data
                        self.last_update = driver_data_at
                    admission = logger_service.enqueue_detailed(next_data)
                    if admission["status"] not in {"ACCEPTED", "DISABLED"}:
                        self._logger.warning("CSV persistence rejected a collected sample", extra={
                            "code": "csv-enqueue-rejected",
                            "admission_status": admission["status"],
                            "admission_reason": admission["reason"],
                            "producer_instance_id": admission["producer_instance_id"],
                            "producer_seq": admission["producer_seq"],
                            "source_payload_hash": admission["source_payload_hash"],
                            "config_generation": admission["config_generation"],
                            "required_sinks": admission["required_sinks"],
                        })
                    self.last_processed_driver_data_at = driver_data_at
                    self.last_processed_driver_data_seq = driver_data_seq
                self._stop_event.wait(self._current_interval())
            except Exception as e:
                try:
                    observability_service.record_error("plc_loop", str(e))
                except Exception:
                    pass
                self._stop_event.wait(1.0)

    def get_latest_data(self) -> FactoryData:
        with self.lock:
            return self.current_data


    def _spot_temperature_health(self, csv_config: CSVWriteConfig | None = None) -> Dict[str, Any]:
        try:
            from backend.FacilityData.drivers import spot_api as spot_control

            diagnostics = detail_call("spot_diagnostics", spot_control.get_spot_diagnostics)
            fact_health = detail_call("spot_observation_status", spot_control.get_spot_observation_fact_health)
        except Exception as exc:
            v2_4_operational = logger_service.get_v2_4_operational_summary(csv_config)
            v2_4_operational.update(
                {
                    "observation_fact_enabled": bool(getattr(config, "SPOT_OBSERVATION_FACT_ENABLED", False)),
                    "observation_fact_write_failure_count": None,
                    "config_drift_detected_count": None,
                }
            )
            return {
                "diagnostics_available": False,
                "diagnostics_error": exc.__class__.__name__,
                "validation_state": "shadow",
                "operational_truth": False,
                "v2_4_operational": v2_4_operational,
            }

        exposed_fields = (
            "build_git_commit",
            "spot_service_instance_id",
            "spot_poll_seq",
            "spot_observation_seq",
            "spot_poll_status",
            "spot_raw_validity",
            "spot_source_freshness",
            "spot_device_status_code",
            "temperature_status_shadow",
            "spot_cache_status",
            "temperature_value_origin",
            "cache_fallback_allowed",
            "spot_snapshot_age_ms",
            "spot_value_age_ms",
            "spot_poll_freshness_threshold_sec",
            "spot_cache_expiry_threshold_sec",
            "temperature_cache_status",
            "temperature_last_success_at",
            "temperature_last_error_at",
            "temperature_last_error_code",
        )
        payload = {field: diagnostics.get(field) for field in exposed_fields}
        v2_4_operational = detail_call("csv_operational_summary", logger_service.get_v2_4_operational_summary, csv_config)
        v2_4_operational.update(
            {
                "observation_fact_enabled": bool(fact_health.get("enabled")),
                "observation_fact_write_failure_count": fact_health.get("write_failure_count"),
                "config_drift_detected_count": fact_health.get("config_drift_detected_count"),
            }
        )
        payload.update(
            {
                "diagnostics_available": True,
                "settings_identity": diagnostics.get("temperature_settings_identity"),
                "observation_persistence": fact_health.get("persistence"),
                "validation_state": "shadow",
                "operational_truth": False,
                "v2_4_operational": v2_4_operational,
            }
        )
        return payload

    def get_storage_persistence_status(self, *, temperature_health: Dict[str, Any] | None = None,
                                       image_capture: Dict[str, Any] | None = None) -> Dict[str, Any]:
        from backend.FacilityData.drivers import spot_api as spot_control

        current = detail_call("storage_pressure", spot_control.get_spot_storage_pressure_report)
        if temperature_health is None:
            temperature_failures = spot_control.get_spot_observation_fact_health().get("write_failure_count")
        else:
            temperature_failures = temperature_health.get("v2_4_operational", {}).get("observation_fact_write_failure_count")
        if image_capture is None:
            image_capture = detail_call("image_storage_status", spot_control.get_spot_image_capture_health, wait_for_manifest=False)
        image_outputs = image_capture.get("image_persistence_outcomes") or {}
        # The pressure report is sampled. A live image handoff may already
        # be waiting for a manifest or trace receipt between those samples.
        # Keep this observation separate from the pressure decision itself.
        enabled = image_capture.get("enabled")
        ready = image_capture.get("fact_manifest_state_ready")
        evidence_pending = any(type(value) is int and value > 0 for value in (
            image_capture.get("pending_output_publication_count"), image_outputs.get("pending_output_evidence_count")))
        manifest_pending = None
        if enabled is False:
            manifest_pending = False
        elif enabled is True and type(ready) is bool:
            manifest_pending = not ready
        current["image_manifest_pending"] = True if evidence_pending else manifest_pending
        owner_failed = image_capture.get("owner_release_failed")
        current["image_manual_recovery_required"] = owner_failed if type(owner_failed) is bool else None
        counts = {
            "csv": detail_call("csv_storage_failures", logger_service.get_storage_failure_counts),
            "temperature": {"write_or_rejection_count": temperature_failures,
                            "trace_failure_count": detail_call("temperature_trace_failures", spot_control.get_spot_temperature_trace_failure_count)},
            "images": {"write_failure_count": image_capture.get("failure_count"),
                       "retry_error_count": image_capture.get("retry_error_count"),
                       "dropped_count": image_capture.get("dropped_count"),
                       "trace_failure_count": image_outputs.get("historical_trace_failure_count")},
        }
        has_failure = any(type(count) is int and count > 0 for source in counts.values() for count in source.values())
        current["historical_integrity"] = {"scope": "runtime_failure_counters",
                                          "status": "FAILURE_OBSERVED" if has_failure else "NOT_EVALUATED",
                                          "counts": counts}
        return current

    def get_health(self) -> Dict[str, Any]:
        from backend.FacilityData.drivers.spot_api import get_spot_image_settings_identity

        wait_started = start_plc_health_wait()
        with self.lock:
            finish_plc_health_wait("service_data", wait_started)
            last_update = self.last_update
        wait_started = start_plc_health_wait()
        with self.driver_state_lock:
            finish_plc_health_wait("driver_state", wait_started)
            driver_last_data_at = self.driver_last_data_at
            driver_last_error = self.driver_last_error
        comm_metrics: Dict[str, Any] = {}
        try:
            comm_metrics = detail_call("plc_driver_snapshot", self.driver.get_comm_metrics)
        except Exception:
            comm_metrics = {}
        driver_snapshot_age_sec: Optional[float] = None
        if driver_last_data_at is not None:
            driver_snapshot_age_sec = max(0.0, time.time() - driver_last_data_at)
        csv_config = logger_service.get_csv_status_config()
        spot_temperature = detail_call("temperature_status", self._spot_temperature_health, csv_config)
        return {
            "running": self.running,
            "thread_alive": self.thread.is_alive() if self.thread else False,
            "driver_thread_alive": self.driver_thread.is_alive() if self.driver_thread else False,
            "last_update": last_update,
            "driver_connected": getattr(self.driver, "connected", False),
            "mode": self.mode,
            "driver_snapshot_at": driver_last_data_at,
            "driver_snapshot_age_sec": driver_snapshot_age_sec,
            "driver_last_error": driver_last_error,
            "comm": comm_metrics,
            "csv_settings_identity": detail_call("csv_settings", logger_service.get_csv_settings_identity, csv_config),
            "image_settings_identity": detail_call("image_settings", get_spot_image_settings_identity),
            "storage_persistence": detail_call("storage_status", self.get_storage_persistence_status, temperature_health=spot_temperature),
            "spot_temperature": spot_temperature,
        }

# Singleton Instance (Initialized by main.py)
# Default to config.MODE (REAL if frozen, MOCK if dev)
mode = config.MODE
plc_service = PLCService(use_mock=(mode != 'REAL'))
