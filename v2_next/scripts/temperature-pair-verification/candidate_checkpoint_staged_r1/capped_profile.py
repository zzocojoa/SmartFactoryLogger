"""Bind owned 4 GiB component evidence; never claim a completed full model."""
import hashlib
import importlib.util
import json
from pathlib import Path
import platform
import re
import sys

CODE = Path('C:\\Users\\user\\Documents\\GitHub\\SmartFactoryLogger\\v2_next\\scripts\\temperature-pair-verification\\heap_profile_r1\\code')
from policy_paths import expected_source_sha
ROOT = Path(r'C:\Users\user\Desktop\SmartFactory\IDXHEAP4_20261120_b8912da3')
REFERENCE_ROOT = Path(r'C:\Users\user\Desktop\SmartFactory\IDXPROFILE_20261118_98e4b56c_r2')
REFERENCE_PROFILE_SHA = '2acd5b8804d74daa500908b6b9519bcaa04c894313cb659bd8e2dc90bcc2e2b4'
REFERENCE_RECEIPT_SHA = '6a4dc93ff3a1c22e7bfa5c8ef2939be8c9c163ffd176c34d2bf93c1023fcac5a'
REFERENCE_SOURCE_SHA = '01979827195e0204259a11d3cc3b8d2b1c11cb2985543eae60adfaabcd119ab1'


def sha(path):
    digest = hashlib.sha256()
    with Path(path).open('rb') as stream:
        for block in iter(lambda: stream.read(1024*1024), b''):
            digest.update(block)
    return digest.hexdigest()


if sha(REFERENCE_ROOT/'code/profile.py') != REFERENCE_SOURCE_SHA:
    raise ValueError('Immutable reference profile source changed')
_spec = importlib.util.spec_from_file_location('heap4_reference_profile', Path(__file__).with_name('reference_profile.py'))
_reference = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(_reference)
c = _reference.c
native_envelope = _reference.native_envelope
runtime = _reference.runtime
closure_checks = _reference.closure_checks
save = _reference.save
active_checker_zero = _reference.active_checker_zero
REFERENCE_SHA = _reference.REFERENCE_SHA
REFERENCE_JVM = list(_reference.JVM)
JVM = ['-Xmx4096m', *REFERENCE_JVM[1:]]
FP_RATIO = 0.17
FLAGS = dict(_reference.FLAGS, MaxHeapSize=4*c.GIB)
# The full runner supplies its stricter unchanged 5.5 GiB process/3 GiB host guards.
# This reference policy is not evidence of executing any component with 8 GiB use.
POLICY = dict(_reference.POLICY, heap='4096m')
CONFIG_ROOT = c.DESKTOP/'IDXREHASH_OWNER_20261120_29dc1a4e'
FP_ROOT = c.DESKTOP/'IDXREHASH_OWNER_20261120_56c1e9ab'
PAYLOAD_ROOT = c.DESKTOP/'IDXREHASH_OWNER_20261120_f45b09ce'
COMPONENT_REFS = {
    CONFIG_ROOT/'qualify-readback.json': '17adc30ddc78d218121568aca825d1b96f9176ae83300582436140be7b367954',
    FP_ROOT/'qualify-readback.json': 'a051f20ec333686c822db20ca473444a091ef97a3981518748a608bce0ca7379',
    PAYLOAD_ROOT/'comparison-readback.json': '2b96a14837e84cc49b062f909a8e207d41f30327fa009fbfa46780e10bdcdb12',
    FP_ROOT/'gate-scope-review.json': 'fc811ddcecf922ff98ac2bee46db15294165019b9405558a5b1a36251ebad24a',
}
SIZING = dict(status='CONFIGURATION_ONLY', max_memory_bytes=4116185088, ratio=FP_RATIO,
              fp_total_budget_bytes=699751464, fp_bits=1, nested_count=2,
              nested_budget_bytes=349875732, nested_fingerprint_budget=43734466,
              derived_nested_max_table_count=16777216, derived_aggregate_max_table_count=33554432,
              table_limit_source='pinned HeapBasedDiskFPSet bytecode, not a constructed set')


def typed_equal(value, expected):
    if type(value) is not type(expected):
        return False
    if type(expected) is dict:
        return set(value) == set(expected) and all(typed_equal(value[key], expected[key]) for key in expected)
    if type(expected) is list:
        return len(value) == len(expected) and all(typed_equal(a, b) for a, b in zip(value, expected))
    return value == expected


