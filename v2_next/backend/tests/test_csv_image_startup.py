"""CSV startup must not wait for historical image-manifest initialization."""
import asyncio
import csv
import hashlib
import io
import json
import os
import sys
import tempfile
import threading
import time
import unittest
from concurrent.futures import ThreadPoolExecutor
from contextlib import ExitStack, contextmanager
from datetime import datetime, timezone
from itertools import product
from pathlib import Path
from unittest.mock import patch

from PIL import Image

from backend.FacilityData.drivers import spot_api
from backend.FacilityData.repository import CSVLoggerService, CSVOutputBudgetExceeded
from backend.FacilityData import spot_image_fact
from backend.FacilityData.spot_image_fact import SpotImageCaptureWriter
from backend.FacilityData.persistence_pressure import StoragePressureController


class CsvImageStartupTests(unittest.TestCase):
    def test_image_manifest_content_admission_and_shared_references(self):
        from backend.FacilityData.persistence_payload import decoded_string_bytes
        from backend.FacilityData.repository import _image_manifest_content_capacity

        limit = self.logger.get_runtime_state()['pending_payload_byte_limit']
        timestamp = 'shared timestamp ' * 10000
        stats = spot_api.get_spot_image_capture_manifest_stats
        with patch.object(spot_api, '_spot_image_capture_last_write_at', timestamp):
            for path in ('images', '画像🙂', str(self.root / 'absolute画像'), '   images   ', '   '):
                with self.subTest(path=path), patch.object(spot_api.config, 'SPOT_IMAGE_CAPTURE_PATH', path):
                    writer = spot_api._get_spot_image_capture_writer()
                    capacity = _image_manifest_content_capacity(self.root, path)
                    for wait in (False, True):
                        with self.subTest(wait=wait):
                            with ExitStack() as resources, self.logger._reserve_csv_output(limit - capacity + 1), \
                                    patch.object(spot_api, 'get_spot_image_capture_manifest_stats',
                                                 side_effect=AssertionError('getter before admission')):
                                with self.assertRaises(CSVOutputBudgetExceeded):
                                    self.logger._spot_image_fact_manifest(self.root, wait_for_manifest=wait,
                                                                         content_resources=resources)
                            observed = []

                            def get_stats(**kwargs):
                                observed.append(self.logger.get_runtime_state()['pending_payload_bytes'])
                                return stats(**kwargs)

                            with self.logger._reserve_csv_output(limit - capacity):
                                with ExitStack() as resources, patch.object(
                                        spot_api, 'get_spot_image_capture_manifest_stats', get_stats):
                                    manifest = self.logger._spot_image_fact_manifest(
                                        self.root, wait_for_manifest=wait, content_resources=resources)
                                    self.assertEqual(observed, [limit])
                                    self.assertEqual(self.logger.get_runtime_state()['pending_payload_bytes'], limit)
                                    self.assertIs(manifest['last_write_at'], timestamp)
                                    self.assertEqual(manifest['sha256'], writer.fact_sha256)
                                    fresh = decoded_string_bytes([manifest['fact_path'], manifest['capture_root'],
                                                                  manifest['sha256'], manifest['mode']])
                                    self.assertLessEqual(fresh, capacity)
                                    self.assertLess(capacity, len(timestamp))
                                    manifest = None
                                self.assertEqual(self.logger.get_runtime_state()['pending_payload_bytes'], limit - capacity)
                            self.assertEqual(self.logger.get_runtime_state()['pending_payload_bytes'], 0)

    def test_image_manifest_helper_errors_clear_before_caller_release(self):
        from backend.FacilityData.repository import _image_manifest_content_capacity

        spot_api._get_spot_image_capture_writer()
        original_health = spot_api.get_spot_image_capture_health
        held_errors = []
        capacity = _image_manifest_content_capacity(self.root, 'spot_images')
        for attempt in range(3):
            with self.subTest(attempt=attempt):
                frames = []

                def fail_health(**kwargs):
                    health = original_health(**kwargs)
                    frames.append(sys._getframe())
                    raise ValueError('injected health error after digest creation')

                with ExitStack() as resources, patch.object(spot_api, 'get_spot_image_capture_health', fail_health):
                    try:
                        self.logger._spot_image_fact_manifest(self.root, content_resources=resources)
                    except RuntimeError as exc:
                        held_errors.append(exc)
                    else:
                        self.fail('helper error hidden')
                    self.assertEqual(self.logger.get_runtime_state()['pending_payload_bytes'], capacity)
                    self.assertTrue(all(not frame.f_locals for frame in frames))
                    error = held_errors[-1]
                    while error:
                        trace = error.__traceback__
                        while trace:
                            if trace.tb_frame.f_code.co_name == '_spot_image_fact_manifest':
                                self.assertTrue(all(trace.tb_frame.f_locals.get(name) in (None, '')
                                                    for name in ('raw_capture_path', 'runtime_stats', 'health', 'mode', 'capture_root')))
                            trace = trace.tb_next
                        error = error.__cause__
                self.assertEqual(self.logger.get_runtime_state()['pending_payload_bytes'], 0)
        self.assertEqual(len(held_errors), 3)

    def test_image_manifest_content_stays_reserved_until_sidecar_render(self):
        from backend.FacilityData.persistence_payload import decoded_string_bytes, prepare_json_payload

        writer = spot_api._get_spot_image_capture_writer()
        image = io.BytesIO()
        Image.new('RGB', (2, 2), (12, 34, 56)).save(image, format='JPEG')
        writer.write_capture(image_bytes=image.getvalue(), captured_at=1782910800.123456,
                             source_url='http://synthetic.invalid/image.jpg', source='test', image_age_ms=0.0,
                             link_checked_at=None, observation_snapshot=None)
        entered, returned, rendered = [], [], []
        limit = self.logger.get_runtime_state()['pending_payload_byte_limit']
        target = self.logger._spot_image_fact_manifest.__func__.__code__

        def observe(frame, event, arg):
            if frame.f_code is target:
                if event == 'call':
                    entered.append(self.logger.get_runtime_state()['pending_payload_bytes'])
                elif event == 'return' and isinstance(arg, dict):
                    owned = decoded_string_bytes([arg['fact_path'], arg['capture_root'], arg['sha256'], arg['mode']])
                    returned.append((self.logger.get_runtime_state()['pending_payload_bytes'] - entered[-1], owned))
            elif event == 'call' and frame.f_code is json.dumps.__code__:
                value = frame.f_locals.get('obj')
                if isinstance(value, dict) and 'schema_metadata' in value:
                    _, _, characters, width = prepare_json_payload(value, limit, indent=2, allow_nan=True)
                    output_credit = characters * (width + 8) + 2 * io.DEFAULT_BUFFER_SIZE
                    rendered.append(self.logger.get_runtime_state()['pending_payload_bytes'] - output_credit)

        previous = sys.getprofile()
        try:
            sys.setprofile(observe)
            metadata = self.open_csv()
        finally:
            sys.setprofile(previous)
        self.assertEqual(len(returned), 1)
        credit, owned = returned[0]
        self.assertGreaterEqual(credit, owned, 'fresh image manifest contents have no retained reservation')
        self.assertTrue(rendered)
        self.assertTrue(all(value >= credit for value in rendered))
        self.assertEqual(metadata['spot_image_fact_manifest']['sha256'], writer.fact_sha256)
        self.assertEqual(self.logger.get_runtime_state()['pending_payload_bytes'], 0)

    def test_final_image_json_exact_budget_and_native_newlines(self):
        from backend.FacilityData.persistence_payload import decoded_string_bytes

        original_reserve = self.logger._reserve_csv_output
        original_dumps, original_write, original_replace = json.dumps, Path.write_text, Path.replace
        limit = self.logger.get_runtime_state()['pending_payload_byte_limit']
        for directory in ('images', '画像', '画像🙂'):
            with self.subTest(directory=directory), patch.object(spot_api.config, 'SPOT_IMAGE_CAPTURE_PATH', directory):
                spot_api._get_spot_image_capture_writer()
                source = self.logger._spot_image_fact_manifest(self.root)
                expected_text = original_dumps(source, ensure_ascii=False, indent=2, sort_keys=True)
                expanded = expected_text.replace('\n', os.linesep)
                native_bytes = expanded.encode('utf-8')
                content_peak = max(2 * decoded_string_bytes(expected_text),
                                   decoded_string_bytes(expected_text) + decoded_string_bytes(expanded)
                                   + len(native_bytes))
                reserved, events = [], []

                @contextmanager
                def reserve(size):
                    reserved.append(size)
                    with original_reserve(size):
                        yield

                def render(value, *args, **kwargs):
                    if isinstance(value, dict) and 'capture_root' in value:
                        events.append(('render', self.logger.get_runtime_state()['pending_payload_bytes']))
                    return original_dumps(value, *args, **kwargs)

                def write(path, data, *args, **kwargs):
                    if path.name.endswith('.json.tmp'):
                        events.append(('write', self.logger.get_runtime_state()['pending_payload_bytes']))
                    return original_write(path, data, *args, **kwargs)

                def replace(path, target):
                    if path.name.endswith('.json.tmp'):
                        events.append(('replace', self.logger.get_runtime_state()['pending_payload_bytes']))
                    return original_replace(path, target)

                with patch.object(self.logger, '_reserve_csv_output', reserve), \
                        patch.object(json, 'dumps', render), patch.object(Path, 'write_text', write), \
                        patch.object(Path, 'replace', replace):
                    final_path = self.logger.write_spot_image_fact_final_manifest()
                    source_credit, output_credit = reserved
                    workspace = source_credit + output_credit
                    self.assertGreater(source_credit, 0)
                    self.assertGreaterEqual(output_credit, content_peak + 2 * io.DEFAULT_BUFFER_SIZE)
                    self.assertEqual(events, [('render', workspace), ('write', workspace), ('replace', workspace)])
                    self.assertEqual(final_path.read_bytes(), native_bytes)
                    for shortage in (1, 0):
                        events.clear()
                        with original_reserve(limit - workspace + shortage):
                            if shortage:
                                with self.assertRaises(CSVOutputBudgetExceeded):
                                    self.logger.write_spot_image_fact_final_manifest()
                                self.assertEqual(events, [])
                            else:
                                self.logger.write_spot_image_fact_final_manifest()
                                self.assertEqual(events, [('render', limit), ('write', limit), ('replace', limit)])
                            self.assertEqual(self.logger.get_runtime_state()['pending_payload_bytes'],
                                             limit - workspace + shortage)
                        self.assertEqual(final_path.read_bytes(), native_bytes)
                        self.assertEqual(self.logger.get_runtime_state()['pending_payload_bytes'], 0)

    def test_final_image_json_errors_drop_frames_before_refund(self):
        spot_api._get_spot_image_capture_writer()
        csv_path = self.root / 'unmodified.csv'
        csv_path.write_bytes(b'Time,Spot\n2026-10-30T00:00:00,300\n')
        final_path = self.logger.write_spot_image_fact_final_manifest()
        originals = {path: path.read_bytes() for path in self.root.rglob('*') if path.is_file()}
        original_reserve = self.logger._reserve_csv_output
        original_dumps, original_write, original_replace = json.dumps, Path.write_text, Path.replace
        held_errors = []
        for phase in ('render', 'write', 'replace'):
            for attempt in range(2):
                with self.subTest(phase=phase, attempt=attempt):
                    frames, refunds = [], []

                    @contextmanager
                    def reserve(size):
                        with original_reserve(size):
                            try:
                                yield
                            finally:
                                caller = sys._getframe(1)
                                while caller and caller.f_code.co_name != 'write_spot_image_fact_final_manifest':
                                    caller = caller.f_back
                                self.assertIsNotNone(caller)
                                self.assertEqual(caller.f_locals['content'], '')
                                self.assertIsNone(caller.f_locals['prepared'])
                                self.assertTrue(frames)
                                self.assertTrue(all(not frame.f_locals for frame in frames))
                                refunds.append(size)

                    def render(value, *args, **kwargs):
                        content = original_dumps(value, *args, **kwargs)
                        if phase == 'render' and isinstance(value, dict) and 'capture_root' in value:
                            frames.append(sys._getframe())
                            raise ValueError('injected aggregate render failure')
                        return content

                    def write(path, data, *args, **kwargs):
                        count = original_write(path, data, *args, **kwargs)
                        if phase == 'write' and path.name.endswith('.json.tmp'):
                            frames.append(sys._getframe())
                            try:
                                raise OSError('injected completed temporary write failure')
                            except OSError as cause:
                                raise RuntimeError('injected chained write failure') from cause
                        return count

                    def replace(path, target):
                        if phase == 'replace' and path.name.endswith('.json.tmp'):
                            frames.append(sys._getframe())
                            raise PermissionError('injected replace denial')
                        return original_replace(path, target)

                    with patch.object(self.logger, '_reserve_csv_output', reserve), \
                            patch.object(json, 'dumps', render), patch.object(Path, 'write_text', write), \
                            patch.object(Path, 'replace', replace):
                        try:
                            self.logger.write_spot_image_fact_final_manifest()
                        except (ValueError, RuntimeError, PermissionError) as exc:
                            held_errors.append(exc)
                        else:
                            self.fail('injected final manifest failure was hidden')
                    self.assertEqual(len(refunds), 2)
                    self.assertEqual(self.logger.get_runtime_state()['pending_payload_bytes'], 0)
                    self.assertEqual({path: path.read_bytes() for path in originals}, originals)
        self.assertEqual(len(held_errors), 6)
        self.assertEqual(self.logger.write_spot_image_fact_final_manifest(), final_path)
        self.assertFalse(final_path.with_name(final_path.name + '.tmp').exists())
        self.assertEqual({path: path.read_bytes() for path in originals}, originals)

    def test_final_image_json_preflight_rejects_before_output(self):
        spot_api._get_spot_image_capture_writer()
        final_path = self.logger.write_spot_image_fact_final_manifest()
        original = final_path.read_bytes()
        malformed = dict(self.logger._spot_image_fact_manifest(self.root), last_write_at='bad\ud800text')
        for value, limit, error in ((malformed, 64 * 1024 * 1024, ValueError),
                                    (dict(malformed, last_write_at='x' * 4096), 1024, CSVOutputBudgetExceeded)):
            with self.subTest(error=error), patch.object(self.logger, '_spot_image_fact_manifest', return_value=value), \
                    patch('backend.FacilityData.repository.CSV_PENDING_PAYLOAD_BYTE_LIMIT', limit), \
                    patch.object(Path, 'write_text', side_effect=AssertionError('write before valid preflight')):
                with self.assertRaises(error):
                    self.logger.write_spot_image_fact_final_manifest()
                self.assertEqual(self.logger.get_runtime_state()['pending_payload_bytes'], 0)
                self.assertEqual(final_path.read_bytes(), original)
                self.assertFalse(final_path.with_name(final_path.name + '.tmp').exists())

    def test_final_image_manifest_respects_shared_output_budget(self):
        writer = spot_api._get_spot_image_capture_writer()
        image = io.BytesIO()
        Image.new('RGB', (2, 2), (12, 34, 56)).save(image, format='JPEG')
        writer.write_capture(image_bytes=image.getvalue(), captured_at=1782910800.123456,
                             source_url='http://synthetic.invalid/image.jpg', source='test', image_age_ms=0.0,
                             link_checked_at=None, observation_snapshot=None)
        final_path = self.logger.write_spot_image_fact_final_manifest()
        originals = {path: path.read_bytes() for path in self.root.rglob('*') if path.is_file()}
        limit = self.logger.get_runtime_state()['pending_payload_byte_limit']
        rendered = []
        original_dumps = json.dumps

        def observe(value, *args, **kwargs):
            if isinstance(value, dict) and 'capture_root' in value and 'fact_path' in value:
                rendered.append(True)
            return original_dumps(value, *args, **kwargs)

        with self.logger._reserve_csv_output(limit), patch.object(json, 'dumps', observe):
            with self.assertRaises(CSVOutputBudgetExceeded):
                self.logger.write_spot_image_fact_final_manifest()
            self.assertEqual(rendered, [], 'aggregate JSON rendered before budget admission')
            self.assertEqual(self.logger.get_runtime_state()['pending_payload_bytes'], limit)
        self.assertEqual(self.logger.get_runtime_state()['pending_payload_bytes'], 0)
        self.assertEqual({path: path.read_bytes() for path in originals}, originals)
        self.assertFalse(final_path.with_name(final_path.name + '.tmp').exists())
        self.assertEqual(json.loads(final_path.read_bytes())['sha256'], writer.fact_sha256)

    def setUp(self):
        self.stack = ExitStack()
        self.addCleanup(self.stack.close)
        self.addCleanup(spot_api._reset_spot_image_capture_state_for_tests)
        # Start/stop creates run-owned recorders that other test cases must not inherit.
        self.stack.enter_context(patch.object(spot_api, '_spot_temperature_production', None))
        self.stack.enter_context(patch.object(spot_api, '_spot_image_production', None))
        self.request_initializer = spot_api._request_spot_image_manifest_initialization
        self.initialization_request = self.stack.enter_context(
            patch.object(spot_api, '_request_spot_image_manifest_initialization'))
        self.root = Path(self.stack.enter_context(tempfile.TemporaryDirectory()))
        for name, value in {'LOG_PATH': self.root, 'SPOT_IMAGE_CAPTURE_ENABLED': True,
                            'SPOT_IMAGE_CAPTURE_MODE': 'all', 'SPOT_IMAGE_CAPTURE_PATH': 'spot_images'}.items():
            self.stack.enter_context(patch.object(spot_api.config, name, value))
        for name in ['_spot_image_capture_writer', '_spot_image_capture_writer_signature']:
            self.stack.enter_context(patch.object(spot_api, name, None))
        self.logger = CSVLoggerService(require_runtime_manifest_state=True)
        self.logger.apply_config(log_path=self.root, auto_save=True, csv_v1_enabled=False,
                                 csv_v2_enabled=True, csv_v2_operational_fields_enabled=True,
                                 csv_v2_temperature_hardening_enabled=True)
        # Isolate the image startup path; observation closeout has its own suite.
        self.stack.enter_context(patch.object(self.logger, '_spot_observation_fact_manifest',
                                             return_value={'enabled': False}))

    def open_csv(self):
        handle, writer = self.logger._open_v2_log_file('20261019_220821', 'Factory_Integrated_Log_v2')
        self.assertIsNotNone(handle)
        try:
            self.assertIsNotNone(writer)
            return json.loads(self.logger._current_v2_csv_path.with_suffix('.metadata.json').read_text(encoding='utf-8'))
        finally:
            if handle is not None:
                handle.close()

    def assert_pending(self, metadata):
        self.assertNotIn('spot_image_fact_manifest', metadata)
        self.assertFalse(metadata['spot_image_fact_closeout']['finalized'])
        self.assertFalse(metadata['spot_image_fact_closeout']['writes_drained'])
        self.assertEqual(metadata['spot_image_fact_closeout']['reason'], 'image-persistence-pending-at-open')
        self.assertFalse(self.logger._runtime_write_failure_observed)

    def test_poll_start_initializes_image_owner_without_capture(self):
        started, release = threading.Event(), threading.Event()
        initialize = SpotImageCaptureWriter._initialize_manifest_state
        owners = []

        def blocked(writer):
            owners.append(threading.current_thread())
            started.set()
            if not release.wait(5):
                raise TimeoutError('test initializer not released')
            initialize(writer)

        async def idle_poll():
            await asyncio.Event().wait()

        async def exercise():
            try:
                await asyncio.wait_for(spot_api.start_spot_poll_loop(), timeout=.5)
                self.assertTrue(await asyncio.to_thread(started.wait, .5),
                                'image owner did not start without a capture or UI request')
                task = spot_api._spot_poll_task
                self.assertFalse(task.done())
                await spot_api.start_spot_poll_loop()
                self.assertIs(spot_api._spot_poll_task, task)
                self.assertEqual(len(owners), 1)
                self.assertIsNot(owners[0], threading.current_thread())
                self.assertEqual(spot_api._spot_image_capture_enqueued_count, 0)
                self.assertEqual(spot_api._SPOT_IMAGE_CAPTURE_QUEUE.unfinished_tasks, 0)
            finally:
                release.set()
                self.assertTrue(await spot_api.stop_spot_poll_loop())
                self.assertTrue(spot_api.stop_spot_image_capture_writer(timeout_sec=2))

        with patch.object(spot_api, '_request_spot_image_manifest_initialization', self.request_initializer), \
                patch.object(SpotImageCaptureWriter, '_initialize_manifest_state', blocked), \
                patch.object(spot_api.config, 'SPOT_OBSERVATION_FACT_ENABLED', False), \
                patch.object(spot_api, '_get_spot_diagnostic_request_journal', return_value=None), \
                patch.object(spot_api, '_start_spot_http_transport'), \
                patch.object(spot_api, '_spot_poll_loop', idle_poll), \
                patch.object(spot_api, '_spot_poll_task', None), \
                patch.object(spot_api, '_spot_poll_running', False), \
                patch.object(spot_api, '_img_accepting_requests', False), \
                patch.object(spot_api, '_spot_diagnostic_journal_shutdown_started', False):
            asyncio.run(exercise())

    def test_fact_access_failure_survives_directory_probe_and_recovers(self):
        writer = SpotImageCaptureWriter(log_path=self.root / 'fact', capture_root=self.root / 'images')
        writer.write_capture(image_bytes=b'preserved capture', captured_at=1793106000.0,
                             source_url='http://spot.invalid/image.jpg', source='test',
                             image_age_ms=None, link_checked_at=None, observation_snapshot=None)
        original = writer.fact_path.read_bytes()
        file_open = Path.open
        blocked = [True]

        def open_file(path, mode='r', *args, **kwargs):
            if path == writer.fact_path and any(flag in mode for flag in ('+', 'a', 'w')) and blocked[0]:
                raise PermissionError('required fact file is temporarily locked')
            return file_open(path, mode, *args, **kwargs)

        with patch.object(Path, 'open', open_file):
            result = {item['sink_id']: item for item in writer.probe_storage_destinations(captured_at=1793106000.0)}
            self.assertEqual(result['image_fact']['probe_status'], 'available')
            self.assertEqual(result['image_fact'].get('current_storage_availability', 'unknown'), 'blocked')
            self.assertEqual(result['image_fact']['file_check_error_type'], 'PermissionError')
            self.assertFalse(result['image_fact']['manual_recovery_required'])
            self.assertEqual(result['image_jpeg']['current_storage_availability'], 'available')
            self.assertIsNotNone(writer.destination_probe_retry_snapshot()['next_retry_at_monotonic'])
            blocked[0] = False
            recovered = {item['sink_id']: item for item in writer.probe_storage_destinations(captured_at=1793106000.0)}
        self.assertEqual(recovered['image_fact']['current_storage_availability'], 'available')
        self.assertEqual(recovered['image_fact']['file_check_scope'], 'existing_fact_access')
        self.assertIsNone(recovered['image_fact']['file_check_error_type'])
        self.assertIsNone(writer.destination_probe_retry_snapshot()['next_retry_at_monotonic'])
        self.assertEqual(writer.destination_probe_retry_snapshot()['failure_count'], 1)
        self.assertEqual(writer.fact_path.read_bytes(), original)
        self.assertEqual(writer.written_count, 1)

    def test_fact_probe_recovers_transient_initialization_reads(self):
        file_open = Path.open
        for failed_mode in ('rb', 'r'):
            with self.subTest(failed_mode=failed_mode):
                log_path = self.root / failed_mode / 'fact'
                image_root = self.root / failed_mode / 'images'
                original_writer = SpotImageCaptureWriter(log_path=log_path, capture_root=image_root)
                original_writer.write_capture(image_bytes=b'preserved capture', captured_at=1793106000.0,
                                              source_url='http://spot.invalid/image.jpg', source='test',
                                              image_age_ms=None, link_checked_at=None, observation_snapshot=None)
                original = original_writer.fact_path.read_bytes()
                blocked = [True]

                def open_file(path, mode='r', *args, **kwargs):
                    if path == original_writer.fact_path and mode == failed_mode and blocked[0]:
                        raise PermissionError('temporary initializer read failure')
                    return file_open(path, mode, *args, **kwargs)

                with patch.object(Path, 'open', open_file):
                    writer = SpotImageCaptureWriter(log_path=log_path, capture_root=image_root)
                    self.assertFalse(writer.try_manifest_stats()[2])
                    result = writer.probe_storage_destinations(captured_at=1793106000.0)[0]
                    self.assertEqual(result['current_storage_availability'], 'blocked')
                    blocked[0] = False
                    result = writer.probe_storage_destinations(captured_at=1793106000.0)[0]
                    self.assertEqual(result['current_storage_availability'], 'available')
                    self.assertEqual(writer.try_manifest_stats(), (1, hashlib.sha256(original).hexdigest(), True))
                self.assertEqual(writer.fact_path.read_bytes(), original)
                self.assertEqual(writer.destination_probe_retry_snapshot()['failure_count'], 1)

    def test_failed_initializer_does_not_adopt_replaced_or_missing_fact(self):
        file_open = Path.open
        for replacement in (False, True):
            with self.subTest(replacement=replacement):
                log_path = self.root / str(replacement) / 'fact'
                image_root = self.root / str(replacement) / 'images'
                original_writer = SpotImageCaptureWriter(log_path=log_path, capture_root=image_root)
                original_writer.write_capture(image_bytes=b'preserved capture', captured_at=1793106000.0,
                                              source_url='http://spot.invalid/image.jpg', source='test',
                                              image_age_ms=None, link_checked_at=None, observation_snapshot=None)
                original = original_writer.fact_path.read_bytes()

                def open_file(path, mode='r', *args, **kwargs):
                    if path == original_writer.fact_path and mode == 'rb':
                        raise PermissionError('temporary initializer read failure')
                    return file_open(path, mode, *args, **kwargs)

                with patch.object(Path, 'open', open_file):
                    writer = SpotImageCaptureWriter(log_path=log_path, capture_root=image_root)
                retained = writer.fact_path.with_suffix('.retained')
                writer.fact_path.replace(retained)
                if replacement:
                    writer.fact_path.write_bytes(original)
                result = writer.probe_storage_destinations(captured_at=1793106000.0)[0]
                self.assertEqual(result['probe_status'], 'available')
                self.assertEqual(result['current_storage_availability'], 'blocked')
                self.assertTrue(result['manual_recovery_required'])
                self.assertFalse(writer.try_manifest_stats()[2])
                self.assertEqual(retained.read_bytes(), original)
                self.assertEqual(writer.fact_path.exists(), replacement)
                if replacement:
                    self.assertEqual(writer.fact_path.read_bytes(), original)

    def test_initializer_rejects_foreign_reader_even_when_original_path_returns(self):
        file_open = Path.open
        for mode in ('rb', 'r'):
            with self.subTest(mode=mode):
                log_path, image_root = self.root / mode / 'fact', self.root / mode / 'images'
                seed = SpotImageCaptureWriter(log_path=log_path, capture_root=image_root)
                seed.write_capture(image_bytes=b'preserved capture', captured_at=1793106000.0,
                                   source_url='http://spot.invalid/image.jpg', source='source-a',
                                   image_age_ms=None, link_checked_at=None, observation_snapshot=None)
                path = seed.fact_path
                original = path.read_bytes()
                foreign = original.replace(b'source-a', b'source-b')
                self.assertNotEqual(foreign, original)
                self.assertEqual(len(foreign), len(original))
                alternate, retained = path.with_suffix('.foreign'), path.with_suffix('.retained')
                alternate.write_bytes(foreign)
                original_id = (path.stat().st_dev, path.stat().st_ino)
                foreign_id = (alternate.stat().st_dev, alternate.stat().st_ino)
                self.assertNotEqual(original_id, foreign_id)
                opened = []

                @contextmanager
                def foreign_reader(*args, **kwargs):
                    path.rename(retained)
                    alternate.rename(path)
                    try:
                        with file_open(path, mode, *args, **kwargs) as handle:
                            opened.append(handle)
                            yield handle
                    finally:
                        path.rename(alternate)
                        retained.rename(path)

                def open_file(candidate, opened_mode='r', *args, **kwargs):
                    if candidate == path and opened_mode == mode and not opened:
                        return foreign_reader(*args, **kwargs)
                    return file_open(candidate, opened_mode, *args, **kwargs)

                with patch.object(Path, 'open', open_file):
                    writer = SpotImageCaptureWriter(log_path=log_path, capture_root=image_root)
                self.assertEqual(len(opened), 1)
                self.assertTrue(opened[0].closed)
                self.assertEqual((path.stat().st_dev, path.stat().st_ino), original_id)
                self.assertEqual(path.read_bytes(), original)
                self.assertEqual(alternate.read_bytes(), foreign)
                self.assertFalse(writer.try_manifest_stats()[2],
                                 'Initializer accepted a foreign reader after the original path returned')
                for _ in range(2):
                    result = writer.probe_storage_destinations(captured_at=1793106000.0)[0]
                    self.assertEqual(result['current_storage_availability'], 'blocked')
                    self.assertTrue(result['manual_recovery_required'])
                restarted = SpotImageCaptureWriter(log_path=log_path, capture_root=image_root)
                self.assertFalse(restarted.try_manifest_stats()[2])
                self.assertEqual(path.read_bytes(), original)
                self.assertEqual(alternate.read_bytes(), foreign)

    def test_initial_reader_preserves_files_during_replacement_attempt(self):
        file_open = Path.open
        for mode in ('rb', 'r'):
            for timing in ('before_read', 'after_read'):
                with self.subTest(mode=mode, timing=timing):
                    root = self.root / mode / timing
                    seed = SpotImageCaptureWriter(log_path=root / 'fact', capture_root=root / 'images')
                    seed.write_capture(image_bytes=b'preserved capture', captured_at=1793106000.0,
                                       source_url='http://spot.invalid/image.jpg', source='source-a',
                                       image_age_ms=None, link_checked_at=None, observation_snapshot=None)
                    path = seed.fact_path
                    original = path.read_bytes()
                    foreign = original.replace(b'source-a', b'source-b')
                    alternate, retained = path.with_suffix('.foreign'), path.with_suffix('.retained')
                    alternate.write_bytes(foreign)
                    attempts, handles = [], []

                    def attempt_replacement():
                        if attempts:
                            return
                        try:
                            path.rename(retained)
                        except OSError as exc:
                            # Windows normally denies renaming an open Python file.
                            attempts.append(('denied', exc))
                        else:
                            alternate.rename(path)
                            attempts.append(('replaced', None))

                    class Reader:
                        def __init__(self, handle):
                            self.handle = handle

                        def __getattr__(self, name):
                            return getattr(self.handle, name)

                        def __enter__(self):
                            return self

                        def __exit__(self, *args):
                            return self.handle.__exit__(*args)

                        def readinto(self, buffer):
                            if timing == 'before_read':
                                attempt_replacement()
                            result = self.handle.readinto(buffer)
                            if timing == 'after_read':
                                attempt_replacement()
                            return result

                        def readline(self, limit):
                            if timing == 'before_read':
                                attempt_replacement()
                            result = self.handle.readline(limit)
                            if timing == 'after_read':
                                attempt_replacement()
                            return result

                    def open_file(candidate, opened_mode='r', *args, **kwargs):
                        handle = file_open(candidate, opened_mode, *args, **kwargs)
                        if candidate == path and opened_mode == mode and not handles:
                            handles.append(handle)
                            return Reader(handle)
                        return handle

                    with patch.object(Path, 'open', open_file):
                        writer = SpotImageCaptureWriter(log_path=seed.log_path, capture_root=seed.capture_root)
                    self.assertEqual(len(attempts), 1)
                    self.assertTrue(handles[0].closed)
                    replaced = attempts[0][0] == 'replaced'
                    if not replaced:
                        self.assertIsInstance(attempts[0][1], PermissionError)
                    self.assertEqual((retained if replaced else path).read_bytes(), original)
                    self.assertEqual((path if replaced else alternate).read_bytes(), foreign)
                    stats = writer.try_manifest_stats()
                    self.assertEqual(stats[2], not replaced)
                    if not replaced:
                        self.assertEqual(stats[:2], (1, hashlib.sha256(original).hexdigest()))
                    result = writer.probe_storage_destinations(captured_at=1793106000.0)[0]
                    self.assertEqual(result['current_storage_availability'], 'blocked' if replaced else 'available')
                    self.assertEqual(result['manual_recovery_required'], replaced)
                    self.assertEqual((retained if replaced else path).read_bytes(), original)
                    self.assertEqual((path if replaced else alternate).read_bytes(), foreign)

    def test_initial_reader_stat_failure_remains_retryable_on_original_file(self):
        file_open, file_stat = Path.open, spot_image_fact.os.fstat
        for mode in ('rb', 'r'):
            for failed_check in (1, 2):
                with self.subTest(mode=mode, failed_check=failed_check):
                    root = self.root / mode / str(failed_check)
                    seed = SpotImageCaptureWriter(log_path=root / 'fact', capture_root=root / 'images')
                    seed.write_capture(image_bytes=b'preserved capture', captured_at=1793106000.0,
                                       source_url='http://spot.invalid/image.jpg', source='test',
                                       image_age_ms=None, link_checked_at=None, observation_snapshot=None)
                    original = seed.fact_path.read_bytes()
                    handles, checks, failures, blocked = [], {}, [], [True]

                    def open_file(path, opened_mode='r', *args, **kwargs):
                        handle = file_open(path, opened_mode, *args, **kwargs)
                        if path == seed.fact_path and opened_mode == mode:
                            handles.append(handle)
                            checks[id(handle)] = 0
                        return handle

                    def stat_file(fd):
                        for handle in handles:
                            if not handle.closed and handle.fileno() == fd:
                                checks[id(handle)] += 1
                                if blocked[0] and checks[id(handle)] == failed_check:
                                    failures.append(fd)
                                    raise OSError('temporary initial reader identity access failure')
                                break
                        return file_stat(fd)

                    with patch.object(Path, 'open', open_file), patch.object(spot_image_fact.os, 'fstat', stat_file):
                        writer = SpotImageCaptureWriter(log_path=seed.log_path, capture_root=seed.capture_root)
                        self.assertTrue(failures)
                        self.assertFalse(writer.try_manifest_stats()[2])
                        result = writer.probe_storage_destinations(captured_at=1793106000.0)[0]
                        self.assertEqual(result['current_storage_availability'], 'blocked')
                        self.assertFalse(result['manual_recovery_required'])
                        blocked[0] = False
                        result = writer.probe_storage_destinations(captured_at=1793106000.0)[0]
                        self.assertEqual(result['current_storage_availability'], 'available')
                        self.assertEqual(writer.try_manifest_stats(), (1, hashlib.sha256(original).hexdigest(), True))
                    self.assertTrue(all(handle.closed for handle in handles))
                    self.assertEqual(writer.destination_probe_retry_snapshot()['failure_count'], 1)
                    self.assertEqual(seed.fact_path.read_bytes(), original)

    def test_initial_reader_close_failure_preserves_resource_and_manual_state(self):
        file_open = Path.open
        for mode in ('rb', 'r'):
            for actually_closed, read_failure in ((False, False), (True, False), (False, True), (True, True)):
                with self.subTest(mode=mode, actually_closed=actually_closed, read_failure=read_failure):
                    root = self.root / mode / str(actually_closed) / str(read_failure)
                    seed = SpotImageCaptureWriter(log_path=root / 'fact', capture_root=root / 'images')
                    seed.write_capture(image_bytes=b'preserved capture', captured_at=1793106000.0,
                                       source_url='http://spot.invalid/image.jpg', source='test',
                                       image_age_ms=None, link_checked_at=None, observation_snapshot=None)
                    original = seed.fact_path.read_bytes()
                    handles, close_calls = [], []

                    class Reader:
                        def __init__(self, handle):
                            self.handle = handle

                        def __getattr__(self, name):
                            return getattr(self.handle, name)

                        def __enter__(self):
                            return self

                        def __exit__(self, *args):
                            self.close()

                        def readinto(self, target):
                            result = self.handle.readinto(target)
                            if read_failure:
                                raise OSError('initial image digest read failed')
                            return result

                        def readline(self, *args):
                            result = self.handle.readline(*args)
                            if read_failure:
                                raise OSError('initial image row read failed')
                            return result

                        def close(self):
                            close_calls.append(self)
                            if actually_closed:
                                self.handle.close()
                            raise OSError('initial image reader close is unconfirmed')

                    def open_file(path, opened_mode='r', *args, **kwargs):
                        handle = file_open(path, opened_mode, *args, **kwargs)
                        if path == seed.fact_path and opened_mode == mode:
                            reader = Reader(handle)
                            handles.append(reader)
                            return reader
                        return handle

                    try:
                        with patch.object(Path, 'open', open_file):
                            writer = SpotImageCaptureWriter(log_path=seed.log_path, capture_root=seed.capture_root,
                                                            config_generation=17)
                        self.assertEqual(len(handles), 1)
                        self.assertEqual(handles[0].closed, actually_closed)
                        self.assertFalse(writer.try_manifest_stats()[2])
                        self.assertTrue(writer.probe_manual_recovery_required(),
                                        'Reader close failure was treated as an ordinary retryable read error')
                        self.assertIs(writer._unclosed_fact_reader, None if actually_closed else handles[0])
                        writer.bind_destination_probe_generation(18)
                        self.assertEqual(writer.destination_probe_retry_snapshot()['config_generation'], 17,
                                         'Unconfirmed reader was attributed to a new generation')
                        with patch.object(Path, 'open', side_effect=AssertionError('unconfirmed reader must not reopen')):
                            for _ in range(2):
                                writer.probe_storage_destinations(captured_at=1793106000.0)
                                self.assertFalse(writer.try_manifest_stats()[2])
                            restarted = SpotImageCaptureWriter(log_path=seed.log_path, capture_root=seed.capture_root)
                            self.assertFalse(restarted.try_manifest_stats()[2])
                        self.assertEqual(len(close_calls), 1)
                    finally:
                        for reader in handles:
                            reader.handle.close()
                    self.assertEqual(seed.fact_path.read_bytes(), original)

    def test_initial_reader_body_error_with_confirmed_close_remains_retryable(self):
        file_open = Path.open
        for mode in ('rb', 'r'):
            with self.subTest(mode=mode):
                root = self.root / mode
                seed = SpotImageCaptureWriter(log_path=root, capture_root=root / 'images')
                seed.write_capture(image_bytes=b'preserved capture', captured_at=1793106000.0,
                                   source_url='http://spot.invalid/image.jpg', source='test',
                                   image_age_ms=None, link_checked_at=None, observation_snapshot=None)
                original = seed.fact_path.read_bytes()
                handles = []

                class Reader:
                    def __init__(self, handle):
                        self.handle = handle

                    def __getattr__(self, name):
                        return getattr(self.handle, name)

                    def __enter__(self):
                        return self

                    def __exit__(self, *args):
                        self.handle.close()

                    def readinto(self, target):
                        self.handle.readinto(target)
                        raise OSError('temporary image digest read failure')

                    def readline(self, *args):
                        self.handle.readline(*args)
                        raise OSError('temporary image row read failure')

                def open_file(path, opened_mode='r', *args, **kwargs):
                    handle = file_open(path, opened_mode, *args, **kwargs)
                    if path == seed.fact_path and opened_mode == mode:
                        handles.append(handle)
                        return Reader(handle)
                    return handle

                with patch.object(Path, 'open', open_file):
                    writer = SpotImageCaptureWriter(log_path=seed.log_path, capture_root=seed.capture_root)
                self.assertEqual(len(handles), 1)
                self.assertTrue(handles[0].closed)
                self.assertFalse(writer.try_manifest_stats()[2])
                self.assertFalse(writer.probe_manual_recovery_required())
                result = writer.probe_storage_destinations(captured_at=1793106000.0)
                self.assertTrue(all(item['current_storage_availability'] == 'available' for item in result))
                self.assertEqual(writer.try_manifest_stats(), (1, hashlib.sha256(original).hexdigest(), True))
                self.assertEqual(seed.fact_path.read_bytes(), original)

    def test_initial_reader_close_failure_retains_worker_budget_and_blocks_shutdown(self):
        file_open = Path.open
        for mode in ('rb', 'r'):
            for actually_closed in (False, True):
                with self.subTest(mode=mode, actually_closed=actually_closed):
                    spot_api._reset_spot_image_capture_state_for_tests()
                    root = self.root / mode / str(actually_closed)
                    seed = SpotImageCaptureWriter(log_path=root, capture_root=root / 'spot_images')
                    seed.write_capture(image_bytes=b'preserved capture', captured_at=1793106000.0,
                                       source_url='http://spot.invalid/image.jpg', source='test',
                                       image_age_ms=None, link_checked_at=None, observation_snapshot=None)
                    original = seed.fact_path.read_bytes()
                    handles, close_threads = [], []
                    writer = None

                    class Reader:
                        def __init__(self, handle):
                            self.handle = handle

                        def __getattr__(self, name):
                            return getattr(self.handle, name)

                        def __enter__(self):
                            return self

                        def __exit__(self, *args):
                            close_threads.append(threading.current_thread())
                            if actually_closed:
                                self.handle.close()
                            raise OSError('worker reader cleanup is unconfirmed')

                    def open_file(path, opened_mode='r', *args, **kwargs):
                        handle = file_open(path, opened_mode, *args, **kwargs)
                        if path == seed.fact_path and opened_mode == mode:
                            reader = Reader(handle)
                            handles.append(reader)
                            return reader
                        return handle

                    try:
                        with patch.object(spot_api.config, 'LOG_PATH', root), \
                                patch.object(spot_api, '_request_spot_image_manifest_initialization', self.request_initializer), \
                                patch.object(Path, 'open', open_file):
                            spot_api._activate_spot_image_storage()
                            deadline = time.monotonic() + 2
                            while spot_api._spot_image_capture_writer is None and time.monotonic() < deadline:
                                time.sleep(.01)
                            writer = spot_api._spot_image_capture_writer
                            self.assertIsNotNone(writer, 'failed initialization discarded the resource owner')
                            owner = spot_api._spot_image_capture_thread
                            self.assertEqual(close_threads, [owner])
                            self.assertTrue(writer.probe_manual_recovery_required())
                            generation = writer.config_generation
                            workspace = (min(len(original), spot_image_fact.SPOT_IMAGE_FACT_DIGEST_BUFFER_BYTES)
                                         if mode == 'rb' else
                                         24 * (spot_image_fact.SPOT_IMAGE_FACT_ROW_BYTE_LIMIT + 1) + 2 * io.DEFAULT_BUFFER_SIZE)
                            expected_bytes = 0 if actually_closed else workspace
                            with patch.object(Path, 'open', side_effect=AssertionError('blocked owner performed file I/O')):
                                with patch.object(spot_api.config, 'LOG_PATH', root / 'new-generation'):
                                    spot_api._activate_spot_image_storage()
                                    self.request_initializer()
                                    spot_api._start_spot_image_capture_worker(force=True)
                                    self.assertIs(spot_api._spot_image_capture_writer, writer)
                                    self.assertIs(spot_api._spot_image_capture_thread, owner)
                                    self.assertEqual(writer.config_generation, generation)
                                    samples = spot_api.get_spot_image_storage_pressure_samples()
                                    self.assertTrue(samples)
                                    self.assertTrue(all(s.availability == 'blocked' and s.manual_recovery_required for s in samples))
                                self.assertFalse(spot_api.stop_spot_image_capture_for_shutdown(timeout_sec=2))
                                status = spot_api.get_spot_image_capture_shutdown_status()
                                self.assertFalse(status['worker_alive'])
                                self.assertFalse(status['writes_drained'])
                                self.assertTrue(status['integrity_unresolved'])
                                self.assertTrue(status['probe_manual_recovery_required'])
                                self.assertTrue(status['accounting_consistent'])
                                self.assertEqual(status['enqueued_count'], 0)
                                self.assertEqual(status['failure_count'], 0)
                                self.assertEqual(status['pending_payload_bytes'], expected_bytes)
                                self.assertEqual(status['pending_workspace_payload_bytes'], expected_bytes)
                                pending = status['pending_destinations']
                                self.assertEqual(len(pending), int(not actually_closed))
                                if pending:
                                    self.assertEqual(pending[0]['config_generation'], generation)
                                    self.assertEqual(pending[0]['destination_key'], spot_api._image_destination_key(seed.fact_path))
                                    self.assertEqual(pending[0]['pending_count'], 0)
                                with self.assertRaises(RuntimeError):
                                    spot_api.get_spot_image_capture_manifest_stats(fact_path=seed.fact_path)
                            self.assertEqual(len(handles), 1)
                            self.assertEqual(handles[0].closed, actually_closed)
                    finally:
                        spot_api.stop_spot_image_capture_writer(timeout_sec=2)
                        for reader in handles:
                            reader.handle.close()
                        if writer is not None and writer._fact_reader_reservation is not None:
                            writer._fact_reader_reservation.__exit__(None, None, None)
                        spot_api._reset_spot_image_capture_state_for_tests()
                    self.assertEqual(seed.fact_path.read_bytes(), original)

    def test_destination_probe_does_not_reuse_fact_directory_success(self):
        log_path = self.root / 'fact'
        log_path.mkdir()
        preserved = log_path / 'operator-note.txt'
        preserved.write_bytes(b'keep original data')
        image_root = self.root / 'image-path-is-a-file'
        image_root.write_bytes(b'keep this file too')
        writer = SpotImageCaptureWriter(log_path=log_path, capture_root=image_root)
        before = {path: path.read_bytes() for path in self.root.rglob('*') if path.is_file()}
        result = {item['sink_id']: item for item in writer.probe_storage_destinations(captured_at=1793106000.0)}
        self.assertEqual(result['image_jpeg']['probe_status'], 'blocked')
        self.assertEqual(result['image_fact']['probe_status'], 'available')
        self.assertEqual(result['image_fact']['probe_scope'], 'directory_only')
        self.assertEqual(result['image_jpeg']['probe_scope'], 'directory_only')
        self.assertEqual(result['image_fact']['current_storage_availability'], 'available')
        self.assertEqual(result['image_fact']['file_check_scope'], 'new_fact_path')
        self.assertFalse(writer.fact_path.exists())
        self.assertEqual(result['image_fact']['destination_path'], str(log_path.absolute()))
        self.assertEqual(result['image_jpeg']['destination_path'], str(image_root / '2026' / '10' / '27'))
        after = {path: path.read_bytes() for path in self.root.rglob('*') if path.is_file()}
        self.assertEqual(after, before)
        self.assertEqual(writer.written_count, 0)

    def test_poll_reconfiguration_activates_image_owner_without_capture(self):
        first, second = threading.Event(), threading.Event()
        probe = SpotImageCaptureWriter.probe_storage_destinations
        owners = []
        changed_path = self.root / 'new-destination'

        def observed(writer, *, captured_at):
            result = probe(writer, captured_at=captured_at)
            owners.append(threading.current_thread())
            (second if writer.log_path == changed_path else first).set()
            return result

        async def exercise():
            try:
                await spot_api.start_spot_poll_loop()
                await asyncio.sleep(.03)
                self.assertIsNone(spot_api._spot_image_capture_thread)
                with spot_api.config.PERSISTENCE_CONFIG_LOCK:
                    spot_api.config.SPOT_IMAGE_CAPTURE_ENABLED = True
                self.assertTrue(await asyncio.to_thread(first.wait, .8),
                                'off-to-on storage did not activate the image owner')
                owner = spot_api._spot_image_capture_thread
                with spot_api.config.PERSISTENCE_CONFIG_LOCK:
                    spot_api.config.LOG_PATH = changed_path
                self.assertTrue(await asyncio.to_thread(second.wait, .8),
                                'new destination was not prepared without a capture')
                self.assertIs(spot_api._spot_image_capture_thread, owner)
                self.assertEqual(len(set(owners)), 1)
                self.assertEqual(spot_api._spot_image_capture_writer.log_path, changed_path)
                self.assertEqual(spot_api._spot_image_capture_enqueued_count, 0)
                self.assertEqual(len(owners), 2)
            finally:
                self.assertTrue(await spot_api.stop_spot_poll_loop())
                self.assertTrue(spot_api.stop_spot_image_capture_writer(timeout_sec=2))

        with patch.object(spot_api, '_request_spot_image_manifest_initialization', self.request_initializer), \
                patch.object(SpotImageCaptureWriter, 'probe_storage_destinations', observed), \
                patch.object(spot_api.config, 'SPOT_IMAGE_CAPTURE_ENABLED', False), \
                patch.object(spot_api.config, 'SPOT_OBSERVATION_FACT_ENABLED', False), \
                patch.object(spot_api.config, 'SPOT_URL', ''), \
                patch.object(spot_api.config, 'SPOT_INTERNAL_TEMPERATURE_URL', ''), \
                patch.object(spot_api, '_get_http_client', return_value=None), \
                patch.object(spot_api, '_spot_poll_interval_sec', return_value=.01), \
                patch.object(spot_api, '_get_spot_diagnostic_request_journal', return_value=None), \
                patch.object(spot_api, '_start_spot_http_transport'), \
                patch.object(spot_api, '_spot_poll_task', None), \
                patch.object(spot_api, '_spot_poll_running', False), \
                patch.object(spot_api, '_img_accepting_requests', False), \
                patch.object(spot_api, '_spot_diagnostic_journal_shutdown_started', False):
            asyncio.run(exercise())

    def test_image_owner_publishes_probe_results_without_capture(self):
        started, release, completed = threading.Event(), threading.Event(), threading.Event()
        probe = SpotImageCaptureWriter.probe_storage_destinations
        owners = []

        def blocked(writer, *, captured_at):
            owners.append(threading.current_thread())
            started.set()
            if not release.wait(5):
                raise TimeoutError('test destination probe not released')
            result = probe(writer, captured_at=captured_at)
            completed.set()
            return result

        try:
            with patch.object(SpotImageCaptureWriter, 'probe_storage_destinations', blocked):
                self.request_initializer()
                self.assertTrue(started.wait(.5), 'image owner did not probe storage destinations')
                writer = spot_api._spot_image_capture_writer
                self.assertEqual(writer.destination_probe_snapshot(), ())
                self.assertIsNot(owners[0], threading.current_thread())
                release.set()
                self.assertTrue(completed.wait(2))
                with patch.object(Path, 'open', side_effect=AssertionError('snapshot opened a file')), \
                        patch.object(Path, 'stat', side_effect=AssertionError('snapshot inspected a path')):
                    snapshot = writer.destination_probe_snapshot()
                self.assertEqual({item['sink_id'] for item in snapshot}, {'image_fact', 'image_jpeg'})
                self.assertTrue(all(item['probe_status'] == 'available' for item in snapshot))
                snapshot[0]['probe_status'] = 'caller changed its copy'
                self.assertTrue(all(item['probe_status'] == 'available' for item in writer.destination_probe_snapshot()))
                self.assertEqual(spot_api._spot_image_capture_enqueued_count, 0)
                self.assertEqual(writer.written_count, 0)
        finally:
            release.set()
            self.assertTrue(spot_api.stop_spot_image_capture_writer(timeout_sec=2))

    def test_image_owner_retries_failed_destination_with_bounded_backoff(self):
        image_path = self.root / 'blocked-image-path'
        image_path.write_bytes(b'fixture blocks directory creation')
        probe = SpotImageCaptureWriter.probe_storage_destinations
        clock = [100.0]
        calls = []
        condition = threading.Condition()

        def observed(writer, *, captured_at):
            result = probe(writer, captured_at=captured_at)
            with condition:
                calls.append((clock[0], threading.current_thread(), result))
                condition.notify_all()
            return result

        def wait_for_count(count, timeout=.8):
            with condition:
                return condition.wait_for(lambda: len(calls) >= count, timeout=timeout)

        try:
            with patch.object(spot_api.config, 'SPOT_IMAGE_CAPTURE_PATH', str(image_path)), \
                    patch.object(SpotImageCaptureWriter, 'probe_storage_destinations', observed), \
                    patch.object(spot_image_fact.time, 'monotonic', side_effect=lambda: clock[0]):
                self.request_initializer()
                self.assertTrue(wait_for_count(1))
                due = clock[0]
                for count, delay in enumerate((1, 2, 4, 8, 16, 30, 30), start=2):
                    due += delay
                    clock[0] = due - .01
                    self.assertFalse(wait_for_count(count, timeout=.15), 'probe ran before its backoff deadline')
                    clock[0] = due
                    self.assertTrue(wait_for_count(count), 'owner did not retry the failed destination')
                writer = spot_api._spot_image_capture_writer
                self.assertEqual([call[0] for call in calls], [100, 101, 103, 107, 115, 131, 161, 191])
                self.assertEqual(writer.destination_probe_retry_snapshot()['failure_count'], 8)
                image_path.unlink()  # Remove only this test's deliberate blocking file.
                clock[0] = due + 30
                self.assertTrue(wait_for_count(9))
                self.assertTrue(all(item['probe_status'] == 'available' for item in calls[-1][2]))
                self.assertIsNone(writer.destination_probe_retry_snapshot()['next_retry_at_monotonic'])
                self.assertEqual(writer.destination_probe_retry_snapshot()['failure_count'], 8)
                next_check = clock[0] + 1
                self.assertEqual(writer.destination_probe_retry_snapshot()['next_check_at_monotonic'], next_check)
                clock[0] = next_check - .01
                self.assertFalse(wait_for_count(10, timeout=.2))
                clock[0] = next_check
                self.assertTrue(wait_for_count(10), 'recovered destination did not resume periodic checks')
                self.assertTrue(all(item['current_storage_availability'] == 'available' for item in calls[-1][2]))
                self.assertEqual(writer.destination_probe_retry_snapshot()['failure_count'], 8)
                self.assertEqual(len({call[1] for call in calls}), 1)
                self.assertEqual(spot_api._spot_image_capture_enqueued_count, 0)
                self.assertEqual(spot_api._spot_image_capture_failure_count, 0)
        finally:
            self.assertTrue(spot_api.stop_spot_image_capture_writer(timeout_sec=2))

    def test_image_owner_detects_idle_destination_loss_and_recovery(self):
        replace = spot_image_fact.os.replace
        blocked, clock, attempts = [False], [100.0], []
        historical = self.root / 'retained.txt'
        historical.write_bytes(b'preserve historical data')

        def replace_file(source, target):
            if Path(source).name.startswith('.sfl-storage-probe-'):
                attempts.append((clock[0], threading.current_thread(), Path(source).parent))
                if blocked[0] and Path(source).parent != self.root:
                    raise PermissionError('idle image directory temporarily unavailable')
            return replace(source, target)

        def wait_for(predicate, message):
            deadline = time.perf_counter() + 2
            while time.perf_counter() < deadline:
                writer = spot_api._spot_image_capture_writer
                if writer is not None:
                    results = {item['sink_id']: item for item in writer.destination_probe_snapshot()}
                    if len(results) == 2 and predicate(results):
                        return writer, results
                time.sleep(.01)
            self.fail(message)

        with patch.object(spot_image_fact.os, 'replace', replace_file), \
                patch.object(spot_image_fact.time, 'monotonic', side_effect=lambda: clock[0]):
            try:
                self.request_initializer()
                writer, _ = wait_for(lambda result: all(item['probe_status'] == 'available'
                                                       for item in result.values()), 'initial probe missing')
                self.assertEqual(len(attempts), 2)
                blocked[0] = True
                clock[0] = 100.99
                time.sleep(.15)
                self.assertEqual(len(attempts), 2)
                clock[0] = 101.0
                _, failed = wait_for(lambda result: result['image_jpeg']['probe_status'] == 'blocked',
                                     'idle image destination was not rechecked')
                self.assertEqual(failed['image_fact']['current_storage_availability'], 'available')
                controller = StoragePressureController()
                samples = spot_api.get_spot_image_storage_pressure_samples()
                self.assertEqual(controller.evaluate(samples, now_monotonic=101.0).state, 'PERSISTENCE_BLOCKED')
                self.assertEqual({sample.sink_id: sample.availability for sample in samples},
                                 {'image_fact': 'available', 'image_jpeg': 'blocked'})
                self.assertEqual(writer.destination_probe_retry_snapshot()['next_retry_at_monotonic'], 102.0)
                self.assertEqual(len(attempts), 4)
                blocked[0] = False
                clock[0] = 101.99
                time.sleep(.15)
                self.assertEqual(len(attempts), 4)
                clock[0] = 102.0
                _, recovered = wait_for(lambda result: all(item['current_storage_availability'] == 'available'
                                                           for item in result.values()), 'idle recovery missing')
                self.assertEqual(len(attempts), 6)
                self.assertEqual(len({item[1] for item in attempts}), 1)
                self.assertIsNot(attempts[0][1], threading.current_thread())
                self.assertEqual(writer.destination_probe_retry_snapshot()['failure_count'], 1)
                self.assertEqual(spot_api._spot_image_capture_enqueued_count, 0)
                with patch.object(Path, 'open', side_effect=AssertionError('snapshot performed file I/O')):
                    self.assertEqual({item['sink_id']: item for item in writer.destination_probe_snapshot()}, recovered)
                    samples = spot_api.get_spot_image_storage_pressure_samples()
                self.assertEqual([controller.evaluate(samples, now_monotonic=now).state for now in (102., 103., 104.)],
                                 ['PRESSURED', 'PRESSURED', 'NORMAL'])
            finally:
                self.assertTrue(spot_api.stop_spot_image_capture_writer(timeout_sec=2))
            count = len(attempts)
            clock[0] = 1000.0
            time.sleep(.15)
            self.assertEqual(len(attempts), count)
        self.assertEqual(historical.read_bytes(), b'preserve historical data')
        self.assertEqual(list(self.root.rglob('.sfl-storage-probe-*')), [])

    def test_image_owner_recovers_required_file_without_new_capture(self):
        original_writer = SpotImageCaptureWriter(log_path=self.root, capture_root=self.root / 'spot_images')
        original_writer.write_capture(image_bytes=b'preserved capture', captured_at=1793106000.0,
                                      source_url='http://spot.invalid/image.jpg', source='test',
                                      image_age_ms=None, link_checked_at=None, observation_snapshot=None)
        original = original_writer.fact_path.read_bytes()
        file_open = Path.open
        probe = SpotImageCaptureWriter.probe_storage_destinations
        blocked, clock, calls = [True], [100.0], []
        condition = threading.Condition()

        def open_file(path, mode='r', *args, **kwargs):
            if path == original_writer.fact_path and mode == 'r+b' and blocked[0]:
                raise PermissionError('required fact file is locked')
            return file_open(path, mode, *args, **kwargs)

        def observed(writer, *, captured_at):
            result = probe(writer, captured_at=captured_at)
            with condition:
                calls.append((threading.current_thread(), result))
                condition.notify_all()
            return result

        def wait_for_count(count, timeout=.8):
            with condition:
                return condition.wait_for(lambda: len(calls) >= count, timeout=timeout)

        try:
            with patch.object(Path, 'open', open_file), \
                    patch.object(SpotImageCaptureWriter, 'probe_storage_destinations', observed), \
                    patch.object(spot_image_fact.time, 'monotonic', side_effect=lambda: clock[0]):
                self.request_initializer()
                self.assertTrue(wait_for_count(1))
                writer = spot_api._spot_image_capture_writer
                self.assertEqual(calls[0][1][0]['current_storage_availability'], 'blocked')
                self.assertEqual(calls[0][1][0]['probe_status'], 'available')
                blocked[0] = False
                clock[0] = 100.99
                self.assertFalse(wait_for_count(2, .15))
                clock[0] = 101
                self.assertTrue(wait_for_count(2), 'owner did not recheck required file access')
                self.assertTrue(all(item['current_storage_availability'] == 'available' for item in calls[-1][1]))
                self.assertEqual(len({call[0] for call in calls}), 1)
                self.assertIsNot(calls[0][0], threading.current_thread())
                self.assertEqual(spot_api._spot_image_capture_enqueued_count, 0)
                self.assertEqual(writer.written_count, 0)
                self.assertEqual(writer.destination_probe_retry_snapshot()['failure_count'], 1)
                self.assertIsNone(writer.destination_probe_retry_snapshot()['next_retry_at_monotonic'])
                self.assertEqual(writer.fact_path.read_bytes(), original)
        finally:
            self.assertTrue(spot_api.stop_spot_image_capture_writer(timeout_sec=2))

    def test_image_owner_probes_new_utc_day_without_capture(self):
        wall = [datetime(2026, 10, 27, 23, 59, 30, tzinfo=timezone.utc).timestamp()]
        probe = SpotImageCaptureWriter.probe_storage_destinations
        calls = []
        condition = threading.Condition()

        def observed(writer, *, captured_at):
            result = probe(writer, captured_at=captured_at)
            with condition:
                calls.append((writer, threading.current_thread(), result))
                condition.notify_all()
            return result

        def wait_for_count(count):
            with condition:
                return condition.wait_for(lambda: len(calls) >= count, timeout=.8)

        try:
            with patch.object(SpotImageCaptureWriter, 'probe_storage_destinations', observed), \
                    patch.object(spot_api.time, 'time', side_effect=lambda: wall[0]):
                self.request_initializer()
                self.assertTrue(wait_for_count(1))
                wall[0] += 60
                self.assertTrue(wait_for_count(2), 'new UTC day reused the previous directory probe')
                wall[0] -= 60
                self.assertTrue(wait_for_count(3), 'backward calendar change reused a different directory probe')
                self.assertEqual([Path(next(item['destination_path'] for item in call[2]
                                           if item['sink_id'] == 'image_jpeg')).name for call in calls],
                                 ['27', '28', '27'])
                self.assertTrue(all(item['probe_status'] == 'available' for call in calls for item in call[2]))
                self.assertTrue(all(call[0] is calls[0][0] and call[1] is calls[0][1] for call in calls))
                self.assertEqual(spot_api._spot_image_capture_enqueued_count, 0)
        finally:
            self.assertTrue(spot_api.stop_spot_image_capture_writer(timeout_sec=2))

    def test_reenable_same_destination_invalidates_previous_probe(self):
        first, second, release, finished = (threading.Event() for _ in range(4))
        probe = SpotImageCaptureWriter.probe_storage_destinations
        directory_probe = spot_image_fact._probe_storage_directory
        call_count = [0]

        def observed(writer, *, captured_at):
            call_count[0] += 1
            if call_count[0] == 2:
                second.set()
                if not release.wait(5):
                    raise TimeoutError('reactivation probe was not released')
            result = probe(writer, captured_at=captured_at)
            (first if call_count[0] == 1 else finished).set()
            return result

        def fail_new_image_probe(destination):
            if call_count[0] >= 2 and destination != self.root:
                raise PermissionError('fixture image destination unavailable after reenable')
            directory_probe(destination)

        try:
            with patch.object(spot_api, '_request_spot_image_manifest_initialization', self.request_initializer), \
                    patch.object(SpotImageCaptureWriter, 'probe_storage_destinations', observed), \
                    patch.object(spot_image_fact, '_probe_storage_directory', fail_new_image_probe):
                spot_api._activate_spot_image_storage()
                self.assertTrue(first.wait(.8))
                writer = spot_api._spot_image_capture_writer
                original_generation = writer.destination_probe_retry_snapshot().get('config_generation')
                with patch.object(spot_api.config, 'SPOT_IMAGE_CAPTURE_ENABLED', False):
                    spot_api._activate_spot_image_storage()
                spot_api._activate_spot_image_storage()
                self.assertTrue(second.wait(.8), 'reenable reused the previous successful probe')
                self.assertIs(spot_api._spot_image_capture_writer, writer)
                self.assertEqual(writer.destination_probe_snapshot(), ())
                generation = writer.destination_probe_retry_snapshot()['config_generation']
                self.assertGreater(generation, original_generation)
                release.set()
                self.assertTrue(finished.wait(.8))
                results = {item['sink_id']: item for item in writer.destination_probe_snapshot()}
                self.assertEqual(results['image_jpeg']['probe_status'], 'blocked')
                self.assertEqual(results['image_fact']['probe_status'], 'available')
                self.assertTrue(all(item['config_generation'] == generation for item in results.values()))
                self.assertEqual(spot_api._spot_image_capture_enqueued_count, 0)
        finally:
            release.set()
            self.assertTrue(spot_api.stop_spot_image_capture_writer(timeout_sec=2))

    def test_destination_probe_success_does_not_clear_uncertain_history(self):
        log_path = self.root / 'fact'
        log_path.mkdir()
        history = log_path / spot_image_fact.SPOT_IMAGE_FACT_FILENAME
        history.write_bytes(b'unknown,history\nkeep,original\n')
        before = history.read_bytes()
        writer = SpotImageCaptureWriter(log_path=log_path, capture_root=self.root / 'images')
        self.assertFalse(writer._manifest_state_ready)
        results = writer.probe_storage_destinations(captured_at=1793106000.0)
        self.assertTrue(all(item['probe_status'] == 'available' for item in results))
        self.assertEqual(results[0]['current_storage_availability'], 'blocked')
        self.assertTrue(results[0]['manual_recovery_required'])
        self.assertEqual(results[1]['current_storage_availability'], 'available')
        self.assertFalse(writer._manifest_state_ready)
        self.assertEqual(history.read_bytes(), before)
        self.assertEqual([path for path in self.root.rglob('*') if path.is_file()], [history])

    def test_image_probe_manual_recovery_reaches_service_closeout(self):
        unlink, retained = Path.unlink, []

        def failed_cleanup(path, *args, **kwargs):
            if path.name.startswith('.sfl-storage-probe-') and path.parent != self.root:
                retained.append(path)
                raise PermissionError('image owner probe cleanup denied')
            return unlink(path, *args, **kwargs)

        try:
            with patch.object(Path, 'unlink', failed_cleanup):
                self.request_initializer()
                deadline = time.perf_counter() + 2
                writer = None
                while time.perf_counter() < deadline:
                    writer = spot_api._spot_image_capture_writer
                    if writer is not None and any(item['manual_recovery_required']
                                                  for item in writer.destination_probe_snapshot()):
                        break
                    time.sleep(.01)
                self.assertIsNotNone(writer)
                self.assertEqual(len(retained), 1, 'the real image owner did not reach probe cleanup')
                receipt = spot_api._maybe_enqueue_spot_image_capture(
                    image_bytes=b'not admitted', captured_at=1793106000.0,
                    image_url='http://spot.invalid/image.jpg', source='test')
                self.assertEqual(receipt.status, 'REJECTED_UNAVAILABLE',
                                 'image service accepted work after unresolved probe cleanup')
                self.assertEqual(receipt.reason, 'image_probe_manual_recovery')
                self.assertEqual(spot_api._spot_image_capture_enqueued_count, 0)
                self.assertEqual(spot_api._spot_image_capture_dropped_count, 1)
                self.assertEqual(spot_api._spot_image_capture_pending_payload_bytes, 0)
                original = writer.destination_probe_snapshot()
                with patch.object(spot_api.config, 'SPOT_IMAGE_CAPTURE_MODE', 'off'):
                    spot_api._activate_spot_image_storage()
                self.request_initializer()
                signature = spot_api._spot_image_capture_writer_signature
                changed = (self.root / 'replacement', self.root / 'replacement-images', *signature[2:])
                with self.assertRaisesRegex(RuntimeError, 'manual recovery'):
                    spot_api._get_spot_image_capture_writer(changed)
                self.assertIs(spot_api._spot_image_capture_writer, writer)
                self.assertEqual(writer.destination_probe_snapshot(), original)
                self.assertFalse(spot_api.stop_spot_image_capture_for_shutdown(timeout_sec=2))
                state = spot_api.get_spot_image_capture_shutdown_status()
                self.assertTrue(state['probe_manual_recovery_required'])
                self.assertFalse(state['writes_drained'])
                self.assertTrue(state['integrity_unresolved'])
                self.assertEqual(state['enqueued_count'], 0)
                self.assertEqual(len(retained), 1)
                self.assertTrue(retained[0].exists())
                self.assertFalse((self.root / 'replacement').exists())
        finally:
            spot_api.stop_spot_image_capture_writer(timeout_sec=2)

    def test_image_probe_cleanup_failure_blocks_automatic_reuse(self):
        writer = SpotImageCaptureWriter(log_path=self.root / 'fact', capture_root=self.root / 'images')
        captured_at = 1793106000.0
        writer.write_capture(image_bytes=b'preserved image', captured_at=captured_at,
                             source_url='http://spot.invalid/image.jpg', source='test',
                             image_age_ms=None, link_checked_at=None, observation_snapshot=None)
        originals = {path: path.read_bytes() for path in self.root.rglob('*') if path.is_file()}
        writer.bind_destination_probe_generation(7)
        unlink, retained = Path.unlink, []

        def failed_cleanup(path, *args, **kwargs):
            if path.name.startswith('.sfl-storage-probe-'):
                retained.append(path)
                raise PermissionError('image probe cleanup denied')
            return unlink(path, *args, **kwargs)

        with patch.object(Path, 'unlink', failed_cleanup):
            results = writer.probe_storage_destinations(captured_at=captured_at)
            self.assertTrue(all(item['manual_recovery_required'] for item in results),
                            'unremoved image probes must require manual recovery')
            self.assertEqual({item['sink_id'] for item in results}, {'image_fact', 'image_jpeg'})
            self.assertTrue(all(item['current_storage_availability'] == 'blocked' for item in results))
            self.assertEqual(len(retained), 2)
            before = tuple(retained)
            self.assertIsNone(writer.destination_probe_retry_snapshot()['next_retry_at_monotonic'])
            writer.bind_destination_probe_generation(8)
            self.assertFalse(writer.destination_probe_due(captured_at=captured_at + 86400,
                                                         now_monotonic=1e12))
            self.assertEqual(writer.probe_storage_destinations(captured_at=captured_at + 86400), results)
            self.assertEqual(tuple(retained), before, 'manual recovery created more probe files')
            with self.assertRaisesRegex(RuntimeError, 'manual recovery'):
                writer.write_capture(image_bytes=b'not admitted', captured_at=captured_at + 86400,
                                     source_url='http://spot.invalid/image.jpg', source='test',
                                     image_age_ms=None, link_checked_at=None, observation_snapshot=None)
        self.assertEqual(writer.destination_probe_retry_snapshot()['failure_count'], 1)
        self.assertEqual({path: path.read_bytes() for path in originals}, originals)
        self.assertTrue(all(path.exists() for path in retained))
        self.assertEqual(set(path for path in self.root.rglob('*') if path.is_file()),
                         set(originals) | set(retained))

    def test_destination_probe_readback_and_cleanup_preserve_replaced_files(self):
        replace_file = spot_image_fact.os.replace
        for mode in ('changed_content', 'replaced_identity'):
            with self.subTest(mode=mode):
                target_root = self.root / mode
                writer = SpotImageCaptureWriter(log_path=target_root / 'fact', capture_root=target_root / 'images')

                def change_probe(source, target):
                    replace_file(source, target)
                    if mode == 'changed_content':
                        Path(target).write_bytes(b'changed probe contents')
                    else:
                        replacement = Path(target).with_name('other-owner-file')
                        replacement.write_bytes(b'do not delete another owner file')
                        replace_file(replacement, target)

                with patch.object(spot_image_fact.os, 'replace', change_probe):
                    results = writer.probe_storage_destinations(captured_at=1793106000.0)
                self.assertTrue(all(item['probe_status'] == 'blocked' for item in results))
                remaining = [path for path in target_root.rglob('*') if path.is_file()]
                if mode == 'changed_content':
                    self.assertEqual(remaining, [])
                else:
                    self.assertEqual(len(remaining), 2)
                    self.assertTrue(all(path.read_bytes() == b'do not delete another owner file' for path in remaining))

    def test_csv_opens_while_image_writer_initialization_is_blocked(self):
        started, release, opened = threading.Event(), threading.Event(), threading.Event()
        initialize = SpotImageCaptureWriter._initialize_manifest_state

        def blocked(writer):
            started.set()
            if not release.wait(5):
                raise TimeoutError('test initialization not released')
            initialize(writer)

        def open_csv():
            metadata = self.open_csv()
            opened.set()
            return metadata

        with patch.object(SpotImageCaptureWriter, '_initialize_manifest_state', blocked):
            with ThreadPoolExecutor(max_workers=2) as executor:
                construction = executor.submit(spot_api._get_spot_image_capture_writer)
                self.assertTrue(started.wait(2))
                opening = executor.submit(open_csv)
                try:
                    self.assertTrue(opened.wait(3), 'CSV startup waited for image fact initialization')
                    self.assert_pending(opening.result(timeout=.5))
                    self.assertFalse(release.is_set())
                finally:
                    release.set()
                    construction.result(timeout=2)
                    opening.result(timeout=2)

    def test_cold_csv_open_does_not_initialize_image_writer(self):
        with patch.object(SpotImageCaptureWriter, '_initialize_manifest_state',
                          side_effect=AssertionError('startup started historical scan')):
            self.assert_pending(self.open_csv())
        self.assertIsNone(spot_api._spot_image_capture_writer)
        self.initialization_request.assert_called_once_with()

    def test_cold_csv_schedules_owned_initialization_before_shutdown(self):
        started, release = threading.Event(), threading.Event()
        initialize = SpotImageCaptureWriter._initialize_manifest_state

        def blocked(writer):
            started.set()
            if not release.wait(5):
                raise TimeoutError('test initializer not released')
            initialize(writer)

        try:
            with patch.object(spot_api.config, 'SPOT_IMAGE_CAPTURE_ENABLED', False), \
                    patch.object(spot_api, '_request_spot_image_manifest_initialization', self.request_initializer), \
                    patch.object(SpotImageCaptureWriter, '_initialize_manifest_state', blocked):
                self.assert_pending(self.open_csv())
                self.assertTrue(started.wait(.5), 'initialization was deferred until shutdown')
                self.assertFalse(spot_api.stop_spot_image_capture_for_shutdown(timeout_sec=.01))
                release.set()
                self.assertTrue(spot_api.stop_spot_image_capture_for_shutdown(timeout_sec=2))
                with patch.object(SpotImageCaptureWriter, '_initialize_manifest_state',
                                  side_effect=AssertionError('shutdown started a historical scan')):
                    self.logger.write_spot_image_fact_final_manifest()
        finally:
            release.set()
            spot_api._reset_spot_image_capture_state_for_tests()

    def test_pending_capture_drains_before_new_destination_initialization(self):
        started, release = threading.Event(), threading.Event()
        initialize = SpotImageCaptureWriter._initialize_manifest_state
        image_buffer = io.BytesIO()
        Image.new('RGB', (2, 2), color=(1, 2, 3)).save(image_buffer, format='JPEG')
        payload = image_buffer.getvalue()
        new_root = self.root / 'next-generation'
        written_when_initializing = []

        def observe_initialization(writer):
            if writer.log_path == new_root:
                written_when_initializing.append(spot_api._spot_image_capture_written_count)
                started.set()
                if not release.wait(5):
                    raise TimeoutError('new destination initializer was not released')
            initialize(writer)

        try:
            # Delay only worker scheduling so a real admission precedes the change.
            with patch.object(spot_api, '_start_spot_image_capture_worker'), \
                    patch.object(spot_api.config, 'SPOT_IMAGE_CAPTURE_LINK_TO_OBSERVATION', False):
                admission = spot_api._maybe_enqueue_spot_image_capture(
                    image_bytes=payload, captured_at=1793100000.0,
                    image_url='http://fixture/image', source='fixture')
                self.assertEqual(admission.status, 'ACCEPTED')
            with patch.object(spot_api.config, 'LOG_PATH', new_root), \
                    patch.object(SpotImageCaptureWriter, '_initialize_manifest_state', observe_initialization):
                self.request_initializer()
                self.assertTrue(started.wait(2))
                self.assertEqual(written_when_initializing, [1],
                                 'new destination initialized before the admitted capture drained')
                self.assertEqual(spot_api._SPOT_IMAGE_CAPTURE_QUEUE.unfinished_tasks, 0)
                with (self.root / spot_image_fact.SPOT_IMAGE_FACT_FILENAME).open(newline='', encoding='utf-8-sig') as handle:
                    self.assertEqual(len(list(csv.DictReader(handle))), 1)
                images = list((self.root / 'spot_images').rglob('*.jpg'))
                self.assertEqual(len(images), 1)
                self.assertEqual(images[0].read_bytes(), payload)
                release.set()
                self.assertTrue(spot_api.stop_spot_image_capture_writer(timeout_sec=2))
                self.assertEqual(spot_api._spot_image_capture_writer.log_path, new_root)
        finally:
            release.set()
            spot_api.stop_spot_image_capture_writer(timeout_sec=2)

    def test_failed_image_initializer_restarts_after_owner_exit_and_backoff(self):
        failed, recovered = threading.Event(), threading.Event()
        resolve = Path.resolve
        probe = SpotImageCaptureWriter.probe_storage_destinations
        fact_path = self.root / spot_image_fact.SPOT_IMAGE_FACT_FILENAME
        unavailable, clock, attempts = [True], [100.0], []

        def resolve_path(path, *args, **kwargs):
            if path == fact_path:
                attempts.append(threading.current_thread())
                if unavailable[0]:
                    failed.set()
                    raise PermissionError('temporary constructor path failure')
            return resolve(path, *args, **kwargs)

        def observed(writer, *, captured_at):
            result = probe(writer, captured_at=captured_at)
            if all(item['current_storage_availability'] == 'available' for item in result):
                recovered.set()
            return result

        try:
            with patch.object(Path, 'resolve', resolve_path), \
                    patch.object(SpotImageCaptureWriter, 'probe_storage_destinations', observed), \
                    patch.object(spot_api, '_request_spot_image_manifest_initialization', self.request_initializer), \
                    patch.object(spot_api.time, 'monotonic', side_effect=lambda: clock[0]):
                spot_api._activate_spot_image_storage()
                self.assertTrue(failed.wait(.8))
                first_owner = spot_api._spot_image_capture_thread
                first_owner.join(.5)
                self.assertFalse(first_owner.is_alive(), 'failed initializer owner remained alive')
                unavailable[0] = False
                clock[0] = 100.99
                spot_api._activate_spot_image_storage()
                self.assertIs(spot_api._spot_image_capture_thread, first_owner)
                self.assertFalse(recovered.is_set())
                clock[0] = 101.0
                spot_api._activate_spot_image_storage()
                self.assertTrue(recovered.wait(.8), 'initializer did not recover after its deadline')
                second_owner = spot_api._spot_image_capture_thread
                self.assertIsNot(second_owner, first_owner)
                for _ in range(3):
                    spot_api._activate_spot_image_storage()
                self.assertIs(spot_api._spot_image_capture_thread, second_owner)
                self.assertEqual(attempts, [first_owner, second_owner])
                self.assertTrue(spot_api._SPOT_IMAGE_MANIFEST_INITIALIZATION_FAILED.is_set())
                self.assertEqual(spot_api._spot_image_capture_enqueued_count, 0)
                self.assertEqual(spot_api._spot_image_capture_failure_count, 0)
        finally:
            spot_api.stop_spot_image_capture_writer(timeout_sec=2)

    def test_pending_capture_survives_initializer_restart_when_storage_turns_off(self):
        failed = threading.Event()
        resolve = Path.resolve
        fact_path = self.root / spot_image_fact.SPOT_IMAGE_FACT_FILENAME
        unavailable, clock = [True], [100.0]
        image_buffer = io.BytesIO()
        Image.new('RGB', (2, 2), color=(1, 2, 3)).save(image_buffer, format='JPEG')
        payload = image_buffer.getvalue()
        changed_path = self.root / 'new-destination'

        def resolve_path(path, *args, **kwargs):
            if path == fact_path and unavailable[0]:
                failed.set()
                raise PermissionError('accepted capture initializer is temporarily unavailable')
            return resolve(path, *args, **kwargs)

        try:
            with patch.object(Path, 'resolve', resolve_path), \
                    patch.object(spot_api.time, 'monotonic', side_effect=lambda: clock[0]), \
                    patch.object(spot_api.config, 'SPOT_IMAGE_CAPTURE_LINK_TO_OBSERVATION', False):
                admission = spot_api._maybe_enqueue_spot_image_capture(
                    image_bytes=payload, captured_at=1793100000.0,
                    image_url='http://fixture/image', source='fixture',
                    capture_id='spotimg_20261027T112000000000Z_' + 'a' * 32)
                self.assertEqual(admission.status, 'ACCEPTED')
                self.assertTrue(failed.wait(.8))
                first_owner = spot_api._spot_image_capture_thread
                first_owner.join(.5)
                self.assertFalse(first_owner.is_alive(), 'pending capture initializer owner remained alive')
                event = spot_api._spot_image_capture_recovery
                self.assertEqual(event.capture_id, admission.capture_id)
                self.assertEqual(event.image_bytes, payload)
                self.assertGreater(spot_api._spot_image_capture_pending_payload_bytes, 0)
                unavailable[0] = False
                with patch.object(spot_api.config, 'SPOT_IMAGE_CAPTURE_ENABLED', False), \
                        patch.object(spot_api.config, 'LOG_PATH', changed_path):
                    clock[0] = 100.99
                    spot_api._activate_spot_image_storage()
                    self.assertIs(spot_api._spot_image_capture_thread, first_owner)
                    self.assertIs(spot_api._spot_image_capture_recovery, event)
                    clock[0] = 101.0
                    spot_api._activate_spot_image_storage()
                    self.assertTrue(spot_api.flush_spot_image_capture_queue(timeout_sec=2))
                self.assertIsNot(spot_api._spot_image_capture_thread, first_owner)
                self.assertEqual(spot_api._spot_image_capture_pending_payload_bytes, 0)
                self.assertEqual(spot_api._spot_image_capture_written_count, 1)
                self.assertEqual(spot_api._spot_image_capture_recovered_count, 1)
                self.assertEqual(spot_api._spot_image_capture_failure_count, 0)
                self.assertTrue(spot_api._SPOT_IMAGE_MANIFEST_INITIALIZATION_FAILED.is_set())
                self.assertFalse(changed_path.exists())
                with fact_path.open(newline='', encoding='utf-8-sig') as handle:
                    rows = list(csv.DictReader(handle))
                self.assertEqual([row['spot_image_capture_id'] for row in rows], [admission.capture_id])
                images = list((self.root / 'spot_images').rglob('*.jpg'))
                self.assertEqual(len(images), 1)
                self.assertEqual(images[0].read_bytes(), payload)
        finally:
            spot_api.stop_spot_image_capture_writer(timeout_sec=2)

    def test_initializer_retry_caps_delay_and_stops_on_shutdown(self):
        failed = threading.Event()
        resolve = Path.resolve
        fact_path = self.root / spot_image_fact.SPOT_IMAGE_FACT_FILENAME
        clock, attempts = [100.0], []

        def resolve_path(path, *args, **kwargs):
            if path == fact_path:
                attempts.append((clock[0], threading.current_thread()))
                failed.set()
                raise PermissionError('constructor still unavailable')
            return resolve(path, *args, **kwargs)

        try:
            with patch.object(Path, 'resolve', resolve_path), \
                    patch.object(spot_api, '_request_spot_image_manifest_initialization', self.request_initializer), \
                    patch.object(spot_api.time, 'monotonic', side_effect=lambda: clock[0]):
                for deadline in (100, 101, 103, 107, 115, 131, 161, 191):
                    if attempts:
                        previous = spot_api._spot_image_capture_thread
                        clock[0] = deadline - .01
                        spot_api._activate_spot_image_storage()
                        self.request_initializer()
                        self.assertIs(spot_api._spot_image_capture_thread, previous)
                    clock[0] = deadline
                    failed.clear()
                    spot_api._activate_spot_image_storage()
                    self.assertTrue(failed.wait(.8))
                    owner = spot_api._spot_image_capture_thread
                    owner.join(.5)
                    self.assertFalse(owner.is_alive())
                self.assertEqual([when for when, _ in attempts], [100, 101, 103, 107, 115, 131, 161, 191])
                self.assertEqual(len({owner for _, owner in attempts}), 8)
                self.assertFalse(spot_api.stop_spot_image_capture_for_shutdown(timeout_sec=.1))
                clock[0] = 1000
                spot_api._activate_spot_image_storage()
                self.request_initializer()
                spot_api._start_spot_image_capture_worker(force=True)
                self.assertIs(spot_api._spot_image_capture_thread, owner)
                self.assertEqual(len(attempts), 8)
                self.assertEqual(spot_api._spot_image_capture_failure_count, 0)
        finally:
            spot_api.stop_spot_image_capture_writer(timeout_sec=2)

    def test_initializer_restart_waits_for_previous_owner_cleanup(self):
        cleaning, release, recovered = threading.Event(), threading.Event(), threading.Event()
        probe = SpotImageCaptureWriter.probe_storage_destinations
        close = SpotImageCaptureWriter.close_retention_scan
        clock, calls = [100.0], []
        changed_path = self.root / 'next-generation'

        def observed(writer, *, captured_at):
            result = probe(writer, captured_at=captured_at)
            calls.append((writer.log_path, threading.current_thread()))
            if len(calls) == 1:
                raise OSError('initializer failed after obtaining an owner resource')
            recovered.set()
            return result

        def close_owner(writer):
            if writer.log_path == self.root:
                cleaning.set()
                if not release.wait(5):
                    raise TimeoutError('owner cleanup was not released')
            close(writer)

        try:
            with patch.object(SpotImageCaptureWriter, 'probe_storage_destinations', observed), \
                    patch.object(SpotImageCaptureWriter, 'close_retention_scan', close_owner), \
                    patch.object(spot_api, '_request_spot_image_manifest_initialization', self.request_initializer), \
                    patch.object(spot_api.time, 'monotonic', side_effect=lambda: clock[0]):
                spot_api._activate_spot_image_storage()
                self.assertTrue(cleaning.wait(.8))
                owner = spot_api._spot_image_capture_thread
                clock[0] = 101
                with patch.object(spot_api.config, 'LOG_PATH', changed_path):
                    for _ in range(3):
                        spot_api._activate_spot_image_storage()
                    self.assertIs(spot_api._spot_image_capture_thread, owner)
                    self.assertTrue(owner.is_alive())
                    self.assertEqual(len(calls), 1)
                    release.set()
                    owner.join(.5)
                    self.assertFalse(owner.is_alive())
                    spot_api._activate_spot_image_storage()
                    self.assertTrue(recovered.wait(.8))
                    self.assertIsNot(spot_api._spot_image_capture_thread, owner)
                    self.assertEqual([path for path, _ in calls], [self.root, changed_path])
                    self.assertEqual(spot_api._spot_image_capture_writer.log_path, changed_path)
        finally:
            release.set()
            spot_api.stop_spot_image_capture_writer(timeout_sec=2)

    def test_poll_restarts_failed_image_initializer_without_capture(self):
        recovered = threading.Event()
        resolve = Path.resolve
        probe = SpotImageCaptureWriter.probe_storage_destinations
        fact_path = self.root / spot_image_fact.SPOT_IMAGE_FACT_FILENAME
        owners = []

        def resolve_path(path, *args, **kwargs):
            if path == fact_path:
                owners.append(threading.current_thread())
                if len(owners) == 1:
                    raise PermissionError('first constructor access fails')
            return resolve(path, *args, **kwargs)

        def observed(writer, *, captured_at):
            result = probe(writer, captured_at=captured_at)
            recovered.set()
            return result

        async def exercise():
            try:
                await asyncio.wait_for(spot_api.start_spot_poll_loop(), timeout=.5)
                self.assertTrue(await asyncio.to_thread(recovered.wait, 3),
                                'service tick did not restart failed initializer')
                self.assertEqual(len(owners), 2)
                self.assertFalse(owners[0].is_alive())
                self.assertIs(spot_api._spot_image_capture_thread, owners[1])
                self.assertEqual(spot_api._spot_image_capture_enqueued_count, 0)
                self.assertEqual(spot_api._spot_image_capture_failure_count, 0)
            finally:
                try:
                    stopped = await spot_api.stop_spot_poll_loop()
                finally:
                    spot_api.stop_spot_image_capture_writer(timeout_sec=2)

            # The retry restores the worker but keeps the historical initialization failure.
            self.assertFalse(stopped)
            status = spot_api.get_spot_image_capture_shutdown_status()
            self.assertTrue(status['manifest_initialization_failed'])
            self.assertTrue(status['integrity_unresolved'])
            self.assertTrue(status['accounting_consistent'])
            self.assertFalse(status['worker_alive'])
            self.assertEqual(status['unfinished_tasks'], 0)
            self.assertEqual(status['pending_payload_bytes'], 0)

        with patch.object(Path, 'resolve', resolve_path), \
                patch.object(SpotImageCaptureWriter, 'probe_storage_destinations', observed), \
                patch.object(spot_api, '_request_spot_image_manifest_initialization', self.request_initializer), \
                patch.object(spot_api.config, 'SPOT_OBSERVATION_FACT_ENABLED', False), \
                patch.object(spot_api.config, 'SPOT_URL', ''), \
                patch.object(spot_api.config, 'SPOT_INTERNAL_TEMPERATURE_URL', ''), \
                patch.object(spot_api, '_get_http_client', return_value=None), \
                patch.object(spot_api, '_spot_poll_interval_sec', return_value=.01), \
                patch.object(spot_api, '_start_spot_http_transport'), \
                patch.object(spot_api, '_spot_poll_task', None), \
                patch.object(spot_api, '_spot_poll_running', False), \
                patch.object(spot_api, '_img_accepting_requests', False), \
                patch.object(spot_api, '_spot_diagnostic_journal_shutdown_started', False):
            asyncio.run(exercise())

    def test_path_change_keeps_previous_owner_when_actual_scan_close_fails(self):
        self.exercise_path_change_with_scan_close_failure(with_capture=False)

    def test_accepted_capture_survives_previous_scan_close_failure(self):
        self.exercise_path_change_with_scan_close_failure(with_capture=True)

    def exercise_path_change_with_scan_close_failure(self, *, with_capture):
        ready, release = threading.Event(), threading.Event()
        root, changed = self.root, self.root / 'next-generation'
        seed = SpotImageCaptureWriter(log_path=root, capture_root=root / 'spot_images')
        fact = seed.write_capture(image_bytes=b'preserved capture', captured_at=1793106000.0,
                           source_url='http://spot.invalid/image.jpg', source='test',
                           image_age_ms=None, link_checked_at=None, observation_snapshot=None)
        # The live owner skips unreviewed cleanup entirely. Simulate a valid
        # receipt database from earlier activity so this test still exercises
        # closure of a genuinely opened directory scan.
        from backend.FacilityData.spot_image_retention import _write_db, RETENTION_FILENAME
        with _write_db(root / RETENTION_FILENAME, create=True):
            pass
        original = seed.fact_path.read_bytes()
        capture_bytes = b'capture queued before cleanup failed'
        scandir = os.scandir
        initialize = SpotImageCaptureWriter._initialize_manifest_state
        probe = SpotImageCaptureWriter.probe_storage_destinations
        resources, created, previous, closed_by, uncaught = [], [], [], [], []

        class Directory:
            def __init__(self, iterator):
                self.iterator = iterator

            def __enter__(self):
                return self.iterator

            def __exit__(self, *args):
                closed_by.append(threading.current_thread())
                raise OSError('previous generation directory close failed')

        def open_directory(path):
            entries = scandir(path)
            if Path(path) == seed.capture_root:
                resource = Directory(entries)
                resources.append(resource)
                return resource
            return entries

        def initialized(writer):
            created.append(writer.log_path)
            return initialize(writer)

        def start_scan(writer, *, captured_at):
            result = probe(writer, captured_at=captured_at)
            if not previous:
                previous.append(writer)
                writer.last_cleanup_at = 0
                with patch.object(spot_image_fact.time, 'perf_counter', side_effect=(0, 0, 1)):
                    writer._cleanup_retention(time.time())
                ready.set()
                if not release.wait(5):
                    raise TimeoutError('test did not release the previous scan owner')
            return result

        try:
            with patch.object(spot_image_fact.os, 'scandir', open_directory), \
                    patch.object(SpotImageCaptureWriter, '_initialize_manifest_state', initialized), \
                    patch.object(SpotImageCaptureWriter, 'probe_storage_destinations', start_scan), \
                    patch.object(spot_api, '_request_spot_image_manifest_initialization', self.request_initializer), \
                    patch.object(spot_api.config, 'SPOT_IMAGE_CAPTURE_LINK_TO_OBSERVATION', False), \
                    patch.object(threading, 'excepthook', side_effect=lambda args: uncaught.append(args.exc_type)):
                spot_api._activate_spot_image_storage()
                self.assertTrue(ready.wait(2))
                old = previous[0]
                generation = old.config_generation
                self.assertIsNotNone(old._retention_scan)
                owner = spot_api._spot_image_capture_thread
                with patch.object(spot_api.config, 'LOG_PATH', changed):
                    with self.assertRaises(spot_api.FactPersistencePending):
                        spot_api.get_spot_image_capture_manifest_stats(
                            fact_path=changed / spot_image_fact.SPOT_IMAGE_FACT_FILENAME)
                    self.assertEqual(closed_by, [], 'a non-owner thread attempted to close the active scan')
                    if with_capture:
                        admission = spot_api._maybe_enqueue_spot_image_capture(
                            image_bytes=capture_bytes, captured_at=1793106001.0,
                            image_url='http://spot.invalid/image.jpg', source='test', image_age_ms=None,
                            capture_id='capture-next-generation')
                        self.assertTrue(admission.accepted)
                    else:
                        spot_api._activate_spot_image_storage()
                    release.set()
                    owner.join(2)
                    self.assertFalse(owner.is_alive())
                    self.assertIs(spot_api._spot_image_capture_writer, old,
                                  'new writer replaced the owner of the failed directory resource')
                    self.assertEqual(created, [root], 'replacement initialized before previous cleanup succeeded')
                    self.assertTrue(old.probe_manual_recovery_required())
                    self.assertEqual(old.config_generation, generation)
                    self.assertEqual(closed_by, [owner])
                    self.assertIsNotNone(old._retention_scan)
                    self.assertEqual(len(old._unclosed_retention_directories), 1)
                    spot_api._activate_spot_image_storage()
                    self.request_initializer()
                    spot_api._start_spot_image_capture_worker(force=True)
                    self.assertIs(spot_api._spot_image_capture_thread, owner)
                    samples = spot_api.get_spot_image_storage_pressure_samples()
                    self.assertTrue(samples)
                    self.assertTrue(all(s.availability == 'blocked' and s.manual_recovery_required for s in samples))
                    self.assertFalse(spot_api.stop_spot_image_capture_for_shutdown(timeout_sec=2))
                    status = spot_api.get_spot_image_capture_shutdown_status()
                    self.assertFalse(status['writes_drained'])
                    self.assertTrue(status['owner_release_failed'])
                    self.assertTrue(status['accounting_consistent'])
                    self.assertEqual(status['enqueued_count'], int(with_capture))
                    self.assertEqual(status['failure_count'], 0)
                    self.assertEqual(status['unfinished_tasks'], int(with_capture))
                    self.assertEqual(status['written_count'], 0)
                    self.assertEqual(status['pending_recovery'], int(with_capture))
                    self.assertEqual(status['pending_payload_bytes'], len(capture_bytes) if with_capture else 0)
                    if with_capture:
                        event = spot_api._spot_image_capture_recovery
                        self.assertIsNotNone(event)
                        self.assertEqual(event.image_bytes, capture_bytes)
                        self.assertEqual(event.capture_id, 'capture-next-generation')
                        self.assertEqual(event.writer_signature[0], changed)
                        self.assertTrue(all(p['config_generation'] > generation for p in status['pending_destinations']))
                    with self.assertRaises(RuntimeError):
                        spot_api.get_spot_image_capture_manifest_stats(fact_path=seed.fact_path)
                self.assertEqual(uncaught, [])
        finally:
            release.set()
            spot_api.stop_spot_image_capture_writer(timeout_sec=2)
            for resource in resources:
                resource.iterator.close()
        self.assertEqual(seed.fact_path.read_bytes(), original)
        self.assertEqual((root / fact['spot_image_path']).read_bytes(), b'preserved capture')

    def test_failed_owner_cleanup_blocks_initializer_replacement(self):
        cleaning = threading.Event()
        probe = SpotImageCaptureWriter.probe_storage_destinations
        close = SpotImageCaptureWriter.close_retention_scan
        clock, probes, uncaught = [100.0], [], []

        def fail_first_probe(writer, *, captured_at):
            result = probe(writer, captured_at=captured_at)
            probes.append(threading.current_thread())
            if len(probes) == 1:
                raise OSError('initializer error before owner cleanup')
            return result

        def fail_cleanup(writer):
            close(writer)
            cleaning.set()
            raise OSError('owner resource release could not be confirmed')

        try:
            with patch.object(SpotImageCaptureWriter, 'probe_storage_destinations', fail_first_probe), \
                    patch.object(SpotImageCaptureWriter, 'close_retention_scan', fail_cleanup), \
                    patch.object(threading, 'excepthook', side_effect=lambda args: uncaught.append(args.exc_type)), \
                    patch.object(spot_api, '_request_spot_image_manifest_initialization', self.request_initializer), \
                    patch.object(spot_api.time, 'monotonic', side_effect=lambda: clock[0]):
                spot_api._activate_spot_image_storage()
                self.assertTrue(cleaning.wait(.8))
                owner = spot_api._spot_image_capture_thread
                owner.join(.5)
                self.assertFalse(owner.is_alive())
                clock[0] = 101
                spot_api._activate_spot_image_storage()
                self.assertIs(spot_api._spot_image_capture_thread, owner,
                              'new owner started despite unconfirmed resource cleanup')
                spot_api._start_spot_image_capture_worker(force=True)
                self.assertIs(spot_api._spot_image_capture_thread, owner)
                self.assertFalse(spot_api.stop_spot_image_capture_for_shutdown(timeout_sec=.1))
                status = spot_api.get_spot_image_capture_shutdown_status()
                self.assertTrue(status['owner_release_failed'])
                self.assertFalse(status['writes_drained'])
                self.assertTrue(status['integrity_unresolved'])
                with self.assertRaisesRegex(RuntimeError, 'owner resource release'):
                    spot_api.get_spot_image_capture_manifest_stats(
                        fact_path=self.root / spot_image_fact.SPOT_IMAGE_FACT_FILENAME)
                self.assertEqual(uncaught, [])
        finally:
            spot_api.stop_spot_image_capture_writer(timeout_sec=2)

    def test_initialization_failure_is_not_counted_as_a_lost_capture(self):
        with patch.object(spot_api, '_request_spot_image_manifest_initialization', self.request_initializer), \
                patch.object(SpotImageCaptureWriter, '_initialize_manifest_state',
                             side_effect=OSError('injected manifest read failure')):
            self.open_csv()
            self.assertFalse(spot_api.stop_spot_image_capture_for_shutdown(timeout_sec=2))
        status = spot_api.get_spot_image_capture_shutdown_status()
        self.assertFalse(status['worker_alive'])
        self.assertTrue(status['manifest_initialization_failed'])
        self.assertTrue(status['accounting_consistent'])
        self.assertEqual(status['enqueued_count'], 0)
        self.assertEqual(status['failure_count'], 0)
        self.assertTrue(status['integrity_unresolved'])
        with patch.object(SpotImageCaptureWriter, '_initialize_manifest_state',
                          side_effect=AssertionError('closeout retried failed initialization')) as initialize:
            with self.assertRaisesRegex(RuntimeError, 'state is unavailable'):
                self.logger.write_spot_image_fact_final_manifest()
            initialize.assert_not_called()

    def test_reconfiguration_during_owned_initialization_is_not_lost(self):
        started, release = threading.Event(), threading.Event()
        initialize = SpotImageCaptureWriter._initialize_manifest_state
        calls = []

        def blocked_first(writer):
            calls.append(writer.retention_days)
            if len(calls) == 1:
                started.set()
                if not release.wait(5):
                    raise TimeoutError('test initializer not released')
            initialize(writer)

        try:
            with patch.object(spot_api, '_request_spot_image_manifest_initialization', self.request_initializer), \
                    patch.object(SpotImageCaptureWriter, '_initialize_manifest_state', blocked_first):
                self.assert_pending(self.open_csv())
                self.assertTrue(started.wait(.5))
                with patch.object(spot_api.config, 'SPOT_IMAGE_CAPTURE_RETENTION_DAYS', 99):
                    self.request_initializer()
                    release.set()
                    self.assertTrue(spot_api.stop_spot_image_capture_for_shutdown(timeout_sec=2))
                    self.assertEqual(spot_api._spot_image_capture_writer.retention_days, 99)
                    self.assertEqual(len(calls), 2)
                    self.assertTrue(spot_api.get_spot_image_capture_shutdown_status()['accounting_consistent'])
        finally:
            release.set()
            spot_api._reset_spot_image_capture_state_for_tests()

    def test_shutdown_rejects_a_new_initialization_request(self):
        self.assertTrue(spot_api.stop_spot_image_capture_for_shutdown(timeout_sec=2))
        self.request_initializer()
        self.assertFalse(spot_api._SPOT_IMAGE_MANIFEST_INITIALIZATION_REQUESTED.is_set())
        self.assertIsNone(spot_api._spot_image_capture_thread)

    def test_ready_image_manifest_still_has_verified_runtime_hash(self):
        writer = spot_api._get_spot_image_capture_writer()
        metadata = self.open_csv()
        self.assertNotIn('spot_image_fact_closeout', metadata)
        manifest = metadata['spot_image_fact_manifest']
        self.assertEqual(manifest['row_count'], writer.fact_row_count)
        self.assertEqual(manifest['sha256'], writer.fact_sha256)
        self.assertFalse(self.logger._runtime_write_failure_observed)

    def test_large_image_history_checks_split_utf8_rows_and_sha_in_one_pass(self):
        columns = spot_image_fact.SPOT_IMAGE_FACT_COLUMNS
        header = (",".join(columns) + "\r\n").encode("ascii")
        row = ("금형🌡" + "," * (len(columns) - 1) + "\r\n").encode()
        original = b"\xef\xbb\xbf" + header + row * 180
        path = self.root / "large-unquoted.csv"
        path.write_bytes(original)
        with patch.object(spot_image_fact, "_STARTUP_SCAN_MIN_BYTES", 1), \
                patch.object(spot_image_fact, "_STARTUP_SCAN_BUFFER_BYTES", len(header) + 4), \
                patch.object(SpotImageCaptureWriter, "_load_fact_row_count",
                             side_effect=AssertionError("Unexpected second CSV pass")):
            writer = SpotImageCaptureWriter(self.root, self.root / "images", fact_filename=path.name)
        self.assertEqual(writer.try_manifest_stats(), (180, hashlib.sha256(original).hexdigest(), True))
        writer.write_capture(image_bytes=b"\xff\xd8\xff\xd9", captured_at=time.time() + 5,
                             source_url="synthetic", source="upstream", image_age_ms=None,
                             link_checked_at=None, observation_snapshot=None)
        appended = path.read_bytes()
        self.assertTrue(appended.startswith(original))
        self.assertEqual(writer.try_manifest_stats(), (181, hashlib.sha256(appended).hexdigest(), True))

    def test_large_image_history_keeps_strict_fallback_and_rejects_damage(self):
        columns = spot_image_fact.SPOT_IMAGE_FACT_COLUMNS
        header = (",".join(columns) + "\r\n").encode("ascii")
        separators = b"," * (len(columns) - 1)
        cases = (
            (b'"a\r\nb""c"' + separators + b"\r\n", True),
            (b"\xff" + separators + b"\r\n", False),
            (b"too,few\r\n", False),
            (b"truncated" + separators, False),
        )
        for index, (row, valid) in enumerate(cases):
            with self.subTest(case=index):
                path = self.root / f"large-fallback-{index}.csv"
                original = header + row
                path.write_bytes(original)
                with patch.object(spot_image_fact, "_STARTUP_SCAN_MIN_BYTES", 1):
                    writer = SpotImageCaptureWriter(self.root, self.root / "images", fact_filename=path.name)
                stats = writer.try_manifest_stats()
                self.assertEqual(stats[2], valid)
                if valid:
                    self.assertEqual(stats, (1, hashlib.sha256(original).hexdigest(), True))
                else:
                    self.assertIsNone(stats[1])
                self.assertEqual(path.read_bytes(), original)

    def test_large_image_history_cannot_publish_after_file_identity_changes(self):
        columns = spot_image_fact.SPOT_IMAGE_FACT_COLUMNS
        path = self.root / "large-replaced.csv"
        original = (",".join(columns) + "\r\n" + "," * (len(columns) - 1) + "\r\n").encode("ascii")
        path.write_bytes(original)
        initial_check = SpotImageCaptureWriter._assert_initial_reader_identity
        reads = 0

        def change_before_final_check(writer, stream):
            nonlocal reads
            reads += 1
            if reads == 2:
                info = path.stat()
                os.utime(path, ns=(info.st_atime_ns, info.st_mtime_ns - 2_000_000_000))
            initial_check(writer, stream)

        with patch.object(spot_image_fact, "_STARTUP_SCAN_MIN_BYTES", 1), \
                patch.object(SpotImageCaptureWriter, "_assert_initial_reader_identity", change_before_final_check):
            writer = SpotImageCaptureWriter(self.root, self.root / "images", fact_filename=path.name)
        self.assertEqual(reads, 2)
        self.assertEqual(writer.try_manifest_stats(), (0, None, False))
        self.assertEqual(path.read_bytes(), original)

    def test_final_manifest_path_remains_strict(self):
        spot_api._get_spot_image_capture_writer()
        with self.assertRaisesRegex(RuntimeError, 'path does not match'):
            self.logger._spot_image_fact_manifest(self.root / 'different')

    def test_cold_writer_with_wrong_path_is_failure_not_pending(self):
        with self.assertRaisesRegex(RuntimeError, 'path does not match'):
            self.logger._spot_image_fact_manifest(self.root / 'different', wait_for_manifest=False)
        self.assertIsNone(spot_api._spot_image_capture_writer)

    def test_stale_writer_does_not_start_replacement_during_csv_open(self):
        previous = spot_api._get_spot_image_capture_writer()
        with patch.object(spot_api.config, 'SPOT_IMAGE_CAPTURE_RETENTION_DAYS', 99):
            self.assert_pending(self.open_csv())
        self.assertIs(spot_api._spot_image_capture_writer, previous)

    def test_busy_image_file_does_not_hold_csv_startup(self):
        spot_api._get_spot_image_capture_writer()
        held, release = threading.Event(), threading.Event()

        def hold_file():
            with spot_image_fact._SPOT_IMAGE_FACT_FILE_LOCK:
                held.set()
                if not release.wait(5):
                    raise TimeoutError('test image lock not released')

        with ThreadPoolExecutor(max_workers=2) as executor:
            holding = executor.submit(hold_file)
            self.assertTrue(held.wait(2))
            opening = executor.submit(self.open_csv)
            try:
                self.assert_pending(opening.result(timeout=3))
                self.assertFalse(release.is_set())
            finally:
                release.set()
                holding.result(timeout=2)
                opening.result(timeout=2)

    def test_invalid_ready_manifest_remains_real_failure(self):
        writer = spot_api._get_spot_image_capture_writer()
        writer._manifest_state_ready = False
        metadata = self.open_csv()
        self.assertEqual(metadata['spot_image_fact_closeout']['reason'],
                         'runtime-manifest-unavailable-at-open')
        self.assertTrue(self.logger._runtime_write_failure_observed)
        with self.assertRaisesRegex(RuntimeError, 'state is unavailable'):
            self.logger.write_spot_image_fact_final_manifest()

    def test_pending_startup_does_not_replace_final_manifest_validation(self):
        self.assert_pending(self.open_csv())
        writer = spot_api._get_spot_image_capture_writer()
        path = self.logger.write_spot_image_fact_final_manifest()
        final = json.loads(path.read_text(encoding='utf-8'))
        self.assertEqual(final['fact_path'], str(writer.fact_path))
        self.assertEqual(final['row_count'], writer.fact_row_count)
        self.assertEqual(final['sha256'], writer.fact_sha256)


