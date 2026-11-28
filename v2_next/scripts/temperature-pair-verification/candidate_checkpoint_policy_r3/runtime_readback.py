"""Bounded owned JVM qualification, never a TLC/model completion receipt."""
import argparse
import ctypes
from ctypes import wintypes
from datetime import datetime, timezone
import json
import os
from pathlib import Path
import re
import sys
import time
import uuid

import psutil

import historical_contract as c
import native_envelope

PREPARATION = c.PAIR/'runtime-r3-preparation-r1'
SOURCE_ROOT = c.REPO/'scripts/temperature-pair-verification'
TEMPLATE = c.REPO/'scripts/field-v1028/invoke-field-run.template.ps1'
TEMPLATE_SHA = 'd4237376c03afc729acd1158d206079c8a63bdfdb07c04d15ee9f1b75f3333ba'
SOURCE_NAMES = ('full_contract.py', 'runtime_probe.py', 'invoke-runtime-qualification.ps1', 'NodePtrOOMProbe.java',
                'native_envelope.py')
CASES = ('normal', 'oom')
PHASES = ('compiler', 'flags', 'sizing', 'probe')


def source_paths():
    return [SOURCE_ROOT/name for name in SOURCE_NAMES]


def controller_images():
    return {str(c.REPO/'backend/.venv/Scripts/python.exe'),str(Path(psutil.Process().exe()).resolve())}


def check_manifest(path, digest):
    c.require(sys.flags.optimize == 0, 'Non-optimized Python is required for runtime qualification')
    c.require(path.parent == PREPARATION and re.fullmatch(r'runtime-contract-r[1-9][0-9]*\.json',path.name)
              and c.sha(path) == digest, 'Runtime manifest path/hash mismatch')
    value = c.read(path)
    c.require(value['schema'] == 'sfl-paired-runtime-contract-v3'
              and value['cases'] == list(CASES) and value['phases'] == list(PHASES)
              and value['jvm_arguments'] == c.jvm_arguments()
              and c.policy_valid(value['resource_policy'])
              and native_envelope.fixture_policy_valid(value.get('fixture_resource_policy'))
              and value['fault_injection_heap_mib'] == 56
              and value['stage_seconds'] == 30 and value['parent_seconds'] == 180
              and value['automatic_retries'] == 0 and value['model_result'] == 'NOT_EVALUATED',
              'Runtime qualification policy changed')
    c.require(value['old_full_manifest_sha256'] == c.OLD_SHA
              and c.sha(c.NATIVE/'full-pins.json') == c.OLD_SHA
              and value['owned_template_sha256'] == c.sha(TEMPLATE) == TEMPLATE_SHA,
              'Original runtime inputs changed')
    c.require(set(value['source_pins']) == set(map(str,source_paths())), 'Runtime source closure changed')
    c.require(len(value['source_snapshots']) == len(SOURCE_NAMES), 'Runtime source snapshots incomplete')
    c.require(set(value['source_snapshots']) == {str(path.with_suffix('.sources')/name) for name in SOURCE_NAMES},
              'Runtime snapshot path changed')
    for name, expected in {**value['source_pins'],**value['source_snapshots']}.items():
        target = Path(name)
        c.require(target.is_file() and not target.is_symlink() and c.sha(target) == expected,
                  'Runtime source changed: '+name)
    c.require(sorted(value['source_snapshots'].values()) == sorted(value['source_pins'].values()),
              'Runtime snapshots do not match execution sources')
    c.require(set(value['controller_executable_pins']) == controller_images(), 'Controller executable closure changed')
    for name,expected in value['controller_executable_pins'].items():
        target = Path(name)
        c.require(target.resolve() == target and not target.is_symlink() and c.sha(target) == expected,
                  'Controller executable changed: '+name)
    work = Path(value['work'])
    c.require(work.resolve() == work and work.parent == c.DESKTOP
              and re.fullmatch(r'TPAIR_RUNTIME_[a-f0-9]{12}',work.name), 'Runtime work path changed')
    old = c.read(c.NATIVE/'full-pins.json')
    c.require(len(old['files']) == 563 and len(old['current_source_pins']) == 32, 'Original scope changed')
    c.check_native_pins(old)
    return value,old,work


