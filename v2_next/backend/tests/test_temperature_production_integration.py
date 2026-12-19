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
from backend.FacilityData.persistence_pressure import StoragePressureSample, storage_pressure_report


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
        self.real_poll_loop = spot._spot_poll_loop
        self.stack.enter_context(patch.object(spot, '_spot_poll_loop', idle_controller))
        self.socket_guards = [self.stack.enter_context(patch.object(
            socket.socket, name, side_effect=AssertionError('real socket forbidden')))
            for name in ('connect', 'connect_ex', 'sendto')]
        self.body = '500'
        if os.environ.get('TEMPERATURE_GOAL_PACKAGE'):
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

    async def test_data_written_without_matching_evidence_stays_pending(self):
        spot.config.SPOT_OBSERVATION_FACT_ENABLED = True
        await self.start()
        recorder = spot._spot_temperature_production
        publish = recorder._trace._publish
        blocked = [True]

        def publication(segment):
            if blocked[0] and any(json.loads(row).get('kind') == 'temperature_output_result' for row in segment.records):
                raise PermissionError('synthetic output evidence publication failure')
            return publish(segment)

        with patch.object(recorder._trace, '_publish', side_effect=publication):
            try:
                self.assertTrue((await self.refresh()).accepted)
                owner = spot._spot_observation_queue
                for _ in range(500):
                    if owner.snapshot()['completed_count'] == 1:
                        break
                    await asyncio.sleep(.01)
                self.assertEqual(owner.snapshot()['completed_count'], 1)
                path = owner.admission_binding.destination_path
                original = path.read_bytes()
                self.assertTrue(original)
                outcomes = owner.snapshot()['temperature_persistence_outcomes']
                self.assertEqual(outcomes['current_state_contract'], 'REQUIRED_SINK_CURRENT_STATES_V1')
                self.assertTrue(outcomes['current_state_counts_reconciled'])
                self.assertEqual(outcomes['current_state_counts']['temperature_fact'], {
                    'COMMITTED': 0, 'DATA_WRITTEN_EVIDENCE_PENDING': 1, 'RECOVERY_PENDING': 0,
                    'UNCERTAIN': 0, 'PENDING': 0, 'FAILED': 0})
                report = storage_pressure_report(samples=tuple(owner.storage_pressure_samples()))
                published = next(item['output_states'] for item in report['destinations'] if item['sink_id'] == 'temperature_fact')
                self.assertEqual(published['scope'], 'owner_generation')
                self.assertEqual(published['counts'], outcomes['current_state_counts']['temperature_fact'])
                self.assertFalse(owner.snapshot()['writes_drained'])
                for _ in range(500):
                    if recorder._trace.snapshot()['failure_count']:
                        break
                    await asyncio.sleep(.01)
                self.assertGreater(recorder._trace.snapshot()['failure_count'], 0)
                self.assertEqual(path.read_bytes(), original)
                blocked[0] = False
                for _ in range(500):
                    outcomes = owner.snapshot()['temperature_persistence_outcomes']
                    if outcomes['current_state_counts']['temperature_fact']['COMMITTED'] == 1:
                        break
                    await asyncio.sleep(.01)
                self.assertEqual(outcomes['current_state_counts']['temperature_fact'], {
                    'COMMITTED': 1, 'DATA_WRITTEN_EVIDENCE_PENDING': 0, 'RECOVERY_PENDING': 0,
                    'UNCERTAIN': 0, 'PENDING': 0, 'FAILED': 0})
                report = storage_pressure_report(samples=tuple(owner.storage_pressure_samples()))
                published = next(item['output_states'] for item in report['destinations'] if item['sink_id'] == 'temperature_fact')
                self.assertEqual(published['counts']['COMMITTED'], 1)
                self.assertEqual(path.read_bytes(), original, 'evidence retry rewrote already confirmed fact data')
                self.assertFalse(await spot._stop_spot_poll_loop(), 'output evidence failure history was erased')
            finally:
                blocked[0] = False
        records = [row for row in self.records(recorder) if row.get('kind') == 'temperature_output_result']
        self.assertEqual(len(records), 1)
        self.assertEqual(records[0]['observation_key'], 'u04-boundary:1')
        self.assertEqual(records[0]['owner_instance_id'], owner.admission_binding.owner_instance_id)
        self.assertEqual(records[0]['config_generation'], owner.admission_binding.config_generation)
        with path.open(encoding='utf-8-sig', newline='') as handle:
            reader = csv.DictReader(handle)
            rows = list(reader)
        self.assertEqual(len(rows), 1)
        expected = {'contract_version': 'SPOT_OBSERVATION_FACT_ROW_CONTENT_V1',
                    'columns': reader.fieldnames, 'values': [rows[0][key] for key in reader.fieldnames]}
        encoded = json.dumps(expected, ensure_ascii=False, allow_nan=False,
                             sort_keys=True, separators=(',', ':')).encode()
        self.assertEqual(records[0]['output_payload_hash'], hashlib.sha256(encoded).hexdigest())

    async def test_terminal_output_summary_matches_completed_runtime_evidence(self):
        spot.config.SPOT_OBSERVATION_FACT_ENABLED = True
        await self.start()
        self.assertTrue((await self.refresh()).accepted)
        self.assertTrue(await spot._stop_spot_poll_loop())
        recorder = spot._spot_temperature_production
        state = recorder.snapshot()
        summary = next(row for row in self.records(recorder) if row.get('kind') == 'temperature_producer_summary')
        self.assertTrue(state['output_evidence_complete'])
        self.assertEqual(summary['output_evidence_complete'], state['output_evidence_complete'])

    async def test_terminal_publication_failure_preserves_completed_outputs_and_failure_history(self):
        spot.config.SPOT_OBSERVATION_FACT_ENABLED = True
        await self.start()
        self.assertTrue((await self.refresh()).accepted)
        recorder = spot._spot_temperature_production
        for _ in range(300):
            if recorder.snapshot()['committed_output_count'] == 1:
                break
            await asyncio.sleep(.01)
        self.assertEqual(recorder.snapshot()['committed_output_count'], 1)
        publish = recorder._trace._publish
        failed = [False]

        def fail_terminal_once(segment):
            if not failed[0] and any(json.loads(row).get('kind') == 'temperature_producer_summary' for row in segment.records):
                failed[0] = True
                raise PermissionError('synthetic terminal evidence publication failure')
            return publish(segment)

        with patch.object(recorder._trace, '_publish', side_effect=fail_terminal_once):
            self.assertFalse(await spot._stop_spot_poll_loop())
            for _ in range(500):
                if recorder.snapshot()['released']:
                    break
                await asyncio.sleep(.01)
        state = recorder.snapshot()
        self.assertTrue(failed[0])
        self.assertTrue(state['released'])
        self.assertTrue(state['output_evidence_complete'])
        self.assertGreater(state['trace']['failure_count'], 0)
        self.assertFalse(spot.get_spot_poll_shutdown_status()['complete'])
        self.assertFalse(recorder.close(0))
        spot.config.SPOT_OBSERVATION_FACT_ENABLED = False
        with self.assertRaisesRegex(RuntimeError, 'temperature output evidence'):
            await self.start()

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

    async def test_application_container_temperature_fact_direct_audit(self):
        from scripts.validate_persistence_outputs import audit_temperature_outputs
        self.stack.enter_context(patch.dict(os.environ, {'SFL_PERSISTENCE_TRACE_FORMAT': 'container-v2'}))
        spot.config.SPOT_OBSERVATION_FACT_ENABLED = True
        await self.start()
        with patch.object(spot, '_SPOT_RUNTIME_GIT_COMMIT', 'a' * 40):
            self.assertTrue((await self.refresh()).accepted)
            self.assertTrue((await self.refresh()).accepted)
        fact = spot._spot_observation_queue.admission_binding.destination_path
        self.assertTrue(await spot._stop_spot_poll_loop())
        recorder = spot._spot_temperature_production
        traces = sorted(recorder.trace_root.glob('*.tracepack'))
        result = audit_temperature_outputs([(str(fact), fact)], traces)
        self.assertEqual(result['status'], 'VERIFIED', result)
        self.assertEqual(result['accepted_count'], 2)

    async def test_applied_temperature_settings_follow_the_fact_and_its_closeout(self):
        from backend.app import app
        from backend.FacilityData.spot_observation_fact import build_spot_observation_fact_manifest
        from scripts.validate_persistence_outputs import audit_temperature_outputs

        spot.config.SPOT_OBSERVATION_FACT_ENABLED = True
        await self.start()
        identities, files = [], []
        with patch.object(spot, '_SPOT_RUNTIME_GIT_COMMIT', 'a' * 40):
            async with httpx.AsyncClient(transport=httpx.ASGITransport(app), base_url='http://local.test') as client:
                self.assertIsNone((await client.get('/api/spot/config')).json()['temperature_settings_identity'])
                for destination, threshold in ((self.root, 2.0), (self.root/'B', 3.0)):
                    spot.config.LOG_PATH = str(destination)
                    with patch.object(spot.config, 'SPOT_LOW_SIGNAL_THRESHOLD_PC', threshold):
                        self.assertTrue((await self.refresh()).accepted)
                    config = (await client.get('/api/spot/config')).json()['temperature_settings_identity']
                    health = (await client.get('/health')).json()['spot_temperature']
                    self.assertEqual(config, health['settings_identity'])
                    self.assertEqual(config['observation_key'], f"{health['spot_service_instance_id']}:{health['spot_poll_seq']}")
                    self.assertEqual(config['settings']['low_signal_threshold_pc'], threshold)
                    self.assertNotIn('boundary.invalid', json.dumps(config))
                    self.assertNotIn('settings_file_sha256', config)
                    identities.append(config)
                    files.append(spot._spot_observation_queue.admission_binding.destination_path)
        self.assertTrue(await spot._stop_spot_poll_loop())
        recorder = spot._spot_temperature_production
        self.assertNotEqual(identities[0]['settings_fingerprint_sha256'], identities[1]['settings_fingerprint_sha256'])
        settings_by_seq = {row['producer_seq']: row['temperature_settings_identity']
                           for row in self.records(recorder) if row.get('kind') == 'temperature_production'}
        self.assertEqual(settings_by_seq, dict(enumerate(identities, 1)))
        for file in files:
            summary = spot.get_spot_observation_fact_manifest_summary(fact_path=file, allow_offline_rebuild=False)
            manifest = build_spot_observation_fact_manifest(fact_path=file, enabled=True, summary=summary)
            self.assertEqual(manifest['sha256'], hashlib.sha256(file.read_bytes()).hexdigest())
        traces = sorted(recorder.trace_root.glob('*.trace.jsonl'))
        pairs = [(str(path), path) for path in files]
        audit = audit_temperature_outputs(pairs, traces)
        self.assertEqual(audit['status'], 'VERIFIED', audit)
        self.assertEqual(audit['settings_identity'], {'status': 'VERIFIED', 'row_counts': {'verified': 2}})

        for case, expected in (('wrong_build', 'FAIL'), ('missing', 'INCOMPLETE')):
            with self.subTest(case=case):
                folder = self.root/case
                folder.mkdir()
                copies = []
                for path in traces:
                    records = [json.loads(line) for line in path.read_text(encoding='utf-8').splitlines()]
                    for row in records:
                        if row.get('kind') == 'temperature_production' and row['producer_seq'] == 2:
                            if case == 'wrong_build':
                                row['temperature_settings_identity']['build_git_commit'] = 'b' * 40
                            else:
                                del row['temperature_settings_identity']
                    path_copy = folder/path.name
                    path_copy.write_bytes(b''.join(json.dumps(row).encode('utf-8') + b'\n' for row in records))
                    copies.append(path_copy)
                observed = audit_temperature_outputs(pairs, copies)
                self.assertEqual(observed['settings_identity']['status'], expected, observed)
                if case == 'wrong_build':
                    self.assertIn('temperature_settings_identity_row_mismatch', observed['issues'])

    async def test_temperature_settings_without_build_stay_not_evaluated(self):
        from scripts.validate_persistence_outputs import audit_temperature_outputs

        spot.config.SPOT_OBSERVATION_FACT_ENABLED = True
        await self.start()
        with patch.object(spot, '_SPOT_RUNTIME_GIT_COMMIT', None):
            self.assertTrue((await self.refresh()).accepted)
        self.assertTrue(await spot._stop_spot_poll_loop())
        self.assertIsNone(spot.get_spot_temperature_settings_identity()['build_git_commit'])
        file = spot._spot_observation_queue.admission_binding.destination_path
        traces = sorted(spot._spot_temperature_production.trace_root.glob('*.trace.jsonl'))
        audit = audit_temperature_outputs([(str(file), file)], traces)
        self.assertEqual(audit['status'], 'VERIFIED', audit)
        self.assertEqual(audit['settings_identity'], {'status': 'NOT_EVALUATED', 'row_counts': {'unknown_build': 1}})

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

    async def test_rv09_csv_trace_overflow_keeps_live_temperature_observations(self):
        from backend import app as backend_app
        from backend.FacilityData import service as plc_module
        from backend.FacilityData.persistence_trace import ADMISSION_REJECTION_RANGE_LIMIT
        from backend.FacilityData.persistence_validation import validate_csv_persistence_trace
        from backend.FacilityData.repository import CSVLoggerService
        from backend.FacilityData.schemas import FactoryData

        self.assertEqual(ADMISSION_REJECTION_RANGE_LIMIT, 4096)
        csv_root = self.root / 'csv'
        csv_root.mkdir()
        logger = CSVLoggerService()
        logger.apply_config(log_path=csv_root, auto_save=True)
        invalid_value = FactoryData(Time='2026-11-27T09:00:00+09:00')
        invalid_value.Press = float('nan')
        blocked = threading.Event()
        blocked.set()
        publish_attempted = threading.Event()
        original_replace = Path.replace
        csv_trace_root = csv_root / '.sfl_trace'

        def fail_csv_trace_replace(path, target):
            destination = Path(target)
            if blocked.is_set() and destination.is_relative_to(csv_trace_root) and destination.suffix == '.jsonl':
                publish_attempted.set()
                raise OSError('injected CSV trace publication failure')
            return original_replace(path, target)

        def enqueue_through(first, last):
            for sequence in range(first, last + 1):
                enabled = sequence % 2 == 1
                logger.apply_config(auto_save=enabled)
                receipt = logger.enqueue_detailed(invalid_value)
                self.assertEqual(receipt['producer_seq'], sequence)
                if enabled:
                    self.assertIn(receipt['status'], ('INVALID', 'REJECTED_LIMIT'))
                else:
                    self.assertEqual(receipt['status'], 'DISABLED')

        async def receive_device_response(request):
            self.assertEqual(request.url.host, 'boundary.invalid')
            return httpx.Response(200, text=self.body, request=request)

        spot.config.SPOT_OBSERVATION_FACT_ENABLED = True
        events = []
        async with (httpx.AsyncClient(transport=httpx.MockTransport(receive_device_response)) as device,
                    httpx.AsyncClient(transport=httpx.ASGITransport(app=backend_app.app),
                                      base_url='http://rv09.invalid') as api):
            async def observe(stage, previous):
                async with asyncio.timeout(5):
                    while True:
                        response = await api.get('/health')
                        self.assertEqual(response.status_code, 200)
                        report = response.json()
                        temperature = report['spot_temperature']
                        sequence = temperature.get('spot_poll_seq') or 0
                        if sequence > previous:
                            storage = report['storage_persistence']
                            current = spot.get_spot_temperature_poll_snapshot()
                            if current is not None and current['spot_poll_seq'] == sequence:
                                self.assertEqual(temperature['spot_observation_seq'], sequence)
                                self.assertEqual(temperature['spot_poll_status'], 'success')
                                self.assertEqual(temperature['spot_source_freshness'], 'fresh')
                                self.assertEqual(temperature['temperature_value_origin'], 'current_observation')
                                self.assertEqual(storage['historical_integrity']['status'], 'FAILURE_OBSERVED')
                                self.assertGreater(storage['historical_integrity']['counts']['csv']['trace_failure_count'], 0)
                                events.append({'stage': stage, 'sequence': sequence,
                                               'completed_at': current['spot_last_poll_completed_at'],
                                               'value_c': current['spot_temperature_observed_c'],
                                               'temperature': temperature, 'storage': storage})
                                return sequence
                        await asyncio.sleep(0.025)

            with (patch.object(Path, 'replace', fail_csv_trace_replace),
                  patch.object(plc_module, 'logger_service', logger),
                  patch.object(spot, '_spot_poll_loop', self.real_poll_loop),
                  patch.object(spot, '_get_http_client', return_value=device),
                  patch.object(spot, '_schedule_spot_diagnostics_for_poll'),
                  patch.object(spot.config, 'SPOT_REFRESH_INTERVAL', 0.5)):
                logger.start()
                try:
                    enqueue_through(1, 1)
                    self.assertTrue(await asyncio.to_thread(publish_attempted.wait, 5))
                    async with asyncio.timeout(3):
                        while not logger.get_storage_failure_counts()['trace_failure_count']:
                            await asyncio.sleep(0.025)
                    await spot._start_spot_poll_loop(storage_sample_provider=logger.get_storage_pressure_samples)
                    sequence = await observe('publication-failed', 0)
                    await asyncio.to_thread(enqueue_through, 2, 2048)
                    sequence = await observe('ranges-pending', sequence)
                    await asyncio.to_thread(enqueue_through, 2049, 4097)
                    overflowing = logger.get_runtime_state()['admission_summary']
                    self.assertEqual((overflowing['produced_count'], overflowing['outcome_range_count'],
                                      overflowing['omitted_outcome_count']), (4097, 4096, 1))
                    self.assertTrue(overflowing['details_incomplete'])
                    sequence = await observe('overflow-while-publication-failed', sequence)
                    await observe('next-poll-while-overflow-persists', sequence)
                    blocked.clear()
                    async with asyncio.timeout(20):
                        while logger.get_runtime_state()['admission_summary']['pending_outcome_count']:
                            await asyncio.sleep(0.05)
                finally:
                    blocked.clear()
                    temperature_stopped = await spot._stop_spot_poll_loop()
                    csv_stopped = await asyncio.to_thread(logger.stop, timeout_sec=15,
                                                         finalize_spot_image_manifest=False,
                                                         finalize_spot_observation_manifest=False)
        self.assertTrue(temperature_stopped)
        self.assertFalse(csv_stopped, 'recorded CSV trace failure must survive publisher recovery')
        self.assertIsNone(logger.thread)
        self.assertEqual(len({entry['completed_at'] for entry in events}), 4)
        paths = sorted(csv_trace_root.rglob('*.trace.jsonl'))
        audit = validate_csv_persistence_trace(paths, data_roots=[csv_root])
        self.assertEqual(audit['csv_integrity_status'], 'INCOMPLETE')
        self.assertIn('reported_admission_detail_loss', audit['csv_integrity_issues'])
        self.assertIn('csv_admissions_rejected', audit['csv_integrity_issues'])
        self.assertEqual(audit['admission_totals'], dict(produced_count=4097, accounted_count=4097,
                         unaccounted_count=0, accepted_count=0, excluded_count=2048,
                         rejected_count=2049, after_producer_seq=0, last_producer_seq=4097))
        (self.root / 'rv09.json').write_text(json.dumps({'observations': events, 'overflow': overflowing,
            'shutdown': {'temperature': temperature_stopped, 'csv': csv_stopped}, 'csv_audit': audit},
            ensure_ascii=False, indent=2, allow_nan=False) + '\n', encoding='utf-8')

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
            write = writer.write_fact_detailed

            def held_write(*write_args, **write_kwargs):
                entered.set()
                release.wait(3)
                return write(*write_args, **write_kwargs)
            writer.write_fact_detailed = held_write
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

    async def test_spool_recovery_commits_original_output_context_without_a_second_data_row(self):
        writer_class = spot.SpotObservationFactWriter
        source_hashes = []

        def writer_factory(*args, **kwargs):
            writer = writer_class(*args, **kwargs)
            append = writer._append_fact
            write = writer.write_fact_detailed
            attempts = [0]

            def fail_first_append(*values, **options):
                attempts[0] += 1
                if attempts[0] == 1:
                    raise OSError('synthetic first data append failure')
                return append(*values, **options)

            def capture_source(snapshot, **options):
                source_hashes.append(hashlib.sha256(json.dumps(snapshot, sort_keys=True,
                    ensure_ascii=False, allow_nan=False, separators=(',', ':')).encode()).hexdigest())
                return write(snapshot, **options)

            writer._append_fact = fail_first_append
            writer.write_fact_detailed = capture_source
            return writer

        spot.config.SPOT_OBSERVATION_FACT_ENABLED = True
        with patch.object(spot, 'SpotObservationFactWriter', writer_factory):
            await self.start()
            self.assertTrue((await self.refresh()).accepted)
            owner = spot._spot_observation_queue
            for _ in range(300):
                if owner.snapshot()['completed_count'] == 1:
                    break
                await asyncio.sleep(.01)
            self.assertEqual(owner.snapshot()['completed_count'], 1)
            source = owner.snapshot()['temperature_persistence_outcomes']
            self.assertEqual(source['current_state_counts']['temperature_fact']['RECOVERY_PENDING'], 1)
            spool = owner._writer._active_spool_segment
            metadata = json.loads(spool.read_text(encoding='utf-8').splitlines()[0])['_sfl_output_v1']
            self.assertEqual(metadata['observation_key'], 'u04-boundary:1')
            self.assertEqual(metadata['scope_id'], spot._spot_temperature_production.scope_id)
            self.assertEqual(metadata['owner_instance_id'], owner.admission_binding.owner_instance_id)
            self.assertEqual(metadata['config_generation'], owner.admission_binding.config_generation)
            self.assertEqual(metadata['source_payload_hash'], source_hashes[0])
            for _ in range(600):
                source = owner.snapshot()['temperature_persistence_outcomes']
                if source['current_state_counts']['temperature_fact']['COMMITTED'] == 1:
                    break
                await asyncio.sleep(.01)
            self.assertEqual(source['current_state_counts']['temperature_fact'], {
                'COMMITTED': 1, 'DATA_WRITTEN_EVIDENCE_PENDING': 0, 'RECOVERY_PENDING': 0,
                'UNCERTAIN': 0, 'PENDING': 0, 'FAILED': 0})
            self.assertEqual(owner.snapshot()['spool_pending_count'], 0)
            self.assertFalse(await spot._stop_spot_poll_loop(), 'original data failure history was erased')
        recorder = spot._spot_temperature_production
        outputs = [row for row in self.records(recorder) if row.get('kind') == 'temperature_output_result']
        self.assertEqual(len(outputs), 2)
        self.assertEqual({row['source_payload_hash'] for row in outputs}, set(source_hashes))
        self.assertEqual({row['observation_key'] for row in outputs}, {'u04-boundary:1'})
        self.assertEqual(recorder.snapshot()['expected_output_count'], 1)
        self.assertEqual(recorder.snapshot()['committed_output_count'], 1)
        with owner.destination_path.open(encoding='utf-8-sig', newline='') as handle:
            self.assertEqual([row['spot_observation_key'] for row in csv.DictReader(handle)], ['u04-boundary:1'])

    async def test_refused_output_append_keeps_source_owned_without_retaining_data_bodies(self):
        import sys
        spot.config.SPOT_OBSERVATION_FACT_ENABLED = True
        await self.start()
        recorder = spot._spot_temperature_production
        append = recorder._trace.append
        blocked = [True]
        entered = threading.Event()

        def refuse_output(record):
            if record.get('kind') == 'temperature_output_result' and blocked[0]:
                entered.set()
                return None
            return append(record)

        with patch.object(recorder._trace, 'append', side_effect=refuse_output):
            try:
                self.assertTrue((await self.refresh()).accepted)
                self.assertTrue(await asyncio.to_thread(entered.wait, 3))
                owner = spot._spot_observation_queue
                original = owner.destination_path.read_bytes()
                state = owner.snapshot()
                self.assertEqual((state['completed_count'], state['inflight']), (0, True))
                self.assertEqual(state['temperature_persistence_outcomes']['current_state_counts']
                                 ['temperature_fact']['DATA_WRITTEN_EVIDENCE_PENDING'], 1)
                frame = sys._current_frames()[owner._thread.ident]
                while frame is not None and frame.f_code.co_name != '_run_owned':
                    frame = frame.f_back
                self.assertIsNotNone(frame)
                for name in ('stored', 'decoded', 'outcome', 'source_digest'):
                    self.assertIsNone(frame.f_locals[name], f'{name} retained a data body through evidence backoff')
                frame = None
                self.assertFalse(await asyncio.to_thread(owner.close, .02))
                recorder.freeze()
                self.assertEqual(recorder.snapshot()['open_output_source_count'], 1)
                self.assertFalse(recorder.snapshot()['terminal_evidence_committed'])
                self.assertEqual(owner.destination_path.read_bytes(), original)
            finally:
                blocked[0] = False
        self.assertTrue(await spot._stop_spot_poll_loop())
        self.assertEqual(owner.destination_path.read_bytes(), original)
        results = [row for row in self.records(recorder) if row.get('kind') == 'temperature_output_result']
        self.assertEqual(len(results), 1)
        self.assertTrue(recorder.snapshot()['output_evidence_complete'])

    async def test_accepted_output_source_failure_releases_only_explicit_incomplete_terminal(self):
        entered, release = threading.Event(), threading.Event()

        def fail_owner(*_args, **_kwargs):
            entered.set()
            release.wait(3)
            raise OSError('synthetic failure after source admission')

        spot.config.SPOT_OBSERVATION_FACT_ENABLED = True
        with patch.object(spot, 'SpotObservationFactWriter', fail_owner):
            await self.start()
            try:
                self.assertTrue(await asyncio.to_thread(entered.wait, 3))
                self.assertTrue((await self.refresh()).accepted)
            finally:
                release.set()
            owner = spot._spot_observation_queue
            await asyncio.to_thread(owner._thread.join, 3)
            self.assertFalse(owner._thread.is_alive())
            self.assertEqual(owner.snapshot()['temperature_persistence_outcomes']['current_state_counts']
                             ['temperature_fact']['PENDING'], 1)
            self.assertFalse(await spot._stop_spot_poll_loop())
        recorder = spot._spot_temperature_production
        state = recorder.snapshot()
        self.assertTrue(state['released'])
        self.assertTrue(state['terminal_evidence_committed'])
        self.assertEqual((state['expected_output_count'], state['reported_output_count']), (1, 0))
        self.assertFalse(state['output_evidence_complete'])
        spot.config.SPOT_OBSERVATION_FACT_ENABLED = False
        with self.assertRaisesRegex(RuntimeError, 'temperature output evidence is incomplete'):
            await self.start()

    async def test_idle_native_owner_failure_blocks_clean_stop_without_rewriting_committed_data(self):
        spot.config.SPOT_OBSERVATION_FACT_ENABLED = True
        await self.start()
        self.assertTrue((await self.refresh()).accepted)
        owner = spot._spot_observation_queue
        for _ in range(500):
            if owner.snapshot()['temperature_persistence_outcomes']['current_state_counts']['temperature_fact']['COMMITTED'] == 1:
                break
            await asyncio.sleep(.01)
        self.assertEqual(owner.snapshot()['temperature_persistence_outcomes']['current_state_counts']
                         ['temperature_fact']['COMMITTED'], 1)
        original = owner.destination_path.read_bytes()
        with patch('threading.excepthook') as uncaught, patch.object(
                owner, '_probe_storage_destinations', side_effect=ValueError('synthetic unexpected idle owner error')):
            await asyncio.to_thread(owner._thread.join, 3)
        self.assertFalse(owner._thread.is_alive())
        self.assertFalse(await spot._stop_spot_poll_loop(), 'exceptional owner exit was reported as clean')
        uncaught.assert_not_called()
        state = owner.snapshot()
        self.assertTrue(state['native_owner_failed'])
        self.assertEqual(state['write_failure_count'], 1)
        self.assertEqual(state['last_error_code'], 'native_owner_failed')
        self.assertEqual(state['last_failed_observation_key'], '')
        self.assertFalse(state['accepting'])
        self.assertFalse(state['writes_drained'])
        self.assertEqual(state['required_file_availability'], 'available', 'owner failure is not file corruption')
        self.assertTrue(all(sample.availability == 'blocked' and not sample.manual_recovery_required
                            for sample in owner.storage_pressure_samples()))
        self.assertEqual(owner.destination_path.read_bytes(), original)
        self.assertEqual(state['temperature_persistence_outcomes']['current_state_counts']
                         ['temperature_fact']['COMMITTED'], 1)
        result = await asyncio.wrap_future(owner.submit_detailed({
            'spot_service_instance_id': 'u04-boundary', 'spot_poll_seq': 2,
            'spot_last_poll_completed_at': '2026-11-04T00:00:00Z'}))
        self.assertEqual((result.status, result.reason), ('REJECTED_UNAVAILABLE', 'native_owner_failed'))
        self.assertEqual(owner.snapshot()['accepted_count'], 1)
        self.assertEqual(owner.snapshot()['budget_pending_bytes'], 0)
        with self.assertRaisesRegex(RuntimeError, 'observation persistence shutdown is incomplete'):
            await self.start()
        spot.config.SPOT_OBSERVATION_FACT_ENABLED = False
        with self.assertRaisesRegex(RuntimeError, 'observation persistence .*failure'):
            await self.start()

    async def test_prepared_admission_rechecks_native_owner_before_publishing_to_queue(self):
        from backend.FacilityData import spot_observation_queue as queue_module

        spot.config.SPOT_OBSERVATION_FACT_ENABLED = True
        await self.start()
        self.assertTrue((await self.refresh()).accepted)
        owner = spot._spot_observation_queue
        for _ in range(500):
            if owner.snapshot()['temperature_persistence_outcomes']['current_state_counts']['temperature_fact']['COMMITTED'] == 1:
                break
            await asyncio.sleep(.01)
        self.assertEqual(owner.snapshot()['accepted_count'], 1)
        self.assertEqual(owner.snapshot()['temperature_persistence_outcomes']['current_state_counts']
                         ['temperature_fact']['COMMITTED'], 1)
        original = owner.destination_path.read_bytes()
        entered, release = threading.Event(), threading.Event()
        encode = queue_module._encode_json_payload

        def paused_encode(value):
            entered.set()
            if not release.wait(5):
                raise TimeoutError('test did not release prepared admission')
            return encode(value)

        try:
            with patch.object(queue_module, '_encode_json_payload', paused_encode):
                future = owner.submit_detailed({
                    'spot_service_instance_id': 'u04-boundary', 'spot_poll_seq': 2,
                    'spot_last_poll_completed_at': '2026-11-04T00:00:00Z'})
                self.assertTrue(await asyncio.to_thread(entered.wait, 2))
                with patch('threading.excepthook'), patch.object(
                        owner, '_probe_storage_destinations', side_effect=ValueError('synthetic owner exit during encoding')):
                    await asyncio.to_thread(owner._thread.join, 3)
                self.assertFalse(owner._thread.is_alive())
                release.set()
                result = await asyncio.wrap_future(future)
                self.assertEqual((result.status, result.reason), ('REJECTED_UNAVAILABLE', 'native_owner_failed'))
        finally:
            release.set()
        self.assertFalse(await spot._stop_spot_poll_loop())
        state = owner.snapshot()
        self.assertEqual((state['accepted_count'], state['queue_depth'], state['pending_admission_count']), (1, 0, 0))
        self.assertEqual((state['budget_pending_count'], state['budget_pending_bytes'],
                          state['budget_preparation_characters']), (0, 0, 0))
        self.assertEqual(owner.destination_path.read_bytes(), original)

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
