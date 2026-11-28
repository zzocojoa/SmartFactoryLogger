"""Reject reduced capacity, stale heap evidence, and false whole-model claims."""
from copy import deepcopy
import importlib.util
import json
from pathlib import Path
import unittest
from unittest.mock import patch

_spec = importlib.util.spec_from_file_location('heap4_profile_under_test', Path(__file__).parent/'code/profile.py')
p = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(p)


class HeapProfileTests(unittest.TestCase):
    def components(self):
        return [deepcopy(p.c.read(path)) for path in p.COMPONENT_REFS]

    def flags(self):
        return '\n'.join(' uintx '+key+' = '+str(value).lower() for key, value in p.FLAGS.items())

    def reject_component(self, index, mutate, message):
        rows = self.components()
        mutate(rows[index])
        with self.assertRaisesRegex(ValueError, message):
            p.validate_components(*rows)

    def test_actual_receipts_have_the_qualified_limited_scope(self):
        self.assertEqual(p.component_evidence()['full_conditions_completed'], 0)

    def test_exact_flags_are_accepted(self):
        self.assertEqual(p.validate_flags(self.flags()), p.FLAGS)

    def test_old_heap_cannot_be_substituted(self):
        with self.assertRaises(ValueError):
            p.validate_flags(self.flags().replace('4294967296', '13958643712'))

    def test_duplicate_or_missing_effective_flag_is_rejected(self):
        for raw in (self.flags()+'\n uintx NewSize = 536870912', self.flags().replace(' uintx NewSize', ' uintx OTHER')):
            with self.subTest(raw=raw), self.assertRaises(ValueError):
                p.validate_flags(raw)

    def test_boolean_cannot_be_an_integer_flag(self):
        with self.assertRaises(ValueError):
            p.validate_flags(self.flags().replace('GCTimeRatio = 19', 'GCTimeRatio = true'))

    def test_exact_capped_sizing_is_accepted(self):
        self.assertEqual(p.validate_sizing(json.dumps(p.SIZING)), p.SIZING)

    def test_sizing_fields_are_exact_and_typed(self):
        for key, value in [('ratio', 0.05), ('fp_bits', True), ('nested_count', 2.0),
                           ('derived_aggregate_max_table_count', 16777216), ('max_memory_bytes', 13779861504)]:
            with self.subTest(key=key), self.assertRaises(ValueError):
                p.validate_sizing(json.dumps(dict(p.SIZING, **{key: value})))

    def test_missing_sizing_field_is_rejected(self):
        value = dict(p.SIZING)
        del value['table_limit_source']
        with self.assertRaises(ValueError):
            p.validate_sizing(json.dumps(value))

    def test_failed_native_stage_is_rejected(self):
        self.reject_component(0, lambda value: value['stages'][2].update(actual_exit=1), 'Four actual')

    def test_boolean_exit_cannot_mean_success(self):
        self.reject_component(0, lambda value: value['stages'][2].update(actual_exit=False), 'Four actual')

    def test_missing_actual_config_stage_is_rejected(self):
        self.reject_component(0, lambda value: value['stages'].pop(), 'Four actual')

    def test_config_heap_cannot_revert_to_reference(self):
        self.reject_component(0, lambda value: value['stages'][2]['observed']['flags'].update(MaxHeapSize=13*p.c.GIB),
                              'Native capped flags')

    def test_independent_runtime_must_match_sizing(self):
        self.reject_component(0, lambda value: value['stages'][3]['observed'].update(independent_runtime_max=1),
                              'Independent native Runtime')

    def test_computation_does_not_replace_actual_construction(self):
        self.reject_component(1, lambda value: value['stages'][1]['observed']['constructed'].update(fp_set_actually_constructed=False),
                              'Actual FP capacity')

    def test_both_nested_capacities_are_preserved(self):
        for key in ('nested_max_table_counts', 'nested_table_capacities'):
            self.reject_component(1, lambda value: value['stages'][1]['observed']['constructed'].update(**{key: [1, 1]}),
                                  'Actual FP capacity')

    def test_integer_aggregate_must_not_be_float(self):
        self.reject_component(1, lambda value: value['stages'][1]['observed']['constructed'].update(aggregate_max_table_count=33554432.0),
                              'Actual FP capacity')

    def test_duplicate_membership_and_sizes_must_match(self):
        self.reject_component(1, lambda value: value['stages'][1]['observed']['membership'].update(duplicate_hits=511),
                              'Actual FP capacity')

    def test_unclosed_fp_set_is_rejected(self):
        self.reject_component(1, lambda value: value['stages'][1]['observed']['cleanup'].update(closed=False),
                              'Native FP cleanup')

    def test_unexport_and_loopback_cleanup_are_required(self):
        for key in ('unexported', 'all_factory_server_binds_loopback'):
            self.reject_component(1, lambda value: value['stages'][1]['observed']['cleanup'].update(**{key: False}),
                                  'Native FP cleanup')

    def test_whole_model_adoption_is_never_component_evidence(self):
        self.reject_component(1, lambda value: value.update(full_adoption=True), 'Native component receipt')

    def test_completed_full_count_cannot_be_invented(self):
        self.reject_component(0, lambda value: value.update(full_conditions_completed=1), 'Native component receipt')

    def test_owned_survivor_invalidates_receipt(self):
        self.reject_component(1, lambda value: value.update(final_owned_active=1), 'Native component receipt')

    def test_payload_class_and_input_are_preserved(self):
        self.reject_component(2, lambda value: value.update(unchanged_native_class_bytes=False), 'Same-payload')

    def test_old_small_gates_are_not_claimed_as_new_4g_runs(self):
        self.reject_component(3, lambda value: value['unchanged_small_model_scopes'][0].update(heap='4096m'), 'Original-gate reuse')

    def test_new_component_receipt_is_required(self):
        self.reject_component(3, lambda value: value.update(fp_source_readback_sha256='0'*64), 'Original-gate reuse')

    def test_changed_receipt_hash_is_rejected(self):
        with patch.object(p, 'sha', return_value='0'*64), self.assertRaisesRegex(ValueError, 'Pinned capped component'):
            p.component_evidence()

    def test_flags_and_sizing_share_the_same_heap(self):
        plan = dict(closed_trees=dict(sizing_classes=dict(root='SIZING'), overlay=dict(root='OVERLAY')))
        for name in ('flags', 'sizing'):
            argv = p.arguments(plan, dict(java='JAVA'), name)
            self.assertEqual(argv[1:1+len(p.JVM)], p.JVM)
        self.assertEqual(p.arguments(plan, dict(java='JAVA'), 'sizing')[-1], '0.17')

    def test_unknown_phase_has_no_fallback(self):
        with self.assertRaises(ValueError):
            p.arguments({}, dict(java='JAVA'), 'model')


if __name__ == '__main__':
    unittest.main()