def prepare(path):
    c.require(sys.flags.optimize == 0, 'Non-optimized Python is required for runtime qualification')
    c.require(path.parent == PREPARATION and re.fullmatch(r'runtime-contract-r[1-9][0-9]*\.json',path.name)
              and not path.exists(), 'New runtime manifest required')
    snapshots = path.with_suffix('.sources')
    c.require(not snapshots.exists() and c.sha(TEMPLATE) == TEMPLATE_SHA
              and c.sha(c.NATIVE/'full-pins.json') == c.OLD_SHA, 'Original runtime source changed')
    old = c.read(c.NATIVE/'full-pins.json')
    c.check_native_pins(old)
    sources = {str(p):c.sha(p) for p in source_paths()}
    snapshots.mkdir()
    saved = {}
    for name,digest in sources.items():
        target = snapshots/Path(name).name
        with target.open('xb') as stream:
            stream.write(Path(name).read_bytes())
        c.require(c.sha(target) == digest, 'Runtime source snapshot mismatch')
        saved[str(target)] = digest
    work = c.DESKTOP/('TPAIR_RUNTIME_'+uuid.uuid4().hex[:12])
    work.mkdir()
    value = dict(schema='sfl-paired-runtime-contract-v3', cases=list(CASES),phases=list(PHASES),
                 jvm_arguments=c.jvm_arguments(),resource_policy=c.POLICY,
                 fixture_resource_policy=native_envelope.fixture_policy(),fault_injection_heap_mib=56,
                 stage_seconds=30,parent_seconds=180,automatic_retries=0,
                 old_full_manifest_sha256=c.OLD_SHA,owned_template_sha256=TEMPLATE_SHA,
                 source_pins=sources,source_snapshots=saved,work=str(work),model_result='NOT_EVALUATED',
                 controller_executable_pins={name:c.sha(name) for name in sorted(controller_images())},
                 created_at_utc=datetime.now(timezone.utc).isoformat())
    with path.open('x',encoding='utf-8') as stream:
        json.dump(value,stream,indent=2)
        stream.write('\n')
    check_manifest(path,c.sha(path))
    return dict(status='RUNTIME_PREPARED_NO_CHILD',manifest=str(path),sha256=c.sha(path),work=str(work))


def arguments(old, folder, name, case):
    c.require(name in PHASES and case in CASES, 'Unknown runtime case/phase')
    jar = c.NATIVE/'tools/tla2tools-v1.7.4.jar'
    classes = folder/'classes'
    if name == 'compiler':
        flags = c.jvm_arguments()
        flags[0] = '-Xmx128m'
        return [str(Path(old['java']).with_name('javac.exe')),
                *['-J'+flag for flag in flags],'-cp',str(jar),'-d',str(classes),
                str(SOURCE_ROOT/'NodePtrOOMProbe.java')]
    if name == 'flags':
        return [old['java'],*c.jvm_arguments(),'-XX:+PrintFlagsFinal','-version']
    if name == 'sizing':
        return [old['java'],*c.sizing_arguments()]
    flags = c.jvm_arguments()
    # A separate, newly frozen fault-injection heap; the full heap is unchanged.
    flags[0] = '-Xmx56m'
    return [old['java'],*flags,'-Xms56m','-XX:ActiveProcessorCount=2','-XX:+PerfDisableSharedMem',
            '-Xlog:gc=info','-cp',str(classes)+';'+str(jar),'NodePtrOOMProbe','800000',
            '0' if case == 'normal' else '24']


