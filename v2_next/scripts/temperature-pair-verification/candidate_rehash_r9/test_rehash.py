"""Contract/negative tests; synthetic log sizes never count as model completion."""
from copy import deepcopy
import ast
import hashlib
import importlib.util
import json
import re
from pathlib import Path
import tempfile
import sys
from types import SimpleNamespace
import unittest
from unittest.mock import patch

import rehash_contract as k
import audit_rehash as audit
import rehash_memory_capture
import run_rehash as runner


def log(name):
    case = k.CASES[name]
    distinct = case['distinct'] or 66449979
    temporal = ('Checking temporal properties for the complete state space with '+str(distinct)+' total distinct states at 00:00:00'
        if case['branches'] == 1 else 'Checking 2 branches of temporal properties for the complete state space with '+str(case['temporal_distinct'])+' total distinct states at 00:00:00')
    return '\n'.join([
        'Running breadth-first search Model-Checking with fp '+str(case['fp'])+' and seed '+case['seed']+' with 8 workers [pid: 123]',
        'Implied-temporal checking--satisfiability problem has '+str(case['branches'])+' branches.',
        'Finished computing initial states: 1 distinct state generated.', temporal,
        'Finished checking temporal properties in 0s', 'Model checking completed. No error has been found.',
        str(distinct+10)+' states generated, '+str(distinct)+' distinct states found, 0 states left on queue.',
    ])


