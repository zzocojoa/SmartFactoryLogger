from copy import deepcopy
from contextlib import ExitStack
import ast
import hashlib
from pathlib import Path, PureWindowsPath
import re
import tempfile
from types import SimpleNamespace
import unittest
from unittest.mock import patch

import rehash_postcheck as p

DESKTOP = p.win_path(p.DESKTOP)


def fixture(action):
    plan = dict(source_pins={p.COLLECTOR:'a'*64},works=dict(shipped=str(p.DESKTOP/'IDXSHIP_TEST'),pair=str(p.DESKTOP/'IDXDIRECT_TEST')),
                lifecycle_work=str(p.DESKTOP/'TPAIR_LIFE_TEST'))
    names = ['shipped-small3'] if action == 'shipped' else p.PROPERTIES
    stages = []
    for index,name in enumerate(['flags','sizing',*names]):
        if name == 'flags':
            observed = dict(p.FLAGS)
        elif name == 'sizing':
            observed = dict(p.SIZING)
        else:
            distinct = 36202260 if action == 'shipped' else 66449979
            observed = [distinct+10,distinct,0]
        stages.append(dict(name=name,actual_exit=0,observed=observed,pid=100+index,created_filetime=1000+index,
            memory_samples=2,requery_count=0,peak_resident_bytes=2*1024**3,peak_commit_bytes=3*1024**3))
    work = plan['works'][action]
    evidence = {str(PureWindowsPath(work)/name):'b'*64 for name in ('candidate-result.json','outer-owned-job-result.json',
        'stable-startup-result.json','paging-baseline.json','readiness-0.json','readiness-1.json','readiness-2.json')}
    for name in ['flags','sizing',*names]:
        for filename in ('command.json','execution-result.json','owned-process.json','stdout-stderr.log',
            'terminal-resource.json','terminal-owned-memory.json','final-held-memory.json','memory-observation-ledger.jsonl'):
            evidence[str(PureWindowsPath(work)/name/filename)] = 'b'*64
        if name != 'flags':
            evidence[str(PureWindowsPath(work)/name/'classload.log')] = 'b'*64
        for side in ('before','after'):
            evidence[str(PureWindowsPath(work)/(name+'-closure-'+side+'.json'))] = 'b'*64
        evidence[str(PureWindowsPath(work)/(name+'-evidence-inventory.json'))] = 'b'*64
    for filename in ('lifecycle-result.json','abandon/before-abandon.json','abandon/after-abandon.json',
                     'normal/result.json','nonzero/result.json','deadline/result.json','descendant/result.json'):
        evidence[str(PureWindowsPath(plan['lifecycle_work'])/filename)] = 'b'*64
    value = dict(status='CANDIDATE_NATIVE_CONDITIONS_VERIFIED_REQUIRES_SOURCE_POSTCHECK',action=action,
        work=work,contract_sha256='c'*64,consumer_sha256='a'*64,full_conditions_completed=1,final_owned_active=0,
        per_phase_closure_guard=True,whole_task_or_product_pass=False,minimum_ram='NOT_VERIFIED',
        linux_source_postcheck='NOT_EVALUATED',current_source_commit_binding='NOT_EVALUATED',stages=stages,
        evidence_sha256=evidence)
    return value,plan


class TerminalRequirements(unittest.TestCase):
    def test_synthetic_terminal_receipt_shape_only(self):
        for action in ('shipped','pair'):
            value,plan = fixture(action)
            expected = [36202260] if action == 'shipped' else [66449979,66449979]
            self.assertEqual(p.terminal_receipt(value,action,plan,'c'*64),expected)

    def test_bounded_fixture_is_never_a_large_condition(self):
        value,plan = fixture('shipped')
        value['action'] = 'fixture'
        with self.assertRaises(ValueError):
            p.terminal_receipt(value,'shipped',plan,'c'*64)

    def test_unknown_action_is_rejected(self):
        value,plan = fixture('shipped')
        with self.assertRaises(ValueError):
            p.terminal_receipt(value,'fixture',plan,'c'*64)

    def test_missing_or_duplicate_or_reordered_pair_stage_is_rejected(self):
        value,plan = fixture('pair')
        for stages in (value['stages'][:-1],value['stages']+[value['stages'][-1]],list(reversed(value['stages']))):
            with self.subTest(names=[row['name'] for row in stages]), self.assertRaises(ValueError):
                p.terminal_receipt(dict(value,stages=stages),'pair',plan,'c'*64)

    def test_any_nonzero_actual_exit_is_rejected(self):
        source,plan = fixture('pair')
        for index in range(len(source['stages'])):
            with self.subTest(stage=index), self.assertRaises(ValueError):
                value = deepcopy(source)
                value['stages'][index]['actual_exit'] = 3
                p.terminal_receipt(value,'pair',plan,'c'*64)

    def test_unknown_or_unverified_status_and_binding_are_rejected(self):
        source,plan = fixture('shipped')
        for key,replacement in [('status','RUNNING'),('contract_sha256','0'*64),('consumer_sha256','0'*64),
            ('work','C:\\FOREIGN'),('full_conditions_completed',0),('final_owned_active',1),
            ('per_phase_closure_guard',False),('whole_task_or_product_pass',True),('minimum_ram','PASS'),
            ('linux_source_postcheck','PASS'),('current_source_commit_binding','PASS')]:
            with self.subTest(field=key), self.assertRaises(ValueError):
                p.terminal_receipt(dict(source,**{key:replacement}),'shipped',plan,'c'*64)

    def test_boolean_count_or_exit_is_not_integer_evidence(self):
        source,plan = fixture('shipped')
        with self.assertRaises(ValueError):
            p.terminal_receipt(dict(source,full_conditions_completed=True),'shipped',plan,'c'*64)
        source['stages'][0]['actual_exit'] = False
        with self.assertRaises(ValueError):
            p.terminal_receipt(source,'shipped',plan,'c'*64)

    def test_full_pair_cannot_reuse_one_java_process(self):
        value,plan = fixture('pair')
        value['stages'][-1]['pid'] = value['stages'][-2]['pid']
        value['stages'][-1]['created_filetime'] = value['stages'][-2]['created_filetime']
        with self.assertRaises(ValueError):
            p.terminal_receipt(value,'pair',plan,'c'*64)

    def test_process_peak_or_missing_samples_are_rejected(self):
        source,plan = fixture('shipped')
        for field,replacement in [('peak_resident_bytes',9*1024**3),('peak_commit_bytes',9*1024**3),
            ('memory_samples',0),('requery_count',-1)]:
            with self.subTest(field=field), self.assertRaises(ValueError):
                value = deepcopy(source)
                value['stages'][-1][field] = replacement
                p.terminal_receipt(value,'shipped',plan,'c'*64)

    def test_original_pair_domain_must_match(self):
        value,plan = fixture('pair')
        value['stages'][-1]['observed'] = [70000001,70000000,0]
        with self.assertRaises(ValueError):
            p.terminal_receipt(value,'pair',plan,'c'*64)

    def test_shipped_and_direct_domains_are_not_interchangeable(self):
        value,plan = fixture('shipped')
        value['stages'][-1]['observed'] = [70000001,70000000,0]
        with self.assertRaises(ValueError):
            p.terminal_receipt(value,'shipped',plan,'c'*64)

    def test_partial_frontier_is_not_completion(self):
        with self.assertRaises(ValueError):
            p.condition_counts([100000000,90000000,1])

    def test_smaller_domain_or_boolean_counts_are_rejected(self):
        for counts in ([10000000,10000000,0],[True,True,False],[1,1,0],[-1,-1,0]):
            with self.subTest(counts=counts), self.assertRaises(ValueError):
                p.condition_counts(counts)

    def test_every_required_raw_file_is_mandatory(self):
        value,plan = fixture('shipped')
        source = dict(value['evidence_sha256'])
        for filename in source:
            with self.subTest(file=filename), self.assertRaises(ValueError):
                changed = dict(source)
                del changed[filename]
                p.terminal_receipt(dict(value,evidence_sha256=changed),'shipped',plan,'c'*64)

    def test_effective_jvm_profile_is_not_nominal_heap_guess(self):
        value,plan = fixture('shipped')
        value['stages'][0]['observed']['NewRatio'] = 63
        with self.assertRaises(ValueError):
            p.terminal_receipt(value,'shipped',plan,'c'*64)

    def test_fp_sizing_must_be_actual_qualified_value(self):
        value,plan = fixture('shipped')
        value['stages'][1]['observed']['derived_aggregate_max_table_count'] = 16777216
        with self.assertRaises(ValueError):
            p.terminal_receipt(value,'shipped',plan,'c'*64)


