"""Experimental full checker contract; preserves the immutable stock reference."""
import importlib.util
import os
from pathlib import Path
import re
import sys
import time

CODE = Path(__file__).resolve().parent
REPO = CODE.parents[2]
PROFILE = Path(r'C:\Users\user\Desktop\SmartFactory\IDXPROFILE_20261118_98e4b56c_r2')
sys.path.insert(0, str(CODE.parent))
spec = importlib.util.spec_from_file_location('qualified_full_profile', PROFILE/'code/profile.py')
p = importlib.util.module_from_spec(spec)
spec.loader.exec_module(p)
c = p.c
GIB = c.GIB
PROFILE_SHA = '2acd5b8804d74daa500908b6b9519bcaa04c894313cb659bd8e2dc90bcc2e2b4'
PROFILE_RECEIPT_SHA = '6a4dc93ff3a1c22e7bfa5c8ef2939be8c9c163ffd176c34d2bf93c1023fcac5a'
POLICY = dict(p.POLICY, parent_seconds=87600, stage_seconds=43200,
              finalization_reserve_seconds=20, disk_floor_bytes=50*GIB,
              artifact_cap_bytes=96*GIB, log_cap_bytes=64*1024**2)
CASES = {
    'fixture': dict(cfg='direct1.cfg', workers=8, fp=116, seed='-8572661684580612463',
                    seconds=120, branches=2, distinct=5916, temporal_distinct=11832),
    'shipped-small3': dict(cfg='shipped-small3.cfg', workers=8, fp=17, seed='-4685286266038446160',
                          seconds=21600, branches=2, distinct=36202260, temporal_distinct=72404520),
    'DrainTerminates': dict(cfg='DrainTerminates.cfg', workers=8, fp=116, seed='-8572661684580612463',
                           seconds=43200, branches=1, distinct=None, temporal_distinct=None),
    'CallerReturns': dict(cfg='CallerReturns.cfg', workers=8, fp=116, seed='-8572661684580612463',
                         seconds=43200, branches=1, distinct=None, temporal_distinct=None),
}
ACTIONS = {
    'fixture': dict(cases=['fixture'], parent_seconds=300, prefix='IDXCFX_'),
    'shipped': dict(cases=['shipped-small3'], parent_seconds=22800, prefix='IDXSHIP_'),
    'pair': dict(cases=['DrainTerminates','CallerReturns'], parent_seconds=87600, prefix='IDXDIRECT_'),
}
SOURCES = ('candidate_contract.py','run_candidate.py','audit_candidate.py','test_candidate.py',
           'prepare_candidate.py','invoke-candidate.ps1','memory_capture.py')


def require(value, message):
    c.require(value, message)


def save(path, value):
    p.save(path, value)


def pin_tree(root):
    return dict(root=str(root), files={str(path.relative_to(root)):c.sha(path)
        for path in sorted(root.rglob('*')) if path.is_file()})


def typed_equal(value, expected):
    if type(value) is not type(expected):
        return False
    if type(expected) is dict:
        return set(value) == set(expected) and all(typed_equal(value[key], expected[key]) for key in expected)
    if type(expected) is list:
        return len(value) == len(expected) and all(typed_equal(a,b) for a,b in zip(value,expected))
    return value == expected


