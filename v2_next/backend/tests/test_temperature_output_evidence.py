"""Capability, namespace and shared-token checks with a real trace writer."""
import copy
from pathlib import Path
import tempfile
import threading
import unittest
from unittest.mock import patch

from backend.FacilityData.persistence_trace import PersistenceTraceWriter
from backend.FacilityData.temperature_output_evidence import TemperatureOutputPublisher


class TemperatureOutputEvidenceTests(unittest.TestCase):
    def setUp(self):
        directory = tempfile.TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        self.root = Path(directory.name)
        self.trace = PersistenceTraceWriter(self.root, 'producer', config_generation=0)
        self.publisher = TemperatureOutputPublisher(self.trace, threading.Lock(), threading.Event(), 'scope-one')
        self.intent = self.publisher.intent('producer:1', 'owner-one', 1, self.root/'facts.csv')
        self.intent.claim(self.intent.key, self.intent.binding)
        self.source = self.intent.open_source()

    def finish(self, intent, state='DATA_WRITTEN'):
        self.source.accept(intent)
        self.source.finish_data(intent, state, b's'*32, b'o'*32, (1, 2, 3, 4))

    def test_copies_keep_exactly_one_claim_accept_and_source_close(self):
        self.assertIs(copy.copy(self.intent), self.intent)
        self.assertIs(copy.deepcopy(self.intent), self.intent)
        with self.assertRaises(ValueError):
            self.intent.claim(self.intent.key, self.intent.binding)
        self.source.accept(self.intent)
        with self.assertRaises(ValueError):
            self.source.accept(copy.copy(self.intent))
        self.assertEqual(self.source.snapshot()['expected_output_count'], 1)
        self.assertIs(copy.copy(self.source), self.source)
        self.assertIs(copy.deepcopy(self.source), self.source)
        self.source.close()
        copy.copy(self.source).close()
        self.assertEqual(self.publisher.snapshot()['open_output_source_count'], 0)
        self.assertFalse(self.publisher.snapshot()['all_outputs_committed'])

    def test_other_owner_and_publisher_cannot_borrow_this_capability(self):
        wrong = self.publisher.intent('producer:2', 'owner-two', 2, self.root/'other.csv')
        with self.assertRaises(ValueError):
            wrong.claim('producer:1', self.intent.binding)
        wrong.claim(wrong.key, wrong.binding)
        with self.assertRaises(ValueError):
            self.source.accept(wrong)
        self.finish(self.intent)
        other = TemperatureOutputPublisher(self.trace, threading.Lock(), threading.Event(), 'scope-two')
        with self.assertRaises(ValueError):
            other.publish(self.intent)
        other.acknowledge()
        self.assertEqual(self.source.snapshot()['current_state_counts']['temperature_fact']['COMMITTED'], 0)

    def test_multiple_outputs_share_a_segment_and_commit_only_after_own_publication(self):
        second = self.publisher.intent('producer:2', 'owner-one', 1, self.root/'facts.csv')
        second.claim(second.key, second.binding)
        for intent in (self.intent, second):
            self.finish(intent)
            self.assertTrue(self.source.publish(intent))
        self.assertEqual(self.publisher.snapshot()['pending_output_evidence_count'], 2)
        self.assertEqual(self.trace.snapshot()['pending_segments'], 1)
        self.publisher.acknowledge()
        self.assertEqual(self.source.snapshot()['current_state_counts']['temperature_fact']['COMMITTED'], 0)
        self.trace.flush(force=True)
        self.publisher.acknowledge()
        self.publisher.acknowledge()
        counts = self.source.snapshot()['current_state_counts']['temperature_fact']
        self.assertEqual((counts['COMMITTED'], counts['DATA_WRITTEN_EVIDENCE_PENDING']), (2, 0))
        self.assertTrue(self.source.publish(self.intent))
        self.assertEqual(self.publisher.snapshot()['reported_output_count'], 2)
        self.assertTrue(self.source.snapshot()['outputs_drained'])

    def test_failed_uncertain_and_recovery_data_never_become_committed_from_trace_alone(self):
        for index, state in enumerate(('FAILED', 'UNCERTAIN', 'RECOVERY_PENDING'), 2):
            intent = self.publisher.intent(f'producer:{index}', 'owner-one', 1, self.root/'facts.csv')
            intent.claim(intent.key, intent.binding)
            self.finish(intent, state)
            self.assertTrue(self.source.publish(intent))
        self.trace.flush(force=True)
        self.publisher.acknowledge()
        counts = self.source.snapshot()['current_state_counts']['temperature_fact']
        self.assertEqual((counts['FAILED'], counts['UNCERTAIN'], counts['RECOVERY_PENDING'], counts['COMMITTED']), (1, 1, 1, 0))
        self.assertEqual(self.source.snapshot()['pending_evidence_count'], 0)
        self.assertTrue(self.source.snapshot()['current_state_counts_reconciled'])
        self.assertFalse(self.source.snapshot()['outputs_drained'])

    def test_refused_append_does_not_transfer_or_duplicate_metadata_ownership(self):
        self.finish(self.intent)
        with patch.object(self.trace, 'append', return_value=None):
            self.assertFalse(self.source.publish(self.intent))
        self.assertEqual(self.publisher.snapshot()['pending_output_evidence_count'], 0)
        self.assertEqual(self.publisher.snapshot()['reported_output_count'], 0)
        self.assertTrue(self.source.publish(self.intent))
        self.assertTrue(self.source.publish(self.intent))
        self.assertEqual(self.publisher.snapshot()['pending_output_evidence_count'], 1)
        self.assertEqual(self.publisher.snapshot()['reported_output_count'], 1)

    def test_real_trace_capacity_bounds_receipts_and_retries_only_the_untransferred_result(self):
        last = None
        for sequence in range(1, 2002):
            intent = self.publisher.intent(f'producer:{sequence}', 'owner-one', 1, self.root/'facts.csv')
            intent.claim(intent.key, intent.binding)
            self.finish(intent)
            self.assertEqual(self.source.publish(intent), sequence <= 2000)
            last = intent
        self.assertEqual(self.trace.snapshot()['pending_segments'], 2)
        self.assertEqual(self.publisher.snapshot()['pending_output_evidence_count'], 2000)
        self.assertEqual(self.publisher.snapshot()['reported_output_count'], 2000)
        self.assertLessEqual(self.trace.snapshot()['pending_bytes'], 2 * 1024**2)
        self.trace.flush(force=True)
        self.publisher.acknowledge()
        self.assertEqual(self.source.snapshot()['current_state_counts']['temperature_fact']['COMMITTED'], 1000)
        self.assertEqual(self.publisher.snapshot()['pending_output_evidence_count'], 1000)
        self.trace.flush(force=True)
        self.publisher.acknowledge()
        self.assertEqual(self.source.snapshot()['current_state_counts']['temperature_fact']['COMMITTED'], 2000)
        self.assertTrue(self.source.publish(last))
        self.trace.flush(force=True)
        self.publisher.acknowledge()
        self.assertEqual(self.source.snapshot()['current_state_counts']['temperature_fact']['COMMITTED'], 2001)
        self.assertEqual(self.publisher.snapshot()['reported_output_count'], 2001)

    def test_equal_numeric_commit_in_another_run_does_not_acknowledge_this_output(self):
        self.finish(self.intent)
        self.source.publish(self.intent)
        other_trace = PersistenceTraceWriter(self.root/'other-run', 'other-producer', config_generation=0)
        other = TemperatureOutputPublisher(other_trace, threading.Lock(), threading.Event(), 'scope-two')
        self.assertEqual(other_trace.append({'kind': 'unrelated'}), 1)
        other_trace.flush(force=True)
        self.assertEqual(other_trace.snapshot()['committed_segment_seq'], 1)
        other.acknowledge()
        self.publisher.acknowledge()
        self.assertEqual(self.trace.snapshot()['committed_segment_seq'], 0)
        self.assertEqual(self.source.snapshot()['current_state_counts']['temperature_fact']['COMMITTED'], 0)


if __name__ == '__main__':
    unittest.main()