def flag_values(raw):
    wanted = {'MaxHeapSize','MaxNewSize','NewRatio','ExitOnOutOfMemoryError','UseParallelGC'}
    rows = re.findall(r'^\s*\w+\s+(\w+)\s+=\s+(\S+)',raw,re.MULTILINE)
    selected = [(name,value) for name,value in rows if name in wanted]
    c.require(len(selected) == len(wanted) and {name for name,_ in selected} == wanted,
              'Missing/duplicate effective JVM flags')
    values = {name: (value == 'true' if value in ('true','false') else int(value)) for name,value in selected}
    c.require(values == dict(MaxHeapSize=15*c.GIB,MaxNewSize=240*1024**2,NewRatio=63,
                            ExitOnOutOfMemoryError=True,UseParallelGC=True), 'Effective JVM flags differ')
    return values


def probe_result(raw,case):
    c.require(case in CASES and 'PREPARED count=600000 capacity=800000' in raw
              and 'System.gc()' not in raw, 'Probe did not reach the original public growth boundary')
    marker = 'BEFORE_PUBLIC_GROW paddingMiB='+('0' if case == 'normal' else '24')
    c.require(marker in raw, 'OOM occurred before the target public call')
    lines = [line[7:] for line in raw.splitlines() if line.startswith('RESULT=')]
    oom = 'Terminating due to java.lang.OutOfMemoryError: Java heap space'
    if case == 'oom':
        c.require(not lines and oom in raw and raw.index(marker) < raw.index(oom),
                  'Expected fail-fast OOM was not observed')
        return None
    c.require(len(lines) == 1 and oom not in raw, 'Normal probe did not complete exactly once')
    result = json.loads(lines[0])
    c.require(result == dict(capacity=800000,padding_mib=0,expected_count=600001,returned_count=600001,
                            returned_capacity=1600001,missing_or_wrong=0,first_bad_index=-1,
                            first_bad_actual=-1,preserved=True,padding_still_live=0), 'Normal mappings changed')
    return result


def sizing_value(raw):
    value = json.loads(raw)
    # Exact Runtime.maxMemory from the pinned 15g/ParallelGC/NewRatio63 preflight.
    c.require(value['status'] == 'CONFIGURATION_ONLY' and value['ratio'] == 0.05
              and value['fp_bits'] == 1 and value['nested_count'] == 2
              and value['derived_aggregate_max_table_count'] == 33554432
              and value['max_memory_bytes'] == 15*c.GIB-80*1024**2, 'Original FP sizing or pinned 15g effective heap changed')
    return value


def process_kernel():
    kernel = ctypes.WinDLL('kernel32',use_last_error=True)
    kernel.OpenProcess.argtypes = [wintypes.DWORD,wintypes.BOOL,wintypes.DWORD]
    kernel.OpenProcess.restype = wintypes.HANDLE
    kernel.GetProcessId.argtypes = [wintypes.HANDLE]
    kernel.GetProcessId.restype = wintypes.DWORD
    kernel.GetProcessTimes.argtypes = [wintypes.HANDLE]+[ctypes.POINTER(wintypes.FILETIME)]*4
    kernel.GetProcessTimes.restype = wintypes.BOOL
    kernel.QueryFullProcessImageNameW.argtypes = [wintypes.HANDLE,wintypes.DWORD,wintypes.LPWSTR,ctypes.POINTER(wintypes.DWORD)]
    kernel.QueryFullProcessImageNameW.restype = wintypes.BOOL
    kernel.GetSystemTimeAsFileTime.argtypes = [ctypes.POINTER(wintypes.FILETIME)]
    kernel.GetSystemTimeAsFileTime.restype = None
    kernel.WaitForSingleObject.argtypes = [wintypes.HANDLE,wintypes.DWORD]
    kernel.WaitForSingleObject.restype = wintypes.DWORD
    kernel.CloseHandle.argtypes = [wintypes.HANDLE]
    kernel.CloseHandle.restype = wintypes.BOOL
    return kernel


def filetime(value):
    return (value.dwHighDateTime << 32)|value.dwLowDateTime


