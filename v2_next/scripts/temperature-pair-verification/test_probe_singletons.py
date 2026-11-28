"""Probe reader rejection boundaries; these fixtures are not model results."""
import argparse
import hashlib
import json
from pathlib import Path
import sys
import unittest

import probe_singletons as p

OLD_RUN = p.DESKTOP/'TNATIVE_SMOKE_b401cf85504a'


class ProbeLogTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.positive = (OLD_RUN/'direct1/stdout-stderr.log').read_text(encoding='utf-8')
        cls.negative = (OLD_RUN/'liveness-negative/stdout-stderr.log').read_text(encoding='utf-8')

    def inspect(self, raw=None, exit_code=0, negative=False):
        return p.inspect_log(self.positive if raw is None else raw, exit_code,
                             'DrainTerminates', negative=negative)

    def test_existing_raw_positive_only_establishes_reader_fixture_behavior(self):
        value = self.inspect()
        self.assertEqual(value['branches'], 2)
        self.assertEqual(value['final_counts'], [17637, 5916, 0])

    def test_existing_raw_negative_is_recognized_as_temporal_only(self):
        self.assertEqual(self.inspect(self.negative, 13, True)['actual_java_exit'], 13)

    def test_actual_singleton_uses_singular_final_check_grammar(self):
        raw = (p.DESKTOP/'TPAIR_PROBE_44cbffe6f998/DrainTerminates-positive/stdout-stderr.log').read_text(encoding='utf-8')
        self.assertEqual(self.inspect(raw)['branches'], 1)
        self.assertEqual(self.inspect(raw)['final_counts'], [17637, 5916, 0])

    def test_singular_final_check_cannot_cover_plural_initial_branches(self):
        raw = self.positive.replace('Checking 2 branches of temporal', 'Checking temporal')
        with self.assertRaises(ValueError): self.inspect(raw)

    def test_temporal_graph_total_cannot_omit_complete_bfs_states(self):
        for total in ('0', '5916', '11831'):
            raw = self.positive.replace('11832 total distinct states', total+' total distinct states')
            with self.subTest(total=total), self.assertRaises(ValueError): self.inspect(raw)

    def test_partial_progress_cannot_replace_final_counts(self):
        raw = self.positive.replace('17637 states generated, 5916 distinct states found, 0 states left on queue.', '')
        with self.assertRaises(ValueError): self.inspect(raw)

    def test_success_without_final_temporal_check_is_rejected(self):
        with self.assertRaises(ValueError):
            self.inspect(self.positive.replace('Finished checking temporal properties', 'Interrupted temporal properties'))

    def test_success_without_complete_space_branch_check_is_rejected(self):
        with self.assertRaises(ValueError):
            self.inspect(self.positive.replace('for the complete state space', 'for an intermediate state space'))

    def test_changed_branch_count_between_start_and_finish_is_rejected(self):
        with self.assertRaises(ValueError):
            self.inspect(self.positive.replace('Checking 2 branches', 'Checking 1 branches'))

    def test_ambiguous_initial_branch_observation_is_rejected(self):
        with self.assertRaises(ValueError):
            self.inspect(self.positive+'\nImplied-temporal checking--satisfiability problem has 1 branches.\n')

    def test_recovery_output_cannot_be_a_fresh_positive(self):
        with self.assertRaises(ValueError): self.inspect('Starting recovery from checkpoint\n'+self.positive)

    def test_large_partial_search_is_rejected(self):
        with self.assertRaises(ValueError):
            self.inspect(self.positive.replace('5916 distinct states found, 0 states', '5916 distinct states found, 1 states'))

    def test_changed_transition_count_is_rejected(self):
        with self.assertRaises(ValueError):
            self.inspect(self.positive.replace('5916 distinct states found', '5917 distinct states found'))

    def test_success_marker_cannot_hide_error_or_bad_actual_exit(self):
        for raw, code in ((self.positive+'\nError: additional failure\n', 0), (self.positive, 1)):
            with self.subTest(code=code), self.assertRaises(ValueError): self.inspect(raw, code)

    def test_missing_success_marker_is_rejected(self):
        with self.assertRaises(ValueError):
            self.inspect(self.positive.replace('Model checking completed. No error has been found.', ''))

    def test_invariant_or_deadlock_failure_is_not_named_temporal_detection(self):
        for error in ('Error: Invariant TypeOK is violated.', 'Error: Deadlock reached.'):
            raw = self.negative.replace('Error: Temporal properties were violated.', error)
            with self.subTest(error=error), self.assertRaises(ValueError): self.inspect(raw, 13, True)

    def test_temporal_text_with_wrong_actual_exit_is_rejected(self):
        with self.assertRaises(ValueError): self.inspect(self.negative, 12, True)

    def test_temporal_text_without_counterexample_is_rejected(self):
        with self.assertRaises(ValueError): self.inspect(self.negative.split('State 1:')[0], 13, True)

    def test_unknown_property_is_rejected(self):
        with self.assertRaises(ValueError): p.inspect_log(self.positive, 0, 'Other', negative=False)

    def test_singleton_cfg_preserves_non_property_bytes(self):
        original = (p.NATIVE/'model/direct1.cfg').read_bytes()
        for name in p.PROPERTIES:
            projected = p.singleton_cfg(original, name)
            self.assertEqual(projected.replace(b'PROPERTIES '+name.encode(),
                                              b'PROPERTIES DrainTerminates CallerReturns'), original)

    def test_both_named_mutations_match_actual_frozen_model_bytes(self):
        model = (p.NATIVE/'model/TemperatureOutputHandover.tla').read_bytes()
        for selected in p.PROPERTIES:
            with self.subTest(property=selected):
                mutated = p.mutate_model(model, selected)
                self.assertEqual(len(mutated)-len(model), len(b' /\\ FALSE'))
                self.assertNotEqual(mutated, model)

    def test_unknown_or_missing_mutation_site_is_refused(self):
        for model, selected in ((b'', 'CallerReturns'), (b'', 'Other')):
            with self.subTest(property=selected), self.assertRaises(ValueError):
                p.mutate_model(model, selected)


if __name__ == '__main__':
    parser = argparse.ArgumentParser()
    parser.add_argument('--output', required=True, type=Path)
    args = parser.parse_args()
    result = unittest.TextTestRunner(stream=sys.stdout, verbosity=2).run(
        unittest.defaultTestLoader.loadTestsFromModule(sys.modules[__name__]))
    record = dict(scope='PROBE_LOG_REJECTION_TESTS_ONLY', tests=result.testsRun,
                  failures=len(result.failures), errors=len(result.errors), skipped=len(result.skipped),
                  model_result='NOT_EVALUATED', original_full_cases_completed=0,
                  source_sha256={str(x):hashlib.sha256(x.read_bytes()).hexdigest()
                                 for x in (Path(__file__), Path(p.__file__))})
    with args.output.open('x', encoding='utf-8') as stream:
        json.dump(record, stream, indent=2)
        stream.write('\n')
    print(json.dumps(record, ensure_ascii=True))
    raise SystemExit(0 if result.wasSuccessful() else 1)