class CandidateContracts(unittest.TestCase):
    def test_bounded_joint_completion(self):
        self.assertEqual(k.final_log(log('fixture'),'fixture'),[5926,5916,0])

    def test_shipped_joint_completion(self):
        self.assertEqual(audit.model_log(log('shipped-small3'),'shipped-small3',123)[1],36202260)

    def test_each_original_singleton_completion(self):
        for name in k.c.PROPERTIES:
            with self.subTest(name=name):
                self.assertEqual(k.final_log(log(name),name)[1],66449979)
                self.assertEqual(audit.model_log(log(name),name,123)[1],66449979)

    def test_missing_final_temporal_or_success_is_incomplete(self):
        for word in ('Finished checking temporal properties','Model checking completed. No error has been found.',
                     'Finished computing initial states: 1 distinct state'):
            with self.subTest(marker=word), self.assertRaises(ValueError):
                k.final_log(log('fixture').replace(word,'MISSING'),'fixture')

    def test_large_progress_count_cannot_substitute_for_terminal_count(self):
        text = log('DrainTerminates').replace(' distinct states found, 0 states left on queue.',
                                            ' distinct states found, 1000000 states left on queue.')
        with self.assertRaises(ValueError):
            k.final_log(text,'DrainTerminates')

    def test_singleton_temporal_graph_must_cover_complete_bfs(self):
        text = log('CallerReturns').replace('with 66449979 total distinct','with 1000 total distinct')
        with self.assertRaises(ValueError):
            k.final_log(text,'CallerReturns')

    def test_terminal_count_cannot_be_duplicated(self):
        with self.assertRaises(ValueError):
            k.final_log(log('fixture')+'\n5926 states generated, 5916 distinct states found, 0 states left on queue.','fixture')

    def test_wrong_joint_cardinality_is_rejected(self):
        with self.assertRaises(ValueError):
            k.final_log(log('shipped-small3').replace('36202260 distinct','36202259 distinct'),'shipped-small3')

    def test_shipped_result_is_not_an_original_singleton(self):
        with self.assertRaises(ValueError):
            k.final_log(log('shipped-small3'),'DrainTerminates')

    def test_runtime_failure_or_checkpoint_is_never_model_pass(self):
        for error in ('Starting recovery from checkpoint','OutOfMemoryError','SFL_INDEX_STORAGE_FATAL',
                      'SFL_TABLEAU_STORAGE_FATAL','Deadlock reached','Parsing or semantic analysis failed','Error: planted',
                      'java.io.IOException','java.io.EOFException','Exception in thread'):
            with self.subTest(error=error), self.assertRaises(ValueError):
                k.final_log(log('fixture')+'\n'+error,'fixture')

    def test_actual_banner_pid_and_seed_worker_fp_are_bound(self):
        for before,after in (('[pid: 123]','[pid: 9]'),('with 8 workers','with 1 workers'),
                             ('fp 116','fp 17'),('-8572661684580612463','1'),
                             ('fp 116','fp 1160'),('-8572661684580612463','-85726616845806124630')):
            with self.subTest(field=before), self.assertRaises(ValueError):
                audit.model_log(log('fixture').replace(before,after),'fixture',123)

    def test_joint_and_singleton_branch_counts_are_not_interchangeable(self):
        for name in ('fixture','shipped-small3','DrainTerminates','CallerReturns'):
            with self.subTest(name=name), self.assertRaises(ValueError):
                value = log(name).replace('problem has '+str(k.CASES[name]['branches'])+' branches.', 'problem has 9 branches.')
                k.final_log(value,name)

    def test_joint_temporal_count_missing_zero_reduced_or_duplicated(self):
        for name in ('fixture','shipped-small3'):
            text = log(name)
            original = str(k.CASES[name]['temporal_distinct'])+' total distinct'
            for replacement in ('0 total distinct','1 total distinct','MISSING total distinct'):
                with self.subTest(name=name,replacement=replacement):
                    changed = text.replace(original,replacement)
                    with self.assertRaises(ValueError):
                        k.final_log(changed,name)
                    with self.assertRaises(ValueError):
                        audit.model_log(changed,name,123)
            with self.assertRaises(ValueError):
                k.final_log(text+'\n'+text.splitlines()[3],name)

    def plan(self):
        return dict(input_directory=str(k.c.DESKTOP/'UNEXECUTED_INPUT'),closed_trees=dict(
            overlay=dict(root=str(k.c.DESKTOP/'UNEXECUTED_CLASSES'),files={
                'tlc2\\tool\\liveness\\TableauNodePtrTable.class':'pin1',
                'tlc2\\tool\\liveness\\TableauDiskGraph.class':'pin2',
                'tlc2\\tool\\liveness\\LiveWorker.class':'pin3'}),
            sizing_classes=dict(root='SIZING')))

    def test_full_argv_uses_direct_tlc_and_private_fresh_index(self):
        plan = self.plan()
        work = k.c.DESKTOP/'UNEXECUTED_WORK'
        for name in k.CASES:
            with self.subTest(name=name):
                argv = k.arguments(plan,dict(java='JAVA'),work,name)
                self.assertIn('tlc2.TLC',argv)
                self.assertNotIn('TlcHeapDiagnostic',argv)
                self.assertNotIn('-recover',argv)
                self.assertIn('-Dsfl.index.storageRoot='+str(work/('index-'+name)),argv)
                self.assertEqual(argv[argv.index('-fp')+1],str(k.CASES[name]['fp']))
                self.assertEqual(argv[argv.index('-seed')+1],k.CASES[name]['seed'])

    def test_unknown_case_has_no_fallback(self):
        with self.assertRaises(ValueError):
            k.arguments(self.plan(),dict(java='JAVA'),Path('UNEXECUTED'),'other')

    def test_configuration_uses_same_qualified_full_jvm(self):
        for name in ('flags','sizing'):
            argv = k.arguments(self.plan(),dict(java='JAVA'),Path('UNEXECUTED'),name)
            self.assertEqual(argv[1:1+len(k.p.JVM)],k.p.JVM)

    def test_two_full_budgets_fit_only_the_pair_parent(self):
        self.assertLess(2*k.CASES['DrainTerminates']['seconds'],k.ACTIONS['pair']['parent_seconds'])
        self.assertGreater(2*k.CASES['DrainTerminates']['seconds']+k.CASES['shipped-small3']['seconds'],
                           k.ACTIONS['pair']['parent_seconds'])
        self.assertEqual(k.ACTIONS['shipped']['cases'],['shipped-small3'])

    def test_insufficient_parent_budget_rejects_before_phase(self):
        with self.assertRaises(ValueError):
            runner.remaining_budget(45000,'pair','CallerReturns')

    def test_exact_parent_finalization_reserve_boundary(self):
        edge = 87600-43200-20
        self.assertIsNone(runner.remaining_budget(edge-1,'pair','CallerReturns'))
        with self.assertRaises(ValueError):
            runner.remaining_budget(edge,'pair','CallerReturns')

    def test_initial_fixed_phase_budget_is_admissible(self):
        self.assertIsNone(runner.remaining_budget(3,'pair','DrainTerminates'))
        self.assertIsNone(runner.remaining_budget(3,'shipped','shipped-small3'))

    def test_policy_does_not_accept_bool_as_integer(self):
        self.assertFalse(k.typed_equal(dict(x=True),dict(x=1)))
        self.assertFalse(k.typed_equal(dict(x=1.0),dict(x=1)))
        self.assertTrue(k.typed_equal(k.POLICY,deepcopy(k.POLICY)))

    def origin_text(self, plan):
        jar = 'file:/'+(k.c.NATIVE/'tools/tla2tools-v1.7.4.jar').as_posix()
        origin = 'file:/'+Path(plan['closed_trees']['overlay']['root']).as_posix()+'/'
        return 'tlc2.TLC source: '+jar+'\n'+'\n'.join(
            name+' source: '+origin for name in ('tlc2.tool.liveness.TableauNodePtrTable','tlc2.tool.liveness.TableauDiskGraph','tlc2.tool.liveness.LiveWorker'))

    def test_actual_overlay_and_stock_jar_origins(self):
        plan = self.plan()
        self.assertEqual(len(k.class_origins(self.origin_text(plan),plan,require_tableau=True)),3)

    def test_stock_or_foreign_tableau_class_is_rejected(self):
        plan = self.plan()
        with self.assertRaises(ValueError):
            k.class_origins(self.origin_text(plan).replace('UNEXECUTED_CLASSES','FOREIGN'),plan,require_tableau=True)

    def test_missing_real_tableau_path_is_rejected(self):
        plan = self.plan()
        with self.assertRaises(ValueError):
            k.class_origins(self.origin_text(plan).splitlines()[0],plan,require_tableau=True)

    def test_io_oom_timeout_or_missing_fixture_receipt_cannot_admit_full(self):
        with self.assertRaises(ValueError):
            k.admission(Path('UNEXECUTED/contract.json'),'0'*64,dict(works=dict(fixture='WORK')),None)


