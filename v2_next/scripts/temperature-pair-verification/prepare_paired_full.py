"""Freeze a new full paired contract after final bounded tooling checks.

Writes only new small cfg/contract files and an empty owned-lifecycle fixture
folder. Does not launch Java/WSL, modify product sources or replace old evidence.
"""
import argparse
import json
from pathlib import Path
import re
import uuid

import full_contract as c


def prepare(bundle, tests):
    c.require(bundle.parent == c.PAIR and re.fullmatch(r'full-r[1-9][0-9]*', bundle.name), 'New full-rN bundle required')
    c.check_tool_tests(tests)
    c.check_runtime_qualification()
    c.require(c.sha(c.NATIVE/'full-pins.json') == c.OLD_SHA, 'Original native manifest changed')
    old = c.read(c.NATIVE/'full-pins.json')
    for name, digest in old['files'].items():
        c.require(c.sha(name) == digest, 'Original tool changed: '+name)
    for name, digest in old['current_source_pins'].items():
        c.require(c.sha(c.REPO/name) == digest, 'Current source changed: '+name)
    proof = c.read(c.PAIR/'lean-root-r1/native-vectors.json')
    c.require(proof['status'] == 'TYPED_NATIVE_VECTORS_AGREE' and proof['total'] == 133
              and proof['native_source_sha256'] == c.sha(c.REPO/'scripts/temperature-pair-verification/projection_contract.py')
              and proof['lean_source_sha256'] == c.sha(c.REPO/'lean/Model/TemperaturePropertyCoverage.lean'), 'Proof/native source binding changed')
    whole, mutations = (c.read(c.PAIR/'lean-root-r1'/n) for n in ('whole-result.json', 'mutations-result.json'))
    c.require(whole['exit_code'] == mutations['exit_code'] == 0
              and 'SUMMARY 5 of 5 mutations detected' in mutations['markers'], 'Proof checker or semantic mutation failed')
    for value, name in ((whole, 'whole'), (mutations, 'mutations')):
        c.require(c.sha(c.PAIR/'lean-root-r1'/(name+'.stdout.log')) == value['stdout_sha256'], 'Proof log changed')
    probe = c.read(c.PAIR/'probe-root-r4.json')
    c.require(probe['status'] == 'SMALL_SINGLETON_PARITY_AND_NAMED_NEGATIVES_CHECKED'
              and probe['original_full_cases_completed'] == 0 and probe['final_owned_active'] == 0, 'Small path qualification missing')
    for name, digest in probe['evidence_sha256'].items():
        c.require(c.sha(name) == digest, 'Small qualification evidence changed')
    bundle.mkdir()
    model = (c.NATIVE/'model/TemperatureOutputHandover.tla').read_bytes()
    cfg = (c.NATIVE/'model/direct5.cfg').read_bytes()
    inputs = {}
    model_target = bundle/'TemperatureOutputHandover.tla'
    with model_target.open('xb') as stream:
        stream.write(model)
    inputs[str(model_target)] = c.sha(model_target)
    for name in c.PROPERTIES:
        target = bundle/(name+'.cfg')
        with target.open('xb') as stream:
            stream.write(c.projection.project_configuration(model, cfg, name))
        inputs[str(target)] = c.sha(target)
    lifecycle = c.DESKTOP/('TPAIR_LIFE_'+uuid.uuid4().hex[:12])
    lifecycle.mkdir()
    contract = dict(schema='sfl-temperature-paired-full-contract-v2', properties=list(c.PROPERTIES),
                    policy=c.POLICY, old_full_manifest_sha256=c.OLD_SHA,
                    source_pins={str(p):c.sha(p) for p in c.source_paths()}, input_pins=inputs,
                    evidence_pins={str(c.PAIR/p):c.sha(c.PAIR/p) for p in c.EVIDENCE},
                    lifecycle_work=str(lifecycle), tool_tests_path=str(tests), tool_tests_sha256=c.sha(tests),
                    previous_12_not_reexecuted=True, linux_source_postcheck='REQUIRED_AFTER_BOTH_NATIVE_SUCCESSES',
                    current_source_commit_binding='REQUIRED_SEPARATELY')
    path = bundle/'contract.json'
    with path.open('x', encoding='utf-8') as stream:
        json.dump(contract, stream, indent=2)
        stream.write('\n')
    digest = c.sha(path)
    c.check_contract(path, digest)
    return dict(status='FULL_CONTRACT_PREPARED_NO_JAVA_OR_WSL_STARTED', contract=str(path),
                contract_sha256=digest, lifecycle_work=str(lifecycle), full_work='NOT_CREATED')


if __name__ == '__main__':
    parser = argparse.ArgumentParser()
    parser.add_argument('--bundle', required=True, type=Path)
    parser.add_argument('--tests', required=True, type=Path)
    args = parser.parse_args()
    print(json.dumps(prepare(args.bundle, args.tests)))
