"""Verify shipped and pair evidence against their original run contracts."""

import argparse
from copy import deepcopy
from datetime import datetime, timezone
import hashlib
import json
import os
from pathlib import Path, PureWindowsPath
import re
import sys
import time
from types import ModuleType


DESKTOP = PureWindowsPath(r'C:\Users\user\Desktop\SmartFactory')
SHIPPED_ROOT = DESKTOP / 'IDXFULL_c43b897ab3e9'
PAIR_ROOT = DESKTOP / 'IDXFULL_f9f203386222'
SHIPPED_CONTRACT_SHA = '326192e83adf7a2685d7c30602a0d2d6229bafbb049319983f8e4c73c788fcc9'
PAIR_CONTRACT_SHA = '75394443dc708db5e910060be6c7ab8d987b0e62d753deaaf78007f72b0e0589'
SHIPPED_FIXTURE_SHA = '9d5b1d5b30143f46ef330e67c1a9b27be25a195ef83331e7ea463124651663a8'
SHIPPED_RECEIPT_SHA = 'd5afccb047d8b14a3de32017747851d85fbc0b2b3ec8444955a547bdbca3377c'
READER_SHA = 'da0cf49d77e1560f8a4d11e4b2ba8a27a01e2fded2a51525f1a8ead4af7c0fb8'
READER = Path(__file__).resolve().parents[1] / 'temperature-checkpoint-postcheck-r1' / 'rehash_postcheck.py'
POLICY_BINDING = {'active_path': 'C:\\Users\\user\\Documents\\GitHub\\SmartFactoryLogger\\v2_next\\AGENTS.md', 'active_sha256': 'fadf9ed76e0d84c714d34df4b9d3afadee9f85a01d0e9e922a0971fdbbe4bae3', 'historical_path': 'C:\\Users\\user\\Documents\\GitHub\\SmartFactoryLogger\\v2_next\\artifacts\\temperature-policy-binding\\20261122\\binding-26be159d\\AGENTS.historical.md', 'historical_sha256': '3ef503f6fd1907c59a97ad238d0f8021f4584eeec43901a1fd7edc0f785d24e2', 'evidence_path': 'C:\\Users\\user\\Documents\\GitHub\\SmartFactoryLogger\\v2_next\\artifacts\\temperature-policy-binding\\20261122\\binding-26be159d\\binding-readback.json', 'evidence_sha256': '93cd1871e102b5a5bce67a0d227e5245fc25bdddab4f4ccc5f5ddebce6e003fd'}
PIN_SECTIONS = (
    'source_pins', 'input_pins', 'evidence_pins', 'dependency_pins',
    'source_snapshots', 'checker_qualification_refs', 'qualification_raw_pins',
)


def require(condition, message):
    if not condition:
        raise ValueError(message)


def digest_argument(text):
    require(isinstance(text, str) and re.fullmatch(r'[0-9a-f]{64}', text),
            'Exact receipt SHA256 required')
    return text


def bound_readers(pair_fixture_sha):
    digest_argument(pair_fixture_sha)
    original = READER.read_bytes()
    require(hashlib.sha256(original).hexdigest() == READER_SHA, 'Reviewed reader bytes changed')
    source = original.decode()
    old_path = 'candidate_checkpoint_r1/'
    old_schema = "'sfl-experimental-checkpoint-full-v1'"
    require(source.count(old_path) == 3 and source.count(old_schema) == 1, 'Expected reader source anchors changed')
    pair_source = source.replace(old_path, 'candidate_checkpoint_policy_r3/')
    pair_source = pair_source.replace(old_schema, "'sfl-experimental-checkpoint-policy-bound-v3'")
    codes = {'shipped': original, 'pair': pair_source}
    readers = {}
    for action, contract_sha, fixture_sha in (
        ('shipped', SHIPPED_CONTRACT_SHA, SHIPPED_FIXTURE_SHA),
        ('pair', PAIR_CONTRACT_SHA, pair_fixture_sha),
    ):
        # Each instance keeps its own contract and qualification constants.
        reader = ModuleType('checkpoint_postcheck_' + action)
        reader.__file__ = str(READER)
        exec(compile(codes[action], str(READER), 'exec', dont_inherit=True), vars(reader))
        reader.CONTRACT_SHA = contract_sha
        reader.FIXTURE_SHA = fixture_sha
        readers[action] = reader
    return readers