class FileAndPreparation(unittest.TestCase):
    def actual_plan(self):
        return p.read(p.win_path(p.DESKTOP/'IDXFULL_fa367976b49d/contract.json'))

    def test_actual_fixed_contract_matches_reviewed_policy(self):
        self.assertIsNone(p.fixed_contract(self.actual_plan()))

    def test_lowered_margin_or_expanded_budget_is_rejected(self):
        source = self.actual_plan()
        for field,replacement in [('runtime_margin_bytes',1024**3),('stage_seconds',86400),
                                  ('resident_cap_bytes',16*1024**3),('stable_samples',1)]:
            with self.subTest(field=field),self.assertRaises(ValueError):
                value = deepcopy(source)
                value['policy'][field] = replacement
                p.fixed_contract(value)

    def test_changed_original_model_or_property_is_rejected(self):
        source = self.actual_plan()
        for name in p.ORIGINAL_INPUTS:
            with self.subTest(input=name),self.assertRaises(ValueError):
                value = deepcopy(source)
                value['closed_trees']['inputs']['files'][name] = '0'*64
                p.fixed_contract(value)

    def test_streaming_sha_matches_library(self):
        with tempfile.TemporaryDirectory(prefix='IDXPOSTTEST_',dir=DESKTOP) as folder:
            root = Path(folder).resolve()
            self.assertEqual(root.parent,DESKTOP)
            data = b'x'*(1024*1024+7)
            target = root/'source.bin'
            target.write_bytes(data)
            self.assertEqual(p.sha(target),hashlib.sha256(data).hexdigest())

    def test_only_reviewed_absolute_drive_paths_are_mapped(self):
        for value in ('relative','D:\\unexpected','C:\\safe\\..\\outside','\\\\host\\share\\data'):
            with self.subTest(path=value), self.assertRaises(ValueError):
                p.win_path(value)

    def test_flags_type_is_preserved(self):
        self.assertFalse(p.typed_equal(dict(x=1),dict(x=True)))
        self.assertTrue(p.typed_equal(dict(x=True),dict(x=True)))

    def test_missing_candidate_hash_is_rejected_before_file_reads(self):
        with patch.object(p,'sha',side_effect=AssertionError('must not read')), self.assertRaises(ValueError):
            p.native_inputs(Path('UNEXECUTED'),None,{})

    def test_actual_bounded_receipt_cannot_open_old_linux_gate(self):
        contract = p.win_path(p.DESKTOP/'IDXFULL_fa367976b49d/contract.json')
        receipt = contract.parent/'fixture-readback.json'
        digest = p.sha(receipt)
        with self.assertRaisesRegex(ValueError,'Candidate terminal/collector'):
            p.native_inputs(contract,p.sha(contract),dict(shipped=(receipt,digest),pair=(receipt,digest)))

    def test_changed_contract_cannot_reuse_the_reviewed_digest(self):
        source = self.actual_plan()
        with tempfile.TemporaryDirectory(prefix='IDXPOSTCONTRACT_',dir=DESKTOP) as folder:
            root = Path(folder).resolve()
            self.assertEqual(root.parent,DESKTOP)
            target = root/'contract.json'
            for field,replacement in [('cases',{}),('source_snapshots',{}),('input_directory','C:\\UNREVIEWED')]:
                value = deepcopy(source)
                value[field] = replacement
                target.write_text(p.json.dumps(value),encoding='utf-8')
                with self.subTest(field=field),self.assertRaisesRegex(ValueError,'Consumed JSON differs'):
                    p.native_inputs(target,p.CONTRACT_SHA,{})

    def test_preparation_does_not_import_or_run_approval_gate(self):
        with patch.dict('sys.modules',dict(approval_gates=None)):
            _reference,old = p.load_reference()
            package,hashes = old.preparation()
        self.assertTrue(package.is_dir())
        self.assertEqual(set(hashes),{'runtime_common.py','approval_gates.py','observe_fds.py','identity-manifest.json'})


