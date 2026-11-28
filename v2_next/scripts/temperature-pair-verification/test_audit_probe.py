"""Plant invalid JSON views in memory; never change original probe evidence."""
import argparse
import copy
import hashlib
import json
from pathlib import Path
import sys
import unittest
from unittest.mock import patch

import audit_probe as a

WORK = None
MANIFEST_SHA = None


class ReadbackRejectionTests(unittest.TestCase):
    def reject(self, name, change):
        original = a.read
        target = WORK/name

        def planted(path):
            value = original(path)
            if path == target:
                value = copy.deepcopy(value)
                change(value)
            return value

        with patch.object(a, 'read', side_effect=planted), self.assertRaises(ValueError):
            a.audit(WORK, MANIFEST_SHA)

    def test_actual_complete_probe_has_explicitly_limited_scope(self):
        value = a.audit(WORK, MANIFEST_SHA)
        self.assertEqual(value['original_full_cases_completed'], 0)
        self.assertEqual(value['model_result'], 'NOT_EVALUATED')
        self.assertEqual([x['actual_java_exit'] for x in value['stages']], [0, 0, 13, 13])
        expected = []
        for stage in value['stages']:
            folder = WORK/stage['name']
            expected.extend((folder/'resource-samples').glob('*.json'))
            expected.extend(folder.glob('owned-memory-*.json'))
            expected.extend(folder.glob('terminal-coverage-*.json'))
        self.assertTrue(set(map(str, expected)) <= set(value['evidence_sha256']))

    def test_incomplete_summary_is_rejected(self):
        self.reject('probe-result.json', lambda x:x.update(status='NOT_VERIFIED'))

    def test_small_probe_cannot_claim_full_case_completion(self):
        self.reject('probe-result.json', lambda x:x.update(original_full_cases_completed=1))

    def test_missing_second_property_is_rejected(self):
        self.reject('probe-result.json', lambda x:x['cases'].pop(1))

    def test_duplicate_property_evidence_is_rejected(self):
        self.reject('probe-result.json', lambda x:x['cases'].__setitem__(1, copy.deepcopy(x['cases'][0])))

    def test_unexpected_case_order_is_rejected(self):
        self.reject('probe-result.json', lambda x:x['cases'].reverse())

    def test_remaining_owned_descendant_is_rejected(self):
        self.reject('outer-owned-job-result.json', lambda x:x['job_after_cleanup'].__setitem__(1, 1))

    def test_forced_termination_is_not_success(self):
        self.reject('outer-owned-job-result.json', lambda x:x.update(termination_requested=True))

    def test_unsignaled_root_handle_is_rejected(self):
        self.reject('outer-owned-job-result.json', lambda x:x['job_observation_before_cleanup']['root'].update(signaled=False))

    def test_changed_raw_log_hash_is_rejected(self):
        self.reject('DrainTerminates-positive/execution-result.json', lambda x:x.update(log_sha256='0'*64))

    def test_deadlock_suppression_is_not_permitted_in_positive_case(self):
        self.reject('CallerReturns-positive/command.json', lambda x:x['argv'].insert(1, '-deadlock'))

    def test_recovery_argument_is_rejected(self):
        self.reject('DrainTerminates-positive/command.json', lambda x:x['argv'].extend(['-recover', 'some-checkpoint']))

    def test_nonzero_positive_exit_is_rejected(self):
        self.reject('DrainTerminates-positive/execution-result.json', lambda x:x.update(actual_java_exit=1))

    def test_invariant_exit_is_not_a_named_temporal_failure(self):
        self.reject('CallerReturns-negative/execution-result.json', lambda x:x.update(actual_java_exit=12))

    def test_missing_terminal_provider_coverage_is_rejected(self):
        self.reject('DrainTerminates-positive/terminal-resource.json', lambda x:x.update(terminal_counter_utc_coverage_confirmed=False))

    def test_wrong_actual_exit_identity_is_rejected(self):
        self.reject('CallerReturns-positive/terminal-resource.json',
                    lambda x:x['owned_java_process_times_utc'].update(created=1))

    def test_mismatched_terminal_os_peak_is_rejected(self):
        self.reject('CallerReturns-positive/terminal-owned-memory.json', lambda x:x.update(peak_resident_bytes=1))

    def test_partial_resource_sample_is_rejected(self):
        self.reject('DrainTerminates-positive/resource-samples/0.json', lambda x:x.update(sample_complete=False))

    def test_missing_live_memory_file_is_rejected(self):
        original = Path.glob
        target = WORK/'DrainTerminates-positive'

        def missing(path, pattern):
            items = list(original(path, pattern))
            return iter(items[1:] if path == target and pattern == 'owned-memory-*.json' else items)

        with patch.object(Path, 'glob', missing), self.assertRaises(ValueError):
            a.audit(WORK, MANIFEST_SHA)

    def test_live_memory_link_cannot_borrow_other_resource_sample(self):
        self.reject('DrainTerminates-positive/owned-memory-1.json',
                    lambda x:x.update(resource_sample_path=str(WORK/'CallerReturns-positive/resource-samples/0.json')))

    def test_java_outside_outer_root_lifetime_is_rejected(self):
        created = a.read(WORK/'DrainTerminates-positive/owned-process.json')['created_filetime']
        self.reject('outer-owned-job-result.json',
                    lambda x:x['job_observation_before_cleanup']['root'].update(created_filetime=created+1))

    def test_tlc_banner_pid_must_match_owned_java(self):
        original = Path.read_text
        target = WORK/'DrainTerminates-positive/stdout-stderr.log'
        pid = a.read(WORK/'DrainTerminates-positive/owned-process.json')['pid']

        def wrong_pid(path, *args, **kwargs):
            value = original(path, *args, **kwargs)
            return value.replace('[pid: '+str(pid)+']', '[pid: 1]') if path == target else value

        with patch.object(Path, 'read_text', wrong_pid), self.assertRaises(ValueError):
            a.audit(WORK, MANIFEST_SHA)

    def test_root_final_storage_limit_is_rechecked(self):
        # Patch only the reader's loaded frozen predicate instance, so the
        # original input files and already-completed collector are unchanged.
        post = a.load_post()
        controller = post.load_controller()
        with patch.object(a, 'load_post', return_value=post), \
             patch.object(post, 'load_controller', return_value=controller), \
             patch.object(controller, 'storage_guard', side_effect=ValueError('planted final disk floor breach')), \
             self.assertRaisesRegex(ValueError, 'planted final disk floor breach'):
            a.audit(WORK, MANIFEST_SHA)


