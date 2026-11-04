"""Actual lifecycle/HTTP/cache/admission/files; device transport is replayed."""
import asyncio
import csv
from contextlib import ExitStack
import hashlib
import gc
import json
import os
from pathlib import Path
import socket
import tempfile
import threading
import unittest
import weakref
from unittest.mock import AsyncMock, patch

import httpx

from backend.FacilityData.drivers import spot_api as spot
from backend.FacilityData.persistence_pressure import StoragePressureSample


class TemperatureProductionIntegrationTests(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        self.directory = tempfile.TemporaryDirectory()
        self.addCleanup(self.directory.cleanup)
        self.root = Path(self.directory.name)
        self.stack = ExitStack()
        self.addCleanup(self.stack.close)
        for name, value in {
            'LOG_PATH': str(self.root), 'SPOT_URL': 'http://boundary.invalid/output?p=temperature',
            'SPOT_INTERNAL_TEMPERATURE_URL': '', 'SPOT_MODEL_INFO': 'synthetic',
            'SPOT_OBSERVATION_FACT_ENABLED': False,
        }.items():
            self.stack.enter_context(patch.object(spot.config, name, value))
        for name, value in {
            '_spot_temperature_production': None, '_spot_image_production': None, '_spot_observation_queue': None,
            '_spot_observation_queue_path': None, '_spot_observation_fact_writer': None,
            '_spot_observation_storage_generation': 0, '_spot_poll_seq': 0,
            '_spot_observation_seq': 0, '_spot_service_instance_id': 'u04-boundary',
            '_spot_temperature_snapshot': None, '_spot_poll_task': None, '_spot_poll_running': False,
            '_spot_diagnostics_task': None, '_internal_temperature_task': None,
            '_spot_journal_initialization_task': None, '_storage_pressure_monitor': None,
            '_spot_diagnostic_journal_shutdown_started': False, '_spot_diagnostic_journal': None,
            '_img_capture_preparation_task': None, '_img_refresh_task': None,
            '_temperature_cache': {'temp': 0.0, 'temp_time': 0.0},
            '_spot_shutdown_task_states': {},
        }.items():
            self.stack.enter_context(patch.object(spot, name, value))
        self.stack.enter_context(patch.object(spot, '_initialize_spot_journal_for_start', AsyncMock()))
        self.stack.enter_context(patch.object(spot, '_activate_spot_image_storage'))
        self.stack.enter_context(patch.object(spot, '_start_spot_http_transport'))
        self.stack.enter_context(patch.object(spot, '_stop_spot_http_transport', AsyncMock(return_value=True)))
        self.stack.enter_context(patch.object(spot, '_stop_spot_image_refresh_for_shutdown', AsyncMock(return_value=True)))
        self.stack.enter_context(patch.object(spot, '_active_spot_http_transport', return_value=None))

        async def idle_controller():
            await asyncio.Event().wait()
        self.stack.enter_context(patch.object(spot, '_spot_poll_loop', idle_controller))
        self.socket_guards = [self.stack.enter_context(patch.object(
            socket.socket, name, side_effect=AssertionError('real socket forbidden')))
            for name in ('connect', 'connect_ex', 'sendto')]
        fixture = Path(os.environ['TEMPERATURE_GOAL_PACKAGE'])/'fixtures/F01_startup_and_poll1.csv'
        self.assertEqual(hashlib.sha256(fixture.read_bytes()).hexdigest(),
                         'bab8f61354124b5fdfa155abdb289255a2514fb710f4fa5e23a7e43418dec4b4')
        with fixture.open(encoding='utf-8-sig', newline='') as handle:
            self.body = list(csv.DictReader(handle))[14]['spot_temperature_raw']
        self.futures = []
        submit = spot._submit_spot_observation_fact

        def observed(snapshot):
            result = submit(snapshot)
            self.futures.append(result)
            return result
        self.stack.enter_context(patch.object(spot, '_submit_spot_observation_fact', observed))

    async def asyncTearDown(self):
        await spot._stop_spot_poll_loop()
        recorder = spot._spot_temperature_production
        if recorder is not None:
            if getattr(self, 'expected_retained_start_failure', None) is recorder:
                self.assertFalse(recorder.snapshot()['released'])
                self.assertFalse(recorder.snapshot()['writer_alive'])
                self.assertTrue(recorder.snapshot()['writer_failed'])
            else:
                self.assertTrue(recorder.snapshot()['released'])
        self.assertEqual(sum(item.call_count for item in self.socket_guards), 0)

    async def start(self):
        await spot._start_spot_poll_loop(storage_sample_provider=lambda: [
            StoragePressureSample('csv_fixture', 1, 'fixture', False, 'available')])
        self.assertIsNotNone(spot._spot_temperature_production)

    async def refresh(self):
        async def request(request):
            return httpx.Response(200, text=self.body, request=request)
        async with httpx.AsyncClient(transport=httpx.MockTransport(request)) as client:
            await spot._refresh_spot_temperature(client)
        future = self.futures[-1]
        return await asyncio.wrap_future(future) if future is not None else None

    @staticmethod
    def records(recorder):
        return [json.loads(line) for path in recorder.trace_root.glob('*.trace.jsonl')
                for line in path.read_text(encoding='utf-8').splitlines()]

    def test_trace_sample_uses_its_run_anchor_not_an_unknown_data_generation(self):
        from backend.FacilityData.temperature_production_trace import TemperatureProductionRecorder
        recorder = TemperatureProductionRecorder(self.root, 'sample')
        sample = recorder.storage_pressure_sample()
        self.assertEqual((sample.sink_id, sample.config_generation), ('temperature_trace', 0))
        self.assertEqual(recorder.snapshot()['trace_generation_scope'], 'temperature_run_trace_anchor')

    async def test_actual_first_disabled_accepted_middle_closed_last_scope_and_file(self):
        await self.start()
        self.assertIsNone(await self.refresh())
        spot.config.SPOT_OBSERVATION_FACT_ENABLED = True
        self.assertTrue((await self.refresh()).accepted)
        owner = spot._spot_observation_queue
        self.assertTrue(await asyncio.to_thread(owner.close, 3))
        self.assertEqual((await self.refresh()).status, 'REJECTED_CLOSED')
        self.assertEqual(spot.get_spot_temperature_poll_snapshot()['spot_poll_seq'], 3)
        self.assertFalse(await spot._stop_spot_poll_loop(), 'known data rejection cannot become a clean shutdown')
        recorder = spot._spot_temperature_production
        state = recorder.snapshot()
        self.assertEqual((state['produced_count'], state['excluded_count'], state['accepted_count'], state['rejected_count']),
                         (3, 1, 1, 1))
        self.assertTrue(state['evidence_complete'])
        self.assertFalse(spot.get_spot_poll_shutdown_status()['complete'])
        with (self.root/'spot_observation_fact.csv').open(encoding='utf-8-sig', newline='') as handle:
            self.assertEqual([row['spot_observation_key'] for row in csv.DictReader(handle)], ['u04-boundary:2'])
        records = self.records(recorder)
        self.assertEqual([row['after_producer_seq'] for row in records if row.get('kind') == 'temperature_producer_start'], [0])
        self.assertEqual([row['final_producer_seq'] for row in records if row.get('kind') == 'temperature_producer_stop'], [3])

    async def test_actual_destination_change_preserves_selected_owner_in_trace_and_files(self):
        spot.config.SPOT_OBSERVATION_FACT_ENABLED = True
        await self.start()
        self.assertTrue((await self.refresh()).accepted)
        first_owner = spot._spot_observation_queue
        spot.config.LOG_PATH = str(self.root/'B')
        self.assertTrue((await self.refresh()).accepted)
        second_owner = spot._spot_observation_queue
        self.assertTrue(await spot._stop_spot_poll_loop())
        rows = {row['producer_seq']: row for row in self.records(spot._spot_temperature_production)
                if row.get('kind') == 'temperature_production'}
        for seq, owner in ((1, first_owner), (2, second_owner)):
            binding = owner.admission_binding
            self.assertEqual(rows[seq]['owner_instance_id'], binding.owner_instance_id)
            self.assertEqual(rows[seq]['config_generation'], binding.config_generation)
            self.assertEqual(rows[seq]['fact_path'], str(binding.destination_path))
            with binding.destination_path.open(encoding='utf-8-sig', newline='') as handle:
                self.assertEqual([row['spot_observation_key'] for row in csv.DictReader(handle)], [f'u04-boundary:{seq}'])
        self.assertEqual(spot._spot_temperature_production.trace_root.parents[2], self.root)

    async def test_actual_cancel_before_response_is_excluded_not_a_fake_fact(self):
        await self.start()
        entered = asyncio.Event()

        async def request(_request):
            entered.set()
            await asyncio.Event().wait()
        async with httpx.AsyncClient(transport=httpx.MockTransport(request)) as client:
            caller = asyncio.create_task(spot._refresh_spot_temperature(client))
            await entered.wait()
            caller.cancel()
            with self.assertRaises(asyncio.CancelledError):
                await caller
        self.assertTrue(await spot._stop_spot_poll_loop())
        state = spot._spot_temperature_production.snapshot()
        self.assertEqual((state['produced_count'], state['excluded_count'], state['accepted_count']), (1, 1, 0))
        self.assertFalse((self.root/'spot_observation_fact.csv').exists())
        ranges = [row for row in self.records(spot._spot_temperature_production)
                  if row.get('kind') == 'temperature_disposition_range']
        self.assertEqual([row['reason'] for row in ranges], ['poll_cancelled_before_observation'])

    async def test_actual_owner_error_preserves_latest_monitoring_and_exact_rejection(self):
        await self.start()
        spot.config.SPOT_OBSERVATION_FACT_ENABLED = True
        with patch.object(spot, '_get_spot_observation_queue', side_effect=OSError('owner unavailable')):
            result = await self.refresh()
        self.assertEqual((result.status, result.observation_key), ('REJECTED_UNAVAILABLE', 'u04-boundary:1'))
        self.assertEqual(spot.get_spot_temperature_poll_snapshot()['spot_poll_seq'], 1)
        self.assertGreater(spot._temperature_cache['temp_time'], 0)
        self.assertFalse(await spot._stop_spot_poll_loop())
        self.assertTrue(spot._spot_temperature_production.snapshot()['evidence_complete'])

    async def test_actual_evidence_refusal_does_not_delegate_data_or_stop_monitoring(self):
        spot.config.SPOT_OBSERVATION_FACT_ENABLED = True
        await self.start()
        recorder = spot._spot_temperature_production
        append = recorder._trace.append
        with patch.object(recorder._trace, 'append', lambda row: None if row.get('kind') == 'temperature_production' else append(row)), \
                patch.object(spot._spot_observation_queue, 'submit_detailed') as submit:
            result = await self.refresh()
        self.assertEqual(result.status, 'REJECTED_LIMIT')
        submit.assert_not_called()
        self.assertEqual(spot.get_spot_temperature_poll_snapshot()['spot_poll_seq'], 1)
        self.assertFalse(await spot._stop_spot_poll_loop())
        self.assertTrue(recorder.snapshot()['evidence_complete'])

    async def closed_at(self, position):
        spot.config.SPOT_OBSERVATION_FACT_ENABLED = True
        await self.start()
        results = []
        for sequence in (1, 2, 3):
            if sequence == position:
                self.assertTrue(await asyncio.to_thread(spot._spot_observation_queue.close, 3))
            if sequence == position+1:
                spot.config.LOG_PATH = str(self.root/'B')
            results.append(await self.refresh())
        self.assertEqual([result.status for result in results],
                         ['REJECTED_CLOSED' if seq == position else 'ACCEPTED' for seq in (1, 2, 3)])
        self.assertFalse(await spot._stop_spot_poll_loop())
        recorder = spot._spot_temperature_production
        state = recorder.snapshot()
        self.assertEqual((state['produced_count'], state['accepted_count'], state['rejected_count']), (3, 2, 1))
        ranges = [row for row in self.records(recorder) if row.get('kind') == 'temperature_disposition_range']
        self.assertEqual([(row['first_producer_seq'], row['last_producer_seq']) for row in ranges], [(position, position)])
        saved = []
        for path in self.root.rglob('spot_observation_fact.csv'):
            with path.open(encoding='utf-8-sig', newline='') as handle:
                saved.extend(row['spot_observation_key'] for row in csv.DictReader(handle))
        self.assertEqual(set(saved), {f'u04-boundary:{seq}' for seq in (1, 2, 3) if seq != position})
        self.assertEqual(len(saved), 2)

    async def test_actual_first_rejection_is_not_inferred_from_saved_minimum(self):
        await self.closed_at(1)

    async def test_actual_middle_rejection_keeps_exact_original_id(self):
        await self.closed_at(2)

    async def test_actual_last_rejection_is_not_inferred_from_saved_maximum(self):
        await self.closed_at(3)

    async def test_native_initialization_failure_is_recorded_without_stopping_http_cache(self):
        spot.config.SPOT_OBSERVATION_FACT_ENABLED = True
        with patch.object(spot, 'SpotObservationFactWriter', side_effect=OSError('injected initialization failure')):
            await self.start()
            owner = spot._spot_observation_queue
            deadline = asyncio.get_running_loop().time()+3
            while owner.snapshot()['initialization_state'] != 'failed' and asyncio.get_running_loop().time() < deadline:
                await asyncio.sleep(.01)
            self.assertEqual(owner.snapshot()['initialization_state'], 'failed')
            result = await self.refresh()
            self.assertEqual((result.status, result.reason), ('REJECTED_UNAVAILABLE', 'initialization_failed'))
            self.assertEqual(spot.get_spot_temperature_poll_snapshot()['spot_poll_seq'], 1)
            self.assertGreater(spot._temperature_cache['temp_time'], 0)
            self.assertFalse(await spot._stop_spot_poll_loop())
        self.assertTrue(spot._spot_temperature_production.snapshot()['evidence_complete'])

    async def test_cancel_after_binding_does_not_relabel_pending_native_admission(self):
        spot.config.SPOT_OBSERVATION_FACT_ENABLED = True
        await self.start()
        owner = spot._spot_observation_queue
        entered, release = threading.Event(), threading.Event()
        complete = owner._complete_admission

        def hold(preparation):
            entered.set()
            release.wait(3)
            return complete(preparation)

        submit = spot._submit_spot_observation_fact

        def cancel_after_submit(snapshot):
            submit(snapshot)
            raise asyncio.CancelledError()

        with patch.object(owner, '_complete_admission', hold), \
                patch.object(spot, '_submit_spot_observation_fact', cancel_after_submit):
            try:
                with self.assertRaises(asyncio.CancelledError):
                    await self.refresh()
                self.assertTrue(await asyncio.to_thread(entered.wait, 2))
                state = spot._spot_temperature_production.snapshot()
                self.assertEqual((state['excluded_count'], state['pending_disposition_count']), (0, 1))
            finally:
                release.set()
            self.assertTrue((await asyncio.wrap_future(self.futures[-1])).accepted)
        self.assertTrue(await spot._stop_spot_poll_loop())
        self.assertEqual(spot._spot_temperature_production.snapshot()['accepted_count'], 1)
        self.assertFalse(spot._spot_temperature_production.storage_pressure_sample().enabled)

    async def test_poll_task_creation_failure_reaps_registered_native_publisher(self):
        create = asyncio.create_task
        count = 0

        def fail_poll(coroutine):
            nonlocal count
            count += 1
            if count == 2:
                raise RuntimeError('injected poll task creation failure')
            return create(coroutine)
        with patch.object(spot.asyncio, 'create_task', fail_poll):
            with self.assertRaisesRegex(RuntimeError, 'injected poll task creation failure'):
                await self.start()
        recorder = spot._spot_temperature_production
        self.assertTrue(recorder.snapshot()['released'])
        self.assertFalse(recorder.snapshot()['writer_alive'])
        self.assertFalse(any(thread.name == 'SPOT-TemperatureTrace' for thread in threading.enumerate()))

    async def test_completed_future_does_not_retain_an_entire_closed_recorder(self):
        spot.config.SPOT_OBSERVATION_FACT_ENABLED = True
        await self.start()
        self.assertTrue((await self.refresh()).accepted)
        self.assertTrue(await spot._stop_spot_poll_loop())
        recorder = spot._spot_temperature_production
        previous = weakref.ref(recorder)
        spot._spot_temperature_production = None
        del recorder
        gc.collect()
        self.assertIsNone(previous(), 'a caller-held completed Future must not retain the run ledger')
        self.assertTrue(self.futures[-1].done())

    async def test_failed_native_trace_start_preserves_monitoring_and_blocks_replacement(self):
        start = threading.Thread.start

        def failed_trace(thread):
            if thread.name == 'SPOT-TemperatureTrace':
                raise RuntimeError('injected native trace start failure')
            return start(thread)

        with patch.object(threading.Thread, 'start', failed_trace):
            await self.start()
        recorder = spot._spot_temperature_production
        self.expected_retained_start_failure = recorder
        spot.config.SPOT_OBSERVATION_FACT_ENABLED = True
        result = await self.refresh()
        self.assertEqual((result.status, result.reason),
                         ('REJECTED_UNAVAILABLE', 'temperature_trace_writer_unavailable'))
        self.assertEqual(spot.get_spot_temperature_poll_snapshot()['spot_poll_seq'], 1)
        self.assertGreater(spot._temperature_cache['temp_time'], 0)
        self.assertFalse(await spot._stop_spot_poll_loop())
        state = recorder.snapshot()
        self.assertEqual((state['produced_count'], state['rejected_count'], state['pending_outcome_count']), (1, 1, 1))
        self.assertFalse(state['evidence_complete'])
        self.assertGreater(state['trace']['pending_records'], 0)
        with self.assertRaisesRegex(RuntimeError, 'temperature production evidence shutdown is incomplete'):
            await self.start()
        self.assertIs(spot._spot_temperature_production, recorder)

    async def test_actual_pending_saturation_retains_middle_rejection_and_later_recovery(self):
        from backend.FacilityData.spot_observation_queue import SpotObservationQueue
        entered, release = threading.Event(), threading.Event()
        writer_class = spot.SpotObservationFactWriter

        def writer_factory(*args, **kwargs):
            writer = writer_class(*args, **kwargs)
            write = writer.write_fact

            def held_write(*write_args, **write_kwargs):
                entered.set()
                release.wait(3)
                return write(*write_args, **write_kwargs)
            writer.write_fact = held_write
            return writer

        def small_queue(factory, **kwargs):
            return SpotObservationQueue(factory, capacity=1, **kwargs)

        spot.config.SPOT_OBSERVATION_FACT_ENABLED = True
        with patch.object(spot, 'SpotObservationFactWriter', writer_factory), \
                patch.object(spot, 'SpotObservationQueue', small_queue):
            await self.start()
            try:
                self.assertTrue((await self.refresh()).accepted)
                self.assertTrue(await asyncio.to_thread(entered.wait, 2))
                middle = await self.refresh()
                self.assertEqual((middle.status, middle.reason), ('REJECTED_LIMIT', 'pending_item_limit'))
                self.assertEqual(spot.get_spot_temperature_poll_snapshot()['spot_poll_seq'], 2)
            finally:
                release.set()
            owner = spot._spot_observation_queue
            deadline = asyncio.get_running_loop().time()+3
            while owner.snapshot()['pending_write_count'] and asyncio.get_running_loop().time() < deadline:
                await asyncio.sleep(.01)
            self.assertEqual(owner.snapshot()['pending_write_count'], 0)
            self.assertTrue((await self.refresh()).accepted)
            self.assertFalse(await spot._stop_spot_poll_loop())
        recorder = spot._spot_temperature_production
        state = recorder.snapshot()
        self.assertEqual((state['produced_count'], state['accepted_count'], state['rejected_count']), (3, 2, 1))
        ranges = [row for row in self.records(recorder) if row.get('kind') == 'temperature_disposition_range']
        self.assertEqual([(row['first_producer_seq'], row['reason']) for row in ranges], [(2, 'pending_item_limit')])
        with (self.root/'spot_observation_fact.csv').open(encoding='utf-8-sig', newline='') as handle:
            self.assertEqual([row['spot_observation_key'] for row in csv.DictReader(handle)],
                             ['u04-boundary:1', 'u04-boundary:3'])

    async def test_worker_error_after_ordinary_commit_cannot_replace_missing_terminal_evidence(self):
        await self.start()
        recorder = spot._spot_temperature_production
        flush = recorder._trace.flush

        def fail_after_commit(*, force=False):
            result = flush(force=force)
            if not recorder._trace.snapshot()['pending_segments']:
                raise RuntimeError('injected error after ordinary trace commit')
            return result

        with patch.object(recorder._trace, 'flush', fail_after_commit):
            self.assertTrue(await asyncio.to_thread(recorder._finished.wait, 3))
        state = recorder.snapshot()
        self.assertTrue(state['writer_failed'])
        self.assertTrue(state['released'], 'resource release is distinct from terminal evidence')
        self.assertFalse(state['evidence_complete'])
        self.assertFalse(await spot._stop_spot_poll_loop())
        with self.assertRaisesRegex(RuntimeError, 'terminal evidence is incomplete'):
            await self.start()
        self.assertIs(spot._spot_temperature_production, recorder)


if __name__ == '__main__':
    unittest.main()
