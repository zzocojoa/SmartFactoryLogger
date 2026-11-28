"""Tool-flow fixtures only: no full Java search or protected Linux gate runs.

The readback fixture uses copies of real small-run records, synthetic full
counts/argv/stable headroom and explicitly mocked resource acquisition/contract trust. It can
exercise the reader's composition but cannot establish actual full completion.
"""
import copy
import fnmatch
import hashlib
import json
from pathlib import Path
import sys
import tempfile
from types import SimpleNamespace
import unittest
from unittest.mock import patch

import audit_paired_full as audit
import full_contract as c
import postcheck_paired_sources as adapter

PROBE = c.DESKTOP/'TPAIR_PROBE_c6e5ec63737e'


class VirtualFull:
    def __init__(self):
        self.work=c.DESKTOP/'TPAIR_FULL_ffffffffffff'
        self.contract=c.PAIR/'full-r99/contract.json'
        self.digest='a'*64
        self.views={}
        self.original_read=c.read
        self.original_sha=c.sha
        self.original_text=Path.read_text
        self.original_glob=Path.glob
        self.old=c.read(c.NATIVE/'full-pins.json')
        self.native=c.load_native()
        self.pins=dict(source_pins={str(c.REPO/'scripts/temperature-pair-verification/invoke-paired-full.ps1'):'b'*64})
        self.views[self.contract]={ 'fixture_only':True }
        self.views[self.work/'paging-baseline.json']=c.read(PROBE/'paging-baseline.json')
        ready=dict(status='THREE_CONSECUTIVE_NATIVE_SAMPLES_ONE_CHILD_HANDOFF',wrapper_sha256='b'*64,
                   full_pins_sha256=c.OLD_SHA,paired_contract_sha256=self.digest,required_bytes=c.POLICY['stable_startup_bytes'],
                   consecutive_required=3,decision_budget_seconds=90,automatic_child_retries=0,
                   elapsed_seconds=2.1,samples=[dict(elapsed_seconds=i+0.1,available_bytes=24*c.GIB,consecutive=i+1) for i in range(3)])
        self.views[self.work/'stable-startup-result.json']=ready
        for i in range(3): self.views[self.work/f'readiness-{i}.json']=c.read(PROBE/'paging-baseline.json')
        self.views[self.work/'outer-owned-job-result.json']=c.read(PROBE/'outer-owned-job-result.json')
        cases=[]
        for name, original in zip(('sizing',*c.PROPERTIES), ('DrainTerminates-positive','CallerReturns-positive','DrainTerminates-negative')):
            source=PROBE/original;folder=self.work/name
            for path in source.rglob('*.json'):
                if path.parent.name=='states':continue
                self.views[folder/path.relative_to(source)]=c.read(path)
            identity=self.views[folder/'owned-process.json']
            argv=([self.old['java'],*c.sizing_arguments()] if name=='sizing'
                  else [self.old['java'],*c.java_arguments(self.old,self.work,self.contract,name)])
            identity['argv']=argv
            self.views[folder/'command.json']=dict(argv=argv,cwd=str(folder),automatic_retries=0)
            if name=='sizing':
                text=json.dumps(dict(derived_aggregate_max_table_count=33554432))
                self.views[self.work/'resource-configuration.json']=json.loads(text)
            else:
                raw=(PROBE/'DrainTerminates-positive/stdout-stderr.log').read_text(encoding='utf-8')
                source_pid=c.read(PROBE/'DrainTerminates-positive/owned-process.json')['pid']
                text=raw.replace('[pid: '+str(source_pid)+']','[pid: '+str(identity['pid'])+']')
                text=text.replace('17,637','99,999,999').replace('17637','99999999').replace('5,916','66,449,979').replace('5916','66449979')
            self.views[folder/'stdout-stderr.log']=text
            result=self.views[folder/'execution-result.json']
            result.update(actual_java_exit=0,reason=None,work=str(folder),log_sha256=hashlib.sha256(text.encode()).hexdigest())
            terminal=self.views[folder/'terminal-resource.json'];terminal['terminal_java_exit']=0
            for path,value in self.views.items():
                if path.parent==folder and path.name.startswith('owned-memory-'):
                    old_path=Path(value['resource_sample_path'])
                    value['resource_sample_path']=str(folder/'resource-samples'/old_path.name)
            if name!='sizing':
                self.views[self.work/(name+'-prelaunch.json')]=c.read(source/'prelaunch-resource.json')
                cases.append(dict(property=name,execution=copy.deepcopy(result),final_counts=c.full_log(text)))
        self.views[self.work/'paired-result.json']=dict(schema='sfl-temperature-paired-full-run-v1',
            status='TWO_FULL_OBLIGATIONS_COMPLETE_REQUIRES_ROOT_READBACK',scope='TWO_FULL_ORIGINAL_OBLIGATIONS_NATIVE_ONLY',
            contract_path=str(self.contract),contract_sha256=self.digest,old_full_manifest_sha256=c.OLD_SHA,
            checkpoint_recovery=False,automatic_retries=0,errors=[],elapsed_seconds=7,cases=cases)

    def read(self,path):
        if path in self.views:return copy.deepcopy(self.views[path])
        if str(path).startswith(str(self.work)):raise FileNotFoundError(str(path))
        return self.original_read(path)

    def sha(self,path):
        path=Path(path)
        if path in self.views:
            value=self.views[path]
            return hashlib.sha256((value if type(value) is str else json.dumps(value)).encode()).hexdigest()
        return self.original_sha(path)

    def text(self,path,*args,**kwargs):
        return self.views[path] if path in self.views else self.original_text(path,*args,**kwargs)

    def glob(self,path,pattern):
        if str(path).startswith(str(self.work)):
            return iter(p for p in self.views if p.parent==path and fnmatch.fnmatch(p.name,pattern))
        return self.original_glob(path,pattern)

    def execute(self,resource_failure=False,storage_failure=False):
        # Only acquisition/trust boundaries are mocked. Existing shape, peak,
        # terminal UTC coverage, identity and composition checks still execute.
        with patch.object(c,'check_contract',return_value=(self.pins,self.old)), \
             patch.object(c,'check_lifecycle',return_value=[]),patch.object(c,'load_native',return_value=self.native), \
             patch.object(c,'read',side_effect=self.read),patch.object(c,'sha',side_effect=self.sha), \
             patch.object(Path,'read_text',lambda path,*args,**kwargs:self.text(path,*args,**kwargs)), \
             patch.object(Path,'glob',lambda path,pattern:self.glob(path,pattern)), \
             patch.object(self.native,'resource_guard',side_effect=ValueError('planted resource failure') if resource_failure else None) as guard, \
             patch.object(self.native,'storage_guard',side_effect=ValueError('planted disk floor') if storage_failure else None) as storage:
            result=audit.audit(self.contract,self.digest,self.work)
            assert guard.call_count>=3 and storage.call_count==3
            return result


