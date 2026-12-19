"""Two original image sinks, real bounded trace receipts and stale ACKs."""
import copy
import json
from pathlib import Path
import queue
import tempfile
import threading
import unittest
from unittest.mock import patch

from backend.FacilityData.image_output_evidence import ImageOutputPublisher
from backend.FacilityData.persistence_trace import PersistenceTraceWriter


class ImageOutputEvidenceTests(unittest.TestCase):
    def setUp(self):
        temporary = tempfile.TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        self.root = Path(temporary.name)
        self.trace = PersistenceTraceWriter(self.root, 'image-producer', config_generation=0)
        self.publisher = ImageOutputPublisher(self.trace, threading.Lock(), threading.Event(), 'original-image-run')
        self.destinations = (('image_fact', str(self.root)), ('image_jpeg', str(self.root / 'images')))
        self.source = self.publisher.open_source()

    def accept(self, key='capture-one'):
        intent = self.publisher.intent(key, 1, self.destinations)
        intent.claim(key, 1, self.destinations)
        self.publisher.accept(intent)
        return intent

    def result(self, intent, fact='DATA_WRITTEN'):
        attempt = self.publisher.attempt(intent, b's' * 32)
        attempt.data('image_jpeg', 'DATA_WRITTEN', b'j' * 32, (1, 2, 632, 4))
        if fact == 'DATA_WRITTEN':
            attempt.data('image_fact', fact, b'f' * 32, (1, 3, 400, 5))
        else:
            attempt.data('image_fact', fact)
        return attempt.finish()

    def test_original_capability_and_source_are_one_shot_without_inventing_two_captures(self):
        intent = self.accept()
        self.assertIs(copy.copy(intent), intent)
        self.assertIs(copy.deepcopy(intent), intent)
        with self.assertRaises(ValueError):
            intent.claim(intent.capture_id, 1, self.destinations)
        with self.assertRaises(ValueError):
            self.publisher.accept(intent)
        state = self.publisher.snapshot()
        self.assertEqual(state['expected_output_count'], 2)
        for sink in ('image_jpeg', 'image_fact'):
            self.assertEqual(state['current_state_counts'][sink]['PENDING'], 1)
            self.assertEqual(sum(state['current_state_counts'][sink].values()), 1)
        self.source.close()
        self.source.close()
        self.assertEqual(self.publisher.snapshot()['open_output_source_count'], 0)
        self.assertFalse(self.publisher.snapshot()['all_outputs_committed'])

    def test_actual_queue_refusal_does_not_count_an_accepted_output(self):
        native = queue.Queue(maxsize=1)
        native.put_nowait('previously-owned')
        rejected = self.publisher.intent('queue-refused', 1, self.destinations)
        rejected.claim('queue-refused', 1, self.destinations)
        with self.assertRaises(queue.Full):
            self.publisher.accept(rejected, commit_admission=lambda: native.put_nowait('new-body'))
        state = self.publisher.snapshot()
        self.assertEqual(state['expected_output_count'], 0)
        self.assertEqual(native.get_nowait(), 'previously-owned')
        for counts in state['current_state_counts'].values():
            self.assertEqual(sum(counts.values()), 0)
        accepted = self.publisher.intent('accepted-original', 1, self.destinations)
        accepted.claim('accepted-original', 1, self.destinations)
        self.publisher.accept(accepted, commit_admission=lambda: native.put_nowait('one-original'))
        self.assertEqual(native.qsize(), 1)
        self.assertEqual(self.publisher.snapshot()['expected_output_count'], 2)
        with self.assertRaises(ValueError):
            self.publisher.accept(accepted, commit_admission=lambda: native.put_nowait('duplicate'))
        self.assertEqual(native.get_nowait(), 'one-original')
        self.assertTrue(native.empty())

    def test_failed_publisher_refuses_before_the_native_queue_commit(self):
        native = queue.Queue(maxsize=1)
        intent = self.publisher.intent('not-published', 1, self.destinations)
        intent.claim('not-published', 1, self.destinations)
        self.publisher.fail()
        with self.assertRaises(ValueError):
            self.publisher.accept(intent, commit_admission=lambda: native.put_nowait('forbidden'))
        self.assertTrue(native.empty())
        self.assertEqual(self.publisher.snapshot()['expected_output_count'], 0)

    def test_failure_cannot_interleave_between_native_queue_commit_and_output_acceptance(self):
        native = queue.Queue(maxsize=1)
        intent = self.publisher.intent('racing-original', 1, self.destinations)
        intent.claim('racing-original', 1, self.destinations)
        entered, release, failure_started, failed = (threading.Event() for _ in range(4))
        errors = []

        def transfer():
            native.put_nowait('one-original')
            entered.set()
            if not release.wait(2):
                raise RuntimeError('test did not release the admission barrier')

        def admit():
            try:
                self.publisher.accept(intent, commit_admission=transfer)
            except Exception as error:
                errors.append(error)

        def fail():
            failure_started.set()
            self.publisher.fail()
            failed.set()

        admission = threading.Thread(target=admit)
        failure = threading.Thread(target=fail)
        admission.start()
        try:
            self.assertTrue(entered.wait(1))
            failure.start()
            self.assertTrue(failure_started.wait(1))
            self.assertFalse(failed.is_set())
            self.assertEqual(native.qsize(), 1)
        finally:
            release.set()
            admission.join(2)
            if failure.ident is not None:
                failure.join(2)
        self.assertFalse(admission.is_alive() or failure.is_alive())
        self.assertEqual(errors, [])
        self.assertTrue(failed.is_set())
        state = self.publisher.snapshot()
        self.assertEqual(state['expected_output_count'], 2)
        self.assertTrue(state['output_publisher_failed'])
        self.assertFalse(state['all_outputs_committed'])
        for counts in state['current_state_counts'].values():
            self.assertEqual(counts['PENDING'], 1)
            self.assertEqual(sum(counts.values()), 1)

    def test_jpeg_phase_and_partial_fact_retry_keep_independent_current_states(self):
        intent = self.accept()
        attempt = self.publisher.attempt(intent, b's' * 32)
        attempt.data('image_jpeg', 'DATA_WRITTEN', b'j' * 32, (1, 2, 632, 4))
        counts = self.publisher.snapshot()['current_state_counts']
        self.assertEqual(counts['image_jpeg']['DATA_WRITTEN_EVIDENCE_PENDING'], 1)
        self.assertEqual(counts['image_fact']['PENDING'], 1)
        attempt.data('image_fact', 'RECOVERY_PENDING')
        result = attempt.finish()
        self.assertTrue(self.publisher.publish(result))
        self.trace.flush(force=True)
        self.publisher.acknowledge()
        counts = self.publisher.snapshot()['current_state_counts']
        self.assertEqual(counts['image_jpeg']['COMMITTED'], 1)
        self.assertEqual(counts['image_fact']['RECOVERY_PENDING'], 1)
        self.assertFalse(self.publisher.snapshot()['all_outputs_committed'])

    def test_closeout_wait_requests_trace_owner_and_requires_matching_ack(self):
        result = self.result(self.accept())
        self.assertTrue(self.publisher.publish(result))
        self.publisher._wake.clear()
        completed = threading.Event()
        errors = []

        def wait():
            try:
                self.publisher.wait_for_committed(result, 2.)
            except Exception as error:
                errors.append(error)
            finally:
                completed.set()

        waiter = threading.Thread(target=wait)
        waiter.start()
        try:
            self.assertTrue(self.publisher._wake.wait(1.))
            self.assertTrue(self.publisher.commit_requested())
            self.assertFalse(completed.is_set())
            self.assertTrue(self.trace.flush(force=True))
            self.assertFalse(completed.is_set())
            self.publisher.acknowledge()
            self.assertTrue(completed.wait(1.))
            self.assertFalse(self.publisher.commit_requested())
            self.assertEqual(errors, [])
        finally:
            self.publisher.fail()
            waiter.join(3.)
        self.assertFalse(waiter.is_alive())

    def test_partial_and_recovered_results_share_token_without_committing_jpeg_twice(self):
        intent = self.accept()
        partial = self.result(intent, 'RECOVERY_PENDING')
        self.publisher.publish(partial)
        recovered = self.result(intent)
        self.publisher.publish(recovered)
        self.assertEqual(self.trace.snapshot()['pending_segments'], 1)
        self.assertEqual(self.publisher.snapshot()['pending_output_evidence_count'], 2)
        self.trace.flush(force=True)
        self.publisher.acknowledge()
        self.publisher.acknowledge()
        for values in self.publisher.snapshot()['current_state_counts'].values():
            self.assertEqual(values['COMMITTED'], 1)
            self.assertEqual(sum(values.values()), 1)
        self.assertEqual(self.publisher.snapshot()['reported_output_count'], 2)
        self.assertTrue(self.publisher.snapshot()['all_outputs_committed'])

    def test_old_success_ack_cannot_commit_a_later_uncertain_fact(self):
        intent = self.accept()
        self.publisher.publish(self.result(intent))
        later = self.result(intent, 'UNCERTAIN')
        self.publisher.publish(later)
        self.trace.flush(force=True)
        self.publisher.acknowledge()
        counts = self.publisher.snapshot()['current_state_counts']
        self.assertEqual(counts['image_jpeg']['COMMITTED'], 1)
        self.assertEqual(counts['image_fact']['UNCERTAIN'], 1)
        self.assertEqual(counts['image_fact']['COMMITTED'], 0)
        self.assertFalse(self.publisher.snapshot()['all_outputs_committed'])

    def test_metadata_refusal_retains_one_original_result_until_transfer(self):
        intent = self.accept()
        result = self.result(intent)
        with patch.object(self.trace, 'append', return_value=None):
            self.assertFalse(self.publisher.publish(result))
        self.assertEqual(self.publisher.snapshot()['reported_output_count'], 0)
        with self.assertRaises(ValueError):
            self.publisher.attempt(intent, b's' * 32)
        self.assertTrue(self.publisher.publish(result))
        self.assertTrue(self.publisher.publish(result))
        self.assertEqual(self.publisher.snapshot()['pending_output_evidence_count'], 1)
        self.assertEqual(self.publisher.snapshot()['reported_output_count'], 2)

    def test_foreign_scope_binding_and_changed_original_source_hash_are_refused(self):
        intent = self.publisher.intent('capture-one', 1, self.destinations)
        with self.assertRaises(ValueError):
            intent.claim('capture-two', 1, self.destinations)
        with self.assertRaises(ValueError):
            intent.claim('capture-one', 2, self.destinations)
        intent.claim('capture-one', 1, self.destinations)
        self.publisher.accept(intent)
        result = self.result(intent)
        other_trace = PersistenceTraceWriter(self.root / 'other', 'other', config_generation=0)
        other = ImageOutputPublisher(other_trace, threading.Lock(), threading.Event(), 'another-run')
        with self.assertRaises(ValueError):
            other.publish(result)
        self.publisher.publish(result)
        with self.assertRaises(ValueError):
            self.publisher.attempt(intent, b'x' * 32)
        other_trace.append({'kind': 'unrelated'})
        other_trace.flush(force=True)
        other.acknowledge()
        self.publisher.acknowledge()
        self.assertEqual(self.publisher.snapshot()['committed_output_count'], 0)

    def test_copy_of_finished_attempt_cannot_modify_a_later_attempt(self):
        intent = self.accept()
        attempt = self.publisher.attempt(intent, b's' * 32)
        copied = copy.copy(attempt)
        attempt.data('image_jpeg', 'RECOVERY_PENDING')
        attempt.data('image_fact', 'RECOVERY_PENDING')
        self.publisher.publish(attempt.finish())
        later = self.publisher.attempt(intent, b's' * 32)
        with self.assertRaises(ValueError):
            copied.data('image_fact', 'UNCERTAIN')
        later.data('image_jpeg', 'DATA_WRITTEN', b'j' * 32, (1, 2, 632, 4))
        later.data('image_fact', 'DATA_WRITTEN', b'f' * 32, (1, 3, 400, 5))
        self.publisher.publish(later.finish())

    def test_reconfirmed_jpeg_reports_actual_reuse_without_an_extra_commit(self):
        intent = self.accept()
        self.publisher.publish(self.result(intent, 'RECOVERY_PENDING'))
        self.trace.flush(force=True)
        self.publisher.acknowledge()
        later = self.publisher.attempt(intent, b's' * 32)
        later.data('image_jpeg', 'ALREADY_COMMITTED', b'j' * 32, (1, 2, 632, 4))
        later.data('image_fact', 'DATA_WRITTEN', b'f' * 32, (1, 3, 400, 5))
        self.publisher.publish(later.finish())
        self.trace.flush(force=True)
        self.publisher.acknowledge()
        records = [json.loads(line) for file in sorted(self.root.rglob('*.trace.jsonl'))
                   for line in file.read_text(encoding='utf-8').splitlines() if line]
        self.assertEqual(records[-1]['outputs']['image_jpeg']['data_result'], 'ALREADY_COMMITTED')
        for values in self.publisher.snapshot()['current_state_counts'].values():
            self.assertEqual(values['COMMITTED'], 1)
            self.assertEqual(sum(values.values()), 1)

    def test_failure_metadata_ack_and_closed_source_do_not_invent_data_success(self):
        for key, state in enumerate(('FAILED', 'UNCERTAIN', 'RECOVERY_PENDING')):
            self.publisher.publish(self.result(self.accept(f'capture-{key}'), state))
        self.trace.flush(force=True)
        self.publisher.acknowledge()
        self.source.close()
        state = self.publisher.snapshot()
        self.assertTrue(state['output_sources_settled'])
        self.assertFalse(state['outputs_drained'] or state['all_outputs_committed'])
        self.assertEqual(state['current_state_counts']['image_jpeg']['COMMITTED'], 3)
        for name in ('FAILED', 'UNCERTAIN', 'RECOVERY_PENDING'):
            self.assertEqual(state['current_state_counts']['image_fact'][name], 1)

    def test_real_trace_receipts_stay_bounded_and_only_untransferred_result_retries(self):
        accepted = 0
        for index in range(2001):
            result = self.result(self.accept(f'capture-{index}'))
            if not self.publisher.publish(result):
                break
            accepted += 1
        self.assertGreater(accepted, 1000)
        self.assertLessEqual(accepted, 2000)
        self.assertEqual(self.publisher.snapshot()['pending_output_evidence_count'], accepted)
        self.assertEqual(self.publisher.snapshot()['reported_output_count'], 2*accepted)
        self.assertLessEqual(self.trace.snapshot()['pending_bytes'], 2*1024**2)
        while self.trace.snapshot()['pending_segments']:
            self.trace.flush(force=True)
            self.publisher.acknowledge()
        self.assertEqual(self.publisher.snapshot()['committed_output_count'], 2*accepted)
        self.assertTrue(self.publisher.publish(result))
        self.assertTrue(self.publisher.publish(result))
        self.trace.flush(force=True)
        self.publisher.acknowledge()
        self.assertEqual(self.publisher.snapshot()['committed_output_count'], 2*(accepted+1))
        self.assertTrue(self.publisher.snapshot()['current_state_counts_reconciled'])


if __name__ == '__main__':
    unittest.main()
