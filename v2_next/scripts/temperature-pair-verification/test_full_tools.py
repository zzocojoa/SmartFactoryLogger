"""Bounded tool contracts only. Enlarged log fixtures are explicitly synthetic.

No result here completes an original full condition, starts Java or invokes old
Linux gates. Actual complete native searches remain mandatory independently.
"""
import argparse
import copy
from contextlib import nullcontext
import json
from pathlib import Path
import re
import sys
import tempfile
from types import SimpleNamespace
import unittest
from unittest.mock import patch

import audit_paired_full as audit
import full_contract as c
import native_envelope
import postcheck_paired_sources as adapter
import run_paired_full as runner
import test_pair_integration as integration
import test_runtime_probe as runtime_tests

FullAuditFlowTests = integration.FullAuditFlowTests
AdapterFlowTests = integration.AdapterFlowTests
ControllerLineageTests = runtime_tests.ControllerLineageTests
RuntimeLogTests = runtime_tests.RuntimeLogTests
RuntimeReaderFlowTests = runtime_tests.RuntimeReaderFlowTests
RuntimePolicyTests = runtime_tests.RuntimePolicyTests
RuntimeOuterTests = runtime_tests.RuntimeOuterTests
RuntimeProcessObservationTests = runtime_tests.RuntimeProcessObservationTests
FixtureManifestPolicyTests = runtime_tests.FixtureManifestPolicyTests

PROBE = c.DESKTOP/'TPAIR_PROBE_c6e5ec63737e'


class FullLogTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.small = (PROBE/'DrainTerminates-positive/stdout-stderr.log').read_text(encoding='utf-8')
        cls.synthetic = cls.small.replace('17,637', '99,999,999').replace('17637', '99999999').replace('5,916', '66,449,979').replace('5916', '66449979')

    def test_synthetic_full_count_fixture_only_tests_parser_shape(self):
        self.assertEqual(c.full_log(self.synthetic), [99999999, 66449979, 0])

    def test_actual_small_success_cannot_replace_full_domain(self):
        with self.assertRaises(ValueError): c.full_log(self.small)

    def test_large_progress_without_terminal_count_is_not_completion(self):
        with self.assertRaises(ValueError):
            c.full_log(self.synthetic.replace('99999999 states generated, 66449979 distinct states found, 0 states left on queue.', ''))

    def test_final_temporal_total_must_equal_complete_bfs(self):
        with self.assertRaises(ValueError): c.full_log(self.synthetic.replace('66449979 total distinct states', '0 total distinct states'))

    def test_all_original_property_checks_are_not_borrowed_as_singleton(self):
        with self.assertRaises(ValueError): c.full_log(self.synthetic.replace('has 1 branches', 'has 2 branches'))

    def test_additional_plural_branch_observation_is_not_ignored(self):
        with self.assertRaises(ValueError):
            c.full_log(self.synthetic+'\nImplied-temporal checking--satisfiability problem has 2 branches.\n')

    def test_partial_larger_count_is_not_completion(self):
        with self.assertRaises(ValueError): c.full_log(self.synthetic.replace('0 states left on queue.', '1 states left on queue.'))

    def test_missing_final_temporal_or_success_is_rejected(self):
        for text in ('Finished checking temporal properties', 'Model checking completed. No error has been found.'):
            with self.subTest(marker=text), self.assertRaises(ValueError): c.full_log(self.synthetic.replace(text, ''))

    def test_recovery_and_reported_errors_are_rejected(self):
        for text in ('Starting recovery from checkpoint', 'Error: bad result'):
            with self.subTest(marker=text), self.assertRaises(ValueError): c.full_log(text+'\n'+self.synthetic)

    def test_duplicate_terminal_counts_are_rejected(self):
        with self.assertRaises(ValueError):
            c.full_log(self.synthetic+'\n99999999 states generated, 66449979 distinct states found, 0 states left on queue.\n')


