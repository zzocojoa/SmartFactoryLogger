"""Freeze an experimental full runner after its final tooling checks."""
import argparse
from pathlib import Path
import uuid

import rehash_contract as k


def prepare(tests):
    test_result = k.c.read(tests)
    sources = {str(k.CODE/name):k.sha(k.CODE/name) for name in k.SOURCES}
    k.require(test_result['status'] == 'REHASH_TOOL_TESTS_ONLY' and type(test_result['tests']) is int and test_result['tests'] >= 98
        and test_result['failures'] == test_result['errors'] == test_result['skipped'] == 0
        and test_result['exit_code'] == 0 and test_result['source_sha256'] == sources,
        'Final candidate tool tests missing')
    profile_plan, _old, _work = k.p.check(k.PROFILE/'contract.json', k.PROFILE_SHA)
    qualification = k.checker_qualification()
    profile_receipt = k.c.read(k.PROFILE/'profile-readback-r2.json')
    k.require(k.sha(k.PROFILE/'profile-readback-r2.json') == k.PROFILE_RECEIPT_SHA
        and profile_receipt['status'] == 'HEAP4_COMPONENT_EVIDENCE_BOUND_REQUIRES_FRESH_FULL_RUNNER'
        and profile_receipt['full_adoption'] is False, 'Qualified profile input missing')
    root = k.c.DESKTOP/('IDXFULL_'+uuid.uuid4().hex[:12])
    root.mkdir()
    snapshots = root/'source-snapshots'
    snapshots.mkdir()
    for name in k.SOURCES:
        with (snapshots/name).open('xb') as stream:
            stream.write((k.CODE/name).read_bytes())
    inputs = root/'inputs'
    inputs.mkdir()
    original = k.c.PAIR/'full-r6'
    for name in ('TemperatureOutputHandover.tla','DrainTerminates.cfg','CallerReturns.cfg'):
        with (inputs/name).open('xb') as stream:
            stream.write((original/name).read_bytes())
    matrix = k.c.PREP/'temperature-output-formal-agent-r5/matrix-java'
    for source,target in [('java.tozU5a','shipped-small3.cfg'),('java.plyczC','direct1.cfg')]:
        with (inputs/target).open('xb') as stream:
            stream.write((matrix/source/'MC.cfg').read_bytes())
    references = root/'references'
    references.mkdir()
    shipped_log = k.c.DESKTOP/'IDXFULL_0a67b4a46bad/references/stock-shipped-complete.log'
    k.require(k.sha(shipped_log) == '2f1b8eec66c59caf05634c21283db3ec7d0d1d189958eb61f1b51e8ecdf782ce',
        'Actual stock shipped completion reference differs')
    for source,target,name in [(shipped_log,'stock-shipped-complete.log','shipped-small3'),
                              (matrix/'java.plyczC/tlc.log','stock-direct1-complete.log','fixture')]:
        k.final_log(source.read_text(encoding='utf-8'),name)
        with (references/target).open('xb') as stream:
            stream.write(source.read_bytes())
    trees = dict(code=k.pin_tree(k.CODE), inputs=k.pin_tree(inputs),
        overlay=qualification['overlay'], sizing_classes=profile_plan['closed_trees']['sizing_classes'],
        profile_code=profile_plan['closed_trees']['code'])
    works = {}
    for action,description in k.ACTIONS.items():
        work = k.c.DESKTOP/(description['prefix']+uuid.uuid4().hex[:12])
        work.mkdir()
        works[action] = str(work)
    lifecycle = k.c.DESKTOP/('TPAIR_LIFE_'+uuid.uuid4().hex[:12])
    lifecycle.mkdir()
    dependency = dict(profile_plan['dependency_pins'])
    dependency.update(profile_receipt['evidence_sha256'])
    dependency.update({str(k.PROFILE/'contract.json'):k.PROFILE_SHA,
        str(k.PROFILE/'profile-readback-r2.json'):k.PROFILE_RECEIPT_SHA,
        str(k.c.DESKTOP/'IDXGATE_20261118_3f7a80c2/r2/consistent_memory.py'):
            k.sha(k.c.DESKTOP/'IDXGATE_20261118_3f7a80c2/r2/consistent_memory.py')})
    dependency.update(qualification['refs'])
    dependency.update(qualification['input_pins'])
    for role,tree in trees.items():
        if role not in ('code','inputs'):
            dependency.update({str(Path(tree['root'])/name):sha for name,sha in tree['files'].items()})
    evidence = {str(tests):k.sha(tests), str(k.PROFILE/'verification.json'):k.sha(k.PROFILE/'verification.json')}
    evidence.update({str(filename):k.sha(filename) for filename in references.iterdir()})
    value = dict(schema='sfl-experimental-checkpoint-full-v1', policy=k.POLICY, cases=k.CASES, actions=k.ACTIONS,
        reference_contract_sha256=k.p.REFERENCE_SHA, profile_contract_sha256=k.PROFILE_SHA,
        profile_receipt_sha256=k.PROFILE_RECEIPT_SHA, old_full_manifest_sha256=k.c.OLD_SHA,
        checker_qualification_refs=qualification['refs'],qualification_raw_pins=qualification['raw_pins'],
        closed_trees=trees, source_pins=sources, dependency_pins=dependency,
        source_snapshots={str(snapshots/name):sources[str(k.CODE/name)] for name in k.SOURCES},
        input_pins={str(inputs/name):sha for name,sha in trees['inputs']['files'].items()}, evidence_pins=evidence,
        input_directory=str(inputs),works=works,lifecycle_work=str(lifecycle),
        full_adoption=False, minimum_ram='NOT_VERIFIED',release_gate='HOLD')
    path = root/'contract.json'
    k.save(path,value)
    digest = k.sha(path)
    k.check(path,digest)
    k.check_qualification_evidence(value)
    return dict(status='EXPERIMENTAL_FULL_PREPARED_NO_JAVA',contract=str(path),contract_sha256=digest,
        works=works,lifecycle_work=str(lifecycle))


if __name__ == '__main__':
    parser = argparse.ArgumentParser()
    parser.add_argument('--tests',type=Path,required=True)
    options = parser.parse_args()
    import json
    print(json.dumps(prepare(options.tests)))