def capture_controller_identity():
    kernel = process_kernel()
    current = psutil.Process(os.getpid())
    parent_pid = current.ppid()
    before,after = wintypes.FILETIME(),wintypes.FILETIME()
    kernel.GetSystemTimeAsFileTime(ctypes.byref(before))
    handles,identities = [],[]
    try:
        for pid in (os.getpid(),parent_pid):
            handle = kernel.OpenProcess(0x1000|0x100000,False,pid)
            c.require(handle, 'Cannot hold live controller/parent identity')
            handles.append(handle)
            c.require(kernel.GetProcessId(handle) == pid and kernel.WaitForSingleObject(handle,0) == 258,
                      'Controller/parent exited before identity capture')
            values = [wintypes.FILETIME() for _ in range(4)]
            c.require(kernel.GetProcessTimes(handle,*(ctypes.byref(x) for x in values)), 'Live process times unavailable')
            size = wintypes.DWORD(32768)
            image = ctypes.create_unicode_buffer(size.value)
            c.require(kernel.QueryFullProcessImageNameW(handle,0,image,ctypes.byref(size)), 'Live process image unavailable')
            identities.append(dict(pid=pid,created_filetime=filetime(values[0]),
                                   executable=str(Path(image.value).resolve()),observed_live=True))
        c.require(current.ppid() == parent_pid and all(kernel.WaitForSingleObject(h,0) == 258 for h in handles),
                  'Immediate parent changed/exited during identity capture')
        kernel.GetSystemTimeAsFileTime(ctypes.byref(after))
        return dict(schema='sfl-live-controller-lineage-v1',self=identities[0],parent=identities[1],
                    captured_before_filetime=filetime(before),captured_after_filetime=filetime(after),
                    inherited_job_confirmed=True)
    finally:
        for handle in handles:
            kernel.CloseHandle(handle)


def check_controller(value,root,reported_pid,pins,first_created):
    c.require(value['schema'] == 'sfl-live-controller-lineage-v1' and value['inherited_job_confirmed'] is True,
              'Controller lineage/job evidence missing')
    own,parent = value['self'],value['parent']
    for identity in (own,parent):
        c.require(type(identity['pid']) is int and identity['pid'] > 0
                  and type(identity['created_filetime']) is int and identity['created_filetime'] > 0
                  and identity['observed_live'] is True, 'Controller lineage identity missing')
    before,after = value['captured_before_filetime'],value['captured_after_filetime']
    c.require(type(before) is int and type(after) is int and reported_pid == own['pid']
              and root['created_filetime'] <= own['created_filetime'] <= before <= after < first_created
              and after < root['exited_filetime'] and parent['created_filetime'] <= own['created_filetime']
              and own['pid'] != parent['pid'] and own['executable'] in pins['controller_executable_pins']
              and root['executable'] in pins['controller_executable_pins'], 'Controller lineage timing/image differs')
    held = own if own['pid'] == root['pid'] else parent
    c.require(all(held[key] == root[key] for key in ('pid','created_filetime','executable')),
              'Controller is not the held root or its direct child')
    c.require(own['pid'] == root['pid'] or own['executable'] != root['executable'],
              'Redirected interpreter must use its separately pinned image')
    return dict(kind='HELD_ROOT' if own['pid'] == root['pid'] else 'DIRECT_CHILD_OF_HELD_ROOT',
                self=dict(own),parent=dict(parent))


