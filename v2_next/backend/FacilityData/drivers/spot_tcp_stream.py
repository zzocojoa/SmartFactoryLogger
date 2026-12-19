"""Read the opt-in SPOT live JPEG stream without holding the HTTP device gate."""

import asyncio
import time
from dataclasses import dataclass

from backend.FacilityData.drivers.spot_http_transport import HARD_MAX_RESPONSE_BYTES

_CONNECT_TIMEOUT_SEC = 1.0
_FRAME_TIMEOUT_SEC = 0.350
_RETRY_SEC = 0.5
_HEADER_LIMIT = 4096
_MAX_JPEG_BYTES = min(HARD_MAX_RESPONSE_BYTES, 1024 * 1024)
_PORT = 8000


@dataclass(frozen=True)
class SpotTcpFrame:
    jpeg: bytes
    received_epoch: float
    received_mono: float
    connection: object


async def _read_jpeg(reader: asyncio.StreamReader) -> bytes:
    preamble_size = 0
    for _ in range(16):
        line = await reader.readline()
        preamble_size += len(line)
        if preamble_size > _HEADER_LIMIT or not line.endswith(b"\r\n"):
            raise ValueError("SPOT stream preamble limit")
        if line == b"--boundary\r\n":
            break
    else:
        raise ValueError("SPOT stream boundary")
    header_size = 0
    fields: dict[bytes, bytes] = {}
    for _ in range(16):
        line = await reader.readline()
        header_size += len(line)
        if header_size > _HEADER_LIMIT or not line.endswith(b"\r\n"):
            raise ValueError("SPOT stream header limit")
        if line == b"\r\n":
            break
        key, separator, value = line[:-2].partition(b":")
        key = key.lower()
        if not key or not separator or key in fields:
            raise ValueError("SPOT stream header")
        fields[key] = value.strip()
    else:
        raise ValueError("SPOT stream missing header terminator")
    length = fields.get(b"content-length", b"")
    if fields.get(b"content-type", b"").lower() != b"image/jpeg" or not length.isdigit() or len(length) > 8:
        raise ValueError("SPOT stream body metadata")
    byte_count = int(length)
    if not 4 <= byte_count <= _MAX_JPEG_BYTES:
        raise ValueError("SPOT stream body size")
    jpeg = await reader.readexactly(byte_count)
    if not jpeg.startswith(b"\xff\xd8") or not jpeg.endswith(b"\xff\xd9"):
        raise ValueError("SPOT stream JPEG markers")
    return jpeg


class SpotTcpStream:
    def __init__(self, host: str):
        self.host = host
        self._latest: SpotTcpFrame | None = None
        self._closing = False
        self._task = asyncio.create_task(self._read(), name="spot-tcp-video")

    def latest(self) -> SpotTcpFrame | None:
        frame = self._latest
        if frame is not None and 0 <= time.monotonic() - frame.received_mono < _FRAME_TIMEOUT_SEC:
            return frame
        return None

    async def close(self) -> None:
        if not self._closing:
            self._closing = True
            self._latest = None
            self._task.cancel()
        await asyncio.gather(self._task, return_exceptions=True)

    async def _read(self) -> None:
        while not self._closing:
            writer = None
            try:
                async with asyncio.timeout(_CONNECT_TIMEOUT_SEC):
                    reader, writer = await asyncio.open_connection(self.host, _PORT, limit=_HEADER_LIMIT)
                connection = object()
                while not self._closing:
                    async with asyncio.timeout(_FRAME_TIMEOUT_SEC):
                        jpeg = await _read_jpeg(reader)
                    if not self._closing:
                        self._latest = SpotTcpFrame(jpeg, time.time(), time.monotonic(), connection)
            except (OSError, EOFError, TimeoutError, ValueError):
                # A missing or malformed frame invalidates this connection's
                # last image before the HTTP path handles the next request.
                pass
            finally:
                self._latest = None
                if writer is not None:
                    writer.close()
                    try:
                        async with asyncio.timeout(_RETRY_SEC):
                            await writer.wait_closed()
                    except (OSError, TimeoutError):
                        pass
            if not self._closing:
                await asyncio.sleep(_RETRY_SEC)
