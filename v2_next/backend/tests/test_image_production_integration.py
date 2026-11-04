"""Actual lifecycle acquisition-evidence wiring; isolated synthetic inputs only."""
import asyncio
from contextlib import ExitStack
import csv
import gc
import hashlib
import io
import json
from pathlib import Path
import socket
import tempfile
import threading
import unittest
import weakref
from unittest.mock import AsyncMock, patch

from PIL import Image
from backend.FacilityData.drivers import spot_api as spot


class ImageProductionIntegrationTests(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        self.stack = ExitStack()
        self.addCleanup(self.stack.close)
        self.root = Path(self.stack.enter_context(tempfile.TemporaryDirectory()))
        self.releases = []
        for name, value in {
            'LOG_PATH': str(self.root), 'SPOT_OBSERVATION_FACT_ENABLED': False,
            'SPOT_IMAGE_CAPTURE_ENABLED': False, 'SPOT_IMAGE_CAPTURE_MODE': 'off',
            'SPOT_IMAGE_CAPTURE_PATH': 'images', 'SPOT_IMAGE_CAPTURE_MIN_INTERVAL_SEC': 0.,
            'SPOT_IMAGE_CAPTURE_LINK_TO_OBSERVATION': False,
        }.items():
            self.stack.enter_context(patch.object(spot.config, name, value))
        for name, value in {
            '_spot_temperature_production': None, '_spot_poll_task': None, '_spot_poll_running': False,
            '_spot_diagnostics_task': None, '_internal_temperature_task': None,
            '_spot_journal_initialization_task': None, '_storage_pressure_monitor': None,
            '_spot_diagnostic_journal_shutdown_started': False, '_spot_diagnostic_journal': None,
            '_img_capture_preparation_task': None, '_img_refresh_task': None,
            '_img_refresh_success_count': 0, '_img_upstream_request_count': 0, '_img_cache_entry': None,
            '_spot_shutdown_task_states': {},
        }.items():
            self.stack.enter_context(patch.object(spot, name, value))
        # Added by the production integration; creating this one test-local
        # slot on the old driver lets the pre-integration RED reach startup.
        self.stack.enter_context(patch.object(spot, '_spot_image_production', None, create=True))
        spot._reset_spot_image_capture_state_for_tests()
        self.stack.enter_context(patch.object(spot, '_initialize_spot_journal_for_start', AsyncMock()))
        self.stack.enter_context(patch.object(spot, '_activate_spot_image_storage'))
        self.stack.enter_context(patch.object(spot, '_start_spot_http_transport'))
        self.stack.enter_context(patch.object(spot, '_stop_spot_http_transport', AsyncMock(return_value=True)))
        self.real_stop_image_refresh = spot._stop_spot_image_refresh_for_shutdown
        self.stack.enter_context(patch.object(spot, '_stop_spot_image_refresh_for_shutdown', AsyncMock(return_value=True)))

        async def idle_poll():
            await asyncio.Event().wait()

        self.stack.enter_context(patch.object(spot, '_spot_poll_loop', idle_poll))
        self.guards = [self.stack.enter_context(patch.object(
            socket.socket, name, side_effect=AssertionError('real socket forbidden')))
            for name in ('connect', 'connect_ex', 'sendto')]

    async def asyncTearDown(self):
        for release in self.releases:
            release.set()
        await self.real_stop_image_refresh(3)
        await spot._stop_spot_poll_loop()
        spot.begin_spot_image_capture_shutdown()
        spot._SPOT_IMAGE_CAPTURE_ENQUEUE_DISABLED.set()
        self.assertTrue(await asyncio.to_thread(spot.stop_spot_image_capture_writer, 3))
        temperature = spot._spot_temperature_production
        if temperature is not None:
            self.assertTrue(temperature.snapshot()['released'])
        image = spot._spot_image_production
        if image is not None:
            if getattr(self, 'expected_failed_image_scope', None) is image:
                self.assertFalse(image.snapshot()['released'])
                self.assertFalse(image.snapshot()['writer_alive'])
                self.assertTrue(image.snapshot()['writer_failed'])
            else:
                self.assertTrue(image.snapshot()['released'])
        self.assertEqual(sum(guard.call_count for guard in self.guards), 0)

    @staticmethod
    def records(recorder):
        return [json.loads(line) for file in sorted(recorder.trace_root.glob('*.trace.jsonl'))
                for line in file.read_text(encoding='utf-8').splitlines() if line]

    def synthetic_image(self):
        buffer = io.BytesIO()
        Image.new('RGB', (2, 2), (10, 20, 30)).save(buffer, format='JPEG')
        body = buffer.getvalue()
        self.stack.enter_context(patch.object(spot, '_get_http_client', return_value=None))
        self.stack.enter_context(patch.object(spot, '_request_spot_image', AsyncMock(return_value=body)))
        return body

    async def test_cancelled_waiter_does_not_relabel_or_abandon_native_preparation(self):
        self.synthetic_image()
        spot.config.SPOT_IMAGE_CAPTURE_ENABLED = True
        spot.config.SPOT_IMAGE_CAPTURE_MODE = 'all'
        await spot._start_spot_poll_loop()
        recorder = spot._spot_image_production
        entered, release = threading.Event(), threading.Event()
        self.releases.append(release)
        enqueue = spot._enqueue_bound_spot_image_capture

        def held(binding):
            entered.set()
            if not release.wait(5):
                raise AssertionError('native preparation barrier was not released')
            return enqueue(binding)

        with patch.object(spot, '_enqueue_bound_spot_image_capture', held):
            refresh = asyncio.create_task(spot._refresh_spot_image_cache('http://image-boundary.invalid/image.jpg'))
            spot._img_refresh_task = refresh
            self.assertTrue(await asyncio.to_thread(entered.wait, 3))
            capture_id = spot._img_cache_entry.capture_id
            preparation = spot._img_capture_preparation_task
            refresh.cancel()
            with self.assertRaises(asyncio.CancelledError):
                await refresh
            self.assertEqual(recorder.snapshot()['pending_disposition_count'], 1)
            self.assertFalse(await self.real_stop_image_refresh(.02))
            with patch.object(spot, '_stop_spot_image_refresh_for_shutdown', AsyncMock(return_value=False)):
                self.assertFalse(await spot._stop_spot_poll_loop())
            self.assertFalse(recorder.snapshot()['production_closed'])
            release.set()
            admission = await asyncio.wait_for(asyncio.shield(preparation), 3)
            self.assertEqual((admission.status, admission.capture_id), ('ACCEPTED', capture_id))
            self.assertEqual(recorder.snapshot()['accepted_count'], 1)
        self.assertTrue(await self.real_stop_image_refresh(3))
        self.assertTrue(await spot._stop_spot_poll_loop())
        state = recorder.snapshot()
        self.assertEqual((state['produced_count'], state['excluded_count'], state['rejected_count']), (1, 0, 0))
        self.assertTrue(state['released'] and state['terminal_evidence_committed'])

    async def test_identity_trace_refusal_preserves_live_cache_and_truthful_incomplete_evidence(self):
        self.synthetic_image()
        spot.config.SPOT_IMAGE_CAPTURE_ENABLED = True
        spot.config.SPOT_IMAGE_CAPTURE_MODE = 'all'
        await spot._start_spot_poll_loop()
        recorder = spot._spot_image_production
        append = recorder._trace.append
        with patch.object(recorder._trace, 'append', side_effect=lambda row:
                          None if row.get('kind') == 'image_acquisition' else append(row)):
            entry = await spot._refresh_spot_image_cache('http://image-boundary.invalid/image.jpg')
        self.assertEqual(spot._img_cache_entry.capture_id, entry.capture_id)
        self.assertEqual(spot.get_spot_image_capture_shutdown_status()['enqueued_count'], 0)
        self.assertFalse(await spot._stop_spot_poll_loop())
        state = recorder.snapshot()
        self.assertEqual((state['produced_count'], state['rejected_count'], state['identity_detail_missing_count']), (1, 1, 1))
        self.assertTrue(state['released'] and state['terminal_evidence_committed'] and state['details_incomplete'])
        self.assertFalse(state['evidence_complete'])

    async def test_public_cache_reads_and_failed_http_do_not_invent_acquisitions(self):
        self.synthetic_image()
        self.stack.enter_context(patch.object(spot, '_resolve_spot_image_url', return_value='http://image-boundary.invalid/image.jpg'))
        self.stack.enter_context(patch.object(spot, '_spot_image_request_storage_suppressed', return_value=False))
        await spot._start_spot_poll_loop()
        recorder = spot._spot_image_production
        first, first_metadata = await spot.fetch_image_async()
        cache_entry = spot._img_cache_entry
        original_id = cache_entry.capture_id
        second, second_metadata = await spot.fetch_image_async()
        self.assertEqual(first, second)
        self.assertEqual(spot._img_refresh_success_count, 1)
        self.assertEqual(spot._img_upstream_request_count, 1)
        self.assertEqual(recorder.snapshot()['produced_count'], 1)
        self.assertIs(spot._img_cache_entry, cache_entry)
        self.assertEqual(spot._img_cache_entry.capture_id, original_id)
        self.assertEqual(first_metadata['captured_at'], second_metadata['captured_at'])
        self.assertEqual(second_metadata['source'], 'cache')
        error = spot.SpotImageFetchError('upstream-error', 'controlled HTTP failure',
                                        image_url='http://image-boundary.invalid/image.jpg', upstream_status=503)
        with patch.object(spot, '_request_spot_image', AsyncMock(side_effect=error)):
            with self.assertRaises(spot.SpotImageFetchError):
                await spot._refresh_spot_image_cache('http://image-boundary.invalid/image.jpg')
        self.assertEqual(spot._img_upstream_request_count, 2)
        self.assertEqual(spot._img_refresh_success_count, 1)
        self.assertEqual(recorder.snapshot()['produced_count'], 1)
        self.assertTrue(await spot._stop_spot_poll_loop())

    async def test_bound_preparation_retains_original_destination_after_config_changes(self):
        self.synthetic_image()
        spot.config.SPOT_IMAGE_CAPTURE_ENABLED = True
        spot.config.SPOT_IMAGE_CAPTURE_MODE = 'all'
        await spot._start_spot_poll_loop()
        recorder = spot._spot_image_production
        entered, release = threading.Event(), threading.Event()
        self.releases.append(release)
        enqueue = spot._enqueue_bound_spot_image_capture
        selected = []

        def held(binding):
            selected.append(binding.stage)
            entered.set()
            if not release.wait(5):
                raise AssertionError('configuration barrier was not released')
            return enqueue(binding)

        with patch.object(spot, '_enqueue_bound_spot_image_capture', held):
            first = asyncio.create_task(spot._refresh_spot_image_cache('http://image-boundary.invalid/image.jpg'))
            spot._img_refresh_task = first
            self.assertTrue(await asyncio.to_thread(entered.wait, 3))
            with spot.config.PERSISTENCE_CONFIG_LOCK:
                spot.config.LOG_PATH = str(self.root/'next')
            release.set()
            first_entry = await first
        spot._img_refresh_task = None
        second_entry = await spot._refresh_spot_image_cache('http://image-boundary.invalid/image.jpg')
        self.assertTrue(await asyncio.to_thread(spot.flush_spot_image_capture_queue, 3))
        self.assertTrue(await spot._stop_spot_poll_loop())
        records = self.records(recorder)
        bindings = [row for row in records if row.get('kind') == 'image_admission_binding']
        self.assertEqual([row['capture_id'] for row in bindings], [first_entry.capture_id, second_entry.capture_id])
        self.assertEqual(bindings[0]['config_generation'], selected[0].config_generation)
        self.assertEqual(bindings[0]['destinations'], [list(item) for item in selected[0].destinations])
        self.assertNotEqual(bindings[0]['config_generation'], bindings[1]['config_generation'])
        self.assertNotEqual(bindings[0]['destinations'], bindings[1]['destinations'])
        self.assertEqual(recorder.trace_root.parents[2], self.root)
        for folder, capture_id in [(self.root, first_entry.capture_id), (self.root/'next', second_entry.capture_id)]:
            with (folder/'spot_image_fact.csv').open(encoding='utf-8-sig', newline='') as handle:
                rows = list(csv.DictReader(handle))
            self.assertEqual([row['spot_image_capture_id'] for row in rows], [capture_id])

    async def test_native_rejection_after_retained_binding_is_not_data_acceptance(self):
        self.synthetic_image()
        spot.config.SPOT_IMAGE_CAPTURE_ENABLED = True
        spot.config.SPOT_IMAGE_CAPTURE_MODE = 'all'
        await spot._start_spot_poll_loop()
        recorder = spot._spot_image_production
        entered, release = threading.Event(), threading.Event()
        self.releases.append(release)
        enqueue = spot._enqueue_bound_spot_image_capture

        def held(binding):
            entered.set()
            if not release.wait(5):
                raise AssertionError('late rejection barrier was not released')
            return enqueue(binding)

        with patch.object(spot, '_enqueue_bound_spot_image_capture', held):
            refresh = asyncio.create_task(spot._refresh_spot_image_cache('http://image-boundary.invalid/image.jpg'))
            spot._img_refresh_task = refresh
            self.assertTrue(await asyncio.to_thread(entered.wait, 3))
            spot._SPOT_IMAGE_CAPTURE_ENQUEUE_DISABLED.set()
            release.set()
            entry = await refresh
        self.assertFalse(await spot._stop_spot_poll_loop())
        self.assertEqual((recorder.snapshot()['produced_count'], recorder.snapshot()['accepted_count'],
                          recorder.snapshot()['rejected_count']), (1, 0, 1))
        self.assertTrue(recorder.snapshot()['evidence_complete'])
        records = self.records(recorder)
        binding, = [row for row in records if row.get('kind') == 'image_admission_binding']
        self.assertEqual(binding['capture_id'], entry.capture_id)
        outcome, = [row for row in records if row.get('kind') == 'image_disposition_range']
        self.assertEqual((outcome['status'], outcome['reason']), ('REJECTED_CLOSED', 'persistence_closed'))
        self.assertEqual(spot.get_spot_image_capture_shutdown_status()['enqueued_count'], 0)
        self.assertFalse(list(self.root.rglob('*.jpg')))

    async def test_failed_image_trace_start_keeps_live_cache_and_blocks_replacement(self):
        self.synthetic_image()
        spot.config.SPOT_IMAGE_CAPTURE_ENABLED = True
        spot.config.SPOT_IMAGE_CAPTURE_MODE = 'all'
        start = threading.Thread.start

        def fail_image(thread):
            if thread.name == 'SPOT-ImageTrace':
                raise RuntimeError('injected image trace start failure')
            return start(thread)

        with patch.object(threading.Thread, 'start', fail_image):
            await spot._start_spot_poll_loop()
        recorder = spot._spot_image_production
        self.expected_failed_image_scope = recorder
        entry = await spot._refresh_spot_image_cache('http://image-boundary.invalid/image.jpg')
        self.assertEqual(spot._img_cache_entry.capture_id, entry.capture_id)
        self.assertFalse(await spot._stop_spot_poll_loop())
        state = recorder.snapshot()
        self.assertEqual((state['produced_count'], state['rejected_count']), (1, 1))
        self.assertFalse(state['evidence_complete'] or state['terminal_evidence_committed'] or state['released'])
        with self.assertRaisesRegex(RuntimeError, 'image production evidence shutdown is incomplete'):
            await spot._start_spot_poll_loop()
        self.assertIs(spot._spot_image_production, recorder)

    async def test_completed_preparation_task_does_not_retain_closed_run_via_context(self):
        self.synthetic_image()
        spot.config.SPOT_IMAGE_CAPTURE_ENABLED = True
        spot.config.SPOT_IMAGE_CAPTURE_MODE = 'all'
        await spot._start_spot_poll_loop()
        entered, release = threading.Event(), threading.Event()
        self.releases.append(release)
        enqueue = spot._enqueue_bound_spot_image_capture

        def held(binding):
            entered.set()
            if not release.wait(5):
                raise AssertionError('retention barrier was not released')
            return enqueue(binding)

        with patch.object(spot, '_enqueue_bound_spot_image_capture', held):
            refresh = asyncio.create_task(spot._refresh_spot_image_cache('http://image-boundary.invalid/image.jpg'))
            spot._img_refresh_task = refresh
            self.assertTrue(await asyncio.to_thread(entered.wait, 3))
            preparation = spot._img_capture_preparation_task
            release.set()
            await refresh
        self.assertTrue(preparation.done())
        self.assertTrue(await self.real_stop_image_refresh(3))
        self.assertTrue(await spot._stop_spot_poll_loop())
        previous = weakref.ref(spot._spot_image_production)
        spot._spot_image_production = None
        gc.collect()
        self.assertIsNone(previous(), 'a completed preparation Task context retained the entire closed recorder')
        self.assertTrue(preparation.done())

    async def test_actual_seven_acquisitions_policy_exclusions_closed_and_retry_keep_original_ids(self):
        buffer = io.BytesIO()
        Image.new('RGB', (2, 2), (10, 20, 30)).save(buffer, format='JPEG')
        body = buffer.getvalue()
        self.stack.enter_context(patch.object(spot, '_get_http_client', return_value=None))
        self.stack.enter_context(patch.object(spot, '_request_spot_image', AsyncMock(return_value=body)))
        await spot._start_spot_poll_loop()
        recorder = spot._spot_image_production
        captures = []

        async def acquire():
            entry = await spot._refresh_spot_image_cache('http://image-boundary.invalid/image.jpg')
            captures.append(entry.capture_id)

        await acquire()
        spot.config.SPOT_IMAGE_CAPTURE_ENABLED = True
        spot.config.SPOT_IMAGE_CAPTURE_MODE = 'all'
        await acquire()
        await acquire()
        self.assertTrue(await asyncio.to_thread(spot.flush_spot_image_capture_queue, 3))
        spot.config.SPOT_IMAGE_CAPTURE_MODE = 'interval'
        spot.config.SPOT_IMAGE_CAPTURE_MIN_INTERVAL_SEC = 300.
        await acquire()
        spot.config.SPOT_IMAGE_CAPTURE_MODE = 'event'
        await acquire()
        spot.config.SPOT_IMAGE_CAPTURE_MODE = 'all'
        spot.config.SPOT_IMAGE_CAPTURE_MIN_INTERVAL_SEC = 0.
        writer = spot._spot_image_capture_writer
        write = writer.write_capture
        attempts = []

        def fail_once(**kwargs):
            attempts.append(kwargs['capture_id'])
            if len(attempts) == 1:
                raise OSError('one controlled publication failure')
            return write(**kwargs)

        with patch.object(writer, 'write_capture', fail_once):
            await acquire()
            deadline = asyncio.get_running_loop().time()+5
            while spot.get_spot_image_capture_shutdown_status()['recovered_count'] != 1:
                self.assertLess(asyncio.get_running_loop().time(), deadline)
                await asyncio.sleep(.01)
        spot._SPOT_IMAGE_CAPTURE_ENQUEUE_DISABLED.set()
        await acquire()
        self.assertFalse(await spot._stop_spot_poll_loop(), 'known data rejection must still fail shutdown')
        self.assertTrue(await asyncio.to_thread(spot.flush_spot_image_capture_queue, 3))
        self.assertEqual(len(set(captures)), 7)
        self.assertEqual(spot._img_refresh_success_count, 7)
        self.assertEqual(spot._img_upstream_request_count, 7)
        self.assertEqual(attempts, [captures[5], captures[5]])
        records = self.records(recorder)
        actual_ids = [row['capture_id'] for row in records if row.get('kind') == 'image_acquisition']
        self.assertEqual(actual_ids, captures)
        dispositions = {sequence: (row['status'], row['reason']) for row in records
                        if row.get('kind') == 'image_disposition_range'
                        for sequence in range(row['first_producer_seq'], row['last_producer_seq']+1)}
        self.assertEqual(dispositions, {1: ('DISABLED', 'capture_disabled'),
                                       4: ('DISABLED', 'policy_skipped_interval'),
                                       5: ('DISABLED', 'policy_skipped_mode'),
                                       7: ('REJECTED_CLOSED', 'persistence_closed')})
        state = recorder.snapshot()
        self.assertEqual([state[key] for key in ('produced_count', 'accepted_count', 'excluded_count', 'rejected_count')],
                         [7, 3, 3, 1])
        self.assertTrue(state['evidence_complete'] and state['terminal_evidence_committed'] and state['released'])
        self.assertEqual(state['data_integrity_status'], 'NOT_EVALUATED')
        with (self.root/'spot_image_fact.csv').open(encoding='utf-8-sig', newline='') as handle:
            rows = list(csv.DictReader(handle))
        self.assertEqual([row['spot_image_capture_id'] for row in rows], [captures[i] for i in (1, 2, 5)])
        images = list((self.root/'images').rglob('*.jpg'))
        self.assertEqual(len(images), 3)
        self.assertTrue(all(hashlib.sha256(file.read_bytes()).digest() == hashlib.sha256(body).digest() for file in images))

    async def test_official_start_installs_independent_image_run_even_when_capture_disabled(self):
        await spot._start_spot_poll_loop()
        recorder = spot._spot_image_production
        self.assertIsNotNone(recorder, 'Actual lifecycle did not install the image acquisition evidence owner')
        state = recorder.snapshot()
        self.assertEqual(state['produced_count'], 0)
        self.assertEqual(recorder.trace_root.parents[2], self.root)
        self.assertEqual(state['trace_generation_scope'], 'image_run_trace_anchor')
        self.assertFalse(state['released'])
        await spot._stop_spot_poll_loop()
        state = recorder.snapshot()
        self.assertTrue(state['terminal_evidence_committed'] and state['evidence_complete'] and state['released'])


if __name__ == '__main__':
    unittest.main()