def run_case(path,digest,folder,case):
    _,old,work = check_manifest(path,digest)
    c.require(case in CASES and folder == work/case and folder.resolve() == folder, 'Runtime case path changed')
    native = c.load_native()
    native.assert_current_job()
    report = dict(schema='sfl-owned-runtime-case-v2',case=case,manifest_sha256=digest,phases=[],errors=[],
                  controller_pid=os.getpid(),controller_argv=list(sys.argv),
                  model_result='NOT_EVALUATED',scope='JVM_RUNTIME_FIXTURE_ONLY',status='NOT_VERIFIED')
    expected = 0 if case == 'normal' else 3
    code = 1
    try:
        report['controller_identity'] = capture_controller_identity()
        (folder/'classes').mkdir()
        with native.WindowsResources() as resources:
            base = native.saved_baseline(resources,folder/'paging-baseline.json')
            previous = base
            for name in PHASES:
                argv = arguments(old,folder,name,case)
                c.require(argv[0] in old['files'] and c.sha(argv[0]) == old['files'][argv[0]], 'Unpinned executable')
                child_pins = dict(old,java=argv[0])
                result,previous = native_envelope.run_fixture_java(native,child_pins,argv[1:],folder,name,30,resources,base,previous)
                c.require(result['actual_java_exit'] == (expected if name == 'probe' else 0)
                          and result['reason'] is None, 'Unexpected actual runtime child exit')
                report['phases'].append(dict(name=name,execution=result))
        report['effective_flags'] = flag_values((folder/'flags/stdout-stderr.log').read_text(encoding='utf-8'))
        report['sizing'] = sizing_value((folder/'sizing/stdout-stderr.log').read_text(encoding='utf-8'))
        report['probe_result'] = probe_result((folder/'probe/stdout-stderr.log').read_text(encoding='utf-8'),case)
        files = list((folder/'classes').iterdir())
        c.require(len(files) == 1 and files[0].name == 'NodePtrOOMProbe.class'
                  and files[0].is_file() and not files[0].is_symlink(), 'Unexpected compiler output')
        report['compiled_class_sha256'] = c.sha(files[0])
        report['status'] = 'NATIVE_RUNTIME_CASE_CHECKED'
        code = expected
    except Exception as error:
        report['errors'].append(repr(error))
    report['returned_exit_code'] = code
    native.save(folder/'case-result.json',report)
    print(json.dumps(report),flush=True)
    return code


def owned_case(value,expected):
    c.require(expected in (0,3) and value['status'] == ('PASS' if expected == 0 else 'FAIL')
              and value['actual_exit_code'] == expected and value['termination_requested'] is False
              and value['errors'] == [] and value['created_suspended'] is True
              and value['job_assigned_before_resume'] is True, 'Unexpected owned runtime root outcome')
    observation = value['job_observation_before_cleanup']
    c.require(observation['schema'] == 'sfl-owned-job-observation-v1'
              and observation['sequence_not_atomic'] is True, 'Unrecognized owned runtime observation')
    root = observation['root']
    c.require(root['pid'] == value['pid'] and root['owned'] is True and root['signaled'] is True
              and root['exit_code'] == expected and root['error'] is None
              and Path(root['executable']) == c.REPO/'backend/.venv/Scripts/python.exe'
              and 0 < root['created_filetime'] < root['exited_filetime']
              and (root['exited_filetime']-root['created_filetime'])/10_000_000 <= 180
              and 0 < value['elapsed_seconds'] <= 180, 'Held runtime root identity/time missing')
    drain = value['job_drain']
    c.require(drain['budget_seconds'] == 2 and drain['idle_confirmed'] is True
              and drain['observations'] and 0 <= drain['elapsed_ms'] <= 2000
              and value['job_after_cleanup'][1] == 0, 'Runtime owned cleanup incomplete')
    previous = -1
    for index,row in enumerate(drain['observations']):
        accounting,elapsed = row['accounting'],row['elapsed_ms']
        c.require(0 <= elapsed and previous <= elapsed <= drain['elapsed_ms'] and len(accounting) == 3
                  and all(type(x) is int and x >= 0 for x in accounting)
                  and ((accounting[1] == 0) == (index == len(drain['observations'])-1)), 'Invalid runtime drain')
        previous = elapsed
    return root