def check(path, digest):
    require(sys.flags.optimize == 0 and path.name == 'contract.json' and path.parent.parent == c.DESKTOP
        and re.fullmatch(r'IDXFULL_[a-f0-9]{12}', path.parent.name) and c.sha(path) == digest,
        'Exact new experimental full contract required')
    plan = c.read(path)
    require(plan['schema'] == 'sfl-experimental-index-full-v1' and typed_equal(plan['policy'], POLICY)
        and typed_equal(plan['cases'], CASES) and typed_equal(plan['actions'], ACTIONS)
        and plan['reference_contract_sha256'] == p.REFERENCE_SHA
        and plan['profile_contract_sha256'] == PROFILE_SHA
        and plan['profile_receipt_sha256'] == PROFILE_RECEIPT_SHA,
        'Experimental checker policy/obligations differ')
    profile_plan, old, _ = p.check(PROFILE/'contract.json', PROFILE_SHA)
    require(c.sha(PROFILE/'profile-readback-r2.json') == PROFILE_RECEIPT_SHA, 'Qualified profile receipt changed')
    require(plan['old_full_manifest_sha256'] == c.OLD_SHA and set(plan['works']) == set(ACTIONS), 'Work/old reference differs')
    lifecycle = Path(plan['lifecycle_work'])
    require(lifecycle.parent == c.DESKTOP and lifecycle.resolve() == lifecycle
        and re.fullmatch(r'TPAIR_LIFE_[a-f0-9]{12}',lifecycle.name), 'Unexpected owned lifecycle path')
    for action, description in ACTIONS.items():
        work = Path(plan['works'][action])
        require(work.parent == c.DESKTOP and work.resolve() == work
            and re.fullmatch(description['prefix']+r'[a-f0-9]{12}', work.name), 'Unexpected owned work')
    require(set(plan['closed_trees']) == {'code','inputs','overlay','sizing_classes','profile_code'}, 'Closed tree roles differ')
    expected_code = {str(CODE/name) for name in SOURCES}
    require(set(plan['source_pins']) == expected_code and set(plan['closed_trees']['code']['files']) == set(SOURCES)
        and Path(plan['closed_trees']['code']['root']) == CODE, 'Exact new source closure required')
    require(set(plan['source_snapshots']) == {str(path.parent/'source-snapshots'/name) for name in SOURCES},
        'Exact archived source set required')
    for name in SOURCES:
        snapshot = path.parent/'source-snapshots'/name
        require(c.sha(snapshot) == plan['source_snapshots'][str(snapshot)] == plan['source_pins'][str(CODE/name)],
            'Archived source bytes differ')
    for role in ('overlay','sizing_classes'):
        require(plan['closed_trees'][role] == profile_plan['closed_trees'][role], 'Qualified class tree differs')
    require(plan['closed_trees']['profile_code'] == profile_plan['closed_trees']['code'], 'Qualified helper closure differs')
    for name, expected in {**plan['source_pins'],**plan['dependency_pins'],**plan['input_pins'],**plan['evidence_pins']}.items():
        require(c.sha(name) == expected, 'Experimental input changed: '+name)
    for tree in plan['closed_trees'].values():
        p.closure_checks.closed_tree(Path(tree['root']), tree['files'])
    inputs = path.parent/'inputs'
    require(Path(plan['input_directory']) == inputs and Path(plan['closed_trees']['inputs']['root']) == inputs
        and set(plan['closed_trees']['inputs']['files']) == {'TemperatureOutputHandover.tla',*[x['cfg'] for x in CASES.values()]},
        'Exact model/configuration closure required')
    model = (inputs/'TemperatureOutputHandover.tla').read_bytes()
    require(model == (c.PAIR/'full-r6/TemperatureOutputHandover.tla').read_bytes(), 'Original model changed')
    for name in c.PROPERTIES:
        require((inputs/CASES[name]['cfg']).read_bytes() == (c.PAIR/'full-r6'/(name+'.cfg')).read_bytes(), 'Original singleton changed')
    require(c.sha(inputs/'shipped-small3.cfg') == '4c26945757cb76c20474b1a0472023f30b921f841be935e3f772af8fb67ab0bb',
        'Original shipped input changed')
    require(c.sha(inputs/'direct1.cfg') == '15c5c58264d5b2c7d75e1a302b56ecb9a7e73af94bdb9fa4222c82e4c71ea06a',
        'Original bounded qualification input changed')
    require(not any(os.environ.get(name) for name in ('JAVA_TOOL_OPTIONS','_JAVA_OPTIONS','JDK_JAVA_OPTIONS','TLA_LIBRARY')),
        'Unreviewed Java/module override')
    return plan, old


def closure(plan, digest):
    return dict(contract_sha256=digest, observed_unix_ns=time.time_ns(),
        trees={key:p.closure_checks.closed_tree(Path(tree['root']),tree['files']) for key,tree in plan['closed_trees'].items()})