class RawHandoff(unittest.TestCase):
    def case(self,name):
        plan = p.read(p.win_path(p.DESKTOP/'IDXFULL_fa367976b49d/contract.json'))
        return plan['cases'][name]

    def log(self,name):
        case = self.case(name)
        distinct = 36202260 if name == 'shipped-small3' else 66449979
        temporal = ('Checking 2 branches of temporal properties' if name == 'shipped-small3' else 'Checking temporal properties')
        temporal += ' for the complete state space with '+str(72404520 if name == 'shipped-small3' else distinct)+' total distinct states at 00:00:00'
        return '\n'.join(['Running breadth-first search Model-Checking with fp '+str(case['fp'])+' and seed '+case['seed']+' with 8 workers [pid: 123]',
            'Implied-temporal checking--satisfiability problem has '+str(case['branches'])+' branches.',
            'Finished computing initial states: 1 distinct state generated.',temporal,
            'Finished checking temporal properties in 0s','Model checking completed. No error has been found.',
            str(distinct+10)+' states generated, '+str(distinct)+' distinct states found, 0 states left on queue.']),[distinct+10,distinct,0]

    def test_raw_model_completion_shape_only(self):
        for name in ('shipped-small3',*p.PROPERTIES):
            raw,counts = self.log(name)
            self.assertIsNone(p.case_log(raw,name,123,counts,self.case(name)))

    def test_partial_or_wrong_complete_graph_is_rejected(self):
        for name in ('shipped-small3',*p.PROPERTIES):
            source,counts = self.log(name)
            for before,after in [('0 states left','1 states left'),('Finished checking temporal properties','MISSING'),
                ('[pid: 123]','[pid: 9]'),('fp '+str(self.case(name)['fp']),'fp '+str(self.case(name)['fp'])+'0'),
                (str(72404520 if name == 'shipped-small3' else counts[1])+' total distinct','0 total distinct')]:
                with self.subTest(case=name,field=before),self.assertRaises(ValueError):
                    p.case_log(source.replace(before,after),name,123,counts,self.case(name))

    def test_raw_failure_even_with_success_text_is_rejected(self):
        raw,counts = self.log('shipped-small3')
        for error in ('java.io.IOException','java.io.EOFException','OutOfMemoryError','SFL_TABLEAU_STORAGE_FATAL','Error: planted'):
            with self.subTest(error=error),self.assertRaises(ValueError):
                p.case_log(raw+'\n'+error,'shipped-small3',123,counts,self.case('shipped-small3'))

    def actual_configuration(self):
        contract = p.win_path(p.DESKTOP/'IDXFULL_fa367976b49d/contract.json')
        plan = p.read(contract)
        old = p.read(p.win_path(p.MANIFEST))
        value = p.read(contract.parent/'fixture-readback.json')
        value['stages'] = value['stages'][:2]
        return value,plan,old

    def test_actual_completed_flags_and_sizing_only_handoff(self):
        value,plan,old = self.actual_configuration()
        self.assertIsNone(p.raw_handoff(value,plan,old))

    def test_actual_native_metadata_mismatch_is_rejected(self):
        value,plan,old = self.actual_configuration()
        original = p.read
        folder = p.win_path(PureWindowsPath(value['work'])/'flags')
        for filename,keys,replacement in [('execution-result.json',('actual_java_exit',),3),
            ('execution-result.json',('reason',),'RESOURCE_FAILURE'),('command.json',('argv',0),'FOREIGN_JAVA'),
            ('owned-process.json',('created_filetime',),1),('terminal-resource.json',('terminal_counter_utc_coverage_confirmed',),False),
            ('final-held-memory.json',('memory','peak_commit_bytes'),1)]:
            with self.subTest(file=filename,field=keys):
                def altered(path):
                    data = original(path)
                    if Path(path) == folder/filename:
                        data = deepcopy(data)
                        target = data
                        for key in keys[:-1]:
                            target = target[key]
                        target[keys[-1]] = replacement
                    return data
                with patch.object(p,'read',altered),self.assertRaises(ValueError):
                    p.raw_handoff(value,plan,old)

    def test_actual_flags_raw_disagreement_is_rejected(self):
        value,plan,old = self.actual_configuration()
        target = p.win_path(PureWindowsPath(value['work'])/'flags/stdout-stderr.log')
        original = Path.read_text
        def altered(path,*args,**kwargs):
            raw = original(path,*args,**kwargs)
            return re.sub(r'(?m)^(\s*\w+\s+ExitOnOutOfMemoryError\s+=\s+)true',r'\1false',raw) if path == target else raw
        with patch.object(Path,'read_text',altered),self.assertRaises(ValueError):
            p.raw_handoff(value,plan,old)