def comparable_contract(plan, root):
    normalized = deepcopy(plan)
    del normalized['works'], normalized['lifecycle_work']
    normalized['input_directory'] = str(PureWindowsPath(plan['input_directory']).relative_to(root))
    inputs = normalized['closed_trees']['inputs']
    inputs['root'] = str(PureWindowsPath(inputs['root']).relative_to(root))
    for section in ('source_snapshots', 'input_pins', 'evidence_pins'):
        normalized[section] = {}
        for name, digest in plan[section].items():
            path = PureWindowsPath(name)
            key = str(path.relative_to(root)) if path.is_relative_to(root) else str(path)
            require(key not in normalized[section], 'Duplicate normalized contract path')
            normalized[section][key] = digest
    return normalized


def equivalent_search(shipped, pair):
    old, new = comparable_contract(shipped, SHIPPED_ROOT), comparable_contract(pair, PAIR_ROOT)
    require(old.pop('schema') == 'sfl-experimental-checkpoint-full-v1'
            and new.pop('schema') == 'sfl-experimental-checkpoint-policy-bound-v3'
            and new.pop('policy_binding') == POLICY_BINDING, 'Run policy identities differ')
    for source in ('audit_rehash.py', 'run_rehash.py'):
        require(old['closed_trees']['code']['files'][source] == new['closed_trees']['code']['files'][source],
                'Evidence or checker execution implementation differs: ' + source)
    require(old['closed_trees']['code']['files']['rehash_memory_capture.py'] == '7a59b314014858c90cb9f628c5b8e8fd444507f69803f215b304b70a9e3f2d32'
            and new['closed_trees']['code']['files']['rehash_memory_capture.py'] == '9a5bb971bad043eed012bcfd2f47248be21e4f01ccb5c12ea26af1f9a3fbda0a'
            and new['closed_trees']['code']['files']['artifact_inventory_scan.py'] == '7f084a8ac5719781c735682337a3fe0e9276f093f65806749e2f3aa0983fbc1d',
            'Unqualified storage lookup implementation')
    for plan in (old, new):
        plan['closed_trees'].pop('code')
        del plan['source_pins'], plan['source_snapshots']
    record = new['evidence_pins'].pop(POLICY_BINDING['evidence_path'])
    require(record == POLICY_BINDING['evidence_sha256'], 'Final archive-rule evidence differs')
    for name in ('stock-direct1-complete.log', 'stock-shipped-complete.log'):
        relative = PureWindowsPath('references') / name
        preserved = str(DESKTOP / 'IDXFULL_b5a26e1390b6' / relative)
        new['evidence_pins'][str(relative)] = new['evidence_pins'].pop(preserved)
    require(json.dumps(old, sort_keys=True) == json.dumps(new, sort_keys=True),
            'The model, execution bounds, or shared evidence differ')


def read_contracts(readers):
    plans = {}
    for action, root in (('shipped', SHIPPED_ROOT), ('pair', PAIR_ROOT)):
        reader = readers[action]
        plan = reader.read_verified_json(reader.win_path(root / 'contract.json'), reader.CONTRACT_SHA)
        reader.fixed_contract(plan)
        plans[action] = plan
    old_works = {*plans['shipped']['works'].values(), plans['shipped']['lifecycle_work']}
    new_works = {*plans['pair']['works'].values(), plans['pair']['lifecycle_work']}
    require(len(old_works) == len(new_works) == 4 and not old_works & new_works,
            'Fresh contract reuses an earlier run directory')
    equivalent_search(plans['shipped'], plans['pair'])
    return plans