class PolicyTests(unittest.TestCase):
    def test_exact_fixed_policy(self): self.assertTrue(c.policy_valid(copy.deepcopy(c.POLICY)))

    def test_native_powershell_stable_floor_matches_the_python_contract(self):
        raw=(Path(__file__).parent/'invoke-paired-full.ps1').read_text(encoding='utf-8-sig')
        self.assertEqual([int(x) for x in re.findall(r'required_bytes=(\d+)',raw)],
                         [c.POLICY['stable_startup_bytes']])

    def test_no_missing_limit(self):
        for key in c.POLICY:
            value=copy.deepcopy(c.POLICY);value.pop(key)
            with self.subTest(key=key): self.assertFalse(c.policy_valid(value))

    def test_no_unreviewed_limit_override(self):
        value=copy.deepcopy(c.POLICY);value['skip_liveness']=True
        self.assertFalse(c.policy_valid(value))

    def test_typed_integer_limits_reject_truthy_values(self):
        for key in ('stage_seconds', 'parent_seconds', 'expected_branches'):
            for value in (True, 1.0, '1'):
                changed=copy.deepcopy(c.POLICY);changed[key]=value
                with self.subTest(key=key,value=value): self.assertFalse(c.policy_valid(changed))

    def test_same_full_arguments_keep_deadlock_and_freshness(self):
        contract=c.PAIR/'full-r1/contract.json';work=c.DESKTOP/'TPAIR_FULL_000000000000'
        for name in c.PROPERTIES:
            argv=c.java_arguments({},work,contract,name)
            self.assertNotIn('-deadlock',argv);self.assertNotIn('-recover',argv)
            self.assertEqual(argv[argv.index('-workers')+1],'8')
            self.assertEqual(argv[argv.index('-lncheck')+1],'final')
            self.assertEqual(argv[-1],str(contract.parent/'TemperatureOutputHandover.tla'))
            self.assertEqual(argv[argv.index('-config')+1],str(contract.parent/(name+'.cfg')))
            self.assertEqual(Path(argv[-1]).parent,Path(argv[argv.index('-config')+1]).parent)

    def test_unknown_property_cannot_select_cfg(self):
        with self.assertRaises(ValueError): c.java_arguments({},c.DESKTOP,c.PAIR/'contract.json','Other')

    def test_full_java_stops_before_caught_vm_oom_can_lose_mappings(self):
        work=c.DESKTOP/'TPAIR_FULL_000000000000'
        contract=c.PAIR/'full-r99/contract.json'
        for name in c.PROPERTIES:
            with self.subTest(property=name):
                argv=c.java_arguments({},work,contract,name)
                self.assertEqual(argv.count('-XX:+ExitOnOutOfMemoryError'),1)
                self.assertNotIn('-XX:-ExitOnOutOfMemoryError',argv)

    def test_test_implementation_belongs_to_required_source_closure(self):
        self.assertIn(Path(__file__),c.source_paths())

    def test_changed_test_implementation_cannot_borrow_qualification(self):
        value=dict(scope='PAIRED_FULL_TOOL_CONTRACT_ONLY',tests=99,failures=0,errors=0,skipped=0,
                   test_source_sha256='0'*64,source_sha256={str(p):c.sha(p) for p in c.source_paths()})
        with patch.object(c,'read',return_value=value),self.assertRaisesRegex(ValueError,'Exact test implementation changed'):
            c.check_tool_tests(c.PAIR/'full-tool-tests-r99.json')

    def test_changed_runtime_fixture_cannot_borrow_qualification(self):
        value=dict(scope='PAIRED_FULL_TOOL_CONTRACT_ONLY',tests=99,failures=0,errors=0,skipped=0,
                   test_source_sha256=c.sha(Path(__file__)),source_sha256={str(p):c.sha(p) for p in c.source_paths()},
                   runtime_fixture_sha256={str(p):c.sha(p) for p in runtime_tests.fixture_paths()})
        first=next(iter(value['runtime_fixture_sha256']))
        value['runtime_fixture_sha256'][first]='0'*64
        with patch.object(c,'read',return_value=value),self.assertRaisesRegex(ValueError,'Runtime fixture changed'):
            c.check_tool_tests(c.PAIR/'full-tool-tests-r99.json')

    def test_original_cfg_projection_only_changes_property_clause(self):
        model=(c.NATIVE/'model/TemperatureOutputHandover.tla').read_bytes()
        original=(c.NATIVE/'model/direct5.cfg').read_bytes()
        for name in c.PROPERTIES:
            value=c.projection.project_configuration(model,original,name)
            self.assertEqual(value.replace(b'PROPERTIES '+name.encode(),b'PROPERTIES DrainTerminates CallerReturns'),original)