def process_done(pid,expected):
    c.require(type(pid) is int and 0 < pid < 2**32
              and type(expected) is int and 0 < expected < 2**64, 'Invalid runtime process identity')
    kernel = process_kernel()
    handle = kernel.OpenProcess(0x1000|0x100000,False,pid)
    if not handle:
        error = ctypes.get_last_error()
        if error == 5:
            # Access denial is not absence. Independently enumerate active PIDs;
            # any listed but unreadable identity must remain unverified.
            listed = psutil.pids()
            c.require(type(listed) is list and os.getpid() in listed
                      and all(type(value) is int and 0 <= value < 2**32 for value in listed)
                      and len(set(listed)) == len(listed), 'Invalid Windows process enumeration')
            c.require(pid not in listed, 'Runtime process is listed but identity unavailable')
            return dict(pid=pid,expected_filetime=str(expected),pid_absent=True,
                        absence_method='WINDOWS_PROCESS_ENUMERATION',open_process_error=error,
                        enumerated_pids=sorted(listed))
        c.require(error == 87,'Cannot independently observe runtime process')
        return dict(pid=pid,expected_filetime=str(expected),pid_absent=True)
    try:
        values = [wintypes.FILETIME() for _ in range(4)]
        c.require(kernel.GetProcessTimes(handle,*(ctypes.byref(x) for x in values)), 'Process identity unavailable')
        actual = (values[0].dwHighDateTime << 32)|values[0].dwLowDateTime
        if actual == expected:
            c.require(kernel.WaitForSingleObject(handle,0) == 0,'Original runtime process still running')
        return dict(pid=pid,expected_filetime=str(expected),pid_reused=actual != expected,original_not_running=True)
    finally:
        kernel.CloseHandle(handle)


