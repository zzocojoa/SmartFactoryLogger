"""Reader/fixture regressions only; these never qualify a native JVM or model."""
import copy
from contextlib import ExitStack
import fnmatch
import hashlib
import json
import os
from pathlib import Path
import subprocess
from types import SimpleNamespace
import unittest
from unittest.mock import Mock, patch

import full_contract as c
import runtime_probe as runtime

EXPLORATION = c.DESKTOP/'ENVELOPE_20261117_475d3ac8'
CAPACITY = c.DESKTOP/'TPAIR_OOM_20261118_f1a80bcad2ce'


def fixture_paths():
    original=c.DESKTOP/'TPAIR_RUNTIME_27bcd558c321'
    recent=c.DESKTOP/'TPAIR_RUNTIME_8b96ea559319'
    return sorted([p for p in original.rglob('*') if p.is_file()]
                  +[runtime.PREPARATION/'runtime-contract-r2.json']
                  +[recent/case/'outer-owned-job-result.json' for case in runtime.CASES]
                  +[EXPLORATION/name for name in ('flags.log','sizing.log','micro56-normal.log',
                                                'micro56-oom.log','micro-oom.log','result.json','micro56-result.json')]
                  +[CAPACITY/name for name in ('capacity15g-configuration-r1.json','probe_capacity_configuration_r1.py',
                                              'capacity15g-flags-stdout-r1.log','capacity15g-flags-stderr-r1.log',
                                              'capacity15g-sizing-stdout-r1.log','capacity15g-sizing-stderr-r1.log')])


class RuntimePolicyTests(unittest.TestCase):
    def test_optimized_manifest_checks_stop_before_native_asserts(self):
        with patch.object(runtime.sys,'flags',SimpleNamespace(optimize=1)), \
             patch.object(c,'load_native',side_effect=RuntimeError('original assert checker reached')):
            with self.assertRaisesRegex(ValueError,'Non-optimized Python'):
                runtime.check_manifest(runtime.PREPARATION/'runtime-contract-r3.json',
                                       'e3484351da0e9f0a42fb9e5647af66b9c986036f6c10d98842b578a14978f3c3')

    def test_optimized_prepare_stops_before_native_asserts_or_writes(self):
        with patch.object(runtime.sys,'flags',SimpleNamespace(optimize=1)), \
             patch.object(c,'load_native',side_effect=RuntimeError('original assert checker reached')):
            with self.assertRaisesRegex(ValueError,'Non-optimized Python'):
                runtime.prepare(runtime.PREPARATION/'runtime-contract-r98765.json')

    def test_real_optimized_cli_and_environment_reject_before_receipt_creation(self):
        output=runtime.PREPARATION/'runtime-root-r98765.json'
        self.assertFalse(output.exists())
        argv=[str(c.REPO/'backend/.venv/Scripts/python.exe'),'-B',str(Path(runtime.__file__)),
              '--audit','--pins',str(runtime.PREPARATION/'runtime-contract-r3.json'),
              '--pins-sha256','e3484351da0e9f0a42fb9e5647af66b9c986036f6c10d98842b578a14978f3c3',
              '--output',str(output)]
        for option in ('cli','environment'):
            with self.subTest(mode=option):
                command=list(argv);environment=os.environ.copy()
                if option=='cli':command.insert(2,'-O')
                else:environment['PYTHONOPTIMIZE']='1'
                result=subprocess.run(command,env=environment,capture_output=True,text=True,timeout=15)
                self.assertEqual(result.returncode,1)
                self.assertIn('Non-optimized Python is required',result.stderr)
                self.assertFalse(output.exists())


