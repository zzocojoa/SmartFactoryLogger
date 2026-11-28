"""New paired receipt adapter; old Linux protected-source/FD bodies unchanged.

--prepared only reads original helper hashes. --run requires a freshly verified
paired native receipt and hashes all of its evidence before old gates execute.
No historical recovery/toy or resource acceptance helper is invoked.
"""
import argparse
import datetime
import hashlib
import importlib.util
import json
import os
from pathlib import Path, PureWindowsPath
import sys
import time

OLD = r'C:\Users\user\Desktop\SmartFactory\U01_20261028_ed706747\8.3-required-output-state-r1\native-full-postcheck-preparation-20261117-r2\postcheck_old_sources.py'
OLD_SHA = '7fcb842aa768e6ecf2429b635c0695337ba80346e0d8faf2ff0036528d6726fc'
PROPERTIES = ['DrainTerminates', 'CallerReturns']


def require(value, message):
    if not value:
        raise ValueError(message)


def sha(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()


def read(path):
    return json.loads(path.read_text(encoding='utf-8-sig'))


def win_path(value):
    if os.name == 'nt':
        return Path(value)
    parsed = PureWindowsPath(value)
    require(parsed.drive.lower() == 'c:' and parsed.is_absolute(), 'Only reviewed absolute C paths allowed')
    return Path('/mnt/c').joinpath(*parsed.parts[1:])


def load_old():
    path = win_path(OLD)
    require(sha(path) == OLD_SHA, 'Old source-gate adapter changed')
    spec = importlib.util.spec_from_file_location('paired_old_source_helpers', path)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def terminal_receipt(value):
    require(value['schema'] == 'sfl-temperature-paired-full-root-v1'
            and value['status'] == 'PAIRED_NATIVE_FULL_COMPLETE_REQUIRES_LINUX_AND_SOURCE_BINDING'
            and value['scope'] == 'ONE_ORIGINAL_FULL_DIRECT5_CONDITION_TWO_OBLIGATIONS', 'Wrong paired native scope')
    require(type(value['original_conditions_completed']) is int
            and value['original_conditions_completed'] == 1 and value['properties'] == PROPERTIES
            and value['unchanged_old_tools'] == 563 and value['unchanged_current_sources'] == 32
            and value['final_owned_active'] == 0 and value['whole_task_or_product_pass'] is False,
            'Paired native terminal/source conditions missing')
    require([x['name'] for x in value['stages']] == ['sizing', *PROPERTIES]
            and all(x['actual_java_exit'] == 0 for x in value['stages']), 'All actual native stages must finish0')
    # This is only a precondition; actual raw evidence is hashed below. The
    # Windows collector reconstructs verified members, not this adapter.
    require([x['property'] for x in value['members']] == PROPERTIES
            and all(x['native_verified'] is True and x['binding_sha256'] == value['contract_sha256'] for x in value['members'])
            and value['members'][0]['distinct_states'] == value['members'][1]['distinct_states'] >= 66449979,
            'Complete original property pair missing')


def run(native_path, native_sha, output):
    require(sys.flags.optimize == 0 and os.name == 'posix'
            and 'microsoft' in Path('/proc/sys/kernel/osrelease').read_text().lower(), 'Reviewed non-optimized WSL execution required')
    require(sha(native_path) == native_sha, 'Native paired receipt changed')
    value = read(native_path)
    terminal_receipt(value)
    work = win_path(value['work']).resolve()
    require(output.resolve().parent == work and not output.exists(), 'New output in original paired work required')
    contract = win_path(value['contract_path'])
    require(sha(contract) == value['contract_sha256'], 'Paired contract changed')
    pins = read(contract)
    collectors = [p for p in pins['source_pins'] if PureWindowsPath(p).name == 'audit_paired_full.py']
    require(len(collectors) == 1, 'One bound paired collector required')
    collector_name = collectors[0]
    require(sha(win_path(collector_name)) == value['collector_sha256'] == pins['source_pins'][collector_name],
            'Paired collector source changed')
    old_manifest = win_path(str(PureWindowsPath(OLD).parent.parent/'native-windows-preparation-r5/full-pins.json'))
    require(sha(old_manifest) == value['old_full_manifest_sha256'] == pins['old_full_manifest_sha256']
            == '157b2a5e77f7a039a28e0dbb7db93b85c98700843e3460b73364096197bb0ef6', 'Original native manifest changed')
    old_pins = read(old_manifest)
    repo = PureWindowsPath(collector_name).parents[2]
    for name, digest in old_pins['current_source_pins'].items():
        require(sha(win_path(str(repo/name))) == digest, 'Current source changed before Linux postcheck')
    for mapping in (value['evidence_sha256'], pins['source_pins'], pins['input_pins'], pins['evidence_pins']):
        for name, digest in mapping.items():
            require(sha(win_path(name)) == digest, 'Paired native/source evidence changed: '+name)
    old = load_old()
    package, hashes = old.preparation()
    fd_path = output.with_name(output.stem+'-fd.json')
    require(not fd_path.exists(), 'New root FD record required')
    sys.path.insert(0, str(package))
    import approval_gates as gates
    snapshot = read(package/'identity-manifest.json')
    deadline = time.monotonic()+120
    gates.protected_identity(snapshot)
    require(time.monotonic() < deadline, 'Protected-source budget exhausted')
    binding = gates.original_source_binding(snapshot)
    require(time.monotonic() < deadline, 'Original source-binding budget exhausted')
    gates.fd_gate(fd_path)
    require(time.monotonic() < deadline, 'Root FD budget exhausted')
    gates.protected_identity(snapshot)
    require(time.monotonic() < deadline, 'Final protected-source budget exhausted')
    require(old.preparation()[1] == hashes and sha(win_path(OLD)) == OLD_SHA, 'Original helper bytes changed during gates')
    result = dict(schema='sfl-paired-original-source-postcheck-v1',
                  status='OLD_SOURCE_AND_FD_POSTCHECK_COMPLETE_CURRENT_BINDING_PENDING',
                  native_paired_receipt_sha256=native_sha, original_preparation_sha256=old.PREP_SHA,
                  helper_hashes=hashes, old_source_binding=binding, root_fd_record_sha256=sha(fd_path),
                  observed_utc=datetime.datetime.now(datetime.timezone.utc).isoformat(),
                  current_source_commit_binding='NOT_EVALUATED', whole_task_or_product_pass=False,
                  elapsed_seconds=120-(deadline-time.monotonic()), driver_sha256=sha(Path(__file__)))
    with output.open('x', encoding='utf-8') as stream:
        json.dump(result, stream, indent=2)
        stream.write('\n')
    return result


if __name__ == '__main__':
    parser = argparse.ArgumentParser()
    mode = parser.add_mutually_exclusive_group(required=True)
    mode.add_argument('--prepared', action='store_true')
    mode.add_argument('--run', action='store_true')
    parser.add_argument('--native-receipt', type=Path)
    parser.add_argument('--native-sha')
    parser.add_argument('--output', type=Path)
    args = parser.parse_args()
    if args.prepared:
        package, hashes = load_old().preparation()
        result = dict(status='PREPARED_NO_SOURCE_POSTCHECK_EXECUTED', package=str(package), helper_hashes=hashes)
    else:
        require(args.native_receipt is not None and args.native_sha is not None and args.output is not None,
                'Actual terminal receipt/hash/new output required')
        result = run(args.native_receipt, args.native_sha, args.output)
    print(json.dumps(result))