class OuterTests(unittest.TestCase):
    def setUp(self): self.outer=c.read(PROBE/'outer-owned-job-result.json')

    def reject(self, edit):
        edit(self.outer)
        with self.assertRaises(ValueError): audit.owned_outer(self.outer)

    def test_original_owned_success_fits_new_budget_without_changing_snapshot(self):
        self.assertEqual(audit.owned_outer(self.outer)['pid'],self.outer['pid'])

    def test_root_must_be_signaled(self):
        self.reject(lambda x:x['job_observation_before_cleanup']['root'].update(signaled=False))

    def test_no_remaining_descendant(self): self.reject(lambda x:x['job_after_cleanup'].__setitem__(1,1))

    def test_force_stop_is_not_success(self): self.reject(lambda x:x.update(termination_requested=True))

    def test_fixed_total_budget_is_not_extended(self): self.reject(lambda x:x.update(elapsed_seconds=87600.01))

    def test_first_zero_observation_is_required(self):
        self.reject(lambda x:x['job_drain']['observations'][-1]['accounting'].__setitem__(1,1))

    def test_second_zero_is_not_a_first_zero_record(self):
        self.reject(lambda x:x['job_drain']['observations'].append(copy.deepcopy(x['job_drain']['observations'][-1])))

    def test_late_idle_is_not_original_bounded_cleanup(self):
        self.reject(lambda x:x['job_drain']['observations'][-1].update(elapsed_ms=2000.01))


class AdapterTests(unittest.TestCase):
    def setUp(self):
        self.value=dict(schema='sfl-temperature-paired-full-root-v1',status='PAIRED_NATIVE_FULL_COMPLETE_REQUIRES_LINUX_AND_SOURCE_BINDING',
                        scope='ONE_ORIGINAL_FULL_DIRECT5_CONDITION_TWO_OBLIGATIONS',original_conditions_completed=1,
                        properties=list(c.PROPERTIES),unchanged_old_tools=563,unchanged_current_sources=32,
                        final_owned_active=0,whole_task_or_product_pass=False,contract_sha256='a'*64,
                        stages=[dict(name=n,actual_java_exit=0) for n in ('sizing',*c.PROPERTIES)],
                        members=[dict(property=n,native_verified=True,binding_sha256='a'*64,distinct_states=c.projection.MINIMUM_DISTINCT) for n in c.PROPERTIES])

    def reject(self, change):
        change(self.value)
        with self.assertRaises(ValueError): adapter.terminal_receipt(self.value)

    def test_synthetic_precondition_only_does_not_run_linux_gates(self): adapter.terminal_receipt(self.value)

    def test_old_single_run_schema_cannot_be_relabeled(self): self.reject(lambda x:x.update(schema='sfl-native-full-root-readback-v1'))

    def test_small_probe_cannot_enter_old_gates(self): self.reject(lambda x:x.update(scope='SMALL_NATIVE_TOOL_PATH_ONLY'))

    def test_missing_second_full_obligation_is_rejected(self): self.reject(lambda x:x['members'].pop())

    def test_duplicate_obligation_is_rejected(self): self.reject(lambda x:x['members'][1].update(property='DrainTerminates'))

    def test_mixed_contract_binding_is_rejected(self): self.reject(lambda x:x['members'][1].update(binding_sha256='b'*64))

    def test_unequal_complete_graphs_are_rejected(self): self.reject(lambda x:x['members'][1].update(distinct_states=66449980))

    def test_native_stage_failure_is_rejected(self): self.reject(lambda x:x['stages'][2].update(actual_java_exit=1))

    def test_doubled_original_condition_count_is_rejected(self): self.reject(lambda x:x.update(original_conditions_completed=2))

    def test_boolean_is_not_a_condition_count(self): self.reject(lambda x:x.update(original_conditions_completed=True))

    def test_unverified_member_is_rejected(self): self.reject(lambda x:x['members'][1].update(native_verified=False))


