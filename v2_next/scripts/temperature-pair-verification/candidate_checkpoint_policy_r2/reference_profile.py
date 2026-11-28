"""Owned, configuration-only qualification; never a full-model verdict."""
import argparse
import json
import os
from pathlib import Path
import platform
import re
import sys
import time

CODE = Path('C:\\Users\\user\\Desktop\\SmartFactory\\IDXPROFILE_20261118_98e4b56c_r2\\code')
ROOT = CODE.parent
REPO = Path(r'C:\Users\user\Documents\GitHub\SmartFactoryLogger\v2_next')
sys.path.insert(0, str(REPO/'scripts/temperature-pair-verification'))
sys.path.insert(0, str(CODE))
import historical_contract as c
from policy_paths import expected_source_sha
import native_envelope
import runtime_probe as runtime
import closure_checks

REFERENCE_SHA = 'cabdf482fc82fd57875655915bdddde70fb114645b16fa65d8eaa37123839aaf'
JVM = ['-Xmx13312m', '-XX:+UseParallelGC', '-XX:NewSize=512m', '-XX:MaxNewSize=512m',
       '-XX:+ExitOnOutOfMemoryError', '-XX:MaxHeapFreeRatio=10', '-XX:MinHeapFreeRatio=5',
       '-XX:-ShrinkHeapInSteps', '-XX:GCTimeRatio=19']
POLICY = dict(heap='13312m', resident_cap_bytes=8*c.GIB, private_commit_cap_bytes=8*c.GIB,
              runtime_margin_bytes=3*c.GIB, java_prelaunch_bytes=23*c.GIB//2,
              body_startup_bytes=25*c.GIB//2, stable_startup_bytes=25*c.GIB//2+64*1024**2,
              stable_samples=3, stable_seconds=90, parent_seconds=180, stage_seconds=30)
FLAGS = dict(MaxHeapSize=13*c.GIB, NewSize=512*1024**2, MaxNewSize=512*1024**2,
             UseParallelGC=True, ExitOnOutOfMemoryError=True, MaxHeapFreeRatio=10,
             MinHeapFreeRatio=5, ShrinkHeapInSteps=False, GCTimeRatio=19, NewRatio=2)


def save(path, value):
    with Path(path).open('x', encoding='utf-8') as stream:
        json.dump(value, stream, indent=2)
        stream.write('\n')
        stream.flush()
        os.fsync(stream.fileno())


def check(path, digest):
    c.require(sys.flags.optimize == 0 and platform.node() == 'DESKTOP-SS5CURC', 'Native nonoptimized development runtime required')
    c.require(path == ROOT/'contract.json' and c.sha(path) == digest, 'Exact profile contract required')
    plan = c.read(path)
    c.require(plan['schema'] == 'sfl-candidate-full-profile-configuration-v1'
              and plan['scope'] == 'FLAGS_AND_SIZING_ONLY_NOT_FULL_ADOPTION'
              and plan['jvm'] == JVM and plan['policy'] == POLICY
              and plan['reference_contract_sha256'] == REFERENCE_SHA, 'Configuration profile differs')
    _, old = c.check_contract(c.PAIR/'full-r6/contract.json', REFERENCE_SHA)
    for name, digest_value in plan['dependency_pins'].items():
        c.require(expected_source_sha(name, digest_value) == digest_value, 'Pinned profile dependency changed: '+name)
    for module in (c, native_envelope, runtime):
        # The original module remains part of the historical receipt.
        location = 'C:\\Users\\user\\Documents\\GitHub\\SmartFactoryLogger\\v2_next\\scripts\\temperature-pair-verification\\full_contract.py' if module is c else str(Path(module.__file__).resolve())
        c.require(location in plan['dependency_pins'], 'Unexpected imported module origin')
    for role, tree in plan['closed_trees'].items():
        closure_checks.closed_tree(Path(tree['root']), tree['files'])
    work = Path(plan['work'])
    c.require(work.parent == c.DESKTOP and work.resolve() == work
              and re.fullmatch(r'IDXPF_[a-f0-9]{12}', work.name), 'Owned profile work differs')
    return plan, old, work


def closure_record(plan, digest):
    trees = {role: closure_checks.closed_tree(Path(tree['root']), tree['files'])
             for role, tree in plan['closed_trees'].items()}
    return dict(contract_sha256=digest, observed_unix_ns=time.time_ns(), trees=trees)


def arguments(plan, old, name):
    c.require(name in ('flags', 'sizing'), 'Only flags and sizing may run')
    if name == 'flags':
        return [old['java'], *JVM, '-XX:+PrintFlagsFinal', '-version']
    trees = plan['closed_trees']
    jar = str(c.NATIVE/'tools/tla2tools-v1.7.4.jar')
    cp = trees['sizing_classes']['root']+';'+trees['overlay']['root']+';'+jar
    return [old['java'], *JVM, '-Xlog:class+load=info:file=classload.log:uptimemillis',
            '-cp', cp, 'tlc2.tool.fp.ResourceSizingProbe', '0.05']