def verify_native_inputs(pair_receipt_sha, pair_fixture_sha):
    digest_argument(pair_receipt_sha)
    readers = bound_readers(pair_fixture_sha)
    plans = read_contracts(readers)
    receipts = {}
    for action, root, digest in (
        ('shipped', SHIPPED_ROOT, SHIPPED_RECEIPT_SHA),
        ('pair', PAIR_ROOT, pair_receipt_sha),
    ):
        reader = readers[action]
        path = reader.win_path(root / (action + '-readback.json'))
        value = reader.read_verified_json(path, digest)
        reader.terminal_receipt(value, action, plans[action], reader.CONTRACT_SHA)
        receipts[action] = value
    identities = [(row['pid'], row['created_filetime'])
                  for value in receipts.values() for row in value['stages']]
    require(len(identities) == len(set(identities)), 'Conditions reuse the same Java process')

    reader = readers['pair']
    old = reader.read_verified_json(reader.win_path(reader.MANIFEST), reader.MANIFEST_SHA)
    require(len(old['files']) == 563 and len(old['current_source_pins']) == 32,
            'Original source/tool closure differs')
    all_pins = dict(old['files'])
    for name, digest in old['current_source_pins'].items():
        path = str(reader.REPO / name)
        require(all_pins.setdefault(path, digest) == digest, 'Conflicting current source pin')
    for plan in plans.values():
        for section in PIN_SECTIONS:
            for name, digest in plan[section].items():
                require(all_pins.setdefault(name, digest) == digest, 'Conflicting input pin: ' + name)
        reader.closed_trees(plan)
    for role in ('active', 'historical', 'evidence'):
        path = POLICY_BINDING[role + '_path']
        require(reader.sha(reader.win_path(path)) == POLICY_BINDING[role + '_sha256'],
                'Repository policy binding changed: ' + role)
    old_policy = POLICY_BINDING['active_path']
    require(all_pins.get(old_policy) == POLICY_BINDING['historical_sha256'], 'Original policy pin differs')
    for name, digest in all_pins.items():
        path = POLICY_BINDING['historical_path'] if name == old_policy else name
        require(reader.sha(reader.win_path(path)) == digest, 'Bound source/evidence changed: ' + name)
    reader.qualified_overlay(plans['pair'])

    for action, value in receipts.items():
        reader = readers[action]
        plan = plans[action]
        reader.fixture_admission(plan, old)
        for name, digest in value['evidence_sha256'].items():
            require(reader.sha(reader.win_path(name)) == digest, 'Native evidence changed: ' + name)
        reader.controller_handoff(value, plan, old)
        reader.raw_handoff(value, plan, old)
        reader.complete_inventories(value, plan)
    return plans, receipts