class FullAuditFlowTests(unittest.TestCase):
    def test_full_memory_peaks_beyond_current_caps_are_rejected(self):
        for key in ('peak_resident_bytes','peak_commit_bytes'):
            with self.subTest(field=key):
                fixture=VirtualFull()
                folder=fixture.work/'CallerReturns'
                memory=fixture.views[folder/'terminal-owned-memory.json']
                memory[key]=c.POLICY['resident_cap_bytes']+1
                fixture.views[folder/'terminal-resource.json']['terminal_owned_memory']=memory
                with self.assertRaisesRegex(ValueError,'memory/cap'):fixture.execute()

    def test_consistent_virtual_views_exercise_entire_reader_only(self):
        fixture=VirtualFull();value=fixture.execute()
        self.assertEqual(value['original_conditions_completed'],1)
        self.assertEqual(value['linux_source_postcheck'],'NOT_EVALUATED')
        self.assertFalse(value['whole_task_or_product_pass'])
        self.assertEqual([x['name'] for x in value['stages']],['sizing',*c.PROPERTIES])

    def test_missing_second_case_is_rejected(self):
        fixture=VirtualFull();fixture.views[fixture.work/'paired-result.json']['cases'].pop()
        with self.assertRaises(ValueError):fixture.execute()

    def test_old_stable_headroom_cannot_borrow_the_new_contract(self):
        fixture=VirtualFull()
        for sample in fixture.views[fixture.work/'stable-startup-result.json']['samples']:
            sample['available_bytes']=18*c.GIB
        with self.assertRaises(ValueError):fixture.execute()

    def test_mixed_full_java_arguments_are_rejected(self):
        fixture=VirtualFull();fixture.views[fixture.work/'DrainTerminates/command.json']['argv'].append('-deadlock')
        with self.assertRaises(ValueError):fixture.execute()

    def test_missing_oom_guard_cannot_borrow_successful_native_logs(self):
        for name in ('sizing','DrainTerminates'):
            with self.subTest(stage=name):
                fixture=VirtualFull()
                argv=[value for value in fixture.views[fixture.work/name/'command.json']['argv']
                      if value!='-XX:+ExitOnOutOfMemoryError']
                fixture.views[fixture.work/name/'command.json']['argv']=argv
                fixture.views[fixture.work/name/'owned-process.json']['argv']=argv
                with self.assertRaises(ValueError):fixture.execute()

    def test_missing_terminal_os_record_is_rejected(self):
        fixture=VirtualFull();fixture.views.pop(fixture.work/'CallerReturns/terminal-owned-memory.json')
        with self.assertRaises(FileNotFoundError):fixture.execute()

    def test_missing_live_memory_record_is_rejected(self):
        fixture=VirtualFull();fixture.views.pop(fixture.work/'CallerReturns/owned-memory-1.json')
        with self.assertRaises(ValueError):fixture.execute()

    def test_partial_resource_observation_is_rejected(self):
        fixture=VirtualFull();fixture.views[fixture.work/'CallerReturns/resource-samples/0.json']['sample_complete']=False
        with self.assertRaises(ValueError):fixture.execute()

    def test_resource_failure_cannot_be_overridden_by_successful_log(self):
        with self.assertRaisesRegex(ValueError,'planted resource failure'):VirtualFull().execute(resource_failure=True)

    def test_same_raw_result_cannot_borrow_other_java_identity(self):
        fixture=VirtualFull();fixture.views[fixture.work/'CallerReturns/owned-process.json']['pid']=1
        with self.assertRaises(ValueError):fixture.execute()

    def test_all_used_memory_and_resource_views_are_hashed(self):
        fixture=VirtualFull();value=fixture.execute()
        expected={str(p) for p in fixture.views if 'resource-samples' in p.parts or p.name.startswith('owned-memory-')}
        self.assertTrue(expected <= set(value['evidence_sha256']))

    def test_final_storage_failure_rejects_entire_readback(self):
        with self.assertRaisesRegex(ValueError,'planted disk floor'):
            VirtualFull().execute(storage_failure=True)