class FinalGateBoundary(unittest.TestCase):
    def exercise(self,late=None,mutate=False):
        # A simulated Linux body: no actual WSL, protected-source or FD gate.
        with tempfile.TemporaryDirectory(prefix='IDXPOSTBOUND_',dir=DESKTOP) as folder:
            root = Path(folder).resolve()
            self.assertEqual(root.parent,DESKTOP)
            work,package = root/'work',root/'package'
            work.mkdir()
            package.mkdir()
            (package/'identity-manifest.json').write_text('{}',encoding='utf-8')
            reference_path,old_path = root/'reference.py',root/'old.py'
            reference_path.write_text('# reference',encoding='utf-8')
            old_path.write_text('# old',encoding='utf-8')
            receipt = root/'native.json'
            receipt.write_text('original',encoding='utf-8')
            expected_receipt = p.sha(receipt)
            output = work/'postcheck.json'
            plan = dict(works=dict(pair=str(work)))
            clock,events = dict(now=0,preparations=0,driver_hashes=0),[]
            actual_sha,actual_text = p.sha,Path.read_text
            reference = SimpleNamespace(OLD='C:\\REVIEWED_TEST_OLD.py',OLD_SHA=p.sha(old_path))

            def preparation():
                clock['preparations'] += 1
                if late == 'helper' and clock['preparations'] == 2:
                    clock['now'] += 121
                return package,dict(reviewed='same')

            old = SimpleNamespace(preparation=preparation,PREP_SHA='a'*64)

            def identity(_snapshot):
                events.append('identity')
                clock['now'] += 1

            def binding(_snapshot):
                events.append('binding')
                clock['now'] += 1
                return dict(reviewed=True)

            def fd(filename):
                events.append('fd')
                clock['now'] += 1
                filename.write_text('{}',encoding='utf-8')
                if mutate:
                    receipt.write_text('CHANGED',encoding='utf-8')

            gates = SimpleNamespace(__file__=str(package/'approval_gates.py'),
                protected_identity=identity,original_source_binding=binding,fd_gate=fd)

            def inputs(_contract,_digest,_receipts):
                events.append('native')
                if (late == 'preflight' and events.count('native') == 1
                        or late == 'seal' and events.count('native') == 2):
                    clock['now'] += p.EVIDENCE_SECONDS
                p.require(actual_sha(receipt) == expected_receipt,'Native evidence changed during gates')
                return plan,dict(shipped=dict(reviewed=True),pair=dict(reviewed=True))

            def win_path(value):
                name = str(PureWindowsPath(value))
                mapping = {str(PureWindowsPath(work)):work,str(p.REFERENCE):reference_path,reference.OLD:old_path}
                return mapping[name]

            def hashed(filename):
                path = Path(filename)
                if path == Path(p.__file__):
                    clock['driver_hashes'] += 1
                    if late == 'driver' and clock['driver_hashes'] == 2:
                        clock['now'] += 121
                    if (late == 'driver-change' and clock['driver_hashes'] == 2
                            or late == 'seal-driver-change' and clock['driver_hashes'] == 3):
                        return '0'*64
                if late == 'fd-hash' and path.name.endswith('-fd.json'):
                    clock['now'] += 121
                return actual_sha(path)

            def text(path,*args,**kwargs):
                return 'microsoft test fixture' if path == Path('/proc/sys/kernel/osrelease') else actual_text(path,*args,**kwargs)

            with ExitStack() as patches:
                patches.enter_context(patch.object(p,'os',SimpleNamespace(name='posix')))
                patches.enter_context(patch.object(p,'time',SimpleNamespace(monotonic=lambda:clock['now'])))
                patches.enter_context(patch.object(p,'native_inputs',inputs))
                patches.enter_context(patch.object(p,'win_path',win_path))
                patches.enter_context(patch.object(p,'load_reference',return_value=(reference,old)))
                patches.enter_context(patch.object(p,'REFERENCE_SHA',actual_sha(reference_path)))
                patches.enter_context(patch.object(p,'sha',hashed))
                patches.enter_context(patch.object(Path,'read_text',text))
                patches.enter_context(patch.dict('sys.modules',dict(approval_gates=gates)))
                patches.enter_context(patch.object(p.sys,'path',list(p.sys.path)))
                try:
                    result = p.run(root/'contract.json','a'*64,
                        dict(shipped=(receipt,expected_receipt),pair=(receipt,expected_receipt)),output)
                except ValueError:
                    self.assertFalse(output.exists(),'Rejected execution must not publish COMPLETE')
                    raise
                self.assertTrue(output.is_file())
                return result,events

    def test_simulated_gate_order_and_final_evidence_seal(self):
        value,events = self.exercise()
        self.assertEqual(events,['native','identity','binding','fd','identity','native'])
        self.assertEqual(value['elapsed_seconds'],4)
        self.assertEqual(value['evidence_preflight_elapsed_seconds'],0)
        self.assertEqual(value['evidence_seal_elapsed_seconds'],0)
        self.assertTrue(value['native_evidence_revalidated_after_gates'])
        self.assertFalse(value['whole_task_or_product_pass'])
        self.assertEqual(value['current_source_commit_binding'],'NOT_EVALUATED')

    def test_final_helper_time_overrun_cannot_publish_complete(self):
        with self.assertRaisesRegex(ValueError,'budget exhausted'):
            self.exercise(late='helper')

    def test_final_driver_hash_time_overrun_cannot_publish_complete(self):
        with self.assertRaisesRegex(ValueError,'budget exhausted'):
            self.exercise(late='driver')

    def test_final_fd_hash_time_overrun_cannot_publish_complete(self):
        with self.assertRaisesRegex(ValueError,'budget exhausted'):
            self.exercise(late='fd-hash')

    def test_native_evidence_change_during_gates_is_rejected(self):
        with self.assertRaisesRegex(ValueError,'Native evidence changed during gates'):
            self.exercise(mutate=True)

    def test_unreviewed_contract_is_rejected_before_reading_it(self):
        with patch.object(p,'sha',side_effect=AssertionError('unreviewed input must not be read')):
            with self.assertRaisesRegex(ValueError,'reviewed candidate contract'):
                p.native_inputs(Path('UNREVIEWED'),'0'*64,{})

    def test_preflight_time_overrun_cannot_publish_complete(self):
        with self.assertRaisesRegex(ValueError,'preflight budget exhausted'):
            self.exercise(late='preflight')

    def test_final_evidence_seal_time_overrun_cannot_publish_complete(self):
        with self.assertRaisesRegex(ValueError,'seal budget exhausted'):
            self.exercise(late='seal')

    def test_driver_change_during_gates_is_rejected(self):
        with self.assertRaisesRegex(ValueError,'Postcheck driver changed during gates'):
            self.exercise(late='driver-change')

    def test_driver_change_during_seal_is_rejected(self):
        with self.assertRaisesRegex(ValueError,'Postcheck driver or FD record changed'):
            self.exercise(late='seal-driver-change')