class CsvPayloadEngineReservationTests(unittest.TestCase):
    def test_csv_output_reservation_matches_rendered_record_at_boundaries(self):
        from backend.FacilityData import persistence_payload as payload
        from backend.FacilityData.repository import (
            CSV_ROW_DIGEST_BYTES, CSV_ROW_READBACK_BYTES, _csv_output_workspace,
        )

        rows = [(), ("",), ('é,"', "\r\n", "가😀")]
        rows.extend(("x" * (length - 3) + "😀",) for length in (32767, 32768, 32769))
        native = payload._native_payload
        with ExitStack() as hooks:
            spy = (hooks.enter_context(patch.object(native, "csv_record_sizes_if_exact",
                                                    wraps=native.csv_record_sizes_if_exact))
                   if native is not None else None)
            for index, row in enumerate(rows):
                buffer = io.StringIO(newline="")
                csv.writer(buffer).writerow(row)
                rendered = buffer.getvalue()
                count = len(rendered)
                encoded = len(rendered.encode("utf-8"))
                highest = max(map(ord, rendered), default=0)
                width = 1 if highest <= 0xff else 2 if highest <= 0xffff else 4
                reservation = (2 * (count // 32768 + 1) * 32768 * 4
                               + count * width + 2 * encoded + 3 + io.DEFAULT_BUFFER_SIZE
                               + CSV_ROW_READBACK_BYTES + 3 * CSV_ROW_DIGEST_BYTES)
                with self.subTest(fields=len(row), characters=count):
                    with patch.object(payload, "_native_payload", None):
                        self.assertEqual(_csv_output_workspace(row), reservation)
                    self.assertEqual(_csv_output_workspace(row), reservation)
                    if spy is not None:
                        self.assertEqual(spy.call_count, index + 1)
                        self.assertIs(spy.call_args.args[0], row)
            with self.assertRaisesRegex(ValueError, "^Unpaired surrogate in fact CSV output$"):
                _csv_output_workspace(("\uD800",))


class ImageStartupScanTests(unittest.TestCase):
    header = ','.join(spot_image_fact.SPOT_IMAGE_FACT_COLUMNS).encode('ascii') + b'\r\n'
    separators = b',' * (len(spot_image_fact.SPOT_IMAGE_FACT_COLUMNS) - 1)

    def test_image_fact_token_count_lean_vectors(self):
        vectors = [
            (False, [32], b'', 0), (False, [32, 32], b'', 1), (False, [32, 32, 32], b'', 2),
            (True, [], b'', None), (True, [0], b'', None), (True, [31], b'', None),
            (True, [32], b'', 1), (True, [33], b'', None), (True, [32, 32], b'', 2),
            (True, [31, 33], b'', None), (True, [33, 31], b'', None), (False, [32, 31, 33], b'', None),
            *((True, [32], token, None) for token in (b',', b'\n', b'"', b'\r')),
        ]
        self.assertEqual(len(spot_image_fact.SPOT_IMAGE_FACT_COLUMNS), 33)
        self.assertEqual(len(vectors), 16)
        for seen, widths, tail, expected in vectors:
            block = b''.join(self.header if not seen and i == 0 else b','*width+b'\n'
                             for i, width in enumerate(widths)) + tail
            with self.subTest(seen=seen, widths=widths, tail=tail):
                self.assertEqual(spot_image_fact._count_simple_fact_rows(block, seen), expected)

    def test_ignored_characters_must_not_merge_two_physical_records(self):
        for token in (b'X', '값'.encode(), b'\x00', b'\r', b'"'):
            data = self.separators + b'\r' + token + b'\n'
            self.assertIsNone(spot_image_fact._count_simple_fact_rows(data, True))
        self.assertIsNone(spot_image_fact._count_simple_fact_rows(b'\xff' + self.separators + b'\n', True))
        self.assertIsNone(spot_image_fact._count_simple_fact_rows(b'X'*spot_image_fact.SPOT_IMAGE_FACT_ROW_BYTE_LIMIT
                                                       + self.separators + b'\n', True))

    def test_all_bounded_delimiter_inputs_against_record_shape(self):
        # Mirror ImageFactTokenCount.bounded, but use the original header bytes
        # and the schema width as an independent acceptance oracle.
        checked = 0
        for nrows in range(3):
            for widths in product(range(35), repeat=nrows):
                body = b''.join(b','*n + b'\n' for n in widths)
                for seen, tail in product((True, False), (b'', b',', b'\n', b'"', b'\r')):
                    raw = (b'' if seen else self.header) + body + tail
                    valid = raw and not tail and all(n == len(spot_image_fact.SPOT_IMAGE_FACT_COLUMNS)-1 for n in widths)
                    expected = nrows if valid else None
                    self.assertEqual(spot_image_fact._count_simple_fact_rows(raw, seen), expected, (widths, seen, tail))
                    checked += 1
        self.assertEqual(checked, 12610)

    def test_mixed_endings_and_quoted_newline_with_every_split_in_the_first_row(self):
        first = '"한,글\r\n두""번째"'.encode() + self.separators + b'\r\n'
        data = b'\xef\xbb\xbf' + self.header + first + b'plain' + self.separators + b'\n'
        expected = list(csv.reader(io.StringIO(data.decode('utf-8-sig'), newline=''), strict=True))
        self.assertEqual(len(expected), 3)
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            path = root/spot_image_fact.SPOT_IMAGE_FACT_FILENAME
            path.write_bytes(data)
            for shift in range(len(first) + 1):
                with (self.subTest(shift=shift), patch.object(spot_image_fact, '_STARTUP_SCAN_MIN_BYTES', 1),
                      patch.object(spot_image_fact, '_STARTUP_SCAN_BUFFER_BYTES', len(self.header)+3+shift)):
                    writer = spot_image_fact.SpotImageCaptureWriter(root, root/'images')
                    self.assertEqual(writer.try_manifest_stats(), (2, hashlib.sha256(data).hexdigest(), True))
            self.assertEqual(path.read_bytes(), data)

    def test_one_quoted_block_does_not_force_reread_of_remaining_history(self):
        rows = b'"a,b"' + self.separators + b'\r\n' + (b'plain' + self.separators + b'\n')*500
        data = self.header + rows
        with (tempfile.TemporaryDirectory() as temp, patch.object(spot_image_fact, '_STARTUP_SCAN_MIN_BYTES', 1),
              patch.object(spot_image_fact, '_STARTUP_SCAN_BUFFER_BYTES', 2048),
              patch.object(spot_image_fact.SpotImageCaptureWriter, '_load_fact_row_count', side_effect=AssertionError)):
            root = Path(temp)
            (root/spot_image_fact.SPOT_IMAGE_FACT_FILENAME).write_bytes(data)
            writer = spot_image_fact.SpotImageCaptureWriter(root, root/'images')
            self.assertEqual(writer.try_manifest_stats(), (501, hashlib.sha256(data).hexdigest(), True))

    def test_corrupt_history_never_looks_ready_and_is_not_modified(self):
        for bad in (b'"open' + self.separators + b'\n', b'"a"x' + self.separators + b'\n',
                    self.separators + b'\rX\n', self.separators[:-1] + b'\n' + self.separators + b',\n',
                    b'incomplete' + self.separators):
            with (self.subTest(bad=bad), tempfile.TemporaryDirectory() as temp,
                  patch.object(spot_image_fact, '_STARTUP_SCAN_MIN_BYTES', 1)):
                root = Path(temp)
                path = root/spot_image_fact.SPOT_IMAGE_FACT_FILENAME
                data = self.header + bad
                path.write_bytes(data)
                writer = spot_image_fact.SpotImageCaptureWriter(root, root/'images')
                self.assertFalse(writer.try_manifest_stats()[2])
                self.assertEqual(writer.probe_storage_destinations(captured_at=time.time())[0]
                                 ['current_storage_availability'], 'blocked')
                self.assertEqual(path.read_bytes(), data)


class ImageSegmentBoundaryTests(unittest.TestCase):
    def setUp(self):
        from backend.FacilityData import spot_image_segments
        self.seg = spot_image_segments
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name)
        self.photos = self.root / "spot_images"
        self.path = self.root / spot_image_fact.SPOT_IMAGE_FACT_FILENAME
        self.payload = io.BytesIO()
        Image.new("RGB", (36, 25), (14, 29, 56)).save(self.payload, format="JPEG")

    def session(self):
        return self.seg.image_segment_session(self.root, self.photos)

    def capture(self, n):
        return dict(capture_id=f"spotimg_20261215T071100000000Z_{n:032x}",
                    captured_at=2_000_000_000.0, image_bytes=self.payload.getvalue(), source="upstream",
                    image_age_ms=0., link_checked_at=2_000_000_000.0, source_url="http://127.0.0.1/mock",
                    observation_snapshot=dict(spot_service_instance_id="segment-test", spot_poll_seq=n,
                        spot_last_poll_completed_at="2033-05-18T03:33:20Z"))

    def legacy(self):
        owner = SpotImageCaptureWriter(self.root, self.photos)
        owner.write_capture(**self.capture(1))
        return owner.manifest_snapshot("live")

    def split(self):
        old = self.legacy()
        self.seg.prepare_legacy_image_parts(self.root, self.photos, old)
        with patch.object(self.seg, "STARTUP_SEGMENT_BYTES", old.identity[2]), self.session() as session:
            session.write_capture(**self.capture(3))
            return session.writer.fact_path

    def test_boundary_original_retained_same_id_restores_missing_jpeg_without_fact_append(self):
        tail = self.split()
        files = {p: p.read_bytes() for p in (self.path, tail)}
        for picture in self.photos.rglob("*.jpg"):
            picture.unlink()
        observed = {}
        with self.session() as session:
            for key in (1, 3):
                session.write_capture(**self.capture(key), on_output=lambda sink, state, digest, identity:
                                      observed.update({(key, sink): (state, identity)}))
            self.assertEqual(session.writer.written_count, 0)
        self.assertEqual(len(list(self.photos.rglob("*.jpg"))), 2)
        for key, p in [(1, self.path), (3, tail)]:
            self.assertEqual(p.read_bytes(), files[p])
            self.assertEqual(observed[key, "image_fact"], ("ALREADY_COMMITTED", self.seg._stamp(p)[:4]))
        self.assertEqual([p.rows for p in self.seg.closed_image_parts(self.root)], [1, 1])

    def test_live_rollover_counts_exact_utf8_row_and_replays_without_rotation(self):
        first = self.capture(1)
        first['source_url'] = 'http://mock/온도,"image"'
        with self.session() as session:
            session.write_capture(**first)
        limit = self.path.stat().st_size
        before = self.path.read_bytes()
        with (patch.object(self.seg, '_utc_storage_day', return_value='2099-12-18') as clock,
              self.seg.image_segment_session(self.root, self.photos, segment_byte_limit=limit) as session):
            # The already full legacy part is still readable, and a replay is
            # never an append. The next two equal-size rows force live splits.
            session.write_capture(**first)
            second = dict(first, capture_id=self.capture(2)['capture_id'])
            third = dict(first, capture_id=self.capture(3)['capture_id'])
            session.write_capture(**second)
            self.assertEqual(session.writer.fact_path.stat().st_size, limit)
            clock.return_value = '2099-12-19'
            session.write_capture(**third)
            self.assertEqual(session.writer.fact_path.stat().st_size, limit)
            session.write_capture(**second)
            self.assertEqual(session.sealed_rows, 2)
        self.assertEqual(self.path.read_bytes(), before)
        parts = self.seg.closed_image_parts(self.root)
        self.assertEqual([part.rows for part in parts], [1, 1, 1])
        self.assertEqual([part.stamp[2] for part in parts], [limit] * 3)
        self.assertEqual([part.storage_day for part in parts[1:]], ['2099-12-18', '2099-12-19'])

    def test_live_utc_midnight_reversal_and_late_id(self):
        with patch.object(self.seg, '_utc_storage_day', return_value='2026-12-18') as clock:
            with self.session() as session:
                session.write_capture(**self.capture(3))
                clock.return_value = '2026-12-19'
                session.write_capture(**self.capture(3))
                self.assertFalse(session.sealed)
                session.write_capture(**self.capture(2))
                clock.return_value = '2026-12-17'
                session.write_capture(**self.capture(1))
            parts = self.seg.closed_image_parts(self.root)
            self.assertEqual([(part.rows, part.storage_day) for part in parts], [(1, '2026-12-18'), (2, '2026-12-19')])
            with self.session() as session:
                session.write_capture(**self.capture(4))
        self.assertEqual([(part.rows, part.storage_day) for part in self.seg.closed_image_parts(self.root)],
                         [(1, '2026-12-18'), (3, '2026-12-19')])

    def test_empty_header_day_change_reuses_file_and_oversized_row_has_no_output(self):
        with patch.object(self.seg, '_utc_storage_day', return_value='2026-12-18') as clock:
            with self.session():
                pass
            clock.return_value = '2026-12-19'
            with self.assertRaisesRegex(ValueError, 'image_fact_segment_row_byte_limit'):
                with self.seg.image_segment_session(self.root, self.photos, segment_byte_limit=len(self.seg._HEADER)+10) as session:
                    session.write_capture(**self.capture(1))
            self.assertTrue(session.failed)
            self.assertEqual(self.path.read_bytes(), self.seg._HEADER)
            self.assertEqual(self.seg._names(self.root), {self.path.name})
            self.assertFalse(self.photos.exists())
            with self.assertRaisesRegex(RuntimeError, 'pending recovery required'):
                self.seg.closed_image_parts(self.root)

    def test_empty_header_is_reused_across_midnight_and_restarts(self):
        with patch.object(self.seg, '_utc_storage_day', return_value='2026-12-18') as clock:
            with self.session():
                pass
            clock.return_value = '2026-12-19'
            with self.session() as session:
                clock.return_value = '2026-12-20'
                session.write_capture(**self.capture(1))
                self.assertEqual(session.writer.fact_path, self.path)
        self.assertEqual([(p.rows, p.storage_day) for p in self.seg.closed_image_parts(self.root)], [(1, '2026-12-20')])

    def test_live_header_publication_failure_does_not_admit_next_capture(self):
        publish = self.seg._publish
        with patch.object(self.seg, '_utc_storage_day', return_value='2026-12-18') as clock:
            with self.assertRaisesRegex(OSError, 'new header commit'):
                with self.session() as session:
                    session.write_capture(**self.capture(1))
                    clock.return_value = '2026-12-19'
                    def fail_header(root, photos, parts, active):
                        if len(parts) == 2:
                            raise OSError('new header commit')
                        return publish(root, photos, parts, active)
                    with patch.object(self.seg, '_publish', side_effect=fail_header):
                        session.write_capture(**self.capture(2))
        self.assertEqual(len(list(self.photos.rglob('*.jpg'))), 1)
        self.seg.reconcile_image_segments(self.root, self.photos, confirmed=None)
        self.assertEqual([part.rows for part in self.seg.closed_image_parts(self.root)], [1, 0])

    def test_live_catalog_limit_keeps_original_pending_part(self):
        with patch.object(self.seg, '_utc_storage_day', return_value='2026-12-18') as clock:
            with self.assertRaisesRegex(RuntimeError, 'catalog limit'):
                with self.session() as session:
                    session.write_capture(**self.capture(1))
                    catalog = self.root / self.seg._CATALOG
                    before = catalog.read_bytes()
                    first = self.path.read_bytes()
                    clock.return_value = '2026-12-19'
                    with patch.object(self.seg, '_MAX_CATALOG_BYTES', len(before)):
                        session.write_capture(**self.capture(2))
        self.assertEqual(catalog.read_bytes(), before)
        self.assertEqual(self.path.read_bytes(), first)
        self.assertEqual(self.seg._names(self.root), {self.path.name})
        self.assertEqual(len(list(self.photos.rglob('*.jpg'))), 1)

    def test_closeout_detects_same_size_edit_during_synchronization(self):
        original_fsync = os.fsync
        with self.assertRaisesRegex(RuntimeError, 'changed during segment synchronization'):
            with self.session() as session:
                session.write_capture(**self.capture(1))
                original = self.path.read_bytes()
                before = self.path.stat()
                def edit_after_sync(fd):
                    original_fsync(fd)
                    time.sleep(.02)
                    self.path.write_bytes(original.replace(b'upstream', b'tampered'))
                    os.utime(self.path, ns=(before.st_atime_ns, before.st_mtime_ns))
                with patch.object(self.seg.os, 'fsync', side_effect=edit_after_sync):
                    session._finish()
        self.assertEqual(self.path.stat().st_size, before.st_size)
        self.assertEqual(self.path.stat().st_mtime_ns, before.st_mtime_ns)
        self.assertTrue(session.failed)
        with self.assertRaisesRegex(RuntimeError, 'pending recovery required'):
            self.seg.closed_image_parts(self.root)

    def test_live_rotation_requires_durable_previous_output_ack(self):
        from backend.FacilityData.image_output_evidence import ImageOutputPublisher
        from backend.FacilityData.persistence_trace import PersistenceTraceWriter
        trace = PersistenceTraceWriter(self.root/'trace', 'image-producer', config_generation=0)
        publisher = ImageOutputPublisher(trace, threading.Lock(), threading.Event(), 'test')
        destinations = (('image_fact', str(self.path)), ('image_jpeg', str(self.photos)))
        with patch.object(self.seg, '_utc_storage_day', return_value='2026-12-18') as clock:
            writer = self.seg.QueuedImageWriter(self.root, self.photos, evidence_wait_seconds=.01)
            try:
                args = self.capture(1)
                intent = publisher.intent(args['capture_id'], 1, destinations)
                intent.claim(args['capture_id'], 1, destinations)
                publisher.accept(intent)
                attempt = publisher.attempt(intent, b's'*32)
                writer.write_capture(**args, on_output=attempt.data)
                result = attempt.finish()
                self.assertTrue(publisher.publish(result))
                writer.record_output(result)
                clock.return_value = '2026-12-19'
                with self.assertRaisesRegex(RuntimeError, 'acknowledgement timed out'):
                    writer.write_capture(**self.capture(2))
                self.assertTrue(writer.session.failed)
                self.assertEqual(len(list(self.photos.rglob('*.jpg'))), 1)
                self.assertEqual(self.seg._names(self.root), {self.path.name})
            finally:
                with self.assertRaisesRegex(RuntimeError, 'unresolved segment queue'):
                    writer.finish(None, clean=False)

    def test_live_rotation_exposes_one_coherent_snapshot_without_waiting_for_trace(self):
        from backend.FacilityData.image_output_evidence import ImageOutputPublisher
        from backend.FacilityData.persistence_trace import PersistenceTraceWriter
        trace = PersistenceTraceWriter(self.root/'trace', 'image-producer', config_generation=0)
        publisher = ImageOutputPublisher(trace, threading.Lock(), threading.Event(), 'test')
        destinations = (('image_fact', str(self.path)), ('image_jpeg', str(self.photos)))
        with patch.object(self.seg, '_utc_storage_day', return_value='2026-12-18') as clock:
            writer = self.seg.QueuedImageWriter(self.root, self.photos, evidence_wait_seconds=3.)
            args = self.capture(1)
            intent = publisher.intent(args['capture_id'], 1, destinations)
            intent.claim(args['capture_id'], 1, destinations)
            publisher.accept(intent)
            attempt = publisher.attempt(intent, b's'*32)
            writer.write_capture(**args, on_output=attempt.data)
            result = attempt.finish()
            self.assertTrue(publisher.publish(result))
            writer.record_output(result)
            publisher._wake.clear()
            clock.return_value = '2026-12-19'

            def acknowledge_while_rotating():
                if not publisher._wake.wait(2.):
                    raise RuntimeError('no rollover receipt requested')
                view = writer.try_manifest_view()
                self.assertTrue(trace.flush(force=True))
                publisher.acknowledge()
                return view

            try:
                with ThreadPoolExecutor(1) as executor:
                    during = executor.submit(acknowledge_while_rotating)
                    writer.write_capture(**self.capture(2))
                    self.assertIsNone(during.result(timeout=3.))
                stats, metadata = writer.try_manifest_view()
                self.assertEqual(stats[0], 1)
                self.assertEqual(metadata['segments']['total_rows'], 2)
                self.assertEqual(metadata['segments']['count'], 2)
                self.assertEqual(metadata['fact_filename'], self.seg._name(1))
                writer.finish(writer.manifest_snapshot('all'), clean=True)
                self.assertEqual(writer.receipt.total_rows, 2)
            finally:
                if not writer.session.closed:
                    with self.assertRaisesRegex(RuntimeError, 'unresolved segment queue'):
                        writer.finish(None, clean=False)

    def test_overlapping_id_ranges_and_rollback_preserve_observation_links(self):
        from backend.FacilityData.spot_image_linkage_fact import (
            infer_spot_image_linkage_facts, validate_spot_image_linkage_outputs, write_spot_image_linkage_artifacts,
        )
        self.split()
        with patch.object(self.seg, "STARTUP_SEGMENT_BYTES", 1), self.session() as session:
            for key in (4, 2, 3, 2, 1):
                session.write_capture(**self.capture(key))
        parts = self.seg.closed_image_parts(self.root)
        self.assertEqual([p.rows for p in parts], [1, 1, 2])
        dst = self.root / "rollback"
        dst.mkdir()
        export = dst/self.path.name
        self.assertEqual(self.seg.export_legacy_image_facts(self.root, export), 4)
        with self.assertRaises(FileExistsError):
            self.seg.export_legacy_image_facts(self.root, export)
        with export.open(encoding="utf-8-sig", newline="") as stream:
            rows = list(csv.DictReader(stream))
        self.assertEqual([row["spot_image_capture_id"] for row in rows],
                         [self.capture(k)["capture_id"] for k in (1, 3, 4, 2)])
        source = [dict(sample_seq=str(k), timestamp_utc="2033-05-18T03:33:20Z",
                       spot_observation_key=f"segment-test:{k}",
                       spot_image_capture_id_nearest=self.capture(k)["capture_id"]) for k in (1, 2, 3, 4)]
        links = infer_spot_image_linkage_facts(source, rows, source_csv_sha256="a"*64)
        self.assertEqual([r["linkage_status"] for r in links], ["matched"]*4)
        self.assertEqual([r["realtime_pointer_status"] for r in links], ["same_as_posthoc"]*4)
        self.assertEqual([r["image_fact_row_number"] for r in links], ["2", "5", "3", "4"])
        csv_path = dst / "synthetic.csv"
        with csv_path.open("x", encoding="utf-8-sig", newline="") as handle:
            writer = csv.DictWriter(handle, fieldnames=list(source[0]))
            writer.writeheader()
            writer.writerows(source)
        linked, report = dst/"linkage.csv", dst/"linkage.json"
        write_spot_image_linkage_artifacts(source_csv_path=csv_path, spot_image_fact_path=export,
                                          fact_output_path=linked, report_output_path=report)
        errors, stats = validate_spot_image_linkage_outputs(source_csv_path=csv_path, spot_image_fact_path=export,
                                                           linkage_fact_path=linked, linkage_report_path=report)
        self.assertEqual(errors, [])
        self.assertEqual(stats["spot_image_linkage_matched_rows"], "4")
        old = SpotImageCaptureWriter(dst, dst/"spot_images")
        self.assertEqual(old.try_manifest_stats(), (4, hashlib.sha256(export.read_bytes()).hexdigest(), True))
        old.write_capture(**self.capture(5))
        self.assertEqual(old.fact_row_count, 5)
        self.assertEqual(sum(p.rows for p in self.seg.closed_image_parts(self.root)), 4)

    def test_conflict_aborts_even_if_caller_catches_error(self):
        tail = self.split()
        saved = self.path.read_bytes(), tail.read_bytes()
        with self.assertRaisesRegex(RuntimeError, "session unavailable"):
            with self.session() as session:
                before = session.writer.manifest_snapshot("live")
                with self.assertRaisesRegex(RuntimeError, "conflicts"):
                    session.write_capture(**dict(self.capture(1), source="different"))
        self.assertEqual((self.path.read_bytes(), tail.read_bytes()), saved)
        with self.assertRaisesRegex(RuntimeError, "pending recovery"), self.session():
            self.fail()
        self.seg.reconcile_image_segments(self.root, self.photos, confirmed=before)
        self.assertEqual(sum(p.rows for p in self.seg.closed_image_parts(self.root)), 2)

    def test_recover_verified_append_but_never_recreate_missing_active(self):
        tail = self.split()
        with self.assertRaisesRegex(RuntimeError, "interrupted"):
            with self.session() as session:
                session.write_capture(**self.capture(2))
                confirmed = session.writer.manifest_snapshot("live")
                raise RuntimeError("interrupted")
        with self.assertRaises(RuntimeError):
            self.seg.closed_image_parts(self.root)
        with self.assertRaisesRegex(RuntimeError, "receipt required"):
            self.seg.reconcile_image_segments(self.root, self.photos, confirmed=None)
        self.seg.reconcile_image_segments(self.root, self.photos, confirmed=confirmed)
        with self.session() as session:
            session.write_capture(**self.capture(2))
            self.assertEqual(session.writer.written_count, 0)
        self.assertEqual(sum(p.rows for p in self.seg.closed_image_parts(self.root)), 3)
        with self.assertRaises(FileNotFoundError), self.session():
            tail.unlink()
        with self.assertRaises(RuntimeError):
            self.seg.reconcile_image_segments(self.root, self.photos, confirmed=None)
        self.assertFalse(tail.exists())

    def test_interrupted_header_publication_recovers_only_exact_header(self):
        old = self.legacy()
        self.seg.prepare_legacy_image_parts(self.root, self.photos, old)
        publish = self.seg._publish
        def stop_second(root, photos, parts, active):
            if len(parts) == 2:
                raise OSError("before active commit")
            publish(root, photos, parts, active)
        with (patch.object(self.seg, "STARTUP_SEGMENT_BYTES", 1),
              patch.object(self.seg, "_publish", side_effect=stop_second),
              self.assertRaisesRegex(OSError, "before active commit"), self.session()):
            self.fail()
        with self.assertRaises(RuntimeError), self.session():
            self.fail()
        self.seg.reconcile_image_segments(self.root, self.photos, confirmed=None)
        with self.session() as session:
            session.write_capture(**self.capture(1))
            session.write_capture(**self.capture(2))
        self.assertEqual([p.rows for p in self.seg.closed_image_parts(self.root)], [1, 1])

    def test_reservation_without_file_is_recoverable(self):
        with (patch.object(self.seg, "_reserve_header", side_effect=OSError("no file")),
              self.assertRaises(OSError), self.session()):
            self.fail()
        self.assertFalse(self.path.exists())
        self.seg.reconcile_image_segments(self.root, self.photos, confirmed=None)
        with self.session() as session:
            session.write_capture(**self.capture(1))
        self.assertEqual(self.seg.closed_image_parts(self.root)[0].rows, 1)

    def test_tampered_sealed_segment_same_length_and_restored_mtime_blocks_reopen(self):
        tail = self.split()
        old = self.path.stat()
        before = self.path.read_bytes()
        time.sleep(.02)
        self.path.write_bytes(before.replace(b"upstream", b"tampered"))
        self.assertNotEqual(self.path.read_bytes(), before)
        os.utime(self.path, ns=(old.st_atime_ns, old.st_mtime_ns))
        with self.assertRaisesRegex(RuntimeError, "changed segment"), self.session():
            self.fail()
        self.assertTrue(tail.exists())

    def test_truncated_prefix_is_not_a_new_receipt(self):
        old = self.legacy()
        before = self.path.read_bytes()
        self.path.write_bytes(before[:-2])
        with self.assertRaises(RuntimeError):
            self.seg.prepare_legacy_image_parts(self.root, self.photos, old)
        self.assertFalse((self.root/self.seg._CATALOG).exists())
        self.assertEqual(self.path.read_bytes(), before[:-2])

    def test_lock_stale_session_path_binding_and_unknown_part(self):
        self.split()
        with self.session() as current:
            with self.assertRaises(OSError), self.session():
                self.fail()
        with self.assertRaises(RuntimeError):
            current.write_capture(**self.capture(2))
        with (self.assertRaisesRegex(RuntimeError, "capture path mismatch"),
              self.seg.image_segment_session(self.root, self.root/"other")):
            self.fail()
        extra = self.root/"spot_image_fact.part-00000003.csv"
        extra.write_bytes(b"must not overwrite")
        with self.assertRaisesRegex(RuntimeError, "missing or unknown"), self.session():
            self.fail()
        self.assertEqual(extra.read_bytes(), b"must not overwrite")

    def test_duplicate_legacy_rows_internally_consistent_hash_still_rejected(self):
        self.legacy()
        with self.path.open("ab") as out:
            out.write(self.path.read_bytes().splitlines(keepends=True)[1])
        owner = SpotImageCaptureWriter(self.root, self.photos)
        with self.assertRaisesRegex(RuntimeError, "duplicate capture ID"):
            self.seg.prepare_legacy_image_parts(self.root, self.photos, owner.manifest_snapshot("live"))
        self.assertFalse((self.root/self.seg._CATALOG).exists())

    def test_unconfirmed_header_tail_and_previously_published_rows_cannot_be_overwritten(self):
        with (patch.object(self.seg, "_reserve_header", side_effect=OSError("unavailable")),
              self.assertRaises(OSError), self.session()):
            self.fail()
        self.path.write_bytes(b"partial")
        with self.assertRaises(RuntimeError):
            self.seg.reconcile_image_segments(self.root, self.photos, confirmed=None)
        self.assertEqual(self.path.read_bytes(), b"partial")
        with self.assertRaises(RuntimeError):
            self.seg.closed_image_parts(self.root)

    def test_stale_receipt_cannot_accept_a_new_tail(self):
        self.split()
        with self.assertRaisesRegex(RuntimeError, "interrupted"), self.session() as session:
            stale = session.writer.manifest_snapshot("live")
            session.write_capture(**self.capture(5))
            raise RuntimeError("interrupted")
        with self.assertRaisesRegex(RuntimeError, "receipt"):
            self.seg.reconcile_image_segments(self.root, self.photos, confirmed=stale)
        with self.assertRaisesRegex(RuntimeError, "pending recovery"), self.session():
            self.fail()

    def test_permissions_do_not_cross_thread_and_unknown_append_cannot_commit(self):
        with self.assertRaisesRegex(RuntimeError, "unaccounted append"), self.session() as session:
            with ThreadPoolExecutor(1) as pool:
                with self.assertRaisesRegex(RuntimeError, "wrong session owner"):
                    pool.submit(session.write_capture, **self.capture(8)).result(timeout=3)
            self.assertEqual(session.writer.written_count, 0)
            session.writer.write_capture(**self.capture(1))
        with self.assertRaisesRegex(RuntimeError, "pending recovery"):
            self.seg.closed_image_parts(self.root)

    def test_corrupt_catalog_never_accepted_as_clean(self):
        self.split()
        path = self.root / self.seg._CATALOG
        record = json.loads(path.read_bytes())
        record["body"]["parts"][0]["rows"] += 1
        path.write_text(json.dumps(record), encoding="ascii")
        with self.assertRaisesRegex(RuntimeError, "invalid catalog"), self.session():
            self.fail()

    def test_replacement_of_a_sealed_file_is_detected_even_with_exact_copy(self):
        self.split()
        temp = self.root / "replacement.csv"
        temp.write_bytes(self.path.read_bytes())
        temp.replace(self.path)
        with self.assertRaisesRegex(RuntimeError, "changed segment"), self.session():
            self.fail()

    def test_legacy_is_not_scanned_or_bound_implicitly(self):
        old = self.legacy()
        with (patch.object(self.seg, "_ordered_part", side_effect=AssertionError),
              self.assertRaisesRegex(RuntimeError, "offline legacy preparation"), self.session()):
            self.fail()
        with patch.object(self.seg, "_validation_ids", side_effect=AssertionError):
            part = self.seg.prepare_legacy_image_parts(self.root, self.photos, old)
        self.assertEqual(part.smallest, self.capture(1)["capture_id"])
        with self.assertRaises(RuntimeError):
            self.seg.prepare_legacy_image_parts(self.root, self.photos, old)
        with self.session() as session:
            self.assertEqual(session.writer.fact_path, self.path)
            session.write_capture(**self.capture(1))
        self.assertEqual(self.seg.closed_image_parts(self.root)[0].rows, 1)

    def test_late_disorder_and_quotes_use_strict_scan_and_preserve_true_extrema(self):
        writer = SpotImageCaptureWriter(self.root, self.photos)
        for n in (3, 5, 1, 4):
            writer.write_capture(**self.capture(n))
        receipt = writer.manifest_snapshot("live")
        self.assertIsNone(self.seg._ordered_part(self.path, receipt))
        with patch.object(self.seg, "_inspect", wraps=self.seg._inspect) as strict:
            part = self.seg.prepare_legacy_image_parts(self.root, self.photos, receipt)
            self.assertEqual(strict.call_count, 1)
        self.assertEqual((part.smallest, part.largest),
                         (self.capture(1)["capture_id"], self.capture(5)["capture_id"]))
        with self.session() as session:
            session.write_capture(**self.capture(3))
            session.write_capture(**dict(self.capture(6), source='two,lines\nsecond'))
        self.assertEqual(self.seg.closed_image_parts(self.root)[0].rows, 5)
        receipt = session.writer.manifest_snapshot("live")
        self.assertIsNone(self.seg._ordered_part(self.path, receipt))
        with self.seg._validation_ids() as ids:
            self.assertEqual(self.seg._inspect(self.path, 5, receipt.sha256, ids).rows, 5)

    def test_ordered_shortcut_never_skips_duplicate_across_chunks(self):
        self.legacy()
        header, first = self.path.read_bytes().splitlines(keepends=True)
        original = self.capture(1)["capture_id"].encode()
        count = 262144 // len(first) + 4
        with self.path.open("wb") as handle:
            handle.write(header)
            for n in range(1, count+1):
                handle.write(first.replace(original, self.capture(n)["capture_id"].encode()))
            handle.write(first)
        receipt = SpotImageCaptureWriter(self.root, self.photos).manifest_snapshot("live")
        self.assertEqual(receipt.row_count, count+1)
        self.assertIsNone(self.seg._ordered_part(self.path, receipt))
        with self.assertRaisesRegex(RuntimeError, "duplicate capture ID"):
            self.seg.prepare_legacy_image_parts(self.root, self.photos, receipt)
        self.assertFalse((self.root/self.seg._CATALOG).exists())

    def test_absence_reuse_is_per_id_and_only_within_this_write(self):
        with self.session() as session:
            session.write_capture(**self.capture(1))
            session.write_capture(**self.capture(4))
            writer = session.writer
            with patch.object(writer, "_load_known_facts_by_capture_id",
                              wraps=writer._load_known_facts_by_capture_id) as scans:
                # All timestamps are older than the latest observation, so
                # the original mtime heuristic would trigger a second scan.
                session.write_capture(**self.capture(2))
                self.assertEqual(scans.call_count, 1)
                self.assertIsNone(writer.checked_miss)
                session.write_capture(**self.capture(5))
                self.assertEqual(scans.call_count, 1)
                session.write_capture(**self.capture(2))
                self.assertEqual(scans.call_count, 2)
                self.assertEqual(writer.written_count, 4)
        with self.assertRaisesRegex(RuntimeError, "conflicts"), self.session() as session:
            session.write_capture(**dict(self.capture(2), source="changed"))
        self.assertIsNone(session.writer.checked_miss)

    def test_negative_lookup_cleared_on_output_failure_and_startup_stays_pending(self):
        with self.assertRaisesRegex(OSError, "lost output"), self.session() as session:
            with patch.object(session.writer, "_append_fact", side_effect=OSError("lost output")):
                session.write_capture(**self.capture(1))
        self.assertIsNone(session.writer.checked_miss)
        with self.assertRaisesRegex(RuntimeError, "pending recovery"), self.session():
            self.fail()

    @unittest.skipUnless(os.name == "nt", "Windows file leases")
    def test_read_lease_refuses_mutation_until_worker_exit_and_keeps_replay(self):
        self.split()
        with self.session() as session:
            self.assertEqual(session._unleased, ())
            for op in (lambda: self.path.open("r+b"), lambda: self.path.rename(self.root/"swap.csv"),
                       lambda: self.path.unlink()):
                with self.assertRaises(PermissionError):
                    op()
            session.write_capture(**self.capture(1))
            self.assertEqual(session.writer.written_count, 0)
        with self.path.open("r+b"):
            pass

    @unittest.skipUnless(os.name == "nt", "Windows file leases")
    def test_lease_registration_failure_does_not_leak_the_handle(self):
        self.split()
        with patch.object(self.seg._SealedFiles, "callback", side_effect=MemoryError("registration")):
            with self.assertRaises(MemoryError), self.session():
                self.fail()
        with self.path.open("r+b"):
            pass
        self.assertEqual(len(self.seg.closed_image_parts(self.root)), 2)

    @unittest.skipUnless(os.name == "nt", "Windows file leases")
    def test_competing_editor_refuses_open_and_releases_earlier_leases(self):
        tail = self.split()
        catalog = self.root/self.seg._CATALOG
        previous = catalog.read_bytes()
        with tail.open("r+b"), patch.object(self.seg, "STARTUP_SEGMENT_BYTES", 1):
            with self.assertRaises(OSError), self.session():
                self.fail()
            with self.path.open("r+b"):
                pass
        self.assertEqual(catalog.read_bytes(), previous)
        self.assertEqual(len(self.seg.closed_image_parts(self.root)), 2)

    def test_unleased_part_still_checked_on_every_write(self):
        self.split()
        with patch.object(self.seg, "_READ_LEASE_LIMIT", 0):
            with self.assertRaisesRegex(RuntimeError, "changed segment"), self.session() as session:
                self.assertEqual(len(session._unleased), 1)
                self.path.write_bytes(self.path.read_bytes() + b"\r\n")
                session.write_capture(**self.capture(4))
            self.assertEqual(session.writer.written_count, 0)


