import asyncio
import gc
import http.client
import http.server
import socket
import subprocess
import sys
import threading
import textwrap
import time
import unittest
from collections.abc import Mapping
from pathlib import Path
from typing import Any
from unittest.mock import patch

from backend.FacilityData.drivers import spot_http_transport as transport_module
from backend.FacilityData.drivers.spot_http_transport import (
    SpotHttpRequest,
    SpotHttpTransport,
    SpotPortBindError,
    SpotRequestKind,
    SpotTransportConnectTimeout,
    SpotTransportClosedError,
    SpotTransportProtocolError,
    SpotTransportReadTimeout,
    SpotTransportRequestError,
)
from backend.FacilityData.drivers.spot_port_quarantine import (
    POOL_CAPACITY,
    SourcePortLeasePool,
    SpotPortPoolError,
    SpotPortPoolInitError,
    SystemGuardSocketFactory,
)


class _GuardSocketFactory:
    supported = True

    def occupied_ports(self) -> set[int]:
        return SystemGuardSocketFactory().occupied_ports()

    def __init__(self) -> None:
        self.created_ports: list[int] = []

    def create_guard(self, local_host: str, port: int = 0) -> tuple[socket.socket, int]:
        guard = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
        guard.bind((local_host, port))
        actual_port = int(guard.getsockname()[1])
        if not port:
            self.created_ports.append(actual_port)
        return guard, actual_port


class _UnsupportedSocketFactory:
    supported = False

    def occupied_ports(self) -> set[int]:
        raise AssertionError("unsupported factory must not query ports")

    def create_guard(self, _local_host: str, port: int = 0) -> tuple[socket.socket, int]:
        del port
        raise AssertionError("unsupported factory must not create guards")


class _RecordingGuard:
    def __init__(
        self,
        guard: socket.socket,
        port: int,
        closed_ports: list[int],
    ) -> None:
        self._guard = guard
        self._port = port
        self._closed_ports = closed_ports
        self._closed = False

    def close(self) -> None:
        if self._closed:
            return
        self._closed = True
        self._guard.close()
        self._closed_ports.append(self._port)


class _RecordingSystemGuardSocketFactory:
    def __init__(self) -> None:
        self._delegate = SystemGuardSocketFactory()
        self.created_ports: list[int] = []
        self.closed_ports: list[int] = []

    @property
    def supported(self) -> bool:
        return self._delegate.supported

    def occupied_ports(self) -> set[int]:
        return self._delegate.occupied_ports()

    def create_guard(
        self,
        local_host: str,
        port: int = 0,
    ) -> tuple[_RecordingGuard, int]:
        guard, actual_port = self._delegate.create_guard(local_host, port)
        if not port:
            self.created_ports.append(actual_port)
        return (
            _RecordingGuard(guard, actual_port, self.closed_ports),
            actual_port,
        )


class _LoopbackHandler(http.server.BaseHTTPRequestHandler):
    protocol_version = "HTTP/1.1"
    peer_ports: list[int] = []

    def do_GET(self) -> None:
        type(self).peer_ports.append(int(self.client_address[1]))
        body = b"\xff\xd8guarded-image\xff\xd9"
        if self.path == "/chunked":
            self.send_response(200)
            self.send_header("Content-Type", "image/jpeg")
            self.send_header("Transfer-Encoding", "chunked")
            self.end_headers()
            self.wfile.write(f"{len(body):X}\r\n".encode("ascii"))
            self.wfile.write(body + b"\r\n0\r\n\r\n")
            return
        self.protocol_version = "HTTP/1.0"
        self.send_response(200)
        self.send_header("Content-Type", "image/jpeg")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def log_message(self, _format: str, *args: Any) -> None:
        del args


class _ContractHandler(http.server.BaseHTTPRequestHandler):
    protocol_version = "HTTP/1.1"
    requests: list[tuple[str, str, bytes, str | None]] = []

    def do_GET(self) -> None:
        responses = {
            "/temperature": b"451.25",
            "/diagnostic": b"7",
            "/actuator?scan=3&move=321": b"Pos--> 321",
        }
        body = responses[self.path]
        type(self).requests.append(
            ("GET", self.path, b"", self.headers.get("Content-Type"))
        )
        self.send_response(200)
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def do_PUT(self) -> None:
        body = self.rfile.read(int(self.headers.get("Content-Length", "0")))
        type(self).requests.append(
            ("PUT", self.path, body, self.headers.get("Content-Type"))
        )
        response = b"OK"
        self.send_response(200)
        self.send_header("Content-Length", str(len(response)))
        self.end_headers()
        self.wfile.write(response)

    def log_message(self, _format: str, *args: Any) -> None:
        del args


class _BlockingBodyHandler(http.server.BaseHTTPRequestHandler):
    protocol_version = "HTTP/1.1"
    response_started = threading.Event()
    release_body = threading.Event()

    def do_GET(self) -> None:
        body = b"guarded-image"
        self.send_response(200)
        self.send_header("Content-Type", "image/jpeg")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.flush()
        type(self).response_started.set()
        type(self).release_body.wait(timeout=5.0)
        self.close_connection = True
        try:
            self.wfile.write(body)
            self.wfile.flush()
        except (OSError, ValueError):
            pass

    def log_message(self, _format: str, *args: Any) -> None:
        del args


class _SlowHttp10BodyHandler(http.server.BaseHTTPRequestHandler):
    protocol_version = "HTTP/1.0"
    response_started = threading.Event()

    def do_GET(self) -> None:
        self.send_response(200)
        self.send_header("Content-Type", "application/octet-stream")
        self.send_header("Connection", "close")
        self.end_headers()
        self.wfile.flush()
        type(self).response_started.set()
        try:
            for _index in range(500):
                self.wfile.write(b"x")
                self.wfile.flush()
                time.sleep(0.02)
        except (BrokenPipeError, ConnectionResetError, OSError, ValueError):
            pass

    def log_message(self, _format: str, *args: Any) -> None:
        del args


class _FakeSocket:
    def __init__(self) -> None:
        self.timeout: float | None = None

    def settimeout(self, timeout: float) -> None:
        self.timeout = timeout


class _FakeResponse:
    def __init__(
        self,
        *,
        status: int = 200,
        body: bytes = b"ok",
        headers: list[tuple[str, str]] | None = None,
    ) -> None:
        self.status = status
        self._body = body
        self._offset = 0
        self._headers = (
            headers
            if headers is not None
            else [("Content-Length", str(len(body)))]
        )

    def read(self, amount: int | None = None) -> bytes:
        if amount is None:
            amount = len(self._body) - self._offset
        start = self._offset
        self._offset = min(len(self._body), self._offset + max(0, amount))
        return self._body[start : self._offset]

    def getheaders(self) -> list[tuple[str, str]]:
        return list(self._headers)


class _PrivateLayoutTrapResponse(_FakeResponse):
    @property
    def fp(self) -> object:
        raise AssertionError("transport accessed HTTPResponse private layout")