class RunnerOrchestrationTests(unittest.TestCase):
    """An explicit fake native API tests control flow, not native completion."""
    @classmethod
    def setUpClass(cls):
        FullLogTests.setUpClass()

    def execute(self, failure=None):
        calls, checked, clock = [], [], [0.0]
        raw=FullLogTests.synthetic
        old=dict(mode='full-direct5',java='pinned-java',heap='11g',resident_cap_bytes=12*c.GIB,private_commit_cap_bytes=12*c.GIB)
        sample=dict(host_available_bytes=24*c.GIB,system_commit_available_bytes=24*c.GIB)

        def save(path, value):
            with path.open('x',encoding='utf-8') as stream:json.dump(value,stream)

        def sleep(seconds): clock[0]+=seconds

        def guard(base, previous, current, *, host_floor=3*c.GIB):
            if failure=='startup':raise ValueError('planted startup margin failure')
            self.assertIn(host_floor,(c.POLICY['body_startup_bytes'],c.POLICY['java_prelaunch_bytes'],3*c.GIB))

        def java(pins, argv, work, name, budget, cap, resources, base, previous):
            calls.append(dict(name=name,pins=pins,argv=argv,budget=budget,cap=cap))
            native.resource_guard(base,previous,sample,host_floor=31*c.GIB//2)
            native.resource_guard(base,previous,sample)
            clock[0]+=45000 if failure=='remaining-budget' and name=='sizing' else 1
            if failure==name:raise ValueError('planted stage failure '+name)
            folder=work/name;folder.mkdir()
            text=(json.dumps(dict(derived_aggregate_max_table_count=0 if failure=='sizing-value' else 33554432))
                  if name=='sizing' else raw)
            if failure=='unequal-graphs' and name=='CallerReturns':text=text.replace('66449979','66449980')
            (folder/'stdout-stderr.log').write_text(text,encoding='utf-8')
            return dict(actual_java_exit=1 if failure=='java-exit' and name=='DrainTerminates' else 0,
                        reason=None,work=str(folder),elapsed_seconds=1),sample

        def contract(path, digest):
            checked.append(1)
            if failure=='changed-source' and len(checked)==3:raise ValueError('planted changed source')
            return {},old

        native=SimpleNamespace(assert_current_job=lambda:None,check_pins=lambda pins:self.assertIs(pins,old),
                               WindowsResources=lambda:nullcontext(object()),saved_baseline=lambda *args:sample,
                               saved_sample=lambda *args:sample,resource_guard=guard,run_java=java,save=save)
        # This temporary folder and its contents are made solely by this test.
        # Verify its resolved boundary before TemporaryDirectory cleans it up.
        with tempfile.TemporaryDirectory(prefix='TPAIR_TOOLTEST_',dir=c.DESKTOP) as directory:
            root=Path(directory).resolve();self.assertEqual(root.parent,c.DESKTOP)
            work=root/'TPAIR_FULL_000000000000';work.mkdir()
            with patch.object(c,'DESKTOP',root),patch.object(c,'check_contract',side_effect=contract), \
                 patch.object(c,'check_lifecycle',return_value=[]),patch.object(c,'load_native',return_value=native), \
                 patch.object(runner.time,'monotonic',side_effect=lambda:clock[0]),patch.object(runner.time,'sleep',side_effect=sleep), \
                 patch.object(runner,'print',create=True):
                code=runner.run(root/'contract.json','a'*64,work)
            value=c.read(work/'paired-result.json')
            self.assertEqual(root.parent,c.DESKTOP)
        return code,value,calls

    def test_both_full_obligations_keep_exact_mode_and_stage_limits(self):
        code,value,calls=self.execute()
        self.assertEqual(code,0);self.assertEqual([x['name'] for x in calls],['sizing',*c.PROPERTIES])
        self.assertEqual([x['budget'] for x in calls],[30,43200,43200])
        self.assertTrue(all(x['pins']['mode']=='full-direct5'
                            and x['cap']==c.POLICY['resident_cap_bytes']
                            and x['pins']['private_commit_cap_bytes']==c.POLICY['private_commit_cap_bytes'] for x in calls))
        self.assertEqual([x['property'] for x in value['cases']],list(c.PROPERTIES))
        self.assertEqual(value['linux_source_postcheck'],'NOT_EVALUATED')

    def test_sizing_and_both_full_stages_have_the_same_failfast_guard(self):
        code,value,calls=self.execute()
        self.assertEqual(code,0)
        for call in calls:
            with self.subTest(stage=call['name']):
                self.assertEqual(call['argv'].count('-XX:+ExitOnOutOfMemoryError'),1)

    def test_startup_failure_starts_no_java(self):
        code,value,calls=self.execute('startup')
        self.assertEqual((code,value['status'],calls),(1,'NOT_VERIFIED',[]))

    def test_wrong_sizing_blocks_both_full_stages(self):
        code,value,calls=self.execute('sizing-value')
        self.assertEqual(code,1);self.assertEqual([x['name'] for x in calls],['sizing'])

    def test_first_stage_failure_cannot_start_second(self):
        code,value,calls=self.execute('DrainTerminates')
        self.assertEqual(code,1);self.assertEqual([x['name'] for x in calls],['sizing','DrainTerminates'])
        self.assertEqual(value['cases'],[])

    def test_second_stage_failure_preserves_first_without_completion(self):
        code,value,calls=self.execute('CallerReturns')
        self.assertEqual(code,1);self.assertEqual(len(value['cases']),1);self.assertEqual(value['status'],'NOT_VERIFIED')

    def test_source_change_between_stages_stops_before_second_java(self):
        code,value,calls=self.execute('changed-source')
        self.assertEqual(code,1);self.assertEqual([x['name'] for x in calls],['sizing','DrainTerminates'])

    def test_nonzero_java_is_not_log_success(self):
        code,value,calls=self.execute('java-exit')
        self.assertEqual(code,1);self.assertEqual(value['cases'],[])

    def test_unequal_complete_graphs_cannot_complete_pair(self):
        code,value,calls=self.execute('unequal-graphs')
        self.assertEqual(code,1);self.assertEqual(value['status'],'NOT_VERIFIED')
        self.assertTrue(any('different complete reachable' in x for x in value['errors']))

    def test_no_stage_starts_without_full_remaining_parent_budget(self):
        code,value,calls=self.execute('remaining-budget')
        self.assertEqual(code,1);self.assertEqual([x['name'] for x in calls],['sizing'])


class ResourceEnvelopeTests(unittest.TestCase):
    def setUp(self):
        self.pins=dict(mode='full-direct5',heap='11g',resident_cap_bytes=12*c.GIB,
                       private_commit_cap_bytes=12*c.GIB)
        self.floors=[]
        self.original=lambda base,previous,sample,*,host_floor=3*c.GIB:self.floors.append(host_floor)
        self.native=SimpleNamespace(resource_guard=self.original,run_java=self.java)
        self.events=[31*c.GIB//2,3*c.GIB,3*c.GIB]
        self.received=None

    def java(self,pins,argv,work,name,budget,cap,resources,base,previous):
        self.received=(pins,cap)
        for event in self.events:
            if isinstance(event,Exception):raise event
            self.native.resource_guard(base,previous,{},host_floor=event)
        return ('result','previous')

    def execute(self):
        return native_envelope.run_java(self.native,self.pins,[],None,'fixture',30,None,{}, {})

    def test_only_prelaunch_is_translated_and_original_caps_are_unchanged(self):
        self.assertEqual(self.execute(),('result','previous'))
        self.assertEqual(self.floors,[c.POLICY['java_prelaunch_bytes'],3*c.GIB,3*c.GIB])
        self.assertEqual(self.received[1],c.POLICY['resident_cap_bytes'])
        self.assertEqual(self.received[0]['private_commit_cap_bytes'],c.POLICY['private_commit_cap_bytes'])
        self.assertEqual(self.pins['private_commit_cap_bytes'],12*c.GIB)
        self.assertIs(self.native.resource_guard,self.original)

    def test_reserves_retain_the_original_additional_headroom(self):
        self.assertEqual(c.POLICY['resident_cap_bytes']-15*c.GIB,c.GIB)
        self.assertEqual(c.POLICY['java_prelaunch_bytes']-c.POLICY['resident_cap_bytes'],7*c.GIB//2)
        self.assertEqual(c.POLICY['body_startup_bytes']-c.POLICY['java_prelaunch_bytes'],c.GIB)
        self.assertEqual(c.POLICY['stable_startup_bytes']-c.POLICY['body_startup_bytes'],64*1024**2)

    def test_unknown_floor_duplicate_or_missing_prelaunch_are_rejected_and_restored(self):
        for events in ([31*c.GIB//2,4*c.GIB],[31*c.GIB//2]*2,[],[3*c.GIB]):
            with self.subTest(events=events):
                self.events=events
                with self.assertRaises(ValueError):self.execute()
                self.assertIs(self.native.resource_guard,self.original)

    def test_original_clock_or_runtime_failure_is_not_swallowed(self):
        def fail(*args,**kwargs):raise ValueError('PDH timestamp did not advance')
        self.native.resource_guard=fail
        with self.assertRaisesRegex(ValueError,'timestamp'):self.execute()
        self.assertIs(self.native.resource_guard,fail)

    def test_native_exception_does_not_leave_the_adapter_installed(self):
        self.events=[31*c.GIB//2,TimeoutError('original deadline')]
        with self.assertRaisesRegex(TimeoutError,'original deadline'):self.execute()
        self.assertIs(self.native.resource_guard,self.original)

    def test_nested_or_changed_old_mode_or_caps_are_rejected(self):
        self.original._paired_envelope=True
        with self.assertRaisesRegex(ValueError,'Nested'):self.execute()
        self.original._paired_envelope=False
        for field,value in [('mode','small'),('private_commit_cap_bytes',11*c.GIB),('resident_cap_bytes',11*c.GIB)]:
            with self.subTest(field=field),patch.dict(self.pins,{field:value}):
                with self.assertRaises(ValueError):self.execute()
                self.assertIs(self.native.resource_guard,self.original)

    def test_native_memory_guard_rejects_one_byte_over_either_cap(self):
        native=c.load_native()
        raw=c.read(PROBE/'DrainTerminates-positive/terminal-owned-memory.json')
        cap=c.POLICY['resident_cap_bytes']
        for key in ('resident_bytes','peak_resident_bytes','private_commit_bytes','peak_commit_bytes'):
            with self.subTest(field=key):
                value=copy.deepcopy(raw);value[key]=cap+1
                self.assertTrue(native.owned_memory_issues(value,cap,c.POLICY['private_commit_cap_bytes']))

    def test_fixture_entrypoint_has_a_separate_stricter_cap_and_preserves_full_policy(self):
        before=copy.deepcopy(c.POLICY)
        result=native_envelope.run_fixture_java(self.native,self.pins,[],None,'probe',30,None,{}, {})
        self.assertEqual(result,('result','previous'))
        self.assertEqual(self.floors,[11*c.GIB//2,3*c.GIB,3*c.GIB])
        self.assertEqual(self.received[1],2*c.GIB)
        self.assertEqual(self.received[0]['resident_cap_bytes'],2*c.GIB)
        self.assertEqual(self.received[0]['private_commit_cap_bytes'],2*c.GIB)
        self.assertEqual(self.received[0]['heap'],'15g')
        self.assertEqual(c.POLICY,before)
        self.assertEqual(self.pins['private_commit_cap_bytes'],12*c.GIB)
        self.assertIs(self.native.resource_guard,self.original)
        self.floors.clear()
        self.execute()
        self.assertEqual(self.floors,[39*c.GIB//2,3*c.GIB,3*c.GIB])
        self.assertEqual(self.received[1],16*c.GIB)

    def test_fixture_entrypoint_rejects_order_nesting_and_exception_leaks(self):
        for events in ([31*c.GIB//2,4*c.GIB],[31*c.GIB//2]*2,[],[3*c.GIB],
                       [31*c.GIB//2,TimeoutError('original deadline')]):
            with self.subTest(events=events):
                self.events=events
                with self.assertRaises((ValueError,TimeoutError)):
                    native_envelope.run_fixture_java(self.native,self.pins,[],None,'probe',30,None,{}, {})
                self.assertIs(self.native.resource_guard,self.original)
        self.original._paired_envelope=True
        with self.assertRaisesRegex(ValueError,'Nested'):
            native_envelope.run_fixture_java(self.native,self.pins,[],None,'probe',30,None,{}, {})

    def test_fixture_entrypoint_cannot_launch_full_obligations_or_unbounded_work(self):
        for name,budget in [('DrainTerminates',30),('CallerReturns',30),('probe',43200),('probe',30.0)]:
            with self.subTest(name=name,budget=budget),self.assertRaisesRegex(ValueError,'bounded runtime fixture'):
                native_envelope.run_fixture_java(self.native,self.pins,[],None,name,budget,None,{}, {})
        self.assertIsNone(self.received)

    def test_full_native_guard_rejects_fixture_headroom(self):
        native=c.load_native()
        base=c.read(PROBE/'paging-baseline.json')
        value=c.read(PROBE/'DrainTerminates-positive/prelaunch-resource.json')
        value['host_available_bytes']=11*c.GIB//2
        with self.assertRaisesRegex(ValueError,'physical memory floor'):
            native.resource_guard(base,base,value,host_floor=c.POLICY['java_prelaunch_bytes'])


if __name__ == '__main__':
    parser=argparse.ArgumentParser();parser.add_argument('--output',required=True,type=Path)
    args=parser.parse_args()
    result=unittest.TextTestRunner(stream=sys.stdout,verbosity=2).run(unittest.defaultTestLoader.loadTestsFromModule(sys.modules[__name__]))
    record=dict(scope='PAIRED_FULL_TOOL_CONTRACT_ONLY',tests=result.testsRun,failures=len(result.failures),
                errors=len(result.errors),skipped=len(result.skipped),model_result='NOT_EVALUATED',
                full_searches_executed=0,source_sha256={str(p):c.sha(p) for p in c.source_paths()},
                runtime_fixture_sha256={str(p):c.sha(p) for p in runtime_tests.fixture_paths()},
                test_source_sha256=c.sha(Path(__file__)))
    with args.output.open('x',encoding='utf-8') as stream:json.dump(record,stream,indent=2);stream.write('\n')
    print(json.dumps(record))
    raise SystemExit(0 if result.wasSuccessful() else 1)
