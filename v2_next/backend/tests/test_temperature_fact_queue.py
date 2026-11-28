import asyncio
import csv
import gc
import json
import hashlib
import io
import os
import sys
import tempfile
import threading
import time
import tracemalloc
import unittest
import weakref
from contextlib import ExitStack, asynccontextmanager, contextmanager
from datetime import datetime, timezone
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

import httpx
from backend.FacilityData.drivers import spot_api
from backend.FacilityData import spot_observation_fact as observation_fact_module
from backend.FacilityData.spot_observation_fact import (
    FactPayloadBudgetExceeded, SpotObservationFactWriter, build_spot_observation_fact,
)
from backend.FacilityData.spot_observation_queue import (
    SpotObservationQueue, FactPersistencePending, _RetiredFactGeneration,
)
from backend.FacilityData.freshness import clock_domain_id
from backend.FacilityData.persistence_pressure import StoragePressureController
from backend.FacilityData.repository import CSVLoggerService
from backend.FacilityData.metadata_publication import MetadataFile
from backend.FacilityData.persistence_payload import decoded_string_bytes
from backend.FacilityData.schemas import FactoryData
from backend.FacilityData.drivers.real_plc import RealPLCDriver


class FactPollingTests(unittest.IsolatedAsyncioTestCase):
    async def test_cold_large_history_uses_actual_segment_in_final_manifest(self):
        from scripts.persistence_generation_audit import _compare_sidecar
        from scripts.write_server_smoke_closeout import _validator_args

        with tempfile.TemporaryDirectory() as tmp, ExitStack() as stack:
            root = Path(tmp)
            old_path = root / observation_fact_module.SPOT_OBSERVATION_FACT_FILENAME
            old_writer = SpotObservationFactWriter(old_path)
            self.assertIsNotNone(old_writer.write_fact(observation()))
            old_bytes = old_path.read_bytes()
            stack.enter_context(patch.object(observation_fact_module, "FACT_STARTUP_SEGMENT_BYTES", len(old_bytes)))
            for name in ("_spot_observation_queue", "_spot_observation_queue_path", "_spot_observation_fact_writer"):
                stack.enter_context(patch.object(spot_api, name, None))
            stack.enter_context(patch.object(spot_api, "_spot_observation_storage_generation", 0))
            stack.enter_context(patch.object(spot_api.config, "LOG_PATH", str(root)))
            stack.enter_context(patch.object(spot_api.config, "SPOT_OBSERVATION_FACT_ENABLED", True))
            load_existing = SpotObservationFactWriter._load_manifest_state_from_output

            def initialize(writer):
                self.assertNotEqual(writer.output_path, old_path, "startup must not index the old file")
                return load_existing(writer)

            stack.enter_context(patch.object(SpotObservationFactWriter, "_load_manifest_state_from_output", initialize))
            owner = spot_api._get_spot_observation_queue()
            try:
                event = dict(observation(), spot_service_instance_id="synthetic-after-restart")
                self.assertTrue(owner.enqueue(event))
                await asyncio.to_thread(owner._queue.join)
                self.assertTrue(await asyncio.to_thread(owner.close, 4))
                summary = spot_api.get_spot_observation_fact_manifest_summary(
                    fact_path=old_path, realtime_rows=[{"spot_observation_key": "synthetic-after-restart:1"}],
                    allow_offline_rebuild=False,
                )
                manifest = CSVLoggerService()._spot_observation_fact_manifest(root)
                active = root / manifest["path"]
                self.assertEqual(active.name, "spot_observation_fact.part-00000001.csv")
                self.assertEqual(manifest["sha256"], hashlib.sha256(active.read_bytes()).hexdigest())
                self.assertEqual(summary["link_coverage"]["linked_rows"], 1)
                self.assertEqual(manifest["row_count"], 1)
                self.assertEqual(old_path.read_bytes(), old_bytes)
                csv_path = root / "integrated.csv"
                sidecar = csv_path.with_suffix(".metadata.json")
                metadata = {"spot_observation_fact_manifest": manifest}
                sidecar.write_text(json.dumps(metadata), encoding="utf-8")
                self.assertEqual(_compare_sidecar(csv_path, {1}, {
                    sidecar: {}, active: {"sha256": manifest["sha256"]},
                }, "fixture-shutdown")["temperature"], "VERIFIED")
                args, _, files = _validator_args(python_executable="python", bundle_path=root, mode="copied",
                                                 csv_file=csv_path, metadata_file=sidecar, metadata=metadata)
                self.assertEqual(files["spot_observation_fact"], active)
                self.assertEqual(args[args.index("--spot-observation-fact") + 1], str(active))
            finally:
                self.assertTrue(await asyncio.to_thread(owner.close, 4))

    @asynccontextmanager
    async def admission_fixture(self, *, capacity=256):
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp)/'facts.csv'
            owner = SpotObservationQueue(lambda: SpotObservationFactWriter(path), capacity=capacity)
            try:
                for _ in range(300):
                    if owner.snapshot()['initialization_state'] == 'ready':
                        break
                    await asyncio.sleep(.01)
                self.assertEqual(owner.snapshot()['initialization_state'], 'ready')
                yield owner, path
            finally:
                await asyncio.to_thread(owner.close, 10)
                self.assertFalse(owner._thread.is_alive())
                if owner._budget.admission_thread is not None:
                    self.assertFalse(owner._budget.admission_thread.is_alive())

    async def test_preflight_does_not_reject_from_a_returned_workspace_snapshot(self):
        from backend.FacilityData import spot_observation_queue as queue_module

        async with self.admission_fixture() as (owner, path):
            entered, proceed = threading.Event(), threading.Event()
            actual = queue_module._prepare_json_payload
            actual_write = SpotObservationFactWriter.write_fact
            metadata = 'é' * (2 * 1024**2)
            source = dict(observation(), source_payload_for_budget=metadata)
            limits, written = [], []

            def preflight(value, limit, *args, **kwargs):
                limits.append(limit)
                entered.set()
                if not proceed.wait(5):
                    raise TimeoutError('test did not release preflight')
                return actual(value, limit, *args, **kwargs)

            def write(writer, value, *args, **kwargs):
                written.append(value['source_payload_for_budget'])
                return actual_write(writer, value, *args, **kwargs)

            try:
                with (patch.object(queue_module, '_prepare_json_payload', preflight),
                      patch.object(SpotObservationFactWriter, 'write_fact', write)):
                    with owner._reserve_writer_payload(12 * 1024**2, 'fixture_existing_writer_workspace'):
                        future = owner.submit_detailed(source)
                        self.assertTrue(await asyncio.to_thread(entered.wait, 2))
                        self.assertGreaterEqual(owner.snapshot()['budget_pending_bytes'], 12 * 1024**2)
                    # The old file workspace is really returned before the CPU
                    # sizing step continues; its earlier free-space snapshot is
                    # not a valid basis for refusing this fitting input.
                    self.assertLess(owner.snapshot()['budget_pending_bytes'], 1024)
                    proceed.set()
                    outcome = await asyncio.wait_for(asyncio.shield(asyncio.wrap_future(future)), 5)
                    self.assertTrue(outcome.accepted, (outcome, limits))
                    self.assertTrue(await asyncio.to_thread(owner.close, 10), owner.snapshot())
                self.assertEqual(written, [metadata])
                with path.open(encoding='utf-8-sig', newline='') as handle:
                    rows = list(csv.DictReader(handle))
                self.assertEqual(len(rows), 1)
                self.assertEqual(rows[0]['spot_temperature_raw'], '500')
                self.assertEqual(rows[0]['spot_observation_key'], outcome.observation_key)
                state = owner.snapshot()
                self.assertEqual((state['accepted_count'], state['completed_count'], state['rejected_count']), (1, 1, 0))
                self.assertEqual((state['budget_pending_count'], state['budget_pending_bytes'],
                                  state['budget_preparation_characters']), (0, 0, 0))
            finally:
                proceed.set()

    async def test_pending_preflight_does_not_hold_runtime_state_lock(self):
        from backend.FacilityData import spot_observation_queue as queue_module

        async with self.admission_fixture() as (owner, _path):
            entered, release, observed = threading.Event(), threading.Event(), threading.Event()
            actual = queue_module._prepare_json_payload
            snapshots = []

            def prepare(*args, **kwargs):
                entered.set()
                if not release.wait(5):
                    raise TimeoutError('test did not release admission preflight')
                return actual(*args, **kwargs)

            def read_state():
                snapshots.append(owner.snapshot())
                observed.set()

            reader = threading.Thread(target=read_state)
            try:
                with patch.object(queue_module, '_prepare_json_payload', prepare):
                    future = owner.submit_detailed(observation())
                    self.assertTrue(await asyncio.to_thread(entered.wait, 2))
                    reader.start()
                    self.assertTrue(await asyncio.to_thread(observed.wait, 2), 'preflight held the runtime state lock')
                    self.assertFalse(future.done())
                    state = snapshots[0]
                    self.assertEqual(state['pending_admission_count'], 1)
                    self.assertEqual(state['pending_write_count'], 1)
                    self.assertEqual(state['budget_pending_count'], 1)
                    self.assertFalse(state['writes_drained'])
                    release.set()
                    self.assertTrue((await asyncio.wrap_future(future)).accepted)
            finally:
                release.set()
                if reader.ident is not None:
                    await asyncio.to_thread(reader.join, 2)

    async def test_pending_source_is_detached_before_caller_mutation(self):
        from backend.FacilityData import spot_observation_queue as queue_module

        async with self.admission_fixture() as (owner, path):
            entered, release = threading.Event(), threading.Event()
            actual = queue_module._prepare_json_payload
            snapshot = dict(observation(), detail={'nested': ['original', {'key': 'first'}]})
            expected = json.loads(json.dumps(snapshot))
            stored = []
            write = owner._writer.write_fact

            def prepare(*args, **kwargs):
                entered.set()
                if not release.wait(5):
                    raise TimeoutError('test did not release admission preflight')
                return actual(*args, **kwargs)

            def capture(value, *args, **kwargs):
                stored.append(value)
                return write(value, *args, **kwargs)

            try:
                with patch.object(queue_module, '_prepare_json_payload', prepare), \
                        patch.object(owner._writer, 'write_fact', capture):
                    future = owner.submit_detailed(snapshot)
                    self.assertTrue(await asyncio.to_thread(entered.wait, 2))
                    snapshot['detail']['nested'][0] = 'changed'
                    snapshot['detail']['nested'][1]['key'] = 'second'
                    snapshot['detail']['nested'].append('later')
                    release.set()
                    self.assertTrue((await asyncio.wrap_future(future)).accepted)
                    self.assertTrue(await asyncio.to_thread(owner.close, 3))
                self.assertEqual(stored, [expected])
                with path.open(encoding='utf-8-sig', newline='') as handle:
                    self.assertEqual([row['spot_observation_key'] for row in csv.DictReader(handle)], ['synthetic-A:1'])
            finally:
                release.set()

    async def test_close_timeout_keeps_pending_admission_owned_and_finishes_original_id(self):
        from backend.FacilityData import spot_observation_queue as queue_module

        async with self.admission_fixture() as (owner, path):
            entered, release = threading.Event(), threading.Event()
            actual = queue_module._prepare_json_payload

            def prepare(*args, **kwargs):
                entered.set()
                if not release.wait(5):
                    raise TimeoutError('test did not release admission preflight')
                return actual(*args, **kwargs)

            try:
                with patch.object(queue_module, '_prepare_json_payload', prepare):
                    future = owner.submit_detailed(observation())
                    self.assertTrue(await asyncio.to_thread(entered.wait, 2))
                    self.assertFalse(await asyncio.to_thread(owner.close, .01))
                    state = owner.snapshot()
                    self.assertFalse(state['writes_drained'])
                    self.assertEqual(state['pending_admission_count'], 1)
                    self.assertEqual(state['budget_pending_count'], 1)
                    self.assertGreater(state['budget_preparation_characters'], 0)
                    self.assertTrue(state['admission_worker_alive'])
                    self.assertFalse(future.cancel(), 'cancellation must not orphan native admission')
                    release.set()
                    self.assertTrue((await asyncio.wrap_future(future)).accepted)
                    self.assertTrue(await asyncio.to_thread(owner.close, 3))
                state = owner.snapshot()
                self.assertEqual((state['accepted_count'], state['completed_count'], state['rejected_count']), (1, 1, 0))
                self.assertEqual(state['budget_pending_count'], 0)
                self.assertEqual(state['budget_pending_bytes'], 0)
                self.assertEqual(state['budget_preparation_characters'], 0)
                with path.open(encoding='utf-8-sig', newline='') as handle:
                    self.assertEqual([row['spot_observation_key'] for row in csv.DictReader(handle)], ['synthetic-A:1'])
            finally:
                release.set()

    async def test_cancelled_admission_waiter_keeps_native_source_until_terminal_result(self):
        from backend.FacilityData import spot_observation_queue as queue_module

        async with self.admission_fixture() as (owner, path):
            entered, release = threading.Event(), threading.Event()
            actual = queue_module._prepare_json_payload

            def prepare(*args, **kwargs):
                entered.set()
                if not release.wait(5):
                    raise TimeoutError('test did not release admission preflight')
                return actual(*args, **kwargs)

            waiter = None
            try:
                with patch.object(queue_module, '_prepare_json_payload', prepare):
                    with patch.object(spot_api.config, 'SPOT_OBSERVATION_FACT_ENABLED', True), \
                            patch.object(spot_api, '_get_spot_observation_queue', return_value=owner):
                        waiter = asyncio.create_task(spot_api._write_spot_observation_fact_async(observation()))
                        await asyncio.sleep(0)
                    self.assertTrue(await asyncio.to_thread(entered.wait, 2))
                    waiter.cancel()
                    with self.assertRaises(asyncio.CancelledError):
                        await waiter
                    self.assertEqual(owner.snapshot()['pending_admission_count'], 1)
                    self.assertFalse(owner.snapshot()['writes_drained'])
                    release.set()
                    self.assertTrue(await asyncio.to_thread(owner.close, 3))
                with path.open(encoding='utf-8-sig', newline='') as handle:
                    self.assertEqual([row['spot_observation_key'] for row in csv.DictReader(handle)], ['synthetic-A:1'])
            finally:
                release.set()
                if waiter is not None:
                    await asyncio.gather(waiter, return_exceptions=True)

    async def test_pending_admissions_share_original_capacity_and_publish_fifo(self):
        from backend.FacilityData import spot_observation_queue as queue_module

        async with self.admission_fixture(capacity=2) as (owner, path):
            entered, release = threading.Event(), threading.Event()
            actual = queue_module._prepare_json_payload
            completions = []

            def prepare(*args, **kwargs):
                entered.set()
                if not release.wait(5):
                    raise TimeoutError('test did not release admission preflight')
                return actual(*args, **kwargs)

            try:
                with patch.object(queue_module, '_prepare_json_payload', prepare):
                    first = owner.submit_detailed(observation(1))
                    self.assertTrue(await asyncio.to_thread(entered.wait, 2))
                    second = owner.submit_detailed(observation(2))
                    for future in (first, second):
                        future.add_done_callback(lambda result: completions.append(result.result().observation_key))
                    rejected = owner.submit_detailed(observation(3))
                    outcome = rejected.result()
                    self.assertEqual((outcome.status, outcome.reason, outcome.observation_key),
                                     ('REJECTED_LIMIT', 'pending_item_limit', 'synthetic-A:3'))
                    state = owner.snapshot()
                    self.assertEqual(state['queue_capacity'], 2)
                    self.assertEqual(state['budget_pending_count'], 2)
                    self.assertEqual(state['pending_admission_count'], 2)
                    release.set()
                    self.assertTrue((await asyncio.wrap_future(first)).accepted)
                    self.assertTrue((await asyncio.wrap_future(second)).accepted)
                    self.assertFalse(await asyncio.to_thread(owner.close, 3))
                self.assertEqual(completions, ['synthetic-A:1', 'synthetic-A:2'])
                with path.open(encoding='utf-8-sig', newline='') as handle:
                    self.assertEqual([row['spot_observation_key'] for row in csv.DictReader(handle)], completions)
                self.assertEqual(owner.snapshot()['budget_pending_count'], 0)
                self.assertEqual(owner.snapshot()['budget_preparation_characters'], 0)
            finally:
                release.set()

    async def test_unencoded_sources_have_a_shared_character_lease(self):
        from backend.FacilityData import spot_observation_queue as queue_module

        async with self.admission_fixture() as (owner, _path):
            entered, release = threading.Event(), threading.Event()
            actual = queue_module._prepare_json_payload
            shared = 'é' * (2 * 1024**2)

            def prepare(*args, **kwargs):
                entered.set()
                if not release.wait(10):
                    raise TimeoutError('test did not release admission preflight')
                return actual(*args, **kwargs)

            futures = []
            try:
                with patch.object(queue_module, '_prepare_json_payload', prepare):
                    for sequence in range(1, 257):
                        future = owner.submit_detailed(dict(observation(sequence), spot_model_info=shared))
                        if future.done():
                            rejected = future.result()
                            break
                        futures.append(future)
                    else:
                        self.fail('unencoded source backlog exceeded its shared lease')
                    self.assertTrue(await asyncio.to_thread(entered.wait, 2))
                    self.assertEqual((rejected.status, rejected.reason), ('REJECTED_LIMIT', 'preparation_source_limit'))
                    state = owner.snapshot()
                    self.assertGreater(len(futures), 1)
                    self.assertEqual(state['pending_admission_count'], len(futures))
                    self.assertLessEqual(state['budget_preparation_characters'], state['preparation_character_limit'])
                    release.set()
                    outcomes = await asyncio.gather(*(asyncio.wrap_future(future) for future in futures))
                    self.assertTrue(outcomes[0].accepted, 'a fitting singleton must not be excluded by source registration')
                    self.assertEqual([result.observation_key for result in outcomes],
                                     [f'synthetic-A:{sequence}' for sequence in range(1, len(futures)+1)])
                    self.assertFalse(await asyncio.to_thread(owner.close, 5))
                self.assertEqual(owner.snapshot()['budget_pending_count'], 0)
                self.assertEqual(owner.snapshot()['budget_pending_bytes'], 0)
                self.assertEqual(owner.snapshot()['budget_preparation_characters'], 0)
            finally:
                release.set()

    async def test_failed_encoding_refunds_source_and_workspace_without_erasing_failure(self):
        from backend.FacilityData import spot_observation_queue as queue_module

        async with self.admission_fixture() as (owner, path):
            with patch.object(queue_module, '_encode_json_payload', side_effect=RuntimeError('isolated encoder failure')):
                outcome = await asyncio.wrap_future(owner.submit_detailed(observation(1)))
            self.assertEqual(outcome.status, 'INVALID')
            state = owner.snapshot()
            self.assertGreater(state['write_failure_count'], 0)
            self.assertEqual(state['last_failed_observation_key'], 'synthetic-A:1')
            self.assertEqual(state['budget_pending_count'], 0)
            self.assertEqual(state['budget_preparation_characters'], 0)
            self.assertEqual(state['pending_source_payload_bytes'], 0)
            self.assertEqual(state['pending_payload_bytes'], state['processing_payload_bytes'])
            self.assertTrue((await asyncio.wrap_future(owner.submit_detailed(observation(2)))).accepted)
            self.assertFalse(await asyncio.to_thread(owner.close, 3))
            with path.open(encoding='utf-8-sig', newline='') as handle:
                self.assertEqual([row['spot_observation_key'] for row in csv.DictReader(handle)], ['synthetic-A:2'])

    async def test_preparing_generation_keeps_its_destination_and_shared_worker_during_old_close(self):
        from backend.FacilityData import spot_observation_queue as queue_module

        entered, release = threading.Event(), threading.Event()
        actual = queue_module._prepare_json_payload

        def prepare(*args, **kwargs):
            entered.set()
            if not release.wait(5):
                raise TimeoutError('test did not release admission preflight')
            return actual(*args, **kwargs)

        with tempfile.TemporaryDirectory() as tmp, ExitStack() as stack:
            root = Path(tmp)
            stack.enter_context(patch.object(spot_api.config, 'LOG_PATH', root/'A'))
            stack.enter_context(patch.object(spot_api.config, 'SPOT_OBSERVATION_FACT_ENABLED', True))
            for name in ('_spot_observation_queue', '_spot_observation_queue_path', '_spot_observation_fact_writer'):
                stack.enter_context(patch.object(spot_api, name, None))
            old = spot_api._get_spot_observation_queue()
            try:
                for _ in range(300):
                    if old.snapshot()['initialization_state'] == 'ready':
                        break
                    await asyncio.sleep(.01)
                with patch.object(queue_module, '_prepare_json_payload', prepare):
                    first = spot_api._submit_spot_observation_fact(observation(1))
                    self.assertTrue(await asyncio.to_thread(entered.wait, 2))
                    stack.enter_context(patch.object(spot_api.config, 'LOG_PATH', root/'B'))
                    second = spot_api._submit_spot_observation_fact(observation(2))
                    current = spot_api._spot_observation_queue
                    self.assertIsNot(current, old)
                    self.assertIs(current._budget, old._budget)
                    service = old._budget.admission_thread
                    self.assertIs(current._budget.admission_thread, service)
                    self.assertFalse(await asyncio.to_thread(old.close, .01))
                    self.assertFalse(current._budget.admission_stop.is_set(), 'old close stopped a newer generation')
                    self.assertTrue(service.is_alive())
                    self.assertEqual(current.snapshot()['budget_pending_count'], 2)
                    release.set()
                    results = await asyncio.gather(asyncio.wrap_future(first), asyncio.wrap_future(second))
                    self.assertTrue(all(result.accepted for result in results))
                    self.assertTrue(await asyncio.to_thread(current.close, 3))
                for directory, expected in [('A', ['synthetic-A:1']), ('B', ['synthetic-A:2'])]:
                    with (root/directory/'spot_observation_fact.csv').open(encoding='utf-8-sig', newline='') as handle:
                        self.assertEqual([row['spot_observation_key'] for row in csv.DictReader(handle)], expected)
                self.assertFalse(service.is_alive())
            finally:
                release.set()
                current = spot_api._spot_observation_queue
                if current is not None:
                    await asyncio.to_thread(current.close, 10)
                await asyncio.to_thread(old.close, 10)

    async def test_admission_service_failure_is_latched_and_cannot_restart_silently(self):
        async with self.admission_fixture() as (owner, path):
            self.assertTrue((await asyncio.wrap_future(owner.submit_detailed(observation(1)))).accepted)
            await asyncio.to_thread(owner._queue.join)
            with patch.object(owner._budget.admissions, 'get', side_effect=RuntimeError('isolated admission service failure')):
                for _ in range(300):
                    if owner.snapshot()['admission_worker_failed']:
                        break
                    await asyncio.sleep(.01)
                state = owner.snapshot()
                self.assertTrue(state['admission_worker_failed'])
                self.assertFalse(state['writes_drained'])
                service = owner._budget.admission_thread
                outcome = owner.submit_detailed(observation(2)).result()
                self.assertEqual((outcome.status, outcome.reason), ('REJECTED_UNAVAILABLE', 'admission_worker_unavailable'))
                self.assertIs(owner._budget.admission_thread, service)
                self.assertFalse(await asyncio.to_thread(owner.close, 3))
            state = owner.snapshot()
            self.assertGreater(state['write_failure_count'], 0)
            self.assertEqual(state['pending_admission_count'], 0)
            self.assertEqual(state['budget_pending_count'], 0)
            self.assertEqual(state['budget_pending_bytes'], 0)
            with path.open(encoding='utf-8-sig', newline='') as handle:
                self.assertEqual([row['spot_observation_key'] for row in csv.DictReader(handle)], ['synthetic-A:1'])

    async def test_failed_admission_does_not_refund_live_exception_workspace(self):
        from backend.FacilityData import spot_observation_queue as queue_module

        class OwnedScratch:
            def __init__(self):
                self.payload = bytearray(65536)

        async with self.admission_fixture() as (owner, _path):
            entered, release = threading.Event(), threading.Event()
            references = []
            cached_error = RuntimeError('isolated nested encoder failure')
            actual_failure = owner._record_failure

            def encode(value):
                scratch = OwnedScratch()
                references.append(weakref.ref(scratch))
                try:
                    raise ValueError('isolated inner encoder cause')
                except ValueError as cause:
                    raise cached_error from cause

            def record_failure(*args, **kwargs):
                entered.set()
                if not release.wait(5):
                    raise TimeoutError('test did not release admission failure reporting')
                return actual_failure(*args, **kwargs)

            try:
                with patch.object(queue_module, '_encode_json_payload', encode), \
                        patch.object(owner, '_record_failure', record_failure):
                    future = owner.submit_detailed(dict(observation(1), spot_model_info='x' * (128 * 1024)))
                    self.assertTrue(await asyncio.to_thread(entered.wait, 2))
                    state = owner.snapshot()
                    live = references[0]() is not None
                    still_owned = (state['pending_admission_count'] == 1
                                   and state['budget_preparation_characters'] > 0
                                   and state['pending_payload_bytes'] - state['processing_payload_bytes'] >= 65536)
                    self.assertTrue(not live or still_owned, 'exception traceback retained an unbudgeted workspace')
                    release.set()
                    self.assertEqual((await asyncio.wrap_future(future)).status, 'INVALID')
                    self.assertFalse(await asyncio.to_thread(owner.close, 3))
                self.assertEqual(owner.snapshot()['budget_pending_bytes'], 0)
                self.assertEqual(owner.snapshot()['budget_preparation_characters'], 0)
            finally:
                release.set()

    async def test_published_admission_drops_event_alias_before_writer_can_refund(self):
        from backend.FacilityData import spot_observation_queue as queue_module

        async with self.admission_fixture() as (owner, _path):
            entered, release, written = threading.Event(), threading.Event(), threading.Event()
            actual_result, actual_event = queue_module.FactAdmissionResult, queue_module._FactEvent
            actual_done = owner._queue.task_done
            references = []

            def event(*args, **kwargs):
                result = actual_event(*args, **kwargs)
                references.append(weakref.ref(result))
                return result

            def result(*args, **kwargs):
                if args[0] == 'ACCEPTED' and threading.current_thread().name == 'SPOT-FactAdmission':
                    entered.set()
                    if not release.wait(5):
                        raise TimeoutError('test did not release the admission result')
                return actual_result(*args, **kwargs)

            def done():
                actual_done()
                written.set()

            try:
                with patch.object(queue_module, '_FactEvent', event), \
                        patch.object(queue_module, 'FactAdmissionResult', result), \
                        patch.object(owner._queue, 'task_done', done):
                    future = owner.submit_detailed(dict(observation(1), instrument_info='x' * (128 * 1024)))
                    self.assertTrue(await asyncio.to_thread(entered.wait, 2))
                    self.assertTrue(await asyncio.to_thread(written.wait, 2))
                    state = owner.snapshot()
                    live = references[0]()
                    held = state['pending_payload_bytes'] - state['processing_payload_bytes']
                    self.assertTrue(live is None or held >= len(live.payload),
                                    'admission retained an event after its writer refunded the payload')
                    del live
                    release.set()
                    self.assertTrue((await asyncio.wrap_future(future)).accepted)
                    self.assertTrue(await asyncio.to_thread(owner.close, 3))
            finally:
                release.set()

    async def test_completed_file_write_drops_returned_row_before_budget_refund(self):
        class ReturnedFact(dict):
            pass

        async with self.admission_fixture() as (owner, _path):
            entered, release = threading.Event(), threading.Event()
            actual_write, actual_done = owner._writer.write_fact, owner._queue.task_done
            references = []

            def write(*args, **kwargs):
                result = ReturnedFact(actual_write(*args, **kwargs))
                references.append(weakref.ref(result))
                return result

            def done():
                actual_done()
                entered.set()
                if not release.wait(5):
                    raise TimeoutError('test did not release the completed file writer')

            try:
                with patch.object(owner._writer, 'write_fact', write), patch.object(owner._queue, 'task_done', done):
                    outcome = await asyncio.wrap_future(owner.submit_detailed(
                        dict(observation(1), instrument_info='x' * (128 * 1024))))
                    self.assertTrue(outcome.accepted)
                    self.assertTrue(await asyncio.to_thread(entered.wait, 2))
                    state = owner.snapshot()
                    self.assertEqual(state['budget_pending_bytes'], 0)
                    self.assertEqual(state['completed_count'], 1)
                    self.assertTrue(references[0]() is None, 'completed writer retained its returned row after refund')
                    release.set()
                    self.assertTrue(await asyncio.to_thread(owner.close, 3))
            finally:
                release.set()

    async def test_large_fact_preflight_keeps_work_off_temperature_loop(self):
        from backend.FacilityData import spot_observation_queue as queue_module

        loop_thread = threading.get_ident()
        calls = []
        actual_prepare = queue_module._prepare_json_payload

        def observed_prepare(*args, **kwargs):
            calls.append(threading.get_ident())
            return actual_prepare(*args, **kwargs)

        with tempfile.TemporaryDirectory() as tmp, ExitStack() as stack:
            stack.enter_context(patch.object(spot_api.config, 'LOG_PATH', Path(tmp)))
            stack.enter_context(patch.object(spot_api.config, 'SPOT_OBSERVATION_FACT_ENABLED', True))
            for name in ('_spot_observation_queue', '_spot_observation_queue_path', '_spot_observation_fact_writer'):
                stack.enter_context(patch.object(spot_api, name, None))
            snapshot = dict(observation(1), spot_model_info='é' * (2 * 1024**2))
            owner = None
            try:
                with patch.object(queue_module, '_prepare_json_payload', observed_prepare):
                    await spot_api._write_spot_observation_fact_async(snapshot)
                    owner = spot_api._spot_observation_queue
                    self.assertIsNotNone(owner)
                    self.assertTrue(await spot_api.wait_for_spot_observation_fact_writes_drain(10))
                state = owner.snapshot()
                self.assertEqual((state['accepted_count'], state['completed_count'], state['rejected_count']), (1, 1, 0))
                self.assertEqual(state['budget_pending_bytes'], 0)
                self.assertTrue(calls, 'real queue preflight must actually execute')
                self.assertTrue(all(thread != loop_thread for thread in calls),
                                'temperature fact preflight executed on the acquisition loop')
            finally:
                if owner is not None:
                    self.assertTrue(await asyncio.to_thread(owner.close, 10))

    async def test_large_metadata_repeated_recovery_keeps_strict_owner_collection(self):
        from backend.FacilityData import repository as repository_module

        self.assertTrue(spot_api.stop_spot_image_capture_writer(timeout_sec=3))
        spot_api._reset_spot_image_capture_state_for_tests()
        with tempfile.TemporaryDirectory() as tmp, ExitStack() as stack:
            for name in ('_spot_observation_queue', '_spot_observation_queue_path', '_spot_observation_fact_writer'):
                stack.enter_context(patch.object(spot_api, name, None))
            for name, value in (('LOG_PATH', tmp), ('SPOT_OBSERVATION_FACT_ENABLED', True),
                                ('CSV_V2_OPERATIONAL_FIELDS_ENABLED', True),
                                ('CSV_V2_TEMPERATURE_HARDENING_ENABLED', True),
                                ('SPOT_IMAGE_CAPTURE_ENABLED', False), ('SPOT_MODEL_INFO', '  ' + '장비🙂' * 8192 + '  ')):
                stack.enter_context(patch.object(spot_api.config, name, value))
            settings = Path(tmp) / 'source.ini'
            settings.write_text('[SPOT]\nmodel=AL\n', encoding='utf-8')
            stack.enter_context(patch.object(spot_api.config, 'CONFIG_PATH', settings))
            owner = service = None
            blocked = threading.Event()
            blocked.set()
            fact_entered, fact_release = threading.Event(), threading.Event()
            observed, renders, opens, receipts = [], [], [], []
            actual_open, actual_dumps = Path.open, json.dumps

            async def wait_for(predicate, message):
                deadline = time.monotonic() + 10
                while not predicate():
                    self.assertLess(time.monotonic(), deadline, message)
                    await asyncio.sleep(.01)

            def open_file(path, mode='r', *args, **kwargs):
                if (path.parent == Path(tmp) and path.name.startswith('Factory_Integrated_Log')
                        and path.name.endswith('.metadata.json') and mode == 'x' and blocked.is_set()):
                    opens.append(threading.get_ident())
                    raise PermissionError('isolated metadata before-open denial')
                return actual_open(path, mode, *args, **kwargs)

            def render(value, *args, **kwargs):
                if isinstance(value, dict) and 'schema_metadata' in value:
                    if sys._getframe(1).f_code.co_name == '_write_v2_sidecar':
                        self.assertIs(value['schema_metadata']['schema_version'], value['schema_metadata']['active_schema_version'])
                    _, _, chars, width = repository_module.prepare_json_payload(value, 64 * 1024**2, indent=2, allow_nan=True)
                    held = service.get_runtime_state()['pending_payload_bytes']
                    output = chars * (width + 8) + 2 * io.DEFAULT_BUFFER_SIZE
                    self.assertGreaterEqual(held, output)
                    renders.append((chars, width, output, held))
                return actual_dumps(value, *args, **kwargs)

            try:
                first_snapshot = dict(observation(1), spot_last_poll_completed_at=datetime.now(timezone.utc).isoformat())
                await spot_api._write_spot_observation_fact_async(first_snapshot)
                owner = spot_api._spot_observation_queue
                await asyncio.to_thread(owner._queue.join)
                append_fact = owner._writer._append_fact

                def append_with_barrier(fact):
                    if fact['spot_poll_seq'] == '2':
                        fact_entered.set()
                        if not fact_release.wait(10):
                            raise TimeoutError('test did not release admitted fact append')
                    return append_fact(fact)

                stack.enter_context(patch.object(owner._writer, '_append_fact', append_with_barrier))
                service = CSVLoggerService(require_runtime_manifest_state=True)
                service.fallback_log_dir = Path(tmp)
                service.apply_config(log_path=Path(tmp), auto_save=True, csv_v1_enabled=False,
                                     csv_v2_enabled=True, csv_v2_sidecar_enabled=True)
                reserve = service._reserve_csv_output

                @contextmanager
                def observed_reserve(size, **kwargs):
                    with reserve(size, **kwargs):
                        state, fact_state = service.get_runtime_state(), owner.snapshot()
                        self.assertLessEqual(state['pending_payload_bytes'], state['pending_payload_byte_limit'])
                        self.assertLessEqual(fact_state['budget_pending_bytes'], fact_state['pending_payload_byte_limit'])
                        observed.append((size, state['pending_payload_bytes'], fact_state['budget_pending_bytes']))
                        yield

                stack.enter_context(patch.object(service, '_reserve_csv_output', observed_reserve))
                stack.enter_context(patch.object(Path, 'open', open_file))
                stack.enter_context(patch.object(json, 'dumps', render))
                service.start()
                for seq in (1, 2, 3):
                    snapshot = first_snapshot if seq == 1 else dict(
                        observation(seq), spot_last_poll_completed_at=datetime.now(timezone.utc).isoformat())
                    if seq > 1:
                        await spot_api._write_spot_observation_fact_async(snapshot)
                        if seq == 2:
                            self.assertTrue(await asyncio.to_thread(fact_entered.wait, 3))
                            self.assertGreater(owner.snapshot()['budget_pending_bytes'], 0)
                        else:
                            await asyncio.to_thread(owner._queue.join)
                    receipts.append(service.enqueue_detailed(FactoryData(
                        Time=snapshot['spot_last_poll_completed_at'], Status='Running', Press=30.0 + seq, Spot=500.0,
                        Product_No_operator='60365', Mold_No_operator='4', spot_observation_key=f'synthetic-A:{seq}',
                        spot_service_instance_id='synthetic-A', spot_poll_seq=seq, spot_observation_seq=seq,
                        spot_last_poll_completed_at=snapshot['spot_last_poll_completed_at'],
                        spot_last_valid_value_at=snapshot['spot_last_poll_completed_at'],
                        spot_source_freshness='fresh', temperature_value_origin='current_observation',
                        spot_poll_status='success', spot_raw_validity='valid_temperature', spot_temperature_observed_c=500.0)))
                    self.assertEqual(receipts[-1]['status'], 'ACCEPTED')
                    await wait_for(lambda: service.get_runtime_state()['pending_event_count'] == 0,
                                   'CSV collection did not complete while metadata was unavailable')
                    if seq == 2:
                        self.assertTrue(any(csv_credit > 0 and spot_credit > 0 for _, csv_credit, spot_credit in observed),
                                        'actual CSV and SPOT reservations never overlapped')
                        fact_release.set()
                        await asyncio.to_thread(owner._queue.join)
                    await wait_for(lambda: bool(service._csv_sidecar_recovery), 'metadata owner was not retained')
                    if seq == 1:
                        key, recovery = next(iter(service._csv_sidecar_recovery.items()))
                        pending = service._csv_sidecar_pending[key]
                        content, original_time = recovery.content, pending['oldest_pending_monotonic']
                        identities = pending['destination_key'], pending['required_file_key']
                        self.assertGreater(recovery.expected_bytes, 64 * 1024)
                    else:
                        with service._runtime_lock:
                            recovery.next_retry_at = 0
                        await wait_for(lambda: service._csv_sidecar_pending[key]['failure_count'] >= seq,
                                       'CSV owner did not retry its retained metadata')
                    with service._runtime_lock:
                        self.assertIs(service._csv_sidecar_recovery[key], recovery)
                        self.assertIs(recovery.content, content)
                        self.assertEqual(service._csv_sidecar_pending[key]['oldest_pending_monotonic'], original_time)
                        self.assertEqual((pending['destination_key'], pending['required_file_key']), identities)
                        self.assertFalse(pending['manual_recovery_required'])
                        self.assertGreaterEqual(service._pending_processing_payload_bytes, pending['recovery_payload_bytes'])
                self.assertEqual(len(renders), 1, 'retry must reuse the fixed initial JSON, not render another copy')
                self.assertGreaterEqual(len(opens), 3)
                blocked.clear()
                with service._runtime_lock:
                    recovery.next_retry_at = 0
                await wait_for(lambda: not service.get_runtime_state()['csv_sidecar_pending'], 'metadata did not recover')
                self.assertEqual(key[1].read_text(encoding='utf-8'), content)
                self.assertGreaterEqual(service.get_runtime_state()['csv_sidecar_write_failure_count'], 3)
                self.assertTrue(await asyncio.to_thread(owner.close, 5))
                self.assertFalse(await asyncio.to_thread(service.stop, timeout_sec=10), 'recovery erased historical failure')
                with recovery.csv_path.open(encoding='utf-8-sig', newline='') as handle:
                    rows = list(csv.DictReader(handle))
                with owner.destination_path.open(encoding='utf-8-sig', newline='') as handle:
                    facts = list(csv.DictReader(handle))
                self.assertEqual([int(r['sample_seq']) for r in rows], [1, 2, 3])
                self.assertEqual([r['logger_service_instance_id'] for r in rows], [r['producer_instance_id'] for r in receipts])
                self.assertEqual([float(r['Temperature']) for r in rows], [500.0, 500.0, 500.0])
                self.assertEqual([r['spot_observation_key'] for r in rows], ['synthetic-A:1', 'synthetic-A:2', 'synthetic-A:3'])
                self.assertEqual([int(r['spot_poll_seq']) for r in facts], [1, 2, 3])
                self.assertEqual(service.get_runtime_state()['pending_payload_bytes'], 0)
                self.assertEqual(owner.snapshot()['budget_pending_bytes'], 0)
                self.assertTrue(observed)
                print('STRICT_METADATA_RECOVERY=' + actual_dumps({'renders': renders, 'reservations': len(observed),
                      'peak_csv_credit': max(v[1] for v in observed), 'peak_spot_credit_at_csv_boundaries': max(v[2] for v in observed),
                      'retries': len(opens), 'csv_ids': [1, 2, 3], 'fact_ids': [1, 2, 3]}))
            finally:
                blocked.clear()
                fact_release.set()
                if owner is not None:
                    await asyncio.to_thread(owner.close, 5)
                if service is not None and service.running:
                    await asyncio.to_thread(service.stop, timeout_sec=10)
                self.assertTrue(spot_api.stop_spot_image_capture_writer(timeout_sec=5))
                spot_api._reset_spot_image_capture_state_for_tests()

    async def test_realtime_refresh_reserves_admitted_csv_cells_with_registered_metadata(self):
        with tempfile.TemporaryDirectory() as tmp,ExitStack() as stack:
            for name in ('_spot_observation_queue','_spot_observation_queue_path','_spot_observation_fact_writer'):
                stack.enter_context(patch.object(spot_api,name,None))
            stack.enter_context(patch.object(spot_api.config,'LOG_PATH',tmp))
            stack.enter_context(patch.object(spot_api.config,'SPOT_OBSERVATION_FACT_ENABLED',True))
            owner=service=None
            try:
                await spot_api._write_spot_observation_fact_async(observation(1))
                owner=spot_api._spot_observation_queue
                await asyncio.to_thread(owner._queue.join)
                self.assertTrue(await asyncio.to_thread(owner.close,3))
                service=CSVLoggerService(require_runtime_manifest_state=True)
                service.fallback_log_dir=Path(tmp)
                service.apply_config(log_path=Path(tmp),auto_save=True,csv_v1_enabled=False,
                                     csv_v2_enabled=True,csv_v2_sidecar_enabled=True)
                service.start()
                data=FactoryData(Time='2026-11-03T12:00:00.000',Status='Running',Press=30.0,Spot=500.0,
                                 Product_No_operator='6'*(2*1024**2),Mold_No_operator='1',
                                 spot_observation_key='synthetic-A:1')
                self.assertEqual(service.enqueue_detailed(data)['status'],'ACCEPTED')
                del data
                deadline=time.monotonic()+15
                while service.get_runtime_state()['pending_event_count']:
                    self.assertLess(time.monotonic(),deadline,service.get_runtime_state())
                    await asyncio.sleep(.01)
                paths=list(Path(tmp).glob('Factory_Integrated_Log*.csv'))
                self.assertEqual(len(paths),1)
                csv_path=paths[0]
                metadata=csv_path.with_suffix('.metadata.json')
                self.assertTrue(metadata.exists(),service.get_runtime_state())
                key=service._csv_sidecar_generations[csv_path],metadata
                self.assertIn(key,service._csv_sidecar_receipts)
                original_csv,original_fact=csv_path.read_bytes(),owner.destination_path.read_bytes()
                reader_class=csv.DictReader
                observed=[]

                class ObservedReader(reader_class):
                    def __init__(self,f,*args,**kwargs):
                        self.realtime=(getattr(f,'name',None) or
                                       getattr(getattr(f,'handle',None),'name',None))==str(csv_path)
                        super().__init__(f,*args,**kwargs)
                    def __next__(self):
                        row=super().__next__()
                        if self.realtime:
                            cells=len(row.get('Product_No_operator',''))
                            with service._runtime_lock:
                                credit=service._pending_source_payload_bytes+service._pending_processing_payload_bytes
                            observed.append((cells,credit,owner.snapshot()['budget_pending_bytes']))
                        return row

                with patch.object(csv,'DictReader',ObservedReader):
                    result=service.refresh_spot_observation_fact_manifest_for_csv(csv_path)
                print('REALTIME_CONTENT_BOUNDARY='+json.dumps(observed),flush=True)
                self.assertEqual(result,metadata)
                self.assertTrue(observed)
                self.assertEqual(observed[0][0],2*1024**2)
                self.assertEqual(csv_path.read_bytes(),original_csv)
                self.assertEqual(owner.destination_path.read_bytes(),original_fact)
                self.assertTrue(all(cells<=credit for cells,credit,_ in observed),
                                'returned realtime cell contents alone exceed active CSV credit')
            finally:
                if service is not None and service.running:
                    await asyncio.to_thread(service.stop,timeout_sec=5)
                if owner is not None:
                    await asyncio.to_thread(owner.close,3)


    async def test_closed_summary_reserves_temporary_hash_and_returns_captured_string(self):
        from backend.FacilityData import spot_observation_fact as fact_module

        with tempfile.TemporaryDirectory() as tmp, ExitStack() as stack:
            for name in ("_spot_observation_queue", "_spot_observation_queue_path", "_spot_observation_fact_writer"):
                stack.enter_context(patch.object(spot_api, name, None))
            stack.enter_context(patch.object(spot_api.config, "LOG_PATH", tmp))
            stack.enter_context(patch.object(spot_api.config, "SPOT_OBSERVATION_FACT_ENABLED", True))
            current = None
            try:
                await spot_api._write_spot_observation_fact_async(observation(1))
                current = spot_api._spot_observation_queue
                await asyncio.to_thread(current._queue.join)
                self.assertTrue(await asyncio.to_thread(current.close, 3))
                path, captured = current.destination_path, current._summary
                original, before = path.read_bytes(), current.snapshot()
                real_digest, seen = fact_module._file_sha256_digest, []
                self.assertEqual(before["processing_payload_bytes"], 0)

                class DigestProbe:
                    def __init__(self, digest):
                        self.digest = digest

                    def hexdigest(proxy):
                        state = current.snapshot()
                        seen.append(state["processing_payload_bytes"])
                        self.assertEqual(state["processing_payload_bytes"], 64,
                                         "temporary SHA text must be charged after its read buffer is freed")
                        return proxy.digest.hexdigest()

                def observed_digest(*args, **kwargs):
                    return DigestProbe(real_digest(*args, **kwargs))

                try:
                    with patch.object(fact_module, "_file_sha256_digest", observed_digest):
                        result = spot_api.get_spot_observation_fact_manifest_summary(
                            fact_path=path, allow_offline_rebuild=False)
                    self.assertEqual(result["sha256"], hashlib.sha256(original).hexdigest())
                    self.assertIs(result["sha256"], captured["sha256"])
                finally:
                    self.assertEqual(path.read_bytes(), original)
                    after = current.snapshot()
                    self.assertEqual((after["accepted_count"], after["completed_count"]),
                                     (before["accepted_count"], before["completed_count"]))
                    self.assertEqual((after["processing_payload_bytes"], after["budget_pending_bytes"]), (0, 0))
                    self.assertEqual(len(seen), 1)
            finally:
                if current is not None:
                    await asyncio.to_thread(current.close, 3)

    async def test_closed_summary_json_uses_owner_budget_and_preserves_accepted_facts(self):
        with tempfile.TemporaryDirectory() as tmp, ExitStack() as stack:
            path = Path(tmp) / "spot_observation_fact.csv"
            for name in ("_spot_observation_queue", "_spot_observation_queue_path", "_spot_observation_fact_writer"):
                stack.enter_context(patch.object(spot_api, name, None))
            stack.enter_context(patch.object(spot_api.config, "LOG_PATH", tmp))
            stack.enter_context(patch.object(spot_api.config, "SPOT_OBSERVATION_FACT_ENABLED", True))
            current = None
            try:
                for sequence in (1, 2, 3):
                    value = observation(sequence)
                    value.update({"spot_diagnostic_evidence_codes": ["alarm_low_signal"], "alarmstatus": "1",
                                  "diagnostics_source": "😀" + "x" * 8192 + "\n" + "y" * 8192})
                    await spot_api._write_spot_observation_fact_async(value)
                current = spot_api._spot_observation_queue
                await asyncio.to_thread(current._queue.join)
                self.assertTrue(await asyncio.to_thread(current.close, 3))
                original = path.read_bytes()
                before = current.snapshot()
                original_reserve = current._reserve_writer_payload
                for full in (True, False):
                    observed = []

                    @contextmanager
                    def reserve(size, reason):
                        with original_reserve(size, reason) as grant:
                            if reason == "fact_summary_json_byte_limit":
                                self.assertGreaterEqual(current.snapshot()["processing_payload_bytes"], size)
                                observed.append(size)
                            if full and reason == "fact_summary_csv_byte_limit":
                                state = current.snapshot()
                                free = state["pending_payload_byte_limit"] - state["budget_pending_bytes"]
                                with original_reserve(free, "fixture_competing_metadata"):
                                    yield grant
                            else:
                                yield grant

                    with patch.object(current, "_reserve_writer_payload", reserve):
                        if full:
                            with self.assertRaises(FactPayloadBudgetExceeded) as caught:
                                spot_api.get_spot_observation_fact_manifest_summary(
                                    fact_path=path, allow_offline_rebuild=False)
                            self.assertEqual(caught.exception.reason, "fact_summary_json_byte_limit")
                            self.assertEqual(observed, [])
                        else:
                            summary = spot_api.get_spot_observation_fact_manifest_summary(
                                fact_path=path, allow_offline_rebuild=False)
                            self.assertEqual(summary["row_count"], 3)
                            self.assertGreaterEqual(summary["evidence_provenance_coverage"]["provenance_code_count"], 3)
                            self.assertEqual(len(observed), 3)
                    after = current.snapshot()
                    self.assertEqual((after["accepted_count"], after["completed_count"]),
                                     (before["accepted_count"], before["completed_count"]))
                    self.assertEqual((after["budget_pending_bytes"], after["processing_payload_bytes"]), (0, 0))
                    self.assertEqual(path.read_bytes(), original)
            finally:
                if current is not None:
                    await asyncio.to_thread(current.close, 3)

    async def test_closed_runtime_summary_rejects_invalid_utf8_without_retaining_input(self):
        with tempfile.TemporaryDirectory() as tmp, ExitStack() as stack:
            path = Path(tmp) / "spot_observation_fact.csv"
            for name in ("_spot_observation_queue", "_spot_observation_queue_path", "_spot_observation_fact_writer"):
                stack.enter_context(patch.object(spot_api, name, None))
            stack.enter_context(patch.object(spot_api.config, "LOG_PATH", tmp))
            stack.enter_context(patch.object(spot_api.config, "SPOT_OBSERVATION_FACT_ENABLED", True))
            current = None
            try:
                await spot_api._write_spot_observation_fact_async(observation(1))
                current = spot_api._spot_observation_queue
                await asyncio.to_thread(current._queue.join)
                self.assertTrue(await asyncio.to_thread(current.close, 3))
                before = path.stat()
                original = path.read_bytes()
                offset = original.index(b"synthetic-A")
                damaged = original[:offset] + b"\xff" + original[offset + 1:]
                path.write_bytes(damaged)
                os.utime(path, ns=(before.st_atime_ns, before.st_mtime_ns))
                after = path.stat()
                # Reach the byte validator even when the cheap identity stamp
                # matches; do not patch out the actual generation checks.
                self.assertEqual((after.st_dev, after.st_ino, after.st_size, after.st_mtime_ns),
                                 (before.st_dev, before.st_ino, before.st_size, before.st_mtime_ns))
                state = current.snapshot()
                try:
                    spot_api.get_spot_observation_fact_manifest_summary(fact_path=path, allow_offline_rebuild=False)
                except UnicodeDecodeError as error:
                    self.assertEqual(error.object, b"")
                    self.assertFalse(any(isinstance(value, bytes) and value for value in error.args))
                    self.assertEqual(error.reason, "invalid start byte")
                    self.assertIn("original CSV", " ".join(error.__notes__))
                else:
                    self.fail("corrupt bytes were accepted as a validated runtime summary")
                self.assertEqual(path.read_bytes(), damaged)
                self.assertEqual(current.snapshot()["budget_pending_bytes"], 0)
                self.assertEqual(current.snapshot()["processing_payload_bytes"], 0)
                self.assertEqual((current.snapshot()["accepted_count"], current.snapshot()["completed_count"]),
                                 (state["accepted_count"], state["completed_count"]))
            finally:
                if current is not None:
                    await asyncio.to_thread(current.close, 3)

    async def test_strict_initialization_rechecks_owner_after_bootstrap(self):
        with tempfile.TemporaryDirectory() as tmp, ExitStack() as stack:
            path = Path(tmp) / "spot_observation_fact.csv"
            writer = SpotObservationFactWriter(path)
            self.assertIsNotNone(writer.write_fact(observation(1)))
            original = path.read_bytes()
            stack.enter_context(patch.object(spot_api.config, "LOG_PATH", tmp))
            stack.enter_context(patch.object(spot_api.config, "SPOT_OBSERVATION_FACT_ENABLED", True))
            for name, value in {"_spot_observation_queue": None, "_spot_observation_queue_path": None,
                                "_spot_observation_fact_writer": writer}.items():
                stack.enter_context(patch.object(spot_api, name, value))
            original_get_queue = spot_api._get_spot_observation_queue
            owners = []

            def bootstrap_then_reap():
                owner = original_get_queue()
                owners.append(owner)
                self.assertTrue(owner.close(3), owner.snapshot())
                # Same observable reset as poll restart after confirmed close,
                # forced between bootstrap and the caller's next root check.
                with spot_api._spot_observation_queue_lock:
                    spot_api._spot_observation_queue = None
                return owner

            try:
                with patch.object(spot_api, "_get_spot_observation_queue", bootstrap_then_reap), \
                     patch.object(spot_api, "_get_spot_observation_fact_writer",
                                  wraps=spot_api._get_spot_observation_fact_writer) as standalone:
                    with self.assertRaisesRegex(FactPersistencePending, "runtime.*owner"):
                        spot_api.ensure_spot_observation_fact_initialized(
                            fact_path=path, allow_offline_rebuild=False)
                    standalone.assert_not_called()
                self.assertEqual(len(owners), 1)
                self.assertFalse(owners[0].snapshot()["writer_alive"])
                self.assertEqual(path.read_bytes(), original)
            finally:
                for owner in owners:
                    await asyncio.to_thread(owner.close, 3)

    async def test_strict_initialization_adopts_cached_writer_through_runtime_queue(self):
        original_ensure = SpotObservationFactWriter.ensure_initialized
        for cached in (False, True):
            with self.subTest(cached=cached), tempfile.TemporaryDirectory() as tmp, ExitStack() as stack:
                path = Path(tmp) / "spot_observation_fact.csv"
                writer = SpotObservationFactWriter(path)
                self.assertIsNotNone(writer.write_fact(observation(1)))
                original = path.read_bytes()
                stack.enter_context(patch.object(spot_api.config, "LOG_PATH", tmp))
                stack.enter_context(patch.object(spot_api.config, "SPOT_OBSERVATION_FACT_ENABLED", True))
                for name, value in {"_spot_observation_queue": None, "_spot_observation_queue_path": None,
                                    "_spot_observation_fact_writer": writer if cached else None}.items():
                    stack.enter_context(patch.object(spot_api, name, value))
                entered, release = threading.Event(), threading.Event()
                caller, worker_calls = threading.get_ident(), []

                def initialize(owned):
                    worker_calls.append(threading.get_ident())
                    self.assertNotEqual(threading.get_ident(), caller, "strict initialization ran on the caller")
                    self.assertIsNotNone(owned.payload_reservation)
                    entered.set()
                    if not release.wait(5):
                        raise TimeoutError("fixture did not release runtime initialization")
                    return original_ensure(owned)

                stack.enter_context(patch.object(SpotObservationFactWriter, "ensure_initialized", initialize))
                owner = None
                try:
                    with patch.object(spot_api, "_get_spot_observation_fact_writer",
                                      wraps=spot_api._get_spot_observation_fact_writer) as standalone:
                        with self.assertRaises(FactPersistencePending):
                            spot_api.ensure_spot_observation_fact_initialized(
                                fact_path=path, allow_offline_rebuild=False)
                        owner = spot_api._spot_observation_queue
                        self.assertIsNotNone(owner)
                        self.assertTrue(await asyncio.to_thread(entered.wait, 2))
                        self.assertIs(owner._writer.payload_reservation.__self__, owner)
                        if cached:
                            self.assertIs(owner._writer, writer)
                        with self.assertRaises(FactPersistencePending):
                            spot_api.get_spot_observation_fact_manifest_summary(
                                fact_path=path, allow_offline_rebuild=False)
                        release.set()
                        deadline = time.monotonic() + 3
                        while owner.snapshot()["initialization_state"] == "pending":
                            self.assertLess(time.monotonic(), deadline, owner.snapshot())
                            await asyncio.sleep(.01)
                        self.assertTrue(spot_api.ensure_spot_observation_fact_initialized(
                            fact_path=path, allow_offline_rebuild=False))
                        self.assertTrue(await asyncio.to_thread(owner.close, 3))
                        summary = spot_api.get_spot_observation_fact_manifest_summary(
                            fact_path=path, allow_offline_rebuild=False)
                        self.assertEqual(summary["_persistence_owner_instance_id"], owner.snapshot()["owner_instance_id"])
                        with spot_api.spot_observation_fact_closeout_guard(summary) as allowed:
                            self.assertTrue(allowed)
                        standalone.assert_not_called()
                    self.assertTrue(worker_calls)
                    self.assertEqual(summary["row_count"], 1)
                    self.assertEqual(summary["sha256"], hashlib.sha256(original).hexdigest())
                    self.assertEqual(path.read_bytes(), original)
                finally:
                    release.set()
                    if owner is not None:
                        await asyncio.to_thread(owner.close, 3)

    def test_explicit_offline_summary_and_initialization_keep_standalone_compatibility(self):
        for cached in (False, True):
            with self.subTest(cached=cached), tempfile.TemporaryDirectory() as tmp, ExitStack() as stack:
                path = Path(tmp) / "spot_observation_fact.csv"
                writer = SpotObservationFactWriter(path)
                self.assertIsNotNone(writer.write_fact(observation(1)))
                original = path.read_bytes()
                stack.enter_context(patch.object(spot_api.config, "LOG_PATH", tmp))
                for name, value in {"_spot_observation_queue": None, "_spot_observation_queue_path": None,
                                    "_spot_observation_fact_writer": writer if cached else None}.items():
                    stack.enter_context(patch.object(spot_api, name, value))
                summary = spot_api.get_spot_observation_fact_manifest_summary(
                    fact_path=path, allow_offline_rebuild=True)
                self.assertEqual(summary["row_count"], 1)
                self.assertNotIn("_persistence_owner_instance_id", summary)
                self.assertTrue(spot_api.ensure_spot_observation_fact_initialized(
                    fact_path=path, allow_offline_rebuild=True))
                other = Path(tmp) / "offline-other" / path.name
                self.assertTrue(spot_api.ensure_spot_observation_fact_initialized(
                    fact_path=other, allow_offline_rebuild=True))
                self.assertEqual(spot_api.get_spot_observation_fact_manifest_summary(
                    fact_path=other, allow_offline_rebuild=True)["row_count"], 0)
                self.assertIsNone(spot_api._spot_observation_queue)
                self.assertEqual(path.read_bytes(), original)

    async def test_strict_summary_requires_runtime_owner_even_with_cached_writer(self):
        for cached in (False, True):
            with self.subTest(cached=cached), tempfile.TemporaryDirectory() as tmp, ExitStack() as stack:
                path = Path(tmp) / "spot_observation_fact.csv"
                writer = SpotObservationFactWriter(path)
                self.assertIsNotNone(writer.write_fact(observation(1)))
                original = path.read_bytes()
                stack.enter_context(patch.object(spot_api.config, "LOG_PATH", tmp))
                stack.enter_context(patch.object(spot_api, "_spot_observation_queue", None))
                stack.enter_context(patch.object(spot_api, "_spot_observation_queue_path", None))
                stack.enter_context(patch.object(spot_api, "_spot_observation_fact_writer", writer if cached else None))
                with patch.object(spot_api, "_get_spot_observation_fact_writer",
                                  wraps=spot_api._get_spot_observation_fact_writer) as standalone:
                    with self.assertRaisesRegex(FactPersistencePending, "runtime.*owner"):
                        spot_api.get_spot_observation_fact_manifest_summary(
                            fact_path=path, allow_offline_rebuild=False)
                    standalone.assert_not_called()
                self.assertIsNone(spot_api._spot_observation_queue)
                self.assertEqual(path.read_bytes(), original)

    async def test_returning_destination_hash_uses_replacement_budget(self):
        from backend.FacilityData import spot_observation_fact as fact_module

        original_open = Path.open
        original_verify = _RetiredFactGeneration._verified_file_summary
        original_writer = SpotObservationFactWriter
        original_digest = fact_module._file_sha256_digest
        limit = 16 * 1024**2
        for available, stop_during_wait in ((0, False), (0, True), (1, False), (4095, False),
                                            (4096, False), (4097, False)):
            with self.subTest(available=available, stop=stop_during_wait), \
                 tempfile.TemporaryDirectory() as tmp, ExitStack() as stack:
                test_root = Path(tmp).resolve()
                paths = [test_root / name / "spot_observation_fact.csv" for name in ("A", "B")]
                for name in ("_spot_observation_queue", "_spot_observation_queue_path",
                             "_spot_observation_fact_writer"):
                    stack.enter_context(patch.object(spot_api, name, None))
                stack.enter_context(patch.object(spot_api.config, "LOG_PATH", str(paths[0].parent)))
                stack.enter_context(patch.object(spot_api.config, "SPOT_OBSERVATION_FACT_ENABLED", True))
                current = None
                entered, verify_go, in_verify = threading.Event(), threading.Event(), threading.Event()
                in_hash = threading.Event()
                factory_entered, factory_go = threading.Event(), threading.Event()
                reads = []
                wait_entered = threading.Event()
                waiting_with_exception = []
                held = 0

                def contended_digest(path, **kwargs):
                    if available > 0 and in_verify.is_set() and path == paths[0]:
                        # The CSV scan now legitimately needs its own lease.
                        # Isolate the artificial 1-byte pressure to the hash
                        # phase whose adaptive grant this test measures.
                        # Consume this worker's idle decode promise as well as
                        # independent free space, leaving exactly `available`
                        # for the adaptive hash window under test.
                        with current._reserve_writer_payload(
                                held + current.snapshot()["decode_capacity_payload_bytes"], "fixture_hash_competitor"):
                            in_hash.set()
                            try:
                                return original_digest(path, **kwargs)
                            finally:
                                in_hash.clear()
                    return original_digest(path, **kwargs)

                def paused_verify(generation, *args, **kwargs):
                    entered.set()
                    if not verify_go.wait(5):
                        raise TimeoutError("fixture did not release predecessor verification")
                    in_verify.set()
                    try:
                        return original_verify(generation, *args, **kwargs)
                    finally:
                        in_verify.clear()

                def paused_factory(*args, **kwargs):
                    factory_entered.set()
                    if not factory_go.wait(5):
                        raise TimeoutError("fixture did not release replacement factory")
                    return original_writer(*args, **kwargs)

                class Reader:
                    def __init__(self, stream):
                        self.stream = stream

                    def __getattr__(self, name):
                        return getattr(self.stream, name)

                    def __enter__(self):
                        return self

                    def __exit__(self, *args):
                        return self.stream.__exit__(*args)

                    def readinto(self, target):
                        if in_hash.is_set():
                            state = current.snapshot()
                            reads.append((len(target), state["processing_payload_bytes"] - held
                                          - state["decode_capacity_payload_bytes"],
                                          state["budget_pending_bytes"]))
                        return self.stream.readinto(target)

                def observed_open(path, mode="r", *args, **kwargs):
                    stream = original_open(path, mode, *args, **kwargs)
                    return Reader(stream) if path == paths[0] and mode == "rb" else stream

                try:
                    for seq, path in enumerate(paths, 1):
                        spot_api.config.LOG_PATH = str(path.parent)
                        await spot_api._write_spot_observation_fact_async(observation(seq))
                        current = spot_api._spot_observation_queue
                        await asyncio.to_thread(current._queue.join)
                        self.assertTrue(await asyncio.to_thread(current.close, 3))
                    originals = {path: path.read_bytes() for path in paths}
                    stack.enter_context(patch.object(_RetiredFactGeneration, "_verified_file_summary", paused_verify))
                    stack.enter_context(patch.object(spot_api, "SpotObservationFactWriter", paused_factory))
                    stack.enter_context(patch.object(fact_module, "_file_sha256_digest", contended_digest))
                    stack.enter_context(patch.object(Path, "open", observed_open))
                    spot_api.config.LOG_PATH = str(paths[0].parent)
                    current = spot_api._get_spot_observation_queue()
                    self.assertTrue(await asyncio.to_thread(entered.wait, 2))
                    self.assertTrue(current.enqueue(observation(3)))
                    original_wait = current._stop.wait

                    def observed_wait(timeout=None):
                        if current.snapshot()["initialization_state"] == "failed":
                            waiting_with_exception.append(sys.exception() is not None)
                            wait_entered.set()
                        return original_wait(timeout)

                    stack.enter_context(patch.object(current._stop, "wait", observed_wait))
                    held = limit - current.snapshot()["budget_pending_bytes"] - available
                    with current._reserve_writer_payload(held if available == 0 else 0, "fixture_competing_owner"):
                        verify_go.set()
                        if available == 0:
                            deadline = time.monotonic() + 2
                            while (current.snapshot()["initialization_failure_count"] == 0
                                   and current.snapshot()["writer_alive"] and not factory_entered.is_set()):
                                self.assertLess(time.monotonic(), deadline, current.snapshot())
                                await asyncio.sleep(.01)
                            state = current.snapshot()
                            self.assertEqual(state["initialization_failure_count"], 1, state)
                            self.assertEqual(state["last_error_code"], "fact_summary_csv_preflight_byte_limit")
                            self.assertFalse(state["initialization_manual_recovery"], state)
                            self.assertTrue(state["writer_alive"], state)
                            self.assertIsNotNone(state["initialization_next_retry_monotonic"])
                            self.assertTrue(await asyncio.to_thread(wait_entered.wait, 1))
                            self.assertEqual(waiting_with_exception, [False])
                            self.assertFalse(factory_entered.is_set())
                            self.assertEqual(reads, [])
                            if stop_during_wait:
                                self.assertFalse(await asyncio.to_thread(current.close, 2))
                                state = current.snapshot()
                                self.assertFalse(state["writer_alive"])
                                self.assertFalse(state["writes_drained"])
                                self.assertFalse(state["initialization_manual_recovery"])
                                self.assertIsNone(state["initialization_next_retry_monotonic"])
                                self.assertEqual((state["accepted_count"], state["completed_count"]), (1, 0))
                                self.assertEqual(state["pending_write_count"], 1)
                                self.assertFalse(factory_entered.is_set())
                                self.assertEqual(reads, [])
                        else:
                            self.assertTrue(await asyncio.to_thread(factory_entered.wait, 3), current.snapshot())
                            self.assertTrue(reads)
                            grant = min(4096, available)
                            self.assertTrue(all(size == grant and charged == grant
                                                and total == limit - available + grant
                                                for size, charged, total in reads), reads[:5])
                        self.assertIsNone(current._writer)
                    if stop_during_wait:
                        state = current.snapshot()
                        self.assertEqual(state["budget_pending_bytes"], state["pending_source_payload_bytes"]
                                         + state["decode_capacity_payload_bytes"])
                        self.assertGreater(state["budget_pending_bytes"], 0)
                        self.assertEqual(state["processing_payload_bytes"], state["decode_capacity_payload_bytes"])
                        self.assertIsNotNone(current._destination_predecessor)
                        self.assertEqual({path: path.read_bytes() for path in paths}, originals)
                        continue
                    factory_go.set()
                    deadline = time.monotonic() + 5
                    while current.snapshot()["pending_write_count"] and current.snapshot()["writer_alive"]:
                        self.assertLess(time.monotonic(), deadline, current.snapshot())
                        await asyncio.sleep(.01)
                    closed = await asyncio.to_thread(current.close, 3)
                    self.assertEqual(closed, available > 0, current.snapshot())
                    self.assertEqual(current.snapshot()["initialization_failure_count"], int(available == 0))
                    self.assertEqual(current.snapshot()["write_failure_count"], int(available == 0))
                    self.assertFalse(current.snapshot()["initialization_manual_recovery"])
                    self.assertEqual(current.snapshot()["budget_pending_bytes"], 0)
                    self.assertTrue(paths[0].read_bytes().startswith(originals[paths[0]]))
                    self.assertEqual(paths[1].read_bytes(), originals[paths[1]])
                    with paths[0].open(encoding="utf-8-sig", newline="") as stream:
                        self.assertEqual([row["spot_observation_key"] for row in csv.DictReader(stream)],
                                         ["synthetic-A:1", "synthetic-A:3"])
                finally:
                    verify_go.set()
                    factory_go.set()
                    if current is not None:
                        await asyncio.to_thread(current.close, 3)

    async def test_queue_prefix_verification_uses_own_budget_without_callback(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "fact.csv"
            owner = SpotObservationQueue(lambda: SpotObservationFactWriter(path), destination_path=path)
            try:
                self.assertTrue(owner.enqueue(observation(1)))
                await asyncio.to_thread(owner._queue.join)
                self.assertTrue(await asyncio.to_thread(owner.close, 3))
                original = path.read_bytes()
                size = min(8192, len(original))
                with patch.object(owner, "_reserve_writer_payload", wraps=owner._reserve_writer_payload) as reserve:
                    owner.verify_historical_prefix()
                    self.assertEqual([call.args for call in reserve.call_args_list],
                                     [(size, "fact_prefix_hash_byte_limit"), (64, "fact_summary_hex_byte_limit")])
                with patch("backend.FacilityData.spot_observation_queue.FACT_PENDING_PAYLOAD_BYTE_LIMIT", size - 1):
                    with self.assertRaisesRegex(FactPayloadBudgetExceeded, "fact_prefix_hash_byte_limit"):
                        owner.verify_historical_prefix()
                self.assertEqual(owner.snapshot()["budget_pending_bytes"], 0)
                self.assertEqual(path.read_bytes(), original)
            finally:
                await asyncio.to_thread(owner.close, 3)

    def test_historical_prefix_window_reservation_boundaries(self):
        original_open = Path.open
        for length in (0, 1, 8191, 8192, 8193):
            scratch = min(8192, length)
            # Reading and SHA text are sequential. Even an empty prefix needs
            # 64 bytes for comparison; the read window itself still costs 0.
            for free in sorted({0, scratch, max(scratch, 64) - 1, max(scratch, 64)}):
                with self.subTest(length=length, free=free), tempfile.TemporaryDirectory() as tmp:
                    path = Path(tmp) / "fact.csv"
                    prefix = bytes(index % 251 for index in range(length))
                    path.write_bytes(prefix)
                    info = path.stat()
                    generation = _RetiredFactGeneration(
                        path, path, {"writes_drained": True, "accepting": False, "writer_alive": False},
                        {"sha256": hashlib.sha256(prefix).hexdigest()},
                        (info.st_dev, info.st_ino, info.st_size, info.st_mtime_ns))
                    with path.open("ab") as stream:
                        stream.write(b"new generation bytes beyond the captured prefix")
                    original = path.read_bytes()
                    live, consumed, opens, releases = 17, 0, 0, 0
                    views, buffers = [], []

                    @contextmanager
                    def reserve(size, reason):
                        nonlocal live, releases
                        self.assertIn((size, reason), ((scratch, "fact_prefix_hash_byte_limit"),
                                                       (64, "fact_summary_hex_byte_limit")))
                        if live + size > 17 + free:
                            raise FactPayloadBudgetExceeded(reason)
                        live += size
                        try:
                            yield size
                        finally:
                            for view in views:
                                with self.assertRaises(ValueError):
                                    _ = view.obj
                            live -= size
                            releases += 1

                    class Reader:
                        def __init__(self, stream):
                            self.stream = stream

                        def __getattr__(self, name):
                            return getattr(self.stream, name)

                        def __enter__(self):
                            return self

                        def __exit__(self, *args):
                            return self.stream.__exit__(*args)

                        def readinto(self, target):
                            nonlocal consumed
                            self_test.assertEqual(live, 17 + scratch)
                            self_test.assertLessEqual(len(target), min(scratch, length - consumed))
                            views.append(target)
                            buffers.append(id(target.obj))
                            with target[:137] as short:
                                count = self.stream.readinto(short)
                            consumed += count
                            return count

                    self_test = self

                    def observed_open(target, mode="r", *args, **kwargs):
                        nonlocal opens
                        self.assertEqual((mode, kwargs.get("buffering"), live), ("rb", 0, 17 + scratch))
                        opens += 1
                        return Reader(original_open(target, mode, *args, **kwargs))

                    with patch.object(Path, "open", observed_open):
                        if free < scratch:
                            with self.assertRaisesRegex(FactPayloadBudgetExceeded, "fact_prefix_hash_byte_limit"):
                                generation.verify_historical_prefix(payload_reservation=reserve)
                            self.assertEqual((opens, consumed, releases), (0, 0, 0))
                        elif free < 64:
                            with self.assertRaisesRegex(FactPayloadBudgetExceeded, "fact_summary_hex_byte_limit"):
                                generation.verify_historical_prefix(payload_reservation=reserve)
                            self.assertEqual((opens, consumed, releases), (1, length, 1))
                        else:
                            generation.verify_historical_prefix(payload_reservation=reserve)
                            self.assertEqual((opens, consumed, releases), (1, length, 2))
                            self.assertEqual(len(set(buffers)), int(length > 0))
                    self.assertEqual(live, 17)
                    self.assertEqual(path.read_bytes(), original)

    def test_historical_prefix_errors_release_views_before_credit(self):
        original_open, original_sha = Path.open, hashlib.sha256
        for failure in ("open", "read", "truncated", "hash", "close"):
            with self.subTest(failure=failure), tempfile.TemporaryDirectory() as tmp:
                path = Path(tmp) / "fact.csv"
                content = b"old original prefix" * 500
                path.write_bytes(content)
                info = path.stat()
                generation = _RetiredFactGeneration(
                    path, path, {"writes_drained": True, "accepting": False, "writer_alive": False},
                    {"sha256": original_sha(content).hexdigest()},
                    (info.st_dev, info.st_ino, info.st_size, info.st_mtime_ns))
                live = releases = 0
                views = []

                @contextmanager
                def reserve(size, reason):
                    nonlocal live, releases
                    live += size
                    try:
                        yield size
                    finally:
                        for view in views:
                            with self.assertRaises(ValueError):
                                _ = view.obj
                        live -= size
                        releases += 1

                class Reader:
                    def __init__(self, stream):
                        self.stream = stream

                    def __getattr__(self, name):
                        return getattr(self.stream, name)

                    def __enter__(self):
                        return self

                    def __exit__(self, *args):
                        self.stream.__exit__(*args)
                        if failure == "close":
                            raise OSError("injected close")

                    def readinto(self, target):
                        views.append(target)
                        if failure == "read":
                            raise OSError("injected read")
                        return 0 if failure == "truncated" else self.stream.readinto(target)

                class Digest:
                    def __init__(self):
                        self.digest = original_sha()

                    def update(self, chunk):
                        views.append(chunk)
                        if failure == "hash":
                            raise OSError("injected hash")
                        self.digest.update(chunk)

                    def hexdigest(self):
                        return self.digest.hexdigest()

                def observed_open(target, mode="r", *args, **kwargs):
                    self.assertEqual(live, 8192)
                    if failure == "open":
                        raise OSError("injected open")
                    return Reader(original_open(target, mode, *args, **kwargs))

                retained = None
                with patch.object(Path, "open", observed_open), patch.object(hashlib, "sha256", Digest):
                    try:
                        generation.verify_historical_prefix(payload_reservation=reserve)
                    except (OSError, RuntimeError) as exc:
                        retained = exc
                self.assertIsNotNone(retained)
                self.assertIsNotNone(retained.__traceback__)
                self.assertEqual((live, releases), (0, 1))
                frame = retained.__traceback__
                while frame:
                    if frame.tb_frame.f_code.co_name == "verify_historical_prefix":
                        for value in frame.tb_frame.f_locals.values():
                            if isinstance(value, memoryview):
                                with self.assertRaises(ValueError):
                                    _ = value.obj
                    frame = frame.tb_next
                self.assertEqual(path.read_bytes(), content)

    async def test_closeout_hash_reads_are_charged_to_current_root(self):
        from backend.FacilityData import spot_observation_fact as fact_module

        original_open = Path.open
        original_digest = fact_module._file_sha256_digest
        for retired in (False, True):
            with self.subTest(retired=retired), tempfile.TemporaryDirectory() as tmp, ExitStack() as stack:
                test_root = Path(tmp).resolve()
                paths = [test_root / name / "spot_observation_fact.csv" for name in ("A", "B")]
                for name in ("_spot_observation_queue", "_spot_observation_queue_path",
                             "_spot_observation_fact_writer"):
                    stack.enter_context(patch.object(spot_api, name, None))
                stack.enter_context(patch.object(spot_api.config, "LOG_PATH", str(paths[0].parent)))
                stack.enter_context(patch.object(spot_api.config, "SPOT_OBSERVATION_FACT_ENABLED", True))
                current = None
                reads = []
                hash_phase = threading.Event()
                hash_free = None

                def observed_digest(path, **kwargs):
                    # Keep a hash-window test's artificial small budget out of
                    # the preceding CSV parser phase, which now has a lease.
                    with ExitStack() as budget:
                        if hash_free is not None:
                            budget.enter_context(patch(
                                "backend.FacilityData.spot_observation_queue.FACT_PENDING_PAYLOAD_BYTE_LIMIT",
                                17 + hash_free))
                            budget.enter_context(current._reserve_writer_payload(17, "fixture_peer"))
                        hash_phase.set()
                        try:
                            return original_digest(path, **kwargs)
                        finally:
                            self.assertEqual(current.snapshot()["processing_payload_bytes"],
                                             17 if hash_free is not None else 0)
                            hash_phase.clear()

                class ObservedReader:
                    def __init__(self, stream):
                        self.stream = stream

                    def __getattr__(self, name):
                        return getattr(self.stream, name)

                    def __enter__(self):
                        return self

                    def __exit__(self, *args):
                        return self.stream.__exit__(*args)

                    def read(self, size):
                        if hash_phase.is_set():
                            reads.append((size, current.snapshot()["processing_payload_bytes"]))
                        return self.stream.read(size)

                    def readinto(self, target):
                        if hash_phase.is_set():
                            reads.append((len(target), current.snapshot()["processing_payload_bytes"]))
                        return self.stream.readinto(target)

                def observed_open(path, mode="r", *args, **kwargs):
                    stream = original_open(path, mode, *args, **kwargs)
                    return ObservedReader(stream) if path in paths and mode == "rb" else stream

                try:
                    stack.enter_context(patch.object(fact_module, "_file_sha256_digest", observed_digest))
                    for seq, path in enumerate(paths if retired else paths[:1], 1):
                        spot_api.config.LOG_PATH = str(path.parent)
                        await spot_api._write_spot_observation_fact_async(observation(seq))
                        current = spot_api._spot_observation_queue
                        await asyncio.to_thread(current._queue.join)
                    self.assertTrue(await asyncio.to_thread(current.close, 3))
                    current.retire_completed_owners()
                    original = paths[0].read_bytes()
                    with patch.object(Path, "open", observed_open):
                        summary = spot_api.get_spot_observation_fact_manifest_summary(
                            fact_path=paths[0], allow_offline_rebuild=False)
                    self.assertEqual(summary["sha256"], hashlib.sha256(original).hexdigest())
                    self.assertTrue(reads)
                    self.assertLessEqual(max(size for size, _ in reads), 4096,
                                         "closeout hash must use a bounded reusable window")
                    self.assertTrue(all(charged >= size for size, charged in reads), reads)
                    self.assertEqual(current.snapshot()["processing_payload_bytes"], 0)
                    for free in (4095, 4096):
                        reads.clear()
                        hash_free = free
                        with patch.object(Path, "open", observed_open):
                            if free == 4095:
                                with self.assertRaisesRegex(FactPayloadBudgetExceeded,
                                                            "fact_summary_hash_byte_limit"):
                                    spot_api.get_spot_observation_fact_manifest_summary(
                                        fact_path=paths[0], allow_offline_rebuild=False)
                                self.assertEqual(reads, [], "denial must precede every hash read")
                            else:
                                checked = spot_api.get_spot_observation_fact_manifest_summary(
                                    fact_path=paths[0], allow_offline_rebuild=False)
                                self.assertEqual(checked["sha256"], summary["sha256"])
                                self.assertTrue(reads)
                                self.assertTrue(all(size == 4096 and charged == 4113
                                                    for size, charged in reads), reads)
                        self.assertEqual(current.snapshot()["budget_pending_bytes"], 0)
                    self.assertEqual(paths[0].read_bytes(), original)
                finally:
                    if current is not None:
                        await asyncio.to_thread(current.close, 3)

    async def test_runtime_owner_reserves_initial_hash_before_reading(self):
        original_open = Path.open
        entered, release = threading.Event(), threading.Event()
        requests = []

        class PausedReader:
            def __init__(self, stream):
                self.stream = stream

            def __getattr__(self, name):
                return getattr(self.stream, name)

            def __enter__(self):
                return self

            def __exit__(self, *args):
                return self.stream.__exit__(*args)

            def readinto(self, target):
                requests.append(len(target))
                entered.set()
                if not release.wait(5):
                    raise TimeoutError("fixture did not release initial hash read")
                if len(requests) == 1:
                    raise PermissionError("synthetic first-read failure after budget reservation")
                return self.stream.readinto(target)

        with tempfile.TemporaryDirectory() as tmp, ExitStack() as stack:
            path = Path(tmp).resolve() / "spot_observation_fact.csv"
            self.assertIsNotNone(SpotObservationFactWriter(path).write_fact(observation(1)))
            original = path.read_bytes()

            def paused_open(target, mode="r", *args, **kwargs):
                stream = original_open(target, mode, *args, **kwargs)
                return PausedReader(stream) if target == path and mode == "rb" else stream

            for name in ("_spot_observation_queue", "_spot_observation_queue_path",
                         "_spot_observation_fact_writer"):
                stack.enter_context(patch.object(spot_api, name, None))
            stack.enter_context(patch.object(spot_api.config, "LOG_PATH", tmp))
            stack.enter_context(patch.object(spot_api.config, "SPOT_OBSERVATION_FACT_ENABLED", True))
            stack.enter_context(patch.object(Path, "open", paused_open))
            owner = spot_api._get_spot_observation_queue()
            try:
                self.assertTrue(await asyncio.to_thread(entered.wait, 2))
                state = owner.snapshot()
                self.assertEqual(state["processing_payload_bytes"], requests[0],
                                 "initial hash read must be charged to its real owner")
                self.assertEqual(state["pending_payload_bytes"], requests[0])
                self.assertTrue(owner.enqueue(observation(1)))
                self.assertTrue(owner.enqueue(observation(2)))
                release.set()
                deadline = time.perf_counter() + 4
                while owner.snapshot()["initialization_state"] != "ready":
                    self.assertLess(time.perf_counter(), deadline,
                                    "budget-bound first read did not recover on the same owner")
                    await asyncio.sleep(.01)
                # A recovered initialization error remains part of closeout.
                self.assertFalse(await asyncio.to_thread(owner.close, 5))
                state = owner.snapshot()
                self.assertFalse(state["writer_alive"])
                self.assertEqual(state["processing_payload_bytes"], 0)
                self.assertEqual(state["pending_payload_bytes"], 0)
                self.assertEqual(state["completed_count"], 2)
                self.assertEqual(state["pending_write_count"], 0)
                self.assertEqual(state["spool_pending_count"], 0)
                self.assertEqual(state["write_failure_count"], 1)
                self.assertEqual(state["initialization_failure_count"], 1)
                self.assertFalse(state["writes_drained"])
                self.assertGreaterEqual(len(requests), 3)
            finally:
                release.set()
                await asyncio.to_thread(owner.close, 5)
            content = path.read_bytes()
            self.assertTrue(content.startswith(original))
            with path.open(encoding="utf-8-sig", newline="") as handle:
                rows = list(csv.DictReader(handle))
            self.assertEqual([row["spot_observation_key"] for row in rows],
                             ["synthetic-A:1", "synthetic-A:2"])
            self.assertEqual(owner._writer.manifest_summary()["sha256"], hashlib.sha256(content).hexdigest())
            with self.assertRaises(FactPersistencePending):
                owner.manifest_summary()

    async def test_deferred_sidecar_failure_keeps_original_generation(self):
        for failure_stage in ("suppression", "finalization", None):
            with self.subTest(failure_stage=failure_stage), tempfile.TemporaryDirectory() as tmp, ExitStack() as stack:
                directories = [Path(tmp) / name for name in ("A", "B")]
                for name in ("_spot_observation_queue", "_spot_observation_queue_path",
                             "_spot_observation_fact_writer"):
                    stack.enter_context(patch.object(spot_api, name, None))
                stack.enter_context(patch.object(spot_api.config, "LOG_PATH", str(directories[0])))
                stack.enter_context(patch.object(spot_api.config, "SPOT_OBSERVATION_FACT_ENABLED", True))
                logger = CSVLoggerService(require_runtime_manifest_state=True)
                logger.apply_config(log_path=directories[0], auto_save=True, csv_v1_enabled=False,
                                    csv_v2_enabled=True, csv_v2_sidecar_enabled=True,
                                    csv_v2_operational_fields_enabled=True, csv_v2_temperature_hardening_enabled=True)
                stage = ["suppression"]
                denied = []
                original_rename = MetadataFile.rename_to

                def rename_file(source, destination):
                    path = Path(destination)
                    if (source.path.name.endswith(".metadata.json.tmp") and path.parent == directories[0]
                            and path.name.endswith(".metadata.json") and stage[0] == failure_stage):
                        denied.append(path)
                        raise PermissionError("injected deferred metadata write failure")
                    return original_rename(source, destination)

                stack.enter_context(patch.object(MetadataFile, "rename_to", rename_file))
                current = None
                try:
                    for seq, directory in enumerate(directories, 1):
                        spot_api.config.LOG_PATH = str(directory)
                        await spot_api._write_spot_observation_fact_async(observation(seq))
                        current = spot_api._spot_observation_queue
                        await asyncio.to_thread(current._queue.join)
                        if seq == 1:
                            logger.start()
                        else:
                            logger.apply_config(log_path=directory)
                        logger.enqueue(FactoryData(Time="2026-09-09T00:00:00Z", Status="Running",
                            spot_service_instance_id="synthetic-A", spot_poll_seq=seq, spot_observation_seq=seq,
                            spot_poll_status="success", spot_last_poll_completed_at="2026-09-09T00:00:00Z"))
                        await self.wait_for_csv_evidence(logger, tmp, seq)
                        if seq == 1:
                            first_generation = logger.get_runtime_state()["csv_config_generation"]
                            old_metadata = next(directory.glob("*.metadata.json"))
                            initial_metadata = old_metadata.read_bytes()
                    self.assertEqual(len(logger._deferred_observation_closeouts), int(failure_stage != "suppression"))
                    if failure_stage == "suppression":
                        self.assertEqual(old_metadata.read_bytes(), initial_metadata)
                    before_finalization = old_metadata.read_bytes()
                    originals = {directory: (directory / "spot_observation_fact.csv").read_bytes()
                                 for directory in directories}
                    self.assertTrue(await asyncio.to_thread(current.close, 3))
                    current.retire_completed_owners()
                    stage[0] = "finalization"
                    self.assertEqual(await asyncio.to_thread(logger.stop, timeout_sec=3), failure_stage is None)
                    state = logger.get_runtime_state()
                    pending = state["csv_sidecar_pending"]
                    self.assertEqual(bool(denied), failure_stage is not None)
                    self.assertEqual(len(pending), int(failure_stage is not None))
                    if failure_stage is not None:
                        self.assertEqual(old_metadata.read_bytes(), before_finalization)
                        self.assertEqual(pending[0]["config_generation"], first_generation)
                        self.assertEqual(pending[0]["required_file_key"],
                                         hashlib.sha256(str(old_metadata).encode()).hexdigest())
                        self.assertFalse(pending[0]["enabled"])
                        self.assertGreater(state["csv_sidecar_write_failure_count"], 0)
                    else:
                        self.assertFalse(logger._csv_sidecar_generations)
                        self.assertEqual(state["csv_sidecar_write_failure_count"], 0)
                    for seq, directory in enumerate(directories, 1):
                        path = next(directory.glob("Factory_Integrated_Log_v2*.csv"))
                        with path.open(encoding="utf-8-sig", newline="") as stream:
                            self.assertEqual([row["spot_observation_key"] for row in csv.DictReader(stream)],
                                             [f"synthetic-A:{seq}"])
                        self.assertEqual((directory / "spot_observation_fact.csv").read_bytes(), originals[directory])
                        metadata = json.loads(path.with_suffix(".metadata.json").read_text(encoding="utf-8"))
                        if failure_stage is None or (seq == 2 and failure_stage == "finalization"):
                            self.assertTrue(metadata["csv_closeout"]["finalized"])
                        else:
                            self.assertNotIn("csv_closeout", metadata)
                            if seq == 2:
                                # An earlier failure prevents global closeout, even though B's data was written.
                                self.assertFalse(metadata["spot_observation_fact_closeout"]["finalized"])
                                self.assertEqual(metadata["spot_observation_fact_closeout"]["reason"],
                                                 "closeout-not-finalized")
                finally:
                    if current is not None:
                        await asyncio.to_thread(current.close, 3)
                    if logger.thread is not None and logger.thread.is_alive():
                        await asyncio.to_thread(logger.stop, timeout_sec=3)

    async def test_logger_closeout_preserves_unresolved_previous_destination(self):
        for use_alias in ((False, True) if os.name == "nt" else (False,)):
            with self.subTest(use_alias=use_alias), tempfile.TemporaryDirectory() as tmp, ExitStack() as stack:
                directories = [Path(tmp) / name for name in ("A", "B")]
                paths = [directory / "spot_observation_fact.csv" for directory in directories]
                blocked = [False]
                original_open = Path.open

                def unavailable(path, mode="r", *args, **kwargs):
                    if (blocked[0] and mode in ("a", "r+b") and path.name == paths[0].name
                            and path.parent.samefile(directories[0])):
                        raise PermissionError("previous destination is still unavailable at closeout")
                    return original_open(path, mode, *args, **kwargs)

                stack.enter_context(patch.object(Path, "open", unavailable))
                for name in ("_spot_observation_queue", "_spot_observation_queue_path",
                             "_spot_observation_fact_writer"):
                    stack.enter_context(patch.object(spot_api, name, None))
                stack.enter_context(patch.object(spot_api.config, "LOG_PATH", str(directories[0])))
                stack.enter_context(patch.object(spot_api.config, "SPOT_OBSERVATION_FACT_ENABLED", True))
                logger = CSVLoggerService(require_runtime_manifest_state=True)
                logger.apply_config(log_path=directories[0], auto_save=True, csv_v1_enabled=False,
                                    csv_v2_enabled=True, csv_v2_sidecar_enabled=True,
                                    csv_v2_operational_fields_enabled=True, csv_v2_temperature_hardening_enabled=True)
                current = None
                try:
                    for seq, directory in enumerate(directories, 1):
                        spot_api.config.LOG_PATH = str(directory)
                        await spot_api._write_spot_observation_fact_async(observation(seq))
                        current = spot_api._spot_observation_queue
                        await asyncio.to_thread(current._queue.join)
                        if seq == 1:
                            logger.start()
                        else:
                            logger.apply_config(log_path=directory)
                        logger.enqueue(FactoryData(Time="2026-09-09T00:00:00Z", Status="Running",
                            spot_service_instance_id="synthetic-A", spot_poll_seq=seq, spot_observation_seq=seq,
                            spot_poll_status="success", spot_last_poll_completed_at="2026-09-09T00:00:00Z"))
                        await self.wait_for_csv_evidence(logger, tmp, seq)
                    self.assertEqual(len(logger._deferred_observation_closeouts), 1)
                    self.assertFalse(logger._runtime_write_failure_observed)
                    return_path = "\\\\?\\" + str(directories[0].resolve()) if use_alias else str(directories[0])
                    spot_api.config.LOG_PATH = return_path
                    current = spot_api._get_spot_observation_queue()
                    for _ in range(500):
                        if current.snapshot()["required_file_availability"] == "available":
                            break
                        await asyncio.sleep(.01)
                    self.assertEqual(current.snapshot()["required_file_availability"], "available")
                    blocked[0] = True
                    await spot_api._write_spot_observation_fact_async(observation(3))
                    await asyncio.to_thread(current._queue.join)
                    self.assertEqual(current.snapshot()["spool_pending_count"], 1)
                    original_facts = {path: path.read_bytes() for path in paths}
                    original_spool = {path: path.read_bytes() for path in directories[0].rglob("segment-*.jsonl")}
                    self.assertTrue(original_spool)
                    self.assertFalse(await asyncio.to_thread(current.close, 3))
                    self.assertFalse(await asyncio.to_thread(logger.stop, timeout_sec=3))
                    self.assertTrue(logger._runtime_write_failure_observed)
                    self.assertEqual(len(logger._deferred_observation_closeouts), 1)
                    self.assertFalse(spot_api.get_spot_observation_fact_health()["writes_drained"])
                    self.assertTrue(all(not owner.snapshot()["writer_alive"] for owner in current.owners()))
                    for seq, directory in enumerate(directories, 1):
                        csv_path = next(directory.glob("Factory_Integrated_Log_v2*.csv"))
                        with csv_path.open(encoding="utf-8-sig", newline="") as stream:
                            self.assertEqual([row["spot_observation_key"] for row in csv.DictReader(stream)],
                                             [f"synthetic-A:{seq}"])
                        metadata = json.loads(csv_path.with_suffix(".metadata.json").read_text(encoding="utf-8"))
                        self.assertNotIn("csv_closeout", metadata)
                        self.assertNotIn("spot_observation_fact_manifest", metadata)
                        self.assertFalse(metadata["spot_observation_fact_closeout"]["finalized"])
                    self.assertEqual({path: path.read_bytes() for path in paths}, original_facts)
                    self.assertEqual({path: path.read_bytes() for path in directories[0].rglob("segment-*.jsonl")},
                                     original_spool)
                finally:
                    blocked[0] = False
                    if current is not None:
                        await asyncio.to_thread(current.close, 3)
                    if logger.thread is not None and logger.thread.is_alive():
                        await asyncio.to_thread(logger.stop, timeout_sec=3)

    async def test_closeout_guard_waits_for_then_resumes_destination_transition(self):
        with tempfile.TemporaryDirectory() as tmp, ExitStack() as stack:
            paths = [Path(tmp) / name / "spot_observation_fact.csv" for name in ("A", "B")]
            for name in ("_spot_observation_queue", "_spot_observation_queue_path",
                         "_spot_observation_fact_writer"):
                stack.enter_context(patch.object(spot_api, name, None))
            stack.enter_context(patch.object(spot_api.config, "LOG_PATH", str(paths[0].parent)))
            stack.enter_context(patch.object(spot_api.config, "SPOT_OBSERVATION_FACT_ENABLED", True))
            started, completed = threading.Event(), threading.Event()
            errors = []
            transition = None

            def change_destination():
                try:
                    spot_api.config.LOG_PATH = str(paths[1].parent)
                    started.set()
                    spot_api._get_spot_observation_queue()
                except Exception as exc:
                    errors.append(exc)
                finally:
                    completed.set()

            try:
                await spot_api._write_spot_observation_fact_async(observation(1))
                first = spot_api._spot_observation_queue
                await asyncio.to_thread(first._queue.join)
                self.assertTrue(await asyncio.to_thread(first.close, 3))
                original = paths[0].read_bytes()
                summary = spot_api.get_spot_observation_fact_manifest_summary(fact_path=paths[0])
                with spot_api.spot_observation_fact_closeout_guard(summary) as allowed:
                    self.assertTrue(allowed)
                    transition = threading.Thread(target=change_destination)
                    transition.start()
                    self.assertTrue(await asyncio.to_thread(started.wait, 2))
                    self.assertFalse(await asyncio.to_thread(completed.wait, .1))
                    self.assertIs(spot_api._spot_observation_queue, first)
                self.assertTrue(await asyncio.to_thread(completed.wait, 3))
                await asyncio.to_thread(transition.join, 3)
                self.assertFalse(transition.is_alive())
                self.assertEqual(errors, [])
                current = spot_api._spot_observation_queue
                self.assertIsNot(current, first)
                self.assertTrue(current.enqueue(observation(2)))
                await asyncio.to_thread(current._queue.join)
                self.assertTrue(await asyncio.to_thread(current.close, 3))
                self.assertEqual(paths[0].read_bytes(), original)
                with paths[1].open(encoding="utf-8-sig", newline="") as stream:
                    self.assertEqual([row["spot_observation_key"] for row in csv.DictReader(stream)], ["synthetic-A:2"])
                with spot_api.spot_observation_fact_closeout_guard(summary) as allowed:
                    self.assertFalse(allowed)
            finally:
                if transition is not None:
                    await asyncio.to_thread(transition.join, 3)
                if spot_api._spot_observation_queue is not None:
                    await asyncio.to_thread(spot_api._spot_observation_queue.close, 3)

    async def test_csv_closeout_rejects_replaced_root_with_equal_admission_count(self):
        await self._assert_csv_closeout_rejects_root_change("csv_read")

    async def test_csv_closeout_rejects_root_change_after_metadata_temp_write(self):
        await self._assert_csv_closeout_rejects_root_change("metadata_write")

    async def _assert_csv_closeout_rejects_root_change(self, boundary):
        with tempfile.TemporaryDirectory() as tmp, ExitStack() as stack:
            paths = [Path(tmp) / name / "spot_observation_fact.csv" for name in ("A", "B")]
            owners = []
            try:
                for seq, path in enumerate(paths, 1):
                    owner = SpotObservationQueue(lambda path=path: SpotObservationFactWriter(path),
                                                 destination_path=path, config_generation=1)
                    owners.append(owner)
                    self.assertTrue(owner.enqueue(observation(seq)))
                    await asyncio.to_thread(owner._queue.join)
                    self.assertTrue(await asyncio.to_thread(owner.close, 3))
                self.assertEqual(owners[0].snapshot()["accepted_count"], owners[1].snapshot()["accepted_count"])
                stack.enter_context(patch.object(spot_api, "_spot_observation_queue", owners[0]))
                stack.enter_context(patch.object(spot_api, "_spot_observation_queue_path", paths[0]))
                stack.enter_context(patch.object(spot_api.config, "SPOT_OBSERVATION_FACT_ENABLED", True))
                csv_path = paths[0].parent / "realtime.csv"
                csv_path.write_text("sample_seq,spot_observation_key\n1,synthetic-A:1\n", encoding="utf-8")
                metadata_path = csv_path.with_suffix(".metadata.json")
                metadata_path.write_text("{}", encoding="utf-8")
                logger = CSVLoggerService(require_runtime_manifest_state=True)
                logger._v2_persisted_sample_seq_by_path[str(csv_path)] = 1
                logger._v2_persisted_at_by_path[str(csv_path)] = "2026-09-09T00:00:00Z"
                self.assertEqual(logger.refresh_spot_observation_fact_manifest_for_csv(csv_path), metadata_path)
                self.assertTrue(json.loads(metadata_path.read_text())["csv_closeout"]["finalized"])
                originals = {path: path.read_bytes() for path in (*paths, csv_path)}
                original_open = Path.open
                switched = []

                class SwitchOnClose:
                    def __init__(self, handle):
                        self.handle = handle

                    def __getattr__(self, name):
                        return getattr(self.handle, name)

                    def __enter__(self):
                        return self.handle.__enter__()

                    def __exit__(self, *args):
                        self.close()

                    def close(self):
                        self.handle.close()
                        spot_api._spot_observation_queue = owners[1]
                        spot_api._spot_observation_queue_path = paths[1]
                        switched.append(True)

                def open_file(path, mode="r", *args, **kwargs):
                    handle = original_open(path, mode, *args, **kwargs)
                    target = ((boundary == "csv_read" and path == csv_path and mode in ("r", "rb"))
                              or (boundary == "metadata_write" and mode in ("w", "x", "r+")
                                  and path == metadata_path.with_name(metadata_path.name + ".tmp")))
                    return SwitchOnClose(handle) if target and not switched else handle

                with patch.object(Path, "open", open_file):
                    result = logger.refresh_spot_observation_fact_manifest_for_csv(csv_path)
                self.assertEqual(switched, [True])
                self.assertIsNone(result)
                metadata = json.loads(metadata_path.read_text())
                self.assertNotIn("csv_closeout", metadata)
                self.assertNotIn("spot_observation_fact_manifest", metadata)
                self.assertFalse(metadata["spot_observation_fact_closeout"]["finalized"])
                self.assertEqual({path: path.read_bytes() for path in originals}, originals)
            finally:
                for owner in owners:
                    await asyncio.to_thread(owner.close, 3)

    async def test_final_manifest_preserves_history_across_destination_reuse(self):
        original_open = Path.open
        for changed_during_handoff in (False, True):
            with self.subTest(changed_during_handoff=changed_during_handoff), tempfile.TemporaryDirectory() as tmp:
                paths = [Path(tmp) / name / "spot_observation_fact.csv" for name in ("A", "B")]
                current = None
                try:
                    for seq, path in enumerate(paths, 1):
                        current = SpotObservationQueue(lambda path=path: SpotObservationFactWriter(path),
                            previous_owner=current, destination_path=path, config_generation=seq)
                        self.assertTrue(current.enqueue(observation(seq)))
                        await asyncio.to_thread(current._queue.join)
                        self.assertTrue(await asyncio.to_thread(current.close, 3))
                    current.retire_completed_owners()
                    predecessor = next(owner for owner in current.owners() if owner.destination_path == paths[0])
                    original_prefix = paths[0].read_bytes()

                    def returning_writer():
                        # External change after predecessor verification, before
                        # the replacement writer reads its initial history.
                        if changed_during_handoff:
                            before = paths[0].stat()
                            paths[0].write_bytes(original_prefix.replace(b",500,", b",501,", 1))
                            os.utime(paths[0], ns=(before.st_atime_ns, before.st_mtime_ns))
                        return SpotObservationFactWriter(paths[0])

                    current = SpotObservationQueue(returning_writer, previous_owner=current,
                        destination_path=paths[0], destination_predecessor=predecessor, config_generation=3)
                    self.assertTrue(current.enqueue(observation(3)))
                    await asyncio.to_thread(current._queue.join)
                    self.assertTrue(await asyncio.to_thread(current.close, 3))
                    current.retire_completed_owners()
                    final_bytes = {path: path.read_bytes() for path in paths}
                    latest = current.manifest_summary()
                    self.assertEqual(latest["row_count"], 2)
                    self.assertEqual(latest["sha256"], hashlib.sha256(final_bytes[paths[0]]).hexdigest())
                    with paths[0].open(encoding="utf-8-sig", newline="") as stream:
                        self.assertEqual([row["spot_observation_key"] for row in csv.DictReader(stream)],
                                         ["synthetic-A:1", "synthetic-A:3"])
                    reads = []

                    class ObservedReader:
                        def __init__(self, stream):
                            self.stream = stream

                        def __getattr__(self, name):
                            return getattr(self.stream, name)

                        def __enter__(self):
                            return self

                        def __exit__(self, *args):
                            return self.stream.__exit__(*args)

                        def readinto(self, target):
                            reads.append((len(target), current.snapshot()["processing_payload_bytes"]))
                            return self.stream.readinto(target)

                    def observed_open(path, mode="r", *args, **kwargs):
                        stream = original_open(path, mode, *args, **kwargs)
                        return ObservedReader(stream) if path in paths and mode == "rb" else stream

                    with patch.object(spot_api, "_spot_observation_queue", current), \
                         patch.object(spot_api, "_spot_observation_queue_path", paths[0]), \
                         patch.object(Path, "open", observed_open):
                        if changed_during_handoff:
                            self.assertFalse(final_bytes[paths[0]].startswith(original_prefix))
                            with self.assertRaisesRegex(RuntimeError, "historical.*(bytes|prefix|manifest)"):
                                spot_api.get_spot_observation_fact_manifest_summary(
                                    fact_path=paths[1], allow_offline_rebuild=False)
                        else:
                            self.assertTrue(final_bytes[paths[0]].startswith(original_prefix))
                            summary = spot_api.get_spot_observation_fact_manifest_summary(
                                fact_path=paths[1], allow_offline_rebuild=False)
                            self.assertEqual(summary["sha256"], hashlib.sha256(final_bytes[paths[1]]).hexdigest())
                    self.assertTrue(reads)
                    self.assertTrue(all(charged >= size for size, charged in reads), reads)
                    self.assertEqual(current.snapshot()["budget_pending_bytes"], 0)
                    self.assertEqual({path: path.read_bytes() for path in paths}, final_bytes)
                finally:
                    if current is not None:
                        await asyncio.to_thread(current.close, 3)

    async def test_final_manifest_rejects_changed_unrequested_destination(self):
        with tempfile.TemporaryDirectory() as tmp, ExitStack() as stack:
            paths = [Path(tmp) / name / "spot_observation_fact.csv" for name in ("A", "B")]
            for name in ("_spot_observation_queue", "_spot_observation_queue_path",
                         "_spot_observation_fact_writer"):
                stack.enter_context(patch.object(spot_api, name, None))
            stack.enter_context(patch.object(spot_api.config, "LOG_PATH", str(paths[0].parent)))
            stack.enter_context(patch.object(spot_api.config, "SPOT_OBSERVATION_FACT_ENABLED", True))
            current = None
            try:
                for seq, path in enumerate(paths, 1):
                    spot_api.config.LOG_PATH = str(path.parent)
                    await spot_api._write_spot_observation_fact_async(observation(seq))
                    current = spot_api._spot_observation_queue
                    await asyncio.to_thread(current._queue.join)
                self.assertTrue(await asyncio.to_thread(current.close, 3))
                current.retire_completed_owners()
                original = {path: path.read_bytes() for path in paths}
                summary = spot_api.get_spot_observation_fact_manifest_summary(
                    fact_path=paths[1], allow_offline_rebuild=False)
                self.assertEqual(summary["row_count"], 1)
                self.assertEqual(summary["sha256"], hashlib.sha256(original[paths[1]]).hexdigest())
                before = paths[0].stat()
                changed = original[paths[0]].replace(b",500,", b",501,", 1)
                self.assertNotEqual(changed, original[paths[0]])
                paths[0].write_bytes(changed)
                os.utime(paths[0], ns=(before.st_atime_ns, before.st_mtime_ns))
                with self.assertRaisesRegex(RuntimeError, "captured manifest"):
                    spot_api.get_spot_observation_fact_manifest_summary(
                        fact_path=paths[1], allow_offline_rebuild=False)
                self.assertEqual(paths[0].read_bytes(), changed)
                self.assertEqual(paths[1].read_bytes(), original[paths[1]])
            finally:
                if current is not None:
                    await asyncio.to_thread(current.close, 3)

    async def test_returning_destination_rejects_changed_retired_history(self):
        with tempfile.TemporaryDirectory() as tmp, ExitStack() as stack:
            paths = [Path(tmp) / name / "spot_observation_fact.csv" for name in ("A", "B")]
            for name in ("_spot_observation_queue", "_spot_observation_queue_path",
                         "_spot_observation_fact_writer"):
                stack.enter_context(patch.object(spot_api, name, None))
            stack.enter_context(patch.object(spot_api.config, "LOG_PATH", str(paths[0].parent)))
            stack.enter_context(patch.object(spot_api.config, "SPOT_OBSERVATION_FACT_ENABLED", True))
            current = first = None
            try:
                for seq, path in enumerate(paths, 1):
                    spot_api.config.LOG_PATH = str(path.parent)
                    await spot_api._write_spot_observation_fact_async(observation(seq))
                    current = spot_api._spot_observation_queue
                    await asyncio.to_thread(current._queue.join)
                    if seq == 1:
                        first = current
                await asyncio.to_thread(first._thread.join, 3)
                self.assertFalse(first.snapshot()["writer_alive"])
                current.retire_completed_owners()
                self.assertEqual(len(list(current.active_owners())), 1)
                original = paths[0].read_bytes()
                before = paths[0].stat()
                changed = original.replace(b",500,", b",501,", 1)
                self.assertNotEqual(changed, original)
                paths[0].write_bytes(changed)
                os.utime(paths[0], ns=(before.st_atime_ns, before.st_mtime_ns))
                other_bytes = paths[1].read_bytes()
                spot_api.config.LOG_PATH = str(paths[0].parent)
                current = spot_api._get_spot_observation_queue()
                for _ in range(300):
                    if current.snapshot()["initialization_state"] in {"ready", "failed"}:
                        break
                    await asyncio.sleep(.01)
                self.assertEqual(current.snapshot()["initialization_state"], "failed")
                self.assertTrue(current.snapshot()["initialization_manual_recovery"])
                self.assertIsNone(current._writer)
                self.assertFalse(current.enqueue_detailed(observation(3)).accepted)
                self.assertFalse(await asyncio.to_thread(current.close, 3))
                self.assertEqual(paths[0].read_bytes(), changed)
                self.assertEqual(paths[1].read_bytes(), other_bytes)
                self.assertFalse(spot_api.spot_observation_fact_writes_drained())
            finally:
                if current is not None:
                    await asyncio.to_thread(current.close, 3)

    async def test_verified_manifest_reuses_captured_content_with_detached_containers(self):
        for state, service in ((state, service) for state in ("active", "closed", "retired")
                               for service in ("synthetic-A", "service-온도😀-" * 1000)):
            with self.subTest(state=state, service_length=len(service)), tempfile.TemporaryDirectory() as tmp:
                path = Path(tmp) / "A.csv"
                current = SpotObservationQueue(lambda: SpotObservationFactWriter(path), destination_path=path)
                try:
                    self.assertTrue(current.enqueue({**observation(1), "spot_service_instance_id": service}))
                    await asyncio.wait_for(asyncio.to_thread(current._queue.join), 5)
                    captured = current._summary
                    original = path.read_bytes()
                    if state != "active":
                        self.assertTrue(await asyncio.to_thread(current.close, 3))
                    if state == "retired":
                        other = Path(tmp) / "B.csv"
                        current = SpotObservationQueue(lambda: SpotObservationFactWriter(other),
                                                       previous_owner=current, destination_path=other)
                        self.assertTrue(current.enqueue(observation(2)))
                        await asyncio.wait_for(asyncio.to_thread(current._queue.join), 5)
                        self.assertTrue(await asyncio.to_thread(current.close, 3))
                        current.retire_completed_owners()
                    generation = next(owner for owner in current.owners() if owner.destination_path == path)
                    summary = generation.manifest_summary(realtime_rows=[
                        {"spot_observation_key": f"{service}:1"},
                        {"spot_observation_key": f"{service}:999"}])
                    self.assertEqual(summary["link_coverage"], {
                        "realtime_rows_with_observation_key": 2, "linked_rows": 1,
                        "missing_fact_key_rows": 1, "coverage_pct": 50.0})
                    self.assertEqual(summary["sha256"], hashlib.sha256(original).hexdigest())
                    seen = set()
                    decoded_string_bytes(captured, seen)
                    returned_content = {key: summary[key] for key in captured if key != "link_coverage"}
                    self.assertEqual(decoded_string_bytes(returned_content, seen), 0,
                                     "verified contents must share immutable captured strings")
                    self.assertIsNot(summary["header"], captured["header"])
                    self.assertIsNot(summary["per_service_poll_ranges"], captured["per_service_poll_ranges"])
                    summary["header"].clear()
                    summary["per_service_poll_ranges"][service]["first_poll_seq"] = -1
                    summary["link_coverage"]["linked_rows"] = -1
                    again = generation.manifest_summary(realtime_rows=[{"spot_observation_key": f"{service}:1"}])
                    self.assertEqual(again["header"], captured["header"])
                    self.assertEqual(again["per_service_poll_ranges"][service]["first_poll_seq"], 1)
                    self.assertEqual(again["link_coverage"]["linked_rows"], 1)
                    self.assertEqual(again["link_coverage"]["coverage_pct"], 100.0)
                    self.assertEqual(path.read_bytes(), original)
                finally:
                    await asyncio.to_thread(current.close, 3)

    async def test_closed_generation_manifest_rechecks_actual_bytes(self):
        for retired in (False, True):
            with self.subTest(retired=retired), tempfile.TemporaryDirectory() as tmp:
                path = Path(tmp) / "A.csv"
                current = SpotObservationQueue(lambda: SpotObservationFactWriter(path), destination_path=path)
                try:
                    self.assertTrue(current.enqueue(observation(1)))
                    await asyncio.to_thread(current._queue.join)
                    self.assertTrue(await asyncio.to_thread(current.close, 3))
                    if retired:
                        other = Path(tmp) / "B.csv"
                        current = SpotObservationQueue(lambda: SpotObservationFactWriter(other),
                                                       previous_owner=current, destination_path=other)
                        self.assertTrue(current.enqueue(observation(2)))
                        await asyncio.to_thread(current._queue.join)
                        self.assertTrue(await asyncio.to_thread(current.close, 3))
                        current.retire_completed_owners()
                    generation = next(owner for owner in current.owners() if owner.destination_path == path)
                    original = path.read_bytes()
                    self.assertEqual(generation.manifest_summary()["sha256"], hashlib.sha256(original).hexdigest())
                    before = path.stat()
                    changed = original.replace(b",500,", b",501,", 1)
                    self.assertNotEqual(changed, original)
                    path.write_bytes(changed)
                    os.utime(path, ns=(before.st_atime_ns, before.st_mtime_ns))
                    after = path.stat()
                    self.assertEqual((before.st_dev, before.st_ino, before.st_size, before.st_mtime_ns),
                                     (after.st_dev, after.st_ino, after.st_size, after.st_mtime_ns))
                    with self.assertRaisesRegex(RuntimeError, "captured manifest"):
                        generation.manifest_summary()
                    self.assertEqual(path.read_bytes(), changed)
                finally:
                    await asyncio.to_thread(current.close, 3)

    async def test_logger_path_change_finalizes_previous_destination_metadata(self):
        with tempfile.TemporaryDirectory() as tmp, ExitStack() as stack:
            directories = [Path(tmp) / name for name in ("A", "B")]
            for name in ("_spot_observation_queue", "_spot_observation_queue_path",
                         "_spot_observation_fact_writer"):
                stack.enter_context(patch.object(spot_api, name, None))
            stack.enter_context(patch.object(spot_api.config, "LOG_PATH", str(directories[0])))
            stack.enter_context(patch.object(spot_api.config, "SPOT_OBSERVATION_FACT_ENABLED", True))
            logger = CSVLoggerService(require_runtime_manifest_state=True)
            logger.apply_config(log_path=directories[0], auto_save=True, csv_v1_enabled=False,
                                csv_v2_enabled=True, csv_v2_sidecar_enabled=True,
                                csv_v2_operational_fields_enabled=True, csv_v2_temperature_hardening_enabled=True)
            current = None
            try:
                for seq, directory in enumerate(directories, 1):
                    spot_api.config.LOG_PATH = str(directory)
                    await spot_api._write_spot_observation_fact_async(observation(seq))
                    current = spot_api._spot_observation_queue
                    await asyncio.to_thread(current._queue.join)
                    if seq == 1:
                        logger.start()
                    else:
                        logger.apply_config(log_path=directory)
                    logger.enqueue(FactoryData(Time="2026-09-09T00:00:00Z", Status="Running",
                        spot_service_instance_id="synthetic-A", spot_poll_seq=seq, spot_observation_seq=seq,
                        spot_poll_status="success", spot_last_poll_completed_at="2026-09-09T00:00:00Z"))
                    await self.wait_for_csv_evidence(logger, tmp, seq)
                self.assertEqual(len(logger._deferred_observation_closeouts), 1)
                self.assertFalse(logger._runtime_write_failure_observed)
                original = {directory: (directory / "spot_observation_fact.csv").read_bytes()
                            for directory in directories}
                self.assertTrue(await asyncio.to_thread(current.close, 3))
                current.retire_completed_owners()
                self.assertTrue(await asyncio.to_thread(logger.stop, timeout_sec=3))
                self.assertFalse(logger._deferred_observation_closeouts)
                for seq, directory in enumerate(directories, 1):
                    path = next(directory.glob("Factory_Integrated_Log_v2*.csv"))
                    with path.open(encoding="utf-8-sig", newline="") as stream:
                        self.assertEqual([row["spot_observation_key"] for row in csv.DictReader(stream)],
                                         [f"synthetic-A:{seq}"])
                    metadata = json.loads(path.with_suffix(".metadata.json").read_text(encoding="utf-8"))
                    manifest = metadata["spot_observation_fact_manifest"]
                    self.assertTrue(metadata["csv_closeout"]["finalized"])
                    self.assertEqual(manifest["row_count"], 1)
                    self.assertEqual(manifest["sha256"], hashlib.sha256(original[directory]).hexdigest())
                    self.assertEqual(manifest["write_failure_count"], 0)
                    self.assertEqual(manifest["link_coverage"], {
                        "realtime_rows_with_observation_key": 1, "linked_rows": 1,
                        "missing_fact_key_rows": 0, "coverage_pct": 100.0})
                    self.assertEqual((directory / "spot_observation_fact.csv").read_bytes(), original[directory])
            finally:
                if current is not None:
                    await asyncio.to_thread(current.close, 3)
                if logger.thread is not None and logger.thread.is_alive():
                    await asyncio.to_thread(logger.stop, timeout_sec=3)

    async def test_closed_generation_manifest_rejects_identical_replacement(self):
        for retired in (False, True):
            with self.subTest(retired=retired), tempfile.TemporaryDirectory() as tmp:
                path = Path(tmp) / "A.csv"
                current = SpotObservationQueue(lambda: SpotObservationFactWriter(path), destination_path=path)
                try:
                    self.assertTrue(current.enqueue(observation(1)))
                    await asyncio.to_thread(current._queue.join)
                    self.assertTrue(await asyncio.to_thread(current.close, 3))
                    if retired:
                        other = Path(tmp) / "B.csv"
                        current = SpotObservationQueue(lambda: SpotObservationFactWriter(other),
                                                       previous_owner=current, destination_path=other)
                        self.assertTrue(current.enqueue(observation(2)))
                        await asyncio.to_thread(current._queue.join)
                        self.assertTrue(await asyncio.to_thread(current.close, 3))
                        current.retire_completed_owners()
                    generation = next(owner for owner in current.owners() if owner.destination_path == path)
                    original = path.read_bytes()
                    self.assertEqual(generation.manifest_summary()["sha256"], hashlib.sha256(original).hexdigest())
                    before = path.stat()
                    replacement = Path(tmp) / "replacement.csv"
                    replacement.write_bytes(original)
                    os.utime(replacement, ns=(before.st_atime_ns, before.st_mtime_ns))
                    replacement.replace(path)
                    after = path.stat()
                    self.assertNotEqual((before.st_dev, before.st_ino), (after.st_dev, after.st_ino))
                    self.assertEqual((before.st_size, before.st_mtime_ns), (after.st_size, after.st_mtime_ns))
                    with self.assertRaisesRegex(RuntimeError, "(identity|changed|captured manifest)"):
                        generation.manifest_summary()
                    self.assertEqual(path.read_bytes(), original)
                finally:
                    await asyncio.to_thread(current.close, 3)

    async def test_retired_destination_manifest_preserves_file_and_link_evidence(self):
        with tempfile.TemporaryDirectory() as tmp, ExitStack() as stack:
            paths = [Path(tmp) / name / "spot_observation_fact.csv" for name in ("A", "B")]
            for name in ("_spot_observation_queue", "_spot_observation_queue_path",
                         "_spot_observation_fact_writer"):
                stack.enter_context(patch.object(spot_api, name, None))
            stack.enter_context(patch.object(spot_api.config, "LOG_PATH", str(paths[0].parent)))
            stack.enter_context(patch.object(spot_api.config, "SPOT_OBSERVATION_FACT_ENABLED", True))
            current = None
            try:
                for seq, path in ((1, paths[0]), (2, paths[1]), (3, paths[1])):
                    spot_api.config.LOG_PATH = str(path.parent)
                    await spot_api._write_spot_observation_fact_async(observation(seq))
                    current = spot_api._spot_observation_queue
                    await asyncio.wait_for(asyncio.to_thread(current._queue.join), 5)
                self.assertTrue(await asyncio.to_thread(current.close, 5))
                current.retire_completed_owners()
                self.assertEqual(len(list(current.active_owners())), 1)
                original = paths[0].read_bytes()
                summary = spot_api.get_spot_observation_fact_manifest_summary(
                    fact_path=paths[0], allow_offline_rebuild=False,
                    realtime_rows=[{"spot_observation_key": "synthetic-A:1"},
                                   {"spot_observation_key": "synthetic-A:999"}])
                self.assertEqual(summary["row_count"], 1)
                self.assertEqual(summary["sha256"], hashlib.sha256(original).hexdigest())
                self.assertEqual(summary["link_coverage"], {
                    "realtime_rows_with_observation_key": 2, "linked_rows": 1,
                    "missing_fact_key_rows": 1, "coverage_pct": 50.0})
                # Existing CSV closeout compares this token to the current root.
                self.assertEqual(summary["_persistence_generation"], current.snapshot()["accepted_count"])
                self.assertEqual(paths[0].read_bytes(), original)
                self.assertEqual(len(list(current.active_owners())), 1)
            finally:
                if current is not None:
                    await asyncio.to_thread(current.close, 5)

    async def test_shutdown_during_recovery_handoff_preserves_unresolved_spool(self):
        blocked = [False]
        original_open = Path.open
        with tempfile.TemporaryDirectory() as tmp, ExitStack() as stack:
            test_root = Path(tmp).resolve()
            first_path = test_root / "A" / "spot_observation_fact.csv"
            second_path = test_root / "B" / first_path.name

            def unavailable(path, mode="r", *args, **kwargs):
                if blocked[0] and path == first_path and mode in ("a", "r+b"):
                    raise PermissionError("original fact still unavailable at shutdown")
                return original_open(path, mode, *args, **kwargs)

            stack.enter_context(patch.object(Path, "open", unavailable))
            for name in ("_spot_observation_queue", "_spot_observation_queue_path",
                         "_spot_observation_fact_writer"):
                stack.enter_context(patch.object(spot_api, name, None))
            stack.enter_context(patch.object(spot_api.config, "LOG_PATH", str(first_path.parent)))
            stack.enter_context(patch.object(spot_api.config, "SPOT_OBSERVATION_FACT_ENABLED", True))
            first = current = spot_api._get_spot_observation_queue()
            try:
                for _ in range(500):
                    if first.snapshot()["required_file_availability"] == "available":
                        break
                    await asyncio.sleep(.01)
                self.assertEqual(first.snapshot()["required_file_availability"], "available")
                blocked[0] = True
                await spot_api._write_spot_observation_fact_async(observation(1))
                await asyncio.wait_for(asyncio.to_thread(first._queue.join), 5)
                self.assertEqual(first.snapshot()["spool_pending_count"], 1)
                spool = {p: p.read_bytes() for p in first_path.parent.rglob("segment-*.jsonl")}
                fact_before = first_path.read_bytes()
                spot_api.config.LOG_PATH = str(second_path.parent)
                await spot_api._write_spot_observation_fact_async(observation(2))
                current = spot_api._spot_observation_queue
                await asyncio.wait_for(asyncio.to_thread(current._queue.join), 5)
                spot_api.config.LOG_PATH = str(first_path.parent)
                current = spot_api._get_spot_observation_queue()
                self.assertEqual(current.snapshot()["initialization_state"], "waiting_for_destination")
                self.assertFalse(await asyncio.to_thread(current.close, 5))
                states = [owner.snapshot() for owner in current.owners()]
                self.assertEqual(len(states), 3)
                self.assertTrue(all(not state["writer_alive"] for state in states))
                self.assertEqual(current.snapshot()["initialization_state"], "failed")
                self.assertIsNone(current._writer)
                self.assertEqual(first.snapshot()["spool_pending_count"], 1)
                self.assertEqual(first.snapshot()["spool_pending_bytes"], sum(map(len, spool.values())))
                self.assertEqual(first_path.read_bytes(), fact_before)
                self.assertEqual({p: p.read_bytes() for p in first_path.parent.rglob("segment-*.jsonl")}, spool)
                with second_path.open(encoding="utf-8-sig", newline="") as handle:
                    self.assertEqual([row["spot_poll_seq"] for row in csv.DictReader(handle)], ["2"])
                self.assertFalse(spot_api.get_spot_observation_fact_health()["writes_drained"])
                self.assertFalse(await asyncio.to_thread(current.close, 5))
            finally:
                blocked[0] = False
                await asyncio.to_thread(current.close, 5)

    async def test_returning_destination_preserves_per_path_spool_budget(self):
        from backend.FacilityData import spot_observation_fact as fact_module
        from backend.FacilityData import spot_observation_queue as queue_module

        # One real row plus bounded admission metadata fits, two rows do not.
        budget = len(json.dumps(build_spot_observation_fact(observation(1)),
                                ensure_ascii=False, sort_keys=True, separators=(",", ":")).encode()) + 256
        blocked = set()
        original_open = Path.open
        with tempfile.TemporaryDirectory() as tmp, ExitStack() as stack:
            test_root = Path(tmp).resolve()
            paths = [test_root / name / "spot_observation_fact.csv" for name in ("A", "B")]

            def unavailable(path, mode="r", *args, **kwargs):
                if path in blocked and mode in ("a", "r+b"):
                    raise PermissionError("destination unavailable while spool remains writable")
                return original_open(path, mode, *args, **kwargs)

            async def ready(owner):
                for _ in range(600):
                    if owner.snapshot()["required_file_availability"] == "available":
                        return
                    await asyncio.sleep(.01)
                self.fail(f"destination never became available: {owner.snapshot()}")

            async def write(owner, seq):
                await spot_api._write_spot_observation_fact_async(observation(seq))
                await asyncio.wait_for(asyncio.to_thread(owner._queue.join), 5)

            stack.enter_context(patch.object(Path, "open", unavailable))
            stack.enter_context(patch.object(fact_module, "FACT_SPOOL_PENDING_BYTE_LIMIT", budget))
            stack.enter_context(patch.object(queue_module, "FACT_SPOOL_PENDING_BYTE_LIMIT", budget))
            for name in ("_spot_observation_queue", "_spot_observation_queue_path",
                         "_spot_observation_fact_writer"):
                stack.enter_context(patch.object(spot_api, name, None))
            stack.enter_context(patch.object(spot_api.config, "LOG_PATH", str(paths[0].parent)))
            stack.enter_context(patch.object(spot_api.config, "SPOT_OBSERVATION_FACT_ENABLED", True))
            first = current = spot_api._get_spot_observation_queue()
            try:
                await ready(first)
                blocked.add(paths[0])
                await write(first, 1)
                retained = {p: p.read_bytes() for p in paths[0].parent.rglob("segment-*.jsonl")}
                self.assertEqual(first.snapshot()["spool_pending_count"], 1)
                self.assertLessEqual(sum(map(len, retained.values())), budget)
                await write(first, 2)
                self.assertEqual(first.snapshot()["spool_last_error_code"], "spool_byte_limit")
                self.assertEqual({p: p.read_bytes() for p in retained}, retained)
                spot_api.config.LOG_PATH = str(paths[1].parent)
                second = current = spot_api._get_spot_observation_queue()
                await ready(second)
                blocked.add(paths[1])
                await write(second, 3)
                self.assertEqual(second.snapshot()["spool_pending_count"], 1)
                sizes = [owner.snapshot()["spool_pending_bytes"] for owner in (first, second)]
                self.assertTrue(all(0 < size <= budget for size in sizes))
                self.assertGreater(sum(sizes), budget, "independent destinations borrowed one global disk budget")
                spot_api.config.LOG_PATH = str(paths[0].parent)
                current = spot_api._get_spot_observation_queue()
                self.assertEqual(current.snapshot()["initialization_state"], "waiting_for_destination")
                self.assertIsNone(current._writer)
                result = current.enqueue_detailed(observation(4))
                self.assertEqual((result.status, result.reason), ("REJECTED_UNAVAILABLE", "destination_handoff"))
                self.assertEqual({p: p.read_bytes() for p in retained}, retained)
                samples = spot_api._storage_pressure_samples(lambda: ())
                self.assertEqual(sum(sample.spool_bytes for sample in samples), sum(sizes))
                blocked.clear()
                await ready(current)
                self.assertEqual(first.snapshot()["spool_pending_bytes"], 0)
                self.assertFalse(first.snapshot()["writer_alive"])
                blocked.add(paths[0])
                await write(current, 5)
                self.assertEqual(current.snapshot()["spool_pending_count"], 1)
                self.assertLessEqual(current.snapshot()["spool_pending_bytes"], budget)
                await write(current, 6)
                self.assertEqual(current.snapshot()["spool_last_error_code"], "spool_byte_limit")
                blocked.clear()
                for _ in range(600):
                    if all(owner.snapshot()["spool_pending_count"] == 0 for owner in current.owners()):
                        break
                    await asyncio.sleep(.01)
                self.assertTrue(all(owner.snapshot()["spool_pending_bytes"] == 0 for owner in current.owners()))
                self.assertEqual(sum(sample.spool_bytes for sample in spot_api._storage_pressure_samples(lambda: ())), 0)
                self.assertFalse(await asyncio.to_thread(current.close, 5))
                self.assertFalse(spot_api.get_spot_observation_fact_health()["writes_drained"])
                for path, expected in zip(paths, (["1", "5"], ["3"])):
                    with path.open(encoding="utf-8-sig", newline="") as handle:
                        self.assertEqual([row["spot_poll_seq"] for row in csv.DictReader(handle)], expected)
                self.assertFalse(list(Path(tmp).rglob("segment-*.jsonl")))
            finally:
                blocked.clear()
                await asyncio.to_thread(current.close, 5)

    async def test_stopped_unconfirmed_destinations_remain_in_owner_limit(self):
        with tempfile.TemporaryDirectory() as tmp, ExitStack() as stack:
            paths = [Path(tmp) / str(number) / "spot_observation_fact.csv" for number in range(12)]
            originals = {}
            for path in paths:
                self.assertTrue(SpotObservationFactWriter(path).ensure_initialized())
                originals[path] = path.read_bytes() + b"unterminated observation"
                path.write_bytes(originals[path])
            for name in ("_spot_observation_queue", "_spot_observation_queue_path",
                         "_spot_observation_fact_writer"):
                stack.enter_context(patch.object(spot_api, name, None))
            stack.enter_context(patch.object(spot_api.config, "LOG_PATH", tmp))
            stack.enter_context(patch.object(spot_api.config, "SPOT_OBSERVATION_FACT_ENABLED", True))
            current = None
            try:
                for seq, path in enumerate(paths, 1):
                    spot_api.config.LOG_PATH = str(path.parent)
                    if seq <= 8:
                        current = spot_api._get_spot_observation_queue()
                        await asyncio.to_thread(current._thread.join, 5)
                        self.assertFalse(current.snapshot()["writer_alive"])
                        self.assertTrue(current.snapshot()["initialization_manual_recovery"])
                    await spot_api._write_spot_observation_fact_async(observation(seq))
                    self.assertIs(spot_api._spot_observation_queue, current)
                    self.assertEqual(len(list(current.active_owners())), min(seq, 8),
                                     "stopped unconfirmed owners escaped the destination limit")
                states = [owner.snapshot() for owner in current.owners()]
                self.assertEqual(len(states), 8)
                self.assertEqual(len({state["config_generation"] for state in states}), 8)
                self.assertTrue(all(state["initialization_manual_recovery"] for state in states))
                self.assertTrue(all(not state["writer_alive"] and not state["writes_drained"] for state in states))
                self.assertEqual(sum(state["accepted_count"] for state in states), 0)
                self.assertEqual(sum(state["rejected_count"] for state in states), 8)
                health = spot_api.get_spot_observation_fact_health()
                self.assertEqual(health["persistence"]["destination_rejected_count"], 4)
                self.assertFalse(health["writes_drained"])
                pending_key = health["persistence"]["pending_destination_key"]
                samples = spot_api._storage_pressure_samples(lambda: ())
                self.assertTrue(any(sample.destination_key == pending_key and sample.enabled
                                    and sample.availability == "unknown" for sample in samples))
                self.assertFalse(await asyncio.to_thread(current.close, 5))
                for path in paths:
                    self.assertEqual(path.read_bytes(), originals[path])
                self.assertEqual(set(Path(tmp).rglob("*.*")), set(paths))
            finally:
                if current is not None:
                    await asyncio.to_thread(current.close, 5)

    @unittest.skipUnless(os.name == "nt", "Windows extended-length destination alias")
    async def test_same_destination_alias_waits_for_original_recovery(self):
        blocked = [False]
        denied_writers = set()
        file_open = Path.open
        with tempfile.TemporaryDirectory() as tmp, ExitStack() as stack:
            first = Path(tmp).resolve()
            path = first / "spot_observation_fact.csv"
            extended = Path("//?/" + first.as_posix())

            def unavailable(file_path, mode="r", *args, **kwargs):
                if blocked[0] and file_path.name == path.name and mode in ("a", "r+b"):
                    denied_writers.add(threading.get_ident())
                    raise PermissionError("original destination is recovering")
                return file_open(file_path, mode, *args, **kwargs)

            stack.enter_context(patch.object(Path, "open", unavailable))
            for name in ("_spot_observation_queue", "_spot_observation_queue_path",
                         "_spot_observation_fact_writer"):
                stack.enter_context(patch.object(spot_api, name, None))
            stack.enter_context(patch.object(spot_api.config, "LOG_PATH", str(first)))
            stack.enter_context(patch.object(spot_api.config, "SPOT_OBSERVATION_FACT_ENABLED", True))
            original = current = spot_api._get_spot_observation_queue()
            try:
                for _ in range(500):
                    if original.snapshot()["required_file_availability"] == "available":
                        break
                    await asyncio.sleep(.01)
                self.assertEqual(original.snapshot()["required_file_availability"], "available")
                blocked[0] = True
                await spot_api._write_spot_observation_fact_async(observation(1))
                await asyncio.wait_for(asyncio.to_thread(original._queue.join), 5)
                self.assertEqual(original.snapshot()["spool_pending_count"], 1)
                spot_api.config.LOG_PATH = str(extended)
                current = spot_api._get_spot_observation_queue()
                for _ in range(500):
                    if current.snapshot()["initialization_state"] != "pending":
                        break
                    await asyncio.sleep(.01)
                self.assertEqual(current.snapshot()["initialization_state"], "waiting_for_destination",
                                 "path alias started a second writer before original recovery; "
                                 f"replacement_writer_created={current._writer is not None}; "
                                 f"replacement_attempted_write={current._thread.ident in denied_writers}")
                self.assertNotIn(current._thread.ident, denied_writers)
                result = current.enqueue_detailed(observation(2))
                self.assertEqual((result.status, result.reason), ("REJECTED_UNAVAILABLE", "destination_handoff"))
                blocked[0] = False
                for _ in range(600):
                    if current.snapshot()["initialization_state"] == "ready":
                        break
                    await asyncio.sleep(.01)
                self.assertEqual(current.snapshot()["initialization_state"], "ready")
                self.assertFalse(original.snapshot()["writer_alive"])
                self.assertEqual(original.snapshot()["spool_pending_count"], 0)
                await spot_api._write_spot_observation_fact_async(observation(3))
                await asyncio.wait_for(asyncio.to_thread(current._queue.join), 5)
                self.assertFalse(await asyncio.to_thread(current.close, 5))
                with path.open(encoding="utf-8-sig", newline="") as handle:
                    self.assertEqual([row["spot_poll_seq"] for row in csv.DictReader(handle)], ["1", "3"])
                self.assertGreaterEqual(spot_api.get_spot_observation_fact_health()["write_failure_count"], 2)
            finally:
                blocked[0] = False
                await asyncio.to_thread(current.close, 5)

    async def test_retired_generations_release_runtime_owners_preserving_history(self):
        with tempfile.TemporaryDirectory() as tmp, ExitStack() as stack:
            for name in ("_spot_observation_queue", "_spot_observation_queue_path",
                         "_spot_observation_fact_writer"):
                stack.enter_context(patch.object(spot_api, name, None))
            stack.enter_context(patch.object(spot_api.config, "LOG_PATH", tmp))
            stack.enter_context(patch.object(spot_api.config, "SPOT_OBSERVATION_FACT_ENABLED", True))
            owners, writers, generations = [], [], []
            current = None
            try:
                for seq in range(1, 13):
                    spot_api.config.LOG_PATH = str(Path(tmp) / str(seq))
                    await spot_api._write_spot_observation_fact_async(observation(seq))
                    current = spot_api._get_spot_observation_queue()
                    await asyncio.wait_for(asyncio.to_thread(current._queue.join), 5)
                    owners.append(weakref.ref(current))
                    writers.append(weakref.ref(current._writer))
                    generations.append(current.snapshot()["config_generation"])
                for _ in range(200):
                    if all(ref() is None or not ref().snapshot()["writer_alive"] for ref in owners[:-1]):
                        break
                    await asyncio.sleep(.01)
                # Reconcile completed generations without changing destination.
                self.assertIs(spot_api._get_spot_observation_queue(), current)
                gc.collect()
                self.assertEqual(sum(ref() is not None for ref in owners), 1,
                                 "completed generations retained full runtime owners")
                self.assertEqual(sum(ref() is not None for ref in writers), 1)
                states = [owner.snapshot() for owner in current.owners()]
                self.assertEqual([state["config_generation"] for state in states], list(reversed(generations)))
                self.assertEqual(sum(state["accepted_count"] for state in states), 12)
                self.assertEqual(sum(state["completed_count"] for state in states), 12)
                self.assertTrue(all(state["writes_drained"] for state in states))
                self.assertTrue(spot_api.get_spot_observation_fact_health()["writes_drained"])
                for seq in range(1, 13):
                    with (Path(tmp) / str(seq) / "spot_observation_fact.csv").open(
                            encoding="utf-8-sig", newline="") as handle:
                        self.assertEqual([row["spot_poll_seq"] for row in csv.DictReader(handle)], [str(seq)])
                self.assertTrue(await asyncio.to_thread(current.close, 5))
            finally:
                if current is not None:
                    await asyncio.to_thread(current.close, 5)

    async def test_unavailable_path_changes_bound_workers_and_resume(self):
        blocked = [True]
        file_open = Path.open
        with tempfile.TemporaryDirectory() as tmp, ExitStack() as stack:
            test_root = Path(tmp).resolve()
            paths = [test_root / str(number) / "spot_observation_fact.csv" for number in range(12)]
            for path in paths:
                self.assertTrue(SpotObservationFactWriter(path).ensure_initialized())

            def unavailable(path, mode="r", *args, **kwargs):
                if blocked[0] and path in paths and mode in ("a", "r+b"):
                    raise PermissionError("test destination unavailable")
                return file_open(path, mode, *args, **kwargs)

            stack.enter_context(patch.object(Path, "open", unavailable))
            for name in ("_spot_observation_queue", "_spot_observation_queue_path",
                         "_spot_observation_fact_writer"):
                stack.enter_context(patch.object(spot_api, name, None))
            stack.enter_context(patch.object(spot_api.config, "LOG_PATH", tmp))
            stack.enter_context(patch.object(spot_api.config, "SPOT_OBSERVATION_FACT_ENABLED", True))
            current = None
            try:
                for seq, path in enumerate(paths, 1):
                    spot_api.config.LOG_PATH = str(path.parent)
                    await spot_api._write_spot_observation_fact_async(observation(seq))
                    current = spot_api._spot_observation_queue
                    await asyncio.wait_for(asyncio.to_thread(current._queue.join), 5)
                    self.assertLessEqual(sum(owner.snapshot()["writer_alive"] for owner in current.owners()), 8,
                                         "unavailable destinations created unbounded workers")
                states = [owner.snapshot() for owner in current.owners()]
                self.assertEqual(len(states), 8)
                self.assertEqual(sum(state["spool_pending_count"] for state in states), 8)
                health = spot_api.get_spot_observation_fact_health()
                self.assertEqual(health["persistence"]["destination_rejected_count"], 4)
                pending_key = health["persistence"]["pending_destination_key"]
                self.assertTrue(pending_key)
                samples = spot_api._storage_pressure_samples(lambda: ())
                waiting = [sample for sample in samples if sample.destination_key == pending_key]
                self.assertTrue(any(sample.enabled and sample.availability == "unknown" for sample in waiting))
                blocked[0] = False
                for _ in range(1000):
                    if all(not owner.snapshot()["writer_alive"] for owner in current.owners()):
                        break
                    await asyncio.sleep(.01)
                self.assertTrue(all(not owner.snapshot()["writer_alive"] for owner in current.owners()))
                await spot_api._write_spot_observation_fact_async(observation(13))
                current = spot_api._spot_observation_queue
                await asyncio.wait_for(asyncio.to_thread(current._queue.join), 5)
                self.assertEqual(current.destination_path, paths[-1].resolve())
                self.assertIsNone(current.snapshot()["pending_destination_key"])
                self.assertEqual(current.snapshot()["destination_rejected_count"], 4)
                for seq, path in enumerate(paths, 1):
                    with path.open(encoding="utf-8-sig", newline="") as handle:
                        expected = [str(seq)] if seq <= 8 else ["13"] if seq == 12 else []
                        self.assertEqual([row["spot_poll_seq"] for row in csv.DictReader(handle)], expected)
                self.assertFalse(await asyncio.to_thread(current.close, 5))
                self.assertTrue(all(not owner.snapshot()["writer_alive"] for owner in current.owners()))
            finally:
                blocked[0] = False
                if current is not None:
                    await asyncio.to_thread(current.close, 5)

    async def test_runtime_path_changes_retire_idle_previous_workers(self):
        with tempfile.TemporaryDirectory() as tmp, ExitStack() as stack:
            for name in ("_spot_observation_queue", "_spot_observation_queue_path",
                         "_spot_observation_fact_writer"):
                stack.enter_context(patch.object(spot_api, name, None))
            stack.enter_context(patch.object(spot_api.config, "LOG_PATH", tmp))
            stack.enter_context(patch.object(spot_api.config, "SPOT_OBSERVATION_FACT_ENABLED", True))
            owners = []
            try:
                for seq in range(1, 9):
                    spot_api.config.LOG_PATH = str(Path(tmp) / str(seq))
                    await spot_api._write_spot_observation_fact_async(observation(seq))
                    owner = spot_api._get_spot_observation_queue()
                    owners.append(owner)
                    await asyncio.wait_for(asyncio.to_thread(owner._queue.join), 5)
                for _ in range(100):
                    if all(not owner.snapshot()["writer_alive"] for owner in owners[:-1]):
                        break
                    await asyncio.sleep(.01)
                self.assertEqual(sum(owner.snapshot()["writer_alive"] for owner in owners), 1,
                                 "idle previous destination workers accumulated")
                self.assertTrue(owners[-1].snapshot()["writer_alive"])
                self.assertTrue(spot_api.spot_observation_fact_writes_drained())
                for seq, owner in enumerate(owners, 1):
                    self.assertEqual(owner.snapshot()["accepted_count"], 1)
                    self.assertEqual(owner.snapshot()["completed_count"], 1)
                    with (Path(tmp) / str(seq) / "spot_observation_fact.csv").open(
                            encoding="utf-8-sig", newline="") as handle:
                        self.assertEqual([row["spot_poll_seq"] for row in csv.DictReader(handle)], [str(seq)])
                self.assertTrue(await asyncio.to_thread(owners[-1].close, 5))
            finally:
                if owners:
                    await asyncio.to_thread(owners[-1].close, 5)

    async def test_runtime_return_waits_for_recovery_without_spending_shared_budget(self):
        deny_write = [False]
        original_open = Path.open
        with tempfile.TemporaryDirectory() as tmp, ExitStack() as stack:
            test_root = Path(tmp).resolve()
            first, second = test_root / "first", test_root / "second"
            first_path = first / "spot_observation_fact.csv"

            def unavailable(path, mode="r", *args, **kwargs):
                if path == first_path and mode in ("a", "r+b") and deny_write[0]:
                    raise PermissionError("destination remains unavailable during handoff")
                return original_open(path, mode, *args, **kwargs)

            stack.enter_context(patch.object(Path, "open", unavailable))
            for name in ("_spot_observation_queue", "_spot_observation_queue_path",
                         "_spot_observation_fact_writer"):
                stack.enter_context(patch.object(spot_api, name, None))
            stack.enter_context(patch.object(spot_api.config, "LOG_PATH", str(first)))
            stack.enter_context(patch.object(spot_api.config, "SPOT_OBSERVATION_FACT_ENABLED", True))
            original = current = spot_api._get_spot_observation_queue()
            try:
                for _ in range(500):
                    if original.snapshot()["required_file_availability"] == "available":
                        break
                    await asyncio.sleep(.01)
                self.assertEqual(original.snapshot()["required_file_availability"], "available")
                deny_write[0] = True
                await spot_api._write_spot_observation_fact_async(observation(1))
                await asyncio.wait_for(asyncio.to_thread(original._queue.join), 5)
                failed = original.snapshot()
                self.assertEqual(failed["spool_pending_count"], 1)
                spot_api.config.LOG_PATH = str(second)
                await spot_api._write_spot_observation_fact_async(observation(2))
                current = spot_api._get_spot_observation_queue()
                await asyncio.wait_for(asyncio.to_thread(current._queue.join), 5)
                spot_api.config.LOG_PATH = str(first)
                current = spot_api._get_spot_observation_queue()
                waiting = current.snapshot()
                self.assertEqual(waiting["initialization_state"], "waiting_for_destination")
                self.assertTrue(original.snapshot()["writer_alive"])
                admission = current.enqueue_detailed(observation(3))
                self.assertEqual((admission.status, admission.reason), ("REJECTED_UNAVAILABLE", "destination_handoff"))
                self.assertEqual(current.snapshot()["accepted_count"], 0)
                self.assertEqual(current.snapshot()["pending_source_payload_bytes"], 0)
                self.assertEqual(current.snapshot()["rejected_count"], 1)
                deny_write[0] = False
                for _ in range(600):
                    if current.snapshot()["initialization_state"] == "ready":
                        break
                    await asyncio.sleep(.01)
                self.assertEqual(current.snapshot()["initialization_state"], "ready")
                self.assertFalse(original.snapshot()["writer_alive"])
                self.assertEqual(original.snapshot()["spool_pending_count"], 0)
                self.assertEqual(original.snapshot()["config_generation"], failed["config_generation"])
                self.assertGreater(current.snapshot()["config_generation"], failed["config_generation"])
                await spot_api._write_spot_observation_fact_async(observation(4))
                await asyncio.wait_for(asyncio.to_thread(current._queue.join), 5)
                self.assertEqual(current.snapshot()["write_failure_count"], 0)
                health = spot_api.get_spot_observation_fact_health()
                self.assertGreaterEqual(health["write_failure_count"], failed["write_failure_count"])
                self.assertFalse(health["writes_drained"], "handoff erased the previous failure")
                self.assertFalse(await asyncio.to_thread(current.close, 5))
                self.assertTrue(all(not owner.snapshot()["writer_alive"] for owner in current.owners()))
                for path, expected in ((first_path, ["1", "4"]), (second / first_path.name, ["2"])):
                    with path.open(encoding="utf-8-sig", newline="") as handle:
                        self.assertEqual([row["spot_poll_seq"] for row in csv.DictReader(handle)], expected)
            finally:
                deny_write[0] = False
                await asyncio.to_thread(current.close, 5)

    async def test_runtime_return_to_previous_path_releases_old_owner(self):
        with tempfile.TemporaryDirectory() as tmp, ExitStack() as stack:
            first, second = Path(tmp) / "first", Path(tmp) / "second"
            for name in ("_spot_observation_queue", "_spot_observation_queue_path",
                         "_spot_observation_fact_writer"):
                stack.enter_context(patch.object(spot_api, name, None))
            stack.enter_context(patch.object(spot_api.config, "LOG_PATH", str(first)))
            stack.enter_context(patch.object(spot_api.config, "SPOT_OBSERVATION_FACT_ENABLED", True))
            owners = []
            try:
                for seq, path in enumerate((first, second, first), 1):
                    spot_api.config.LOG_PATH = str(path)
                    await spot_api._write_spot_observation_fact_async(observation(seq))
                    owner = spot_api._get_spot_observation_queue()
                    owners.append(owner)
                    await asyncio.wait_for(asyncio.to_thread(owner._queue.join), 5)
                self.assertFalse(owners[0].snapshot()["writer_alive"],
                                 "previous destination owner still running after return")
                for _ in range(100):
                    if not owners[1].snapshot()["writer_alive"]:
                        break
                    await asyncio.sleep(.01)
                self.assertFalse(owners[1].snapshot()["writer_alive"])
                self.assertTrue(owners[2].snapshot()["writer_alive"])
                generations = [owner.snapshot()["config_generation"] for owner in owners]
                self.assertEqual(generations, sorted(set(generations)))
                self.assertTrue(spot_api.spot_observation_fact_writes_drained())
                self.assertTrue(await asyncio.to_thread(owners[-1].close, 5))
                self.assertTrue(all(not owner.snapshot()["writer_alive"] for owner in owners))
                for root, expected in ((first, ["1", "3"]), (second, ["2"])):
                    with (root / "spot_observation_fact.csv").open(encoding="utf-8-sig", newline="") as handle:
                        self.assertEqual([row["spot_poll_seq"] for row in csv.DictReader(handle)], expected)
            finally:
                if owners:
                    await asyncio.to_thread(owners[-1].close, 5)

    async def test_pressure_samples_preserve_previous_destination_until_recovery(self):
        deny_append = [False]
        original_open = Path.open
        with tempfile.TemporaryDirectory() as tmp, ExitStack() as stack:
            test_root = Path(tmp).resolve()
            first, second = test_root / "first", test_root / "second"
            first_path = first / "spot_observation_fact.csv"

            def failing_open(path, mode="r", *args, **kwargs):
                if path == first_path and mode in ("a", "r+b") and deny_append[0]:
                    raise PermissionError("previous destination cannot write")
                return original_open(path, mode, *args, **kwargs)

            stack.enter_context(patch.object(Path, "open", failing_open))
            for name in ("_spot_observation_queue", "_spot_observation_queue_path",
                         "_spot_observation_fact_writer"):
                stack.enter_context(patch.object(spot_api, name, None))
            stack.enter_context(patch.object(spot_api.config, "LOG_PATH", str(first)))
            stack.enter_context(patch.object(spot_api.config, "SPOT_OBSERVATION_FACT_ENABLED", True))
            previous = current = spot_api._get_spot_observation_queue()

            async def wait_state(owner, key, expected):
                for _ in range(500):
                    if owner.snapshot()[key] == expected:
                        return
                    await asyncio.sleep(.01)
                self.assertEqual(owner.snapshot()[key], expected)

            def temperature_samples():
                return tuple(sample for sample in spot_api._storage_pressure_samples(lambda: ())
                             if sample.sink_id in ("temperature_fact", "temperature_spool"))

            try:
                await wait_state(previous, "required_file_availability", "available")
                deny_append[0] = True
                await spot_api._write_spot_observation_fact_async(observation(1))
                await asyncio.wait_for(asyncio.to_thread(previous._queue.join), 5)
                await wait_state(previous, "required_file_availability", "blocked")
                self.assertEqual(previous.snapshot()["spool_pending_count"], 1)
                spot_api.config.LOG_PATH = str(second)
                await spot_api._write_spot_observation_fact_async(observation(2))
                current = spot_api._get_spot_observation_queue()
                await asyncio.wait_for(asyncio.to_thread(current._queue.join), 5)
                await wait_state(current, "required_file_availability", "available")
                samples = temperature_samples()
                facts = {sample.config_generation: sample for sample in samples if sample.sink_id == "temperature_fact"}
                old_generation = previous.snapshot()["config_generation"]
                new_generation = current.snapshot()["config_generation"]
                self.assertIn(old_generation, facts, "previous destination is absent from pressure samples")
                self.assertEqual(facts[old_generation].availability, "blocked")
                self.assertEqual(facts[new_generation].availability, "available")
                controller = StoragePressureController()
                decision = controller.evaluate(samples, now_monotonic=time.monotonic())
                self.assertEqual(decision.state, "PERSISTENCE_BLOCKED")
                self.assertEqual(decision.pending_recovery, 1)
                spot_api.config.SPOT_OBSERVATION_FACT_ENABLED = False
                disabled = StoragePressureController().evaluate(temperature_samples(), now_monotonic=time.monotonic())
                self.assertEqual(disabled.state, "PERSISTENCE_BLOCKED", "disabling erased admitted recovery")
                deny_append[0] = False
                await wait_state(previous, "spool_pending_count", 0)
                await wait_state(previous, "required_file_availability", "available")
                spot_api.config.SPOT_OBSERVATION_FACT_ENABLED = True
                recovery_decisions = []
                for _ in range(3):
                    # Owners also publish live probe stages. Advancing only the
                    # controller clock would falsely age an in-flight probe.
                    await asyncio.sleep(1.01)
                    recovered_samples = temperature_samples()
                    decision = controller.evaluate(recovered_samples, now_monotonic=time.monotonic())
                    recovery_decisions.append((decision, recovered_samples))
                self.assertEqual(decision.state, "NORMAL",
                                 f"historical failure prevented current availability recovery: {recovery_decisions}")
                self.assertGreaterEqual(spot_api.get_spot_observation_fact_health()["write_failure_count"], 1)
                for path, expected in ((first_path, ["1"]), (second / first_path.name, ["2"])):
                    with path.open(encoding="utf-8-sig", newline="") as handle:
                        self.assertEqual([row["spot_poll_seq"] for row in csv.DictReader(handle)], expected)
            finally:
                deny_append[0] = False
                await asyncio.to_thread(current.close, 5)
                self.assertFalse(previous.snapshot()["writer_alive"])
                self.assertFalse(current.snapshot()["writer_alive"])

    async def test_path_generations_share_serialization_payload_budget(self):
        started, release = threading.Event(), threading.Event()
        hold_append = [False]
        original_open = Path.open
        with tempfile.TemporaryDirectory() as tmp, ExitStack() as stack:
            test_root = Path(tmp).resolve()
            first, second = test_root / "first", test_root / "second"
            path = first / "spot_observation_fact.csv"

            def delayed_open(target, mode="r", *args, **kwargs):
                if target == path and mode == "a" and hold_append[0]:
                    started.set()
                    if not release.wait(15):
                        raise TimeoutError("test did not release payload-owning append")
                return original_open(target, mode, *args, **kwargs)

            stack.enter_context(patch.object(Path, "open", delayed_open))
            for name in ("_spot_observation_queue", "_spot_observation_queue_path",
                         "_spot_observation_fact_writer"):
                stack.enter_context(patch.object(spot_api, name, None))
            stack.enter_context(patch.object(spot_api.config, "LOG_PATH", str(first)))
            stack.enter_context(patch.object(spot_api.config, "SPOT_OBSERVATION_FACT_ENABLED", True))
            previous = current = spot_api._get_spot_observation_queue()
            try:
                for _ in range(200):
                    if previous.snapshot()["initialization_state"] == "ready":
                        break
                    await asyncio.sleep(.01)
                self.assertEqual(previous.snapshot()["initialization_state"], "ready")
                hold_append[0] = True
                first_input = observation(1)
                first_input["source_payload_for_budget"] = "a" * (5 * 1024**2)
                await spot_api._write_spot_observation_fact_async(first_input)
                self.assertTrue(await asyncio.to_thread(started.wait, 3))
                retained = previous.snapshot()
                self.assertGreater(retained["pending_payload_bytes"], 10 * 1024**2)
                self.assertEqual(retained["pending_write_count"], 1)
                spot_api.config.LOG_PATH = str(second)
                second_input = observation(2)
                second_input["source_payload_for_budget"] = "b" * (5 * 1024**2)
                await spot_api._write_spot_observation_fact_async(second_input)
                current = spot_api._get_spot_observation_queue()
                self.assertIsNot(current, previous)
                self.assertEqual(current.snapshot()["accepted_count"], 0,
                                 "destination change granted another payload-byte budget")
                self.assertEqual(current.snapshot()["last_error_code"], "pending_byte_limit")
                self.assertEqual(current.snapshot()["pending_source_payload_bytes"], 0)
                release.set()
                await asyncio.wait_for(asyncio.to_thread(previous._queue.join), 5)
                second_input.update(spot_poll_seq=3, spot_observation_seq=3)
                await spot_api._write_spot_observation_fact_async(second_input)
                await asyncio.wait_for(asyncio.to_thread(current._queue.join), 5)
                self.assertEqual(current.snapshot()["accepted_count"], 1,
                                 "released bytes were not reusable at the new destination")
                for owner in (previous, current):
                    self.assertEqual(owner.snapshot()["pending_payload_bytes"], 0)
                    self.assertEqual(owner.snapshot()["write_failure_count"], 0)
                for target, expected in ((path, ["1"]), (second / path.name, ["3"])):
                    with target.open(encoding="utf-8-sig", newline="") as handle:
                        self.assertEqual([row["spot_poll_seq"] for row in csv.DictReader(handle)], expected)
            finally:
                release.set()
                await asyncio.to_thread(current.close, 5)
                self.assertFalse(previous.snapshot()["writer_alive"])
                self.assertFalse(current.snapshot()["writer_alive"])

    async def test_path_generations_share_pending_admission_limit(self):
        started, release = threading.Event(), threading.Event()
        hold_append = [False]
        original_open = Path.open
        with tempfile.TemporaryDirectory() as tmp, ExitStack() as stack:
            first, second = Path(tmp) / "first", Path(tmp) / "second"
            path = first / "spot_observation_fact.csv"

            def delayed_open(target, mode="r", *args, **kwargs):
                if target == path and mode == "a" and hold_append[0]:
                    started.set()
                    if not release.wait(10):
                        raise TimeoutError("test did not release first destination append")
                return original_open(target, mode, *args, **kwargs)

            stack.enter_context(patch.object(Path, "open", delayed_open))
            previous = current = SpotObservationQueue(
                lambda: SpotObservationFactWriter(path), capacity=1, config_generation=1,
                configured_path=path)
            for name, value in {"_spot_observation_queue": previous,
                                "_spot_observation_queue_path": path,
                                "_spot_observation_fact_writer": None}.items():
                stack.enter_context(patch.object(spot_api, name, value))
            stack.enter_context(patch.object(spot_api.config, "LOG_PATH", str(first)))
            stack.enter_context(patch.object(spot_api.config, "SPOT_OBSERVATION_FACT_ENABLED", True))
            try:
                for _ in range(200):
                    if previous.snapshot()["initialization_state"] == "ready":
                        break
                    await asyncio.sleep(.01)
                self.assertEqual(previous.snapshot()["initialization_state"], "ready")
                hold_append[0] = True
                await spot_api._write_spot_observation_fact_async(observation(1))
                self.assertTrue(await asyncio.to_thread(started.wait, 2))
                self.assertEqual(previous.snapshot()["pending_write_count"], 1)
                spot_api.config.LOG_PATH = str(second)
                await spot_api._write_spot_observation_fact_async(observation(2))
                current = spot_api._get_spot_observation_queue()
                self.assertIsNot(current, previous)
                self.assertEqual(current.snapshot()["accepted_count"], 0,
                                 "destination change granted another pending-item budget")
                self.assertEqual(current.snapshot()["rejected_count"], 1)
                self.assertEqual(current.snapshot()["last_error_code"], "pending_item_limit")
                release.set()
                await asyncio.wait_for(asyncio.to_thread(previous._queue.join), 5)
                await spot_api._write_spot_observation_fact_async(observation(3))
                await asyncio.wait_for(asyncio.to_thread(current._queue.join), 5)
                self.assertEqual(current.snapshot()["accepted_count"], 1,
                                 "new destination did not regain the released shared capacity")
                for target, expected in ((path, ["1"]), (second / path.name, ["3"])):
                    with target.open(encoding="utf-8-sig", newline="") as handle:
                        self.assertEqual([row["spot_poll_seq"] for row in csv.DictReader(handle)], expected)
            finally:
                release.set()
                await asyncio.to_thread(current.close, 3)
                self.assertFalse(previous.snapshot()["writer_alive"])
                self.assertFalse(current.snapshot()["writer_alive"])

    async def test_runtime_path_reactivation_preserves_previous_failure(self):
        deny_append = [False]
        original_open = Path.open
        with tempfile.TemporaryDirectory() as tmp, ExitStack() as stack:
            test_root = Path(tmp).resolve()
            first, second = test_root / "first", test_root / "second"
            first_path = first / "spot_observation_fact.csv"

            def failing_open(path, mode="r", *args, **kwargs):
                if path == first_path and mode == "a" and deny_append[0]:
                    raise OSError("old destination cannot append")
                return original_open(path, mode, *args, **kwargs)

            stack.enter_context(patch.object(Path, "open", failing_open))
            for name in ("_spot_observation_queue", "_spot_observation_queue_path",
                         "_spot_observation_fact_writer"):
                stack.enter_context(patch.object(spot_api, name, None))
            stack.enter_context(patch.object(spot_api.config, "LOG_PATH", str(first)))
            stack.enter_context(patch.object(spot_api.config, "SPOT_OBSERVATION_FACT_ENABLED", True))
            previous = current = spot_api._get_spot_observation_queue()
            try:
                for _ in range(200):
                    if previous.snapshot()["initialization_state"] == "ready":
                        break
                    await asyncio.sleep(.01)
                self.assertEqual(previous.snapshot()["initialization_state"], "ready")
                deny_append[0] = True
                await spot_api._write_spot_observation_fact_async(observation(1))
                await asyncio.wait_for(asyncio.to_thread(previous._queue.join), 5)
                failed = previous.snapshot()
                self.assertGreater(failed["write_failure_count"], 0)
                self.assertEqual(failed["spool_pending_count"], 1)
                spot_api.config.SPOT_OBSERVATION_FACT_ENABLED = False
                spot_api.config.LOG_PATH = str(second)
                await spot_api._write_spot_observation_fact_async(observation(2))
                self.assertIs(spot_api._get_spot_observation_queue(), previous)
                self.assertEqual(previous.snapshot()["accepted_count"], 1)
                spot_api.config.SPOT_OBSERVATION_FACT_ENABLED = True
                await spot_api._write_spot_observation_fact_async(observation(3))
                current = spot_api._get_spot_observation_queue()
                await asyncio.wait_for(asyncio.to_thread(current._queue.join), 5)
                self.assertIsNot(current, previous)
                self.assertEqual(current.snapshot()["write_failure_count"], 0)
                health = spot_api.get_spot_observation_fact_health()
                self.assertGreaterEqual(health["write_failure_count"], failed["write_failure_count"],
                                        "old destination failure disappeared after reactivation")
                self.assertEqual(health["spool_pending_count"], 1)
                self.assertFalse(health["writes_drained"])
                self.assertEqual(previous.snapshot()["config_generation"], failed["config_generation"])
                self.assertGreater(current.snapshot()["config_generation"], failed["config_generation"])
                deny_append[0] = False
                for _ in range(500):
                    if previous.snapshot()["spool_pending_count"] == 0:
                        break
                    await asyncio.sleep(.01)
                self.assertEqual(previous.snapshot()["spool_pending_count"], 0,
                                 "previous destination stopped recovering without new arrivals")
                for path, expected in ((first_path, ["1"]), (second / first_path.name, ["3"])):
                    with path.open(encoding="utf-8-sig", newline="") as handle:
                        self.assertEqual([row["spot_poll_seq"] for row in csv.DictReader(handle)], expected)
                recovered = spot_api.get_spot_observation_fact_health()
                self.assertGreaterEqual(recovered["write_failure_count"], failed["write_failure_count"])
                self.assertEqual(recovered["spool_pending_count"], 0)
                self.assertFalse(recovered["writes_drained"], "recovery erased the historical failure")
            finally:
                deny_append[0] = False
                await asyncio.to_thread(current.close, 3)
                self.assertFalse(previous.snapshot()["writer_alive"])
                self.assertFalse(current.snapshot()["writer_alive"])

    async def test_runtime_fact_path_change_routes_new_admissions(self):
        with tempfile.TemporaryDirectory() as tmp, ExitStack() as stack:
            first, second = Path(tmp) / "first", Path(tmp) / "second"
            for name in ("_spot_observation_queue", "_spot_observation_queue_path",
                         "_spot_observation_fact_writer"):
                stack.enter_context(patch.object(spot_api, name, None))
            stack.enter_context(patch.object(spot_api.config, "LOG_PATH", str(first)))
            stack.enter_context(patch.object(spot_api.config, "SPOT_OBSERVATION_FACT_ENABLED", True))
            owners = []
            try:
                await spot_api._write_spot_observation_fact_async(observation(1))
                original_owner = spot_api._get_spot_observation_queue()
                owners.append(original_owner)
                await asyncio.wait_for(asyncio.to_thread(original_owner._queue.join), 5)
                generation = original_owner.snapshot()["config_generation"]
                spot_api.config.LOG_PATH = str(second)
                await spot_api._write_spot_observation_fact_async(observation(2))
                current_owner = spot_api._get_spot_observation_queue()
                if current_owner not in owners:
                    owners.append(current_owner)
                await asyncio.wait_for(asyncio.to_thread(current_owner._queue.join), 5)
            finally:
                for owner in owners:
                    self.assertTrue(await asyncio.to_thread(owner.close, 3))
            with (first / "spot_observation_fact.csv").open(encoding="utf-8-sig", newline="") as handle:
                self.assertEqual([row["spot_poll_seq"] for row in csv.DictReader(handle)], ["1"],
                                 "new admission remained at the previous destination")
            with (second / "spot_observation_fact.csv").open(encoding="utf-8-sig", newline="") as handle:
                self.assertEqual([row["spot_poll_seq"] for row in csv.DictReader(handle)], ["2"])
            self.assertGreater(current_owner.snapshot()["config_generation"], generation)

    async def test_runtime_fact_owner_keeps_generation_and_path_after_config_change(self):
        started, release = threading.Event(), threading.Event()
        hold_append = [False]
        original_open = Path.open
        with tempfile.TemporaryDirectory() as tmp, ExitStack() as stack:
            test_root = Path(tmp).resolve()
            root, later = test_root / 'original', test_root / 'later'
            path = root / 'spot_observation_fact.csv'

            def delayed_open(target, mode='r', *args, **kwargs):
                if target == path and mode == 'a' and hold_append[0]:
                    started.set()
                    if not release.wait(10):
                        raise TimeoutError('test did not release original fact append')
                return original_open(target, mode, *args, **kwargs)

            stack.enter_context(patch.object(Path, 'open', delayed_open))
            for name in ('_spot_observation_queue', '_spot_observation_queue_path',
                         '_spot_observation_fact_writer'):
                stack.enter_context(patch.object(spot_api, name, None))
            stack.enter_context(patch.object(spot_api.config, 'LOG_PATH', str(root)))
            stack.enter_context(patch.object(spot_api.config, 'SPOT_OBSERVATION_FACT_ENABLED', True))
            owner = spot_api._get_spot_observation_queue()
            try:
                for _ in range(200):
                    if owner.snapshot()['required_file_availability'] == 'available':
                        break
                    await asyncio.sleep(.01)
                self.assertEqual(owner.snapshot()['required_file_availability'], 'available')
                hold_append[0] = True
                await spot_api._write_spot_observation_fact_async(observation(1))
                self.assertTrue(await asyncio.to_thread(started.wait, 2))
                samples = owner.storage_pressure_samples()
                generation = samples[0].config_generation
                self.assertIsInstance(generation, int, 'runtime fact owner has no bound configuration generation')
                self.assertGreaterEqual(generation, 0)
                destinations = {sample.sink_id: sample.destination_key for sample in samples}
                admitted_at = owner.snapshot()['oldest_pending_monotonic']
                spot_api.config.LOG_PATH = str(later)
                spot_api.config.SPOT_OBSERVATION_FACT_ENABLED = False
                self.assertIs(spot_api._get_spot_observation_queue(), owner)
                with patch.object(Path, 'stat', side_effect=AssertionError('sample performed file I/O')):
                    previous = owner.storage_pressure_samples(enabled=False)
                self.assertEqual({sample.config_generation for sample in previous}, {generation})
                self.assertEqual({sample.sink_id: sample.destination_key for sample in previous}, destinations)
                decision = StoragePressureController().evaluate(previous, now_monotonic=admitted_at + 3.0)
                self.assertEqual(decision.state, 'PRESSURED', f'{decision!r}; samples={previous!r}')
                self.assertIn('stage_overdue', decision.reasons)
                self.assertEqual(owner.snapshot()['pending_write_count'], 1)
            finally:
                release.set()
                self.assertTrue(await asyncio.to_thread(owner.close, 3))
            with path.open(encoding='utf-8', newline='') as handle:
                self.assertEqual([row['spot_poll_seq'] for row in csv.DictReader(handle)], ['1'])
            self.assertFalse(later.exists(), 'an admitted fact followed the later disabled configuration')

    @unittest.skipUnless(os.name == 'nt', 'Windows extended-length path alias')
    async def test_runtime_fact_manifest_accepts_windows_path_alias(self):
        with tempfile.TemporaryDirectory() as tmp, ExitStack() as stack:
            root = Path(tmp).resolve()
            path = root / 'spot_observation_fact.csv'
            extended = Path('\\\\?\\' + str(root))
            for name, value in {'_spot_observation_queue': None,
                                '_spot_observation_queue_path': None,
                                '_spot_observation_fact_writer': None}.items():
                stack.enter_context(patch.object(spot_api, name, value))
            stack.enter_context(patch.object(spot_api.config, 'LOG_PATH', str(extended)))
            owner = spot_api._get_spot_observation_queue()
            try:
                self.assertTrue(owner.enqueue(observation()))
                await asyncio.to_thread(owner._queue.join)
                self.assertEqual(owner.snapshot()['completed_count'], 1)
                self.assertTrue(spot_api.ensure_spot_observation_fact_initialized(
                    fact_path=path, allow_offline_rebuild=False))
                manifest = spot_api.get_spot_observation_fact_manifest_summary(
                    fact_path=path, allow_offline_rebuild=False)
                self.assertEqual(manifest['row_count'], 1)
                self.assertEqual(manifest['sha256'], hashlib.sha256(path.read_bytes()).hexdigest())
                other = root / 'other' / path.name
                other.parent.mkdir()
                os.link(path, other)
                for candidate in (other, root / 'missing' / path.name):
                    with self.assertRaisesRegex(RuntimeError, 'different initialization path'):
                        spot_api.ensure_spot_observation_fact_initialized(
                            fact_path=candidate, allow_offline_rebuild=False)
                    with self.assertRaisesRegex(RuntimeError, 'does not match manifest path'):
                        spot_api.get_spot_observation_fact_manifest_summary(
                            fact_path=candidate, allow_offline_rebuild=False)
                self.assertTrue(other.samefile(path))
                self.assertFalse((root / 'missing').exists())
            finally:
                self.assertTrue(await asyncio.to_thread(owner.close, 3))

    @unittest.skipUnless(os.name == 'nt', 'Windows extended-length path alias')
    async def test_runtime_fact_path_alias_retains_initialization_pending(self):
        started, release = threading.Event(), threading.Event()
        with tempfile.TemporaryDirectory() as tmp, ExitStack() as stack:
            root = Path(tmp).resolve() / 'new' / 'nested'
            path = root / 'spot_observation_fact.csv'
            original_mkdir = Path.mkdir

            def delayed_mkdir(directory, *args, **kwargs):
                if directory.name == 'nested':
                    started.set()
                    if not release.wait(5):
                        raise TimeoutError('test did not release directory creation')
                return original_mkdir(directory, *args, **kwargs)

            stack.enter_context(patch.object(Path, 'mkdir', delayed_mkdir))
            for name, value in {'_spot_observation_queue': None,
                                '_spot_observation_queue_path': None,
                                '_spot_observation_fact_writer': None}.items():
                stack.enter_context(patch.object(spot_api, name, value))
            stack.enter_context(patch.object(spot_api.config, 'LOG_PATH', '\\\\?\\' + str(root)))
            owner = spot_api._get_spot_observation_queue()
            try:
                self.assertTrue(await asyncio.to_thread(started.wait, 2))
                self.assertFalse(root.exists())
                with self.assertRaises(FactPersistencePending):
                    spot_api.ensure_spot_observation_fact_initialized(
                        fact_path=path, allow_offline_rebuild=False)
                with self.assertRaises(FactPersistencePending):
                    spot_api.get_spot_observation_fact_manifest_summary(
                        fact_path=path, allow_offline_rebuild=False)
                self.assertTrue(owner.enqueue(observation()))
                release.set()
                await asyncio.to_thread(owner._queue.join)
                self.assertTrue(spot_api.ensure_spot_observation_fact_initialized(
                    fact_path=path, allow_offline_rebuild=False))
                with patch.object(Path, 'samefile', side_effect=PermissionError('identity denied')):
                    with self.assertRaisesRegex(RuntimeError, 'different initialization path'):
                        spot_api.ensure_spot_observation_fact_initialized(
                            fact_path=path, allow_offline_rebuild=False)
            finally:
                release.set()
                self.assertTrue(await asyncio.to_thread(owner.close, 3))

    async def wait_for_csv_evidence(self, logger, root, expected, *, timeout_sec=3):
        deadline = time.monotonic() + timeout_sec
        while time.monotonic() < deadline:
            records = [json.loads(line) for path in Path(root).rglob("*.trace.jsonl")
                       for line in path.read_text(encoding="utf-8").splitlines()[1:]]
            rows = [record for record in records if record["kind"] == "csv_row_data"]
            if len(rows) == expected and logger.get_runtime_state()["pending_event_count"] == 0:
                for record in rows:
                    raw = Path(record["file_path"]).read_bytes()
                    offset, length = record["row_byte_offset"], record["row_byte_length"]
                    self.assertEqual(hashlib.sha256(raw[offset:offset + length]).hexdigest(),
                                     record["output_bytes_sha256"])
                return rows
            await asyncio.sleep(.01)
        self.fail("CSV rows and their committed evidence did not complete within the fixture deadline")

    async def test_rejected_poll_keeps_display_and_identity(self):
        started, release = threading.Event(), threading.Event()
        with tempfile.TemporaryDirectory() as tmp, ExitStack() as stack:
            path = Path(tmp).resolve() / "spot_observation_fact.csv"

            def create_writer():
                started.set()
                if not release.wait(5):
                    raise TimeoutError("test did not release initialization")
                return SpotObservationFactWriter(path)

            owner = SpotObservationQueue(create_writer, capacity=1)
            for name, value in {"LOG_PATH": str(path.parent), "SPOT_OBSERVATION_FACT_ENABLED": True,
                                "SPOT_URL": "http://spot.test/output"}.items():
                stack.enter_context(patch.object(spot_api.config, name, value))
            for name, value in {"_spot_observation_queue": owner, "_spot_observation_queue_path": path.resolve(),
                                "_spot_poll_seq": 0, "_spot_observation_seq": 0,
                                "_spot_temperature_snapshot": None, "_spot_http_transport": None,
                                "_spot_http_transport_enforcement_required": False,
                                "_spot_http_transport_shutdown_started": False}.items():
                stack.enter_context(patch.object(spot_api, name, value))
            submission = owner.submit_detailed
            submitted = []

            def track_submission(*args, **kwargs):
                future = submission(*args, **kwargs)
                submitted.append(future)
                return future

            stack.enter_context(patch.object(owner, "submit_detailed", side_effect=track_submission))
            responses = iter(["501", "502"])
            try:
                self.assertTrue(await asyncio.to_thread(started.wait, 2))
                async with httpx.AsyncClient(transport=httpx.MockTransport(lambda request:
                    httpx.Response(200, text=next(responses), request=request))) as client:
                    await spot_api._refresh_spot_temperature(client)
                    self.assertEqual(len(submitted), 1)
                    first = await asyncio.wait_for(asyncio.wrap_future(submitted[0]), timeout=3)
                    self.assertTrue(first.accepted)
                    with self.assertLogs(spot_api._logger, "ERROR") as logs:
                        await spot_api._refresh_spot_temperature(client)
                snapshot = spot_api._spot_temperature_snapshot
                self.assertEqual(snapshot["spot_poll_seq"], 2)
                self.assertEqual(snapshot["spot_raw_value_text"], "502")
                record = logs.records[-1]
                self.assertEqual(getattr(record, "admission_status", None), "REJECTED_FULL")
                self.assertEqual(record.admission_reason, "queue_full")
                self.assertEqual(record.observation_key,
                                 f'{snapshot["spot_service_instance_id"]}:2')
                self.assertEqual(owner.snapshot()["accepted_count"], 1)
                self.assertEqual(owner.snapshot()["rejected_count"], 1)
            finally:
                release.set()
                await asyncio.to_thread(owner.close, 3)
            with path.open(encoding="utf-8-sig", newline="") as handle:
                rows = list(csv.DictReader(handle))
            self.assertEqual([row["spot_poll_seq"] for row in rows], ["1"])

    async def test_logger_loop_daily_rollover_and_stop_propagate_deferred_failure(self):
        for successful in [True, False]:
            with self.subTest(successful=successful), tempfile.TemporaryDirectory() as tmp, ExitStack() as stack:
                fact_path = Path(tmp) / "spot_observation_fact.csv"
                owner = SpotObservationQueue(lambda: SpotObservationFactWriter(fact_path))
                for name, value in {"_spot_observation_queue": owner, "_spot_observation_queue_path": fact_path.resolve()}.items():
                    stack.enter_context(patch.object(spot_api, name, value))
                stack.enter_context(patch.object(spot_api.config, "SPOT_OBSERVATION_FACT_ENABLED", True))
                stack.enter_context(patch.object(spot_api.config, "LOG_PATH", tmp))
                owner.enqueue(observation())
                await asyncio.to_thread(owner._queue.join)
                logger = CSVLoggerService(require_runtime_manifest_state=True)
                logger.apply_config(log_path=Path(tmp), auto_save=True, csv_v1_enabled=False, csv_v2_enabled=True,
                    csv_v2_operational_fields_enabled=True, csv_v2_temperature_hardening_enabled=True)
                logger.start()
                try:
                    for day in [9, 10]:
                        logger.enqueue(FactoryData(Time=f"2026-09-{day:02d}T00:00:00Z", Status="Running"))
                    evidence = await self.wait_for_csv_evidence(logger, tmp, 2, timeout_sec=6)
                    self.assertEqual({record["producer_seq"] for record in evidence}, {1, 2})
                    self.assertEqual(len({record["file_path"] for record in evidence}), 2)
                    persisted = []
                    for path in Path(tmp).glob("Factory_Integrated_Log_v2*.csv"):
                        with path.open(encoding="utf-8-sig", newline="") as handle:
                            persisted.extend(csv.DictReader(handle))
                    self.assertEqual(sorted(int(row["sample_seq"]) for row in persisted), [1, 2])
                    self.assertEqual(len(logger._deferred_observation_closeouts), 1)
                    self.assertFalse(logger._runtime_write_failure_observed)
                    first = next(iter(logger._deferred_observation_closeouts))
                    if not successful:
                        first.with_suffix(".metadata.json").write_text("{invalid", encoding="utf-8")
                finally:
                    owner_stopped = await asyncio.to_thread(owner.close, 2)
                    logger_stopped = await asyncio.to_thread(logger.stop, timeout_sec=3)
                self.assertTrue(owner_stopped)
                self.assertEqual(logger_stopped, successful)
                paths = list(Path(tmp).glob("Factory_Integrated_Log_v2*.metadata.json"))
                self.assertEqual(len(paths), 2)
                if successful:
                    self.assertTrue(all(json.loads(path.read_text(encoding="utf-8"))["csv_closeout"]["finalized"] for path in paths))
                else:
                    self.assertEqual(len(logger._deferred_observation_closeouts), 1)

    @unittest.skipUnless(os.environ.get("TEMPERATURE_GOAL_PACKAGE"), "private F01 fixture supplied only for goal verification")
    async def test_f01_raw_inputs_poll_publish_csv_continue_during_fact_initialization(self):
        fixture = Path(os.environ["TEMPERATURE_GOAL_PACKAGE"]) / "fixtures/F01_startup_and_poll1.csv"
        self.assertEqual(hashlib.sha256(fixture.read_bytes()).hexdigest(),
                         "bab8f61354124b5fdfa155abdb289255a2514fb710f4fa5e23a7e43418dec4b4")
        with fixture.open(encoding="utf-8-sig", newline="") as stream:
            historical = list(csv.DictReader(stream))
        self.assertEqual(len(historical), 940)
        inputs = [historical[14], historical[908]]
        self.assertEqual([row["spot_poll_seq"] for row in inputs], ["1", "2"])
        started, release = threading.Event(), threading.Event()
        original_load = SpotObservationFactWriter._load_manifest_state_from_output
        timings = {"kind": "synthetic Event/I-O timing using verified F01 raw payloads; not historical monotonic evidence"}
        def blocked(writer):
            timings["fact_initialization_entered"] = time.monotonic()
            started.set()
            if not release.wait(15):
                raise TimeoutError("F01 test did not release initialization")
            result = original_load(writer)
            timings["fact_existing_file_scan_completed"] = time.monotonic()
            return result
        with tempfile.TemporaryDirectory() as tmp, ExitStack() as stack:
            for name, value in {"LOG_PATH": tmp, "SPOT_OBSERVATION_FACT_ENABLED": True,
                                "SPOT_URL": "http://spot.test/output"}.items():
                stack.enter_context(patch.object(spot_api.config, name, value))
            for name, value in {"_spot_observation_fact_writer": None, "_spot_observation_queue": None,
                                "_spot_observation_queue_path": None, "_spot_poll_seq": 0,
                                "_spot_observation_seq": 0, "_spot_temperature_snapshot": None}.items():
                stack.enter_context(patch.object(spot_api, name, value))
            stack.enter_context(patch.object(spot_api, "_active_spot_http_transport", return_value=None))
            # Seed a different synthetic service so initialization really hashes/indexes an existing file.
            SpotObservationFactWriter(Path(tmp) / "spot_observation_fact.csv").write_fact(observation())
            stack.enter_context(patch.object(SpotObservationFactWriter, "_load_manifest_state_from_output", blocked))
            logger = CSVLoggerService(require_runtime_manifest_state=True)
            logger.apply_config(log_path=Path(tmp), auto_save=True, csv_v1_enabled=False, csv_v2_enabled=True,
                csv_v2_operational_fields_enabled=True, csv_v2_temperature_hardening_enabled=True)
            logger.start()
            try:
                responses = iter(inputs)
                async with httpx.AsyncClient(transport=httpx.MockTransport(lambda request:
                    httpx.Response(200, text=next(responses)["spot_temperature_raw"], request=request))) as client:
                    for index in range(2):
                        timings[f"poll_{index+1}_requested"] = time.monotonic()
                        await spot_api._refresh_spot_temperature(client)
                        timings[f"poll_{index+1}_published"] = time.monotonic()
                        metadata = spot_api._build_spot_temperature_snapshot_diagnostics(time.time())
                        fields = RealPLCDriver._spot_metadata_to_factory_fields(None, metadata)
                        logger.enqueue(FactoryData(Time=datetime.now(timezone.utc).isoformat(), Status="Running", **fields))
                        timings[f"csv_{index+1}_enqueued"] = time.monotonic()
                self.assertTrue(await asyncio.to_thread(started.wait, 2))
                await self.wait_for_csv_evidence(logger, tmp, 2)
                timings["csv_evidence_observed"] = time.monotonic()
                self.assertFalse(release.is_set())
                self.assertEqual(spot_api._spot_temperature_snapshot["spot_poll_seq"], 2)
                self.assertFalse(logger._runtime_write_failure_observed)
            finally:
                release.set()
                self.assertTrue(await spot_api.wait_for_spot_observation_fact_writes_drain(3))
                self.assertTrue(await asyncio.to_thread(logger.stop, timeout_sec=3))
            timings["fact_health"] = spot_api.get_spot_observation_fact_health()["persistence"]
            timings["csv_build_duration_ms"] = logger._last_row_build_duration_ms
            timings["csv_flush_duration_ms"] = logger._last_csv_flush_duration_ms
            metadata_path = next(Path(tmp).glob("Factory_Integrated_Log_v2*.metadata.json"))
            final = json.loads(metadata_path.read_text(encoding="utf-8"))
            self.assertTrue(final["csv_closeout"]["finalized"])
            self.assertEqual(final["spot_observation_fact_manifest"]["row_count"], 3)
        output = os.environ.get("TEMPERATURE_EVIDENCE_OUTPUT")
        if output:
            (Path(output) / "f01_event_timing.json").write_text(json.dumps(timings, indent=2), encoding="utf-8")

    async def test_actual_poll_stop_then_logger_closeout_success_and_timeout(self):
        for timeout in [False, True]:
            started, release = threading.Event(), threading.Event()
            original = SpotObservationFactWriter._append_fact
            def blocked(writer, fact):
                started.set()
                if not release.wait(5):
                    raise TimeoutError("test append not released")
                return original(writer, fact)
            with self.subTest(timeout=timeout), tempfile.TemporaryDirectory() as tmp, ExitStack() as stack:
                path = Path(tmp) / "spot_observation_fact.csv"
                stack.enter_context(patch.object(spot_api.config, "SPOT_OBSERVATION_FACT_ENABLED", True))
                stack.enter_context(patch.object(SpotObservationFactWriter, "_append_fact", blocked))
                owner = SpotObservationQueue(lambda: SpotObservationFactWriter(path))
                for name, value in {"_spot_observation_queue": owner, "_spot_observation_queue_path": path.resolve(),
                                    "_spot_poll_task": None, "_spot_diagnostics_task": None, "_internal_temperature_task": None,
                                    "_spot_poll_running": False, "_spot_shutdown_started_monotonic": None,
                                    "_spot_shutdown_image_refresh_stopped": False, "_spot_shutdown_transport_stopped": False,
                                    "_spot_shutdown_task_states": dict(spot_api._spot_shutdown_task_states),
                                    "_SPOT_OBSERVATION_FACT_DRAIN_TIMEOUT_SEC": .02 if timeout else 1}.items():
                    stack.enter_context(patch.object(spot_api, name, value))
                # External image/HTTP shutdown I/O is unrelated to the real fact owner being tested.
                stack.enter_context(patch.object(spot_api, "_stop_spot_image_refresh_for_shutdown", return_value=True))
                stack.enter_context(patch.object(spot_api, "_stop_spot_http_transport", return_value=True))
                owner.enqueue(observation())
                self.assertTrue(await asyncio.to_thread(started.wait, 2))
                logger = CSVLoggerService(require_runtime_manifest_state=True)
                csv_path = Path(tmp) / "sample.csv"
                csv_path.write_text("sample_seq,spot_observation_key\n1,synthetic-A:1\n", encoding="utf-8")
                csv_path.with_suffix(".metadata.json").write_text("{}", encoding="utf-8")
                logger._current_v2_csv_path = csv_path
                logger._v2_persisted_sample_seq_by_path[str(csv_path)] = 1
                logger._v2_persisted_at_by_path[str(csv_path)] = "2026-09-09T00:00:00Z"
                try:
                    if not timeout:
                        release.set()
                        await asyncio.to_thread(owner._queue.join)
                    stopped = await spot_api.stop_spot_poll_loop()
                    self.assertEqual(stopped, not timeout)
                    logger._finalize_spot_observation_manifest_on_stop = stopped
                    self.assertEqual(logger._close_v2_file(None, closeout_reason="shutdown"), not timeout)
                    payload = json.loads(csv_path.with_suffix(".metadata.json").read_text())
                    self.assertEqual(payload.get("csv_closeout", {}).get("finalized", False), not timeout)
                finally:
                    release.set()
                    self.assertTrue(await spot_api.wait_for_spot_observation_fact_writes_drain(2))

    async def test_cancelled_drain_keeps_writer_owned_until_actual_completion(self):
        started, release = threading.Event(), threading.Event()
        original = SpotObservationFactWriter._append_fact
        def blocked(writer, fact):
            started.set()
            if not release.wait(5):
                raise TimeoutError("test did not release append")
            return original(writer, fact)
        with tempfile.TemporaryDirectory() as tmp, patch.object(SpotObservationFactWriter, "_append_fact", blocked):
            owner = SpotObservationQueue(lambda: SpotObservationFactWriter(Path(tmp) / "facts.csv"))
            with patch.object(spot_api, "_spot_observation_queue", owner):
                owner.enqueue(observation())
                self.assertTrue(await asyncio.to_thread(started.wait, 2))
                drain = asyncio.create_task(spot_api.wait_for_spot_observation_fact_writes_drain(2))
                try:
                    await asyncio.sleep(0)  # Yield to cancellation boundary, not a timing proof.
                    drain.cancel()
                    with self.assertRaises(asyncio.CancelledError):
                        await drain
                    self.assertFalse(spot_api.spot_observation_fact_writes_drained())
                    self.assertIs(spot_api._spot_observation_queue, owner)
                    self.assertTrue(spot_api.get_spot_observation_fact_health()["persistence"]["writer_alive"])
                finally:
                    release.set()
                    self.assertTrue(await spot_api.wait_for_spot_observation_fact_writes_drain(2))

    async def test_initial_fact_scan_does_not_hold_next_poll(self):
        await self._assert_next_poll_during_writer_block("_load_manifest_state_from_output")

    async def test_fact_append_does_not_hold_next_poll(self):
        await self._assert_next_poll_during_writer_block("_append_fact")

    async def _assert_next_poll_during_writer_block(self, method):
        started, release, polled = threading.Event(), threading.Event(), asyncio.Event()
        original = getattr(SpotObservationFactWriter, method)
        def blocked(writer, *args):
            started.set()
            if not release.wait(5):
                raise TimeoutError("test did not release initialization")
            return original(writer, *args)
        with tempfile.TemporaryDirectory() as tmp, ExitStack() as stack:
            stack.enter_context(patch.object(spot_api.config, "LOG_PATH", tmp))
            stack.enter_context(patch.object(spot_api.config, "SPOT_OBSERVATION_FACT_ENABLED", True))
            stack.enter_context(patch.object(spot_api.config, "SPOT_URL", "http://spot.test/output"))
            stack.enter_context(patch.object(spot_api, "_spot_observation_fact_writer", None))
            stack.enter_context(patch.object(spot_api, "_spot_observation_queue", None))
            stack.enter_context(patch.object(spot_api, "_spot_observation_queue_path", None))
            stack.enter_context(patch.object(spot_api, "_spot_poll_seq", 0))
            stack.enter_context(patch.object(spot_api, "_spot_observation_seq", 0))
            stack.enter_context(patch.object(spot_api, "_active_spot_http_transport", return_value=None))
            stack.enter_context(patch.object(SpotObservationFactWriter, method, blocked))
            async with httpx.AsyncClient(transport=httpx.MockTransport(
                lambda request: httpx.Response(200, text="500", request=request))) as client:
                async def producer():
                    await spot_api._refresh_spot_temperature(client)
                    await spot_api._refresh_spot_temperature(client)
                    polled.set()
                task = asyncio.create_task(producer())
                try:
                    self.assertTrue(await asyncio.to_thread(started.wait, 2))
                    await asyncio.wait_for(polled.wait(), .5)
                    self.assertEqual(spot_api._spot_temperature_snapshot["spot_poll_seq"], 2)
                    logger = CSVLoggerService()
                    logger.apply_config(csv_v2_operational_fields_enabled=True,
                                        csv_v2_temperature_hardening_enabled=True)
                    logger._require_runtime_manifest_state = True
                    csv_path = Path(tmp) / "startup.csv"
                    await asyncio.wait_for(asyncio.to_thread(logger._write_v2_sidecar, csv_path), .5)
                    metadata = json.loads(csv_path.with_suffix(".metadata.json").read_text(encoding="utf-8"))
                    self.assertFalse(metadata["spot_observation_fact_closeout"]["finalized"])
                    self.assertFalse(logger._runtime_write_failure_observed)
                    health = spot_api.get_spot_observation_fact_health()
                    if method == "_load_manifest_state_from_output":
                        self.assertEqual(health["persistence"]["initialization_state"], "pending")
                    else:
                        self.assertTrue(health["persistence"]["inflight"])
                finally:
                    release.set()
                    await asyncio.wait_for(task, 3)
                    self.assertTrue(await spot_api.wait_for_spot_observation_fact_writes_drain(3))


def observation(seq=1):
    return {"spot_service_instance_id": "synthetic-A", "spot_poll_seq": seq,
            "spot_observation_seq": seq, "spot_poll_status": "success",
            "spot_raw_validity": "valid_temperature", "spot_raw_value_text": "500",
            "spot_last_poll_completed_at": "2026-09-09T00:00:00Z", "signalpc": "11"}


class FactQueueTests(unittest.TestCase):
    @contextmanager
    def first_decode_failure(self):
        """Exercise the failure handler independently of the fixed pressure race."""
        from backend.FacilityData import spot_observation_queue as queue_module

        actual = json.loads
        failed = False

        def decode(payload, *args, **kwargs):
            nonlocal failed
            value = actual(payload, *args, **kwargs)
            if (not failed and threading.current_thread().name == "SPOT-ObservationFact"
                    and isinstance(value, dict) and value.get("spot_poll_seq") == 1):
                failed = True
                raise queue_module._PayloadBudgetExceeded
            return value

        with patch.object(queue_module.json, "loads", decode):
            yield
        self.assertTrue(failed, "The explicit processing fault did not reach the decoder")

    @contextmanager
    def gated_decode_owner(self, path):
        entered, release = threading.Event(), threading.Event()

        def factory():
            entered.set()
            if not release.wait(15):
                raise TimeoutError("decode capacity fixture did not release initialization")
            return SpotObservationFactWriter(path)

        owner = SpotObservationQueue(factory)
        try:
            self.assertTrue(entered.wait(3))
            yield owner, release
        finally:
            release.set()
            owner.close(15)
            self.assertFalse(owner.snapshot()["writer_alive"])

    def test_admission_owns_decode_peak_before_acknowledging_event(self):
        from backend.FacilityData.persistence_payload import prepare_json_payload

        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "facts.csv"
            value = dict(observation(), source_payload_for_budget="x" * (4 * 1024**2))
            prepared, payload, chars, width = prepare_json_payload(value, 16 * 1024**2)
            prepared = None
            received = []
            actual_write = SpotObservationFactWriter.write_fact

            def write(writer, snapshot, *args, **kwargs):
                content = snapshot["source_payload_for_budget"]
                received.append((len(content), hashlib.sha256(content.encode()).hexdigest()))
                return actual_write(writer, snapshot, *args, **kwargs)

            with self.gated_decode_owner(path) as (owner, release), \
                    patch.object(SpotObservationFactWriter, "write_fact", write):
                result = owner.enqueue_detailed(value)
                self.assertTrue(result.accepted, result)
                state = owner.snapshot()
                self.assertEqual(state["pending_payload_bytes"], payload + 2 * chars * width)
                self.assertEqual(state["decode_capacity_payload_bytes"], 2 * chars * width)
                self.assertEqual(state["decode_claim_count"], 1)
                self.assertEqual(state["pending_source_payload_bytes"], payload)
                self.assertEqual(state["budget_decode_capacity_bytes"], 2 * chars * width)
                release.set()
                self.assertTrue(owner.close(15), owner.snapshot())
                self.assertEqual(received, [(len(value["source_payload_for_budget"]),
                                            hashlib.sha256(value["source_payload_for_budget"].encode()).hexdigest())])
                self.assertEqual([row["spot_observation_key"] for row in self.read_rows(path)], [result.observation_key])
                self.assertEqual(owner.snapshot()["pending_payload_bytes"], 0)

    def test_serial_owner_shares_maximum_decode_peak_across_queued_events(self):
        from backend.FacilityData.persistence_payload import prepare_json_payload

        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "facts.csv"
            demands, payloads, results = [], [], []
            with self.gated_decode_owner(path) as (owner, release):
                for sequence, size in ((1, 3), (2, 2), (3, 1)):
                    value = dict(observation(sequence), source_payload_for_budget="x" * (size * 1024**2))
                    prepared, payload, chars, width = prepare_json_payload(value, 16 * 1024**2)
                    prepared = None
                    demands.append(2 * chars * width)
                    payloads.append(payload)
                    outcome = owner.enqueue_detailed(value)
                    self.assertTrue(outcome.accepted, outcome)
                    results.append(outcome)
                state = owner.snapshot()
                self.assertEqual(state["pending_payload_bytes"], sum(payloads) + max(demands))
                self.assertLess(state["pending_payload_bytes"], sum(payloads) + sum(demands))
                self.assertEqual(state["decode_capacity_payload_bytes"], max(demands))
                self.assertEqual(state["decode_claim_count"], 3)
                self.assertEqual(len(owner._decode_reservations), 3)
                self.assertTrue(all(not isinstance(token, int) for token in owner._decode_reservations))
                release.set()
                self.assertTrue(owner.close(15), owner.snapshot())
                self.assertEqual([r["spot_observation_key"] for r in self.read_rows(path)],
                                 [r.observation_key for r in results])
                closed = owner.snapshot()
                self.assertEqual(closed["write_failure_count"], 0)
                self.assertEqual((closed["pending_payload_bytes"], closed["decode_claim_count"],
                                  closed["decode_capacity_payload_bytes"]), (0, 0, 0))

    def test_later_admissions_cannot_steal_a_fitting_events_decode_capacity(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "facts.csv"
            outcomes = []
            with self.gated_decode_owner(path) as (owner, release):
                for sequence, size in ((1, 4), (2, 3), (3, 2)):
                    outcomes.append(owner.enqueue_detailed(dict(
                        observation(sequence), source_payload_for_budget="x" * (size * 1024**2))))
                self.assertEqual([r.status for r in outcomes], ["ACCEPTED", "REJECTED_LIMIT", "REJECTED_LIMIT"])
                self.assertEqual([r.observation_key for r in outcomes], ["synthetic-A:1", "synthetic-A:2", "synthetic-A:3"])
                self.assertEqual([r.reason for r in outcomes], [None, "pending_byte_limit", "pending_byte_limit"])
                release.set()
                self.assertFalse(owner.close(15), "The two admission rejections must stay visible")
                state = owner.snapshot()
                self.assertEqual((state["accepted_count"], state["completed_count"], state["rejected_count"]), (1, 1, 2))
                self.assertEqual(state["write_failure_count"], 0)
                self.assertEqual([r["spot_observation_key"] for r in self.read_rows(path)], ["synthetic-A:1"])
                self.assertEqual(state["pending_payload_bytes"], 0)

    def test_distinct_serial_owners_sum_their_concurrent_decode_peaks(self):
        from backend.FacilityData import spot_observation_queue as queue_module
        from backend.FacilityData.persistence_payload import prepare_json_payload

        ready = [threading.Event(), threading.Event()]
        release, decoding, finish = threading.Event(), threading.Barrier(3), threading.Event()
        owners, paths, peaks, payloads = [], [], [], []
        actual = json.loads

        def decode(value, *args, **kwargs):
            if any(threading.current_thread() is owner._thread and owner._decode_in_progress for owner in owners):
                decoding.wait(5)
                if not finish.wait(5):
                    raise TimeoutError("test did not release concurrent decoders")
            return actual(value, *args, **kwargs)

        with tempfile.TemporaryDirectory() as tmp:
            try:
                for index in range(2):
                    path = Path(tmp) / f"owner-{index}.csv"
                    paths.append(path)

                    def factory(index=index, path=path):
                        ready[index].set()
                        if not release.wait(10):
                            raise TimeoutError("test did not release owners")
                        return SpotObservationFactWriter(path)

                    owner = SpotObservationQueue(factory, previous_owner=owners[-1] if owners else None)
                    owners.append(owner)
                    self.assertTrue(ready[index].wait(2))
                    value = dict(observation(index + 1), source_payload_for_budget="x" * (2 * 1024**2))
                    prepared, payload, chars, width = prepare_json_payload(value, 16 * 1024**2)
                    prepared = None
                    self.assertTrue(owner.enqueue(value))
                    payloads.append(payload)
                    peaks.append(2 * chars * width)
                before = owners[0].snapshot()
                self.assertEqual(before["budget_decode_capacity_bytes"], sum(peaks))
                self.assertEqual(before["budget_pending_bytes"], sum(payloads) + sum(peaks))
                with patch.object(queue_module.json, "loads", decode):
                    release.set()
                    decoding.wait(5)
                    for owner, peak in zip(owners, peaks):
                        self.assertTrue(owner._decode_in_progress)
                        self.assertEqual(owner.snapshot()["decode_capacity_payload_bytes"], peak)
                    self.assertEqual(owners[0].snapshot()["budget_decode_capacity_bytes"], sum(peaks))
                    finish.set()
                    for owner in owners:
                        self.assertTrue(owner.close(10), owner.snapshot())
                for index, path in enumerate(paths):
                    self.assertEqual([r["spot_observation_key"] for r in self.read_rows(path)],
                                     [f"synthetic-A:{index + 1}"])
                self.assertEqual(owners[0].snapshot()["budget_pending_bytes"], 0)
            finally:
                release.set()
                finish.set()
                for owner in owners:
                    owner.close(10)
                    self.assertFalse(owner._thread.is_alive())

    def test_exact_full_pool_initial_hash_borrows_only_its_own_future_capacity(self):
        from backend.FacilityData.persistence_payload import prepare_json_payload

        limit, seen = 16 * 1024**2, []
        value = dict(observation(), source_payload_for_budget="é")
        _, _, base_chars, _ = prepare_json_payload(value, limit)
        value["source_payload_for_budget"] = "x" * ((limit - 1) // 3 - base_chars) + "é"
        prepared, payload, chars, width = prepare_json_payload(value, limit)
        prepared = None
        self.assertEqual((width, payload + 2 * chars), (1, limit))
        actual = SpotObservationQueue._reserve_writer_payload

        @contextmanager
        def reserve(owner, size, reason, **kwargs):
            before = owner.snapshot()["budget_pending_bytes"]
            with actual(owner, size, reason, **kwargs) as grant:
                if reason == "fact_digest_byte_limit":
                    seen.append((before, owner.snapshot(), grant))
                yield grant

        with tempfile.TemporaryDirectory() as tmp, patch.object(SpotObservationQueue, "_reserve_writer_payload", reserve):
            path = Path(tmp) / "facts.csv"
            with self.gated_decode_owner(path) as (owner, release):
                self.assertTrue(owner.enqueue(value))
                self.assertEqual(owner.snapshot()["budget_pending_bytes"], limit)
                release.set()
                self.assertTrue(owner.close(15), owner.snapshot())
                self.assertTrue(any(before == limit and state["decode_borrowed_payload_bytes"] > 0
                                    and state["budget_pending_bytes"] == limit for before, state, _ in seen), seen)
                self.assertTrue(all(0 < grant and state["budget_pending_bytes"] <= limit for _, state, grant in seen))
                self.assertEqual([r["spot_observation_key"] for r in self.read_rows(path)], ["synthetic-A:1"])
                self.assertEqual(owner.snapshot()["budget_pending_bytes"], 0)

    def test_worker_loans_are_nested_and_do_not_extend_to_foreign_threads(self):
        entered, finish = threading.Event(), threading.Event()
        actual_write = SpotObservationFactWriter.write_fact
        observed = []

        def write(writer, value, *args, **kwargs):
            if value["spot_poll_seq"] == 1:
                base = owner.snapshot()
                with owner._reserve_writer_payload(64, "fixture_outer"):
                    outer = owner.snapshot()
                    with owner._reserve_writer_payload(32, "fixture_inner", sink_id="temperature_spool"):
                        inner = owner.snapshot()
                        observed.extend((base, outer, inner))
                        entered.set()
                        if not finish.wait(5):
                            raise TimeoutError("test did not release nested loans")
                    self.assertEqual(owner.snapshot()["decode_borrowed_payload_bytes"], 64)
                self.assertEqual(owner.snapshot()["decode_borrowed_payload_bytes"], 0)
            return actual_write(writer, value, *args, **kwargs)

        with tempfile.TemporaryDirectory() as tmp:
            with self.gated_decode_owner(Path(tmp) / "facts.csv") as (owner, release), \
                    patch.object(SpotObservationFactWriter, "write_fact", write):
                self.assertTrue(owner.enqueue(dict(observation(1), source_payload_for_budget="x" * 1024**2)))
                self.assertTrue(owner.enqueue(dict(observation(2), source_payload_for_budget="x" * (2 * 1024**2))))
                try:
                    release.set()
                    self.assertTrue(entered.wait(5))
                    base, outer, inner = observed
                    self.assertEqual([s["decode_borrowed_payload_bytes"] for s in (base, outer, inner)], [0, 64, 96])
                    self.assertEqual([s["budget_pending_bytes"] for s in (base, outer, inner)], [base["budget_pending_bytes"]] * 3)
                    with owner._reserve_writer_payload(48, "fixture_foreign_thread"):
                        state = owner.snapshot()
                        self.assertEqual(state["decode_borrowed_payload_bytes"], 96)
                        self.assertEqual(state["budget_pending_bytes"], inner["budget_pending_bytes"] + 48)
                    self.assertEqual(owner.snapshot()["budget_pending_bytes"], inner["budget_pending_bytes"])
                finally:
                    finish.set()
                self.assertTrue(owner.close(10), owner.snapshot())

    def test_exception_frames_are_released_before_returning_borrowed_capacity(self):
        class Content:
            pass

        actual_write = SpotObservationFactWriter.write_fact
        references, errors = [], []

        def raise_from_completed_frame():
            content = Content()
            content.data = bytearray(64)
            references.append(weakref.ref(content))
            raise FactPayloadBudgetExceeded("fixture_exception")

        def write(writer, value, *args, **kwargs):
            if value["spot_poll_seq"] == 1:
                try:
                    with owner._reserve_writer_payload(64, "fixture_exception"):
                        raise_from_completed_frame()
                except FactPayloadBudgetExceeded as error:
                    errors.append(error)
                    gc.collect()
                    self.assertIsNone(references[0](), "Completed callback frame still retains loaned content")
                    self.assertEqual(error.reason, "fixture_exception")
                    self.assertEqual(owner.snapshot()["decode_borrowed_payload_bytes"], 0)
            return actual_write(writer, value, *args, **kwargs)

        with tempfile.TemporaryDirectory() as tmp:
            with self.gated_decode_owner(Path(tmp) / "facts.csv") as (owner, release), \
                    patch.object(SpotObservationFactWriter, "write_fact", write):
                self.assertTrue(owner.enqueue(dict(observation(1), source_payload_for_budget="x" * 1024**2)))
                self.assertTrue(owner.enqueue(dict(observation(2), source_payload_for_budget="x" * (2 * 1024**2))))
                release.set()
                self.assertTrue(owner.close(10), owner.snapshot())
                self.assertEqual(len(errors), 1)
                self.assertIsNone(references[0]())

    def test_decoder_phase_cannot_borrow_even_if_larger_queued_peak_exists(self):
        from backend.FacilityData import spot_observation_queue as queue_module

        actual, seen = json.loads, []

        def decode(value, *args, **kwargs):
            if threading.current_thread() is owner._thread and owner._decode_in_progress:
                before = owner.snapshot()
                self.assertTrue(owner._decode_in_progress)
                with owner._reserve_writer_payload(64, "fixture_during_decode"):
                    after = owner.snapshot()
                    self.assertEqual(after["decode_borrowed_payload_bytes"], 0)
                    self.assertEqual(after["budget_pending_bytes"], before["budget_pending_bytes"] + 64)
                    seen.append(True)
            return actual(value, *args, **kwargs)

        with tempfile.TemporaryDirectory() as tmp:
            with self.gated_decode_owner(Path(tmp) / "facts.csv") as (owner, release), \
                    patch.object(queue_module.json, "loads", decode):
                self.assertTrue(owner.enqueue(dict(observation(1), source_payload_for_budget="x" * 1024)))
                self.assertTrue(owner.enqueue(dict(observation(2), source_payload_for_budget="x" * 2048)))
                release.set()
                self.assertTrue(owner.close(10), owner.snapshot())
                self.assertEqual(len(seen), 2)

    def test_outliving_foreign_scope_retains_floor_and_blocks_false_clean(self):
        # Real source callbacks are synchronous. Exercise a foreign caller's
        # retained lease separately: it cannot disappear with the event token.
        actual_write = SpotObservationFactWriter.write_fact
        leases, event_refs, refund_checks = [], [], []
        actual_get = None

        def write(writer, value, *args, **kwargs):
            if value["spot_poll_seq"] == 1:
                lease = owner._reserve_writer_payload(64, "fixture_outliving_scope")
                lease.__enter__()
                leases.append(lease)
            return actual_write(writer, value, *args, **kwargs)

        def get(*args, **kwargs):
            event = actual_get(*args, **kwargs)
            event_refs.append(weakref.ref(event))
            return event

        with tempfile.TemporaryDirectory() as tmp:
            with self.gated_decode_owner(Path(tmp) / "facts.csv") as (owner, release), \
                    patch.object(SpotObservationFactWriter, "write_fact", write):
                actual_get = owner._queue.get
                actual_sync = owner._sync_decode_capacity_locked

                def sync():
                    if event_refs and not owner._decode_reservations:
                        refund_checks.append(event_refs[0]() is None)
                    return actual_sync()

                with patch.object(owner._queue, "get", get), patch.object(owner, "_sync_decode_capacity_locked", sync):
                    self.assertTrue(owner.enqueue(observation(1)))
                    self.assertTrue(owner.enqueue(dict(observation(2), source_payload_for_budget="x" * 2048)))
                    release.set()
                    owner._queue.join()
                    state = owner.snapshot()
                    self.assertEqual((state["pending_write_count"], state["decode_claim_count"]), (0, 0))
                    self.assertEqual((state["decode_capacity_payload_bytes"], state["decode_borrowed_payload_bytes"]), (64, 64))
                    self.assertEqual(state["pending_payload_bytes"], 64)
                    self.assertFalse(state["writes_drained"])
                    # Foreign misuse is not the synchronous callback contract:
                    # next decode refuses a live loan rather than overspend it.
                    self.assertEqual(state["write_failure_count"], 1)
                    self.assertEqual(state["last_failed_observation_key"], "synthetic-A:2")
                    self.assertFalse(owner.close(3))
                    self.assertTrue(refund_checks and all(refund_checks), refund_checks)
                    for lease in leases:
                        lease.__exit__(None, None, None)
                    self.assertEqual(owner.snapshot()["pending_payload_bytes"], 0)
                    self.assertFalse(owner.close(3), "The foreign misuse failure must remain recorded")

    def test_native_decode_capacity_matches_closed_lean_vectors(self):
        from backend.FacilityData import spot_observation_queue as queue_module

        fixture = json.loads(Path(__file__).with_name("fact_decode_capacity_vectors.json").read_text(encoding="utf-8"))
        self.assertEqual(fixture["model"], "FactDecodeCapacityBounds")
        self.assertEqual(len(fixture["vectors"]), 130)
        counts = {}
        for index, case in enumerate(fixture["vectors"]):
            kind = case["kind"]
            counts[kind] = counts.get(kind, 0) + 1
            with self.subTest(vector=index, kind=kind):
                if kind == "fact_decode_capacity":
                    actual = queue_module._fact_decode_capacity(case["claims"], case["retained"], case["borrowed"])
                elif kind == "fact_decode_transfer_total":
                    self.assertGreaterEqual(case["pending"], case["encoding"])
                    actual = queue_module._fact_decode_transfer_total(
                        case["pending"], case["encoding"], case["payload"], case["required"], case["capacity"])
                    self.assertEqual(actual <= case["limit"], case["accepted"])
                elif kind == "fact_decode_loan":
                    actual = list(queue_module._fact_decode_loan(
                        case["size"], case["capacity"], case["retained"], case["borrowed"]))
                else:
                    self.fail(f"Unknown differential vector kind: {kind}")
                self.assertEqual(actual, case["expected"])
        self.assertEqual(counts, dict(fact_decode_capacity=25, fact_decode_transfer_total=80, fact_decode_loan=25))

    def test_native_source_ledger_matches_frozen_lean_arithmetic_vectors(self):
        from collections import deque
        from backend.FacilityData import spot_observation_queue as queue_module

        fixture = json.loads(Path(__file__).with_name('fact_admission_source_vectors.json').read_text(encoding='utf-8'))
        vectors = fixture['ledger_vectors']
        self.assertEqual(fixture['model'], 'FactAdmissionSourceBound')
        self.assertEqual(len(vectors), 16)

        def isolated_owner(case):
            # Seed only the arithmetic projection. No thread/file is started.
            # Huge/N=0 states are arithmetic boundaries, not reachable source
            # snapshots; the215 source vectors separately check the real fold.
            owner = SpotObservationQueue.__new__(SpotObservationQueue)
            owner._budget = queue_module._FactQueueBudget(case['capacity'])
            pending, preparing, characters = case['before']
            owner._budget.pending_count = pending
            owner._budget.preparation_characters = characters
            owner._lock = owner._budget.lock
            owner._queue = queue_module.queue.Queue()
            owner._pending_admissions = {}
            owner._pending_enqueued_at = deque()
            owner._decode_reservations = {}
            owner._decode_capacity_bytes = 0
            owner._decode_retained_bytes = 0
            owner._decode_borrowed_bytes = 0
            owner._state = dict(required_file_manual_recovery=False, spool_manual_recovery=False,
                                storage_probe_manual_recovery=False, initialization_state='ready',
                                native_owner_failed=False,
                                accepting=True, rejected_count=0, last_error_code=None,
                                pending_admission_count=preparing, pending_preparation_characters=characters,
                                pending_payload_bytes=0, pending_source_payload_bytes=0, accepted_count=0,
                                processing_payload_bytes=0)
            return owner

        def projected(owner):
            self.assertEqual(owner._state['pending_preparation_characters'], owner._budget.preparation_characters)
            return [owner._budget.pending_count, owner._state['pending_admission_count'],
                    owner._budget.preparation_characters]

        for index, case in enumerate(vectors):
            for reject in (False, True):
                with self.subTest(vector=index, reject=reject), ExitStack() as stack:
                    owner = isolated_owner(case)
                    stack.enter_context(patch.object(queue_module, 'FACT_PENDING_PAYLOAD_BYTE_LIMIT', case['limit']))
                    stack.enter_context(patch.object(queue_module, '_detach_json_source',
                                                     side_effect=lambda source, _limit: (source, case['n'])))
                    stack.enter_context(patch.object(owner._budget, 'ensure_admission_worker', return_value=True))
                    future = owner.submit_detailed(observation())
                    if case['registered'] is None:
                        self.assertFalse(future.result().accepted)
                        self.assertEqual(projected(owner), case['before'])
                        self.assertTrue(owner._budget.admissions.empty())
                        continue
                    self.assertFalse(future.done())
                    self.assertEqual(projected(owner), case['registered'])
                    queued_owner, preparation = owner._budget.admissions.get_nowait()
                    self.assertIs(queued_owner, owner)
                    if reject:
                        stack.enter_context(patch.object(queue_module, '_prepare_json_payload',
                                                         side_effect=queue_module._PayloadBudgetExceeded))
                    else:
                        stack.enter_context(patch.object(queue_module, '_prepare_json_payload', return_value=({}, 2, 2, 1)))
                        stack.enter_context(patch.object(queue_module, '_encode_json_payload', return_value=b'{}'))
                    result = owner._complete_admission(preparation)
                    self.assertEqual(result.accepted, not reject)
                    self.assertEqual(projected(owner), case['rejected' if reject else 'published'])
                    self.assertIsNone(preparation.source)

    def test_post_append_hash_reuses_csv_workspace_at_full_budget(self):
        original_open = Path.open
        armed = threading.Event()
        captured, reads = [], []
        limit = 16 * 1024**2

        class FullBudgetReader:
            def __init__(self, stream):
                self.stream = stream
                self.held = None

            def __getattr__(self, name):
                return getattr(self.stream, name)

            def __enter__(self):
                # Another owner's reservation may consume the remainder after
                # the CSV workspace was admitted but before the hash requests it.
                free = limit - owner.snapshot()["budget_pending_bytes"]
                self.held = owner._reserve_writer_payload(free, "fixture_competing_owner")
                self.held.__enter__()
                captured.append(owner.snapshot())
                return self

            def __exit__(self, *args):
                try:
                    return self.stream.__exit__(*args)
                finally:
                    self.held.__exit__(*args)

            def readinto(self, target):
                reads.append(len(target))
                return self.stream.readinto(target)

        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "facts.csv"
            writer = SpotObservationFactWriter(path)
            self.assertIsNotNone(writer.write_fact(observation(1)))
            original = path.read_bytes()

            def open_with_pressure(target, mode="r", *args, **kwargs):
                stream = original_open(target, mode, *args, **kwargs)
                if target == path and mode == "rb" and armed.is_set() and not captured:
                    return FullBudgetReader(stream)
                return stream

            with patch.object(Path, "open", open_with_pressure):
                owner = SpotObservationQueue(lambda: writer)
                try:
                    deadline = time.perf_counter() + 3
                    while owner.snapshot()["initialization_state"] != "ready":
                        self.assertLess(time.perf_counter(), deadline)
                        time.sleep(.01)
                    armed.set()
                    self.assertTrue(owner.enqueue(observation(2)))
                    deadline = time.perf_counter() + 3
                    while owner.snapshot()["completed_count"] != 1:
                        self.assertLess(time.perf_counter(), deadline)
                        time.sleep(.01)
                    self.assertTrue(owner.enqueue(observation(2)))
                    self.assertTrue(owner.enqueue(observation(3)))
                    self.assertTrue(owner.close(5),
                                    "pre-reserved CSV read workspace should prevent avoidable hash denial")
                    state = owner.snapshot()
                    self.assertEqual(len(captured), 1)
                    self.assertEqual(captured[0]["budget_pending_bytes"], limit)
                    self.assertGreater(captured[0]["processing_payload_bytes"], 0)
                    self.assertTrue(reads)
                    self.assertTrue(all(0 < size <= 4096 for size in reads))
                    self.assertEqual(state["accepted_count"], 3)
                    self.assertEqual(state["completed_count"], 3)
                    self.assertEqual(state["pending_write_count"], 0)
                    self.assertEqual(state["budget_pending_bytes"], 0)
                    self.assertEqual(state["processing_payload_bytes"], 0)
                    self.assertEqual(state["spool_pending_count"], 0)
                    self.assertEqual(state["write_failure_count"], 0)
                    self.assertFalse(state["writer_alive"])
                    self.assertTrue(state["writes_drained"])
                    self.assertEqual(owner.manifest_summary()["sha256"], hashlib.sha256(path.read_bytes()).hexdigest())
                finally:
                    owner.close(5)
            content = path.read_bytes()
            self.assertTrue(content.startswith(original))
            self.assertEqual([row["spot_observation_key"] for row in self.read_rows(path)],
                             ["synthetic-A:1", "synthetic-A:2", "synthetic-A:3"])
            reopened = SpotObservationFactWriter(path)
            self.assertEqual(reopened.manifest_summary()["sha256"], hashlib.sha256(content).hexdigest())
            self.assertEqual(path.read_bytes(), content)

    def test_hash_reservation_capacity_boundaries_preserve_original(self):
        original_open = Path.open
        limit = 16 * 1024**2
        for available, fail_first in ((0, False), (1, False), (4095, False),
                                      (4096, False), (4097, False), (1, True)):
            with self.subTest(available=available, read_error=fail_first), tempfile.TemporaryDirectory() as tmp:
                path = Path(tmp) / "facts.csv"
                seed = SpotObservationFactWriter(path)
                for seq in range(1, 21):
                    self.assertIsNotNone(seed.write_fact(observation(seq)))
                original = path.read_bytes()
                self.assertGreater(len(original), 4096)
                entered, release = threading.Event(), threading.Event()
                reads = []
                held = limit - available

                def create_writer():
                    entered.set()
                    if not release.wait(10):
                        raise TimeoutError("fixture did not release budget owner")
                    return SpotObservationFactWriter(path, defer_initial_read=True)

                class ObservedReader:
                    def __init__(self, stream):
                        self.stream = stream

                    def __getattr__(self, name):
                        return getattr(self.stream, name)

                    def __enter__(self):
                        return self

                    def __exit__(self, *args):
                        return self.stream.__exit__(*args)

                    def readinto(self, target):
                        state = owner.snapshot()
                        reads.append(len(target))
                        self_case.assertLessEqual(len(target), state["processing_payload_bytes"] - held)
                        self_case.assertLessEqual(state["budget_pending_bytes"], limit)
                        if fail_first and len(reads) == 1:
                            raise PermissionError("synthetic read error with a one-byte reservation")
                        return self.stream.readinto(target)

                def observed_open(target, mode="r", *args, **kwargs):
                    stream = original_open(target, mode, *args, **kwargs)
                    return ObservedReader(stream) if target == path and mode == "rb" else stream

                self_case = self
                owner = SpotObservationQueue(create_writer)
                try:
                    self.assertTrue(entered.wait(2))
                    with owner._reserve_writer_payload(held, "fixture_held_payload"):
                        with patch.object(Path, "open", observed_open):
                            writer = SpotObservationFactWriter(path, payload_reservation=owner._reserve_writer_payload)
                            if available == 0:
                                self.assertEqual(reads, [])
                                self.assertTrue(writer.initialization_retryable)
                            else:
                                if fail_first:
                                    self.assertTrue(writer.initialization_retryable)
                                self.assertTrue(writer.ensure_initialized())
                                self.assertEqual(max(reads), min(4096, available))
                                self.assertEqual(writer.manifest_summary()["sha256"], hashlib.sha256(original).hexdigest())
                            self.assertEqual(owner.snapshot()["processing_payload_bytes"], held)
                            # CSV/recovery allocations must still obtain their full request.
                            for reason in ("csv_output_byte_limit", "spool_recovery_byte_limit"):
                                with self.assertRaises(FactPayloadBudgetExceeded):
                                    with owner._reserve_writer_payload(available + 1, reason):
                                        self.fail("exact-size reservation was reduced")
                    self.assertTrue(writer.ensure_initialized())
                    self.assertFalse(writer.initialization_manual_recovery)
                    self.assertEqual(writer.failure_count, int(available == 0 or fail_first))
                    self.assertEqual(writer.manifest_summary()["sha256"], hashlib.sha256(original).hexdigest())
                    self.assertEqual(path.read_bytes(), original)
                    self.assertEqual(owner.snapshot()["pending_payload_bytes"], 0)
                finally:
                    release.set()
                    owner.close(5)
                    self.assertFalse(owner.snapshot()["writer_alive"])

    def test_initial_hash_progresses_with_pending_payload_pressure(self):
        original_open = Path.open
        entered, release = threading.Event(), threading.Event()
        reads, failed = [], []
        limit = 16 * 1024**2

        class ObservedReader:
            def __init__(self, stream):
                self.stream = stream

            def __getattr__(self, name):
                return getattr(self.stream, name)

            def __enter__(self):
                return self

            def __exit__(self, *args):
                return self.stream.__exit__(*args)

            def readinto(self, target):
                state = owner.snapshot()
                reads.append((len(target), state["processing_payload_bytes"], state["budget_pending_bytes"]))
                return self.stream.readinto(target)

        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "facts.csv"
            seed = SpotObservationFactWriter(path)
            for seq in range(1000, 1020):
                self.assertIsNotNone(seed.write_fact(observation(seq)))
            original = path.read_bytes()
            self.assertGreater(len(original), 4096)

            def create_writer():
                entered.set()
                if not release.wait(10):
                    raise TimeoutError("fixture did not release initial history")
                return SpotObservationFactWriter(path, defer_initial_read=True)

            def observed_open(target, mode="r", *args, **kwargs):
                stream = original_open(target, mode, *args, **kwargs)
                return ObservedReader(stream) if target == path and mode == "rb" else stream

            with patch.object(Path, "open", observed_open):
                owner = SpotObservationQueue(create_writer)
                original_failure = owner._record_failure

                def record_failure(code, key, *, worker_failure):
                    failed.append((code, key))
                    return original_failure(code, key, worker_failure=worker_failure)

                owner._record_failure = record_failure
                accepted = []
                try:
                    self.assertTrue(entered.wait(2))
                    for seq in range(1, 257):
                        available = limit - owner.snapshot()["budget_pending_bytes"]
                        if available < 4096:
                            break
                        event = observation(seq)
                        overhead = len(json.dumps(event, ensure_ascii=False).encode("utf-8")) + 20
                        event["padding"] = "x" * max(0, min(80 * 1024, available // 2 - overhead))
                        result = owner.enqueue_detailed(event)
                        self.assertTrue(result.accepted, result)
                        accepted.append(result.observation_key)
                    state = owner.snapshot()
                    available = limit - state["budget_pending_bytes"]
                    self.assertGreater(available, 0)
                    self.assertLess(available, 4096)
                    self.assertEqual(state["processing_payload_bytes"], state["decode_capacity_payload_bytes"])
                    decode_capacity = state["decode_capacity_payload_bytes"]
                    release.set()
                    deadline = time.perf_counter() + 3
                    while owner.snapshot()["initialization_state"] != "ready":
                        self.assertLess(time.perf_counter(), deadline,
                                        "pending payloads must not starve a hash that fits in remaining space")
                        time.sleep(.01)
                    self.assertFalse(owner.close(15))  # Separate CSV-output pressure failures remain visible.
                    state = owner.snapshot()
                    self.assertFalse(state["writer_alive"])
                    self.assertEqual(state["initialization_failure_count"], 0)
                    self.assertEqual(state["accepted_count"], len(accepted))
                    self.assertEqual(state["completed_count"], len(accepted))
                    self.assertEqual(state["pending_write_count"], 0)
                    self.assertEqual(state["pending_payload_bytes"], 0)
                    self.assertEqual(state["processing_payload_bytes"], 0)
                    self.assertTrue(failed)
                    self.assertTrue(all(code == "csv_output_byte_limit" for code, _ in failed), failed)
                    self.assertEqual(state["write_failure_count"], len(failed))
                    self.assertTrue(reads)
                    self.assertLessEqual(reads[0][0], available + decode_capacity)
                    for size, processing, total in reads:
                        self.assertGreater(size, 0)
                        self.assertLessEqual(size, 4096)
                        self.assertLessEqual(size, processing)
                        self.assertLessEqual(total, limit)
                finally:
                    release.set()
                    owner.close(15)
            content = path.read_bytes()
            self.assertTrue(content.startswith(original))
            keys = [row["spot_observation_key"] for row in self.read_rows(path)]
            self.assertEqual(len(keys), len(set(keys)))
            self.assertEqual(set(keys) | {key for _, key in failed},
                             set(accepted) | {f"synthetic-A:{seq}" for seq in range(1000, 1020)})
            self.assertEqual(owner._writer.manifest_summary()["sha256"], hashlib.sha256(content).hexdigest())
            with self.assertRaises(FactPersistencePending):
                owner.manifest_summary()

    def test_pressure_uses_shared_generation_budget_occupancy(self):
        first_started, second_started = threading.Event(), threading.Event()
        first_release, second_release = threading.Event(), threading.Event()
        second_release.set()
        original_open = Path.open
        with tempfile.TemporaryDirectory() as tmp:
            first_path, second_path = Path(tmp) / "first.csv", Path(tmp) / "second.csv"
            first_writer, second_writer = SpotObservationFactWriter(first_path), SpotObservationFactWriter(second_path)
            self.assertTrue(first_writer.ensure_initialized())
            self.assertTrue(second_writer.ensure_initialized())

            def delayed_open(path, mode="r", *args, **kwargs):
                if mode == "a" and path in (first_path, second_path):
                    entered, release = ((first_started, first_release) if path == first_path
                                        else (second_started, second_release))
                    entered.set()
                    if not release.wait(15):
                        raise TimeoutError("test did not release shared-budget append")
                return original_open(path, mode, *args, **kwargs)

            with patch.object(Path, "open", delayed_open):
                previous = SpotObservationQueue(lambda: first_writer, capacity=2, config_generation=1)
                current = SpotObservationQueue(lambda: second_writer, previous_owner=previous, config_generation=2)
                try:
                    for owner in (previous, current):
                        for _ in range(200):
                            if owner.snapshot()["required_file_availability"] == "available":
                                break
                            threading.Event().wait(.01)
                        self.assertEqual(owner.snapshot()["required_file_availability"], "available")
                    for owner, seq in ((previous, 1), (current, 2)):
                        source = observation(seq)
                        source["source_payload_for_budget"] = "x" * (2 * 1024**2)
                        self.assertTrue(owner.enqueue(source))
                        if owner is previous:
                            self.assertTrue(first_started.wait(3))
                    # Both writers share the append lock. B owns its decoded
                    # payload/workspace while waiting for A, before Path.open.
                    for _ in range(300):
                        stage = current.snapshot()["processing_stages"].get("temperature_fact", {})
                        if stage.get("bytes", 0):
                            break
                        threading.Event().wait(.01)
                    self.assertGreater(stage.get("bytes", 0), 0)
                    samples = previous.storage_pressure_samples(enabled=False) + current.storage_pressure_samples()
                    decision = StoragePressureController().evaluate(samples, now_monotonic=time.monotonic())
                    self.assertEqual(decision.max_occupancy_ratio, 1.0,
                                     "pressure understated the exhausted shared generation budget")
                    self.assertEqual(decision.state, "PERSISTENCE_BLOCKED")
                    self.assertIn("budget_exhausted", decision.reasons)
                    combined_bytes = sum(owner.snapshot()["pending_payload_bytes"] for owner in (previous, current))
                    for sample in samples:
                        self.assertEqual(sample.count_limit, 2)
                        self.assertEqual(sample.budget_pending_count, 2)
                        self.assertEqual(sample.budget_pending_bytes, combined_bytes)
                    first_release.set()
                    previous._queue.join()
                    current._queue.join()
                    # Manifest refresh also takes the shared file lock. Drain
                    # both before holding only B for the half-full boundary.
                    samples = previous.storage_pressure_samples(enabled=False) + current.storage_pressure_samples()
                    decision = StoragePressureController().evaluate(samples, now_monotonic=time.monotonic())
                    self.assertLess(decision.max_occupancy_ratio, .01)
                    second_started.clear()
                    second_release.clear()
                    self.assertTrue(current.enqueue(observation(3)))
                    self.assertTrue(second_started.wait(3))
                    samples = previous.storage_pressure_samples(enabled=False) + current.storage_pressure_samples()
                    decision = StoragePressureController().evaluate(samples, now_monotonic=time.monotonic())
                    self.assertEqual(decision.max_occupancy_ratio, .5)
                    second_release.set()
                    self.assertTrue(current.close(5))
                    self.assertEqual(previous.snapshot()["pending_payload_bytes"], 0)
                    self.assertEqual(current.snapshot()["pending_payload_bytes"], 0)
                finally:
                    first_release.set()
                    second_release.set()
                    current.close(5)
                    self.assertFalse(previous.snapshot()["writer_alive"])
                    self.assertFalse(current.snapshot()["writer_alive"])
            self.assertEqual([row["spot_poll_seq"] for row in self.read_rows(first_path)], ["1"])
            self.assertEqual([row["spot_poll_seq"] for row in self.read_rows(second_path)], ["2", "3"])

    def test_owner_recovers_initial_read_without_new_arrivals(self):
        original_open = Path.open
        clock, fail = [100.0], [True]
        entered, release = threading.Event(), threading.Event()
        attempts = []
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "facts.csv"
            self.assertIsNotNone(SpotObservationFactWriter(path).write_fact(observation(1)))
            before = path.read_bytes()

            def read_failure(target, mode="r", *args, **kwargs):
                if target == path and mode == "rb":
                    attempts.append(clock[0])
                    if fail[0]:
                        raise PermissionError("synthetic unavailable initial history")
                return original_open(target, mode, *args, **kwargs)

            def create_writer():
                entered.set()
                if not release.wait(5):
                    raise TimeoutError("fixture did not release constructor")
                return SpotObservationFactWriter(path)

            def wait_state(owner, key, expected):
                deadline = time.perf_counter() + 3
                while time.perf_counter() < deadline:
                    state = owner.snapshot()
                    if state.get(key) == expected:
                        return state
                    time.sleep(.01)
                self.fail(f"{key} never reached {expected}: {owner.snapshot()}")

            with patch.object(Path, "open", read_failure), patch(
                    "backend.FacilityData.spot_observation_queue.time.monotonic", side_effect=lambda: clock[0]):
                owner = SpotObservationQueue(create_writer)
                owner_thread = owner._thread
                try:
                    self.assertTrue(entered.wait(2))
                    self.assertTrue(owner.enqueue(observation(2)))
                    release.set()
                    wait_state(owner, "initialization_state", "failed")
                    self.assertTrue(owner.snapshot()["writer_alive"], "initial read retry must keep its single owner alive")
                    wait_state(owner, "initialization_next_retry_monotonic", 101.0)
                    clock[0] = 100.9
                    time.sleep(.12)
                    self.assertEqual(attempts, [100.0])
                    clock[0] = 101.0
                    wait_state(owner, "initialization_next_retry_monotonic", 103.0)
                    self.assertEqual(attempts, [100.0, 101.0])
                    fail[0], clock[0] = False, 103.0
                    state = wait_state(owner, "completed_count", 1)
                    self.assertEqual(state["initialization_state"], "ready")
                    self.assertTrue(state["accepting"])
                    self.assertGreater(state["write_failure_count"], 0)
                    self.assertIsNone(state["initialization_next_retry_monotonic"])
                    self.assertIs(owner._thread, owner_thread)
                    self.assertFalse(state["writes_drained"])
                finally:
                    release.set()
                    owner.close(3)
            self.assertFalse(owner.snapshot()["writer_alive"])
            self.assertTrue(path.read_bytes().startswith(before))
            self.assertEqual([row["spot_observation_key"] for row in self.read_rows(path)],
                             ["synthetic-A:1", "synthetic-A:2"])

    def test_initial_read_retry_cap_and_close_preserve_pending_admission(self):
        original_open = Path.open
        clock, attempts = [100.0], []
        entered, release = threading.Event(), threading.Event()
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "facts.csv"
            self.assertTrue(SpotObservationFactWriter(path).ensure_initialized())
            before = path.read_bytes()

            def failed_open(target, mode="r", *args, **kwargs):
                if target == path and mode == "rb":
                    attempts.append(clock[0])
                    raise PermissionError("synthetic persistent initial read failure")
                return original_open(target, mode, *args, **kwargs)

            def create_writer():
                entered.set()
                if not release.wait(5):
                    raise TimeoutError("fixture did not release constructor")
                return SpotObservationFactWriter(path)

            with patch.object(Path, "open", failed_open), patch(
                    "backend.FacilityData.spot_observation_queue.time.monotonic", side_effect=lambda: clock[0]):
                owner = SpotObservationQueue(create_writer)
                try:
                    self.assertTrue(entered.wait(2))
                    self.assertTrue(owner.enqueue(observation(1)))
                    release.set()
                    for delay in (1, 2, 4, 8, 16, 30, 30):
                        expected = clock[0] + delay
                        deadline = time.perf_counter() + 3
                        while owner.snapshot()["initialization_next_retry_monotonic"] != expected:
                            self.assertLess(time.perf_counter(), deadline, "retry schedule did not advance")
                            time.sleep(.01)
                        self.assertEqual(owner.snapshot()["initialization_retry_delay_sec"], delay)
                        if delay == 30 and len(attempts) == 7:
                            break
                        clock[0] = expected
                    self.assertFalse(owner.close(2))
                    state = owner.snapshot()
                    self.assertFalse(state["writer_alive"])
                    self.assertIsNone(state["initialization_next_retry_monotonic"])
                    self.assertEqual(state["pending_write_count"], 1)
                    self.assertEqual(state["oldest_pending_monotonic"], 100.0)
                    self.assertGreater(state["pending_payload_bytes"], 0)
                    self.assertGreater(state["write_failure_count"], 0)
                    stopped_attempts = list(attempts)
                    clock[0] += 1000
                    time.sleep(.08)
                    self.assertEqual(attempts, stopped_attempts)
                finally:
                    release.set()
                    owner.close(2)
            self.assertEqual(path.read_bytes(), before)

    def test_spool_recovery_batches_run_before_queued_arrivals(self):
        original_open = Path.open
        clock, fail, pause = [100.0], [True], [False]
        entered, release = threading.Event(), threading.Event()
        dispatches = []
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "facts.csv"
            writer = SpotObservationFactWriter(path)
            self.assertTrue(writer.ensure_initialized())

            def controlled_open(target, mode="r", *args, **kwargs):
                if target == path and mode == "a":
                    if fail[0]:
                        raise PermissionError("synthetic append outage")
                    dispatches.append((clock[0], owner._queue.qsize()))
                if target != path and mode in ("ab", "xb") and pause[0]:
                    pause[0] = False
                    entered.set()
                    if not release.wait(5):
                        raise TimeoutError("test spool append not released")
                return original_open(target, mode, *args, **kwargs)

            with patch.object(Path, "open", controlled_open), \
                    patch("backend.FacilityData.spot_observation_queue.time.monotonic", side_effect=lambda: clock[0]):
                owner = SpotObservationQueue(lambda: writer)
                try:
                    for seq in range(1, 46):
                        self.assertTrue(owner.enqueue(observation(seq)))
                    owner._queue.join()
                    self.assertEqual(owner.snapshot()["spool_pending_count"], 45)
                    pause[0] = True
                    clock[0] = 100.5
                    self.assertTrue(owner.enqueue(observation(46)))
                    self.assertTrue(entered.wait(2))
                    self.assertTrue(owner.enqueue(observation(47)))
                    self.assertEqual(owner.snapshot()["queue_depth"], 1)
                    fail[0] = False
                    clock[0] = 101.0
                    release.set()
                    owner._queue.join()
                    self.assertEqual(dispatches, [(101.0, 1)] * 20,
                                     "recovery waited for an empty queue or exceeded its batch")
                    self.assertEqual(owner.snapshot()["spool_pending_count"], 27)
                    clock[0] = 101.99
                    threading.Event().wait(.08)
                    self.assertEqual(len(dispatches), 20)
                    for now, recovered in [(102.0, 40), (103.0, 47)]:
                        clock[0] = now
                        for _ in range(150):
                            if owner.snapshot()["spool_recovered_count"] == recovered:
                                break
                            threading.Event().wait(.01)
                        self.assertEqual(owner.snapshot()["spool_recovered_count"], recovered)
                    state = owner.snapshot()
                    self.assertEqual(state["spool_pending_count"], 0)
                    self.assertEqual(state["pending_payload_bytes"], 0)
                    self.assertEqual(state["write_failure_count"], 1)
                    self.assertEqual(state["accepted_count"], 47)
                    self.assertEqual(state["completed_count"], 47)
                finally:
                    release.set()
                    owner.close(3)
            self.assertEqual([row["spot_poll_seq"] for row in self.read_rows(path)],
                             [str(seq) for seq in range(1, 48)])

    def test_corrupt_idle_spool_is_preserved_and_held_for_manual_recovery(self):
        original_open = Path.open
        clock, fail = [100.0], [True]
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "facts.csv"
            writer = SpotObservationFactWriter(path)
            self.assertTrue(writer.ensure_initialized())
            fact_before = path.read_bytes()

            def failed_append(target, mode="r", *args, **kwargs):
                if target == path and mode == "a" and fail[0]:
                    raise PermissionError("synthetic append outage")
                return original_open(target, mode, *args, **kwargs)

            with patch.object(Path, "open", failed_append), \
                    patch("backend.FacilityData.spot_observation_queue.time.monotonic", side_effect=lambda: clock[0]):
                owner = SpotObservationQueue(lambda: writer)
                try:
                    self.assertTrue(owner.enqueue(observation(1)))
                    owner._queue.join()
                    spool = writer._active_spool_segment
                    damaged = spool.read_bytes() + b'{broken-json\n'
                    spool.write_bytes(damaged)
                    fail[0] = False
                    clock[0] = 101.0
                    owner._thread.join(2)
                    state = owner.snapshot()
                    self.assertFalse(state["writer_alive"])
                    self.assertTrue(state["spool_manual_recovery"])
                    self.assertFalse(state["writes_drained"])
                    self.assertIsNone(state["spool_next_recovery_monotonic"])
                    self.assertEqual(owner.enqueue_detailed(observation(2)).status, "REJECTED_UNAVAILABLE")
                    self.assertEqual(spool.read_bytes(), damaged)
                    self.assertEqual(path.read_bytes(), fact_before)
                finally:
                    owner.close(2)

    def test_new_observations_do_not_bypass_spool_backoff(self):
        original_open = Path.open
        clock, attempts, fail = [100.0], [], [True]
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "facts.csv"
            writer = SpotObservationFactWriter(path)
            self.assertTrue(writer.ensure_initialized())

            def failed_append(target, mode="r", *args, **kwargs):
                if target == path and mode == "a":
                    attempts.append(clock[0])
                    if fail[0]:
                        raise PermissionError("synthetic append outage")
                return original_open(target, mode, *args, **kwargs)

            with patch.object(Path, "open", failed_append), \
                    patch("backend.FacilityData.spot_observation_queue.time.monotonic", side_effect=lambda: clock[0]):
                owner = SpotObservationQueue(lambda: writer)
                try:
                    self.assertTrue(owner.enqueue(observation(1)))
                    owner._queue.join()
                    for seq, now in [(2, 100.25), (3, 100.5)]:
                        clock[0] = now
                        self.assertTrue(owner.enqueue(observation(seq)))
                        owner._queue.join()
                        self.assertEqual(attempts, [100.0], "new arrival bypassed owned recovery backoff")
                    self.assertEqual(owner.snapshot()["spool_pending_count"], 3)
                    self.assertEqual(owner.snapshot()["write_failure_count"], 1)
                    self.assertIsNone(owner.snapshot()["last_success_at"], "spooling was reported as a fact write")
                    clock[0] = 101.0
                    for _ in range(100):
                        if owner.snapshot()["spool_recovery_failure_count"] == 1:
                            break
                        threading.Event().wait(.01)
                    self.assertEqual(owner.snapshot()["spool_next_recovery_monotonic"], 103.0)
                    clock[0] = 101.25
                    self.assertTrue(owner.enqueue(observation(4)))
                    owner._queue.join()
                    self.assertEqual(attempts, [100.0, 101.0])
                    self.assertEqual(owner.snapshot()["write_failure_count"], 1)
                    fail[0] = False
                    clock[0] = 103.0
                    for _ in range(100):
                        if owner.snapshot()["spool_pending_count"] == 0:
                            break
                        threading.Event().wait(.01)
                    self.assertEqual(owner.snapshot()["spool_pending_count"], 0)
                    self.assertEqual(owner.snapshot()["spool_recovered_count"], 4)
                    self.assertEqual(owner.snapshot()["accepted_count"], 4)
                finally:
                    owner.close(2)
            self.assertEqual([row["spot_poll_seq"] for row in self.read_rows(path)], ["1", "2", "3", "4"])

    def test_spooled_fact_recovers_on_idle_owner_with_backoff(self):
        original_open = Path.open
        clock, attempts, fail = [100.0], [], [True]
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "facts.csv"
            writer = SpotObservationFactWriter(path)
            self.assertTrue(writer.ensure_initialized())

            def failed_append(target, mode="r", *args, **kwargs):
                if target == path and mode == "a":
                    attempts.append((clock[0], threading.current_thread()))
                    if fail[0]:
                        raise PermissionError("synthetic append lock; read/write access remains possible")
                return original_open(target, mode, *args, **kwargs)

            def wait_value(owner, key, value):
                for _ in range(150):
                    if owner.snapshot().get(key) == value:
                        return owner.snapshot()
                    threading.Event().wait(.01)
                self.fail(f"{key} did not become {value}: {owner.snapshot()}")

            with patch.object(Path, "open", failed_append), \
                    patch("backend.FacilityData.spot_observation_queue.time.monotonic", side_effect=lambda: clock[0]):
                owner = SpotObservationQueue(lambda: writer)
                try:
                    wait_value(owner, "required_file_availability", "available")
                    self.assertTrue(owner.enqueue(observation(1)))
                    owner._queue.join()
                    self.assertEqual(owner.snapshot()["spool_pending_count"], 1)
                    spool = writer._active_spool_segment
                    self.assertIsNotNone(spool)
                    original = spool.read_bytes()
                    clock[0] = 100.99
                    threading.Event().wait(.08)
                    self.assertEqual(len(attempts), 1)
                    clock[0] = 101.0
                    state = wait_value(owner, "spool_recovery_failure_count", 1)
                    self.assertEqual(state["spool_next_recovery_monotonic"], 103.0)
                    self.assertEqual(spool.read_bytes(), original)
                    self.assertEqual(writer._spool_read_offsets.get(spool, 0), 0)
                    clock[0] = 102.99
                    threading.Event().wait(.08)
                    self.assertEqual(len(attempts), 2)
                    fail[0] = False
                    clock[0] = 103.0
                    state = wait_value(owner, "spool_recovered_count", 1)
                    self.assertEqual(state["spool_pending_count"], 0)
                    self.assertEqual(state["write_failure_count"], 1)
                    self.assertEqual(state["spool_recovery_failure_count"], 1)
                    self.assertEqual(state["required_file_availability"], "available")
                    self.assertIsNone(state["spool_next_recovery_monotonic"])
                    self.assertEqual(state["accepted_count"], 1)
                    self.assertEqual(state["completed_count"], 1)
                    self.assertFalse(state["writes_drained"], "recovery erased the historical write failure")
                    self.assertEqual(attempts, [(100.0, owner._thread), (101.0, owner._thread), (103.0, owner._thread)])
                finally:
                    owner.close(2)
            self.assertEqual([row["spot_poll_seq"] for row in self.read_rows(path)], ["1"])

    def test_close_failed_append_recovers_on_idle_owner(self):
        original_open = Path.open
        clock, attempts = [100.0], []
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "facts.csv"
            writer = SpotObservationFactWriter(path)
            self.assertTrue(writer.ensure_initialized())

            class FailedClose:
                def __init__(self, handle):
                    self.handle = handle

                def __enter__(self):
                    return self.handle

                def __exit__(self, *args):
                    self.handle.close()
                    raise OSError("synthetic close failure after complete append")

            def fail_first_close(target, mode="r", *args, **kwargs):
                handle = original_open(target, mode, *args, **kwargs)
                if target == path and mode == "a":
                    attempts.append(threading.current_thread())
                    if len(attempts) == 1:
                        return FailedClose(handle)
                return handle

            def wait_value(owner, key, value):
                for _ in range(200):
                    state = owner.snapshot()
                    if state.get(key) == value:
                        return state
                    threading.Event().wait(.01)
                self.fail(f"{key} did not become {value}: {owner.snapshot()}")

            with patch.object(Path, "open", fail_first_close), \
                    patch("backend.FacilityData.spot_observation_queue.time.monotonic", side_effect=lambda: clock[0]):
                owner = SpotObservationQueue(lambda: writer)
                try:
                    wait_value(owner, "required_file_availability", "available")
                    self.assertTrue(owner.enqueue(observation(1)))
                    owner._queue.join()
                    state = owner.snapshot()
                    self.assertEqual(state["spool_pending_count"], 1, "unconfirmed append lost pending recovery")
                    self.assertEqual(state["spool_next_recovery_monotonic"], 101.0)
                    self.assertGreaterEqual(state["write_failure_count"], 1)
                    failures = state["write_failure_count"]
                    original = path.read_bytes()
                    clock[0] = 101.0
                    state = wait_value(owner, "spool_recovered_count", 1)
                    self.assertEqual(state["spool_pending_count"], 0)
                    self.assertEqual(state["spool_pending_bytes"], 0)
                    self.assertEqual(state["write_failure_count"], failures)
                    self.assertEqual(state["required_file_availability"], "available")
                    self.assertFalse(state["writes_drained"], "recovery erased the historical failure")
                    self.assertEqual(attempts, [owner._thread], "recovery appended the same fact again")
                    self.assertEqual(path.read_bytes(), original)
                finally:
                    closed = owner.close(2)
                self.assertFalse(closed, "failed execution was reported as clean")
                self.assertFalse(owner.snapshot()["writer_alive"])
            self.assertEqual(self.read_rows(path), [build_spot_observation_fact(observation(1))])
            restarted = SpotObservationFactWriter(path)
            self.assertIsNone(restarted.write_fact(observation(1)))
            self.assertEqual(restarted.manifest_summary()["row_count"], 1)

    def test_idle_recovery_reserves_read_budget_and_retries_denial(self):
        original_open = Path.open
        clock, held_bytes, reads, attempts = [100.0], [0], [], []
        limit = 16 * 1024**2
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "facts.csv"
            writer = SpotObservationFactWriter(path)
            for seq in range(1, 21):
                self.assertIsNotNone(writer.write_fact(observation(seq)))
            prefix = path.read_bytes()
            self.assertGreater(len(prefix), 4096)

            class FailedClose:
                def __init__(self, handle):
                    self.handle = handle

                def __enter__(self):
                    return self.handle

                def __exit__(self, *args):
                    self.handle.close()
                    raise OSError("synthetic closed append awaiting verification")

            class ObservedRead:
                def __init__(self, handle):
                    self.handle = handle

                def __getattr__(self, name):
                    return getattr(self.handle, name)

                def __enter__(self):
                    return self

                def __exit__(self, *args):
                    return self.handle.__exit__(*args)

                def read(self, size=-1):
                    state = owner.snapshot()
                    reads.append((size, state["processing_payload_bytes"] - held_bytes[0],
                                  state["budget_pending_bytes"]))
                    return self.handle.read(size)

                def readinto(self, target):
                    state = owner.snapshot()
                    reads.append((len(target), state["processing_payload_bytes"] - held_bytes[0],
                                  state["budget_pending_bytes"]))
                    return self.handle.readinto(target)

            def observed_open(target, mode="r", *args, **kwargs):
                handle = original_open(target, mode, *args, **kwargs)
                if target == path and mode == "a":
                    attempts.append(threading.current_thread())
                    if len(attempts) == 1:
                        return FailedClose(handle)
                if target == path and mode == "rb":
                    return ObservedRead(handle)
                return handle

            def wait_for(predicate):
                deadline = time.perf_counter() + 3
                while not predicate() and time.perf_counter() < deadline:
                    threading.Event().wait(.01)
                self.assertTrue(predicate(), owner.snapshot())

            with patch.object(Path, "open", observed_open), \
                    patch("backend.FacilityData.spot_observation_queue.time.monotonic", side_effect=lambda: clock[0]):
                owner = SpotObservationQueue(lambda: writer)
                try:
                    wait_for(lambda: owner.snapshot()["required_file_availability"] == "available")
                    self.assertTrue(owner.enqueue(observation(21)))
                    wait_for(lambda: owner.snapshot()["completed_count"] == 1)
                    self.assertEqual(owner.snapshot()["spool_pending_count"], 1)
                    original = original_open(path, "rb")
                    with original:
                        appended = original.read()
                    spool = writer._active_spool_segment
                    spool_bytes = spool.read_bytes()
                    reads.clear()
                    held_bytes[0] = limit
                    with owner._reserve_writer_payload(limit, "fixture_competing_owner"):
                        for now, due in ((101.0, 102.0), (102.0, 104.0)):
                            clock[0] = now
                            wait_for(lambda: owner.snapshot()["required_file_checked_monotonic"] == now)
                            state = owner.snapshot()
                            self.assertEqual(reads, [], "recovery probe read bytes without scratch reservation")
                            self.assertEqual(state["required_file_error_type"], "FactPayloadBudgetExceeded")
                            self.assertEqual(state["required_file_availability"], "blocked")
                            self.assertFalse(state["required_file_manual_recovery"])
                            self.assertFalse(writer._append_manual_recovery)
                            self.assertEqual(state["required_file_next_probe_monotonic"], due)
                            self.assertEqual(state["spool_pending_count"], 1)
                            self.assertEqual(spool.read_bytes(), spool_bytes)
                    held_bytes[0] = 0
                    clock[0] = 103.99
                    threading.Event().wait(.08)
                    self.assertEqual(reads, [])
                    clock[0] = 104.0
                    wait_for(lambda: owner.snapshot()["spool_recovered_count"] == 1)
                    self.assertEqual(owner.snapshot()["required_file_failure_count"], 2)
                    self.assertEqual(owner.snapshot()["required_file_availability"], "available")
                    self.assertEqual(owner.snapshot()["spool_pending_count"], 0)
                    self.assertEqual(owner.snapshot()["pending_payload_bytes"], 0)
                    self.assertTrue(reads)
                    for size, reserved, total in reads:
                        self.assertGreater(size, 0)
                        self.assertLessEqual(size, 4096)
                        self.assertGreaterEqual(reserved, size)
                        self.assertLessEqual(total, limit)
                    self.assertEqual(attempts, [owner._thread])
                    with original_open(path, "rb") as handle:
                        self.assertEqual(handle.read(), appended)
                    self.assertTrue(owner.enqueue(observation(22)))
                    self.assertFalse(owner.close(5))
                    state = owner.snapshot()
                    self.assertEqual(state["accepted_count"], 2)
                    self.assertEqual(state["completed_count"], 2)
                    self.assertEqual(state["pending_payload_bytes"], 0)
                    self.assertFalse(state["writer_alive"])
                    self.assertGreater(state["write_failure_count"], 0)
                    self.assertFalse(state["writes_drained"])
                finally:
                    owner.close(5)
            content = path.read_bytes()
            self.assertTrue(content.startswith(prefix))
            self.assertEqual([r["spot_observation_key"] for r in self.read_rows(path)],
                             [f"synthetic-A:{seq}" for seq in range(1, 23)])
            self.assertEqual(writer.manifest_summary()["sha256"], hashlib.sha256(content).hexdigest())

    def test_uncertain_fact_owner_preserves_changed_and_open_files(self):
        original_open = Path.open
        for fault in ("replacement", "tail_rewrite", "prefix_rewrite", "partial", "unclosed"):
            with self.subTest(fault=fault), tempfile.TemporaryDirectory() as tmp:
                path = Path(tmp) / "facts.csv"
                writer = SpotObservationFactWriter(path)
                self.assertTrue(writer.ensure_initialized())
                clock, held = [100.0], []

                class FailedAppend:
                    def __init__(self, handle):
                        self.handle = handle

                    def __getattr__(self, name):
                        return getattr(self.handle, name)

                    def __enter__(self):
                        return self

                    def write(self, text):
                        result = self.handle.write(text[:len(text)//2] if fault == "partial" else text)
                        self.handle.flush()
                        return result

                    def __exit__(self, *args):
                        if fault == "unclosed":
                            held.append(self.handle)
                        else:
                            self.handle.close()
                        raise OSError("synthetic uncertain append")

                def failing_open(target, mode="r", *args, **kwargs):
                    handle = original_open(target, mode, *args, **kwargs)
                    return FailedAppend(handle) if target == path and mode == "a" else handle

                try:
                    with patch.object(Path, "open", failing_open), \
                            patch("backend.FacilityData.spot_observation_queue.time.monotonic", side_effect=lambda: clock[0]):
                        owner = SpotObservationQueue(lambda: writer)
                        try:
                            for _ in range(200):
                                if owner.snapshot()["required_file_availability"] == "available":
                                    break
                                threading.Event().wait(.01)
                            self.assertEqual(owner.snapshot()["required_file_availability"], "available")
                            self.assertTrue(owner.enqueue(observation(1)))
                            owner._queue.join()
                            self.assertEqual(owner.snapshot()["spool_pending_count"], 1)
                            spool = writer._active_spool_segment
                            self.assertIsNotNone(spool)
                            original_spool = spool.read_bytes()
                            original = path.read_bytes()
                            if fault == "replacement":
                                replacement = path.with_suffix(".replacement")
                                replacement.write_bytes(original)
                                replacement.replace(path)
                            elif fault in ("prefix_rewrite", "tail_rewrite"):
                                offset = 5 if fault == "prefix_rewrite" else len(original) - 4
                                path.write_bytes(original[:offset] + bytes([original[offset] ^ 1]) + original[offset+1:])
                            retained = path.read_bytes()
                            clock[0] = 101.0
                            for _ in range(200):
                                if owner.snapshot()["required_file_manual_recovery"]:
                                    break
                                threading.Event().wait(.01)
                            state = owner.snapshot()
                            self.assertTrue(state["required_file_manual_recovery"], "changed or open file was adopted")
                            self.assertEqual(state["required_file_availability"], "blocked")
                            self.assertEqual(state["spool_pending_count"], 1)
                            self.assertFalse(state["writes_drained"])
                            with self.assertRaises(FactPersistencePending):
                                owner.manifest_summary()
                            self.assertEqual(path.read_bytes(), retained)
                            self.assertEqual(spool.read_bytes(), original_spool)
                        finally:
                            closed = owner.close(2)
                        self.assertFalse(closed)
                        self.assertFalse(owner.snapshot()["writer_alive"])
                finally:
                    for handle in held:
                        handle.close()

    def test_spooled_bytes_remain_visible_until_owner_recovery(self):
        clock, blocked = [100.0], [True]
        original_open = Path.open

        def wait_state(owner, predicate):
            deadline = time.perf_counter() + 3
            while time.perf_counter() < deadline:
                state = owner.snapshot()
                if predicate(state):
                    return state
                threading.Event().wait(.01)
            self.fail(f'Owner state did not reach expected boundary: {state}')

        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / 'facts.csv'
            writer = SpotObservationFactWriter(path)
            self.assertTrue(writer.ensure_initialized())

            def failing_append(target, mode='r', *args, **kwargs):
                if target == path and mode == 'a' and blocked[0]:
                    raise PermissionError('fact unavailable while spool remains writable')
                return original_open(target, mode, *args, **kwargs)

            with patch.object(Path, 'open', failing_append), \
                    patch('backend.FacilityData.spot_observation_queue.time.monotonic', side_effect=lambda: clock[0]):
                owner = SpotObservationQueue(lambda: writer)
                try:
                    wait_state(owner, lambda state: state['initialization_state'] == 'ready')
                    self.assertTrue(owner.enqueue(observation()))
                    state = wait_state(owner, lambda state: state['completed_count'] == 1)
                    spool_files = list(Path(tmp).rglob('segment-*.jsonl'))
                    expected = sum(item.stat().st_size for item in spool_files)
                    self.assertGreater(expected, 0)
                    self.assertEqual(state.get('spool_pending_bytes'), expected,
                                     'spooled bytes disappeared after the memory queue drained')
                    self.assertEqual(state['spool_retained_bytes'], expected)
                    self.assertEqual(state['spool_pending_byte_limit'], 64 * 1024**2)
                    self.assertEqual(state['spool_usage_status'], 'measured')
                    self.assertEqual(state['pending_write_count'], 0)
                    with patch.object(Path, 'open', side_effect=AssertionError('snapshot opened file')), \
                            patch.object(Path, 'stat', side_effect=AssertionError('snapshot stated file')):
                        self.assertEqual(owner.snapshot()['spool_pending_bytes'], expected)
                    blocked[0] = False
                    clock[0] = 101.0
                    recovered = wait_state(owner, lambda state: state['spool_recovered_count'] == 1)
                    self.assertEqual(recovered['spool_pending_bytes'], 0)
                    self.assertEqual(recovered['spool_retained_bytes'], 0)
                    self.assertEqual(recovered['spool_usage_status'], 'measured')
                    self.assertEqual(recovered['write_failure_count'], 1)
                finally:
                    blocked[0] = False
                    closed = owner.close(3)
            self.assertFalse(closed, 'recovery erased the original write failure')
            self.assertEqual([row['spot_poll_seq'] for row in self.read_rows(path)], ['1'])

    def test_spool_enumeration_failure_preserves_pending_until_idle_recovery(self):
        clock, block_append, deny_listing = [100.0], [True], [False]
        original_open, original_scandir = Path.open, os.scandir
        denied_threads = []

        def wait_state(owner, predicate):
            deadline = time.perf_counter() + 3
            while time.perf_counter() < deadline:
                state = owner.snapshot()
                if predicate(state):
                    return state
                threading.Event().wait(.01)
            self.fail(f'Owner state did not reach expected boundary: {state}')

        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / 'facts.csv'
            writer = SpotObservationFactWriter(path)
            self.assertTrue(writer.ensure_initialized())
            spool_directory = path.with_name(path.name + '.failed.jsonl.segments-v1')

            def failing_append(target, mode='r', *args, **kwargs):
                if target == path and mode == 'a' and block_append[0]:
                    raise PermissionError('fact append unavailable')
                return original_open(target, mode, *args, **kwargs)

            def failing_listing(target):
                if Path(target) == spool_directory and deny_listing[0]:
                    denied_threads.append(threading.current_thread())
                    raise PermissionError('spool directory cannot be enumerated')
                return original_scandir(target)

            with patch.object(Path, 'open', failing_append), patch('os.scandir', side_effect=failing_listing), \
                    patch('backend.FacilityData.spot_observation_queue.time.monotonic', side_effect=lambda: clock[0]):
                owner = SpotObservationQueue(lambda: writer)
                try:
                    wait_state(owner, lambda state: state['initialization_state'] == 'ready')
                    self.assertTrue(owner.enqueue(observation()))
                    state = wait_state(owner, lambda state: state['completed_count'] == 1)
                    spool = writer._active_spool_segment
                    original = spool.read_bytes()
                    self.assertGreater(state['spool_pending_bytes'], 0)
                    deny_listing[0], clock[0] = True, 101.0
                    state = wait_state(owner, lambda state: state['spool_usage_failure_count'] > 0
                                       or state['spool_usage_checked_monotonic'] == 101.0)
                    self.assertEqual(state['spool_usage_status'], 'unknown',
                                     'unreadable spool directory was reported as measured empty')
                    self.assertEqual(state['spool_pending_bytes'], len(original))
                    self.assertEqual(state['spool_retained_bytes'], len(original))
                    self.assertEqual(state['spool_usage_error_type'], 'PermissionError')
                    state = wait_state(owner, lambda state: state['spool_recovery_failure_count'] == 1)
                    self.assertEqual(state['spool_pending_count'], 1)
                    self.assertEqual(state['spool_next_recovery_monotonic'], 103.0)
                    self.assertFalse(state['writes_drained'])
                    self.assertEqual(spool.read_bytes(), original)
                    self.assertTrue(denied_threads)
                    self.assertTrue(all(thread is owner._thread for thread in denied_threads))
                    deny_listing[0], block_append[0], clock[0] = False, False, 103.0
                    state = wait_state(owner, lambda state: state['spool_recovered_count'] == 1)
                    self.assertEqual(state['spool_pending_bytes'], 0)
                    self.assertEqual(state['spool_usage_status'], 'measured')
                    self.assertEqual(state['spool_usage_failure_count'], 1)
                    self.assertEqual(state['spool_recovery_failure_count'], 1)
                    self.assertEqual(state['write_failure_count'], 1)
                finally:
                    deny_listing[0] = block_append[0] = False
                    closed = owner.close(3)
            self.assertFalse(closed, 'recovery erased historical failures')
            self.assertEqual([row['spot_poll_seq'] for row in self.read_rows(path)], ['1'])

    def test_spool_preserves_admission_deadline_and_advances_after_recovery(self):
        clock, blocked = [100.0], [True]
        original_open = Path.open

        def wait_state(owner, predicate):
            deadline = time.perf_counter() + 3
            while time.perf_counter() < deadline:
                state = owner.snapshot()
                if predicate(state):
                    return state
                threading.Event().wait(.01)
            self.fail(f'Owner state did not reach expected boundary: {state}')

        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / 'facts.csv'
            writer = SpotObservationFactWriter(path)
            self.assertTrue(writer.ensure_initialized())

            def failing_append(target, mode='r', *args, **kwargs):
                if target == path and mode == 'a' and blocked[0]:
                    raise PermissionError('fact append unavailable')
                return original_open(target, mode, *args, **kwargs)

            with patch.object(Path, 'open', failing_append), \
                    patch('backend.FacilityData.spot_observation_queue.time.monotonic', side_effect=lambda: clock[0]):
                owner = SpotObservationQueue(lambda: writer)
                try:
                    wait_state(owner, lambda state: state['initialization_state'] == 'ready')
                    for seq in range(1, 21):
                        self.assertTrue(owner.enqueue(observation(seq)))
                    state = wait_state(owner, lambda state: state['completed_count'] == 20)
                    self.assertEqual(state['pending_write_count'], 0)
                    self.assertEqual(state['spool_pending_count'], 20)
                    self.assertEqual(state['oldest_pending_monotonic'], 100.0,
                                     'admission time was lost when events moved into the spool')
                    self.assertEqual(state['stage_due_monotonic'], 100.0)
                    clock[0] = 100.5
                    self.assertTrue(owner.enqueue(observation(21)))
                    state = wait_state(owner, lambda state: state['completed_count'] == 21)
                    self.assertEqual(state['oldest_pending_monotonic'], 100.0)
                    self.assertEqual(state['stage_due_monotonic'], 100.0)
                    self.assertEqual(state['spool_next_recovery_monotonic'], 101.0)
                    blocked[0], clock[0] = False, 101.0
                    state = wait_state(owner, lambda state: state['spool_recovered_count'] == 20)
                    self.assertEqual(state['spool_pending_count'], 1)
                    self.assertEqual(state['oldest_pending_monotonic'], 100.5)
                    self.assertEqual(state['stage_due_monotonic'], 100.5)
                    self.assertEqual(state['spool_timing_status'], 'known')
                    self.assertEqual(state['clock_domain'], clock_domain_id())
                    with patch.object(Path, 'open', side_effect=AssertionError('snapshot opened a file')):
                        self.assertEqual(owner.snapshot()['oldest_pending_monotonic'], 100.5)
                    clock[0] = 102.0
                    state = wait_state(owner, lambda state: state['spool_recovered_count'] == 21)
                    self.assertIsNone(state['oldest_pending_monotonic'])
                    self.assertIsNone(state['stage_due_monotonic'])
                    self.assertEqual(state['spool_timing_status'], 'empty')
                    self.assertEqual(state['write_failure_count'], 1)
                finally:
                    blocked[0] = False
                    closed = owner.close(3)
            self.assertFalse(closed)
            self.assertEqual([row['spot_poll_seq'] for row in self.read_rows(path)],
                             [str(seq) for seq in range(1, 22)])

    def test_missing_spool_segment_requires_manual_recovery(self):
        self._assert_changed_spool_requires_manual_recovery('missing')

    def test_preexisting_spool_clock_remains_unknown_until_its_rows_are_drained(self):
        for stored_clock in (None, 'previous-process', clock_domain_id()):
            with self.subTest(stored_clock=stored_clock), tempfile.TemporaryDirectory() as tmp:
                path = Path(tmp) / 'facts.csv'
                spool = Path(tmp) / 'legacy.jsonl'
                rows = []
                for seq in range(1, 22):
                    row = build_spot_observation_fact(observation(seq))
                    if stored_clock is not None:
                        row['_sfl_admission_v1'] = {'monotonic': 99.0, 'clock_domain': stored_clock}
                    rows.append(json.dumps(row) + '\n')
                spool.write_text(''.join(rows), encoding='utf-8')
                original = spool.read_bytes()
                clock = [100.0]

                def wait_state(owner, predicate):
                    deadline = time.perf_counter() + 3
                    while time.perf_counter() < deadline:
                        state = owner.snapshot()
                        if predicate(state):
                            return state
                        threading.Event().wait(.01)
                    self.fail(f'Owner state did not reach expected boundary: {state}')

                with patch('backend.FacilityData.spot_observation_queue.time.monotonic', side_effect=lambda: clock[0]):
                    writer = SpotObservationFactWriter(path, spool_path=spool)
                    owner = SpotObservationQueue(lambda: writer)
                    try:
                        state = wait_state(owner, lambda state: state['initialization_state'] == 'ready')
                        self.assertEqual(state['spool_pending_count'], 1)
                        self.assertIsNone(state['oldest_pending_monotonic'])
                        self.assertIsNone(state['stage_due_monotonic'])
                        self.assertEqual(state['spool_timing_status'], 'unknown')
                        clock[0] = 100.5
                        self.assertTrue(owner.enqueue(observation(22)))
                        state = wait_state(owner, lambda state: state['completed_count'] == 1)
                        self.assertEqual(state['spool_pending_count'], 2)
                        self.assertIsNone(state['oldest_pending_monotonic'])
                        clock[0] = 101.0
                        state = wait_state(owner, lambda state: state['spool_recovered_count'] == 1)
                        self.assertEqual(state['spool_pending_count'], 1)
                        self.assertEqual(state['oldest_pending_monotonic'], 100.5)
                        self.assertEqual(state['spool_timing_status'], 'known')
                        clock[0] = 102.0
                        state = wait_state(owner, lambda state: state['spool_recovered_count'] == 2)
                        self.assertEqual(state['spool_timing_status'], 'empty')
                        self.assertEqual(spool.read_bytes(), original)
                    finally:
                        closed = owner.close(3)
                self.assertTrue(closed)
                stored = self.read_rows(path)
                self.assertEqual([row['spot_poll_seq'] for row in stored], [str(seq) for seq in range(1, 23)])
                self.assertTrue(all('_sfl_admission_v1' not in row for row in stored))

    def test_replacement_during_spool_append_preserves_pending_identity(self):
        clock, changed = [100.0], []
        original_open = Path.open
        spool = None
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            path = root / 'facts.csv'
            retained = root / 'original-spool.jsonl'
            replacement = root / 'replacement.jsonl'
            replacement_bytes = b'unrelated replacement must remain unchanged\n'
            replacement.write_bytes(replacement_bytes)
            writer = SpotObservationFactWriter(path)
            self.assertTrue(writer.ensure_initialized())
            fact_bytes = path.read_bytes()

            def replaced_append(target, mode='r', *args, **kwargs):
                if target == path and mode == 'a':
                    raise PermissionError('fact temporarily unavailable')
                if target == spool and mode == 'ab' and not changed:
                    spool.rename(retained)
                    replacement.rename(spool)
                    changed.append(threading.current_thread())
                return original_open(target, mode, *args, **kwargs)

            def wait_for(predicate):
                deadline = time.perf_counter() + 3
                while not predicate() and time.perf_counter() < deadline:
                    threading.Event().wait(.01)
                self.assertTrue(predicate())

            with patch.object(Path, 'open', replaced_append), \
                    patch('backend.FacilityData.spot_observation_queue.time.monotonic', side_effect=lambda: clock[0]):
                owner = SpotObservationQueue(lambda: writer, config_generation=17)
                try:
                    wait_for(lambda: owner.snapshot()['initialization_state'] == 'ready')
                    self.assertTrue(owner.enqueue(observation(1)))
                    wait_for(lambda: owner.snapshot()['completed_count'] == 1)
                    spool = writer._active_spool_segment
                    original = spool.read_bytes()
                    self.assertEqual(json.loads(original)['spot_observation_key'], 'synthetic-A:1')
                    self.assertEqual(owner.snapshot()['spool_pending_count'], 1)
                    self.assertTrue(owner.enqueue(observation(2)))
                    wait_for(lambda: owner.snapshot()['completed_count'] == 2)
                    state = owner.snapshot()
                    self.assertEqual(changed, [owner._thread])
                    self.assertEqual(spool.read_bytes(), replacement_bytes)
                    self.assertEqual(retained.read_bytes(), original)
                    self.assertTrue(state['spool_manual_recovery'],
                                    'confirmed replacement remains eligible for automatic recovery')
                    self.assertFalse(state['accepting'])
                    self.assertEqual(state['config_generation'], 17)
                    self.assertEqual(state['spool_pending_count'], 1)
                    self.assertEqual(state['spool_pending_bytes'], len(original))
                    self.assertEqual(state['spool_usage_status'], 'unknown')
                    self.assertEqual(state['spool_recovered_count'], 0)
                    self.assertEqual(state['last_failed_observation_key'], 'synthetic-A:2')
                    self.assertGreater(state['write_failure_count'], 0)
                    self.assertEqual(state['spool_failure_count'], 1)
                    self.assertFalse(state['writes_drained'])
                    sample = next(s for s in owner.storage_pressure_samples() if s.sink_id == 'temperature_spool')
                    self.assertEqual(sample.availability, 'blocked')
                    self.assertTrue(sample.manual_recovery_required)
                    self.assertFalse(owner.enqueue(observation(3)))
                    clock[0] = 200.0
                    threading.Event().wait(.08)
                    self.assertEqual(owner.snapshot()['spool_recovered_count'], 0)
                    self.assertEqual(spool.read_bytes(), replacement_bytes)
                    self.assertEqual(retained.read_bytes(), original)
                finally:
                    closed = owner.close(3)
            self.assertFalse(closed)
            self.assertEqual(path.read_bytes(), fact_bytes)

    def test_truncated_spool_segment_requires_manual_recovery(self):
        self._assert_changed_spool_requires_manual_recovery('truncated')

    def test_replaced_or_rewritten_spool_requires_manual_recovery(self):
        for mutation in ('replaced', 'rewritten', 'directory_missing'):
            with self.subTest(mutation=mutation):
                self._assert_changed_spool_requires_manual_recovery(mutation)

    def test_spool_delete_retry_remains_required_without_new_observations(self):
        self.assert_spool_delete_retry_with_arrivals(add_arrival=False)

    def test_spool_delete_retry_keeps_new_admission_until_original_cleanup(self):
        self.assert_spool_delete_retry_with_arrivals(add_arrival=True)

    def test_spool_cleanup_close_preserves_queued_payload_and_reservation(self):
        self.assert_spool_delete_retry_with_arrivals(add_arrival=True, stop_pending=True)

    def assert_spool_delete_retry_with_arrivals(self, *, add_arrival, stop_pending=False):
        from backend.FacilityData.metadata_publication import MetadataFile

        clock, blocked, deny_delete = [100.0], [True], [True]
        original_open, original_delete = Path.open, MetadataFile.delete_on_close
        attempts = []
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / 'facts.csv'
            writer = SpotObservationFactWriter(path)
            self.assertTrue(writer.ensure_initialized())

            def fact_unavailable(target, mode='r', *args, **kwargs):
                if target == path and mode == 'a' and blocked[0]:
                    raise PermissionError('fact temporarily unavailable')
                return original_open(target, mode, *args, **kwargs)

            def delete(file_owner):
                attempts.append((file_owner.path, threading.current_thread(), clock[0]))
                if deny_delete[0]:
                    raise PermissionError('delete-only denial')
                return original_delete(file_owner)

            def wait_for(predicate):
                deadline = time.perf_counter() + 3
                while not predicate() and time.perf_counter() < deadline:
                    threading.Event().wait(.01)
                self.assertTrue(predicate(), owner.snapshot())

            with patch.object(Path, 'open', fact_unavailable), \
                    patch.object(MetadataFile, 'delete_on_close', delete), \
                    patch('backend.FacilityData.spot_observation_queue.time.monotonic', side_effect=lambda: clock[0]):
                owner = SpotObservationQueue(lambda: writer, config_generation=17)
                try:
                    wait_for(lambda: owner.snapshot()['initialization_state'] == 'ready')
                    self.assertTrue(owner.enqueue(observation(1)))
                    wait_for(lambda: owner.snapshot()['completed_count'] == 1)
                    spool = writer._active_spool_segment
                    original = spool.read_bytes()
                    stamp = writer._spool_file_stamps[spool]
                    blocked[0], clock[0] = False, 101.0
                    wait_for(lambda: owner.snapshot()['spool_recovery_failure_count'] == 1)
                    state = owner.snapshot()
                    self.assertEqual(state['spool_pending_count'], 0)
                    self.assertEqual(state['spool_pending_bytes'], 0)
                    self.assertEqual(state['spool_retained_bytes'], len(original))
                    self.assertEqual(state['spool_cleanup_pending_count'], 1)
                    self.assertEqual(state['spool_cleanup_pending_bytes'], len(original))
                    self.assertEqual(state['pending_payload_bytes'], 0)
                    self.assertEqual(state['spool_recovered_count'], 1)
                    self.assertEqual(state['config_generation'], 17)
                    self.assertEqual(writer._spool_file_stamps[spool], stamp)
                    self.assertEqual(spool.read_bytes(), original)
                    saved = path.read_bytes()
                    self.assertEqual([r['spot_observation_key'] for r in self.read_rows(path)], ['synthetic-A:1'])
                    pressure = next(s for s in owner.storage_pressure_samples(enabled=False)
                                    if s.sink_id == 'temperature_spool')
                    self.assertTrue(pressure.enabled, 'unremoved recovery file was treated as disabled/drained')
                    self.assertGreater(pressure.pending_recovery, 0)
                    self.assertEqual(pressure.oldest_pending_monotonic, 100.0)
                    self.assertFalse(owner._destination_release_ready())
                    self.assertFalse(state['writes_drained'])
                    self.assertEqual(len(attempts), 1)
                    clock[0] = 101.5
                    if add_arrival:
                        self.assertTrue(owner.enqueue(observation(2)))
                    threading.Event().wait(.15)
                    self.assertEqual(len(attempts), 1, 'retry ignored its scheduled delay')
                    if add_arrival:
                        self.assertEqual(owner.snapshot()['completed_count'], 1)
                        self.assertEqual(owner.snapshot()['budget_pending_count'], 1)
                        self.assertGreater(owner.snapshot()['pending_payload_bytes'], 0)
                        self.assertEqual(list(spool.parent.glob('*.jsonl')), [spool])
                        self.assertEqual(spool.read_bytes(), original)
                        self.assertEqual(path.read_bytes(), saved)
                        if stop_pending:
                            self.assertFalse(owner.close(3))
                            state = owner.snapshot()
                            self.assertFalse(state['writer_alive'])
                            self.assertEqual(state['accepted_count'], 2)
                            self.assertEqual(state['completed_count'], 1)
                            self.assertEqual(state['pending_write_count'], 1)
                            self.assertEqual(state['spool_cleanup_pending_count'], 1)
                            with owner._queue.mutex:
                                event = owner._queue.queue[0]
                                self.assertEqual(event.observation_key, 'synthetic-A:2')
                                self.assertEqual(json.loads(event.payload), observation(2))
                                self.assertEqual(state['pending_payload_bytes'], len(event.payload) + 2 * event.text_storage_bytes)
                                self.assertEqual(state['budget_pending_bytes'], len(event.payload) + 2 * event.text_storage_bytes)
                            self.assertEqual(state['budget_pending_count'], 1)
                            self.assertEqual(path.read_bytes(), saved)
                            self.assertEqual(spool.read_bytes(), original)
                            self.assertEqual(writer._spool_file_stamps[spool], stamp)
                            return
                    deny_delete[0], clock[0] = False, 102.0
                    wait_for(lambda: owner.snapshot()['spool_retained_bytes'] == 0)
                    if add_arrival:
                        wait_for(lambda: owner.snapshot()['completed_count'] == 2)
                    state = owner.snapshot()
                    self.assertEqual(attempts, [(spool, owner._thread, 101.0), (spool, owner._thread, 102.0)])
                    self.assertFalse(spool.exists())
                    if add_arrival:
                        self.assertEqual([r['spot_observation_key'] for r in self.read_rows(path)],
                                         ['synthetic-A:1', 'synthetic-A:2'])
                    else:
                        self.assertEqual(path.read_bytes(), saved)
                    self.assertEqual(state['spool_recovered_count'], 1)
                    self.assertEqual(state['spool_recovery_failure_count'], 1)
                    self.assertIsNone(state['spool_next_recovery_monotonic'])
                    self.assertEqual(state['pending_payload_bytes'], 0)
                    self.assertTrue(owner._destination_release_ready())
                    # Historical write failure remains even after physical recovery.
                    self.assertFalse(state['writes_drained'])
                    self.assertFalse(any(s.enabled for s in owner.storage_pressure_samples(enabled=False)))
                finally:
                    blocked[0] = False
                    closed = owner.close(3)
            self.assertFalse(closed)
            self.assertFalse(owner._thread.is_alive())

    def test_spool_cleanup_failure_at_restart_keeps_owner_retry_and_blocks_close(self):
        from backend.FacilityData.metadata_publication import MetadataFile

        clock, deny = [100.0], [True]
        original_delete = MetadataFile.delete_on_close
        attempts = []
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / 'facts.csv'
            seed = SpotObservationFactWriter(path)
            self.assertTrue(seed.ensure_initialized())
            seed._spool_fact(build_spot_observation_fact(observation(1)))
            spool = seed._active_spool_segment
            original = spool.read_bytes()

            def delete(file_owner):
                self.assertEqual(file_owner.path, spool)
                attempts.append((threading.current_thread(), clock[0]))
                if deny[0]:
                    raise PermissionError('cleanup remains unavailable')
                return original_delete(file_owner)

            with patch.object(MetadataFile, 'delete_on_close', delete):
                with self.assertRaises(PermissionError):
                    seed._flush_spool()
            saved = path.read_bytes()
            attempts.clear()
            for recover in (False, True):
                with self.subTest(recover=recover), \
                        patch.object(MetadataFile, 'delete_on_close', delete), \
                        patch('backend.FacilityData.spot_observation_queue.time.monotonic', side_effect=lambda: clock[0]):
                    writer = SpotObservationFactWriter(path)
                    owner = SpotObservationQueue(lambda: writer, config_generation=18)

                    def wait_for(predicate):
                        deadline = time.perf_counter() + 3
                        while not predicate() and time.perf_counter() < deadline:
                            threading.Event().wait(.01)
                        self.assertTrue(predicate(), owner.snapshot())

                    try:
                        wait_for(lambda: owner.snapshot()['initialization_state'] != 'pending')
                        state = owner.snapshot()
                        self.assertEqual(state['initialization_state'], 'ready')
                        self.assertTrue(state['writer_alive'])
                        self.assertEqual(state['spool_pending_count'], 0)
                        self.assertEqual(state['spool_pending_bytes'], 0)
                        self.assertEqual(state['spool_retained_bytes'], len(original))
                        self.assertEqual(state['spool_cleanup_pending_count'], 1)
                        self.assertEqual(state['spool_cleanup_pending_bytes'], len(original))
                        self.assertEqual(state['pending_payload_bytes'], 0)
                        self.assertEqual(state['spool_recovery_failure_count'], 1)
                        self.assertFalse(state['writes_drained'])
                        self.assertFalse(owner.request_retirement())
                        self.assertFalse(owner._stop.is_set())
                        self.assertEqual(path.read_bytes(), saved)
                        self.assertEqual(spool.read_bytes(), original)
                        if recover:
                            deny[0] = False
                            clock[0] = state['spool_next_recovery_monotonic']
                            wait_for(lambda: owner.snapshot()['spool_cleanup_pending_count'] == 0)
                            wait_for(lambda: not owner.snapshot()['writer_alive'])
                            self.assertEqual(owner.snapshot()['spool_recovery_failure_count'], 1)
                            self.assertTrue(owner.snapshot()['writes_drained'])
                            self.assertFalse(spool.exists())
                        else:
                            clock[0] = state['spool_next_recovery_monotonic']
                            wait_for(lambda: owner.snapshot()['spool_recovery_failure_count'] == 2)
                            self.assertEqual(owner.snapshot()['spool_next_recovery_monotonic'], clock[0] + 2)
                            self.assertEqual(owner.snapshot()['spool_retained_bytes'], len(original))
                            self.assertEqual(spool.read_bytes(), original)
                            self.assertEqual(path.read_bytes(), saved)
                    finally:
                        closed = owner.close(3)
                    self.assertEqual(closed, recover)
                    self.assertEqual(path.read_bytes(), saved)
                    self.assertEqual(spool.exists(), not recover)
                    self.assertFalse(owner._thread.is_alive())
                    self.assertEqual(owner.snapshot()['budget_pending_bytes'], 0)
                    clock[0] += 10
            self.assertEqual(len(attempts), 4)
            self.assertEqual([r['spot_observation_key'] for r in self.read_rows(path)], ['synthetic-A:1'])

    def test_spool_delete_replacement_keeps_actual_owner_and_stored_identity(self):
        from backend.FacilityData.metadata_publication import MetadataFile

        clock, blocked, changed = [100.0], [True], []
        original_open, original_cleanup_open = Path.open, MetadataFile.open
        spool = None
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            path = root / 'facts.csv'
            retained, replacement = root / 'original.jsonl', root / 'replacement.jsonl'
            writer = SpotObservationFactWriter(path)
            self.assertTrue(writer.ensure_initialized())

            def fact_unavailable(target, mode='r', *args, **kwargs):
                if target == path and mode == 'a' and blocked[0]:
                    raise PermissionError('fact temporarily unavailable')
                return original_open(target, mode, *args, **kwargs)

            def replaced_cleanup_open(file_owner):
                if file_owner.path == spool and not changed:
                    spool.rename(retained)
                    replacement.rename(spool)
                    changed.append(threading.current_thread())
                return original_cleanup_open(file_owner)

            def wait_for(predicate):
                deadline = time.perf_counter() + 3
                while not predicate() and time.perf_counter() < deadline:
                    threading.Event().wait(.01)
                self.assertTrue(predicate())

            with patch.object(Path, 'open', fact_unavailable), \
                    patch.object(MetadataFile, 'open', replaced_cleanup_open), \
                    patch('backend.FacilityData.spot_observation_queue.time.monotonic', side_effect=lambda: clock[0]):
                owner = SpotObservationQueue(lambda: writer, config_generation=17)
                try:
                    wait_for(lambda: owner.snapshot()['initialization_state'] == 'ready')
                    self.assertTrue(owner.enqueue(observation(1)))
                    wait_for(lambda: owner.snapshot()['completed_count'] == 1)
                    spool = writer._active_spool_segment
                    original = spool.read_bytes()
                    replacement.write_bytes(original)
                    os.utime(replacement, ns=(spool.stat().st_atime_ns, spool.stat().st_mtime_ns))
                    blocked[0], clock[0] = False, 101.0
                    wait_for(lambda: owner.snapshot()['spool_manual_recovery'])
                    state = owner.snapshot()
                    self.assertEqual(changed, [owner._thread])
                    self.assertEqual(spool.read_bytes(), original)
                    self.assertEqual(retained.read_bytes(), original)
                    self.assertEqual([r['spot_observation_key'] for r in self.read_rows(path)], ['synthetic-A:1'])
                    self.assertEqual(writer._spool_read_offsets[spool], len(original))
                    self.assertEqual(writer.spool_pending_count(), 0)
                    # The owner keeps its last measured spool usage with an
                    # explicit unknown marker; it cannot verify the replaced file.
                    self.assertEqual(state['spool_pending_count'], 1)
                    self.assertEqual(state['spool_pending_bytes'], len(original))
                    self.assertEqual(state['spool_usage_status'], 'unknown')
                    self.assertEqual(state['config_generation'], 17)
                    self.assertEqual(state['spool_recovery_failure_count'], 1)
                    self.assertIsNone(state['spool_next_recovery_monotonic'])
                    self.assertFalse(state['accepting'])
                    self.assertFalse(state['writes_drained'])
                    self.assertFalse(owner.enqueue(observation(2)))
                    pressure = next(s for s in owner.storage_pressure_samples() if s.sink_id == 'temperature_spool')
                    self.assertEqual(pressure.availability, 'blocked')
                    self.assertTrue(pressure.manual_recovery_required)
                    saved = path.read_bytes()
                    clock[0] = 200.0
                    threading.Event().wait(.08)
                    self.assertEqual(path.read_bytes(), saved)
                    self.assertEqual(spool.read_bytes(), original)
                    self.assertEqual(retained.read_bytes(), original)
                    self.assertEqual(changed, [owner._thread])
                    self.assertIsNone(writer._spool_cleanup_owner)
                finally:
                    blocked[0] = False
                    closed = owner.close(3)
            self.assertFalse(closed)
            self.assertEqual(path.read_bytes(), saved)

    def test_spool_replacement_at_read_open_requires_manual_recovery(self):
        self._assert_changed_spool_requires_manual_recovery('replaced_at_read')

    def test_spool_replacement_after_read_requires_manual_recovery(self):
        self._assert_changed_spool_requires_manual_recovery('replaced_after_read')

    def _assert_changed_spool_requires_manual_recovery(self, mutation):
        clock, blocked = [100.0], [True]
        replacement_done = [False]
        spool = None
        original_open = Path.open
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / 'facts.csv'
            writer = SpotObservationFactWriter(path)
            self.assertTrue(writer.ensure_initialized())

            def failing_append(target, mode='r', *args, **kwargs):
                if target == path and mode == 'a' and blocked[0]:
                    raise PermissionError('fact append unavailable')
                if (mutation == 'replaced_at_read' and not blocked[0] and target == spool
                        and mode == 'rb' and not replacement_done[0]):
                    replacement = Path(tmp) / 'replacement.jsonl'
                    replacement.write_bytes(original)
                    replacement.replace(target)
                    replacement_done[0] = True
                if (mutation == 'replaced_after_read' and not blocked[0] and target == spool
                        and mode == 'rb' and not replacement_done[0]):
                    handle = original_open(target, mode, *args, **kwargs)

                    class ReplaceAfterClose:
                        def __enter__(self):
                            return self

                        def __getattr__(self, name):
                            return getattr(handle, name)

                        def __exit__(self, *exc):
                            result = handle.__exit__(*exc)
                            replacement = Path(tmp) / 'replacement.jsonl'
                            replacement.write_bytes(original)
                            replacement.replace(target)
                            replacement_done[0] = True
                            return result

                    return ReplaceAfterClose()
                return original_open(target, mode, *args, **kwargs)

            with patch.object(Path, 'open', failing_append), \
                    patch('backend.FacilityData.spot_observation_queue.time.monotonic', side_effect=lambda: clock[0]):
                owner = SpotObservationQueue(lambda: writer)
                try:
                    deadline = time.perf_counter() + 3
                    while owner.snapshot()['initialization_state'] != 'ready' and time.perf_counter() < deadline:
                        threading.Event().wait(.01)
                    self.assertEqual(owner.snapshot()['initialization_state'], 'ready')
                    self.assertTrue(owner.enqueue(observation()))
                    owner._queue.join()
                    spool = writer._active_spool_segment
                    original = spool.read_bytes()
                    self.assertEqual(owner.snapshot()['spool_pending_bytes'], len(original))
                    if mutation == 'missing':
                        spool.unlink()
                    elif mutation == 'truncated':
                        spool.write_bytes(b'')
                    elif mutation == 'replaced':
                        original_inode = spool.stat().st_ino
                        replacement = Path(tmp) / 'replacement.jsonl'
                        replacement.write_bytes(original)
                        replacement.replace(spool)
                        self.assertNotEqual(spool.stat().st_ino, original_inode)
                    elif mutation == 'rewritten':
                        original_stat = spool.stat()
                        spool.write_bytes(original)
                        os.utime(spool, ns=(original_stat.st_atime_ns, original_stat.st_mtime_ns + 100_000_000))
                    elif mutation == 'directory_missing':
                        spool.unlink()
                        spool.parent.rmdir()
                    elif mutation in ('replaced_at_read', 'replaced_after_read'):
                        pass  # The file operation boundary above triggers the mutation.
                    else:
                        self.fail(f'Unknown fixture mutation: {mutation}')
                    blocked[0], clock[0] = False, 101.0
                    deadline = time.perf_counter() + 3
                    while owner.snapshot()['spool_next_recovery_monotonic'] == 101.0 and time.perf_counter() < deadline:
                        threading.Event().wait(.01)
                    state = owner.snapshot()
                    if mutation in ('replaced_at_read', 'replaced_after_read'):
                        self.assertTrue(replacement_done[0])
                    self.assertTrue(state['spool_manual_recovery'], 'changed accepted spool was silently accepted')
                    self.assertEqual(state['spool_pending_count'], 1)
                    self.assertEqual(state['spool_pending_bytes'], len(original))
                    self.assertEqual(state['spool_usage_status'], 'unknown')
                    self.assertFalse(state['accepting'])
                    self.assertFalse(state['writes_drained'])
                    self.assertEqual(state['spool_recovered_count'], 0)
                    spool.parent.mkdir(exist_ok=True)
                    spool.write_bytes(original)
                    clock[0] = 200.0
                    threading.Event().wait(.08)
                    self.assertTrue(owner.snapshot()['spool_manual_recovery'])
                    self.assertEqual(self.read_rows(path), [])
                finally:
                    blocked[0] = False
                    closed = owner.close(3)
            self.assertFalse(closed)

    def test_write_failure_invalidates_prior_fact_access(self):
        original_open = Path.open
        clock, locked, probes = [100.0], [False], []
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "facts.csv"
            writer = SpotObservationFactWriter(path)
            self.assertTrue(writer.ensure_initialized())

            def failed_access(target, mode="r", *args, **kwargs):
                if target == path and mode == "r+b":
                    probes.append(clock[0])
                if target == path and locked[0] and mode in ("a", "r+b"):
                    raise PermissionError("synthetic destination lock after startup")
                return original_open(target, mode, *args, **kwargs)

            with patch.object(Path, "open", failed_access), \
                    patch("backend.FacilityData.spot_observation_queue.time.monotonic", side_effect=lambda: clock[0]):
                owner = SpotObservationQueue(lambda: writer)
                try:
                    for _ in range(100):
                        if owner.snapshot()["required_file_availability"] == "available":
                            break
                        threading.Event().wait(.01)
                    self.assertEqual(owner.snapshot()["required_file_availability"], "available")
                    locked[0] = True
                    self.assertTrue(owner.enqueue(observation()))
                    owner._queue.join()
                    state = owner.snapshot()
                    self.assertEqual(state["write_failure_count"], 1)
                    self.assertEqual(state["spool_pending_count"], 1)
                    self.assertEqual(state["required_file_availability"], "unknown",
                                     "old access success survived an actual write failure")
                    self.assertEqual(state["required_file_last_success_monotonic"], 100.0)
                    self.assertEqual(state["required_file_next_probe_monotonic"], 101.0)
                    clock[0] = 100.99
                    threading.Event().wait(.08)
                    self.assertEqual(probes, [100.0])
                    clock[0] = 101.0
                    for _ in range(100):
                        if owner.snapshot()["required_file_availability"] == "blocked":
                            break
                        threading.Event().wait(.01)
                    self.assertEqual(owner.snapshot()["required_file_availability"], "blocked")
                    self.assertEqual(owner.snapshot()["write_failure_count"], 1)
                    self.assertFalse(owner.snapshot()["writes_drained"])
                finally:
                    owner.close(2)

    def test_fact_and_spool_destinations_probe_independently_without_arrivals(self):
        clock, blocked, attempts = [100.0], [True], []
        original_mkstemp = tempfile.mkstemp
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / 'log' / 'facts.csv'
            spool = Path(tmp) / 'recovery' / 'legacy.jsonl'
            spool_directory = spool.with_name(spool.name + '.segments-v1')
            writer = SpotObservationFactWriter(path, spool_path=spool)
            self.assertTrue(writer.ensure_initialized())

            def failed_probe(*args, **kwargs):
                target = Path(kwargs['dir'])
                attempts.append((target, clock[0], threading.current_thread()))
                if target == spool_directory and blocked[0]:
                    raise PermissionError('spool destination unavailable')
                return original_mkstemp(*args, **kwargs)

            def wait_state(owner, predicate):
                deadline = time.perf_counter() + 3
                while time.perf_counter() < deadline:
                    state = owner.snapshot()
                    if predicate(state):
                        return state
                    threading.Event().wait(.01)
                self.fail(f'Owner state did not reach expected boundary: {state}')

            with patch('tempfile.mkstemp', side_effect=failed_probe), \
                    patch('backend.FacilityData.spot_observation_queue.time.monotonic', side_effect=lambda: clock[0]):
                owner = SpotObservationQueue(lambda: writer, config_generation=7)
                try:
                    state = wait_state(owner, lambda state: state['required_file_availability'] == 'available')
                    destinations = {item['sink_id']: item for item in state.get('storage_destinations', ())}
                    self.assertEqual(set(destinations), {'temperature_fact', 'temperature_spool'},
                                     'required fact/spool destinations were not independently checked')
                    self.assertEqual(destinations['temperature_fact']['probe_status'], 'available')
                    self.assertEqual(destinations['temperature_spool']['probe_status'], 'blocked')
                    self.assertEqual(destinations['temperature_spool']['next_probe_monotonic'], 101.0)
                    self.assertEqual(destinations['temperature_spool']['probe_failure_count'], 1)
                    self.assertNotEqual(destinations['temperature_fact']['destination_key'],
                                        destinations['temperature_spool']['destination_key'])
                    self.assertEqual(state['accepted_count'], 0)
                    self.assertEqual(state['pending_payload_bytes'], 0)
                    controller = StoragePressureController()
                    with patch.object(Path, 'open', side_effect=AssertionError('pressure sample opened file')), \
                            patch.object(Path, 'stat', side_effect=AssertionError('pressure sample statted file')):
                        samples = owner.storage_pressure_samples()
                    decision = controller.evaluate(samples, now_monotonic=100.0)
                    self.assertEqual(decision.state, 'PERSISTENCE_BLOCKED',
                                     'unavailable spool was omitted from required storage pressure')
                    self.assertEqual(decision.current_storage_availability, 'blocked')
                    self.assertEqual({sample.sink_id for sample in samples}, set(destinations))
                    for sample in samples:
                        self.assertEqual(sample.config_generation, 7)
                        self.assertEqual(sample.destination_key, destinations[sample.sink_id]['destination_key'])
                        self.assertEqual(sample.pending_count, 0)
                        self.assertTrue(sample.writer_alive)
                    with patch.object(Path, 'open', side_effect=AssertionError('snapshot opened file')):
                        self.assertEqual(len(owner.snapshot()['storage_destinations']), 2)
                    clock[0] = 100.99
                    threading.Event().wait(.08)
                    self.assertEqual([at for target, at, _ in attempts if target == spool_directory], [100.0])
                    blocked[0], clock[0] = False, 101.0
                    state = wait_state(owner, lambda state: all(item['probe_status'] == 'available'
                                       for item in state['storage_destinations']))
                    spool_state = next(item for item in state['storage_destinations']
                                       if item['sink_id'] == 'temperature_spool')
                    self.assertEqual(spool_state['probe_failure_count'], 1)
                    self.assertEqual(spool_state['last_probe_success_monotonic'], 101.0)
                    self.assertEqual(spool_state['next_probe_monotonic'], 102.0)
                    for now, expected in ((101.0, 'PRESSURED'), (102.0, 'PRESSURED'), (103.0, 'NORMAL')):
                        decision = controller.evaluate(owner.storage_pressure_samples(), now_monotonic=now)
                        self.assertEqual(decision.state, expected)
                        self.assertEqual(decision.current_storage_availability, 'available')
                    self.assertTrue(all(thread is owner._thread for _, _, thread in attempts))
                    self.assertEqual(state['accepted_count'], 0)
                    self.assertEqual(state['pending_payload_bytes'], 0)
                    self.assertEqual(list(Path(tmp).rglob('.sfl-storage-probe-*')), [])
                finally:
                    blocked[0] = False
                    closed = owner.close(3)
            self.assertTrue(closed)

    def test_idle_probe_pressure_ages_at_its_actual_destination(self):
        for sink_id in ('temperature_fact', 'temperature_spool'):
            with self.subTest(sink_id=sink_id), tempfile.TemporaryDirectory() as tmp:
                clock, hold = [100.0], [False]
                started, release = threading.Event(), threading.Event()
                path = Path(tmp) / 'log' / 'facts.csv'
                spool = Path(tmp) / 'recovery' / 'failed.jsonl'
                writer = SpotObservationFactWriter(path, spool_path=spool)
                self.assertTrue(writer.ensure_initialized())
                directory = path.parent if sink_id == 'temperature_fact' else writer.spool_write_directory
                original_open = Path.open

                def delayed_probe(target, mode='r', *args, **kwargs):
                    if (hold[0] and target.parent == directory and target.name.startswith('.sfl-storage-probe-')
                            and mode == 'rb'):
                        started.set()
                        if not release.wait(10):
                            raise TimeoutError('test did not release idle probe')
                    return original_open(target, mode, *args, **kwargs)

                with patch.object(Path, 'open', delayed_probe), \
                        patch('backend.FacilityData.spot_observation_queue.time.monotonic',
                              side_effect=lambda: clock[0]):
                    owner = SpotObservationQueue(lambda: writer, config_generation=9)
                    try:
                        for _ in range(200):
                            if owner.snapshot()['required_file_availability'] == 'available':
                                break
                            threading.Event().wait(.01)
                        self.assertEqual(owner.snapshot()['required_file_availability'], 'available')
                        hold[0], clock[0] = True, 101.0
                        self.assertTrue(started.wait(2))
                        with patch.object(Path, 'open', side_effect=AssertionError('sample opened file')), \
                                patch.object(Path, 'stat', side_effect=AssertionError('sample statted file')):
                            samples = owner.storage_pressure_samples(enabled=False)
                        selected = next(sample for sample in samples if sample.sink_id == sink_id)
                        self.assertEqual(selected.oldest_pending_monotonic, 101.0,
                                         'active probe lost its original destination stage clock')
                        self.assertEqual(selected.stage_due_monotonic, 101.0)
                        self.assertEqual(selected.pending_bytes, 128)
                        self.assertEqual(sum(sample.pending_bytes for sample in samples), 128)
                        self.assertEqual(owner.snapshot()['pending_write_count'], 0)
                        controller = StoragePressureController()
                        self.assertEqual(controller.evaluate(samples, now_monotonic=101.25).state, 'NORMAL')
                        delayed = controller.evaluate(owner.storage_pressure_samples(enabled=False),
                                                      now_monotonic=103.25)
                        self.assertEqual(delayed.state, 'PRESSURED')
                        self.assertEqual(delayed.max_stage_overdue_seconds, 2.25)
                        self.assertAlmostEqual(delayed.max_occupancy_ratio, 128 / (16 * 1024**2))
                        self.assertNotIn('pending_clock_unavailable', delayed.reasons)
                    finally:
                        hold[0] = False
                        release.set()
                        self.assertTrue(owner.close(3))
                    final_samples = owner.storage_pressure_samples(enabled=False)
                    self.assertTrue(all(sample.pending_bytes == 0 for sample in final_samples))
                    self.assertEqual(StoragePressureController().evaluate(final_samples,
                                     now_monotonic=104.0).state, 'NORMAL')
                self.assertEqual(list(Path(tmp).rglob('.sfl-storage-probe-*')), [])

    def test_fact_destinations_recheck_after_idle_storage_loss(self):
        clock, blocked, attempts = [100.0], [False], []
        original_mkstemp = tempfile.mkstemp
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / 'facts.csv'
            writer = SpotObservationFactWriter(path)
            spool_directory = writer.spool_write_directory

            def probe_access(*args, **kwargs):
                if Path(kwargs['dir']) == spool_directory:
                    attempts.append(clock[0])
                    if blocked[0]:
                        raise PermissionError('storage lost after successful startup')
                return original_mkstemp(*args, **kwargs)

            def wait_probe(owner, checked):
                deadline = time.perf_counter() + 2
                while time.perf_counter() < deadline:
                    probes = owner.snapshot()['storage_destinations']
                    state = next((p for p in probes if p['sink_id'] == 'temperature_spool'), {})
                    if state.get('last_probe_monotonic') == checked:
                        return state
                    threading.Event().wait(.01)
                self.fail(f'Idle destination was not rechecked at {checked}: {state}')

            with patch('tempfile.mkstemp', side_effect=probe_access), \
                    patch('backend.FacilityData.spot_observation_queue.time.monotonic', side_effect=lambda: clock[0]):
                owner = SpotObservationQueue(lambda: writer)
                try:
                    self.assertEqual(wait_probe(owner, 100.0)['probe_status'], 'available')
                    blocked[0] = True
                    for checked, due in ((101., 102.), (102., 104.), (104., 108.),
                                         (108., 116.), (116., 132.), (132., 162.)):
                        clock[0] = checked
                        state = wait_probe(owner, checked)
                        self.assertEqual(state['probe_status'], 'blocked')
                        self.assertEqual(state['next_probe_monotonic'], due)
                        before = len(attempts)
                        clock[0] = due - .01
                        threading.Event().wait(.06)
                        self.assertEqual(len(attempts), before)
                    blocked[0], clock[0] = False, 162.0
                    state = wait_probe(owner, 162.0)
                    self.assertEqual(state['probe_status'], 'available')
                    self.assertEqual(state['probe_failure_count'], 6)
                    self.assertEqual(state['next_probe_monotonic'], 163.0)
                    self.assertEqual(state['retry_delay_sec'], 1.0)
                    self.assertEqual(owner.snapshot()['accepted_count'], 0)
                    self.assertEqual(owner.snapshot()['pending_payload_bytes'], 0)
                finally:
                    closed = owner.close(3)
                self.assertTrue(closed)
                before = len(attempts)
                clock[0] = 1000.0
                threading.Event().wait(.1)
                self.assertEqual(len(attempts), before)

    def test_changed_destination_probe_requires_manual_recovery(self):
        original_replace = os.replace
        clock, changed = [100.0], []
        with tempfile.TemporaryDirectory() as tmp:
            writer = SpotObservationFactWriter(Path(tmp) / 'facts.csv')
            self.assertTrue(writer.ensure_initialized())
            original_fact = writer.output_path.read_bytes()
            spool_directory = writer.spool_write_directory

            def replace_probe(source, target):
                original_replace(source, target)
                if Path(target).parent == spool_directory:
                    foreign = spool_directory / 'foreign-file'
                    foreign.write_bytes(b'preserve a file owned by someone else')
                    original_replace(foreign, target)
                    changed.append(Path(target))

            with patch('os.replace', side_effect=replace_probe), \
                    patch('backend.FacilityData.spot_observation_queue.time.monotonic', side_effect=lambda: clock[0]):
                owner = SpotObservationQueue(lambda: writer)
                try:
                    deadline = time.perf_counter() + 2
                    while time.perf_counter() < deadline:
                        state = owner.snapshot()
                        if state['initialization_state'] == 'ready':
                            break
                        threading.Event().wait(.01)
                    spool = next(item for item in state['storage_destinations']
                                 if item['sink_id'] == 'temperature_spool')
                    self.assertTrue(spool['manual_recovery_required'])
                    self.assertEqual(spool['probe_status'], 'blocked')
                    self.assertFalse(state['writes_drained'],
                                     'uncertain probe ownership was reported as a clean closeout')
                    self.assertFalse(state['accepting'])
                    self.assertEqual(owner.enqueue_detailed(observation()).status, 'REJECTED_UNAVAILABLE')
                    with self.assertRaises(FactPersistencePending):
                        owner.manifest_summary()
                    clock[0] = 1000.0
                    threading.Event().wait(.1)
                    self.assertEqual(len(changed), 1, 'manual recovery restarted automatic probes')
                    self.assertEqual(changed[0].read_bytes(), b'preserve a file owned by someone else')
                    self.assertEqual(writer.output_path.read_bytes(), original_fact)
                    self.assertEqual(owner.snapshot()['pending_payload_bytes'], 0)
                finally:
                    closed = owner.close(3)
            self.assertFalse(closed)

    def test_failed_probe_cleanup_stops_automatic_retries(self):
        original_unlink = Path.unlink
        clock, retained = [100.0], []
        with tempfile.TemporaryDirectory() as tmp:
            writer = SpotObservationFactWriter(Path(tmp) / 'facts.csv')
            self.assertTrue(writer.ensure_initialized())
            original_fact = writer.output_path.read_bytes()
            spool_directory = writer.spool_write_directory

            def failed_cleanup(path, *args, **kwargs):
                if path.parent == spool_directory and path.name.startswith('.sfl-storage-probe-'):
                    retained.append(path)
                    raise PermissionError('probe cleanup denied')
                return original_unlink(path, *args, **kwargs)

            with patch.object(Path, 'unlink', failed_cleanup), \
                    patch('backend.FacilityData.spot_observation_queue.time.monotonic', side_effect=lambda: clock[0]):
                owner = SpotObservationQueue(lambda: writer)
                try:
                    deadline = time.perf_counter() + 2
                    while time.perf_counter() < deadline:
                        state = owner.snapshot()
                        if state['initialization_state'] == 'ready':
                            break
                        threading.Event().wait(.01)
                    spool = next(item for item in state['storage_destinations']
                                 if item['sink_id'] == 'temperature_spool')
                    self.assertTrue(spool['manual_recovery_required'],
                                    'unremoved probe files must not be retried as ordinary access failures')
                    self.assertIsNone(spool['next_probe_monotonic'])
                    self.assertFalse(state['writes_drained'])
                    before = tuple(retained)
                    self.assertEqual(len(before), 1)
                    clock[0] = 1000.0
                    threading.Event().wait(.12)
                    self.assertEqual(tuple(retained), before)
                    self.assertTrue(retained[0].exists())
                    self.assertEqual(writer.output_path.read_bytes(), original_fact)
                    self.assertEqual(owner.snapshot()['pending_payload_bytes'], 0)
                finally:
                    closed = owner.close(3)
            self.assertFalse(closed)

    def test_required_fact_access_retry_is_bounded_and_stops_on_close(self):
        original_open = Path.open
        clock, attempts = [100.0], []
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "facts.csv"
            writer = SpotObservationFactWriter(path)
            self.assertTrue(writer.ensure_initialized())

            def locked_open(target, mode="r", *args, **kwargs):
                if target == path and mode == "r+b":
                    attempts.append(clock[0])
                    raise PermissionError("persistent synthetic file lock")
                return original_open(target, mode, *args, **kwargs)

            with patch.object(Path, "open", locked_open), \
                    patch("backend.FacilityData.spot_observation_queue.time.monotonic", side_effect=lambda: clock[0]):
                owner = SpotObservationQueue(lambda: writer)
                try:
                    for count, delay in enumerate([1, 2, 4, 8, 16, 30, 30], 1):
                        for _ in range(100):
                            if owner.snapshot()["required_file_failure_count"] == count:
                                break
                            threading.Event().wait(.01)
                        state = owner.snapshot()
                        self.assertEqual(state["required_file_failure_count"], count)
                        due = clock[0] + delay
                        self.assertEqual(state["required_file_next_probe_monotonic"], due)
                        clock[0] = due - .01
                        threading.Event().wait(.08)
                        self.assertEqual(len(attempts), count)
                        clock[0] = due
                finally:
                    owner.close(2)
                before = len(attempts)
                clock[0] += 60
                threading.Event().wait(.08)
                self.assertFalse(owner.snapshot()["writer_alive"])
                self.assertEqual(len(attempts), before)

    def test_required_fact_disappearance_and_close_failure_stay_manual(self):
        original_open = Path.open
        for failure in ("deleted_before_open", "close_unconfirmed"):
            with self.subTest(failure=failure), tempfile.TemporaryDirectory() as tmp:
                path = Path(tmp) / "facts.csv"
                writer = SpotObservationFactWriter(path)
                self.assertTrue(writer.ensure_initialized())
                original = path.read_bytes()

                class FailedClose:
                    def __init__(self, handle):
                        self.handle = handle

                    def __enter__(self):
                        return self.handle

                    def __exit__(self, *args):
                        self.handle.close()
                        raise OSError("synthetic unconfirmed close")

                def changed_access(target, mode="r", *args, **kwargs):
                    if target == path and mode == "r+b":
                        if failure == "deleted_before_open":
                            target.unlink()
                        else:
                            return FailedClose(original_open(target, mode, *args, **kwargs))
                    return original_open(target, mode, *args, **kwargs)

                with patch.object(Path, "open", changed_access):
                    owner = SpotObservationQueue(lambda: writer)
                    try:
                        owner._thread.join(2)
                        state = owner.snapshot()
                        self.assertFalse(state["writer_alive"])
                        self.assertTrue(state["required_file_manual_recovery"])
                        self.assertEqual(state["required_file_availability"], "blocked")
                        self.assertFalse(state["writes_drained"])
                        self.assertEqual(owner.enqueue_detailed(observation()).status, "REJECTED_UNAVAILABLE")
                        self.assertIsNone(state["required_file_next_probe_monotonic"])
                    finally:
                        owner.close(2)
                if failure == "deleted_before_open":
                    self.assertFalse(path.exists(), "probe recreated a removed original")
                else:
                    self.assertEqual(path.read_bytes(), original)

    def test_fact_handle_timestamp_difference_is_not_file_replacement(self):
        original_fstat = os.fstat
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "facts.csv"
            writer = SpotObservationFactWriter(path)
            self.assertTrue(writer.ensure_initialized())

            def different_creation_time(fd):
                info = original_fstat(fd)
                fields = {name: getattr(info, name) for name in
                          ("st_mode", "st_dev", "st_ino", "st_size", "st_mtime_ns", "st_ctime_ns")}
                fields["st_ctime_ns"] = path.stat().st_ctime_ns + 12345
                return SimpleNamespace(**fields)

            with patch.object(os, "fstat", different_creation_time):
                owner = SpotObservationQueue(lambda: writer)
                try:
                    for _ in range(100):
                        if owner.snapshot()["required_file_availability"] != "unknown":
                            break
                        threading.Event().wait(.01)
                    state = owner.snapshot()
                    self.assertEqual(state["required_file_availability"], "available")
                    self.assertFalse(state["required_file_manual_recovery"])
                finally:
                    owner.close(2)

    def test_replaced_fact_during_access_retry_requires_manual_recovery(self):
        original_open = Path.open
        attempted = threading.Event()
        clock = [100.0]
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "facts.csv"
            writer = SpotObservationFactWriter(path)
            self.assertTrue(writer.ensure_initialized())
            original, before = path.read_bytes(), path.stat()

            def locked_open(target, mode="r", *args, **kwargs):
                if target == path and mode == "r+b" and clock[0] == 100.0:
                    attempted.set()
                    raise PermissionError("synthetic lock before file replacement")
                return original_open(target, mode, *args, **kwargs)

            with patch.object(Path, "open", locked_open), \
                    patch("backend.FacilityData.spot_observation_queue.time.monotonic", side_effect=lambda: clock[0]):
                owner = SpotObservationQueue(lambda: writer)
                try:
                    self.assertTrue(attempted.wait(2))
                    for _ in range(100):
                        if owner.snapshot().get("required_file_availability") == "blocked":
                            break
                        threading.Event().wait(.01)
                    self.assertEqual(owner.snapshot()["required_file_availability"], "blocked")
                    replacement = path.with_suffix(".replacement")
                    replacement.write_bytes(original)
                    os.utime(replacement, ns=(before.st_atime_ns, before.st_mtime_ns))
                    replacement.replace(path)
                    self.assertNotEqual(path.stat().st_ino, before.st_ino)
                    clock[0] = 101.0
                    owner._thread.join(.8)
                    state = owner.snapshot()
                    self.assertTrue(state.get("required_file_manual_recovery", False),
                                    "replacement was treated as a successful access recovery")
                    self.assertEqual(state["required_file_availability"], "blocked")
                    self.assertFalse(state["writer_alive"])
                    self.assertFalse(state["writes_drained"])
                    self.assertIsNone(state["required_file_next_probe_monotonic"])
                    self.assertEqual(owner.enqueue_detailed(observation()).status, "REJECTED_UNAVAILABLE")
                    with self.assertRaises(FactPersistencePending):
                        owner.manifest_summary()
                finally:
                    owner.close(2)
            self.assertEqual(path.read_bytes(), original)

    def test_required_fact_access_recovers_without_new_observations(self):
        original_open = Path.open
        clock, attempts = [100.0], []
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "facts.csv"
            writer = SpotObservationFactWriter(path)
            self.assertTrue(writer.ensure_initialized())
            original = path.read_bytes()

            def denied_access(target, mode="r", *args, **kwargs):
                if target == path and mode == "r+b":
                    attempts.append((clock[0], threading.current_thread()))
                    if len(attempts) == 1:
                        raise PermissionError("synthetic file lock; directory remains accessible")
                return original_open(target, mode, *args, **kwargs)

            def wait_state(owner, availability):
                for _ in range(100):
                    state = owner.snapshot()
                    if state.get("required_file_availability") == availability:
                        return state
                    threading.Event().wait(.01)
                self.fail(f"required file state did not become {availability}: {owner.snapshot()}")

            with patch.object(Path, "open", denied_access), \
                    patch("backend.FacilityData.spot_observation_queue.time.monotonic", side_effect=lambda: clock[0]):
                owner = SpotObservationQueue(lambda: writer)
                try:
                    state = wait_state(owner, "blocked")
                    self.assertEqual(state["required_file_error_type"], "PermissionError")
                    self.assertEqual(state["required_file_next_probe_monotonic"], 101.0)
                    self.assertEqual(state["required_file_failure_count"], 1)
                    clock[0] = 100.99
                    threading.Event().wait(.12)
                    self.assertEqual(len(attempts), 1)
                    clock[0] = 101.0
                    state = wait_state(owner, "available")
                    self.assertEqual(state["required_file_failure_count"], 1)
                    self.assertEqual(state["required_file_last_success_monotonic"], 101.0)
                    self.assertIsNone(state["required_file_next_probe_monotonic"])
                    self.assertEqual(state["accepted_count"], 0)
                    self.assertEqual(state["write_failure_count"], 0)
                    self.assertEqual(attempts, [(100.0, owner._thread), (101.0, owner._thread)])
                    with patch.object(Path, "stat", side_effect=AssertionError("snapshot performed file I/O")):
                        self.assertEqual(owner.snapshot()["required_file_availability"], "available")
                finally:
                    owner.close(3)
            self.assertEqual(path.read_bytes(), original)

    def test_pending_deadline_includes_inflight_without_sliding(self):
        opened = [threading.Event(), threading.Event()]
        release = [threading.Event(), threading.Event()]
        original_open = Path.open
        clock, writes = [100.0], []
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "facts.csv"
            writer = SpotObservationFactWriter(path)
            self.assertTrue(writer.ensure_initialized())

            def delayed_open(target, mode="r", *args, **kwargs):
                if target == path and mode == "a":
                    index = len(writes)
                    writes.append(index)
                    opened[index].set()
                    if not release[index].wait(5):
                        raise TimeoutError("test fact append not released")
                return original_open(target, mode, *args, **kwargs)

            with patch.object(Path, "open", delayed_open), \
                    patch("backend.FacilityData.spot_observation_queue.time.monotonic", side_effect=lambda: clock[0]):
                owner = SpotObservationQueue(lambda: writer)
                try:
                    self.assertTrue(owner.enqueue(observation(1)))
                    self.assertTrue(opened[0].wait(2))
                    state = owner.snapshot()
                    self.assertEqual(state["queue_depth"], 0)
                    self.assertTrue(state["inflight"])
                    self.assertEqual(state["pending_write_count"], 1)
                    self.assertEqual(state.get("oldest_pending_monotonic"), 100.0)
                    self.assertEqual(state["stage_due_monotonic"], 100.0)
                    self.assertEqual(state["clock_domain"], clock_domain_id())
                    clock[0] = 105.0
                    self.assertTrue(owner.enqueue(observation(2)))
                    self.assertEqual(owner.snapshot()["stage_due_monotonic"], 100.0)
                    release[0].set()
                    self.assertTrue(opened[1].wait(2))
                    with patch.object(Path, "stat", side_effect=AssertionError("snapshot performed file I/O")):
                        state = owner.snapshot()
                    self.assertEqual(state["pending_write_count"], 1)
                    self.assertEqual(state["oldest_pending_monotonic"], 105.0)
                    self.assertEqual(state["stage_due_monotonic"], 105.0)
                finally:
                    for event in release:
                        event.set()
                    owner.close(3)
                self.assertFalse(owner.snapshot()["writer_alive"])
                self.assertEqual(owner.snapshot()["pending_write_count"], 0)
                self.assertIsNone(owner.snapshot()["oldest_pending_monotonic"])
                self.assertIsNone(owner.snapshot()["stage_due_monotonic"])
            self.assertEqual([row["spot_poll_seq"] for row in self.read_rows(path)], ["1", "2"])

    def test_initialization_failure_is_unavailable_not_closed(self):
        original_open = Path.open
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "facts.csv"

            def unavailable_open(target, mode="r", *args, **kwargs):
                if target == path and any(flag in mode for flag in "wax"):
                    raise OSError("synthetic unavailable destination")
                return original_open(target, mode, *args, **kwargs)

            with patch.object(Path, "open", unavailable_open):
                owner = SpotObservationQueue(lambda: SpotObservationFactWriter(path))
                try:
                    owner._thread.join(2)
                    self.assertFalse(owner.snapshot()["writer_alive"])
                    self.assertEqual(owner.snapshot()["initialization_state"], "failed")
                    result = owner.enqueue_detailed(observation(1))
                    self.assertEqual(result.status, "REJECTED_UNAVAILABLE")
                    self.assertEqual(result.reason, "initialization_failed")
                    self.assertEqual(result.observation_key, "synthetic-A:1")
                    self.assertFalse(result.accepted)
                    self.assertEqual(owner.snapshot()["pending_payload_bytes"], 0)
                finally:
                    self.assertFalse(owner.close(2))

    def test_detailed_admission_reports_full_queue_with_observation_identity(self):
        started, release = threading.Event(), threading.Event()
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "facts.csv"

            def factory():
                started.set()
                if not release.wait(5):
                    raise TimeoutError("test initialization not released")
                return SpotObservationFactWriter(path)

            owner = SpotObservationQueue(factory, capacity=1)
            try:
                self.assertTrue(started.wait(2))
                self.assertTrue(owner.enqueue(observation(1)))
                result = owner.enqueue_detailed(observation(2))
                self.assertEqual(result.status, "REJECTED_FULL")
                self.assertEqual(result.reason, "queue_full")
                self.assertEqual(result.observation_key, "synthetic-A:2")
                self.assertFalse(result.accepted)
                self.assertEqual(owner.snapshot()["rejected_count"], 1)
            finally:
                release.set()
                owner.close(3)
                self.assertFalse(owner.snapshot()["writer_alive"])
            self.assertEqual([row["spot_poll_seq"] for row in self.read_rows(path)], ["1"])

    def test_serialization_scratch_respects_pending_budget(self):
        started, release = threading.Event(), threading.Event()
        original_open = Path.open
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "facts.csv"
            writer = SpotObservationFactWriter(path)
            self.assertTrue(writer.ensure_initialized())

            def blocked_open(target, mode="r", *args, **kwargs):
                if target == path and mode == "a":
                    started.set()
                    if not release.wait(10):
                        raise TimeoutError("test disk write not released")
                return original_open(target, mode, *args, **kwargs)

            with patch.object(Path, "open", blocked_open):
                owner = SpotObservationQueue(lambda: writer)
                try:
                    first = observation(1)
                    # Leave room for decoding the first input, then reject the
                    # second serialization while the first writer is blocked.
                    first["source_payload_for_budget"] = "a" * (5 * 1024**2)
                    second = observation(2)
                    second["source_payload_for_budget"] = "b" * (6 * 1024**2)
                    first_size = len(json.dumps(first, ensure_ascii=False, allow_nan=False).encode("utf-8"))
                    self.assertTrue(owner.enqueue(first))
                    self.assertTrue(started.wait(2))
                    result = owner.enqueue_detailed(second)
                    self.assertEqual(result.status, "REJECTED_LIMIT")
                    self.assertEqual(result.reason, "pending_byte_limit")
                    self.assertEqual(result.observation_key, "synthetic-A:2")
                    state = owner.snapshot()
                    self.assertEqual(state["pending_source_payload_bytes"], first_size)
                    self.assertGreaterEqual(state["processing_payload_bytes"], 5 * 1024**2)
                    self.assertEqual(state["pending_payload_bytes"], first_size + state["processing_payload_bytes"])
                    release.set()
                    owner._queue.join()
                    self.assertEqual(owner.snapshot()["pending_payload_bytes"], 0)
                    self.assertTrue(owner.enqueue(observation(3)))
                finally:
                    release.set()
                    owner.close(30)
                    self.assertFalse(owner.snapshot()["writer_alive"])
            self.assertEqual([row["spot_poll_seq"] for row in self.read_rows(path)], ["1", "3"])

    def test_json_encoder_growth_stays_within_owner_budget(self):
        started, release = threading.Event(), threading.Event()
        original_open = Path.open
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "facts.csv"
            writer = SpotObservationFactWriter(path)
            self.assertTrue(writer.ensure_initialized())

            def blocked_open(target, mode="r", *args, **kwargs):
                if target == path and mode == "a":
                    started.set()
                    if not release.wait(30):
                        raise TimeoutError("test did not release fact encoder-budget write")
                return original_open(target, mode, *args, **kwargs)

            with patch.object(Path, "open", blocked_open):
                owner = SpotObservationQueue(lambda: writer)
                try:
                    first, second = observation(1), observation(2)
                    first["source_payload_for_budget"] = "a" * (2 * 1024**2)
                    # Both encoding AND its future decode must fit alongside
                    # the first in-flight source and retained strings.
                    second["source_payload_for_budget"] = "b" * (4 * 1024**2)
                    self.assertTrue(owner.enqueue(first))
                    self.assertTrue(started.wait(3))
                    before = owner.snapshot()
                    available = before["pending_payload_byte_limit"] - before["pending_payload_bytes"]
                    tracemalloc.start()
                    try:
                        admitted = owner.enqueue_detailed(second)
                        _, peak = tracemalloc.get_traced_memory()
                    finally:
                        tracemalloc.stop()
                    self.assertTrue(admitted.accepted)
                    self.assertLessEqual(peak, available, "Fact JSON encoding exceeded available payload budget")
                    self.assertEqual(admitted.observation_key, "synthetic-A:2")
                    self.assertTrue(owner.enqueue(observation(3)))
                finally:
                    release.set()
                    self.assertTrue(owner.close(30))
            state = owner.snapshot()
            self.assertEqual(state["pending_payload_bytes"], 0)
            self.assertEqual(state["completed_count"], 3)
            self.assertEqual(state["write_failure_count"], 0)
            self.assertEqual([row["spot_poll_seq"] for row in self.read_rows(path)], ["1", "2", "3"])

    def test_serialization_budget_accounts_for_wide_unicode_text(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "facts.csv"
            owner = SpotObservationQueue(lambda: SpotObservationFactWriter(path))
            try:
                large = observation(1)
                large["source_payload_for_budget"] = "a" * (6 * 1024**2) + "😀"
                result = owner.enqueue_detailed(large)
                self.assertEqual(result.status, "REJECTED_LIMIT")
                self.assertEqual(result.reason, "pending_byte_limit")
                self.assertEqual(result.observation_key, "synthetic-A:1")
                state = owner.snapshot()
                self.assertEqual(state['pending_source_payload_bytes'], 0)
                self.assertEqual(state['pending_admission_count'], 0)
                self.assertEqual(state['pending_preparation_characters'], 0)
                self.assertEqual(state['pending_payload_bytes'], state['processing_payload_bytes'],
                                 'rejected encoding must return its reservation; an idle storage probe can still own bytes')
                small = observation(2)
                small["instrument_info"] = "온도\n😀"
                small["source_payload_for_budget"] = {12: True, None: [-2.5, '\x01\t\\"온😀']}
                self.assertTrue(owner.enqueue(small))
            finally:
                owner.close(5)
                self.assertFalse(owner.snapshot()["writer_alive"])
            rows = self.read_rows(path)
            self.assertEqual([row["spot_poll_seq"] for row in rows], ["2"])
            self.assertEqual(rows[0]["instrument_info"], small["instrument_info"])
            self.assertEqual(owner.snapshot()["pending_payload_bytes"], 0)

    def test_rejected_preparation_returns_lease_without_borrowing_live_probe_bytes(self):
        from backend.FacilityData import spot_observation_queue as queue_module

        entered, release = threading.Event(), threading.Event()
        actual_probe = queue_module._probe_storage_directory

        def probe(directory):
            entered.set()
            if not release.wait(10):
                raise TimeoutError('test did not release the owner storage probe')
            return actual_probe(directory)

        with tempfile.TemporaryDirectory() as tmp, patch.object(queue_module, '_probe_storage_directory', probe):
            owner = SpotObservationQueue(lambda: SpotObservationFactWriter(Path(tmp)/'facts.csv'))
            try:
                self.assertTrue(entered.wait(2))
                large = dict(observation(1), source_payload_for_budget='a' * (6 * 1024**2) + '😀')
                result = owner.enqueue_detailed(large)
                self.assertEqual((result.status, result.reason), ('REJECTED_LIMIT', 'pending_byte_limit'))
                state = owner.snapshot()
                self.assertEqual(state['processing_payload_bytes'], 128)
                self.assertEqual(state['pending_payload_bytes'], 128)
                self.assertEqual(state['pending_source_payload_bytes'], 0)
                self.assertEqual(state['pending_admission_count'], 0)
                self.assertEqual(state['budget_preparation_characters'], 0)
                self.assertEqual(state['budget_pending_count'], 0)
            finally:
                release.set()
                self.assertFalse(owner.close(3), 'the rejection history must remain visible')
            self.assertEqual(owner.snapshot()['pending_payload_bytes'], 0)

    def test_decode_budget_failure_records_admitted_identity(self):
        started, release = threading.Event(), threading.Event()
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "facts.csv"

            def factory():
                started.set()
                if not release.wait(10):
                    raise TimeoutError("test initialization not released")
                return SpotObservationFactWriter(path)

            owner = SpotObservationQueue(factory)
            try:
                self.assertTrue(started.wait(2))
                # Ordinary pressure now refuses before ACCEPTED. Keep this
                # handler regression with an explicit first decoder fault.
                for sequence, size in [(1, 3), (2, 2), (3, 1)]:
                    snapshot = observation(sequence)
                    snapshot["source_payload_for_budget"] = "x" * (size * 1024**2)
                    self.assertTrue(owner.enqueue(snapshot))
                with self.first_decode_failure():
                    release.set()
                    closed = owner.close(10)
                state = owner.snapshot()
                self.assertEqual(state["write_failure_count"], 1)
                self.assertEqual(state["last_error_code"], "decode_byte_limit")
                self.assertEqual(state["last_failed_observation_key"], "synthetic-A:1")
                self.assertEqual(state["accepted_count"], 3)
                self.assertEqual(state["completed_count"], 3)
                self.assertEqual(state["pending_write_count"], 0)
                self.assertEqual(state["pending_payload_bytes"], 0)
                self.assertFalse(state["writes_drained"])
                self.assertFalse(closed)
            finally:
                release.set()
                owner.close(10)
                self.assertFalse(owner.snapshot()["writer_alive"])
            self.assertEqual([row["spot_poll_seq"] for row in self.read_rows(path)], ["2", "3"])

    def test_processing_and_disk_failures_are_counted_separately(self):
        started, release = threading.Event(), threading.Event()
        original_open = Path.open
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "facts.csv"
            writer = SpotObservationFactWriter(path)
            self.assertTrue(writer.ensure_initialized())
            failed_once = False

            def fail_first_append(target, mode="r", *args, **kwargs):
                nonlocal failed_once
                if target == path and mode == "a" and not failed_once:
                    failed_once = True
                    raise OSError("synthetic one-time append failure")
                return original_open(target, mode, *args, **kwargs)

            def factory():
                started.set()
                if not release.wait(10):
                    raise TimeoutError("test initialization not released")
                return writer

            with self.first_decode_failure(), patch.object(Path, "open", fail_first_append), self.assertLogs(
                "backend.FacilityData.spot_observation_queue", "ERROR"
            ) as logs:
                owner = SpotObservationQueue(factory)
                try:
                    self.assertTrue(started.wait(2))
                    for sequence, size in [(1, 3), (2, 2), (3, 1)]:
                        snapshot = observation(sequence)
                        snapshot["source_payload_for_budget"] = "x" * (size * 1024**2)
                        self.assertTrue(owner.enqueue(snapshot))
                    release.set()
                    self.assertFalse(owner.close(10))
                    state = owner.snapshot()
                    self.assertEqual(state["write_failure_count"], 2)
                    self.assertEqual(state["last_failed_observation_key"], "synthetic-A:2")
                    self.assertEqual(state["last_error_code"], "fact_or_spool_write_failed")
                    self.assertEqual(state["pending_payload_bytes"], 0)
                    self.assertEqual(state["processing_payload_bytes"], 0)
                    self.assertEqual(state["spool_pending_count"], 0)
                    self.assertEqual(state["completed_count"], 3)
                    self.assertFalse(state["writes_drained"])
                finally:
                    release.set()
                    owner.close(10)
                    self.assertFalse(owner.snapshot()["writer_alive"])
            self.assertTrue(failed_once)
            self.assertEqual(writer.failure_count, 1)
            self.assertEqual([(r.observation_key, r.reason) for r in logs.records], [
                ("synthetic-A:1", "decode_byte_limit"),
                ("synthetic-A:2", "fact_or_spool_write_failed"),
            ])
            self.assertEqual([row["spot_poll_seq"] for row in self.read_rows(path)], ["2", "3"])

    def test_csv_output_budget_failure_preserves_identity(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "facts.csv"
            owner = SpotObservationQueue(lambda: SpotObservationFactWriter(path))
            try:
                large = observation(1)
                large["instrument_info"] = "x" * (5 * 1024**2)
                self.assertTrue(owner.enqueue(large))
                owner._queue.join()
                state = owner.snapshot()
                self.assertEqual(state["write_failure_count"], 1)
                self.assertEqual(state["last_error_code"], "csv_output_byte_limit")
                self.assertEqual(state["last_failed_observation_key"], "synthetic-A:1")
                self.assertEqual(state["pending_payload_bytes"], 0)
                self.assertEqual(state["processing_payload_bytes"], 0)
                self.assertEqual(state["spool_pending_count"], 0)
                self.assertEqual(state["rejected_count"], 0)
                self.assertTrue(owner.enqueue(observation(2)))
                self.assertFalse(owner.close(10))
                state = owner.snapshot()
                self.assertEqual(state["accepted_count"], 2)
                self.assertEqual(state["completed_count"], 2)
                self.assertEqual(state["write_failure_count"], 1)
                self.assertEqual(state["pending_payload_bytes"], 0)
                self.assertFalse(state["writes_drained"])
            finally:
                owner.close(10)
                self.assertFalse(owner.snapshot()["writer_alive"])
            self.assertEqual([row["spot_poll_seq"] for row in self.read_rows(path)], ["2"])

    def test_spool_serialization_shares_owner_budget(self):
        started, release = threading.Event(), threading.Event()
        original_open = Path.open
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "facts.csv"
            writer = SpotObservationFactWriter(path)
            self.assertTrue(writer.ensure_initialized())
            failed_once = False

            def fail_first_append(target, mode="r", *args, **kwargs):
                nonlocal failed_once
                if target == path and mode == "a" and not failed_once:
                    failed_once = True
                    started.set()
                    if not release.wait(15):
                        raise TimeoutError("test write not released")
                    raise OSError("synthetic primary write failure")
                return original_open(target, mode, *args, **kwargs)

            with patch.object(Path, "open", fail_first_append):
                owner = SpotObservationQueue(lambda: writer)
                try:
                    first = observation(1)
                    # JSON escapes expand these characters much more than CSV.
                    first["instrument_info"] = "\x01" * 155000
                    self.assertTrue(owner.enqueue(first))
                    self.assertTrue(started.wait(2))
                    sequence = 2
                    for size in (1024**2, 64 * 1024, 4 * 1024):
                        while True:
                            snapshot = observation(sequence)
                            snapshot["source_payload_for_budget"] = "x" * size
                            sequence += 1
                            if not owner.enqueue(snapshot):
                                break
                    release.set()
                    owner._queue.join()
                    state = owner.snapshot()
                    # The same worker can now reuse idle decode space for its
                    # spool serialization; primary I/O failure stays recorded.
                    self.assertEqual(state["spool_failure_count"], 0)
                    self.assertIsNone(state["spool_last_error_code"])
                    self.assertEqual(state["spool_pending_count"], 0)
                    self.assertEqual(state["pending_payload_bytes"], 0)
                    self.assertEqual(state["processing_payload_bytes"], 0)
                    self.assertTrue(owner.enqueue(observation(999)))
                    self.assertFalse(owner.close(10))
                finally:
                    release.set()
                    owner.close(20)
                    self.assertFalse(owner.snapshot()["writer_alive"])
            self.assertTrue(failed_once)
            # The recovered row now exists and its genuine155k field exceeds
            # the stdlib default. Use the same bounded reader field guard.
            from backend.FacilityData.persistence_payload import csv_parser_field_limit
            with csv_parser_field_limit(path.stat().st_size):
                rows = self.read_rows(path)
            keys = [row["spot_observation_key"] for row in rows]
            self.assertIn("synthetic-A:1", keys)
            self.assertEqual(rows[0]["instrument_info"], first["instrument_info"])
            self.assertEqual(keys[-1], "synthetic-A:999")
            self.assertEqual(len(keys), len(set(keys)))
            self.assertEqual(owner.snapshot()["pending_payload_bytes"], 0)
            self.assertEqual(owner.snapshot()["spool_failure_count"], 0)
            self.assertEqual(writer.failure_count, 1)

    def test_spool_recovery_shares_owner_budget_and_preserves_source(self):
        started, release = threading.Event(), threading.Event()
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "facts.csv"
            writer = SpotObservationFactWriter(path)
            self.assertTrue(writer.ensure_initialized())
            for sequence in range(1, 21):
                snapshot = observation(sequence)
                snapshot["instrument_info"] = "x" * 40000
                writer._spool_fact(build_spot_observation_fact(snapshot))
            spool = writer._active_spool_segment
            self.assertIsNotNone(spool)
            original = spool.read_bytes()

            def factory():
                started.set()
                if not release.wait(10):
                    raise TimeoutError("test initialization not released")
                return writer

            owner = SpotObservationQueue(factory)
            try:
                self.assertTrue(started.wait(2))
                for sequence in range(100, 112):
                    snapshot = observation(sequence)
                    snapshot["source_payload_for_budget"] = "x" * 1024**2
                    self.assertTrue(owner.enqueue(snapshot))
                release.set()
                owner.close(20)
                state = owner.snapshot()
                self.assertEqual(state["initialization_state"], "failed")
                self.assertEqual(state["processing_payload_bytes"], state["decode_capacity_payload_bytes"])
                self.assertGreater(state["pending_payload_bytes"], 12 * 1024**2)
                self.assertEqual(state["accepted_count"], 12)
                self.assertEqual(state["completed_count"], 0)
                self.assertFalse(state["writes_drained"])
                self.assertEqual(writer._spool_read_offsets.get(spool, 0), 0)
                self.assertEqual(spool.read_bytes(), original)
                self.assertEqual(self.read_rows(path), [])
            finally:
                release.set()
                owner.close(20)
                self.assertFalse(owner.snapshot()["writer_alive"])

            # Independently recover the preserved disk rows with sufficient space.
            # The first owner's 12 unprocessed admissions remain reported above.
            recovered = SpotObservationQueue(lambda: SpotObservationFactWriter(path))
            try:
                self.assertTrue(recovered.enqueue(observation(999)))
                self.assertTrue(recovered.close(20))
                self.assertEqual(recovered.snapshot()["pending_payload_bytes"], 0)
                self.assertEqual(recovered.snapshot()["processing_payload_bytes"], 0)
            finally:
                recovered.close(20)
            rows = self.read_rows(path)
            self.assertEqual([row["spot_poll_seq"] for row in rows],
                             [str(sequence) for sequence in range(1, 21)] + ["999"])
            self.assertTrue(all(row["instrument_info"] == "x" * 40000 for row in rows[:-1]))

    def test_pending_byte_limit_includes_inflight_and_releases_after_write(self):
        started, release = threading.Event(), threading.Event()
        probe_started, probe_release = threading.Event(), threading.Event()
        clock, hold_probe = [100.0], [False]
        original_open = Path.open
        limit = 16 * 1024**2
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "facts.csv"
            writer = SpotObservationFactWriter(path)
            self.assertTrue(writer.ensure_initialized())

            def blocked_open(target, mode="r", *args, **kwargs):
                if target.name.startswith('.sfl-storage-probe-') and mode == 'rb' and hold_probe[0]:
                    probe_started.set()
                    if not probe_release.wait(10):
                        raise TimeoutError('test probe read not released')
                if target == path and mode == "a":
                    started.set()
                    if not release.wait(10):
                        raise TimeoutError("test disk write not released")
                return original_open(target, mode, *args, **kwargs)

            with patch.object(Path, "open", blocked_open), \
                    patch('backend.FacilityData.spot_observation_queue.time.monotonic', side_effect=lambda: clock[0]):
                owner = SpotObservationQueue(lambda: writer)
                accepted, serialized_bytes = 0, 0
                try:
                    for seq in range(1, 257):
                        snapshot = observation(seq)
                        snapshot["source_payload_for_budget"] = "a" * (70 * 1024)
                        encoded_size = len(json.dumps(snapshot, ensure_ascii=False, allow_nan=False).encode("utf-8"))
                        if not owner.enqueue(snapshot):
                            break
                        accepted += 1
                        serialized_bytes += encoded_size
                        if seq == 1:
                            self.assertTrue(started.wait(2))
                    self.assertLess(accepted, 256, "payload bytes must limit admission before queue slots run out")
                    state = owner.snapshot()
                    self.assertEqual(state["pending_source_payload_bytes"], serialized_bytes)
                    self.assertGreaterEqual(state["processing_payload_bytes"], 70 * 1024)
                    self.assertEqual(state["pending_payload_bytes"], serialized_bytes + state["processing_payload_bytes"])
                    self.assertLessEqual(state["pending_payload_bytes"], limit)
                    # Admission reserves encoded text and final UTF-8 bytes
                    # before either temporary allocation.
                    self.assertGreater(state["pending_payload_bytes"] + 2 * encoded_size, limit)
                    self.assertEqual(state["last_error_code"], "pending_byte_limit")
                    release.set()
                    owner._queue.join()
                    hold_probe[0], clock[0] = True, 101.0
                    self.assertTrue(probe_started.wait(2))
                    state = owner.snapshot()
                    self.assertEqual(state['pending_write_count'], 0)
                    self.assertEqual(state['pending_source_payload_bytes'], 0)
                    # Queue completion releases data ownership, while the
                    # independent directory probe still owns its reservation.
                    self.assertEqual(state['processing_payload_bytes'], 128)
                    self.assertEqual(state['pending_payload_bytes'], state['processing_payload_bytes'])
                    self.assertLessEqual(state['pending_payload_bytes'], limit)
                    probe_release.set()
                    self.assertTrue(owner.enqueue(observation(999)))
                finally:
                    release.set()
                    probe_release.set()
                    owner.close(30)
                    self.assertFalse(owner.snapshot()["writer_alive"])
                    self.assertEqual(owner.snapshot()['pending_payload_bytes'], 0)
            self.assertEqual([int(row["spot_poll_seq"]) for row in self.read_rows(path)],
                             [*range(1, accepted + 1), 999])

    def test_pending_limit_includes_inflight_writes(self):
        started, release = threading.Event(), threading.Event()
        original_open = Path.open
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "facts.csv"
            writer = SpotObservationFactWriter(path)
            self.assertTrue(writer.ensure_initialized())

            def blocked_open(target, mode="r", *args, **kwargs):
                if target == path and mode == "a":
                    started.set()
                    if not release.wait(5):
                        raise TimeoutError("test disk write not released")
                return original_open(target, mode, *args, **kwargs)

            with patch.object(Path, "open", blocked_open):
                owner = SpotObservationQueue(lambda: writer, capacity=2)
                try:
                    self.assertTrue(owner.enqueue(observation(1)))
                    self.assertTrue(started.wait(2))
                    self.assertTrue(owner.enqueue(observation(2)))
                    self.assertFalse(owner.enqueue(observation(3)),
                                     "inflight plus queued facts must obey the same pending limit")
                    state = owner.snapshot()
                    self.assertEqual(state["pending_write_count"], 2)
                    self.assertEqual(state["queue_depth"], 1)
                    self.assertEqual(state["last_error_code"], "pending_item_limit")
                finally:
                    release.set()
                    owner.close(2)
                    self.assertFalse(owner.snapshot()["writer_alive"])
            self.assertEqual([row["spot_poll_seq"] for row in self.read_rows(path)], ["1", "2"])

    def test_rollover_deferred_until_owner_stops_and_all_paths_finalize(self):
        for successful in [True, False]:
            with self.subTest(successful=successful), tempfile.TemporaryDirectory() as tmp, ExitStack() as stack:
                fact_path = Path(tmp) / "spot_observation_fact.csv"
                owner = SpotObservationQueue(lambda: SpotObservationFactWriter(fact_path))
                stack.enter_context(patch.object(spot_api.config, "SPOT_OBSERVATION_FACT_ENABLED", True))
                stack.enter_context(patch.object(spot_api, "_spot_observation_queue", owner))
                stack.enter_context(patch.object(spot_api, "_spot_observation_queue_path", fact_path.resolve()))
                owner.enqueue(observation())
                owner._queue.join()
                logger = CSVLoggerService(require_runtime_manifest_state=True)
                paths = [Path(tmp) / "day1.csv", Path(tmp) / "day2.csv"]
                try:
                    for index, path in enumerate(paths, 1):
                        path.write_text(f"sample_seq,spot_observation_key\n{index},synthetic-A:1\n", encoding="utf-8")
                        path.with_suffix(".metadata.json").write_text("{}", encoding="utf-8")
                        logger._current_v2_csv_path = path
                        logger._v2_persisted_sample_seq_by_path[str(path)] = index
                        logger._v2_persisted_at_by_path[str(path)] = "2026-09-09T00:00:00Z"
                        self.assertTrue(logger._close_v2_file(None, closeout_reason="daily-rollover"))
                        pending = json.loads(path.with_suffix(".metadata.json").read_text())
                        self.assertFalse(pending["spot_observation_fact_closeout"]["finalized"])
                    self.assertFalse(logger._runtime_write_failure_observed)
                    self.assertEqual(len(logger._deferred_observation_closeouts), 2)
                    self.assertFalse(logger._finalize_deferred_observation_closeouts(safe=True))
                    owner.enqueue(observation(2))
                finally:
                    self.assertTrue(owner.close(2))
                if not successful:
                    paths[1].with_suffix(".metadata.json").write_text("{invalid", encoding="utf-8")
                self.assertEqual(logger._finalize_deferred_observation_closeouts(safe=True), successful)
                self.assertEqual(len(logger._deferred_observation_closeouts), 0 if successful else 1)
                payload = json.loads(paths[0].with_suffix(".metadata.json").read_text())
                self.assertTrue(payload["csv_closeout"]["finalized"])
                self.assertEqual(payload["spot_observation_fact_manifest"]["row_count"], 2)
                self.assertEqual(payload["spot_observation_fact_manifest"]["sha256"], hashlib.sha256(fact_path.read_bytes()).hexdigest())

    def test_manifest_rejects_live_generation_change_and_external_edit(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "facts.csv"
            owner = SpotObservationQueue(lambda: SpotObservationFactWriter(path))
            owner.enqueue(observation())
            # Wait for actual completion via the queue's join, not a guessed sleep.
            owner._queue.join()
            def rows():
                owner.enqueue(observation(2))
                owner._queue.join()
                yield {"spot_observation_key": "synthetic-A:2"}
            try:
                with self.assertRaises(FactPersistencePending):
                    owner.manifest_summary(realtime_rows=rows())
            finally:
                self.assertTrue(owner.close(2))
            with path.open("a", encoding="utf-8") as stream:
                stream.write("\n")
            with self.assertRaises(RuntimeError):
                owner.manifest_summary()

    def read_rows(self, path):
        with path.open(encoding="utf-8-sig", newline="") as stream:
            return list(csv.DictReader(stream))

    def test_append_block_immutable_fifo_timeout_then_drain(self):
        started, release = threading.Event(), threading.Event()
        original = SpotObservationFactWriter._append_fact
        def blocked(writer, fact):
            started.set()
            if not release.wait(5):
                raise TimeoutError("test append not released")
            return original(writer, fact)
        with tempfile.TemporaryDirectory() as tmp, patch.object(SpotObservationFactWriter, "_append_fact", blocked):
            path = Path(tmp) / "facts.csv"
            owner = SpotObservationQueue(lambda: SpotObservationFactWriter(path), capacity=2)
            try:
                snapshot = observation()
                self.assertTrue(owner.enqueue(snapshot))
                self.assertTrue(started.wait(2))
                snapshot["signalpc"] = "99"
                self.assertTrue(owner.enqueue(observation(2)))
                self.assertEqual(owner.snapshot()["pending_write_count"], 2)
                self.assertFalse(owner.close(.01))
                self.assertTrue(owner.snapshot()["writer_alive"])
            finally:
                release.set()
                self.assertTrue(owner.close(2))
            rows = self.read_rows(path)
            self.assertEqual([r["spot_poll_seq"] for r in rows], ["1", "2"])
            self.assertEqual(rows[0]["signalpc"], "11")
            self.assertTrue(owner.snapshot()["writes_drained"])

    def test_queue_saturation_is_bounded_and_cannot_be_clean(self):
        started, release = threading.Event(), threading.Event()
        with tempfile.TemporaryDirectory() as tmp:
            def factory():
                started.set()
                if not release.wait(5):
                    raise TimeoutError("test init not released")
                return SpotObservationFactWriter(Path(tmp) / "facts.csv")
            owner = SpotObservationQueue(factory, capacity=2)
            try:
                self.assertTrue(started.wait(2))
                self.assertTrue(owner.enqueue(observation(1)))
                self.assertTrue(owner.enqueue(observation(2)))
                self.assertFalse(owner.enqueue(observation(3)))
                state = owner.snapshot()
                self.assertEqual(state["queue_depth"], 2)
                self.assertEqual(state["rejected_count"], 1)
                self.assertEqual(state["last_error_code"], "queue_full")
                self.assertFalse(owner.close(.01))
            finally:
                release.set()
                self.assertFalse(owner.close(2))
            self.assertEqual(len(self.read_rows(Path(tmp) / "facts.csv")), 2)

    def test_disk_and_spool_failure_observable(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "facts.csv"
            writer = SpotObservationFactWriter(path)
            self.assertTrue(writer.ensure_initialized())
            original = Path.open
            spool_directory = writer._effective_spool_path().with_name(
                writer._effective_spool_path().name + ".segments-v1")
            def failing_open(target, mode="r", *args, **kwargs):
                if any(flag in mode for flag in ("a", "w", "x")) and (
                        target == path or target.parent == spool_directory):
                    raise OSError("synthetic disk failure")
                return original(target, mode, *args, **kwargs)
            outcomes = []
            write_detailed = writer.write_fact_detailed

            def observed_outcome(*args, **kwargs):
                result = write_detailed(*args, **kwargs)
                outcomes.append(result)
                return result

            with patch.object(Path, "open", failing_open), \
                    patch.object(writer, "write_fact_detailed", side_effect=observed_outcome):
                owner = SpotObservationQueue(lambda: writer)
                self.assertTrue(owner.enqueue(observation()))
                self.assertFalse(owner.close(2))
            state = owner.snapshot()
            self.assertGreater(state["write_failure_count"], 0)
            self.assertEqual(state["spool_failure_count"], 1)
            self.assertFalse(state["writes_drained"])
            self.assertEqual(len(outcomes), 1)
            self.assertEqual(outcomes[0].state, "FAILED")
            self.assertIsNone(outcomes[0].fact)
            self.assertIsNone(outcomes[0].content_digest)

    def test_restart_spool_recovery_and_duplicate_current_key(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "facts.csv"
            writer = SpotObservationFactWriter(path)
            with patch.object(writer, "_append_fact", side_effect=OSError("synthetic disk failure")):
                writer.write_fact(observation())
            self.assertEqual(writer.spool_pending_count(), 1)
            # Production writer must also deduplicate when recovery occurs inside write_fact.
            recovered = SpotObservationFactWriter(path)
            recovered.write_fact(observation())
            self.assertEqual(len(self.read_rows(path)), 1)
            owner = SpotObservationQueue(lambda: SpotObservationFactWriter(path))
            owner.enqueue(observation())
            owner.enqueue(observation(2))
            self.assertTrue(owner.close(2))
            self.assertEqual([r["spot_poll_seq"] for r in self.read_rows(path)], ["1", "2"])

    def test_initialization_failure_and_empty_close(self):
        def fail():
            raise OSError("synthetic initialization failure")
        owner = SpotObservationQueue(fail)
        self.assertFalse(owner.close(2))
        self.assertEqual(owner.snapshot()["initialization_state"], "failed")
        with tempfile.TemporaryDirectory() as tmp:
            empty = SpotObservationQueue(lambda: SpotObservationFactWriter(Path(tmp) / "facts.csv"))
            self.assertTrue(empty.close(2))
            self.assertEqual(empty.manifest_summary()["row_count"], 0)
