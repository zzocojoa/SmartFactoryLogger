import json
import os
from pathlib import Path
import tempfile
import threading
import unittest
from unittest.mock import patch

from backend.FacilityData.spot_observation_queue import FactAdmissionBinding, FactAdmissionResult
from backend.FacilityData.temperature_production_trace import TemperatureProductionRecorder


class TemperatureProductionRecorderTests(unittest.TestCase):
    def make_recorder(self, root, *, after=0):
        recorder = TemperatureProductionRecorder(root, 'producer', after_sequence=after)
        self.assertTrue(recorder.start())
        self.addCleanup(recorder.close, 3)
        return recorder

    @staticmethod
    def binding(root, generation=1):
        return FactAdmissionBinding('owner-'+str(generation), generation, root/'facts.csv')

    @staticmethod
    def identity(sequence):
        return {'spot_observation_seq': sequence, 'spot_raw_payload_hash': 'a'*64,
                'spot_config_fingerprint_sha256': 'b'*64}

    @staticmethod
    def records(recorder):
        return [json.loads(line) for path in sorted(recorder.trace_root.glob('*.trace.jsonl'))
                for line in path.read_text(encoding='utf-8').splitlines() if line]

    def test_first_disabled_and_last_rejected_have_independent_durable_scope(self):
        with tempfile.TemporaryDirectory() as folder:
            root = Path(folder)
            recorder = self.make_recorder(root)
            recorder.note_produced(1)
            first = recorder.prepare(1, None, self.identity(1))
            self.assertEqual(first.result.status, 'DISABLED')
            recorder.note_produced(2)
            accepted = recorder.prepare(2, self.binding(root), self.identity(2))
            self.assertIsNone(accepted.result)
            recorder.resolve(accepted, FactAdmissionResult('ACCEPTED', None, 'producer:2'))
            recorder.note_produced(3)
            last = recorder.prepare(3, self.binding(root), self.identity(3),
                forced_result=FactAdmissionResult('REJECTED_CLOSED', 'persistence_closed', 'producer:3'))
            self.assertEqual(last.result.status, 'REJECTED_CLOSED')
            recorder.freeze()
            self.assertTrue(recorder.close(3))
            state = recorder.snapshot()
            self.assertEqual((state['produced_count'], state['excluded_count'], state['accepted_count'], state['rejected_count']),
                             (3, 1, 1, 1))
            self.assertTrue(state['released'])
            self.assertEqual(state['data_integrity_status'], 'NOT_EVALUATED')
            records = self.records(recorder)
            start, = [row for row in records if row.get('kind') == 'temperature_producer_start']
            stop, = [row for row in records if row.get('kind') == 'temperature_producer_stop']
            summary, = [row for row in records if row.get('kind') == 'temperature_producer_summary']
            self.assertEqual((start['after_producer_seq'], stop['final_producer_seq']), (0, 3))
            self.assertEqual(summary['produced_count'], 3)
            ranges = [row for row in records if row.get('kind') == 'temperature_disposition_range']
            self.assertEqual({(row['first_producer_seq'], row['last_producer_seq'], row['status']) for row in ranges},
                             {(1, 1, 'DISABLED'), (3, 3, 'REJECTED_CLOSED')})

    def test_application_container_scope_seals_before_successful_close(self):
        from scripts.persistence_trace_container import iter_sealed_frames
        with tempfile.TemporaryDirectory() as folder, patch.dict(
                os.environ, {'SFL_PERSISTENCE_TRACE_FORMAT': 'container-v2'}):
            recorder = self.make_recorder(Path(folder))
            for sequence in (1, 2):
                recorder.note_produced(sequence)
                self.assertEqual(recorder.prepare(sequence, None, self.identity(sequence)).result.status, 'DISABLED')
            self.assertTrue(recorder.close(3))
            self.assertEqual(recorder.snapshot()['trace']['trace_format'], 'container-v2')
            self.assertEqual(list(recorder.trace_root.glob('*.open')), [])
            self.assertFalse((recorder.trace_root/'.container-owner').exists())
            records = [json.loads(line) for path in sorted(recorder.trace_root.glob('*.tracepack'))
                       for _, payload in iter_sealed_frames(path) for line in payload.splitlines()[1:]]
            summary, = [row for row in records if row['kind'] == 'temperature_producer_summary']
            self.assertEqual(summary['produced_count'], 2)
            self.assertEqual(summary['committed_exclusion_count'], 2)

    def test_application_container_seal_failure_never_reports_terminal_success(self):
        with tempfile.TemporaryDirectory() as folder, patch.dict(
                os.environ, {'SFL_PERSISTENCE_TRACE_FORMAT': 'container-v2'}):
            recorder = self.make_recorder(Path(folder))
            recorder.note_produced(1)
            recorder.prepare(1, None, self.identity(1))
            with patch.object(recorder._trace, '_seal_file', side_effect=OSError('synthetic seal failure')):
                self.assertFalse(recorder.close(3))
            state = recorder.snapshot()
            self.assertTrue(state['writer_failed'] and state['trace']['manual_recovery_required'])
            self.assertFalse(state['terminal_evidence_committed'] or state['evidence_complete'])
            self.assertFalse(state['writer_alive'])
            self.assertEqual(len(list(recorder.trace_root.glob('*.open'))), 1)
            self.assertTrue((recorder.trace_root/'.container-owner').exists())

    def test_unbound_production_cannot_close_and_late_binding_still_finishes(self):
        with tempfile.TemporaryDirectory() as folder:
            root = Path(folder)
            recorder = self.make_recorder(root)
            recorder.note_produced(1)
            recorder.freeze()
            self.assertFalse(recorder.close(.02))
            self.assertEqual(recorder.snapshot()['pending_binding_count'], 1)
            self.assertFalse(recorder.snapshot()['released'])
            self.assertFalse(any(row.get('kind') == 'temperature_producer_stop' for row in self.records(recorder)))
            plan = recorder.prepare(1, self.binding(root), self.identity(1))
            recorder.resolve(plan, FactAdmissionResult('ACCEPTED', None, 'producer:1'))
            self.assertTrue(recorder.close(3))
            self.assertEqual(recorder.snapshot()['pending_binding_count'], 0)

    def test_late_reverse_callbacks_keep_original_owner_and_generation(self):
        with tempfile.TemporaryDirectory() as folder:
            root = Path(folder)
            recorder = self.make_recorder(root)
            plans = []
            for sequence in (1, 2):
                recorder.note_produced(sequence)
                plans.append(recorder.prepare(sequence, self.binding(root/str(sequence), sequence), self.identity(sequence)))
            recorder.freeze()
            recorder.resolve(plans[1], FactAdmissionResult('ACCEPTED', None, 'producer:2'))
            self.assertFalse(recorder.close(.02))
            recorder.resolve(plans[0], FactAdmissionResult('ACCEPTED', None, 'producer:1'))
            self.assertTrue(recorder.close(3))
            produced = {row['producer_seq']: row for row in self.records(recorder)
                        if row.get('kind') == 'temperature_production'}
            self.assertEqual((produced[1]['config_generation'], produced[2]['config_generation']), (1, 2))
            self.assertEqual(produced[1]['owner_instance_id'], 'owner-1')
            self.assertEqual(produced[1]['fact_path'], str(root/'1'/'facts.csv'))
            self.assertEqual(produced[2]['fact_path'], str(root/'2'/'facts.csv'))

    def test_duplicate_or_wrong_key_callback_does_not_consume_original_plan(self):
        with tempfile.TemporaryDirectory() as folder:
            root = Path(folder)
            recorder = self.make_recorder(root)
            recorder.note_produced(1)
            plan = recorder.prepare(1, self.binding(root), self.identity(1))
            before = recorder.snapshot()['pending_disposition_count']
            with self.assertRaises(ValueError):
                recorder.resolve(plan, FactAdmissionResult('ACCEPTED', None, 'other:1'))
            self.assertEqual(recorder.snapshot()['pending_disposition_count'], before)
            recorder.resolve(plan, FactAdmissionResult('ACCEPTED', None, 'producer:1'))
            with self.assertRaises(ValueError):
                recorder.resolve(plan, FactAdmissionResult('REJECTED_FULL', 'second', 'producer:1'))
            recorder.freeze()
            self.assertTrue(recorder.close(3))
            self.assertEqual(recorder.snapshot()['accounted_count'], 1)

    def test_trace_record_refusal_prevents_data_submission_but_keeps_outcome(self):
        with tempfile.TemporaryDirectory() as folder:
            root = Path(folder)
            recorder = self.make_recorder(root)
            original = recorder._trace.append

            def refuse_producer(record):
                return None if record.get('kind') == 'temperature_production' else original(record)

            recorder.note_produced(1)
            with patch.object(recorder._trace, 'append', refuse_producer):
                plan = recorder.prepare(1, self.binding(root), self.identity(1))
            self.assertEqual(plan.result.status, 'REJECTED_LIMIT')
            self.assertEqual(recorder.snapshot()['accepted_count'], 0)
            recorder.freeze()
            self.assertTrue(recorder.close(3))
            ranges = [row for row in self.records(recorder) if row.get('kind') == 'temperature_disposition_range']
            self.assertEqual([(row['first_producer_seq'], row['status']) for row in ranges], [(1, 'REJECTED_LIMIT')])

    def test_actual_two_segment_pressure_rejects_without_unbounded_extra_queue(self):
        with tempfile.TemporaryDirectory() as folder:
            root = Path(folder)
            recorder = self.make_recorder(root)
            with patch.object(recorder._trace, 'flush', return_value=False):
                for index in range(2001):
                    recorder._trace.append({'kind': 'fixture_noise', 'index': index})
                self.assertEqual(recorder._trace.snapshot()['pending_segments'], 2)
                recorder.note_produced(1)
                plan = recorder.prepare(1, self.binding(root), self.identity(1))
                self.assertEqual(plan.result.status, 'REJECTED_LIMIT')
                self.assertLessEqual(recorder._trace.snapshot()['pending_bytes'], 2*1024**2)
            recorder.freeze()
            self.assertTrue(recorder.close(3))
            self.assertEqual(recorder.snapshot()['pending_outcome_count'], 0)

    def test_failed_publication_retains_the_same_claim_until_real_commit(self):
        with tempfile.TemporaryDirectory() as folder:
            recorder = self.make_recorder(Path(folder))
            entered = threading.Event()

            def failed_publish(_segment):
                entered.set()
                raise OSError('injected trace publication failure')

            with patch.object(recorder._trace, '_publish', failed_publish):
                recorder.note_produced(1)
                recorder.prepare(1, None, self.identity(1))
                recorder.freeze()
                self.assertTrue(entered.wait(3))
                self.assertFalse(recorder.close(.02))
                claimed = recorder._ledger.claim_range()
                self.assertIsNotNone(claimed)
                self.assertEqual(recorder.snapshot()['pending_outcome_count'], 1)
            self.assertTrue(recorder.close(3))
            ranges = [row for row in self.records(recorder) if row.get('kind') == 'temperature_disposition_range']
            self.assertEqual(len(ranges), 1)
            self.assertEqual(recorder.snapshot()['committed_outcome_count'], 1)

    def test_start_failure_remains_retained_and_never_appears_complete(self):
        with tempfile.TemporaryDirectory() as folder:
            recorder = TemperatureProductionRecorder(Path(folder), 'producer')
            with patch.object(threading.Thread, 'start', side_effect=RuntimeError('start failed')):
                self.assertFalse(recorder.start())
            recorder.note_produced(1)
            plan = recorder.prepare(1, self.binding(Path(folder)), self.identity(1))
            self.assertEqual(plan.result.status, 'REJECTED_UNAVAILABLE')
            recorder.freeze()
            self.assertFalse(recorder.close(.02))
            self.assertFalse(recorder.snapshot()['released'])
            self.assertTrue(recorder.snapshot()['writer_failed'])

    def test_freeze_rejects_new_production_without_changing_final_boundary(self):
        with tempfile.TemporaryDirectory() as folder:
            recorder = self.make_recorder(Path(folder), after=23)
            recorder.freeze()
            with self.assertRaises(ValueError):
                recorder.note_produced(24)
            self.assertTrue(recorder.close(3))
            state = recorder.snapshot()
            self.assertEqual((state['produced_count'], state['last_producer_seq']), (0, 23))
            self.assertIsNone(state['first_producer_seq'])

    def test_close_timeout_cannot_claim_success_while_final_worker_exit_is_held(self):
        with tempfile.TemporaryDirectory() as folder:
            recorder = self.make_recorder(Path(folder))
            finishing, release = threading.Event(), threading.Event()
            finished = recorder._finished.set

            def hold_final_exit():
                finishing.set()
                release.wait(3)
                finished()

            with patch.object(recorder._finished, 'set', hold_final_exit):
                try:
                    recorder.freeze()
                    self.assertTrue(finishing.wait(3))
                    self.assertFalse(recorder.close(.02))
                    self.assertTrue(recorder.snapshot()['writer_alive'])
                    self.assertFalse(recorder.snapshot()['released'])
                finally:
                    release.set()
                self.assertTrue(recorder.close(3))


if __name__ == '__main__':
    unittest.main()