def evaluate(path,digest):
    started = time.monotonic()
    pins,old,work = check_manifest(path,digest)
    native,post = c.load_native(),c.load_post()
    summary = c.read(work/'runtime-execution.json')
    c.require(summary['schema'] == 'sfl-runtime-owned-execution-v1'
              and summary['manifest_sha256'] == digest and summary['model_result'] == 'NOT_EVALUATED'
              and summary['checks'] == [dict(case='normal',actual_exit=0,active_after=0),
                                         dict(case='oom',actual_exit=3,active_after=0)], 'Runtime cases incomplete')
    results,observations,identities,classes = [],[],set(),[]
    previous_case_exit = 0
    for case in CASES:
        folder = work/case
        expected_exit = 0 if case == 'normal' else 3
        outer = c.read(folder/'outer-owned-job-result.json')
        root = owned_case(outer,expected_exit)
        c.require(previous_case_exit <= root['created_filetime'],'Runtime owned cases overlap')
        previous_case_exit = root['exited_filetime']
        observations.append(process_done(root['pid'],root['created_filetime']))
        report = c.read(folder/'case-result.json')
        expected_controller = [str(SOURCE_ROOT/'runtime_probe.py'),'--pins',str(path),'--pins-sha256',digest,
                               '--run-case',case,'--work',str(folder)]
        c.require(report['schema'] == 'sfl-owned-runtime-case-v2'
                  and report['status'] == 'NATIVE_RUNTIME_CASE_CHECKED' and report['case'] == case
                  and report['manifest_sha256'] == digest and report['model_result'] == 'NOT_EVALUATED'
                  and report['scope'] == 'JVM_RUNTIME_FIXTURE_ONLY' and report['errors'] == []
                  and report['returned_exit_code'] == expected_exit
                  and report['controller_argv'] == expected_controller
                  and [x['name'] for x in report['phases']] == list(PHASES), 'Runtime case report differs')
        first = c.read(folder/'compiler/owned-process.json')
        lineage = check_controller(report['controller_identity'],root,report['controller_pid'],pins,first['created_filetime'])
        own = lineage['self']
        if own['pid'] != root['pid']:
            observations.append(process_done(own['pid'],own['created_filetime']))
        base = c.read(folder/'paging-baseline.json')
        post.check_resource_shape(base)
        c.require(not native.utc_metadata_issues(base,base),'Invalid runtime baseline')
        previous,previous_exit = base,report['controller_identity']['captured_after_filetime']

        def sample(file,floor=3*c.GIB):
            nonlocal previous
            c.require(time.monotonic()-started < 120,'Runtime readback exceeded120 seconds')
            value = c.read(file)
            post.check_resource_shape(value)
            native.resource_guard(base,previous,value,host_floor=floor)
            previous = value

        raw_logs = {}
        for index,name in enumerate(PHASES):
            phase = folder/name
            result,identity,command = (c.read(phase/x) for x in ('execution-result.json','owned-process.json','command.json'))
            expected_argv = arguments(old,folder,name,case)
            code = expected_exit if name == 'probe' else 0
            c.require(result['actual_java_exit'] == code and result['reason'] is None
                      and 0 < result['elapsed_seconds'] < 30 and result['work'] == str(phase)
                      and report['phases'][index]['execution'] == result,'Actual runtime phase incomplete')
            c.require(command == dict(argv=expected_argv,cwd=str(phase),automatic_retries=0)
                      and identity['argv'] == expected_argv and identity['executable'] == expected_argv[0],
                      'Actual runtime executable/argv differs')
            log = phase/'stdout-stderr.log'
            c.require(c.sha(log) == result['log_sha256'],'Runtime raw log changed')
            raw_logs[name] = log.read_text(encoding='utf-8')
            sample(phase/'prelaunch-resource.json',native_envelope.fixture_policy()['java_prelaunch_bytes'])
            resources = sorted((phase/'resource-samples').glob('*.json'),key=lambda x:int(x.stem))
            c.require(type(result['memory_samples']) is int and result['memory_samples'] > 0
                      and [int(x.stem) for x in resources] == list(range(result['memory_samples'])),
                      'Runtime resource sequence incomplete')
            for file in resources:
                sample(file)
            for file in sorted(phase.glob('terminal-coverage-*.json'),key=lambda x:int(x.stem.rsplit('-',1)[1])):
                sample(file)
            terminal,peak = c.read(phase/'terminal-resource.json'),c.read(phase/'terminal-owned-memory.json')
            times = terminal['owned_java_process_times_utc']
            c.require(all(terminal.get(k) == value for k,value in previous.items())
                      and terminal['terminal_java_exit'] == code
                      and terminal['terminal_counter_utc_coverage_confirmed'] is True
                      and native.terminal_covered(terminal,times) and times['created'] == identity['created_filetime']
                      and previous_exit <= times['created'] < times['exited'] <= root['exited_filetime']
                      and 0 < (times['exited']-times['created'])/10_000_000 < 30,
                      'Runtime terminal resource/phase lifetime incomplete')
            key = (identity['pid'],identity['created_filetime'])
            c.require(key not in identities,'Runtime process identity reused between phases')
            identities.add(key)
            previous_exit = times['exited']
            observations.append(process_done(*key))
            live = sorted(phase.glob('owned-memory-*.json'),key=lambda x:int(x.stem.rsplit('-',1)[1]))
            c.require([int(x.stem.rsplit('-',1)[1]) for x in live] == list(range(1,len(resources)))
                      and terminal['terminal_owned_memory'] == peak,'Runtime memory sequence incomplete')
            memories = []
            for file in live:
                value = c.read(file)
                number = int(file.stem.rsplit('-',1)[1])
                c.require(value['resource_sample_path'] == str(resources[number-1]),'Runtime live-memory link differs')
                memories.append(value)
            memories.append(peak)
            for memory in memories:
                c.require(memory['pid'] == identity['pid'] and memory['created_filetime'] == identity['created_filetime']
                          and memory['per_process_swap'] == 'UNAVAILABLE_NOT_INFERRED_FROM_COMMIT'
                          and not native.owned_memory_issues(memory,native_envelope.fixture_policy()['resident_cap_bytes'],
                                                            native_envelope.fixture_policy()['private_commit_cap_bytes']),'Runtime memory bounds/identity differ')
            c.require(peak['peak_resident_bytes'] >= max(x['peak_resident_bytes'] for x in memories)
                      and peak['peak_commit_bytes'] >= max(x['peak_commit_bytes'] for x in memories),'Runtime OS peak regressed')
            native.storage_guard(folder,log)
        effective = flag_values(raw_logs['flags'])
        sized = sizing_value(raw_logs['sizing'])
        probe = probe_result(raw_logs['probe'],case)
        c.require(report['effective_flags'] == effective and report['sizing'] == sized
                  and report['probe_result'] == probe,'Runtime summary differs from actual logs')
        compiled = folder/'classes/NodePtrOOMProbe.class'
        c.require(list((folder/'classes').iterdir()) == [compiled] and not compiled.is_symlink()
                  and c.sha(compiled) == report['compiled_class_sha256'],'Actual compiler output changed')
        classes.append(c.sha(compiled))
        results.append(dict(case=case,actual_root_exit=expected_exit,actual_probe_exit=expected_exit,
                            controller_lineage=lineage,
                            phases=list(PHASES),effective_flags=effective,sizing=sized,probe_result=probe,
                            compiled_class_sha256=classes[-1],owned_active_after=0))
    c.require(classes[0] == classes[1],'Cases used different compiled probe bytes')
    files = []
    for file in sorted(work.rglob('*')):
        c.require(not file.is_symlink(),'Unexpected runtime symlink')
        if file.is_file():
            files.append(file)
    evidence = [path,*map(Path,pins['source_snapshots']),*files]
    c.require(time.monotonic()-started < 120,'Runtime evidence hashing budget exhausted')
    return dict(schema='sfl-owned-runtime-root-v3',status='OWNED_JVM_RUNTIME_QUALIFIED_NOT_A_MODEL_RESULT',
                scope='NORMAL_AND_VM_OOM_QUALIFICATION_ONLY',manifest_path=str(path),manifest_sha256=digest,
                model_result='NOT_EVALUATED',whole_task_pass=False,original_conditions_completed=0,
                fixture_resource_policy=native_envelope.fixture_policy(),
                cases=results,actual_processes_not_running=True,process_observations=observations,
                evidence_sha256={str(file):c.sha(file) for file in evidence},collector_sha256=c.sha(SOURCE_ROOT/'runtime_probe.py'))