def validate_flags(raw):
    rows = re.findall(r'^\s*\w+\s+(\w+)\s+=\s+(\S+)', raw, re.M)
    selected = [(key, value) for key, value in rows if key in FLAGS]
    c.require(len(selected) == len(FLAGS) and {key for key, _ in selected} == set(FLAGS),
              'Missing or duplicate effective flags')
    values = {key: value == 'true' if value in ('true', 'false') else int(value) for key, value in selected}
    c.require(typed_equal(values, FLAGS), 'Effective flags differ from capped profile')
    return values


def validate_sizing(raw):
    value = json.loads(raw)
    c.require(typed_equal(value, SIZING), 'Actual capped FP sizing differs from qualified components')
    return value


def validate_components(config, fp, payload, review):
    for receipt, status in ((config, 'HEAP_CAP_CONFIGURATION_OBSERVED_NOT_MODEL_PASS'),
                            (fp, 'ACTUAL_FP_CAPACITY_OBSERVED_NOT_MODEL_PASS')):
        c.require(receipt['status'] == status and receipt['action'] == 'qualify'
                  and typed_equal([receipt['final_owned_active'], receipt['full_conditions_completed'],
                                   receipt['full_adoption'], receipt['minimum_ram'], receipt['model_result']],
                                  [0, 0, False, 'NOT_VERIFIED', 'NOT_EVALUATED']),
                  'Native component receipt failed or has a different scope')
    c.require([row['name'] for row in config['stages']] ==
              ['flags-reference', 'sizing-reference', 'flags-capped', 'sizing-capped']
              and all(type(row['actual_exit']) is int and row['actual_exit'] == 0 for row in config['stages']),
              'Four actual configuration stages required')
    observed = config['stages'][2]['observed']['flags']
    c.require(typed_equal({key: observed[key] for key in FLAGS}, FLAGS), 'Native capped flags differ')
    c.require(typed_equal(config['stages'][3]['observed']['sizing'], SIZING)
              and config['stages'][3]['observed']['independent_runtime_max'] == SIZING['max_memory_bytes'],
              'Independent native Runtime and sizing differ')
    c.require([row['name'] for row in fp['stages']] == ['native-reference', 'native-capped'],
              'Actual reference/capped FP construction pair required')
    expected_membership = dict(misses=512, new_keys=512, hits=512, duplicate_hits=512,
                               root_size=512, nested_sizes=[256, 256], disk_persistence_evaluated=False)
    for row, ratio, runtime_max in zip(fp['stages'], (0.05, FP_RATIO), (13779861504, 4116185088)):
        observed = row['observed']
        made = observed['constructed']
        c.require(type(row['actual_exit']) is int and row['actual_exit'] == 0
                  and type(observed['input']['ratio']) is float and observed['input']['ratio'] == ratio
                  and type(observed['input']['runtime_max_bytes']) is int
                  and observed['input']['runtime_max_bytes'] == runtime_max,
                  'Actual FP JVM/input identity differs')
        c.require(made['fp_set_actually_constructed'] is True
                  and made['root_class'] == 'tlc2.tool.fp.MultiFPSet'
                  and made['nested_classes'] == ['tlc2.tool.fp.MSBDiskFPSet']*2
                  and typed_equal(made['nested_max_table_counts'], [16777216]*2)
                  and typed_equal(made['nested_table_capacities'], [1048576]*2)
                  and type(made['aggregate_max_table_count']) is int
                  and made['aggregate_max_table_count'] == 33554432
                  and typed_equal(observed['membership'], expected_membership),
                  'Actual FP capacity or limited membership differs')
        c.require(observed['cleanup']['closed'] is True and observed['cleanup']['unexported'] is True
                  and observed['cleanup']['all_factory_server_binds_loopback'] is True,
                  'Native FP cleanup/loopback scope differs')
    c.require(payload['status'] == 'CAPPED_HEAP_LARGER_PAYLOAD_VERIFIED_NOT_MODEL_PASS'
              and payload['unchanged_native_class_bytes'] is True
              and payload['identical_payload_and_queue_checks'] is True
              and payload['maximum_heap_bytes'] == 4*c.GIB
              and payload['observed_runtime_max_bytes'] == SIZING['max_memory_bytes']
              and payload['adopted'] is False and payload['minimum_ram'] == 'NOT_VERIFIED',
              'Same-payload capped qualification differs')
    c.require(review['status'] == 'HEAP4_COMPONENTS_AND_UNCHANGED_GATE_SCOPES_REVIEWED_FULL_PENDING'
              and review['actual_fp_pair_equivalent'] is True
              and typed_equal(review['unchanged_small_model_scopes'], [
                  dict(action=action, count=count, heap='1024m',
                       classes_sha256='ab7da72715dc9746f175b25bbc0bc4c27963946c2cbec6548f683dbe8ef3fa5a')
                  for action, count in [('parity', 5), ('gates', 56)]])
              and review['new_java_processes_in_this_review'] == 0
              and review['adopted'] is False and review['minimum_ram'] == 'NOT_VERIFIED'
              and review['heap_configuration_readback_sha256'] == COMPONENT_REFS[CONFIG_ROOT/'qualify-readback.json']
              and review['fp_source_readback_sha256'] == COMPONENT_REFS[FP_ROOT/'qualify-readback.json']
              and review['capped_payload_readback_sha256'] == COMPONENT_REFS[PAYLOAD_ROOT/'comparison-readback.json'],
              'Original-gate reuse or new component scope differs')
    return review


