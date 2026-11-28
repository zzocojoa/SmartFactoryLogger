"""Fixed contract for two fresh checks of the SAME original full condition.

No caller-configurable model, bounds, budgets, JVM flags or acceptance limits.
This module checks inputs and log structure; it cannot grant native completion.
"""
import hashlib
import importlib.util
import json
import os
from pathlib import Path
import re
import sys

import projection_contract as projection
from policy_paths import expected_source_sha

REPO = Path(r'C:\Users\user\Documents\GitHub\SmartFactoryLogger\v2_next')
DESKTOP = Path(r'C:\Users\user\Desktop\SmartFactory')
PREP = DESKTOP/'U01_20261028_ed706747/8.3-required-output-state-r1'
PAIR = PREP/'native-paired-full-preparation-r1'
NATIVE = PREP/'native-windows-preparation-r5'
POST = PREP/'native-full-postcheck-preparation-20261117-r2'
OLD_SHA = '157b2a5e77f7a039a28e0dbb7db93b85c98700843e3460b73364096197bb0ef6'
POST_SHA = 'f48006c7bd2d08d8ffe8d6832e987e68c9d512d81a97647cf2826ba2cca58fa5'
PROPERTIES = projection.REQUIRED_PROPERTIES
GIB = 1024**3
POLICY = dict(stage_seconds=43200, parent_seconds=87600, sizing_seconds=30,
              finalization_reserve_seconds=20, heap='15g', new_ratio=63, exit_on_vm_oom=True, resident_cap_bytes=16*GIB,
              private_commit_cap_bytes=16*GIB, runtime_margin_bytes=3*GIB,
              body_startup_bytes=41*GIB//2, java_prelaunch_bytes=39*GIB//2,
              stable_startup_bytes=22078816256, stable_samples=3, stable_seconds=90,
              minimum_distinct=projection.MINIMUM_DISTINCT, expected_branches=1,
              disk_floor_bytes=50*GIB, artifact_cap_bytes=96*GIB, log_cap_bytes=64*1024**2)
SOURCES = ('projection_contract.py', 'full_contract.py', 'prepare_paired_full.py',
           'run_paired_full.py', 'audit_paired_full.py', 'postcheck_paired_sources.py',
           'invoke-paired-full.ps1', 'test_full_tools.py', 'test_pair_integration.py',
           'runtime_probe.py', 'invoke-runtime-qualification.ps1', 'NodePtrOOMProbe.java', 'test_runtime_probe.py',
           'native_envelope.py')
PROOFS = ('TemperaturePropertyCoverage.lean', 'TemperaturePropertyCoverage.statements',
          'TemperaturePropertyCoverage.mutations')
EVIDENCE = ('contract-tests-r1.json', 'lean-root-r1/whole-result.json', 'lean-root-r1/whole.stdout.log',
            'lean-root-r1/mutations-result.json', 'lean-root-r1/mutations.stdout.log',
            'lean-root-r1/native-vectors.json', 'probe-root-r4.json',
            'probe-reader-tests-r4.json', 'probe-readback-tests-r2.json',
            'runtime-r3-preparation-r1/runtime-root-r10.json')


def require(value, message):
    if not value:
        raise ValueError(message)


def sha(path):
    return hashlib.sha256(Path(path).read_bytes()).hexdigest()


def read(path):
    return json.loads(Path(path).read_text(encoding='utf-8-sig'))


def policy_valid(value):
    return (type(value) is dict and set(value) == set(POLICY)
            and all(type(value[k]) is type(v) and value[k] == v for k, v in POLICY.items()))


def source_paths():
    return ([REPO/'scripts/temperature-pair-verification'/p for p in SOURCES]
            + [REPO/'lean/Model'/p for p in PROOFS])


def check_tool_tests(path):
    require(path.parent == PAIR and re.fullmatch(r'full-tool-tests-r[1-9][0-9]*\.json', path.name),
            'Final tool-test record in preparation folder required')
    tests = read(path)
    require(tests['scope'] == 'PAIRED_FULL_TOOL_CONTRACT_ONLY' and tests['tests'] >= 20
            and tests['failures'] == tests['errors'] == tests['skipped'] == 0, 'Final tooling checks incomplete')
    require(tests['test_source_sha256'] == sha(REPO/'scripts/temperature-pair-verification/test_full_tools.py'),
            'Exact test implementation changed since qualification')
    require(all(tests['source_sha256'][str(p)] == sha(p) for p in source_paths()), 'Tool/proof source changed since tests')
    import test_runtime_probe
    fixtures = test_runtime_probe.fixture_paths()
    require(set(tests['runtime_fixture_sha256']) == set(map(str,fixtures)), 'Runtime fixture closure changed')
    require(all(tests['runtime_fixture_sha256'][str(p)] == sha(p) for p in fixtures), 'Runtime fixture changed since tests')
    return tests


