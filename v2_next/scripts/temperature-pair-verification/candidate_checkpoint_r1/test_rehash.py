"""Contract/negative tests; synthetic log sizes never count as model completion."""
from copy import deepcopy
import ast
import gc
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


def sampling_gc_delta_removed(body):
    """Project only the named caller addition back to the frozen old bytes."""
    tree = ast.parse(body.decode('utf-8'))
    imports = [node for node in tree.body if isinstance(node, ast.Import)
               and [alias.name for alias in node.names] == ['gc']]
    helpers = [node for node in tree.body if isinstance(node, ast.FunctionDef)
               and node.name == '_timed_memory_read']
    if len(imports) != 1 or len(helpers) != 1:
        raise ValueError('Exact GC import and single caller helper required')
    helper = helpers[0]
    if ([arg.arg for arg in helper.args.args] != ['read_raw', 'classify', 'verify_identity', 'save_record']
            or helper.args.defaults or helper.args.kwonlyargs
            or helper.args.vararg is not None or helper.args.kwarg is not None):
        raise ValueError('Original four callback arguments required')
    lines = body.splitlines(keepends=True)
    start = helper.lineno - 1
    if start < 2 or any(line.strip() for line in lines[start-2:start]):
        raise ValueError('Exact helper insertion boundary required')
    removed = set(range(start-2, helper.end_lineno)) | {imports[0].lineno - 1}
    projected = b''.join(line for index, line in enumerate(lines) if index not in removed)
    if projected.count(b'_timed_memory_read(') != 1:
        raise ValueError('Only one native capture call may be redirected')
    return projected.replace(b'_timed_memory_read(', b'qualified.read_consistent_memory(', 1)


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
                'tlc2\\tool\\liveness\\LiveWorker.class':'pin3',
                'tlc2\\tool\\ModelChecker.class':'pin4'}),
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
        return '\n'.join(name+' source: '+jar for name in
            ('tlc2.TLC','tlc2.TLCGlobals','tlc2.tool.liveness.GraphNode'))+'\n'+'\n'.join(
            name+' source: '+origin for name in ('tlc2.tool.liveness.TableauNodePtrTable','tlc2.tool.liveness.TableauDiskGraph','tlc2.tool.liveness.LiveWorker','tlc2.tool.ModelChecker'))

    def test_actual_overlay_and_stock_jar_origins(self):
        plan = self.plan()
        self.assertEqual(len(k.class_origins(self.origin_text(plan),plan,require_tableau=True)),4)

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


