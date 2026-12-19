import asyncio
from contextlib import suppress
from types import SimpleNamespace
import unittest
from unittest.mock import AsyncMock, patch

from backend.FacilityData.drivers import spot_api, spot_tcp_stream


PACKET = b"--boundary\r\nContent-Type: image/jpeg\r\nContent-Length: 4\r\n\r\n\xff\xd8\xff\xd9\r\n"


class SpotTcpStreamTests(unittest.IsolatedAsyncioTestCase):
    @staticmethod
    def reader(data: bytes):
        reader = asyncio.StreamReader(limit=4096)
        reader.feed_data(data)
        reader.feed_eof()
        return reader

    async def test_frame_bounds_reject_invalid_content(self):
        self.assertEqual(await spot_tcp_stream._read_jpeg(self.reader(PACKET)), b"\xff\xd8\xff\xd9")
        for packet in (
            PACKET.replace(b"Length: 4", b"Length: 1048580"),
            PACKET.replace(b"Length: 4", b"Length: 4\r\nContent-Length: 4"),
            PACKET.replace(b"image/jpeg", b"text/html"),
            PACKET.replace(b"\xff\xd9", b"XX"),
        ):
            with self.subTest(packet=packet):
                with self.assertRaises(ValueError):
                    await spot_tcp_stream._read_jpeg(self.reader(packet))
        with self.assertRaises(asyncio.IncompleteReadError):
            await spot_tcp_stream._read_jpeg(self.reader(PACKET[:-3]))

    async def test_close_discards_frame_and_reaps_silent_connection(self):
        closed = asyncio.Event()
        attempts = 0
        async def peer(reader, writer):
            nonlocal attempts
            attempts += 1
            try:
                writer.write(PACKET)
                await writer.drain()
                await reader.read(1)
            finally:
                writer.close()
                with suppress(OSError):
                    await writer.wait_closed()
                closed.set()
        server=await asyncio.start_server(peer,"127.0.0.1",0)
        async with server:
            with patch.object(spot_tcp_stream,"_PORT",server.sockets[0].getsockname()[1]):
                stream=spot_tcp_stream.SpotTcpStream("127.0.0.1")
                try:
                    async with asyncio.timeout(2):
                        while stream.latest() is None:
                            await asyncio.sleep(.01)
                    await stream.close()
                    await asyncio.wait_for(closed.wait(),1)
                    await asyncio.sleep(.55)
                    self.assertIsNone(stream.latest())
                    self.assertEqual(attempts,1)
                finally:
                    await stream.close()

    async def test_connection_token_rejects_old_cached_image(self):
        old, new = object(), object()
        entry=spot_api._SpotImageCacheEntry(b"jpeg",10,10,0,stream_connection=old)
        self.assertFalse(spot_api._spot_image_connection_current(entry,None))
        self.assertFalse(spot_api._spot_image_connection_current(entry,spot_tcp_stream.SpotTcpFrame(b"new",11,11,new)))
        self.assertTrue(spot_api._spot_image_connection_current(entry,spot_tcp_stream.SpotTcpFrame(b"old",11,11,old)))

    def test_live_fallback_expires_when_next_http_request_is_allowed(self):
        url = "http://127.0.0.1/image.jpg"
        entry = spot_api._SpotImageCacheEntry(b"jpeg", 10.1, 10.1, 100, image_url=url, http_dispatched_mono=10.0)
        stream = SimpleNamespace(host="127.0.0.1", latest=lambda: None)
        with (
            patch.object(spot_api, "_img_tcp_stream", stream),
            patch.object(spot_api, "_spot_image_cache_ttl_sec", return_value=.3125),
        ):
            self.assertTrue(spot_api._is_spot_image_cache_fresh(entry, profile="operator_live", now_monotonic=10.30))
            self.assertFalse(spot_api._is_spot_image_cache_fresh(entry, profile="operator_live", now_monotonic=10.3125))
            self.assertFalse(spot_api._is_spot_image_cache_fresh(entry, profile="operator_live", now_monotonic=10.05))
            self.assertTrue(spot_api._is_spot_image_cache_fresh(entry, profile="snapshot", now_monotonic=10.32))
            stream.latest = lambda: spot_tcp_stream.SpotTcpFrame(b"tcp", 10.2, 10.2, object())
            self.assertFalse(spot_api._is_spot_image_cache_fresh(entry, profile="operator_live", now_monotonic=10.2))
            with patch.object(spot_api, "_img_tcp_stream", None):
                self.assertTrue(spot_api._is_spot_image_cache_fresh(entry, profile="operator_live", now_monotonic=10.32))

    def test_silent_stream_frame_expires_before_connection_budget(self):
        frame = spot_tcp_stream.SpotTcpFrame(b"jpeg", 10, 10, object())
        stream = SimpleNamespace(_latest=frame)
        with patch.object(spot_tcp_stream.time, "monotonic", return_value=10.340):
            self.assertIs(spot_tcp_stream.SpotTcpStream.latest(stream), frame)
        with patch.object(spot_tcp_stream.time, "monotonic", return_value=10.360):
            self.assertIsNone(spot_tcp_stream.SpotTcpStream.latest(stream))

    async def test_image_finishing_after_disconnect_retries_through_http(self):
        url="http://127.0.0.1/image.jpg"
        old=spot_api._SpotImageCacheEntry(b"old",10,10,0,image_url=url,stream_connection=object())
        fallback=spot_api._SpotImageCacheEntry(b"http",11,11,1,image_url=url)
        refresh=AsyncMock(side_effect=[old,fallback])
        with (
            patch.object(spot_api,"_img_tcp_stream",None),
            patch.object(spot_api,"_img_cache_entry",None),
            patch.object(spot_api,"_img_refresh_task",None),
            patch.object(spot_api,"_img_accepting_requests",True),
            patch.object(spot_api,"_storage_pressure_monitor",None),
            patch.object(spot_api,"_resolve_spot_image_url",return_value=url),
            patch.object(spot_api,"_refresh_spot_image_cache",refresh),
        ):
            image,metadata=await spot_api.fetch_image_async("operator_live")
        self.assertEqual(image,b"http")
        self.assertEqual(metadata["image_transport"],"http")
        self.assertEqual(refresh.await_count,2)

    async def test_tcp_closed_while_connecting_cannot_retry(self):
        started = asyncio.Event()
        closed = asyncio.Event()
        attempts=0
        async def connect(*args,**kwargs):
            nonlocal attempts
            attempts+=1
            started.set()
            try:
                await asyncio.Future()
            finally:
                closed.set()
        with patch.object(spot_tcp_stream.asyncio,"open_connection",connect):
            stream=spot_tcp_stream.SpotTcpStream("127.0.0.1")
            await asyncio.wait_for(started.wait(),1)
            await stream.close()
            self.assertTrue(closed.is_set())
            self.assertEqual(attempts,1)
            self.assertIsNone(stream.latest())
