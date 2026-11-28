"""Independent terminal readback of the four SMALL singleton tool probes.

Reuses frozen resource/ownership predicates, not the old full-case acceptance
function. Never emits a full-temperature-condition or Task 8.3 PASS.
"""
import argparse
import importlib.util
import json
from pathlib import Path
import re
import sys

import probe_singletons as p

POST = p.PREP/'native-full-postcheck-preparation-20261117-r2/audit_native_full.py'
POST_SHA = 'f48006c7bd2d08d8ffe8d6832e987e68c9d512d81a97647cf2826ba2cca58fa5'


def read(path):
    return json.loads(path.read_text(encoding='utf-8-sig'))


def load_post():
    p.require(p.sha(POST) == POST_SHA, 'Original root predicates changed')
    spec = importlib.util.spec_from_file_location('frozen_probe_post_predicates', POST)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def audit(work, manifest_sha):
    p.require(sys.flags.optimize == 0, 'Non-optimized reader required')
    work = work.resolve()
    p.require(work.parent == p.DESKTOP and work.name.startswith('TPAIR_PROBE_'), 'Wrong probe directory')
    manifest, old = p.check_manifest(manifest_sha)
    report = read(work/'probe-result.json')
    p.require(report['schema'] == 'sfl-temperature-singleton-probe-v1'
              and report['status'] == 'PROBE_OBSERVATIONS_COMPLETE_REQUIRES_ROOT_READBACK'
              and report['scope'] == 'SMALL_NATIVE_TOOL_PARITY_AND_MUTATIONS_ONLY'
              and report['manifest_sha256'] == manifest_sha and not report['errors']
              and report['model_result'] == 'NOT_EVALUATED'
              and report['original_full_cases_completed'] == 0,
              'Probe summary is incomplete or claims full-model verification')
    p.require(0 < report['elapsed_seconds'] < 900, 'Probe controller budget changed')
    post = load_post()
    outer = read(work/'outer-owned-job-result.json')
    post.check_outer(outer)
    root = outer['job_observation_before_cleanup']['root']
    p.require(outer['elapsed_seconds'] <= 900
              and (root['exited_filetime']-root['created_filetime'])/10_000_000 <= 900,
              'Small probe exceeded its own total budget')
    runtime = post.load_controller()
    base = read(work/'paging-baseline.json')
    post.check_resource_shape(base)
    p.require(not runtime.utc_metadata_issues(base, base), 'Bad baseline UTC')
    previous = base
    sample_count = 0
    previous_java_exit = root['created_filetime']
    java_identities = set()
    evidence = [work/'probe-result.json', work/'outer-owned-job-result.json',
                work/'paging-baseline.json', p.MANIFEST, POST]

    def sample(path):
        nonlocal previous, sample_count
        value = read(path)
        post.check_resource_shape(value)
        runtime.resource_guard(base, previous, value)
        previous = value
        sample_count += 1
        return value

    expected_cases = [name+('-negative' if negative else '-positive')
                      for negative in (False, True) for name in p.PROPERTIES]
    p.require([v['name'] for v in report['cases']] == expected_cases, 'Wrong or duplicate probe case set')
    stages = []
    original_model = (p.NATIVE/'model/TemperatureOutputHandover.tla').read_bytes()
    original_cfg = (p.NATIVE/'model/direct1.cfg').read_bytes()
    for index, record in enumerate(report['cases']):
        negative = index >= 2
        selected = p.PROPERTIES[index % 2]
        name = record['name']
        folder = work/name
        execution = read(folder/'execution-result.json')
        identity, command = read(folder/'owned-process.json'), read(folder/'command.json')
        expected_exit = 13 if negative else 0
        p.require(record['execution'] == execution and execution['reason'] is None
                  and execution['actual_java_exit'] == expected_exit
                  and Path(execution['work']).resolve() == folder
                  and 0 < execution['elapsed_seconds'] < 120, 'Execution scope/exit/budget mismatch')
        model_path, cfg_path = work/'inputs'/name/'TemperatureOutputHandover.tla', work/'inputs'/name/'MC.cfg'
        expected_model = p.mutate_model(original_model, selected) if negative else original_model
        p.require(model_path.read_bytes() == expected_model
                  and cfg_path.read_bytes() == p.singleton_cfg(original_cfg, selected),
                  'Actual model/cfg differs from the selected original singleton/mutation')
        p.require(record['model_sha256'] == p.sha(model_path)
                  and record['cfg_sha256'] == p.sha(cfg_path), 'Probe input hashes changed')
        argv = [old['java'], '-Xmx512m', '-XX:+UseParallelGC',
                '-Dtlc2.tool.ModelChecker.vetoCleanup=true', '-Dtlc2.tool.queue.DiskStateQueue.BufSize=8192',
                '-cp', str(p.NATIVE/'tools/tla2tools-v1.7.4.jar'), 'tlc2.TLC',
                '-workers', '8', '-fp', '116', '-seed', '-8572661684580612463',
                '-fpbits', '1', '-fpmem', '0.05', '-lncheck', 'final', '-checkpoint', '1',
                '-metadir', str(folder/'states'), '-config', str(cfg_path), str(model_path)]
        if negative:
            argv.insert(argv.index('-workers'), '-deadlock')
        p.require(command['argv'] == identity['argv'] == argv
                  and Path(command['cwd']).resolve() == folder and command['automatic_retries'] == 0
                  and Path(identity['executable']).resolve() == Path(old['java']).resolve(),
                  'Probe Java identity/arguments changed')
        log = folder/'stdout-stderr.log'
        p.require(p.sha(log) == execution['log_sha256'] == record['log_sha256'], 'Raw log changed')
        observed = p.inspect_log(log.read_text(encoding='utf-8'), expected_exit, selected, negative=negative)
        p.require(all(record[k] == v for k, v in observed.items()) and observed['branches'] == 1,
                  'Actual singleton branch/outcome differs from summary')
        sample(folder/'prelaunch-resource.json')
        files = sorted((folder/'resource-samples').glob('*.json'), key=lambda x:int(x.stem))
        p.require(type(execution['memory_samples']) is int
                  and [int(x.stem) for x in files] == list(range(execution['memory_samples'])),
                  'Resource chain gap')
        for file in files:
            sample(file)
        for file in sorted(folder.glob('terminal-coverage-*.json'), key=lambda x:int(x.stem.rsplit('-', 1)[1])):
            sample(file)
        terminal, memory = read(folder/'terminal-resource.json'), read(folder/'terminal-owned-memory.json')
        p.require(all(terminal.get(k) == v for k, v in previous.items()), 'Terminal resource is not the last sample')
        times = terminal['owned_java_process_times_utc']
        p.require(terminal['terminal_java_exit'] == expected_exit
                  and terminal['terminal_counter_utc_coverage_confirmed'] is True
                  and times['created'] == identity['created_filetime']
                  and runtime.terminal_covered(terminal, times)
                  and (times['exited']-times['created'])/10_000_000 < 120,
                  'Actual Java exit lacks bounded resource-provider coverage')
        java_identity = (identity['pid'], identity['created_filetime'])
        p.require(java_identity not in java_identities
                  and previous_java_exit <= times['created'] < times['exited'] <= root['exited_filetime'],
                  'Java identity/lifetime is reused, overlapping or outside this outer controller')
        java_identities.add(java_identity)
        previous_java_exit = times['exited']
        banners = re.findall(r'\[pid: (\d+)\]', log.read_text(encoding='utf-8'))
        p.require(banners == [str(identity['pid'])], 'Actual TLC banner PID differs from the owned Java')
        p.require(terminal['terminal_owned_memory'] == memory, 'Terminal OS memory differs')
        live_paths = sorted(folder.glob('owned-memory-*.json'), key=lambda x:int(x.stem.rsplit('-', 1)[1]))
        # These small parity probes require an unbroken live observation map.
        # The frozen collector can encounter an unrecorded NoSuchProcess race;
        # that evidence would be NOT VERIFIED, never silently accepted here.
        p.require([int(x.stem.rsplit('-', 1)[1]) for x in live_paths]
                  == list(range(1, execution['memory_samples'])), 'Live memory observation map is incomplete')
        memories = [read(x) for x in live_paths]+[memory]
        for file, live in zip(live_paths, memories[:-1]):
            number = int(file.stem.rsplit('-', 1)[1])
            p.require(Path(live['resource_sample_path']).resolve() == files[number-1],
                      'Live memory record is not linked to its own resource sample')
        for value in memories:
            p.require(value['pid'] == identity['pid']
                      and value['created_filetime'] == identity['created_filetime']
                      and value['per_process_swap'] == 'UNAVAILABLE_NOT_INFERRED_FROM_COMMIT'
                      and not runtime.owned_memory_issues(value, p.GIB, p.GIB),
                      'Owned memory identity/cap/scope changed')
        p.require(memory['peak_resident_bytes'] >= max(x['peak_resident_bytes'] for x in memories)
                  and memory['peak_commit_bytes'] >= max(x['peak_commit_bytes'] for x in memories),
                  'Actual terminal peak regressed')
        evidence.extend(folder/x for x in ('command.json', 'owned-process.json', 'execution-result.json',
                        'stdout-stderr.log', 'terminal-resource.json', 'terminal-owned-memory.json'))
        evidence.extend((model_path, cfg_path))
        evidence.extend(files)
        evidence.extend(live_paths)
        evidence.extend(folder.glob('terminal-coverage-*.json'))
        evidence.append(folder/'prelaunch-resource.json')
        runtime.storage_guard(work, log)
        stages.append(dict(name=name, selected_property=selected, negative=negative,
                           actual_java_exit=expected_exit, branches=observed['branches'],
                           final_counts=observed.get('final_counts'), process_times=times,
                           terminal_peak_resident_bytes=memory['peak_resident_bytes'],
                           terminal_peak_commit_bytes=memory['peak_commit_bytes']))
    p.require(stages[0]['final_counts'] == stages[1]['final_counts'], 'Small projection graph parity changed')
    p.check_manifest(manifest_sha)
    p.require(p.sha(POST) == POST_SHA, 'Original predicates changed during readback')
    return dict(schema='sfl-temperature-singleton-probe-root-v1',
                status='SMALL_SINGLETON_PARITY_AND_NAMED_NEGATIVES_CHECKED',
                scope='SMALL_NATIVE_TOOL_PATH_ONLY', work=str(work),
                original_full_cases_completed=0, model_result='NOT_EVALUATED',
                unchanged_old_tools=len(old['files']), unchanged_current_sources=len(old['current_source_pins']),
                stages=stages, resource_samples=sample_count, final_owned_active=outer['job_after_cleanup'][1],
                linux_source_postcheck='NOT_EVALUATED', current_source_commit_binding='NOT_EVALUATED',
                evidence_sha256={str(x):p.sha(x) for x in evidence},
                collector_sha256=p.sha(Path(__file__)))


if __name__ == '__main__':
    parser = argparse.ArgumentParser()
    parser.add_argument('--work', required=True, type=Path)
    parser.add_argument('--manifest-sha256', required=True)
    parser.add_argument('--output', required=True, type=Path)
    args = parser.parse_args()
    result = audit(args.work, args.manifest_sha256)
    with args.output.open('x', encoding='utf-8') as stream:
        json.dump(result, stream, indent=2)
        stream.write('\n')
    print(json.dumps(dict(status=result['status'], stages=result['stages'],
                         resource_samples=result['resource_samples'], final_owned_active=result['final_owned_active'],
                         original_full_cases_completed=0, output=str(args.output)), ensure_ascii=True))