class RehashBinding(unittest.TestCase):
    def actual(self):
        contract = p.win_path(p.DESKTOP/'IDXFULL_fa367976b49d/contract.json')
        plan = p.read_verified_json(contract,p.CONTRACT_SHA)
        value = p.read_verified_json(contract.parent/'fixture-readback.json',p.FIXTURE_SHA)
        return value,plan,p.read(p.win_path(p.MANIFEST))

    def test_actual_composed21_qualification_metadata_only(self):
        _value,plan,_old = self.actual()
        self.assertIsNone(p.qualified_overlay(plan))

    def test_missing_qualification_reference_is_rejected(self):
        _value,plan,_old = self.actual()
        del plan['checker_qualification_refs'][str(p.Q2/'qualify-readback.json')]
        with self.assertRaisesRegex(ValueError,'Exact21 qualification references'):
            p.qualified_overlay(plan)

    def test_missing_qualification_raw_entry_is_rejected(self):
        _value,plan,_old = self.actual()
        del plan['qualification_raw_pins'][next(iter(plan['qualification_raw_pins']))]
        with self.assertRaisesRegex(ValueError,'Exact historical and checkpoint raw closure'):
            p.qualified_overlay(plan)

    def test_old_or_mixed_overlay_is_rejected(self):
        _value,plan,_old = self.actual()
        tree = plan['closed_trees']['overlay']['files']
        tree[next(iter(tree))] = '0'*64
        with self.assertRaisesRegex(ValueError,'Actual old20 plus exact checkpoint class'):
            p.qualified_overlay(plan)

    def test_wrong_compile_receipt_link_is_rejected(self):
        _value,plan,_old = self.actual()
        target = p.win_path(p.Q2/'qualify-readback.json')
        with patch.object(p,'read_verified_json',self.altered_read(target,lambda v:v.update(compiled_receipt_sha256='0'*64))):
            with self.assertRaisesRegex(ValueError,'Qualified compiled/native/small overlay'):
                p.qualified_overlay(plan)

    def test_consumed_json_must_match_pinned_bytes(self):
        with tempfile.TemporaryDirectory(prefix='IDXPOSTJSON_',dir=DESKTOP) as folder:
            path = Path(folder)/'input.json'
            path.write_text('{"value":1}',encoding='utf-8')
            digest = p.sha(path)
            self.assertEqual(p.read_verified_json(path,digest),dict(value=1))
            path.write_text('{"value":2}',encoding='utf-8')
            with self.assertRaisesRegex(ValueError,'Consumed JSON differs'):
                p.read_verified_json(path,digest)

    def test_actual_fixture_inventory_handoff_only_not_full_admission(self):
        value,plan,_old = self.actual()
        self.assertIsNone(p.complete_inventories(value,plan))
        self.assertEqual(value['full_conditions_completed'],0)
        with self.assertRaises(ValueError):
            p.terminal_receipt(value,'shipped',plan,p.CONTRACT_SHA)

    def test_missing_index_member_from_receipt_is_rejected(self):
        value,plan,_old = self.actual()
        inventory = p.read(p.win_path(PureWindowsPath(value['work'])/'fixture-evidence-inventory.json'))
        relative = next(name for name in inventory['files'] if name.replace('\\','/').startswith('index-fixture/'))
        del value['evidence_sha256'][str(PureWindowsPath(value['work'])/relative)]
        with self.assertRaisesRegex(ValueError,'Native inventory/receipt hash'):
            p.complete_inventories(value,plan)

    def test_missing_abandon_after_evidence_is_rejected(self):
        value,plan,_old = self.actual()
        del value['evidence_sha256'][str(PureWindowsPath(plan['lifecycle_work'])/'abandon/after-abandon.json')]
        with self.assertRaises((KeyError,ValueError)):
            p.complete_inventories(value,plan)

    def test_inventory_path_escape_is_rejected(self):
        value,plan,_old = self.actual()
        target = p.win_path(PureWindowsPath(value['work'])/'flags-evidence-inventory.json')
        for name in ('../outside.bin','C:/outside.bin','//server/share/outside.bin'):
            def change(inventory):
                inventory['files'][name] = 'a'*64
            with self.subTest(path=name),patch.object(p,'read_verified_json',self.altered_read(target,change)):
                with self.assertRaisesRegex(ValueError,'Relative native inventory path'):
                    p.complete_inventories(value,plan)

    def test_duplicate_normalized_inventory_path_is_rejected(self):
        value,plan,_old = self.actual()
        target = p.win_path(PureWindowsPath(value['work'])/'flags-evidence-inventory.json')
        def change(inventory):
            name = next(iter(inventory['files']))
            alias = name.replace('\\','/') if '\\' in name else name.replace('/','\\')
            self.assertNotEqual(name,alias)
            inventory['files'][alias] = inventory['files'][name]
        with patch.object(p,'read_verified_json',self.altered_read(target,change)):
            with self.assertRaisesRegex(ValueError,'Duplicate normalized native inventory path'):
                p.complete_inventories(value,plan)

    def test_inventory_entry_for_other_stage_is_rejected(self):
        value,plan,_old = self.actual()
        target = p.win_path(PureWindowsPath(value['work'])/'flags-evidence-inventory.json')
        name = 'sizing/command.json'
        digest = value['evidence_sha256'][str(PureWindowsPath(value['work'])/name)]
        def change(inventory):
            inventory['files'][name] = digest
        with patch.object(p,'read_verified_json',self.altered_read(target,change)):
            with self.assertRaisesRegex(ValueError,'Complete native stage/index inventory'):
                p.complete_inventories(value,plan)

    def check_actual_inventory_set_mismatch(self, extra):
        # Only disposable test files are changed; preserved native raw is untouched.
        with tempfile.TemporaryDirectory(prefix='IDXPOSTINV_',dir=DESKTOP) as folder:
            root = Path(folder)
            stage = root/'flags'
            stage.mkdir()
            (stage/'a.bin').write_bytes(b'a')
            expected = {'flags/a.bin':p.sha(stage/'a.bin')}
            if extra:
                (stage/'b.bin').write_bytes(b'b')
            else:
                expected['flags/b.bin'] = hashlib.sha256(b'b').hexdigest()
            inventory = root/'flags-evidence-inventory.json'
            inventory.write_text(p.json.dumps(dict(files=expected)),encoding='utf-8')
            evidence = {str(PureWindowsPath(root)/name):digest for name,digest in expected.items()}
            evidence[str(PureWindowsPath(inventory))] = p.sha(inventory)
            value = dict(work=str(PureWindowsPath(root)),stages=[dict(name='flags')],evidence_sha256=evidence)
            with self.assertRaisesRegex(ValueError,'Complete native stage/index inventory'):
                p.complete_inventories(value,{})

    def test_extra_actual_stage_file_is_rejected(self):
        self.check_actual_inventory_set_mismatch(extra=True)

    def test_missing_actual_stage_file_is_rejected(self):
        self.check_actual_inventory_set_mismatch(extra=False)

    def altered_read(self, target, alter):
        original = p.read_verified_json
        def reader(path,digest):
            value = original(path,digest)
            if Path(path) == target:
                value = deepcopy(value)
                alter(value)
            return value
        return reader

    def test_other_lifecycle_wrapper_is_rejected(self):
        value,plan,_old = self.actual()
        target = p.win_path(PureWindowsPath(plan['lifecycle_work'])/'lifecycle-result.json')
        with patch.object(p,'read_verified_json',self.altered_read(target,lambda v:v.update(wrapper_sha256='0'*64))):
            with self.assertRaisesRegex(ValueError,'Fresh R2 lifecycle'):
                p.complete_inventories(value,plan)

    def test_actual_fixture_direct_child_controller_handoff_only(self):
        value,plan,old = self.actual()
        self.assertIsNone(p.controller_handoff(value,plan,old))
        self.assertEqual(value['full_conditions_completed'],0)

    def test_actual_fixture_admission_bytes_and_raw_are_revalidated(self):
        value,plan,old = self.actual()
        actual = p.read_verified_json
        with patch.object(p,'read_verified_json',wraps=actual) as reader:
            self.assertIsNone(p.fixture_admission(plan,old))
        target = p.win_path(PureWindowsPath(plan['input_directory']).parent/'fixture-readback.json')
        reader.assert_any_call(target,p.FIXTURE_SHA)
        self.assertEqual(value['full_conditions_completed'],0)

    def test_fixture_admission_failure_or_wrong_work_is_rejected(self):
        _value,plan,old = self.actual()
        target = p.win_path(PureWindowsPath(plan['input_directory']).parent/'fixture-readback.json')
        with patch.object(p,'read_verified_json',self.altered_read(target,lambda v:v.update(work='C:\\FOREIGN'))):
            with self.assertRaisesRegex(ValueError,'Exact bounded fixture admission scope'):
                p.fixture_admission(plan,old)
        def missing(path,digest):
            if Path(path) == target:
                raise FileNotFoundError('PLANTED_MISSING_ADMISSION')
            return p.read(path)
        with patch.object(p,'read_verified_json',side_effect=missing):
            with self.assertRaisesRegex(FileNotFoundError,'PLANTED_MISSING_ADMISSION'):
                p.fixture_admission(plan,old)

    def test_foreign_direct_parent_is_rejected(self):
        value,plan,old = self.actual()
        target = p.win_path(PureWindowsPath(value['work'])/'candidate-result.json')
        def change(report):
            report['controller_identity']['parent']['pid'] += 1
        with patch.object(p,'read_verified_json',self.altered_read(target,change)):
            with self.assertRaisesRegex(ValueError,'Controller is not the held root'):
                p.controller_handoff(value,plan,old)

    def test_wrong_fixture_admission_is_rejected(self):
        value,plan,old = self.actual()
        target = p.win_path(PureWindowsPath(value['work'])/'candidate-result.json')
        with patch.object(p,'read_verified_json',self.altered_read(target,lambda v:v.update(qualification_sha256='0'*64))):
            with self.assertRaisesRegex(ValueError,'Bound controller report/qualification'):
                p.controller_handoff(value,plan,old)

    def test_stage_outside_controller_lifetime_is_rejected(self):
        value,plan,old = self.actual()
        target = p.win_path(PureWindowsPath(value['work'])/'flags/final-held-memory.json')
        def change(held):
            held['times']['exited'] = 2**63
        with patch.object(p,'read_verified_json',self.altered_read(target,change)):
            with self.assertRaisesRegex(ValueError,'Bound stages exceed sequential controller'):
                p.controller_handoff(value,plan,old)

    def test_original_linux_gate_sequence_and_budgets_remain_identical(self):
        new = Path(p.__file__).read_text(encoding='utf-8')
        old_path = Path(p.__file__).parent.parent/'temperature-candidate-postcheck/postcheck.py'
        old = old_path.read_text(encoding='utf-8-sig')
        def prefix(source):
            run = next(node for node in ast.parse(source).body if isinstance(node,ast.FunctionDef) and node.name == 'run')
            return ast.get_source_segment(source,run).split("    result = dict(schema=",1)[0]
        self.assertEqual(prefix(new),prefix(old))