def check_contract(path, expected):
    require(sys.flags.optimize == 0, 'Non-optimized Python is required')
    path = Path(path)
    require(path.name == 'contract.json' and path.parent.parent == PAIR
            and re.fullmatch(r'full-r[1-9][0-9]*', path.parent.name) is not None,
            'Unexpected immutable pair contract path')
    require(sha(path) == expected, 'Pair contract changed')
    value = read(path)
    require(value['schema'] == 'sfl-temperature-paired-full-contract-v2'
            and value['properties'] == list(PROPERTIES) and policy_valid(value['policy']),
            'Pair contract properties/policy changed')
    require(value['old_full_manifest_sha256'] == OLD_SHA
            and sha(NATIVE/'full-pins.json') == OLD_SHA, 'Original full manifest changed')
    old = read(NATIVE/'full-pins.json')
    require(len(old['files']) == 563 and len(old['current_source_pins']) == 32
            and old['mode'] == 'full-direct5', 'Original closure changed')
    require(set(value['source_pins']) == set(map(str, source_paths())), 'New source closure changed')
    expected_inputs = {str(path.parent/(p+'.cfg')) for p in PROPERTIES}
    expected_inputs.add(str(path.parent/'TemperatureOutputHandover.tla'))
    require(set(value['input_pins']) == expected_inputs, 'Pair cfg set changed')
    require(set(value['evidence_pins']) == {str(PAIR/p) for p in EVIDENCE}, 'Required preparation evidence missing')
    require(Path(value['lifecycle_work']).parent == DESKTOP
            and re.fullmatch(r'TPAIR_LIFE_[a-f0-9]{12}', Path(value['lifecycle_work']).name) is not None,
            'Unexpected lifecycle fixture path')
    tests_path = Path(value['tool_tests_path'])
    require(tests_path.parent == PAIR and re.fullmatch(r'full-tool-tests-r[1-9][0-9]*\.json', tests_path.name)
            and sha(tests_path) == value['tool_tests_sha256'], 'Final tool-test record changed')
    check_tool_tests(tests_path)
    for name, digest in {**old['files'], **value['source_pins'], **value['input_pins'],
                         **value['evidence_pins']}.items():
        target = Path(name)
        require(target.is_file() and not target.is_symlink() and sha(target) == digest,
                'Pinned input changed: '+name)
    for name, digest in old['current_source_pins'].items():
        require(expected_source_sha(REPO/name, digest) == digest, 'Bound source changed: '+name)
    model, cfg = (NATIVE/'model/TemperatureOutputHandover.tla').read_bytes(), (NATIVE/'model/direct5.cfg').read_bytes()
    for name in PROPERTIES:
        projection.validate_projection(model, cfg, (path.parent/(name+'.cfg')).read_bytes(), name)
    require((path.parent/'TemperatureOutputHandover.tla').read_bytes() == model
            and set(path.parent.glob('*.tla')) == {path.parent/'TemperatureOutputHandover.tla'},
            'Exact original colocated model without module overrides required')
    require(not any(os.environ.get(k) for k in ('JAVA_TOOL_OPTIONS', '_JAVA_OPTIONS', 'JDK_JAVA_OPTIONS', 'TLA_LIBRARY')),
            'Unreviewed JVM/module override')
    require(not (NATIVE/'tools/CommunityModules.jar').exists(), 'Unreviewed module override')
    return value, old


def check_lifecycle(pins, digest):
    work = Path(pins['lifecycle_work'])
    value = read(work/'lifecycle-result.json')
    require(value['status'] == 'OWNED_LIFECYCLE_CHECKED' and value['scope'] == 'DEVELOPMENT_FIXTURES_ONLY'
            and value['contract_sha256'] == digest and value['budget_ceiling'] == 87600
            and value['over_budget_rejected'] is True and value['model_result'] == 'NOT_EVALUATED',
            'New bounded owned lifecycle not checked')
    expected = [('normal', 0, False), ('nonzero', 23, False), ('deadline', 1, True), ('descendant', 17, True)]
    require([x['name'] for x in value['checks']] == [x[0] for x in expected]+['abrupt-controller-exit'],
            'Lifecycle fixture set changed')
    paths = [work/'lifecycle-result.json', work/'abandon/before-abandon.json']
    for index, (name, code, termination) in enumerate(expected):
        actual = read(work/name/'result.json')
        require(actual['actual_exit_code'] == code and actual['termination_requested'] is termination
                and actual['job_after_cleanup'][1] == 0
                and actual['created_suspended'] and actual['job_assigned_before_resume']
                and actual['status'] == ('PASS' if name == 'normal' else 'FAIL')
                and value['checks'][index] == dict(name=name, actual_exit=code, termination=termination, active_after=0),
                'Actual lifecycle fixture failed: '+name)
        if name == 'normal':
            load_post().check_outer(actual)
        paths.append(work/name/'result.json')
    require(value['checks'][-1] == dict(name='abrupt-controller-exit', actual_exit=23, owned_survivors=0),
            'Controller-exit ownership fixture failed')
    return paths + check_runtime_qualification()


