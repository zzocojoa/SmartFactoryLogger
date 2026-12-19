import asyncio
import csv
import errno
import hashlib
import http.server
import io
import json
import logging
import math
import os
import queue
import sys
import tempfile
import threading
import time
import unittest
from dataclasses import asdict, replace
from concurrent.futures import ThreadPoolExecutor
from collections.abc import AsyncIterator, Callable, Mapping
from contextlib import ExitStack, asynccontextmanager
from datetime import datetime, timezone
from pathlib import Path
from types import SimpleNamespace
from typing import Any
from urllib.request import Request as UrlRequest
from unittest.mock import ANY, AsyncMock, Mock, patch
from uuid import uuid4

import httpx
from fastapi import HTTPException
from fastapi.testclient import TestClient
from PIL import Image
from starlette.requests import Request as StarletteRequest

from backend import app as backend_app
from backend.FacilityData import repository as csv_repository
from backend.FacilityData import service as facility_service
from backend.FacilityData import spot_image_fact
from backend.FacilityData import spot_observation_fact
from backend.FacilityData.drivers import spot_api
from backend.FacilityData.drivers.spot_http_transport import SpotPortBindError
from backend.FacilityData.repository import CSVLoggerService
from backend.FacilityData.spot_diagnostic_observability import (
    SPOT_DIAGNOSTIC_FAILURE_JOURNAL_FILENAME,
    SPOT_DIAGNOSTIC_JOURNAL_FILENAME,
    SPOT_DIAGNOSTIC_JOURNAL_SCHEMA_VERSION,
    SpotDiagnosticRequestContext,
    SpotDiagnosticRequestJournal,
)
from backend.FacilityData.spot_image_fact import (
    SpotImageCaptureWriter,
    _under_range_cause_candidate,
)
from backend.FacilityData.spot_observation_fact import SpotObservationFactWriter, build_spot_observation_fact
from backend.FacilityData.persistence_pressure import StoragePressureController, StoragePressureMonitor, StoragePressureSample
from backend.FacilityData.persistence_trace import (
    PersistenceTraceWriter, TRACE_PENDING_BYTE_LIMIT, TRACE_PENDING_SEGMENT_LIMIT, TRACE_SEGMENT_RECORD_LIMIT,
)
from backend.FacilityData.schemas import FactoryData

FocusUrlopenTarget = str | UrlRequest

_BASE_TEST_JPEG_BUFFER = io.BytesIO()
Image.new("RGB", (2, 2), color=(1, 2, 3)).save(
    _BASE_TEST_JPEG_BUFFER,
    format="JPEG",
    quality=80,
)
_BASE_TEST_JPEG = _BASE_TEST_JPEG_BUFFER.getvalue()


def _jpeg_bytes(label: str) -> bytes:
    comment = label.encode("ascii")
    comment_segment = b"\xff\xfe" + (len(comment) + 2).to_bytes(2, "big") + comment
    return _BASE_TEST_JPEG[:2] + comment_segment + _BASE_TEST_JPEG[2:]


def build_connection_test_request(
    client_host: str = "127.0.0.1",
    *,
    origin: str | None = None,
    referer: str | None = None,
) -> StarletteRequest:
    headers: list[tuple[bytes, bytes]] = []
    if origin is not None:
        headers.append((b"origin", origin.encode("ascii")))
    if referer is not None:
        headers.append((b"referer", referer.encode("ascii")))
    return StarletteRequest(
        {
            "type": "http",
            "method": "POST",
            "path": "/api/control/test-connection",
            "headers": headers,
            "client": (client_host, 50000),
            "scheme": "http",
            "server": ("127.0.0.1", 8000),
            "query_string": b"",
        }
    )


class UrlopenResponse:
    def __init__(self, body: bytes, status_code: int) -> None:
        self.body = body
        self.status_code = status_code

    def __enter__(self) -> "UrlopenResponse":
        return self

    def __exit__(self, exc_type: object, exc_value: object, traceback: object) -> None:
        return None

    def read(self) -> bytes:
        return self.body

    def getcode(self) -> int:
        return self.status_code


class FakeSpotHttpTransport:
    supported = True
    active = True

    def __init__(self) -> None:
        self.requests: list[spot_api.SpotHttpRequest] = []

    async def request(self, request: spot_api.SpotHttpRequest) -> spot_api.SpotHttpResponse:
        return self.request_sync(request)

    async def close(self, timeout_sec: float = 7.0) -> bool:
        del timeout_sec
        self.active = False
        return True

    def request_sync(self, request: spot_api.SpotHttpRequest) -> spot_api.SpotHttpResponse:
        self.requests.append(request)
        if request.kind == spot_api.SpotRequestKind.IMAGE:
            body = _jpeg_bytes("guarded-image")
            headers = {"content-type": "image/jpeg"}
        elif request.kind in {
            spot_api.SpotRequestKind.TEMPERATURE,
            spot_api.SpotRequestKind.INTERNAL_TEMPERATURE,
        }:
            body = b"451.25"
            headers = {"content-type": "text/plain"}
        elif request.kind == spot_api.SpotRequestKind.DIAGNOSTIC:
            body = b"7"
            headers = {"content-type": "text/plain"}
        elif request.kind in {
            spot_api.SpotRequestKind.FOCUS_READ,
            spot_api.SpotRequestKind.FOCUS_WRITE,
        }:
            body = b"600" if request.kind == spot_api.SpotRequestKind.FOCUS_READ else b"OK"
            headers = {"content-type": "text/plain"}
        else:
            body = b"Pos--> 321"
            headers = {"content-type": "text/plain"}
        return spot_api.SpotHttpResponse(
            status_code=200,
            headers=headers,
            body=body,
            elapsed_ms=1.0,
        )

    def diagnostics(self) -> dict[str, object]:
        return {
            "source_port_policy_version": "spot-source-port-quarantine-v3",
            "source_port_enforcement_supported": True,
            "source_port_enforcement_active": True,
            "source_port_minimum_required_reuse_interval_seconds": 75.0,
            "source_port_quarantine_safety_margin_seconds": 2.0,
            "source_port_quarantine_seconds": 77.0,
            "source_port_pool_capacity": 768,
            "source_port_minimum_required_pool_capacity": 462,
            "source_port_pool_guarded_count": 767,
            "source_port_pool_leased_count": 0,
            "source_port_pool_quarantined_count": 1,
            "source_port_pool_rebind_pending_count": 0,
            "source_port_pool_acquire_wait_count": 0,
            "source_port_pool_exhaustion_count": 0,
            "source_port_bind_collision_count": 0,
            "source_port_bind_retry_exhaustion_count": 0,
            "source_port_rebind_retry_count": 0,
            "source_port_reuse_violation_count": 0,
            "source_port_minimum_reuse_interval_seconds": None,
            "source_port_transport_started_count": len(self.requests),
            "source_port_transport_success_count": len(self.requests),
            "source_port_transport_failure_count": 0,
        }


class SpotApiTests(unittest.IsolatedAsyncioTestCase):
    def setUp(self) -> None:
        from backend import app as backend_app
        # Each test represents a new process; production keeps failed attempts.
        for name in ("_shutdown_evidence_status", "_shutdown_evidence_attempts"):
            isolated = patch.object(backend_app, name, {})
            isolated.start()
            self.addCleanup(isolated.stop)
        self.original_spot_url: str = str(spot_api.config.SPOT_URL)
        self.original_spot_ip: str = str(spot_api.config.SPOT_IP)
        self.original_spot_refresh_interval: float = float(spot_api.config.SPOT_REFRESH_INTERVAL)
        self.original_spot_internal_temperature_url: str = str(spot_api.config.SPOT_INTERNAL_TEMPERATURE_URL)
        self.original_spot_focus_url: str = str(spot_api.config.SPOT_FOCUS_URL)
        self.original_spot_focus_step: int = int(spot_api.config.SPOT_FOCUS_STEP)
        self.original_spot_actuator_url: str = str(spot_api.config.SPOT_ACTUATOR_URL)
        self.original_spot_actuator_step: int = int(spot_api.config.SPOT_ACTUATOR_STEP)
        self.original_log_path: Path = Path(spot_api.config.LOG_PATH)
        self.original_spot_image_capture_enabled: bool = bool(spot_api.config.SPOT_IMAGE_CAPTURE_ENABLED)
        self.original_spot_image_capture_mode: str = str(spot_api.config.SPOT_IMAGE_CAPTURE_MODE)
        self.original_spot_image_capture_path: str = str(spot_api.config.SPOT_IMAGE_CAPTURE_PATH)
        self.original_spot_image_capture_min_interval_sec: float = float(
            spot_api.config.SPOT_IMAGE_CAPTURE_MIN_INTERVAL_SEC
        )
        self.original_spot_image_capture_retention_days: int = int(
            spot_api.config.SPOT_IMAGE_CAPTURE_RETENTION_DAYS
        )
        self.original_spot_image_capture_max_bytes: int = int(spot_api.config.SPOT_IMAGE_CAPTURE_MAX_BYTES)
        self.original_spot_image_capture_link_to_observation: bool = bool(
            spot_api.config.SPOT_IMAGE_CAPTURE_LINK_TO_OBSERVATION
        )
        self.reset_spot_state()

    async def asyncSetUp(self) -> None:
        await spot_api._reset_spot_http_transport_state_for_tests()

    async def asyncTearDown(self) -> None:
        await spot_api._reset_spot_http_transport_state_for_tests()

    def tearDown(self) -> None:
        spot_api.config.SPOT_URL = self.original_spot_url
        spot_api.config.SPOT_IP = self.original_spot_ip
        spot_api.config.SPOT_REFRESH_INTERVAL = self.original_spot_refresh_interval
        spot_api.config.SPOT_INTERNAL_TEMPERATURE_URL = self.original_spot_internal_temperature_url
        spot_api.config.SPOT_FOCUS_URL = self.original_spot_focus_url
        spot_api.config.SPOT_FOCUS_STEP = self.original_spot_focus_step
        spot_api.config.SPOT_ACTUATOR_URL = self.original_spot_actuator_url
        spot_api.config.SPOT_ACTUATOR_STEP = self.original_spot_actuator_step
        spot_api.config.LOG_PATH = self.original_log_path
        spot_api.config.SPOT_IMAGE_CAPTURE_ENABLED = self.original_spot_image_capture_enabled
        spot_api.config.SPOT_IMAGE_CAPTURE_MODE = self.original_spot_image_capture_mode
        spot_api.config.SPOT_IMAGE_CAPTURE_PATH = self.original_spot_image_capture_path
        spot_api.config.SPOT_IMAGE_CAPTURE_MIN_INTERVAL_SEC = self.original_spot_image_capture_min_interval_sec
        spot_api.config.SPOT_IMAGE_CAPTURE_RETENTION_DAYS = self.original_spot_image_capture_retention_days
        spot_api.config.SPOT_IMAGE_CAPTURE_MAX_BYTES = self.original_spot_image_capture_max_bytes
        spot_api.config.SPOT_IMAGE_CAPTURE_LINK_TO_OBSERVATION = self.original_spot_image_capture_link_to_observation
        self.reset_spot_state()

    def reset_spot_state(self) -> None:
        spot_api._reset_spot_image_request_state_for_tests()
        spot_api._reset_spot_diagnostics_request_state_for_tests()
        spot_api._spot_device_request_lock = asyncio.Lock()
        spot_api._spot_poll_lifecycle_lock = asyncio.Lock()
        backend_app._spot_connection_test_lock = asyncio.Lock()
        backend_app._spot_connection_test_next_allowed_at = 0.0
        spot_api._temperature_cache = {"temp": 0.0, "temp_time": 0.0}
        spot_api._internal_temp_cache = {"temp": 0.0, "temp_time": 0.0}
        spot_api._img_last_error = 0.0
        spot_api._img_failure_count = 0
        spot_api._img_last_error_code = None
        spot_api._img_last_error_message = None
        spot_api._img_last_success_at = 0.0
        spot_api._temp_last_error = 0.0
        spot_api._temp_last_error_code = None
        spot_api._temp_last_error_message = None
        spot_api._temp_last_upstream_status = None
        spot_api._temp_last_url = None
        spot_api._temp_last_success_at = 0.0
        spot_api._internal_temp_last_error = 0.0
        spot_api._internal_temp_last_error_code = None
        spot_api._internal_temp_last_error_message = None
        spot_api._internal_temp_last_upstream_status = None
        spot_api._internal_temp_last_url = None
        spot_api._internal_temp_last_success_at = 0.0
        with spot_api._spot_diagnostics_lock:
            spot_api._spot_diagnostics_snapshot = None
            spot_api._spot_diagnostics_last_error_code = None
            spot_api._spot_diagnostics_last_error_message = None
            spot_api._spot_diagnostics_seq = 0
        with spot_api._spot_temperature_snapshot_lock:
            spot_api._spot_service_instance_id = "test-spot-service-instance"
            spot_api._spot_service_started_at = "2026-06-22T00:00:00Z"
            spot_api._spot_poll_seq = 0
            spot_api._spot_observation_seq = 0
            spot_api._spot_temperature_snapshot = None
            spot_api._spot_last_valid_value_at = None
            spot_api._spot_last_valid_value_monotonic = None
            spot_api._spot_temperature_cache_suppressed_until_valid = False
        with spot_api._spot_config_provenance_lock:
            spot_api._spot_config_drift_detected_count = 0
            spot_api._spot_config_active_drift_signature = None
            spot_api._spot_last_configuration_snapshot = None
        spot_api._reset_spot_image_capture_state_for_tests()

    def configure_image_capture(self, log_path: Path, *, mode: str = "all", max_bytes: int = 2_000_000) -> None:
        spot_api.config.LOG_PATH = log_path
        spot_api.config.SPOT_IMAGE_CAPTURE_ENABLED = True
        spot_api.config.SPOT_IMAGE_CAPTURE_MODE = mode
        spot_api.config.SPOT_IMAGE_CAPTURE_PATH = "spot_images"
        spot_api.config.SPOT_IMAGE_CAPTURE_MIN_INTERVAL_SEC = 0.0
        spot_api.config.SPOT_IMAGE_CAPTURE_RETENTION_DAYS = 7
        spot_api.config.SPOT_IMAGE_CAPTURE_MAX_BYTES = max_bytes
        spot_api.config.SPOT_IMAGE_CAPTURE_LINK_TO_OBSERVATION = True

    def read_spot_image_fact_rows(self, log_path: Path) -> list[dict[str, str]]:
        fact_path = log_path / "spot_image_fact.csv"
        if not fact_path.exists():
            return []
        with fact_path.open("r", encoding="utf-8-sig", newline="") as handle:
            return list(csv.DictReader(handle))

    def set_spot_temperature_snapshot(self, **overrides: Any) -> None:
        snapshot: dict[str, Any] = {
            "spot_service_instance_id": "test-spot-service-instance",
            "spot_poll_seq": 7,
            "sample_seq": 70,
            "spot_last_poll_completed_at": "2026-06-29T06:00:00Z",
            "spot_poll_status": "success",
            "spot_raw_validity": "valid_temperature",
            "spot_device_status_code": None,
            "spot_diagnostic_evidence_codes": "[]",
            "signalpc": "55.0",
            "alarmstatus": "0",
            "process_phase_candidate": "production_stable",
            "focus_mm": "6071",
            "low_signal_threshold_pc": "2.0",
            "peak_picker_enabled": "False",
        }
        snapshot.update(overrides)
        with spot_api._spot_temperature_snapshot_lock:
            spot_api._spot_temperature_snapshot = snapshot

    def test_image_fact_cause_requires_explicit_operational_gate_result(self) -> None:
        raw_low_signal = {
            "spot_raw_validity": "invalid_sentinel",
            "spot_device_status_code": "temperature_under_range",
            "spot_diagnostic_evidence_codes": '["alarm_low_signal"]',
        }

        self.assertEqual(_under_range_cause_candidate(raw_low_signal), "unknown")
        self.assertEqual(
            _under_range_cause_candidate(
                {
                    **raw_low_signal,
                    "temperature_under_range_cause_candidate": "low_signal_candidate",
                }
            ),
            "low_signal_candidate",
        )
        self.assertEqual(
            _under_range_cause_candidate(
                {
                    **raw_low_signal,
                    "temperature_under_range_cause_candidate": "target_out_of_fov_candidate",
                }
            ),
            "unknown",
        )

    def test_config_drift_health_counts_transitions_not_poll_repetitions(self) -> None:
        with patch.object(spot_api.config, "SPOT_CONFIG_OPERATOR_VERIFIED", True):
            spot_api._spot_configuration_snapshot()
            spot_api._spot_configuration_snapshot()
            self.assertEqual(
                spot_api.get_spot_observation_fact_health()["config_drift_detected_count"],
                1,
            )

        with patch.object(spot_api.config, "SPOT_CONFIG_OPERATOR_VERIFIED", False):
            spot_api._spot_configuration_snapshot()
        with patch.object(spot_api.config, "SPOT_CONFIG_OPERATOR_VERIFIED", True):
            spot_api._spot_configuration_snapshot()

        self.assertEqual(
            spot_api.get_spot_observation_fact_health()["config_drift_detected_count"],
            2,
        )

    def test_spot_temperature_diagnostics_before_first_poll_are_startup_pending(self) -> None:
        diagnostics: dict[str, Any] = spot_api.get_spot_diagnostics()

        self.assertEqual(diagnostics["spot_service_instance_id"], "test-spot-service-instance")
        self.assertEqual(diagnostics["spot_poll_seq"], 0)
        self.assertEqual(diagnostics["spot_observation_seq"], 0)
        self.assertEqual(diagnostics["spot_poll_status"], "not_attempted")
        self.assertEqual(diagnostics["spot_raw_validity"], "not_received")
        self.assertEqual(diagnostics["spot_source_freshness"], "unknown")
        self.assertEqual(diagnostics["temperature_status_shadow"], "startup_pending")
        self.assertEqual(diagnostics["temperature_value_origin"], "none")
        self.assertIsNone(diagnostics["spot_snapshot_age_ms"])

    async def test_spot_temperature_refresh_success_publishes_shadow_snapshot(self) -> None:
        spot_api.config.SPOT_URL = "http://spot.local/temp"

        async def handler(request: httpx.Request) -> httpx.Response:
            return httpx.Response(200, text="448.5", request=request)

        transport = httpx.MockTransport(handler)
        with patch.object(spot_api.time, "monotonic", return_value=12345.5):
            async with httpx.AsyncClient(transport=transport) as client:
                await spot_api._refresh_spot_temperature(client)
            diagnostics: dict[str, Any] = spot_api.get_spot_diagnostics()
            snapshot = spot_api.get_spot_temperature_poll_snapshot()

        self.assertIsNotNone(snapshot)
        self.assertEqual(snapshot["_spot_last_poll_completed_monotonic"], 12345.5)
        self.assertEqual(diagnostics["spot_last_poll_completed_monotonic"], 12345.5)
        self.assertEqual(diagnostics["spot_snapshot_age_ms"], 0.0)
        self.assertEqual(diagnostics["spot_last_valid_value_monotonic"], 12345.5)
        self.assertEqual(diagnostics["spot_poll_seq"], 1)
        self.assertEqual(diagnostics["spot_observation_seq"], 1)
        self.assertEqual(diagnostics["spot_poll_status"], "success")
        self.assertEqual(diagnostics["spot_raw_validity"], "valid_temperature")
        self.assertEqual(diagnostics["spot_source_freshness"], "fresh")
        self.assertEqual(diagnostics["temperature_status_shadow"], "ok")
        self.assertEqual(diagnostics["temperature_value_origin"], "current_observation")
        self.assertEqual(diagnostics["spot_cache_status"], "fresh")
        self.assertEqual(diagnostics["spot_target_state_observed_shadow"], "present")
        self.assertEqual(diagnostics["spot_target_state_observed_source"], "valid_temperature")
        self.assertEqual(diagnostics["spot_temperature_observed_c"], 448.5)
        self.assertEqual(diagnostics["spot_temperature_effective_c"], 448.5)
        self.assertIsNotNone(diagnostics["spot_last_valid_value_at"])
        self.assertIsNotNone(diagnostics["spot_raw_payload_hash"])

    # Async persistence ownership is tested with real writer Events in test_temperature_fact_queue.py.

    # Async persistence ownership is tested with real writer Events in test_temperature_fact_queue.py.

    async def test_temperature_cache_and_observation_snapshot_publish_atomically(self) -> None:
        spot_api.config.SPOT_URL = "http://spot.local/temp"

        async def first_handler(request: httpx.Request) -> httpx.Response:
            return httpx.Response(200, text="448.5", request=request)

        async def second_handler(request: httpx.Request) -> httpx.Response:
            return httpx.Response(200, text="449.5", request=request)

        async with httpx.AsyncClient(transport=httpx.MockTransport(first_handler)) as client:
            await spot_api._refresh_spot_temperature(client)

        original_publish = spot_api._publish_spot_temperature_snapshot
        interleaved_diagnostics: list[dict[str, Any]] = []

        def observe_before_publish(**kwargs: Any) -> dict[str, Any]:
            interleaved_diagnostics.append(spot_api.get_spot_diagnostics())
            return original_publish(**kwargs)

        with patch.object(spot_api, "_publish_spot_temperature_snapshot", side_effect=observe_before_publish):
            async with httpx.AsyncClient(transport=httpx.MockTransport(second_handler)) as client:
                await spot_api._refresh_spot_temperature(client)

        self.assertEqual(len(interleaved_diagnostics), 1)
        interleaved = interleaved_diagnostics[0]
        self.assertEqual(interleaved["temperature_value_origin"], "current_observation")
        self.assertEqual(interleaved["spot_temperature_observed_c"], 448.5)
        self.assertEqual(interleaved["spot_temperature_effective_c"], 448.5)

        final_diagnostics = spot_api.get_spot_diagnostics()
        self.assertEqual(final_diagnostics["spot_temperature_observed_c"], 449.5)
        self.assertEqual(final_diagnostics["spot_temperature_effective_c"], 449.5)

    async def test_temperature_diagnostics_read_one_cache_snapshot_generation(self) -> None:
        spot_api.config.SPOT_URL = "http://spot.local/temp"

        async def first_handler(request: httpx.Request) -> httpx.Response:
            return httpx.Response(200, text="448.5", request=request)

        async def second_handler(request: httpx.Request) -> httpx.Response:
            return httpx.Response(200, text="449.5", request=request)

        async with httpx.AsyncClient(transport=httpx.MockTransport(first_handler)) as client:
            await spot_api._refresh_spot_temperature(client)

        derive_entered = threading.Event()
        allow_derive = threading.Event()
        original_derive = spot_api.derive_temperature_state
        captured: list[dict[str, Any]] = []
        reader_errors: list[BaseException] = []

        def blocking_derive(input_state: Any) -> Any:
            result = original_derive(input_state)
            derive_entered.set()
            if not allow_derive.wait(timeout=2.0):
                raise TimeoutError("diagnostics read was not released")
            return result

        def read_diagnostics() -> None:
            try:
                captured.append(spot_api.get_spot_diagnostics())
            except BaseException as exc:  # pragma: no cover - asserted below
                reader_errors.append(exc)

        with patch.object(spot_api, "derive_temperature_state", side_effect=blocking_derive):
            reader = threading.Thread(target=read_diagnostics)
            reader.start()
            try:
                self.assertTrue(derive_entered.wait(timeout=1.0))
                async with httpx.AsyncClient(transport=httpx.MockTransport(second_handler)) as client:
                    await spot_api._refresh_spot_temperature(client)
            finally:
                allow_derive.set()
                reader.join(timeout=2.0)

        self.assertFalse(reader.is_alive())
        self.assertEqual(reader_errors, [])
        self.assertEqual(len(captured), 1)
        diagnostics = captured[0]
        self.assertEqual(diagnostics["spot_temperature_observed_c"], 448.5)
        self.assertEqual(diagnostics["spot_temperature_effective_c"], 448.5)

    async def test_verified_no_target_invalidates_previous_temperature_cache(self) -> None:
        spot_api.config.SPOT_URL = "http://spot.local/temp"

        async def success_handler(request: httpx.Request) -> httpx.Response:
            return httpx.Response(200, text="448.5", request=request)

        async def no_target_handler(request: httpx.Request) -> httpx.Response:
            return httpx.Response(200, text="NO_TARGET", request=request)

        with patch.object(spot_api, "_SPOT_VERIFIED_NO_TARGET_VALUES", ("NO_TARGET",)):
            async with httpx.AsyncClient(transport=httpx.MockTransport(success_handler)) as client:
                await spot_api._refresh_spot_temperature(client)
            async with httpx.AsyncClient(transport=httpx.MockTransport(no_target_handler)) as client:
                with self.assertRaises(spot_api.SpotTemperatureFetchError):
                    await spot_api._refresh_spot_temperature(client)

        diagnostics: dict[str, Any] = spot_api.get_spot_diagnostics()

        self.assertEqual(diagnostics["spot_poll_seq"], 2)
        self.assertEqual(diagnostics["spot_observation_seq"], 2)
        self.assertEqual(diagnostics["spot_poll_status"], "success")
        self.assertEqual(diagnostics["spot_raw_validity"], "verified_no_target")
        self.assertEqual(diagnostics["temperature_status_shadow"], "no_target")
        self.assertEqual(diagnostics["spot_cache_status"], "invalidated")
        self.assertEqual(diagnostics["temperature_value_origin"], "none")
        self.assertEqual(diagnostics["spot_target_state_observed_shadow"], "absent")
        self.assertEqual(diagnostics["spot_target_state_observed_source"], "verified_device_code")
        self.assertIsNone(diagnostics["spot_temperature_effective_c"])
        self.assertIsNone(diagnostics["spot_last_valid_value_at"])
        self.assertIsNone(diagnostics["spot_last_valid_value_monotonic"])
        self.assertEqual(spot_api._temperature_cache["temp_time"], 0.0)


    async def test_ametek_under_range_sentinel_publishes_invalid_value_snapshot(self) -> None:
        spot_api.config.SPOT_URL = "http://spot.local/temp"

        async def handler(request: httpx.Request) -> httpx.Response:
            return httpx.Response(200, text="6553.4\r\n", request=request)

        async with httpx.AsyncClient(transport=httpx.MockTransport(handler)) as client:
            with self.assertRaises(spot_api.SpotTemperatureFetchError) as raised:
                await spot_api._refresh_spot_temperature(client)

        error = raised.exception
        diagnostics: dict[str, Any] = spot_api.get_spot_diagnostics()

        self.assertEqual(error.code, "temperature-invalid-sentinel")
        self.assertEqual(error.upstream_status, 200)
        self.assertEqual(diagnostics["spot_poll_status"], "success")
        self.assertEqual(diagnostics["spot_raw_validity"], "invalid_sentinel")
        self.assertEqual(diagnostics["spot_raw_value_text"], "6553.4\r\n")
        self.assertEqual(diagnostics["spot_device_status_code"], "temperature_under_range")
        self.assertIsNone(diagnostics["spot_error_code"])
        self.assertFalse(diagnostics["cache_fallback_allowed"])
        self.assertEqual(diagnostics["temperature_status_shadow"], "invalid_value")
        self.assertEqual(diagnostics["spot_cache_status"], "empty")
        self.assertEqual(diagnostics["temperature_value_origin"], "none")
        self.assertEqual(diagnostics["spot_target_state_observed_shadow"], "unknown")
        self.assertEqual(diagnostics["spot_target_state_observed_source"], "unknown")
        self.assertIsNone(diagnostics["spot_temperature_observed_c"])
        self.assertIsNone(diagnostics["spot_temperature_effective_c"])

    async def test_spot_diagnostics_enrich_under_range_evidence_without_blocking_poll(self) -> None:
        spot_api.config.SPOT_URL = "http://spot.local/output?p=temperature"
        requests: list[str] = []

        async def handler(request: httpx.Request) -> httpx.Response:
            url = str(request.url)
            requests.append(url)
            if url == "http://spot.local/output?p=alarmstatus":
                return httpx.Response(200, text="LOW SIGNAL", request=request)
            if url == "http://spot.local/output?p=signalpc":
                return httpx.Response(200, text="3.2", request=request)
            if url == "http://spot.local/output?p=d1temperature":
                return httpx.Response(200, text="345.7", request=request)
            if url == "http://spot.local/output?p=d2temperature":
                return httpx.Response(200, text="319.1", request=request)
            if url == "http://spot.local/output?p=e1out":
                return httpx.Response(200, text="57", request=request)
            if url == "http://spot.local/output?p=e2out":
                return httpx.Response(200, text="53", request=request)
            if url == "http://spot.local/output?p=itemperature":
                return httpx.Response(200, text="41.2", request=request)
            if url == "http://spot.local/control?p=appnumber":
                return httpx.Response(200, text="7", request=request)
            if url == "http://spot.local/output?p=temperature":
                return httpx.Response(200, text="6553.4", request=request)
            return httpx.Response(404, text="not found", request=request)

        async with httpx.AsyncClient(transport=httpx.MockTransport(handler)) as client:
            await spot_api._refresh_spot_diagnostics_safely(client, spot_api._logger)
            with self.assertRaises(spot_api.SpotTemperatureFetchError):
                await spot_api._refresh_spot_temperature(client)

        diagnostics: dict[str, Any] = spot_api.get_spot_diagnostics()
        fact = spot_api.get_spot_temperature_poll_snapshot()

        self.assertEqual(diagnostics["diagnostics_capture_status"], "async_complete")
        self.assertEqual(diagnostics["diagnostics_upstream_request_count"], 8)
        self.assertEqual(diagnostics["diagnostics_binding_status"], "unbound")
        self.assertEqual(diagnostics["diagnostics_collection_mode"], "async_fact_only")
        self.assertIsNone(diagnostics["diagnostics_source_poll_seq"])
        self.assertEqual(diagnostics["alarmstatus"], "LOW SIGNAL")
        self.assertEqual(diagnostics["signalpc"], "3.2")
        self.assertEqual(
            diagnostics["spot_diagnostic_evidence_codes"],
            '["alarm_low_signal","signalpc_present_comparator_unverified"]',
        )
        self.assertEqual(diagnostics["d1temperature"], "345.7")
        self.assertEqual(diagnostics["d2temperature"], "319.1")
        self.assertEqual(diagnostics["e1out"], "57")
        self.assertEqual(diagnostics["e2out"], "53")
        self.assertEqual(diagnostics["itemperature"], "41.2")
        self.assertEqual(diagnostics["appnumber"], "7")
        self.assertEqual(diagnostics["low_signal_alarm_enabled"], False)
        self.assertEqual(diagnostics["low_signal_threshold_pc"], 2.0)
        self.assertEqual(diagnostics["low_signal_comparator"], "lt")
        self.assertEqual(diagnostics["low_signal_comparator_verified"], False)
        self.assertEqual(diagnostics["spot_app_mode"], "App1: AL E")
        self.assertFalse(diagnostics["config_operator_verified"])
        self.assertEqual(len(diagnostics["spot_config_fingerprint_sha256"]), 64)
        self.assertEqual(diagnostics["device_config_readback_status"], "not_supported")
        self.assertIsNotNone(fact)
        assert fact is not None
        self.assertEqual(fact["diagnostics_capture_status"], "async_complete")
        self.assertEqual(fact["diagnostics_binding_status"], "unbound")
        self.assertEqual(fact["itemperature"], "41.2")
        self.assertIn("http://spot.local/output?p=alarmstatus", requests)
        self.assertIn("http://spot.local/output?p=signalpc", requests)
        self.assertIn("http://spot.local/output?p=d1temperature", requests)
        self.assertIn("http://spot.local/output?p=d2temperature", requests)
        self.assertIn("http://spot.local/output?p=e1out", requests)
        self.assertIn("http://spot.local/output?p=e2out", requests)
        self.assertIn("http://spot.local/output?p=itemperature", requests)
        self.assertIn("http://spot.local/control?p=appnumber", requests)
        self.assertNotIn("http://spot.local/output?p=appnumber", requests)

    async def test_serialized_scheduled_diagnostics_bind_to_next_poll(self) -> None:
        spot_api.config.SPOT_URL = "http://spot.local/output?p=temperature"

        async def handler(request: httpx.Request) -> httpx.Response:
            if str(request.url).endswith("p=temperature"):
                return httpx.Response(200, text="450.0", request=request)
            return httpx.Response(200, text="0", request=request)

        async with httpx.AsyncClient(transport=httpx.MockTransport(handler)) as client:
            await spot_api._refresh_spot_temperature(client, schedule_diagnostics=True)
            first_snapshot = spot_api.get_spot_temperature_poll_snapshot()
            task = spot_api._spot_diagnostics_task
            if task is not None:
                await task
            await spot_api._refresh_spot_temperature(client)

        snapshot = spot_api.get_spot_temperature_poll_snapshot()
        self.assertIsNotNone(first_snapshot)
        assert first_snapshot is not None
        self.assertEqual(first_snapshot["diagnostics_capture_status"], "missing")
        self.assertIsNotNone(snapshot)
        assert snapshot is not None
        self.assertEqual(snapshot["diagnostics_capture_status"], "async_complete")
        self.assertEqual(snapshot["diagnostics_binding_status"], "previous_poll")
        self.assertEqual(snapshot["diagnostics_source_poll_seq"], 1)
        self.assertEqual(snapshot["spot_poll_seq"], 2)
        self.assertRegex(snapshot["diagnostics_snapshot_id"], r":diag:[1-9][0-9]*$")
        self.assertGreaterEqual(float(snapshot["diagnostics_age_ms"]), 0.0)
        captured_monotonic = float(snapshot["_diagnostics_captured_monotonic"])
        with patch.object(spot_api.time, "monotonic", return_value=captured_monotonic + 7.0):
            refreshed = spot_api._build_spot_temperature_snapshot_diagnostics(time.time())
        self.assertEqual(refreshed["diagnostics_age_ms"], "7000.000")

    async def test_diagnostics_scheduler_enforces_the_device_request_budget(self) -> None:
        spot_api.config.SPOT_REFRESH_INTERVAL = 1.0
        context = spot_api.SpotPollContext(
            service_instance_id="test-spot-service-instance",
            poll_seq=1,
            started_at_epoch=time.time(),
            started_monotonic=100.0,
        )
        client = AsyncMock(spec=httpx.AsyncClient)

        with patch.object(
            spot_api,
            "_refresh_spot_diagnostics_safely",
            AsyncMock(),
        ) as refresh_mock:
            with patch.object(spot_api.time, "monotonic", return_value=100.0):
                self.assertTrue(
                    spot_api._schedule_spot_diagnostics_for_poll(client, context)
                )
            first_task = spot_api._spot_diagnostics_task
            assert first_task is not None
            await first_task

            with patch.object(spot_api.time, "monotonic", return_value=109.999):
                self.assertFalse(
                    spot_api._schedule_spot_diagnostics_for_poll(client, context)
                )
            with patch.object(spot_api.time, "monotonic", return_value=110.0):
                self.assertTrue(
                    spot_api._schedule_spot_diagnostics_for_poll(client, context)
                )
            second_task = spot_api._spot_diagnostics_task
            assert second_task is not None
            await second_task

        self.assertEqual(refresh_mock.await_count, 2)
        diagnostics = spot_api.get_spot_diagnostics()
        self.assertEqual(diagnostics["diagnostics_refresh_interval_sec_effective"], 10.0)
        self.assertEqual(diagnostics["diagnostics_sweep_started_count"], 2)
        self.assertEqual(diagnostics["diagnostics_suppressed_poll_count"], 1)
        self.assertEqual(diagnostics["diagnostics_inflight_suppressed_count"], 0)

    async def test_diagnostics_scheduler_does_not_overlap_a_slow_sweep(self) -> None:
        spot_api.config.SPOT_REFRESH_INTERVAL = 1.0
        context = spot_api.SpotPollContext(
            service_instance_id="test-spot-service-instance",
            poll_seq=1,
            started_at_epoch=time.time(),
            started_monotonic=100.0,
        )
        client = AsyncMock(spec=httpx.AsyncClient)
        started = asyncio.Event()
        release = asyncio.Event()

        async def slow_refresh(*_args: object, **_kwargs: object) -> None:
            started.set()
            await release.wait()

        with patch.object(
            spot_api,
            "_refresh_spot_diagnostics_safely",
            side_effect=slow_refresh,
        ) as refresh_mock:
            with patch.object(spot_api.time, "monotonic", return_value=100.0):
                self.assertTrue(
                    spot_api._schedule_spot_diagnostics_for_poll(client, context)
                )
            await started.wait()
            with patch.object(spot_api.time, "monotonic", return_value=120.0):
                self.assertFalse(
                    spot_api._schedule_spot_diagnostics_for_poll(client, context)
                )
            release.set()
            task = spot_api._spot_diagnostics_task
            assert task is not None
            await task

        self.assertEqual(refresh_mock.await_count, 1)
        diagnostics = spot_api.get_spot_diagnostics()
        self.assertEqual(diagnostics["diagnostics_sweep_started_count"], 1)
        self.assertEqual(diagnostics["diagnostics_inflight_suppressed_count"], 1)

    async def test_late_diagnostics_do_not_block_temperature_or_bind_to_next_poll(self) -> None:
        spot_api.config.SPOT_URL = "http://spot.local/output?p=temperature"
        diagnostics_started = asyncio.Event()
        diagnostics_release = asyncio.Event()

        async def handler(request: httpx.Request) -> httpx.Response:
            if str(request.url).endswith("p=temperature"):
                return httpx.Response(200, text="450.0", request=request)
            diagnostics_started.set()
            await diagnostics_release.wait()
            return httpx.Response(200, text="0", request=request)

        async with httpx.AsyncClient(transport=httpx.MockTransport(handler)) as client:
            started = time.perf_counter()
            await spot_api._refresh_spot_temperature(client, schedule_diagnostics=True)
            elapsed = time.perf_counter() - started
            first_snapshot = spot_api.get_spot_temperature_poll_snapshot()
            await asyncio.wait_for(diagnostics_started.wait(), timeout=1.0)
            diagnostics_release.set()
            task = spot_api._spot_diagnostics_task
            assert task is not None
            await task
            await spot_api._refresh_spot_temperature(client)

        self.assertLess(elapsed, 0.1)
        self.assertIsNotNone(first_snapshot)
        assert first_snapshot is not None
        self.assertEqual(first_snapshot["diagnostics_capture_status"], "missing")
        second_snapshot = spot_api.get_spot_temperature_poll_snapshot()
        self.assertIsNotNone(second_snapshot)
        assert second_snapshot is not None
        self.assertEqual(second_snapshot["diagnostics_binding_status"], "previous_poll")
        self.assertEqual(second_snapshot["diagnostics_source_poll_seq"], 1)
        self.assertEqual(second_snapshot["spot_poll_seq"], 2)

    async def test_partial_diagnostics_record_per_field_status(self) -> None:
        spot_api.config.SPOT_URL = "http://spot.local/output?p=temperature"

        async def handler(request: httpx.Request) -> httpx.Response:
            if str(request.url).endswith("p=d1temperature"):
                return httpx.Response(503, text="busy", request=request)
            return httpx.Response(200, text="0", request=request)

        context = spot_api.SpotPollContext(
            service_instance_id="test-spot-service-instance",
            poll_seq=4,
            started_at_epoch=time.time(),
            started_monotonic=time.monotonic(),
        )
        async with httpx.AsyncClient(transport=httpx.MockTransport(handler)) as client:
            await spot_api._refresh_spot_diagnostics(
                client,
                context,
                collection_mode="async_same_poll",
            )

        with spot_api._spot_diagnostics_lock:
            snapshot = dict(spot_api._spot_diagnostics_snapshot or {})
        self.assertEqual(snapshot["diagnostics_capture_status"], "async_partial")
        self.assertEqual(snapshot["diagnostics_source_poll_seq"], 4)
        self.assertEqual(snapshot["diagnostics_field_status"]["d1temperature"], "http_error")
        self.assertIn("d1temperature", snapshot["diagnostics_missing_fields"])

    async def test_parse_failure_preserves_bounded_raw_value_outside_operational_payload(self) -> None:
        spot_api.config.SPOT_URL = "http://spot.local/output?p=temperature"

        async def handler(request: httpx.Request) -> httpx.Response:
            if request.url.params.get("p") == "signalpc":
                return httpx.Response(200, text="6553.4", request=request)
            if request.url.params.get("p") == "appnumber":
                self.assertEqual(request.url.path, "/control")
                return httpx.Response(200, text="7", request=request)
            return httpx.Response(200, text="0", request=request)

        context = spot_api.SpotPollContext(
            service_instance_id="test-spot-service-instance",
            poll_seq=5,
            started_at_epoch=time.time(),
            started_monotonic=time.monotonic(),
        )
        async with httpx.AsyncClient(transport=httpx.MockTransport(handler)) as client:
            await spot_api._refresh_spot_diagnostics(client, context)

        with spot_api._spot_diagnostics_lock:
            snapshot = dict(spot_api._spot_diagnostics_snapshot or {})
        self.assertEqual(snapshot["diagnostics_capture_status"], "async_partial")
        self.assertEqual(snapshot["diagnostics_field_status"]["signalpc"], "parse_error")
        self.assertIn("signalpc", snapshot["diagnostics_missing_fields"])
        self.assertNotIn("signalpc", snapshot)
        self.assertEqual(snapshot["diagnostics_raw_values"]["signalpc"], "6553.4")
        self.assertEqual(snapshot["appnumber"], "7")

    async def test_diagnostic_request_journal_retains_timeout_failures_after_recovery(self) -> None:
        with tempfile.TemporaryDirectory() as temp_dir:
            spot_api.config.LOG_PATH = Path(temp_dir)
            spot_api.config.SPOT_URL = (
                "http://192.0.2.44/output?token=ultra-secret&p=temperature"
            )
            failures_enabled = True

            async def handler(request: httpx.Request) -> httpx.Response:
                field = request.url.params.get("p")
                if failures_enabled and field == "signalpc":
                    raise httpx.ConnectTimeout("contains ultra-secret", request=request)
                if failures_enabled and field == "d1temperature":
                    raise httpx.ReadTimeout("contains device-pass", request=request)
                return httpx.Response(200, text="7", request=request)

            first_context = spot_api.SpotPollContext(
                service_instance_id="test-spot-service-instance",
                poll_seq=40,
                started_at_epoch=time.time(),
                started_monotonic=time.monotonic(),
            )
            second_context = spot_api.SpotPollContext(
                service_instance_id="test-spot-service-instance",
                poll_seq=41,
                started_at_epoch=time.time(),
                started_monotonic=time.monotonic(),
            )
            async with httpx.AsyncClient(transport=httpx.MockTransport(handler)) as client:
                await spot_api._refresh_spot_diagnostics(client, first_context)
                failures_enabled = False
                await spot_api._refresh_spot_diagnostics(client, second_context)
            self.assertTrue(spot_api._get_spot_diagnostic_request_journal().flush())

            diagnostics = spot_api.get_spot_diagnostics()
            journal = diagnostics["diagnostic_request_journal"]
            failure_events = journal["failure_events"]
            by_field = {event["diagnostic_field"]: event for event in failure_events}
            self.assertEqual(journal["failure_count_total"], 2)
            self.assertEqual(by_field["signalpc"]["state"], "timed_out")
            self.assertEqual(by_field["signalpc"]["timeout_phase"], "connect")
            self.assertEqual(by_field["signalpc"]["exception_class"], "ConnectTimeout")
            self.assertEqual(by_field["d1temperature"]["state"], "timed_out")
            self.assertEqual(by_field["d1temperature"]["timeout_phase"], "response")
            self.assertEqual(by_field["d1temperature"]["exception_class"], "ReadTimeout")
            for failure_event in by_field.values():
                self.assertTrue(failure_event["started_at_utc"].endswith("Z"))
                self.assertTrue(failure_event["ended_at_utc"].endswith("Z"))
                self.assertGreaterEqual(failure_event["elapsed_ms"], 0.0)
                self.assertEqual(
                    failure_event["poll_correlation_id"],
                    "test-spot-service-instance:poll:40",
                )
                self.assertTrue(failure_event["snapshot_correlation_id"].endswith(":diag:1"))
                self.assertTrue(failure_event["transport_correlation_id"].startswith("transport:"))
            self.assertEqual(journal["outcome_counts"]["success"], 14)
            self.assertEqual(journal["active_request_count"], 0)

            log_blob = (Path(temp_dir) / SPOT_DIAGNOSTIC_JOURNAL_FILENAME).read_text(encoding="utf-8")
            for secret in (
                "192.0.2.44",
                "ultra-secret",
                "token",
                "contains",
            ):
                self.assertNotIn(secret, log_blob)

    async def test_diagnostic_request_journal_classifies_non_timeout_failures(self) -> None:
        with tempfile.TemporaryDirectory() as temp_dir:
            spot_api.config.LOG_PATH = Path(temp_dir)
            spot_api.config.SPOT_URL = "http://spot.local/output?p=temperature"

            async def handler(request: httpx.Request) -> httpx.Response:
                field = request.url.params.get("p")
                if field == "alarmstatus":
                    return httpx.Response(503, text="unavailable", request=request)
                if field == "signalpc":
                    raise httpx.ConnectError("private transport detail", request=request)
                if field == "d1temperature":
                    return httpx.Response(200, text="", request=request)
                if field == "d2temperature":
                    return httpx.Response(200, text="not-a-number", request=request)
                return httpx.Response(200, text="7", request=request)

            context = spot_api.SpotPollContext(
                service_instance_id="test-spot-service-instance",
                poll_seq=41,
                started_at_epoch=time.time(),
                started_monotonic=time.monotonic(),
            )
            async with httpx.AsyncClient(transport=httpx.MockTransport(handler)) as client:
                await spot_api._refresh_spot_diagnostics(client, context)

            journal = spot_api.get_spot_diagnostics()["diagnostic_request_journal"]
            failures = {
                event["diagnostic_field"]: event for event in journal["failure_events"]
            }
            self.assertEqual(journal["failure_count_total"], 4)
            self.assertEqual(failures["alarmstatus"]["state"], "completed")
            self.assertEqual(failures["alarmstatus"]["outcome"], "http_error")
            self.assertEqual(
                failures["alarmstatus"]["exception_class"],
                "HTTPStatusError",
            )
            self.assertEqual(failures["signalpc"]["state"], "completed")
            self.assertEqual(failures["signalpc"]["outcome"], "transport_error")
            self.assertEqual(failures["signalpc"]["exception_class"], "ConnectError")
            self.assertEqual(failures["d1temperature"]["outcome"], "missing")
            self.assertNotIn("exception_class", failures["d1temperature"])
            self.assertEqual(failures["d2temperature"]["outcome"], "parse_error")
            self.assertNotIn("exception_class", failures["d2temperature"])
            self.assertEqual(journal["outcome_counts"]["success"], 4)
            self.assertEqual(journal["active_request_count"], 0)
            self.assertTrue(
                await asyncio.to_thread(
                    spot_api._close_spot_diagnostic_request_journal
                )
            )

    async def test_diagnostic_request_journal_write_failure_does_not_abort_sweep(self) -> None:
        with tempfile.TemporaryDirectory() as temp_dir:
            spot_api.config.LOG_PATH = Path(temp_dir)
            spot_api.config.SPOT_URL = "http://spot.local/output?p=temperature"
            journal = spot_api._get_spot_diagnostic_request_journal()
            context = spot_api.SpotPollContext(
                service_instance_id="test-spot-service-instance",
                poll_seq=42,
                started_at_epoch=time.time(),
                started_monotonic=time.monotonic(),
            )

            async def handler(request: httpx.Request) -> httpx.Response:
                return httpx.Response(200, text="7", request=request)

            with patch.object(
                journal,
                "_write_event_locked",
                side_effect=PermissionError("private filesystem detail"),
            ):
                async with httpx.AsyncClient(transport=httpx.MockTransport(handler)) as client:
                    await spot_api._refresh_spot_diagnostics(client, context)
                self.assertTrue(journal.flush())

            diagnostics = spot_api.get_spot_diagnostics()
            self.assertEqual(
                spot_api._spot_diagnostics_snapshot["diagnostics_capture_status"],
                "async_complete",
            )
            journal_snapshot = diagnostics["diagnostic_request_journal"]
            self.assertEqual(journal_snapshot["write_failure_count"], 24)
            self.assertEqual(journal_snapshot["last_write_error_class"], "PermissionError")
            self.assertEqual(journal_snapshot["outcome_counts"]["success"], 8)
            self.assertEqual(journal_snapshot["active_request_count"], 0)

    async def test_diagnostic_request_journal_file_io_runs_off_event_loop_thread(self) -> None:
        with tempfile.TemporaryDirectory() as temp_dir:
            spot_api.config.LOG_PATH = Path(temp_dir)
            spot_api.config.SPOT_URL = "http://spot.local/output?p=temperature"
            journal = spot_api._get_spot_diagnostic_request_journal()
            event_loop_thread = threading.get_ident()
            writer_threads: list[int] = []
            original_write = journal._write_event_locked

            def record_writer_thread(event: Mapping[str, object]) -> None:
                writer_threads.append(threading.get_ident())
                original_write(event)

            context = spot_api.SpotPollContext(
                service_instance_id="test-spot-service-instance",
                poll_seq=43,
                started_at_epoch=time.time(),
                started_monotonic=time.monotonic(),
            )

            async def handler(request: httpx.Request) -> httpx.Response:
                return httpx.Response(200, text="7", request=request)

            with patch.object(journal, "_write_event_locked", side_effect=record_writer_thread):
                async with httpx.AsyncClient(transport=httpx.MockTransport(handler)) as client:
                    await spot_api._refresh_spot_diagnostics(client, context)
                self.assertTrue(journal.flush())

            self.assertEqual(len(writer_threads), 24)
            self.assertTrue(all(thread_id != event_loop_thread for thread_id in writer_threads))

    async def test_diagnostic_journal_recovery_initialization_runs_off_event_loop(self) -> None:
        with tempfile.TemporaryDirectory() as temp_dir:
            spot_api.config.LOG_PATH = Path(temp_dir)
            spot_api.config.SPOT_URL = "http://spot.local/output?p=temperature"
            original_journal = SpotDiagnosticRequestJournal
            constructor_threads: list[int] = []
            event_loop_thread = threading.get_ident()
            heartbeat_ticks = 0

            def slow_constructor(*args: object, **kwargs: object) -> SpotDiagnosticRequestJournal:
                constructor_threads.append(threading.get_ident())
                time.sleep(0.05)
                return original_journal(*args, **kwargs)

            async def heartbeat() -> None:
                nonlocal heartbeat_ticks
                for _ in range(20):
                    heartbeat_ticks += 1
                    await asyncio.sleep(0.005)

            async def handler(request: httpx.Request) -> httpx.Response:
                return httpx.Response(200, text="7", request=request)

            context = spot_api.SpotPollContext(
                service_instance_id=str(uuid4()),
                poll_seq=44,
                started_at_epoch=time.time(),
                started_monotonic=time.monotonic(),
            )
            with patch.object(spot_api, "SpotDiagnosticRequestJournal", side_effect=slow_constructor):
                async with httpx.AsyncClient(transport=httpx.MockTransport(handler)) as client:
                    await asyncio.gather(
                        spot_api._refresh_spot_diagnostics(client, context),
                        heartbeat(),
                    )

            self.assertEqual(len(constructor_threads), 1)
            self.assertNotEqual(constructor_threads[0], event_loop_thread)
            self.assertEqual(heartbeat_ticks, 20)

    async def test_slow_diagnostic_journal_writer_does_not_hold_device_lock(self) -> None:
        with tempfile.TemporaryDirectory() as temp_dir:
            spot_api.config.LOG_PATH = Path(temp_dir)
            spot_api.config.SPOT_URL = "http://spot.local/output?p=temperature"
            journal = await asyncio.to_thread(spot_api._get_spot_diagnostic_request_journal)
            writer_started = threading.Event()
            release_writer = threading.Event()
            request_started = asyncio.Event()
            original_write = journal._write_event_locked

            def slow_write(event: Mapping[str, object]) -> None:
                writer_started.set()
                release_writer.wait(timeout=2.0)
                original_write(event)

            async def handler(request: httpx.Request) -> httpx.Response:
                request_started.set()
                return httpx.Response(200, text="7", request=request)

            context = spot_api.SpotPollContext(
                service_instance_id=str(uuid4()),
                poll_seq=45,
                started_at_epoch=time.time(),
                started_monotonic=time.monotonic(),
            )
            with patch.object(journal, "_write_event_locked", side_effect=slow_write):
                async with httpx.AsyncClient(transport=httpx.MockTransport(handler)) as client:
                    task = asyncio.create_task(spot_api._refresh_spot_diagnostics(client, context))
                    self.assertTrue(await asyncio.to_thread(writer_started.wait, 1.0))
                    await asyncio.wait_for(request_started.wait(), timeout=0.5)
                    release_writer.set()
                    await task
                self.assertTrue(journal.flush())

    def test_diagnostic_journal_queue_saturation_is_nonblocking_and_observable(
        self,
    ) -> None:
        with tempfile.TemporaryDirectory() as temp_dir:
            writer_started = threading.Event()
            release_writer = threading.Event()
            journal = SpotDiagnosticRequestJournal(
                Path(temp_dir) / SPOT_DIAGNOSTIC_JOURNAL_FILENAME,
                persist_queue_limit=1,
            )
            original_write = journal._write_event_locked

            def blocking_write(event: Mapping[str, object]) -> None:
                writer_started.set()
                release_writer.wait(timeout=2.0)
                original_write(event)

            with patch.object(
                journal,
                "_write_event_locked",
                side_effect=blocking_write,
            ):
                context = journal.queue_request(
                    snapshot_correlation_id=f"{uuid4()}:diag:1",
                    poll_correlation_id=f"{uuid4()}:poll:1",
                    diagnostic_field="signalpc",
                    api_route="/output",
                )
                self.assertTrue(writer_started.wait(timeout=1.0))
                journal.mark_running(context)
                started = time.monotonic()
                journal.mark_timed_out(
                    context,
                    exception=TimeoutError("private timeout detail"),
                    timeout_phase="response",
                )
                elapsed = time.monotonic() - started
                saturated = journal.snapshot()

                self.assertLess(elapsed, 0.1)
                self.assertEqual(saturated["persist_queue_drop_count"], 0)
                self.assertEqual(saturated["routine_drop_count"], 0)
                self.assertEqual(saturated["successful_terminal_drop_count"], 0)
                self.assertEqual(saturated["failure_terminal_drop_count"], 0)
                self.assertEqual(saturated["pending_persist_count"], 3)
                self.assertEqual(saturated["failure_count_total"], 1)
                self.assertEqual(
                    saturated["failure_events"][0]["state"],
                    "timed_out",
                )

                release_writer.set()
                self.assertTrue(journal.flush(timeout_sec=1.0))
                self.assertTrue(journal.close(timeout_sec=1.0))
                recovered = SpotDiagnosticRequestJournal(
                    Path(temp_dir) / SPOT_DIAGNOSTIC_JOURNAL_FILENAME,
                    persist_queue_limit=1,
                )
                recovered_snapshot = recovered.snapshot()
                self.assertEqual(recovered_snapshot["failure_count_retained"], 1)
                self.assertEqual(
                    recovered_snapshot["failure_events"][0]["state"],
                    "timed_out",
                )
                self.assertTrue(recovered.close(timeout_sec=1.0))

    def test_queue_saturation_preserves_success_terminal_across_restart(self) -> None:
        with tempfile.TemporaryDirectory() as temp_dir:
            log_path = Path(temp_dir) / SPOT_DIAGNOSTIC_JOURNAL_FILENAME
            writer_started = threading.Event()
            release_writer = threading.Event()
            journal = SpotDiagnosticRequestJournal(
                log_path,
                persist_queue_limit=1,
            )
            original_write = journal._write_event_locked

            def blocking_write(event: Mapping[str, object]) -> None:
                writer_started.set()
                release_writer.wait(timeout=2.0)
                original_write(event)

            with patch.object(
                journal,
                "_write_event_locked",
                side_effect=blocking_write,
            ):
                context = journal.queue_request(
                    snapshot_correlation_id=f"{uuid4()}:diag:1",
                    poll_correlation_id=f"{uuid4()}:poll:1",
                    diagnostic_field="signalpc",
                    api_route="/output",
                )
                self.assertTrue(writer_started.wait(timeout=1.0))
                journal.mark_running(context)
                journal.mark_completed(context, outcome="success")
                saturated = journal.snapshot()
                self.assertEqual(saturated["persist_queue_drop_count"], 1)
                self.assertEqual(saturated["routine_drop_count"], 1)
                self.assertEqual(saturated["successful_terminal_drop_count"], 0)
                self.assertEqual(saturated["failure_terminal_drop_count"], 0)
                self.assertEqual(saturated["pending_persist_count"], 2)
                release_writer.set()
                self.assertTrue(journal.close(timeout_sec=1.0))

            recovered = SpotDiagnosticRequestJournal(
                log_path,
                persist_queue_limit=1,
            )
            snapshot = recovered.snapshot()
            self.assertEqual(snapshot["recovered_incomplete_request_count"], 0)
            self.assertEqual(snapshot["failure_count_retained"], 0)
            self.assertEqual(snapshot["outcome_counts"]["success"], 1)
            self.assertTrue(recovered.close(timeout_sec=1.0))

    def test_failure_reserve_survives_success_terminal_saturation_and_restart(
        self,
    ) -> None:
        with tempfile.TemporaryDirectory() as temp_dir:
            log_path = Path(temp_dir) / SPOT_DIAGNOSTIC_JOURNAL_FILENAME
            writer_started = threading.Event()
            release_writer = threading.Event()
            journal = SpotDiagnosticRequestJournal(
                log_path,
                persist_queue_limit=3,
                failure_persist_queue_reserve=3,
            )
            original_write = journal._write_event_locked

            def blocking_write(event: Mapping[str, object]) -> None:
                writer_started.set()
                release_writer.wait(timeout=2.0)
                original_write(event)

            def queue(index: int) -> SpotDiagnosticRequestContext:
                return journal.queue_request(
                    snapshot_correlation_id=f"{uuid4()}:diag:{index}",
                    poll_correlation_id=f"{uuid4()}:poll:{index}",
                    diagnostic_field="signalpc",
                    api_route="/output",
                )

            with patch.object(
                journal,
                "_write_event_locked",
                side_effect=blocking_write,
            ):
                for index in range(1, 4):
                    success = queue(index)
                    if index == 1:
                        self.assertTrue(writer_started.wait(timeout=1.0))
                    journal.mark_completed(success, outcome="success")

                timed_out = queue(4)
                journal.mark_running(timed_out)
                journal.mark_timed_out(
                    timed_out,
                    exception=TimeoutError("private timeout detail"),
                    timeout_phase="response",
                )
                cancelled = queue(5)
                journal.mark_running(cancelled)
                journal.mark_cancelled(
                    cancelled,
                    exception=asyncio.CancelledError(),
                )
                failed = queue(6)
                journal.mark_running(failed)
                journal.mark_completed(
                    failed,
                    outcome="transport_error",
                    exception=ConnectionError("private failure detail"),
                )

                saturated = journal.snapshot()
                self.assertGreater(saturated["routine_drop_count"], 0)
                self.assertEqual(saturated["successful_terminal_drop_count"], 0)
                self.assertEqual(saturated["failure_terminal_drop_count"], 0)
                self.assertEqual(saturated["pending_persist_count"], 7)

                release_writer.set()
                self.assertTrue(journal.flush(timeout_sec=1.0))
                self.assertTrue(journal.close(timeout_sec=1.0))

            recovered = SpotDiagnosticRequestJournal(
                log_path,
                persist_queue_limit=3,
                failure_persist_queue_reserve=3,
            )
            snapshot = recovered.snapshot()
            self.assertEqual(snapshot["recovered_incomplete_request_count"], 0)
            self.assertEqual(snapshot["outcome_counts"]["success"], 3)
            self.assertEqual(snapshot["failure_count_retained"], 3)
            expected_correlations = {
                context.request_id: (
                    context.snapshot_correlation_id,
                    context.poll_correlation_id,
                    context.transport_correlation_id,
                )
                for context in (timed_out, cancelled, failed)
            }
            recovered_correlations = {
                event["request_id"]: (
                    event["snapshot_correlation_id"],
                    event["poll_correlation_id"],
                    event["transport_correlation_id"],
                )
                for event in snapshot["failure_events"]
            }
            self.assertEqual(recovered_correlations, expected_correlations)
            failure_rows = [
                json.loads(line)
                for line in recovered._failure_log_path.read_text(
                    encoding="utf-8"
                ).splitlines()
            ]
            self.assertEqual(
                {row["request_id"] for row in failure_rows},
                set(expected_correlations),
            )
            self.assertTrue(recovered.close(timeout_sec=1.0))

    def test_failure_terminal_drop_makes_closeout_fail_closed(self) -> None:
        with tempfile.TemporaryDirectory() as temp_dir:
            log_path = Path(temp_dir) / SPOT_DIAGNOSTIC_JOURNAL_FILENAME
            writer_started = threading.Event()
            release_writer = threading.Event()
            journal = SpotDiagnosticRequestJournal(
                log_path,
                persist_queue_limit=1,
                failure_persist_queue_reserve=1,
            )
            original_write = journal._write_event_locked

            def blocking_write(event: Mapping[str, object]) -> None:
                writer_started.set()
                release_writer.wait(timeout=2.0)
                original_write(event)

            def queue(index: int) -> SpotDiagnosticRequestContext:
                return journal.queue_request(
                    snapshot_correlation_id=f"{uuid4()}:diag:{index}",
                    poll_correlation_id=f"{uuid4()}:poll:{index}",
                    diagnostic_field="signalpc",
                    api_route="/output",
                )

            with patch.object(
                journal,
                "_write_event_locked",
                side_effect=blocking_write,
            ):
                success = queue(1)
                self.assertTrue(writer_started.wait(timeout=1.0))
                journal.mark_completed(success, outcome="success")

                retained_failure = queue(2)
                journal.mark_timed_out(
                    retained_failure,
                    exception=TimeoutError("private retained timeout"),
                    timeout_phase="response",
                )
                dropped_failure = queue(3)
                journal.mark_cancelled(
                    dropped_failure,
                    exception=asyncio.CancelledError(),
                )

                saturated = journal.snapshot()
                self.assertEqual(saturated["successful_terminal_drop_count"], 0)
                self.assertEqual(saturated["failure_terminal_drop_count"], 1)
                self.assertEqual(saturated["failure_count_total"], 2)
                release_writer.set()
                self.assertFalse(journal.close(timeout_sec=1.0))
                self.assertFalse(journal._writer_thread.is_alive())

            recovered = SpotDiagnosticRequestJournal(
                log_path,
                persist_queue_limit=1,
                failure_persist_queue_reserve=1,
            )
            snapshot = recovered.snapshot()
            self.assertEqual(snapshot["failure_count_retained"], 1)
            self.assertEqual(
                snapshot["failure_events"][0]["request_id"],
                retained_failure.request_id,
            )
            self.assertNotEqual(
                snapshot["failure_events"][0]["request_id"],
                dropped_failure.request_id,
            )
            self.assertTrue(recovered.close(timeout_sec=1.0))

    def test_failure_sink_error_still_persists_terminal_to_main_journal(self) -> None:
        with tempfile.TemporaryDirectory() as temp_dir:
            log_path = Path(temp_dir) / SPOT_DIAGNOSTIC_JOURNAL_FILENAME
            journal = SpotDiagnosticRequestJournal(log_path)
            original_write = journal._write_line_to_retained_log

            def fail_dedicated_sink(path: Path, line: bytes) -> None:
                if path == journal._failure_log_path:
                    raise PermissionError("dedicated failure sink unavailable")
                original_write(path, line)

            with patch.object(
                journal,
                "_write_line_to_retained_log",
                side_effect=fail_dedicated_sink,
            ):
                context = journal.queue_request(
                    snapshot_correlation_id=f"{uuid4()}:diag:1",
                    poll_correlation_id=f"{uuid4()}:poll:1",
                    diagnostic_field="signalpc",
                    api_route="/output",
                )
                journal.mark_running(context)
                journal.mark_timed_out(
                    context,
                    exception=TimeoutError("private timeout"),
                    timeout_phase="response",
                )
                self.assertTrue(journal.close(timeout_sec=1.0))

            self.assertEqual(journal.snapshot()["write_failure_count"], 1)
            recovered = SpotDiagnosticRequestJournal(log_path)
            failure = recovered.snapshot()["failure_events"][0]
            self.assertEqual(failure["state"], "timed_out")
            self.assertEqual(failure["timeout_phase"], "response")
            self.assertTrue(recovered.close())

    def test_main_sink_error_still_persists_terminal_to_failure_journal(self) -> None:
        with tempfile.TemporaryDirectory() as temp_dir:
            log_path = Path(temp_dir) / SPOT_DIAGNOSTIC_JOURNAL_FILENAME
            journal = SpotDiagnosticRequestJournal(log_path)
            original_write = journal._write_line_to_retained_log

            def fail_main_sink(path: Path, line: bytes) -> None:
                if path == log_path:
                    raise PermissionError("main lifecycle sink unavailable")
                original_write(path, line)

            with patch.object(
                journal,
                "_write_line_to_retained_log",
                side_effect=fail_main_sink,
            ):
                context = journal.queue_request(
                    snapshot_correlation_id=f"{uuid4()}:diag:1",
                    poll_correlation_id=f"{uuid4()}:poll:1",
                    diagnostic_field="signalpc",
                    api_route="/output",
                )
                journal.mark_timed_out(
                    context,
                    exception=TimeoutError("private timeout"),
                    timeout_phase="connect",
                )
                self.assertTrue(journal.close(timeout_sec=1.0))

            self.assertGreaterEqual(journal.snapshot()["write_failure_count"], 1)
            recovered = SpotDiagnosticRequestJournal(log_path)
            failure = recovered.snapshot()["failure_events"][0]
            self.assertEqual(failure["state"], "timed_out")
            self.assertEqual(failure["timeout_phase"], "connect")
            self.assertTrue(recovered.close())

    def test_diagnostic_journal_close_timeout_retains_handle_and_is_retryable(
        self,
    ) -> None:
        with tempfile.TemporaryDirectory() as temp_dir:
            spot_api.config.LOG_PATH = Path(temp_dir)
            writer_started = threading.Event()
            release_writer = threading.Event()
            journal = spot_api._get_spot_diagnostic_request_journal()
            original_write = journal._write_event_locked

            def blocking_write(event: Mapping[str, object]) -> None:
                writer_started.set()
                release_writer.wait(timeout=2.0)
                original_write(event)

            with patch.object(
                journal,
                "_write_event_locked",
                side_effect=blocking_write,
            ):
                journal.queue_request(
                    snapshot_correlation_id=f"{uuid4()}:diag:1",
                    poll_correlation_id=f"{uuid4()}:poll:1",
                    diagnostic_field="signalpc",
                    api_route="/output",
                )
                self.assertTrue(writer_started.wait(timeout=1.0))
                self.assertFalse(
                    spot_api.stop_spot_diagnostic_request_journal(
                        timeout_sec=0.01
                    )
                )
                self.assertIs(spot_api._spot_diagnostic_journal, journal)
                self.assertEqual(
                    spot_api.get_spot_diagnostics()["diagnostic_request_journal"][
                        "pending_persist_count"
                    ],
                    1,
                )

                release_writer.set()
                self.assertTrue(
                    spot_api.stop_spot_diagnostic_request_journal(
                        timeout_sec=1.0
                    )
                )

            self.assertIsNone(spot_api._spot_diagnostic_journal)
            with patch.object(
                spot_api,
                "SpotDiagnosticRequestJournal",
                side_effect=AssertionError("journal must not be recreated"),
            ):
                frozen = spot_api.get_spot_diagnostics()[
                    "diagnostic_request_journal"
                ]
            self.assertEqual(frozen["pending_persist_count"], 0)

    def test_diagnostic_journal_path_change_retains_handle_when_drain_times_out(
        self,
    ) -> None:
        with tempfile.TemporaryDirectory() as first_dir, tempfile.TemporaryDirectory() as second_dir:
            spot_api.config.LOG_PATH = Path(first_dir)
            journal = spot_api._get_spot_diagnostic_request_journal()
            spot_api.config.LOG_PATH = Path(second_dir)
            with (
                patch.object(journal, "close", return_value=False),
                patch.object(
                    spot_api,
                    "SpotDiagnosticRequestJournal",
                    side_effect=AssertionError("new writer must not start"),
                ),
            ):
                with self.assertRaisesRegex(
                    RuntimeError,
                    "path change drain timed out",
                ):
                    spot_api._get_spot_diagnostic_request_journal()

            self.assertIs(spot_api._spot_diagnostic_journal, journal)
            self.assertEqual(
                spot_api._spot_diagnostic_journal_path,
                Path(first_dir) / SPOT_DIAGNOSTIC_JOURNAL_FILENAME,
            )
            self.assertTrue(
                spot_api._close_spot_diagnostic_request_journal(
                    timeout_sec=1.0
                )
            )

    def test_diagnostic_journal_path_change_timeout_cannot_return_closed_handle(
        self,
    ) -> None:
        with tempfile.TemporaryDirectory() as first_dir, tempfile.TemporaryDirectory() as second_dir:
            first_path = Path(first_dir)
            spot_api.config.LOG_PATH = first_path
            journal = spot_api._get_spot_diagnostic_request_journal()
            spot_api.config.LOG_PATH = Path(second_dir)

            def fail_first_close(*, timeout_sec: float = 2.0) -> bool:
                del timeout_sec
                with journal._lock:
                    journal._accepting_persistence = False
                return False

            with patch.object(journal, "close", side_effect=fail_first_close):
                with self.assertRaisesRegex(
                    RuntimeError,
                    "path change drain timed out",
                ):
                    spot_api._get_spot_diagnostic_request_journal()

            spot_api.config.LOG_PATH = first_path
            replacement = spot_api._get_spot_diagnostic_request_journal()
            self.assertIsNot(replacement, journal)
            self.assertTrue(replacement.snapshot()["accepting_persistence"])
            self.assertTrue(journal.close(timeout_sec=1.0))

    def test_diagnostic_journal_path_change_constructor_failure_can_rollback(
        self,
    ) -> None:
        with tempfile.TemporaryDirectory() as first_dir, tempfile.TemporaryDirectory() as second_dir:
            first_path = Path(first_dir)
            spot_api.config.LOG_PATH = first_path
            original_journal = spot_api._get_spot_diagnostic_request_journal()
            spot_api.config.LOG_PATH = Path(second_dir)
            with patch.object(
                spot_api,
                "SpotDiagnosticRequestJournal",
                side_effect=PermissionError("private path detail"),
            ):
                with self.assertRaises(PermissionError):
                    spot_api._get_spot_diagnostic_request_journal()

            self.assertIsNone(spot_api._spot_diagnostic_journal)
            self.assertIsNone(spot_api._spot_diagnostic_journal_path)
            spot_api.config.LOG_PATH = first_path
            replacement = spot_api._get_spot_diagnostic_request_journal()
            self.assertIsNot(replacement, original_journal)
            context = replacement.queue_request(
                snapshot_correlation_id=f"{uuid4()}:diag:1",
                poll_correlation_id=f"{uuid4()}:poll:1",
                diagnostic_field="signalpc",
                api_route="/output",
            )
            replacement.mark_completed(context, outcome="success")
            self.assertTrue(replacement.close(timeout_sec=1.0))
            self.assertTrue(
                (
                    first_path / SPOT_DIAGNOSTIC_JOURNAL_FILENAME
                ).read_text(encoding="utf-8").strip()
            )

    def test_diagnostic_journal_path_change_waits_for_active_failure_lifecycle(
        self,
    ) -> None:
        with tempfile.TemporaryDirectory() as first_dir, tempfile.TemporaryDirectory() as second_dir:
            spot_api.config.LOG_PATH = Path(first_dir)
            journal = spot_api._get_spot_diagnostic_request_journal()
            context = journal.queue_request(
                snapshot_correlation_id=f"{uuid4()}:diag:1",
                poll_correlation_id=f"{uuid4()}:poll:1",
                diagnostic_field="signalpc",
                api_route="/output",
            )
            journal.mark_running(context)

            spot_api.config.LOG_PATH = Path(second_dir)
            with self.assertRaisesRegex(RuntimeError, "has active requests"):
                spot_api._get_spot_diagnostic_request_journal()
            self.assertIs(spot_api._spot_diagnostic_journal, journal)

            journal.mark_timed_out(
                context,
                exception=TimeoutError("private live-swap timeout"),
                timeout_phase="response",
            )
            replacement = spot_api._get_spot_diagnostic_request_journal()
            self.assertIsNot(replacement, journal)

            recovered_old = SpotDiagnosticRequestJournal(
                Path(first_dir) / SPOT_DIAGNOSTIC_JOURNAL_FILENAME
            )
            old_snapshot = recovered_old.snapshot()
            self.assertEqual(old_snapshot["failure_count_retained"], 1)
            self.assertEqual(old_snapshot["failure_events"][0]["state"], "timed_out")
            self.assertTrue(recovered_old.close())

    async def test_diagnostic_journal_path_change_cannot_race_first_registration(
        self,
    ) -> None:
        with tempfile.TemporaryDirectory() as first_dir, tempfile.TemporaryDirectory() as second_dir:
            spot_api.config.LOG_PATH = Path(first_dir)
            acquired = threading.Event()
            release_acquire = threading.Event()
            journal_holder: dict[str, SpotDiagnosticRequestJournal] = {}
            original_acquire = spot_api._acquire_spot_diagnostic_request_journal

            def acquire_and_pause() -> SpotDiagnosticRequestJournal:
                journal = original_acquire()
                journal_holder["journal"] = journal
                acquired.set()
                if not release_acquire.wait(timeout=2.0):
                    raise TimeoutError("test did not release journal acquisition")
                return journal

            async def handler(request: httpx.Request) -> httpx.Response:
                del request
                return httpx.Response(200, text="1")

            try:
                with patch.object(
                    spot_api,
                    "_acquire_spot_diagnostic_request_journal",
                    side_effect=acquire_and_pause,
                ):
                    async with httpx.AsyncClient(
                        transport=httpx.MockTransport(handler)
                    ) as client:
                        refresh_task = asyncio.create_task(
                            spot_api._refresh_spot_diagnostics(client)
                        )
                        self.assertTrue(
                            await asyncio.to_thread(acquired.wait, 1.0)
                        )
                        spot_api.config.LOG_PATH = Path(second_dir)
                        with self.assertRaisesRegex(RuntimeError, "has active requests"):
                            await asyncio.to_thread(
                                spot_api._get_spot_diagnostic_request_journal
                            )
                        release_acquire.set()
                        await refresh_task
            finally:
                release_acquire.set()

            journal = journal_holder["journal"]
            self.assertTrue(journal.flush(timeout_sec=1.0))
            snapshot = journal.snapshot()
            self.assertEqual(snapshot["active_request_count"], 0)
            self.assertEqual(snapshot["outcome_counts"]["success"], 8)
            persisted_events = [
                json.loads(line)
                for line in (
                    Path(first_dir) / SPOT_DIAGNOSTIC_JOURNAL_FILENAME
                ).read_text(encoding="utf-8").splitlines()
            ]
            self.assertEqual(persisted_events[-1]["state"], "completed")
            replacement = spot_api._get_spot_diagnostic_request_journal()
            self.assertIsNot(replacement, journal)

    async def test_diagnostic_journal_acquire_cancellation_releases_lease(
        self,
    ) -> None:
        with tempfile.TemporaryDirectory() as temp_dir:
            spot_api.config.LOG_PATH = Path(temp_dir)
            acquired = threading.Event()
            release_acquire = threading.Event()
            original_acquire = spot_api._acquire_spot_diagnostic_request_journal

            def acquire_then_pause() -> SpotDiagnosticRequestJournal:
                journal = original_acquire()
                acquired.set()
                if not release_acquire.wait(timeout=2.0):
                    raise TimeoutError("test did not release journal acquisition")
                return journal

            with patch.object(
                spot_api,
                "_acquire_spot_diagnostic_request_journal",
                side_effect=acquire_then_pause,
            ):
                async with httpx.AsyncClient(
                    transport=httpx.MockTransport(
                        lambda request: httpx.Response(200, text="1", request=request)
                    )
                ) as client:
                    refresh_task = asyncio.create_task(
                        spot_api._refresh_spot_diagnostics(client)
                    )
                    self.assertTrue(await asyncio.to_thread(acquired.wait, 1.0))
                    refresh_task.cancel()
                    await asyncio.sleep(0)
                    self.assertFalse(refresh_task.done())
                    release_acquire.set()
                    with self.assertRaises(asyncio.CancelledError):
                        await refresh_task

            self.assertEqual(spot_api._spot_diagnostic_journal_lease_count, 0)
            self.assertTrue(
                spot_api.stop_spot_diagnostic_request_journal(timeout_sec=1.0)
            )

    def test_diagnostic_timeout_phase_covers_httpx_and_guarded_transport_variants(self) -> None:
        request = httpx.Request("GET", "http://spot.local/output?p=signalpc")
        cases = (
            (httpx.ConnectTimeout("connect", request=request), "connect"),
            (httpx.ReadTimeout("read", request=request), "response"),
            (httpx.WriteTimeout("write", request=request), "write"),
            (httpx.PoolTimeout("pool", request=request), "pool"),
            (httpx.TimeoutException("generic", request=request), "unknown"),
        )
        for exception, expected_phase in cases:
            with self.subTest(exception=exception.__class__.__name__):
                self.assertEqual(spot_api._diagnostic_timeout_phase(exception), expected_phase)

        try:
            raise httpx.ConnectTimeout("wrapped", request=request) from spot_api.SpotTransportConnectTimeout(
                "guarded connect"
            )
        except httpx.ConnectTimeout as wrapped:
            journal = SpotDiagnosticRequestJournal(Path("unused-diagnostic-journal.jsonl"))
            with patch.object(journal, "_write_event_locked"):
                request_context = journal.queue_request(
                    snapshot_correlation_id="service:diag:1",
                    poll_correlation_id="service:poll:1",
                    diagnostic_field="signalpc",
                    api_route="/output",
                )
                journal.mark_running(request_context)
                journal.mark_timed_out(
                    request_context,
                    exception=wrapped,
                    timeout_phase=spot_api._diagnostic_timeout_phase(wrapped),
                )
                self.assertTrue(journal.close())
            event = journal.snapshot()["failure_events"][0]
            self.assertEqual(event["timeout_phase"], "connect")
            self.assertEqual(event["exception_class"], "ConnectTimeout")
            self.assertEqual(event["cause_exception_class"], "SpotTransportConnectTimeout")

    async def test_diagnostic_request_journal_records_queued_cancellation(self) -> None:
        with tempfile.TemporaryDirectory() as temp_dir:
            spot_api.config.LOG_PATH = Path(temp_dir)
            spot_api.config.SPOT_URL = "http://spot.local/output?p=temperature"
            client = AsyncMock(spec=httpx.AsyncClient)
            context = spot_api.SpotPollContext(
                service_instance_id="test-spot-service-instance",
                poll_seq=42,
                started_at_epoch=time.time(),
                started_monotonic=time.monotonic(),
            )
            await asyncio.to_thread(spot_api._get_spot_diagnostic_request_journal)
            await spot_api._spot_device_request_lock.acquire()
            try:
                task = asyncio.create_task(spot_api._refresh_spot_diagnostics(client, context))
                for _ in range(100):
                    if spot_api._get_spot_diagnostic_request_journal().snapshot()[
                        "active_request_count"
                    ] == 1:
                        break
                    await asyncio.sleep(0.001)
                else:
                    self.fail("diagnostic request did not reach queued state")
                task.cancel()
                with self.assertRaises(asyncio.CancelledError):
                    await task
            finally:
                spot_api._spot_device_request_lock.release()

            journal = spot_api.get_spot_diagnostics()["diagnostic_request_journal"]
            self.assertEqual(journal["state_counts"]["queued"], 1)
            self.assertEqual(journal["state_counts"]["running"], 0)
            self.assertEqual(journal["state_counts"]["cancelled"], 1)
            self.assertEqual(journal["active_request_count"], 0)
            cancelled = journal["failure_events"][0]
            self.assertEqual(cancelled["diagnostic_field"], "alarmstatus")
            self.assertEqual(cancelled["exception_class"], "CancelledError")
            client.request.assert_not_awaited()
            self.assertTrue(await asyncio.to_thread(spot_api._close_spot_diagnostic_request_journal))

    async def test_diagnostic_request_journal_records_running_cancellation(self) -> None:
        with tempfile.TemporaryDirectory() as temp_dir:
            spot_api.config.LOG_PATH = Path(temp_dir)
            spot_api.config.SPOT_URL = "http://spot.local/output?p=temperature"
            request_started = asyncio.Event()

            async def handler(request: httpx.Request) -> httpx.Response:
                request_started.set()
                await asyncio.Event().wait()
                return httpx.Response(200, text="0", request=request)

            context = spot_api.SpotPollContext(
                service_instance_id="test-spot-service-instance",
                poll_seq=43,
                started_at_epoch=time.time(),
                started_monotonic=time.monotonic(),
            )
            async with httpx.AsyncClient(transport=httpx.MockTransport(handler)) as client:
                task = asyncio.create_task(spot_api._refresh_spot_diagnostics(client, context))
                await asyncio.wait_for(request_started.wait(), timeout=1.0)
                task.cancel()
                with self.assertRaises(asyncio.CancelledError):
                    await task

            journal = spot_api.get_spot_diagnostics()["diagnostic_request_journal"]
            self.assertEqual(journal["state_counts"]["queued"], 1)
            self.assertEqual(journal["state_counts"]["running"], 1)
            self.assertEqual(journal["state_counts"]["cancelled"], 1)
            self.assertEqual(journal["active_request_count"], 0)
            self.assertTrue(await asyncio.to_thread(spot_api._close_spot_diagnostic_request_journal))

    async def test_guarded_diagnostic_transport_carries_journal_correlation_ids(self) -> None:
        with tempfile.TemporaryDirectory() as temp_dir:
            spot_api.config.LOG_PATH = Path(temp_dir)
            spot_api.config.SPOT_URL = "http://spot.local/output?p=temperature"
            transport = FakeSpotHttpTransport()
            spot_api._spot_http_transport = transport
            context = spot_api.SpotPollContext(
                service_instance_id="test-spot-service-instance",
                poll_seq=44,
                started_at_epoch=time.time(),
                started_monotonic=time.monotonic(),
            )

            await spot_api._refresh_spot_diagnostics(AsyncMock(spec=httpx.AsyncClient), context)

            diagnostic_requests = [
                request
                for request in transport.requests
                if request.kind == spot_api.SpotRequestKind.DIAGNOSTIC
            ]
            correlation_ids = {request.correlation_id for request in diagnostic_requests}
            self.assertEqual(len(diagnostic_requests), 8)
            self.assertNotIn(None, correlation_ids)
            self.assertEqual(len(correlation_ids), 8)
            journal = spot_api.get_spot_diagnostics()["diagnostic_request_journal"]
            completed_events = [
                event for event in journal["recent_events"] if event["state"] == "completed"
            ]
            completed_ids = {
                event["transport_correlation_id"]
                for event in completed_events
            }
            self.assertEqual(correlation_ids, completed_ids)
            self.assertEqual(
                {event["snapshot_correlation_id"] for event in completed_events},
                {"test-spot-service-instance:diag:1"},
            )
            self.assertEqual(
                {event["poll_correlation_id"] for event in completed_events},
                {"test-spot-service-instance:poll:44"},
            )
            routes_by_field = {
                event["diagnostic_field"]: event["api_route"] for event in completed_events
            }
            self.assertEqual(routes_by_field["appnumber"], "/control")
            self.assertTrue(
                all(
                    route == "/output"
                    for field, route in routes_by_field.items()
                    if field != "appnumber"
                )
            )
            self.assertTrue(
                await asyncio.to_thread(
                    spot_api._close_spot_diagnostic_request_journal
                )
            )

    async def test_serialized_diagnostics_failure_does_not_change_temperature_poll_status(self) -> None:
        spot_api.config.SPOT_URL = "http://spot.local/output?p=temperature"

        async def handler(request: httpx.Request) -> httpx.Response:
            if str(request.url).endswith("p=temperature"):
                await asyncio.sleep(0.02)
                return httpx.Response(200, text="450.0", request=request)
            raise httpx.ConnectError("diagnostics unavailable", request=request)

        async with httpx.AsyncClient(transport=httpx.MockTransport(handler)) as client:
            await spot_api._refresh_spot_temperature(client, schedule_diagnostics=True)
            task = spot_api._spot_diagnostics_task
            if task is not None:
                await task

        snapshot = spot_api.get_spot_temperature_poll_snapshot()
        self.assertIsNotNone(snapshot)
        assert snapshot is not None
        self.assertEqual(snapshot["spot_poll_status"], "success")
        self.assertEqual(snapshot["spot_raw_validity"], "valid_temperature")
        self.assertEqual(snapshot["diagnostics_capture_status"], "missing")
        self.assertEqual(snapshot["diagnostics_binding_status"], "missing")
        with spot_api._spot_diagnostics_lock:
            diagnostics = dict(spot_api._spot_diagnostics_snapshot or {})
        self.assertEqual(diagnostics["diagnostics_capture_status"], "error")
        self.assertEqual(diagnostics["diagnostics_source_poll_seq"], snapshot["spot_poll_seq"])
        self.assertTrue(
            all(
                status == "http_error"
                for status in diagnostics["diagnostics_field_status"].values()
            )
        )

    async def test_ametek_over_range_sentinel_uses_invalid_sentinel_error(self) -> None:
        async def handler(request: httpx.Request) -> httpx.Response:
            return httpx.Response(200, text="6553.50", request=request)

        async with httpx.AsyncClient(transport=httpx.MockTransport(handler)) as client:
            with self.assertRaises(spot_api.SpotTemperatureFetchError) as raised:
                await spot_api._request_spot_temperature(client, "http://spot.local/temp")

        self.assertEqual(raised.exception.code, "temperature-invalid-sentinel")
        self.assertEqual(raised.exception.upstream_status, 200)
        self.assertIsNotNone(raised.exception.raw_classification)
        assert raised.exception.raw_classification is not None
        self.assertEqual(raised.exception.raw_classification.raw_validity.value, "invalid_sentinel")
        self.assertEqual(raised.exception.raw_classification.device_status_code, "temperature_over_range")

    async def test_spot_temperature_http_error_with_body_publishes_not_evaluated_snapshot(self) -> None:
        spot_api.config.SPOT_URL = "http://spot.local/temp"

        async def handler(request: httpx.Request) -> httpx.Response:
            return httpx.Response(503, text="busy", request=request)

        transport = httpx.MockTransport(handler)
        async with httpx.AsyncClient(transport=transport) as client:
            with self.assertRaises(spot_api.SpotTemperatureFetchError):
                await spot_api._refresh_spot_temperature(client)

        diagnostics: dict[str, Any] = spot_api.get_spot_diagnostics()

        self.assertEqual(diagnostics["spot_poll_seq"], 1)
        self.assertEqual(diagnostics["spot_observation_seq"], 1)
        self.assertEqual(diagnostics["spot_poll_status"], "http_error")
        self.assertEqual(diagnostics["spot_raw_validity"], "not_evaluated")
        self.assertTrue(diagnostics["cache_fallback_allowed"])
        self.assertEqual(diagnostics["spot_http_status_code"], 503)
        self.assertEqual(diagnostics["spot_response_content_length"], 4)
        self.assertIsNotNone(diagnostics["spot_raw_payload_hash"])
        self.assertEqual(diagnostics["temperature_status_shadow"], "source_error")
        self.assertEqual(diagnostics["spot_cache_status"], "empty")
        self.assertEqual(diagnostics["temperature_value_origin"], "none")
        self.assertIsNone(diagnostics["spot_temperature_observed_c"])
        self.assertIsNone(diagnostics["spot_temperature_effective_c"])

    async def test_stale_success_snapshot_suppresses_ttl_cache(self) -> None:
        spot_api.config.SPOT_URL = "http://spot.local/temp"
        spot_api.config.SPOT_REFRESH_INTERVAL = 0.5

        async def handler(request: httpx.Request) -> httpx.Response:
            return httpx.Response(200, text="450.0", request=request)

        transport = httpx.MockTransport(handler)
        async with httpx.AsyncClient(transport=transport) as client:
            await spot_api._refresh_spot_temperature(client)

        stale_epoch = time.time() - 2.0
        stale_monotonic = time.monotonic() - 2.0
        spot_api._temperature_cache["temp_time"] = stale_epoch
        with spot_api._spot_temperature_snapshot_lock:
            assert spot_api._spot_temperature_snapshot is not None
            spot_api._spot_temperature_snapshot["_spot_last_poll_completed_at_epoch"] = stale_epoch
            spot_api._spot_temperature_snapshot["_spot_last_poll_completed_monotonic"] = stale_monotonic
            spot_api._spot_last_valid_value_at = stale_epoch

        diagnostics: dict[str, Any] = spot_api.get_spot_diagnostics()

        self.assertEqual(diagnostics["spot_source_freshness"], "stale")
        self.assertEqual(diagnostics["temperature_status_shadow"], "unknown_missing")
        self.assertEqual(diagnostics["temperature_value_origin"], "none")
        self.assertEqual(diagnostics["spot_cache_status"], "available_not_used")
        self.assertIsNone(diagnostics["spot_temperature_effective_c"])
        self.assertIsNotNone(diagnostics["spot_last_valid_value_monotonic"])
        self.assertEqual(diagnostics["spot_target_state_observed_shadow"], "unknown")
        self.assertGreater(float(diagnostics["spot_snapshot_age_ms"]), 1500.0)

    async def test_stale_transport_failure_snapshot_reuses_ttl_cache(self) -> None:
        spot_api.config.SPOT_URL = "http://spot.local/temp"
        spot_api.config.SPOT_REFRESH_INTERVAL = 0.5

        async def success_handler(request: httpx.Request) -> httpx.Response:
            return httpx.Response(200, text="450.0", request=request)

        async def timeout_handler(request: httpx.Request) -> httpx.Response:
            raise httpx.ReadTimeout("timeout", request=request)

        async with httpx.AsyncClient(transport=httpx.MockTransport(success_handler)) as client:
            await spot_api._refresh_spot_temperature(client)
        async with httpx.AsyncClient(transport=httpx.MockTransport(timeout_handler)) as client:
            with self.assertRaises(spot_api.SpotTemperatureFetchError):
                await spot_api._refresh_spot_temperature(client)

        stale_epoch = time.time() - 2.0
        stale_monotonic = time.monotonic() - 2.0
        spot_api._temperature_cache["temp_time"] = stale_epoch
        with spot_api._spot_temperature_snapshot_lock:
            assert spot_api._spot_temperature_snapshot is not None
            spot_api._spot_temperature_snapshot["_spot_last_poll_completed_at_epoch"] = stale_epoch
            spot_api._spot_temperature_snapshot["_spot_last_poll_completed_monotonic"] = stale_monotonic

        diagnostics: dict[str, Any] = spot_api.get_spot_diagnostics()

        self.assertEqual(diagnostics["spot_source_freshness"], "stale")
        self.assertEqual(diagnostics["spot_poll_status"], "timeout")
        self.assertTrue(diagnostics["cache_fallback_allowed"])
        self.assertEqual(diagnostics["temperature_status_shadow"], "ok")
        self.assertEqual(diagnostics["temperature_value_origin"], "cached_observation")
        self.assertEqual(diagnostics["spot_cache_status"], "reused")
        self.assertEqual(diagnostics["spot_temperature_effective_c"], 450.0)
        self.assertEqual(diagnostics["spot_target_state_observed_shadow"], "unknown")

    async def test_invalid_sentinel_suppresses_pre_sentinel_cache_until_next_valid_temperature(self) -> None:
        spot_api.config.SPOT_URL = "http://spot.local/temp"

        async def valid_500_handler(request: httpx.Request) -> httpx.Response:
            return httpx.Response(200, text="500.0", request=request)

        async def sentinel_handler(request: httpx.Request) -> httpx.Response:
            return httpx.Response(200, text="6553.4", request=request)

        async def timeout_handler(request: httpx.Request) -> httpx.Response:
            raise httpx.ReadTimeout("timeout", request=request)

        async def valid_510_handler(request: httpx.Request) -> httpx.Response:
            return httpx.Response(200, text="510.0", request=request)

        async with httpx.AsyncClient(transport=httpx.MockTransport(valid_500_handler)) as client:
            await spot_api._refresh_spot_temperature(client)
        async with httpx.AsyncClient(transport=httpx.MockTransport(sentinel_handler)) as client:
            with self.assertRaises(spot_api.SpotTemperatureFetchError):
                await spot_api._refresh_spot_temperature(client)
        async with httpx.AsyncClient(transport=httpx.MockTransport(timeout_handler)) as client:
            with self.assertRaises(spot_api.SpotTemperatureFetchError):
                await spot_api._refresh_spot_temperature(client)

        diagnostics: dict[str, Any] = spot_api.get_spot_diagnostics()

        self.assertEqual(diagnostics["spot_poll_status"], "timeout")
        self.assertEqual(diagnostics["spot_raw_validity"], "not_received")
        self.assertFalse(diagnostics["cache_fallback_allowed"])
        self.assertEqual(diagnostics["temperature_status_shadow"], "source_error")
        self.assertEqual(diagnostics["temperature_value_origin"], "none")
        self.assertEqual(diagnostics["spot_cache_status"], "available_not_used")
        self.assertIsNone(diagnostics["spot_temperature_effective_c"])

        async with httpx.AsyncClient(transport=httpx.MockTransport(valid_510_handler)) as client:
            await spot_api._refresh_spot_temperature(client)
        async with httpx.AsyncClient(transport=httpx.MockTransport(timeout_handler)) as client:
            with self.assertRaises(spot_api.SpotTemperatureFetchError):
                await spot_api._refresh_spot_temperature(client)

        diagnostics = spot_api.get_spot_diagnostics()

        self.assertEqual(diagnostics["spot_poll_status"], "timeout")
        self.assertTrue(diagnostics["cache_fallback_allowed"])
        self.assertEqual(diagnostics["temperature_value_origin"], "cached_observation")
        self.assertEqual(diagnostics["spot_cache_status"], "reused")
        self.assertEqual(diagnostics["spot_temperature_effective_c"], 510.0)
        self.assertIsNotNone(diagnostics["spot_last_valid_value_monotonic"])

    async def test_temperature_timeout_diagnostics_have_non_empty_message_and_status(self) -> None:
        async def handler(request: httpx.Request) -> httpx.Response:
            raise httpx.ReadTimeout("", request=request)

        transport = httpx.MockTransport(handler)
        async with httpx.AsyncClient(transport=transport) as client:
            with self.assertRaises(spot_api.SpotTemperatureFetchError) as raised:
                await spot_api._request_spot_temperature(client, "http://spot.local/temp")

        error = raised.exception
        spot_api._record_temperature_error(error.code, str(error), error.temp_url, error.upstream_status)

        diagnostics: dict[str, Any] = spot_api.get_spot_diagnostics()

        self.assertEqual(error.code, "temperature-upstream-timeout")
        self.assertIn("ReadTimeout", str(error))
        self.assertEqual(diagnostics["temperature_cache_status"], "error")
        self.assertEqual(diagnostics["temperature_last_error_code"], "temperature-upstream-timeout")
        self.assertTrue(diagnostics["temperature_last_error_message"])
        self.assertEqual(diagnostics["temperature_last_url"], "http://spot.local/temp")

    async def test_temperature_parse_error_includes_body_and_status(self) -> None:
        async def handler(request: httpx.Request) -> httpx.Response:
            return httpx.Response(200, text="not-a-number", request=request)

        transport = httpx.MockTransport(handler)
        async with httpx.AsyncClient(transport=transport) as client:
            with self.assertRaises(spot_api.SpotTemperatureFetchError) as raised:
                await spot_api._request_spot_temperature(client, "http://spot.local/temp")

        error = raised.exception

        self.assertEqual(error.code, "temperature-parse-error")
        self.assertEqual(error.upstream_status, 200)
        self.assertIn("not-a-number", str(error))
        self.assertIn("http://spot.local/temp", str(error))

    async def test_internal_temperature_refresh_parses_and_caches_itemperature(self) -> None:
        spot_api.config.SPOT_INTERNAL_TEMPERATURE_URL = "http://spot.local/output?p=itemperature"
        requests: list[str] = []

        async def handler(request: httpx.Request) -> httpx.Response:
            requests.append(str(request.url))
            return httpx.Response(200, text="41.25", request=request)

        transport = httpx.MockTransport(handler)
        async with httpx.AsyncClient(transport=transport) as client:
            await spot_api._refresh_spot_internal_temperature(client)

        diagnostics: dict[str, Any] = spot_api.get_spot_internal_temperature_diagnostics()

        self.assertEqual(requests, ["http://spot.local/output?p=itemperature"])
        self.assertEqual(spot_api._internal_temp_cache["temp"], 41.25)
        self.assertGreater(float(spot_api._internal_temp_cache["temp_time"]), 0.0)
        self.assertEqual(diagnostics["internal_temperature"], 41.25)
        self.assertEqual(diagnostics["internal_temperature_cache_status"], "ok")
        self.assertEqual(diagnostics["internal_temperature_last_url"], "http://spot.local/output?p=itemperature")

    async def test_image_timeout_diagnostics_include_url_and_error_type(self) -> None:
        async def handler(request: httpx.Request) -> httpx.Response:
            raise httpx.ReadTimeout("", request=request)

        transport = httpx.MockTransport(handler)
        async with httpx.AsyncClient(transport=transport) as client:
            with self.assertRaises(spot_api.SpotImageFetchError) as raised:
                await spot_api._request_spot_image(client, "http://spot.local/image.jpg")

        error = raised.exception

        self.assertEqual(error.code, "upstream-timeout")
        self.assertIn("http://spot.local/image.jpg", str(error))
        self.assertIn("ReadTimeout", str(error))
        self.assertEqual(error.transport_error_type, "ReadTimeout")
        self.assertIsNotNone(error.request_elapsed_ms)
        self.assertGreaterEqual(float(error.request_elapsed_ms), 0.0)

    async def test_image_request_uses_image_specific_connect_timeout(self) -> None:
        image_bytes = _jpeg_bytes("image-data")
        request_timeouts: list[dict[str, float]] = []

        async def handler(request: httpx.Request) -> httpx.Response:
            request_timeouts.append(dict(request.extensions["timeout"]))
            return httpx.Response(200, content=image_bytes, request=request)

        transport = httpx.MockTransport(handler)
        client_timeout = httpx.Timeout(connect=0.1, read=0.1, write=0.1, pool=0.1)
        async with httpx.AsyncClient(transport=transport, timeout=client_timeout) as client:
            data = await spot_api._request_spot_image(client, "http://spot.local/image.jpg")

        self.assertEqual(data, image_bytes)
        self.assertEqual(len(request_timeouts), 1)
        self.assertEqual(request_timeouts[0]["connect"], 2.0)
        self.assertEqual(request_timeouts[0]["read"], 5.0)
        self.assertEqual(request_timeouts[0]["write"], 1.0)
        self.assertEqual(request_timeouts[0]["pool"], 5.0)

    async def test_image_empty_body_diagnostics_include_url_and_status(self) -> None:
        async def handler(request: httpx.Request) -> httpx.Response:
            return httpx.Response(200, content=b"", request=request)

        transport = httpx.MockTransport(handler)
        async with httpx.AsyncClient(transport=transport) as client:
            with self.assertRaises(spot_api.SpotImageFetchError) as raised:
                await spot_api._request_spot_image(client, "http://spot.local/image.jpg")

        error = raised.exception

        self.assertEqual(error.code, "empty-body")
        self.assertEqual(error.upstream_status, 200)
        self.assertIn("http://spot.local/image.jpg", str(error))

    async def test_image_text_html_response_with_body_is_accepted(self) -> None:
        image_bytes = _jpeg_bytes("image-data")

        async def handler(request: httpx.Request) -> httpx.Response:
            return httpx.Response(
                200,
                content=image_bytes,
                headers={"Content-Type": "text/html"},
                request=request,
            )

        transport = httpx.MockTransport(handler)
        async with httpx.AsyncClient(transport=transport) as client:
            data = await spot_api._request_spot_image(client, "http://spot.local/image.jpg")

        self.assertEqual(data, image_bytes)

    async def test_image_html_payload_is_rejected(self) -> None:
        html_body = b"<!doctype html><html><body>not an image</body></html>"

        async def handler(request: httpx.Request) -> httpx.Response:
            return httpx.Response(
                200,
                content=html_body,
                headers={"Content-Type": "text/html"},
                request=request,
            )

        transport = httpx.MockTransport(handler)
        async with httpx.AsyncClient(transport=transport) as client:
            with self.assertRaises(spot_api.SpotImageFetchError) as raised:
                await spot_api._request_spot_image(client, "http://spot.local/image.ssi")

        error = raised.exception

        self.assertEqual(error.code, "invalid-image-html")
        self.assertEqual(error.upstream_status, 200)
        self.assertIn("content_type=text/html", str(error))
        self.assertIn("not an image", str(error))

    async def test_marker_wrapped_non_jpeg_payload_is_rejected(self) -> None:
        invalid_body = b"\xff\xd8not-a-decodable-jpeg\xff\xd9"

        async def handler(request: httpx.Request) -> httpx.Response:
            return httpx.Response(
                200,
                content=invalid_body,
                headers={"Content-Type": "image/jpeg"},
                request=request,
            )

        transport = httpx.MockTransport(handler)
        async with httpx.AsyncClient(transport=transport) as client:
            with self.assertRaises(spot_api.SpotImageFetchError) as raised:
                await spot_api._request_spot_image(client, "http://spot.local/image.jpg")

        self.assertEqual(raised.exception.code, "invalid-image-payload")
        self.assertEqual(raised.exception.upstream_status, 200)

    async def test_image_http_401_is_rejected_with_http_error(self) -> None:
        async def handler(request: httpx.Request) -> httpx.Response:
            return httpx.Response(401, text="auth required", request=request)

        transport = httpx.MockTransport(handler)
        async with httpx.AsyncClient(transport=transport) as client:
            with self.assertRaises(spot_api.SpotImageFetchError) as raised:
                await spot_api._request_spot_image(client, "http://spot.local/image.jpg")

        error = raised.exception

        self.assertEqual(error.code, "upstream-http-error")
        self.assertEqual(error.upstream_status, 401)
        self.assertIn("HTTP 401", str(error))

    async def test_image_http_403_is_rejected_with_http_error(self) -> None:
        async def handler(request: httpx.Request) -> httpx.Response:
            return httpx.Response(403, text="forbidden", request=request)

        transport = httpx.MockTransport(handler)
        async with httpx.AsyncClient(transport=transport) as client:
            with self.assertRaises(spot_api.SpotImageFetchError) as raised:
                await spot_api._request_spot_image(client, "http://spot.local/image.jpg")

        error = raised.exception

        self.assertEqual(error.code, "upstream-http-error")
        self.assertEqual(error.upstream_status, 403)
        self.assertIn("HTTP 403", str(error))

    async def test_request_stats_call_next_exception_keeps_original_error_and_counts_500(self) -> None:
        from backend import app as backend_app
        from starlette.requests import Request as StarletteRequest

        request = StarletteRequest(
            {
                "type": "http",
                "method": "GET",
                "path": "/boom",
                "headers": [],
                "client": ("testclient", 50000),
                "scheme": "http",
                "server": ("testserver", 80),
                "query_string": b"",
            }
        )
        original_total_requests = backend_app._stats_total_requests
        original_error_count = backend_app._stats_error_count

        async def raise_runtime_error(_: object) -> None:
            raise RuntimeError("boom")

        with self.assertRaisesRegex(RuntimeError, "boom"):
            await backend_app.record_request_stats(request, raise_runtime_error)

        self.assertEqual(backend_app._stats_total_requests, original_total_requests + 1)
        self.assertEqual(backend_app._stats_error_count, original_error_count + 1)
        self.assertEqual(backend_app._stats_last_status, 500)

    async def test_request_stats_records_generic_api_5xx_route_status_and_type(self) -> None:
        from backend import app as backend_app
        from starlette.requests import Request as StarletteRequest
        from starlette.responses import Response as StarletteResponse

        request = StarletteRequest(
            {
                "type": "http",
                "method": "POST",
                "path": "/api/memory/export/open-file",
                "headers": [],
                "client": ("testclient", 50000),
                "scheme": "http",
                "server": ("testserver", 80),
                "query_string": b"",
            }
        )
        record_mock: Mock = Mock()

        async def return_service_unavailable(_: object) -> StarletteResponse:
            return StarletteResponse(status_code=503)

        with patch.object(backend_app.observability_service, "record_error", record_mock):
            response = await backend_app.record_request_stats(request, return_service_unavailable)

        self.assertEqual(response.status_code, 503)
        record_mock.assert_called_once_with(
            "api",
            "HTTP 503",
            path="/api/memory/export/open-file",
            status_code=503,
            error_type="http_5xx",
        )

    def test_stats_response_includes_performance_contract_version_and_thresholds(self) -> None:
        from backend import app as backend_app

        client = TestClient(backend_app.app, raise_server_exceptions=False)
        try:
            response = client.get("/stats")
        finally:
            client.close()

        self.assertEqual(response.status_code, 200)
        payload = response.json()
        self.assertEqual(payload["performance_contract_version"], "1.0")
        self.assertEqual(payload["thresholds"]["operational"]["health_latency_ms"]["target"], 50)
        self.assertEqual(payload["thresholds"]["regression_budget"]["timing_warning_ratio"], 1.2)
        self.assertEqual(payload["thresholds"]["resource_growth"]["minimum_sample_count"], 48)
        self.assertIn("total_requests", payload)
        self.assertIn("avg_latency_ms", payload)
        self.assertIn("error_count", payload)
        self.assertIn("polling", payload)

    def test_error_summary_groups_source_type_status_path_and_repeat(self) -> None:
        from backend.Observability.service import ObservabilityService

        service = ObservabilityService(window_sec=60.0, max_requests=100, max_errors=20)

        service.record_error(
            "spot_image",
            "SPOT image upstream failure",
            path="/api/spot/image.jpg",
            status_code=502,
            error_type="upstream-timeout",
        )
        service.record_error(
            "spot_image",
            "SPOT image upstream failure",
            path="/api/spot/image.jpg",
            status_code=502,
            error_type="upstream-timeout",
        )

        summary = service.get_error_summary()

        self.assertEqual(summary["queue_size"], 1)
        self.assertEqual(summary["repeat_total"], 2)
        self.assertEqual(summary["source_repeat_counts"]["spot_image"], 2)
        self.assertEqual(summary["type_counts"]["upstream-timeout"], 2)
        self.assertEqual(summary["status_counts"]["502"], 2)
        self.assertEqual(summary["path_counts"]["/api/spot/image.jpg"], 2)
        self.assertEqual(summary["route_status_counts"]["/api/spot/image.jpg 502"], 2)

    def test_error_log_message_includes_sanitized_route_status_and_type(self) -> None:
        from backend.Observability.service import ObservabilityService

        service = ObservabilityService(window_sec=60.0, max_requests=100, max_errors=20)

        with self.assertLogs("SmartFactoryLoggerV2", level="ERROR") as captured:
            service.record_error(
                "api",
                "HTTP 503",
                path="/api/memory/export/open-file",
                status_code=503,
                error_type="http_5xx",
            )

        self.assertIn(
            "Observability error recorded source=api status=503 type=http_5xx path=/api/memory/export/open-file",
            "\n".join(captured.output),
        )

    async def test_control_shutdown_drains_image_writer_before_final_manifest(self) -> None:
        from backend import app as backend_app

        with tempfile.TemporaryDirectory() as temp_dir:
            log_path = Path(temp_dir)
            self.configure_image_capture(log_path, mode="all")
            spot_api.config.SPOT_IP = "spot.local"
            self.set_spot_temperature_snapshot(
                spot_poll_seq=43,
                _spot_last_poll_completed_at_epoch=time.time(),
            )
            image_bytes = _jpeg_bytes("control-shutdown-drain")
            write_started = threading.Event()
            release_write = threading.Event()
            original_write_capture = SpotImageCaptureWriter.write_capture

            def delayed_write_capture(writer: SpotImageCaptureWriter, *args: Any, **kwargs: Any) -> dict[str, str]:
                write_started.set()
                release_write.wait(timeout=1.0)
                return original_write_capture(writer, *args, **kwargs)

            class FinalManifestLogger:
                final_manifest: dict[str, Any] | None = None

                def stop(
                    self,
                    *,
                    timeout_sec: float | None = None,
                    finalize_spot_image_manifest: bool = True,
                    finalize_spot_observation_manifest: bool = True,
                ) -> bool:
                    del finalize_spot_observation_manifest
                    if not finalize_spot_image_manifest:
                        return True
                    service = CSVLoggerService()
                    service.fallback_log_dir = log_path
                    service.apply_config(log_path=log_path, auto_save=True, csv_v2_enabled=True)
                    final_path = service.write_spot_image_fact_final_manifest(log_path)
                    self.final_manifest = json.loads(final_path.read_text(encoding="utf-8"))
                    return True

            final_manifest_logger = FinalManifestLogger()

            with (
                patch.object(SpotImageCaptureWriter, "write_capture", delayed_write_capture),
                patch.object(spot_api, "_request_spot_image", AsyncMock(return_value=image_bytes)),
            ):
                await spot_api.fetch_image_async()
                self.assertTrue(write_started.wait(timeout=1.0))

                release_thread = threading.Thread(target=lambda: (time.sleep(0.05), release_write.set()))
                release_thread.start()
                with (
                    patch.object(backend_app, "logger_service", final_manifest_logger),
                    patch.object(backend_app.plc_service, "stop", Mock(return_value=True)),
                    patch.object(backend_app.comm_metrics_logger_service, "stop", Mock(return_value=True)),
                    patch.object(backend_app.memory_service, "stop", Mock(return_value=True)),
                    patch.object(backend_app.config_sync_agent, "stop", Mock(return_value=True)),
                    patch.object(backend_app.config_watch_service, "stop", Mock(return_value=True)),
                ):
                    shutdown_status = backend_app._stop_services_for_control_shutdown(
                        observation_fact_drained=True
                    )
                release_thread.join(timeout=1.0)

            rows = self.read_spot_image_fact_rows(log_path)
            fact_path = log_path / "spot_image_fact.csv"
            fact_sha = hashlib.sha256(fact_path.read_bytes()).hexdigest()

        self.assertTrue(shutdown_status["spot_image_capture_drained"])
        self.assertEqual(len(rows), 1)
        self.assertIsNotNone(final_manifest_logger.final_manifest)
        self.assertEqual(final_manifest_logger.final_manifest["row_count"], 1)
        self.assertEqual(final_manifest_logger.final_manifest["sha256"], fact_sha)

    async def test_lifespan_shutdown_drains_image_writer_before_final_manifest(self) -> None:
        from backend import app as backend_app

        with tempfile.TemporaryDirectory() as temp_dir:
            log_path = Path(temp_dir)
            self.configure_image_capture(log_path, mode="all")
            spot_api.config.SPOT_IP = "spot.local"
            self.set_spot_temperature_snapshot(
                spot_poll_seq=44,
                _spot_last_poll_completed_at_epoch=time.time(),
            )
            image_bytes = _jpeg_bytes("lifespan-shutdown-drain")
            write_started = threading.Event()
            release_write = threading.Event()
            original_write_capture = SpotImageCaptureWriter.write_capture

            def delayed_write_capture(
                writer: SpotImageCaptureWriter,
                *args: Any,
                **kwargs: Any,
            ) -> dict[str, str]:
                write_started.set()
                release_write.wait(timeout=1.0)
                return original_write_capture(writer, *args, **kwargs)

            class FinalManifestLogger:
                final_manifest: dict[str, Any] | None = None
                finalize_requested: bool | None = None

                def start(self) -> None:
                    return None

                def stop(
                    self,
                    *,
                    timeout_sec: float | None = None,
                    finalize_spot_image_manifest: bool = True,
                    finalize_spot_observation_manifest: bool = True,
                ) -> bool:
                    del finalize_spot_observation_manifest
                    self.finalize_requested = finalize_spot_image_manifest
                    if not finalize_spot_image_manifest:
                        return True
                    service = CSVLoggerService()
                    service.fallback_log_dir = log_path
                    service.apply_config(
                        log_path=log_path,
                        auto_save=True,
                        csv_v2_enabled=True,
                    )
                    final_path = service.write_spot_image_fact_final_manifest(log_path)
                    self.final_manifest = json.loads(
                        final_path.read_text(encoding="utf-8")
                    )
                    return True

            async def stop_poll_without_waiting_for_capture() -> bool:
                spot_api.stop_spot_image_capture_writer(timeout_sec=0.0)
                return True

            final_manifest_logger = FinalManifestLogger()

            with (
                patch.object(
                    SpotImageCaptureWriter,
                    "write_capture",
                    delayed_write_capture,
                ),
                patch.object(
                    spot_api,
                    "_request_spot_image",
                    AsyncMock(return_value=image_bytes),
                ),
                patch.object(
                    backend_app,
                    "acquire_single_instance_lock",
                    return_value=True,
                ),
                patch.object(backend_app, "release_single_instance_lock"),
                patch.object(backend_app, "_run_lifespan_start_stage"),
                patch.object(backend_app, "_start_backend_access_log_thread"),
                patch.object(
                    backend_app.spot_control,
                    "start_spot_poll_loop",
                    new=AsyncMock(),
                ),
                patch.object(
                    backend_app.spot_control,
                    "stop_spot_poll_loop",
                    side_effect=stop_poll_without_waiting_for_capture,
                ),
                patch.object(backend_app, "logger_service", final_manifest_logger),
                patch.object(
                    backend_app.comm_metrics_logger_service,
                    "stop",
                    Mock(return_value=True),
                ),
                patch.object(
                    backend_app.memory_service,
                    "stop",
                    Mock(return_value=True),
                ),
                patch.object(
                    backend_app.plc_service,
                    "stop",
                    Mock(return_value=True),
                ),
                patch.object(
                    backend_app.config_sync_agent,
                    "stop",
                    Mock(return_value=True),
                ),
                patch.object(
                    backend_app.config_watch_service,
                    "stop",
                    Mock(return_value=True),
                ),
            ):
                async with backend_app.lifespan(backend_app.app):
                    await spot_api.fetch_image_async()
                    self.assertTrue(write_started.wait(timeout=1.0))
                    release_thread = threading.Thread(
                        target=lambda: (
                            time.sleep(0.05),
                            release_write.set(),
                        )
                    )
                    release_thread.start()
                release_thread.join(timeout=1.0)

            rows = self.read_spot_image_fact_rows(log_path)
            fact_path = log_path / "spot_image_fact.csv"
            fact_sha = hashlib.sha256(fact_path.read_bytes()).hexdigest()

        self.assertTrue(final_manifest_logger.finalize_requested)
        self.assertEqual(len(rows), 1)
        self.assertIsNotNone(final_manifest_logger.final_manifest)
        self.assertEqual(final_manifest_logger.final_manifest["row_count"], 1)
        self.assertEqual(final_manifest_logger.final_manifest["sha256"], fact_sha)

    async def test_lifespan_shutdown_suppresses_manifest_when_image_drain_fails(
        self,
    ) -> None:
        from backend import app as backend_app

        class LoggerStub:
            finalize_requested: bool | None = None

            def start(self) -> None:
                return None

            def stop(
                self,
                *,
                timeout_sec: float | None = None,
                finalize_spot_image_manifest: bool = True,
                finalize_spot_observation_manifest: bool = True,
            ) -> bool:
                del finalize_spot_observation_manifest
                self.finalize_requested = finalize_spot_image_manifest
                return True

        logger_stub = LoggerStub()

        with (
            patch.object(
                backend_app,
                "acquire_single_instance_lock",
                return_value=True,
            ),
            patch.object(backend_app, "release_single_instance_lock"),
            patch.object(backend_app, "_run_lifespan_start_stage"),
            patch.object(backend_app, "_start_backend_access_log_thread"),
            patch.object(
                backend_app.spot_control,
                "start_spot_poll_loop",
                new=AsyncMock(),
            ),
            patch.object(
                backend_app.spot_control,
                "stop_spot_poll_loop",
                new=AsyncMock(),
            ),
            patch.object(
                backend_app.spot_control,
                "stop_spot_image_capture_for_shutdown",
                return_value=False,
            ),
            patch.object(backend_app, "logger_service", logger_stub),
            patch.object(
                backend_app.comm_metrics_logger_service,
                "stop",
                Mock(return_value=True),
            ),
            patch.object(
                backend_app.memory_service,
                "stop",
                Mock(return_value=True),
            ),
            patch.object(
                backend_app.plc_service,
                "stop",
                Mock(return_value=True),
            ),
            patch.object(
                backend_app.config_sync_agent,
                "stop",
                Mock(return_value=True),
            ),
            patch.object(
                backend_app.config_watch_service,
                "stop",
                Mock(return_value=True),
            ),
        ):
            with self.assertLogs("SmartFactoryLoggerV2", level="ERROR"):
                with self.assertRaisesRegex(
                    RuntimeError,
                    "spot_image_capture",
                ):
                    async with backend_app.lifespan(backend_app.app):
                        pass

        self.assertFalse(logger_stub.finalize_requested)

    async def test_lifespan_shutdown_fails_when_csv_logger_does_not_close(
        self,
    ) -> None:
        from backend import app as backend_app

        async def stop_stage(stage: str, _stopper: Any) -> bool:
            return stage != "csv_logger"

        release_lock = Mock()
        with (
            patch.object(
                backend_app,
                "acquire_single_instance_lock",
                return_value=True,
            ),
            patch.object(
                backend_app,
                "release_single_instance_lock",
                release_lock,
            ),
            patch.object(backend_app, "_run_lifespan_start_stage"),
            patch.object(
                backend_app,
                "_run_lifespan_stop_stage",
                side_effect=stop_stage,
            ),
            patch.object(backend_app, "_start_backend_access_log_thread"),
            patch.object(
                backend_app.spot_control,
                "start_spot_poll_loop",
                new=AsyncMock(),
            ),
            patch.object(
                backend_app.spot_control,
                "stop_spot_poll_loop",
                new=AsyncMock(return_value=True),
            ),
            patch.object(
                backend_app.spot_control,
                "spot_observation_fact_writes_drained",
                return_value=True,
            ),
            patch.object(
                backend_app.spot_control,
                "stop_spot_image_capture_for_shutdown",
                return_value=True,
            ),
        ):
            with self.assertRaisesRegex(RuntimeError, "csv_logger"):
                async with backend_app.lifespan(backend_app.app):
                    pass

        release_lock.assert_called_once_with()

    async def test_lifespan_preserves_primary_error_when_shutdown_also_fails(
        self,
    ) -> None:
        from backend import app as backend_app

        async def stop_stage(stage: str, _stopper: Any) -> bool:
            return stage != "csv_logger"

        release_lock = Mock()
        with (
            patch.object(
                backend_app,
                "acquire_single_instance_lock",
                return_value=True,
            ),
            patch.object(
                backend_app,
                "release_single_instance_lock",
                release_lock,
            ),
            patch.object(backend_app, "_run_lifespan_start_stage"),
            patch.object(
                backend_app,
                "_run_lifespan_stop_stage",
                side_effect=stop_stage,
            ),
            patch.object(backend_app, "_start_backend_access_log_thread"),
            patch.object(
                backend_app.spot_control,
                "start_spot_poll_loop",
                new=AsyncMock(),
            ),
            patch.object(
                backend_app.spot_control,
                "stop_spot_poll_loop",
                new=AsyncMock(return_value=True),
            ),
            patch.object(
                backend_app.spot_control,
                "spot_observation_fact_writes_drained",
                return_value=True,
            ),
            patch.object(
                backend_app.spot_control,
                "stop_spot_image_capture_for_shutdown",
                return_value=True,
            ),
        ):
            with self.assertLogs("SmartFactoryLoggerV2", level="ERROR"):
                with self.assertRaisesRegex(RuntimeError, "primary failure"):
                    async with backend_app.lifespan(backend_app.app):
                        raise RuntimeError("primary failure")

        release_lock.assert_called_once_with()

    async def test_lifespan_preserves_primary_error_when_drain_probe_raises(
        self,
    ) -> None:
        from backend import app as backend_app

        release_lock = Mock()
        image_stop = Mock(return_value=True)
        with (
            patch.object(
                backend_app,
                "acquire_single_instance_lock",
                return_value=True,
            ),
            patch.object(
                backend_app,
                "release_single_instance_lock",
                release_lock,
            ),
            patch.object(backend_app, "_run_lifespan_start_stage"),
            patch.object(
                backend_app,
                "_run_lifespan_stop_stage",
                new=AsyncMock(return_value=True),
            ),
            patch.object(backend_app, "_start_backend_access_log_thread"),
            patch.object(
                backend_app.spot_control,
                "start_spot_poll_loop",
                new=AsyncMock(),
            ),
            patch.object(
                backend_app.spot_control,
                "stop_spot_poll_loop",
                new=AsyncMock(return_value=True),
            ),
            patch.object(
                backend_app.spot_control,
                "spot_observation_fact_writes_drained",
                side_effect=ValueError("cleanup probe failed"),
            ),
            patch.object(
                backend_app.spot_control,
                "stop_spot_image_capture_for_shutdown",
                image_stop,
            ),
        ):
            with self.assertLogs("SmartFactoryLoggerV2", level="WARNING") as logs:
                with self.assertRaisesRegex(RuntimeError, "primary failure"):
                    async with backend_app.lifespan(backend_app.app):
                        raise RuntimeError("primary failure")

        self.assertIn(
            "Lifespan SPOT observation drain probe failed",
            "\n".join(logs.output),
        )
        image_stop.assert_called_once()
        release_lock.assert_called_once_with()

    async def test_lifespan_shutdown_fails_when_observation_writes_do_not_drain(
        self,
    ) -> None:
        class LoggerStub:
            finalize_observation_requested: bool | None = None

            def start(self) -> None:
                return None

            def stop(
                self,
                *,
                timeout_sec: float | None = None,
                finalize_spot_image_manifest: bool = True,
                finalize_spot_observation_manifest: bool = True,
            ) -> bool:
                del timeout_sec, finalize_spot_image_manifest
                self.finalize_observation_requested = (
                    finalize_spot_observation_manifest
                )
                return True

        logger_stub = LoggerStub()
        release_lock = Mock()
        with (
            patch.object(
                backend_app,
                "acquire_single_instance_lock",
                return_value=True,
            ),
            patch.object(
                backend_app,
                "release_single_instance_lock",
                release_lock,
            ),
            patch.object(backend_app, "_run_lifespan_start_stage"),
            patch.object(backend_app, "_start_backend_access_log_thread"),
            patch.object(
                backend_app.spot_control,
                "start_spot_poll_loop",
                new=AsyncMock(),
            ),
            patch.object(
                backend_app.spot_control,
                "stop_spot_poll_loop",
                new=AsyncMock(return_value=False),
            ),
            patch.object(
                backend_app.spot_control,
                "spot_observation_fact_writes_drained",
                return_value=False,
            ),
            patch.object(
                backend_app.spot_control,
                "stop_spot_image_capture_for_shutdown",
                return_value=True,
            ),
            patch.object(backend_app, "logger_service", logger_stub),
            patch.object(
                backend_app.comm_metrics_logger_service,
                "stop",
                Mock(return_value=True),
            ),
            patch.object(
                backend_app.memory_service,
                "stop",
                Mock(return_value=True),
            ),
            patch.object(
                backend_app.plc_service,
                "stop",
                Mock(return_value=True),
            ),
            patch.object(
                backend_app.config_sync_agent,
                "stop",
                Mock(return_value=True),
            ),
            patch.object(
                backend_app.config_watch_service,
                "stop",
                Mock(return_value=True),
            ),
        ):
            with self.assertRaisesRegex(
                RuntimeError,
                "spot_observation_fact",
            ):
                async with backend_app.lifespan(backend_app.app):
                    pass

        self.assertFalse(logger_stub.finalize_observation_requested)
        release_lock.assert_called_once_with()

    async def test_lifespan_startup_failure_unwinds_started_services_and_lock(
        self,
    ) -> None:
        from backend import app as backend_app

        service_pairs = (
            (backend_app.logger_service, "start", "stop"),
            (backend_app.config_sync_agent, "start", "stop"),
            (backend_app.config_watch_service, "start", "stop"),
            (backend_app.plc_service, "start", "stop"),
            (backend_app.comm_metrics_logger_service, "start", "stop"),
            (backend_app.memory_service, "start", "stop"),
        )
        start_mocks = [Mock() for _ in service_pairs]
        stop_mocks = [Mock(return_value=True) for _ in service_pairs]

        patches = [
            patch.object(service, start_name, start_mock)
            for (service, start_name, _), start_mock in zip(
                service_pairs,
                start_mocks,
                strict=True,
            )
        ]
        patches.extend(
            patch.object(service, stop_name, stop_mock)
            for (service, _, stop_name), stop_mock in zip(
                service_pairs,
                stop_mocks,
                strict=True,
            )
        )

        with ExitStack() as stack:
            for service_patch in patches:
                stack.enter_context(service_patch)
            stack.enter_context(
                patch.object(
                    backend_app,
                    "acquire_single_instance_lock",
                    return_value=True,
                )
            )
            release_lock = stack.enter_context(
                patch.object(backend_app, "release_single_instance_lock")
            )
            stack.enter_context(
                patch.object(
                    backend_app.spot_control,
                    "start_spot_poll_loop",
                    new=AsyncMock(side_effect=RuntimeError("port pool init failed")),
                )
            )
            stop_spot_poll = stack.enter_context(
                patch.object(
                    backend_app.spot_control,
                    "stop_spot_poll_loop",
                    new=AsyncMock(return_value=True),
                )
            )
            stack.enter_context(
                patch.object(
                    backend_app.spot_control,
                    "stop_spot_image_capture_for_shutdown",
                    return_value=True,
                )
            )
            with self.assertRaisesRegex(RuntimeError, "port pool init failed"):
                async with backend_app.lifespan(backend_app.app):
                    self.fail("lifespan startup unexpectedly succeeded")

        for start_mock in start_mocks:
            start_mock.assert_called_once_with()
        for stop_mock in stop_mocks:
            stop_mock.assert_called_once()
        stop_spot_poll.assert_awaited_once_with()
        release_lock.assert_called_once_with()

    async def test_lifespan_intermediate_start_failure_stops_partial_service_and_predecessors(
        self,
    ) -> None:
        from backend import app as backend_app

        service_entries = (
            ("csv_logger", backend_app.logger_service, "start", "stop"),
            ("config_sync", backend_app.config_sync_agent, "start", "stop"),
            ("config_watch", backend_app.config_watch_service, "start", "stop"),
            ("plc_service", backend_app.plc_service, "start", "stop"),
            (
                "comm_metrics",
                backend_app.comm_metrics_logger_service,
                "start",
                "stop",
            ),
            ("memory_service", backend_app.memory_service, "start", "stop"),
        )

        for failure_index, (failure_stage, _, _, _) in enumerate(service_entries):
            with self.subTest(failure_stage=failure_stage), ExitStack() as stack:
                start_mocks = [Mock() for _ in service_entries]
                start_mocks[failure_index].side_effect = RuntimeError(
                    f"{failure_stage} partial start failed"
                )
                stop_mocks = [Mock(return_value=True) for _ in service_entries]
                if failure_stage == "plc_service":
                    stop_mocks[failure_index].side_effect = RuntimeError(
                        "partial PLC cleanup failed"
                    )

                for (_, service, start_name, stop_name), start_mock, stop_mock in zip(
                    service_entries,
                    start_mocks,
                    stop_mocks,
                    strict=True,
                ):
                    stack.enter_context(patch.object(service, start_name, start_mock))
                    stack.enter_context(patch.object(service, stop_name, stop_mock))

                stack.enter_context(
                    patch.object(
                        backend_app,
                        "acquire_single_instance_lock",
                        return_value=True,
                    )
                )
                release_lock = stack.enter_context(
                    patch.object(backend_app, "release_single_instance_lock")
                )
                start_spot_poll = stack.enter_context(
                    patch.object(
                        backend_app.spot_control,
                        "start_spot_poll_loop",
                        new=AsyncMock(),
                    )
                )

                with self.assertRaisesRegex(
                    RuntimeError,
                    f"{failure_stage} partial start failed",
                ):
                    async with backend_app.lifespan(backend_app.app):
                        self.fail("lifespan startup unexpectedly succeeded")

                for index, start_mock in enumerate(start_mocks):
                    if index <= failure_index:
                        start_mock.assert_called_once_with()
                    else:
                        start_mock.assert_not_called()
                for index, stop_mock in enumerate(stop_mocks):
                    if index <= failure_index:
                        stop_mock.assert_called_once()
                    else:
                        stop_mock.assert_not_called()
                start_spot_poll.assert_not_awaited()
                release_lock.assert_called_once_with()

    async def test_lifespan_stop_stage_keeps_event_loop_responsive(self) -> None:
        from backend import app as backend_app

        release_stopper = threading.Event()
        events: list[str] = []

        def blocking_stopper() -> bool:
            events.append("stopper-start")
            release_stopper.wait()
            events.append("stopper-end")
            return True

        async def heartbeat() -> None:
            await asyncio.sleep(0.01)
            events.append("heartbeat")
            release_stopper.set()

        stopped, _ = await asyncio.wait_for(
            asyncio.gather(
                backend_app._run_lifespan_stop_stage(
                    "blocking-test-service",
                    blocking_stopper,
                ),
                heartbeat(),
            ),
            timeout=5.0,
        )

        self.assertTrue(stopped)
        self.assertLess(events.index("heartbeat"), events.index("stopper-end"))

    async def test_lifespan_stop_stage_contains_stopper_exception(self) -> None:
        from backend import app as backend_app

        def failing_stopper() -> bool:
            raise RuntimeError("stopper failed")

        with patch.object(backend_app._logger, "warning") as warning_mock:
            stopped = await backend_app._run_lifespan_stop_stage(
                "failing-test-service",
                failing_stopper,
            )

        self.assertFalse(stopped)
        warning_mock.assert_called_once_with(
            "[Main] Lifespan shutdown stage failed stage=%s error_type=%s %s",
            "failing-test-service",
            "RuntimeError",
            ANY,
        )

    async def test_lifespan_closes_diagnostic_journal_after_plc_consumers(
        self,
    ) -> None:
        from backend import app as backend_app

        for stop_raises in (False, True):
            with self.subTest(stop_raises=stop_raises):
                stopped_stages: list[tuple[str, Any]] = []

                async def stop_stage(stage: str, stopper: Any) -> bool:
                    stopped_stages.append((stage, stopper))
                    return True

                with (
                    patch.object(
                        backend_app,
                        "acquire_single_instance_lock",
                        return_value=True,
                    ),
                    patch.object(backend_app, "release_single_instance_lock"),
                    patch.object(backend_app, "_run_lifespan_start_stage"),
                    patch.object(
                        backend_app,
                        "_run_lifespan_stop_stage",
                        side_effect=stop_stage,
                    ),
                    patch.object(backend_app, "_start_backend_access_log_thread"),
                    patch.object(
                        backend_app.spot_control,
                        "start_spot_poll_loop",
                        new=AsyncMock(),
                    ),
                    patch.object(
                        backend_app.spot_control,
                        "stop_spot_poll_loop",
                        new=AsyncMock(side_effect=RuntimeError("poll stop failed") if stop_raises else None,
                                      return_value=True),
                    ),
                    patch.object(
                        backend_app.spot_control,
                        "spot_observation_fact_writes_drained",
                        return_value=True,
                    ),
                    patch.object(
                        backend_app.spot_control,
                        "stop_spot_image_capture_for_shutdown",
                        return_value=True,
                    ),
                    patch.object(
                        backend_app,
                        "_probe_spot_poll_shutdown_drained",
                        return_value=True,
                    ),
                    patch.object(
                        backend_app,
                        "_probe_spot_observation_fact_drained",
                        return_value=True,
                    ),
                ):
                    if stop_raises:
                        with self.assertRaisesRegex(RuntimeError, "spot_poll"):
                            async with backend_app.lifespan(backend_app.app):
                                pass
                    else:
                        async with backend_app.lifespan(backend_app.app):
                            pass

                stage_names = [stage for stage, _stopper in stopped_stages]
                self.assertLess(
                    stage_names.index("plc_service"),
                    stage_names.index("spot_diagnostic_journal"),
                )
                self.assertLess(
                    stage_names.index("csv_logger"),
                    stage_names.index("spot_diagnostic_journal"),
                )
                journal_stopper = next(
                    stopper
                    for stage, stopper in stopped_stages
                    if stage == "spot_diagnostic_journal"
                )
                self.assertIs(
                    journal_stopper,
                    backend_app.spot_control.stop_spot_diagnostic_request_journal,
                )

    async def test_lifespan_persists_late_terminal_event_before_journal_close(
        self,
    ) -> None:
        from backend import app as backend_app

        with tempfile.TemporaryDirectory() as temp_dir:
            spot_api.config.LOG_PATH = Path(temp_dir)
            journal = spot_api._get_spot_diagnostic_request_journal()
            context = journal.queue_request(
                snapshot_correlation_id=f"{uuid4()}:diag:1",
                poll_correlation_id=f"{uuid4()}:poll:1",
                diagnostic_field="signalpc",
                api_route="/output",
            )
            journal.mark_running(context)

            async def stop_stage(stage: str, stopper: Any) -> bool:
                if stage == "spot_diagnostic_journal":
                    return bool(await asyncio.to_thread(stopper))
                return True

            def final_spot_probe(_kind: str, _initial: bool) -> bool:
                journal.mark_timed_out(
                    context,
                    exception=TimeoutError("private late timeout"),
                    timeout_phase="response",
                )
                return False

            with (
                patch.object(
                    backend_app,
                    "acquire_single_instance_lock",
                    return_value=True,
                ),
                patch.object(backend_app, "release_single_instance_lock"),
                patch.object(backend_app, "_run_lifespan_start_stage"),
                patch.object(
                    backend_app,
                    "_run_lifespan_stop_stage",
                    side_effect=stop_stage,
                ),
                patch.object(backend_app, "_start_backend_access_log_thread"),
                patch.object(
                    backend_app.spot_control,
                    "start_spot_poll_loop",
                    new=AsyncMock(),
                ),
                patch.object(
                    backend_app.spot_control,
                    "stop_spot_poll_loop",
                    new=AsyncMock(return_value=False),
                ),
                patch.object(
                    backend_app,
                    "_wait_for_spot_observation_fact_drain",
                    new=AsyncMock(return_value=True),
                ),
                patch.object(
                    backend_app.spot_control,
                    "stop_spot_image_capture_for_shutdown",
                    return_value=True,
                ),
                patch.object(
                    backend_app,
                    "_probe_spot_poll_shutdown_drained",
                    side_effect=final_spot_probe,
                ),
                patch.object(
                    backend_app,
                    "_probe_spot_poll_producers_settled",
                    return_value=True,
                ),
                patch.object(
                    backend_app,
                    "_probe_spot_observation_fact_drained",
                    return_value=True,
                ),
            ):
                with self.assertRaisesRegex(RuntimeError, "spot_poll"):
                    async with backend_app.lifespan(backend_app.app):
                        pass

            self.assertIsNone(spot_api._spot_diagnostic_journal)
            recovered = SpotDiagnosticRequestJournal(
                Path(temp_dir) / SPOT_DIAGNOSTIC_JOURNAL_FILENAME
            )
            recovered_snapshot = recovered.snapshot()
            self.assertEqual(recovered_snapshot["failure_count_retained"], 1)
            self.assertEqual(
                recovered_snapshot["failure_events"][0]["state"],
                "timed_out",
            )
            self.assertTrue(recovered.close())

    @asynccontextmanager
    async def storage_lifecycle_fixture(self, *, diagnostic_body: bytes = b'450.0',
                                        temperature_body: Callable[[int], bytes] | None = None):
        requests = []

        class Sensor(http.server.BaseHTTPRequestHandler):
            def log_message(self, *_args):
                pass

            def do_GET(self):
                requests.append(self.path)
                if self.path.startswith('/image'):
                    body = _BASE_TEST_JPEG
                elif self.path == '/output?p=temperature':
                    body = (temperature_body(requests.count(self.path)) if temperature_body is not None else b'450.0')
                else:
                    body = diagnostic_body
                self.send_response(200)
                self.send_header('Content-Length', str(len(body)))
                self.end_headers()
                self.wfile.write(body)

        server = http.server.ThreadingHTTPServer(('127.0.0.1', 0), Sensor)
        thread = threading.Thread(target=server.serve_forever, daemon=True)
        thread.start()
        with tempfile.TemporaryDirectory() as tmp, ExitStack() as stack:
            url = f'http://127.0.0.1:{server.server_port}'
            for name, value in dict(LOG_PATH=Path(tmp), SPOT_URL=url + '/output?p=temperature',
                                    SPOT_IP='127.0.0.1', SPOT_INTERNAL_TEMPERATURE_URL='',
                                    SPOT_REFRESH_INTERVAL=0.2, SPOT_OBSERVATION_FACT_ENABLED=False,
                                    SPOT_IMAGE_CAPTURE_ENABLED=False).items():
                stack.enter_context(patch.object(spot_api.config, name, value))
            for name in ('_spot_observation_queue', '_spot_observation_queue_path', '_spot_observation_fact_writer'):
                stack.enter_context(patch.object(spot_api, name, None))
            try:
                yield Path(tmp), url, requests
            finally:
                await spot_api.stop_spot_poll_loop()
                await asyncio.to_thread(spot_api.stop_spot_image_capture_for_shutdown, 3)
                await asyncio.to_thread(spot_api.stop_spot_diagnostic_request_journal, 3)
                await asyncio.to_thread(server.shutdown)
                server.server_close()
                thread.join(2)

    async def test_segment_creation_failure_keeps_health_available_with_storage_blocked(self):
        async with self.storage_lifecycle_fixture() as (root, _url, _requests):
            canonical = root / spot_observation_fact.SPOT_OBSERVATION_FACT_FILENAME
            original = (','.join(spot_observation_fact.SPOT_OBSERVATION_FACT_COLUMNS) + '\n').encode()
            canonical.write_bytes(original)
            segment = canonical.with_name('spot_observation_fact.part-00000001.csv')
            open_file = Path.open
            rejected_creations = []

            def open_except_new_segment(path, mode='r', *args, **kwargs):
                if mode == 'xb' and path.name == segment.name and path.parent.samefile(segment.parent):
                    rejected_creations.append(path)
                    raise OSError(errno.ENOSPC, 'synthetic segment creation failure')
                return open_file(path, mode, *args, **kwargs)

            with (patch.object(spot_api.config, 'SPOT_OBSERVATION_FACT_ENABLED', True),
                  patch.object(spot_observation_fact, 'FACT_STARTUP_SEGMENT_BYTES', len(original)),
                  patch.object(Path, 'open', open_except_new_segment)):
                await spot_api.start_spot_poll_loop()
                owner = spot_api._spot_observation_queue
                self.assertIsNone(owner.destination_path)
                self.assertEqual(owner.snapshot()['accepted_count'], 0)
                async with httpx.AsyncClient(transport=httpx.ASGITransport(app=backend_app.app),
                                             base_url='http://testserver') as client:
                    response = await client.get('/health')
                self.assertEqual(response.status_code, 200)
                health = response.json()
                state = health['spot_temperature']['observation_persistence']
                self.assertEqual(state['initialization_state'], 'failed')
                self.assertEqual(state['write_failure_count'], 1)
                self.assertEqual(state['required_file_error_type'], 'OSError')
                self.assertFalse(state['accepting'])
                self.assertFalse(state['writes_drained'])
                self.assertEqual(health['storage_persistence']['pressure_state'], 'PERSISTENCE_BLOCKED')
                self.assertIn('storage_blocked', health['storage_persistence']['pressure_reasons'])
                refusal = owner.enqueue_detailed({'spot_service_instance_id': 'blocked', 'spot_poll_seq': 1})
                self.assertEqual(refusal.reason, 'initialization_failed')
                self.assertEqual(owner.snapshot()['accepted_count'], 0)
                self.assertFalse(await spot_api.stop_spot_poll_loop())
            self.assertEqual(len(rejected_creations), 1)
            self.assertEqual(canonical.read_bytes(), original)
            self.assertFalse(segment.exists())

    async def test_same_process_poll_restart_keeps_the_active_fact_segment(self):
        async with self.storage_lifecycle_fixture() as (root, _url, _requests):
            canonical = root / spot_observation_fact.SPOT_OBSERVATION_FACT_FILENAME
            original = (','.join(spot_observation_fact.SPOT_OBSERVATION_FACT_COLUMNS) + '\n').encode()
            canonical.write_bytes(original)
            segment = canonical.with_name('spot_observation_fact.part-00000001.csv')

            async def await_saved_observation(owner):
                for _ in range(300):
                    state = owner.snapshot()
                    if state['completed_count'] or state['initialization_state'] == 'failed':
                        break
                    await asyncio.sleep(.01)
                self.assertEqual(state['initialization_state'], 'ready')
                self.assertGreater(state['completed_count'], 0)

            with (patch.object(spot_api.config, 'SPOT_OBSERVATION_FACT_ENABLED', True),
                  patch.object(spot_observation_fact, 'FACT_STARTUP_SEGMENT_BYTES', len(original))):
                await spot_api.start_spot_poll_loop()
                original_owner = spot_api._spot_observation_queue
                await await_saved_observation(original_owner)
                self.assertEqual(original_owner.destination_path.resolve(), segment.resolve())
                self.assertTrue(await spot_api.stop_spot_poll_loop())
                previous_bytes = segment.read_bytes()

                await spot_api.start_spot_poll_loop()
                restarted_owner = spot_api._spot_observation_queue
                self.assertIsNot(restarted_owner, original_owner)
                self.assertEqual(restarted_owner.destination_path.resolve(), segment.resolve())
                await await_saved_observation(restarted_owner)
                self.assertTrue(await spot_api.stop_spot_poll_loop())

                history = segment.read_bytes()
                self.assertTrue(history.startswith(previous_bytes))
                self.assertGreater(len(history), len(previous_bytes))

                new_root = root / 'new-log'
                new_root.mkdir()
                with patch.object(spot_api.config, 'LOG_PATH', new_root):
                    await spot_api.start_spot_poll_loop()
                    relocated_owner = spot_api._spot_observation_queue
                    self.assertEqual(relocated_owner.destination_path.resolve(),
                                     (new_root / canonical.name).resolve())
                    await await_saved_observation(relocated_owner)
                    self.assertTrue(await spot_api.stop_spot_poll_loop())

            self.assertEqual(segment.read_bytes(), history)
            self.assertEqual(canonical.read_bytes(), original)
            self.assertEqual(list(root.glob('spot_observation_fact.part-*.csv')), [segment])

    async def test_poll_lifecycle_blocks_images_without_csv_provider_but_keeps_temperature(self):
        async with self.storage_lifecycle_fixture() as (_root, url, requests):
            with self.assertLogs("SmartFactoryLoggerV2.spot_startup", level="INFO") as logged:
                await spot_api.start_spot_poll_loop()
            self.assertEqual(len(logged.records), 1)
            timings = logged.records[0].args
            self.assertEqual(tuple(timings), (
                "lifecycle_guards", "temperature_storage_owner", "journal_setup", "journal_recovery",
                "temperature_recorder", "image_recorder", "image_storage_activation", "storage_monitor",
                "http_transport", "poll_task_registration",
            ))
            self.assertTrue(all(elapsed >= 0 for elapsed in timings.values()))
            monitor = spot_api._storage_pressure_monitor
            self.assertIsNotNone(monitor, 'poll lifecycle did not start the storage pressure monitor')
            for _ in range(200):
                if spot_api._spot_temperature_snapshot is not None:
                    break
                await asyncio.sleep(.01)
            self.assertEqual(spot_api.get_cached_spot_temp(), 450.0)
            self.assertEqual(monitor.snapshot().state, 'PERSISTENCE_BLOCKED')
            self.assertEqual(monitor.snapshot().current_storage_availability, 'unknown')
            with self.assertRaises(spot_api.SpotStoragePressureError):
                await spot_api._request_spot_image(spot_api._get_http_client(), url + '/image.jpg')
            self.assertTrue(requests)
            self.assertTrue(all(path == '/output?p=temperature' for path in requests))
            self.assertTrue(await spot_api.stop_spot_poll_loop())
            self.assertIn('monitor_stopped', monitor.snapshot().reasons)
            self.assertTrue(spot_api.get_spot_poll_shutdown_status()['complete'])

    async def test_fr_t01_image_owner_checks_start_enable_and_relocation_without_image_requests(self):
        async with self.storage_lifecycle_fixture() as (root, _url, sensor_requests):
            self.configure_image_capture(root)
            initial_images = root / 'spot_images'
            next_images = root / 'new-images'
            next_log = root / 'new-log'
            entered, allow_first_failure = threading.Event(), threading.Event()
            fail_destination = threading.Event()
            fail_destination.set()
            calls, other_probes, states, off_windows = [], [], {}, {}
            original_replace = os.replace

            def observe_replace(source, target):
                path = Path(source)
                if not path.name.startswith('.sfl-storage-probe-'):
                    return original_replace(source, target)
                owner = threading.current_thread()
                is_image_destination = (path.parent in (root, next_log)
                                        or path.is_relative_to(initial_images)
                                        or path.is_relative_to(next_images))
                inject_failure = path.is_relative_to(initial_images) and fail_destination.is_set()
                operations = calls if is_image_destination else other_probes
                operations.append({'path': str(path.parent), 'owner': owner.ident, 'owner_name': owner.name,
                                   'will_fail': inject_failure, 'monotonic': time.monotonic()})
                if inject_failure:
                    entered.set()
                    if not allow_first_failure.wait(12):
                        raise TimeoutError('test failed to release first destination check')
                    raise PermissionError('first JPEG destination temporarily unavailable')
                return original_replace(source, target)

            async def wait_for(predicate, reason, seconds=7.0):
                deadline = time.monotonic() + seconds
                while time.monotonic() < deadline:
                    if predicate():
                        return
                    await asyncio.sleep(.02)
                self.fail(f'{reason}: {spot_api.get_spot_storage_pressure_report()}')

            def jpeg(report):
                return next((row for row in report['destinations'] if row['sink_id'] == 'image_jpeg'
                             and row['required_for_new_writes']), None)

            async def observe(stage, dashboard):
                report = spot_api.get_spot_storage_pressure_report()
                result, health = await asyncio.wait_for(asyncio.gather(
                    dashboard.get('/api/spot/config'), dashboard.get('/health'),
                ), 3)
                self.assertEqual((result.status_code, health.status_code), (200, 200))
                public = result.json()
                self.assertEqual(public['image_capture']['enqueued_count'], 0)
                self.assertEqual(spot_api._SPOT_IMAGE_CAPTURE_QUEUE.unfinished_tasks, 0)
                self.assertIsNone(spot_api._img_cache_entry)
                states[stage] = {'report': report, 'public_report': public['storage_persistence'],
                                 'config_status': result.status_code, 'health_status': health.status_code,
                                 'poll_sequence': spot_api._spot_poll_seq,
                                 'image_requests': spot_api._img_downstream_request_count,
                                 'image_candidates': public['image_capture']['enqueued_count'],
                                 'unfinished_tasks': spot_api._SPOT_IMAGE_CAPTURE_QUEUE.unfinished_tasks,
                                 'probe_count': len(calls)}

            def image_ready(after_generation=0):
                report = spot_api.get_spot_storage_pressure_report()
                row = jpeg(report)
                return (row is not None and row['current_storage_availability'] == 'available'
                        and row['config_generation'] > after_generation)

            def inactive():
                return (spot_api._spot_image_storage_activation is None
                        and jpeg(spot_api.get_spot_storage_pressure_report()) is None)

            async def verify_disabled_interval(stage):
                start, probe_count = time.monotonic(), len(calls)
                await asyncio.sleep(1.3)
                self.assertEqual(calls[probe_count:], [], 'image destination probed while off with an empty queue')
                off_windows[stage] = {'start': start, 'end': time.monotonic(), 'probe_count': probe_count}

            sample = StoragePressureSample('csv_v2', 1, '1' * 64, True, 'available')
            with patch.object(os, 'replace', observe_replace):
                try:
                    await asyncio.wait_for(spot_api.start_spot_poll_loop(storage_sample_provider=lambda: [sample]), 4)
                    self.assertTrue(await asyncio.to_thread(entered.wait, 4))
                    owner = spot_api._spot_image_capture_thread
                    self.assertIsNotNone(owner)
                    await wait_for(lambda: (row := jpeg(spot_api.get_spot_storage_pressure_report())) is not None
                                   and row['current_storage_availability'] == 'unknown', 'unproven destination leaked availability')
                    start_seq = spot_api._spot_poll_seq
                    async with httpx.AsyncClient(transport=httpx.ASGITransport(app=backend_app.app),
                                                 base_url='http://fixture') as dashboard:
                        await wait_for(lambda: spot_api._spot_poll_seq >= start_seq + 2, 'temperature poll waited for the owner')
                        self.assertEqual(spot_api.get_cached_spot_temp(), 450.0)
                        self.assertFalse(allow_first_failure.is_set())
                        await observe('initial_pending', dashboard)
                        self.assertFalse(allow_first_failure.is_set(), 'status read only worked after the probe was released')
                        self.assertEqual(jpeg(states['initial_pending']['report'])['current_storage_availability'], 'unknown')
                        allow_first_failure.set()
                        await wait_for(lambda: (row := jpeg(spot_api.get_spot_storage_pressure_report())) is not None
                                       and row['current_storage_availability'] == 'blocked', 'initial probe failure not published')
                        await observe('initial_failed', dashboard)
                        fail_destination.clear()
                        await wait_for(image_ready, 'initial destination did not recover without capture')
                        await observe('initial_recovered', dashboard)
                        generation = jpeg(states['initial_recovered']['report'])['config_generation']
                        writer = spot_api._spot_image_capture_writer
                        self.assertGreater(writer.destination_probe_retry_snapshot()['failure_count'], 0)

                        with spot_api.config.PERSISTENCE_CONFIG_LOCK:
                            spot_api.config.SPOT_IMAGE_CAPTURE_ENABLED = False
                        await wait_for(inactive, 'disabled destination stayed required')
                        await observe('off_empty', dashboard)
                        await verify_disabled_interval('off_empty')
                        with spot_api.config.PERSISTENCE_CONFIG_LOCK:
                            spot_api.config.SPOT_IMAGE_CAPTURE_ENABLED = True
                        await wait_for(lambda: image_ready(generation), 'off-to-on did not reprobe')
                        await observe('enabled_again', dashboard)
                        generation = jpeg(states['enabled_again']['report'])['config_generation']

                        with spot_api.config.PERSISTENCE_CONFIG_LOCK:
                            spot_api.config.LOG_PATH = next_log
                            spot_api.config.SPOT_IMAGE_CAPTURE_PATH = str(next_images)
                        await wait_for(lambda: image_ready(generation), 'new destination was not checked')
                        await observe('relocated', dashboard)
                        self.assertIs(spot_api._spot_image_capture_thread, owner)
                        self.assertEqual(spot_api._spot_image_capture_writer.log_path, next_log)
                        self.assertEqual(spot_api._spot_image_capture_writer.capture_root, next_images)
                        self.assertEqual({call['owner'] for call in calls}, {owner.ident})

                        with spot_api.config.PERSISTENCE_CONFIG_LOCK:
                            spot_api.config.SPOT_IMAGE_CAPTURE_ENABLED = False
                        await wait_for(inactive, 'final disabled destination stayed required')
                        await observe('final_off', dashboard)
                        await verify_disabled_interval('final_off')
                        self.assertIs(spot_api._spot_image_capture_thread, owner)

                    self.assertTrue(await spot_api.stop_spot_poll_loop())
                    self.assertTrue(await asyncio.to_thread(spot_api.stop_spot_image_capture_for_shutdown, 3))
                    self.assertFalse(owner.is_alive())
                    self.assertTrue(spot_api.get_spot_poll_shutdown_status()['complete'])
                    self.assertTrue(sensor_requests)
                    self.assertFalse(any(path.startswith('/image') for path in sensor_requests))
                    self.assertFalse(list(root.rglob('.sfl-storage-probe-*')))
                    self.assertFalse(list(root.rglob('*.jpg')))
                    (root / 'fr-t01.json').write_text(json.dumps({
                        'stages': states, 'device_requests': list(sensor_requests), 'probe_operations': calls,
                        'other_storage_probes': other_probes, 'off_windows': off_windows,
                        'temperature_polls_while_held': states['initial_pending']['poll_sequence'] - start_seq,
                        'single_image_owner': owner.ident, 'shutdown': spot_api.get_spot_poll_shutdown_status(),
                        'first_failure_count': writer.destination_probe_retry_snapshot()['failure_count'],
                    }, indent=2) + '\n', encoding='utf-8')
                finally:
                    allow_first_failure.set()
                    fail_destination.clear()

    async def test_rr_t01_recovers_while_polls_and_evidence_continue_across_control_phases(self):
        for interval in (.5, 3.0):
            for phase in (.25, .75):
                with self.subTest(poll_interval=interval, phase=phase):
                    self.reset_spot_state()
                    async with self.storage_lifecycle_fixture() as (root, url, sensor_requests):
                        await self.verify_pressure_recovery_with_current_observations(
                            root, url, sensor_requests, interval, phase)

    async def verify_pressure_recovery_with_current_observations(self, root, url, sensor_requests, interval, phase):
        clock = [96.0]
        poll_at = 100.0 + phase
        controller = StoragePressureController()
        primary = PersistenceTraceWriter(root / 'temperature-evidence', 'rr-t01-temperature',
                                         clock=lambda: clock[0], config_generation=0)
        capacity = PersistenceTraceWriter(root / 'capacity-evidence', 'rr-t01-capacity',
                                          clock=lambda: clock[0], config_generation=0)
        polls, attempts, decisions = [], [], {}
        deny_publish = True
        original_replace = Path.replace
        settings = SimpleNamespace(monotonic=lambda: clock[0], time=lambda: 1795766400.0 + clock[0],
                                   perf_counter=time.perf_counter)

        def observe_publication(path, target):
            if path.parent == primary.root and path.suffix == '.pending':
                attempts.append({'at': clock[0], 'sha256': hashlib.sha256(path.read_bytes()).hexdigest(),
                                 'allowed': not deny_publish, 'target': Path(target).name})
                if deny_publish:
                    raise PermissionError('injected trace publication failure')
            return original_replace(path, target)

        def evaluate(name, expected, confirmations):
            samples = [writer.storage_pressure_sample() for writer in (primary, capacity)]
            decision = controller.evaluate(samples, now_monotonic=clock[0])
            self.assertEqual((decision.state, decision.normal_confirmations), (expected, confirmations), name)
            decisions[name] = {'at': clock[0], 'decision': asdict(decision), 'primary': primary.snapshot(),
                               'capacity': capacity.snapshot(), 'last_poll': polls[-1] if polls else None,
                               'samples': [asdict(sample) for sample in samples]}
            return decision

        def add_capacity_records():
            self.assertEqual(capacity.snapshot()['pending_records'], 0)
            for sequence in range(1200):
                self.assertIsNotNone(capacity.append({'kind': 'capacity_probe', 'record_seq': sequence}))

        def flush_capacity_records():
            for _ in range(2):
                self.assertTrue(capacity.flush(force=True))
            self.assertEqual(capacity.snapshot()['pending_records'], 0)

        async with httpx.AsyncClient(trust_env=False) as client:
            async def advance(to):
                nonlocal poll_at
                self.assertGreaterEqual(to, clock[0])
                while poll_at <= to:
                    clock[0] = poll_at
                    await asyncio.wait_for(spot_api._refresh_spot_temperature(client), 2)
                    snapshot = spot_api.get_spot_temperature_poll_snapshot()
                    self.assertEqual(spot_api.get_cached_spot_temp(), 450.0)
                    self.assertEqual(snapshot['spot_poll_status'], 'success')
                    record = {'kind': 'temperature_observed', 'sequence': snapshot['spot_poll_seq'],
                              'at': poll_at, 'temperature': 450.0}
                    self.assertIsNotNone(primary.append(record))
                    polls.append(record)
                    poll_at += interval
                clock[0] = to

            with patch.object(spot_api.config, 'SPOT_REFRESH_INTERVAL', interval), \
                    patch.object(spot_api, '_spot_http_transport', None), \
                    patch.object(spot_api, '_spot_http_transport_shutdown_started', False), \
                    patch.object(spot_api, '_spot_http_transport_enforcement_required', False), \
                    patch.object(spot_api, '_spot_temperature_production', None), \
                    patch.object(spot_api, 'time', settings), patch.object(Path, 'replace', observe_publication):
                primary.probe_storage()
                capacity.probe_storage()
                self.assertIsNotNone(capacity.append({'kind': 'overdue_boundary'}))
                await advance(98.5)
                self.assertEqual(evaluate('normal_1_5_seconds_overdue', 'NORMAL', 0).max_stage_overdue_seconds, 1.5)
                flush_capacity_records()
                await advance(99.75)
                add_capacity_records()
                await advance(100.0)
                middle = evaluate('normal_60_percent_occupied', 'NORMAL', 0)
                self.assertEqual((middle.max_occupancy_ratio, middle.max_stage_overdue_seconds), (.6, 0.0))
                flush_capacity_records()

                await advance(101.0)
                first_due = 101.0 + phase
                self.assertEqual(primary.snapshot()['stage_due_monotonic'], first_due)
                self.assertTrue(primary.flush())
                self.assertEqual(attempts, [], 'scheduled evidence published before its first deadline')
                self.assertEqual(evaluate('pending_before_first_deadline', 'NORMAL', 0).max_stage_overdue_seconds, 0.0)
                await advance(first_due)
                self.assertFalse(primary.flush())
                initial_failure = primary.snapshot()
                self.assertEqual(initial_failure['stage_due_monotonic'], first_due)
                retained, = primary.root.glob('*.pending')
                original_hash = hashlib.sha256(retained.read_bytes()).hexdigest()
                await advance(102.0)
                evaluate('blocked_after_publication_failure', 'PERSISTENCE_BLOCKED', 0)
                self.assertFalse(primary.flush(force=True), 'new production bypassed scheduled write retry')
                self.assertEqual(len(attempts), 1)
                await advance(first_due + 1)
                self.assertFalse(primary.flush())
                self.assertEqual(primary.snapshot()['stage_due_monotonic'], first_due)
                await advance(103.0)
                evaluate('blocked_after_failed_retry', 'PERSISTENCE_BLOCKED', 0)
                await advance(104.0)
                still_blocked = evaluate('blocked_with_new_observations', 'PERSISTENCE_BLOCKED', 0)
                self.assertGreaterEqual(still_blocked.max_stage_overdue_seconds, 2.0)
                self.assertEqual(primary.snapshot()['stage_due_monotonic'], first_due)
                self.assertEqual(primary.snapshot()['next_retry_monotonic'], first_due + 3)
                self.assertEqual(hashlib.sha256(retained.read_bytes()).hexdigest(), original_hash)
                self.assertFalse(primary.flush(force=True))
                self.assertEqual(len(attempts), 2)
                deny_publish = False
                await advance(first_due + 3)
                self.assertTrue(primary.flush())
                committed = primary.root / attempts[0]['target']
                self.assertEqual(hashlib.sha256(committed.read_bytes()).hexdigest(), original_hash)
                self.assertEqual(primary.snapshot()['pending_recovery'], 0)
                self.assertTrue(primary.flush())

                await advance(104.875)
                add_capacity_records()
                await advance(105)
                middle = evaluate('recovering_at_60_percent', 'PRESSURED', 0)
                self.assertEqual((middle.max_occupancy_ratio, middle.pending_recovery), (.6, 0))
                flush_capacity_records()
                await advance(105.5)
                self.assertIsNotNone(capacity.append({'kind': 'interrupt_recovery'}))
                for tick, name, expected, count in (
                    (106, 'first_recovery_confirm', 'PRESSURED', 1),
                    (107, 'second_recovery_confirm', 'PRESSURED', 2),
                    (108, 'middle_delay_resets_confirmations', 'PRESSURED', 0),
                    (109, 'restart_first_confirmation', 'PRESSURED', 1),
                    (110, 'restart_second_confirmation', 'PRESSURED', 2),
                    (111, 'normal_with_pending_evidence', 'NORMAL', 3),
                ):
                    await advance(tick - .125)
                    self.assertTrue(primary.flush())
                    # A separate periodic producer stands in for CSV evidence,
                    # so a 3 s temperature poll does not force an empty sample.
                    self.assertIsNotNone(primary.append({'kind': 'periodic_output_evidence', 'tick': tick}))
                    await advance(tick)
                    observed = evaluate(name, expected, count)
                    self.assertGreater(primary.snapshot()['pending_records'], 0)
                    self.assertEqual(observed.pending_recovery, 0)
                    if tick == 108:
                        self.assertEqual(observed.max_stage_overdue_seconds, 1.5)
                        flush_capacity_records()
                self.assertEqual(primary.snapshot()['failure_count'], 2)
                self.assertTrue(primary.flush(force=True))

        terminal = primary.snapshot()
        self.assertEqual(terminal['pending_records'], 0)
        self.assertEqual(terminal['current_storage_availability'], 'available')
        self.assertEqual(terminal['failure_count'], 2)
        self.assertEqual(sensor_requests, ['/output?p=temperature'] * len(polls))
        self.assertEqual([record['sequence'] for record in polls], list(range(1, len(polls) + 1)))
        (root / 'rr-t01.json').write_text(json.dumps({
            'interval': interval, 'phase': phase, 'observations': polls, 'attempts': attempts,
            'phases': decisions, 'terminal': terminal, 'requests': sensor_requests,
            'failed_segment_sha256': original_hash,
        }, indent=2) + '\n', encoding='utf-8')

    async def test_rv01_failed_csv_batch_counts_pending_work_and_keeps_temperature_live(self):
        def temperature_body(sequence):
            return str(450 + sequence * .25).encode('ascii')

        async with self.storage_lifecycle_fixture(temperature_body=temperature_body) as (root, _url, requests):
            original_dir, new_dir = root / 'original-csv', root / 'next-csv'
            original_dir.mkdir()
            new_dir.mkdir()
            service = CSVLoggerService()
            service.fallback_log_dir = original_dir
            service.apply_config(log_path=original_dir, auto_save=True, csv_v1_enabled=True, csv_v2_enabled=False)
            service.queue.maxsize = 6
            byte_limit = csv_repository.CSV_PENDING_PAYLOAD_BYTE_LIMIT
            event_limit = min(service.queue.maxsize, csv_repository.CSV_PENDING_EVENT_LIMIT)
            deny_write, deny_trace = threading.Event(), threading.Event()
            first_write, third_write, deferred_turn = (threading.Event() for _ in range(3))
            continue_first, continue_third, continue_deferred = (threading.Event() for _ in range(3))
            failure_attempts, traces, deferred = [], [], []
            receipts, observations = [], {}

            def wait_in_worker(signal):
                if not signal.wait(25):
                    raise TimeoutError('RV01 measurement did not release the writer')

            original_open, original_replace = Path.open, Path.replace
            original_record, original_retry = service._write_csv_record, service._retry_csv_sidecar_if_due

            class DenyDataWrites:
                def __init__(self, inner):
                    self.inner = inner

                def __getattr__(self, name):
                    return getattr(self.inner, name)

                def write(self, text):
                    if deny_write.is_set() and text.startswith('2026-'):
                        failure_attempts.append({'index': len(failure_attempts) + 1,
                                                 'path': str(Path(self.inner.name)), 'at': time.monotonic()})
                        if len(failure_attempts) == 1:
                            first_write.set()
                            wait_in_worker(continue_first)
                        elif len(failure_attempts) == 3:
                            third_write.set()
                            wait_in_worker(continue_third)
                        raise PermissionError('RV01 injected write error inside v1 batch flush')
                    return self.inner.write(text)

            def open_file(path, mode='r', *args, **kwargs):
                handle = original_open(path, mode, *args, **kwargs)
                if path.parent == original_dir and path.suffix == '.csv' and mode == 'a':
                    return DenyDataWrites(handle)
                return handle

            def replace_file(source, target):
                if Path(target).name.endswith('.trace.jsonl') and source.is_relative_to(original_dir):
                    if deny_trace.is_set():
                        traces.append({'path': str(target), 'at': time.monotonic()})
                        raise PermissionError('RV01 injected trace publication error')
                return original_replace(source, target)

            inflight = []

            def observe_write(handle, path, row, *args):
                with service._runtime_lock:
                    binding = service._pending_row_events.get(id(row))
                if binding is not None:
                    inflight.append(binding[1])
                try:
                    return original_record(handle, path, row, *args)
                finally:
                    if binding is not None:
                        inflight.pop()

            def observe_deferred():
                # The real writer loop holds this item outside its queue while
                # it retries the old generation. Record identity only.
                frame = sys._getframe(1)
                if frame.f_code is CSVLoggerService._run_csv_loop.__code__ and not deferred_turn.is_set():
                    pending = frame.f_locals.get('deferred_item')
                    if pending is not None:
                        deferred.append(pending.producer_seq)
                        pending = None
                        del frame
                        deferred_turn.set()
                        wait_in_worker(continue_deferred)
                original_retry()

            async def eventually(predicate, detail, seconds=7):
                deadline = time.monotonic() + seconds
                while time.monotonic() < deadline:
                    if predicate():
                        return
                    await asyncio.sleep(.025)
                self.fail(detail)

            async def enqueue(index, *, status='Running'):
                datum = FactoryData(Time=f'2026-11-27T09:01:{index:02}.000', Press=float(index),
                                    Spot=spot_api.get_cached_spot_temp(), Status=status)
                receipt = await asyncio.to_thread(service.enqueue_detailed, datum)
                receipts.append(receipt)
                return receipt

            async def observe(label, dashboard):
                state = service.get_runtime_state()
                with service.queue.mutex:
                    queued = [envelope.producer_seq for envelope in service.queue.queue]
                with service._runtime_lock:
                    sources = {sequence: len(envelope.payload) for sequence, (envelope, _sinks)
                               in service._pending_events.items()}
                    buffered = sorted({value[1] for value in service._pending_row_events.values()})
                self.assertEqual(state['pending_source_payload_bytes'], sum(sources.values()))
                self.assertEqual(state['pending_payload_bytes'], sum(sources.values())
                                 + state['pending_processing_payload_bytes'])
                self.assertLessEqual(state['pending_event_count'], event_limit)
                self.assertLessEqual(state['pending_payload_bytes'], byte_limit)
                trace = state['persistence_trace']
                self.assertLessEqual(trace['pending_bytes'], TRACE_PENDING_BYTE_LIMIT)
                self.assertLessEqual(trace['pending_segments'], TRACE_PENDING_SEGMENT_LIMIT)
                self.assertLessEqual(trace['pending_records'], TRACE_PENDING_SEGMENT_LIMIT * TRACE_SEGMENT_RECORD_LIMIT)
                health = await asyncio.wait_for(dashboard.get('/health'), 4)
                self.assertEqual(health.status_code, 200)
                public = health.json()
                snapshot = spot_api.get_spot_temperature_poll_snapshot()
                self.assertEqual(public['spot_temperature']['spot_source_freshness'], 'fresh')
                self.assertEqual(public['spot_temperature']['spot_poll_status'], 'success')
                observations[label] = {
                    'csv': state, 'temp': snapshot, 'observed_temp': spot_api.get_cached_spot_temp(),
                    'public_temp': public['spot_temperature'], 'pressure': public['storage_persistence'],
                    'queued': queued, 'buffered': buffered, 'source_bytes_by_event': sources,
                    'inflight': list(inflight), 'deferred': list(deferred),
                    'observed_fault_attempts': len(failure_attempts),
                }
                return observations[label]

            with patch.object(Path, 'open', open_file), patch.object(Path, 'replace', replace_file), \
                    patch.object(service, '_write_csv_record', observe_write), \
                    patch.object(service, '_retry_csv_sidecar_if_due', observe_deferred), \
                    patch.object(facility_service, 'logger_service', service), \
                    patch.object(backend_app, 'logger_service', service):
                service.start()
                try:
                    await spot_api.start_spot_poll_loop(storage_sample_provider=service.get_storage_pressure_samples)
                    await eventually(lambda: spot_api._spot_poll_seq >= 2 and spot_api.get_cached_spot_temp() > 450,
                                     'temperature stream did not start')
                    async with httpx.AsyncClient(transport=httpx.ASGITransport(app=backend_app.app),
                                                 base_url='http://fixture') as dashboard:
                        self.assertEqual((await enqueue(1))['status'], 'ACCEPTED')
                        await eventually(lambda: service.get_runtime_state()['pending_event_count'] == 0,
                                         'baseline row did not commit')
                        baseline = await observe('baseline', dashboard)

                        deny_write.set()
                        deny_trace.set()
                        for index in range(2, 7):
                            status = 'x' * (12 * 1024**2) if index == 2 else 'Running'
                            self.assertEqual((await enqueue(index, status=status))['status'], 'ACCEPTED')
                        self.assertTrue(await asyncio.to_thread(first_write.wait, 12))
                        service.apply_config(log_path=new_dir)
                        self.assertEqual((await enqueue(7))['status'], 'ACCEPTED')
                        count_rejection = await enqueue(8)
                        byte_rejection = await enqueue(9, status='y' * (28 * 1024**2))
                        self.assertEqual((count_rejection['status'], count_rejection['reason']),
                                         ('REJECTED_LIMIT', 'pending_item_limit'))
                        self.assertEqual((byte_rejection['status'], byte_rejection['reason']),
                                         ('REJECTED_LIMIT', 'pending_byte_limit'))
                        held = await observe('queue_buffer_inflight_and_rejections', dashboard)
                        self.assertEqual(held['queued'], [7])
                        self.assertEqual(held['buffered'], list(range(2, 7)))
                        self.assertEqual(held['inflight'], [2])
                        self.assertEqual(held['csv']['pending_event_count'], 6)
                        self.assertGreater(held['csv']['pending_processing_payload_bytes'], 0)
                        continue_first.set()

                        self.assertTrue(await asyncio.to_thread(deferred_turn.wait, 12),
                                        'failed configuration switch did not defer new event')
                        await eventually(lambda: spot_api.get_cached_spot_temp() > held['observed_temp'],
                                         'temperature stopped during a failed write')
                        after = await observe('deferred_after_failed_generation_switch', dashboard)
                        self.assertEqual(after['queued'], [])
                        self.assertEqual(after['deferred'], [7])
                        self.assertEqual(after['buffered'], list(range(2, 7)))
                        self.assertEqual(after['csv']['pending_event_count'], 6)
                        self.assertEqual(after['csv']['csv_write_failure_count'], 2)
                        continue_deferred.set()

                        self.assertTrue(await asyncio.to_thread(third_write.wait, 12))
                        await eventually(lambda: spot_api.get_spot_storage_pressure_report()['pressure_state']
                                         == 'PERSISTENCE_BLOCKED', 'confirmed write failure did not block storage')
                        await eventually(lambda: spot_api.get_cached_spot_temp() > after['observed_temp'],
                                         'temperature did not continue during repeated CSV failure')
                        repeated = await observe('third_write_with_trace_and_fresh_temperature', dashboard)
                        self.assertEqual(repeated['pressure']['pressure_state'], 'PERSISTENCE_BLOCKED')
                        self.assertEqual(repeated['queued'], [])
                        self.assertEqual(repeated['buffered'], list(range(2, 7)))
                        self.assertEqual(repeated['inflight'], [2])
                        self.assertEqual(repeated['csv']['pending_event_count'], 6)
                        self.assertGreater(repeated['csv']['persistence_trace']['pending_records'], 0)
                        self.assertGreater(repeated['csv']['persistence_trace']['pending_bytes'], 0)
                        self.assertGreater(repeated['observed_temp'], baseline['observed_temp'])
                        continue_third.set()
                        await eventually(lambda: service.get_runtime_state()['csv_write_failure_count'] >= 3,
                                         'third write did not report its failure')
                        deny_write.clear()
                        deny_trace.clear()
                        await eventually(lambda: service.get_runtime_state()['pending_event_count'] == 0,
                                         'write recovery did not settle the original admissions', 12)
                        recovered = await observe('recovered_data', dashboard)
                        self.assertGreaterEqual(recovered['csv']['csv_write_failure_count'], 3)
                        self.assertEqual(recovered['csv']['pending_source_payload_bytes'], 0)
                        self.assertEqual(recovered['csv']['pending_payload_bytes'],
                                         recovered['csv']['csv_probe_workspace_bytes'])
                finally:
                    for signal in (continue_first, continue_third, continue_deferred):
                        signal.set()
                    deny_write.clear()
                    deny_trace.clear()
                    await spot_api.stop_spot_poll_loop()
                    closed = await asyncio.to_thread(service.stop, timeout_sec=12)

            self.assertFalse(closed, 'historical storage failures were erased at shutdown')
            old_csv, = original_dir.glob('Factory_Integrated_Log_*.csv')
            new_csv, = new_dir.glob('Factory_Integrated_Log_*.csv')
            for path, indices in ((old_csv, list(range(1, 7))), (new_csv, [7])):
                with path.open(encoding='utf-8-sig', newline='') as handle:
                    self.assertEqual([float(row['MainPress']) for row in csv.DictReader(handle)], indices)
            final = service.get_runtime_state()
            self.assertEqual(final['pending_event_count'], 0)
            self.assertEqual(final['pending_payload_bytes'], 0)
            self.assertEqual(final['persistence_trace']['pending_records'], 0)
            (root / 'rv01.json').write_text(json.dumps({
                'observations': observations, 'failure_attempts': failure_attempts, 'trace_failures': traces,
                'receipts': receipts, 'wire_temperature_polls': requests.count('/output?p=temperature'),
                'event_limit': event_limit, 'configured_event_limit': csv_repository.CSV_PENDING_EVENT_LIMIT,
                'byte_limit': byte_limit, 'trace_limit': TRACE_PENDING_BYTE_LIMIT,
                'final': final, 'clean_shutdown': closed,
            }, indent=2) + '\n', encoding='utf-8')

    async def test_concurrent_poll_start_uses_one_monitor_for_real_storage_owners(self):
        async with self.storage_lifecycle_fixture() as (root, url, requests):
            self.configure_image_capture(root)
            spot_api.config.SPOT_OBSERVATION_FACT_ENABLED = True
            logger = CSVLoggerService()
            logger.apply_config(log_path=root, auto_save=True, csv_v1_enabled=False, csv_v2_enabled=True)
            logger.start()
            try:
                results = await asyncio.gather(*(
                    spot_api.start_spot_poll_loop(storage_sample_provider=logger.get_storage_pressure_samples)
                    for _ in range(2)), return_exceptions=True)
                self.assertEqual(results, [None, None], 'concurrent start must reuse the live lifecycle')
                monitor = spot_api._storage_pressure_monitor
                self.assertIsNotNone(monitor)
                for _ in range(400):
                    if monitor.snapshot().state == 'NORMAL':
                        break
                    await asyncio.sleep(.02)
                self.assertEqual(monitor.snapshot().state, 'NORMAL', monitor.sample_provider())
                samples = monitor.sample_provider()
                self.assertTrue({'csv_v2', 'temperature_fact', 'temperature_spool', 'image_fact', 'image_jpeg'}
                                <= {sample.sink_id for sample in samples})
                self.assertTrue(all(s.availability == 'available' for s in samples if s.enabled))
                await spot_api.start_spot_poll_loop(storage_sample_provider=logger.get_storage_pressure_samples)
                self.assertIs(spot_api._storage_pressure_monitor, monitor)
                body = await spot_api._request_spot_image(
                    spot_api._get_http_client(), url + '/image.jpg', profile='operator_live')
                self.assertEqual(body, _BASE_TEST_JPEG)
                self.assertTrue(await asyncio.to_thread(logger.stop, timeout_sec=3))
                for _ in range(150):
                    if 'writer_stopped' in monitor.snapshot().reasons:
                        break
                    await asyncio.sleep(.02)
                self.assertEqual(monitor.snapshot().state, 'PERSISTENCE_BLOCKED')
                self.assertIn('writer_stopped', monitor.snapshot().reasons)
                before = spot_api._spot_poll_seq
                await asyncio.sleep(.6)
                self.assertGreater(spot_api._spot_poll_seq, before)
                with self.assertRaises(spot_api.SpotStoragePressureError):
                    await spot_api._request_spot_image(spot_api._get_http_client(), url + '/image.jpg')
                self.assertEqual(requests.count('/image.jpg'), 1)
                self.assertTrue(await spot_api.stop_spot_poll_loop())
                self.assertTrue(spot_api.get_spot_poll_shutdown_status()['pressure_monitor_stopped'])
            finally:
                await spot_api.stop_spot_poll_loop()
                await asyncio.to_thread(logger.stop, timeout_sec=3)

    async def test_cancelled_start_retains_journal_initialization_until_explicit_drain(self):
        async with self.storage_lifecycle_fixture() as (_root, _url, requests):
            spot_api.config.SPOT_OBSERVATION_FACT_ENABLED = True
            entered, release = threading.Event(), threading.Event()
            journals = []

            def delayed_journal(*args, **kwargs):
                entered.set()
                if not release.wait(5):
                    raise TimeoutError('test did not release journal initialization')
                journal = SpotDiagnosticRequestJournal(*args, **kwargs)
                journals.append(journal)
                return journal

            with patch.object(spot_api, 'SpotDiagnosticRequestJournal', side_effect=delayed_journal), \
                    patch.object(spot_api, '_SPOT_BACKGROUND_SHUTDOWN_TIMEOUT_SEC', .02):
                start = asyncio.create_task(spot_api.start_spot_poll_loop())
                try:
                    self.assertTrue(await asyncio.to_thread(entered.wait, 2))
                    owner = spot_api._spot_observation_queue
                    self.assertIsNotNone(owner)
                    self.assertTrue(owner.snapshot()['writer_alive'])
                    start.cancel()
                    with self.assertRaises(asyncio.CancelledError):
                        await start
                    status = spot_api.get_spot_poll_shutdown_status()
                    self.assertEqual(status['tasks'].get('journal_initialization'), 'cancelled_pending')
                    self.assertFalse(status['tasks_settled'])
                    self.assertFalse(await asyncio.wait_for(spot_api.stop_spot_poll_loop(), 2))
                    stopped = spot_api.get_spot_poll_shutdown_status()
                    self.assertEqual(stopped['tasks']['journal_initialization'], 'timeout_pending')
                    self.assertFalse(stopped['complete'])
                    self.assertFalse(owner.snapshot()['writer_alive'])
                    self.assertFalse(journals)
                    with self.assertRaisesRegex(RuntimeError, 'journal initialization shutdown is incomplete'):
                        await asyncio.wait_for(spot_api.start_spot_poll_loop(), .5)
                    self.assertEqual(spot_api.get_spot_poll_shutdown_status(), stopped)
                    self.assertIs(spot_api._spot_observation_queue, owner)
                    release.set()
                    for _ in range(200):
                        if spot_api.get_spot_poll_shutdown_status()['tasks_settled']:
                            break
                        await asyncio.sleep(.01)
                    self.assertEqual(len(journals), 1)
                    self.assertIs(spot_api._spot_diagnostic_journal, journals[0])
                    self.assertTrue(journals[0]._writer_thread.is_alive())
                    with self.assertRaisesRegex(RuntimeError, 'journal initialization shutdown is incomplete'):
                        await spot_api.start_spot_poll_loop()
                    self.assertTrue(await spot_api.stop_spot_poll_loop())
                    self.assertTrue(await asyncio.to_thread(spot_api.stop_spot_diagnostic_request_journal, 2))
                    self.assertFalse(journals[0]._writer_thread.is_alive())
                    self.assertFalse(requests, 'cancelled startup must not dispatch sensor requests')
                    await spot_api.start_spot_poll_loop()
                    self.assertEqual(len(journals), 2)
                    self.assertIsNot(spot_api._spot_diagnostic_journal, journals[0])
                    self.assertIsNot(spot_api._spot_observation_queue, owner)
                    self.assertTrue(await spot_api.stop_spot_poll_loop())
                    self.assertTrue(await asyncio.to_thread(spot_api.stop_spot_diagnostic_request_journal, 2))
                    self.assertTrue(all(not j._writer_thread.is_alive() for j in journals))
                finally:
                    release.set()
                    if not start.done():
                        start.cancel()
                    await asyncio.gather(start, return_exceptions=True)
                    # The RED implementation loses its asyncio handle. Wait for
                    # the real constructor before the fixture closes its writer.
                    for _ in range(200):
                        if journals and (spot_api._spot_diagnostic_journal is journals[0]
                                         or all(not j._writer_thread.is_alive() for j in journals)):
                            break
                        await asyncio.sleep(.01)

    async def test_cancelled_start_keeps_late_journal_failure_in_shutdown_evidence(self):
        async with self.storage_lifecycle_fixture() as (_root, _url, requests):
            spot_api.config.SPOT_OBSERVATION_FACT_ENABLED = True
            entered, release, finished = threading.Event(), threading.Event(), threading.Event()
            recovery_threads = []

            def failed_recovery(journal):
                recovery_threads.append(threading.current_thread())
                entered.set()
                try:
                    if not release.wait(5):
                        raise TimeoutError('test did not release journal recovery')
                    raise OSError('injected journal initialization failure')
                finally:
                    finished.set()

            with patch.object(SpotDiagnosticRequestJournal, '_recover_retained_events', failed_recovery), \
                    patch.object(spot_api, '_SPOT_BACKGROUND_SHUTDOWN_TIMEOUT_SEC', .02):
                start = asyncio.create_task(spot_api.start_spot_poll_loop())
                try:
                    self.assertTrue(await asyncio.to_thread(entered.wait, 2))
                    start.cancel()
                    with self.assertRaises(asyncio.CancelledError):
                        await start
                    self.assertFalse(await spot_api.stop_spot_poll_loop())
                    self.assertFalse(spot_api.get_spot_poll_shutdown_status()['tasks_settled'])
                    release.set()
                    for _ in range(200):
                        if spot_api.get_spot_poll_shutdown_status()['tasks_settled']:
                            break
                        await asyncio.sleep(.01)
                    failed = spot_api.get_spot_poll_shutdown_status()
                    self.assertEqual(failed['tasks']['journal_initialization'], 'failed_late')
                    self.assertFalse(failed['complete'])
                    self.assertTrue(finished.is_set())
                    self.assertEqual(len(recovery_threads), 1)
                    self.assertIsNot(recovery_threads[0], threading.current_thread())
                    with self.assertRaisesRegex(RuntimeError, 'journal initialization shutdown is incomplete'):
                        await spot_api.start_spot_poll_loop()
                    self.assertEqual(spot_api.get_spot_poll_shutdown_status(), failed)
                    self.assertFalse(await spot_api.stop_spot_poll_loop())
                    self.assertEqual(spot_api.get_spot_poll_shutdown_status()['tasks']['journal_initialization'], 'failed')
                    self.assertIsNone(spot_api._spot_diagnostic_journal)
                    self.assertFalse(spot_api._spot_observation_queue.snapshot()['writer_alive'])
                    self.assertFalse(requests)
                finally:
                    release.set()
                    if not start.done():
                        start.cancel()
                    await asyncio.gather(start, return_exceptions=True)
                    self.assertTrue(await asyncio.to_thread(finished.wait, 2))

    async def test_non_poll_tasks_block_restart_until_explicit_reap(self):
        for task_names in (('diagnostics',), ('internal_temperature',), ('diagnostics', 'internal_temperature')):
            with self.subTest(task_names=task_names):
                async with self.storage_lifecycle_fixture() as (_root, _url, requests):
                    spot_api.config.SPOT_OBSERVATION_FACT_ENABLED = True
                    release = asyncio.Event()

                    async def producer():
                        try:
                            await asyncio.Event().wait()
                        except asyncio.CancelledError:
                            await release.wait()
                            raise

                    retained = {}
                    with patch.object(spot_api, '_SPOT_BACKGROUND_SHUTDOWN_TIMEOUT_SEC', .02):
                        try:
                            await spot_api.start_spot_poll_loop()
                            for _ in range(200):
                                if requests:
                                    break
                                await asyncio.sleep(.01)
                            self.assertTrue(requests, 'initial generation must actually collect temperature')
                            poll = spot_api._spot_poll_task
                            owner = spot_api._spot_observation_queue
                            journal = spot_api._spot_diagnostic_journal
                            for name in task_names:
                                attr = '_spot_diagnostics_task' if name == 'diagnostics' else '_internal_temperature_task'
                                previous = getattr(spot_api, attr)
                                self.assertTrue(previous is None or previous.done())
                                retained[name] = asyncio.create_task(producer())
                                setattr(spot_api, attr, retained[name])
                            await asyncio.sleep(0)
                            # An already-running generation remains idempotent.
                            await spot_api.start_spot_poll_loop()
                            self.assertIs(spot_api._spot_poll_task, poll)
                            self.assertFalse(await spot_api.stop_spot_poll_loop())
                            stopped = spot_api.get_spot_poll_shutdown_status()
                            self.assertIsNone(spot_api._spot_poll_task)
                            self.assertIsNone(spot_api._storage_pressure_monitor)
                            self.assertFalse(stopped['complete'])
                            self.assertFalse(owner.snapshot()['writer_alive'])
                            for name, task in retained.items():
                                self.assertFalse(task.done())
                                self.assertEqual(stopped['tasks'][name], 'timeout_pending')
                            request_count = len(requests)
                            with self.assertRaisesRegex(RuntimeError, 'producer shutdown is incomplete'):
                                await spot_api.start_spot_poll_loop()
                            self.assertEqual(spot_api.get_spot_poll_shutdown_status(), stopped)
                            self.assertIs(spot_api._spot_observation_queue, owner)
                            self.assertIs(spot_api._spot_diagnostic_journal, journal)
                            self.assertIsNone(spot_api._spot_poll_task)
                            self.assertIsNone(spot_api._storage_pressure_monitor)
                            for name, task in retained.items():
                                attr = '_spot_diagnostics_task' if name == 'diagnostics' else '_internal_temperature_task'
                                self.assertIs(getattr(spot_api, attr), task)
                            release.set()
                            await asyncio.gather(*retained.values(), return_exceptions=True)
                            await asyncio.sleep(0)
                            completed_late = spot_api.get_spot_poll_shutdown_status()
                            for name in retained:
                                self.assertEqual(completed_late['tasks'][name], 'cancelled_late')
                            # Late completion alone must not erase unreaped evidence.
                            with self.assertRaisesRegex(RuntimeError, 'producer shutdown is incomplete'):
                                await spot_api.start_spot_poll_loop()
                            self.assertEqual(spot_api.get_spot_poll_shutdown_status(), completed_late)
                            self.assertEqual(len(requests), request_count)
                            self.assertTrue(await spot_api.stop_spot_poll_loop())
                            self.assertIsNone(spot_api._spot_diagnostics_task)
                            self.assertIsNone(spot_api._internal_temperature_task)
                            self.assertTrue(await asyncio.to_thread(spot_api.stop_spot_diagnostic_request_journal, 2))
                            await spot_api.start_spot_poll_loop()
                            for _ in range(200):
                                if len(requests) > request_count:
                                    break
                                await asyncio.sleep(.01)
                            self.assertGreater(len(requests), request_count, 'explicit drain must permit new collection')
                            self.assertIsNot(spot_api._spot_observation_queue, owner)
                            self.assertTrue(await spot_api.stop_spot_poll_loop())
                        finally:
                            release.set()
                            await asyncio.gather(*retained.values(), return_exceptions=True)

    async def test_lifespan_partial_spot_start_drains_real_owners(self):
        from backend.FacilityData.shutdown_evidence import read_receipt

        real_monitor_start = StoragePressureMonitor.start
        real_stop = spot_api.stop_spot_poll_loop
        for start_monitor, fail_stop in ((False, False), (True, False), (True, True)):
            with self.subTest(start_monitor=start_monitor, fail_stop=fail_stop):
                self.reset_spot_state()
                async with self.storage_lifecycle_fixture() as (root, _url, requests):
                    self.configure_image_capture(root)
                    spot_api.config.SPOT_OBSERVATION_FACT_ENABLED = True
                    logger = CSVLoggerService()
                    logger.fallback_log_dir = root
                    logger.apply_config(log_path=root, auto_save=True, csv_v1_enabled=False, csv_v2_enabled=True)
                    captured = {}
                    image_bytes = _jpeg_bytes('partial-start')
                    capture_at = time.time()
                    capture_id = ('spotimg_' + datetime.fromtimestamp(capture_at, timezone.utc).strftime('%Y%m%dT%H%M%S%fZ')
                                  + '_' + hashlib.sha256(image_bytes).hexdigest()[:12])
                    expected_snapshot = {
                        'spot_service_instance_id': 'partial-start',
                        'spot_poll_seq': 1,
                        'spot_last_poll_completed_at': '2026-10-29T00:00:00Z',
                        'spot_poll_status': 'success',
                        'spot_raw_validity': 'valid_temperature',
                        'spot_raw_value_text': '450.0',
                    }

                    async def fail_after_actual_stop():
                        self.assertTrue(await real_stop())
                        self.assertTrue(spot_api.get_spot_poll_shutdown_status()['complete'])
                        raise OSError('stop failed after cleanup')

                    def fail_monitor_start(monitor):
                        owner = spot_api._spot_observation_queue
                        image_thread = spot_api._spot_image_capture_thread
                        self.assertTrue(owner.snapshot()['writer_alive'])
                        self.assertIsNotNone(image_thread)
                        self.assertTrue(image_thread.is_alive())
                        self.assertTrue(logger.thread.is_alive())
                        self.assertIsNotNone(spot_api._spot_diagnostic_journal)
                        captured.update(owner=owner, image_thread=image_thread, csv_thread=logger.thread, monitor=monitor)
                        captured['journal_thread'] = spot_api._spot_diagnostic_journal._writer_thread
                        self.assertTrue(captured['journal_thread'].is_alive())
                        if start_monitor:
                            self.assertTrue(real_monitor_start(monitor))
                            captured['monitor_thread'] = monitor._thread
                            self.assertTrue(monitor._thread.is_alive())
                            self.assertTrue(owner.enqueue_detailed(expected_snapshot).accepted)
                            admission = spot_api._maybe_enqueue_spot_image_capture(
                                image_bytes=image_bytes, captured_at=capture_at,
                                image_url='http://synthetic.invalid/image.jpg', source='test',
                                capture_id=capture_id)
                            self.assertEqual(admission.status, 'ACCEPTED')
                        raise OSError('partial SPOT startup failure')

                    with ExitStack() as stack:
                        stack.enter_context(patch.object(backend_app.config, 'APP_DATA_DIR', root / 'appdata'))
                        stack.enter_context(patch.object(backend_app, '_lock_path', root / 'instance.lock'))
                        stack.enter_context(patch.object(backend_app, 'logger_service', logger))
                        # Unrelated services do not connect to devices or watch real
                        # config. SPOT/CSV lifecycle, owned workers and receipts stay real.
                        for service in (backend_app.config_sync_agent, backend_app.config_watch_service,
                                        backend_app.plc_service, backend_app.comm_metrics_logger_service,
                                        backend_app.memory_service):
                            stack.enter_context(patch.object(service, 'start'))
                            stack.enter_context(patch.object(service, 'stop', return_value=True))
                        stack.enter_context(patch.object(StoragePressureMonitor, 'start', fail_monitor_start))
                        if fail_stop:
                            stack.enter_context(patch.object(spot_api, 'stop_spot_poll_loop', fail_after_actual_stop))
                        try:
                            with self.assertRaisesRegex(OSError, 'partial SPOT startup failure'):
                                async with backend_app.lifespan(backend_app.app):
                                    self.fail('partial startup unexpectedly succeeded')
                            self.assertFalse(captured['owner'].snapshot()['writer_alive'],
                                             'partial startup left a storage owner alive')
                            fact_state = captured['owner'].snapshot()
                            self.assertEqual(fact_state['accepted_count'], int(start_monitor))
                            self.assertEqual(fact_state['completed_count'], int(start_monitor))
                            self.assertEqual(fact_state['pending_write_count'], 0)
                            self.assertEqual(fact_state['budget_pending_bytes'], 0)
                            self.assertEqual(fact_state['write_failure_count'], 0)
                            self.assertFalse(captured['image_thread'].is_alive())
                            self.assertFalse(captured['csv_thread'].is_alive())
                            self.assertFalse(captured['journal_thread'].is_alive())
                            if start_monitor:
                                self.assertFalse(captured['monitor_thread'].is_alive())
                                with (root / 'spot_observation_fact.csv').open(encoding='utf-8-sig', newline='') as handle:
                                    facts = list(csv.DictReader(handle))
                                self.assertEqual(facts, [build_spot_observation_fact(expected_snapshot)])
                                self.assertEqual(facts[0]['spot_observation_key'], 'partial-start:1')
                                self.assertEqual(facts[0]['spot_temperature_raw'], '450.0')
                                images = list((root / 'spot_images').rglob('*.jpg'))
                                self.assertEqual(len(images), 1)
                                self.assertEqual(images[0].read_bytes(), image_bytes)
                                image_rows = self.read_spot_image_fact_rows(root)
                                self.assertEqual(len(image_rows), 1)
                                self.assertEqual(image_rows[0]['spot_image_capture_id'], capture_id)
                                self.assertEqual(image_rows[0]['spot_image_sha256'], hashlib.sha256(image_bytes).hexdigest())
                            self.assertIsNone(spot_api._storage_pressure_monitor)
                            self.assertIsNone(spot_api._spot_diagnostic_journal)
                            self.assertIsNone(spot_api._spot_journal_initialization_task)
                            self.assertIsNone(spot_api._spot_poll_task)
                            self.assertFalse((root / 'instance.lock').exists())
                            self.assertEqual(requests, [])
                            self.assertTrue(spot_api.get_spot_poll_shutdown_status()['complete'])
                            self.assertTrue(spot_api.get_spot_image_capture_shutdown_status()['writes_drained'])
                            state = backend_app._get_shutdown_evidence_status()['lifespan']
                            self.assertTrue(state['receipt_verified'])
                            self.assertFalse(state['writer_alive'])
                            final = root / 'appdata' / 'shutdown_evidence' / (state['attempt_id'] + '.final.json')
                            result = read_receipt(final)
                            self.assertTrue(result['stages']['spot_start_attempted'])
                            self.assertTrue(result['stages']['primary_error'])
                            self.assertEqual(result['stage_exit_code'], 2)
                            self.assertEqual(result['stages']['failed_stages'], ['spot_poll'] if fail_stop else [])
                            self.assertTrue(result['image_capture']['writes_drained'])
                            self.assertEqual(result['image_capture']['unfinished_tasks'], 0)
                            self.assertEqual(result['image_capture']['written_count'], int(start_monitor))
                            self.assertEqual(result['image_capture']['pending_payload_bytes'], 0)
                            self.assertTrue(list((root / '.sfl_trace' / logger.logger_service_instance_id).glob('*.trace.jsonl')))
                            trace = logger.get_runtime_state()['persistence_trace']
                            self.assertEqual(trace['failure_count'], 0)
                            self.assertEqual(trace['pending_records'], 0)
                        finally:
                            await real_stop()
                            await asyncio.to_thread(spot_api.stop_spot_image_capture_for_shutdown, 3)
                            await asyncio.to_thread(logger.stop, timeout_sec=3)

    async def test_monitor_stop_timeout_rejects_restart_without_rewriting_shutdown_evidence(self):
        async with self.storage_lifecycle_fixture() as (root, _url, _requests):
            logger = CSVLoggerService()
            logger.apply_config(log_path=root, auto_save=True, csv_v1_enabled=True, csv_v2_enabled=False)
            logger.start()
            locked = False
            try:
                await spot_api.start_spot_poll_loop(storage_sample_provider=logger.get_storage_pressure_samples)
                monitor = spot_api._storage_pressure_monitor
                self.assertIsNotNone(monitor)
                for _ in range(300):
                    if monitor.snapshot().state == 'NORMAL':
                        break
                    await asyncio.sleep(.02)
                self.assertEqual(monitor.snapshot().state, 'NORMAL')
                logger._runtime_lock.acquire()
                locked = True
                # The real provider must wait on its owner, while the loop and
                # monitor snapshots remain responsive and shutdown is bounded.
                await asyncio.sleep(1.2)
                self.assertFalse(await asyncio.wait_for(spot_api.stop_spot_poll_loop(), 5))
                failed_shutdown = spot_api.get_spot_poll_shutdown_status()
                self.assertFalse(failed_shutdown['complete'])
                self.assertFalse(failed_shutdown['pressure_monitor_stopped'])
                with self.assertRaisesRegex(RuntimeError, 'monitor shutdown is incomplete'):
                    await spot_api.start_spot_poll_loop(storage_sample_provider=logger.get_storage_pressure_samples)
                self.assertIs(spot_api._storage_pressure_monitor, monitor)
                self.assertEqual(spot_api.get_spot_poll_shutdown_status(), failed_shutdown,
                                 'rejected restart rewrote the incomplete shutdown evidence')
            finally:
                if locked:
                    logger._runtime_lock.release()
                self.assertTrue(await spot_api.stop_spot_poll_loop())
                await asyncio.to_thread(logger.stop, timeout_sec=3)

    async def test_stop_spot_poll_loop_reports_transport_drain_and_skips_sync_writer_join(
        self,
    ) -> None:
        with (
            patch.object(
                spot_api,
                "_stop_spot_image_refresh_for_shutdown",
                new=AsyncMock(return_value=True),
            ),
            patch.object(
                spot_api,
                "_stop_spot_http_transport",
                new=AsyncMock(return_value=False),
            ),
            patch.object(spot_api, "stop_spot_image_capture_writer") as stop_writer,
            patch.object(
                spot_api,
                "stop_spot_diagnostic_request_journal",
            ) as stop_journal,
        ):
            stopped = await spot_api.stop_spot_poll_loop()

        self.assertFalse(stopped)
        stop_writer.assert_not_called()
        stop_journal.assert_not_called()

    async def test_stop_spot_poll_loop_continues_cleanup_after_task_failure(
        self,
    ) -> None:
        async def fail_before_shutdown() -> None:
            raise RuntimeError("diagnostics failed")

        failed_task = asyncio.create_task(fail_before_shutdown())
        await asyncio.sleep(0)
        spot_api._spot_diagnostics_task = failed_task
        spot_api._spot_poll_task = None
        spot_api._internal_temperature_task = None

        with (
            patch.object(
                spot_api,
                "_stop_spot_image_refresh_for_shutdown",
                new=AsyncMock(return_value=True),
            ) as stop_image_refresh,
            patch.object(
                spot_api,
                "_stop_spot_http_transport",
                new=AsyncMock(return_value=True),
            ) as stop_transport,
        ):
            stopped = await spot_api.stop_spot_poll_loop()

        self.assertFalse(stopped)
        stop_image_refresh.assert_awaited_once_with()
        stop_transport.assert_awaited_once_with()
        self.assertIsNone(spot_api._spot_diagnostics_task)
        self.assertIsNone(spot_api._spot_poll_task)
        self.assertIsNone(spot_api._internal_temperature_task)

    async def test_stop_spot_poll_loop_continues_after_shutdown_helper_exceptions(
        self,
    ) -> None:
        spot_api._spot_diagnostics_task = None
        spot_api._spot_poll_task = None
        spot_api._internal_temperature_task = None

        with (
            patch.object(
                spot_api,
                "_stop_spot_image_refresh_for_shutdown",
                new=AsyncMock(side_effect=RuntimeError("image stop failed")),
            ) as stop_image_refresh,
            patch.object(
                spot_api,
                "_stop_spot_http_transport",
                new=AsyncMock(side_effect=RuntimeError("transport stop failed")),
            ) as stop_transport,
        ):
            stopped = await spot_api.stop_spot_poll_loop()

        self.assertFalse(stopped)
        stop_image_refresh.assert_awaited_once_with()
        stop_transport.assert_awaited_once_with()

    async def test_stop_spot_poll_loop_bounds_stubborn_cancelled_task(self) -> None:
        release_task = asyncio.Event()

        async def stubborn_poll_task() -> None:
            try:
                await asyncio.Event().wait()
            except asyncio.CancelledError:
                await release_task.wait()
                raise

        poll_task = asyncio.create_task(stubborn_poll_task())
        await asyncio.sleep(0)
        spot_api._spot_diagnostics_task = None
        spot_api._spot_poll_task = poll_task
        spot_api._internal_temperature_task = None

        with (
            patch.object(
                spot_api,
                "_SPOT_BACKGROUND_SHUTDOWN_TIMEOUT_SEC",
                0.01,
            ),
            patch.object(
                spot_api,
                "_stop_spot_image_refresh_for_shutdown",
                new=AsyncMock(return_value=True),
            ) as stop_image_refresh,
            patch.object(
                spot_api,
                "_stop_spot_http_transport",
                new=AsyncMock(return_value=True),
            ) as stop_transport,
        ):
            stopped = await spot_api.stop_spot_poll_loop()

        try:
            self.assertFalse(stopped)
            self.assertFalse(poll_task.done())
            stop_image_refresh.assert_awaited_once_with()
            stop_transport.assert_awaited_once_with()
            shutdown = spot_api.get_spot_poll_shutdown_status()
            with self.assertRaisesRegex(RuntimeError, "polling shutdown is incomplete"):
                await spot_api.start_spot_poll_loop()
            self.assertIs(spot_api._spot_poll_task, poll_task)
            self.assertEqual(spot_api.get_spot_poll_shutdown_status(), shutdown)
        finally:
            release_task.set()
            with self.assertRaises(asyncio.CancelledError):
                await poll_task

    async def test_spot_shutdown_records_named_timeout_and_late_completion(self) -> None:
        release_task = asyncio.Event()

        async def stubborn_poll_task() -> None:
            try:
                await asyncio.Event().wait()
            except asyncio.CancelledError:
                await release_task.wait()
                raise

        poll_task = asyncio.create_task(stubborn_poll_task())
        await asyncio.sleep(0)
        spot_api._spot_diagnostics_task = None
        spot_api._spot_poll_task = poll_task
        spot_api._internal_temperature_task = None

        try:
            with (
                patch.object(spot_api, "_SPOT_BACKGROUND_SHUTDOWN_TIMEOUT_SEC", 0.01),
                patch.object(
                    spot_api,
                    "_stop_spot_image_refresh_for_shutdown",
                    new=AsyncMock(return_value=True),
                ),
                patch.object(
                    spot_api,
                    "_stop_spot_http_transport",
                    new=AsyncMock(return_value=True),
                ),
                self.assertLogs("spot_control", level="INFO") as captured,
            ):
                self.assertFalse(await spot_api.stop_spot_poll_loop())
                initial = spot_api.get_spot_poll_shutdown_status()
                self.assertEqual(initial["tasks"]["poll"], "timeout_pending")

                release_task.set()
                with self.assertRaises(asyncio.CancelledError):
                    await poll_task
                await asyncio.sleep(0)

                final = spot_api.get_spot_poll_shutdown_status()
                self.assertEqual(final["tasks"]["poll"], "cancelled_late")
                self.assertTrue(final["tasks_drained"])

            messages = "\n".join(captured.output)
            self.assertIn("task=poll state=timeout_pending", messages)
            self.assertIn("task=poll state=cancelled_late", messages)
        finally:
            release_task.set()
            if not poll_task.done():
                poll_task.cancel()
                with self.assertRaises(asyncio.CancelledError):
                    await poll_task
            spot_api._spot_poll_task = None
            spot_api._spot_diagnostics_task = None
            spot_api._internal_temperature_task = None

    def test_missing_diagnostics_age_uses_schema_safe_null(self) -> None:
        payload = spot_api._missing_spot_diagnostics_payload()
        self.assertIsNone(payload["diagnostics_age_ms"])

    # Async persistence ownership is tested with real writer Events in test_temperature_fact_queue.py.

    async def test_final_observation_drain_keeps_event_loop_alive_for_pending_write(
        self,
    ) -> None:
        write_completed = asyncio.Event()

        async def delayed_write() -> None:
            await asyncio.sleep(0.01)
            write_completed.set()

        write_task = asyncio.create_task(delayed_write())
        spot_api._spot_observation_fact_write_tasks.add(write_task)
        write_task.add_done_callback(
            spot_api._spot_observation_fact_write_tasks.discard
        )
        try:
            self.assertTrue(
                await spot_api.wait_for_spot_observation_fact_writes_drain(
                    timeout_sec=0.2
                )
            )
            self.assertTrue(write_completed.is_set())
        finally:
            if not write_task.done():
                write_task.cancel()
                await asyncio.gather(write_task, return_exceptions=True)
            spot_api._spot_observation_fact_write_tasks.discard(write_task)

    async def test_final_observation_drain_fails_closed_at_timeout(self) -> None:
        release_write = asyncio.Event()
        write_task = asyncio.create_task(release_write.wait())
        spot_api._spot_observation_fact_write_tasks.add(write_task)
        write_task.add_done_callback(
            spot_api._spot_observation_fact_write_tasks.discard
        )
        try:
            self.assertFalse(
                await spot_api.wait_for_spot_observation_fact_writes_drain(
                    timeout_sec=0.01
                )
            )
            self.assertFalse(write_task.done())
        finally:
            release_write.set()
            await write_task
            await asyncio.sleep(0)

    def test_observation_fact_closeout_rejects_completed_failures_and_spool(self) -> None:
        writer = Mock()
        writer.failure_count = 1
        writer.spool_pending_count.return_value = 0
        with patch.object(spot_api, "_spot_observation_fact_writer", writer):
            self.assertFalse(spot_api.spot_observation_fact_writes_drained())

        writer.failure_count = 0
        writer.spool_pending_count.return_value = 1
        with patch.object(spot_api, "_spot_observation_fact_writer", writer):
            self.assertFalse(spot_api.spot_observation_fact_writes_drained())

        writer.spool_pending_count.side_effect = OSError("unreadable spool")
        with patch.object(spot_api, "_spot_observation_fact_writer", writer):
            self.assertFalse(spot_api.spot_observation_fact_writes_drained())

    def test_observation_fact_closeout_rejects_unreadable_restarted_spool(self) -> None:
        with tempfile.TemporaryDirectory() as temp_dir:
            fact_path = Path(temp_dir) / "spot_observation_fact.csv"
            spool_path = Path(temp_dir) / "spot_observation_fact.csv.failed.jsonl"
            writer = SpotObservationFactWriter(fact_path, spool_path=spool_path)
            spool_path.write_text('{"spot_observation_key":"pending"}\n', encoding="utf-8")
            original_open = Path.open

            def fail_spool_read(
                path: Path,
                mode: str = "r",
                *args: object,
                **kwargs: object,
            ):
                if path == spool_path and mode in ("r", "rb"):
                    raise OSError("unreadable restarted spool")
                return original_open(path, mode, *args, **kwargs)

            self.assertEqual(writer.failure_count, 0)
            with (
                patch.object(Path, "open", new=fail_spool_read),
                patch.object(spot_api, "_spot_observation_fact_writer", writer),
            ):
                self.assertFalse(spot_api.spot_observation_fact_writes_drained())

    async def test_connection_test_routes_spot_through_guarded_helper(self) -> None:
        guarded_result = {
            "ok": True,
            "latency_ms": 12,
            "message": "HTTP 200",
        }
        with patch.object(
            backend_app.spot_control,
            "test_spot_http_connection",
            new=AsyncMock(return_value=guarded_result),
        ) as guarded_test:
            response = await backend_app.test_connection(
                backend_app.ConnectionTestPayload(
                    spot=backend_app.ConnectionTarget(
                        url="http://spot.invalid/image.jpg"
                    )
                ),
                build_connection_test_request(),
            )

        self.assertEqual(response, {"results": {"spot": guarded_result}})
        guarded_test.assert_awaited_once_with("http://spot.invalid/image.jpg")

    async def test_connection_tcp_probes_run_off_event_loop_in_parallel(self) -> None:
        both_started = threading.Event()
        release_probes = threading.Event()
        started_targets: list[tuple[str | None, int | None]] = []
        started_lock = threading.Lock()

        def blocking_tcp_probe(
            ip: str | None,
            port: int | None,
            timeout: float = 1.5,
        ) -> dict[str, object]:
            del timeout
            with started_lock:
                started_targets.append((ip, port))
                if len(started_targets) == 2:
                    both_started.set()
            release_probes.wait(timeout=0.5)
            return {
                "ok": True,
                "latency_ms": 1,
                "message": "connected",
            }

        with patch.object(
            backend_app,
            "_test_tcp",
            side_effect=blocking_tcp_probe,
        ):
            request_task = asyncio.create_task(
                backend_app.test_connection(
                    backend_app.ConnectionTestPayload(
                        extruder=backend_app.ConnectionTarget(
                            ip="192.0.2.10",
                            port=12289,
                        ),
                        ls_plc=backend_app.ConnectionTarget(
                            ip="192.0.2.20",
                            port=2004,
                        ),
                    ),
                    build_connection_test_request(),
                )
            )
            try:
                self.assertTrue(
                    await asyncio.to_thread(both_started.wait, 1.0)
                )
                self.assertFalse(request_task.done())
            finally:
                release_probes.set()

            response = await asyncio.wait_for(request_task, timeout=1.0)

        self.assertEqual(
            set(response["results"]),
            {"extruder", "ls_plc"},
        )
        self.assertEqual(
            set(started_targets),
            {
                ("192.0.2.10", 12289),
                ("192.0.2.20", 2004),
            },
        )

    async def test_connection_test_rejects_nonlocal_callers(self) -> None:
        with patch.object(
            backend_app.spot_control,
            "test_spot_http_connection",
            new=AsyncMock(),
        ) as guarded_test:
            with self.assertRaises(HTTPException) as raised:
                await backend_app.test_connection(
                    backend_app.ConnectionTestPayload(
                        spot=backend_app.ConnectionTarget(
                            url="http://spot.invalid/image.jpg"
                        )
                    ),
                    build_connection_test_request("remote.invalid"),
                )

        self.assertEqual(raised.exception.status_code, 403)
        guarded_test.assert_not_awaited()

    async def test_connection_test_rejects_hostile_browser_origin(self) -> None:
        with patch.object(
            backend_app.spot_control,
            "test_spot_http_connection",
            new=AsyncMock(),
        ) as guarded_test:
            with self.assertRaises(HTTPException) as raised:
                await backend_app.test_connection(
                    backend_app.ConnectionTestPayload(
                        spot=backend_app.ConnectionTarget(
                            url="http://spot.invalid/image.jpg"
                        )
                    ),
                    build_connection_test_request(
                        origin="https://untrusted.example",
                        referer="https://untrusted.example/settings",
                    ),
                )

        self.assertEqual(raised.exception.status_code, 403)
        guarded_test.assert_not_awaited()

    async def test_embedded_connection_test_requires_launch_control_token(
        self,
    ) -> None:
        guarded_result = {
            "ok": True,
            "latency_ms": 1,
            "message": "HTTP 200",
        }
        payload = backend_app.ConnectionTestPayload(
            spot=backend_app.ConnectionTarget(
                url="http://spot.invalid/image.jpg"
            )
        )
        with (
            patch.object(
                backend_app,
                "is_embedded_electron",
                return_value=True,
            ),
            patch.dict(
                backend_app.os.environ,
                {"SFL_CONTROL_TOKEN": "launch-secret"},
            ),
            patch.object(
                backend_app.spot_control,
                "test_spot_http_connection",
                new=AsyncMock(return_value=guarded_result),
            ) as guarded_test,
        ):
            with self.assertRaises(HTTPException) as raised:
                await backend_app.test_connection(
                    payload,
                    build_connection_test_request(origin="null"),
                )
            accepted = await backend_app.test_connection(
                payload,
                build_connection_test_request(origin="null"),
                "launch-secret",
            )

        self.assertEqual(raised.exception.status_code, 403)
        self.assertEqual(accepted, {"results": {"spot": guarded_result}})
        guarded_test.assert_awaited_once()

    async def test_connection_test_rejects_concurrent_admission(self) -> None:
        probe_started = asyncio.Event()
        release_probe = asyncio.Event()

        async def blocking_probe(_: str | None) -> dict[str, object]:
            probe_started.set()
            await release_probe.wait()
            return {
                "ok": True,
                "latency_ms": 1,
                "message": "HTTP 200",
            }

        payload = backend_app.ConnectionTestPayload(
            spot=backend_app.ConnectionTarget(
                url="http://spot.invalid/image.jpg"
            )
        )
        with patch.object(
            backend_app.spot_control,
            "test_spot_http_connection",
            side_effect=blocking_probe,
        ):
            first_request = asyncio.create_task(
                backend_app.test_connection(
                    payload,
                    build_connection_test_request(),
                )
            )
            await asyncio.wait_for(probe_started.wait(), timeout=1.0)
            try:
                with self.assertRaises(HTTPException) as raised:
                    await backend_app.test_connection(
                        payload,
                        build_connection_test_request(),
                    )
                self.assertEqual(raised.exception.status_code, 429)
                self.assertEqual(
                    raised.exception.headers,
                    {"Retry-After": "1"},
                )
            finally:
                release_probe.set()
                await first_request

    async def test_connection_test_rate_limits_sequential_spot_probes(self) -> None:
        guarded_result = {
            "ok": True,
            "latency_ms": 1,
            "message": "HTTP 200",
        }
        payload = backend_app.ConnectionTestPayload(
            spot=backend_app.ConnectionTarget(
                url="http://spot.invalid/image.jpg"
            )
        )
        with patch.object(
            backend_app.spot_control,
            "test_spot_http_connection",
            new=AsyncMock(return_value=guarded_result),
        ) as guarded_test:
            first = await backend_app.test_connection(
                payload,
                build_connection_test_request(),
            )
            with self.assertRaises(HTTPException) as raised:
                await backend_app.test_connection(
                    payload,
                    build_connection_test_request(),
                )

        self.assertEqual(first, {"results": {"spot": guarded_result}})
        self.assertEqual(raised.exception.status_code, 429)
        self.assertGreaterEqual(
            int(raised.exception.headers["Retry-After"]),
            29,
        )
        guarded_test.assert_awaited_once()

    async def test_shutdown_helper_drains_capture_event_queued_before_worker_start(self) -> None:
        with tempfile.TemporaryDirectory() as temp_dir:
            log_path = Path(temp_dir)
            self.configure_image_capture(log_path, mode="all")
            event = spot_api._SpotImageCaptureEvent(
                image_bytes=_jpeg_bytes("queued-before-worker"),
                captured_at=time.time(),
                source_url="http://spot.local/live.jpg",
                source="test_shutdown_pending",
                image_age_ms=0.0,
                link_checked_at=None,
                observation_snapshot=None,
            )
            spot_api._SPOT_IMAGE_CAPTURE_QUEUE.put_nowait(event)
            with spot_api._spot_image_capture_lock:
                spot_api._spot_image_capture_enqueued_count += 1

            drained = spot_api.stop_spot_image_capture_for_shutdown(timeout_sec=2.0)
            rows = self.read_spot_image_fact_rows(log_path)
            health = spot_api.get_spot_image_capture_health()
            spot_api._maybe_enqueue_spot_image_capture(
                image_bytes=_jpeg_bytes("after-shutdown"),
                captured_at=time.time(),
                image_url="http://spot.local/live.jpg",
                source="after_shutdown",
                image_age_ms=0.0,
            )
            health_after_enqueue_attempt = spot_api.get_spot_image_capture_health()

        self.assertTrue(drained)
        self.assertEqual(len(rows), 1)
        self.assertEqual(rows[0]["spot_image_source"], "test_shutdown_pending")
        self.assertEqual(health["written_count"], 1)
        self.assertEqual(health_after_enqueue_attempt["enqueued_count"], 1)

    async def test_shutdown_helper_fails_when_queued_capture_write_fails(self) -> None:
        with tempfile.TemporaryDirectory() as temp_dir:
            log_path = Path(temp_dir)
            self.configure_image_capture(log_path, mode="all")
            event = spot_api._SpotImageCaptureEvent(
                image_bytes=_jpeg_bytes("failed-shutdown-write"),
                captured_at=time.time(),
                source_url="http://spot.local/live.jpg",
                source="test_shutdown_failure",
                image_age_ms=0.0,
                link_checked_at=None,
                observation_snapshot=None,
            )
            spot_api._SPOT_IMAGE_CAPTURE_QUEUE.put_nowait(event)
            with spot_api._spot_image_capture_lock:
                spot_api._spot_image_capture_enqueued_count += 1

            original_task_done = spot_api._SPOT_IMAGE_CAPTURE_QUEUE.task_done
            outcome_and_task_done_are_atomic = False

            def assert_atomic_task_done() -> None:
                nonlocal outcome_and_task_done_are_atomic
                acquired = spot_api._spot_image_capture_lock.acquire(blocking=False)
                if acquired:
                    spot_api._spot_image_capture_lock.release()
                outcome_and_task_done_are_atomic = (
                    not acquired and spot_api._spot_image_capture_failure_count == 1
                )
                original_task_done()

            with patch.object(
                SpotImageCaptureWriter,
                "write_capture",
                side_effect=RuntimeError("simulated capture write failure"),
            ), patch.object(
                spot_api._SPOT_IMAGE_CAPTURE_QUEUE,
                "task_done",
                side_effect=assert_atomic_task_done,
            ):
                drained = spot_api.stop_spot_image_capture_for_shutdown(timeout_sec=2.0)
            health = spot_api.get_spot_image_capture_health()

        self.assertFalse(drained)
        self.assertEqual(health["failure_count"], 1)
        self.assertTrue(outcome_and_task_done_are_atomic)

    async def test_capture_failure_log_identifies_orphan_after_recovery_with_default_formatter(self) -> None:
        with tempfile.TemporaryDirectory() as temp_dir:
            log_path = Path(temp_dir)
            self.configure_image_capture(log_path, mode="all")
            writer = spot_api._get_spot_image_capture_writer()
            append_fact = writer._append_fact
            failure = PermissionError(errno.EACCES, "private-path http://secret.invalid/?token=secret")
            failure.winerror = 32
            attempts = 0

            def fail_first_append(fact: Mapping[str, str]) -> None:
                nonlocal attempts
                attempts += 1
                if attempts == 1:
                    raise failure
                append_fact(fact)

            failed_bytes = _jpeg_bytes("orphan-after-fact-append-failure")
            captured_at = time.time()
            for offset, image_bytes in enumerate((failed_bytes, _jpeg_bytes("recovered"))):
                spot_api._SPOT_IMAGE_CAPTURE_QUEUE.put_nowait(spot_api._SpotImageCaptureEvent(
                    image_bytes=image_bytes,
                    captured_at=captured_at + offset,
                    source_url="http://secret.invalid/?token=secret",
                    source="private-source",
                    image_age_ms=0.0,
                    link_checked_at=None,
                    observation_snapshot=None,
                ))
            with spot_api._spot_image_capture_lock:
                spot_api._spot_image_capture_enqueued_count += 2
            output = io.StringIO()
            logger = logging.Logger("capture-failure-test")
            handler = logging.StreamHandler(output)
            self.addCleanup(handler.close)
            logger.addHandler(handler)
            with patch.object(writer, "_append_fact", side_effect=fail_first_append), patch.object(
                spot_api, "_logger", logger,
            ):
                drained = spot_api.stop_spot_image_capture_for_shutdown(timeout_sec=2.0)
            health = spot_api.get_spot_image_capture_health()
            rows = self.read_spot_image_fact_rows(log_path)
            orphans = [path for path in (log_path / "spot_images").rglob("*.jpg")
                       if path.read_bytes() == failed_bytes]

            self.assertFalse(drained)
            self.assertEqual(spot_api._SPOT_IMAGE_CAPTURE_QUEUE.unfinished_tasks, 0)
            self.assertEqual(health["failure_count"], 1)
            self.assertEqual(health["written_count"], 1)
            self.assertIsNone(health["last_error_code"])
            self.assertEqual(len(rows), 1)
            self.assertEqual(len(orphans), 1)
            lines = output.getvalue().splitlines()
            self.assertEqual(len(lines), 1)
            prefix = "SPOT image capture writer failed "
            self.assertTrue(lines[0].startswith(prefix))
            evidence = json.loads(lines[0][len(prefix):])
            self.assertEqual(evidence["schema_version"], 1)
            self.assertEqual(evidence["event"], "spot_image_capture_failure")
            self.assertEqual(evidence["capture_id"], orphans[0].stem)
            self.assertEqual(evidence["image_sha256"], hashlib.sha256(failed_bytes).hexdigest())
            self.assertEqual(evidence["image_bytes"], len(failed_bytes))
            self.assertEqual(evidence["captured_at"], datetime.fromtimestamp(
                captured_at, timezone.utc,
            ).isoformat().replace("+00:00", "Z"))
            self.assertEqual(evidence["error_at"], health["last_error_at"])
            self.assertEqual(evidence["spot_service_instance_id"], "test-spot-service-instance")
            self.assertEqual(evidence["failure_count"], 1)
            self.assertEqual(evidence["stage"], "write_capture")
            self.assertEqual(evidence["error_type"], "PermissionError")
            self.assertEqual(evidence["errno"], errno.EACCES)
            self.assertEqual(evidence["winerror"], 32)
            self.assertNotIn("secret", lines[0])
            self.assertNotIn("private", lines[0])
            self.assertNotIn(temp_dir, lines[0])

    async def test_capture_initialization_failure_with_invalid_time_does_not_stop_queue(self) -> None:
        with tempfile.TemporaryDirectory() as temp_dir:
            log_path = Path(temp_dir)
            self.configure_image_capture(log_path, mode="all")
            writer = spot_api._get_spot_image_capture_writer()
            for captured_at in (float("nan"), time.time()):
                spot_api._SPOT_IMAGE_CAPTURE_QUEUE.put_nowait(spot_api._SpotImageCaptureEvent(
                    image_bytes=_jpeg_bytes("initialization-failure"),
                    captured_at=captured_at,
                    source_url="http://secret.invalid/",
                    source="test",
                    image_age_ms=None,
                    link_checked_at=None,
                    observation_snapshot=None,
                ))
            with spot_api._spot_image_capture_lock:
                spot_api._spot_image_capture_enqueued_count += 2
            output = io.StringIO()
            logger = logging.Logger("capture-initialization-test")
            handler = logging.StreamHandler(output)
            self.addCleanup(handler.close)
            logger.addHandler(handler)
            spot_api._SPOT_IMAGE_CAPTURE_STOP.set()
            with patch.object(spot_api, "_get_spot_image_capture_writer", side_effect=[
                OSError(errno.ENOSPC, "private-path"), writer,
            ]), patch.object(spot_api, "_logger", logger):
                spot_api._spot_image_capture_worker()

            self.assertFalse(spot_api.stop_spot_image_capture_for_shutdown(timeout_sec=2.0))
            self.assertEqual(spot_api._SPOT_IMAGE_CAPTURE_QUEUE.unfinished_tasks, 0)
            health = spot_api.get_spot_image_capture_health()
            self.assertEqual(health["failure_count"], 1)
            self.assertEqual(health["written_count"], 1)
            self.assertIsNone(health["last_error_code"])
            self.assertEqual(len(self.read_spot_image_fact_rows(log_path)), 1)
            lines = output.getvalue().splitlines()
            self.assertEqual(len(lines), 1)
            evidence = json.loads(lines[0].removeprefix("SPOT image capture writer failed "))
            self.assertIsNone(evidence["capture_id"])
            self.assertIsNone(evidence["captured_at"])
            self.assertEqual(evidence["stage"], "writer_initialization")
            self.assertEqual(evidence["errno"], errno.ENOSPC)
            self.assertIsNone(evidence["winerror"])
            self.assertEqual(evidence["error_at"], health["last_error_at"])
            self.assertNotIn("private", lines[0])
            self.assertNotIn("secret", lines[0])
            self.assertNotIn("NaN", lines[0])

    async def test_shutdown_helper_rejects_capture_failures_from_before_shutdown(self) -> None:
        with tempfile.TemporaryDirectory() as temp_dir:
            self.configure_image_capture(Path(temp_dir), mode="all")
            with spot_api._spot_image_capture_lock:
                spot_api._spot_image_capture_failure_count = 1

            drained = spot_api.stop_spot_image_capture_for_shutdown(timeout_sec=2.0)

        self.assertFalse(drained)

    def test_image_writer_initialization_does_not_block_shutdown_snapshot(self) -> None:
        with tempfile.TemporaryDirectory() as temp_dir:
            self.configure_image_capture(Path(temp_dir), mode="all")
            initialization_started = threading.Event()
            release_initialization = threading.Event()
            snapshot_completed = threading.Event()
            initialize = SpotImageCaptureWriter._initialize_manifest_state

            def slow_initialize(writer: SpotImageCaptureWriter) -> None:
                initialization_started.set()
                if not release_initialization.wait(5.0):
                    raise RuntimeError("test initialization was not released")
                initialize(writer)

            def snapshot() -> dict[str, Any]:
                result = spot_api.begin_spot_image_capture_shutdown()
                snapshot_completed.set()
                return result

            with patch.object(SpotImageCaptureWriter, "_initialize_manifest_state", slow_initialize):
                with ThreadPoolExecutor(max_workers=2) as executor:
                    writer_task = executor.submit(spot_api._get_spot_image_capture_writer)
                    try:
                        self.assertTrue(initialization_started.wait(2.0))
                        snapshot_task = executor.submit(snapshot)
                        self.assertTrue(
                            snapshot_completed.wait(1.0),
                            "memory-only shutdown snapshot waited for historical fact I/O",
                        )
                        self.assertTrue(snapshot_task.result(timeout=1.0)["accounting_consistent"])
                    finally:
                        release_initialization.set()
                        writer_task.result(timeout=2.0)

    def test_concurrent_image_writer_requests_construct_one_writer(self) -> None:
        with tempfile.TemporaryDirectory() as temp_dir:
            self.configure_image_capture(Path(temp_dir), mode="all")
            with patch.object(spot_api, "SpotImageCaptureWriter", wraps=SpotImageCaptureWriter) as construct:
                with ThreadPoolExecutor(max_workers=4) as executor:
                    writers = list(executor.map(
                        lambda _: spot_api._get_spot_image_capture_writer(), range(8),
                    ))
            self.assertEqual(construct.call_count, 1)
            self.assertTrue(all(writer is writers[0] for writer in writers))

    def test_config_does_not_wait_for_image_writer_initialization(self) -> None:
        with tempfile.TemporaryDirectory() as temp_dir:
            self.configure_image_capture(Path(temp_dir), mode="all")
            initialization_started = threading.Event()
            release_initialization = threading.Event()
            response_completed = threading.Event()
            initialize = SpotImageCaptureWriter._initialize_manifest_state

            def slow_initialize(writer: SpotImageCaptureWriter) -> None:
                initialization_started.set()
                if not release_initialization.wait(5.0):
                    raise RuntimeError("test initialization was not released")
                initialize(writer)

            def request_config() -> dict[str, Any]:
                result = backend_app.spot_config()
                response_completed.set()
                return result

            with patch.object(SpotImageCaptureWriter, "_initialize_manifest_state", slow_initialize):
                with ThreadPoolExecutor(max_workers=2) as executor:
                    writer_task = executor.submit(spot_api._get_spot_image_capture_writer)
                    try:
                        self.assertTrue(initialization_started.wait(2.0))
                        config_task = executor.submit(request_config)
                        self.assertTrue(
                            response_completed.wait(1.0),
                            "config response waited for historical image fact I/O",
                        )
                        capture = config_task.result(timeout=1.0)["image_capture"]
                        self.assertIsNone(capture["fact_row_count"])
                        self.assertIsNone(capture["fact_sha256"])
                        self.assertFalse(capture["fact_manifest_state_ready"])
                    finally:
                        release_initialization.set()
                        writer_task.result(timeout=2.0)

    def test_image_writer_constructor_failure_can_retry(self) -> None:
        with tempfile.TemporaryDirectory() as temp_dir:
            self.configure_image_capture(Path(temp_dir), mode="all")
            with patch.object(spot_api, "SpotImageCaptureWriter", side_effect=OSError("synthetic read failure")):
                with self.assertRaises(OSError):
                    spot_api._get_spot_image_capture_writer()
            self.assertIsNone(spot_api._spot_image_capture_writer)
            self.assertIsNone(spot_api._spot_image_capture_writer_signature)
            self.assertTrue(spot_api.get_spot_image_capture_shutdown_status()["accounting_consistent"])
            writer = spot_api._get_spot_image_capture_writer()
            self.assertIs(writer, spot_api._spot_image_capture_writer)
            self.assertEqual(writer.fact_row_count, 0)

    def test_cold_config_reports_unknown_manifest_without_starting_file_scan(self) -> None:
        with tempfile.TemporaryDirectory() as temp_dir:
            self.configure_image_capture(Path(temp_dir), mode="all")
            with patch.object(spot_api, "SpotImageCaptureWriter", wraps=SpotImageCaptureWriter) as construct:
                response = TestClient(backend_app.app).get("/api/spot/config")
            construct.assert_not_called()
            self.assertEqual(response.status_code, 200)
            capture = response.json()["image_capture"]
            self.assertIsNone(capture["fact_row_count"])
            self.assertIsNone(capture["fact_sha256"])
            self.assertFalse(capture["fact_manifest_state_ready"])

    def test_public_config_keeps_bridge_and_counts_without_sensor_sources(self) -> None:
        sensor_url = "http://test-user:test-token@sensor.invalid/temperature?key=secret-query"
        focus_url = "http://test-user:test-token@focus.invalid/control?key=secret-query"
        diagnostics = {
            "image_status": "ok",
            "image_upstream_request_count": 3,
            "temperature_last_url": sensor_url,
            "internal_temperature_last_url": sensor_url,
            "spot_temperature_url": sensor_url,
            "last_error_message": f"upstream failed: {sensor_url}",
            "diagnostic_request_journal": {"address": sensor_url},
        }
        with (
            patch.object(spot_api.config, "SPOT_FOCUS_URL", focus_url),
            patch.object(spot_api.config, "SPOT_ACTUATOR_URL", focus_url),
            patch.object(spot_api.config, "SPOT_ACTUATOR_IP", "focus.invalid"),
            patch.object(spot_api, "get_spot_diagnostics", return_value=diagnostics),
        ):
            response = TestClient(backend_app.app).get("/api/spot/config")
        self.assertEqual(response.status_code, 200)
        body = response.json()
        self.assertEqual(body["image_url"], "/api/spot/live_image.jpg")
        self.assertEqual(body["snapshot_image_url"], "/api/spot/image.jpg")
        self.assertTrue(body["focus_enabled"])
        self.assertTrue(body["focus_diagnostics"]["focus_points_to_actuator_ip"])
        self.assertEqual(body["image"], {"image_status": "ok", "image_upstream_request_count": 3})
        for raw in ("sensor.invalid", "focus.invalid", "test-token", "secret-query"):
            self.assertNotIn(raw, response.text)

    def test_public_storage_availability_does_not_erase_earlier_failures(self) -> None:
        from backend.FacilityData.persistence_pressure import storage_pressure_report

        sample = StoragePressureSample("image_jpeg", 7, "a" * 64, True, "available", probe_status="available")
        recovered = storage_pressure_report(samples=(sample,), age=0.1, now=100.)
        self.assertEqual(recovered["current_storage_availability"], "available")
        with (patch.object(spot_api, 'get_spot_storage_pressure_report', side_effect=lambda: dict(recovered)),
              patch.object(backend_app.logger_service, '_csv_write_failure_count', 2)):
            client = TestClient(backend_app.app)
            try:
                status = [client.get(path).json()["storage_persistence"] for path in ('/health', '/api/spot/config')]
            finally:
                client.close()
        for body in status:
            self.assertEqual(body["current_storage_availability"], "available")
            self.assertEqual(body["pending_recovery"], 0)
            self.assertEqual(body["historical_integrity"]["status"], "FAILURE_OBSERVED")
            self.assertEqual(body["historical_integrity"]["counts"]["csv"]["write_failure_count"], 2)
            self.assertEqual(body["destinations"][0]["config_generation"], 7)

    def test_config_does_not_wait_for_image_fact_file_lock(self) -> None:
        with tempfile.TemporaryDirectory() as temp_dir:
            self.configure_image_capture(Path(temp_dir), mode="all")
            spot_api._get_spot_image_capture_writer()
            file_lock_held = threading.Event()
            release_file_lock = threading.Event()
            response_completed = threading.Event()

            def hold_file_lock() -> None:
                with spot_image_fact._SPOT_IMAGE_FACT_FILE_LOCK:
                    file_lock_held.set()
                    if not release_file_lock.wait(5.0):
                        raise RuntimeError("test file lock was not released")

            def request_config() -> dict[str, Any]:
                result = backend_app.spot_config()
                response_completed.set()
                return result

            with ThreadPoolExecutor(max_workers=2) as executor:
                lock_task = executor.submit(hold_file_lock)
                try:
                    self.assertTrue(file_lock_held.wait(2.0))
                    config_task = executor.submit(request_config)
                    self.assertTrue(response_completed.wait(1.0))
                    capture = config_task.result(timeout=1.0)["image_capture"]
                    self.assertIsNone(capture["fact_row_count"])
                    self.assertIsNone(capture["fact_sha256"])
                    self.assertFalse(capture["fact_manifest_state_ready"])
                finally:
                    release_file_lock.set()
                    lock_task.result(timeout=2.0)

    def test_config_does_not_report_previous_path_manifest_after_path_change(self) -> None:
        with tempfile.TemporaryDirectory() as temp_dir:
            first_path = Path(temp_dir) / "first"
            self.configure_image_capture(first_path, mode="all")
            previous = spot_api._get_spot_image_capture_writer()
            self.configure_image_capture(Path(temp_dir) / "second", mode="all")
            capture = backend_app.spot_config()["image_capture"]
            self.assertFalse(capture["fact_manifest_state_ready"])
            self.assertIsNone(capture["fact_row_count"])
            self.assertIsNone(capture["fact_sha256"])
            self.assertIs(spot_api._spot_image_capture_writer, previous)
            # Evidence consumers still initialize and validate the new path.
            self.assertTrue(spot_api.get_spot_image_capture_health()["fact_manifest_state_ready"])
            current = spot_api._spot_image_capture_writer
            assert current is not None
            self.assertNotEqual(current.fact_path, previous.fact_path)
            self.assertTrue(backend_app.spot_config()["image_capture"]["fact_manifest_state_ready"])

    def test_image_capture_health_separates_worker_writes_from_fact_rows(self) -> None:
        with tempfile.TemporaryDirectory() as temp_dir:
            log_path = Path(temp_dir)
            self.configure_image_capture(log_path, mode="all")
            captured_at = 1782910800.123456
            image_bytes = _jpeg_bytes("health-row-count-dedupe")

            for _ in range(2):
                spot_api._maybe_enqueue_spot_image_capture(
                    image_bytes=image_bytes,
                    captured_at=captured_at,
                    image_url="http://spot.local/image.jpg",
                    source="official_image_jpg",
                    image_age_ms=0.0,
                )
                self.assertTrue(spot_api.flush_spot_image_capture_queue(timeout_sec=2.0))

            rows = self.read_spot_image_fact_rows(log_path)
            health = spot_api.get_spot_image_capture_health()
            manifest_stats = spot_api.get_spot_image_capture_manifest_stats(
                fact_path=log_path / "spot_image_fact.csv",
            )

            self.assertEqual(len(rows), 1)
            self.assertEqual(health["written_count"], 2)
            self.assertEqual(health["fact_row_count"], 1)
            self.assertIsNotNone(manifest_stats)
            assert manifest_stats is not None
            self.assertTrue(manifest_stats["fact_manifest_state_ready"])
            self.assertEqual(
                health["fact_sha256"],
                hashlib.sha256(
                    (log_path / "spot_image_fact.csv").read_bytes()
                ).hexdigest(),
            )
            self.assertEqual(
                manifest_stats["fact_sha256"],
                health["fact_sha256"],
            )
            config_capture = backend_app.spot_config()["image_capture"]
            self.assertTrue(config_capture["fact_manifest_state_ready"])
            self.assertEqual(config_capture["fact_row_count"], 1)
            self.assertEqual(config_capture["fact_sha256"], health["fact_sha256"])
            # An external append must invalidate even the nonblocking snapshot.
            with (log_path / "spot_image_fact.csv").open("ab") as handle:
                handle.write(b"external-change\n")
            invalid_capture = backend_app.spot_config()["image_capture"]
            self.assertFalse(invalid_capture["fact_manifest_state_ready"])
            self.assertIsNone(invalid_capture["fact_sha256"])
            self.assertEqual(spot_api._spot_image_capture_fact_stats(), (1, None, False))
            writer = spot_api._spot_image_capture_writer
            assert writer is not None
            with self.assertRaises(RuntimeError):
                _ = writer.fact_sha256

    def test_image_capture_writer_dedupes_same_capture_id_after_restart(self) -> None:
        with tempfile.TemporaryDirectory() as temp_dir:
            log_path = Path(temp_dir)
            capture_root = log_path / "spot_images"
            captured_at = 1782910800.123456
            link_checked_at = captured_at + 0.1
            image_bytes = _jpeg_bytes("dedupe-capture")
            snapshot = {
                "spot_service_instance_id": "test-spot-service-instance",
                "spot_poll_seq": 101,
                "spot_last_poll_completed_at": "2026-07-01T01:00:00Z",
                "_spot_last_poll_completed_at_epoch": captured_at,
                "spot_poll_status": "success",
                "temperature_output_status": "under_range",
            }

            first_writer = SpotImageCaptureWriter(log_path=log_path, capture_root=capture_root)
            first_fact = first_writer.write_capture(
                image_bytes=image_bytes,
                captured_at=captured_at,
                source_url="http://spot.local/image.jpg",
                source="test",
                image_age_ms=0.0,
                link_checked_at=link_checked_at,
                observation_snapshot=snapshot,
            )
            restarted_writer = SpotImageCaptureWriter(log_path=log_path, capture_root=capture_root)
            second_fact = restarted_writer.write_capture(
                image_bytes=image_bytes,
                captured_at=captured_at,
                source_url="http://spot.local/image.jpg",
                source="test",
                image_age_ms=0.0,
                link_checked_at=link_checked_at,
                observation_snapshot=snapshot,
            )

            rows = self.read_spot_image_fact_rows(log_path)
            self.assertEqual(len(rows), 1)
            self.assertEqual(second_fact, first_fact)
            self.assertEqual(rows[0]["spot_image_capture_id"], first_fact["spot_image_capture_id"])
            self.assertTrue((log_path / first_fact["spot_image_path"]).exists())

    def test_image_capture_writer_does_not_scan_history_for_new_capture(self) -> None:
        with tempfile.TemporaryDirectory() as temp_dir:
            log_path = Path(temp_dir)
            capture_root = log_path / "spot_images"
            historical_captured_at = time.time()
            historical_image_bytes = _jpeg_bytes("historical-capture")
            first_writer = SpotImageCaptureWriter(log_path=log_path, capture_root=capture_root)
            first_writer.write_capture(
                image_bytes=historical_image_bytes,
                captured_at=historical_captured_at,
                source_url="http://spot.local/image.jpg",
                source="test",
                image_age_ms=0.0,
                link_checked_at=None,
                observation_snapshot=None,
            )
            historical_fact_mtime = time.time() - 10.0
            os.utime(
                first_writer.fact_path,
                (historical_fact_mtime, historical_fact_mtime),
            )

            restarted_writer = SpotImageCaptureWriter(log_path=log_path, capture_root=capture_root)
            with patch.object(
                restarted_writer,
                "_load_known_facts_by_capture_id",
                side_effect=AssertionError("new capture must not scan historical facts"),
            ):
                first_current_fact = restarted_writer.write_capture(
                    image_bytes=_jpeg_bytes("new-capture"),
                    captured_at=historical_fact_mtime + 1.0,
                    source_url="http://spot.local/image.jpg",
                    source="test",
                    image_age_ms=0.0,
                    link_checked_at=None,
                    observation_snapshot=None,
                )
                (log_path / first_current_fact["spot_image_path"]).unlink()
                duplicate_current_fact = restarted_writer.write_capture(
                    image_bytes=_jpeg_bytes("new-capture"),
                    captured_at=historical_fact_mtime + 1.0,
                    source_url="http://spot.local/image.jpg",
                    source="test",
                    image_age_ms=0.0,
                    link_checked_at=None,
                    observation_snapshot=None,
                )
                restarted_writer.write_capture(
                    image_bytes=_jpeg_bytes("queued-new-capture"),
                    captured_at=historical_fact_mtime + 2.0,
                    source_url="http://spot.local/image.jpg",
                    source="test",
                    image_age_ms=0.0,
                    link_checked_at=None,
                    observation_snapshot=None,
                )
            restarted_writer.write_capture(
                image_bytes=historical_image_bytes,
                captured_at=historical_captured_at,
                source_url="http://spot.local/image.jpg",
                source="test",
                image_age_ms=0.0,
                link_checked_at=None,
                observation_snapshot=None,
            )

            rows = self.read_spot_image_fact_rows(log_path)

        self.assertEqual(len(rows), 3)
        self.assertEqual(duplicate_current_fact, first_current_fact)

    def test_event_mode_captures_under_range_snapshot_and_skips_valid_snapshot(self) -> None:
        with tempfile.TemporaryDirectory() as temp_dir:
            log_path = Path(temp_dir)
            self.configure_image_capture(log_path, mode="event")
            spot_api.config.SPOT_IP = "spot.local"
            image_bytes = _jpeg_bytes("event-capture")

            self.set_spot_temperature_snapshot(spot_poll_seq=1, spot_raw_validity="valid_temperature")
            spot_api._maybe_enqueue_spot_image_capture(
                image_bytes=image_bytes,
                captured_at=time.time(),
                image_url="http://spot.local/image.jpg",
                source="official_image_jpg",
                image_age_ms=0.0,
            )
            self.assertTrue(spot_api.flush_spot_image_capture_queue(timeout_sec=1.0))
            self.assertEqual(self.read_spot_image_fact_rows(log_path), [])

            self.set_spot_temperature_snapshot(
                spot_poll_seq=2,
                spot_raw_validity="invalid_sentinel",
                spot_device_status_code="temperature_under_range",
                spot_diagnostic_evidence_codes='["target_out_of_fov_evidence"]',
            )
            spot_api._maybe_enqueue_spot_image_capture(
                image_bytes=image_bytes,
                captured_at=time.time(),
                image_url="http://spot.local/image.jpg",
                source="official_image_jpg",
                image_age_ms=0.0,
            )
            self.assertTrue(spot_api.flush_spot_image_capture_queue(timeout_sec=2.0))
            rows = self.read_spot_image_fact_rows(log_path)

            self.assertEqual(len(rows), 1)
            self.assertEqual(rows[0]["spot_image_linked_observation_key"], "test-spot-service-instance:2")
            self.assertEqual(rows[0]["temperature_output_status_nearest"], "under_range")

    def test_image_capture_drops_oversized_payload_before_writer(self) -> None:
        with tempfile.TemporaryDirectory() as temp_dir:
            log_path = Path(temp_dir)
            self.configure_image_capture(log_path, mode="all", max_bytes=4)

            spot_api._maybe_enqueue_spot_image_capture(
                image_bytes=b"12345",
                captured_at=time.time(),
                image_url="http://spot.local/image.jpg",
                source="official_image_jpg",
                image_age_ms=0.0,
            )

            self.assertTrue(spot_api.flush_spot_image_capture_queue(timeout_sec=1.0))
            self.assertEqual(self.read_spot_image_fact_rows(log_path), [])
            health = spot_api.get_spot_image_capture_health()
            self.assertEqual(health["dropped_count"], 1)
            self.assertEqual(health["dropped_oversize_count"], 1)
            self.assertEqual(health["dropped_queue_full_count"], 0)

    def test_image_drop_reasons_preserve_size_boundary_queue_and_shutdown_accounting(self) -> None:
        with tempfile.TemporaryDirectory() as temp_dir:
            self.configure_image_capture(Path(temp_dir), mode="all")
            image_bytes = _jpeg_bytes("queue-size-boundary")
            spot_api.config.SPOT_IMAGE_CAPTURE_MAX_BYTES = len(image_bytes)

            def enqueue(payload: bytes) -> None:
                spot_api._maybe_enqueue_spot_image_capture(
                    image_bytes=payload, captured_at=time.time(),
                    image_url="http://spot.local/image.jpg", source="test",
                )

            with patch.object(spot_api, "_SPOT_IMAGE_CAPTURE_QUEUE", queue.Queue(maxsize=1)):
                with patch.object(spot_api, "_start_spot_image_capture_worker"):
                    enqueue(image_bytes)  # Equal to the maximum is accepted.
                    enqueue(image_bytes)  # Same size, but the queue is full.
                    enqueue(image_bytes + b"x")  # Exceeds the size maximum.
                    spot_api.config.SPOT_IMAGE_CAPTURE_MODE = "off"
                    enqueue(image_bytes + b"x")  # Policy off is not a drop.
                    spot_api.config.SPOT_IMAGE_CAPTURE_MODE = "all"
                    spot_api.config.SPOT_IMAGE_CAPTURE_MIN_INTERVAL_SEC = 10.0
                    enqueue(image_bytes)  # Interval exclusion is not a drop.
                before = spot_api.begin_spot_image_capture_shutdown()
                self.assertTrue(spot_api.stop_spot_image_capture_for_shutdown(timeout_sec=2.0))
                after = spot_api.get_spot_image_capture_shutdown_status()
                health = spot_api.get_spot_image_capture_health()
                rows = self.read_spot_image_fact_rows(Path(temp_dir))

            self.assertEqual(before["enqueued_count"], 1)
            self.assertEqual(before["unfinished_tasks"], 1)
            self.assertEqual(after["written_count"], 1)
            self.assertEqual(len(rows), 1)
            for result in (before, after, health):
                self.assertEqual(result["dropped_count"], 2)
                self.assertEqual(result["dropped_oversize_count"], 1)
                self.assertEqual(result["dropped_queue_full_count"], 1)
                self.assertEqual(result["failure_count"], 0)
            self.assertTrue(after["writes_drained"])
            self.assertTrue(after["accounting_consistent"])
            self.assertTrue(after["integrity_unresolved"])

    def test_image_capture_writer_rebuilds_when_capture_path_changes(self) -> None:
        with tempfile.TemporaryDirectory() as temp_dir:
            log_path = Path(temp_dir)
            self.configure_image_capture(log_path, mode="all")
            image_bytes = _jpeg_bytes("writer-reload")

            spot_api.config.SPOT_IMAGE_CAPTURE_PATH = "spot_images_a"
            spot_api._maybe_enqueue_spot_image_capture(
                image_bytes=image_bytes,
                captured_at=time.time(),
                image_url="http://spot.local/image.jpg",
                source="official_image_jpg",
                image_age_ms=0.0,
            )
            self.assertTrue(spot_api.flush_spot_image_capture_queue(timeout_sec=2.0))

            spot_api.config.SPOT_IMAGE_CAPTURE_PATH = "spot_images_b"
            spot_api._maybe_enqueue_spot_image_capture(
                image_bytes=image_bytes,
                captured_at=time.time(),
                image_url="http://spot.local/image.jpg",
                source="official_image_jpg",
                image_age_ms=0.0,
            )
            self.assertTrue(spot_api.flush_spot_image_capture_queue(timeout_sec=2.0))

            rows = self.read_spot_image_fact_rows(log_path)
            self.assertEqual(len(rows), 2)
            self.assertTrue(rows[0]["spot_image_path"].startswith("spot_images_a/"))
            self.assertTrue(rows[1]["spot_image_path"].startswith("spot_images_b/"))
            self.assertTrue((log_path / rows[0]["spot_image_path"]).exists())
            self.assertTrue((log_path / rows[1]["spot_image_path"]).exists())

    def test_image_capture_retention_preserves_unreviewed_managed_orphans(self) -> None:
        with tempfile.TemporaryDirectory() as temp_dir:
            log_path = Path(temp_dir)
            capture_root = log_path / "absolute_capture_root"
            old_day_dir = capture_root / "2026" / "06" / "28"
            new_day_dir = capture_root / "2026" / "06" / "29"
            manual_dir = capture_root / "manual"
            old_day_dir.mkdir(parents=True)
            new_day_dir.mkdir(parents=True)
            manual_dir.mkdir(parents=True)
            stale_managed = old_day_dir / "spotimg_20260628T000000000000Z_deadbeef1234.jpg"
            stale_general = old_day_dir / "operator-note.txt"
            stale_lookalike_in_date_tree = old_day_dir / "spotimg_manual.jpg"
            stale_lookalike_outside_date_tree = manual_dir / "spotimg_20260628T000000000000Z_deadbeef1234.jpg"
            fresh_managed = new_day_dir / "spotimg_20260629T000000000000Z_deadbeef1234.jpg"

            now = time.time()
            old_mtime = now - (3 * 86400.0)
            for path in (stale_managed, stale_general, stale_lookalike_in_date_tree, stale_lookalike_outside_date_tree):
                path.write_bytes(b"old")
                os.utime(path, (old_mtime, old_mtime))
            fresh_managed.write_bytes(b"new")

            writer = SpotImageCaptureWriter(
                log_path=log_path,
                capture_root=capture_root,
                retention_days=1,
                last_cleanup_at=0.0,
            )
            with patch.object(spot_image_fact.time, "perf_counter", return_value=0.0):
                writer._cleanup_retention(now)

            self.assertTrue(stale_managed.exists())
            self.assertTrue(stale_general.exists())
            self.assertTrue(stale_lookalike_in_date_tree.exists())
            self.assertTrue(stale_lookalike_outside_date_tree.exists())
            self.assertTrue(fresh_managed.exists())

    async def test_live_after_waits_unlocked_and_reuses_one_refresh_across_clients(self) -> None:
        from backend.FacilityData.drivers import spot_live_delivery as live

        spot_api.config.SPOT_IP = "spot.local"
        spot_api.config.SPOT_IMAGE_CAPTURE_ENABLED = False
        payload = _jpeg_bytes("same-bytes")
        ttl = spot_api.get_spot_live_image_refresh_interval_sec()
        ready, wake, started, finish = (asyncio.Event() for _ in range(4))
        waiting = []
        now = [10.0]
        clock = SimpleNamespace(time=time.time, monotonic=lambda: now[0],
                                get_clock_info=time.get_clock_info, perf_counter=time.perf_counter)

        async def sleep(delay):
            self.assertFalse(spot_api._img_fetch_lock.locked())
            self.assertFalse(spot_api._spot_device_request_lock.locked())
            self.assertTrue(0 < delay <= .1)
            waiting.append(delay)
            if len(waiting) == 3:
                ready.set()
            await wake.wait()

        async def request(*args, **kwargs):
            if now[0] != 10.0:
                started.set()
                await finish.wait()
            return payload

        async with httpx.AsyncClient(transport=httpx.ASGITransport(backend_app.app), base_url="http://unit") as client:
            with (patch.object(spot_api, "_request_spot_image", AsyncMock(side_effect=request)) as upstream,
                  patch.object(spot_api, "time", clock), patch.object(live, "time", clock),
                  patch.object(live, "asyncio", SimpleNamespace(sleep=sleep))):
                url = "/api/spot/live_image.jpg?after="
                first = await client.get(url + "start", headers={"Origin": "http://unit"})
                receipt = first.headers["X-Spot-Receipt"]
                self.assertIn("X-Spot-Receipt", first.headers["access-control-expose-headers"])
                self.assertEqual((await client.get(url + receipt)).headers["X-Spot-Decision"], "too_early")
                now[0] += ttl - .025
                for path in (url + "bad", "/api/spot/image.jpg?after=" + receipt, url.split("?")[0]):
                    self.assertNotIn("X-Spot-Receipt", (await client.get(path)).headers)
                calls = [asyncio.create_task(live.fetch_live_after(receipt)) for _ in range(3)]
                try:
                    await asyncio.wait_for(ready.wait(), 3)
                    self.assertEqual(upstream.await_count, 1)
                    async with spot_api._spot_device_request_lock:
                        now[0] += .026
                    wake.set()
                    await asyncio.wait_for(started.wait(), 3)
                    calls[0].cancel()
                    with self.assertRaises(asyncio.CancelledError):
                        await calls[0]
                    finish.set()
                    results = await asyncio.wait_for(asyncio.gather(*calls[1:]), 3)
                    self.assertEqual(upstream.await_count, 2)
                    self.assertEqual(len({meta["capture_id"] for _, meta in results}), 1)
                    for body, meta in results:
                        self.assertEqual(body, payload)
                        self.assertNotEqual(meta["capture_id"], receipt)
                        self.assertEqual(meta["delivery_headers"]["X-Spot-Decision"], "expiry_wait")
                    other = await client.get(url + receipt)
                    self.assertEqual(other.headers["X-Spot-Decision"], "other_receipt")
                    self.assertEqual(other.headers["X-Spot-Image-Source"], "cache")
                finally:
                    wake.set()
                    finish.set()
                    await asyncio.gather(*calls, return_exceptions=True)

    async def test_live_after_preserves_pressure_shutdown_generation_and_failure(self) -> None:
        from backend.FacilityData.drivers import spot_live_delivery as live

        spot_api.config.SPOT_IP = "spot.local"
        spot_api.config.SPOT_IMAGE_CAPTURE_ENABLED = False
        with patch.object(spot_api, "_request_spot_image", AsyncMock(return_value=_jpeg_bytes("cached"))) as fetch:
            _, first = await live.fetch_live_after("start")
            receipt = first["capture_id"]
            ttl = spot_api.get_spot_live_image_refresh_interval_sec()
            entry = spot_api._img_cache_entry
            monitor = Mock()
            monitor.snapshot.return_value.state = "PERSISTENCE_BLOCKED"
            for scenario in ("pressure", "stop", "replace", "cancel", "early_wake", "error"):
                with self.subTest(scenario=scenario), ExitStack() as stack:
                    stack.enter_context(patch.object(spot_api, "_img_accepting_requests", True))
                    stack.enter_context(patch.object(spot_api, "_spot_image_production", None))
                    stack.enter_context(patch.object(spot_api, "_storage_pressure_monitor", None))
                    def age(seconds):
                        spot_api._img_cache_entry = replace(entry, captured_at_monotonic=time.monotonic()-seconds)
                    age(ttl-.06)
                    async def wake(delay):
                        if scenario == "cancel":
                            raise asyncio.CancelledError
                        if scenario == "stop":
                            spot_api._img_accepting_requests = False
                        if scenario == "replace":
                            spot_api._spot_image_production = object()
                        if scenario == "error":
                            age(ttl+.01)
                            fetch.side_effect = spot_api.SpotImageFetchError(
                                "upstream-timeout", "timeout", image_url="http://spot.local/image.jpg", upstream_status=None)
                    pause = AsyncMock(side_effect=wake)
                    stack.enter_context(patch.object(live, "asyncio", SimpleNamespace(sleep=pause)))
                    if scenario == "pressure":
                        spot_api._storage_pressure_monitor = monitor
                        _, meta = await live.fetch_live_after(receipt)
                        self.assertTrue(meta["image_upstream_suppressed"])
                        self.assertEqual(meta["delivery_headers"]["X-Spot-Decision"], "pressure_bypass")
                        pause.assert_not_awaited()
                    elif scenario == "early_wake":
                        _, meta = await live.fetch_live_after(receipt)
                        self.assertEqual(meta["capture_id"], receipt)
                        pause.assert_awaited_once()
                    else:
                        error = asyncio.CancelledError if scenario == "cancel" else spot_api.SpotImageFetchError
                        with self.assertRaises(error):
                            await live.fetch_live_after(receipt)
                    self.assertEqual(fetch.await_count, 2 if scenario == "error" else 1)

    async def test_official_image_resource_is_cached_for_the_configured_interval(self) -> None:
        spot_api.config.SPOT_IP = "spot.local"
        spot_api.config.SPOT_REFRESH_INTERVAL = 3.0
        image_bytes = _jpeg_bytes("official-image")
        request_mock = AsyncMock(return_value=image_bytes)

        with patch.object(spot_api, "_request_spot_image", request_mock):
            first_data, first_meta = await spot_api.fetch_image_async()
            cached_results = await asyncio.gather(
                *(spot_api.fetch_image_async() for _ in range(20))
            )

        self.assertEqual(first_data, image_bytes)
        self.assertTrue(all(data == image_bytes for data, _meta in cached_results))
        self.assertEqual(request_mock.await_count, 1)
        self.assertEqual(request_mock.await_args_list[0].args[1], "http://spot.local/image.jpg")
        self.assertEqual(first_meta["image_path"], "/image.jpg")
        self.assertEqual(first_meta["source"], "upstream")
        self.assertTrue(all(meta["source"] == "cache" for _data, meta in cached_results))
        self.assertTrue(
            all(meta["captured_at"] == first_meta["captured_at"] for _data, meta in cached_results)
        )
        self.assertTrue(all(meta["age_ms"] >= 0.0 for _data, meta in cached_results))
        diagnostics = spot_api.get_spot_diagnostics()
        self.assertEqual(diagnostics["image_cache_hit_count"], 20)
        self.assertEqual(diagnostics["image_downstream_request_count"], 21)
        self.assertEqual(diagnostics["image_snapshot_downstream_request_count"], 21)
        self.assertEqual(diagnostics["image_live_downstream_request_count"], 0)

    def test_official_image_url_rejects_target_and_path_injection(self) -> None:
        valid_cases = {
            "10.1.10.50": "http://10.1.10.50/image.jpg",
            "spot-camera.local": "http://spot-camera.local/image.jpg",
            "127.0.0.1:8080": "http://127.0.0.1:8080/image.jpg",
        }
        for configured_host, expected_url in valid_cases.items():
            with self.subTest(configured_host=configured_host):
                spot_api.config.SPOT_IP = configured_host
                self.assertEqual(spot_api._resolve_spot_image_url(), expected_url)

        for configured_host in (
            "http://10.1.10.50",
            "10.1.10.50/alternate",
            "10.1.10.50?route=",
            "10.1.10.50#fragment",
            "user@10.1.10.50",
            "10.1.10.50:invalid",
            "10.1.10.50 image",
        ):
            with self.subTest(configured_host=configured_host):
                spot_api.config.SPOT_IP = configured_host
                with self.assertRaises(spot_api.SpotImageConfigError):
                    spot_api._resolve_spot_image_url()

    async def test_image_cache_is_not_reused_after_spot_ip_changes(self) -> None:
        spot_api.config.SPOT_IP = "spot-a.local"
        spot_api.config.SPOT_REFRESH_INTERVAL = 10.0

        async def request_image(_client: httpx.AsyncClient, image_url: str, *, profile: str = 'snapshot') -> bytes:
            if image_url == "http://spot-a.local/image.jpg":
                return _jpeg_bytes("spot-a")
            if image_url == "http://spot-b.local/image.jpg":
                return _jpeg_bytes("spot-b")
            self.fail(f"unexpected image URL: {image_url}")

        with patch.object(
            spot_api,
            "_request_spot_image",
            side_effect=request_image,
        ) as request_mock:
            first_data, _first_meta = await spot_api.fetch_image_async()
            spot_api.config.SPOT_IP = "spot-b.local"
            second_data, second_meta = await spot_api.fetch_image_async()

        self.assertEqual(first_data, _jpeg_bytes("spot-a"))
        self.assertEqual(second_data, _jpeg_bytes("spot-b"))
        self.assertEqual(second_meta["source"], "upstream")
        self.assertEqual(
            [call.args[1] for call in request_mock.await_args_list],
            [
                "http://spot-a.local/image.jpg",
                "http://spot-b.local/image.jpg",
            ],
        )
        self.assertIsNotNone(spot_api._img_cache_entry)
        assert spot_api._img_cache_entry is not None
        self.assertEqual(
            spot_api._img_cache_entry.image_url,
            "http://spot-b.local/image.jpg",
        )

    async def test_inflight_image_refresh_does_not_cross_spot_ip_changes(self) -> None:
        spot_api.config.SPOT_IP = "spot-a.local"
        first_refresh_started = asyncio.Event()
        release_first_refresh = asyncio.Event()

        async def request_image(_client: httpx.AsyncClient, image_url: str, *, profile: str = 'snapshot') -> bytes:
            if image_url == "http://spot-a.local/image.jpg":
                first_refresh_started.set()
                await release_first_refresh.wait()
                return _jpeg_bytes("spot-a")
            if image_url == "http://spot-b.local/image.jpg":
                return _jpeg_bytes("spot-b")
            self.fail(f"unexpected image URL: {image_url}")

        with patch.object(
            spot_api,
            "_request_spot_image",
            side_effect=request_image,
        ) as request_mock:
            first_caller = asyncio.create_task(spot_api.fetch_image_async())
            await first_refresh_started.wait()
            spot_api.config.SPOT_IP = "spot-b.local"
            second_caller = asyncio.create_task(spot_api.fetch_image_async())
            await asyncio.sleep(0)
            release_first_refresh.set()
            results = await asyncio.gather(first_caller, second_caller)

        self.assertEqual(
            [data for data, _meta in results],
            [_jpeg_bytes("spot-b"), _jpeg_bytes("spot-b")],
        )
        self.assertEqual(
            [call.args[1] for call in request_mock.await_args_list],
            [
                "http://spot-a.local/image.jpg",
                "http://spot-b.local/image.jpg",
            ],
        )
        self.assertEqual(
            {meta["source"] for _data, meta in results},
            {"upstream", "coalesced"},
        )

    def test_image_cache_freshness_uses_normalized_interval_and_strict_boundary(self) -> None:
        entry = spot_api._SpotImageCacheEntry(
            image_bytes=_jpeg_bytes("boundary"),
            captured_at_epoch=100.0,
            captured_at_monotonic=10.0,
            upstream_latency_ms=5.0,
        )

        spot_api.config.SPOT_REFRESH_INTERVAL = 0.25
        self.assertEqual(spot_api._spot_image_refresh_interval_sec(), 3.0)
        self.assertTrue(spot_api._is_spot_image_cache_fresh(entry, now_monotonic=12.999))
        self.assertFalse(spot_api._is_spot_image_cache_fresh(entry, now_monotonic=13.0))

        spot_api.config.SPOT_URL = ""
        spot_api.config.SPOT_INTERNAL_TEMPERATURE_URL = ""
        self.assertEqual(spot_api._spot_live_image_refresh_interval_sec(), 0.25)
        self.assertTrue(
            spot_api._is_spot_image_cache_fresh(
                entry,
                profile="operator_live",
                now_monotonic=10.249,
            )
        )
        self.assertFalse(
            spot_api._is_spot_image_cache_fresh(
                entry,
                profile="operator_live",
                now_monotonic=10.25,
            )
        )

        spot_api.config.SPOT_REFRESH_INTERVAL = 30.0
        self.assertEqual(spot_api._spot_image_refresh_interval_sec(), 10.0)

        spot_api.config.SPOT_REFRESH_INTERVAL = float("nan")
        self.assertEqual(spot_api._spot_image_refresh_interval_sec(), 3.0)
        self.assertFalse(
            spot_api._is_spot_image_cache_fresh(
                entry,
                now_monotonic=9.0,
                record_clock_anomaly=True,
            )
        )
        self.assertEqual(spot_api.get_spot_diagnostics()["image_cache_clock_anomaly_count"], 1)

    def test_background_request_budget_stays_below_field_gate_at_fastest_poll(self) -> None:
        spot_api.config.SPOT_IP = "spot.local"
        spot_api.config.SPOT_URL = "http://spot.local/output?p=temperature"
        spot_api.config.SPOT_INTERNAL_TEMPERATURE_URL = (
            "http://spot.local/output?p=itemperature"
        )
        spot_api.config.SPOT_REFRESH_INTERVAL = 0.25

        diagnostics = spot_api.get_spot_diagnostics()

        self.assertEqual(
            diagnostics["request_budget_policy_version"],
            "spot-background-request-budget-v3",
        )
        self.assertEqual(
            diagnostics["image_request_policy_version"],
            "spot-realtime-image-budget-v1",
        )
        self.assertEqual(diagnostics["image_refresh_interval_sec_effective"], 3.0)
        self.assertAlmostEqual(
            diagnostics["live_image_refresh_interval_sec_effective"],
            1.0 / 1.2,
        )
        self.assertAlmostEqual(diagnostics["live_image_max_fps_effective"], 1.2)
        self.assertEqual(diagnostics["diagnostics_refresh_interval_sec_effective"], 10.0)
        self.assertEqual(spot_api._spot_diagnostics_max_age_sec(), 20.0)
        self.assertEqual(diagnostics["request_budget_image_max_per_sec"], 1.2)
        self.assertEqual(diagnostics["request_budget_temperature_max_per_sec"], 2.0)
        self.assertEqual(
            diagnostics["request_budget_internal_temperature_max_per_sec"],
            2.0,
        )
        self.assertEqual(diagnostics["request_budget_diagnostics_max_per_sec"], 0.8)
        self.assertEqual(
            diagnostics["request_budget_total_background_max_per_sec"],
            6.0,
        )
        self.assertTrue(diagnostics["request_budget_within_target"])

    def test_default_poll_budget_allows_four_fps_operator_images(self) -> None:
        spot_api.config.SPOT_IP = "spot.local"
        spot_api.config.SPOT_URL = "http://spot.local/output?p=temperature"
        spot_api.config.SPOT_INTERNAL_TEMPERATURE_URL = (
            "http://spot.local/output?p=itemperature"
        )
        spot_api.config.SPOT_REFRESH_INTERVAL = 3.0

        diagnostics = spot_api.get_spot_diagnostics()

        self.assertEqual(diagnostics["live_image_max_fps_effective"], 4.0)
        self.assertEqual(diagnostics["live_image_refresh_interval_sec_effective"], 0.25)
        self.assertEqual(
            diagnostics["request_budget_total_background_max_per_sec"],
            5.466667,
        )
        self.assertTrue(diagnostics["request_budget_within_target"])

    async def test_fr_t02_storage_gate_dispatch_and_diagnostic_journal_share_one_run(self) -> None:
        async with self.storage_lifecycle_fixture(diagnostic_body=b'7') as (root, url, wire_requests):
            blocked = threading.Event()
            monitor = StoragePressureMonitor(lambda: [StoragePressureSample(
                'temperature_fact', 1, '1' * 64, True, 'blocked' if blocked.is_set() else 'available',
            )])
            clock = [100.0]
            driver_clock = SimpleNamespace(monotonic=lambda: clock[0], time=lambda: 1795766400.0 + clock[0],
                                           perf_counter=time.perf_counter)
            gate = asyncio.Lock()
            waits = asyncio.Queue()
            inflight, finish_inflight = asyncio.Event(), asyncio.Event()
            tasks, dispatches, delays, stages = [], [], [], {}
            phase = 'normal'
            sensor_port = httpx.URL(url).port
            check_destination = self.assertEqual

            class ControlledWaits:
                def __getattr__(self, name):
                    return getattr(asyncio, name)

                async def sleep(self, delay):
                    current = asyncio.current_task()
                    role = 'image' if current is spot_api._img_refresh_task else 'diagnostic'
                    event = {'role': role, 'seconds': delay, 'clock': clock[0], 'gate_locked': gate.locked(),
                             'pending_temperature': spot_api._spot_temperature_requests_pending}
                    resume = asyncio.Event()
                    delays.append(event)
                    waits.put_nowait((event, resume))
                    await resume.wait()

            class ObservedTransport(FakeSpotHttpTransport):
                async def request(self, request):
                    self.requests.append(request)
                    authority = httpx.URL(request.url)
                    check_destination((authority.host, authority.port), ('127.0.0.1', sensor_port))
                    kind = request.kind.value
                    dispatches.append({'kind': kind, 'path': authority.raw_path.decode('ascii'), 'phase': phase,
                                       'clock': clock[0], 'correlation_id': request.correlation_id})
                    response = await sensor.request(request.method, request.url, headers=request.headers)
                    if (phase, kind) in {('sent_image', 'image'), ('partial', 'diagnostic'),
                                        ('actual_timeout', 'diagnostic')}:
                        inflight.set()
                        await finish_inflight.wait()
                        if phase == 'actual_timeout':
                            raise httpx.ReadTimeout('injected timeout after sensor request', request=response.request)
                    return spot_api.SpotHttpResponse(
                        response.status_code, dict(response.headers), response.content, 1.0,
                    )

            async def await_condition(predicate, label):
                deadline = time.monotonic() + 5.0
                while time.monotonic() < deadline:
                    if predicate():
                        return
                    await asyncio.sleep(.01)
                self.fail(label)

            async def pressure(on):
                if on:
                    blocked.set()
                else:
                    blocked.clear()
                expected = 'PERSISTENCE_BLOCKED' if on else 'NORMAL'
                await await_condition(lambda: monitor.snapshot().state == expected, f'expected monitor state {expected}')

            def start(coroutine):
                task = asyncio.create_task(coroutine)
                tasks.append(task)
                return task

            def schedule(poll_seq, *, allowed=True):
                context = spot_api.SpotPollContext(service_instance_id=spot_api._spot_service_instance_id,
                                                   poll_seq=poll_seq, started_at_epoch=driver_clock.time(),
                                                   started_monotonic=clock[0])
                scheduled = spot_api._schedule_spot_diagnostics_for_poll(sensor, context)
                self.assertIs(scheduled, allowed)
                if scheduled:
                    task = spot_api._spot_diagnostics_task
                    tasks.append(task)
                    return task
                return None

            def journal_active():
                journal = spot_api.get_spot_diagnostics()['diagnostic_request_journal']
                return journal.get('active_request_count') == 1

            async def stage(name, **image_responses):
                result = await dashboard.get('/api/spot/config')
                self.assertEqual(result.status_code, 200)
                public = result.json()
                diagnostics = public['image']
                statuses = spot_api._spot_diagnostics_snapshot
                if statuses is not None:
                    published = diagnostics['latest_diagnostic_sweep']
                    self.assertEqual(published['field_status'], statuses['diagnostics_field_status'])
                    self.assertEqual(published['capture_status'], statuses['diagnostics_capture_status'])
                    fact = build_spot_observation_fact(statuses)
                    self.assertEqual(json.loads(fact['diagnostics_field_status_json']), published['field_status'])
                stages[name] = {'image_api': diagnostics, 'pressure': public['storage_persistence']['pressure_state'],
                                'wire_count': len(wire_requests), 'snapshot': statuses,
                                'responses': {label: {'status': response.status_code,
                                                      'headers': dict(response.headers),
                                                      'sha256': hashlib.sha256(response.content).hexdigest(),
                                                      'error': response.json() if response.status_code >= 400 else None}
                                              for label, response in image_responses.items()}}
                return diagnostics

            with ExitStack() as stack:
                stack.enter_context(patch.object(spot_api.config, 'SPOT_IP', httpx.URL(url).netloc.decode('ascii')))
                stack.enter_context(patch.object(spot_api.config, 'SPOT_REFRESH_INTERVAL', 3.0))
                stack.enter_context(patch.object(spot_api, '_spot_service_instance_id', str(uuid4())))
                stack.enter_context(patch.object(spot_api, '_spot_device_request_lock', gate))
                stack.enter_context(patch.object(spot_api, '_spot_http_transport', ObservedTransport()))
                stack.enter_context(patch.object(spot_api, '_storage_pressure_monitor', monitor))
                stack.enter_context(patch.object(spot_api, 'time', driver_clock))
                stack.enter_context(patch.object(spot_api, 'asyncio', ControlledWaits()))
                self.assertTrue(monitor.start())
                async with (httpx.AsyncClient(trust_env=False) as sensor,
                            httpx.AsyncClient(transport=httpx.ASGITransport(app=backend_app.app),
                                              base_url='http://fixture') as dashboard):
                    live_path = '/api/spot/live_image.jpg'
                    try:
                        await pressure(False)
                        first = await asyncio.wait_for(dashboard.get(live_path), 4)
                        self.assertEqual(first.status_code, 200)
                        interval = spot_api.get_spot_live_image_refresh_interval_sec()
                        dispatch_interval = max(0.400, interval)
                        spot_api._img_cache_entry = None  # Force the ordinary cadence wait.
                        clock[0] += interval / 4
                        image = start(dashboard.get(live_path))
                        cadence, release_cadence = await asyncio.wait_for(waits.get(), 3)
                        self.assertEqual(cadence['role'], 'image')
                        self.assertAlmostEqual(cadence['seconds'], dispatch_interval - interval / 4)
                        self.assertFalse(cadence['gate_locked'])
                        self.assertEqual(cadence['pending_temperature'], 0)

                        async with gate:
                            clock[0] += cadence['seconds']
                            release_cadence.set()
                            diag = schedule(1)
                            await await_condition(journal_active, 'normal diagnostic did not queue')
                            temperature = start(spot_api._request_spot_temperature(sensor, url + '/output?p=temperature'))
                            await await_condition(lambda: spot_api._spot_temperature_requests_pending == 1,
                                                  'temperature did not queue at the device lock')
                        priority = [await asyncio.wait_for(waits.get(), 3) for _ in range(2)]
                        self.assertEqual({event['role'] for event, _ in priority}, {'image', 'diagnostic'})
                        for event, _ in priority:
                            self.assertFalse(event['gate_locked'])
                            self.assertEqual(event['pending_temperature'], 1)
                            self.assertEqual(event['seconds'], spot_api._SPOT_TEMPERATURE_PRIORITY_RECHECK_SEC)
                        self.assertEqual(await asyncio.wait_for(temperature, 3), 450.0)
                        self.assertEqual([event['kind'] for event in dispatches], ['image', 'temperature'])
                        clock[0] += spot_api._SPOT_TEMPERATURE_PRIORITY_RECHECK_SEC
                        for _, resume in priority:
                            resume.set()
                        normal, _ = await asyncio.wait_for(asyncio.gather(image, diag), 4)
                        self.assertEqual(normal.status_code, 200)
                        self.assertEqual(normal.headers['x-spot-image-upstream-suppressed'], '0')
                        self.assertEqual(normal.content, first.content)
                        self.assertTrue(waits.empty(), 'normal waits repeatedly polled the gate')
                        schedule(2, allowed=False)  # Normal diagnostic interval, without storage pressure.
                        normal_diag = await stage('normal', cadence=normal)
                        self.assertEqual(normal_diag['diagnostics_suppressed_poll_count'], 1)
                        self.assertEqual(normal_diag['pre_dispatch_suppressed_count'], 0)
                        self.assertEqual(normal_diag['latest_diagnostic_sweep']['capture_status'], 'async_complete')

                        phase = 'blocked_queued'
                        clock[0] += 40
                        spot_api._img_cache_entry = None
                        before = len(wire_requests)
                        async with gate:
                            leader = start(dashboard.get('/api/spot/image.jpg'))
                            waiter = start(dashboard.get(live_path))
                            diag = schedule(3)
                            await await_condition(lambda: journal_active() and spot_api._img_coalesced_waiter_count == 1,
                                                  'shared image waiter and first diagnostic did not queue')
                            await pressure(True)
                        left, right, _ = await asyncio.wait_for(asyncio.gather(leader, waiter, diag), 4)
                        for response in (left, right):
                            self.assertEqual(response.status_code, 503)
                            self.assertEqual(response.json()['detail']['code'], 'storage_pressure')
                            self.assertEqual(response.headers['x-spot-image-upstream-dispatch'], 'not_dispatched')
                            self.assertEqual(response.headers['x-spot-image-upstream-suppressed'], '1')
                            self.assertEqual(response.headers['x-spot-image-suppression-reason'], 'storage_pressure')
                        snapshot_interval = spot_api._spot_image_refresh_interval_sec()
                        self.assertEqual(int(left.headers['retry-after']), math.ceil(max(1.0, snapshot_interval)))
                        self.assertEqual(int(right.headers['retry-after']), math.ceil(max(1.0, interval)))
                        self.assertEqual(len(wire_requests), before, 'blocked work reached the sensor')
                        schedule(4, allowed=False)
                        queued = await stage('blocked_queued', leader=left, waiter=right)
                        self.assertEqual(queued['latest_diagnostic_sweep']['capture_status'], 'missing')
                        self.assertEqual(queued['diagnostics_storage_suppressed_poll_count'], 1)
                        self.assertEqual(queued['diagnostic_request_journal']['failure_count_total'], 0)

                        phase = 'sent_image'
                        await pressure(False)
                        clock[0] += 40
                        image = start(dashboard.get(live_path))
                        await asyncio.wait_for(inflight.wait(), 4)
                        self.assertEqual(wire_requests[-1], '/image.jpg')
                        await pressure(True)
                        finish_inflight.set()
                        sent = await asyncio.wait_for(image, 4)
                        self.assertEqual(sent.status_code, 200)
                        self.assertEqual(sent.content, first.content)
                        self.assertEqual(sent.headers['x-spot-image-upstream-dispatch'], 'dispatched')
                        self.assertEqual(sent.headers['x-spot-image-upstream-suppressed'], '0')
                        await stage('sent_image', sent=sent)

                        for poll_seq, phase in ((5, 'partial'), (6, 'actual_timeout')):
                            await pressure(False)
                            clock[0] += 40
                            inflight.clear()
                            finish_inflight.clear()
                            before = len(wire_requests)
                            diag = schedule(poll_seq)
                            await asyncio.wait_for(inflight.wait(), 4)
                            await pressure(True)
                            finish_inflight.set()
                            await asyncio.wait_for(diag, 4)
                            self.assertEqual(wire_requests[before:], ['/output?p=alarmstatus'])
                            diagnostics = await stage(phase)
                            sweep = diagnostics['latest_diagnostic_sweep']
                            timed_out = phase == 'actual_timeout'
                            expected = {field: 'not_requested' for field in spot_api._SPOT_DIAGNOSTIC_OUTPUT_PARAMS}
                            expected.update(alarmstatus='timeout' if timed_out else 'success', signalpc='storage_pressure')
                            self.assertEqual(sweep, {'capture_status': 'error' if timed_out else 'async_partial',
                                                     'field_status': expected})
                            self.assertEqual(stages[phase]['snapshot']['diagnostics_raw_values'],
                                             {} if timed_out else {'alarmstatus': '7'})
                            journal = diagnostics['diagnostic_request_journal']
                            self.assertEqual(journal['active_request_count'], 0)
                            self.assertEqual(journal['failure_count_total'], int(timed_out))

                        final = stages['actual_timeout']['image_api']
                        for key, expected in {'image_upstream_request_count': 4, 'image_dispatch_attempt_count': 3,
                                              'image_storage_suppressed_task_count': 1, 'pre_dispatch_suppressed_count': 4,
                                              'diagnostic_dispatch_attempt_count': 10,
                                              'diagnostics_storage_suppressed_request_count': 3,
                                              'image_coalesced_waiter_count': 1, 'image_refresh_failure_count': 0,
                                              'failure_count': 0}.items():
                            self.assertEqual(final[key], expected, key)
                        self.assertEqual([entry['path'] for entry in dispatches], wire_requests)
                        self.assertTrue(await asyncio.to_thread(spot_api._close_spot_diagnostic_request_journal, 3))
                        restored = await asyncio.to_thread(spot_api._get_spot_diagnostic_request_journal)
                        recovered = await stage('journal_reopened')
                        recovered = recovered['diagnostic_request_journal']
                        self.assertEqual(recovered['journal_instance_id'], restored.snapshot()['journal_instance_id'])
                        for key, expected in {'failure_count_total': 1, 'active_request_count': 0,
                                              'pre_dispatch_suppressed_count': 3, 'recovery_invalid_line_count': 0,
                                              'recovered_incomplete_request_count': 0}.items():
                            self.assertEqual(recovered[key], expected, key)
                        self.assertEqual(recovered['outcome_counts']['timeout'], 1)
                        self.assertTrue(await asyncio.to_thread(spot_api._close_spot_diagnostic_request_journal, 3))
                        (root / 'fr-t02.json').write_text(json.dumps({
                            'stages': stages, 'wire_requests': wire_requests, 'dispatches': dispatches,
                            'delays': delays, 'image_interval': interval, 'snapshot_interval': snapshot_interval,
                        }, indent=2) + '\n', encoding='utf-8')
                    finally:
                        finish_inflight.set()
                        for task in tasks:
                            if not task.done():
                                task.cancel()
                        await asyncio.gather(*tasks, return_exceptions=True)
                        self.assertTrue(await asyncio.to_thread(monitor.stop))

    async def test_mid_sweep_pressure_preserves_dispatched_result_and_fact_status(self) -> None:
        spot_api.config.SPOT_URL = 'http://spot.local/output?p=temperature'
        for timeout in (False, True):
            with self.subTest(timeout=timeout), tempfile.TemporaryDirectory() as temp_dir:
                self.reset_spot_state()
                spot_api._spot_service_instance_id = str(uuid4())
                spot_api.config.LOG_PATH = Path(temp_dir)
                blocked = threading.Event()
                monitor = StoragePressureMonitor(lambda: [StoragePressureSample(
                    'temperature_fact', 1, 'fixture', True,
                    'blocked' if blocked.is_set() else 'available')])

                class InflightTransport(FakeSpotHttpTransport):
                    async def request(self, request: spot_api.SpotHttpRequest) -> spot_api.SpotHttpResponse:
                        response = self.request_sync(request)
                        blocked.set()
                        deadline = time.monotonic() + 2
                        while monitor.snapshot().state != 'PERSISTENCE_BLOCKED' and time.monotonic() < deadline:
                            await asyncio.sleep(.01)
                        if timeout:
                            raise httpx.ReadTimeout('fixture in-flight timeout')
                        return response

                transport = InflightTransport()
                try:
                    self.assertTrue(monitor.start())
                    deadline = time.monotonic() + 2
                    while monitor.snapshot().state != 'NORMAL' and time.monotonic() < deadline:
                        await asyncio.sleep(.01)
                    self.assertEqual(monitor.snapshot().state, 'NORMAL')
                    with patch.object(spot_api, '_storage_pressure_monitor', monitor), \
                            patch.object(spot_api, '_spot_http_transport', transport):
                        async with httpx.AsyncClient() as client:
                            await spot_api._refresh_spot_diagnostics(client)
                        self.assertEqual(monitor.snapshot().state, 'PERSISTENCE_BLOCKED')
                        self.assertEqual(len(transport.requests), 1)
                        snapshot = spot_api._spot_diagnostics_snapshot
                        self.assertEqual(snapshot['diagnostics_capture_status'],
                                         'error' if timeout else 'async_partial')
                        expected = {name: 'not_requested' for name in spot_api._SPOT_DIAGNOSTIC_OUTPUT_PARAMS}
                        expected['alarmstatus'] = 'timeout' if timeout else 'success'
                        expected['signalpc'] = 'storage_pressure'
                        self.assertEqual(snapshot['diagnostics_field_status'], expected)
                        self.assertEqual(snapshot['diagnostics_raw_values'], {} if timeout else {'alarmstatus': '7'})
                        self.assertEqual(snapshot.get('alarmstatus'), None if timeout else '7')
                        self.assertEqual(bool(spot_api._spot_diagnostics_last_error_code), timeout)
                        fact = build_spot_observation_fact(snapshot)
                        self.assertEqual(json.loads(fact['diagnostics_field_status_json']), expected)
                        diagnostics = spot_api.get_spot_diagnostics()
                        self.assertEqual(diagnostics['diagnostics_http_dispatch_count'], 1)
                        self.assertEqual(diagnostics['diagnostics_storage_suppressed_request_count'], 1)
                        journal = diagnostics['diagnostic_request_journal']
                        self.assertEqual(journal['state_counts']['queued'], 2)
                        self.assertEqual(journal['state_counts']['running'], 1)
                        self.assertEqual(journal['state_counts']['suppressed'], 1)
                        self.assertEqual(journal['failure_count_total'], int(timeout))
                        self.assertEqual(journal['active_request_count'], 0)
                        public = backend_app._spot_public_diagnostics()
                        self.assertEqual(public['latest_diagnostic_sweep'], {
                            'capture_status': 'error' if timeout else 'async_partial', 'field_status': expected})
                        self.assertEqual(public['diagnostic_request_journal']['failure_count_total'], int(timeout))
                    self.assertTrue(spot_api._close_spot_diagnostic_request_journal(timeout_sec=2))
                    recovered = SpotDiagnosticRequestJournal(Path(temp_dir) / SPOT_DIAGNOSTIC_JOURNAL_FILENAME)
                    try:
                        restored = recovered.snapshot()
                        self.assertEqual(restored['pre_dispatch_suppressed_count'], 1)
                        self.assertEqual(restored['failure_count_total'], int(timeout))
                        self.assertEqual(restored['active_request_count'], 0)
                        self.assertEqual(restored['recovery_invalid_line_count'], 0)
                        with patch.object(spot_api, '_spot_diagnostic_request_journal_snapshot', return_value=restored):
                            published = backend_app._spot_public_diagnostics()['diagnostic_request_journal']
                        self.assertEqual(published['pre_dispatch_suppressed_count'], 1)
                        self.assertEqual(published['failure_count_total'], int(timeout))
                        self.assertEqual(published['outcome_counts']['timeout'], int(timeout))
                    finally:
                        recovered.close()
                finally:
                    monitor.stop()
                    spot_api._close_spot_diagnostic_request_journal(timeout_sec=2)

    async def test_pressured_diagnostics_defer_before_queue_and_before_dispatch(self) -> None:
        spot_api.config.SPOT_URL = 'http://spot.local/output?p=temperature'
        spot_api.config.SPOT_REFRESH_INTERVAL = 3.0
        clock, requests = [100.0], []
        pressured = threading.Event()
        pressured.set()
        driver_clock = SimpleNamespace(monotonic=lambda: clock[0], time=time.time, perf_counter=time.perf_counter)
        monitor = StoragePressureMonitor(lambda: [StoragePressureSample(
            'temperature_fact', 1, 'fixture', True, 'available', byte_limit=100,
            budget_pending_bytes=80 if pressured.is_set() else 0)])
        context = spot_api.SpotPollContext(service_instance_id=spot_api._spot_service_instance_id,
                                          poll_seq=1, started_at_epoch=time.time(), started_monotonic=clock[0])

        def response(request):
            requests.append(str(request.url))
            return httpx.Response(200, text='0', request=request)

        async def await_state(state):
            deadline = time.monotonic() + 5
            while monitor.snapshot().state != state and time.monotonic() < deadline:
                await asyncio.sleep(.01)
            self.assertEqual(monitor.snapshot().state, state)

        with tempfile.TemporaryDirectory() as temp_dir:
            spot_api.config.LOG_PATH = Path(temp_dir)
            try:
                self.assertTrue(monitor.start())
                await await_state('PRESSURED')
                async with httpx.AsyncClient(transport=httpx.MockTransport(response)) as client:
                    with patch.object(spot_api, '_storage_pressure_monitor', monitor), \
                            patch.object(spot_api, 'time', driver_clock):
                        self.assertFalse(spot_api._schedule_spot_diagnostics_for_poll(client, context),
                                         'PRESSURED poll created a diagnostic sweep')
                        self.assertIsNone(spot_api._spot_diagnostics_task)
                        self.assertIsNone(spot_api._spot_diagnostic_journal)
                        self.assertEqual(spot_api._spot_diagnostics_storage_suppressed_poll_count, 1)
                        pressured.clear()
                        await await_state('NORMAL')
                        await spot_api._spot_device_request_lock.acquire()
                        self.assertTrue(spot_api._schedule_spot_diagnostics_for_poll(client, context))
                        deadline = time.monotonic() + 2
                        while time.monotonic() < deadline:
                            journal = spot_api.get_spot_diagnostics()['diagnostic_request_journal']
                            if journal.get('active_request_count') == 1:
                                break
                            await asyncio.sleep(.01)
                        self.assertEqual(journal.get('active_request_count'), 1)
                        pressured.set()
                        await await_state('PRESSURED')
                        spot_api._spot_device_request_lock.release()
                        await asyncio.wait_for(spot_api._spot_diagnostics_task, 2)
                        self.assertEqual(requests, [])
                        diagnostics = spot_api.get_spot_diagnostics()
                        self.assertEqual(diagnostics['diagnostics_storage_suppressed_request_count'], 1)
                        journal = diagnostics['diagnostic_request_journal']
                        self.assertEqual(journal['state_counts']['suppressed'], 1)
                        self.assertEqual(journal['failure_count_total'], 0)
                        self.assertEqual(journal['active_request_count'], 0)
                        pressured.clear()
                        await await_state('NORMAL')
                        clock[0] += 20
                        self.assertTrue(spot_api._schedule_spot_diagnostics_for_poll(client, context))
                        await asyncio.wait_for(spot_api._spot_diagnostics_task, 2)
                        self.assertEqual(len(requests), 8)
                        self.assertEqual(spot_api._spot_diagnostics_snapshot['diagnostics_capture_status'],
                                         'async_complete')
            finally:
                if spot_api._spot_device_request_lock.locked():
                    spot_api._spot_device_request_lock.release()
                task = spot_api._spot_diagnostics_task
                if task is not None and not task.done():
                    task.cancel()
                    await asyncio.gather(task, return_exceptions=True)
                self.assertTrue(monitor.stop())
                spot_api._close_spot_diagnostic_request_journal(timeout_sec=2)

    async def test_storage_blocked_poll_skips_diagnostic_task_and_resumes(self) -> None:
        spot_api.config.SPOT_URL = 'http://spot.local/output?p=temperature'
        blocked = threading.Event()
        blocked.set()
        monitor = StoragePressureMonitor(lambda: [StoragePressureSample(
            'temperature_fact', 1, 'fixture', True,
            'blocked' if blocked.is_set() else 'available')])
        transport = FakeSpotHttpTransport()
        context = spot_api.SpotPollContext(
            service_instance_id=spot_api._spot_service_instance_id, poll_seq=1,
            started_at_epoch=time.time(), started_monotonic=time.monotonic())
        with tempfile.TemporaryDirectory() as temp_dir:
            spot_api.config.LOG_PATH = Path(temp_dir)
            try:
                self.assertTrue(monitor.start())
                self.assertEqual(monitor.snapshot().state, 'PERSISTENCE_BLOCKED')
                with patch.object(spot_api, '_storage_pressure_monitor', monitor), \
                        patch.object(spot_api, '_spot_http_transport', transport):
                    async with httpx.AsyncClient() as client:
                        self.assertFalse(spot_api._schedule_spot_diagnostics_for_poll(client, context),
                                         'blocked poll created a diagnostic sweep')
                        self.assertIsNone(spot_api._spot_diagnostics_task)
                        self.assertIsNone(spot_api._spot_diagnostics_snapshot)
                        self.assertIsNone(spot_api._spot_diagnostic_journal)
                        self.assertFalse((Path(temp_dir) / SPOT_DIAGNOSTIC_JOURNAL_FILENAME).exists())
                        self.assertEqual(transport.requests, [])
                        diagnostics = spot_api.get_spot_diagnostics()
                        self.assertEqual(diagnostics['diagnostics_sweep_started_count'], 0)
                        self.assertEqual(diagnostics['diagnostics_suppressed_poll_count'], 0)
                        self.assertEqual(diagnostics.get('diagnostics_storage_suppressed_poll_count'), 1)
                        self.assertEqual(diagnostics.get('diagnostics_storage_suppressed_request_count'), 0)
                        blocked.clear()
                        deadline = time.monotonic() + 5
                        while monitor.snapshot().state != 'NORMAL' and time.monotonic() < deadline:
                            await asyncio.sleep(.01)
                        self.assertEqual(monitor.snapshot().state, 'NORMAL')
                        self.assertTrue(spot_api._schedule_spot_diagnostics_for_poll(client, context))
                        self.assertFalse(spot_api._schedule_spot_diagnostics_for_poll(client, context))
                        await asyncio.wait_for(spot_api._spot_diagnostics_task, 2)
                        self.assertEqual(len(transport.requests), 8)
                        diagnostics = spot_api.get_spot_diagnostics()
                        self.assertEqual(diagnostics['diagnostics_sweep_started_count'], 1)
                        self.assertEqual(diagnostics['diagnostics_inflight_suppressed_count'], 1)
                        self.assertEqual(diagnostics.get('diagnostics_storage_suppressed_poll_count'), 1)
                        self.assertEqual(diagnostics['diagnostic_request_journal']['failure_count_total'], 0)
            finally:
                task = spot_api._spot_diagnostics_task
                if task is not None and not task.done():
                    task.cancel()
                    await asyncio.gather(task, return_exceptions=True)
                monitor.stop()
                spot_api._close_spot_diagnostic_request_journal(timeout_sec=2)

    async def test_diagnostics_blocked_after_device_lock_wait_do_not_dispatch(self) -> None:
        spot_api.config.SPOT_URL = 'http://spot.local/output?p=temperature'
        blocked = threading.Event()
        monitor = StoragePressureMonitor(lambda: [StoragePressureSample(
            'temperature_fact', 1, 'fixture', True,
            'blocked' if blocked.is_set() else 'available')])
        transport = FakeSpotHttpTransport()
        task = None
        with tempfile.TemporaryDirectory() as temp_dir:
            spot_api.config.LOG_PATH = Path(temp_dir)
            try:
                self.assertTrue(monitor.start())
                deadline = time.monotonic() + 2
                while monitor.snapshot().state != 'NORMAL' and time.monotonic() < deadline:
                    await asyncio.sleep(.01)
                self.assertEqual(monitor.snapshot().state, 'NORMAL')
                with patch.object(spot_api, '_storage_pressure_monitor', monitor), \
                        patch.object(spot_api, '_spot_http_transport', transport):
                    async with httpx.AsyncClient() as client:
                        await spot_api._spot_device_request_lock.acquire()
                        task = asyncio.create_task(spot_api._refresh_spot_diagnostics(client))
                        deadline = time.monotonic() + 2
                        while time.monotonic() < deadline:
                            journal = spot_api.get_spot_diagnostics()['diagnostic_request_journal']
                            if journal.get('active_request_count') == 1:
                                break
                            await asyncio.sleep(.01)
                        self.assertEqual(journal.get('active_request_count'), 1)
                        blocked.set()
                        deadline = time.monotonic() + 2
                        while monitor.snapshot().state != 'PERSISTENCE_BLOCKED' and time.monotonic() < deadline:
                            await asyncio.sleep(.01)
                        self.assertEqual(monitor.snapshot().state, 'PERSISTENCE_BLOCKED')
                        spot_api._spot_device_request_lock.release()
                        await asyncio.wait_for(task, 2)
                        self.assertEqual(len(transport.requests), 0,
                                         'blocked diagnostics crossed the transport dispatch boundary')
                        snapshot = spot_api._spot_diagnostics_snapshot
                        self.assertEqual(snapshot['diagnostics_capture_status'], 'missing')
                        self.assertEqual(snapshot['diagnostics_field_status'], {
                            name: 'storage_pressure' if index == 0 else 'not_requested'
                            for index, name in enumerate(spot_api._SPOT_DIAGNOSTIC_OUTPUT_PARAMS)})
                        self.assertEqual(snapshot['diagnostics_raw_values'], {})
                        self.assertIsNone(spot_api._spot_diagnostics_last_error_code)
                        diagnostics = spot_api.get_spot_diagnostics()
                        self.assertEqual(diagnostics.get('diagnostics_http_dispatch_count'), 0)
                        self.assertEqual(diagnostics.get('diagnostic_dispatch_attempt_count'), 0,
                                         'planned diagnostic dispatch counter is missing')
                        self.assertEqual(diagnostics.get('image_dispatch_attempt_count'), 0)
                        self.assertEqual(diagnostics.get('pre_dispatch_suppressed_count'), 1)
                        self.assertEqual(diagnostics.get('diagnostics_storage_suppressed_request_count'), 1)
                        journal = diagnostics['diagnostic_request_journal']
                        self.assertEqual(journal['active_request_count'], 0)
                        self.assertEqual(journal['state_counts']['queued'], 1)
                        self.assertEqual(journal['state_counts']['suppressed'], 1)
                        self.assertEqual(journal['failure_count_total'], 0)
                        self.assertEqual(journal['pre_dispatch_suppressed_count'], 1)
                        blocked.clear()
                        deadline = time.monotonic() + 5
                        while monitor.snapshot().state != 'NORMAL' and time.monotonic() < deadline:
                            await asyncio.sleep(.01)
                        self.assertEqual(monitor.snapshot().state, 'NORMAL')
                        await spot_api._refresh_spot_diagnostics(client)
                        self.assertEqual(len(transport.requests), 8)
                        self.assertEqual(spot_api._spot_diagnostics_snapshot['diagnostics_capture_status'],
                                         'async_complete')
                        self.assertEqual(spot_api.get_spot_diagnostics().get('diagnostics_http_dispatch_count'), 8)
                        self.assertEqual(spot_api.get_spot_diagnostics().get('diagnostic_dispatch_attempt_count'), 8)
                        self.assertEqual(spot_api.get_spot_diagnostics().get('pre_dispatch_suppressed_count'), 1)
            finally:
                if spot_api._spot_device_request_lock.locked():
                    spot_api._spot_device_request_lock.release()
                if task is not None and not task.done():
                    task.cancel()
                    await asyncio.gather(task, return_exceptions=True)
                monitor.stop()
                spot_api._close_spot_diagnostic_request_journal(timeout_sec=2)

    async def test_diagnostic_yields_after_temperature_cancellation_and_failure(self) -> None:
        spot_api.config.SPOT_URL = 'http://spot.local/output?p=temperature'
        requests, tasks = [], []

        def response(request):
            kind = 'image' if request.url.path == '/image.jpg' else request.url.params.get('p')
            requests.append(kind)
            return httpx.Response(500 if kind == 'temperature' else 200,
                                  content=_jpeg_bytes('after-temperature') if kind == 'image' else b'80',
                                  request=request)

        try:
            async with httpx.AsyncClient(transport=httpx.MockTransport(response)) as client:
                await spot_api._spot_device_request_lock.acquire()
                tasks.append(asyncio.create_task(spot_api._request_spot_diagnostic_output(client, 'signalpc')))
                await asyncio.sleep(.01)
                tasks.extend(asyncio.create_task(spot_api._request_spot_temperature(
                    client, spot_api.config.SPOT_URL)) for _ in range(2))
                await asyncio.sleep(.01)
                tasks[1].cancel()
                with self.assertRaises(asyncio.CancelledError):
                    await tasks[1]
                spot_api._spot_device_request_lock.release()
                results = await asyncio.wait_for(asyncio.gather(*tasks, return_exceptions=True), 2)
                self.assertEqual(requests, ['temperature', 'signalpc'],
                                 'diagnostic ran before the non-cancelled temperature request')
                self.assertEqual(results[0], ('signalpc', '80'))
                self.assertIsInstance(results[2], spot_api.SpotTemperatureFetchError)
                self.assertEqual(results[2].code, 'temperature-upstream-http-error')
                self.assertEqual(spot_api._spot_diagnostics_storage_suppressed_request_count, 0)
                self.assertEqual(spot_api._spot_diagnostics_upstream_request_count, 1)
                image = await asyncio.wait_for(spot_api._request_spot_image(
                    client, 'http://spot.local/image.jpg', profile='operator_live'), 2)
                self.assertEqual(image, _jpeg_bytes('after-temperature'))
                self.assertEqual(requests, ['temperature', 'signalpc', 'image'])
                self.assertEqual(spot_api._img_storage_suppressed_task_count, 0)
        finally:
            if spot_api._spot_device_request_lock.locked():
                spot_api._spot_device_request_lock.release()
            for task in tasks:
                if not task.done():
                    task.cancel()
            if tasks:
                await asyncio.gather(*tasks, return_exceptions=True)

    async def test_queued_image_yields_to_temperature_without_storage_suppression(self) -> None:
        requests, tasks = [], []

        def response(request):
            kind = 'image' if request.url.path == '/image.jpg' else 'temperature'
            requests.append(kind)
            return httpx.Response(200, content=_jpeg_bytes('priority') if kind == 'image' else b'450.0',
                                  request=request)

        try:
            async with httpx.AsyncClient(transport=httpx.MockTransport(response)) as client:
                await spot_api._spot_device_request_lock.acquire()
                tasks.append(asyncio.create_task(spot_api._request_spot_image(
                    client, 'http://spot.local/image.jpg', profile='operator_live')))
                await asyncio.sleep(.01)
                tasks.append(asyncio.create_task(spot_api._request_spot_temperature(
                    client, 'http://spot.local/output?p=temperature')))
                await asyncio.sleep(.01)
                self.assertFalse(any(task.done() for task in tasks))
                spot_api._spot_device_request_lock.release()
                results = await asyncio.wait_for(asyncio.gather(*tasks), 2)
                self.assertEqual(requests, ['temperature', 'image'], 'queued image ran before waiting temperature')
                self.assertEqual(results, [_jpeg_bytes('priority'), 450.0])
                self.assertEqual(spot_api._img_http_dispatch_count, 1)
                self.assertEqual(spot_api._img_storage_suppressed_task_count, 0)
                self.assertEqual(spot_api._img_failure_count, 0)
        finally:
            if spot_api._spot_device_request_lock.locked():
                spot_api._spot_device_request_lock.release()
            for task in tasks:
                if not task.done():
                    task.cancel()
            if tasks:
                await asyncio.gather(*tasks, return_exceptions=True)

    async def test_normal_image_retry_waits_outside_device_lock_without_pressure_error(self) -> None:
        spot_api.config.SPOT_IP = 'spot.local'
        spot_api.config.SPOT_IMAGE_CAPTURE_ENABLED = False
        clock, image_requests, tasks = [100.0], [], []
        driver_clock = SimpleNamespace(monotonic=lambda: clock[0], time=time.time, perf_counter=time.perf_counter)
        monitor = StoragePressureMonitor(lambda: [StoragePressureSample(
            'image_jpeg', 1, 'fixture', True, 'available')])

        def response(request):
            if request.url.path == '/image.jpg':
                image_requests.append(clock[0])
                return httpx.Response(500 if len(image_requests) == 1 else 200,
                                      content=_jpeg_bytes('retry'), request=request)
            return httpx.Response(200, text='450.0', request=request)

        try:
            self.assertTrue(monitor.start())
            deadline = time.monotonic() + 2
            while monitor.snapshot().state != 'NORMAL' and time.monotonic() < deadline:
                await asyncio.sleep(.01)
            self.assertEqual(monitor.snapshot().state, 'NORMAL')
            async with httpx.AsyncClient(transport=httpx.MockTransport(response)) as client:
                with patch.object(spot_api, '_storage_pressure_monitor', monitor), \
                        patch.object(spot_api, '_http_client', client), \
                        patch.object(spot_api, 'time', driver_clock):
                    interval = max(0.400, spot_api._spot_image_cache_ttl_sec('operator_live'))
                    with self.assertRaises(spot_api.SpotImageFetchError):
                        await spot_api.fetch_image_async('operator_live')
                    tasks.extend(asyncio.create_task(spot_api.fetch_image_async('operator_live')) for _ in range(2))
                    await asyncio.sleep(.03)
                    self.assertEqual(len(image_requests), 1, 'NORMAL image retry ignored the minimum interval')
                    self.assertFalse(any(task.done() for task in tasks))
                    temperature = await asyncio.wait_for(spot_api._request_spot_temperature(
                        client, 'http://spot.local/output?p=temperature'), .2)
                    self.assertEqual(temperature, 450.0)
                    self.assertEqual(spot_api._img_storage_suppressed_task_count, 0)
                    self.assertEqual(spot_api._img_failure_count, 1)
                    clock[0] += interval
                    results = await asyncio.wait_for(asyncio.gather(*tasks), 2)
                    self.assertEqual(image_requests, [100.0, 100.0 + interval])
                    for data, metadata in results:
                        self.assertEqual(data, _jpeg_bytes('retry'))
                        self.assertFalse(metadata['image_upstream_suppressed'])
                        self.assertIsNone(metadata['suppression_reason'])
                    self.assertEqual(spot_api._img_http_dispatch_count, 2)
                    self.assertEqual(spot_api._img_upstream_request_count, 2)
                    self.assertEqual(spot_api._img_coalesced_waiter_count, 1)
                    self.assertEqual(spot_api._img_refresh_failure_count, 1)
                    self.assertEqual(spot_api._img_failure_count, 0)
        finally:
            for task in tasks:
                if not task.done():
                    task.cancel()
            if tasks:
                await asyncio.gather(*tasks, return_exceptions=True)
            await spot_api._stop_spot_image_refresh_for_shutdown(timeout_sec=.1)
            self.assertTrue(monitor.stop())

    async def test_rv08_normal_image_waits_and_blocked_http_responses_share_dispatch_boundary(self) -> None:
        with tempfile.TemporaryDirectory() as directory, ExitStack() as stack:
            root = Path(directory)
            stack.enter_context(patch.object(spot_api.config, 'SPOT_IP', 'spot.local'))
            stack.enter_context(patch.object(spot_api.config, 'SPOT_IMAGE_CAPTURE_ENABLED', False))
            blocked = threading.Event()
            monitor = StoragePressureMonitor(lambda: [StoragePressureSample(
                'image_jpeg', 1, 'a' * 64, True, 'blocked' if blocked.is_set() else 'available',
            )])
            clock = [100.0]
            driver_clock = SimpleNamespace(monotonic=lambda: clock[0], time=lambda: 1795766400.0 + clock[0],
                                           perf_counter=time.perf_counter)
            events, tasks = [], []
            waits = asyncio.Queue()
            image_waiting_for_lock = asyncio.Event()

            class ObservedGate(asyncio.Lock):
                async def acquire(self):
                    if self.locked():
                        image_waiting_for_lock.set()
                    return await super().acquire()

            class ObservedTransport(FakeSpotHttpTransport):
                async def request(self, request):
                    events.append({'dispatch': request.kind.value, 'clock': clock[0]})
                    return await super().request(request)

            gate, transport = ObservedGate(), ObservedTransport()

            class ObservedAsyncio:
                def __getattr__(self, name):
                    return getattr(asyncio, name)

                async def sleep(self, delay):
                    resume = asyncio.Event()
                    event = {'wait': delay, 'clock': clock[0], 'gate_locked': gate.locked(),
                             'pending_temperature': spot_api._spot_temperature_requests_pending}
                    events.append(event)
                    waits.put_nowait((event, resume))
                    await resume.wait()

            async def wait_for(predicate, label):
                deadline = time.monotonic() + 4
                while time.monotonic() < deadline:
                    if predicate():
                        return
                    await asyncio.sleep(.005)
                self.fail(label)

            stack.enter_context(patch.object(spot_api, '_spot_device_request_lock', gate))
            stack.enter_context(patch.object(spot_api, '_spot_http_transport', transport))
            stack.enter_context(patch.object(spot_api, '_storage_pressure_monitor', monitor))
            stack.enter_context(patch.object(spot_api, 'time', driver_clock))
            stack.enter_context(patch.object(spot_api, 'asyncio', ObservedAsyncio()))
            recording_error = stack.enter_context(patch.object(backend_app.observability_service, 'record_error'))
            self.assertTrue(monitor.start())
            try:
                await wait_for(lambda: monitor.snapshot().state == 'NORMAL', 'monitor did not reach NORMAL')
                async with (httpx.AsyncClient(transport=httpx.ASGITransport(app=backend_app.app),
                                             base_url='http://fixture') as dashboard,
                            httpx.AsyncClient() as sensor):
                    path = '/api/spot/live_image.jpg'
                    interval = spot_api.get_spot_live_image_refresh_interval_sec()
                    dispatch_interval = max(0.400, interval)
                    self.assertGreater(interval, 0)
                    first = await dashboard.get(path)
                    self.assertEqual(first.status_code, 200)
                    spot_api._img_cache_entry = None  # Exercise cadence with a cache miss.
                    clock[0] += interval * .25
                    tasks.extend(asyncio.create_task(dashboard.get(path)) for _ in range(2))
                    cadence, resume_cadence = await asyncio.wait_for(waits.get(), 2)
                    await wait_for(lambda: spot_api._img_coalesced_waiter_count == 1, 'second request did not share refresh')
                    self.assertAlmostEqual(cadence['wait'], dispatch_interval - interval / 4)
                    self.assertFalse(cadence['gate_locked'])
                    self.assertEqual(cadence['pending_temperature'], 0)
                    self.assertEqual(len(transport.requests), 1)
                    self.assertEqual(await asyncio.wait_for(spot_api._request_spot_temperature(
                        sensor, 'http://spot.local/output?p=temperature'), 2), 451.25)

                    await gate.acquire()
                    clock[0] = 100.0 + dispatch_interval
                    resume_cadence.set()
                    await asyncio.wait_for(image_waiting_for_lock.wait(), 2)
                    temperature = asyncio.create_task(spot_api._request_spot_temperature(
                        sensor, 'http://spot.local/output?p=temperature'))
                    tasks.append(temperature)
                    await wait_for(lambda: spot_api._spot_temperature_requests_pending == 1, 'temperature did not wait')
                    gate.release()
                    priority, resume_priority = await asyncio.wait_for(waits.get(), 2)
                    self.assertFalse(priority['gate_locked'])
                    self.assertEqual(priority['pending_temperature'], 1)
                    self.assertEqual(priority['wait'], spot_api._SPOT_TEMPERATURE_PRIORITY_RECHECK_SEC)
                    self.assertGreater(priority['wait'], 0)
                    self.assertEqual(await asyncio.wait_for(temperature, 2), 451.25)
                    clock[0] += priority['wait']
                    resume_priority.set()
                    normal = await asyncio.wait_for(asyncio.gather(*tasks[:2]), 3)
                    for response in normal:
                        self.assertEqual(response.status_code, 200)
                        self.assertEqual(response.headers['x-spot-image-upstream-suppressed'], '0')
                        self.assertNotIn('x-spot-image-suppression-reason', response.headers)
                    self.assertEqual(normal[0].content, normal[1].content)
                    self.assertEqual([request.kind.value for request in transport.requests],
                                     ['image', 'temperature', 'temperature', 'image'])
                    self.assertEqual(spot_api._img_storage_suppressed_task_count, 0)
                    self.assertEqual(spot_api._img_http_dispatch_count, 2)

                    blocked.set()
                    await wait_for(lambda: monitor.snapshot().state == 'PERSISTENCE_BLOCKED', 'monitor did not block')
                    clock[0] += 30.0
                    cached = await dashboard.get(path)
                    self.assertEqual(cached.status_code, 200)
                    self.assertEqual(cached.content, normal[0].content)
                    self.assertEqual(cached.headers['x-spot-image-at'], normal[0].headers['x-spot-image-at'])
                    self.assertAlmostEqual(float(cached.headers['x-spot-image-age-ms']), 30000.0, places=1)
                    spot_api._img_cache_entry = None
                    missing = await dashboard.get(path)
                    self.assertEqual(missing.status_code, 503)
                    self.assertEqual(missing.json()['detail']['code'], 'storage_pressure')
                    for response in (cached, missing):
                        self.assertEqual(response.headers['x-spot-image-upstream-dispatch'], 'not_dispatched')
                        self.assertEqual(response.headers['x-spot-image-upstream-suppressed'], '1')
                        self.assertEqual(response.headers['x-spot-image-suppression-reason'], 'storage_pressure')
                        self.assertEqual(int(response.headers['retry-after']), math.ceil(max(1.0, interval)))
                    self.assertEqual(len(transport.requests), 4)
                    self.assertEqual(spot_api._img_refresh_failure_count, 0)
                    self.assertEqual(spot_api._img_failure_count, 0)
                    recording_error.assert_not_called()
                    (root / 'rv08.json').write_text(json.dumps({
                        'interval': interval, 'events': events, 'normal': [dict(response.headers) for response in normal],
                        'cached': {'status': cached.status_code, 'headers': dict(cached.headers)},
                        'missing': {'status': missing.status_code, 'headers': dict(missing.headers), 'body': missing.json()},
                        'dispatches': spot_api._img_http_dispatch_count, 'tasks': spot_api._img_upstream_request_count,
                        'waiters': spot_api._img_coalesced_waiter_count, 'sensor_failures': spot_api._img_failure_count,
                        'monitor': monitor.report(),
                    }, indent=2) + '\n', encoding='utf-8')
            finally:
                if gate.locked():
                    gate.release()
                for task in tasks:
                    if not task.done():
                        task.cancel()
                if tasks:
                    await asyncio.gather(*tasks, return_exceptions=True)
                await spot_api._stop_spot_image_refresh_for_shutdown(timeout_sec=.1)
                self.assertTrue(monitor.stop())

    async def test_pressured_image_interval_reuses_cache_until_double_interval(self) -> None:
        spot_api.config.SPOT_IP = 'spot.local'
        spot_api.config.SPOT_REFRESH_INTERVAL = 3.0
        spot_api.config.SPOT_IMAGE_CAPTURE_ENABLED = False
        clock = [100.0]
        requests = []
        driver_clock = SimpleNamespace(monotonic=lambda: clock[0], time=time.time, perf_counter=time.perf_counter)
        monitor = StoragePressureMonitor(lambda: [StoragePressureSample(
            'image_jpeg', 1, 'fixture', True, 'available', byte_limit=100, budget_pending_bytes=80)])

        def response(request):
            requests.append((str(request.url), clock[0]))
            return httpx.Response(200, content=_jpeg_bytes(str(len(requests))), request=request)

        try:
            self.assertTrue(monitor.start())
            deadline = time.monotonic() + 2
            while monitor.snapshot().state != 'PRESSURED' and time.monotonic() < deadline:
                await asyncio.sleep(.01)
            self.assertEqual(monitor.snapshot().state, 'PRESSURED')
            async with httpx.AsyncClient(transport=httpx.MockTransport(response)) as client:
                with patch.object(spot_api, '_storage_pressure_monitor', monitor), \
                        patch.object(spot_api, '_http_client', client), \
                        patch.object(spot_api, 'time', driver_clock):
                    interval = spot_api._spot_image_cache_ttl_sec('operator_live')
                    first, original = await spot_api.fetch_image_async('operator_live')
                    self.assertEqual(len(requests), 1)
                    clock[0] += interval * 1.5
                    cached, metadata = await spot_api.fetch_image_async('operator_live')
                    self.assertEqual(len(requests), 1, 'PRESSURED dispatched before twice the normal interval')
                    self.assertEqual(cached, first)
                    self.assertEqual(metadata['captured_at'], original['captured_at'])
                    self.assertEqual(metadata['age_ms'], interval * 1500)
                    self.assertEqual(metadata['source'], 'cache')
                    self.assertTrue(metadata['image_upstream_suppressed'])
                    self.assertEqual(metadata['suppression_reason'], 'storage_pressure')
                    self.assertGreaterEqual(metadata['retry_after_sec'], 1)
                    clock[0] = 100.0 + interval * 2
                    refreshed, metadata = await spot_api.fetch_image_async('operator_live')
                    self.assertEqual(len(requests), 2)
                    self.assertNotEqual(refreshed, first)
                    self.assertEqual(metadata['source'], 'upstream')
                    self.assertFalse(metadata['image_upstream_suppressed'])
                    self.assertEqual(spot_api._img_http_dispatch_count, 2)
                    self.assertEqual(spot_api._img_upstream_request_count, 2)
                    self.assertEqual(spot_api._img_refresh_failure_count, 0)
                    self.assertEqual(spot_api._img_failure_count, 0)
        finally:
            self.assertTrue(monitor.stop())

    async def test_pressured_image_failure_keeps_dispatch_interval_without_cache(self) -> None:
        spot_api.config.SPOT_IP = 'spot.local'
        spot_api.config.SPOT_REFRESH_INTERVAL = 3.0
        spot_api.config.SPOT_IMAGE_CAPTURE_ENABLED = False
        clock, requests = [100.0], []
        driver_clock = SimpleNamespace(monotonic=lambda: clock[0], time=time.time, perf_counter=time.perf_counter)
        monitor = StoragePressureMonitor(lambda: [StoragePressureSample(
            'image_jpeg', 1, 'fixture', True, 'available', byte_limit=100, budget_pending_bytes=80)])

        def response(request):
            requests.append((str(request.url), clock[0]))
            return httpx.Response(500 if len(requests) == 1 else 200,
                                  content=_jpeg_bytes('recovered'), request=request)

        try:
            self.assertTrue(monitor.start())
            deadline = time.monotonic() + 2
            while monitor.snapshot().state != 'PRESSURED' and time.monotonic() < deadline:
                await asyncio.sleep(.01)
            self.assertEqual(monitor.snapshot().state, 'PRESSURED')
            async with httpx.AsyncClient(transport=httpx.MockTransport(response)) as client:
                with patch.object(spot_api, '_storage_pressure_monitor', monitor), \
                        patch.object(spot_api, '_http_client', client), \
                        patch.object(spot_api, 'time', driver_clock):
                    interval = spot_api._spot_image_cache_ttl_sec('snapshot')
                    with self.assertRaises(spot_api.SpotImageFetchError):
                        await spot_api.fetch_image_async()
                    self.assertIsNone(spot_api._img_cache_entry)
                    self.assertEqual(spot_api._img_failure_count, 1)
                    clock[0] += interval * 1.5
                    with self.assertRaises(spot_api.SpotStoragePressureError):
                        await spot_api.fetch_image_async()
                    self.assertEqual(len(requests), 1)
                    self.assertEqual(spot_api._img_http_dispatch_count, 1)
                    self.assertEqual(spot_api._img_upstream_request_count, 1)
                    self.assertEqual(spot_api._img_failure_count, 1)
                    self.assertEqual(spot_api._img_refresh_failure_count, 1)
                    clock[0] = 100.0 + interval * 2
                    data, metadata = await spot_api.fetch_image_async()
                    self.assertEqual(data, _jpeg_bytes('recovered'))
                    self.assertFalse(metadata['image_upstream_suppressed'])
                    self.assertEqual(len(requests), 2)
                    self.assertEqual(spot_api._img_http_dispatch_count, 2)
                    self.assertEqual(spot_api._img_upstream_request_count, 2)
                    self.assertEqual(spot_api._img_failure_count, 0)
                    self.assertEqual(spot_api._img_refresh_failure_count, 1)
        finally:
            self.assertTrue(monitor.stop())

    async def test_pressure_change_while_image_waits_rechecks_cadence_before_dispatch(self) -> None:
        spot_api.config.SPOT_IP = 'spot.local'
        spot_api.config.SPOT_REFRESH_INTERVAL = 3.0
        spot_api.config.SPOT_IMAGE_CAPTURE_ENABLED = False
        clock, requests, tasks = [100.0], [], []
        pressured = threading.Event()
        driver_clock = SimpleNamespace(monotonic=lambda: clock[0], time=time.time, perf_counter=time.perf_counter)
        monitor = StoragePressureMonitor(lambda: [StoragePressureSample(
            'image_jpeg', 1, 'fixture', True, 'available', byte_limit=100,
            budget_pending_bytes=80 if pressured.is_set() else 0)])

        def response(request):
            requests.append((str(request.url), clock[0]))
            return httpx.Response(200, content=_jpeg_bytes(str(len(requests))), request=request)

        try:
            self.assertTrue(monitor.start())
            deadline = time.monotonic() + 2
            while monitor.snapshot().state != 'NORMAL' and time.monotonic() < deadline:
                await asyncio.sleep(.01)
            self.assertEqual(monitor.snapshot().state, 'NORMAL')
            async with httpx.AsyncClient(transport=httpx.MockTransport(response)) as client:
                with patch.object(spot_api, '_storage_pressure_monitor', monitor), \
                        patch.object(spot_api, '_http_client', client), \
                        patch.object(spot_api, 'time', driver_clock):
                    interval = spot_api._spot_image_cache_ttl_sec('operator_live')
                    first, original = await spot_api.fetch_image_async('operator_live')
                    clock[0] += interval * 1.5
                    await spot_api._spot_device_request_lock.acquire()
                    tasks.extend(asyncio.create_task(spot_api.fetch_image_async('operator_live')) for _ in range(2))
                    deadline = time.monotonic() + 2
                    while spot_api._img_coalesced_waiter_count == 0 and time.monotonic() < deadline:
                        await asyncio.sleep(.01)
                    self.assertEqual(spot_api._img_coalesced_waiter_count, 1)
                    pressured.set()
                    deadline = time.monotonic() + 2
                    while monitor.snapshot().state != 'PRESSURED' and time.monotonic() < deadline:
                        await asyncio.sleep(.01)
                    self.assertEqual(monitor.snapshot().state, 'PRESSURED')
                    spot_api._spot_device_request_lock.release()
                    results = await asyncio.wait_for(asyncio.gather(*tasks), 2)
                    self.assertEqual(len(requests), 1, 'queued image bypassed the pressured dispatch interval')
                    for data, metadata in results:
                        self.assertEqual(data, first)
                        self.assertEqual(metadata['captured_at'], original['captured_at'])
                        self.assertTrue(metadata['image_upstream_suppressed'])
                        self.assertEqual(metadata['source'], 'cache')
                    self.assertEqual(spot_api._img_upstream_request_count, 2)
                    self.assertEqual(spot_api._img_http_dispatch_count, 1)
                    self.assertEqual(spot_api._img_storage_suppressed_task_count, 1)
                    self.assertEqual(spot_api._img_refresh_failure_count, 0)
                    self.assertEqual(spot_api._img_failure_count, 0)
                    clock[0] = 100.0 + interval * 2
                    refreshed, metadata = await spot_api.fetch_image_async('operator_live')
                    self.assertNotEqual(refreshed, first)
                    self.assertFalse(metadata['image_upstream_suppressed'])
                    self.assertEqual(len(requests), 2)
                    self.assertEqual(spot_api._img_http_dispatch_count, 2)
        finally:
            if spot_api._spot_device_request_lock.locked():
                spot_api._spot_device_request_lock.release()
            if tasks:
                await asyncio.gather(*tasks, return_exceptions=True)
            self.assertTrue(monitor.stop())

    async def test_real_image_destination_recovers_without_ui_and_keeps_manual_fact_failure(self) -> None:
        with tempfile.TemporaryDirectory() as directory, ExitStack() as stack:
            root = Path(directory)
            images = root / 'images'
            for key, value in {
                'LOG_PATH': root, 'SPOT_IP': 'spot.local',
                'SPOT_IMAGE_CAPTURE_ENABLED': True, 'SPOT_IMAGE_CAPTURE_MODE': 'all',
                'SPOT_IMAGE_CAPTURE_PATH': str(images), 'SPOT_IMAGE_CAPTURE_MIN_INTERVAL_SEC': 0.0,
                'SPOT_IMAGE_CAPTURE_RETENTION_DAYS': 0, 'SPOT_IMAGE_CAPTURE_LINK_TO_OBSERVATION': False,
            }.items():
                stack.enter_context(patch.object(spot_api.config, key, value))
            transport = FakeSpotHttpTransport()
            monitor = StoragePressureMonitor(spot_api.get_spot_image_storage_pressure_samples)
            stack.enter_context(patch.object(spot_api, '_storage_pressure_monitor', monitor))
            stack.enter_context(patch.object(spot_api, '_spot_http_transport', transport))
            write_bytes, replace_file = Path.write_bytes, os.replace
            unavailable = threading.Event()
            capture_failures, probe_failures = [], []
            probe_due = spot_image_fact.SpotImageCaptureWriter.destination_probe_due

            def probe_due_after_first_failed_write(writer, *, captured_at, now_monotonic):
                # Model the failure that happens after a successful probe and
                # before the next one. The retained capture must not block probes.
                if unavailable.is_set() and not capture_failures:
                    return False
                return probe_due(writer, captured_at=captured_at, now_monotonic=now_monotonic)

            def fail_jpeg_write(path, payload):
                if unavailable.is_set() and path.is_relative_to(images) and path.name.endswith('.jpg.tmp'):
                    capture_failures.append(path.name)
                    raise PermissionError('temporary JPEG destination write failure')
                return write_bytes(path, payload)

            def fail_jpeg_probe(source, target):
                source_path = Path(source)
                if (unavailable.is_set() and source_path.is_relative_to(images)
                        and source_path.name.startswith('.sfl-storage-probe-')):
                    probe_failures.append(source_path.parent)
                    raise PermissionError('temporary JPEG destination probe failure')
                return replace_file(source, target)

            async def wait_for(predicate, label, seconds=8.0):
                deadline = time.monotonic() + seconds
                while time.monotonic() < deadline:
                    if predicate():
                        return
                    await asyncio.sleep(.02)
                self.fail(f'{label}: {monitor.report()}')

            def request_image():
                return backend_app.spot_image(StarletteRequest({
                    'type': 'http', 'method': 'GET', 'path': '/api/spot/live_image.jpg', 'headers': [],
                }))

            stack.enter_context(patch.object(Path, 'write_bytes', fail_jpeg_write))
            stack.enter_context(patch.object(os, 'replace', fail_jpeg_probe))
            stack.enter_context(patch.object(spot_image_fact.SpotImageCaptureWriter,
                                             'destination_probe_due', probe_due_after_first_failed_write))
            try:
                spot_api._activate_spot_image_storage()
                self.assertTrue(monitor.start())
                await wait_for(lambda: monitor.snapshot().state == 'NORMAL', 'initial owner probe')
                available = monitor.report()
                unavailable.set()
                original = await request_image()
                self.assertEqual(original.status_code, 200)
                await wait_for(lambda: spot_api.get_spot_image_capture_health()['pending_recovery'] == 1
                               and monitor.snapshot().state == 'PERSISTENCE_BLOCKED', 'failed JPEG admission')
                self.assertTrue(capture_failures)
                self.assertTrue(probe_failures)
                failed = monitor.report()
                self.assertEqual({row['sink_id']: row['current_storage_availability'] for row in failed['destinations']},
                                 {'image_fact': 'available', 'image_jpeg': 'blocked'})
                cached = await request_image()
                self.assertEqual(cached.status_code, 200)
                self.assertEqual(cached.body, original.body)
                self.assertEqual(cached.headers['x-spot-image-upstream-suppressed'], '1')
                self.assertEqual(cached.headers['x-spot-image-upstream-dispatch'], 'not_dispatched')
                self.assertEqual(len(transport.requests), 1)

                requests_before_recovery = spot_api._img_downstream_request_count
                unavailable.clear()
                await wait_for(lambda: monitor.snapshot().state == 'NORMAL'
                               and spot_api.get_spot_image_capture_health()['recovered_count'] == 1,
                               'owner recovery without UI')
                healthy = monitor.report()
                capture = spot_api.get_spot_image_capture_health()
                self.assertEqual(spot_api._img_downstream_request_count, requests_before_recovery)
                self.assertEqual(len(transport.requests), 1)
                self.assertEqual((capture['enqueued_count'], capture['written_count'], capture['pending_recovery']), (1, 1, 0))
                self.assertGreater(capture['retry_error_count'], 0, 'successful retry erased historical failure')
                self.assertIsNotNone(capture['last_error_at'])
                path, = images.rglob('*.jpg')
                self.assertEqual(path.read_bytes(), original.body)
                fact = root / spot_image_fact.SPOT_IMAGE_FACT_FILENAME
                original_fact = fact.read_bytes()
                (root / 'original-fact.rowbytes').write_bytes(original_fact)
                corrupted = original_fact + b'unexpected,external,change\n'
                fact.write_bytes(corrupted)
                await wait_for(lambda: monitor.snapshot().state == 'PERSISTENCE_BLOCKED'
                               and any(row['sink_id'] == 'image_fact' and row['manual_recovery_required']
                                       for row in monitor.report()['destinations']), 'changed fact file protection')
                manual = monitor.report()
                damaged = next(row for row in manual['destinations'] if row['sink_id'] == 'image_fact')
                self.assertEqual(damaged['probe_status'], 'available')
                await wait_for(lambda: any(row['sink_id'] == 'image_fact' and row['manual_recovery_required']
                                           and row['probe_checked_monotonic'] > damaged['probe_checked_monotonic']
                                           for row in monitor.report()['destinations']), 'manual state after another successful probe')
                manual_after_probe = monitor.report()
                self.assertEqual(manual_after_probe['pressure_state'], 'PERSISTENCE_BLOCKED')
                self.assertEqual(fact.read_bytes(), corrupted)
                self.assertEqual(len(transport.requests), 1)
                self.assertFalse(await asyncio.to_thread(spot_api.stop_spot_image_capture_for_shutdown, 3))
                shutdown = spot_api.get_spot_image_capture_shutdown_status()
                self.assertTrue(shutdown['integrity_unresolved'])
                self.assertFalse(shutdown['worker_alive'])
                (root / 'rv07.json').write_text(json.dumps({
                    'initial': available, 'blocked': failed, 'recovered': healthy, 'capture': capture,
                    'manual': manual, 'manual_after_probe': manual_after_probe, 'shutdown': shutdown,
                    'transport_requests': len(transport.requests), 'ui_before_recovery': requests_before_recovery,
                    'ui_after_recovery': spot_api._img_downstream_request_count,
                    'suppressed_headers': dict(cached.headers), 'failure_attempts': len(capture_failures),
                    'probe_failures': len(probe_failures), 'original_jpeg_sha256': hashlib.sha256(original.body).hexdigest(),
                }, indent=2) + '\n', encoding='utf-8')
            finally:
                unavailable.clear()
                self.assertTrue(await asyncio.to_thread(monitor.stop))
                self.assertTrue(await asyncio.to_thread(spot_api.stop_spot_image_capture_writer, 3))

    async def test_storage_blocked_while_waiting_for_device_lock_returns_503_without_dispatch(self) -> None:
        spot_api.config.SPOT_IP = 'spot.local'
        spot_api.config.SPOT_IMAGE_CAPTURE_ENABLED = False
        blocked = threading.Event()
        monitor = StoragePressureMonitor(lambda: [StoragePressureSample(
            'image_jpeg', 1, 'fixture', True, 'blocked' if blocked.is_set() else 'available')])
        transport = FakeSpotHttpTransport()
        tasks = []
        try:
            self.assertTrue(monitor.start())
            deadline = time.monotonic() + 2
            while monitor.snapshot().state != 'NORMAL' and time.monotonic() < deadline:
                await asyncio.sleep(.01)
            self.assertEqual(monitor.snapshot().state, 'NORMAL')
            with patch.object(spot_api, '_storage_pressure_monitor', monitor, create=True), \
                    patch.object(spot_api, '_spot_http_transport', transport), \
                    patch.object(backend_app.observability_service, 'record_error') as errors, \
                    patch.object(backend_app.observability_service, 'record_spot_image_result') as results:
                await spot_api._spot_device_request_lock.acquire()
                for path in ('/api/spot/image.jpg', '/api/spot/live_image.jpg'):
                    tasks.append(asyncio.create_task(backend_app.spot_image(
                        StarletteRequest({'type': 'http', 'method': 'GET', 'path': path, 'headers': []}))))
                deadline = time.monotonic() + 2
                while spot_api._img_coalesced_waiter_count == 0 and time.monotonic() < deadline:
                    await asyncio.sleep(.01)
                self.assertEqual(spot_api._img_coalesced_waiter_count, 1)
                blocked.set()
                deadline = time.monotonic() + 2
                while monitor.snapshot().state != 'PERSISTENCE_BLOCKED' and time.monotonic() < deadline:
                    await asyncio.sleep(.01)
                self.assertEqual(monitor.snapshot().state, 'PERSISTENCE_BLOCKED')
                spot_api._spot_device_request_lock.release()
                responses = await asyncio.wait_for(asyncio.gather(*tasks, return_exceptions=True), 2)
                self.assertEqual(len(transport.requests), 0,
                                 'blocked image request crossed the transport dispatch boundary')
                for response in responses:
                    self.assertIsInstance(response, HTTPException)
                    self.assertEqual(response.status_code, 503)
                    self.assertEqual(response.detail['code'], 'storage_pressure')
                    self.assertEqual(response.headers['X-Spot-Image-Upstream-Suppressed'], '1')
                    self.assertEqual(response.headers['X-Spot-Image-Upstream-Dispatch'], 'not_dispatched')
                    self.assertGreaterEqual(int(response.headers['Retry-After']), 1)
                self.assertEqual(spot_api._img_failure_count, 0)
                self.assertEqual(spot_api._img_refresh_failure_count, 0)
                self.assertIsNone(spot_api._img_refresh_task)
                errors.assert_not_called()
                self.assertEqual([call.args[0] for call in results.call_args_list], [503, 503])
                diagnostics = spot_api.get_spot_diagnostics()
                self.assertEqual(diagnostics.get('image_http_dispatch_count'), 0,
                                 'actual image dispatch count is unavailable')
                self.assertEqual(diagnostics.get('image_dispatch_attempt_count'), 0)
                self.assertEqual(diagnostics.get('diagnostic_dispatch_attempt_count'), 0)
                self.assertEqual(diagnostics.get('pre_dispatch_suppressed_count'), 1)
                self.assertEqual(diagnostics.get('image_storage_suppressed_task_count'), 1)
                self.assertEqual(diagnostics['image_upstream_request_count'], 1)
                blocked.clear()
                deadline = time.monotonic() + 5
                while monitor.snapshot().state != 'NORMAL' and time.monotonic() < deadline:
                    await asyncio.sleep(.01)
                self.assertEqual(monitor.snapshot().state, 'NORMAL')
                resumed = await backend_app.spot_image(StarletteRequest(
                    {'type': 'http', 'method': 'GET', 'path': '/api/spot/live_image.jpg', 'headers': []}))
                self.assertEqual(resumed.status_code, 200)
                diagnostics = spot_api.get_spot_diagnostics()
                self.assertEqual(diagnostics['image_http_dispatch_count'], 1)
                self.assertEqual(diagnostics.get('image_dispatch_attempt_count'), 1)
                self.assertEqual(diagnostics.get('pre_dispatch_suppressed_count'), 1)
                self.assertEqual(diagnostics['image_storage_suppressed_task_count'], 1)
                self.assertEqual(diagnostics['image_upstream_request_count'], 2)
                self.assertEqual(len(transport.requests), 1)
        finally:
            if spot_api._spot_device_request_lock.locked():
                spot_api._spot_device_request_lock.release()
            if tasks:
                await asyncio.gather(*tasks, return_exceptions=True)
            self.assertTrue(monitor.stop())

    async def test_storage_pressure_reuses_only_current_sensor_cache(self) -> None:
        spot_api.config.SPOT_IP = 'spot.local'
        spot_api.config.SPOT_IMAGE_CAPTURE_ENABLED = False
        transport = FakeSpotHttpTransport()
        monitor = StoragePressureMonitor(lambda: [StoragePressureSample(
            'image_jpeg', 1, 'fixture', True, 'blocked')])
        request = StarletteRequest({'type': 'http', 'method': 'GET',
                                    'path': '/api/spot/live_image.jpg', 'headers': []})
        try:
            with patch.object(spot_api, '_spot_http_transport', transport):
                await spot_api.fetch_image_async()
                original = spot_api._img_cache_entry
                self.assertIsNotNone(original)
                stale = replace(original, captured_at_epoch=original.captured_at_epoch - 30,
                                captured_at_monotonic=original.captured_at_monotonic - 30)
                spot_api._img_cache_entry = stale
                self.assertTrue(monitor.start())
                with patch.object(spot_api, '_storage_pressure_monitor', monitor):
                    try:
                        response = await backend_app.spot_image(request)
                    except HTTPException as exc:
                        response = exc
                    self.assertEqual(response.status_code, 200,
                                     'same-sensor stale JPEG was not retained during storage pressure')
                    self.assertEqual(response.body, original.image_bytes)
                    self.assertEqual(response.headers['X-Spot-Image-At'], str(int(stale.captured_at_epoch * 1000)))
                    self.assertGreaterEqual(float(response.headers['X-Spot-Image-Age-Ms']), 30000)
                    self.assertEqual(response.headers['X-Spot-Image-Upstream-Suppressed'], '1')
                    self.assertEqual(response.headers['X-Spot-Image-Suppression-Reason'], 'storage_pressure')
                    self.assertEqual(int(response.headers['Retry-After']),
                                     math.ceil(max(1, spot_api.get_spot_live_image_refresh_interval_sec())))
                    spot_api._img_cache_entry = original
                    fresh = await backend_app.spot_image(request)
                    self.assertEqual(fresh.headers['X-Spot-Image-Upstream-Suppressed'], '1')
                    spot_api.config.SPOT_IP = 'other-sensor.local'
                    with self.assertRaises(HTTPException) as rejected:
                        await backend_app.spot_image(request)
                    self.assertEqual(rejected.exception.status_code, 503)
                    self.assertEqual(rejected.exception.detail['code'], 'storage_pressure')
                    self.assertEqual(rejected.exception.headers['X-Spot-Image-Upstream-Dispatch'], 'not_dispatched')
                    self.assertEqual(len(transport.requests), 1)
                    self.assertEqual(spot_api._img_refresh_success_count, 1)
                    self.assertEqual(spot_api._img_failure_count, 0)
                    self.assertEqual(spot_api._spot_image_capture_enqueued_count, 0)
        finally:
            self.assertTrue(monitor.stop())

    async def test_fr_t03_blocked_sensor_transition_never_returns_previous_sensor_image(self) -> None:
        with tempfile.TemporaryDirectory() as directory, ExitStack() as stack:
            root = Path(directory)
            for key, value in {
                'LOG_PATH': root, 'SPOT_IP': 'sensor-a.local', 'SPOT_IMAGE_CAPTURE_ENABLED': True,
                'SPOT_IMAGE_CAPTURE_MODE': 'all', 'SPOT_IMAGE_CAPTURE_PATH': 'images',
                'SPOT_IMAGE_CAPTURE_MIN_INTERVAL_SEC': 0.0, 'SPOT_IMAGE_CAPTURE_RETENTION_DAYS': 0,
                'SPOT_IMAGE_CAPTURE_LINK_TO_OBSERVATION': False,
            }.items():
                stack.enter_context(patch.object(spot_api.config, key, value))
            blocked = threading.Event()
            monitor = StoragePressureMonitor(lambda: [StoragePressureSample(
                'image_jpeg', 1, 'a' * 64, True, 'blocked' if blocked.is_set() else 'available',
            )])
            clock = [100.0]
            driver_clock = SimpleNamespace(monotonic=lambda: clock[0], time=lambda: 1795766400.0 + clock[0],
                                           perf_counter=time.perf_counter)
            dispatched, release = asyncio.Event(), asyncio.Event()
            original, delayed = _jpeg_bytes('sensor-A-first'), _jpeg_bytes('sensor-A-late')
            snapshots = {}

            class HeldSensorTransport(FakeSpotHttpTransport):
                async def request(self, request):
                    self.requests.append(request)
                    if len(self.requests) == 2:
                        dispatched.set()
                        await release.wait()
                    body = original if len(self.requests) == 1 else delayed
                    return spot_api.SpotHttpResponse(
                        status_code=200, headers={'content-type': 'image/jpeg'}, body=body, elapsed_ms=1.0,
                    )

            transport = HeldSensorTransport()
            stack.enter_context(patch.object(spot_api, '_spot_http_transport', transport))
            stack.enter_context(patch.object(spot_api, '_storage_pressure_monitor', monitor))
            stack.enter_context(patch.object(spot_api, 'time', driver_clock))
            errors = stack.enter_context(patch.object(backend_app.observability_service, 'record_error'))

            async def wait_for(predicate, label, seconds=6.0):
                deadline = time.monotonic() + seconds
                while time.monotonic() < deadline:
                    if predicate():
                        return
                    await asyncio.sleep(.01)
                self.fail(label)

            def record(label, response):
                snapshots[label] = {'status': response.status_code, 'headers': dict(response.headers),
                                    'selector': str(spot_api.config.SPOT_IP), 'clock': clock[0],
                                    'sha256': hashlib.sha256(response.content).hexdigest(),
                                    'transport_count': len(transport.requests),
                                    'enqueued_count': spot_api.get_spot_image_capture_health()['enqueued_count']}
                if response.status_code == 503:
                    snapshots[label]['body'] = response.json()
                    self.assertEqual(response.json()['detail']['code'], 'storage_pressure')

            late_request = None
            self.assertTrue(monitor.start())
            try:
                await wait_for(lambda: monitor.snapshot().state == 'NORMAL', 'initial monitor did not reach NORMAL')
                async with httpx.AsyncClient(transport=httpx.ASGITransport(app=backend_app.app),
                                             base_url='http://fixture') as dashboard:
                    path = '/api/spot/live_image.jpg'
                    initial = await dashboard.get(path)
                    self.assertEqual(initial.status_code, 200)
                    self.assertEqual(initial.content, original)
                    record('initial_a', initial)
                    initial_cache = spot_api._img_cache_entry
                    self.assertIsNotNone(initial_cache)
                    self.assertEqual(snapshots['initial_a']['enqueued_count'], 1)
                    blocked.set()
                    await wait_for(lambda: monitor.snapshot().state == 'PERSISTENCE_BLOCKED', 'storage did not block')
                    interval = spot_api.get_spot_live_image_refresh_interval_sec()
                    for name, age in (('fresh', interval * .25), ('stale', 30.0)):
                        clock[0] = 100.0 + age
                        same_sensor = await dashboard.get(path)
                        record(f'{name}_a', same_sensor)
                        self.assertEqual(same_sensor.status_code, 200)
                        self.assertEqual(same_sensor.content, original)
                        self.assertEqual(same_sensor.headers['x-spot-image-source'], 'cache')
                        self.assertEqual(same_sensor.headers['x-spot-image-at'], initial.headers['x-spot-image-at'])
                        self.assertAlmostEqual(float(same_sensor.headers['x-spot-image-age-ms']), age * 1000, delta=.11)
                        spot_api.config.SPOT_IP = 'sensor-b.local'
                        other_sensor = await dashboard.get(path)
                        record(f'{name}_b', other_sensor)
                        self.assertEqual(other_sensor.status_code, 503)
                        self.assertNotIn('x-spot-image-at', other_sensor.headers)
                        self.assertEqual(len(transport.requests), 1)
                        self.assertIs(spot_api._img_cache_entry, initial_cache)
                        self.assertEqual(snapshots[f'{name}_b']['enqueued_count'], 1)
                        spot_api.config.SPOT_IP = 'sensor-a.local'

                    blocked.clear()
                    await wait_for(lambda: monitor.snapshot().state == 'NORMAL', 'monitor did not recover')
                    late_request = asyncio.create_task(dashboard.get(path))
                    await asyncio.wait_for(dispatched.wait(), 2)
                    blocked.set()
                    await wait_for(lambda: monitor.snapshot().state == 'PERSISTENCE_BLOCKED', 'second storage block missing')
                    spot_api.config.SPOT_IP = 'sensor-b.local'
                    before_late = await dashboard.get(path)
                    record('pending_b', before_late)
                    self.assertEqual(before_late.status_code, 503)
                    self.assertEqual(snapshots['pending_b']['enqueued_count'], 1)
                    release.set()
                    late = await asyncio.wait_for(late_request, 3)
                    record('late_a_response_on_b', late)
                    self.assertEqual(late.status_code, 503)
                    self.assertIsNotNone(spot_api._img_cache_entry)
                    self.assertEqual(spot_api._img_cache_entry.image_bytes, delayed)
                    self.assertEqual(spot_api._img_cache_entry.image_url, 'http://sensor-a.local/image.jpg')
                    self.assertEqual(snapshots['late_a_response_on_b']['enqueued_count'], 2)
                    again = await dashboard.get(path)
                    record('after_late_b', again)
                    self.assertEqual(again.status_code, 503)
                    self.assertEqual(snapshots['after_late_b']['enqueued_count'], 2)
                    self.assertEqual([request.url for request in transport.requests], ['http://sensor-a.local/image.jpg'] * 2)
                    self.assertEqual(spot_api._img_failure_count, 0)
                    self.assertEqual(spot_api._img_refresh_failure_count, 0)
                    errors.assert_not_called()

                await wait_for(lambda: spot_api.get_spot_image_capture_health()['written_count'] == 2,
                               'original A captures did not reach storage')
                self.assertTrue(await asyncio.to_thread(spot_api.stop_spot_image_capture_for_shutdown, 3))
                (root / 'fr-t03.json').write_text(json.dumps({
                    'interval': interval, 'responses': snapshots, 'dispatch_urls': [request.url for request in transport.requests],
                    'a_first_sha256': hashlib.sha256(original).hexdigest(), 'a_late_sha256': hashlib.sha256(delayed).hexdigest(),
                    'shutdown': spot_api.get_spot_image_capture_shutdown_status(),
                }, indent=2) + '\n', encoding='utf-8')
            finally:
                release.set()
                if late_request is not None:
                    await asyncio.gather(late_request, return_exceptions=True)
                self.assertTrue(await asyncio.to_thread(monitor.stop))
                self.assertTrue(await asyncio.to_thread(spot_api.stop_spot_image_capture_writer, 3))

    async def test_storage_pressure_headers_are_exposed_to_browser_clients(self) -> None:
        spot_api.config.SPOT_IP = 'spot.local'
        monitor = StoragePressureMonitor(lambda: [StoragePressureSample(
            'image_jpeg', 1, 'fixture', True, 'blocked')])
        try:
            self.assertTrue(monitor.start())
            with patch.object(spot_api, '_storage_pressure_monitor', monitor):
                async with httpx.AsyncClient(transport=httpx.ASGITransport(app=backend_app.app),
                                             base_url='http://fixture') as client:
                    response = await client.get('/api/spot/live_image.jpg', headers={'Origin': 'http://viewer.local'})
                    image_status = (await client.get('/api/spot/config')).json()['image']
            self.assertEqual(response.status_code, 503)
            self.assertEqual(response.json()['detail']['code'], 'storage_pressure')
            exposed = {name.strip().lower() for name in response.headers.get('access-control-expose-headers', '').split(',')}
            required = {'x-spot-image-upstream-suppressed', 'x-spot-image-suppression-reason',
                        'x-spot-image-upstream-dispatch', 'retry-after'}
            self.assertTrue(required <= exposed, 'browser cannot read the storage pressure headers')
            self.assertEqual(response.headers['x-spot-image-upstream-suppressed'], '1')
            self.assertEqual(response.headers['x-spot-image-upstream-dispatch'], 'not_dispatched')
            self.assertEqual(image_status['image_upstream_dispatch'], 'not_dispatched')
            self.assertTrue(image_status['image_upstream_suppressed'])
            self.assertEqual(image_status['retry_after_sec'], int(response.headers['retry-after']))
            self.assertGreaterEqual(int(response.headers['retry-after']), 1)
        finally:
            self.assertTrue(monitor.stop())

    async def test_dispatched_image_finishes_after_storage_becomes_blocked(self) -> None:
        spot_api.config.SPOT_IP = 'spot.local'
        spot_api.config.SPOT_IMAGE_CAPTURE_ENABLED = False
        blocked = threading.Event()
        dispatched, release = asyncio.Event(), asyncio.Event()
        monitor = StoragePressureMonitor(lambda: [StoragePressureSample(
            'image_jpeg', 1, 'fixture', True, 'blocked' if blocked.is_set() else 'available')])

        class HeldTransport(FakeSpotHttpTransport):
            async def request(self, request):
                dispatched.set()
                await release.wait()
                return self.request_sync(request)

        transport = HeldTransport()
        task = None
        try:
            self.assertTrue(monitor.start())
            deadline = time.monotonic() + 2
            while monitor.snapshot().state != 'NORMAL' and time.monotonic() < deadline:
                await asyncio.sleep(.01)
            self.assertEqual(monitor.snapshot().state, 'NORMAL')
            with patch.object(spot_api, '_storage_pressure_monitor', monitor), \
                    patch.object(spot_api, '_spot_http_transport', transport):
                task = asyncio.create_task(spot_api.fetch_image_async(profile='operator_live'))
                await asyncio.wait_for(dispatched.wait(), 2)
                blocked.set()
                deadline = time.monotonic() + 2
                while monitor.snapshot().state != 'PERSISTENCE_BLOCKED' and time.monotonic() < deadline:
                    await asyncio.sleep(.01)
                self.assertEqual(monitor.snapshot().state, 'PERSISTENCE_BLOCKED')
                release.set()
                data, metadata = await asyncio.wait_for(task, 2)
                self.assertEqual(data, _jpeg_bytes('guarded-image'))
                self.assertEqual(metadata['source'], 'upstream')
                self.assertEqual(metadata['image_upstream_dispatch'], 'dispatched')
                self.assertFalse(metadata['image_upstream_suppressed'])
                self.assertIsNone(metadata['retry_after_sec'])
                diagnostics = spot_api.get_spot_diagnostics()
                self.assertEqual(diagnostics['image_http_dispatch_count'], 1)
                self.assertEqual(diagnostics['image_storage_suppressed_task_count'], 0)
                self.assertEqual(spot_api._img_refresh_success_count, 1)
                self.assertEqual(spot_api._img_failure_count, 0)
        finally:
            release.set()
            if task is not None:
                await asyncio.gather(task, return_exceptions=True)
            self.assertTrue(monitor.stop())

    async def test_storage_pressure_rechecks_sensor_after_image_lock_wait(self) -> None:
        spot_api.config.SPOT_IP = 'spot.local'
        spot_api.config.SPOT_IMAGE_CAPTURE_ENABLED = False
        blocked = threading.Event()
        monitor = StoragePressureMonitor(lambda: [StoragePressureSample(
            'image_jpeg', 1, 'fixture', True, 'blocked' if blocked.is_set() else 'available')])
        transport = FakeSpotHttpTransport()
        task = None
        try:
            self.assertTrue(monitor.start())
            deadline = time.monotonic() + 2
            while monitor.snapshot().state != 'NORMAL' and time.monotonic() < deadline:
                await asyncio.sleep(.01)
            self.assertEqual(monitor.snapshot().state, 'NORMAL')
            with patch.object(spot_api, '_storage_pressure_monitor', monitor), \
                    patch.object(spot_api, '_spot_http_transport', transport):
                await spot_api.fetch_image_async()
                entry = spot_api._img_cache_entry
                spot_api._img_cache_entry = replace(entry, captured_at_monotonic=entry.captured_at_monotonic - 30)
                await spot_api._img_fetch_lock.acquire()
                task = asyncio.create_task(backend_app.spot_image(StarletteRequest(
                    {'type': 'http', 'method': 'GET', 'path': '/api/spot/live_image.jpg', 'headers': []})))
                await asyncio.sleep(.01)
                self.assertFalse(task.done())
                spot_api.config.SPOT_IP = 'other-sensor.local'
                blocked.set()
                deadline = time.monotonic() + 2
                while monitor.snapshot().state != 'PERSISTENCE_BLOCKED' and time.monotonic() < deadline:
                    await asyncio.sleep(.01)
                self.assertEqual(monitor.snapshot().state, 'PERSISTENCE_BLOCKED')
                spot_api._img_fetch_lock.release()
                responses = await asyncio.gather(task, return_exceptions=True)
                self.assertEqual(responses[0].status_code, 503,
                                 'old sensor JPEG escaped after configuration changed during lock wait')
                self.assertEqual(responses[0].detail['code'], 'storage_pressure')
                self.assertEqual(len(transport.requests), 1)
        finally:
            if spot_api._img_fetch_lock.locked():
                spot_api._img_fetch_lock.release()
            if task is not None:
                await asyncio.gather(task, return_exceptions=True)
            self.assertTrue(monitor.stop())

    async def test_snapshot_and_live_callers_share_one_upstream_refresh(self) -> None:
        spot_api.config.SPOT_IP = "spot.local"
        image_bytes = _jpeg_bytes("shared-profiles")
        refresh_started = asyncio.Event()
        release_refresh = asyncio.Event()

        async def request_image(_client: httpx.AsyncClient, _image_url: str, *, profile: str = 'snapshot') -> bytes:
            refresh_started.set()
            await release_refresh.wait()
            return image_bytes

        with patch.object(
            spot_api,
            "_request_spot_image",
            side_effect=request_image,
        ) as request_mock:
            snapshot_task = asyncio.create_task(
                spot_api.fetch_image_async(profile="snapshot")
            )
            await refresh_started.wait()
            live_task = asyncio.create_task(
                spot_api.fetch_image_async(profile="operator_live")
            )
            await asyncio.sleep(0)
            release_refresh.set()
            snapshot_result, live_result = await asyncio.gather(snapshot_task, live_task)

        self.assertEqual(request_mock.await_count, 1)
        self.assertEqual(snapshot_result[0], image_bytes)
        self.assertEqual(live_result[0], image_bytes)
        self.assertEqual(snapshot_result[1]["profile"], "snapshot")
        self.assertEqual(live_result[1]["profile"], "operator_live")
        self.assertEqual(
            spot_api.get_spot_diagnostics()["image_live_downstream_request_count"],
            1,
        )

    async def test_official_image_requests_are_single_flight(self) -> None:
        spot_api.config.SPOT_IP = "spot.local"
        spot_api.config.SPOT_REFRESH_INTERVAL = 3.0
        image_bytes = _jpeg_bytes("single-flight")
        active_requests = 0
        maximum_active_requests = 0
        recorded_waits = []

        def record_wait(is_leader, duration_ns):
            recorded_waits.append((is_leader, duration_ns))

        async def request_image(client: httpx.AsyncClient, image_url: str, *, profile: str = 'snapshot') -> bytes:
            nonlocal active_requests, maximum_active_requests
            self.assertEqual(image_url, "http://spot.local/image.jpg")
            active_requests += 1
            maximum_active_requests = max(maximum_active_requests, active_requests)
            await asyncio.sleep(0.01)
            active_requests -= 1
            return image_bytes

        with (
            patch.object(spot_api, "_request_spot_image", side_effect=request_image) as request_mock,
            patch.object(spot_api, "_maybe_enqueue_spot_image_capture_async") as enqueue_mock,
        ):
            results = await asyncio.gather(
                *(spot_api.fetch_image_async(record_wait=record_wait) for _ in range(20))
            )
            cached_result = await spot_api.fetch_image_async(record_wait=record_wait)

        self.assertEqual(cached_result[1]['source'], 'cache')
        self.assertEqual(len(recorded_waits), 20)
        self.assertEqual(sum(is_leader for is_leader, _ in recorded_waits), 1)
        self.assertTrue(all(duration_ns > 0 for _, duration_ns in recorded_waits))
        self.assertTrue(all(data == image_bytes for data, _meta in results))
        self.assertEqual(request_mock.await_count, 1)
        self.assertEqual(maximum_active_requests, 1)
        sources = [meta["source"] for _data, meta in results]
        self.assertEqual(sources.count("upstream"), 1)
        self.assertEqual(sources.count("coalesced"), 19)
        enqueue_mock.assert_called_once()
        diagnostics = spot_api.get_spot_diagnostics()
        self.assertEqual(diagnostics["image_singleflight_leader_count"], 1)
        self.assertEqual(diagnostics["image_coalesced_waiter_count"], 19)
        self.assertEqual(diagnostics["image_upstream_request_count"], 1)
        self.assertEqual(diagnostics["image_downstream_request_count"], 21)

    async def test_expired_image_cache_refreshes_without_serving_stale_on_error(self) -> None:
        spot_api.config.SPOT_IP = "spot.local"
        spot_api.config.SPOT_REFRESH_INTERVAL = 1.0
        image_bytes = _jpeg_bytes("first-image")
        upstream_error = spot_api.SpotImageFetchError(
            "upstream-timeout",
            "timed out",
            image_url="http://spot.local/image.jpg",
            upstream_status=None,
        )
        request_mock = AsyncMock(side_effect=[image_bytes, upstream_error])

        with patch.object(spot_api, "_request_spot_image", request_mock):
            first_data, _first_meta = await spot_api.fetch_image_async()
            cached = spot_api._img_cache_entry
            self.assertIsNotNone(cached)
            assert cached is not None
            spot_api._img_cache_entry = spot_api._SpotImageCacheEntry(
                image_bytes=cached.image_bytes,
                captured_at_epoch=cached.captured_at_epoch,
                captured_at_monotonic=cached.captured_at_monotonic - 4.0,
                upstream_latency_ms=cached.upstream_latency_ms,
            )
            with self.assertRaises(spot_api.SpotImageFetchError):
                await spot_api.fetch_image_async()

        self.assertEqual(first_data, image_bytes)
        self.assertEqual(request_mock.await_count, 2)
        diagnostics = spot_api.get_spot_diagnostics()
        self.assertFalse(diagnostics["image_cache_fresh"])
        self.assertEqual(diagnostics["image_refresh_success_count"], 1)
        self.assertEqual(diagnostics["image_refresh_failure_count"], 1)
        self.assertEqual(diagnostics["failure_count"], 1)

    async def test_failed_image_refresh_recovers_with_the_next_shared_refresh(self) -> None:
        spot_api.config.SPOT_IP = "spot.local"
        spot_api.config.SPOT_REFRESH_INTERVAL = 1.0
        first_image = _jpeg_bytes("first-image")
        recovered_image = _jpeg_bytes("recovered-image")
        recovery_started = asyncio.Event()
        release_recovery = asyncio.Event()
        upstream_error = spot_api.SpotImageFetchError(
            "upstream-timeout",
            "timed out",
            image_url="http://spot.local/image.jpg",
            upstream_status=None,
        )

        async def request_image(client: httpx.AsyncClient, image_url: str, *, profile: str = 'snapshot') -> bytes:
            call_number = request_mock.await_count
            if call_number == 1:
                return first_image
            if call_number == 2:
                raise upstream_error
            recovery_started.set()
            await release_recovery.wait()
            return recovered_image

        request_mock = AsyncMock(side_effect=request_image)

        with patch.object(spot_api, "_request_spot_image", request_mock):
            await spot_api.fetch_image_async()
            cached = spot_api._img_cache_entry
            self.assertIsNotNone(cached)
            assert cached is not None
            spot_api._img_cache_entry = spot_api._SpotImageCacheEntry(
                image_bytes=cached.image_bytes,
                captured_at_epoch=cached.captured_at_epoch,
                captured_at_monotonic=cached.captured_at_monotonic - 4.0,
                upstream_latency_ms=cached.upstream_latency_ms,
            )

            with self.assertRaises(spot_api.SpotImageFetchError):
                await spot_api.fetch_image_async()
            recovery_leader = asyncio.create_task(spot_api.fetch_image_async())
            await recovery_started.wait()
            recovery_waiter = asyncio.create_task(spot_api.fetch_image_async())
            await asyncio.sleep(0)
            release_recovery.set()
            recovered_results = await asyncio.gather(recovery_leader, recovery_waiter)

        self.assertEqual([result[0] for result in recovered_results], [recovered_image] * 2)
        self.assertEqual(
            {result[1]["source"] for result in recovered_results},
            {"upstream", "coalesced"},
        )
        self.assertEqual(request_mock.await_count, 3)
        self.assertIsNotNone(spot_api._img_cache_entry)
        assert spot_api._img_cache_entry is not None
        self.assertEqual(spot_api._img_cache_entry.image_bytes, recovered_image)
        diagnostics = spot_api.get_spot_diagnostics()
        self.assertEqual(diagnostics["image_refresh_success_count"], 2)
        self.assertEqual(diagnostics["image_refresh_failure_count"], 1)
        self.assertEqual(diagnostics["image_coalesced_waiter_count"], 1)
        self.assertEqual(diagnostics["failure_count"], 0)

    async def test_second_cache_check_is_not_counted_as_a_coalesced_waiter(self) -> None:
        spot_api.config.SPOT_IP = "spot.local"
        cached_entry = spot_api._SpotImageCacheEntry(
            image_bytes=_jpeg_bytes("racing-cache-hit"),
            captured_at_epoch=time.time(),
            captured_at_monotonic=time.monotonic(),
            upstream_latency_ms=4.0,
        )
        spot_api._img_cache_entry = cached_entry

        with (
            patch.object(
                spot_api,
                "_is_spot_image_cache_fresh",
                side_effect=[False, True],
            ) as freshness_mock,
            patch.object(spot_api, "_request_spot_image", AsyncMock()) as request_mock,
        ):
            image_data, metadata = await spot_api.fetch_image_async()

        self.assertEqual(image_data, cached_entry.image_bytes)
        self.assertEqual(metadata["source"], "cache")
        self.assertEqual(freshness_mock.call_count, 2)
        request_mock.assert_not_awaited()
        diagnostics = spot_api.get_spot_diagnostics()
        self.assertEqual(diagnostics["image_cache_hit_count"], 1)
        self.assertEqual(diagnostics["image_coalesced_waiter_count"], 0)
        self.assertEqual(diagnostics["image_upstream_request_count"], 0)

    async def test_shared_image_refresh_failure_is_recorded_once_for_all_waiters(self) -> None:
        spot_api.config.SPOT_IP = "spot.local"
        refresh_started = asyncio.Event()
        release_refresh = asyncio.Event()

        async def fail_refresh(client: httpx.AsyncClient, image_url: str, *, profile: str = 'snapshot') -> bytes:
            refresh_started.set()
            await release_refresh.wait()
            raise spot_api.SpotImageFetchError(
                "upstream-timeout",
                "timed out",
                image_url=image_url,
                upstream_status=None,
            )

        with patch.object(spot_api, "_request_spot_image", side_effect=fail_refresh) as request_mock:
            first_task = asyncio.create_task(spot_api.fetch_image_async())
            await refresh_started.wait()
            waiter_tasks = [
                asyncio.create_task(spot_api.fetch_image_async())
                for _ in range(19)
            ]
            await asyncio.sleep(0)
            release_refresh.set()
            results = await asyncio.gather(first_task, *waiter_tasks, return_exceptions=True)

        self.assertTrue(all(isinstance(result, spot_api.SpotImageFetchError) for result in results))
        self.assertEqual(request_mock.await_count, 1)
        diagnostics = spot_api.get_spot_diagnostics()
        self.assertEqual(diagnostics["image_refresh_failure_count"], 1)
        self.assertEqual(diagnostics["failure_count"], 1)
        self.assertEqual(diagnostics["image_coalesced_waiter_count"], 19)

    async def test_cancelling_one_image_waiter_does_not_cancel_shared_refresh(self) -> None:
        spot_api.config.SPOT_IP = "spot.local"
        image_bytes = _jpeg_bytes("shielded-image")
        refresh_started = asyncio.Event()
        release_refresh = asyncio.Event()

        async def request_image(client: httpx.AsyncClient, image_url: str, *, profile: str = 'snapshot') -> bytes:
            refresh_started.set()
            await release_refresh.wait()
            return image_bytes

        with patch.object(spot_api, "_request_spot_image", side_effect=request_image) as request_mock:
            cancelled_waiter = asyncio.create_task(spot_api.fetch_image_async())
            await refresh_started.wait()
            surviving_waiter = asyncio.create_task(spot_api.fetch_image_async())
            await asyncio.sleep(0)
            cancelled_waiter.cancel()
            with self.assertRaises(asyncio.CancelledError):
                await cancelled_waiter
            release_refresh.set()
            surviving_result = await surviving_waiter

        self.assertEqual(surviving_result[0], image_bytes)
        self.assertEqual(surviving_result[1]["source"], "coalesced")
        self.assertEqual(request_mock.await_count, 1)
        self.assertEqual(spot_api.get_spot_diagnostics()["image_refresh_success_count"], 1)

    async def test_cancelling_all_image_waiters_still_publishes_the_shared_result(self) -> None:
        spot_api.config.SPOT_IP = "spot.local"
        image_bytes = _jpeg_bytes("background-result")
        refresh_started = asyncio.Event()
        release_refresh = asyncio.Event()

        async def request_image(client: httpx.AsyncClient, image_url: str, *, profile: str = 'snapshot') -> bytes:
            refresh_started.set()
            await release_refresh.wait()
            return image_bytes

        with patch.object(spot_api, "_request_spot_image", side_effect=request_image) as request_mock:
            leader = asyncio.create_task(spot_api.fetch_image_async())
            await refresh_started.wait()
            waiters = [
                asyncio.create_task(spot_api.fetch_image_async())
                for _ in range(4)
            ]
            await asyncio.sleep(0)
            for task in (leader, *waiters):
                task.cancel()
            cancelled_results = await asyncio.gather(leader, *waiters, return_exceptions=True)
            self.assertTrue(all(isinstance(result, asyncio.CancelledError) for result in cancelled_results))

            refresh_task = spot_api._img_refresh_task
            self.assertIsNotNone(refresh_task)
            release_refresh.set()
            assert refresh_task is not None
            published_entry = await refresh_task
            cached_data, cached_meta = await spot_api.fetch_image_async()

        self.assertEqual(published_entry.image_bytes, image_bytes)
        self.assertEqual(cached_data, image_bytes)
        self.assertEqual(cached_meta["source"], "cache")
        self.assertEqual(request_mock.await_count, 1)
        self.assertEqual(spot_api.get_spot_diagnostics()["image_refresh_success_count"], 1)

    async def test_completed_refresh_cleanup_preserves_a_replacement_task(self) -> None:
        spot_api.config.SPOT_IP = "spot.local"
        image_bytes = _jpeg_bytes("completed-refresh")
        refresh_started = asyncio.Event()
        release_refresh = asyncio.Event()
        release_replacement = asyncio.Event()

        async def request_image(client: httpx.AsyncClient, image_url: str, *, profile: str = 'snapshot') -> bytes:
            refresh_started.set()
            await release_refresh.wait()
            return image_bytes

        async def replacement_refresh() -> spot_api._SpotImageCacheEntry:
            await release_replacement.wait()
            return spot_api._SpotImageCacheEntry(
                image_bytes=_jpeg_bytes("replacement"),
                captured_at_epoch=time.time(),
                captured_at_monotonic=time.monotonic(),
                upstream_latency_ms=1.0,
            )

        with patch.object(spot_api, "_request_spot_image", side_effect=request_image):
            first_caller = asyncio.create_task(spot_api.fetch_image_async())
            await refresh_started.wait()
            first_refresh = spot_api._img_refresh_task
            self.assertIsNotNone(first_refresh)

            await spot_api._img_fetch_lock.acquire()
            try:
                release_refresh.set()
                assert first_refresh is not None
                await asyncio.wait_for(asyncio.shield(first_refresh), timeout=1.0)
                replacement_task = asyncio.create_task(replacement_refresh())
                spot_api._img_refresh_task = replacement_task
            finally:
                spot_api._img_fetch_lock.release()

            first_result = await first_caller
            self.assertEqual(first_result[0], image_bytes)
            self.assertIs(spot_api._img_refresh_task, replacement_task)
            release_replacement.set()
            await replacement_task

    async def test_image_refresh_shutdown_is_bounded_and_rejects_new_work(self) -> None:
        spot_api.config.SPOT_IP = "spot.local"
        refresh_started = asyncio.Event()

        async def never_complete(client: httpx.AsyncClient, image_url: str, *, profile: str = 'snapshot') -> bytes:
            refresh_started.set()
            await asyncio.Event().wait()
            return b"unreachable"

        with patch.object(spot_api, "_request_spot_image", side_effect=never_complete) as request_mock:
            caller_task = asyncio.create_task(spot_api.fetch_image_async())
            await refresh_started.wait()
            drained = await spot_api._stop_spot_image_refresh_for_shutdown(timeout_sec=0.01)
            with self.assertRaises(asyncio.CancelledError):
                await caller_task
            with self.assertRaises(spot_api.SpotImageFetchError) as stopped_context:
                await spot_api.fetch_image_async()

        self.assertTrue(drained)
        self.assertEqual(stopped_context.exception.code, "shutdown")
        self.assertEqual(request_mock.await_count, 1)
        self.assertFalse(spot_api.get_spot_diagnostics()["image_accepting_requests"])

    def test_image_snapshot_encoding_chunks_large_strings_without_changing_bytes(self):
        for blob in ('x' * (2 * 1024 * 1024), '\u00e9\uac00\U0001f600\\"\n' * 32768):
            with self.subTest(unicode=not blob.isascii()), tempfile.TemporaryDirectory() as directory:
                self.configure_image_capture(Path(directory))
                snapshot = {'spot_poll_seq': 1, 'configuration_blob': blob,
                            'spot_poll_status': 'success', 'spot_raw_validity': 'valid_temperature'}
                spot_api._spot_temperature_snapshot = snapshot
                expected = json.dumps(snapshot, ensure_ascii=False, allow_nan=False,
                                      sort_keys=True, separators=(',', ':')).encode('utf-8')
                lengths = []
                original = json.encoder.encode_basestring
                def observe(value):
                    lengths.append(len(value))
                    return original(value)
                try:
                    with patch.object(json.encoder, 'encode_basestring', observe), \
                         patch.object(spot_api, '_start_spot_image_capture_worker'):
                        result = spot_api._maybe_enqueue_spot_image_capture(
                            image_bytes=_jpeg_bytes('chunks'), captured_at=time.time(),
                            image_url='http://spot.local/image.jpg', source='test')
                        self.assertEqual(result.status, 'ACCEPTED')
                        with spot_api._SPOT_IMAGE_CAPTURE_QUEUE.mutex:
                            event, = spot_api._SPOT_IMAGE_CAPTURE_QUEUE.queue
                        self.assertEqual(event.observation_snapshot, expected)
                        self.assertTrue(lengths)
                        self.assertLessEqual(max(lengths), 65536, 'one JSON string operation monopolizes the worker')
                finally:
                    spot_api._start_spot_image_capture_worker()
                    self.assertTrue(spot_api.flush_spot_image_capture_queue(3))
                    self.assertTrue(spot_api.stop_spot_image_capture_writer(3))

    def test_image_snapshot_workspace_is_reserved_before_chunk_encoding(self):
        from backend.FacilityData.persistence_payload import image_snapshot_encoding_workspace
        snapshot = {'spot_poll_seq': 1, 'configuration_blob': 'é' * 8}
        _, byte_bound, characters, width = spot_api.prepare_json_payload(snapshot, 1024 * 1024, text_copies=2)
        jpeg = _jpeg_bytes('workspace')
        required = len(jpeg) + image_snapshot_encoding_workspace(byte_bound, characters, width)
        for budget in (required - 1, required):
            with self.subTest(budget=budget), tempfile.TemporaryDirectory() as directory:
                self.configure_image_capture(Path(directory))
                spot_api._spot_temperature_snapshot = snapshot
                original = spot_api.encode_image_snapshot_payload
                seen = []
                def encode(value):
                    state = spot_api.get_spot_image_capture_shutdown_status()
                    seen.append(state['pending_workspace_payload_bytes'])
                    return original(value)
                try:
                    with patch.object(spot_api, '_SPOT_IMAGE_CAPTURE_PAYLOAD_BYTE_LIMIT', budget), \
                         patch.object(spot_api, '_start_spot_image_capture_worker'), \
                         patch.object(spot_api, '_request_spot_image_manifest_initialization'), \
                         patch.object(spot_api, 'encode_image_snapshot_payload', encode):
                        result = spot_api._maybe_enqueue_spot_image_capture(
                            image_bytes=jpeg, captured_at=time.time(),
                            image_url='http://spot.local/image.jpg', source='test')
                        if budget < required:
                            self.assertEqual((result.status, result.reason), ('REJECTED_LIMIT', 'pending_byte_limit'))
                            self.assertEqual(seen, [])
                            self.assertEqual(spot_api.get_spot_image_capture_shutdown_status()['pending_payload_bytes'], 0)
                        else:
                            self.assertEqual(result.status, 'ACCEPTED')
                            self.assertEqual(seen, [required])
                finally:
                    spot_api._start_spot_image_capture_worker()
                    self.assertTrue(spot_api.flush_spot_image_capture_queue(3))
                    self.assertTrue(spot_api.stop_spot_image_capture_writer(3))

    def hold_image_preflight(self):
        entered, release = threading.Event(), threading.Event()
        loop_thread = threading.get_ident()
        threads = []
        prepare = spot_api.prepare_json_payload

        def held(*args, **kwargs):
            threads.append(threading.get_ident())
            entered.set()
            # The RED implementation runs here on the loop; do not deadlock it.
            if threading.get_ident() != loop_thread and not release.wait(5):
                raise RuntimeError('test preparation was not released')
            return prepare(*args, **kwargs)
        return entered, release, threads, patch.object(spot_api, 'prepare_json_payload', held)

    async def test_image_preparation_runs_off_loop_and_keeps_acquisition_binding(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            self.configure_image_capture(root)
            spot_api.config.SPOT_IP = 'spot.local'
            spot_api._spot_temperature_snapshot = {
                'spot_service_instance_id': 'async-binding', 'spot_poll_seq': 1,
                'spot_last_poll_completed_at': '2026-09-29T00:00:01Z',
                'spot_poll_status': 'success', 'spot_raw_validity': 'valid_temperature',
            }
            entered, release, threads, hold = self.hold_image_preflight()
            with hold, patch.object(spot_api, '_request_spot_image', return_value=_jpeg_bytes('async-binding')), \
                 patch.object(spot_api, '_start_spot_image_capture_worker'), \
                 patch.object(spot_api, '_request_spot_image_manifest_initialization'):
                caller = asyncio.create_task(spot_api.fetch_image_async())
                try:
                    self.assertTrue(await asyncio.to_thread(entered.wait, 2))
                    self.assertNotIn(threading.get_ident(), threads, 'JSON preparation blocked the event loop')
                    self.assertFalse(caller.done())
                    capture_id = spot_api._img_cache_entry.capture_id
                    generation = spot_api._spot_image_storage_generation
                    with spot_api.config.PERSISTENCE_CONFIG_LOCK:
                        spot_api.config.LOG_PATH = root / 'B'
                        with spot_api._spot_temperature_snapshot_lock:
                            spot_api._spot_temperature_snapshot = {
                                **spot_api._spot_temperature_snapshot, 'spot_poll_seq': 2,
                            }
                        spot_api._activate_spot_image_storage()
                    release.set()
                    await caller
                    with spot_api._SPOT_IMAGE_CAPTURE_QUEUE.mutex:
                        event, = spot_api._SPOT_IMAGE_CAPTURE_QUEUE.queue
                    self.assertEqual(event.capture_id, capture_id)
                    self.assertEqual(event.writer_signature[0], root)
                    self.assertEqual(json.loads(event.observation_snapshot)['spot_poll_seq'], 1)
                    self.assertEqual(spot_api._spot_image_capture_pending_stages[id(event)].config_generation, generation)
                    self.assertEqual(spot_api._spot_image_storage_activation[1][0], root / 'B')
                finally:
                    release.set()
                    await asyncio.gather(caller, return_exceptions=True)
                    await spot_api._stop_spot_image_refresh_for_shutdown(.5)
            spot_api._start_spot_image_capture_worker()
            self.assertTrue(spot_api.flush_spot_image_capture_queue(3))
            self.assertTrue(spot_api.stop_spot_image_capture_writer(3))
            self.assertEqual(len(list((root / 'spot_images').rglob('*.jpg'))), 1)
            self.assertEqual(spot_api.get_spot_image_capture_shutdown_status()['pending_payload_bytes'], 0)

    async def test_image_preparation_survives_waiter_cancel_and_shutdown_timeout(self):
        with tempfile.TemporaryDirectory() as directory:
            self.configure_image_capture(Path(directory))
            spot_api.config.SPOT_IP = 'spot.local'
            spot_api._spot_temperature_snapshot = {
                'spot_poll_seq': 1, 'spot_poll_status': 'success', 'spot_raw_validity': 'valid_temperature'}
            entered, release, threads, hold = self.hold_image_preflight()
            with hold, patch.object(spot_api, '_request_spot_image', return_value=_jpeg_bytes('cancel-waiter')):
                caller = asyncio.create_task(spot_api.fetch_image_async())
                refresh = None
                try:
                    self.assertTrue(await asyncio.to_thread(entered.wait, 2))
                    self.assertNotIn(threading.get_ident(), threads)
                    refresh = spot_api._img_refresh_task
                    caller.cancel()
                    with self.assertRaises(asyncio.CancelledError):
                        await caller
                    self.assertFalse(await spot_api._stop_spot_image_refresh_for_shutdown(.01))
                    self.assertIs(spot_api._img_refresh_task, refresh)
                    self.assertFalse(refresh.done())
                    self.assertTrue(spot_api.get_spot_diagnostics()['image_preparation_pending'])
                    self.assertEqual(spot_api.get_spot_image_capture_shutdown_status()['preparing_capture_count'], 1)
                    with self.assertRaises(spot_api.SpotImageFetchError):
                        await spot_api.fetch_image_async()
                    release.set()
                    await asyncio.wait_for(asyncio.shield(refresh), 2)
                    self.assertTrue(await spot_api._stop_spot_image_refresh_for_shutdown(.5))
                    self.assertFalse(spot_api.get_spot_diagnostics()['image_preparation_pending'])
                finally:
                    release.set()
                    await asyncio.gather(caller, *([refresh] if refresh else []), return_exceptions=True)
                    await spot_api._stop_spot_image_refresh_for_shutdown(.5)
                    spot_api.stop_spot_image_capture_writer(3)
            self.assertTrue(spot_api.flush_spot_image_capture_queue(3))

    async def test_cancelled_refresh_or_stop_retains_owned_preparation_until_explicit_reap(self):
        with tempfile.TemporaryDirectory() as directory:
            self.configure_image_capture(Path(directory))
            spot_api.config.SPOT_IP = 'spot.local'
            spot_api._spot_temperature_snapshot = {
                'spot_poll_seq': 1, 'spot_poll_status': 'success', 'spot_raw_validity': 'valid_temperature'}
            entered, release, threads, hold = self.hold_image_preflight()
            with hold, patch.object(spot_api, '_request_spot_image', return_value=_jpeg_bytes('cancel-controller')):
                caller = asyncio.create_task(spot_api.fetch_image_async())
                refresh = stopping = None
                try:
                    self.assertTrue(await asyncio.to_thread(entered.wait, 2))
                    self.assertNotIn(threading.get_ident(), threads)
                    refresh = spot_api._img_refresh_task
                    stopping = asyncio.create_task(spot_api._stop_spot_image_refresh_for_shutdown(1))
                    await asyncio.sleep(0)
                    stopping.cancel()
                    with self.assertRaises(asyncio.CancelledError):
                        await stopping
                    refresh.cancel()
                    with self.assertRaises(asyncio.CancelledError):
                        await caller
                    owned = spot_api._img_capture_preparation_task
                    self.assertIsNotNone(owned)
                    self.assertFalse(owned.done())
                    self.assertFalse(await spot_api._stop_spot_image_refresh_for_shutdown(.01))
                    denied = await spot_api._maybe_enqueue_spot_image_capture_async(
                        image_bytes=_jpeg_bytes('other'), captured_at=time.time(), image_url='http://spot.local/image.jpg',
                        source='test', capture_id='another-acquisition')
                    self.assertEqual((denied.status, denied.reason), ('REJECTED_UNAVAILABLE', 'image_preparation_pending'))
                    self.assertEqual(spot_api.get_spot_image_capture_shutdown_status()['preparing_capture_count'], 1)
                    release.set()
                    await asyncio.wait_for(asyncio.shield(owned), 2)
                    self.assertIs(spot_api._img_capture_preparation_task, owned)
                    with self.assertRaisesRegex(RuntimeError, 'image preparation shutdown is incomplete'):
                        await spot_api._start_spot_poll_loop()
                    self.assertTrue(await spot_api._stop_spot_image_refresh_for_shutdown(.5))
                    self.assertIsNone(spot_api._img_capture_preparation_task)
                finally:
                    release.set()
                    await asyncio.gather(caller, *([refresh] if refresh else []), *([stopping] if stopping else []), return_exceptions=True)
                    await spot_api._stop_spot_image_refresh_for_shutdown(.5)
                    spot_api.stop_spot_image_capture_writer(3)
            self.assertTrue(spot_api.flush_spot_image_capture_queue(3))

    async def test_failed_image_preparation_cannot_be_reaped_as_success(self):
        with tempfile.TemporaryDirectory() as directory:
            self.configure_image_capture(Path(directory))
            spot_api.config.SPOT_IP = 'spot.local'
            spot_api._spot_temperature_snapshot = {
                'spot_poll_seq': 1, 'spot_poll_status': 'success', 'spot_raw_validity': 'valid_temperature'}
            with patch.object(spot_api, '_request_spot_image', return_value=_jpeg_bytes('prepare-error')), \
                 patch.object(spot_api, 'encode_image_snapshot_payload', side_effect=RuntimeError('unexpected preparation error')):
                caller = asyncio.create_task(spot_api.fetch_image_async())
                with self.assertRaisesRegex(RuntimeError, 'unexpected preparation error'):
                    await caller
                self.assertFalse(await spot_api._stop_spot_image_refresh_for_shutdown(.01))
                self.assertEqual(spot_api.get_spot_image_capture_shutdown_status()['preparing_capture_count'], 0)
                self.assertEqual(spot_api.get_spot_image_capture_shutdown_status()['pending_payload_bytes'], 0)
                with self.assertRaisesRegex(RuntimeError, 'image preparation shutdown is incomplete'):
                    await spot_api._start_spot_poll_loop()

    async def test_image_preparation_dispatch_failure_releases_binding_but_keeps_error_handle(self):
        with tempfile.TemporaryDirectory() as directory:
            self.configure_image_capture(Path(directory))
            spot_api._spot_temperature_snapshot = {'spot_poll_seq': 1}
            with patch.object(spot_api.asyncio, 'to_thread', side_effect=RuntimeError('executor unavailable')):
                with self.assertRaisesRegex(RuntimeError, 'executor unavailable'):
                    await spot_api._maybe_enqueue_spot_image_capture_async(
                        image_bytes=_jpeg_bytes('dispatch-error'), captured_at=time.time(),
                        image_url='http://spot.local/image.jpg', source='test', capture_id='dispatch-error')
            self.assertIsNotNone(spot_api._img_capture_preparation_task)
            self.assertTrue(spot_api._img_capture_preparation_task.done())
            state = spot_api.get_spot_image_capture_shutdown_status()
            self.assertEqual((state['preparing_capture_count'], state['pending_payload_bytes'], state['unfinished_tasks']), (0, 0, 0))
            self.assertFalse(await spot_api._stop_spot_image_refresh_for_shutdown(.01))

    async def test_image_preparation_task_creation_failure_returns_unsubmitted_binding(self):
        with tempfile.TemporaryDirectory() as directory:
            self.configure_image_capture(Path(directory))
            spot_api._spot_temperature_snapshot = {'spot_poll_seq': 1}
            with patch.object(spot_api.asyncio, 'create_task', side_effect=RuntimeError('task creation failed')):
                with self.assertRaisesRegex(RuntimeError, 'task creation failed'):
                    await spot_api._maybe_enqueue_spot_image_capture_async(
                        image_bytes=_jpeg_bytes('create-error'), captured_at=time.time(),
                        image_url='http://spot.local/image.jpg', source='test', capture_id='create-error')
            self.assertIsNone(spot_api._img_capture_preparation_task)
            state = spot_api.get_spot_image_capture_shutdown_status()
            self.assertEqual((state['preparing_capture_count'], state['pending_payload_bytes'], state['unfinished_tasks']), (0, 0, 0))

    async def test_network_cancellation_cleanup_is_bounded_and_retains_refresh_handle(self):
        spot_api.config.SPOT_IP = 'spot.local'
        entered, release = asyncio.Event(), asyncio.Event()
        async def request(*args, **kwargs):
            entered.set()
            try:
                await asyncio.Event().wait()
            except asyncio.CancelledError:
                await release.wait()
                raise
        with patch.object(spot_api, '_request_spot_image', side_effect=request):
            caller = asyncio.create_task(spot_api.fetch_image_async())
            try:
                await entered.wait()
                refresh = spot_api._img_refresh_task
                stopped = await asyncio.wait_for(spot_api._stop_spot_image_refresh_for_shutdown(.01), .5)
                self.assertFalse(stopped)
                self.assertIs(spot_api._img_refresh_task, refresh)
                self.assertFalse(refresh.done())
                with self.assertRaisesRegex(RuntimeError, 'image refresh shutdown is incomplete'):
                    await spot_api._start_spot_poll_loop()
                release.set()
                with self.assertRaises(asyncio.CancelledError):
                    await caller
                self.assertTrue(await spot_api._stop_spot_image_refresh_for_shutdown(.1))
            finally:
                release.set()
                await asyncio.gather(caller, return_exceptions=True)
                await spot_api._stop_spot_image_refresh_for_shutdown(.1)

    async def test_guarded_startup_skips_unused_client_and_never_switches_after_binding(self) -> None:
        transport = FakeSpotHttpTransport()
        with patch.object(spot_api, "_spot_http_transport", transport), \
                patch.object(spot_api, "_spot_http_transport_enforcement_required", True), \
                patch.object(spot_api, "_get_http_client", side_effect=AssertionError("unused client")):
            client = spot_api._spot_request_client()
            self.assertIsNone(client)
            await spot_api._request_spot_image(client, "http://spot.local/image.jpg")
            await spot_api._request_spot_temperature(client, "http://spot.local/output?p=temperature")
            with patch.object(spot_api, "_spot_http_transport", None), \
                    patch.object(spot_api, "_spot_http_transport_enforcement_required", False):
                with self.assertRaisesRegex(httpx.RequestError, "bound transport"):
                    await spot_api._request_spot_http_response(
                        client, kind=spot_api.SpotRequestKind.CONNECTION_TEST,
                        method="GET", url="http://spot.local/status")
        with patch.object(spot_api, "_spot_http_transport_enforcement_required", False), \
                patch.object(spot_api, "_get_http_client") as direct:
            self.assertIs(spot_api._spot_request_client(), direct.return_value)

    async def test_guarded_transport_routes_background_requests_by_kind(self) -> None:
        transport = FakeSpotHttpTransport()
        spot_api._spot_http_transport = transport
        client = AsyncMock(spec=httpx.AsyncClient)

        image = await spot_api._request_spot_image(
            client,
            "http://spot.local/image.jpg",
        )
        temperature = await spot_api._request_spot_temperature(
            client,
            "http://spot.local/output?p=temperature",
        )
        internal_temperature = await spot_api._request_spot_internal_temperature(
            client,
            "http://spot.local/output?p=internal",
        )
        param, diagnostic = await spot_api._request_spot_diagnostic_output(
            client,
            "alarmstatus",
        )

        self.assertEqual(image, _jpeg_bytes("guarded-image"))
        self.assertEqual(temperature, 451.25)
        self.assertEqual(internal_temperature, 451.25)
        self.assertEqual((param, diagnostic), ("alarmstatus", "7"))
        self.assertEqual(
            [request.kind for request in transport.requests],
            [
                spot_api.SpotRequestKind.IMAGE,
                spot_api.SpotRequestKind.TEMPERATURE,
                spot_api.SpotRequestKind.INTERNAL_TEMPERATURE,
                spot_api.SpotRequestKind.DIAGNOSTIC,
            ],
        )
        image_correlation_id = transport.requests[0].correlation_id
        self.assertIsNotNone(image_correlation_id)
        self.assertRegex(
            str(image_correlation_id),
            r"^transport:[0-9a-f]{32}$",
        )
        client.request.assert_not_awaited()

    async def test_guarded_transport_preserves_connect_and_read_timeout_types(self) -> None:
        client = AsyncMock(spec=httpx.AsyncClient)
        cases = (
            (
                spot_api.SpotTransportConnectTimeout("connect timed out"),
                httpx.ConnectTimeout,
            ),
            (
                spot_api.SpotTransportReadTimeout("response timed out"),
                httpx.ReadTimeout,
            ),
        )

        try:
            for transport_error, expected_httpx_error in cases:
                with self.subTest(expected_httpx_error=expected_httpx_error.__name__):
                    transport = Mock(supported=True, active=True)
                    transport.request = AsyncMock(side_effect=transport_error)
                    spot_api._spot_http_transport = transport

                    with self.assertRaises(expected_httpx_error):
                        await spot_api._request_spot_http_response(
                            client,
                            kind=spot_api.SpotRequestKind.IMAGE,
                            method="GET",
                            url="http://spot.local/image.jpg",
                        )
        finally:
            spot_api._spot_http_transport = None

        client.request.assert_not_awaited()

    async def test_transport_test_reset_closes_and_clears_module_state(self) -> None:
        transport = FakeSpotHttpTransport()
        spot_api._spot_http_transport = transport
        spot_api._spot_http_transport_enforcement_required = True

        await spot_api._reset_spot_http_transport_state_for_tests()

        self.assertIsNone(spot_api._spot_http_transport)
        self.assertFalse(transport.active)
        self.assertFalse(spot_api._spot_http_transport_enforcement_required)
        self.assertFalse(spot_api._spot_http_transport_shutdown_started)

    async def test_transport_shutdown_never_falls_back_to_direct_clients(self) -> None:
        transport = FakeSpotHttpTransport()
        spot_api._spot_http_transport = transport
        spot_api._spot_http_transport_enforcement_required = True
        direct_client = AsyncMock(spec=httpx.AsyncClient)

        self.assertTrue(await spot_api._stop_spot_http_transport())

        with self.assertRaises(httpx.RequestError):
            await spot_api._request_spot_http_response(
                direct_client,
                kind=spot_api.SpotRequestKind.CONNECTION_TEST,
                method="GET",
                url="http://spot.local/status",
            )
        with self.assertRaises(spot_api.SpotTransportClosedError):
            spot_api._request_spot_http_response_sync(
                kind=spot_api.SpotRequestKind.FOCUS_READ,
                method="GET",
                url="http://spot.local/focus",
            )
        with (
            patch.object(spot_api, "urlopen") as focus_urlopen_mock,
            self.assertRaises(spot_api.SpotFocusControlError),
        ):
            spot_api._read_spot_focus_position("http://spot.local/focus")
        focus_urlopen_mock.assert_not_called()
        with (
            patch.object(spot_api, "urlopen") as actuator_urlopen_mock,
            self.assertRaises(spot_api.SpotActuatorControlError),
        ):
            spot_api._read_spot_actuator_position(
                "http://spot.local/actuator"
            )
        actuator_urlopen_mock.assert_not_called()

        direct_client.request.assert_not_awaited()

    async def test_transport_start_and_in_progress_shutdown_fail_closed(self) -> None:
        shutdown_started = asyncio.Event()
        release_shutdown = asyncio.Event()

        class BlockingCloseTransport(FakeSpotHttpTransport):
            def start(self) -> bool:
                self.active = True
                return True

            async def close(self, timeout_sec: float = 7.0) -> bool:
                del timeout_sec
                shutdown_started.set()
                await release_shutdown.wait()
                self.active = False
                return True

        transport = BlockingCloseTransport()
        direct_client = AsyncMock(spec=httpx.AsyncClient)
        spot_api._spot_http_transport = transport
        spot_api._http_client = direct_client

        self.assertTrue(spot_api._start_spot_http_transport())
        self.assertTrue(spot_api._spot_http_transport_enforcement_required)
        stop_task = asyncio.create_task(spot_api._stop_spot_http_transport())
        try:
            await asyncio.wait_for(shutdown_started.wait(), timeout=1.0)
            self.assertTrue(spot_api._spot_http_transport_shutdown_started)

            connection_result = await spot_api.test_spot_http_connection(
                "http://spot.local/status"
            )
            self.assertFalse(connection_result["ok"])
            with (
                patch.object(spot_api, "urlopen") as focus_urlopen_mock,
                self.assertRaises(spot_api.SpotFocusControlError),
            ):
                spot_api._read_spot_focus_position("http://spot.local/focus")
            focus_urlopen_mock.assert_not_called()
            with (
                patch.object(spot_api, "urlopen") as actuator_urlopen_mock,
                self.assertRaises(spot_api.SpotActuatorControlError),
            ):
                spot_api._read_spot_actuator_position(
                    "http://spot.local/actuator"
                )
            actuator_urlopen_mock.assert_not_called()
            direct_client.request.assert_not_awaited()
        finally:
            release_shutdown.set()

        self.assertTrue(await stop_task)
        direct_client.aclose.assert_awaited_once()
        self.assertIsNone(spot_api._spot_http_transport)
        self.assertTrue(spot_api._spot_http_transport_enforcement_required)
        self.assertTrue(spot_api._spot_http_transport_shutdown_started)

    async def test_transport_close_failure_still_closes_legacy_client(self) -> None:
        transport = Mock(supported=True, active=True)
        transport.close = AsyncMock(side_effect=RuntimeError("close failed"))
        client = AsyncMock(spec=httpx.AsyncClient)
        spot_api._spot_http_transport = transport
        spot_api._http_client = client

        try:
            with self.assertRaisesRegex(RuntimeError, "close failed"):
                await spot_api._stop_spot_http_transport()

            transport.close.assert_awaited_once()
            client.aclose.assert_awaited_once()
            self.assertIsNone(spot_api._http_client)
            self.assertIs(spot_api._spot_http_transport, transport)
            self.assertTrue(spot_api._spot_http_transport_shutdown_started)
        finally:
            spot_api._spot_http_transport = None
            spot_api._http_client = None

    async def test_connection_test_reports_guarded_transport_failures(self) -> None:
        missing = await spot_api.test_spot_http_connection(None)
        self.assertEqual(
            missing,
            {"ok": False, "latency_ms": None, "message": "URL missing"},
        )

        cases = (
            (
                spot_api.SpotHttpResponse(
                    status_code=200,
                    headers={},
                    body=b"ok",
                    elapsed_ms=1.0,
                ),
                True,
                "HTTP 200",
            ),
            (
                spot_api.SpotHttpResponse(
                    status_code=503,
                    headers={},
                    body=b"unavailable",
                    elapsed_ms=1.0,
                ),
                False,
                "HTTP 503",
            ),
            (
                spot_api.SpotHttpResponse(
                    status_code=302,
                    headers={},
                    body=b"",
                    elapsed_ms=1.0,
                ),
                False,
                "HTTP 302",
            ),
            (spot_api.SpotTransportConnectTimeout("connect timed out"), False, "connect timed out"),
            (spot_api.SpotTransportError("transport failed"), False, "transport failed"),
        )
        try:
            for guarded_result, expected_ok, expected_message in cases:
                with self.subTest(expected_message=expected_message):
                    transport = Mock(supported=True, active=True)
                    if isinstance(guarded_result, BaseException):
                        transport.request = AsyncMock(side_effect=guarded_result)
                    else:
                        transport.request = AsyncMock(return_value=guarded_result)
                    spot_api._spot_http_transport = transport
                    spot_api._spot_http_transport_enforcement_required = True
                    spot_api._spot_http_transport_shutdown_started = False

                    result = await spot_api.test_spot_http_connection(
                        "http://spot.local/status"
                    )

                    self.assertEqual(result["ok"], expected_ok)
                    self.assertEqual(result["message"], expected_message)
                    request = transport.request.await_args.args[0]
                    self.assertEqual(
                        request.kind,
                        spot_api.SpotRequestKind.CONNECTION_TEST,
                    )
                    self.assertEqual(request.method, "HEAD")
                    self.assertFalse(request.read_response_body)
        finally:
            spot_api._spot_http_transport = None
            spot_api._spot_http_transport_enforcement_required = False
            spot_api._spot_http_transport_shutdown_started = False

    async def test_connection_test_falls_back_to_bodyless_get_for_head_rejection(
        self,
    ) -> None:
        transport = Mock(supported=True, active=True)
        transport.request = AsyncMock(
            side_effect=[
                spot_api.SpotHttpResponse(
                    status_code=405,
                    headers={},
                    body=b"",
                    elapsed_ms=1.0,
                ),
                spot_api.SpotHttpResponse(
                    status_code=200,
                    headers={"content-length": "70000"},
                    body=b"",
                    elapsed_ms=1.0,
                ),
            ]
        )
        spot_api._spot_http_transport = transport
        spot_api._spot_http_transport_enforcement_required = True

        try:
            result = await spot_api.test_spot_http_connection(
                "http://spot.local/image.jpg"
            )

            self.assertTrue(result["ok"])
            self.assertEqual(result["message"], "HTTP 200")
            requests = [
                call.args[0]
                for call in transport.request.await_args_list
            ]
            self.assertEqual(
                [request.method for request in requests],
                ["HEAD", "GET"],
            )
            self.assertTrue(
                all(not request.read_response_body for request in requests)
            )
        finally:
            spot_api._spot_http_transport = None
            spot_api._spot_http_transport_enforcement_required = False
            spot_api._spot_http_transport_shutdown_started = False

    def test_guarded_transport_routes_focus_and_actuator_operations(self) -> None:
        transport = FakeSpotHttpTransport()
        spot_api._spot_http_transport = transport

        focus = spot_api._read_spot_focus_position("http://spot.local/focus")
        spot_api._write_spot_focus_position("http://spot.local/focus", 620)
        actuator = spot_api._read_spot_actuator_position("http://spot.local/actuator")
        spot_api._write_spot_actuator_position("http://spot.local/actuator", 400)

        self.assertEqual(focus, 600)
        self.assertEqual(actuator, 321)
        self.assertEqual(
            [request.kind for request in transport.requests],
            [
                spot_api.SpotRequestKind.FOCUS_READ,
                spot_api.SpotRequestKind.FOCUS_WRITE,
                spot_api.SpotRequestKind.ACTUATOR_READ,
                spot_api.SpotRequestKind.ACTUATOR_WRITE,
            ],
        )

    def test_spot_diagnostics_include_aggregate_source_port_policy(self) -> None:
        transport = FakeSpotHttpTransport()
        spot_api._spot_http_transport = transport
        diagnostics = spot_api.get_spot_diagnostics()

        self.assertEqual(
            diagnostics["source_port_policy_version"],
            "spot-source-port-quarantine-v3",
        )
        self.assertTrue(diagnostics["source_port_enforcement_supported"])
        self.assertTrue(diagnostics["source_port_enforcement_active"])
        self.assertEqual(
            diagnostics["source_port_minimum_required_reuse_interval_seconds"],
            75.0,
        )
        self.assertEqual(
            diagnostics["source_port_quarantine_safety_margin_seconds"],
            2.0,
        )
        self.assertEqual(diagnostics["source_port_quarantine_seconds"], 77.0)
        self.assertEqual(diagnostics["source_port_pool_capacity"], 768)
        self.assertEqual(
            diagnostics["source_port_minimum_required_pool_capacity"],
            462,
        )
        self.assertNotIn("source_port_values", diagnostics)

    def test_source_port_diagnostics_schema_is_stable_without_transport(self) -> None:
        spot_api._spot_http_transport = None

        inactive_diagnostics = spot_api._spot_source_port_diagnostics()
        live_schema = spot_api.SpotHttpTransport().diagnostics()

        expected_keys = {
            "source_port_policy_version",
            "source_port_enforcement_supported",
            "source_port_enforcement_active",
            "source_port_minimum_required_reuse_interval_seconds",
            "source_port_quarantine_safety_margin_seconds",
            "source_port_quarantine_seconds",
            "source_port_pool_capacity",
            "source_port_minimum_required_pool_capacity",
            "source_port_pool_guarded_count",
            "source_port_pool_leased_count",
            "source_port_pool_quarantined_count",
            "source_port_pool_rebind_pending_count",
            "source_port_pool_acquire_wait_count",
            "source_port_pool_exhaustion_count",
            "source_port_rebind_retry_count",
            "source_port_reuse_violation_count",
            "source_port_minimum_reuse_interval_seconds",
            "source_port_transport_started_count",
            "source_port_transport_success_count",
            "source_port_transport_failure_count",
            "source_port_bind_collision_count",
            "source_port_bind_retry_exhaustion_count",
            "source_port_transport_pending_count",
            "source_port_request_event_limit",
            "source_port_request_event_count_total",
            "source_port_request_event_drop_count",
            "source_port_recent_request_events",
            "source_port_request_failure_event_limit",
            "source_port_request_failure_event_count_total",
            "source_port_request_failure_event_drop_count",
            "source_port_recent_request_failure_events",
            "source_port_image_started_count",
            "source_port_image_success_count",
            "source_port_image_failure_count",
            "source_port_temperature_started_count",
            "source_port_temperature_success_count",
            "source_port_temperature_failure_count",
            "source_port_internal_temperature_started_count",
            "source_port_internal_temperature_success_count",
            "source_port_internal_temperature_failure_count",
            "source_port_diagnostic_started_count",
            "source_port_diagnostic_success_count",
            "source_port_diagnostic_failure_count",
            "source_port_connection_test_started_count",
            "source_port_connection_test_success_count",
            "source_port_connection_test_failure_count",
            "source_port_focus_read_started_count",
            "source_port_focus_read_success_count",
            "source_port_focus_read_failure_count",
            "source_port_focus_write_started_count",
            "source_port_focus_write_success_count",
            "source_port_focus_write_failure_count",
            "source_port_actuator_read_started_count",
            "source_port_actuator_read_success_count",
            "source_port_actuator_read_failure_count",
            "source_port_actuator_write_started_count",
            "source_port_actuator_write_success_count",
            "source_port_actuator_write_failure_count",
        }
        self.assertEqual(set(inactive_diagnostics), expected_keys)
        self.assertEqual(set(live_schema), expected_keys)
        self.assertEqual(inactive_diagnostics["source_port_transport_pending_count"], 0)
        for kind in spot_api.SpotRequestKind:
            for outcome in ("started", "success", "failure"):
                self.assertEqual(
                    inactive_diagnostics[
                        f"source_port_{kind.value}_{outcome}_count"
                    ],
                    0,
                )

    async def test_supported_but_inactive_transport_fails_closed(self) -> None:
        transport = FakeSpotHttpTransport()
        transport.active = False
        spot_api._spot_http_transport = transport
        client = AsyncMock(spec=httpx.AsyncClient)

        with self.assertRaises(spot_api.SpotImageFetchError) as raised:
            await spot_api._request_spot_image(
                client,
                "http://spot.local/image.jpg",
            )

        self.assertEqual(raised.exception.code, "upstream-request-error")
        self.assertEqual(
            raised.exception.transport_error_type,
            "SpotTransportClosedError",
        )
        self.assertIsNotNone(raised.exception.request_elapsed_ms)
        self.assertRegex(
            str(raised.exception.transport_correlation_id),
            r"^transport:[0-9a-f]{32}$",
        )
        client.request.assert_not_awaited()

    async def test_image_request_preserves_bind_failure_details(self) -> None:
        os_error = OSError(10048, "private endpoint detail")
        bind_error = SpotPortBindError("source-port bind retry limit exhausted")
        bind_error.__cause__ = os_error
        transport = Mock(supported=True, active=True)
        transport.request = AsyncMock(side_effect=bind_error)
        transport.close = AsyncMock(return_value=True)
        spot_api._spot_http_transport = transport
        client = AsyncMock(spec=httpx.AsyncClient)

        with self.assertRaises(spot_api.SpotImageFetchError) as raised:
            await spot_api._request_spot_image(
                client,
                "http://spot.local/image.jpg",
            )

        error = raised.exception
        request = transport.request.await_args.args[0]
        self.assertEqual(error.code, "upstream-request-error")
        self.assertEqual(error.transport_error_type, "SpotPortBindError")
        self.assertEqual(error.transport_os_error_code, 10048)
        self.assertIsNotNone(error.request_elapsed_ms)
        self.assertEqual(error.transport_correlation_id, request.correlation_id)
        self.assertRegex(
            str(error.transport_correlation_id),
            r"^transport:[0-9a-f]{32}$",
        )
        self.assertNotIn("private endpoint detail", repr(error.__dict__))
        client.request.assert_not_awaited()

    async def test_all_spot_device_http_requests_are_serialized(self) -> None:
        active_requests = 0
        maximum_active_requests = 0
        image_bytes = _jpeg_bytes("serialized-device-image")

        async def handler(request: httpx.Request) -> httpx.Response:
            nonlocal active_requests, maximum_active_requests
            active_requests += 1
            maximum_active_requests = max(maximum_active_requests, active_requests)
            try:
                await asyncio.sleep(0.005)
                if request.url.path == "/image.jpg":
                    return httpx.Response(
                        200,
                        content=image_bytes,
                        headers={"Content-Type": "image/jpeg"},
                        request=request,
                    )
                if request.url.params.get("p") == "temperature":
                    return httpx.Response(200, text="450.0", request=request)
                return httpx.Response(200, text="0", request=request)
            finally:
                active_requests -= 1

        context = spot_api.SpotPollContext(
            service_instance_id="test-spot-service-instance",
            poll_seq=9,
            started_at_epoch=time.time(),
            started_monotonic=time.monotonic(),
        )
        async with httpx.AsyncClient(transport=httpx.MockTransport(handler)) as client:
            image, temperature, _diagnostics = await asyncio.gather(
                spot_api._request_spot_image(client, "http://spot.local/image.jpg"),
                spot_api._request_spot_temperature(client, "http://spot.local/output?p=temperature"),
                spot_api._refresh_spot_diagnostics(client, context),
            )

        self.assertEqual(image, image_bytes)
        self.assertEqual(temperature, 450.0)
        self.assertEqual(maximum_active_requests, 1)
        with spot_api._spot_diagnostics_lock:
            diagnostics = dict(spot_api._spot_diagnostics_snapshot or {})
        self.assertEqual(diagnostics["diagnostics_capture_status"], "async_complete")
        self.assertEqual(diagnostics["diagnostics_source_poll_seq"], 9)

    async def test_cancelled_focus_keeps_device_gate_until_worker_finishes(self) -> None:
        focus_started = threading.Event()
        release_focus = threading.Event()
        image_started = asyncio.Event()
        image_bytes = _jpeg_bytes("post-focus-image")

        def slow_focus(steps: int) -> dict[str, Any]:
            self.assertEqual(steps, 1)
            focus_started.set()
            if not release_focus.wait(timeout=1.0):
                self.fail("Timed out waiting to release focus operation")
            return {"status": "ok"}

        async def handler(request: httpx.Request) -> httpx.Response:
            image_started.set()
            return httpx.Response(
                200,
                content=image_bytes,
                headers={"Content-Type": "image/jpeg"},
                request=request,
            )

        with patch.object(spot_api, "move_focus", side_effect=slow_focus):
            focus_task = asyncio.create_task(spot_api.move_focus_serialized(1))
            self.assertTrue(await asyncio.to_thread(focus_started.wait, 1.0))
            focus_task.cancel()

            async with httpx.AsyncClient(transport=httpx.MockTransport(handler)) as client:
                image_task = asyncio.create_task(
                    spot_api._request_spot_image(client, "http://spot.local/image.jpg")
                )
                await asyncio.sleep(0.01)
                self.assertFalse(image_started.is_set())
                release_focus.set()
                with self.assertRaises(asyncio.CancelledError):
                    await focus_task
                self.assertEqual(await image_task, image_bytes)

    def test_snapshot_and_operator_routes_share_the_official_image_bridge(self) -> None:
        from backend import app as backend_app

        image_bytes = _jpeg_bytes("bridge-image")
        meta = {
            "status": "ok",
            "source": "upstream",
            "captured_at": time.time(),
            "latency_ms": 12.5,
            "age_ms": 4.5,
            "image_path": "/image.jpg",
        }
        internal_temperature_at = time.time()
        with (
            patch.object(
                backend_app.spot_control,
                "fetch_image_async",
                AsyncMock(return_value=(image_bytes, meta)),
            ) as fetch_mock,
            patch.object(
                backend_app.spot_control,
                "get_spot_internal_temperature_diagnostics",
                return_value={
                    "internal_temperature": 41.25,
                    "internal_temperature_at": internal_temperature_at,
                    "internal_temperature_cache_status": "ok",
                },
            ),
            patch.object(backend_app.observability_service, "record_spot_image_result"),
            patch.multiple(backend_app.spot_control.config,
                           SPOT_URL="", SPOT_INTERNAL_TEMPERATURE_URL=""),
            TestClient(backend_app.app) as client,
        ):
            response = client.get(
                "/api/spot/image.jpg",
                headers={"Origin": "file://"},
            )
            live_response = client.get(
                "/api/spot/live_image.jpg",
                headers={"Origin": "file://"},
            )
            config_response = client.get("/api/spot/config")
            removed_live = client.get("/api/spot/live_image")
            removed_proxy = client.get("/api/spot/proxy_image")

        self.assertEqual(response.status_code, 200)
        self.assertEqual(live_response.status_code, 200)
        self.assertEqual(response.content, image_bytes)
        self.assertEqual(live_response.content, image_bytes)
        self.assertEqual(response.headers["content-type"], "image/jpeg")
        self.assertEqual(response.headers["cache-control"], "no-store, no-cache, must-revalidate, max-age=0")
        self.assertEqual(response.headers["x-spot-image-age-ms"], "4.5")
        self.assertEqual(response.headers["x-spot-image-profile"], "snapshot")
        self.assertEqual(
            live_response.headers["x-spot-image-profile"],
            "operator_live",
        )
        self.assertEqual(
            [call.kwargs["profile"] for call in fetch_mock.await_args_list],
            ["snapshot", "operator_live"],
        )
        self.assertEqual(response.headers["x-spot-internal-temperature"], "41.250")
        self.assertEqual(
            response.headers["x-spot-internal-temperature-at"],
            str(int(internal_temperature_at * 1000)),
        )
        self.assertEqual(response.headers["x-spot-internal-temperature-status"], "ok")
        exposed_headers = {
            value.strip().lower()
            for value in response.headers["access-control-expose-headers"].split(",")
        }
        self.assertTrue(
            {
                "x-spot-internal-temperature",
                "x-spot-internal-temperature-at",
                "x-spot-internal-temperature-status",
                "x-spot-image-at",
                "x-spot-image-source",
                "x-spot-image-latency-ms",
                "x-spot-image-age-ms",
                "x-spot-image-profile",
            }.issubset(exposed_headers)
        )
        self.assertEqual(config_response.status_code, 200)
        self.assertEqual(config_response.json()["image_url"], "/api/spot/live_image.jpg")
        self.assertEqual(
            config_response.json()["snapshot_image_url"],
            "/api/spot/image.jpg",
        )
        self.assertGreaterEqual(config_response.json()["image_refresh_interval"], 0.25)
        journal_contract = config_response.json()["image"]["diagnostic_request_journal"]
        self.assertEqual(
            journal_contract["schema_version"],
            SPOT_DIAGNOSTIC_JOURNAL_SCHEMA_VERSION,
        )
        self.assertEqual(
            journal_contract["retention_policy"],
            {
                "recent_event_limit": 512,
                "failure_event_limit": 256,
                "api_recent_event_limit": 64,
                "api_failure_event_limit": 128,
                "log_max_bytes": 2 * 1024 * 1024,
                "log_backup_count": 4,
                "persist_queue_limit": 1024,
                "failure_persist_queue_reserve": 64,
            },
        )
        self.assertNotIn("live_image_url", config_response.json())
        self.assertNotIn("proxy", config_response.json())
        self.assertNotIn("live", config_response.json())
        self.assertEqual(removed_live.status_code, 404)
        self.assertEqual(removed_proxy.status_code, 404)

    def test_snapshot_and_operator_image_routes_are_quiet_access_paths(self) -> None:
        self.assertTrue(backend_app._is_quiet_access_path("/api/spot/image.jpg"))
        self.assertTrue(
            backend_app._is_quiet_access_path("/api/spot/live_image.jpg")
        )
        self.assertFalse(
            backend_app._should_log_access_start("/api/spot/live_image.jpg")
        )

    def test_official_image_bridge_does_not_expose_stale_internal_temperature(self) -> None:
        from backend import app as backend_app

        image_bytes = _jpeg_bytes("bridge-image")
        meta = {
            "status": "ok",
            "source": "upstream",
            "captured_at": time.time(),
            "latency_ms": 12.5,
            "image_path": "/image.jpg",
        }
        with (
            patch.object(backend_app.spot_control, "fetch_image_async", AsyncMock(return_value=(image_bytes, meta))),
            patch.object(
                backend_app.spot_control,
                "get_spot_internal_temperature_diagnostics",
                return_value={
                    "internal_temperature": None,
                    "internal_temperature_at": None,
                    "internal_temperature_cache_status": "stale",
                },
            ),
            patch.object(backend_app.observability_service, "record_spot_image_result"),
            patch.multiple(backend_app.spot_control.config,
                           SPOT_URL="", SPOT_INTERNAL_TEMPERATURE_URL=""),
            TestClient(backend_app.app) as client,
        ):
            response = client.get("/api/spot/image.jpg")

        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.headers["x-spot-internal-temperature-status"], "stale")
        self.assertNotIn("x-spot-internal-temperature", response.headers)
        self.assertNotIn("x-spot-internal-temperature-at", response.headers)

    def test_official_image_bridge_survives_internal_temperature_metadata_failure(self) -> None:
        from backend import app as backend_app

        image_bytes = _jpeg_bytes("bridge-image")
        meta = {
            "status": "ok",
            "source": "upstream",
            "captured_at": time.time(),
            "latency_ms": 12.5,
            "image_path": "/image.jpg",
        }
        with (
            patch.object(backend_app.spot_control, "fetch_image_async", AsyncMock(return_value=(image_bytes, meta))),
            patch.object(
                backend_app.spot_control,
                "get_spot_internal_temperature_diagnostics",
                side_effect=RuntimeError("simulated metadata failure"),
            ),
            patch.object(backend_app.observability_service, "record_spot_image_result"),
            patch.object(backend_app._logger, "warning") as warning,
            patch.multiple(backend_app.spot_control.config,
                           SPOT_URL="", SPOT_INTERNAL_TEMPERATURE_URL=""),
            TestClient(backend_app.app) as client,
        ):
            response = client.get("/api/spot/image.jpg")

        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.content, image_bytes)
        self.assertEqual(response.headers["x-spot-internal-temperature-status"], "error")
        self.assertNotIn("x-spot-internal-temperature", response.headers)
        metadata_warnings = [
            entry for entry in warning.call_args_list
            if entry.args == ("SPOT internal temperature metadata unavailable",)
        ]
        self.assertEqual(len(metadata_warnings), 1)
        self.assertEqual(metadata_warnings[0].kwargs, {"extra": {"error_type": "RuntimeError"}})

    def test_official_image_bridge_reports_missing_configuration(self) -> None:
        from backend import app as backend_app

        with (
            patch.object(
                backend_app.spot_control,
                "fetch_image_async",
                AsyncMock(side_effect=spot_api.SpotImageConfigError("")),
            ),
            patch.object(backend_app.spot_control, "get_spot_diagnostics", return_value={"image_status": "idle"}),
            patch.object(backend_app.observability_service, "record_spot_image_result") as result_mock,
            patch.multiple(backend_app.spot_control.config,
                           SPOT_URL="", SPOT_INTERNAL_TEMPERATURE_URL=""),
            TestClient(backend_app.app) as client,
        ):
            response = client.get("/api/spot/image.jpg")

        self.assertEqual(response.status_code, 404)
        self.assertEqual(response.json()["detail"]["code"], "config-missing")
        self.assertEqual(response.json()["detail"]["diagnostics"], {"image_status": "idle"})
        result_mock.assert_called_once_with(404, path="/api/spot/image.jpg")

    def test_official_image_bridge_marks_payload_rejection(self) -> None:
        from backend import app as backend_app

        error = spot_api.SpotImageFetchError(
            "invalid-image-html",
            "SPOT image upstream returned HTML",
            image_url="http://spot.local/image.jpg",
            upstream_status=200,
        )
        with (
            patch.object(backend_app.spot_control, "fetch_image_async", AsyncMock(side_effect=error)),
            patch.object(backend_app.spot_control, "get_spot_diagnostics", return_value={"image_status": "error"}),
            patch.object(backend_app.observability_service, "record_error") as error_mock,
            patch.object(backend_app.observability_service, "record_spot_image_result") as result_mock,
            patch.multiple(backend_app.spot_control.config,
                           SPOT_URL="", SPOT_INTERNAL_TEMPERATURE_URL=""),
            TestClient(backend_app.app) as client,
        ):
            response = client.get("/api/spot/image.jpg")

        self.assertEqual(response.status_code, 502)
        self.assertEqual(response.headers["x-spot-payload-rejection"], "1")
        self.assertEqual(response.json()["detail"]["code"], "invalid-image-html")
        self.assertEqual(response.json()["detail"]["upstream_status"], 200)
        error_mock.assert_called_once()
        self.assertEqual(error_mock.call_args.kwargs["error_type"], "invalid-image-html")
        self.assertEqual(error_mock.call_args.kwargs["level"], "warning")
        result_mock.assert_called_once_with(502, path="/api/spot/image.jpg")

    def test_official_image_bridge_reports_upstream_failure_without_rejection_header(self) -> None:
        from backend import app as backend_app

        error = spot_api.SpotImageFetchError(
            "upstream-timeout",
            "SPOT image upstream timed out",
            image_url="http://spot.local/image.jpg",
            upstream_status=None,
            transport_error_type="ConnectTimeout",
            transport_os_error_code=10060,
            transport_correlation_id="transport:66666666666666666666666666666666",
            request_elapsed_ms=1004.2,
        )
        with (
            patch.object(backend_app.spot_control, "fetch_image_async", AsyncMock(side_effect=error)),
            patch.object(backend_app.spot_control, "get_spot_diagnostics", return_value={"image_status": "error"}),
            patch.object(backend_app.observability_service, "record_error") as error_mock,
            patch.object(backend_app.observability_service, "record_spot_image_result") as result_mock,
            patch.multiple(backend_app.spot_control.config,
                           SPOT_URL="", SPOT_INTERNAL_TEMPERATURE_URL=""),
            TestClient(backend_app.app) as client,
        ):
            response = client.get("/api/spot/image.jpg")

        self.assertEqual(response.status_code, 502)
        self.assertNotIn("x-spot-payload-rejection", response.headers)
        self.assertEqual(response.json()["detail"]["code"], "upstream-timeout")
        self.assertIsNone(response.json()["detail"]["upstream_status"])
        self.assertEqual(response.json()["detail"]["transport_error_type"], "ConnectTimeout")
        self.assertEqual(response.json()["detail"]["transport_os_error_code"], 10060)
        self.assertEqual(
            response.json()["detail"]["transport_correlation_id"],
            "transport:66666666666666666666666666666666",
        )
        self.assertEqual(response.json()["detail"]["request_elapsed_ms"], 1004.2)
        error_mock.assert_called_once()
        self.assertEqual(error_mock.call_args.kwargs["error_type"], "ConnectTimeout")
        self.assertIn("'code': 'upstream-timeout'", error_mock.call_args.kwargs["detail"])
        self.assertIn("'transport_error_type': 'ConnectTimeout'", error_mock.call_args.kwargs["detail"])
        self.assertIn("'transport_os_error_code': 10060", error_mock.call_args.kwargs["detail"])
        self.assertIn(
            "'transport_correlation_id': 'transport:66666666666666666666666666666666'",
            error_mock.call_args.kwargs["detail"],
        )
        self.assertIn("'request_elapsed_ms': 1004.2", error_mock.call_args.kwargs["detail"])
        self.assertEqual(error_mock.call_args.kwargs["level"], "error")
        result_mock.assert_called_once_with(502, path="/api/spot/image.jpg")

    def test_official_image_bridge_reports_unexpected_failure(self) -> None:
        from backend import app as backend_app

        with (
            patch.object(
                backend_app.spot_control,
                "fetch_image_async",
                AsyncMock(side_effect=RuntimeError("simulated bridge failure")),
            ),
            patch.object(backend_app.spot_control, "get_spot_diagnostics", return_value={"image_status": "error"}),
            patch.object(backend_app.observability_service, "record_error") as error_mock,
            patch.object(backend_app.observability_service, "record_spot_image_result") as result_mock,
            patch.multiple(backend_app.spot_control.config,
                           SPOT_URL="", SPOT_INTERNAL_TEMPERATURE_URL=""),
            TestClient(backend_app.app) as client,
        ):
            response = client.get("/api/spot/image.jpg")

        self.assertEqual(response.status_code, 502)
        self.assertEqual(response.json()["detail"]["code"], "unknown")
        self.assertEqual(response.json()["detail"]["message"], "Unexpected SPOT image bridge error.")
        error_mock.assert_called_once()
        self.assertEqual(error_mock.call_args.kwargs["error_type"], "RuntimeError")
        result_mock.assert_called_once_with(502, path="/api/spot/image.jpg")

    def test_move_focus_uses_ametek_focus_control_endpoint(self) -> None:
        spot_api.config.SPOT_FOCUS_URL = "http://spot.local/control?p=focus"
        spot_api.config.SPOT_FOCUS_STEP = 50
        calls: list[FocusUrlopenTarget] = []

        def fake_urlopen(target: FocusUrlopenTarget, timeout: int) -> UrlopenResponse:
            calls.append(target)
            if len(calls) == 1:
                return UrlopenResponse(b"700", 200)
            return UrlopenResponse(b"750", 200)

        with patch.object(spot_api, "urlopen", side_effect=fake_urlopen):
            result = spot_api.move_focus(1)

        self.assertEqual(
            result,
            {
                "status": "ok",
                "current": 700,
                "new": 750,
                "verified": 750,
                "request_steps": 1,
                "focus_step": 50,
            },
        )
        self.assertEqual(calls[0], "http://spot.local/control?p=focus")
        request = calls[1]
        if not isinstance(request, UrlRequest):
            self.fail("Expected focus write to use urllib.request.Request")
        self.assertEqual(request.full_url, "http://spot.local/control?p=focus")
        self.assertEqual(request.data, b"750")
        self.assertEqual(request.get_method(), "PUT")
        self.assertEqual(calls[2], "http://spot.local/control?p=focus")

    def test_move_actuator_uses_scan_cgi_move_endpoint(self) -> None:
        spot_api.config.SPOT_ACTUATOR_URL = "http://actuator.local/scan.cgi"
        spot_api.config.SPOT_ACTUATOR_STEP = 5
        calls: list[FocusUrlopenTarget] = []

        def fake_urlopen(target: FocusUrlopenTarget, timeout: int) -> UrlopenResponse:
            calls.append(target)
            if len(calls) == 1:
                return UrlopenResponse(b"<html>Pos--> 100</html>", 200)
            if len(calls) == 2:
                return UrlopenResponse(b"OK", 200)
            return UrlopenResponse(b"<html>Pos--> 95</html>", 200)

        with patch("backend.FacilityData.drivers.spot_api.urlopen", fake_urlopen):
            result = spot_api.move_actuator(-1)

        self.assertEqual(
            {
                "status": "ok",
                "current": 100,
                "new": 95,
                "verified": 95,
                "request_steps": -1,
                "actuator_step": 5,
            },
            result,
        )
        self.assertEqual(
            calls,
            [
                "http://actuator.local/scan.cgi?scan=3",
                "http://actuator.local/scan.cgi?scan=3&move=95",
                "http://actuator.local/scan.cgi?scan=3",
            ],
        )

    def test_move_actuator_rejects_unchanged_readback_after_successful_move(self) -> None:
        spot_api.config.SPOT_ACTUATOR_URL = "http://actuator.local/scan.cgi"
        spot_api.config.SPOT_ACTUATOR_STEP = 5
        calls: list[FocusUrlopenTarget] = []

        def fake_urlopen(target: FocusUrlopenTarget, timeout: int) -> UrlopenResponse:
            calls.append(target)
            if len(calls) == 1:
                return UrlopenResponse(b"<html>Pos--> 100</html>", 200)
            if len(calls) == 2:
                return UrlopenResponse(b"OK", 200)
            return UrlopenResponse(b"<html>Pos--> 100</html>", 200)

        with (
            patch("backend.FacilityData.drivers.spot_api.urlopen", fake_urlopen),
            patch.object(spot_api, "_SPOT_ACTUATOR_VERIFY_TIMEOUT_SEC", 0.001),
            patch.object(spot_api, "_SPOT_ACTUATOR_VERIFY_INTERVAL_SEC", 0.001),
        ):
            with self.assertRaises(spot_api.SpotActuatorControlError) as raised:
                spot_api.move_actuator(-1)

        self.assertIn("SPOT actuator write did not reach requested position", str(raised.exception))
        self.assertIn("http://actuator.local/scan.cgi", str(raised.exception))
        self.assertEqual(calls[0], "http://actuator.local/scan.cgi?scan=3")
        self.assertEqual(calls[1], "http://actuator.local/scan.cgi?scan=3&move=95")

    def test_move_focus_accepts_previous_value_write_ack_when_readback_matches(self) -> None:
        spot_api.config.SPOT_FOCUS_URL = "http://spot.local/control?p=focus"
        spot_api.config.SPOT_FOCUS_STEP = 200
        calls: list[FocusUrlopenTarget] = []

        def fake_urlopen(target: FocusUrlopenTarget, timeout: int) -> UrlopenResponse:
            calls.append(target)
            if len(calls) == 1:
                return UrlopenResponse(b"6071", 200)
            if len(calls) == 2:
                return UrlopenResponse(b"6071", 200)
            return UrlopenResponse(b"5871", 200)

        with patch("backend.FacilityData.drivers.spot_api.urlopen", fake_urlopen):
            result = spot_api.move_focus(-1)

        self.assertEqual(
            {
                "status": "ok",
                "current": 6071,
                "new": 5871,
                "verified": 5871,
                "request_steps": -1,
                "focus_step": 200,
            },
            result,
        )
        self.assertEqual(len(calls), 3)

    def test_move_focus_rejects_unchanged_readback_after_successful_put(self) -> None:
        spot_api.config.SPOT_FOCUS_URL = "http://spot.local/control?p=focus"
        spot_api.config.SPOT_FOCUS_STEP = 50
        calls: list[FocusUrlopenTarget] = []

        def fake_urlopen(target: FocusUrlopenTarget, timeout: int) -> UrlopenResponse:
            calls.append(target)
            if len(calls) == 1:
                return UrlopenResponse(b"700", 200)
            if len(calls) == 2:
                return UrlopenResponse(b"750", 200)
            return UrlopenResponse(b"700", 200)

        with patch.object(spot_api, "urlopen", side_effect=fake_urlopen):
            with self.assertRaises(spot_api.SpotFocusControlError) as raised:
                spot_api.move_focus(1)

        self.assertIn("SPOT focus write did not reach requested position", str(raised.exception))
        self.assertEqual(calls[0], "http://spot.local/control?p=focus")
        write_request = calls[1]
        if not isinstance(write_request, UrlRequest):
            self.fail("Expected focus write to use urllib.request.Request")
        self.assertEqual(write_request.data, b"750")
        self.assertEqual(calls[2], "http://spot.local/control?p=focus")

    def test_move_focus_zero_steps_is_noop_without_put(self) -> None:
        spot_api.config.SPOT_FOCUS_URL = "http://spot.local/control?p=focus"
        spot_api.config.SPOT_FOCUS_STEP = 50
        calls: list[FocusUrlopenTarget] = []

        def fake_urlopen(target: FocusUrlopenTarget, timeout: int) -> UrlopenResponse:
            calls.append(target)
            return UrlopenResponse(b"700", 200)

        with patch.object(spot_api, "urlopen", side_effect=fake_urlopen):
            result = spot_api.move_focus(0)

        self.assertEqual(
            result,
            {
                "status": "noop",
                "message": "steps=0",
            },
        )
        self.assertEqual(calls, [])

    def test_move_focus_clamps_ametek_focus_value_to_document_range(self) -> None:
        spot_api.config.SPOT_FOCUS_URL = "http://spot.local/control?p=focus"
        spot_api.config.SPOT_FOCUS_STEP = 50
        calls: list[FocusUrlopenTarget] = []

        def fake_urlopen(target: FocusUrlopenTarget, timeout: int) -> UrlopenResponse:
            calls.append(target)
            if len(calls) == 1:
                return UrlopenResponse(b"9980", 200)
            return UrlopenResponse(b"10000", 200)

        with patch.object(spot_api, "urlopen", side_effect=fake_urlopen):
            result = spot_api.move_focus(1)

        request = calls[1]
        if not isinstance(request, UrlRequest):
            self.fail("Expected focus write to use urllib.request.Request")

        self.assertEqual(result["new"], 10000)
        self.assertEqual(request.data, b"10000")

    def test_move_focus_clamps_lower_ametek_focus_value_to_document_range(self) -> None:
        spot_api.config.SPOT_FOCUS_URL = "http://spot.local/control?p=focus"
        spot_api.config.SPOT_FOCUS_STEP = 50
        calls: list[FocusUrlopenTarget] = []

        def fake_urlopen(target: FocusUrlopenTarget, timeout: int) -> UrlopenResponse:
            calls.append(target)
            if len(calls) == 1:
                return UrlopenResponse(b"320", 200)
            return UrlopenResponse(b"300", 200)

        with patch.object(spot_api, "urlopen", side_effect=fake_urlopen):
            result = spot_api.move_focus(-1)

        request = calls[1]
        if not isinstance(request, UrlRequest):
            self.fail("Expected focus write to use urllib.request.Request")

        self.assertEqual(result["current"], 320)
        self.assertEqual(result["new"], 300)
        self.assertEqual(request.data, b"300")
        self.assertEqual(request.get_method(), "PUT")

    def test_move_focus_does_not_put_when_ametek_focus_is_already_at_limit(self) -> None:
        spot_api.config.SPOT_FOCUS_URL = "http://spot.local/control?p=focus"
        spot_api.config.SPOT_FOCUS_STEP = 50
        calls: list[FocusUrlopenTarget] = []

        def fake_urlopen(target: FocusUrlopenTarget, timeout: int) -> UrlopenResponse:
            calls.append(target)
            return UrlopenResponse(b"300", 200)

        with patch.object(spot_api, "urlopen", side_effect=fake_urlopen):
            result = spot_api.move_focus(-1)

        self.assertEqual(
            result,
            {
                "status": "limit",
                "current": 300,
                "new": 300,
                "request_steps": -1,
                "focus_step": 50,
            },
        )
        self.assertEqual(calls, ["http://spot.local/control?p=focus"])

    def test_move_focus_does_not_put_when_ametek_focus_is_already_at_upper_limit(self) -> None:
        spot_api.config.SPOT_FOCUS_URL = "http://spot.local/control?p=focus"
        spot_api.config.SPOT_FOCUS_STEP = 50
        calls: list[FocusUrlopenTarget] = []

        def fake_urlopen(target: FocusUrlopenTarget, timeout: int) -> UrlopenResponse:
            calls.append(target)
            return UrlopenResponse(b"10000", 200)

        with patch.object(spot_api, "urlopen", side_effect=fake_urlopen):
            result = spot_api.move_focus(1)

        self.assertEqual(
            result,
            {
                "status": "limit",
                "current": 10000,
                "new": 10000,
                "request_steps": 1,
                "focus_step": 50,
            },
        )
        self.assertEqual(calls, ["http://spot.local/control?p=focus"])

    def test_move_focus_rejects_non_numeric_focus_response(self) -> None:
        spot_api.config.SPOT_FOCUS_URL = "http://spot.local/control?p=focus"

        with patch.object(spot_api, "urlopen", return_value=UrlopenResponse(b"not-a-focus-value", 200)):
            with self.assertRaises(spot_api.SpotFocusControlError) as raised:
                spot_api.move_focus(1)

        self.assertIn("SPOT focus response is not an integer", str(raised.exception))

    def test_move_focus_secure_mode_read_status_is_preserved(self) -> None:
        spot_api.config.SPOT_FOCUS_URL = "http://spot.local/control?p=focus"

        with patch.object(spot_api, "urlopen", return_value=UrlopenResponse(b"secure mode", 403)):
            with self.assertRaises(spot_api.SpotFocusControlError) as raised:
                spot_api.move_focus(1)

        self.assertEqual(raised.exception.upstream_status, 403)
        self.assertIn("HTTP 403", str(raised.exception))
        self.assertIn("secure mode", str(raised.exception))

    def test_move_focus_secure_mode_write_status_is_preserved(self) -> None:
        spot_api.config.SPOT_FOCUS_URL = "http://spot.local/control?p=focus"
        spot_api.config.SPOT_FOCUS_STEP = 50
        calls: list[FocusUrlopenTarget] = []

        def fake_urlopen(target: FocusUrlopenTarget, timeout: int) -> UrlopenResponse:
            calls.append(target)
            if len(calls) == 1:
                return UrlopenResponse(b"700", 200)
            return UrlopenResponse(b"secure mode", 403)

        with patch.object(spot_api, "urlopen", side_effect=fake_urlopen):
            with self.assertRaises(spot_api.SpotFocusControlError) as raised:
                spot_api.move_focus(1)

        self.assertEqual(raised.exception.upstream_status, 403)
        self.assertIn("HTTP 403", str(raised.exception))
        self.assertIn("secure mode", str(raised.exception))

    def test_spot_focus_bad_upstream_body_maps_to_bad_gateway(self) -> None:
        from backend import app as backend_app

        focus_error = spot_api.SpotFocusControlError(
            "SPOT focus response is not an integer; url=http://spot.local/control?p=focus; status_code=200; body=bad",
            focus_url="http://spot.local/control?p=focus",
            upstream_status=200,
        )

        with (
            patch.object(
                backend_app.spot_control,
                "move_focus_serialized",
                AsyncMock(side_effect=focus_error),
            ),
        ):
            client = TestClient(backend_app.app, raise_server_exceptions=False)
            try:
                response = client.post("/api/spot/focus?steps=1")
            finally:
                client.close()

        self.assertEqual(response.status_code, 502)
        self.assertIn("HTTP 200", response.json()["detail"])
        self.assertNotIn("spot.local", response.text)
        self.assertNotIn("body=bad", response.text)

    def test_spot_focus_missing_focus_url_maps_to_not_found(self) -> None:
        from backend import app as backend_app

        with (
            patch.object(
                backend_app.spot_control,
                "move_focus_serialized",
                AsyncMock(side_effect=RuntimeError("SPOT_FOCUS_URL is not configured")),
            ),
        ):
            client = TestClient(backend_app.app, raise_server_exceptions=False)
            try:
                response = client.post("/api/spot/focus?steps=1")
            finally:
                client.close()

        self.assertEqual(response.status_code, 404)
        self.assertIn("SPOT_FOCUS_URL is not configured", response.json()["detail"])

    def test_spot_focus_preserves_upstream_auth_status(self) -> None:
        from backend import app as backend_app

        focus_error = spot_api.SpotFocusControlError(
            "SPOT focus write failed: HTTP 403; url=http://spot.local/control?p=focus; value=750; body=locked",
            focus_url="http://spot.local/control?p=focus",
            upstream_status=403,
        )

        with (
            patch.object(
                backend_app.spot_control,
                "move_focus_serialized",
                AsyncMock(side_effect=focus_error),
            ),
        ):
            client = TestClient(backend_app.app, raise_server_exceptions=False)
            try:
                response = client.post("/api/spot/focus?steps=1")
            finally:
                client.close()

        self.assertEqual(response.status_code, 403)
        self.assertIn("HTTP 403", response.json()["detail"])
        self.assertNotIn("spot.local", response.text)
        self.assertNotIn("body=locked", response.text)

    def test_spot_actuator_route_uses_serialized_operation(self) -> None:
        from backend import app as backend_app

        result = {
            "status": "ok",
            "current": 500,
            "new": 550,
            "verified": 550,
            "request_steps": 1,
            "actuator_step": 50,
        }
        actuator_mock = AsyncMock(return_value=result)
        with patch.object(
            backend_app.spot_control,
            "move_actuator_serialized",
            actuator_mock,
        ):
            client = TestClient(backend_app.app, raise_server_exceptions=False)
            try:
                response = client.post("/api/spot/actuator", json={"step": 1})
            finally:
                client.close()

        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.json(), result)
        actuator_mock.assert_awaited_once_with(1)


class SpotDiagnosticRequestJournalTests(unittest.TestCase):
    def test_suppression_cannot_relabel_running_or_exceptional_requests(self) -> None:
        with tempfile.TemporaryDirectory() as temp_dir:
            journal = SpotDiagnosticRequestJournal(Path(temp_dir) / SPOT_DIAGNOSTIC_JOURNAL_FILENAME)
            service_id = str(uuid4())
            try:
                running = journal.queue_request(
                    snapshot_correlation_id=f'{service_id}:diag:1',
                    poll_correlation_id=f'{service_id}:poll:1',
                    diagnostic_field='alarmstatus', api_route='/output')
                journal.mark_running(running)
                journal.mark_completed(running, outcome='storage_pressure')
                self.assertEqual(journal.snapshot()['active_request_count'], 1)
                self.assertEqual(journal.snapshot()['pre_dispatch_suppressed_count'], 0)
                self.assertEqual(journal.snapshot()['invalid_transition_count'], 1)
                journal.mark_timed_out(running, exception=httpx.ReadTimeout('fixture'), timeout_phase='response')
                queued = journal.queue_request(
                    snapshot_correlation_id=f'{service_id}:diag:2',
                    poll_correlation_id=f'{service_id}:poll:2',
                    diagnostic_field='signalpc', api_route='/output')
                journal.mark_completed(queued, outcome='storage_pressure', exception=RuntimeError('fixture'))
                self.assertEqual(journal.snapshot()['active_request_count'], 1)
                self.assertEqual(journal.snapshot()['invalid_transition_count'], 2)
                journal.mark_completed(queued, outcome='storage_pressure')
                snapshot = journal.snapshot()
                self.assertEqual(snapshot['active_request_count'], 0)
                self.assertEqual(snapshot['pre_dispatch_suppressed_count'], 1)
                self.assertEqual(snapshot['failure_count_total'], 1)
            finally:
                journal.close()

    def test_recovery_accepts_legacy_events_but_rejects_legacy_suppression(self) -> None:
        with tempfile.TemporaryDirectory() as temp_dir:
            path = Path(temp_dir) / SPOT_DIAGNOSTIC_JOURNAL_FILENAME
            journal = SpotDiagnosticRequestJournal(path)
            service_id = str(uuid4())
            context = journal.queue_request(
                snapshot_correlation_id=f'{service_id}:diag:1', poll_correlation_id=f'{service_id}:poll:1',
                diagnostic_field='alarmstatus', api_route='/output')
            journal.mark_running(context)
            journal.mark_completed(context, outcome='success')
            self.assertTrue(journal.close())
            records = [json.loads(line) for line in path.read_text(encoding='utf-8').splitlines()]
            for record in records:
                record['schema_version'] = 'spot-diagnostic-request-journal-v1'
            legacy = ''.join(json.dumps(record) + '\n' for record in records)
            path.write_text(legacy, encoding='utf-8')
            journal = SpotDiagnosticRequestJournal(path)
            try:
                self.assertEqual(journal.snapshot()['outcome_counts']['success'], 1)
                queued = journal.queue_request(
                    snapshot_correlation_id=f'{service_id}:diag:2', poll_correlation_id=f'{service_id}:poll:2',
                    diagnostic_field='signalpc', api_route='/output')
                journal.mark_completed(queued, outcome='storage_pressure')
                invalid = dict(journal.snapshot()['recent_events'][-1])
                invalid['schema_version'] = 'spot-diagnostic-request-journal-v1'
                invalid['request_id'] = 'diagnostic:' + uuid4().hex
            finally:
                self.assertTrue(journal.close())
            with path.open('a', encoding='utf-8') as output:
                output.write(json.dumps(invalid) + '\n')
            original = path.read_bytes()
            recovered = SpotDiagnosticRequestJournal(path)
            try:
                restored = recovered.snapshot()
                self.assertEqual(restored['outcome_counts']['success'], 1)
                self.assertEqual(restored['pre_dispatch_suppressed_count'], 1)
                self.assertEqual(restored['failure_count_total'], 0)
                self.assertEqual(restored['active_request_count'], 0)
                self.assertEqual(restored['recovery_invalid_line_count'], 1)
                self.assertEqual(path.read_bytes(), original)
            finally:
                recovered.close()

    def test_storage_suppression_is_a_queued_terminal_and_survives_journal_recovery(self) -> None:
        with tempfile.TemporaryDirectory() as temp_dir:
            log_path = Path(temp_dir) / SPOT_DIAGNOSTIC_JOURNAL_FILENAME
            service_id = str(uuid4())
            journal = SpotDiagnosticRequestJournal(log_path)
            try:
                suppressed = journal.queue_request(
                    snapshot_correlation_id=f"{service_id}:diag:1",
                    poll_correlation_id=f"{service_id}:poll:1",
                    diagnostic_field="signalpc", api_route="/output",
                )
                journal.mark_completed(suppressed, outcome="storage_pressure")
                snapshot = journal.snapshot()
                self.assertEqual(snapshot["recent_events"][-1]["outcome"], "storage_pressure")
                self.assertEqual(snapshot["recent_events"][-1]["state"], "suppressed")
                self.assertEqual(snapshot["active_request_count"], 0)
                self.assertEqual(snapshot["state_counts"]["running"], 0)
                self.assertEqual(snapshot["failure_count_total"], 0)
                self.assertEqual(snapshot["outcome_counts"]["success"], 0)
                self.assertEqual(snapshot.get("pre_dispatch_suppressed_count"), 1)
                failed = journal.queue_request(
                    snapshot_correlation_id=f"{service_id}:diag:2",
                    poll_correlation_id=f"{service_id}:poll:2",
                    diagnostic_field="alarmstatus", api_route="/output",
                )
                journal.mark_running(failed)
                journal.mark_timed_out(failed, exception=httpx.ReadTimeout("actual failure"), timeout_phase="response")
                self.assertTrue(journal.flush())
            finally:
                self.assertTrue(journal.close())
            failure_path = log_path.with_name("spot_diagnostic_request_failures.jsonl")
            failure_rows = [json.loads(row) for row in failure_path.read_text(encoding="utf-8").splitlines()]
            self.assertEqual([row["outcome"] for row in failure_rows], ["timeout"])
            recovered = SpotDiagnosticRequestJournal(log_path)
            try:
                snapshot = recovered.snapshot()
                self.assertEqual(snapshot["outcome_counts"]["storage_pressure"], 1)
                self.assertEqual(snapshot["state_counts"]["suppressed"], 1)
                self.assertEqual(snapshot["failure_count_total"], 1)
                self.assertEqual(snapshot["active_request_count"], 0)
                self.assertEqual(snapshot["recovery_invalid_line_count"], 0)
                self.assertEqual(snapshot["pre_dispatch_suppressed_count"], 1)
                self.assertEqual(snapshot["schema_version"], "spot-diagnostic-request-journal-v2")
            finally:
                self.assertTrue(recovered.close())

    def test_concurrent_lifecycles_are_serialized_without_state_loss(self) -> None:
        with tempfile.TemporaryDirectory() as temp_dir:
            journal = SpotDiagnosticRequestJournal(
                Path(temp_dir) / SPOT_DIAGNOSTIC_JOURNAL_FILENAME,
                recent_event_limit=128,
                failure_event_limit=64,
                api_recent_event_limit=128,
                api_failure_event_limit=64,
            )

            def exercise(index: int) -> None:
                context = journal.queue_request(
                    snapshot_correlation_id=f"snapshot:{index}",
                    poll_correlation_id=f"poll:{index}",
                    diagnostic_field="signalpc",
                    api_route="/output",
                )
                journal.mark_running(context)
                if index % 4 == 0:
                    journal.mark_timed_out(
                        context,
                        exception=TimeoutError("private timeout detail"),
                        timeout_phase="response",
                    )
                elif index % 4 == 1:
                    journal.mark_cancelled(context, exception=asyncio.CancelledError())
                else:
                    journal.mark_completed(context, outcome="success")

            with ThreadPoolExecutor(max_workers=8) as executor:
                list(executor.map(exercise, range(32)))
            self.assertTrue(journal.flush())

            snapshot = journal.snapshot()
            events = snapshot["recent_events"]
            sequences = [event["event_sequence"] for event in events]
            self.assertEqual(sorted(sequences), list(range(1, 97)))
            self.assertEqual(len(set(sequences)), 96)
            self.assertEqual(snapshot["event_count_total"], 96)
            self.assertEqual(snapshot["active_request_count"], 0)
            self.assertEqual(snapshot["invalid_transition_count"], 0)
            self.assertEqual(snapshot["state_counts"]["queued"], 32)
            self.assertEqual(snapshot["state_counts"]["running"], 32)
            self.assertEqual(snapshot["state_counts"]["completed"], 16)
            self.assertEqual(snapshot["state_counts"]["timed_out"], 8)
            self.assertEqual(snapshot["state_counts"]["cancelled"], 8)
            self.assertEqual(snapshot["failure_count_total"], 16)
            self.assertTrue(journal.close())

    def test_rotation_and_in_memory_retention_are_bounded_and_privacy_safe(self) -> None:
        with tempfile.TemporaryDirectory() as temp_dir:
            log_path = Path(temp_dir) / SPOT_DIAGNOSTIC_JOURNAL_FILENAME
            journal = SpotDiagnosticRequestJournal(
                log_path,
                recent_event_limit=12,
                failure_event_limit=5,
                api_recent_event_limit=12,
                api_failure_event_limit=5,
                max_log_bytes=1024,
                backup_count=2,
            )
            for index in range(40):
                context = journal.queue_request(
                    snapshot_correlation_id=f"confidential-snapshot-marker/{index}",
                    poll_correlation_id=f"poll:{index}",
                    diagnostic_field="signalpc",
                    api_route=(
                        "http://192.0.2.44/output"
                        "?token=ultra-secret&payload=device-serial"
                    ),
                )
                journal.mark_running(context)
                if index % 2:
                    journal.mark_completed(
                        context,
                        outcome="parse_error",
                        exception=ValueError("ultra-secret device-serial"),
                    )
                else:
                    journal.mark_completed(context, outcome="success")
            self.assertTrue(journal.flush())

            snapshot = journal.snapshot()
            self.assertEqual(snapshot["event_count_total"], 120)
            self.assertEqual(snapshot["event_count_retained"], 12)
            self.assertEqual(snapshot["event_drop_count"], 108)
            self.assertEqual(snapshot["failure_count_total"], 20)
            self.assertEqual(snapshot["failure_count_retained"], 5)
            self.assertEqual(snapshot["failure_drop_count"], 15)
            self.assertGreater(snapshot["rotation_count"], 0)
            self.assertEqual(snapshot["log_file"], SPOT_DIAGNOSTIC_JOURNAL_FILENAME)

            log_files = sorted(Path(temp_dir).glob(f"{SPOT_DIAGNOSTIC_JOURNAL_FILENAME}*"))
            self.assertGreater(len(log_files), 1)
            self.assertLessEqual(len(log_files), 3)
            forbidden_keys = {
                "body",
                "credentials",
                "device_id",
                "exception_message",
                "headers",
                "host",
                "payload",
                "url",
            }
            for log_file in log_files:
                for line in log_file.read_text(encoding="utf-8").splitlines():
                    event = json.loads(line)
                    self.assertTrue(forbidden_keys.isdisjoint(event))
                    self.assertEqual(event["api_route"], "/output")
                    serialized = json.dumps(event, sort_keys=True)
                    for secret in (
                        "192.0.2.44",
                        "confidential-snapshot-marker",
                        "ultra-secret",
                        "device-serial",
                        "token",
                    ):
                        self.assertNotIn(secret, serialized)
            self.assertTrue(journal.close())

    def test_restart_recovers_failures_and_repairs_partial_jsonl_tail(self) -> None:
        with tempfile.TemporaryDirectory() as temp_dir:
            log_path = Path(temp_dir) / SPOT_DIAGNOSTIC_JOURNAL_FILENAME
            service_id = str(uuid4())
            first = SpotDiagnosticRequestJournal(log_path)
            failed_context = first.queue_request(
                snapshot_correlation_id=f"{service_id}:diag:1",
                poll_correlation_id=f"{service_id}:poll:1",
                diagnostic_field="signalpc",
                api_route="/output",
            )
            first.mark_running(failed_context)
            first.mark_timed_out(
                failed_context,
                exception=httpx.ReadTimeout("private timeout"),
                timeout_phase="response",
            )
            self.assertTrue(first.flush())
            first_instance_id = first.snapshot()["journal_instance_id"]
            self.assertTrue(first.close())
            with log_path.open("ab") as handle:
                handle.write(b'{"event_sequence":999,"private":"partial')

            recovered = SpotDiagnosticRequestJournal(log_path)
            recovered_snapshot = recovered.snapshot()
            self.assertNotEqual(
                recovered_snapshot["journal_instance_id"],
                first_instance_id,
            )
            self.assertEqual(recovered_snapshot["recovered_event_count"], 3)
            self.assertEqual(recovered_snapshot["recovered_failure_count"], 1)
            self.assertGreater(recovered_snapshot["recovery_truncated_byte_count"], 0)
            self.assertEqual(recovered_snapshot["recovery_invalid_line_count"], 0)
            failure = recovered_snapshot["failure_events"][0]
            self.assertEqual(failure["diagnostic_field"], "signalpc")
            self.assertEqual(failure["state"], "timed_out")
            self.assertEqual(failure["timeout_phase"], "response")

            success_context = recovered.queue_request(
                snapshot_correlation_id=f"{service_id}:diag:2",
                poll_correlation_id=f"{service_id}:poll:2",
                diagnostic_field="signalpc",
                api_route="/output",
            )
            recovered.mark_running(success_context)
            recovered.mark_completed(success_context, outcome="success")
            self.assertTrue(recovered.flush())

            final_snapshot = recovered.snapshot()
            self.assertEqual(final_snapshot["failure_count_retained"], 1)
            self.assertEqual(final_snapshot["event_count_total"], 6)
            lines = log_path.read_text(encoding="utf-8").splitlines()
            parsed = [json.loads(line) for line in lines]
            self.assertEqual(
                [event["event_sequence"] for event in parsed],
                list(range(1, 7)),
            )
            self.assertTrue(recovered.close())

    def test_restart_marks_missing_terminals_and_retains_them_after_rotation(
        self,
    ) -> None:
        with tempfile.TemporaryDirectory() as temp_dir:
            log_path = Path(temp_dir) / SPOT_DIAGNOSTIC_JOURNAL_FILENAME
            service_id = str(uuid4())
            first = SpotDiagnosticRequestJournal(
                log_path,
                max_log_bytes=2048,
                backup_count=4,
            )
            queued_context = first.queue_request(
                snapshot_correlation_id=f"{service_id}:diag:1",
                poll_correlation_id=f"{service_id}:poll:1",
                diagnostic_field="signalpc",
                api_route="/output",
            )
            running_context = first.queue_request(
                snapshot_correlation_id=f"{service_id}:diag:2",
                poll_correlation_id=f"{service_id}:poll:2",
                diagnostic_field="d1temperature",
                api_route="/output",
            )
            first.mark_running(running_context)
            self.assertTrue(first.flush())
            self.assertTrue(first.close())

            recovered = SpotDiagnosticRequestJournal(
                log_path,
                max_log_bytes=2048,
                backup_count=4,
                recent_event_limit=32,
                api_recent_event_limit=16,
            )
            recovered_snapshot = recovered.snapshot()
            self.assertEqual(
                recovered_snapshot["recovered_incomplete_request_count"],
                2,
            )
            self.assertEqual(
                recovered_snapshot["recovered_incomplete_synthesized_count"],
                2,
            )
            terminal_missing = recovered_snapshot["failure_events"]
            self.assertEqual(
                {event["request_id"] for event in terminal_missing},
                {queued_context.request_id, running_context.request_id},
            )
            self.assertEqual(
                {event["recovered_from_state"] for event in terminal_missing},
                {"queued", "running"},
            )
            self.assertTrue(
                all(
                    event["state"] == "terminal_missing"
                    for event in terminal_missing
                )
            )
            self.assertTrue(
                all(
                    event["outcome"] == "terminal_missing_after_restart"
                    for event in terminal_missing
                )
            )

            for index in range(6):
                context = recovered.queue_request(
                    snapshot_correlation_id=f"{service_id}:diag:{index + 3}",
                    poll_correlation_id=f"{service_id}:poll:{index + 3}",
                    diagnostic_field="signalpc",
                    api_route="/output",
                )
                recovered.mark_running(context)
                recovered.mark_completed(context, outcome="success")
            self.assertTrue(recovered.close())
            self.assertTrue(Path(f"{log_path}.1").exists())

            restarted = SpotDiagnosticRequestJournal(
                log_path,
                max_log_bytes=2048,
                backup_count=4,
                recent_event_limit=16,
                api_recent_event_limit=8,
            )
            restarted_snapshot = restarted.snapshot()
            self.assertEqual(
                restarted_snapshot["recovered_incomplete_request_count"],
                0,
            )
            retained_missing_terminals = [
                event
                for event in restarted_snapshot["failure_events"]
                if event["state"] == "terminal_missing"
            ]
            self.assertEqual(len(retained_missing_terminals), 2)
            self.assertEqual(
                {event["request_id"] for event in retained_missing_terminals},
                {queued_context.request_id, running_context.request_id},
            )
            self.assertTrue(restarted.close())

    def test_journal_write_failure_is_fail_open_and_observable(self) -> None:
        with tempfile.TemporaryDirectory() as temp_dir:
            blocking_parent = Path(temp_dir) / "not-a-directory"
            blocking_parent.write_text("block mkdir", encoding="utf-8")
            journal = SpotDiagnosticRequestJournal(
                blocking_parent / SPOT_DIAGNOSTIC_JOURNAL_FILENAME,
            )

            context = journal.queue_request(
                snapshot_correlation_id="snapshot:1",
                poll_correlation_id="poll:1",
                diagnostic_field="signalpc",
                api_route="/output",
            )
            journal.mark_running(context)
            journal.mark_completed(context, outcome="success")
            self.assertTrue(journal.flush())

            snapshot = journal.snapshot()
            self.assertEqual(snapshot["event_count_total"], 3)
            self.assertEqual(snapshot["write_failure_count"], 3)
            self.assertEqual(snapshot["last_write_error_class"], "FileExistsError")
            self.assertEqual(snapshot["active_request_count"], 0)
            self.assertEqual(snapshot["outcome_counts"]["success"], 1)
            self.assertTrue(journal.close())

    def test_recovery_rejects_unknown_or_private_fields(self) -> None:
        with tempfile.TemporaryDirectory() as temp_dir:
            log_path = Path(temp_dir) / SPOT_DIAGNOSTIC_JOURNAL_FILENAME
            service_id = str(uuid4())
            journal = SpotDiagnosticRequestJournal(log_path)
            context = journal.queue_request(
                snapshot_correlation_id=f"{service_id}:diag:1",
                poll_correlation_id=f"{service_id}:poll:1",
                diagnostic_field="signalpc",
                api_route="/output",
            )
            journal.mark_running(context)
            journal.mark_timed_out(
                context,
                exception=httpx.ReadTimeout("private timeout"),
                timeout_phase="response",
            )
            self.assertTrue(journal.close())
            valid_event = json.loads(log_path.read_text(encoding="utf-8").splitlines()[-1])
            tampered_event = {
                **valid_event,
                "event_sequence": valid_event["event_sequence"] + 1,
                "payload": "credential=device-secret",
            }
            missing_event = {
                key: value
                for key, value in valid_event.items()
                if key != "transport_correlation_id"
            }
            missing_event["event_sequence"] = tampered_event["event_sequence"] + 1
            with log_path.open("a", encoding="utf-8") as handle:
                handle.write(json.dumps(tampered_event) + "\n")
                handle.write(json.dumps(missing_event) + "\n")

            recovered = SpotDiagnosticRequestJournal(log_path)
            snapshot = recovered.snapshot()
            serialized = json.dumps(snapshot, sort_keys=True)
            self.assertEqual(snapshot["recovered_event_count"], 3)
            self.assertEqual(snapshot["recovery_invalid_line_count"], 2)
            self.assertNotIn("payload", serialized)
            self.assertNotIn("device-secret", serialized)
            self.assertTrue(recovered.close())

    def test_recovery_rejects_non_string_membership_fields_without_startup_failure(
        self,
    ) -> None:
        with tempfile.TemporaryDirectory() as temp_dir:
            log_path = Path(temp_dir) / SPOT_DIAGNOSTIC_JOURNAL_FILENAME
            service_id = str(uuid4())
            journal = SpotDiagnosticRequestJournal(log_path)
            context = journal.queue_request(
                snapshot_correlation_id=f"{service_id}:diag:1",
                poll_correlation_id=f"{service_id}:poll:1",
                diagnostic_field="signalpc",
                api_route="/output",
            )
            journal.mark_running(context)
            journal.mark_timed_out(
                context,
                exception=httpx.ReadTimeout("private timeout"),
                timeout_phase="response",
            )
            self.assertTrue(journal.close())
            valid_event = json.loads(
                log_path.read_text(encoding="utf-8").splitlines()[-1]
            )
            malformed_events = []
            for index, (key, malformed_value) in enumerate(
                (
                    ("diagnostic_field", []),
                    ("api_route", {}),
                    ("outcome", []),
                    ("timeout_phase", {}),
                    ("schema_version", []),
                    ("schema_version", {}),
                ),
                start=1,
            ):
                malformed_events.append(
                    {
                        **valid_event,
                        "event_sequence": valid_event["event_sequence"] + index,
                        key: malformed_value,
                    }
                )
            with log_path.open("a", encoding="utf-8") as handle:
                for event in malformed_events:
                    handle.write(json.dumps(event) + "\n")

            recovered = SpotDiagnosticRequestJournal(log_path)
            snapshot = recovered.snapshot()
            self.assertEqual(snapshot["recovered_event_count"], 3)
            self.assertEqual(snapshot["recovery_invalid_line_count"], 6)
            self.assertEqual(snapshot["failure_count_retained"], 1)
            self.assertTrue(recovered.close())

    def test_recovery_rejects_oversized_integer_and_deep_json_without_startup_failure(
        self,
    ) -> None:
        with tempfile.TemporaryDirectory() as temp_dir:
            log_path = Path(temp_dir) / SPOT_DIAGNOSTIC_JOURNAL_FILENAME
            oversized_integer = '{"event_sequence":' + ("9" * 5000) + "}\n"
            deeply_nested = ("[" * 1200) + "0" + ("]" * 1200) + "\n"
            log_path.write_text(
                oversized_integer + deeply_nested,
                encoding="utf-8",
            )

            recovered = SpotDiagnosticRequestJournal(log_path)
            snapshot = recovered.snapshot()
            self.assertEqual(snapshot["recovered_event_count"], 0)
            self.assertEqual(snapshot["recovery_invalid_line_count"], 2)
            self.assertTrue(recovered.close())

    def test_tail_repair_truncates_resource_error_json_without_startup_failure(
        self,
    ) -> None:
        with tempfile.TemporaryDirectory() as temp_dir:
            log_path = Path(temp_dir) / SPOT_DIAGNOSTIC_JOURNAL_FILENAME
            fragment = ('{"event_sequence":' + ("9" * 5000) + "}").encode(
                "utf-8"
            )
            log_path.write_bytes(fragment)

            recovered = SpotDiagnosticRequestJournal(log_path)
            snapshot = recovered.snapshot()
            self.assertEqual(snapshot["recovered_event_count"], 0)
            self.assertEqual(
                snapshot["recovery_truncated_byte_count"],
                len(fragment),
            )
            self.assertEqual(log_path.read_bytes(), b"")
            self.assertTrue(recovered.close())

    def test_recovery_preserves_valid_terminal_event_without_final_newline(self) -> None:
        with tempfile.TemporaryDirectory() as temp_dir:
            log_path = Path(temp_dir) / SPOT_DIAGNOSTIC_JOURNAL_FILENAME
            service_id = str(uuid4())
            journal = SpotDiagnosticRequestJournal(log_path)
            context = journal.queue_request(
                snapshot_correlation_id=f"{service_id}:diag:1",
                poll_correlation_id=f"{service_id}:poll:1",
                diagnostic_field="signalpc",
                api_route="/output",
            )
            journal.mark_running(context)
            journal.mark_timed_out(
                context,
                exception=httpx.ReadTimeout("private timeout"),
                timeout_phase="response",
            )
            self.assertTrue(journal.close())
            payload = log_path.read_bytes()
            self.assertTrue(payload.endswith(b"\n"))
            log_path.write_bytes(payload[:-1])

            recovered = SpotDiagnosticRequestJournal(log_path)
            snapshot = recovered.snapshot()
            self.assertEqual(snapshot["recovered_event_count"], 3)
            self.assertEqual(snapshot["recovery_repaired_newline_count"], 1)
            self.assertEqual(snapshot["recovery_truncated_byte_count"], 0)
            self.assertEqual(snapshot["failure_events"][0]["state"], "timed_out")
            self.assertTrue(log_path.read_bytes().endswith(b"\n"))
            self.assertTrue(recovered.close())

    def test_recovery_accumulates_repairs_across_lifecycle_and_failure_logs(
        self,
    ) -> None:
        with tempfile.TemporaryDirectory() as temp_dir:
            log_path = Path(temp_dir) / SPOT_DIAGNOSTIC_JOURNAL_FILENAME
            failure_path = Path(temp_dir) / SPOT_DIAGNOSTIC_FAILURE_JOURNAL_FILENAME
            service_id = str(uuid4())
            journal = SpotDiagnosticRequestJournal(log_path)
            context = journal.queue_request(
                snapshot_correlation_id=f"{service_id}:diag:1",
                poll_correlation_id=f"{service_id}:poll:1",
                diagnostic_field="signalpc",
                api_route="/output",
            )
            journal.mark_timed_out(
                context,
                exception=httpx.ReadTimeout("private timeout"),
                timeout_phase="response",
            )
            self.assertTrue(journal.close())
            for path in (log_path, failure_path):
                payload = path.read_bytes()
                self.assertTrue(payload.endswith(b"\n"))
                path.write_bytes(payload[:-1])

            recovered = SpotDiagnosticRequestJournal(log_path)
            snapshot = recovered.snapshot()
            self.assertEqual(snapshot["recovery_repaired_newline_count"], 2)
            self.assertEqual(snapshot["recovery_truncated_byte_count"], 0)
            self.assertEqual(snapshot["failure_count_retained"], 1)
            self.assertTrue(recovered.close())

    def test_restart_recovers_failure_from_rotated_backup_with_bounded_scan(self) -> None:
        with tempfile.TemporaryDirectory() as temp_dir:
            log_path = Path(temp_dir) / SPOT_DIAGNOSTIC_JOURNAL_FILENAME
            service_id = str(uuid4())
            journal = SpotDiagnosticRequestJournal(
                log_path,
                max_log_bytes=2048,
                backup_count=2,
            )
            for index in range(12):
                context = journal.queue_request(
                    snapshot_correlation_id=f"{service_id}:diag:{index + 1}",
                    poll_correlation_id=f"{service_id}:poll:{index + 1}",
                    diagnostic_field="signalpc",
                    api_route="/output",
                )
                journal.mark_running(context)
                if index == 10:
                    journal.mark_timed_out(
                        context,
                        exception=httpx.ReadTimeout("private timeout"),
                        timeout_phase="response",
                    )
                else:
                    journal.mark_completed(context, outcome="success")
            self.assertTrue(journal.close())
            self.assertTrue(Path(f"{log_path}.1").exists())

            recovered = SpotDiagnosticRequestJournal(
                log_path,
                max_log_bytes=2048,
                backup_count=2,
            )
            snapshot = recovered.snapshot()
            self.assertGreater(snapshot["recovered_event_count"], 0)
            self.assertEqual(snapshot["failure_count_retained"], 1)
            self.assertEqual(snapshot["failure_events"][0]["state"], "timed_out")
            next_context = recovered.queue_request(
                snapshot_correlation_id=f"{service_id}:diag:13",
                poll_correlation_id=f"{service_id}:poll:13",
                diagnostic_field="signalpc",
                api_route="/output",
            )
            recovered.mark_completed(next_context, outcome="success")
            self.assertTrue(recovered.close())


if __name__ == "__main__":
    unittest.main()
