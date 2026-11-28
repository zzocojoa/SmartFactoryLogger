"""Observe singleton TLC branches and named temporal mutations, in an owned job.

This is a small tool-parity experiment, never a replacement for direct5. The
old runner/resource code and its entire tool closure are checked and reused
without editing them. The caller must use invoke-pair-probe.ps1.
"""
import argparse
import hashlib
import importlib.util
import json
from pathlib import Path
import re
import sys
import time

REPO = Path(r'C:\Users\user\Documents\GitHub\SmartFactoryLogger\v2_next')
DESKTOP = Path(r'C:\Users\user\Desktop\SmartFactory')
PREP = DESKTOP/'U01_20261028_ed706747/8.3-required-output-state-r1'
NATIVE = PREP/'native-windows-preparation-r5'
MANIFEST = PREP/'native-paired-full-preparation-r1/probe-pins-r4.json'
OLD_PIN_SHA = '157b2a5e77f7a039a28e0dbb7db93b85c98700843e3460b73364096197bb0ef6'
PROPERTIES = ('DrainTerminates', 'CallerReturns')
GIB = 1024**3


def require(condition, message):
    if not condition:
        raise ValueError(message)


def sha(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()


def check_manifest(expected):
    require(sys.flags.optimize == 0, 'Non-optimized Python is required')
    require(sha(MANIFEST) == expected, 'Probe manifest changed')
    value = json.loads(MANIFEST.read_text(encoding='utf-8'))
    require(value['schema'] == 'sfl-temperature-singleton-probe-pins-v1', 'Wrong probe scope')
    require(value['old_full_manifest_sha256'] == OLD_PIN_SHA, 'Original binding changed')
    require(sha(NATIVE/'full-pins.json') == OLD_PIN_SHA, 'Original manifest changed')
    old = json.loads((NATIVE/'full-pins.json').read_text(encoding='utf-8'))
    for name, expected_sha in {**old['files'], **value['files']}.items():
        path = Path(name)
        require(path.is_file() and not path.is_symlink() and sha(path) == expected_sha,
                'Pinned file changed: '+name)
    for name, expected_sha in old['current_source_pins'].items():
        require(sha(REPO/name) == expected_sha, 'Current source changed: '+name)
    require(value['stage_seconds'] == 120 and value['total_seconds'] == 900,
            'Probe budgets changed')
    return value, old


def singleton_cfg(original, selected):
    require(selected in PROPERTIES, 'Unknown singleton property')
    clause = b'PROPERTIES DrainTerminates CallerReturns'
    require(original.count(clause) == 1, 'Original small property clause changed')
    return original.replace(clause, b'PROPERTIES '+selected.encode('ascii'), 1)


def mutate_model(original, selected):
    require(selected in PROPERTIES, 'Unknown named mutation')
    before = (b'/\\ p.pc = "wait" /\\ ~p.terminal' if selected == 'DrainTerminates'
              else b'CallerReturn ==\n  /\\ caller = "waiting"')
    require(original.count(before) == 1, 'Named original mutation site changed')
    return original.replace(before, before+b' /\\ FALSE', 1)


def inspect_log(raw, actual_exit, selected, *, negative):
    """Inspect actual probe output; no assertion about the full domain."""
    require(selected in PROPERTIES, 'Unknown property')
    require('Starting recovery from checkpoint' not in raw, 'Recovery is forbidden')
    require('Finished computing initial states: 1 distinct state' in raw,
            'Fresh original initial state is missing')
    branches = re.findall(r'^Implied-temporal checking--satisfiability problem has (\d+) branches\.$',
                          raw, re.MULTILINE)
    require(len(branches) == 1 and int(branches[0]) > 0, 'Branch observation is missing or ambiguous')
    errors = [line for line in raw.splitlines() if line.startswith('Error:')]
    if negative:
        require(actual_exit == 13, 'Named temporal mutant did not return temporal exit13')
        require(errors == ['Error: Temporal properties were violated.',
                           'Error: The following behavior constitutes a counter-example:'],
                'Mutant failed for something other than the temporal obligation')
        require('State 1:' in raw and ('Back to state' in raw or 'Stuttering' in raw),
                'Concrete temporal counterexample is missing')
        return dict(selected_property=selected, branches=int(branches[0]),
                    verdict='NAMED_TEMPORAL_MUTANT_DETECTED', actual_java_exit=actual_exit)
    require(actual_exit == 0 and not errors, 'Positive probe did not finish successfully')
    require('Finished checking temporal properties' in raw
            and 'Model checking completed. No error has been found.' in raw,
            'Positive temporal completion is missing')
    complete = re.findall(r'^Checking (?:(\d+) branches of )?temporal properties for the complete state space with (\d+) total distinct states at ',
                          raw, re.MULTILINE)
    # TLC 2.19 omits "1 branches of" for a singleton final check. A plural
    # initial tableau still requires an explicit matching final branch count.
    require(len(complete) == 1 and int(complete[0][0] or '1') == int(branches[0]),
            'Final branch check differs from its initial branch observation')
    counts = re.findall(r'^([0-9,]+) states generated, ([0-9,]+) distinct states found, ([0-9,]+) states left on queue\.$',
                        raw, re.MULTILINE)
    require(len(counts) == 1, 'One terminal count line is required')
    values = [int(n.replace(',', '')) for n in counts[0]]
    require(values[0] >= values[1] == 5916 and values[2] == 0,
            'Small original state space changed or is incomplete')
    require(int(complete[0][1]) == values[1]*int(branches[0]),
            'Final temporal graph size differs from the complete BFS graph')
    return dict(selected_property=selected, branches=int(branches[0]), final_counts=values,
                temporal_total_distinct_states=int(complete[0][1]),
                verdict='SMALL_SINGLETON_COMPLETE', actual_java_exit=actual_exit)


def load_runtime():
    sys.path.insert(0, str(NATIVE))
    spec = importlib.util.spec_from_file_location('frozen_pair_probe_runtime', NATIVE/'run-native-temperature.py')
    runtime = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(runtime)
    return runtime


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument('--work', required=True, type=Path)
    parser.add_argument('--manifest-sha256', required=True)
    args = parser.parse_args()
    value, old = check_manifest(args.manifest_sha256)
    work = args.work.resolve()
    require(work.parent == DESKTOP and work.name.startswith('TPAIR_PROBE_'), 'Unexpected probe path')
    runtime = load_runtime()
    runtime.assert_current_job()
    runtime.check_pins(old)
    report = dict(schema='sfl-temperature-singleton-probe-v1',
                  scope='SMALL_NATIVE_TOOL_PARITY_AND_MUTATIONS_ONLY',
                  status='NOT_VERIFIED', model_result='NOT_EVALUATED',
                  original_full_cases_completed=0, cases=[], errors=[],
                  manifest_sha256=args.manifest_sha256)
    started = time.monotonic()
    try:
        model = (NATIVE/'model/TemperatureOutputHandover.tla').read_bytes()
        cfg = (NATIVE/'model/direct1.cfg').read_bytes()
        inputs = work/'inputs'
        inputs.mkdir()
        pins = dict(old, mode='environment-smoke', heap='512m',
                    resident_cap_bytes=GIB, private_commit_cap_bytes=GIB)
        with runtime.WindowsResources() as resources:
            base = runtime.saved_baseline(resources, work/'paging-baseline.json')
            previous = base
            for selected, negative in [(p, n) for n in (False, True) for p in PROPERTIES]:
                name = selected+('-negative' if negative else '-positive')
                target = inputs/name
                target.mkdir()
                content = model
                if negative:
                    content = mutate_model(model, selected)
                model_path, cfg_path = target/'TemperatureOutputHandover.tla', target/'MC.cfg'
                model_path.write_bytes(content)
                cfg_path.write_bytes(singleton_cfg(cfg, selected))
                argv = ['-Xmx512m', '-XX:+UseParallelGC',
                        '-Dtlc2.tool.ModelChecker.vetoCleanup=true',
                        '-Dtlc2.tool.queue.DiskStateQueue.BufSize=8192',
                        '-cp', str(NATIVE/'tools/tla2tools-v1.7.4.jar'), 'tlc2.TLC',
                        '-workers', '8', '-fp', '116', '-seed', '-8572661684580612463',
                        '-fpbits', '1', '-fpmem', '0.05', '-lncheck', 'final',
                        '-checkpoint', '1', '-metadir', str(work/name/'states'),
                        '-config', str(cfg_path), str(model_path)]
                if negative:
                    # A planted missing-progress step can also deadlock. This
                    # negative-only option asks TLC to produce the named LTL
                    # counterexample instead of stopping at the deadlock.
                    argv.insert(argv.index('-workers'), '-deadlock')
                result, previous = runtime.run_java(pins, argv, work, name,
                    value['stage_seconds'], GIB, resources, base, previous)
                raw = (work/name/'stdout-stderr.log').read_text(encoding='utf-8')
                inspected = inspect_log(raw.replace('\r\n', '\n'), result['actual_java_exit'],
                                        selected, negative=negative)
                inspected.update(name=name, model_sha256=sha(model_path),
                                 cfg_sha256=sha(cfg_path), log_sha256=result['log_sha256'],
                                 execution=result)
                report['cases'].append(inspected)
                require(time.monotonic()-started < value['total_seconds'], 'Total probe budget exhausted')
                print(name+'='+inspected['verdict'], flush=True)
        check_manifest(args.manifest_sha256)
        require(report['cases'][0]['final_counts'][1] == report['cases'][1]['final_counts'][1],
                'Projected transition graph counts differ')
        report['status'] = 'PROBE_OBSERVATIONS_COMPLETE_REQUIRES_ROOT_READBACK'
    except Exception as error:
        report['errors'].append(repr(error))
    report['elapsed_seconds'] = time.monotonic()-started
    runtime.save(work/'probe-result.json', report)
    print(json.dumps(report, ensure_ascii=True), flush=True)
    return 0 if report['status'] == 'PROBE_OBSERVATIONS_COMPLETE_REQUIRES_ROOT_READBACK' else 1


if __name__ == '__main__':
    raise SystemExit(main())