def validate_receipt(path):
    value = c.read(path)
    c.require(value['schema'] == 'sfl-owned-runtime-root-v3'
              and value['status'] == 'OWNED_JVM_RUNTIME_QUALIFIED_NOT_A_MODEL_RESULT'
              and value['scope'] == 'NORMAL_AND_VM_OOM_QUALIFICATION_ONLY'
              and value['model_result'] == 'NOT_EVALUATED' and value['whole_task_pass'] is False
              and type(value['original_conditions_completed']) is int and value['original_conditions_completed'] == 0
              and native_envelope.fixture_policy_valid(value.get('fixture_resource_policy')),
              'Runtime qualification was relabeled as full completion')
    rebuilt = evaluate(Path(value['manifest_path']),value['manifest_sha256'])
    for key,expected in rebuilt.items():
        if key != 'process_observations':
            c.require(value[key] == expected,'Runtime receipt differs: '+key)
    return [path,*map(Path,rebuilt['evidence_sha256'])]


if __name__ == '__main__':
    parser = argparse.ArgumentParser()
    mode = parser.add_mutually_exclusive_group(required=True)
    mode.add_argument('--prepare',action='store_true')
    mode.add_argument('--run-case',choices=CASES)
    mode.add_argument('--audit',action='store_true')
    parser.add_argument('--pins',type=Path)
    parser.add_argument('--pins-sha256')
    parser.add_argument('--work',type=Path)
    parser.add_argument('--output',type=Path)
    args = parser.parse_args()
    if args.prepare:
        c.require(args.output is not None,'New runtime manifest output required')
        print(json.dumps(prepare(args.output)))
    elif args.run_case:
        c.require(args.pins is not None and args.pins_sha256 is not None and args.work is not None,'Case inputs required')
        raise SystemExit(run_case(args.pins,args.pins_sha256,args.work,args.run_case))
    else:
        c.require(args.pins is not None and args.pins_sha256 is not None and args.output is not None
                  and args.output.parent == PREPARATION and re.fullmatch(r'runtime-root-r[1-9][0-9]*\.json',args.output.name)
                  and not args.output.exists(),'New qualification receipt required')
        result = evaluate(args.pins,args.pins_sha256)
        with args.output.open('x',encoding='utf-8') as stream:
            json.dump(result,stream,indent=2)
            stream.write('\n')
        print(json.dumps(dict(status=result['status'],output=str(args.output),sha256=c.sha(args.output))))