class MemorySamplingGC(unittest.TestCase):
    def setUp(self):
        enabled = gc.isenabled()
        self.addCleanup(gc.enable if enabled else gc.disable)

    def capture(self, *, initially_enabled=True, automatic_pause=False,
                late_classification=False, read_failure=False, persist_failure=False,
                reader_setup_failure=False):
        (gc.enable if initially_enabled else gc.disable)()
        raw = dict(resident_bytes=1000, peak_resident_bytes=1000,
                   private_commit_bytes=2000, peak_commit_bytes=2000,
                   pagefile_usage_commit_bytes=2000)
        now = [0.0]
        self.events = dict(identity=[], read=[], classify=[], persist=[])
        self.actual_clock = None

        def read_native(handle):
            self.events['read'].append(gc.isenabled())
            if read_failure:
                raise ValueError('planted-native-read-failure')
            return raw

        def identity(process):
            self.events['identity'].append(gc.isenabled())
            return dict(created=100, exited=0)

        def classify(value, resident_cap, commit_cap):
            self.events['classify'].append(gc.isenabled())
            # A deterministic allocation/automatic-GC pause at the same point
            # as the observed post-read/pre-selection timing rejection. This
            # reproduces exposure to that pause, not its historical cause.
            if late_classification or (automatic_pause and gc.isenabled()):
                now[0] = .094
            return []

        native = SimpleNamespace(process_memory_info=read_native,
            process_times=identity, owned_memory_issues=classify)
        self.native, self.original_callback = native, read_native
        real_reader = rehash_memory_capture.qualified.read_consistent_memory
        real_dumps = json.dumps

        def controlled_window(*args, **kwargs):
            self.actual_clock = kwargs.get('clock')
            if reader_setup_failure:
                raise MemoryError('planted-reader-setup-failure')
            kwargs['clock'] = lambda: now[0]
            return real_reader(*args, **kwargs)

        def persist_probe(value, *args, **kwargs):
            if isinstance(value, dict) and 'sequence' in value:
                self.events['persist'].append(gc.isenabled())
                if persist_failure:
                    raise OSError('planted-ledger-persist-failure')
            return real_dumps(value, *args, **kwargs)

        with tempfile.TemporaryDirectory(prefix='IDXTEST_', dir=k.c.DESKTOP) as folder:
            path = Path(folder).resolve()
            self.assertEqual(path.parent, k.c.DESKTOP)
            k.save(path/'owned-process.json', dict(pid=123, created_filetime=100))
            kernel = SimpleNamespace(GetProcessId=lambda handle: 123)
            with patch.object(k.p.runtime, 'process_kernel', return_value=kernel), \
                 patch.object(rehash_memory_capture.qualified, 'read_consistent_memory', controlled_window), \
                 patch.object(rehash_memory_capture.json, 'dumps', side_effect=persist_probe):
                try:
                    with rehash_memory_capture.MemoryCapture(native, path):
                        result = native.process_memory_info(object())
                finally:
                    self.gc_after = gc.isenabled()
            self.ledger = [json.loads(line) for line in
                           (path/'memory-observation-ledger.jsonl').read_text(encoding='utf-8').splitlines()]
        self.assertIs(result, raw)
        self.assertIs(native.process_memory_info, read_native)
        return result

    def test_automatic_gc_pause_is_kept_out_of_the_same_timed_window(self):
        self.capture(automatic_pause=True)
        self.assertEqual(self.events['identity'], [False, False])
        self.assertEqual(self.events['read'], [False])
        self.assertEqual(self.events['classify'], [False])
        self.assertEqual(self.events['persist'], [True])
        self.assertTrue(self.gc_after)
        self.assertEqual(self.ledger[0]['status'], 'SELECTED')

    def test_sampling_uses_the_high_resolution_monotonic_counter(self):
        self.capture()
        self.assertIs(self.actual_clock, rehash_memory_capture.time.perf_counter)

    def test_initially_disabled_gc_is_not_enabled_by_the_borrower(self):
        self.capture(initially_enabled=False)
        self.assertEqual(self.events['identity'], [False, False])
        self.assertEqual(self.events['classify'], [False])
        self.assertEqual(self.events['persist'], [False])
        self.assertFalse(self.gc_after)

    def test_real_classification_lateness_still_fails_the_original_50ms_budget(self):
        with self.assertRaisesRegex(rehash_memory_capture.qualified.MemoryConsistencyError,
                                    'memory-observation-time-budget'):
            self.capture(late_classification=True)
        self.assertTrue(self.gc_after)
        self.assertEqual(self.events['persist'], [True])
        self.assertIs(self.native.process_memory_info, self.original_callback)

    def test_read_failure_restores_gc_and_original_native_getter(self):
        with self.assertRaisesRegex(ValueError, 'planted-native-read-failure'):
            self.capture(read_failure=True)
        self.assertTrue(self.gc_after)
        self.assertEqual(self.events['persist'], [True])
        self.assertIs(self.native.process_memory_info, self.original_callback)

    def test_failed_persistence_cannot_return_a_sample_or_leave_gc_disabled(self):
        with self.assertRaisesRegex(OSError, 'planted-ledger-persist-failure'):
            self.capture(persist_failure=True)
        self.assertTrue(self.gc_after)
        self.assertEqual(self.events['persist'], [True])
        self.assertIs(self.native.process_memory_info, self.original_callback)

    def test_outer_finally_restores_gc_when_record_callback_is_not_reached(self):
        with self.assertRaisesRegex(MemoryError, 'planted-reader-setup-failure'):
            self.capture(reader_setup_failure=True)
        self.assertTrue(self.gc_after)
        self.assertEqual(self.events['persist'], [])
        self.assertIs(self.native.process_memory_info, self.original_callback)

    def test_failed_gc_restore_does_not_silently_return_the_original_sample(self):
        attempts = []
        real_enable = gc.enable

        def restore():
            attempts.append(1)
            if len(attempts) == 1:
                raise RuntimeError('planted-gc-restore-failure')
            real_enable()

        proxy = SimpleNamespace(isenabled=gc.isenabled, disable=gc.disable, enable=restore)
        with patch.object(rehash_memory_capture, 'gc', proxy), \
             self.assertRaisesRegex(RuntimeError, 'planted-gc-restore-failure'):
            self.capture()
        self.assertTrue(self.gc_after)
        self.assertEqual(len(attempts), 2)
        self.assertEqual(self.events['persist'], [])
        self.assertIs(self.native.process_memory_info, self.original_callback)

    def test_only_the_gc_caller_addition_differs_from_the_failed_run_snapshot(self):
        snapshot = k.c.DESKTOP/'IDXFULL_39ab48e944e3/source-snapshots/rehash_memory_capture.py'
        self.assertEqual(k.sha(snapshot), 'f5de39e887345da2549e98a659fb07bd1ac254d1f31c2db223d07bd803904e84')
        self.assertEqual(sampling_gc_delta_removed((k.CODE/'rehash_memory_capture.py').read_bytes()),
                         snapshot.read_bytes())

    def test_unrelated_phase_budget_changes_cannot_be_projected_away(self):
        source = (k.CODE/'rehash_memory_capture.py').read_bytes()
        self.assertEqual(source.count(b'budget == 30'), 1)
        changed = source.replace(b'budget == 30', b'budget == 31', 1)
        snapshot = k.c.DESKTOP/'IDXFULL_39ab48e944e3/source-snapshots/rehash_memory_capture.py'
        self.assertNotEqual(sampling_gc_delta_removed(changed), snapshot.read_bytes())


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
                if isinstance(node,ast.FunctionDef) and node.name in ('arguments','final_log','check_lifecycle'):
                    nodes[node.name] = ast.dump(node)
            return nodes
        self.assertEqual(len(retained(original)),5)
        original_nodes, current_nodes = retained(original), retained(current)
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
        def assignments(tree):
            return {target.id:ast.dump(node) for node in tree.body if isinstance(node,ast.Assign)
                    for target in node.targets if isinstance(target,ast.Name)}
        prior,now = assignments(old),assignments(current)
        self.assertEqual(set(now)-set(prior),{'CHECKPOINT','CHECKPOINT_CLASS','CHECKPOINT_CLASS_SHA','CHECKPOINT_REFS'})
        self.assertEqual([name for name in prior if now[name] != prior[name]],['CASES','ACTIONS'])
        previous_functions = {node.name:node for node in old.body if isinstance(node,ast.FunctionDef)}
        current_functions = {node.name:node for node in current.body if isinstance(node,ast.FunctionDef)}
        for name,node in previous_functions.items():
            if name == 'checker_qualification':
                node.name = 'historical_checker_qualification'
                self.assertEqual(ast.dump(node),ast.dump(current_functions[node.name]))
            elif name not in ('check','class_origins'):
                self.assertEqual(ast.dump(node),ast.dump(current_functions[name]))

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
                    guard,b"elseif($Action -ceq 'shipped'){44400}",1).replace(
                    b'sfl-experimental-rehash-full-v1',b'sfl-experimental-checkpoint-full-v1'))
            elif name == 'prepare_rehash.py':
                previous = (k.CODE.with_name('candidate_rehash_r7')/name).read_bytes()
                self.assertEqual((k.CODE/name).read_bytes(),previous.replace(
                    b'sfl-experimental-rehash-full-v1',b'sfl-experimental-checkpoint-full-v1').replace(
                    b"test_result['tests'] >= 47",b"type(test_result['tests']) is int and test_result['tests'] >= 98"))
            elif name == 'rehash_memory_capture.py':
                self.assertEqual(sampling_gc_delta_removed((k.CODE/name).read_bytes()),
                                 (k.CODE.with_name('candidate_rehash_r7')/name).read_bytes())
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
            guard,b"elseif($Action -ceq 'shipped'){44400}",1).replace(
            b'sfl-experimental-rehash-full-v1',b'sfl-experimental-checkpoint-full-v1'))

    def test_all_executed_r8_sources_remain_unchanged(self):
        path = k.c.DESKTOP/'IDXFULL_c4a16f373346/contract.json'
        self.assertEqual(k.sha(path),'e20af1e9287135dceb1a4d27273827c3b9558d15d99b6284c9247af6b85ef602')
        old = k.c.read(path)
        self.assertEqual(len(old['source_pins']),7)
        for filename,expected in old['source_pins'].items():
            self.assertEqual(k.sha(filename),expected)
        for name in k.SOURCES:
            if name == 'prepare_rehash.py':
                previous = (k.CODE.with_name('candidate_rehash_r8')/name).read_bytes()
                self.assertEqual((k.CODE/name).read_bytes(),previous.replace(
                    b'sfl-experimental-rehash-full-v1',b'sfl-experimental-checkpoint-full-v1').replace(
                    b"test_result['tests'] >= 47",b"type(test_result['tests']) is int and test_result['tests'] >= 98"))
                continue
            if name == 'rehash_memory_capture.py':
                self.assertEqual(sampling_gc_delta_removed((k.CODE/name).read_bytes()),
                                 (k.CODE.with_name('candidate_rehash_r8')/name).read_bytes())
            elif name not in ('invoke-rehash.ps1','test_rehash.py','rehash_contract.py'):
                self.assertEqual(k.sha(k.CODE/name),old['source_pins'][str(k.CODE.with_name('candidate_rehash_r8')/name)])


class CheckpointRevisionTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.historical = k.historical_checker_qualification()
        cls.records = [k.c.read(k.CHECKPOINT/name) for name in (
            'composed21-r1/readback.json','composition-independent-r1.json',
            'periodic-readback-r4.json','qualification-readback-r1.json')]

    def evaluate(self, records=None):
        return k.checkpoint_overlay(self.historical,*(self.records if records is None else records))

    def test_actual_composition_qualifies_exact21(self):
        tree = self.evaluate()
        self.assertEqual(len(tree['files']),21)
        self.assertEqual({p:v for p,v in tree['files'].items() if p != k.CHECKPOINT_CLASS},self.historical['overlay']['files'])

    def test_original20_is_not_the_new_overlay(self):
        records = deepcopy(self.records)
        records[0]['classes'] = deepcopy(self.historical['overlay'])
        with self.assertRaises(ValueError):
            self.evaluate(records)

    def test_missing_wrong_or_extra_class_is_rejected(self):
        for change in ('missing','wrong','extra','changed20'):
            records = deepcopy(self.records)
            files = records[0]['classes']['files']
            if change == 'missing': del files[k.CHECKPOINT_CLASS]
            if change == 'wrong': files[k.CHECKPOINT_CLASS] = '0'*64
            if change == 'extra': files['tlc2\\Extra.class'] = '0'*64
            if change == 'changed20': files[next(iter(self.historical['overlay']['files']))] = '0'*64
            with self.subTest(change=change),self.assertRaises(ValueError):
                self.evaluate(records)

    def test_other_tree_or_false_copy_claim_is_rejected(self):
        for field,value in (('no_recompilation',False),('selected20_unchanged',False),
                            ('added_class','tlc2/Another.class'),('candidate_class_sha256','0'*64)):
            records = deepcopy(self.records);records[0][field] = value
            with self.subTest(field=field),self.assertRaises(ValueError): self.evaluate(records)
        records = deepcopy(self.records);records[0]['classes']['root'] += '-foreign'
        with self.assertRaises(ValueError): self.evaluate(records)

    def test_historical_reuse_cannot_claim_new21_execution(self):
        for field,value in (('new21_historical_executions',61),('reused_prior_non_checkpoint_cases',60),
                            ('actual_new21_periodic_fixture_cases',0),('default_checkpoint_ms',60000),
                            ('normal_default_cleanup_checkpoint_enabled',True)):
            records = deepcopy(self.records);records[0][field] = value
            with self.subTest(field=field),self.assertRaises(ValueError): self.evaluate(records)

    def test_independent_binding_requires_exact_references_and_counts(self):
        for field,value in (('composition_sha256','0'*64),('periodic_sha256','0'*64),
                            ('historical_raw_files',243),('historical_non_checkpoint_reuse',60),
                            ('new21_historical_executions',1),('frozen_inputs',140),('periodic_raw_files',171)):
            records = deepcopy(self.records);records[1][field] = value
            with self.subTest(field=field),self.assertRaises(ValueError): self.evaluate(records)

    def test_missing_strict_cli_or_origins_is_rejected(self):
        for field in ('exact_entire_model_argv','mandatory_selected20_origins'):
            records = deepcopy(self.records);records[2][field] = False
            with self.subTest(field=field),self.assertRaises(ValueError): self.evaluate(records)

    def test_missing_partial_or_empty_candidate_graph_is_rejected(self):
        for change in ('missing','partial','empty'):
            records = deepcopy(self.records)
            branches = records[2]['rows'][2]['branches']
            if change == 'missing': branches.pop()
            if change == 'partial': branches[0]['checkpoint']['status'] = 'COMMITTED_PREFIX_STRUCTURAL_MISMATCH'
            if change == 'empty': branches[0]['checkpoint']['records'] = 0
            with self.subTest(change=change),self.assertRaises(ValueError): self.evaluate(records)

    def test_missing_or_changed_byte_proof_is_rejected(self):
        for field,value in (('all_class_bytes_reconstructed',False),('source_unchanged',False),
                            ('candidate_class_sha256','0'*64),('pc_vectors',123),('line_vectors',15),('metadata_vectors',2)):
            records = deepcopy(self.records);records[3][field] = value
            with self.subTest(field=field),self.assertRaises(ValueError): self.evaluate(records)

    def test_partial_qualification_cannot_be_relabelled_full(self):
        for index in range(4):
            for field,value in (('full_conditions_completed',1),('full_conditions_completed',False),
                                ('full_adoption',True),('minimum_ram','VERIFIED')):
                records = deepcopy(self.records);records[index][field] = value
                with self.subTest(index=index,field=field,value=value),self.assertRaises(ValueError): self.evaluate(records)

    def test_required_checkpoint_class_cannot_be_absent_or_stock(self):
        fixture = CandidateContracts();plan = fixture.plan()
        for change in ('missing','stock','duplicate'):
            raw = fixture.origin_text(plan)
            marker = next(line for line in raw.splitlines() if line.startswith('tlc2.tool.ModelChecker source: '))
            if change == 'missing': raw = raw.replace(marker,'')
            if change == 'stock': raw = raw.replace(marker,'tlc2.tool.ModelChecker source: file:/stock.jar')
            if change == 'duplicate': raw += '\n'+marker
            with self.subTest(change=change),self.assertRaises(ValueError): k.class_origins(raw,plan,require_tableau=True)

    def test_graph_and_global_must_be_original_jar(self):
        fixture = CandidateContracts();plan = fixture.plan()
        for name in ('tlc2.TLCGlobals','tlc2.tool.liveness.GraphNode'):
            for change in ('missing','foreign','duplicate'):
                raw = fixture.origin_text(plan)
                marker = next(line for line in raw.splitlines() if line.startswith(name+' source: '))
                if change == 'missing': raw = raw.replace(marker,'')
                if change == 'foreign': raw = raw.replace(marker,name+' source: file:/foreign.jar')
                if change == 'duplicate': raw += '\n'+marker
                with self.subTest(name=name,change=change),self.assertRaises(ValueError): k.class_origins(raw,plan,require_tableau=True)

    def test_executed_r9_sources_and_policy_remain_immutable(self):
        path = k.c.DESKTOP/'IDXFULL_8fb2b45df6f3/contract.json'
        self.assertEqual(k.sha(path),'d343ff3c537576cf0b81a2a33879db8dc452a9ffd2cd114cbabd37ed0c5512fc')
        prior = k.c.read(path)
        self.assertEqual(prior['policy'],k.POLICY)
        self.assertEqual(prior['cases'],k.CASES)
        self.assertEqual(prior['actions'],k.ACTIONS)
        for path,digest in prior['source_pins'].items(): self.assertEqual(k.sha(path),digest)

    def test_checkpoint_revision_keeps_all_unchanged_runner_bytes(self):
        old = k.CODE.with_name('candidate_rehash_r9')
        for name in ('run_rehash.py','audit_rehash.py'):
            self.assertEqual((k.CODE/name).read_bytes(),(old/name).read_bytes())
        self.assertEqual(sampling_gc_delta_removed((k.CODE/'rehash_memory_capture.py').read_bytes()),
                         (old/'rehash_memory_capture.py').read_bytes())
        for name in ('prepare_rehash.py','invoke-rehash.ps1'):
            expected = (old/name).read_bytes().replace(
                b'sfl-experimental-rehash-full-v1',b'sfl-experimental-checkpoint-full-v1')
            if name == 'prepare_rehash.py':
                self.assertEqual(expected.count(b"test_result['tests'] >= 47"),1)
                expected = expected.replace(b"test_result['tests'] >= 47",
                    b"type(test_result['tests']) is int and test_result['tests'] >= 98")
            self.assertEqual((k.CODE/name).read_bytes(),expected)

    def test_original_r9_contract_rejected_before_profile_gate(self):
        path = k.c.DESKTOP/'IDXFULL_8fb2b45df6f3/contract.json'
        with patch.object(k.p,'check',side_effect=AssertionError('PROFILE_MUST_NOT_OPEN')):
            with self.assertRaises(ValueError): k.check(path,k.sha(path))

    def test_preparation_rejects_old_or_incomplete_tool_test_coverage(self):
        import prepare_rehash
        sources = {str(k.CODE/name):k.sha(k.CODE/name) for name in k.SOURCES}
        result = dict(status='REHASH_TOOL_TESTS_ONLY',tests=98,failures=0,errors=0,skipped=0,
                      exit_code=0,source_sha256=sources)
        changes = [('tests',97),('tests',98.0),('tests',True),('failures',1),('errors',1),('skipped',1),('exit_code',1)]
        for field,value in changes:
            bad = dict(result,**{field:value})
            with self.subTest(field=field,value=value),patch.object(k.c,'read',return_value=bad), \
                 patch.object(k.p,'check',side_effect=AssertionError('PROFILE_MUST_NOT_OPEN')):
                with self.assertRaisesRegex(ValueError,'Final candidate tool tests missing'):
                    prepare_rehash.prepare(Path('UNEXECUTED'))

    def test_preparation_accepts_only_the_current_tool_source_binding(self):
        import prepare_rehash
        sources = {str(k.CODE/name):k.sha(k.CODE/name) for name in k.SOURCES}
        result = dict(status='REHASH_TOOL_TESTS_ONLY',tests=98,failures=0,errors=0,skipped=0,
                      exit_code=0,source_sha256=sources)
        with patch.object(k.c,'read',return_value=result), \
             patch.object(k.p,'check',side_effect=RuntimeError('TEST_GATE_ACCEPTED_NO_PREPARATION')):
            with self.assertRaisesRegex(RuntimeError,'TEST_GATE_ACCEPTED_NO_PREPARATION'):
                prepare_rehash.prepare(Path('UNEXECUTED'))
        result['source_sha256'][str(k.CODE/'rehash_contract.py')] = '0'*64
        with patch.object(k.c,'read',return_value=result), \
             patch.object(k.p,'check',side_effect=AssertionError('PROFILE_MUST_NOT_OPEN')):
            with self.assertRaisesRegex(ValueError,'Final candidate tool tests missing'):
                prepare_rehash.prepare(Path('UNEXECUTED'))

if __name__ == '__main__':
    unittest.main()