if __name__ == '__main__':
    parser = argparse.ArgumentParser()
    parser.add_argument('--output', required=True, type=Path)
    parser.add_argument('--work', required=True, type=Path)
    parser.add_argument('--manifest-sha256', required=True)
    args = parser.parse_args()
    WORK, MANIFEST_SHA = args.work, args.manifest_sha256
    result = unittest.TextTestRunner(stream=sys.stdout, verbosity=2).run(
        unittest.defaultTestLoader.loadTestsFromModule(sys.modules[__name__]))
    record = dict(scope='SMALL_PROBE_READBACK_REJECTION_TESTS_ONLY', tests=result.testsRun,
                  failures=len(result.failures), errors=len(result.errors), skipped=len(result.skipped),
                  original_full_cases_completed=0, model_result='NOT_EVALUATED',
                  original_evidence_modified=False,
                  source_sha256={str(x):hashlib.sha256(x.read_bytes()).hexdigest()
                                 for x in (Path(__file__), Path(a.__file__), Path(a.p.__file__))})
    with args.output.open('x', encoding='utf-8') as stream:
        json.dump(record, stream, indent=2)
        stream.write('\n')
    print(json.dumps(record, ensure_ascii=True))
    raise SystemExit(0 if result.wasSuccessful() else 1)