class ImageSegmentWorkerTests(unittest.TestCase):
    def setUp(self):
        from backend.FacilityData import spot_image_segments as segments
        self.seg = segments
        stack = self.enterContext(ExitStack())
        # Catalog and historical trace identities share the original physical path.
        self.root = Path(stack.enter_context(tempfile.TemporaryDirectory())).resolve()
        self.photos = self.root / "spot_images"
        self.path = self.root / spot_image_fact.SPOT_IMAGE_FACT_FILENAME
        for k, v in dict(LOG_PATH=self.root, SPOT_IMAGE_CAPTURE_ENABLED=True, SPOT_IMAGE_CAPTURE_MODE="all",
                         SPOT_IMAGE_CAPTURE_PATH="spot_images", SPOT_IMAGE_CAPTURE_MIN_INTERVAL_SEC=0,
                         SPOT_IMAGE_CAPTURE_RETENTION_DAYS=1, SPOT_IMAGE_CAPTURE_LINK_TO_OBSERVATION=False).items():
            stack.enter_context(patch.object(spot_api.config, k, v))
        stack.enter_context(patch.object(spot_api, "_spot_image_production", None))
        stack.enter_context(patch.object(segments, "STARTUP_SEGMENT_BYTES", 1))
        self.addCleanup(spot_api._reset_spot_image_capture_state_for_tests)
        spot_api._reset_spot_image_capture_state_for_tests()
        self.logger = CSVLoggerService(require_runtime_manifest_state=True)
        self.logger.apply_config(log_path=self.root, auto_save=True, csv_v1_enabled=False, csv_v2_enabled=True)
        buffer = io.BytesIO()
        Image.new("RGB", (17, 20), (38, 58, 12)).save(buffer, format="JPEG")
        self.jpeg = buffer.getvalue()
        with segments.image_segment_session(self.root, self.photos):
            pass

    def enqueue(self, n, *, flush=True):
        result = spot_api._maybe_enqueue_spot_image_capture(
            image_bytes=self.jpeg, captured_at=1793100000.0+n, image_url="http://127.0.0.1/mock",
            source="upstream", capture_id=f"spotimg_20261215T071100000000Z_{n:032x}")
        self.assertEqual(result.status, "ACCEPTED")
        if flush:
            self.assertTrue(spot_api.flush_spot_image_capture_queue(4))

    def finish(self):
        self.assertTrue(spot_api.stop_spot_image_capture_for_shutdown(5))
        sid, receipts = spot_api.get_spot_image_manifest_snapshots()
        self.assertTrue(sid)
        for receipt in receipts:
            self.logger.write_spot_image_fact_final_manifest(snapshot=receipt, shutdown_id=sid)
        return sid, receipts

    def test_closed_history_inspects_every_jpeg_and_rejects_missing_middle_pair(self):
        from scripts.validate_spot_image_files import audit_image_files
        from scripts.validate_csv_v2_shadow import validate_spot_image_fact_manifest
        from backend.FacilityData.spot_image_linkage_fact import write_spot_image_linkage_artifacts

        self.enqueue(1)
        self.finish()
        spot_api._reset_spot_image_capture_state_for_tests()
        self.enqueue(2)
        self.finish()
        parts = self.seg.closed_image_parts(self.root)
        self.assertEqual([part.rows for part in parts], [0, 1, 1])
        final = self.root / spot_image_fact.SPOT_IMAGE_FACT_FINAL_MANIFEST_FILENAME
        middle = self.root / parts[1].name
        with middle.open(encoding="utf-8-sig", newline="") as handle:
            image = self.root / next(csv.DictReader(handle))["spot_image_path"]
        output = Path(self.enterContext(tempfile.TemporaryDirectory()))
        result = audit_image_files(self.path, self.photos, output / "verified")
        self.assertEqual(result["status"], "PASS", result["issue_counts"])
        self.assertEqual((result["fact_row_count"], result["checked_file_count"]), (2, 2))
        meta = self.root / "v2.metadata.json"
        errors, summary = validate_spot_image_fact_manifest({}, meta, self.path, final)
        self.assertFalse(errors, errors)
        self.assertEqual(summary["spot_image_fact_actual_row_count"], "2")
        image.rename(output / "missing.jpg")
        partial = audit_image_files(self.path, self.photos, output / "missing-photo")
        self.assertEqual(partial["status"], "FAIL")
        self.assertEqual(partial["issue_counts"]["missing_file"], 1)
        middle.rename(output / "missing.csv")
        with self.assertRaises(ValueError):
            audit_image_files(self.path, self.photos, output / "missing-pair")
        self.assertTrue(validate_spot_image_fact_manifest({}, meta, self.path, final)[0])
        source = output / "v2.csv"
        source.write_text("sample_seq,timestamp_utc,spot_observation_key,spot_image_capture_id_nearest\n")
        with self.assertRaises(ValueError):
            write_spot_image_linkage_artifacts(source_csv_path=source, spot_image_fact_path=self.path,
                fact_output_path=output / "result.csv", report_output_path=output / "report.json")
        self.assertFalse((output / "result.csv").exists())
        with self.assertRaises(RuntimeError):
            self.seg.export_legacy_image_facts(self.root, output / self.path.name)
        self.assertFalse((output / self.path.name).exists())

    def test_closed_history_cannot_pass_with_stale_or_incomplete_evidence(self):
        from backend.FacilityData.spot_image_history import closed_history
        from scripts.validate_spot_image_files import audit_image_files
        from scripts.validate_csv_v2_shadow import validate_spot_image_fact_manifest
        from scripts.persistence_generation_audit import _segmented_image_status
        from scripts.infer_spot_image_linkage_for_csv import infer_spot_image_linkage_from_csv
        self.enqueue(1)
        self.finish()
        history = closed_history(self.path)
        catalog = history.catalog
        final = self.root / spot_image_fact.SPOT_IMAGE_FACT_FINAL_MANIFEST_FILENAME
        pins = {p: {"sha256": hashlib.sha256(p.read_bytes()).hexdigest()}
                for p in (catalog, final, history.paths[-1])}
        self.assertEqual(_segmented_image_status(self.root, history.manifest, pins), "INCOMPLETE")
        output = Path(self.enterContext(tempfile.TemporaryDirectory()))
        meta = output / "copy.metadata.json"
        expected = {"schema_metadata": {"spot_image_linkage_policy": {"authoritative_fact_file": catalog.name}},
                    "spot_image_fact_manifest": history.manifest}
        meta.write_text(json.dumps(expected), encoding="utf-8")
        alone = output / self.path.name
        alone.write_bytes(self.path.read_bytes())
        self.assertTrue(validate_spot_image_fact_manifest(expected, meta, alone)[0])
        with self.assertRaises(ValueError):
            infer_spot_image_linkage_from_csv(input_path=output/"copy.csv", spot_image_fact_path=alone,
                                              fact_output_path=output/"f.csv", report_output_path=output/"r.json")
        for label, change in (
            ("shutdown", {"image_shutdown_id": ""}),
            ("count", {"segments": {**history.manifest["segments"], "count": 1}}),
            ("digest", {"segments": {**history.manifest["segments"], "sha256": "0"*64}}),
            ("destination", {"capture_root": str(self.root / "elsewhere")}),
            ("active", {"fact_path": str(self.path)}),
        ):
            with self.subTest(label=label):
                final.write_text(json.dumps({**history.manifest, **change}), encoding="utf8")
                with self.assertRaises(ValueError):
                    audit_image_files(self.path, self.photos, output / label)
        final.write_text(json.dumps(history.manifest), encoding="utf8")
        extra = self.root / "spot_image_fact.part-00000007.csv"
        extra.write_bytes(self.path.read_bytes())
        with self.assertRaises(ValueError):
            closed_history(self.path)
        extra.rename(output / extra.name)
        # Mutate a relocated copy. Restoring bytes in place still changes the
        # source's NTFS change time and must prevent the next session.
        import shutil
        copied = output / "relocated"
        shutil.copytree(self.root, copied)
        latest = copied / history.paths[-1].name
        data = latest.read_bytes()
        latest.write_bytes(data.replace(b"upstream", b"UPSTREAM", 1))
        self.assertNotEqual(latest.read_bytes(), data)
        with self.assertRaises(ValueError):
            audit_image_files(copied / catalog.name, copied / self.photos.name, output / "altered")
        with self.seg.image_segment_session(self.root, self.photos):
            with self.assertRaises(ValueError):
                closed_history(catalog)
        with self.assertRaises(ValueError):
            closed_history(catalog)  # New catalog, old final manifest.
        final.rename(output / final.name)
        with self.assertRaises(ValueError):
            closed_history(catalog)
        catalog.rename(output / catalog.name)
        with self.assertRaises(ValueError):
            closed_history(self.path)

    def test_queue_live_snapshot_stop_and_all_part_pins(self):
        from scripts.persistence_generation_audit import _compare_sidecar
        self.enqueue(1)
        self.enqueue(2)
        running = self.logger._spot_image_fact_manifest(self.root, wait_for_manifest=False)
        self.assertTrue(running["fact_path"].endswith("part-00000001.csv"))
        self.assertEqual(running["segments"]["total_rows"], 2)
        self.assertIsNone(running["segments"]["sha256"])
        self.assertEqual(spot_api.get_spot_image_capture_health()["segments"], running["segments"])
        self.assertEqual(1, len([s for s in spot_api.get_spot_image_storage_pressure_samples()
                                 if s.sink_id == "image_fact" and s.active]))
        with self.assertRaises(RuntimeError):
            self.logger.write_spot_image_fact_final_manifest(self.root)
        sid, (receipt,) = self.finish()
        self.assertEqual((receipt.part_count, receipt.total_rows), (2, 2))
        self.assertEqual([p.rows for p in self.seg.closed_image_parts(self.root)], [0, 2])
        stem = self.root/"sample.csv"
        sidecar = stem.with_suffix(".metadata.json")
        sidecar.write_text(json.dumps({"spot_image_fact_manifest": running}))
        final = self.root/spot_image_fact.SPOT_IMAGE_FACT_FINAL_MANIFEST_FILENAME
        manifest = json.loads(final.read_text("utf8"))
        def check(**kwargs):
            final.write_text(json.dumps({**manifest, **kwargs}), encoding="utf8")
            pins = {p: {"sha256": hashlib.sha256(p.read_bytes()).hexdigest()} for p in self.root.iterdir()
                    if p.is_file() and p.suffix != ".lock"}
            return _compare_sidecar(stem, {1}, pins, sid)["image"]
        self.assertEqual(check(), "VERIFIED")
        sidecar.write_text(json.dumps({"spot_image_fact_manifest": {**running, "capture_root": str(self.root / "other")}}))
        self.assertEqual(check(), "FAIL")
        sidecar.write_text(json.dumps({"spot_image_fact_manifest": running}))
        self.assertEqual(check(image_shutdown_id="other"), "FAIL")
        self.assertEqual(check(segments={**manifest["segments"], "total_rows": 3}), "FAIL")
        self.path.write_bytes(self.path.read_bytes() + b"\r\n")
        self.assertEqual(check(), "FAIL")
        with self.assertRaises(RuntimeError):
            self.logger.write_spot_image_fact_final_manifest(snapshot=receipt, shutdown_id=sid)

    def test_queued_path_change_and_switch_back_publishes_once_per_root(self):
        other = self.root/"next"
        other.mkdir()
        with self.seg.image_segment_session(other, other/"spot_images"):
            pass
        with patch.object(spot_api, "_start_spot_image_capture_worker"):
            self.enqueue(1, flush=False)
            with patch.object(spot_api.config, "LOG_PATH", other):
                self.enqueue(2, flush=False)
            self.enqueue(3, flush=False)
        spot_api._start_spot_image_capture_worker()
        self.assertTrue(spot_api.flush_spot_image_capture_queue(5))
        _, receipts = self.finish()
        self.assertEqual({r.ledger_path.parent: (r.part_count, r.total_rows) for r in receipts},
                         {self.root: (3, 2), other: (2, 1)})
        self.assertEqual([p.rows for p in self.seg.closed_image_parts(self.root)], [0, 1, 1])
        self.assertEqual([p.rows for p in self.seg.closed_image_parts(other)], [0, 1])

    def test_timeout_cannot_publish_or_release_the_lease(self):
        started, release = threading.Event(), threading.Event()
        append = self.seg._ActiveWriter._append_fact
        def delayed(writer, fact):
            started.set()
            self.assertTrue(release.wait(5))
            return append(writer, fact)
        with patch.object(self.seg._ActiveWriter, "_append_fact", delayed):
            try:
                self.enqueue(1, flush=False)
                self.assertTrue(started.wait(3))
                self.assertFalse(spot_api.stop_spot_image_capture_for_shutdown(.01))
                self.assertFalse(spot_api.get_spot_image_capture_shutdown_status()["writes_drained"])
                with self.assertRaises(OSError):
                    self.seg.closed_image_parts(self.root)
            finally:
                release.set()
            self.assertTrue(spot_api.flush_spot_image_capture_queue(4))
        _, (receipt,) = self.finish()
        self.assertEqual(receipt.total_rows, 1)

    def test_failed_append_holds_event_and_requires_reconciliation_before_replay(self):
        self.enqueue(1)
        owner = spot_api._spot_image_capture_writer
        proof = owner.manifest_snapshot("all")
        with patch.object(self.seg._ActiveWriter, "_append_fact", side_effect=OSError("disk failure")):
            self.enqueue(2, flush=False)
            spot_api._spot_image_capture_thread.join(3)
        self.assertFalse(spot_api.stop_spot_image_capture_for_shutdown())
        state = spot_api.get_spot_image_capture_shutdown_status()
        self.assertEqual((state["written_count"], state["unfinished_tasks"], state["pending_recovery"]), (1, 1, 1))
        self.assertFalse(state["writes_drained"])
        with self.assertRaises(RuntimeError):
            spot_api.get_spot_image_manifest_snapshots()
        self.assertFalse((self.root/spot_image_fact.SPOT_IMAGE_FACT_FINAL_MANIFEST_FILENAME).exists())
        with self.assertRaisesRegex(RuntimeError, "pending recovery"):
            self.seg.closed_image_parts(self.root)
        pending = spot_api._spot_image_capture_recovery
        self.assertEqual(pending.image_bytes, self.jpeg)
        self.assertTrue(pending.capture_id.endswith("02"))
        self.seg.reconcile_image_segments(self.root, self.photos, confirmed=proof)
        spot_api._reset_spot_image_capture_state_for_tests()
        self.enqueue(1)
        self.enqueue(2)
        self.finish()
        self.assertEqual([p.rows for p in self.seg.closed_image_parts(self.root)], [0, 1, 1])

    def test_retention_expiry_and_replay_restore_jpeg_without_duplicate_row(self):
        from backend.FacilityData.spot_image_retention import review_closed_captures
        self.enqueue(1)
        old, = self.photos.rglob("*.jpg")
        os.utime(old, (1, 1))
        unrelated = old.with_name("manual.jpg")
        unrelated.write_bytes(b"preserve")
        os.utime(unrelated, (1, 1))
        self.finish()
        review_closed_captures(self.root, self.photos, {old.stem: 'ordinary'}, reviewer='synthetic-QA')
        spot_api._reset_spot_image_capture_state_for_tests()
        self.enqueue(2)
        self.enqueue(3)
        # Retention deliberately refuses deletion while any capture is queued.
        # Arm only after the last flush and wait for the durable expiry result.
        expired = threading.Event()
        expire = spot_image_fact.expire_reviewed_capture

        def observe_expiry(*args, **kwargs):
            result = expire(*args, **kwargs)
            if result:
                expired.set()
            return result

        with patch.object(spot_image_fact, "expire_reviewed_capture", observe_expiry):
            owner = spot_api._spot_image_capture_writer
            owner.session.writer.last_cleanup_at = 0
            self.assertTrue(expired.wait(3), "reviewed JPEG expiry did not complete while idle")
        self.assertFalse(old.exists())
        self.assertEqual(unrelated.read_bytes(), b"preserve")
        self.enqueue(1)
        self.assertEqual(old.read_bytes(), self.jpeg)
        _, (receipt,) = self.finish()
        self.assertEqual((receipt.total_rows, receipt.row_count), (3, 2))

    def test_missing_catalog_cannot_silently_revert_to_legacy(self):
        (self.root/"spot_image_fact.parts.json").unlink()
        original = self.path.read_bytes()
        self.enqueue(1, flush=False)
        spot_api._spot_image_capture_thread.join(3)
        self.assertFalse(spot_api.stop_spot_image_capture_for_shutdown())
        self.assertEqual(self.path.read_bytes(), original)
        self.assertEqual(spot_api.get_spot_image_capture_shutdown_status()["pending_recovery"], 1)

    def test_startup_only_does_not_invent_an_image_or_allow_a_foreground_owner(self):
        from backend.FacilityData.drivers.spot_api import FactPersistencePending
        before = (self.root/"spot_image_fact.parts.json").read_bytes()
        with self.assertRaises(FactPersistencePending):
            spot_api._get_spot_image_capture_writer()
        self.assertEqual((self.root/"spot_image_fact.parts.json").read_bytes(), before)
        spot_api._request_spot_image_manifest_initialization()
        _, (receipt,) = self.finish()
        self.assertEqual((receipt.part_count, receipt.row_count, receipt.total_rows), (2, 0, 0))
        self.assertFalse(list(self.photos.rglob("*.jpg")))

    def test_catalog_close_error_blocks_publication_and_keeps_the_last_row(self):
        self.enqueue(1)
        active = spot_api._spot_image_capture_writer
        proof = active.manifest_snapshot("all")
        with patch.object(self.seg, "_publish", side_effect=OSError("publish interrupted")):
            self.assertFalse(spot_api.stop_spot_image_capture_for_shutdown(5))
        self.assertTrue(spot_api.get_spot_image_capture_shutdown_status()["owner_release_failed"])
        with self.assertRaises(RuntimeError):
            spot_api.get_spot_image_manifest_snapshots()
        with self.assertRaisesRegex(RuntimeError, "pending recovery"):
            self.seg.closed_image_parts(self.root)
        self.seg.reconcile_image_segments(self.root, self.photos, confirmed=proof)
        self.assertEqual([p.rows for p in self.seg.closed_image_parts(self.root)], [0, 1])


if __name__ == '__main__':
    unittest.main()
