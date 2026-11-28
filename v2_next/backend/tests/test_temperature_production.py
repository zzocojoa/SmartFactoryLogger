import gc
import copy
from dataclasses import replace
import itertools
import threading
import unittest
import weakref
from concurrent.futures import ThreadPoolExecutor

from backend.FacilityData.temperature_production import ProductionAdmissionLedger


class ProductionAdmissionLedgerTests(unittest.TestCase):
    def test_ticket_copies_cannot_resolve_one_production_twice(self):
        for copier in (copy.copy, copy.deepcopy):
            with self.subTest(copier=copier.__name__):
                ledger = ProductionAdmissionLedger('production')
                ticket = ledger.begin(1, 2)
                alias = copier(ticket)
                ledger.resolve(alias, 'ACCEPTED', None)
                before = ledger.snapshot()
                with self.assertRaises(ValueError):
                    ledger.resolve(ticket, 'DISABLED', 'second_resolution')
                self.assertEqual(ledger.snapshot(), before)
                self.assertEqual((before['produced_count'], before['accounted_count'], before['pending_disposition_count']),
                                 (1, 1, 0))

    def test_dataclass_replacement_cannot_mint_another_ticket(self):
        ledger = ProductionAdmissionLedger('production')
        ticket = ledger.begin(1, 2)
        before = ledger.snapshot()
        with self.assertRaises(TypeError):
            replace(ticket)
        with self.assertRaises(TypeError):
            replace(ticket, sequence=2)
        self.assertEqual(ledger.snapshot(), before)

    def test_independent_boundary_includes_unresolved_and_disabled_inputs(self):
        ledger = ProductionAdmissionLedger('production')
        tickets = [ledger.begin(sequence, 7) for sequence in range(1, 4)]
        state = ledger.snapshot()
        self.assertEqual((state['produced_count'], state['first_producer_seq'], state['last_producer_seq']), (3, 1, 3))
        self.assertEqual(state['pending_disposition_count'], 3)
        ledger.resolve(tickets[0], 'DISABLED', 'capture_disabled')
        ledger.resolve(tickets[1], 'ACCEPTED', None)
        ledger.resolve(tickets[2], 'REJECTED_CLOSED', 'persistence_closed')
        ledger.freeze()
        state = ledger.snapshot()
        self.assertEqual((state['produced_count'], state['excluded_count'], state['accepted_count'], state['rejected_count']),
                         (3, 1, 1, 1))
        self.assertEqual(state['pending_disposition_count'], 0)
        self.assertTrue(state['all_dispositions_resolved'])
        self.assertEqual(state['pending_outcome_count'], 2, 'resolved admission is not committed trace evidence')

    def test_all_callback_orders_preserve_boundary_and_counts(self):
        statuses = ('DISABLED', 'ACCEPTED', 'REJECTED_LIMIT', 'DISABLED')
        for order in itertools.permutations(range(4)):
            with self.subTest(order=order):
                ledger = ProductionAdmissionLedger('production', after_sequence=10)
                tickets = [ledger.begin(sequence, sequence % 2) for sequence in range(11, 15)]
                for index in order:
                    ledger.resolve(tickets[index], statuses[index], 'test')
                    state = ledger.snapshot()
                    self.assertEqual(state['produced_count'], 4)
                    self.assertEqual(state['last_producer_seq'], 14)
                    self.assertEqual(state['produced_count'], state['accepted_count'] + state['excluded_count']
                                     + state['rejected_count'] + state['pending_disposition_count'])
                    self.assertEqual(state['unaccounted_count'], state['pending_disposition_count'])
                ledger.freeze()
                self.assertTrue(ledger.snapshot()['all_dispositions_resolved'])

    def test_freeze_preserves_pending_resolution_and_rejects_new_production(self):
        ledger = ProductionAdmissionLedger('production')
        ticket = ledger.begin(1, 2)
        ledger.freeze()
        before = ledger.snapshot()
        self.assertTrue(before['production_closed'])
        self.assertFalse(before['all_dispositions_resolved'])
        with self.assertRaises(ValueError):
            ledger.begin(2, 3)
        self.assertEqual(ledger.snapshot(), before)
        ledger.resolve(ticket, 'REJECTED_UNAVAILABLE', 'initialization_failed')
        ledger.freeze()
        self.assertTrue(ledger.snapshot()['all_dispositions_resolved'])
        claimed = ledger.claim_range()
        self.assertEqual((claimed.first_sequence, claimed.last_sequence, claimed.config_generation), (1, 1, 2))

    def test_duplicate_and_foreign_resolutions_do_not_mutate_state(self):
        ledger = ProductionAdmissionLedger('same-name')
        other = ProductionAdmissionLedger('same-name')
        ticket = ledger.begin(1, 0)
        foreign = other.begin(1, 0)
        before = ledger.snapshot()
        with self.assertRaises(ValueError):
            ledger.resolve(foreign, 'ACCEPTED', None)
        self.assertEqual(ledger.snapshot(), before)
        ledger.resolve(ticket, 'ACCEPTED', None)
        resolved = ledger.snapshot()
        with self.assertRaises(ValueError):
            ledger.resolve(ticket, 'DISABLED', 'changed')
        self.assertEqual(ledger.snapshot(), resolved)

    def test_competing_callbacks_resolve_the_same_ticket_only_once(self):
        ledger = ProductionAdmissionLedger('production')
        ticket = ledger.begin(1, 1)
        barrier = threading.Barrier(8)

        def finish(_):
            barrier.wait(5)
            try:
                ledger.resolve(ticket, 'ACCEPTED', None)
            except ValueError:
                return False
            return True

        with ThreadPoolExecutor(max_workers=8) as pool:
            results = list(pool.map(finish, range(8)))
        self.assertEqual(results.count(True), 1)
        self.assertEqual(results.count(False), 7)
        ledger.freeze()
        state = ledger.snapshot()
        self.assertEqual((state['produced_count'], state['accepted_count'], state['pending_disposition_count']), (1, 1, 0))

    def test_invalid_outcome_does_not_consume_original_ticket(self):
        ledger = ProductionAdmissionLedger('production')
        ticket = ledger.begin(1, 0)
        before = ledger.snapshot()
        with self.assertRaises(ValueError):
            ledger.resolve(ticket, 'UNKNOWN', None)
        self.assertEqual(ledger.snapshot(), before)
        ledger.resolve(ticket, 'INVALID', 'invalid_snapshot')
        self.assertEqual(ledger.snapshot()['rejected_count'], 1)

    def test_begin_rejects_gaps_repetition_and_invalid_scalar_types(self):
        ledger = ProductionAdmissionLedger('production')
        for sequence, generation in [(2, 1), (True, 1), (0, 1), (1, True), (1, -1), (1.0, 1)]:
            with self.subTest(sequence=sequence, generation=generation):
                before = ledger.snapshot()
                with self.assertRaises(ValueError):
                    ledger.begin(sequence, generation)
                self.assertEqual(ledger.snapshot(), before)
        ledger.begin(1, 1)
        before = ledger.snapshot()
        with self.assertRaises(ValueError):
            ledger.begin(1, 1)
        self.assertEqual(ledger.snapshot(), before)

    def test_unresolved_ticket_loss_cannot_become_resolved_at_freeze(self):
        ledger = ProductionAdmissionLedger('production')
        ledger.begin(1, 1)
        gc.collect()
        ledger.freeze()
        state = ledger.snapshot()
        self.assertEqual(state['pending_disposition_count'], 1)
        self.assertFalse(state['all_dispositions_resolved'])

    def test_ticket_does_not_keep_entire_ledger_alive(self):
        ledger = ProductionAdmissionLedger('production')
        owner = weakref.ref(ledger)
        ticket = ledger.begin(1, 1)
        del ledger
        gc.collect()
        self.assertIsNone(owner())
        self.assertEqual((ticket.sequence, ticket.config_generation), (1, 1))

    def test_contiguous_exclusions_keep_original_generation_and_compress(self):
        ledger = ProductionAdmissionLedger('production')
        for sequence in range(1, 4):
            ledger.resolve(ledger.begin(sequence, 2), 'DISABLED', 'capture_disabled')
        state = ledger.snapshot()
        self.assertEqual((state['outcome_range_count'], state['pending_outcome_count']), (1, 3))
        claimed = ledger.claim_range()
        self.assertEqual((claimed.first_sequence, claimed.last_sequence, claimed.status, claimed.config_generation),
                         (1, 3, 'DISABLED', 2))

    def test_publication_retry_reuses_claim_without_losing_new_input(self):
        ledger = ProductionAdmissionLedger('production')
        ledger.resolve(ledger.begin(1, 0), 'DISABLED', 'capture_disabled')
        claimed = ledger.claim_range()
        ledger.resolve(ledger.begin(2, 0), 'DISABLED', 'capture_disabled')
        self.assertIs(ledger.claim_range(), claimed)
        self.assertEqual(ledger.snapshot()['pending_outcome_count'], 2)
        ledger.acknowledge_range(claimed)
        self.assertEqual(ledger.snapshot()['committed_outcome_count'], 1)
        next_range = ledger.claim_range()
        self.assertEqual((next_range.first_sequence, next_range.last_sequence), (2, 2))
        ledger.acknowledge_range(next_range)
        self.assertEqual(ledger.snapshot()['pending_outcome_count'], 0)

    def test_wrong_and_repeated_publication_acknowledgments_preserve_pending(self):
        first, second = ProductionAdmissionLedger('A'), ProductionAdmissionLedger('B')
        for ledger in (first, second):
            ledger.resolve(ledger.begin(1, 1), 'REJECTED_FULL', 'queue_full')
        original, foreign = first.claim_range(), second.claim_range()
        before = first.snapshot()
        with self.assertRaises(ValueError):
            first.acknowledge_range(foreign)
        self.assertEqual(first.snapshot(), before)
        first.acknowledge_range(original)
        committed = first.snapshot()
        with self.assertRaises(ValueError):
            first.acknowledge_range(original)
        self.assertEqual(first.snapshot(), committed)

    def test_actual_range_limit_retains_totals_and_marks_detail_omission(self):
        ledger = ProductionAdmissionLedger('production')
        for sequence in range(1, 4098):
            ledger.resolve(ledger.begin(sequence, sequence % 2), 'DISABLED', 'capture_disabled')
        ledger.freeze()
        state = ledger.snapshot()
        self.assertEqual((state['produced_count'], state['excluded_count']), (4097, 4097))
        self.assertEqual((state['outcome_range_count'], state['omitted_outcome_count']), (4096, 1))
        self.assertEqual(state['pending_outcome_count'], 4096)
        self.assertTrue(state['details_incomplete'])
        self.assertEqual((state['first_omitted_exclusion_seq'], state['last_omitted_exclusion_seq']), (4097, 4097))

    def test_empty_closed_scope_is_explicit_and_has_no_invented_first_id(self):
        ledger = ProductionAdmissionLedger('production', after_sequence=23)
        ledger.freeze()
        state = ledger.snapshot()
        self.assertEqual((state['produced_count'], state['last_producer_seq'], state['production_after_seq']), (0, 23, 23))
        self.assertIsNone(state['first_producer_seq'])
        self.assertTrue(state['all_dispositions_resolved'])


if __name__ == '__main__':
    unittest.main()