def arguments(plan, old, work, name):
    require(name in CASES or name in ('flags','sizing'), 'Unknown experimental phase')
    if name in ('flags','sizing'):
        return p.arguments(dict(closed_trees=plan['closed_trees']), old, name)
    case = CASES[name]
    jar = str(c.NATIVE/'tools/tla2tools-v1.7.4.jar')
    return [old['java'], *p.JVM, '-Dtlc2.tool.ModelChecker.vetoCleanup=true',
        '-Dtlc2.tool.queue.DiskStateQueue.BufSize=8192',
        '-Dsfl.index.storageRoot='+str(work/('index-'+name)),
        '-Xlog:class+load=info:file=classload.log:uptimemillis',
        '-cp', plan['closed_trees']['overlay']['root']+';'+jar,
        'tlc2.TLC','-workers',str(case['workers']),'-fp',str(case['fp']),'-seed',case['seed'],
        '-fpbits','1','-fpmem','0.05','-lncheck','final','-checkpoint','1',
        '-metadir',str(work/name/'states'),'-config',str(Path(plan['input_directory'])/case['cfg']),
        str(Path(plan['input_directory'])/'TemperatureOutputHandover.tla')]


def final_log(raw, name):
    require(name in CASES, 'Unknown completed case')
    case = CASES[name]
    forbidden = ('Starting recovery from checkpoint','OutOfMemoryError','SFL_INDEX_STORAGE_FATAL',
        'SFL_TABLEAU_STORAGE_FATAL','Deadlock reached','Parsing or semantic analysis failed',
        'java.io.IOException','java.io.EOFException','Exception in thread')
    require(not any(word in raw for word in forbidden) and re.search(r'^Error:',raw,re.M) is None,
        'Runtime error/recovery is not model completion')
    require(re.findall(r'^Implied-temporal checking--satisfiability problem has (\d+) branches\.$',raw,re.M) == [str(case['branches'])]
        and 'Finished computing initial states: 1 distinct state' in raw
        and 'Finished checking temporal properties' in raw
        and 'Model checking completed. No error has been found.' in raw, 'Required final temporal completion missing')
    if name in c.PROPERTIES:
        return c.full_log(raw)
    found = re.findall(r'^([0-9,]+) states generated, ([0-9,]+) distinct states found, ([0-9,]+) states left on queue\.$',raw,re.M)
    require(len(found) == 1, 'One complete terminal count required')
    counts = [int(value.replace(',','')) for value in found[0]]
    temporal = re.findall(r'^Checking 2 branches of temporal properties for the complete state space with ([0-9,]+) total distinct states at ',raw,re.M)
    require(counts[0] >= counts[1] == case['distinct'] and counts[2] == 0
        and len(temporal) == 1 and int(temporal[0].replace(',','')) == case['temporal_distinct'],
        'Incomplete/wrong joint graph')
    return counts


def class_origins(text, plan, *, require_tableau):
    jar = 'file:/'+(c.NATIVE/'tools/tla2tools-v1.7.4.jar').as_posix()
    require(re.findall(r'tlc2\.TLC source: ([^\r\n]+)',text) == [jar], 'Actual TLC origin differs')
    overlay = 'file:/'+Path(plan['closed_trees']['overlay']['root']).as_posix()+'/'
    seen = []
    for relative in plan['closed_trees']['overlay']['files']:
        name = str(Path(relative).with_suffix('')).replace('\\','.').replace('/','.')
        origins = re.findall(re.escape(name)+r' source: ([^\r\n]+)',text)
        if origins:
            require(origins == [overlay], 'Actual overlay class origin differs: '+name)
            seen.append(name)
    require(not require_tableau or {'tlc2.tool.liveness.TableauNodePtrTable','tlc2.tool.liveness.TableauDiskGraph'} <= set(seen),
        'Required tableau adapter not loaded')
    return seen


def admission(path, digest, plan, expected):
    receipt = path.parent/'fixture-readback.json'
    require(type(expected) is str and re.fullmatch(r'[a-f0-9]{64}',expected)
        and c.sha(receipt) == expected, 'Exact bounded qualification receipt hash required')
    value = c.read(receipt)
    require(value['status'] == 'CANDIDATE_NATIVE_CONDITIONS_VERIFIED_REQUIRES_SOURCE_POSTCHECK'
        and value['action'] == 'fixture' and value['contract_sha256'] == digest
        and value['consumer_sha256'] == c.sha(CODE/'audit_candidate.py')
        and value['full_conditions_completed'] == 0 and value['minimum_ram'] == 'NOT_VERIFIED'
        and value['work'] == plan['works']['fixture'], 'Bounded runner qualification missing')
    for filename, expected in value['evidence_sha256'].items():
        require(c.sha(filename) == expected, 'Bounded runner qualification evidence changed')
    return receipt