class _FakeConnection:
    def __init__(
        self,
        *,
        response: _FakeResponse | None = None,
        connect_error: BaseException | None = None,
        response_error: BaseException | None = None,
        release_response: threading.Event | None = None,
        release_response_on_close: bool = False,
        response_started: threading.Event | None = None,
    ) -> None:
        self.sock = _FakeSocket()
        self.response = response or _FakeResponse()
        self.connect_error = connect_error
        self.response_error = response_error
        self.release_response = release_response
        self.release_response_on_close = release_response_on_close
        self.response_started = response_started
        self.closed = False
        self.close_count = 0
        self.request_args: tuple[str, str, bytes | None, Mapping[str, str]] | None = None

    def connect(self) -> None:
        if self.connect_error is not None:
            raise self.connect_error

    def request(
        self,
        method: str,
        url: str,
        body: bytes | None = None,
        headers: Mapping[str, str] = {},
    ) -> None:
        self.request_args = (method, url, body, headers)

    def getresponse(self) -> _FakeResponse:
        if self.response_started is not None:
            self.response_started.set()
        if self.release_response is not None:
            if not self.release_response.wait(timeout=2.0):
                raise TimeoutError("test response was not released")
        if self.response_error is not None:
            raise self.response_error
        return self.response

    def close(self) -> None:
        self.close_count += 1
        self.closed = True
        if self.release_response_on_close and self.release_response is not None:
            self.release_response.set()


def _request(
    *,
    kind: SpotRequestKind = SpotRequestKind.IMAGE,
    method: str = "GET",
    url: str = "http://spot.local/image.jpg",
    headers: Mapping[str, str] | None = None,
    body: bytes | None = None,
    connect_timeout_sec: float = 1.0,
    read_timeout_sec: float = 2.0,
    max_response_bytes: int = transport_module.DEFAULT_MAX_RESPONSE_BYTES,
    read_response_body: bool = True,
    correlation_id: str | None = None,
) -> SpotHttpRequest:
    return SpotHttpRequest(
        kind=kind,
        method=method,
        url=url,
        headers=headers or {},
        body=body,
        connect_timeout_sec=connect_timeout_sec,
        read_timeout_sec=read_timeout_sec,
        max_response_bytes=max_response_bytes,
        read_response_body=read_response_body,
        correlation_id=correlation_id,
    )


