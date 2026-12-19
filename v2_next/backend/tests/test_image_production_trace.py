import copy
import json
from pathlib import Path
import tempfile
import threading
import unittest
from unittest.mock import patch

from backend.FacilityData.image_production_trace import ImageProductionRecorder


class ImageProductionRecorderTests(unittest.TestCase):
    def make(self, root, after=0):
        recorder = ImageProductionRecorder(root, 'producer', after_sequence=after)
        self.assertTrue(recorder.start())
        self.addCleanup(recorder.close, 3)
        return recorder

    @staticmethod
    def acquire(recorder, sequence):
        return recorder.acquire(sequence, f'spotimg_20261104T000000000000Z_{sequence:032x}',
                                captured_at=1793750400.0, image_bytes_count=632)

    @staticmethod
    def destinations(letter='a'):
        return (('image_fact', letter*64), ('image_jpeg', letter.upper()*64))

    @staticmethod
    def records(recorder):
        return [json.loads(line) for file in sorted(recorder.trace_root.glob('*.trace.jsonl'))
                for line in file.read_text(encoding='utf-8').splitlines() if line]

    def test_every_acquisition_identity_including_policy_and_closed_is_durable(self):
        with tempfile.TemporaryDirectory() as folder:
            recorder = self.make(Path(folder))
            plans = []
            outcomes = [('DISABLED', 'capture_disabled'), ('ACCEPTED', None),
                        ('DISABLED', 'policy_skipped_interval'), ('DISABLED', 'policy_skipped_mode'),
                        ('REJECTED_CLOSED', 'persistence_closed')]
            for sequence, (status, reason) in enumerate(outcomes, 1):
                plan = self.acquire(recorder, sequence)
                plans.append(plan)
                if status == 'ACCEPTED':
                    self.assertIsNone(recorder.bind(plan, 7, self.destinations()))
                recorder.settle(plan, status, reason, capture_id=plan.capture_id)
            self.assertTrue(recorder.close(3))
            state = recorder.snapshot()
            self.assertEqual([state[key] for key in ('produced_count', 'accepted_count', 'excluded_count', 'rejected_count')],
                             [5, 1, 3, 1])
            records = self.records(recorder)
            acquisitions = [row for row in records if row.get('kind') == 'image_acquisition']
            self.assertEqual([row['capture_id'] for row in acquisitions], [p.capture_id for p in plans])
            self.assertEqual([row['producer_seq'] for row in acquisitions], list(range(1, 6)))
            self.assertTrue(all(row['image_bytes_count'] == 632 for row in acquisitions))
            self.assertEqual(len({row['capture_id'] for row in acquisitions}), 5)
            self.assertEqual(state['data_integrity_status'], 'NOT_EVALUATED')
            self.assertTrue(state['evidence_complete'] and state['released'] and state['terminal_evidence_committed'])
            self.assertTrue(any(row.get('kind') == 'image_producer_stop' and row['final_producer_seq'] == 5 for row in records))
            self.assertFalse(any(row.get('kind', '').startswith('temperature_') for row in records))

    def test_interval_exclusions_share_deadline_and_keep_legacy_trace_format(self):
        with tempfile.TemporaryDirectory() as folder:
            recorder = ImageProductionRecorder(Path(folder), 'producer', track_outputs=True)
            now = 100.0
            recorder._trace.clock = lambda: now
            recorder._started = True
            recorder._turn()
            self.assertTrue(recorder._trace.flush(force=True))
            source = recorder._required_outputs.open_source()
            try:
                for sequence in (1, 2):
                    plan = self.acquire(recorder, sequence)
                    recorder.settle(plan, 'DISABLED', 'policy_skipped_interval')
                    recorder._turn()
                    now += 0.2
                self.assertEqual(recorder.snapshot()['pending_exclusion_count'], 2)
                self.assertEqual(recorder.snapshot()['committed_exclusion_count'], 0)
                self.assertEqual(recorder._trace.snapshot()['committed_segment_seq'], 1)
                now = 101.0
                recorder._turn()
                self.assertEqual(recorder.snapshot()['committed_exclusion_count'], 2)
                self.assertEqual(recorder._trace.snapshot()['committed_segment_seq'], 2)
            finally:
                source.close()
            # Close with one more staged range before its deadline.
            plan = self.acquire(recorder, 3)
            recorder.settle(plan, 'DISABLED', 'policy_skipped_interval')
            recorder._turn()
            recorder.freeze()
            self.assertTrue(recorder._turn())
            state = recorder.snapshot()
            self.assertTrue(state['evidence_complete'] and state['output_evidence_complete'])
            self.assertEqual(state['pending_outcome_count'], 0)
            rows = self.records(recorder)
            self.assertEqual([row['producer_seq'] for row in rows if row.get('kind') == 'image_acquisition'],
                             [1, 2, 3])
            self.assertEqual([(row['first_producer_seq'], row['last_producer_seq']) for row in rows
                              if row.get('kind') == 'image_disposition_range'], [(1, 1), (2, 2), (3, 3)])
            self.assertEqual(sum(row.get('kind') == 'image_producer_stop' for row in rows), 1)

    def test_interval_exclusion_force_drains_when_rejection_arrives(self):
        with tempfile.TemporaryDirectory() as folder:
            recorder = ImageProductionRecorder(Path(folder), 'producer', track_outputs=True)
            recorder._trace.clock = lambda: 100.0
            recorder._started = True
            recorder._turn()
            self.assertTrue(recorder._trace.flush(force=True))
            recorder.settle(self.acquire(recorder, 1), 'DISABLED', 'policy_skipped_interval')
            recorder._turn()
            self.assertEqual(recorder.snapshot()['committed_exclusion_count'], 0)
            recorder.settle(self.acquire(recorder, 2), 'REJECTED_FULL', 'queue_full')
            recorder._turn()
            state = recorder.snapshot()
            self.assertEqual(state['committed_exclusion_count'], 1)
            self.assertEqual(state['committed_rejection_count'], 1)
            self.assertEqual(state['pending_outcome_count'], 0)
            recorder.freeze()
            self.assertTrue(recorder._turn())
            self.assertTrue(recorder.snapshot()['evidence_complete'])

    def test_pending_acquisition_does_not_force_staged_interval_exclusion(self):
        with tempfile.TemporaryDirectory() as folder:
            recorder = ImageProductionRecorder(Path(folder), 'producer', track_outputs=True)
            now = 100.0
            recorder._trace.clock = lambda: now
            recorder._started = True
            recorder._turn()
            self.assertTrue(recorder._trace.flush(force=True))
            recorder.settle(self.acquire(recorder, 1), 'DISABLED', 'policy_skipped_interval')
            recorder._turn()
            now = 100.4
            unresolved = self.acquire(recorder, 2)
            recorder._turn()
            state = recorder.snapshot()
            self.assertEqual(state['pending_disposition_count'], 1)
            self.assertEqual(state['pending_exclusion_count'], 1)
            self.assertEqual(state['committed_exclusion_count'], 0)
            self.assertEqual(state['trace']['committed_segment_seq'], 1)
            now = 101.0
            recorder._turn()
            self.assertEqual(recorder.snapshot()['committed_exclusion_count'], 1)
            self.assertEqual(recorder.snapshot()['pending_disposition_count'], 1)
            recorder.settle(unresolved, 'REJECTED_FULL', 'queue_full')
            recorder._turn()
            self.assertEqual(recorder.snapshot()['committed_rejection_count'], 1)
            recorder.freeze()
            self.assertTrue(recorder._turn())
            state = recorder.snapshot()
            self.assertTrue(state['evidence_complete'] and state['output_evidence_complete'])
            self.assertEqual(state['pending_outcome_count'], 0)
            rows = self.records(recorder)
            self.assertEqual([row['producer_seq'] for row in rows if row.get('kind') == 'image_acquisition'], [1, 2])
            self.assertEqual([(row['first_producer_seq'], row['last_producer_seq']) for row in rows
                              if row.get('kind') == 'image_disposition_range'], [(1, 1), (2, 2)])

    def test_published_output_forces_staged_exclusion_and_retains_receipt_order(self):
        with tempfile.TemporaryDirectory() as folder:
            recorder = ImageProductionRecorder(Path(folder), 'producer', track_outputs=True)
            now = 100.0
            recorder._trace.clock = lambda: now
            recorder._started = True
            recorder._turn()
            self.assertTrue(recorder._trace.flush(force=True))
            recorder.settle(self.acquire(recorder, 1), 'DISABLED', 'policy_skipped_interval')
            recorder._turn()
            now = 100.4
            plan = self.acquire(recorder, 2)
            self.assertIsNone(recorder.bind(plan, 7, self.destinations()))
            publisher = recorder._image_outputs
            intent = plan.output_intent
            intent.claim(plan.capture_id, 7, self.destinations())
            publisher.accept(intent)
            recorder._turn()
            self.assertEqual(recorder.snapshot()['committed_exclusion_count'], 0)
            self.assertEqual(publisher.snapshot()['committed_output_count'], 0)
            recorder.settle(plan, 'ACCEPTED', None)
            attempt = publisher.attempt(intent, b's'*32)
            attempt.data('image_fact', 'DATA_WRITTEN', b'f'*32, (1, 2, 400, 3))
            attempt.data('image_jpeg', 'DATA_WRITTEN', b'j'*32, (1, 4, 632, 5))
            result = attempt.finish()
            self.assertTrue(publisher.publish(result))
            self.assertFalse(result._acknowledged)
            recorder._turn()
            self.assertTrue(result._acknowledged)
            self.assertEqual(recorder.snapshot()['committed_exclusion_count'], 1)
            self.assertEqual(publisher.snapshot()['committed_output_count'], 2)
            self.assertEqual(recorder.snapshot()['trace']['committed_segment_seq'], 2)
            recorder.freeze()
            self.assertTrue(recorder._turn())
            self.assertTrue(recorder.snapshot()['output_evidence_complete'])

    def test_unresolved_output_failure_still_forces_staged_exclusion(self):
        for failure in ('RECOVERY_PENDING', 'UNCERTAIN', 'FAILED'):
            with self.subTest(failure=failure), tempfile.TemporaryDirectory() as folder:
                recorder = ImageProductionRecorder(Path(folder), 'producer', track_outputs=True)
                now = 100.0
                recorder._trace.clock = lambda: now
                recorder._started = True
                recorder._turn()
                self.assertTrue(recorder._trace.flush(force=True))
                recorder.settle(self.acquire(recorder, 1), 'DISABLED', 'policy_skipped_interval')
                recorder._turn()
                plan = self.acquire(recorder, 2)
                self.assertIsNone(recorder.bind(plan, 7, self.destinations()))
                publisher = recorder._image_outputs
                intent = plan.output_intent
                intent.claim(plan.capture_id, 7, self.destinations())
                publisher.accept(intent)
                recorder.settle(plan, 'ACCEPTED', None)
                attempt = publisher.attempt(intent, b's'*32)
                attempt.data('image_fact', failure)
                recorder._turn()
                self.assertEqual(recorder.snapshot()['committed_exclusion_count'], 1)
                self.assertEqual(publisher.snapshot()['committed_output_count'], 0)
                result = attempt.finish()
                self.assertTrue(publisher.publish(result))
                recorder.freeze()
                now = 101.0
                recorder._turn()
                self.assertTrue(recorder._turn())
                self.assertTrue(result._acknowledged)
                self.assertFalse(recorder.snapshot()['output_evidence_complete'])

    def test_preparing_output_cannot_extend_existing_interval_deadline(self):
        with tempfile.TemporaryDirectory() as folder:
            recorder = ImageProductionRecorder(Path(folder), 'producer', track_outputs=True)
            now = 100.0
            recorder._trace.clock = lambda: now
            recorder._started = True
            recorder._turn()
            self.assertTrue(recorder._trace.flush(force=True))
            recorder.settle(self.acquire(recorder, 1), 'DISABLED', 'policy_skipped_interval')
            recorder._turn()
            now = 100.4
            plan = self.acquire(recorder, 2)
            self.assertIsNone(recorder.bind(plan, 7, self.destinations()))
            publisher = recorder._image_outputs
            intent = plan.output_intent
            intent.claim(plan.capture_id, 7, self.destinations())
            publisher.accept(intent)
            recorder.settle(plan, 'ACCEPTED', None)
            attempt = publisher.attempt(intent, b's'*32)
            attempt.data('image_fact', 'DATA_WRITTEN', b'f'*32, (1, 2, 400, 3))
            recorder._turn()
            self.assertEqual(recorder.snapshot()['committed_exclusion_count'], 0)
            now = 101.0
            recorder._turn()
            self.assertEqual(recorder.snapshot()['committed_exclusion_count'], 1)
            self.assertEqual(publisher.snapshot()['committed_output_count'], 0)
            attempt.data('image_jpeg', 'DATA_WRITTEN', b'j'*32, (1, 4, 632, 5))
            result = attempt.finish()
            self.assertTrue(publisher.publish(result))
            recorder.freeze()
            now = 102.0
            recorder._turn()
            self.assertTrue(recorder._turn())
            self.assertTrue(result._acknowledged)
            self.assertTrue(recorder.snapshot()['output_evidence_complete'])

    def test_foreign_duplicate_or_wrong_id_settlement_cannot_rewrite_counts(self):
        with tempfile.TemporaryDirectory() as folder:
            root = Path(folder)
            recorder, other = self.make(root), self.make(root)
            plan = self.acquire(recorder, 1)
            self.assertIs(copy.copy(plan), plan)
            self.assertIs(copy.deepcopy(plan), plan)
            with self.assertRaises(ValueError):
                other.settle(plan, 'DISABLED', 'foreign')
            with self.assertRaises(ValueError):
                recorder.settle(plan, 'DISABLED', 'wrong', capture_id='other-id')
            with self.assertRaises(ValueError):
                recorder.settle(plan, 'ACCEPTED', None)
            recorder.settle(plan, 'DISABLED', 'capture_disabled')
            with self.assertRaises(ValueError):
                recorder.settle(plan, 'REJECTED_CLOSED', 'second')
            self.assertEqual(recorder.snapshot()['accounted_count'], 1)
            self.assertTrue(recorder.close(3))
            self.assertTrue(other.close(3))

    def test_selected_generation_and_both_destinations_are_immutable(self):
        with tempfile.TemporaryDirectory() as folder:
            recorder = self.make(Path(folder))
            first = self.acquire(recorder, 1)
            second = self.acquire(recorder, 2)
            self.assertIsNone(recorder.bind(first, 7, self.destinations('a')))
            self.assertIsNone(recorder.bind(second, 8, self.destinations('b')))
            with self.assertRaises(ValueError):
                recorder.bind(first, 8, self.destinations('b'))
            recorder.settle(second, 'ACCEPTED', None)
            recorder.settle(first, 'ACCEPTED', None)
            self.assertTrue(recorder.close(3))
            bindings = [row for row in self.records(recorder) if row.get('kind') == 'image_admission_binding']
            self.assertEqual([(row['capture_id'], row['config_generation']) for row in bindings],
                             [(first.capture_id, 7), (second.capture_id, 8)])
            self.assertEqual(bindings[0]['destinations'], [list(item) for item in self.destinations('a')])
            self.assertEqual(recorder.snapshot()['unaccounted_count'], 0)

    def test_identity_credit_refusal_keeps_counts_but_never_complete_uuid_evidence(self):
        with tempfile.TemporaryDirectory() as folder:
            recorder = self.make(Path(folder))
            append = recorder._trace.append
            with patch.object(recorder._trace, 'append', side_effect=lambda record:
                              None if record.get('kind') == 'image_acquisition' else append(record)):
                plan = self.acquire(recorder, 1)
            self.assertFalse(plan.identity_retained)
            self.assertEqual(recorder.bind(plan, 1, self.destinations()),
                             ('REJECTED_LIMIT', 'image_acquisition_trace_capacity'))
            with self.assertRaises(ValueError):
                recorder.settle(plan, 'ACCEPTED', None)
            recorder.settle(plan, 'REJECTED_LIMIT', 'image_acquisition_trace_capacity')
            self.assertFalse(recorder.close(3))
            state = recorder.snapshot()
            self.assertEqual((state['produced_count'], state['rejected_count'], state['identity_detail_missing_count']), (1, 1, 1))
            self.assertTrue(state['details_incomplete'] and state['released'] and state['terminal_evidence_committed'])
            self.assertFalse(state['evidence_complete'])
            summary, = [row for row in self.records(recorder) if row.get('kind') == 'image_producer_summary']
            self.assertEqual(summary['identity_detail_missing_count'], 1)

    def test_binding_credit_refusal_does_not_fabricate_data_acceptance(self):
        with tempfile.TemporaryDirectory() as folder:
            recorder = self.make(Path(folder))
            plan = self.acquire(recorder, 1)
            append = recorder._trace.append
            with patch.object(recorder._trace, 'append', side_effect=lambda record:
                              None if record.get('kind') == 'image_admission_binding' else append(record)):
                result = recorder.bind(plan, 1, self.destinations())
            self.assertEqual(result, ('REJECTED_LIMIT', 'image_binding_trace_capacity'))
            recorder.settle(plan, *result)
            self.assertTrue(recorder.close(3))
            self.assertEqual(recorder.snapshot()['identity_detail_missing_count'], 0)

    def test_real_two_segment_pressure_never_turns_ordinal_ranges_into_uuid_evidence(self):
        with tempfile.TemporaryDirectory() as folder:
            recorder = self.make(Path(folder))
            with patch.object(recorder._trace, 'flush', return_value=False):
                for sequence in range(2001):
                    recorder._trace.append({'kind': 'fixture_noise', 'index': sequence})
                self.assertEqual(recorder._trace.snapshot()['pending_segments'], 2)
                plan = self.acquire(recorder, 1)
                self.assertFalse(plan.identity_retained)
                result = recorder.bind(plan, 1, self.destinations())
                self.assertEqual(result, ('REJECTED_LIMIT', 'image_acquisition_trace_capacity'))
                recorder.settle(plan, *result)
                self.assertLessEqual(recorder._trace.snapshot()['pending_bytes'], 2*1024**2)
            self.assertFalse(recorder.close(3))
            state = recorder.snapshot()
            self.assertTrue(state['released'] and state['terminal_evidence_committed'])
            self.assertEqual(state['committed_outcome_count'], 1)
            self.assertTrue(state['details_incomplete'])

    def test_failed_bind_does_not_alias_a_mutable_destination_container(self):
        with tempfile.TemporaryDirectory() as folder:
            recorder = self.make(Path(folder))
            plan = self.acquire(recorder, 1)
            original = list(self.destinations('a'))
            self.assertIsNone(recorder.bind(plan, 1, original))
            original[0] = ('image_fact', 'replaced')
            recorder.settle(plan, 'ACCEPTED', None)
            self.assertTrue(recorder.close(3))
            binding, = [r for r in self.records(recorder) if r.get('kind') == 'image_admission_binding']
            self.assertEqual(binding['destinations'][0], ['image_fact', 'a'*64])

    def test_invalid_inputs_do_not_change_the_independent_boundary(self):
        with tempfile.TemporaryDirectory() as folder:
            recorder = self.make(Path(folder))
            valid = 'spotimg_20261104T000000000000Z_'+'a'*32
            for capture_id, captured_at, size in [('wrong', 1., 1), (valid, float('nan'), 1), (valid, 1., -1)]:
                with self.assertRaises(ValueError):
                    recorder.acquire(1, capture_id, captured_at=captured_at, image_bytes_count=size)
            self.assertEqual(recorder.snapshot()['produced_count'], 0)
            plan = self.acquire(recorder, 1)
            for generation, destinations in [(0, self.destinations()), (1, (('image_fact', 'a'),))]:
                with self.assertRaises(ValueError):
                    recorder.bind(plan, generation, destinations)
            recorder.settle(plan, 'DISABLED', 'capture_disabled')
            self.assertTrue(recorder.close(3))

    def test_real_publication_io_runs_outside_recorder_locks(self):
        with tempfile.TemporaryDirectory() as folder:
            recorder = self.make(Path(folder))
            published = []
            publish = recorder._trace._publish
            publication_allowed = threading.Event()
            self.addCleanup(publication_allowed.set)

            def inspected(segment):
                self.assertTrue(publication_allowed.wait(3))
                for lock in (recorder._state_lock, recorder._append_lock):
                    self.assertTrue(lock.acquire(blocking=False), 'publisher held a producer gate during I/O')
                    lock.release()
                published.append(segment.sequence)
                return publish(segment)

            with patch.object(recorder._trace, '_publish', inspected):
                plan = self.acquire(recorder, 1)
                recorder.settle(plan, 'DISABLED', 'capture_disabled')
                recorder.freeze()
                # No competing producer holds a gate while checking the I/O
                # thread. Checking globally unlocked gates during live acquire
                # would mistake another thread's valid critical section for
                # the publisher owning a lock across I/O.
                publication_allowed.set()
                recorder._thread.join(3)
                self.assertTrue(recorder.close(3))
            self.assertTrue(published)

    def test_freeze_retains_late_preparation_and_settlement(self):
        with tempfile.TemporaryDirectory() as folder:
            recorder = self.make(Path(folder), after=23)
            plan = self.acquire(recorder, 24)
            recorder.freeze()
            with self.assertRaises(ValueError):
                self.acquire(recorder, 25)
            self.assertFalse(recorder.close(.02))
            self.assertEqual(recorder.snapshot()['pending_disposition_count'], 1)
            self.assertIsNone(recorder.bind(plan, 4, self.destinations()))
            recorder.settle(plan, 'ACCEPTED', None)
            self.assertTrue(recorder.close(3))
            self.assertEqual((recorder.snapshot()['produced_count'], recorder.snapshot()['last_producer_seq']), (1, 24))

    def test_failed_publication_retries_the_exact_claim_and_acquisition(self):
        with tempfile.TemporaryDirectory() as folder:
            recorder = self.make(Path(folder))
            entered = threading.Event()

            def failed(_segment):
                entered.set()
                raise OSError('injected publication failure')

            with patch.object(recorder._trace, '_publish', failed):
                plan = self.acquire(recorder, 1)
                recorder.settle(plan, 'DISABLED', 'capture_disabled')
                recorder.freeze()
                self.assertTrue(entered.wait(3))
                self.assertFalse(recorder.close(.02))
                claim = recorder._ledger.claim_range()
                self.assertIsNotNone(claim)
                self.assertIs(recorder._ledger.claim_range(), claim)
                self.assertEqual(recorder.snapshot()['pending_outcome_count'], 1)
            self.assertTrue(recorder.close(3))
            self.assertEqual(len([r for r in self.records(recorder) if r.get('kind') == 'image_acquisition']), 1)
            self.assertEqual(recorder.snapshot()['committed_outcome_count'], 1)

    def test_empty_scope_and_failed_start_are_distinguished(self):
        with tempfile.TemporaryDirectory() as folder:
            root = Path(folder)
            empty = self.make(root)
            self.assertTrue(empty.close(3))
            self.assertEqual(empty.snapshot()['produced_count'], 0)
            failed = ImageProductionRecorder(root, 'failed')
            with patch.object(threading.Thread, 'start', side_effect=RuntimeError('start failed')):
                self.assertFalse(failed.start())
            plan = self.acquire(failed, 1)
            self.assertFalse(plan.identity_retained)
            self.assertEqual(failed.bind(plan, 1, self.destinations())[0], 'REJECTED_UNAVAILABLE')
            failed.settle(plan, 'REJECTED_UNAVAILABLE', 'image_trace_writer_unavailable')
            self.assertFalse(failed.close(.02))
            self.assertFalse(failed.snapshot()['terminal_evidence_committed'])

    def test_required_two_sink_close_reconciles_one_original_acquisition(self):
        with tempfile.TemporaryDirectory() as folder:
            recorder = ImageProductionRecorder(Path(folder), 'output-producer', track_outputs=True)
            self.assertTrue(recorder.start())
            self.addCleanup(recorder.close, 3)
            source = recorder._image_outputs.open_source()
            self.addCleanup(source.close)
            plan = self.acquire(recorder, 1)
            self.assertIsNone(recorder.bind(plan, 7, self.destinations()))
            intent = plan.output_intent
            self.assertIsNotNone(intent)
            intent.claim(plan.capture_id, 7, self.destinations())
            recorder._image_outputs.accept(intent)
            recorder.settle(plan, 'ACCEPTED', None, capture_id=plan.capture_id)
            attempt = recorder._image_outputs.attempt(intent, b's' * 32)
            attempt.data('image_jpeg', 'DATA_WRITTEN', b'j' * 32, (1, 2, 632, 4))
            attempt.data('image_fact', 'RECOVERY_PENDING')
            self.assertTrue(recorder._image_outputs.publish(attempt.finish()))
            self.assertFalse(recorder.close(.02))
            self.assertFalse(recorder.snapshot()['released'])
            self.assertEqual(recorder.snapshot()['expected_output_count'], 2)

            retry = recorder._image_outputs.attempt(intent, b's' * 32)
            retry.data('image_jpeg', 'ALREADY_COMMITTED', b'j' * 32, (1, 2, 632, 4))
            retry.data('image_fact', 'DATA_WRITTEN', b'f' * 32, (1, 3, 400, 5))
            self.assertTrue(recorder._image_outputs.publish(retry.finish()))
            source.close()
            self.assertTrue(recorder.close(3))
            state = recorder.snapshot()
            self.assertEqual(state['accepted_count'], 1)
            self.assertEqual(state['expected_output_count'], 2)
            self.assertTrue(state['output_evidence_complete'] and state['released'])
            for counts in state['current_state_counts'].values():
                self.assertEqual(counts['COMMITTED'], 1)
                self.assertEqual(sum(counts.values()), 1)
            summary, = [row for row in self.records(recorder) if row.get('kind') == 'image_producer_summary']
            self.assertEqual((summary['accepted_count'], summary['expected_output_count']), (1, 2))
            self.assertTrue(summary['output_evidence_complete'])


if __name__ == '__main__':
    unittest.main()