def run(pair_receipt_sha, pair_fixture_sha, output):
    require(sys.flags.optimize == 0 and os.name == 'posix'
            and 'microsoft' in Path('/proc/sys/kernel/osrelease').read_text().lower(),
            'Reviewed nonoptimized WSL execution required')
    reader = bound_readers(pair_fixture_sha)['pair']
    driver_sha = reader.sha(Path(__file__))
    started = time.monotonic()
    plans, receipts = verify_native_inputs(pair_receipt_sha, pair_fixture_sha)
    preflight_elapsed = time.monotonic() - started
    require(preflight_elapsed < reader.EVIDENCE_SECONDS, 'Native evidence preflight budget exhausted')

    work = reader.win_path(plans['pair']['works']['pair'])
    require(work.resolve() == work and not work.is_symlink() and not work.is_junction()
            and output.resolve().parent == work and not output.exists(),
            'New postcheck in the pair work required')
    fd_path = output.with_name(output.stem + '-fd.json')
    require(not fd_path.exists(), 'New root FD record required')
    reference, original = reader.load_reference()
    package, hashes = original.preparation()
    sys.path.insert(0, str(package))
    import approval_gates as gates

    require(Path(gates.__file__).resolve() == package / 'approval_gates.py',
            'Original gate module origin differs')
    snapshot = reader.read(package / 'identity-manifest.json')
    gate_started = time.monotonic()
    deadline = gate_started + 120
    gates.protected_identity(snapshot)
    require(time.monotonic() < deadline, 'Protected source budget exhausted')
    binding = gates.original_source_binding(snapshot)
    require(time.monotonic() < deadline, 'Original binding budget exhausted')
    gates.fd_gate(fd_path)
    require(time.monotonic() < deadline, 'Root FD budget exhausted')
    gates.protected_identity(snapshot)
    require(time.monotonic() < deadline, 'Final protected source budget exhausted')

    def check_sources():
        require(original.preparation()[1] == hashes and reader.sha(reader.win_path(reader.REFERENCE)) == reader.REFERENCE_SHA
                and reader.sha(reader.win_path(reference.OLD)) == reference.OLD_SHA,
                'Original gate bytes changed during execution')
        require(reader.sha(Path(__file__)) == driver_sha and reader.sha(READER) == READER_SHA,
                'Postcheck or reader bytes changed during execution')

    check_sources()
    fd_sha = reader.sha(fd_path)
    gate_elapsed = time.monotonic() - gate_started
    require(gate_elapsed < 120, 'Final source-postcheck verification budget exhausted')
    seal_started = time.monotonic()
    require(verify_native_inputs(pair_receipt_sha, pair_fixture_sha) == (plans, receipts),
            'Native evidence binding changed during gates')
    require(reader.sha(fd_path) == fd_sha, 'FD record changed during final seal')
    check_sources()
    seal_elapsed = time.monotonic() - seal_started
    require(seal_elapsed < reader.EVIDENCE_SECONDS, 'Native evidence seal budget exhausted')
    result = dict(
        schema='sfl-checkpoint-policy-bound-source-postcheck-v1',
        policy_binding=POLICY_BINDING,
        status='OLD_SOURCE_AND_FD_POSTCHECK_COMPLETE_CURRENT_BINDING_PENDING',
        run_contract_sha256=dict(shipped=SHIPPED_CONTRACT_SHA, pair=PAIR_CONTRACT_SHA),
        native_receipt_sha256=dict(shipped=SHIPPED_RECEIPT_SHA, pair=pair_receipt_sha),
        fixture_admission_sha256=dict(shipped=SHIPPED_FIXTURE_SHA, pair=pair_fixture_sha),
        original_preparation_sha256=original.PREP_SHA, helper_hashes=hashes,
        old_source_binding=binding, root_fd_record_sha256=fd_sha,
        linux_source_postcheck_executed=True, current_source_commit_binding='NOT_EVALUATED',
        whole_task_or_product_pass=False, native_evidence_revalidated_after_gates=True,
        evidence_phase_budget_seconds=reader.EVIDENCE_SECONDS,
        evidence_preflight_elapsed_seconds=preflight_elapsed, evidence_seal_elapsed_seconds=seal_elapsed,
        elapsed_seconds=gate_elapsed, driver_sha256=driver_sha, reader_sha256=READER_SHA,
        observed_utc=datetime.now(timezone.utc).isoformat(),
    )
    with output.open('x', encoding='utf-8') as stream:
        json.dump(result, stream, indent=2)
        stream.write('\n')
    return result


if __name__ == '__main__':
    parser = argparse.ArgumentParser()
    parser.add_argument('--pair-receipt-sha256', required=True)
    parser.add_argument('--pair-fixture-sha256', required=True)
    parser.add_argument('--output', type=Path, required=True)
    args = parser.parse_args()
    print(json.dumps(run(args.pair_receipt_sha256, args.pair_fixture_sha256, args.output)))