class MemoryEvidence(unittest.TestCase):
    def record(self):
        bad = dict(resident_bytes=5000,peak_resident_bytes=4999,private_commit_bytes=6000,peak_commit_bytes=6000,pagefile_usage_commit_bytes=6000)
        good = dict(bad,peak_resident_bytes=5001)
        attempts = [dict(index=index,raw_available=True,raw=value,identity_before='PASS',identity_after='PASS',
            read_error=None,identity_after_error=None,classification=['Owned peak metrics inconsistent'] if index == 0 else [],
            elapsed_seconds=.001 if index == 0 else .007) for index,value in enumerate((bad,good))]
        value = dict(schema='sfl-owned-memory-consistency-v1',status='SELECTED',pid=123,created_filetime=100,
            observation_sequence=1,attempts=attempts,selected_index=1,elapsed_seconds=.008,error=None,timing_error=None,
            limits=dict(max_reads=3,budget_seconds=.05,max_skew_bytes=4096,retry_delay_seconds=.005),
            identity_observations=[dict(pid=123,times=dict(created=100,exited=0)) for _ in range(4)])
        return value,good

    def read_record(self, record, selected, mutate=None):
        with tempfile.TemporaryDirectory(prefix='IDXTEST_',dir=k.c.DESKTOP) as folder:
            path = Path(folder).resolve()
            self.assertEqual(path.parent,k.c.DESKTOP)
            k.save(path/'memory-requery-1.json',record)
            row = dict(sequence=1,pid=record['pid'],created_filetime=record['created_filetime'],status='SELECTED',
                attempt_count=len(record['attempts']),selected_index=len(record['attempts'])-1,
                raw=record['attempts'][-1]['raw'],identity_observations=record['identity_observations'],
                retry_file='memory-requery-1.json',retry_sha256=k.sha(path/'memory-requery-1.json'))
            (path/'memory-observation-ledger.jsonl').write_text(json.dumps(row)+'\n',encoding='utf-8')
            if mutate:
                mutate(path)
            return audit.audit_requeries(path,k.c.load_native(),dict(pid=123,created_filetime=100),[selected],dict(times=dict(exited=200)))

    def test_original_consistent_raw_sample_is_bound(self):
        record,selected = self.record()
        self.assertEqual(self.read_record(record,selected),1)

    def test_cap_failure_cannot_be_requeried_away(self):
        record,selected = self.record()
        record['attempts'][0]['raw']['private_commit_bytes'] = 9*k.GIB
        with self.assertRaises(ValueError):
            self.read_record(record,selected)

    def test_large_peak_inconsistency_is_not_retryable(self):
        record,selected = self.record()
        record['attempts'][0]['raw']['peak_resident_bytes'] = 0
        with self.assertRaises(ValueError):
            self.read_record(record,selected)

    def test_selected_raw_must_be_the_recorded_native_observation(self):
        record,selected = self.record()
        with self.assertRaises(ValueError):
            self.read_record(record,dict(selected,peak_resident_bytes=5002))

    def test_unmatched_identity_and_observation_sequence_are_rejected(self):
        source,selected = self.record()
        for key,value in [('pid',9),('created_filetime',9),('observation_sequence',2),('selected_index',0),('elapsed_seconds',.05)]:
            with self.subTest(key=key), self.assertRaises(ValueError):
                changed = deepcopy(source)
                changed[key] = value
                self.read_record(changed,selected)

    def test_omitted_actual_identity_reads_are_rejected(self):
        record,selected = self.record()
        record['identity_observations'].pop()
        with self.assertRaises(ValueError):
            self.read_record(record,selected)

    def test_memory_hook_is_restored_on_failure(self):
        callback = lambda handle:None
        native = SimpleNamespace(process_memory_info=callback)
        with self.assertRaisesRegex(RuntimeError,'planted'):
            with rehash_memory_capture.MemoryCapture(native,Path('UNEXECUTED')):
                raise RuntimeError('planted')
        self.assertIs(native.process_memory_info,callback)

    def test_phase_failure_restores_memory_and_stop_adapters(self):
        callback = lambda handle:None
        stopper = lambda process:None
        native = SimpleNamespace(process_memory_info=callback,stop_own=stopper)
        with tempfile.TemporaryDirectory(prefix='IDXTEST_',dir=k.c.DESKTOP) as folder:
            work = Path(folder).resolve()
            self.assertEqual(work.parent,k.c.DESKTOP)
            def fail(*args,**kwargs):
                (work/'flags').mkdir()
                raise ValueError('planted phase failure')
            with patch.object(k,'arguments',return_value=['JAVA']), patch.object(k,'closure',return_value={}), \
                 patch.object(k,'sha',return_value='PIN'), \
                 patch.object(k.p.native_envelope,'_run_java',side_effect=fail), \
                 self.assertRaisesRegex(ValueError,'planted phase failure'):
                rehash_memory_capture.phase(native,dict(files=dict(JAVA='PIN')),work,{},'0'*64,'flags',30,None,None,None)
        self.assertIs(native.stop_own,stopper)
        self.assertIs(native.process_memory_info,callback)

    def test_missing_memory_ledger_cannot_mean_zero_retries(self):
        with tempfile.TemporaryDirectory(prefix='IDXTEST_',dir=k.c.DESKTOP) as folder:
            path = Path(folder).resolve()
            self.assertEqual(path.parent,k.c.DESKTOP)
            with self.assertRaises(FileNotFoundError):
                audit.audit_requeries(path,k.c.load_native(),dict(pid=123,created_filetime=100),[{}],dict(times=dict(exited=200)))

    def test_missing_required_retry_raw_cannot_be_ignored(self):
        record,selected = self.record()
        with self.assertRaises(FileNotFoundError):
            self.read_record(record,selected,lambda folder:(folder/'memory-requery-1.json').unlink())

    def test_extra_retry_raw_cannot_be_ignored(self):
        record,selected = self.record()
        with self.assertRaises(ValueError):
            self.read_record(record,selected,lambda folder:k.save(folder/'memory-requery-2.json',record))

    def test_negative_attempt_elapsed_is_rejected(self):
        record,selected = self.record()
        record['attempts'][0]['elapsed_seconds'] = -.5
        with self.assertRaises(ValueError):
            self.read_record(record,selected)

    def test_kernel_exit_identity_cannot_regress_to_live(self):
        record,selected = self.record()
        record['identity_observations'][0]['times']['exited'] = 200
        with self.assertRaises(ValueError):
            self.read_record(record,selected)