class RestartBindingTests(unittest.TestCase):
    def test_previous_contract_is_rejected_before_source_gates(self):
        previous = p.win_path(p.DESKTOP/'IDXFULL_71bfa583a3b6/contract.json')
        with patch.object(p, 'load_reference', side_effect=AssertionError('ORIGINAL_GATES_MUST_NOT_OPEN')):
            with self.assertRaisesRegex(ValueError, 'Exact reviewed candidate contract required'):
                p.native_inputs(previous, '809c8f764a2a22dd2cb4af352ecc2f7e4530a3e8af6552ffe896378aca07af75', {})

    def test_previous_fixture_bytes_are_rejected(self):
        contract = p.win_path(p.DESKTOP/'IDXFULL_fa367976b49d/contract.json')
        plan = p.read_verified_json(contract, p.CONTRACT_SHA)
        previous = p.win_path(p.DESKTOP/'IDXFULL_71bfa583a3b6/fixture-readback.json')
        body = previous.read_bytes()
        self.assertEqual(hashlib.sha256(body).hexdigest(),
                         'f2b7bc4736cdea6987a69174fd4d9417eb81b8859f9f1d5c7fd0fba7d3b63eb2')
        with tempfile.TemporaryDirectory() as directory:
            target = Path(directory)/'previous-fixture.json'
            target.write_bytes(body)
            with patch.object(p, 'win_path', return_value=target):
                with self.assertRaisesRegex(ValueError, 'Consumed JSON differs from its bound bytes'):
                    p.fixture_admission(plan, None)