def validate_flags(raw):
    rows = re.findall(r'^\s*\w+\s+(\w+)\s+=\s+(\S+)', raw, re.M)
    selected = [(key, value) for key, value in rows if key in FLAGS]
    c.require(len(selected) == len(FLAGS) and {key for key, _ in selected} == set(FLAGS), 'Missing or duplicate effective flags')
    values = {key: value == 'true' if value in ('true', 'false') else int(value) for key, value in selected}
    c.require(values == FLAGS, 'Effective flags differ from candidate profile')
    return values


def validate_sizing(raw):
    value = json.loads(raw)
    c.require(value['status'] == 'CONFIGURATION_ONLY' and value['ratio'] == 0.05
              and value['fp_bits'] == 1 and value['nested_count'] == 2
              and value['derived_aggregate_max_table_count'] == 33554432
              and value['max_memory_bytes'] == 13779861504, 'Actual candidate FP sizing differs from observed prefix')
    return value


def active_checker_zero():
    import psutil
    for process in psutil.process_iter(['pid', 'name', 'cmdline']):
        if (process.info['name'] or '').lower() not in ('java.exe', 'javaw.exe'):
            continue
        argv = process.info['cmdline']
        c.require(argv is not None and not any(name in argv for name in ('tlc2.TLC', 'TlcHeapDiagnostic')),
                  'Another active or unknown Java checker exists')


def phase(native, old, work, plan, digest, name, resources, base, previous):
    before = closure_record(plan, digest)
    save(work/(name+'-closure-before.json'), before)
    argv = arguments(plan, old, name)
    original, retained = native.stop_own, []
    result, failure = None, None
    def stop(process):
        if not any(process is held for held in retained):
            retained.append(process)
        return original(process)
    native.stop_own = stop
    try:
        result = native_envelope._run_java(native, old, argv[1:], work, name, 30,
                                           resources, base, previous, POLICY)
    except Exception as error:
        failure = error
    finally:
        native.stop_own = original
    held = dict(available=False, errors=[])
    try:
        c.require(len(retained) == 1 and retained[0].poll() is not None, 'One terminated held child required')
        process = retained[0]
        held.update(available=True, pid=process.pid, actual_exit=process.returncode,
                    times=native.process_times(process), memory=native.process_memory_info(process._handle))
    except Exception as error:
        held['errors'].append(repr(error))
    finally:
        retained.clear()
    save(work/name/'final-held-memory.json', held)
    save(work/(name+'-closure-after.json'), closure_record(plan, digest))
    if failure:
        raise failure
    c.require(held['available'] and not held['errors'] and held['actual_exit'] == 0
              and result[0]['actual_java_exit'] == 0 and result[0]['reason'] is None, 'Configuration child failed')
    return result


def run(path, digest):
    plan, old, work = check(path, digest)
    native = c.load_native()
    native.assert_current_job()
    report = dict(status='NOT_VERIFIED', scope=plan['scope'], contract_sha256=digest,
                  controller_pid=os.getpid(), controller_argv=list(sys.argv),
                  controller_identity=runtime.capture_controller_identity(), phases=[], errors=[],
                  model_result='NOT_EVALUATED', full_adoption=False, minimum_ram='NOT_VERIFIED')
    started = time.monotonic()
    try:
        active_checker_zero()
        with native.WindowsResources() as resources:
            base = native.saved_baseline(resources, work/'paging-baseline.json')
            previous = base
            for index in range(3):
                time.sleep(1)
                sample = native.saved_sample(resources, previous, work/f'readiness-{index}.json')
                native.resource_guard(base, previous, sample, host_floor=POLICY['body_startup_bytes'])
                c.require(sample['system_commit_available_bytes'] >= POLICY['body_startup_bytes'], 'Body commit headroom missing')
                previous = sample
            for name in ('flags', 'sizing'):
                check(path, digest)
                active_checker_zero()
                result, previous = phase(native, old, work, plan, digest, name, resources, base, previous)
                raw = (work/name/'stdout-stderr.log').read_text(encoding='utf-8')
                observed = validate_flags(raw) if name == 'flags' else validate_sizing(raw)
                report['phases'].append(dict(name=name, execution=result, observed=observed))
                print(name+'=CONFIGURATION_CAPTURED_NOT_MODEL_PASS', flush=True)
        check(path, digest)
        report['status'] = 'CONFIGURATION_CAPTURED_REQUIRES_INDEPENDENT_READBACK'
    except Exception as error:
        report['errors'].append(repr(error))
    report['elapsed_seconds'] = time.monotonic()-started
    save(work/'profile-result.json', report)
    print(json.dumps({key: report[key] for key in ('status', 'errors', 'model_result', 'full_adoption')}), flush=True)
    return 0 if not report['errors'] else 1


if __name__ == '__main__':
    parser = argparse.ArgumentParser()
    parser.add_argument('--contract', type=Path, required=True)
    parser.add_argument('--contract-sha256', required=True)
    parser.add_argument('--work', type=Path, required=True)
    options = parser.parse_args()
    c.require(options.work == Path(c.read(options.contract)['work']), 'Explicit owned work differs')
    raise SystemExit(run(options.contract, options.contract_sha256))
