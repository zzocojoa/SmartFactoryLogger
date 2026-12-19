"""Actual lifecycle acquisition-evidence wiring; isolated synthetic inputs only."""
import asyncio
from contextlib import ExitStack
import csv
import gc
import hashlib
import io
import json
import os
from pathlib import Path
from shutil import copy2, copytree
import socket
import tempfile
import threading
import time
import unittest
import weakref
from unittest.mock import AsyncMock, patch

from PIL import Image
from backend.FacilityData.drivers import spot_api as spot
from backend.FacilityData import spot_image_fact


class ImageProductionIntegrationTests(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        self.stack = ExitStack()
        self.addCleanup(self.stack.close)
        self.root = Path(self.stack.enter_context(tempfile.TemporaryDirectory())).resolve()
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
        native_stopped = await asyncio.to_thread(spot.stop_spot_image_capture_writer, 3)
        if getattr(self, 'expected_native_stop_incomplete', False):
            self.assertFalse(native_stopped)
            self.assertFalse(spot._spot_image_capture_thread.is_alive())
        else:
            self.assertTrue(native_stopped)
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
        if getattr(self, 'expected_native_stop_incomplete', False):
            # Only fixture cleanup discards a manually unresolved queue after
            # assertions; product startup/stop never clears the failure latch.
            spot._reset_spot_image_capture_state_for_tests()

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

        from scripts.validate_spot_image_files import ImageOutputLocation, audit_image_outputs

        audit_root = Path(self.stack.enter_context(tempfile.TemporaryDirectory()))
        traces = sorted(recorder.trace_root.glob('*.trace.jsonl'))
        copied_roots = [audit_root / name for name in ('first-copy', 'second-copy')]
        locations = []

        for original, copied in zip((self.root, self.root / 'next'), copied_roots, strict=True):
            copied.mkdir()
            copy2(original / 'spot_image_fact.csv', copied / 'spot_image_fact.csv')
            copytree(original / 'images', copied / 'images')
            locations.append(ImageOutputLocation(str(original / 'spot_image_fact.csv'), copied / 'spot_image_fact.csv',
                                                 str(original / 'images'), copied / 'images'))

        inputs = [*traces, *(file for folder in copied_roots for file in folder.rglob('*') if file.is_file())]
        before = {path: hashlib.sha256(path.read_bytes()).hexdigest() for path in inputs}
        verified = audit_image_outputs(locations, audit_root / 'verified', trace_paths=traces)
        self.assertEqual(verified['status'], 'PASS', verified)
        self.assertEqual(verified['image_output_coverage_status'], 'VERIFIED')
        self.assertEqual(verified['trace_matched_fact_rows'], 2)
        self.assertEqual(verified['checked_file_count'], 2)

        missing = audit_image_outputs(locations[:1], audit_root / 'omitted', trace_paths=traces)
        self.assertIn('missing_image_fact_destination', missing['issue_counts'])
        self.assertEqual(missing['status'], 'FAIL')

        swapped = [ImageOutputLocation(original.original_fact, copied.fact_path, original.original_capture_root, copied.capture_root)
                   for original, copied in zip(locations, reversed(locations), strict=True)]
        moved = audit_image_outputs(swapped, audit_root / 'swapped', trace_paths=traces)
        self.assertIn('image_fact_destination_mismatch', moved['issue_counts'])
        self.assertEqual(moved['status'], 'FAIL')

        wrong_root = ImageOutputLocation(locations[0].original_fact, locations[0].fact_path,
                                         str(self.root / 'another' / 'images'), locations[0].capture_root)
        misbound = audit_image_outputs([wrong_root, locations[1]], audit_root / 'wrong-root', trace_paths=traces)
        self.assertIn('image_jpeg_destination_mismatch', misbound['issue_counts'])
        self.assertEqual(misbound['status'], 'FAIL')
        self.assertEqual({path: hashlib.sha256(path.read_bytes()).hexdigest() for path in inputs}, before)

    async def test_closed_segments_share_logical_trace_key_on_a_relocated_copy(self):
        from backend.FacilityData import spot_image_segments as segments
        from backend.FacilityData.repository import CSVLoggerService
        from scripts.validate_spot_image_files import ImageOutputLocation, audit_image_outputs

        self.synthetic_image()
        spot.config.SPOT_IMAGE_CAPTURE_ENABLED = True
        spot.config.SPOT_IMAGE_CAPTURE_MODE = 'all'
        self.stack.enter_context(patch.object(segments, 'STARTUP_SEGMENT_BYTES', 1))
        self.stack.enter_context(patch.object(spot, '_SPOT_RUNTIME_GIT_COMMIT', 'a' * 40))
        with segments.image_segment_session(self.root, self.root / 'images'):
            pass
        await spot._start_spot_poll_loop()
        recorder = spot._spot_image_production
        for destination in (self.root, self.root / 'other', self.root):
            spot.config.LOG_PATH = str(destination)
            await spot._refresh_spot_image_cache('http://image-boundary.invalid/image.jpg')
            self.assertTrue(await asyncio.to_thread(spot.flush_spot_image_capture_queue, 3))
        self.assertTrue(await spot._stop_spot_poll_loop())
        logger = CSVLoggerService(require_runtime_manifest_state=True)
        self.assertTrue(logger._write_spot_image_fact_final_manifest_safely(self.root))
        self.assertEqual([part.rows for part in segments.closed_image_parts(self.root)], [0, 1, 1])
        audit = Path(self.stack.enter_context(tempfile.TemporaryDirectory()))
        locations = []
        for i, folder in enumerate((self.root, self.root / 'other')):
            dest = audit / str(i)
            dest.mkdir()
            for path in folder.glob('spot_image_fact*'):
                if path.suffix in ('.csv', '.json'):
                    copy2(path, dest / path.name)
            copytree(folder / 'images', dest / 'images')
            locations.append(ImageOutputLocation(str(folder / 'spot_image_fact.csv'), dest / 'spot_image_fact.csv',
                                                 str(folder / 'images'), dest / 'images'))
        traces = sorted(recorder.trace_root.glob('*.trace.jsonl'))
        result = audit_image_outputs(locations, audit / 'check', trace_paths=traces)
        self.assertEqual(result['status'], 'PASS', result['issue_counts'])
        self.assertEqual(result['trace_matched_fact_rows'], 3)
        self.assertEqual(result['settings_identity']['status'], 'VERIFIED')
        self.assertEqual(result['settings_identity']['manifest_counts'], {'verified': 2})

    async def test_live_midnight_rollover_keeps_native_trace_and_final_manifest(self):
        await self._assert_live_midnight_rollover('legacy-v1')

    async def test_live_midnight_rollover_keeps_container_trace_and_final_manifest(self):
        await self._assert_live_midnight_rollover('container-v2')

    async def _assert_live_midnight_rollover(self, trace_format):
        import httpx
        from backend.app import app
        from backend.FacilityData import spot_image_segments as segments
        from backend.FacilityData.repository import CSVLoggerService
        from scripts.validate_spot_image_files import ImageOutputLocation, audit_image_files, audit_image_outputs

        self.synthetic_image()
        spot.config.SPOT_IMAGE_CAPTURE_ENABLED = True
        spot.config.SPOT_IMAGE_CAPTURE_MODE = 'all'
        self.stack.enter_context(patch.dict(os.environ, {'SFL_PERSISTENCE_TRACE_FORMAT': trace_format}))
        self.stack.enter_context(patch.object(spot, '_SPOT_RUNTIME_GIT_COMMIT', 'a' * 40))
        clock = self.stack.enter_context(patch.object(segments, '_utc_storage_day', return_value='2026-12-18'))
        with segments.image_segment_session(self.root, self.root / 'images'):
            pass
        await spot._start_spot_poll_loop()
        recorder = spot._spot_image_production
        original_flush = recorder._trace.flush
        forced = []
        entered, release = threading.Event(), threading.Event()
        self.releases.append(release)
        def hold_regular_output_flush(*, force=False):
            requested = recorder._image_outputs.commit_requested()
            if requested and force:
                forced.append(True)
                if len(forced) == 1:
                    entered.set()
                    if not release.wait(10.):
                        raise RuntimeError('test did not release rollover trace')
            if not force and recorder._image_outputs.snapshot()['pending_output_evidence_count']:
                return True  # Release these receipts only via the force request.
            return original_flush(force=force)
        self.stack.enter_context(patch.object(recorder._trace, 'flush', side_effect=hold_regular_output_flush))
        for index, day in enumerate(('2026-12-18', '2026-12-19', '2026-12-17')):
            clock.return_value = day
            await spot._refresh_spot_image_cache('http://image-boundary.invalid/image.jpg')
            if index == 1:
                try:
                    self.assertTrue(await asyncio.to_thread(entered.wait, 3.))
                    pending = spot.get_spot_image_capture_health(wait_for_manifest=False)
                    self.assertFalse(pending['fact_manifest_state_ready'])
                    self.assertIsNone(pending['fact_row_count'])
                    self.assertGreater(pending['image_persistence_outcomes']['pending_output_evidence_count'], 0)
                    self.assertFalse((self.root/segments._name(1)).exists())
                    async with httpx.AsyncClient(transport=httpx.ASGITransport(app), base_url='http://local.test') as client:
                        for route in ('/health', '/api/spot/config'):
                            response = await client.get(route, timeout=3.)
                            response.raise_for_status()
                            self.assertTrue(response.json()['storage_persistence']['image_manifest_pending'])
                finally:
                    release.set()
            self.assertTrue(await asyncio.to_thread(spot.flush_spot_image_capture_queue, 5))
        self.assertTrue(await spot._stop_spot_poll_loop())
        logger = CSVLoggerService(require_runtime_manifest_state=True)
        self.assertTrue(logger._write_spot_image_fact_final_manifest_safely(self.root))
        parts = segments.closed_image_parts(self.root)
        self.assertEqual([(p.rows, p.storage_day) for p in parts], [(1, '2026-12-18'), (2, '2026-12-19')])
        self.assertTrue(recorder.snapshot()['all_outputs_committed'])
        self.assertGreaterEqual(len(forced), 1)
        source = ImageOutputLocation(str(self.root / 'spot_image_fact.csv'), self.root / 'spot_image_fact.csv',
                                     str(self.root / 'images'), self.root / 'images')
        self.assertEqual(recorder.snapshot()['trace']['trace_format'], trace_format)
        traces = sorted(recorder.trace_root.glob('*.tracepack' if trace_format == 'container-v2' else '*.trace.jsonl'))
        output = Path(self.stack.enter_context(tempfile.TemporaryDirectory()))
        result = audit_image_outputs([source], output / 'check', trace_paths=traces)
        self.assertEqual(result['status'], 'PASS', result['issue_counts'])
        self.assertEqual(result['trace_matched_fact_rows'], 3)
        copied = audit_image_files(self.root/'spot_image_fact.csv', self.root/'images', output/'single-copy', trace_paths=traces)
        self.assertEqual((copied['status'], copied['trace_matched_fact_rows']), ('PASS', 3))
        if trace_format == 'legacy-v1':
            # Replayed captures may be the last processed event without a new CSV row.
            # Use the protocol's existing records and preserve all sink revisions.
            records = self.records(recorder)
            bindings = [r for r in records if r.get('kind') == 'image_admission_binding']
            first = bindings[0]
            replay = next(r for r in records if r.get('kind') == 'image_output_result'
                          and r.get('capture_id') == first['capture_id'])
            replay = json.loads(json.dumps(replay))
            replay['outputs']['image_fact']['data_result'] = 'ALREADY_COMMITTED'
            replay['outputs']['image_jpeg']['data_result'] = 'ALREADY_COMMITTED'
            header = next(r for r in records if 'segment_id' in r and 'kind' not in r)
            events = [r for r in records if 'kind' in r]
            summary_index = next(i for i, r in enumerate(events) if r['kind'] == 'image_producer_summary')
            events.insert(summary_index, replay)
            replay_trace = output / 'replay.trace.jsonl'
            replay_trace.write_text(''.join(json.dumps(row) + '\n' for row in [header, *events]), encoding='utf-8')
            manifest_path = self.root / 'spot_image_fact_manifest.final.json'
            actual_manifest = json.loads(manifest_path.read_text(encoding='utf-8'))
            try:
                manifest_path.write_text(json.dumps({**actual_manifest, 'image_settings_identity': first['image_settings_identity']}), encoding='utf-8')
                result = audit_image_outputs([source], output / 'replayed', trace_paths=[replay_trace])
                self.assertEqual(result['settings_identity']['status'], 'VERIFIED', result)
                replay['outputs']['image_fact']['data_result'] = 'WRITTEN'
                replay_trace.write_text(''.join(json.dumps(row) + '\n' for row in [header, *events]), encoding='utf-8')
                result = audit_image_outputs([source], output / 'unproved-replay', trace_paths=[replay_trace])
                self.assertEqual(result['settings_identity']['status'], 'FAIL', result)
            finally:
                manifest_path.write_text(json.dumps(actual_manifest), encoding='utf-8')

        # A verified expiry changes availability and never rewrites an
        # already committed JPEG/fact receipt or its logical CSV row.
        from backend.FacilityData.spot_image_retention import review_closed_captures, expire_reviewed_capture
        from backend.FacilityData.spot_image_history import closed_history
        history = closed_history(self.root/'spot_image_fact.csv')
        original_rows = list(history.rows())
        capture, relative = original_rows[0][0], original_rows[0][3]
        photo = self.root / relative
        modified = time.time() - 8 * 86400
        os.utime(photo, (modified, modified))
        review_closed_captures(self.root, self.root/'images', {capture:'ordinary'}, reviewer='synthetic-QA')
        self.assertTrue(expire_reviewed_capture(self.root,self.root/'images',photo,
            cutoff_ns=time.time_ns()-7*86400*10**9,retention_days=7,generation=1))
        retained = audit_image_outputs([source], output/'expired', trace_paths=traces)
        self.assertEqual((retained['status'],retained['image_trace_gate'],retained['trace_matched_fact_rows']),
                         ('PASS','VERIFIED',3),retained)
        self.assertEqual(retained['availability_counts']['EXPIRED'],1)
        self.assertEqual(list(closed_history(self.root/'spot_image_fact.csv').rows()), original_rows)

    async def test_image_settings_follow_capture_and_each_final_manifest(self):
        import httpx
        from backend.app import app
        from backend.FacilityData.repository import CSVLoggerService
        from scripts.validate_spot_image_files import ImageOutputLocation, audit_image_outputs

        self.synthetic_image()
        spot.config.SPOT_IMAGE_CAPTURE_ENABLED = True
        spot.config.SPOT_IMAGE_CAPTURE_MODE = 'all'
        next_folder = self.root / 'next'
        await spot._start_spot_poll_loop()
        recorder = spot._spot_image_production
        identities = []
        with patch.object(spot, '_SPOT_RUNTIME_GIT_COMMIT', 'a' * 40), \
             patch.object(spot.config, 'SPOT_IMAGE_CAPTURE_MAX_BYTES', 20_000):
            async with httpx.AsyncClient(transport=httpx.ASGITransport(app), base_url='http://local.test') as client:
                self.assertIsNone((await client.get('/health')).json()['image_settings_identity'])
                for destination, mode, maximum in ((self.root, 'all', 20_000), (self.root, 'interval', 30_000),
                                                   (next_folder, 'all', 40_000)):
                    with spot.config.PERSISTENCE_CONFIG_LOCK:
                        spot.config.LOG_PATH = str(destination)
                        spot.config.SPOT_IMAGE_CAPTURE_MODE = mode
                        spot.config.SPOT_IMAGE_CAPTURE_MAX_BYTES = maximum
                    entry = await spot._refresh_spot_image_cache('http://image-boundary.invalid/image.jpg')
                    self.assertTrue(await asyncio.to_thread(spot.flush_spot_image_capture_queue, 3))
                    config = (await client.get('/api/spot/config')).json()['image_capture']
                    health = (await client.get('/health')).json()['image_settings_identity']
                    identity = config['settings_identity']
                    self.assertEqual(identity, health)
                    self.assertEqual(identity['capture_id'], entry.capture_id)
                    self.assertEqual(identity['settings']['mode'], mode)
                    self.assertEqual(identity['settings']['max_bytes'], maximum)
                    self.assertNotIn('image-boundary.invalid', json.dumps(identity))
                    identities.append(identity)
        self.assertTrue(await spot._stop_spot_poll_loop())
        logger = CSVLoggerService(require_runtime_manifest_state=True)
        self.assertTrue(logger._write_spot_image_fact_final_manifest_safely(next_folder))
        bindings = [row['image_settings_identity'] for row in self.records(recorder)
                    if row.get('kind') == 'image_admission_binding']
        self.assertEqual(bindings, identities)
        self.assertEqual(len({identity['settings_fingerprint_sha256'] for identity in identities}), 3)

        audit_root = Path(self.stack.enter_context(tempfile.TemporaryDirectory()))
        locations = []
        manifest_name = 'spot_image_fact_manifest.final.json'
        for number, (folder, expected) in enumerate(((self.root, identities[1]), (next_folder, identities[2]))):
            manifest = json.loads((folder / manifest_name).read_text(encoding='utf-8'))
            self.assertEqual(manifest['image_settings_identity'], expected)
            copy_root = audit_root / f'copy-{number}'
            copy_root.mkdir()
            for name in ('spot_image_fact.csv', manifest_name):
                copy2(folder / name, copy_root / name)
            copytree(folder / 'images', copy_root / 'images')
            locations.append(ImageOutputLocation(str(folder / 'spot_image_fact.csv'), copy_root / 'spot_image_fact.csv',
                                                 str(folder / 'images'), copy_root / 'images'))
        traces = sorted(recorder.trace_root.glob('*.trace.jsonl'))
        verified = audit_image_outputs(locations, audit_root / 'verified', trace_paths=traces)
        self.assertEqual(verified['status'], 'PASS', verified)
        self.assertEqual(verified['settings_identity']['status'], 'VERIFIED', verified)
        self.assertEqual(verified['settings_identity']['row_counts'], {'verified': 3})
        self.assertEqual(verified['settings_identity']['manifest_counts'], {'verified': 2})

        mutated = audit_root / 'changed-traces'
        mutated.mkdir()
        copies = []
        for trace in traces:
            records = [json.loads(line) for line in trace.read_text(encoding='utf-8').splitlines()]
            for row in records:
                if row.get('kind') == 'image_admission_binding' and row['capture_id'] == identities[0]['capture_id']:
                    row['image_settings_identity']['build_git_commit'] = 'b' * 40
            path = mutated / trace.name
            path.write_bytes(b''.join(json.dumps(row).encode('utf-8') + b'\n' for row in records))
            copies.append(path)
        mismatched = audit_image_outputs(locations, audit_root / 'wrong-build', trace_paths=copies)
        self.assertEqual(mismatched['settings_identity']['status'], 'FAIL', mismatched)
        self.assertIn('image_settings_identity_output_mismatch', mismatched['issue_counts'])

        copied_manifest = locations[0].fact_path.with_name(manifest_name)
        manifest = json.loads(copied_manifest.read_text(encoding='utf-8'))
        manifest['image_settings_identity'] = identities[0]
        copied_manifest.write_text(json.dumps(manifest), encoding='utf-8')
        wrong_capture = audit_image_outputs(locations, audit_root / 'old-manifest', trace_paths=traces)
        self.assertIn('image_settings_manifest_mismatch', wrong_capture['issue_counts'])
        self.assertEqual(wrong_capture['settings_identity']['status'], 'FAIL')
        copied_manifest.rename(copied_manifest.with_suffix('.omitted'))
        missing = audit_image_outputs(locations, audit_root / 'missing-manifest', trace_paths=traces)
        self.assertEqual(missing['status'], 'PASS', missing)
        self.assertEqual(missing['settings_identity']['status'], 'INCOMPLETE')

    async def test_image_verifier_routes_shared_fact_to_changed_capture_root(self):
        from scripts.validate_spot_image_files import ImageOutputLocation, audit_image_outputs

        self.synthetic_image()
        spot.config.SPOT_IMAGE_CAPTURE_ENABLED = True
        spot.config.SPOT_IMAGE_CAPTURE_MODE = 'all'
        outside = Path(self.stack.enter_context(tempfile.TemporaryDirectory()))
        first_root, second_root = self.root / 'images', outside / 'images'
        await spot._start_spot_poll_loop()
        recorder = spot._spot_image_production
        first = await spot._refresh_spot_image_cache('http://image-boundary.invalid/image.jpg')
        self.assertTrue(await asyncio.to_thread(spot.flush_spot_image_capture_queue, 3))
        with spot.config.PERSISTENCE_CONFIG_LOCK:
            spot.config.SPOT_IMAGE_CAPTURE_PATH = str(second_root)
        second = await spot._refresh_spot_image_cache('http://image-boundary.invalid/image.jpg')
        self.assertTrue(await asyncio.to_thread(spot.flush_spot_image_capture_queue, 3))
        self.assertTrue(await spot._stop_spot_poll_loop())
        fact = self.root / 'spot_image_fact.csv'
        with fact.open(encoding='utf-8-sig', newline='') as handle:
            rows = list(csv.DictReader(handle))
        self.assertEqual([row['spot_image_capture_id'] for row in rows], [first.capture_id, second.capture_id])
        self.assertEqual({row['spot_image_path'].split('/')[0] for row in rows}, {'images'})
        self.assertEqual(len({row['spot_image_sha256'] for row in rows}), 1)
        locations = [ImageOutputLocation(str(fact), fact, str(root), root) for root in (first_root, second_root)]
        traces = sorted(recorder.trace_root.glob('*.trace.jsonl'))
        verified = audit_image_outputs(locations, outside / 'verified', trace_paths=traces)
        self.assertEqual(verified['status'], 'PASS', verified)
        self.assertEqual(verified['trace_matched_fact_rows'], 2)
        self.assertEqual(verified['inventory_file_count'], 2)

        omitted = audit_image_outputs(locations[:1], outside / 'omitted', trace_paths=traces)
        self.assertEqual(omitted['status'], 'FAIL')
        self.assertIn('image_jpeg_destination_mismatch', omitted['issue_counts'])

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

    async def test_application_selected_container_closes_real_image_and_temperature_scopes(self):
        from scripts.persistence_trace_container import iter_sealed_frames
        with patch.dict(os.environ, {'SFL_PERSISTENCE_TRACE_FORMAT': 'container-v2'}):
            body = self.synthetic_image()
            spot.config.SPOT_IMAGE_CAPTURE_ENABLED = True
            spot.config.SPOT_IMAGE_CAPTURE_MODE = 'all'
            await spot._start_spot_poll_loop()
            image = spot._spot_image_production
            temperature = spot._spot_temperature_production
            first = await spot._refresh_spot_image_cache('http://image-boundary.invalid/image.jpg')
            self.assertTrue(await asyncio.to_thread(spot.flush_spot_image_capture_queue, 3))
            spot.config.SPOT_IMAGE_CAPTURE_MODE = 'interval'
            spot.config.SPOT_IMAGE_CAPTURE_MIN_INTERVAL_SEC = 300.
            second = await spot._refresh_spot_image_cache('http://image-boundary.invalid/image.jpg')
            self.assertTrue(await spot._stop_spot_poll_loop())
            for recorder in (image, temperature):
                state = recorder.snapshot()
                self.assertEqual(state['trace']['trace_format'], 'container-v2')
                self.assertTrue(state['released'] and state['terminal_evidence_committed'])
                self.assertEqual(list(recorder.trace_root.glob('*.open')), [])
                self.assertFalse((recorder.trace_root/'.container-owner').exists())
            records = [json.loads(line) for path in sorted(image.trace_root.glob('*.tracepack'))
                       for _, payload in iter_sealed_frames(path) for line in payload.splitlines()[1:]]
            self.assertEqual([r['capture_id'] for r in records if r['kind'] == 'image_acquisition'],
                             [first.capture_id, second.capture_id])
            self.assertEqual(image.snapshot()['committed_exclusion_count'], 1)
            self.assertEqual(image.snapshot()['committed_output_count'], 2)
            saved, = (self.root/'images').rglob('*.jpg')
            self.assertEqual(saved.read_bytes(), body)
            from scripts.validate_spot_image_files import ImageOutputLocation, audit_image_outputs
            audit_root = Path(self.stack.enter_context(tempfile.TemporaryDirectory()))
            copied = audit_root/'copied'
            copied.mkdir()
            fact = self.root/'spot_image_fact.csv'
            copy2(fact, copied/fact.name)
            copytree(self.root/'images', copied/'images')
            location = ImageOutputLocation(str(fact), copied/fact.name,
                                           str(self.root/'images'), copied/'images')
            result = audit_image_outputs([location], audit_root/'direct',
                                         trace_paths=sorted(image.trace_root.glob('*.tracepack')))
            self.assertEqual(result['image_trace_gate'], 'VERIFIED', result)
            self.assertEqual(result['trace_matched_fact_rows'], 1)

    async def test_image_jpeg_and_fact_have_independent_original_output_states(self):
        body = self.synthetic_image()
        spot.config.SPOT_IMAGE_CAPTURE_ENABLED = True
        spot.config.SPOT_IMAGE_CAPTURE_MODE = 'all'
        await spot._start_spot_poll_loop()
        recorder = spot._spot_image_production
        append = spot.SpotImageCaptureWriter._append_fact
        blocked, entered = threading.Event(), threading.Event()
        blocked.set()

        def refuse_fact(writer, fact):
            if blocked.is_set():
                entered.set()
                raise OSError('synthetic fact-only append failure after JPEG close')
            return append(writer, fact)

        with patch.object(spot.SpotImageCaptureWriter, '_append_fact', refuse_fact):
            try:
                entry = await spot._refresh_spot_image_cache('http://image-boundary.invalid/image.jpg')
                self.assertTrue(await asyncio.to_thread(entered.wait, 3))
                deadline = asyncio.get_running_loop().time() + 3
                while True:
                    status = spot.get_spot_image_capture_shutdown_status()
                    if status['pending_recovery'] == 1:
                        break
                    self.assertLess(asyncio.get_running_loop().time(), deadline)
                    await asyncio.sleep(.01)
                self.assertEqual((status['enqueued_count'], status['written_count']), (1, 0))
                self.assertEqual(recorder.snapshot()['accepted_count'], 1)
                image, = self.root.rglob('*.jpg')
                self.assertEqual(image.stem, entry.capture_id)
                self.assertEqual(hashlib.sha256(image.read_bytes()).digest(), hashlib.sha256(body).digest())
                outcomes = status['image_persistence_outcomes']
                self.assertEqual(outcomes['current_state_contract'], 'REQUIRED_SINK_CURRENT_STATES_V1')
                self.assertTrue(outcomes['current_state_counts_reconciled'])
                counts = outcomes['current_state_counts']
                self.assertEqual(set(counts), {'image_jpeg', 'image_fact'})
                for values in counts.values():
                    self.assertEqual(sum(values.values()), 1)
                self.assertEqual(counts['image_jpeg']['COMMITTED']
                                 + counts['image_jpeg']['DATA_WRITTEN_EVIDENCE_PENDING'], 1)
                self.assertEqual(counts['image_fact']['RECOVERY_PENDING'], 1)
                self.assertFalse(outcomes['outputs_drained'])
            finally:
                blocked.clear()
                deadline = asyncio.get_running_loop().time() + 6
                while spot.get_spot_image_capture_shutdown_status()['written_count'] != 1:
                    self.assertLess(asyncio.get_running_loop().time(), deadline)
                    await asyncio.sleep(.01)
        await spot._stop_spot_poll_loop()
        outcomes = spot.get_spot_image_capture_shutdown_status()['image_persistence_outcomes']
        for values in outcomes['current_state_counts'].values():
            self.assertEqual(values['COMMITTED'], 1)
            self.assertEqual(sum(values.values()), 1)
        with (self.root / 'spot_image_fact.csv').open(encoding='utf-8-sig', newline='') as handle:
            rows = list(csv.DictReader(handle))
        self.assertEqual([row['spot_image_capture_id'] for row in rows], [entry.capture_id])
        self.assertEqual(len(list(self.root.rglob('*.jpg'))), 1)
        self.assertEqual(hashlib.sha256(image.read_bytes()).digest(), hashlib.sha256(body).digest())

    async def test_refused_output_metadata_keeps_only_original_result_and_never_rewrites_data(self):
        self.synthetic_image()
        spot.config.SPOT_IMAGE_CAPTURE_ENABLED = True
        spot.config.SPOT_IMAGE_CAPTURE_MODE = 'all'
        await spot._start_spot_poll_loop()
        recorder = spot._spot_image_production
        append_trace = recorder._trace.append
        append_fact = spot.SpotImageCaptureWriter._append_fact
        dequeue = spot._SPOT_IMAGE_CAPTURE_QUEUE.get
        allow, refused = threading.Event(), threading.Event()
        self.releases.append(allow)
        events, writes = [], []

        def observe_dequeue(*args, **kwargs):
            event = dequeue(*args, **kwargs)
            events.append(weakref.ref(event))
            return event

        def refuse_result(record):
            if record.get('kind') == 'image_output_result' and not allow.is_set():
                refused.set()
                return None
            return append_trace(record)

        def count_fact(writer, fact):
            writes.append(fact['spot_image_capture_id'])
            return append_fact(writer, fact)

        with patch.object(recorder._trace, 'append', refuse_result), \
             patch.object(spot.SpotImageCaptureWriter, '_append_fact', count_fact), \
             patch.object(spot._SPOT_IMAGE_CAPTURE_QUEUE, 'get', observe_dequeue):
            entry = await spot._refresh_spot_image_cache('http://image-boundary.invalid/image.jpg')
            self.assertTrue(await asyncio.to_thread(refused.wait, 3))
            status = spot.get_spot_image_capture_shutdown_status()
            self.assertEqual((status['written_count'], status['unfinished_tasks'], status['pending_payload_bytes']), (1, 0, 0))
            outputs = status['image_persistence_outcomes']
            self.assertEqual(outputs['open_output_source_count'], 1)
            self.assertEqual(outputs['reported_output_count'], 0)
            self.assertFalse(outputs['outputs_drained'])
            for counts in outputs['current_state_counts'].values():
                self.assertEqual(counts['DATA_WRITTEN_EVIDENCE_PENDING'], 1)
            from backend.FacilityData.persistence_pressure import storage_pressure_report

            published = storage_pressure_report(samples=spot.get_spot_image_storage_pressure_samples())
            output_names = {'image_jpeg', 'image_fact'}
            destinations = [item for item in published['destinations'] if item['sink_id'] in output_names]
            self.assertEqual({item['sink_id'] for item in destinations}, output_names)
            for item in destinations:
                self.assertEqual(item['output_states']['scope'], 'runtime_sink')
                self.assertEqual(item['output_states']['counts'], outputs['current_state_counts'][item['sink_id']])
            gc.collect()
            self.assertEqual(len(events), 1)
            self.assertIsNone(events[0](), 'metadata retry retained the original body event')
            self.assertFalse(await asyncio.to_thread(recorder.close, .02))
            await asyncio.sleep(.12)
            self.assertEqual(writes, [entry.capture_id])
            allow.set()
            self.assertTrue(await spot._stop_spot_poll_loop())
        rows = [row for row in self.records(recorder) if row.get('kind') == 'image_output_result']
        self.assertEqual([row['capture_id'] for row in rows], [entry.capture_id])
        self.assertEqual(len(list(self.root.rglob('*.jpg'))), 1)
        for counts in recorder.snapshot()['current_state_counts'].values():
            self.assertEqual(counts['COMMITTED'], 1)

    async def test_no_snapshot_hash_borrows_its_original_scratch_at_full_128mib_pool(self):
        body = self.synthetic_image()
        spot.config.SPOT_IMAGE_CAPTURE_ENABLED = True
        spot.config.SPOT_IMAGE_CAPTURE_MODE = 'all'
        await spot._start_spot_poll_loop()
        # Fill the pool at the hash phase, after the separate CSV serializer
        # has released its larger workspace. The held body has a real native
        # reservation/allocation; counters and the shipped128MiB are unchanged.
        spot._get_spot_image_capture_writer(spot._spot_image_capture_config_signature(), generation=1)
        scratch = spot.IMAGE_OUTPUT_DIGEST_SCRATCH_BYTES
        other_size = spot._SPOT_IMAGE_CAPTURE_PAYLOAD_BYTE_LIMIT - scratch - len(body)
        original_hash = spot_image_fact.image_fact_payload_digest
        original_observe = spot.SpotImageCaptureWriter._observe_fact_output
        observed = []

        def hash_at_capacity(columns, fact):
            with spot._spot_image_capture_lock:
                observed.append((spot._spot_image_capture_pending_payload_bytes,
                    spot._spot_image_decode_capacity_bytes, spot._spot_image_decode_borrowed_bytes,
                    spot._spot_image_decode_retained_bytes))
            return original_hash(columns, fact)

        def observe_at_full_pool(writer, fact, result, observer):
            with spot._reserve_image_writer_payload(other_size, 'fixture_other_native_workspace',
                    'image_fact', self.root / 'spot_image_fact.csv', 1):
                other_body = bytearray(other_size)
                try:
                    return original_observe(writer, fact, result, observer)
                finally:
                    del other_body  # Release the real body before its reservation.

        with patch.object(spot_image_fact, 'image_fact_payload_digest', hash_at_capacity), \
             patch.object(spot.SpotImageCaptureWriter, '_observe_fact_output', observe_at_full_pool):
            await spot._refresh_spot_image_cache('http://image-boundary.invalid/image.jpg')
            deadline = asyncio.get_running_loop().time() + 4
            while spot.get_spot_image_capture_shutdown_status()['written_count'] != 1:
                self.assertLess(asyncio.get_running_loop().time(), deadline)
                await asyncio.sleep(.01)
        self.assertEqual(observed, [(128 * 1024**2, scratch, scratch, 0)])
        self.assertTrue(await spot._stop_spot_poll_loop())
        final = spot.get_spot_image_capture_shutdown_status()
        self.assertEqual((final['written_count'], final['failure_count'], final['pending_payload_bytes']), (1, 0, 0))
        for counts in final['image_persistence_outcomes']['current_state_counts'].values():
            self.assertEqual(counts['COMMITTED'], 1)

    async def test_native_thread_start_failure_preserves_actual_admission_and_blocks_replacement(self):
        self.synthetic_image()
        spot.config.SPOT_IMAGE_CAPTURE_ENABLED = True
        spot.config.SPOT_IMAGE_CAPTURE_MODE = 'all'
        await spot._start_spot_poll_loop()
        recorder = spot._spot_image_production
        start_thread = threading.Thread.start
        self.expected_native_stop_incomplete = True

        def refuse_native_start(thread):
            if thread.name == 'spot-image-capture-writer':
                raise RuntimeError('synthetic native Thread.start failure')
            return start_thread(thread)

        with patch.object(threading.Thread, 'start', refuse_native_start):
            entry = await spot._refresh_spot_image_cache('http://image-boundary.invalid/image.jpg')
        state = recorder.snapshot()
        self.assertEqual((state['accepted_count'], state['pending_disposition_count']), (1, 0))
        self.assertTrue(state['output_publisher_failed'])
        self.assertEqual(state['open_output_source_count'], 0)
        pending = spot.get_spot_image_capture_shutdown_status()
        self.assertEqual((pending['unfinished_tasks'], pending['enqueued_count'], pending['written_count']), (1, 1, 0))
        self.assertTrue(pending['owner_release_failed'])
        self.assertGreater(pending['pending_payload_bytes'], 0)
        queued, = spot._SPOT_IMAGE_CAPTURE_QUEUE.queue
        self.assertEqual(queued.capture_id, entry.capture_id)
        self.assertFalse(await spot._stop_spot_poll_loop())
        with self.assertRaisesRegex(RuntimeError, 'capture owner'):
            await spot._start_spot_poll_loop()
        self.assertFalse(recorder.snapshot()['output_evidence_complete'])

    async def test_writer_initialization_retry_keeps_capture_across_two_real_source_intervals(self):
        self.synthetic_image()
        spot.config.SPOT_IMAGE_CAPTURE_ENABLED = True
        spot.config.SPOT_IMAGE_CAPTURE_MODE = 'all'
        await spot._start_spot_poll_loop()
        recorder = spot._spot_image_production
        publisher = recorder._image_outputs
        original_writer = spot._get_spot_image_capture_writer
        calls, sources = [], []
        original_source = publisher.open_source
        self.expected_native_stop_incomplete = True

        def open_original_source():
            source = original_source()
            sources.append(source)
            return source

        def fail_first_initialization(*args, **kwargs):
            calls.append(1)
            if len(calls) == 1:
                raise PermissionError('synthetic transient native initialization refusal')
            return original_writer(*args, **kwargs)

        with patch.object(spot, '_get_spot_image_capture_writer', fail_first_initialization), \
             patch.object(publisher, 'open_source', open_original_source):
            entry = await spot._refresh_spot_image_cache('http://image-boundary.invalid/image.jpg')
            deadline = asyncio.get_running_loop().time() + 4
            while spot._spot_image_capture_thread.is_alive():
                self.assertLess(asyncio.get_running_loop().time(), deadline)
                await asyncio.sleep(.01)
            pending = spot.get_spot_image_capture_shutdown_status()
            self.assertEqual((pending['pending_recovery'], pending['unfinished_tasks']), (1, 1))
            self.assertEqual(pending['image_persistence_outcomes']['open_output_source_count'], 0)
            self.assertEqual(len(sources), 1)
            self.assertTrue(sources[0]._closed)
            self.assertEqual(spot._spot_image_capture_recovery.capture_id, entry.capture_id)
            for values in pending['image_persistence_outcomes']['current_state_counts'].values():
                self.assertEqual(values['RECOVERY_PENDING'], 1)
            while spot.get_spot_image_capture_shutdown_status()['written_count'] != 1:
                self.assertLess(asyncio.get_running_loop().time(), deadline)
                spot._start_spot_image_capture_worker()
                await asyncio.sleep(.01)
            self.assertEqual(len(sources), 2)
            self.assertIs(sources[0]._publisher, sources[1]._publisher)
            self.assertFalse(sources[1]._closed)
        self.assertFalse(await spot._stop_spot_poll_loop(), 'initialization failure history disappeared')
        self.assertTrue(all(source._closed for source in sources))
        for values in recorder.snapshot()['current_state_counts'].values():
            self.assertEqual(values['COMMITTED'], 1)
        self.assertEqual(len(list(self.root.rglob('*.jpg'))), 1)
        with self.assertRaisesRegex(RuntimeError, 'initialization has a recorded failure'):
            await spot._start_spot_poll_loop()

    async def test_normal_restart_uses_new_output_scope_and_preserves_closed_predecessor(self):
        self.synthetic_image()
        spot.config.SPOT_IMAGE_CAPTURE_ENABLED = True
        spot.config.SPOT_IMAGE_CAPTURE_MODE = 'all'
        await spot._start_spot_poll_loop()
        first = spot._spot_image_production
        await spot._refresh_spot_image_cache('http://image-boundary.invalid/image.jpg')
        self.assertTrue(await spot._stop_spot_poll_loop())
        prior_state = first.snapshot()
        prior_files = {str(file): file.read_bytes() for file in first.trace_root.glob('*.trace.jsonl')}
        await spot._start_spot_poll_loop()
        second = spot._spot_image_production
        self.assertNotEqual(first.scope_id, second.scope_id)
        await spot._refresh_spot_image_cache('http://image-boundary.invalid/image.jpg')
        self.assertTrue(await spot._stop_spot_poll_loop())
        self.assertEqual(first.snapshot(), prior_state)
        self.assertEqual({str(file): file.read_bytes() for file in first.trace_root.glob('*.trace.jsonl')}, prior_files)
        self.assertEqual(second.snapshot()['accepted_count'], 1)
        for values in second.snapshot()['current_state_counts'].values():
            self.assertEqual(values['COMMITTED'], 1)
        self.assertEqual(spot.get_spot_image_capture_shutdown_status()['written_count'], 2)
        self.assertEqual(len(list(self.root.rglob('*.jpg'))), 2)

    async def _assert_native_failure_retains_untransferred_result(self, *, during_data):
        self.synthetic_image()
        spot.config.SPOT_IMAGE_CAPTURE_ENABLED = True
        spot.config.SPOT_IMAGE_CAPTURE_MODE = 'all'
        await spot._start_spot_poll_loop()
        recorder = spot._spot_image_production
        publisher = recorder._image_outputs
        self.expected_native_stop_incomplete = True
        result_ids = []

        class SyntheticNativeExit(BaseException):
            pass

        def fatal_data(writer, fact):
            raise SyntheticNativeExit('synthetic exit before the result publication helper')

        def fatal_publication(result):
            result_ids.append(id(result))  # No test-owned result/body reference.
            raise RuntimeError('synthetic result publication exception before transfer')

        failure = (patch.object(spot.SpotImageCaptureWriter, '_append_fact', fatal_data) if during_data
                   else patch.object(publisher, 'publish', fatal_publication))
        with failure:
            entry = await spot._refresh_spot_image_cache('http://image-boundary.invalid/image.jpg')
            deadline = asyncio.get_running_loop().time() + 3
            while spot._spot_image_capture_thread.is_alive():
                self.assertLess(asyncio.get_running_loop().time(), deadline)
                await asyncio.sleep(.01)
        gc.collect()
        pending = getattr(spot, '_spot_image_capture_output_pending', None)
        self.assertIsNotNone(pending, 'fatal native exit abandoned its untransferred two-sink result')
        self.assertIs(pending._intent._pending_result, pending)
        self.assertEqual(pending._record['capture_id'], entry.capture_id)
        if not during_data:
            self.assertEqual(result_ids, [id(pending)])
        state = spot.get_spot_image_capture_shutdown_status()
        self.assertEqual(state['pending_output_publication_count'], 1)
        self.assertEqual((state['unfinished_tasks'], state['pending_payload_bytes']), (0, 0))
        self.assertEqual((state['written_count'], state['failure_count']), (0, 1) if during_data else (1, 0))
        self.assertTrue(state['owner_release_failed'])
        self.assertTrue(state['image_persistence_outcomes']['output_publisher_failed'])
        self.assertEqual(len(list(self.root.rglob('*.jpg'))), 1)
        self.assertFalse(await spot._stop_spot_poll_loop())
        self.assertFalse(spot.get_spot_poll_shutdown_status()['complete'])
        with self.assertRaisesRegex(RuntimeError, 'capture owner'):
            await spot._start_spot_poll_loop()

    async def test_raised_metadata_publication_retains_exact_pending_result_after_native_exit(self):
        await self._assert_native_failure_retains_untransferred_result(during_data=False)

    async def test_native_baseexception_before_publication_retains_created_result(self):
        await self._assert_native_failure_retains_untransferred_result(during_data=True)

    async def test_native_unicode_envelope_and_closed_fact_match_independent_hashes(self):
        self.synthetic_image()
        spot.config.SPOT_IMAGE_CAPTURE_ENABLED = True
        spot.config.SPOT_IMAGE_CAPTURE_MODE = 'all'
        spot.config.SPOT_IMAGE_CAPTURE_LINK_TO_OBSERVATION = True
        snapshot = {'spot_service_instance_id': 'original-poll', 'spot_poll_seq': 7,
            'spot_last_poll_completed_at': '2026-11-04T19:00:00Z', 'spot_poll_status': 'success',
            'spot_raw_validity': 'valid_temperature', 'spot_raw_value_text': '450.0',
            'future_field': ['한😀\x00', {'escaped': '"\\\n' * 3000}]}
        snapshot_before = json.dumps(snapshot)
        enqueue = spot._SPOT_IMAGE_CAPTURE_QUEUE.put_nowait
        expected = []

        def canonical(value):
            return hashlib.sha256(json.dumps(value, ensure_ascii=False, allow_nan=False,
                sort_keys=True, separators=(',', ':')).encode('utf-8')).hexdigest()

        def inspect_original_admission(event):
            self.assertIsInstance(event.observation_snapshot, bytes)
            expected_hash = canonical({'contract_version': 'SPOT_IMAGE_CAPTURE_ENVELOPE_V1',
                'capture_id': event.capture_id, 'captured_at': event.captured_at,
                'image_sha256': hashlib.sha256(event.image_bytes).hexdigest(),
                'source_url': event.source_url, 'source': event.source,
                'image_age_ms': event.image_age_ms, 'link_checked_at': event.link_checked_at,
                'observation_snapshot': json.loads(event.observation_snapshot)})
            self.assertEqual(event.source_payload_digest.hex(), expected_hash)
            expected.append((expected_hash, event.output_intent.binding))
            return enqueue(event)

        await spot._start_spot_poll_loop()
        with patch.object(spot, 'get_spot_temperature_poll_snapshot', return_value=snapshot), \
             patch.object(spot._SPOT_IMAGE_CAPTURE_QUEUE, 'put_nowait', inspect_original_admission):
            entry = await spot._refresh_spot_image_cache('http://image-boundary.invalid/image.jpg')
        self.assertTrue(await spot._stop_spot_poll_loop())
        self.assertEqual(json.dumps(snapshot), snapshot_before)
        self.assertEqual(len(expected), 1)
        record, = [row for row in self.records(spot._spot_image_production) if row.get('kind') == 'image_output_result']
        self.assertEqual(record['capture_id'], entry.capture_id)
        self.assertEqual(record['source_payload_hash'], expected[0][0])
        self.assertEqual(record['config_generation'], expected[0][1][0])
        self.assertEqual(record['destinations'], [list(pair) for pair in expected[0][1][1]])
        with (self.root / 'spot_image_fact.csv').open(encoding='utf-8-sig', newline='') as handle:
            fact, = csv.DictReader(handle)
        expected_fact = canonical({'contract_version': 'SPOT_IMAGE_FACT_ROW_CONTENT_V1',
            'columns': spot_image_fact.SPOT_IMAGE_FACT_COLUMNS,
            'values': [fact.get(column, '') for column in spot_image_fact.SPOT_IMAGE_FACT_COLUMNS]})
        self.assertEqual(record['outputs']['image_fact']['output_payload_hash'], expected_fact)

    async def test_failed_original_publisher_before_data_attempt_retains_accepted_body_for_manual_recovery(self):
        body = self.synthetic_image()
        spot.config.SPOT_IMAGE_CAPTURE_ENABLED = True
        spot.config.SPOT_IMAGE_CAPTURE_MODE = 'all'
        await spot._start_spot_poll_loop()
        recorder = spot._spot_image_production
        entered, release = threading.Event(), threading.Event()
        self.releases.append(release)
        dequeue = spot._SPOT_IMAGE_CAPTURE_QUEUE.get

        def hold_original_dequeue(*args, **kwargs):
            event = dequeue(*args, **kwargs)
            entered.set()
            if not release.wait(4):
                raise AssertionError('original native dequeue barrier was not released')
            return event

        with patch.object(spot._SPOT_IMAGE_CAPTURE_QUEUE, 'get', hold_original_dequeue):
            entry = await spot._refresh_spot_image_cache('http://image-boundary.invalid/image.jpg')
            self.assertTrue(await asyncio.to_thread(entered.wait, 3))
            self.assertEqual(recorder.snapshot()['accepted_count'], 1)
            self.expected_failed_image_scope = recorder
            with patch.object(recorder, '_turn', side_effect=RuntimeError('synthetic original trace owner exit')):
                recorder._wake.set()
                deadline = asyncio.get_running_loop().time() + 3
                while recorder._thread.is_alive():
                    self.assertLess(asyncio.get_running_loop().time(), deadline)
                    await asyncio.sleep(.01)
            self.assertTrue(recorder.snapshot()['output_publisher_failed'])
            release.set()
            deadline = asyncio.get_running_loop().time() + 3
            while True:
                state = spot.get_spot_image_capture_shutdown_status()
                if state['pending_recovery'] or state['failure_count']:
                    break
                self.assertLess(asyncio.get_running_loop().time(), deadline)
                await asyncio.sleep(.01)
            self.assertEqual((state['unfinished_tasks'], state['failure_count'], state['pending_recovery']), (1, 0, 1))
            self.assertTrue(state['owner_release_failed'])
            self.expected_native_stop_incomplete = True
            self.assertGreater(state['pending_payload_bytes'], len(body))
            self.assertEqual(state['pending_output_publication_count'], 0)
            self.assertEqual(spot._spot_image_capture_recovery.capture_id, entry.capture_id)
            self.assertEqual(spot._spot_image_capture_recovery.image_bytes, body)
            self.assertEqual(state['written_count'], 0)
            self.assertEqual(list(self.root.rglob('*.jpg')), [])
        self.assertFalse(await spot._stop_spot_poll_loop())
        with self.assertRaisesRegex(RuntimeError, 'capture owner'):
            await spot._start_spot_poll_loop()

    async def test_existing_manifest_initializer_is_adopted_before_tracked_admission_without_waiting(self):
        self.synthetic_image()
        spot.config.SPOT_IMAGE_CAPTURE_ENABLED = True
        spot.config.SPOT_IMAGE_CAPTURE_MODE = 'all'
        entered, release = threading.Event(), threading.Event()
        self.releases.append(release)
        get_writer = spot._get_spot_image_capture_writer

        def hold_warm_initialization(*args, **kwargs):
            entered.set()
            if not release.wait(4):
                raise AssertionError('preexisting manifest initializer was not released')
            return get_writer(*args, **kwargs)

        with patch.object(spot, '_get_spot_image_capture_writer', hold_warm_initialization):
            # The real nonblocking CSV-sidecar request may precede official
            # poll startup. It owns no admitted capture or previous run source.
            with self.assertRaises(spot.FactPersistencePending):
                spot.get_spot_image_capture_manifest_stats(
                    fact_path=self.root / 'spot_image_fact.csv', wait_for_manifest=False)
            self.assertTrue(await asyncio.to_thread(entered.wait, 3))
            warm_thread = spot._spot_image_capture_thread
            self.assertTrue(warm_thread.is_alive())
            await asyncio.wait_for(spot._start_spot_poll_loop(), 2)
            self.assertFalse(release.is_set(), 'poll startup waited for unrelated manifest I/O')
            self.assertIs(spot._spot_image_capture_thread, warm_thread)
            recorder = spot._spot_image_production
            self.assertEqual(recorder.snapshot()['open_output_source_count'], 1)
            release.set()
            await spot._refresh_spot_image_cache('http://image-boundary.invalid/image.jpg')
            self.assertTrue(await spot._stop_spot_poll_loop())
        self.assertFalse(warm_thread.is_alive())
        for counts in recorder.snapshot()['current_state_counts'].values():
            self.assertEqual(counts['COMMITTED'], 1)


if __name__ == '__main__':
    unittest.main()