def check_runtime_qualification():
    import runtime_readback
    return runtime_readback.validate_receipt(PAIR/'runtime-r3-preparation-r1/runtime-root-r10.json')


def check_native_pins(pins):
    for name, expected in pins['files'].items():
        path = Path(name)
        require(not path.is_symlink() and path.is_file() and sha(path) == expected,
                'Historical native input changed: '+name)
    for name, expected in pins['current_source_pins'].items():
        require(expected_source_sha(REPO/name, expected) == expected, 'Bound source changed: '+name)
    require(not (NATIVE/'tools/CommunityModules.jar').exists(), 'Unreviewed module override')
    require(not any(os.environ.get(name) for name in ('JAVA_TOOL_OPTIONS', '_JAVA_OPTIONS',
                'JDK_JAVA_OPTIONS', 'TLA_LIBRARY')), 'Unreviewed JVM/module override')


def load_native():
    sys.path.insert(0, str(NATIVE))
    spec = importlib.util.spec_from_file_location('paired_frozen_native', NATIVE/'run-native-temperature.py')
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def load_post():
    require(sha(POST/'audit_native_full.py') == POST_SHA, 'Original resource predicates changed')
    spec = importlib.util.spec_from_file_location('paired_frozen_post', POST/'audit_native_full.py')
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def jvm_arguments():
    # The pinned TLC NodePtrTable can lose mappings after caught heap OOM.
    # Fail the actual JVM before that library fallback can resume checking.
    return ['-Xmx15g', '-XX:+UseParallelGC', '-XX:NewRatio=63', '-XX:+ExitOnOutOfMemoryError']


def sizing_arguments():
    return [*jvm_arguments(), '-cp',
            str(NATIVE/'tools/compiled')+';'+str(NATIVE/'tools/tla2tools-v1.7.4.jar'),
            'tlc2.tool.fp.ResourceSizingProbe', '0.05']


def java_arguments(old, work, contract, selected):
    require(selected in PROPERTIES, 'Unknown full obligation')
    return [*jvm_arguments(), '-Dtlc2.tool.ModelChecker.vetoCleanup=true',
            '-Dtlc2.tool.queue.DiskStateQueue.BufSize=8192', '-cp', str(NATIVE/'tools/tla2tools-v1.7.4.jar'),
            'tlc2.TLC', '-workers', '8', '-fp', '116', '-seed', '-8572661684580612463',
            '-fpbits', '1', '-fpmem', '0.05', '-lncheck', 'final', '-checkpoint', '1',
            '-metadir', str(work/selected/'states'), '-config', str(contract.parent/(selected+'.cfg')),
            str(contract.parent/'TemperatureOutputHandover.tla')]


def full_log(raw):
    require('Starting recovery from checkpoint' not in raw, 'Fresh full search required')
    require(re.search(r'^Error:', raw, re.MULTILINE) is None, 'TLC reported an error')
    require(re.findall(r'^Implied-temporal checking--satisfiability problem has (\d+) branches\.$', raw, re.MULTILINE) == ['1'],
            'Exactly one original temporal obligation required')
    require('Finished computing initial states: 1 distinct state' in raw
            and 'Finished checking temporal properties' in raw
            and 'Model checking completed. No error has been found.' in raw,
            'Fresh full temporal completion is missing')
    counts = re.findall(r'^([0-9,]+) states generated, ([0-9,]+) distinct states found, ([0-9,]+) states left on queue\.$', raw, re.MULTILINE)
    require(len(counts) == 1, 'One terminal full count line required')
    result = [int(x.replace(',', '')) for x in counts[0]]
    require(result[0] >= result[1] >= POLICY['minimum_distinct'] and result[2] == 0,
            'Full search is incomplete or smaller than the original domain')
    temporal = re.findall(r'^Checking temporal properties for the complete state space with ([0-9]+) total distinct states at ', raw, re.MULTILINE)
    require(len(temporal) == 1 and int(temporal[0]) == result[1], 'Temporal graph does not cover complete BFS graph')
    return result