def component_evidence():
    for path, expected in COMPONENT_REFS.items():
        c.require(sha(path) == expected, 'Pinned capped component receipt changed: '+str(path))
    return validate_components(*(c.read(path) for path in COMPONENT_REFS))


def check(path, digest):
    c.require(sys.flags.optimize == 0 and platform.node() == 'DESKTOP-SS5CURC',
              'Native nonoptimized development runtime required')
    c.require(path == ROOT/'contract.json' and sha(path) == digest, 'Exact capped evidence contract required')
    plan = c.read(path)
    c.require(plan['schema'] == 'sfl-heap4-component-binding-v1'
              and plan['scope'] == 'REUSE_ACTUAL_COMPONENT_EVIDENCE_NOT_A_NEW_PRODUCER_RUN'
              and typed_equal(plan['jvm'], JVM) and typed_equal(plan['policy'], POLICY)
              and type(plan['fp_ratio']) is float and plan['fp_ratio'] == FP_RATIO
              and plan['reference_contract_sha256'] == REFERENCE_SHA
              and plan['reference_profile_contract_sha256'] == REFERENCE_PROFILE_SHA
              and plan['reference_profile_receipt_sha256'] == REFERENCE_RECEIPT_SHA
              and typed_equal([plan['full_adoption'], plan['minimum_ram'], plan['model_result']],
                              [False, 'NOT_VERIFIED', 'NOT_EVALUATED']),
              'Capped profile binding policy differs')
    reference, old, _ = _reference.check(REFERENCE_ROOT/'contract.json', REFERENCE_PROFILE_SHA)
    c.require(sha(REFERENCE_ROOT/'profile-readback-r2.json') == REFERENCE_RECEIPT_SHA,
              'Reference profile receipt changed')
    c.require(set(plan['closed_trees']) == {'code', 'overlay', 'sizing_classes'}
              and plan['closed_trees']['code']['root'] == str(CODE)
              and plan['closed_trees']['code']['files'] == {'profile.py': sha(CODE/'profile.py')}
              and plan['closed_trees']['overlay'] == reference['closed_trees']['overlay']
              and plan['closed_trees']['sizing_classes'] == reference['closed_trees']['sizing_classes'],
              'Capped code/sizing or explicitly historical overlay reference changed')
    for tree in plan['closed_trees'].values():
        closure_checks.closed_tree(Path(tree['root']), tree['files'])
    for filename, expected in plan['dependency_pins'].items():
        c.require(expected_source_sha(filename, expected) == expected, 'Capped profile dependency changed: '+filename)
    c.require(all(plan['dependency_pins'].get(str(path)) == expected for path, expected in COMPONENT_REFS.items()),
              'Actual component receipts are not contract-bound')
    review = component_evidence()
    expected_raw = dict(review['original_raw_pins'])
    for path in (CONFIG_ROOT/'qualify-readback.json', FP_ROOT/'qualify-readback.json'):
        for filename, expected in c.read(path)['evidence_sha256'].items():
            c.require(filename not in expected_raw or expected_raw[filename] == expected,
                      'Conflicting component raw pin')
            expected_raw[filename] = expected
    c.require(plan['qualification_raw_pins'] == expected_raw, 'Raw qualification closure differs')
    # This is the actual prior native work, not a newly executed adapter work directory.
    work = Path(plan['observed_configuration_work'])
    c.require(work == c.DESKTOP/'IDXPALLOC_QUALIFY_deda27d28473', 'Actual configuration work differs')
    return plan, old, work


def arguments(plan, old, name):
    c.require(name in ('flags', 'sizing'), 'Only flags and sizing may run')
    if name == 'flags':
        return [old['java'], *JVM, '-XX:+PrintFlagsFinal', '-version']
    trees = plan['closed_trees']
    jar = str(c.NATIVE/'tools/tla2tools-v1.7.4.jar')
    cp = trees['sizing_classes']['root']+';'+trees['overlay']['root']+';'+jar
    return [old['java'], *JVM, '-Xlog:class+load=info:file=classload.log:uptimemillis',
            '-cp', cp, 'tlc2.tool.fp.ResourceSizingProbe', str(FP_RATIO)]