class TightQuotaPostcheckTests(unittest.TestCase):
    def test_exact_tight_peak_is_accepted_as_shape_only(self):
        value,plan = fixture('shipped')
        value['stages'][-1]['peak_resident_bytes'] = 11*1024**3//2
        value['stages'][-1]['peak_commit_bytes'] = 11*1024**3//2
        self.assertEqual(p.terminal_receipt(value,'shipped',plan,'c'*64),[36202260])

    def test_one_byte_above_tight_peak_is_rejected(self):
        for field in ('peak_resident_bytes','peak_commit_bytes'):
            value,plan = fixture('shipped')
            value['stages'][-1][field] = 11*1024**3//2+1
            with self.subTest(field=field),self.assertRaises(ValueError):
                p.terminal_receipt(value,'shipped',plan,'c'*64)

    def test_previous_resource_policy_cannot_be_adopted(self):
        actual = p.read_verified_json(p.win_path(p.DESKTOP/'IDXFULL_fa367976b49d/contract.json'),p.CONTRACT_SHA)
        previous = deepcopy(actual)
        previous['policy'].update(resident_cap_bytes=8*1024**3,private_commit_cap_bytes=8*1024**3,
            java_prelaunch_bytes=23*1024**3//2,body_startup_bytes=25*1024**3//2,
            stable_startup_bytes=25*1024**3//2+64*1024**2)
        with self.assertRaises(ValueError):
            p.fixed_contract(previous)


class SelectedCacheDependencies(unittest.TestCase):
    def actual_plan(self):
        return p.read_verified_json(p.win_path(p.DESKTOP/'IDXFULL_fa367976b49d/contract.json'),p.CONTRACT_SHA)

    def test_missing_selected_small_metadata_raw_is_rejected(self):
        plan = self.actual_plan()
        del plan['qualification_raw_pins'][str(p.SMALL/'seal-small-r2.py')]
        with self.assertRaisesRegex(ValueError,'Exact historical and checkpoint raw closure'):
            p.qualified_overlay(plan)

    def test_missing_selected_repository_source_binding_is_rejected(self):
        plan = self.actual_plan()
        del plan['dependency_pins'][str(p.REPO/'scripts/temperature-pair-verification/index-storage-reuse/BoundedIndexStorage.java')]
        with self.assertRaisesRegex(ValueError,'Historical component dependency'):
            p.qualified_overlay(plan)


class BufferReuseBinding(unittest.TestCase):
    def test_r4_contract_is_rejected_before_source_gates(self):
        previous = p.win_path(p.DESKTOP/'IDXFULL_9cf5e00755d4/contract.json')
        with patch.object(p, 'load_reference', side_effect=AssertionError('ORIGINAL_GATES_MUST_NOT_OPEN')):
            with self.assertRaisesRegex(ValueError, 'Exact reviewed candidate contract required'):
                p.native_inputs(previous, 'aed0c83064ad7ecfd4686f01fe6214706fd91b5e2cb64ec3059efa6cfa34aa37', {})

    def test_r4_fixture_cannot_substitute_for_reuse_fixture(self):
        previous = p.win_path(p.DESKTOP/'IDXFULL_9cf5e00755d4/fixture-readback.json')
        self.assertEqual(p.sha(previous), 'e9d7de1ade2f2995bffddeb48b8b8c660d8f9526e25c4b8c3c4845201d4757ab')
        self.assertNotEqual(p.sha(previous), p.FIXTURE_SHA)
        with self.assertRaisesRegex(ValueError, 'Consumed JSON differs from its bound bytes'):
            p.read_verified_json(previous, p.FIXTURE_SHA)


class StackFactoryBinding(unittest.TestCase):
    def actual_plan(self):
        return p.read_verified_json(p.win_path(p.DESKTOP/'IDXFULL_fa367976b49d/contract.json'),p.CONTRACT_SHA)

    def test_r5_contract_is_rejected_before_source_gates(self):
        previous = p.win_path(p.DESKTOP/'IDXFULL_1dfb7e3771af/contract.json')
        with patch.object(p, 'load_reference', side_effect=AssertionError('ORIGINAL_GATES_MUST_NOT_OPEN')):
            with self.assertRaisesRegex(ValueError, 'Exact reviewed candidate contract required'):
                p.native_inputs(previous, '894d37969f11635159f3a388c16793c17bef267421846cd4a612d49d2a285e5b', {})

    def test_r5_fixture_cannot_substitute_for_stack_fixture(self):
        previous = p.win_path(p.DESKTOP/'IDXFULL_1dfb7e3771af/fixture-readback.json')
        self.assertEqual(p.sha(previous), '72cd1bb45a9c228a5c2ed047260b787ec7b7aaa7b8230978d6ddbedc392baa96')
        self.assertNotEqual(p.sha(previous), p.FIXTURE_SHA)
        with self.assertRaisesRegex(ValueError, 'Consumed JSON differs from its bound bytes'):
            p.read_verified_json(previous, p.FIXTURE_SHA)

    def test_original19_without_factory_is_rejected(self):
        plan = self.actual_plan()
        compiled = p.read_verified_json(p.win_path(p.Q2/'compile-readback.json'),p.QUALIFICATION_REFS[p.Q2/'compile-readback.json'])
        plan['closed_trees']['overlay'] = compiled['class_trees']['overlay']
        with self.assertRaisesRegex(ValueError,'Actual old20 plus exact checkpoint class'):
            p.qualified_overlay(plan)

    def test_missing_factory_proof_reference_is_rejected(self):
        plan = self.actual_plan()
        del plan['checker_qualification_refs'][str(p.FACTORY_FORMAL)]
        with self.assertRaisesRegex(ValueError,'Exact21 qualification references'):
            p.qualified_overlay(plan)

    def test_missing_factory_proof_raw_is_rejected(self):
        plan = self.actual_plan()
        source = str(p.REPO/'lean/Model/StackFactoryBudget.lean')
        del plan['qualification_raw_pins'][source]
        with self.assertRaisesRegex(ValueError,'Exact historical and checkpoint raw closure'):
            p.qualified_overlay(plan)



class Heap4Binding(unittest.TestCase):
    def plan(self):
        return p.read_verified_json(p.win_path(p.DESKTOP/'IDXFULL_fa367976b49d/contract.json'),p.CONTRACT_SHA)

    def test_previous13g_contract_is_rejected_before_source_gates(self):
        previous = p.win_path(p.DESKTOP/'IDXFULL_14f238dd722d/contract.json')
        with patch.object(p,'load_reference',side_effect=AssertionError('GATES_MUST_NOT_OPEN')):
            with self.assertRaisesRegex(ValueError,'Exact reviewed candidate contract'):
                p.native_inputs(previous,'8138f696bb31efb8e1b55345c71d363f1932ebc162e4c27104e18905a166dc36',{})

    def test_previous13g_fixture_cannot_replace_current_fixture(self):
        previous = p.win_path(p.DESKTOP/'IDXFULL_14f238dd722d/fixture-readback.json')
        with self.assertRaisesRegex(ValueError,'Consumed JSON differs'):
            p.read_verified_json(previous,p.FIXTURE_SHA)

    def test_historical_profile_receipt_cannot_replace_new_binding(self):
        plan = self.plan()
        plan['profile_receipt_sha256'] = '6a4dc93ff3a1c22e7bfa5c8ef2939be8c9c163ffd176c34d2bf93c1023fcac5a'
        with self.assertRaises(ValueError):
            p.fixed_contract(plan)

    def test_missing_capped_configuration_reference_is_rejected(self):
        plan = self.plan()
        del plan['checker_qualification_refs'][str(p.CONFIG_ROOT/'qualify-readback.json')]
        with self.assertRaisesRegex(ValueError,'Exact21 qualification references'):
            p.qualified_overlay(plan)

    def test_computed_only_fp_capacity_cannot_replace_actual_construction(self):
        target = p.win_path(p.FP_ROOT/'qualify-readback.json')
        def change(value):
            value['stages'][1]['observed']['constructed']['fp_set_actually_constructed'] = False
        with patch.object(p,'read_verified_json',RehashBinding().altered_read(target,change)):
            with self.assertRaisesRegex(ValueError,'Actual FP capacity'):
                p.qualified_overlay(self.plan())

    def test_old_gate_scope_is_not_relabelled_as_a4g_execution(self):
        target = p.win_path(p.FP_ROOT/'gate-scope-review.json')
        def change(value):
            value['unchanged_small_model_scopes'][0]['heap'] = '4096m'
        with patch.object(p,'read_verified_json',RehashBinding().altered_read(target,change)):
            with self.assertRaisesRegex(ValueError,'Capped component or original-gate scope'):
                p.qualified_overlay(self.plan())

    def test_old_sizing_cannot_enter_terminal_gate(self):
        value,plan = fixture('shipped')
        value['stages'][1]['observed'].update(max_memory_bytes=13779861504,ratio=.05)
        with self.assertRaisesRegex(ValueError,'Qualified FP sizing'):
            p.terminal_receipt(value,'shipped',plan,'c'*64)

    def test_same_slots_do_not_allow_a_different_runtime_budget(self):
        value,plan = fixture('shipped')
        value['stages'][1]['observed']['nested_budget_bytes'] -= 1
        with self.assertRaisesRegex(ValueError,'Qualified FP sizing'):
            p.terminal_receipt(value,'shipped',plan,'c'*64)




class RepairedWrapperBinding(unittest.TestCase):
    def test_r7_six_hour_contract_is_rejected_before_source_gates(self):
        previous = p.win_path(p.DESKTOP/'IDXFULL_79bd8b16829b/contract.json')
        with patch.object(p,'load_reference',side_effect=AssertionError('GATES_MUST_NOT_OPEN')):
            with self.assertRaisesRegex(ValueError,'Exact reviewed candidate contract'):
                p.native_inputs(previous,'3cf6e10ba3c1aa8e8b955f0557165ea7985dbbf2b421e771a3c99fce8b2246a6',{})

    def test_rejected_r8_launch_cannot_substitute_for_repaired_contract(self):
        previous = p.win_path(p.DESKTOP/'IDXFULL_c4a16f373346/contract.json')
        with patch.object(p,'load_reference',side_effect=AssertionError('GATES_MUST_NOT_OPEN')):
            with self.assertRaisesRegex(ValueError,'Exact reviewed candidate contract'):
                p.native_inputs(previous,'e20af1e9287135dceb1a4d27273827c3b9558d15d99b6284c9247af6b85ef602',{})

    def test_original_shipped_parent_budget_is_rejected_under_new_contract(self):
        plan = p.read_verified_json(p.win_path(p.DESKTOP/'IDXFULL_fa367976b49d/contract.json'),p.CONTRACT_SHA)
        self.assertIsNone(p.fixed_contract(plan))
        plan['actions']['shipped']['parent_seconds'] = 22800
        with self.assertRaisesRegex(ValueError,'Original independent action budgets'):
            p.fixed_contract(plan)

    def test_previous_actual_fixture_bytes_cannot_admit_repaired_wrapper(self):
        previous = p.win_path(p.DESKTOP/'IDXFULL_c4a16f373346/fixture-readback.json')
        self.assertEqual(p.sha(previous),'e8f7abc7e9141ea8c8a2c1cc15a94cd6473864faf730c093994cdaab58166b66')
        with self.assertRaisesRegex(ValueError,'Consumed JSON differs'):
            p.read_verified_json(previous,p.FIXTURE_SHA)

class CheckpointRevisionBinding(unittest.TestCase):
    def actual(self):
        root = p.win_path(p.DESKTOP/'IDXFULL_fa367976b49d')
        return (p.read_verified_json(root/'contract.json',p.CONTRACT_SHA),
                p.read_verified_json(root/'fixture-readback.json',p.FIXTURE_SHA))

    def test_previous_r9_contract_cannot_enter_new_source_gate(self):
        previous = p.win_path(p.HISTORICAL_CONTRACT)
        with patch.object(p,'load_reference',side_effect=AssertionError('SOURCE_GATES_MUST_NOT_OPEN')):
            with self.assertRaisesRegex(ValueError,'Exact reviewed candidate contract'):
                p.native_inputs(previous,p.HISTORICAL_CONTRACT_SHA,{})

    def test_previous_r9_fixture_cannot_admit_new21(self):
        previous = p.win_path(p.HISTORICAL_CONTRACT.parent/'fixture-readback.json')
        self.assertEqual(p.sha(previous),'61425c687ac3211664c3d0980c0ab6825a85354b6059f5ece56d477d1ebc825c')
        with self.assertRaisesRegex(ValueError,'Consumed JSON differs'):
            p.read_verified_json(previous,p.FIXTURE_SHA)

    def test_missing_changed_or_extra_checkpoint_class_is_rejected(self):
        for change in ('missing','wrong','extra'):
            plan,_value = self.actual()
            files = plan['closed_trees']['overlay']['files']
            if change == 'missing': del files[p.CHECKPOINT_CLASS]
            if change == 'wrong': files[p.CHECKPOINT_CLASS] = '0'*64
            if change == 'extra': files['tlc2\\Unreviewed.class'] = '0'*64
            with self.subTest(change=change),self.assertRaisesRegex(ValueError,'Actual old20 plus exact checkpoint class'):
                p.qualified_overlay(plan)

    def test_missing_checkpoint_ref_or_raw_is_rejected(self):
        for change in ('reference','raw'):
            plan,_value = self.actual()
            if change == 'reference': del plan['checker_qualification_refs'][str(p.CHECKPOINT/'periodic-readback-r4.json')]
            else: del plan['qualification_raw_pins'][str(p.CHECKPOINT/'periodic-plan-r3.json')]
            with self.subTest(change=change),self.assertRaises(ValueError): p.qualified_overlay(plan)

    def test_candidate_actual_class_origins_are_required(self):
        plan,value = self.actual()
        log = p.win_path(PureWindowsPath(value['work'])/'fixture/classload.log').read_text()
        self.assertIsNone(p.actual_class_origins(log,plan))
        for name in ('tlc2.TLC','tlc2.TLCGlobals','tlc2.tool.liveness.GraphNode','tlc2.tool.ModelChecker',
                     'tlc2.tool.liveness.TableauNodePtrTable','tlc2.tool.liveness.TableauDiskGraph','tlc2.tool.liveness.LiveWorker'):
            marker = next(line for line in log.splitlines() if (' '+name+' source: ') in line)
            for change in ('missing','foreign','duplicate'):
                changed = log.replace(marker,'') if change == 'missing' else (
                    log.replace(marker,name+' source: file:/foreign.jar') if change == 'foreign' else log+'\n'+marker)
                with self.subTest(name=name,change=change),self.assertRaises(ValueError): p.actual_class_origins(changed,plan)

    def test_actual_new_fixture_model_handoff_only(self):
        plan,value = self.actual()
        old = p.read(p.win_path(p.MANIFEST))
        self.assertIsNone(p.raw_handoff(value,plan,old))

    def test_actual_fixture_requires_two_temporal_branches(self):
        plan,value = self.actual()
        row = next(item for item in value['stages'] if item['name'] == 'fixture')
        raw = p.win_path(PureWindowsPath(value['work'])/'fixture/stdout-stderr.log').read_text(encoding='utf-8')
        self.assertIn('Implied-temporal checking--satisfiability problem has 2 branches.',raw)
        changed = raw.replace('Implied-temporal checking--satisfiability problem has 2 branches.',
                              'Implied-temporal checking--satisfiability problem has 1 branches.',1)
        with self.assertRaisesRegex(ValueError,'Raw complete temporal result missing'):
            p.case_log(changed,'fixture',row['pid'],row['observed'],plan['cases']['fixture'])

    def test_actual_fixture_requires_doubled_complete_temporal_graph(self):
        plan,value = self.actual()
        row = next(item for item in value['stages'] if item['name'] == 'fixture')
        raw = p.win_path(PureWindowsPath(value['work'])/'fixture/stdout-stderr.log').read_text(encoding='utf-8')
        self.assertIn('with 11832 total distinct states',raw)
        changed = raw.replace('with 11832 total distinct states','with 5916 total distinct states',1)
        with self.assertRaisesRegex(ValueError,'Raw complete temporal graph differs'):
            p.case_log(changed,'fixture',row['pid'],row['observed'],plan['cases']['fixture'])

    def test_mislabelled_checkpoint_reuse_or_incomplete_graph_is_rejected(self):
        plan,_value = self.actual()
        original = p.read_verified_json
        targets = [(p.CHECKPOINT/'composed21-r1/readback.json','new21_historical_executions',61),
                   (p.CHECKPOINT/'composition-independent-r1.json','periodic_sha256','0'*64),
                   (p.CHECKPOINT/'periodic-readback-r4.json','exact_entire_model_argv',False),
                   (p.CHECKPOINT/'qualification-readback-r1.json','all_class_bytes_reconstructed',False)]
        for target,field,value in targets:
            def modified(path,digest):
                body = original(path,digest)
                if Path(path) == p.win_path(target): body = deepcopy(body);body[field] = value
                return body
            with self.subTest(target=str(target),field=field),patch.object(p,'read_verified_json',side_effect=modified):
                with self.assertRaises(ValueError): p.qualified_overlay(plan)

    def test_partial_checkpoint_qualification_cannot_claim_full(self):
        plan,_value = self.actual()
        original = p.read_verified_json
        for name in ('qualification-readback-r1.json','periodic-readback-r4.json','composed21-r1/readback.json','composition-independent-r1.json'):
            for field,value in (('full_conditions_completed',1),('full_adoption',True),('minimum_ram','VERIFIED')):
                def modified(path,digest):
                    body = original(path,digest)
                    if Path(path) == p.win_path(p.CHECKPOINT/name): body = deepcopy(body);body[field] = value
                    return body
                with self.subTest(name=name,field=field),patch.object(p,'read_verified_json',side_effect=modified):
                    with self.assertRaises(ValueError): p.qualified_overlay(plan)


if __name__ == '__main__':
    unittest.main()