class SpotHttpTransportTests(unittest.IsolatedAsyncioTestCase):
    def make_pool(self, capacity: int = 8) -> SourcePortLeasePool:
        return SourcePortLeasePool(
            capacity=capacity,
            quarantine_seconds=75.0,
            acquire_timeout_seconds=0.1,
            socket_factory=_GuardSocketFactory(),
        )

    def test_invalid_bind_retry_limit_is_rejected(self) -> None:
        for bind_retry_limit in (0, -1, 0.5, True):
            with (
                self.subTest(bind_retry_limit=bind_retry_limit),
                self.assertRaises(ValueError),
            ):
                SpotHttpTransport(
                    pool=self.make_pool(),
                    bind_retry_limit=bind_retry_limit,
                )

    async def test_request_uses_injected_pool_acquire_timeout(self) -> None:
        pool = self.make_pool(capacity=1)
        transport = SpotHttpTransport(
            pool=pool,
            connection_factory=lambda *_args: _FakeConnection(),
        )

        with patch.object(pool, "acquire", wraps=pool.acquire) as acquire:
            transport.start()
            try:
                await transport.request(_request())
            finally:
                self.assertTrue(await transport.close())

        acquire.assert_called_once_with()

    async def test_request_correlation_id_is_visible_in_transport_lifecycle(self) -> None:
        transport = SpotHttpTransport(
            pool=self.make_pool(capacity=1),
            connection_factory=lambda *_args: _FakeConnection(),
        )
        correlation_id = "transport:0123456789abcdef0123456789abcdef"
        transport.start()
        try:
            await transport.request(
                _request(
                    kind=SpotRequestKind.DIAGNOSTIC,
                    url="http://spot.local/output?p=signalpc",
                    correlation_id=correlation_id,
                )
            )
            diagnostics = transport.diagnostics()
        finally:
            self.assertTrue(await transport.close())

        events = diagnostics["source_port_recent_request_events"]
        self.assertEqual(
            [event["state"] for event in events],
            ["submitted", "started", "success"],
        )
        self.assertEqual(
            {event["correlation_id"] for event in events},
            {correlation_id},
        )
        self.assertEqual(
            {event["request_kind"] for event in events},
            {SpotRequestKind.DIAGNOSTIC.value},
        )
        self.assertTrue(all(event["event_at_utc"].endswith("Z") for event in events))

    async def test_failure_correlation_survives_success_event_eviction(self) -> None:
        transport = SpotHttpTransport(
            pool=self.make_pool(capacity=1),
            connection_factory=lambda *_args: _FakeConnection(
                response_error=OSError(10054, "private endpoint detail")
            ),
        )
        failure_correlation_id = "transport:11111111111111111111111111111111"
        transport.start()
        try:
            with self.assertRaises(SpotTransportRequestError):
                await transport.request(
                    _request(
                        kind=SpotRequestKind.DIAGNOSTIC,
                        correlation_id=failure_correlation_id,
                    )
                )
            for index in range(300):
                request = _request(
                    kind=SpotRequestKind.DIAGNOSTIC,
                    correlation_id=f"transport:{index:032x}",
                )
                transport._record_request_event(request, state="submitted")
                transport._record_request_event(request, state="success")
            diagnostics = transport.diagnostics()
        finally:
            self.assertTrue(await transport.close())

        self.assertNotIn(
            failure_correlation_id,
            {
                event["correlation_id"]
                for event in diagnostics["source_port_recent_request_events"]
            },
        )
        failure_events = diagnostics["source_port_recent_request_failure_events"]
        self.assertEqual(len(failure_events), 1)
        self.assertEqual(failure_events[0]["correlation_id"], failure_correlation_id)
        self.assertEqual(failure_events[0]["state"], "failure")
        self.assertEqual(failure_events[0]["exception_class"], "SpotTransportRequestError")
        self.assertNotIn("private endpoint detail", repr(failure_events))

    async def test_shutdown_cleanup_is_retryable_after_pool_close_failure(
        self,
    ) -> None:
        pool = self.make_pool(capacity=1)
        transport = SpotHttpTransport(pool=pool)
        original_close = pool.close
        close_attempts = 0

        def flaky_close() -> None:
            nonlocal close_attempts
            close_attempts += 1
            if close_attempts == 1:
                raise SpotPortPoolError("simulated pool close failure")
            original_close()

        with patch.object(pool, "close", side_effect=flaky_close):
            transport.start()
            with self.assertRaisesRegex(
                SpotPortPoolError,
                "simulated pool close failure",
            ):
                await transport.close()

            self.assertFalse(transport.active)
            self.assertTrue(await transport.close())

        self.assertEqual(close_attempts, 2)

    async def test_response_interrupt_target_uses_public_connection_socket(
        self,
    ) -> None:
        transport = SpotHttpTransport(
            pool=self.make_pool(capacity=1),
            connection_factory=lambda *_args: _FakeConnection(
                response=_PrivateLayoutTrapResponse(body=b"public-socket")
            ),
        )
        transport.start()
        try:
            response = await transport.request(_request())
        finally:
            self.assertTrue(await transport.close())

        self.assertEqual(response.body, b"public-socket")

    async def test_response_content_length_and_stream_are_bounded(self) -> None:
        accepted_cases = (
            _FakeResponse(
                body=b"1234",
                headers=[("Content-Length", "4")],
            ),
            _FakeResponse(
                body=b"1234",
                headers=[],
            ),
        )
        for response in accepted_cases:
            with self.subTest(accepted_headers=response.getheaders()):
                transport = SpotHttpTransport(
                    pool=self.make_pool(capacity=1),
                    connection_factory=lambda *_args, response=response: _FakeConnection(
                        response=response
                    ),
                )
                transport.start()
                try:
                    result = await transport.request(
                        _request(max_response_bytes=4)
                    )
                    self.assertEqual(result.body, b"1234")
                finally:
                    self.assertTrue(await transport.close())

        bodyless_response = _FakeResponse(
            body=b"x" * 70_000,
            headers=[("Content-Length", "70000")],
        )
        bodyless_transport = SpotHttpTransport(
            pool=self.make_pool(capacity=1),
            connection_factory=lambda *_args: _FakeConnection(
                response=bodyless_response
            ),
        )
        bodyless_transport.start()
        try:
            bodyless_result = await bodyless_transport.request(
                _request(
                    method="HEAD",
                    max_response_bytes=4,
                    read_response_body=False,
                )
            )
            self.assertEqual(bodyless_result.body, b"")
        finally:
            self.assertTrue(await bodyless_transport.close())

        cases = (
            _FakeResponse(
                body=b"x",
                headers=[("Content-Length", "5")],
            ),
            _FakeResponse(
                body=b"12345",
                headers=[],
            ),
        )
        for response in cases:
            with self.subTest(headers=response.getheaders()):
                transport = SpotHttpTransport(
                    pool=self.make_pool(capacity=1),
                    connection_factory=lambda *_args, response=response: _FakeConnection(
                        response=response
                    ),
                )
                transport.start()
                try:
                    with self.assertRaisesRegex(
                        SpotTransportProtocolError,
                        "byte limit",
                    ):
                        await transport.request(
                            _request(max_response_bytes=4)
                        )
                finally:
                    self.assertTrue(await transport.close())

    async def test_response_protocol_and_request_validation_fail_closed(self) -> None:
        response_cases = (
            [("Content-Length", "2"), ("Content-Length", "3")],
            [("Content-Length", "invalid")],
            [("Content-Length", "-1")],
        )
        for headers in response_cases:
            with self.subTest(headers=headers):
                response = _FakeResponse(body=b"ok", headers=headers)
                transport = SpotHttpTransport(
                    pool=self.make_pool(capacity=1),
                    connection_factory=lambda *_args, response=response: _FakeConnection(
                        response=response
                    ),
                )
                transport.start()
                try:
                    with self.assertRaises(SpotTransportProtocolError):
                        await transport.request(_request())
                finally:
                    self.assertTrue(await transport.close())

        truncated_response = _FakeResponse(
            body=b"12",
            headers=[("Content-Length", "3")],
        )
        truncated_transport = SpotHttpTransport(
            pool=self.make_pool(capacity=1),
            connection_factory=lambda *_args: _FakeConnection(
                response=truncated_response
            ),
        )
        truncated_transport.start()
        try:
            with self.assertRaisesRegex(
                SpotTransportProtocolError,
                "Content-Length",
            ):
                await truncated_transport.request(_request())
        finally:
            self.assertTrue(await truncated_transport.close())

        invalid_requests = (
            _request(max_response_bytes=0),
            _request(max_response_bytes=-1),
            _request(max_response_bytes=1.5),  # type: ignore[arg-type]
            _request(max_response_bytes=True),
            _request(
                max_response_bytes=transport_module.HARD_MAX_RESPONSE_BYTES + 1
            ),
            _request(url="http://spot.local/image.jpg#fragment"),
            _request(url="http://spot.local:invalid/image.jpg"),
        )
        for request in invalid_requests:
            with self.subTest(request=request):
                connections_created = 0

                def connection_factory(*_args: object) -> _FakeConnection:
                    nonlocal connections_created
                    connections_created += 1
                    return _FakeConnection()

                transport = SpotHttpTransport(
                    pool=self.make_pool(capacity=1),
                    connection_factory=connection_factory,
                )
                transport.start()
                try:
                    with self.assertRaises(SpotTransportProtocolError):
                        await transport.request(request)
                finally:
                    self.assertTrue(await transport.close())
                self.assertEqual(connections_created, 0)

        hard_limit_transport = SpotHttpTransport(
            pool=self.make_pool(capacity=1),
            connection_factory=lambda *_args: _FakeConnection(),
        )
        hard_limit_transport.start()
        try:
            hard_limit_response = await hard_limit_transport.request(
                _request(
                    max_response_bytes=transport_module.HARD_MAX_RESPONSE_BYTES
                )
            )
            self.assertEqual(hard_limit_response.body, b"ok")
        finally:
            self.assertTrue(await hard_limit_transport.close())

    @unittest.skipUnless(
        sys.platform == "win32" and hasattr(socket, "SO_EXCLUSIVEADDRUSE"),
        "Windows exclusive source-port enforcement only",
    )
    async def test_windows_system_guard_is_exclusive_and_used_by_transport(
        self,
    ) -> None:
        factory = SystemGuardSocketFactory()
        guard, guarded_port = factory.create_guard("127.0.0.1")
        contender = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
        try:
            contender.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
            with self.assertRaises(OSError):
                contender.bind(("127.0.0.1", guarded_port))
        finally:
            contender.close()
            guard.close()

        _LoopbackHandler.peer_ports = []
        server = http.server.ThreadingHTTPServer(("127.0.0.1", 0), _LoopbackHandler)
        server_thread = threading.Thread(target=server.serve_forever, daemon=True)
        server_thread.start()
        recording_factory = _RecordingSystemGuardSocketFactory()
        pool = SourcePortLeasePool(
            capacity=1,
            quarantine_seconds=75.0,
            acquire_timeout_seconds=0.1,
            socket_factory=recording_factory,
        )
        transport = SpotHttpTransport(pool=pool)
        transport.start()
        leased_port = recording_factory.created_ports[0]
        try:
            response = await transport.request(
                _request(url=f"http://127.0.0.1:{server.server_port}/http10")
            )
            diagnostics = transport.diagnostics()
        finally:
            self.assertTrue(await transport.close())
            server.shutdown()
            server.server_close()
            server_thread.join(timeout=1.0)

        self.assertEqual(response.status_code, 200)
        self.assertEqual(_LoopbackHandler.peer_ports, [leased_port])
        self.assertEqual(diagnostics["source_port_pool_quarantined_count"], 1)

    @unittest.skipUnless(
        sys.platform == "win32" and hasattr(socket, "SO_EXCLUSIVEADDRUSE"),
        "Windows exclusive source-port enforcement only",
    )
    def test_windows_production_guard_pool_initializes_atomically(self) -> None:
        recording_factory = _RecordingSystemGuardSocketFactory()
        pool = SourcePortLeasePool(socket_factory=recording_factory)
        try:
            pool.initialize()
            diagnostics = pool.diagnostics()
            self.assertTrue(diagnostics["source_port_enforcement_active"])
            self.assertEqual(
                diagnostics["source_port_pool_capacity"],
                POOL_CAPACITY,
            )
            self.assertEqual(
                diagnostics["source_port_pool_guarded_count"],
                POOL_CAPACITY,
            )
            self.assertEqual(len(recording_factory.created_ports), POOL_CAPACITY)
            self.assertEqual(
                len(set(recording_factory.created_ports)),
                POOL_CAPACITY,
            )
        finally:
            pool.close()

        self.assertEqual(len(recording_factory.closed_ports), POOL_CAPACITY)
        self.assertEqual(
            set(recording_factory.closed_ports),
            set(recording_factory.created_ports),
        )

    async def test_total_response_deadline_interrupts_slow_response(self) -> None:
        release_response = threading.Event()
        response_started = threading.Event()
        connection: _FakeConnection | None = None

        def connection_factory(*_args: object) -> _FakeConnection:
            nonlocal connection
            connection = _FakeConnection(
                release_response=release_response,
                release_response_on_close=True,
                response_started=response_started,
            )
            return connection

        transport = SpotHttpTransport(
            pool=self.make_pool(capacity=1),
            connection_factory=connection_factory,
        )
        transport.start()
        started_at = time.monotonic()
        try:
            with self.assertRaises(SpotTransportReadTimeout):
                await transport.request(_request(read_timeout_sec=0.05))
        finally:
            self.assertTrue(await transport.close())

        self.assertLess(time.monotonic() - started_at, 1.0)
        self.assertTrue(response_started.is_set())
        self.assertTrue(release_response.is_set())
        self.assertIsNotNone(connection)

    async def test_get_redirect_uses_new_lease_and_same_origin_only(self) -> None:
        responses = [
            _FakeResponse(
                status=302,
                body=b"",
                headers=[
                    ("Location", "/final"),
                    ("Content-Length", "0"),
                ],
            ),
            _FakeResponse(status=200, body=b"final"),
        ]
        requested_urls: list[str] = []

        def connection_factory(*_args: object) -> _FakeConnection:
            response = responses.pop(0)
            connection = _FakeConnection(response=response)
            original_request = connection.request

            def record_request(
                method: str,
                url: str,
                body: bytes | None = None,
                headers: Mapping[str, str] = {},
            ) -> None:
                requested_urls.append(url)
                original_request(method, url, body, headers)

            connection.request = record_request  # type: ignore[method-assign]
            return connection

        transport = SpotHttpTransport(
            pool=self.make_pool(capacity=2),
            connection_factory=connection_factory,
        )
        transport.start()
        try:
            response = await transport.request(
                _request(
                    kind=SpotRequestKind.ACTUATOR_READ,
                    url="http://spot.local/redirect",
                )
            )
            diagnostics = transport.diagnostics()
        finally:
            self.assertTrue(await transport.close())

        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.body, b"final")
        self.assertEqual(requested_urls, ["/redirect", "/final"])
        self.assertEqual(
            diagnostics["source_port_pool_quarantined_count"],
            2,
        )

        cross_origin_transport = SpotHttpTransport(
            pool=self.make_pool(capacity=1),
            connection_factory=lambda *_args: _FakeConnection(
                response=_FakeResponse(
                    status=302,
                    body=b"",
                    headers=[
                        ("Location", "http://other.local/final"),
                        ("Content-Length", "0"),
                    ],
                )
            ),
        )
        cross_origin_transport.start()
        try:
            with self.assertRaisesRegex(
                SpotTransportProtocolError,
                "outside",
            ):
                await cross_origin_transport.request(
                    _request(url="http://spot.local/redirect")
                )
        finally:
            self.assertTrue(await cross_origin_transport.close())

    async def test_redirect_limit_fails_closed_after_bounded_hops(self) -> None:
        connection_count = 0

        def connection_factory(*_args: object) -> _FakeConnection:
            nonlocal connection_count
            connection_count += 1
            return _FakeConnection(
                response=_FakeResponse(
                    status=302,
                    body=b"",
                    headers=[
                        ("Location", "/loop"),
                        ("Content-Length", "0"),
                    ],
                )
            )

        transport = SpotHttpTransport(
            pool=self.make_pool(
                capacity=transport_module.MAX_REDIRECT_HOPS + 1,
            ),
            connection_factory=connection_factory,
        )
        transport.start()
        try:
            with self.assertRaisesRegex(
                SpotTransportProtocolError,
                "redirect limit",
            ):
                await transport.request(
                    _request(url="http://spot.local/loop")
                )
            diagnostics = transport.diagnostics()
        finally:
            self.assertTrue(await transport.close())

        self.assertEqual(
            connection_count,
            transport_module.MAX_REDIRECT_HOPS + 1,
        )
        self.assertEqual(
            diagnostics["source_port_pool_quarantined_count"],
            transport_module.MAX_REDIRECT_HOPS + 1,
        )

    async def test_response_deadline_reuses_one_transport_watchdog(self) -> None:
        transport = SpotHttpTransport(
            pool=self.make_pool(capacity=2),
            connection_factory=lambda *_args: _FakeConnection(),
        )
        watchdog_name = f"spot-http-deadline-{id(transport):x}"
        transport.start()
        try:
            watchdogs_after_start = [
                thread
                for thread in threading.enumerate()
                if thread.name == watchdog_name
            ]
            self.assertEqual(len(watchdogs_after_start), 1)

            await transport.request(_request())
            await transport.request(_request())

            watchdogs_after_requests = [
                thread
                for thread in threading.enumerate()
                if thread.name == watchdog_name
            ]
            self.assertEqual(watchdogs_after_requests, watchdogs_after_start)
            self.assertTrue(watchdogs_after_requests[0].is_alive())
        finally:
            self.assertTrue(await transport.close())

        self.assertFalse(watchdogs_after_start[0].is_alive())

    async def test_real_body_stall_deadline_quarantines_lease_and_reuses_worker(
        self,
    ) -> None:
        _BlockingBodyHandler.response_started = threading.Event()
        _BlockingBodyHandler.release_body = threading.Event()
        server = http.server.ThreadingHTTPServer(
            ("127.0.0.1", 0),
            _BlockingBodyHandler,
        )
        server_thread = threading.Thread(target=server.serve_forever, daemon=True)
        server_thread.start()
        transport = SpotHttpTransport(pool=self.make_pool(capacity=2))
        transport.start()
        started_at = time.monotonic()
        try:
            with self.assertRaises(SpotTransportReadTimeout):
                await transport.request(
                    _request(
                        url=f"http://127.0.0.1:{server.server_port}/blocking",
                        # The response timer includes scheduling the real HTTP
                        # handler. Leave time to publish the headers before
                        # exercising a stalled body on a loaded machine.
                        read_timeout_sec=0.30,
                    )
                )
            elapsed = time.monotonic() - started_at
            diagnostics = transport.diagnostics()
            self.assertLess(elapsed, 1.0)
            self.assertTrue(_BlockingBodyHandler.response_started.is_set())
            self.assertEqual(
                diagnostics["source_port_pool_quarantined_count"],
                1,
            )
            self.assertEqual(
                diagnostics["source_port_transport_pending_count"],
                0,
            )

            _BlockingBodyHandler.release_body.set()
            response = await transport.request(
                _request(
                    url=f"http://127.0.0.1:{server.server_port}/blocking",
                    read_timeout_sec=1.0,
                )
            )
            self.assertEqual(response.body, b"guarded-image")
        finally:
            _BlockingBodyHandler.release_body.set()
            self.assertTrue(await transport.close())
            server.shutdown()
            server.server_close()
            server_thread.join(timeout=1.0)

    async def test_http_10_slow_body_deadline_interrupts_response_owned_socket(
        self,
    ) -> None:
        _SlowHttp10BodyHandler.response_started = threading.Event()
        server = http.server.ThreadingHTTPServer(
            ("127.0.0.1", 0),
            _SlowHttp10BodyHandler,
        )
        server_thread = threading.Thread(target=server.serve_forever, daemon=True)
        server_thread.start()
        transport = SpotHttpTransport(pool=self.make_pool(capacity=1))
        transport.start()
        started_at = time.monotonic()
        try:
            with self.assertRaises(SpotTransportReadTimeout):
                await transport.request(
                    _request(
                        url=f"http://127.0.0.1:{server.server_port}/slow",
                        read_timeout_sec=0.05,
                    )
                )
            elapsed = time.monotonic() - started_at
            self.assertTrue(_SlowHttp10BodyHandler.response_started.is_set())
            self.assertLess(elapsed, 0.5)
            self.assertTrue(await transport.close(timeout_sec=0.5))
        finally:
            await transport.close(timeout_sec=0.5)
            server.shutdown()
            server.server_close()
            server_thread.join(timeout=1.0)

    async def test_shutdown_interrupts_http_10_response_owned_socket(self) -> None:
        _SlowHttp10BodyHandler.response_started = threading.Event()
        server = http.server.ThreadingHTTPServer(
            ("127.0.0.1", 0),
            _SlowHttp10BodyHandler,
        )
        server_thread = threading.Thread(target=server.serve_forever, daemon=True)
        server_thread.start()
        transport = SpotHttpTransport(pool=self.make_pool(capacity=1))
        transport.start()
        request_task = asyncio.create_task(
            transport.request(
                _request(
                    url=f"http://127.0.0.1:{server.server_port}/slow",
                    read_timeout_sec=30.0,
                )
            )
        )
        try:
            self.assertTrue(
                await asyncio.to_thread(
                    _SlowHttp10BodyHandler.response_started.wait,
                    1.0,
                )
            )
            started_at = time.monotonic()
            self.assertTrue(await transport.close(timeout_sec=0.5))
            self.assertLess(time.monotonic() - started_at, 0.5)
            with self.assertRaises(
                (
                    SpotTransportClosedError,
                    SpotTransportProtocolError,
                    SpotTransportRequestError,
                )
            ):
                await request_task
        finally:
            if not request_task.done():
                request_task.cancel()
                with self.assertRaises(asyncio.CancelledError):
                    await request_task
            await transport.close(timeout_sec=0.5)
            server.shutdown()
            server.server_close()
            server_thread.join(timeout=1.0)

    async def test_unsupported_enforcement_fails_closed_on_windows(self) -> None:
        transport = SpotHttpTransport(
            pool=SourcePortLeasePool(socket_factory=_UnsupportedSocketFactory())
        )

        with (
            patch.object(transport_module.sys, "platform", "win32"),
            self.assertRaises(SpotPortPoolInitError),
        ):
            transport.start()

        self.assertFalse(transport.active)
        self.assertTrue(await transport.close())

    async def test_unsupported_enforcement_remains_explicit_non_windows_fallback(self) -> None:
        transport = SpotHttpTransport(
            pool=SourcePortLeasePool(socket_factory=_UnsupportedSocketFactory())
        )

        with patch.object(transport_module.sys, "platform", "linux"):
            self.assertFalse(transport.start())

        self.assertFalse(transport.active)
        self.assertTrue(await transport.close())

    async def test_stdlib_http_10_request_uses_the_leased_source_port(self) -> None:
        _LoopbackHandler.peer_ports = []
        server = http.server.ThreadingHTTPServer(("127.0.0.1", 0), _LoopbackHandler)
        server_thread = threading.Thread(target=server.serve_forever, daemon=True)
        server_thread.start()
        socket_factory = _GuardSocketFactory()
        pool = SourcePortLeasePool(
            capacity=2,
            quarantine_seconds=75.0,
            acquire_timeout_seconds=0.1,
            socket_factory=socket_factory,
        )
        transport = SpotHttpTransport(pool=pool)
        transport.start()
        try:
            response = await transport.request(
                _request(url=f"http://127.0.0.1:{server.server_port}/http10")
            )
            chunked_response = await transport.request(
                _request(url=f"http://127.0.0.1:{server.server_port}/chunked")
            )
            diagnostics = transport.diagnostics()
        finally:
            self.assertTrue(await transport.close())
            server.shutdown()
            server.server_close()
            server_thread.join(timeout=1.0)

        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.body, b"\xff\xd8guarded-image\xff\xd9")
        self.assertEqual(chunked_response.body, response.body)
        self.assertEqual(len(_LoopbackHandler.peer_ports), 2)
        self.assertEqual(set(_LoopbackHandler.peer_ports), set(socket_factory.created_ports))
        self.assertEqual(diagnostics["source_port_transport_success_count"], 2)
        self.assertEqual(diagnostics["source_port_image_success_count"], 2)
        self.assertEqual(diagnostics["source_port_pool_quarantined_count"], 2)

    async def test_real_loopback_covers_temperature_diagnostic_put_and_actuator_query(
        self,
    ) -> None:
        _ContractHandler.requests = []
        server = http.server.ThreadingHTTPServer(("127.0.0.1", 0), _ContractHandler)
        server_thread = threading.Thread(target=server.serve_forever, daemon=True)
        server_thread.start()
        transport = SpotHttpTransport(pool=self.make_pool(capacity=4))
        transport.start()
        base_url = f"http://127.0.0.1:{server.server_port}"
        try:
            temperature = await transport.request(
                _request(
                    kind=SpotRequestKind.TEMPERATURE,
                    url=f"{base_url}/temperature",
                )
            )
            diagnostic = await transport.request(
                _request(
                    kind=SpotRequestKind.DIAGNOSTIC,
                    url=f"{base_url}/diagnostic",
                )
            )
            focus = await transport.request(
                _request(
                    kind=SpotRequestKind.FOCUS_WRITE,
                    method="PUT",
                    url=f"{base_url}/focus",
                    headers={"Content-Type": "application/json;charset=utf-8"},
                    body=b"620",
                )
            )
            actuator = await transport.request(
                _request(
                    kind=SpotRequestKind.ACTUATOR_WRITE,
                    url=f"{base_url}/actuator?scan=3&move=321",
                )
            )
        finally:
            self.assertTrue(await transport.close())
            server.shutdown()
            server.server_close()
            server_thread.join(timeout=1.0)

        self.assertEqual(temperature.body, b"451.25")
        self.assertEqual(diagnostic.body, b"7")
        self.assertEqual(focus.body, b"OK")
        self.assertEqual(actuator.body, b"Pos--> 321")
        self.assertEqual(
            _ContractHandler.requests,
            [
                ("GET", "/temperature", b"", None),
                ("GET", "/diagnostic", b"", None),
                (
                    "PUT",
                    "/focus",
                    b"620",
                    "application/json;charset=utf-8",
                ),
                ("GET", "/actuator?scan=3&move=321", b"", None),
            ],
        )

    async def test_bind_collision_uses_a_different_guarded_lease(self) -> None:
        source_addresses: list[tuple[str, int]] = []
        connections: list[_FakeConnection] = []

        def connection_factory(
            _scheme: str,
            _host: str,
            _port: int,
            _timeout: float,
            source_address: tuple[str, int],
        ) -> _FakeConnection:
            source_addresses.append(source_address)
            connection = _FakeConnection(
                connect_error=(
                    OSError(10048, "address in use")
                    if len(source_addresses) == 1
                    else None
                )
            )
            connections.append(connection)
            return connection

        transport = SpotHttpTransport(
            pool=self.make_pool(capacity=2),
            connection_factory=connection_factory,
            bind_retry_limit=2,
        )
        transport.start()
        try:
            response = await transport.request(_request())
            diagnostics = transport.diagnostics()
        finally:
            self.assertTrue(await transport.close())

        self.assertEqual(response.body, b"ok")
        self.assertEqual(len(source_addresses), 2)
        self.assertNotEqual(source_addresses[0][1], source_addresses[1][1])
        self.assertTrue(all(connection.closed for connection in connections))
        self.assertEqual(diagnostics["source_port_bind_collision_count"], 1)

    async def test_bind_collision_exhaustion_never_falls_back_to_os_port(self) -> None:
        source_addresses: list[tuple[str, int]] = []

        def connection_factory(
            _scheme: str,
            _host: str,
            _port: int,
            _timeout: float,
            source_address: tuple[str, int],
        ) -> _FakeConnection:
            source_addresses.append(source_address)
            return _FakeConnection(connect_error=OSError(10048, "address in use"))

        transport = SpotHttpTransport(
            pool=self.make_pool(capacity=2),
            connection_factory=connection_factory,
            bind_retry_limit=2,
        )
        transport.start()
        try:
            with self.assertRaises(SpotPortBindError):
                await transport.request(
                    _request(
                        correlation_id="transport:55555555555555555555555555555555"
                    )
                )
            diagnostics = transport.diagnostics()
        finally:
            self.assertTrue(await transport.close())

        self.assertEqual(len(source_addresses), 2)
        self.assertTrue(all(address[1] > 0 for address in source_addresses))
        self.assertEqual(diagnostics["source_port_transport_failure_count"], 1)
        self.assertEqual(diagnostics["source_port_bind_collision_count"], 2)
        self.assertEqual(diagnostics["source_port_bind_retry_exhaustion_count"], 1)
        failure_events = diagnostics["source_port_recent_request_failure_events"]
        self.assertEqual(len(failure_events), 1)
        self.assertEqual(failure_events[0]["exception_class"], "SpotPortBindError")

    async def test_connect_and_read_timeouts_are_mapped_and_quarantined(self) -> None:
        cases = (
            (
                {"connect_error": socket.timeout("connect timed out")},
                SpotTransportConnectTimeout,
            ),
            (
                {"response_error": socket.timeout("read timed out")},
                SpotTransportReadTimeout,
            ),
        )
        for connection_kwargs, expected_error in cases:
            with self.subTest(
                connection_kwargs=tuple(connection_kwargs),
                expected_error=expected_error.__name__,
            ):

                def connection_factory(
                    _scheme: str,
                    _host: str,
                    _port: int,
                    _timeout: float,
                    _source_address: tuple[str, int],
                ) -> _FakeConnection:
                    return _FakeConnection(**connection_kwargs)

                transport = SpotHttpTransport(
                    pool=self.make_pool(capacity=1),
                    connection_factory=connection_factory,
                )
                transport.start()
                try:
                    with self.assertRaises(expected_error):
                        await transport.request(_request())
                    diagnostics = transport.diagnostics()
                finally:
                    self.assertTrue(await transport.close())

                self.assertEqual(
                    diagnostics["source_port_transport_failure_count"],
                    1,
                )
                self.assertEqual(
                    diagnostics["source_port_pool_quarantined_count"],
                    1,
                )

    async def test_malformed_response_is_protocol_error_and_quarantined(self) -> None:
        def connection_factory(
            _scheme: str,
            _host: str,
            _port: int,
            _timeout: float,
            _source_address: tuple[str, int],
        ) -> _FakeConnection:
            return _FakeConnection(
                response_error=http.client.BadStatusLine("malformed-status")
            )

        transport = SpotHttpTransport(
            pool=self.make_pool(capacity=1),
            connection_factory=connection_factory,
        )
        transport.start()
        try:
            with self.assertRaises(SpotTransportProtocolError):
                await transport.request(_request())
            diagnostics = transport.diagnostics()
        finally:
            self.assertTrue(await transport.close())

        self.assertEqual(diagnostics["source_port_transport_failure_count"], 1)
        self.assertEqual(diagnostics["source_port_pool_quarantined_count"], 1)

    async def test_http_error_status_and_empty_body_are_preserved(self) -> None:
        responses = iter(
            (
                _FakeResponse(
                    status=503,
                    body=b"upstream-failure",
                    headers=[("Content-Type", "text/plain")],
                ),
                _FakeResponse(status=204, body=b"", headers=[]),
            )
        )

        def connection_factory(
            _scheme: str,
            _host: str,
            _port: int,
            _timeout: float,
            _source_address: tuple[str, int],
        ) -> _FakeConnection:
            return _FakeConnection(response=next(responses))

        transport = SpotHttpTransport(
            pool=self.make_pool(capacity=2),
            connection_factory=connection_factory,
        )
        transport.start()
        try:
            failure_response = await transport.request(_request())
            empty_response = await transport.request(
                _request(kind=SpotRequestKind.DIAGNOSTIC)
            )
            diagnostics = transport.diagnostics()
        finally:
            self.assertTrue(await transport.close())

        self.assertEqual(failure_response.status_code, 503)
        self.assertEqual(failure_response.body, b"upstream-failure")
        self.assertEqual(failure_response.headers["content-type"], "text/plain")
        self.assertEqual(empty_response.status_code, 204)
        self.assertEqual(empty_response.body, b"")
        self.assertEqual(diagnostics["source_port_transport_success_count"], 2)
        self.assertEqual(diagnostics["source_port_pool_quarantined_count"], 2)

    async def test_cancelled_waiter_does_not_release_worker_or_overlap_next_request(self) -> None:
        first_release = threading.Event()
        first_response_started = threading.Event()
        created_count = 0

        def connection_factory(
            _scheme: str,
            _host: str,
            _port: int,
            _timeout: float,
            _source_address: tuple[str, int],
        ) -> _FakeConnection:
            nonlocal created_count
            created_count += 1
            return _FakeConnection(
                release_response=first_release if created_count == 1 else None,
                response_started=(
                    first_response_started if created_count == 1 else None
                ),
            )

        transport = SpotHttpTransport(
            pool=self.make_pool(capacity=2),
            connection_factory=connection_factory,
        )
        transport.start()
        first = asyncio.create_task(
            transport.request(
                _request(correlation_id="transport:33333333333333333333333333333333")
            )
        )
        self.assertTrue(
            await asyncio.wait_for(
                asyncio.to_thread(first_response_started.wait),
                timeout=1.0,
            )
        )
        first.cancel()
        second = asyncio.create_task(
            transport.request(_request(kind=SpotRequestKind.TEMPERATURE))
        )
        await asyncio.sleep(0.02)
        self.assertEqual(created_count, 1)

        first_release.set()
        with self.assertRaises(asyncio.CancelledError):
            await first
        second_response = await second
        diagnostics = transport.diagnostics()
        self.assertTrue(await transport.close())

        self.assertEqual(second_response.body, b"ok")
        self.assertEqual(created_count, 2)
        self.assertEqual(diagnostics["source_port_transport_success_count"], 2)
        self.assertEqual(diagnostics["source_port_pool_quarantined_count"], 2)
        self.assertEqual(
            [
                event["state"]
                for event in diagnostics["source_port_recent_request_failure_events"]
            ],
            ["caller_cancelled", "late_worker_success"],
        )

    async def test_cancelled_worker_failure_emits_privacy_safe_bounded_warning(
        self,
    ) -> None:
        release_response = threading.Event()
        response_started = threading.Event()

        def connection_factory(
            _scheme: str,
            _host: str,
            _port: int,
            _timeout: float,
            _source_address: tuple[str, int],
        ) -> _FakeConnection:
            return _FakeConnection(
                release_response=release_response,
                response_started=response_started,
                response_error=OSError(10054, "private endpoint detail"),
            )

        transport = SpotHttpTransport(
            pool=self.make_pool(capacity=1),
            connection_factory=connection_factory,
        )
        transport.start()
        loop = asyncio.get_running_loop()
        loop_failures: list[dict[str, object]] = []
        previous_handler = loop.get_exception_handler()
        loop.set_exception_handler(
            lambda _loop, context: loop_failures.append(dict(context))
        )
        try:
            with patch.object(transport_module._logger, "warning") as warning_mock:
                request_task = asyncio.create_task(
                    transport.request(
                        _request(
                            url="http://secret.internal:8080/image.jpg",
                            correlation_id="transport:22222222222222222222222222222222",
                        )
                    )
                )
                self.assertTrue(await asyncio.to_thread(response_started.wait, 1.0))
                request_task.cancel()
                with self.assertRaises(asyncio.CancelledError):
                    await request_task
                # The asserted order is cancellation followed by a late worker
                # failure. Do not release the worker before cancellation runs.
                release_response.set()
                for _ in range(100):
                    if warning_mock.called:
                        break
                    await asyncio.sleep(0.01)
                diagnostics = transport.diagnostics()

            gc.collect()
            await asyncio.sleep(0)
        finally:
            release_response.set()
            stopped = await transport.close()
            loop.set_exception_handler(previous_handler)

        self.assertTrue(stopped)
        self.assertEqual(loop_failures, [])
        warning_mock.assert_called_once()
        warning_call = warning_mock.call_args
        self.assertEqual(
            warning_call.args,
            ("Cancelled SPOT HTTP worker failed",),
        )
        self.assertEqual(
            warning_call.kwargs["extra"],
            {
                "code": "spot-http-cancelled-worker-failure",
                "error_type": "SpotTransportRequestError",
            },
        )
        warning_payload = repr(warning_call)
        self.assertNotIn("secret.internal", warning_payload)
        self.assertNotIn("8080", warning_payload)
        self.assertNotIn("private endpoint detail", warning_payload)
        self.assertEqual(diagnostics["source_port_transport_failure_count"], 1)
        self.assertEqual(diagnostics["source_port_pool_quarantined_count"], 1)
        failure_events = diagnostics["source_port_recent_request_failure_events"]
        self.assertEqual(
            [event["state"] for event in failure_events],
            ["caller_cancelled", "failure", "late_worker_failure"],
        )
        self.assertEqual(
            {event["correlation_id"] for event in failure_events},
            {"transport:22222222222222222222222222222222"},
        )

    async def test_url_and_method_validation_reject_unsafe_requests(self) -> None:
        transport = SpotHttpTransport(pool=self.make_pool())
        transport.start()
        credential_like_userinfo = "user:password"
        unsafe_userinfo_url = (
            f"http://{credential_like_userinfo}@spot.local/image"
        )
        try:
            with self.assertRaises(SpotTransportProtocolError):
                await transport.request(_request(method="POST"))
            with self.assertRaises(SpotTransportProtocolError):
                await transport.request(_request(url=unsafe_userinfo_url))
            with self.assertRaises(SpotTransportProtocolError):
                await transport.request(_request(url="file:///tmp/image"))
            for timeout_field in ("connect_timeout_sec", "read_timeout_sec"):
                for timeout_value in (
                    0.0,
                    -0.1,
                    float("nan"),
                    float("inf"),
                    float("-inf"),
                ):
                    with self.subTest(
                        timeout_field=timeout_field,
                        timeout_value=timeout_value,
                    ):
                        timeout_kwargs = {timeout_field: timeout_value}
                        with self.assertRaises(SpotTransportProtocolError):
                            await transport.request(_request(**timeout_kwargs))
        finally:
            self.assertTrue(await transport.close())

    async def test_shutdown_drain_timeout_is_bounded_and_recoverable(self) -> None:
        release_response = threading.Event()
        response_started = threading.Event()

        def connection_factory(
            _scheme: str,
            _host: str,
            _port: int,
            _timeout: float,
            _source_address: tuple[str, int],
        ) -> _FakeConnection:
            return _FakeConnection(
                release_response=release_response,
                response_started=response_started,
            )

        transport = SpotHttpTransport(
            pool=self.make_pool(capacity=1),
            connection_factory=connection_factory,
        )
        transport.start()
        request_task = asyncio.create_task(transport.request(_request()))
        self.assertTrue(await asyncio.to_thread(response_started.wait, 1.0))

        self.assertFalse(await transport.close(timeout_sec=0.01))
        self.assertFalse(transport.active)
        with self.assertRaises(SpotTransportClosedError):
            await transport.request(_request())

        with self.assertRaises(SpotTransportClosedError):
            await request_task
        release_response.set()
        for _attempt in range(100):
            if await transport.close(timeout_sec=1.0):
                break
            await asyncio.sleep(0.01)
        else:
            self.fail("daemon SPOT worker did not finish after the response was released")
        self.assertEqual(
            transport.diagnostics()["source_port_pool_quarantined_count"],
            0,
        )

    async def test_concurrent_close_calls_share_connection_interrupt_and_shutdown(
        self,
    ) -> None:
        release_response = threading.Event()
        request_started = threading.Event()
        connection: _FakeConnection | None = None

        def connection_factory(
            _scheme: str,
            _host: str,
            _port: int,
            _timeout: float,
            _source_address: tuple[str, int],
        ) -> _FakeConnection:
            nonlocal connection
            connection = _FakeConnection(
                release_response=release_response,
                release_response_on_close=True,
                response_started=request_started,
            )
            return connection

        transport = SpotHttpTransport(
            pool=self.make_pool(capacity=1),
            connection_factory=connection_factory,
        )
        transport.start()
        request_task = asyncio.create_task(transport.request(_request()))
        self.assertTrue(await asyncio.to_thread(request_started.wait, 1.0))

        first_close, second_close = await asyncio.gather(
            transport.close(timeout_sec=1.0),
            transport.close(timeout_sec=1.0),
        )
        response = await request_task

        self.assertTrue(first_close)
        self.assertTrue(second_close)
        self.assertEqual(response.body, b"ok")
        self.assertIsNotNone(connection)
        assert connection is not None
        self.assertTrue(connection.closed)
        self.assertGreaterEqual(connection.close_count, 1)

    async def test_start_during_shutdown_cannot_reopen_request_intake(self) -> None:
        release_response = threading.Event()
        response_started = threading.Event()

        def connection_factory(
            _scheme: str,
            _host: str,
            _port: int,
            _timeout: float,
            _source_address: tuple[str, int],
        ) -> _FakeConnection:
            return _FakeConnection(
                release_response=release_response,
                response_started=response_started,
            )

        transport = SpotHttpTransport(
            pool=self.make_pool(capacity=1),
            connection_factory=connection_factory,
        )
        transport.start()
        request_task = asyncio.create_task(transport.request(_request()))
        self.assertTrue(await asyncio.to_thread(response_started.wait, 1.0))

        close_task = asyncio.create_task(transport.close(timeout_sec=1.0))
        for _attempt in range(100):
            if not transport.active:
                break
            await asyncio.sleep(0.001)
        else:
            self.fail("transport did not stop accepting requests")

        self.assertFalse(close_task.done())
        with self.assertRaises(SpotTransportClosedError):
            transport.start()
        self.assertFalse(transport.active)

        release_response.set()
        self.assertTrue(await close_task)
        self.assertEqual((await request_task).body, b"ok")
        self.assertFalse(transport.active)

    async def test_shutdown_closes_real_socket_without_blocking_event_loop(
        self,
    ) -> None:
        _BlockingBodyHandler.response_started = threading.Event()
        _BlockingBodyHandler.release_body = threading.Event()
        server = http.server.ThreadingHTTPServer(("127.0.0.1", 0), _BlockingBodyHandler)
        server_thread = threading.Thread(target=server.serve_forever, daemon=True)
        server_thread.start()
        connections: list[http.client.HTTPConnection] = []

        def connection_factory(
            _scheme: str,
            host: str,
            port: int,
            timeout: float,
            source_address: tuple[str, int],
        ) -> http.client.HTTPConnection:
            connection = http.client.HTTPConnection(
                host,
                port=port,
                timeout=timeout,
                source_address=source_address,
            )
            connections.append(connection)
            return connection

        transport = SpotHttpTransport(
            pool=self.make_pool(capacity=1),
            connection_factory=connection_factory,
        )
        transport.start()
        request_task = asyncio.create_task(
            transport.request(
                _request(
                    url=f"http://127.0.0.1:{server.server_port}/blocking",
                    read_timeout_sec=30.0,
                )
            )
        )
        try:
            self.assertTrue(
                await asyncio.to_thread(
                    _BlockingBodyHandler.response_started.wait,
                    1.0,
                )
            )
            self.assertEqual(len(connections), 1)
            active_socket = connections[0].sock
            self.assertIsNotNone(active_socket)
            assert active_socket is not None

            started_at = asyncio.get_running_loop().time()
            drained = await transport.close(timeout_sec=0.05)
            elapsed = asyncio.get_running_loop().time() - started_at

            with self.assertRaises(
                (
                    SpotTransportClosedError,
                    SpotTransportProtocolError,
                    SpotTransportRequestError,
                )
            ):
                await request_task
            diagnostics = transport.diagnostics()
            self.assertLess(elapsed, 0.5)
            self.assertTrue(getattr(active_socket, "_closed", False))
            self.assertFalse(transport.active)
            self.assertEqual(
                diagnostics["source_port_transport_pending_count"],
                0,
            )
            self.assertEqual(
                diagnostics["source_port_pool_leased_count"],
                0,
            )

            _BlockingBodyHandler.release_body.set()
            if not drained:
                for _attempt in range(100):
                    if await transport.close(timeout_sec=1.0):
                        break
                    await asyncio.sleep(0.01)
                else:
                    self.fail("real-socket worker did not finish after body release")
        finally:
            _BlockingBodyHandler.release_body.set()
            if not request_task.done():
                request_task.cancel()
                with self.assertRaises(asyncio.CancelledError):
                    await request_task
            await transport.close(timeout_sec=1.0)
            server.shutdown()
            server.server_close()
            server_thread.join(timeout=1.0)

    async def test_sync_requests_share_worker_and_shutdown_drain_tracking(self) -> None:
        release_response = threading.Event()
        response_started = threading.Event()
        connection_count = 0

        def connection_factory(
            _scheme: str,
            _host: str,
            _port: int,
            _timeout: float,
            _source_address: tuple[str, int],
        ) -> _FakeConnection:
            nonlocal connection_count
            connection_count += 1
            return _FakeConnection(
                release_response=release_response,
                response_started=response_started,
            )

        transport = SpotHttpTransport(
            pool=self.make_pool(capacity=2),
            connection_factory=connection_factory,
        )
        transport.start()
        first = asyncio.create_task(
            asyncio.to_thread(
                transport.request_sync,
                _request(
                    correlation_id="transport:33333333333333333333333333333333"
                ),
            )
        )
        self.assertTrue(await asyncio.to_thread(response_started.wait, 1.0))
        second = asyncio.create_task(
            asyncio.to_thread(
                transport.request_sync,
                _request(
                    kind=SpotRequestKind.FOCUS_WRITE,
                    method="PUT",
                    correlation_id="transport:44444444444444444444444444444444",
                ),
            )
        )
        async def cleanup() -> None:
            release_response.set()
            await transport.close(timeout_sec=1.0)
            await asyncio.gather(first, second, return_exceptions=True)
        self.addAsyncCleanup(cleanup)
        # A scheduled to_thread task is not proof that the request was queued.
        # Observe the real submission before testing queued-request cancellation.
        for _attempt in range(100):
            submitted = any(
                event["correlation_id"] == "transport:44444444444444444444444444444444"
                and event["state"] == "submitted"
                for event in transport.diagnostics()["source_port_recent_request_events"]
            )
            if submitted:
                break
            await asyncio.sleep(0.01)
        self.assertTrue(submitted)

        self.assertFalse(await transport.close(timeout_sec=0.01))
        for task in (first, second):
            with self.assertRaises(SpotTransportClosedError):
                await task
        self.assertEqual(connection_count, 1)
        diagnostics = transport.diagnostics()
        second_events = [
            event
            for event in diagnostics["source_port_recent_request_events"]
            if event["correlation_id"]
            == "transport:44444444444444444444444444444444"
        ]
        self.assertEqual(
            [event["state"] for event in second_events],
            ["submitted", "shutdown_cancelled"],
        )
        self.assertEqual(
            second_events[-1]["exception_class"],
            "SpotTransportClosedError",
        )
        self.assertIn(
            second_events[-1],
            diagnostics["source_port_recent_request_failure_events"],
        )

        release_response.set()
        for _attempt in range(100):
            if await transport.close(timeout_sec=1.0):
                break
            await asyncio.sleep(0.01)
        else:
            self.fail("daemon SPOT worker did not exit after sync request release")

    def test_single_close_timeout_does_not_block_process_exit(self) -> None:
        script = textwrap.dedent(
            """
            import asyncio
            import socket
            import threading

            from backend.FacilityData.drivers.spot_http_transport import (
                SpotHttpRequest,
                SpotHttpTransport,
                SpotRequestKind,
                SpotTransportClosedError,
            )
            from backend.FacilityData.drivers.spot_port_quarantine import (
                SourcePortLeasePool,
            )

            class GuardFactory:
                supported = True

                def occupied_ports(self):
                    return set()  # Single blocked request; no port is reused.

                def create_guard(self, local_host, port=0):
                    guard = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
                    guard.bind((local_host, port))
                    return guard, int(guard.getsockname()[1])

            class BlockingConnection:
                sock = None

                def __init__(self, started):
                    self.started = started
                    self.never = threading.Event()

                def connect(self):
                    pass

                def request(self, method, url, body, headers):
                    pass

                def getresponse(self):
                    self.started.set()
                    self.never.wait()

                def close(self):
                    pass

            async def main():
                started = threading.Event()
                pool = SourcePortLeasePool(
                    capacity=1,
                    quarantine_seconds=75.0,
                    acquire_timeout_seconds=0.1,
                    socket_factory=GuardFactory(),
                )
                transport = SpotHttpTransport(
                    pool=pool,
                    connection_factory=lambda *_args: BlockingConnection(started),
                )
                transport.start()
                request_task = asyncio.create_task(
                    asyncio.to_thread(
                        transport.request_sync,
                        SpotHttpRequest(
                            kind=SpotRequestKind.IMAGE,
                            method="GET",
                            url="http://spot.local/image.jpg",
                            headers={},
                            body=None,
                            connect_timeout_sec=1.0,
                            read_timeout_sec=1.0,
                        ),
                    )
                )
                if not await asyncio.to_thread(started.wait, 1.0):
                    raise RuntimeError("worker did not start")
                drained = await transport.close(timeout_sec=0.05)
                try:
                    await request_task
                except SpotTransportClosedError:
                    pass
                else:
                    raise RuntimeError("timed-out request was not failed")
                print(f"drained={drained}; active={transport.active}")

            asyncio.run(main())
            """
        )
        completed = subprocess.run(
            [sys.executable, "-c", script],
            cwd=Path(__file__).resolve().parents[2],
            capture_output=True,
            text=True,
            timeout=3.0,
            check=False,
        )

        self.assertEqual(completed.returncode, 0, completed.stderr)
        self.assertEqual(completed.stdout.strip(), "drained=False; active=False")

    async def test_shutdown_rejects_new_requests(self) -> None:
        transport = SpotHttpTransport(pool=self.make_pool())
        transport.start()
        self.assertTrue(await transport.close())

        with self.assertRaises(SpotTransportClosedError):
            await transport.request(_request())


if __name__ == "__main__":
    unittest.main()