class RehashQualification(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.compiled = k.c.read(k.Q2/'compile-readback.json')
        cls.qualified = k.c.read(k.Q2/'qualify-readback.json')
        cls.small = k.c.read(k.SMALL/'verification.json')

    def test_composed20_overlay_is_bound_to_separate_native19_and_factory_results(self):
        tree = k.overlay_from_receipts(self.compiled,self.qualified,self.small)
        self.assertEqual(tree['root'],str(k.c.DESKTOP/'STACKJOIN_20261120_c264e871/classes-overlay'))
        self.assertEqual(len(tree['files']),20)

    def test_old_profile_overlay_cannot_substitute_for_new_overlay(self):
        changed = deepcopy(self.small)
        changed['classes'] = k.c.read(k.PROFILE/'contract.json')['closed_trees']['overlay']
        with self.assertRaises(ValueError):
            k.overlay_from_receipts(self.compiled,self.qualified,changed)

    def test_missing_native_qualification_cannot_admit_overlay(self):
        changed = deepcopy(self.qualified)
        changed['status'] = 'PREPARED'
        with self.assertRaises(ValueError):
            k.overlay_from_receipts(self.compiled,changed,self.small)

    def test_compiler_and_runtime_class_bytes_must_agree(self):
        changed = deepcopy(self.qualified)
        key = next(iter(changed['class_trees']['overlay']['files']))
        changed['class_trees']['overlay']['files'][key] = '0'*64
        with self.assertRaises(ValueError):
            k.overlay_from_receipts(self.compiled,changed,self.small)

    def test_smaller_or_wrongly_typed_case_coverage_is_rejected(self):
        for value in (55,True,56.0):
            changed = deepcopy(self.small)
            changed['new_actual_gate_cases'] = value
            with self.subTest(value=value),self.assertRaises(ValueError):
                k.overlay_from_receipts(self.compiled,self.qualified,changed)

    def test_small_completion_cannot_be_relabelled_full_or_minimum_ram(self):
        for name,value in (('full_conditions_completed',1),('full_adoption',True),
                           ('whole8_3_complete',True),('minimum_ram','PASS')):
            changed = deepcopy(self.small)
            changed[name] = value
            with self.subTest(field=name),self.assertRaises(ValueError):
                k.overlay_from_receipts(self.compiled,self.qualified,changed)

    def test_large_hash_uses_streaming_instead_of_path_read_bytes(self):
        block = b'a'*1024**2
        with tempfile.TemporaryDirectory(prefix='IDXTEST_',dir=k.c.DESKTOP) as folder:
            path = Path(folder)/'large.bin'
            with path.open('wb') as stream:
                for _ in range(4):
                    stream.write(block)
            expected = hashlib.sha256(block*4).hexdigest()
            with patch.object(Path,'read_bytes',side_effect=AssertionError('Unbounded read')):
                self.assertEqual(k.sha(path),expected)

    def test_q3_isolated_imports_keep_baseline_and_qualified_memory_modules(self):
        # Q3 runs in its own process. Isolate its canonical R3 module names
        # while inspecting it, then restore this R4 test process unchanged.
        original_path = list(sys.path)
        try:
            with patch.dict(sys.modules):
                sys.modules.pop('rehash_contract',None)
                sys.modules.pop('rehash_memory_capture',None)
                spec = importlib.util.spec_from_file_location('q3_namespace_probe',k.c.DESKTOP/'IDXREHASH_OWNER_20261119_584a1f1a/package/owner.py')
                module = importlib.util.module_from_spec(spec)
                spec.loader.exec_module(module)
                original = k.CODE.with_name('candidate')
                qualified = k.CODE.with_name('candidate_rehash_r3')
                self.assertEqual(Path(module.k.__file__).resolve(),original/'candidate_contract.py')
                self.assertEqual(Path(module.qualified_policy.__file__).resolve(),qualified/'rehash_contract.py')
                self.assertEqual(Path(sys.modules[module.MemoryCapture.__module__].__file__).resolve(),
                                 qualified/'rehash_memory_capture.py')
                self.assertEqual(module.ACTIVE,k.c.DESKTOP/'IDXFULL_0a67b4a46bad/contract.json')
                self.assertEqual(module.POLICY['resident_cap_bytes'],11*k.GIB//2)
                self.assertEqual(module.k.POLICY['resident_cap_bytes'],8*k.GIB)
        finally:
            sys.path[:] = original_path
        self.assertIs(sys.modules['rehash_contract'],k)
        self.assertIs(sys.modules['rehash_memory_capture'],rehash_memory_capture)
        self.assertEqual(Path(k.__file__).resolve(),k.CODE/'rehash_contract.py')
        self.assertEqual(Path(rehash_memory_capture.__file__).resolve(),k.CODE/'rehash_memory_capture.py')

    def test_reuse_native_imports_keep_the_qualified_r4_memory_module(self):
        original_path = list(sys.path)
        try:
            with patch.dict(sys.modules):
                sys.modules.pop('rehash_contract',None)
                sys.modules.pop('rehash_memory_capture',None)
                spec = importlib.util.spec_from_file_location('reuse_namespace_probe',k.Q2/'package/owner.py')
                module = importlib.util.module_from_spec(spec)
                spec.loader.exec_module(module)
                qualified = k.CODE.with_name('candidate_rehash_r4')
                self.assertEqual(Path(module.k.__file__).resolve(),qualified/'rehash_contract.py')
                self.assertEqual(Path(sys.modules[module.MemoryCapture.__module__].__file__).resolve(),
                                 qualified/'rehash_memory_capture.py')
                self.assertEqual(module.ACTIVE,k.c.DESKTOP/'IDXFULL_9cf5e00755d4/contract.json')
                self.assertEqual(module.POLICY['resident_cap_bytes'],11*k.GIB//2)
                self.assertEqual(module.k.POLICY['private_commit_cap_bytes'],11*k.GIB//2)
        finally:
            sys.path[:] = original_path
        self.assertIs(sys.modules['rehash_contract'],k)
        self.assertIs(sys.modules['rehash_memory_capture'],rehash_memory_capture)

    def test_executed_r4_seven_sources_remain_byte_identical(self):
        old = k.c.read(k.c.DESKTOP/'IDXFULL_9cf5e00755d4/contract.json')
        self.assertEqual(len(old['source_pins']),7)
        for filename,expected in old['source_pins'].items():
            self.assertEqual(k.sha(filename),expected)

    def test_executed_original_seven_sources_remain_byte_identical(self):
        old = k.c.read(k.c.DESKTOP/'IDXFULL_0a67b4a46bad/contract.json')
        for filename,expected in old['source_pins'].items():
            self.assertEqual(k.sha(filename),expected)

    def test_parsed_root_json_cannot_use_a_later_digest(self):
        with tempfile.TemporaryDirectory(prefix='IDXTEST_',dir=k.c.DESKTOP) as folder:
            path = Path(folder)/'root.json'
            path.write_text('{"value":1}',encoding='utf-8')
            first = k.sha(path)
            self.assertEqual(audit.frozen_json(path,first),dict(value=1))
            path.write_text('{"value":2}',encoding='utf-8')
            with self.assertRaises(ValueError):
                audit.frozen_json(path,first)

    def test_readback_final_deadline_boundary(self):
        with patch.object(audit.time,'monotonic',return_value=1799.99):
            self.assertIsNone(audit.readback_deadline(0))
        with patch.object(audit.time,'monotonic',return_value=1800),self.assertRaises(ValueError):
            audit.readback_deadline(0)

    def test_last_consumer_hash_cannot_finish_after_deadline(self):
        clock = [1799.0]
        def delayed_hash(_):
            clock[0] = 1800.01
            return 'a'*64
        with patch.object(audit.time,'monotonic',side_effect=lambda:clock[0]), \
             patch.object(k,'sha',side_effect=delayed_hash),self.assertRaises(ValueError):
            audit.finish_readback(dict(full_conditions_completed=0),0)

    def test_last_consumer_hash_inside_budget_preserves_scope(self):
        value = dict(full_conditions_completed=0,minimum_ram='NOT_VERIFIED')
        with patch.object(audit.time,'monotonic',return_value=1799.99), \
             patch.object(k,'sha',return_value='a'*64):
            result = audit.finish_readback(value,0)
        self.assertEqual(result,dict(full_conditions_completed=0,minimum_ram='NOT_VERIFIED',consumer_sha256='a'*64))

    def test_executed_first_rehash_revision_remains_byte_identical(self):
        old = k.c.read(k.c.DESKTOP/'IDXFULL_0699ddb10062/contract.json')
        for filename,expected in old['source_pins'].items():
            self.assertEqual(k.sha(filename),expected)


class TightQuotaTests(unittest.TestCase):
    CAP = 11*k.GIB//2

    def probe(self):
        return MemoryEvidence('test_original_consistent_raw_sample_is_bound')

    def test_fixed_quota_is_stricter_in_both_dimensions(self):
        self.assertEqual(k.POLICY['resident_cap_bytes'],self.CAP)
        self.assertEqual(k.POLICY['private_commit_cap_bytes'],self.CAP)
        self.assertLess(self.CAP,k.p.POLICY['resident_cap_bytes'])
        self.assertLess(self.CAP,k.p.POLICY['private_commit_cap_bytes'])

    def test_same_host_floor_and_startup_reserves(self):
        self.assertEqual(k.POLICY['runtime_margin_bytes'],3*k.GIB)
        self.assertEqual(k.POLICY['java_prelaunch_bytes'],9*k.GIB)
        self.assertEqual(k.POLICY['body_startup_bytes'],10*k.GIB)
        self.assertEqual(k.POLICY['stable_startup_bytes'],10*k.GIB+64*1024**2)
        self.assertGreaterEqual(k.POLICY['java_prelaunch_bytes']-self.CAP,k.POLICY['runtime_margin_bytes'])
        self.assertEqual(k.POLICY['body_startup_bytes']-k.POLICY['java_prelaunch_bytes'],k.GIB)

    def test_full_domains_arguments_and_completion_are_original(self):
        original = ast.parse((k.CODE.with_name('candidate_rehash_r2')/'rehash_contract.py').read_text(encoding='utf-8'))
        current = ast.parse((k.CODE/'rehash_contract.py').read_text(encoding='utf-8'))
        limits = {'CASES':('shipped-small3','seconds',43200,21600),
                  'ACTIONS':('shipped','parent_seconds',44400,22800)}
        normalized = []
        for assignment in current.body:
            if not isinstance(assignment,ast.Assign):
                continue
            for target in assignment.targets:
                if not isinstance(target,ast.Name) or target.id not in limits:
                    continue
                case,field,expected,prior = limits[target.id]
                self.assertIsInstance(assignment.value,ast.Dict)
                for key,value in zip(assignment.value.keys,assignment.value.values):
                    if isinstance(key,ast.Constant) and key.value == case:
                        self.assertIsInstance(value,ast.Call)
                        fields = [item for item in value.keywords if item.arg == field]
                        self.assertEqual(len(fields),1)
                        self.assertIsInstance(fields[0].value,ast.Constant)
                        self.assertIs(type(fields[0].value.value),int)
                        self.assertEqual(fields[0].value.value,expected)
                        fields[0].value = ast.Constant(prior)
                        normalized.append((target.id,case,field))
        self.assertEqual(normalized,[('CASES','shipped-small3','seconds'),
                                     ('ACTIONS','shipped','parent_seconds')])
        def retained(tree):
            nodes = {}
            for node in tree.body:
                if isinstance(node,ast.Assign):
                    for target in node.targets:
                        if isinstance(target,ast.Name) and target.id in ('CASES','ACTIONS'):
                            nodes[target.id] = ast.dump(node)
                if isinstance(node,ast.FunctionDef) and node.name in ('arguments','final_log','class_origins','check_lifecycle'):
                    nodes[node.name] = ast.dump(node)
            return nodes
        self.assertEqual(len(retained(original)),6)
        original_nodes, current_nodes = retained(original), retained(current)
        old_origin = original_nodes.pop('class_origins')
        new_origin = current_nodes.pop('class_origins')
        literal = "Constant(value='tlc2.tool.liveness.TableauDiskGraph')"
        self.assertEqual(old_origin.count(literal), 1)
        self.assertEqual(new_origin, old_origin.replace(literal, literal + ", Constant(value='tlc2.tool.liveness.LiveWorker')"))
        old_arguments = original_nodes.pop('arguments')
        new_arguments = current_nodes.pop('arguments')
        old_ratio = "Constant(value='0.05')"
        self.assertEqual(old_arguments.count(old_ratio), 1)
        self.assertEqual(new_arguments, old_arguments.replace(old_ratio, "Constant(value='0.17')"))
        self.assertEqual(current_nodes, original_nodes)
        self.assertEqual(k.p.JVM, ['-Xmx4096m', *k.p.REFERENCE_JVM[1:]])
        for key in ('heap','runtime_margin_bytes','parent_seconds','stage_seconds','finalization_reserve_seconds',
                    'disk_floor_bytes','artifact_cap_bytes','log_cap_bytes','stable_samples','stable_seconds'):
            expected = dict(k.p.POLICY,parent_seconds=87600,stage_seconds=43200,finalization_reserve_seconds=20,
                            disk_floor_bytes=50*k.GIB,artifact_cap_bytes=96*k.GIB,log_cap_bytes=64*1024**2)[key]
            self.assertEqual(k.POLICY[key],expected)

    def test_native_counter_boundary_is_inclusive_and_one_byte_over_is_rejected(self):
        native = k.c.load_native()
        good = dict(resident_bytes=self.CAP,peak_resident_bytes=self.CAP,private_commit_bytes=self.CAP,
            peak_commit_bytes=self.CAP,pagefile_usage_commit_bytes=self.CAP)
        caps = (k.POLICY['resident_cap_bytes'],k.POLICY['private_commit_cap_bytes'])
        self.assertEqual(native.owned_memory_issues(good,*caps),[])
        for fields in (('resident_bytes','peak_resident_bytes'),
                       ('private_commit_bytes','peak_commit_bytes','pagefile_usage_commit_bytes')):
            bad = dict(good)
            for field in fields:
                bad[field] += 1
            with self.subTest(fields=fields):
                self.assertTrue(native.owned_memory_issues(bad,*caps))

    def test_selected_one_byte_over_quota_is_rejected(self):
        probe = self.probe()
        record,selected = probe.record()
        for attempt in record['attempts']:
            for field in ('private_commit_bytes','peak_commit_bytes','pagefile_usage_commit_bytes'):
                attempt['raw'][field] = self.CAP+1
        with self.assertRaises(ValueError):
            probe.read_record(record,selected)

    def test_first_over_quota_read_cannot_be_requeried_away(self):
        probe = self.probe()
        record,selected = probe.record()
        for field in ('private_commit_bytes','peak_commit_bytes','pagefile_usage_commit_bytes'):
            record['attempts'][0]['raw'][field] = self.CAP+1
        with self.assertRaises(ValueError):
            probe.read_record(record,selected)

    def test_original_larger_quota_contract_is_rejected_before_profile_gates(self):
        path = k.c.DESKTOP/'IDXFULL_71bfa583a3b6/contract.json'
        with patch.object(k.p,'check',side_effect=AssertionError('OLD_PROFILE_GATE_MUST_NOT_OPEN')):
            with self.assertRaises(ValueError):
                k.check(path,'809c8f764a2a22dd2cb4af352ecc2f7e4530a3e8af6552ffe896378aca07af75')

    def test_powershell_startup_threshold_matches_tight_fixed_policy(self):
        raw = (k.CODE/'invoke-rehash.ps1').read_text(encoding='utf-8')
        observed = re.findall(r'required_bytes=([0-9]+);consecutive_required=3;decision_budget_seconds=90;automatic_child_retries=0',raw)
        self.assertEqual(observed,[str(10*k.GIB+64*1024**2)])


class SelectedSourceBindingTests(unittest.TestCase):
    def reject_changed_hash(self, target, message):
        original = k.sha
        def changed(path):
            return '0'*64 if Path(path) == target else original(path)
        with patch.object(k, 'sha', side_effect=changed), self.assertRaisesRegex(ValueError, message):
            k.checker_qualification()

    def test_selected_repository_java_mismatch_is_rejected(self):
        self.reject_changed_hash(k.REPO/'scripts/temperature-pair-verification/index-storage-reuse/BoundedIndexStorage.java',
                                 'Selected repository source changed')

    def test_selected_small_tooling_mismatch_is_rejected(self):
        self.reject_changed_hash(k.SMALL/'package/small.py', 'Selected small tooling source changed')



class StackCompositionTests(unittest.TestCase):
    def test_completed_temporal_check_requires_actual_factory_class_origin(self):
        fixture = CandidateContracts()
        plan = fixture.plan()
        raw = '\n'.join(row for row in fixture.origin_text(plan).splitlines() if 'LiveWorker source:' not in row)
        with self.assertRaises(ValueError):
            k.class_origins(raw, plan, require_tableau=True)

    def test_original19_alone_cannot_substitute_for_composed20(self):
        compiled = k.c.read(k.Q2/'compile-readback.json')
        qualified = k.c.read(k.Q2/'qualify-readback.json')
        small = k.c.read(k.SMALL/'verification.json')
        small['classes'] = compiled['class_trees']['overlay']
        with self.assertRaises(ValueError):
            k.overlay_from_receipts(compiled, qualified, small)

    def test_executed_r5_sources_remain_immutable(self):
        original = k.c.read(k.c.DESKTOP/'IDXFULL_1dfb7e3771af/contract.json')
        for filename, expected in original['source_pins'].items():
            self.assertEqual(k.sha(filename), expected)


class Heap4BindingTests(unittest.TestCase):
    def test_every_model_uses_the_qualified_heap_and_fp_ratio(self):
        fixture = CandidateContracts()
        for name in k.CASES:
            argv = k.arguments(fixture.plan(), dict(java='JAVA'), Path('UNEXECUTED'), name)
            self.assertEqual(argv[1:1+len(k.p.JVM)], k.p.JVM)
            self.assertEqual(argv[1], '-Xmx4096m')
            self.assertEqual(argv[argv.index('-fpmem')+1], '0.17')

    def test_reuse_review_must_name_the_actual20_class_tree(self):
        review = deepcopy(k.p.component_evidence())
        review['classes']['files']['tlc2\\tool\\liveness\\LiveWorker.class'] = '0'*64
        with patch.object(k.p, 'component_evidence', return_value=review), \
             self.assertRaisesRegex(ValueError, 'Unchanged gate scope review'):
            k.checker_qualification()

    def test_reuse_review_must_retain_original_qualification_receipts(self):
        review = deepcopy(k.p.component_evidence())
        review['original_checker_qualification_refs'].pop(next(iter(review['original_checker_qualification_refs'])))
        with patch.object(k.p, 'component_evidence', return_value=review), \
             self.assertRaisesRegex(ValueError, 'Unchanged gate scope review'):
            k.checker_qualification()

    def test_executed_r6_seven_sources_remain_immutable(self):
        original = k.c.read(k.c.DESKTOP/'IDXFULL_14f238dd722d/contract.json')
        self.assertEqual(len(original['source_pins']), 7)
        for filename, expected in original['source_pins'].items():
            self.assertEqual(k.sha(filename), expected)

    def test_previous13g_contract_cannot_open_the_new_profile_gate(self):
        path = k.c.DESKTOP/'IDXFULL_14f238dd722d/contract.json'
        with patch.object(k.p, 'check', side_effect=AssertionError('NEW_PROFILE_MUST_NOT_OPEN')):
            with self.assertRaises(ValueError):
                k.check(path, '8138f696bb31efb8e1b55345c71d363f1932ebc162e4c27104e18905a166dc36')




class ShippedBudgetExtensionTests(unittest.TestCase):
    def old(self):
        path = k.c.DESKTOP/'IDXFULL_79bd8b16829b/contract.json'
        self.assertEqual(k.sha(path),'3cf6e10ba3c1aa8e8b955f0557165ea7985dbbf2b421e771a3c99fce8b2246a6')
        return k.c.read(path)

    def test_only_shipped_time_limits_change_from_r7(self):
        old = self.old()
        cases, actions = deepcopy(old['cases']), deepcopy(old['actions'])
        cases['shipped-small3']['seconds'] = 43200
        actions['shipped']['parent_seconds'] = 44400
        self.assertEqual(k.CASES,cases)
        self.assertEqual(k.ACTIONS,actions)
        self.assertEqual(k.POLICY,old['policy'])
        self.assertEqual(k.PROFILE_SHA,old['profile_contract_sha256'])
        self.assertEqual(k.PROFILE_RECEIPT_SHA,old['profile_receipt_sha256'])

    def test_extended_shipped_exact_parent_reserve_boundary(self):
        edge = k.ACTIONS['shipped']['parent_seconds']-k.CASES['shipped-small3']['seconds']-k.POLICY['finalization_reserve_seconds']
        self.assertEqual(edge,1180)
        self.assertIsNone(runner.remaining_budget(edge-1,'shipped','shipped-small3'))
        with self.assertRaises(ValueError):
            runner.remaining_budget(edge,'shipped','shipped-small3')

    def test_twelve_hour_stage_stays_within_existing_global_limits(self):
        self.assertEqual(k.CASES['shipped-small3']['seconds'],k.POLICY['stage_seconds'])
        self.assertEqual(k.CASES['DrainTerminates']['seconds'],43200)
        self.assertEqual(k.CASES['CallerReturns']['seconds'],43200)
        self.assertLess(k.ACTIONS['shipped']['parent_seconds'],k.POLICY['parent_seconds'])

    def test_contract_functions_and_other_assignments_match_r7_ast(self):
        import ast
        old = ast.parse((k.CODE.with_name('candidate_rehash_r7')/'rehash_contract.py').read_text(encoding='utf-8'))
        current = ast.parse((k.CODE/'rehash_contract.py').read_text(encoding='utf-8'))
        self.assertEqual(len(old.body),len(current.body))
        differences = []
        for before,after in zip(old.body,current.body):
            if ast.dump(before) != ast.dump(after):
                self.assertIsInstance(before,ast.Assign)
                self.assertIsInstance(after,ast.Assign)
                differences.append([node.id for node in before.targets if isinstance(node,ast.Name)])
        self.assertEqual(differences,[['CASES'],['ACTIONS']])

    def test_executed_r7_sources_inputs_and_twenty_classes_are_unchanged(self):
        old = self.old()
        for filename,expected in old['source_pins'].items():
            self.assertEqual(k.sha(filename),expected)
        for role in ('inputs','overlay'):
            tree = old['closed_trees'][role]
            for name,expected in tree['files'].items():
                self.assertEqual(k.sha(Path(tree['root'])/name),expected)
        for name in k.SOURCES:
            if name == 'invoke-rehash.ps1':
                previous = (k.CODE.with_name('candidate_rehash_r7')/name).read_bytes()
                guard = b"elseif($Action -ceq 'shipped'){22800}"
                self.assertEqual(previous.count(guard),1)
                self.assertEqual((k.CODE/name).read_bytes(),previous.replace(
                    guard,b"elseif($Action -ceq 'shipped'){44400}",1))
            elif name not in ('rehash_contract.py','test_rehash.py'):
                self.assertEqual(k.sha(k.CODE/name),old['source_pins'][str(k.CODE.with_name('candidate_rehash_r7')/name)])

    def test_old_six_hour_contract_is_not_a_twelve_hour_run_contract(self):
        with self.assertRaises(ValueError):
            k.check(k.c.DESKTOP/'IDXFULL_79bd8b16829b/contract.json',
                    '3cf6e10ba3c1aa8e8b955f0557165ea7985dbbf2b421e771a3c99fce8b2246a6')



class WrapperBudgetCorrespondence(unittest.TestCase):
    def test_actual_powershell_action_budgets_match_python_contract(self):
        import os
        import subprocess
        executable = Path(os.environ['WINDIR'])/'System32/WindowsPowerShell/v1.0/powershell.exe'
        source = str(k.CODE/'invoke-rehash.ps1').replace("'","''")
        command = r"""
$tokens=$null;$errors=$null
$ast=[Management.Automation.Language.Parser]::ParseFile('__SOURCE__',[ref]$tokens,[ref]$errors)
if($errors.Count -ne 0){throw 'WRAPPER_PARSE_ERROR'}
$matches=@($ast.FindAll({param($n) $n -is [Management.Automation.Language.AssignmentStatementAst] -and $n.Left -is [Management.Automation.Language.VariableExpressionAst] -and $n.Left.VariablePath.UserPath -ceq 'expectedBudget'},$true))
if($matches.Count -ne 1){throw 'EXACT_EXPECTED_BUDGET_ASSIGNMENT_REQUIRED'}
$rows=@()
foreach($Action in @('fixture','shipped','pair')){
    $actual=& ([scriptblock]::Create($matches[0].Extent.Text+'; $expectedBudget'))
    $rows+=[pscustomobject]@{action=$Action;budget=[int]$actual}
}
$rows|ConvertTo-Json -Compress
""".replace('__SOURCE__',source)
        result = subprocess.run([str(executable),'-NoProfile','-NonInteractive','-Command',command],
            capture_output=True,text=True,encoding='utf-8',timeout=20,check=False)
        self.assertEqual(result.returncode,0,result.stderr)
        rows = json.loads(result.stdout)
        self.assertEqual({row['action']:row['budget'] for row in rows},
                         {name:action['parent_seconds'] for name,action in k.ACTIONS.items()})

    def test_wrapper_changes_exactly_one_shipped_budget_literal(self):
        previous = (k.CODE.with_name('candidate_rehash_r8')/'invoke-rehash.ps1').read_bytes()
        guard = b"elseif($Action -ceq 'shipped'){22800}"
        self.assertEqual(previous.count(guard),1)
        self.assertEqual((k.CODE/'invoke-rehash.ps1').read_bytes(),previous.replace(
            guard,b"elseif($Action -ceq 'shipped'){44400}",1))

    def test_all_executed_r8_sources_remain_unchanged(self):
        path = k.c.DESKTOP/'IDXFULL_c4a16f373346/contract.json'
        self.assertEqual(k.sha(path),'e20af1e9287135dceb1a4d27273827c3b9558d15d99b6284c9247af6b85ef602')
        old = k.c.read(path)
        self.assertEqual(len(old['source_pins']),7)
        for filename,expected in old['source_pins'].items():
            self.assertEqual(k.sha(filename),expected)
        for name in k.SOURCES:
            if name not in ('invoke-rehash.ps1','test_rehash.py'):
                self.assertEqual(k.sha(k.CODE/name),old['source_pins'][str(k.CODE.with_name('candidate_rehash_r8')/name)])

if __name__ == '__main__':
    unittest.main()