class FixtureManifestPolicyTests(unittest.TestCase):
    def test_powershell_boundary_accepts_only_the_exact_typed_fixture_profile(self):
        valid=runtime.native_envelope.fixture_policy()
        cases=[dict(value=valid,accept=True),dict(value=None,accept=False),dict(value=[],accept=False)]
        for key in valid:
            missing=dict(valid);missing.pop(key)
            cases.append(dict(value=missing,accept=False))
        cases.extend(dict(value={**valid,**change},accept=False) for change in (
            {'extra':1},{'scope':'FULL_SEARCH'},{'heap':'56m'},
            {'resident_cap_bytes':16*c.GIB},{'resident_cap_bytes':float(2*c.GIB)},
            {'private_commit_cap_bytes':str(2*c.GIB)},{'runtime_margin_bytes':True},
            {'java_prelaunch_bytes':11*c.GIB//2-1}))
        source=runtime.SOURCE_ROOT/'invoke-runtime-qualification.ps1'
        command="""
$ErrorActionPreference='Stop';Set-StrictMode -Version Latest
$tokens=$null;$errors=$null
$ast=[Management.Automation.Language.Parser]::ParseFile('%s',[ref]$tokens,[ref]$errors)
if($errors.Count -ne 0){throw 'PARSE_ERROR'}
$found=@($ast.FindAll({param($node)$node -is [Management.Automation.Language.FunctionDefinitionAst] -and $node.Name -ceq 'Assert-FixtureResourcePolicy'},$false))
if($found.Count -ne 1){throw 'EXACT_POLICY_FUNCTION_REQUIRED'}
. ([scriptblock]::Create($found[0].Extent.Text))
$cases=ConvertFrom-Json @'
%s
'@
$checked=0
foreach($case in $cases){
 $accepted=$true
 try{Assert-FixtureResourcePolicy $case.value}catch{$accepted=$false}
 if($accepted -ne $case.accept){throw ('UNEXPECTED_POLICY_VERDICT_'+$checked)}
 $checked++
}
@{checked=$checked;accepted=1;model_result='NOT_EVALUATED'}|ConvertTo-Json -Compress
""" % (str(source),json.dumps(cases))
        result=subprocess.run([str(Path(os.environ['WINDIR'])/'System32/WindowsPowerShell/v1.0/powershell.exe'),
                               '-NoProfile','-NonInteractive','-Command',command],
                              capture_output=True,text=True,timeout=20)
        self.assertEqual(result.returncode,0,result.stdout+result.stderr)
        self.assertEqual(json.loads(result.stdout),dict(checked=len(cases),accepted=1,model_result='NOT_EVALUATED'))

    def test_profile_values_are_fixed_and_separate_from_full_search(self):
        value=runtime.native_envelope.fixture_policy()
        self.assertEqual(value,dict(scope='BOUNDED_JVM_FIXTURES_ONLY',heap='15g',
                                   resident_cap_bytes=2*c.GIB,private_commit_cap_bytes=2*c.GIB,
                                   runtime_margin_bytes=3*c.GIB,java_prelaunch_bytes=11*c.GIB//2))
        self.assertTrue(runtime.native_envelope.fixture_policy_valid(value))
        self.assertFalse(runtime.native_envelope.fixture_policy_valid(c.POLICY))
        self.assertFalse(c.policy_valid(value))
        value['resident_cap_bytes']=16*c.GIB
        self.assertEqual(runtime.native_envelope.fixture_policy()['resident_cap_bytes'],2*c.GIB)

    def test_missing_extra_wrong_type_and_other_resource_limits_are_rejected(self):
        original=runtime.native_envelope.fixture_policy()
        invalid=[None,[],c.POLICY,{**original,'extra':1}]
        for key in original:
            value=dict(original);value.pop(key);invalid.append(value)
            for bad in (False,0,original[key]+1 if type(original[key]) is int else 'OTHER',
                        float(original[key]) if type(original[key]) is int else ''):
                invalid.append({**original,key:bad})
        for value in invalid:
            with self.subTest(value=value):
                self.assertFalse(runtime.native_envelope.fixture_policy_valid(value))

    def test_manifest_rejects_old_schema_or_unbound_fixture_policy_before_source_access(self):
        path=runtime.PREPARATION/'runtime-contract-r10.json'
        value=c.read(runtime.PREPARATION/'runtime-contract-r9.json')
        value.update(schema='sfl-paired-runtime-contract-v3',fixture_resource_policy=runtime.native_envelope.fixture_policy())
        variants=[{**value,'schema':'sfl-paired-runtime-contract-v2'},
                  {key:part for key,part in value.items() if key!='fixture_resource_policy'},
                  {**value,'fixture_resource_policy':c.POLICY}]
        for changed in variants:
            with self.subTest(schema=changed['schema']),patch.object(c,'sha',return_value='a'*64), \
                 patch.object(c,'read',return_value=changed), \
                 patch.object(c,'load_native',side_effect=RuntimeError('native source checks reached')):
                with self.assertRaisesRegex(ValueError,'qualification policy'):
                    runtime.check_manifest(path,'a'*64)


class RuntimeProcessObservationTests(unittest.TestCase):
    """OS boundary faults; no JVM launch or model success is involved."""
    def observe(self, *, error=87, handle=0, birth=1000, wait=0,
                listed=None, enumeration_error=None, identity=True, pid=456, expected=1000):
        def times(_handle, *values):
            if identity:
                created=runtime.ctypes.cast(values[0],runtime.ctypes.POINTER(runtime.wintypes.FILETIME)).contents
                created.dwLowDateTime=birth & 0xffffffff
                created.dwHighDateTime=birth >> 32
            return identity
        self.api=SimpleNamespace(OpenProcess=Mock(return_value=handle), GetProcessTimes=Mock(side_effect=times),
                                 WaitForSingleObject=Mock(return_value=wait), CloseHandle=Mock())
        self.enumerate=Mock(return_value=[12345,789] if listed is None else listed, side_effect=enumeration_error)
        with patch.object(runtime,'process_kernel',return_value=self.api), \
             patch.object(runtime.ctypes,'get_last_error',return_value=error), \
             patch.object(runtime.psutil,'pids',self.enumerate), \
             patch.object(runtime.os,'getpid',return_value=12345):
            return runtime.process_done(pid,expected)

    def test_access_denied_absence_needs_a_separate_system_enumeration(self):
        result=self.observe(error=5)
        self.assertTrue(result['pid_absent'])
        self.assertEqual(result['absence_method'],'WINDOWS_PROCESS_ENUMERATION')
        self.assertEqual(result['open_process_error'],5)
        self.assertEqual(result['enumerated_pids'],[789,12345])
        self.enumerate.assert_called_once_with()
        self.api.CloseHandle.assert_not_called()

    def test_access_denied_listed_pid_never_borrows_an_absence_verdict(self):
        with self.assertRaisesRegex(ValueError,'identity unavailable'):
            self.observe(error=5,listed=[12345,456])

    def test_access_denied_enumeration_failure_remains_unverified(self):
        with self.assertRaisesRegex(OSError,'planted enumeration failure'):
            self.observe(error=5,enumeration_error=OSError('planted enumeration failure'))

    def test_invalid_or_incomplete_enumeration_is_rejected(self):
        for listed in ([],[1,2],(12345,),[12345,12345],[12345,True],[12345,-1],[12345,2**32]):
            with self.subTest(snapshot=listed),self.assertRaisesRegex(ValueError,'enumeration'):
                self.observe(error=5,listed=listed)

    def test_invalid_parameter_absence_does_not_need_an_enumeration(self):
        self.assertTrue(self.observe(error=87)['pid_absent'])
        self.enumerate.assert_not_called()

    def test_other_open_errors_are_not_treated_as_absence(self):
        with self.assertRaisesRegex(ValueError,'Cannot independently observe'):
            self.observe(error=123)
        self.enumerate.assert_not_called()

    def test_same_birth_unsignaled_process_blocks_qualification_and_closes_handle(self):
        with self.assertRaisesRegex(ValueError,'still running'):
            self.observe(handle=77,wait=258)
        self.api.CloseHandle.assert_called_once_with(77)
        self.enumerate.assert_not_called()

    def test_same_birth_signaled_process_is_done_and_closes_handle(self):
        result=self.observe(handle=77)
        self.assertFalse(result['pid_reused'])
        self.assertTrue(result['original_not_running'])
        self.api.CloseHandle.assert_called_once_with(77)

    def test_different_birth_is_reuse_without_waiting_for_the_other_process(self):
        self.assertTrue(self.observe(handle=77,birth=2000,wait=258)['pid_reused'])
        self.api.WaitForSingleObject.assert_not_called()
        self.api.CloseHandle.assert_called_once_with(77)

    def test_birth_query_failure_is_not_done_and_closes_handle(self):
        with self.assertRaisesRegex(ValueError,'identity unavailable'):
            self.observe(handle=77,identity=False)
        self.api.CloseHandle.assert_called_once_with(77)

    def test_invalid_identity_is_rejected_before_any_os_query(self):
        for pid,expected in ((True,1000),(0,1000),(-1,1000),(2**32,1000),(456,False),(456,0),(456,2**64)):
            with self.subTest(pid=pid,expected=expected),self.assertRaisesRegex(ValueError,'identity'):
                self.observe(pid=pid,expected=expected)
            self.api.OpenProcess.assert_not_called()


class RuntimeOuterTests(unittest.TestCase):
    def cases(self):
        work=c.DESKTOP/'TPAIR_RUNTIME_8b96ea559319'
        return [(c.read(work/case/'outer-owned-job-result.json'),0 if case=='normal' else 3) for case in runtime.CASES]

    def test_actual_normal_and_oom_metadata(self):
        for value,expected in self.cases():
            with self.subTest(exit=expected):runtime.owned_case(value,expected)

    def test_actual_root_lifetime_cannot_borrow_short_summary_elapsed(self):
        for value,expected in self.cases():
            with self.subTest(exit=expected):
                root=value['job_observation_before_cleanup']['root']
                root['exited_filetime']=root['created_filetime']+181*10_000_000
                with self.assertRaises(ValueError):runtime.owned_case(value,expected)

    def test_negative_first_idle_time_is_rejected(self):
        for value,expected in self.cases():
            with self.subTest(exit=expected):
                value['job_drain']['observations'][0]['elapsed_ms']=-0.5
                with self.assertRaises(ValueError):runtime.owned_case(value,expected)

    def test_snapshot_schema_and_non_atomic_flag_are_mandatory(self):
        for field,bad in [('schema','unrecognized'),('sequence_not_atomic',False)]:
            for value,expected in self.cases():
                with self.subTest(field=field,exit=expected):
                    value['job_observation_before_cleanup'][field]=bad
                    with self.assertRaises(ValueError):runtime.owned_case(value,expected)


class ControllerLineageTests(unittest.TestCase):
    def setUp(self):
        self.launcher = str(c.REPO/'backend/.venv/Scripts/python.exe')
        self.interpreter = str(Path(r'C:\Python312\python.exe'))
        self.root = dict(pid=100,created_filetime=1000,exited_filetime=2000,executable=self.launcher)
        self.pins = dict(controller_executable_pins={self.launcher:'a'*64,self.interpreter:'b'*64})
        self.value = dict(schema='sfl-live-controller-lineage-v1',inherited_job_confirmed=True,
                          self=dict(pid=101,created_filetime=1100,executable=self.interpreter,observed_live=True),
                          parent=dict(pid=100,created_filetime=1000,executable=self.launcher,observed_live=True),
                          captured_before_filetime=1150,captured_after_filetime=1160)

    def check(self,value=None,pid=101,first=1200):
        return runtime.check_controller(self.value if value is None else value,self.root,pid,self.pins,first)

    def test_direct_child_is_bound_without_requiring_identical_pids(self):
        self.assertEqual(self.check()['kind'],'DIRECT_CHILD_OF_HELD_ROOT')

    def test_actual_held_root_still_requires_exact_identity(self):
        value=copy.deepcopy(self.value)
        value['self'].update(pid=100,created_filetime=1000,executable=self.launcher)
        value['parent'].update(pid=90,created_filetime=900,executable=r'C:\Windows\System32\WindowsPowerShell\v1.0\powershell.exe')
        self.assertEqual(self.check(value,pid=100)['kind'],'HELD_ROOT')
        value['self']['created_filetime']=1001
        with self.assertRaises(ValueError):self.check(value,pid=100)

    def test_wrong_parent_pid_creation_or_image_cannot_borrow_root(self):
        for key,bad in [('pid',99),('created_filetime',1001),('executable',self.interpreter)]:
            with self.subTest(field=key):
                value=copy.deepcopy(self.value);value['parent'][key]=bad
                with self.assertRaises(ValueError):self.check(value)

    def test_reported_pid_must_match_observed_interpreter(self):
        with self.assertRaises(ValueError):self.check(pid=100)

    def test_collapsing_self_pid_does_not_erase_redirector_boundary(self):
        value=copy.deepcopy(self.value);value['self']['pid']=100
        with self.assertRaises(ValueError):self.check(value,pid=100)

    def test_self_birth_must_be_inside_root_before_first_child(self):
        for birth in (999,1200,2001):
            with self.subTest(birth=birth):
                value=copy.deepcopy(self.value);value['self']['created_filetime']=birth
                with self.assertRaises(ValueError):self.check(value)

    def test_capture_must_finish_before_first_compiler(self):
        for before,after in [(1161,1160),(1150,1200),(1000,1160)]:
            with self.subTest(before=before,after=after):
                value=copy.deepcopy(self.value)
                value.update(captured_before_filetime=before,captured_after_filetime=after)
                with self.assertRaises(ValueError):self.check(value)

    def test_live_parent_and_self_and_job_are_mandatory(self):
        for name in ('self','parent'):
            with self.subTest(identity=name):
                value=copy.deepcopy(self.value);value[name]['observed_live']=False
                with self.assertRaises(ValueError):self.check(value)
        value=copy.deepcopy(self.value);value['inherited_job_confirmed']=False
        with self.assertRaises(ValueError):self.check(value)

    def test_missing_parent_and_unpinned_interpreter_are_rejected(self):
        value=copy.deepcopy(self.value);value.pop('parent')
        with self.assertRaises(KeyError):self.check(value)
        value=copy.deepcopy(self.value);value['self']['executable']=r'C:\other\python.exe'
        with self.assertRaises(ValueError):self.check(value)

    def test_redirector_does_not_borrow_the_launcher_image_for_interpreter(self):
        value=copy.deepcopy(self.value);value['self']['executable']=self.launcher
        with self.assertRaises(ValueError):self.check(value)


class RuntimeLogTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.work=c.DESKTOP/'TPAIR_RUNTIME_27bcd558c321'

    def test_real_normal_log_preserves_all_original_mappings(self):
        raw=(self.work/'normal/probe/stdout-stderr.log').read_text(encoding='utf-8')
        self.assertEqual(runtime.probe_result(raw,'normal')['missing_or_wrong'],0)

    def test_real_oom_log_requires_target_call_and_no_fallback(self):
        raw=(self.work/'oom/probe/stdout-stderr.log').read_text(encoding='utf-8')
        self.assertIsNone(runtime.probe_result(raw,'oom'))
        for bad in [raw.replace('BEFORE_PUBLIC_GROW','NOT_REACHED'),raw+'\nSystem.gc()\n',raw+'\nRESULT={}\n']:
            with self.subTest(log=bad[-80:]):
                with self.assertRaises(ValueError):runtime.probe_result(bad,'oom')

    def test_actual_flags_require_exact_guard_and_heap_partition(self):
        raw=(CAPACITY/'capacity15g-flags-stdout-r1.log').read_text(encoding='utf-8')
        self.assertTrue(runtime.flag_values(raw)['ExitOnOutOfMemoryError'])
        for name in ('ExitOnOutOfMemoryError','NewRatio','UseParallelGC','MaxHeapSize','MaxNewSize'):
            with self.subTest(flag=name):
                with self.assertRaises(ValueError):runtime.flag_values(raw.replace(name,'MISSING_'+name))

    def test_old_heap_partition_cannot_qualify_the_new_runtime(self):
        raw=(self.work/'normal/flags/stdout-stderr.log').read_text(encoding='utf-8')
        with self.assertRaises(ValueError):runtime.flag_values(raw)

    def test_previous_9984m_flags_and_sizing_cannot_qualify_15g(self):
        with self.assertRaises(ValueError):
            runtime.flag_values((EXPLORATION/'flags.log').read_text(encoding='utf-8'))
        with self.assertRaises(ValueError):
            runtime.sizing_value((EXPLORATION/'sizing.log').read_text(encoding='utf-8'))

    def test_actual_15g_sizing_keeps_the_original_fp_capacity(self):
        raw=(CAPACITY/'capacity15g-sizing-stdout-r1.log').read_text(encoding='utf-8')
        value=runtime.sizing_value(raw)
        self.assertEqual(value['max_memory_bytes'],16022241280)
        self.assertEqual(value['derived_aggregate_max_table_count'],33554432)

    def test_wrong_fp_capacity_or_different_effective_heap_is_rejected(self):
        original=json.loads((CAPACITY/'capacity15g-sizing-stdout-r1.log').read_text(encoding='utf-8'))
        for key,bad in [('derived_aggregate_max_table_count',67108864),('max_memory_bytes',15*c.GIB)]:
            with self.subTest(field=key):
                value=copy.deepcopy(original);value[key]=bad
                with self.assertRaises(ValueError):runtime.sizing_value(json.dumps(value))

    def test_fault_injection_is_fixed_separately_from_the_full_heap(self):
        old=c.read(c.NATIVE/'full-pins.json')
        folder=c.DESKTOP/'TPAIR_RUNTIME_ffffffffffff/normal'
        for case in runtime.CASES:
            argv=runtime.arguments(old,folder,'probe',case)
            self.assertIn('-Xmx56m',argv);self.assertIn('-Xms56m',argv)
            self.assertNotIn('-Xmx64m',argv)
            self.assertEqual(runtime.arguments(old,folder,'flags',case)[1],'-Xmx15g')
        runtime.probe_result((EXPLORATION/'micro56-normal.log').read_text(encoding='utf-8'),'normal')
        runtime.probe_result((EXPLORATION/'micro56-oom.log').read_text(encoding='utf-8'),'oom')
        with self.assertRaises(ValueError):
            runtime.probe_result((EXPLORATION/'micro-oom.log').read_text(encoding='utf-8'),'oom')


class VirtualRuntime:
    """In-memory views of small real records with synthetic controller lineage.

    Contract trust, filesystem/acquisition and process-liveness acquisition are
    mocked. New argv and flag/sizing/probe logs are composed with older process
    records and 24GiB physical headroom only in these synthetic views. Lineage, argv, resource, peak and
    terminal predicates execute; this is NOT a real run of the new envelope.
    This fixture is not evidence that the real R1 process had the new lineage.
    """
    def __init__(self):
        source=c.DESKTOP/'TPAIR_RUNTIME_27bcd558c321'
        self.work=c.DESKTOP/'TPAIR_RUNTIME_ffffffffffff'
        self.path=runtime.PREPARATION/'runtime-contract-r99.json'
        self.digest='a'*64
        self.pins=c.read(runtime.PREPARATION/'runtime-contract-r2.json')
        self.old=c.read(c.NATIVE/'full-pins.json')
        self.native=c.load_native()
        self.views={}
        self.original_read,self.original_sha=c.read,c.sha
        self.original_text,self.original_glob=Path.read_text,Path.glob
        self.original_rglob,self.original_iterdir=Path.rglob,Path.iterdir
        self.original_is_file,self.original_is_symlink=Path.is_file,Path.is_symlink
        self.put(self.path,self.pins)

        def remap(value):
            if isinstance(value,str):return value.replace(str(source),str(self.work))
            if isinstance(value,list):return [remap(x) for x in value]
            if isinstance(value,dict):
                result={key:remap(x) for key,x in value.items()}
                if result.get('sample_complete') is True and 'host_available_bytes' in result:
                    result['host_available_bytes']=24*c.GIB
                return result
            return value

        for file in source.rglob('*'):
            if file.is_file():
                target=self.work/file.relative_to(source)
                self.views[target]=(json.dumps(remap(c.read(file))).encode() if file.suffix=='.json' else file.read_bytes())
        summary=self.read(self.work/'runtime-execution.json');summary['manifest_sha256']=self.digest
        self.put(self.work/'runtime-execution.json',summary)
        for case in runtime.CASES:
            folder=self.work/case
            root=self.read(folder/'outer-owned-job-result.json')['job_observation_before_cleanup']['root']
            report=self.read(folder/'case-result.json')
            first=self.read(folder/'compiler/owned-process.json')['created_filetime']
            own_birth=(root['created_filetime']+first)//2
            report.update(schema='sfl-owned-runtime-case-v2',manifest_sha256=self.digest,
                          controller_argv=[str(runtime.SOURCE_ROOT/'runtime_probe.py'),'--pins',str(self.path),
                                           '--pins-sha256',self.digest,'--run-case',case,'--work',str(folder)],
                          controller_identity=dict(schema='sfl-live-controller-lineage-v1',inherited_job_confirmed=True,
                              self=dict(pid=report['controller_pid'],created_filetime=own_birth,
                                        executable=str(Path(r'C:\Python312\python.exe')),observed_live=True),
                              parent={**{k:root[k] for k in ('pid','created_filetime','executable')},'observed_live':True},
                              captured_before_filetime=first-2,captured_after_filetime=first-1))
            self.put(folder/'case-result.json',report)
            for phase in runtime.PHASES:
                for name in ('command.json','owned-process.json'):
                    target=folder/phase/name;value=self.read(target)
                    value['argv']=runtime.arguments(self.old,folder,phase,case)
                    self.put(target,value)
            for phase,path in [('flags',CAPACITY/'capacity15g-flags-stdout-r1.log'),
                               ('sizing',CAPACITY/'capacity15g-sizing-stdout-r1.log'),
                               ('probe',EXPLORATION/('micro56-'+case+'.log'))]:
                raw=path.read_text(encoding='utf-8')
                self.change_log(case,phase,lambda previous,text=raw:text)
            self.change_report(case,lambda value:value.update(
                effective_flags=runtime.flag_values((CAPACITY/'capacity15g-flags-stdout-r1.log').read_text(encoding='utf-8')),
                sizing=runtime.sizing_value((CAPACITY/'capacity15g-sizing-stdout-r1.log').read_text(encoding='utf-8')),
                probe_result=runtime.probe_result((EXPLORATION/('micro56-'+case+'.log')).read_text(encoding='utf-8'),case)))

    def put(self,path,value):
        self.views[path]=json.dumps(value).encode()

    def read(self,path):
        path=Path(path)
        if path in self.views:return json.loads(self.views[path])
        if path.is_relative_to(self.work):raise FileNotFoundError(str(path))
        return self.original_read(path)

    def sha(self,path):
        path=Path(path)
        return hashlib.sha256(self.views[path]).hexdigest() if path in self.views else self.original_sha(path)

    def glob(self,path,pattern):
        if path.is_relative_to(self.work):return iter(p for p in self.views if p.parent==path and fnmatch.fnmatch(p.name,pattern))
        return self.original_glob(path,pattern)

    def change_report(self,case,change):
        path=self.work/case/'case-result.json';value=self.read(path);change(value);self.put(path,value)

    def change_log(self,case,phase,change):
        folder=self.work/case/phase;log=folder/'stdout-stderr.log'
        self.views[log]=change(self.views[log].decode()).encode()
        value=self.read(folder/'execution-result.json');value['log_sha256']=self.sha(log)
        self.put(folder/'execution-result.json',value)
        self.change_report(case,lambda report:report['phases'][runtime.PHASES.index(phase)].update(execution=value))

    def execute(self,live=False):
        def done(pid,created):
            if live:raise ValueError('planted original controller still running')
            return dict(pid=pid,expected_filetime=str(created),pid_absent=True)

        with ExitStack() as stack:
            changes=[patch.object(runtime,'check_manifest',return_value=(self.pins,self.old,self.work)),
                     patch.object(c,'load_native',return_value=self.native),patch.object(c,'read',side_effect=self.read),
                     patch.object(c,'sha',side_effect=self.sha),patch.object(runtime,'process_done',side_effect=done),
                     patch.object(Path,'read_text',lambda path,*args,**kwargs:self.views[path].decode() if path in self.views else self.original_text(path,*args,**kwargs)),
                     patch.object(Path,'glob',lambda path,pattern:self.glob(path,pattern)),
                     patch.object(Path,'rglob',lambda path,pattern:iter(p for p in self.views if p.is_relative_to(path)) if path==self.work else self.original_rglob(path,pattern)),
                     patch.object(Path,'iterdir',lambda path:iter(p for p in self.views if p.parent==path) if path.is_relative_to(self.work) else self.original_iterdir(path)),
                     patch.object(Path,'is_file',lambda path:path in self.views if path.is_relative_to(self.work) else self.original_is_file(path)),
                     patch.object(Path,'is_symlink',lambda path:False if path.is_relative_to(self.work) else self.original_is_symlink(path)),
                     patch.object(self.native,'storage_guard')]
            for change in changes:stack.enter_context(change)
            return runtime.evaluate(self.path,self.digest)


class RuntimeReaderFlowTests(unittest.TestCase):
    def test_four_phase_fixture_keeps_normal_zero_oom_three_and_no_model_pass(self):
        result=VirtualRuntime().execute()
        self.assertEqual([case['actual_root_exit'] for case in result['cases']],[0,3])
        self.assertEqual(result['model_result'],'NOT_EVALUATED')
        self.assertEqual(result['original_conditions_completed'],0)
        self.assertFalse(result['whole_task_pass'])
        self.assertEqual(len(result['process_observations']),12)

    def test_missing_phase_is_not_completion(self):
        fixture=VirtualRuntime();fixture.change_report('normal',lambda value:value['phases'].pop())
        with self.assertRaises(ValueError):fixture.execute()

    def test_prelaunch_headroom_below_the_new_floor_is_rejected(self):
        fixture=VirtualRuntime()
        path=fixture.work/'normal/compiler/prelaunch-resource.json'
        value=fixture.read(path);value['host_available_bytes']=runtime.native_envelope.fixture_policy()['java_prelaunch_bytes']-1
        fixture.put(path,value)
        with self.assertRaisesRegex(ValueError,'physical memory floor'):fixture.execute()

    def test_parent_filetime_must_match_the_held_root(self):
        fixture=VirtualRuntime()
        fixture.change_report('normal',lambda value:value['controller_identity']['parent'].update(created_filetime=1))
        with self.assertRaisesRegex(ValueError,'direct child'):fixture.execute()

    def test_oom_result_or_library_fallback_is_rejected_even_with_matching_log_hash(self):
        for suffix in ('\nRESULT={}\n','\nSystem.gc()\n'):
            with self.subTest(suffix=suffix):
                fixture=VirtualRuntime();fixture.change_log('oom','probe',lambda raw:raw+suffix)
                with self.assertRaises(ValueError):fixture.execute()

    def test_missing_guard_is_not_allowed_by_matching_command_and_identity(self):
        fixture=VirtualRuntime()
        for name in ('command.json','owned-process.json'):
            path=fixture.work/'normal/sizing'/name;value=fixture.read(path)
            value['argv'].remove('-XX:+ExitOnOutOfMemoryError');fixture.put(path,value)
        with self.assertRaisesRegex(ValueError,'argv'):fixture.execute()

    def test_missing_terminal_os_record_is_not_inferred_from_exit_three(self):
        fixture=VirtualRuntime();fixture.views.pop(fixture.work/'oom/probe/terminal-owned-memory.json')
        with self.assertRaises(FileNotFoundError):fixture.execute()

    def test_memory_peaks_beyond_current_caps_are_rejected(self):
        for key in ('peak_resident_bytes','peak_commit_bytes'):
            with self.subTest(field=key):
                fixture=VirtualRuntime()
                path=fixture.work/'normal/probe/terminal-owned-memory.json'
                memory=fixture.read(path);memory[key]=runtime.native_envelope.fixture_policy()['resident_cap_bytes']+1
                fixture.put(path,memory)
                terminal=fixture.work/'normal/probe/terminal-resource.json'
                value=fixture.read(terminal);value['terminal_owned_memory']=memory;fixture.put(terminal,value)
                with self.assertRaisesRegex(ValueError,'memory bounds'):fixture.execute()

    def test_oom_root_zero_or_live_job_is_rejected(self):
        for field in ('actual_exit_code','active_after'):
            with self.subTest(field=field):
                fixture=VirtualRuntime();path=fixture.work/'oom/outer-owned-job-result.json';value=fixture.read(path)
                if field=='actual_exit_code':value[field]=0
                else:value['job_after_cleanup'][1]=1
                fixture.put(path,value)
                with self.assertRaises(ValueError):fixture.execute()

    def test_original_controller_still_running_blocks_qualification(self):
        with self.assertRaisesRegex(ValueError,'still running'):VirtualRuntime().execute(live=True)

    def test_model_pass_label_is_rejected(self):
        fixture=VirtualRuntime();path=fixture.work/'runtime-execution.json';value=fixture.read(path)
        value['model_result']='PASS';fixture.put(path,value)
        with self.assertRaises(ValueError):fixture.execute()


if __name__ == '__main__':
    unittest.main(verbosity=2)