class AdapterFlowTests(unittest.TestCase):
    """Run adapter composition with fake gates, never real protected/FD checks."""
    def execute(self,failure=None):
        calls=[]
        old=adapter.load_old()
        original_text=Path.read_text
        original_sha=adapter.sha
        preparation_count=[0]

        def preparation():
            preparation_count[0]+=1
            package,hashes=old.preparation()
            return package, ({'planted_changed_helper':'0'*64} if failure=='helper-change' and preparation_count[0]>1 else hashes)

        def protected(snapshot): calls.append('protected')

        def binding(snapshot):
            calls.append('binding')
            if failure=='binding':raise ValueError('planted binding failure')
            return dict(fixture_only=True)

        def fd(path):
            calls.append('fd')
            path.write_text(json.dumps(dict(scope='TEST_STUB_NO_REAL_FD_OBSERVER')),encoding='utf-8')

        def release(path,*args,**kwargs):
            return 'microsoft-test-fixture' if path.as_posix().endswith('/proc/sys/kernel/osrelease') else original_text(path,*args,**kwargs)

        with tempfile.TemporaryDirectory(prefix='TPAIR_TOOLTEST_',dir=c.DESKTOP) as directory:
            work=Path(directory).resolve();self.assertEqual(work.parent,c.DESKTOP)
            source_pins={str(p):c.sha(p) for p in c.source_paths()}
            if failure=='source-hash':source_pins[str(c.REPO/'scripts/temperature-pair-verification/audit_paired_full.py')]='0'*64
            contract=work/'contract.json'
            contract.write_text(json.dumps(dict(source_pins=source_pins,input_pins={},evidence_pins={},old_full_manifest_sha256=c.OLD_SHA)),encoding='utf-8')
            digest=original_sha(contract)
            value=dict(schema='sfl-temperature-paired-full-root-v1',status='PAIRED_NATIVE_FULL_COMPLETE_REQUIRES_LINUX_AND_SOURCE_BINDING',
                       scope='ONE_ORIGINAL_FULL_DIRECT5_CONDITION_TWO_OBLIGATIONS',work=str(work),contract_path=str(contract),contract_sha256=digest,
                       original_conditions_completed=1,properties=list(c.PROPERTIES),unchanged_old_tools=563,unchanged_current_sources=32,
                       final_owned_active=0,whole_task_or_product_pass=False,collector_sha256=c.sha(c.REPO/'scripts/temperature-pair-verification/audit_paired_full.py'),
                       old_full_manifest_sha256=c.OLD_SHA,evidence_sha256={},
                       stages=[dict(name=n,actual_java_exit=0) for n in ('sizing',*c.PROPERTIES)],
                       members=[dict(property=n,native_verified=True,binding_sha256=digest,distinct_states=c.projection.MINIMUM_DISTINCT) for n in c.PROPERTIES])
            native=work/'synthetic-native-fixture.json';native.write_text(json.dumps(value),encoding='utf-8')
            output=work/'synthetic-source-flow-output.json'
            fake_old=SimpleNamespace(preparation=preparation,PREP_SHA=old.PREP_SHA)
            gates=SimpleNamespace(protected_identity=protected,original_source_binding=binding,fd_gate=fd)
            with patch.object(adapter,'os',SimpleNamespace(name='posix')), \
                 patch.object(adapter,'win_path',side_effect=lambda path:Path(path)), \
                 patch.object(adapter,'load_old',return_value=fake_old), \
                 patch.object(Path,'read_text',release),patch.dict(sys.modules,{'approval_gates':gates}), \
                 patch.object(sys,'path',list(sys.path)):
                try:
                    result=adapter.run(native,'0'*64 if failure=='receipt-hash' else original_sha(native),output)
                except ValueError:
                    self.assertIsNotNone(failure)
                    result=None
                self.assertEqual(output.exists(),result is not None)
            self.assertEqual(work.parent,c.DESKTOP)
        return result,calls

    def test_original_gate_order_is_preserved_with_no_real_gate_execution(self):
        result,calls=self.execute()
        self.assertEqual(calls,['protected','binding','fd','protected'])
        self.assertEqual(result['current_source_commit_binding'],'NOT_EVALUATED')
        self.assertFalse(result['whole_task_or_product_pass'])

    def test_bad_native_receipt_hash_stops_before_any_gate(self):
        result,calls=self.execute('receipt-hash');self.assertIsNone(result);self.assertEqual(calls,[])

    def test_changed_collector_source_stops_before_any_gate(self):
        result,calls=self.execute('source-hash');self.assertIsNone(result);self.assertEqual(calls,[])

    def test_binding_failure_prevents_fd_gate_and_success(self):
        result,calls=self.execute('binding');self.assertIsNone(result);self.assertEqual(calls,['protected','binding'])

    def test_helper_change_after_gates_prevents_success(self):
        result,calls=self.execute('helper-change');self.assertIsNone(result)
        self.assertEqual(calls,['protected','binding','fd','protected'])

