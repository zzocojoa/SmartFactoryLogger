"""Consume complete candidate evidence before the unchanged Linux source gates.

Preparation/import never executes protected-source or root FD checks. Actual
gates require BOTH completed large conditions and a fixed contract/receipt SHA.
The result still requires current-source/commit correspondence.
"""
import argparse
from datetime import datetime, timezone
import hashlib
import importlib.util
import json
import os
from pathlib import Path, PureWindowsPath
import re
import sys
import time

REPO = PureWindowsPath(r'C:\Users\user\Documents\GitHub\SmartFactoryLogger\v2_next')
DESKTOP = PureWindowsPath(r'C:\Users\user\Desktop\SmartFactory')
REFERENCE = REPO/'scripts/temperature-pair-verification/postcheck_paired_sources.py'
REFERENCE_SHA = '7ee6bd25aed76ca4ae32e415a28c678c92c78d7a8fbf83fee41ea7248a962b66'
MANIFEST = DESKTOP/'U01_20261028_ed706747/8.3-required-output-state-r1/native-windows-preparation-r5/full-pins.json'
MANIFEST_SHA = '157b2a5e77f7a039a28e0dbb7db93b85c98700843e3460b73364096197bb0ef6'
COLLECTOR = str(REPO/'scripts/temperature-pair-verification/candidate_checkpoint_r1/audit_rehash.py')
CONTRACT_SHA = 'a49c816059457d5193a66bc56c74a08e5841db75a9b5364215ee2063eddf5f4f'
FIXTURE_SHA = '12ec7abcf6f51f4e4d076f3677e54b0a5ee07d4850cd08da1815136d87671b83'
CHECKPOINT = DESKTOP/'CHKPT_20261121_70b7c2a1'
CHECKPOINT_CLASS = 'tlc2\\tool\\ModelChecker.class'
CHECKPOINT_CLASS_SHA = '414baf75374d763ad8e0c23608033bdfb1f5777aa9fba65fb74ffbe3a2d4fbb1'
HISTORICAL_CONTRACT = DESKTOP/'IDXFULL_8fb2b45df6f3/contract.json'
HISTORICAL_CONTRACT_SHA = 'd343ff3c537576cf0b81a2a33879db8dc452a9ffd2cd114cbabd37ed0c5512fc'
CHECKPOINT_REFS = {
    CHECKPOINT/'qualification-readback-r1.json':'3dec5aacc07769c3dc710c3980f0ea3c8007aec572c1bb3573eaf7a3d1b8e75c',
    CHECKPOINT/'periodic-readback-r4.json':'718cfaab78d2a331bb69b3bac1476441b2e62cb0d77d2cc14d3c73aaf0e3cd17',
    CHECKPOINT/'composed21-r1/readback.json':'0e2ee34b59120a9bf06237ec1e38e1e714714ddc3da13c0efd0d4cd84202c114',
    CHECKPOINT/'composition-independent-r1.json':'9d0a462c4ca25c1be52f93228d4a615839a3184793fda54dae4396e874aabbac',
}
Q2 = DESKTOP/'IDXREHASH_OWNER_20261120_613c7d94'
SMALL = DESKTOP/'IDXRSMALL_20261120_0526cfb3'
COMPOSITION = DESKTOP/'STACKJOIN_20261120_c264e871/readback.json'
FACTORY_FORMAL = DESKTOP/'STACK_FORMAL_20261120_f9d791e1/factory-formal-readback.json'
QUALIFICATION_REFS = {
    DESKTOP/'IDXRSMALL_20261120_0526cfb3/verification.json':'7defcb74df377c220fd97abbeca7146576ad73263fb399ce3d38dbdcd3a4d4b8',
    DESKTOP/'IDXRSMALL_20261120_0526cfb3/parity-readback-r2.json':'3891935ec4e0ebf9ded46ea3e78ef2f5c1e52f3509fe5d09dc9eee5a9d7e66df',
    DESKTOP/'IDXRSMALL_20261120_0526cfb3/gates-readback-r2.json':'8b477985728b76cbb63743aab3fe5fbc3ae619fe639c9f1757d5af1547d7a35d',
    DESKTOP/'IDXRSMALL_20261120_0526cfb3/profile-reuse-review.json':'ccccf0ae908eab2aca1f31724f6a7cc2728848403261250fa7c3646da3c8410a',
    DESKTOP/'IDXREHASH_OWNER_20261120_613c7d94/compile-readback.json':'1da3d5778566cf68d93a2abd91857a4b901dae2d58fd9dbfb4d3bd5eecf3365c',
    DESKTOP/'IDXREHASH_OWNER_20261120_613c7d94/qualify-readback.json':'52a04b37ddf7df61c62ac6bcd94daefdb88b7bca8a33ba1be990654ab2ef19e5',
    DESKTOP/'IDXREHASH_OWNER_20261120_613c7d94/plan.json':'4fbd0fd75b1f8305ff31265f27e88652661830556d0d1e426e879786ad744e0b',
    DESKTOP/'KEYCOHER_20261119_69ed4a20/verification.json':'4052bdfdfe44dc176a3c18cfe8b32167a574122a7e53888923b7fefa6d55513b',
    DESKTOP/'TRCOPY_R2_20261119_a092b6d1/readback.json':'18f09e083d912f516f7a000f68ebfb6d3ba3458f1fbd3bf0143a22f6ba35f282',
    DESKTOP/'IDXKEY_AUDIT_20261119_9194e7a2/source-inputs-r2.json':'652b8bbf744c5313eee9f2bbad7b42cf6e9a13a1aca3e3a059afff5c62aa341a',
    DESKTOP/'IDXREHASH_OWNER_20261119_584a1f1a/capacity-component-readback.json':'cad5212c6290f48d3a3c15ddf7a3b9570ad0eb898a1ac511ad5357f2d036c138',
    DESKTOP/'IDXREHASH_OWNER_20261119_584a1f1a/source-correspondence-review.json':'55cee87de04024505fb82a3fdf3150ccff98ae8c2c400269700a03e093c070f6',
    DESKTOP/'IDXREHASH_OWNER_20261119_584a1f1a/class-difference-review.json':'e5aaf10f152b5eefdf561a7d68b116140b712faf39d9b918ffc908a68d63b265',
    DESKTOP/'IDXREHASH_OWNER_20261119_584a1f1a/native-selection-report.json':'38b00bd985eb03f7a9a0c93cb789f1a456bb9f8328431a30bba70e21b438c9f2',
    DESKTOP/'IDXREHASH_OWNER_20261120_613c7d94/selected-source-mirror.json':'8b697e1a11c68f9667c972ea483fa0ee5de19be64a664fd7e181ef20cccf2339',
    DESKTOP/'IDXRSMALL_20261120_0526cfb3/plan.json':'becfde206391f9427c648058e74878ab8045d63a2a67c9381ba608f6d717fb55',
    DESKTOP/'IDXREHASH_OWNER_20261120_613c7d94/native-source-review.json':'4d066c94d24d6b07083d1228705f3bde89fa72bc1e7f7b03cbf954a8ddb9f15c',
    DESKTOP/'IDXREHASH_OWNER_20261120_8d912c7f/formal-readback.json':'5776ebed75307fb01e3371e31ac954726b2ec345d9aa18e2d085d9126302d9be',
    DESKTOP/'STACKJOIN_20261120_c264e871/readback.json':'d20cd71cb8230039082bbc95f0959458367d0b3f76019691dee741ab86a3a2da',
    DESKTOP/'STACK_FORMAL_20261120_f9d791e1/factory-formal-readback.json':'724dd08c5b45b124686b188e39ac065c395be9b843744294dc1f0c3be6202996',
}
EVIDENCE_SECONDS = 1800
PROPERTIES = ['DrainTerminates','CallerReturns']
FLAGS = dict(MaxHeapSize=4294967296,NewSize=536870912,MaxNewSize=536870912,UseParallelGC=True,
    ExitOnOutOfMemoryError=True,MaxHeapFreeRatio=10,MinHeapFreeRatio=5,ShrinkHeapInSteps=False,GCTimeRatio=19,NewRatio=2)
JVM = ['-Xmx4096m','-XX:+UseParallelGC','-XX:NewSize=512m','-XX:MaxNewSize=512m',
       '-XX:+ExitOnOutOfMemoryError','-XX:MaxHeapFreeRatio=10','-XX:MinHeapFreeRatio=5',
       '-XX:-ShrinkHeapInSteps','-XX:GCTimeRatio=19']
GIB = 1024**3
POLICY = dict(heap='4096m',resident_cap_bytes=11*GIB//2,private_commit_cap_bytes=11*GIB//2,
    runtime_margin_bytes=3*GIB,java_prelaunch_bytes=9*GIB,body_startup_bytes=10*GIB,
    stable_startup_bytes=10*GIB+64*1024**2,stable_samples=3,stable_seconds=90,parent_seconds=87600,
    stage_seconds=43200,finalization_reserve_seconds=20,disk_floor_bytes=50*GIB,
    artifact_cap_bytes=96*GIB,log_cap_bytes=64*1024**2)
ORIGINAL_INPUTS = {
    'TemperatureOutputHandover.tla':'a88b43348f359b9ee134e10592c6713b887bca55e1781f4d6f07b33154a725c1',
    'DrainTerminates.cfg':'d7072a107628697c9c49b05417ce373a8d6b41173d93d787945c9c13a45a18f9',
    'CallerReturns.cfg':'9feaafd6027ba70ad44acefb61449d070b6317062b268e8fffd0d78e709a723a',
    'shipped-small3.cfg':'4c26945757cb76c20474b1a0472023f30b921f841be935e3f772af8fb67ab0bb',
    'direct1.cfg':'15c5c58264d5b2c7d75e1a302b56ecb9a7e73af94bdb9fa4222c82e4c71ea06a',
}

HEAP_PROFILE = DESKTOP/'IDXHEAP4_20261120_b8912da3'
HEAP_PROFILE_SHA = '10a8d00d9025f919af0ad15a622993d9bd750dbbbe23c8e7b8f9b9a299058f25'
HEAP_RECEIPT_SHA = '740d2a982ac09adf44151cc54d5267fae6e8b228872fbca7b03d5f4a481233a3'
CONFIG_ROOT = DESKTOP/'IDXREHASH_OWNER_20261120_29dc1a4e'
FP_ROOT = DESKTOP/'IDXREHASH_OWNER_20261120_56c1e9ab'
PAYLOAD_ROOT = DESKTOP/'IDXREHASH_OWNER_20261120_f45b09ce'
COMPONENT_REFS = {
    CONFIG_ROOT/'qualify-readback.json':'17adc30ddc78d218121568aca825d1b96f9176ae83300582436140be7b367954',
    FP_ROOT/'qualify-readback.json':'a051f20ec333686c822db20ca473444a091ef97a3981518748a608bce0ca7379',
    PAYLOAD_ROOT/'comparison-readback.json':'2b96a14837e84cc49b062f909a8e207d41f30327fa009fbfa46780e10bdcdb12',
    FP_ROOT/'gate-scope-review.json':'fc811ddcecf922ff98ac2bee46db15294165019b9405558a5b1a36251ebad24a',
}
QUALIFICATION_REFS.update(COMPONENT_REFS)
REFERENCE_JVM = ['-Xmx13312m',*JVM[1:]]
SIZING = dict(status='CONFIGURATION_ONLY',max_memory_bytes=4116185088,ratio=.17,
    fp_total_budget_bytes=699751464,fp_bits=1,nested_count=2,nested_budget_bytes=349875732,
    nested_fingerprint_budget=43734466,derived_nested_max_table_count=16777216,
    derived_aggregate_max_table_count=33554432,
    table_limit_source='pinned HeapBasedDiskFPSet bytecode, not a constructed set')


def require(value, message):
    if not value:
        raise ValueError(message)


def sha(path):
    result = hashlib.sha256()
    with Path(path).open('rb') as stream:
        for block in iter(lambda:stream.read(1024*1024),b''):
            result.update(block)
    return result.hexdigest()


def read(path):
    return json.loads(Path(path).read_text(encoding='utf-8-sig'))


def read_verified_json(path, digest):
    body = Path(path).read_bytes()
    require(hashlib.sha256(body).hexdigest() == digest, 'Consumed JSON differs from its bound bytes')
    return json.loads(body)


def win_path(value):
    parsed = PureWindowsPath(value)
    require(parsed.drive.lower() == 'c:' and parsed.is_absolute() and '..' not in parsed.parts,
        'Reviewed absolute C path required')
    return Path(parsed) if os.name == 'nt' else Path('/mnt/c').joinpath(*parsed.parts[1:])


def typed_equal(value, expected):
    return (type(value) is type(expected) and (set(value) == set(expected)
        and all(type(value[key]) is type(expected[key]) and value[key] == expected[key] for key in expected)
        if type(expected) is dict else value == expected))


def load_reference():
    path = win_path(REFERENCE)
    require(sha(path) == REFERENCE_SHA,'Frozen Linux-gate adapter changed')
    spec = importlib.util.spec_from_file_location('fixed_candidate_linux_reference',path)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module, module.load_old()


def fixed_contract(plan):
    require(plan['schema'] == 'sfl-experimental-checkpoint-full-v1' and plan['old_full_manifest_sha256'] == MANIFEST_SHA
        and plan['reference_contract_sha256'] == 'cabdf482fc82fd57875655915bdddde70fb114645b16fa65d8eaa37123839aaf'
        and typed_equal(plan['policy'],POLICY)
        and plan['profile_contract_sha256'] == HEAP_PROFILE_SHA
        and plan['profile_receipt_sha256'] == HEAP_RECEIPT_SHA,'Original protected execution policy required')
    require(plan['closed_trees']['inputs']['files'] == ORIGINAL_INPUTS,'Original model/configuration bytes required')
    require(plan['actions']['pair'] == dict(cases=PROPERTIES,parent_seconds=87600,prefix='IDXDIRECT_')
        and plan['actions']['shipped'] == dict(cases=['shipped-small3'],parent_seconds=44400,prefix='IDXSHIP_'),
        'Original independent action budgets required')



def heap_profile_evidence(plan, records):
    profile = read_verified_json(win_path(HEAP_PROFILE/'contract.json'),HEAP_PROFILE_SHA)
    receipt = read_verified_json(win_path(HEAP_PROFILE/'profile-readback-r2.json'),HEAP_RECEIPT_SHA)
    require(profile['schema'] == 'sfl-heap4-component-binding-v1'
        and profile['scope'] == 'REUSE_ACTUAL_COMPONENT_EVIDENCE_NOT_A_NEW_PRODUCER_RUN'
        and profile['jvm'] == JVM and profile['fp_ratio'] == .17 and type(profile['fp_ratio']) is float
        and profile['closed_trees']['code'] == plan['closed_trees']['profile_code']
        and profile['closed_trees']['sizing_classes'] == plan['closed_trees']['sizing_classes']
        and receipt['contract_sha256'] == HEAP_PROFILE_SHA
        and receipt['status'] == 'HEAP4_COMPONENT_EVIDENCE_BOUND_REQUIRES_FRESH_FULL_RUNNER'
        and receipt['new_java_executions_in_this_binding'] == 0
        and receipt['full_adoption'] is False and receipt['minimum_ram'] == 'NOT_VERIFIED',
        'Capped profile binding differs')
    require(plan['dependency_pins'].get(str(HEAP_PROFILE/'contract.json')) == HEAP_PROFILE_SHA
        and plan['dependency_pins'].get(str(HEAP_PROFILE/'profile-readback-r2.json')) == HEAP_RECEIPT_SHA,
        'Capped profile dependency binding missing')
    config,fp,payload,review = [records[str(path)] for path in COMPONENT_REFS]
    require(config['status'] == 'HEAP_CAP_CONFIGURATION_OBSERVED_NOT_MODEL_PASS'
        and [row['name'] for row in config['stages']] ==
            ['flags-reference','sizing-reference','flags-capped','sizing-capped']
        and all(type(row['actual_exit']) is int and row['actual_exit'] == 0 for row in config['stages'])
        and typed_equal({key:config['stages'][2]['observed']['flags'][key] for key in FLAGS},FLAGS)
        and typed_equal(config['stages'][3]['observed']['sizing'],SIZING)
        and config['stages'][3]['observed']['independent_runtime_max'] == 4116185088,
        'Actual capped configuration differs')
    require(fp['status'] == 'ACTUAL_FP_CAPACITY_OBSERVED_NOT_MODEL_PASS'
        and [row['name'] for row in fp['stages']] == ['native-reference','native-capped'],
        'Actual FP construction pair missing')
    for row,ratio,runtime in zip(fp['stages'],(.05,.17),(13779861504,4116185088)):
        observed = row['observed']
        made = observed['constructed']
        require(type(row['actual_exit']) is int and row['actual_exit'] == 0
            and observed['input']['ratio'] == ratio and observed['input']['runtime_max_bytes'] == runtime
            and made['fp_set_actually_constructed'] is True
            and made['nested_max_table_counts'] == [16777216,16777216]
            and made['nested_table_capacities'] == [1048576,1048576]
            and made['aggregate_max_table_count'] == 33554432
            and observed['membership'] == dict(misses=512,new_keys=512,hits=512,duplicate_hits=512,
                root_size=512,nested_sizes=[256,256],disk_persistence_evaluated=False)
            and observed['cleanup']['closed'] is True and observed['cleanup']['unexported'] is True
            and observed['cleanup']['all_factory_server_binds_loopback'] is True,
            'Actual FP capacity or cleanup differs')
    for value in (config,fp):
        require(type(value['final_owned_active']) is int and value['final_owned_active'] == 0
            and type(value['full_conditions_completed']) is int and value['full_conditions_completed'] == 0
            and value['full_adoption'] is False and value['minimum_ram'] == 'NOT_VERIFIED',
            'Component evidence cannot claim a full result')
    original_refs = {str(path):digest for path,digest in QUALIFICATION_REFS.items() if path not in COMPONENT_REFS}
    require(review['status'] == 'HEAP4_COMPONENTS_AND_UNCHANGED_GATE_SCOPES_REVIEWED_FULL_PENDING'
        and review['original_checker_qualification_refs'] == original_refs
        and review['classes'] == plan['closed_trees']['overlay']
        and review['actual_fp_pair_equivalent'] is True
        and review['unchanged_small_model_scopes'] == [dict(action=action,count=count,heap='1024m',
            classes_sha256='ab7da72715dc9746f175b25bbc0bc4c27963946c2cbec6548f683dbe8ef3fa5a')
            for action,count in [('parity',5),('gates',56)]]
        and review['fp_source_readback_sha256'] == COMPONENT_REFS[FP_ROOT/'qualify-readback.json']
        and review['heap_configuration_readback_sha256'] == COMPONENT_REFS[CONFIG_ROOT/'qualify-readback.json']
        and review['capped_payload_readback_sha256'] == COMPONENT_REFS[PAYLOAD_ROOT/'comparison-readback.json']
        and payload['status'] == 'CAPPED_HEAP_LARGER_PAYLOAD_VERIFIED_NOT_MODEL_PASS'
        and payload['unchanged_native_class_bytes'] is True and payload['identical_payload_and_queue_checks'] is True
        and payload['maximum_heap_bytes'] == 4294967296 and payload['adopted'] is False,
        'Capped component or original-gate scope differs')
    return profile,config,fp


def historical_qualified_overlay(plan):
    require(plan['checker_qualification_refs'] == {str(path):digest for path,digest in QUALIFICATION_REFS.items()},
        'Exact rehash qualification references required')
    records = {str(path):read_verified_json(win_path(path),digest) for path,digest in QUALIFICATION_REFS.items()}
    compiled = records[str(Q2/'compile-readback.json')]
    qualified = records[str(Q2/'qualify-readback.json')]
    small = records[str(SMALL/'verification.json')]
    parity = records[str(SMALL/'parity-readback-r2.json')]
    gates = records[str(SMALL/'gates-readback-r2.json')]
    tree = plan['closed_trees']['overlay']
    core = compiled['class_trees']['overlay']
    composition = records[str(COMPOSITION)]
    formal = records[str(FACTORY_FORMAL)]
    factory = 'tlc2\\tool\\liveness\\LiveWorker.class'
    require(compiled['status'] == 'COMPILE_BYTES_VERIFIED_REQUIRES_QUALIFICATION'
        and qualified['status'] == 'REHASH_NATIVE_PROBES_VERIFIED_REQUIRES_FORMAL_AND_MODEL_CHECKS'
        and compiled['plan_sha256'] == qualified['plan_sha256'] == QUALIFICATION_REFS[Q2/'plan.json']
        and qualified['compiled_receipt_sha256'] == QUALIFICATION_REFS[Q2/'compile-readback.json']
        and compiled['class_trees'] == qualified['class_trees']
        and len(core['files']) == 19
        and composition['status'] == 'COMPOSED20_BYTES_VERIFIED_REQUIRES_ORIGINAL_SMALL_AND_FULL_GATES'
        and composition['core19_unchanged'] is True and composition['no_recompilation_claim'] is True
        and composition['classes'] == small['classes'] == parity['classes'] == gates['classes'] == tree
        and tree['files'].get(factory) == 'e385377aed0cc5ded79a13a51cbc9806ffee77023247a5b81bb7ae53347ce425'
        and {name:digest for name,digest in tree['files'].items() if name != factory} == core['files']
        and len(tree['files']) == 20 and all(name.replace('\\','/').startswith('tlc2/tool/liveness/') for name in tree['files']),
        'Qualified compiled/native/small overlay differs')
    require(small['status'] == 'REHASH_ORIGINAL_SMALL_GATES_QUALIFIED_FULL_PENDING'
        and [small['new_actual_parity_cases'],small['reused_stock_cases'],small['new_actual_gate_cases']] == [5,5,56]
        and small['full_conditions_completed'] == 0 and small['full_adoption'] is False
        and small['whole8_3_complete'] is False and small['minimum_ram'] == 'NOT_VERIFIED'
        and parity['status'] == 'REHASH_ORIGINAL_SMALL_PARITY_VERIFIED_FULL_PENDING'
        and gates['status'] == 'REHASH_ORIGINAL_SMALL_GATES_VERIFIED_FULL_PENDING'
        and len(parity['rows']) == 5 and len(gates['rows']) == 56
        and parity['full_conditions_completed'] == gates['full_conditions_completed'] == 0,
        'Small rehash scope/coverage differs')
    require(formal['status'] == 'NATIVE_AND_LEAN_EXPLICIT_CAPACITY_CORRESPONDENCE_VERIFIED_FULL_PENDING'
        and formal['comparison']['matched_rows'] == 12 and formal['comparison']['unique_converted_estimates'] == 10
        and formal['mismatch_controls'] == 2 and formal['full_adoption'] is False
        and formal['full_conditions_completed'] == 0, 'Pinned factory arithmetic/native correspondence differs')
    reuse = records[str(SMALL/'profile-reuse-review.json')]
    require(reuse['status'] == 'UNCHANGED_FLAGS_AND_SIZING_DEPENDENCIES_REVIEWED'
        and reuse['required_future_jvm_exactly'] == REFERENCE_JVM and reuse['runtime_probes_reused'] is False
        and reuse['current_new20_classes'] == tree
        and reuse['prior_profile_receipt_sha256'] == '6a4dc93ff3a1c22e7bfa5c8ef2939be8c9c163ffd176c34d2bf93c1023fcac5a',
        'JVM/sizing qualification scope differs')
    mirror = records[str(Q2/'selected-source-mirror.json')]
    require(mirror['status'] == 'SELECTED_CHECKER_SOURCE_MIRROR_MATCHES_ACTUAL_COMPILE_INPUTS'
        and mirror['recompiled_from_mirror'] is False and len(mirror['source_pins']) == 11,
        'Selected mirror scope differs')
    require(all(plan['dependency_pins'].get(name) == digest for name,digest in mirror['source_pins'].items()),
        'Selected mirror dependency missing or changed')
    small_plan = records[str(SMALL/'plan.json')]
    require(small_plan['classes'] == tree
        and all(plan['dependency_pins'].get(name) == digest for name,digest in small_plan['source_pins'].items()),
        'Selected small tooling dependency missing or changed')
    raw = {}
    for record in (compiled,qualified,parity,gates,small,composition,formal):
        for filename,digest in record['evidence_sha256'].items():
            require(filename not in raw or raw[filename] == digest, 'Conflicting qualification raw hash')
            raw[filename] = digest
    profile,config,fp = heap_profile_evidence(plan,records)
    for record in (config,fp):
        for filename,digest in record['evidence_sha256'].items():
            require(filename not in raw or raw[filename] == digest, 'Conflicting capped qualification raw hash')
            raw[filename] = digest
    require(plan['qualification_raw_pins'] == profile['qualification_raw_pins'] == raw, 'Exact native/small qualification raw set required')


def qualified_overlay(plan):
    """Independently bind historical20 and exact21, without relabelling old runs."""
    refs = {str(path):digest for path,digest in {**QUALIFICATION_REFS,**CHECKPOINT_REFS}.items()}
    require(plan['checker_qualification_refs'] == refs,'Exact21 qualification references required')
    historical = read_verified_json(win_path(HISTORICAL_CONTRACT),HISTORICAL_CONTRACT_SHA)
    historical_qualified_overlay(historical)
    require(all(plan['dependency_pins'].get(name) == digest for name,digest in historical['dependency_pins'].items()),
        'Historical component dependency missing or changed')
    primary = read_verified_json(win_path(CHECKPOINT/'qualification-readback-r1.json'),
                                 CHECKPOINT_REFS[CHECKPOINT/'qualification-readback-r1.json'])
    periodic = read_verified_json(win_path(CHECKPOINT/'periodic-readback-r4.json'),
                                  CHECKPOINT_REFS[CHECKPOINT/'periodic-readback-r4.json'])
    composition = read_verified_json(win_path(CHECKPOINT/'composed21-r1/readback.json'),
                                     CHECKPOINT_REFS[CHECKPOINT/'composed21-r1/readback.json'])
    independent = read_verified_json(win_path(CHECKPOINT/'composition-independent-r1.json'),
                                     CHECKPOINT_REFS[CHECKPOINT/'composition-independent-r1.json'])
    tree = plan['closed_trees']['overlay']
    old20 = historical['closed_trees']['overlay']
    require(tree == composition['classes'] == independent['classes']
        and composition['status'] == 'COMPOSED21_AND_CONDITIONAL_REUSE_REQUIRES_NEW_FULL_CONTRACT'
        and independent['status'] == 'SELECTED20_UNCHANGED_ADDED1_AND_STRICT_PERIODIC_BINDING_VERIFIED'
        and composition['selected20'] == old20 and composition['selected20_unchanged'] is True
        and independent['selected20_unchanged'] is True and composition['no_recompilation'] is True
        and len(old20['files']) == 20 and len(tree['files']) == 21
        and tree['files'].get(CHECKPOINT_CLASS) == CHECKPOINT_CLASS_SHA
        and {name:value for name,value in tree['files'].items() if name != CHECKPOINT_CLASS} == old20['files'],
        'Actual old20 plus exact checkpoint class required')
    require(typed_equal([composition['new21_historical_executions'],composition['reused_prior_non_checkpoint_cases'],
                         composition['actual_new21_periodic_fixture_cases'],composition['default_checkpoint_ms'],
                         composition['normal_default_cleanup_checkpoint_enabled']],[0,61,1,1800042,False])
        and typed_equal([independent['historical_raw_files'],independent['historical_non_checkpoint_reuse'],
                         independent['new21_historical_executions'],independent['frozen_inputs'],independent['periodic_raw_files']],
                        [244,61,0,141,172])
        and independent['composition_sha256'] == CHECKPOINT_REFS[CHECKPOINT/'composed21-r1/readback.json']
        and independent['periodic_sha256'] == CHECKPOINT_REFS[CHECKPOINT/'periodic-readback-r4.json'],
        'Historical non-checkpoint reuse is not a fresh21 execution')
    require(primary['status'] == 'NATIVE_FORMAL_VECTOR_AND_RAW_WITNESSES_VERIFIED'
        and primary['candidate_class_sha256'] == CHECKPOINT_CLASS_SHA
        and primary['all_class_bytes_reconstructed'] is True and primary['source_unchanged'] is True
        and typed_equal([primary['pc_vectors'],primary['line_vectors'],primary['metadata_vectors']],[124,16,3])
        and periodic['status'] == 'STOCK_AND_SELECTED20_PARTIAL_CHECKPOINTS_REPRODUCED_SELECTED21_PREFIXES_VERIFIED'
        and periodic['exact_entire_model_argv'] is True and periodic['mandatory_selected20_origins'] is True
        and [row['label'] for row in periodic['rows']] == ['stock','selected20','selected21']
        and len(periodic['rows'][2]['branches']) == 2
        and all(branch['checkpoint']['status'] == 'COMPLETE_RECORD_BOUNDARIES'
                and branch['checkpoint']['records'] > 0 and branch['final']['records'] > 0
                for branch in periodic['rows'][2]['branches']), 'Checkpoint native/formal qualification incomplete')
    for record in (composition,independent,periodic,primary):
        require(typed_equal([record['full_conditions_completed'],record['full_adoption'],record['minimum_ram']],
                            [0,False,'NOT_VERIFIED']), 'Partial qualification cannot grant completion')
    raw = dict(historical['qualification_raw_pins'])
    inputs = dict(composition['input_pins'])
    def merge(target,source):
        for filename,digest in source.items():
            require(filename not in target or target[filename] == digest,'Conflicting21 qualification hash')
            target[filename] = digest
    for record in (independent['evidence_sha256'],periodic['raw_pins'],composition['historical_raw_pins']):
        merge(raw,record)
    period_path = CHECKPOINT/'periodic-plan-r3.json'
    period_plan = read_verified_json(win_path(period_path),periodic['plan_sha256'])
    raw[str(period_path)] = periodic['plan_sha256']
    merge(inputs,period_plan['pins'])
    for label,field in (('builder-r1','builder_receipt_sha256'),('native-r2','native_receipt_sha256')):
        path = CHECKPOINT/label/'result.json'
        value = read_verified_json(win_path(path),primary[field])
        raw[str(path)] = primary[field]
        merge(inputs,value['sources' if label == 'builder-r1' else 'pins'])
        if label == 'native-r2': merge(raw,value['classes'])
    for name,expected in primary['formal'].items():
        root = CHECKPOINT/name
        value = read_verified_json(win_path(root/'result.json'),expected['result_sha256'])
        require(sha(win_path(root/'child.stdout.log')) == expected['stdout_sha256']
            and value['actual_wsl_exit'] == 0 and value['driver_result'] == 'PASS'
            and value['owned_survivors'] == [] and value['guard']['status'] == 'COMPLETE'
            and value['guard']['actual_child_exit'] == 0
            and value['source_sha256'] == value['final_source_sha256'], 'Checkpoint formal execution incomplete')
        merge(inputs,value['source_sha256'])
        merge(raw,{str(root/PureWindowsPath(path.relative_to(win_path(root)).as_posix())):sha(path)
                   for path in win_path(root).rglob('*') if path.is_file()})
    require(plan['qualification_raw_pins'] == raw, 'Exact historical and checkpoint raw closure differs')
    require(all(plan['dependency_pins'].get(name) == digest for name,digest in inputs.items()),
        'Checkpoint source/input dependency missing or changed')


def condition_counts(value, expected=None):
    require(type(value) is list and len(value) == 3 and all(type(n) is int and n >= 0 for n in value)
        and value[0] >= value[1] > 0 and value[2] == 0, 'Complete terminal counts required')
    require(value[1] == expected if expected is not None else value[1] >= 66449979,
        'Original completed domain missing')
    return value[1]


def terminal_receipt(value, action, plan, contract_sha):
    require(action in ('shipped','pair'),'Only completed large conditions may enter source gates')
    require(value['status'] == 'CANDIDATE_NATIVE_CONDITIONS_VERIFIED_REQUIRES_SOURCE_POSTCHECK'
        and value['action'] == action and value['contract_sha256'] == contract_sha
        and value['consumer_sha256'] == plan['source_pins'][COLLECTOR]
        and value['work'] == plan['works'][action], 'Candidate terminal/collector binding differs')
    require(type(value['full_conditions_completed']) is int and value['full_conditions_completed'] == 1
        and value['final_owned_active'] == 0 and type(value['final_owned_active']) is int
        and value['per_phase_closure_guard'] is True and value['whole_task_or_product_pass'] is False
        and value['minimum_ram'] == 'NOT_VERIFIED'
        and value['linux_source_postcheck'] == value['current_source_commit_binding'] == 'NOT_EVALUATED',
        'Candidate completion/source scope missing')
    names = ['shipped-small3'] if action == 'shipped' else PROPERTIES
    stages = value['stages']
    require([row['name'] for row in stages] == ['flags','sizing',*names]
        and all(type(row['actual_exit']) is int and row['actual_exit'] == 0 for row in stages),
        'Actual candidate stage set/exit differs')
    require(typed_equal(stages[0]['observed'],FLAGS),'Effective full JVM profile differs')
    sizing = stages[1]['observed']
    require(typed_equal(sizing,SIZING),'Qualified FP sizing differs')
    identities = [(row['pid'],row['created_filetime']) for row in stages]
    require(len(set(identities)) == len(stages) and all(type(pid) is int and pid > 0
        and type(birth) is int and birth > 0 for pid,birth in identities),'Fresh independent Java identities required')
    for row in stages:
        require(type(row['memory_samples']) is int and row['memory_samples'] > 0
            and type(row['requery_count']) is int and row['requery_count'] >= 0
            and type(row['peak_resident_bytes']) is int and 0 <= row['peak_resident_bytes'] <= POLICY['resident_cap_bytes']
            and type(row['peak_commit_bytes']) is int and 0 <= row['peak_commit_bytes'] <= POLICY['private_commit_cap_bytes'],
            'Native process cap/sample scope differs')
    counts = [condition_counts(row['observed'],36202260 if action == 'shipped' else None) for row in stages[2:]]
    require(action != 'pair' or counts[0] == counts[1],'Same full transition domain differs')
    required = {str(PureWindowsPath(value['work'])/filename) for filename in
        ('candidate-result.json','outer-owned-job-result.json','stable-startup-result.json','paging-baseline.json',
         'readiness-0.json','readiness-1.json','readiness-2.json')}
    for name in ['flags','sizing',*names]:
        directory = PureWindowsPath(value['work'])/name
        required.update(str(directory/file) for file in ('command.json','execution-result.json','owned-process.json',
            'stdout-stderr.log','terminal-resource.json','terminal-owned-memory.json','final-held-memory.json',
            'memory-observation-ledger.jsonl'))
        if name != 'flags':
            required.add(str(directory/'classload.log'))
        required.update(str(PureWindowsPath(value['work'])/(name+'-closure-'+side+'.json')) for side in ('before','after'))
        required.add(str(PureWindowsPath(value['work'])/(name+'-evidence-inventory.json')))
    lifecycle = PureWindowsPath(plan['lifecycle_work'])
    required.update(str(lifecycle/filename) for filename in ('lifecycle-result.json','abandon/before-abandon.json','abandon/after-abandon.json',
        'normal/result.json','nonzero/result.json','deadline/result.json','descendant/result.json'))
    require(required <= set(value['evidence_sha256']),'Required raw terminal/native evidence omitted')
    return counts


def complete_inventories(value, plan):
    work = PureWindowsPath(value['work'])
    evidence = value['evidence_sha256']
    for row in value['stages']:
        name = row['name']
        inventory_path = work/(name+'-evidence-inventory.json')
        inventory = read_verified_json(win_path(inventory_path),evidence[str(inventory_path)])
        folders = [win_path(work/name)]
        if name not in ('flags','sizing'):
            folders.append(win_path(work/('index-'+name)))
        actual = {PureWindowsPath(str(path.relative_to(win_path(work)))).as_posix()
                  for folder in folders for path in folder.rglob('*') if path.is_file()}
        expected = {}
        for relative,digest in inventory['files'].items():
            member = PureWindowsPath(relative)
            require(not member.drive and not member.is_absolute() and '..' not in member.parts,
                'Relative native inventory path required')
            canonical = member.as_posix()
            require(canonical not in expected, 'Duplicate normalized native inventory path')
            expected[canonical] = digest
            require(evidence.get(str(work/member)) == digest, 'Native inventory/receipt hash differs')
        require(actual == set(expected) and actual, 'Complete native stage/index inventory required')
    life = PureWindowsPath(plan['lifecycle_work'])
    lifecycle_path = life/'lifecycle-result.json'
    lifecycle = read_verified_json(win_path(lifecycle_path),evidence[str(lifecycle_path)])
    wrapper = str(REPO/'scripts/temperature-pair-verification/candidate_checkpoint_r1/invoke-rehash.ps1')
    require(lifecycle['status'] == 'OWNED_LIFECYCLE_CHECKED'
        and lifecycle['scope'] == 'DEVELOPMENT_FIXTURES_ONLY'
        and lifecycle['contract_sha256'] == value['contract_sha256']
        and lifecycle['wrapper_sha256'] == plan['source_pins'][wrapper]
        and lifecycle['source_sha256'] == 'd4237376c03afc729acd1158d206079c8a63bdfdb07c04d15ee9f1b75f3333ba'
        and lifecycle['budget_ceiling'] == 87600 and lifecycle['over_budget_rejected'] is True
        and lifecycle['model_result'] == 'NOT_EVALUATED', 'Fresh R2 lifecycle identity/scope differs')
    expected_cases = [('normal',0,False,[]),('nonzero',23,False,[]),
                      ('deadline',1,True,['outer-deadline']),('descendant',17,True,['outer-descendants-remain'])]
    require(lifecycle['checks'] == [dict(name=name,actual_exit=code,termination=termination,active_after=0)
        for name,code,termination,_ in expected_cases]+[dict(name='abrupt-controller-exit',actual_exit=23,owned_survivors=0)],
        'Complete lifecycle case set required')
    for name,code,termination,errors in expected_cases:
        filename = life/name/'result.json'
        actual = read_verified_json(win_path(filename),evidence[str(filename)])
        require(type(actual['actual_exit_code']) is int and actual['actual_exit_code'] == code
            and actual['status'] == ('PASS' if name == 'normal' else 'FAIL')
            and actual['termination_requested'] is termination and actual['errors'] == errors
            and actual['created_suspended'] is True and actual['job_assigned_before_resume'] is True
            and actual['job_after_cleanup'][1] == 0, 'Actual lifecycle termination differs')
    before,after = (read_verified_json(win_path(life/'abandon'/name),evidence[str(life/'abandon'/name)])
                    for name in ('before-abandon.json','after-abandon.json'))
    require(before['status'] == 'OBSERVED' and before['root']['owned'] is True and before['members']
        and after['controller_exit'] == 23 and after['controller_pid'] > 0
        and 0 < after['controller_created_filetime'] < after['controller_exited_filetime']
        and after['controller_exited_filetime']-after['controller_created_filetime'] <= 200_000_000
        and after['checked_members'] == before['members'] and after['survivors'] == []
        and 0 <= after['survivor_wait_ms'] <= 5000, 'Abrupt lifecycle cleanup differs')


def closed_trees(plan):
    require(set(plan['closed_trees']) == {'code','inputs','overlay','sizing_classes','profile_code'},'Closed tree role set differs')
    for tree in plan['closed_trees'].values():
        root = win_path(tree['root'])
        require(root.is_absolute() and root.resolve(strict=True) == root and not root.is_symlink()
            and not root.is_junction(),'Closed root redirected')
        expected = {}
        for relative,digest in tree['files'].items():
            relative_path = PureWindowsPath(relative)
            require(not relative_path.drive and not relative_path.is_absolute() and '..' not in relative_path.parts,
                'Relative closed-tree path required')
            expected[relative_path.as_posix()] = digest
        actual = {}
        for filename in root.rglob('*'):
            require(not filename.is_symlink() and not filename.is_junction()
                and filename.resolve(strict=True) == filename,'Closed tree contains redirected input')
            if filename.is_dir():
                continue
            require(filename.is_file(),'Nonregular closed-tree input')
            actual[filename.relative_to(root).as_posix()] = filename
        require(set(actual) == set(expected),'Closed file set changed')
        for relative,filename in actual.items():
            require(sha(filename) == expected[relative],'Closed input bytes changed')


def case_log(raw,name,pid,counts,case):
    banners = re.findall(r'^Running breadth-first search Model-Checking with fp (\d+) and seed (-?\d+) with (\d+) workers\b[^\r\n]*\[pid: (\d+)\]',raw,re.M)
    require(banners == [(str(case['fp']),case['seed'],str(case['workers']),str(pid))],'Raw model execution banner differs')
    require(not any(marker in raw for marker in ('Starting recovery from checkpoint','OutOfMemoryError',
        'SFL_INDEX_STORAGE_FATAL','SFL_TABLEAU_STORAGE_FATAL','java.io.IOException','java.io.EOFException',
        'Deadlock reached','Parsing or semantic analysis failed','Exception in thread'))
        and re.search(r'^Error:',raw,re.M) is None,'Raw runtime failure is not model completion')
    branches = 2 if name in ('fixture','shipped-small3') else 1
    require(re.findall(r'^Implied-temporal checking--satisfiability problem has (\d+) branches\.$',raw,re.M) == [str(branches)]
        and 'Finished computing initial states: 1 distinct state' in raw
        and 'Finished checking temporal properties' in raw
        and 'Model checking completed. No error has been found.' in raw,'Raw complete temporal result missing')
    rows = re.findall(r'^([0-9,]+) states generated, ([0-9,]+) distinct states found, ([0-9,]+) states left on queue\.$',raw,re.M)
    require(len(rows) == 1 and [int(n.replace(',','')) for n in rows[0]] == counts,'Raw complete model counts differ')
    marker = ('Checking 2 branches of temporal properties' if branches == 2 else 'Checking temporal properties')
    temporal = re.findall(r'^'+re.escape(marker)+r' for the complete state space with ([0-9,]+) total distinct states at ',raw,re.M)
    expected = 72404520 if name == 'shipped-small3' else counts[1]*branches
    require(len(temporal) == 1 and int(temporal[0].replace(',','')) == expected,'Raw complete temporal graph differs')


def expected_argv(plan,old,work,name):
    if name == 'flags':
        return [old['java'],*JVM,'-XX:+PrintFlagsFinal','-version']
    jar = str(MANIFEST.parent/'tools/tla2tools-v1.7.4.jar')
    if name == 'sizing':
        classpath = plan['closed_trees']['sizing_classes']['root']+';'+plan['closed_trees']['overlay']['root']+';'+jar
        return [old['java'],*JVM,'-Xlog:class+load=info:file=classload.log:uptimemillis','-cp',classpath,
                'tlc2.tool.fp.ResourceSizingProbe','0.17']
    case = plan['cases'][name]
    return [old['java'],*JVM,'-Dtlc2.tool.ModelChecker.vetoCleanup=true','-Dtlc2.tool.queue.DiskStateQueue.BufSize=8192',
        '-Dsfl.index.storageRoot='+str(PureWindowsPath(work)/('index-'+name)),
        '-Xlog:class+load=info:file=classload.log:uptimemillis','-cp',plan['closed_trees']['overlay']['root']+';'+jar,
        'tlc2.TLC','-workers',str(case['workers']),'-fp',str(case['fp']),'-seed',case['seed'],
        '-fpbits','1','-fpmem','0.17','-lncheck','final','-checkpoint','1',
        '-metadir',str(PureWindowsPath(work)/name/'states'),'-config',str(PureWindowsPath(plan['input_directory'])/case['cfg']),
        str(PureWindowsPath(plan['input_directory'])/'TemperatureOutputHandover.tla')]


def controller_handoff(value, plan, old):
    work = PureWindowsPath(value['work'])
    evidence = value['evidence_sha256']
    def bound(relative):
        filename = work/relative
        return read_verified_json(win_path(filename), evidence[str(filename)])
    outer,report = bound('outer-owned-job-result.json'),bound('candidate-result.json')
    root = outer['job_observation_before_cleanup']['root']
    budget = plan['actions'][value['action']]['parent_seconds']
    require(root['owned'] is True and root['signaled'] is True and root['error'] is None
        and type(root['exit_code']) is int and root['exit_code'] == 0 and root['pid'] == outer['pid']
        and root['executable'] == str(REPO/'backend/.venv/Scripts/python.exe')
        and 0 < root['created_filetime'] < root['exited_filetime']
        and (root['exited_filetime']-root['created_filetime'])/10_000_000 <= budget
        and 0 < outer['elapsed_seconds'] <= budget, 'Bound held controller identity/lifetime differs')
    contract = str(PureWindowsPath(plan['input_directory']).parent/'contract.json')
    qualification = None if value['action'] == 'fixture' else FIXTURE_SHA
    cli = [str(REPO/'scripts/temperature-pair-verification/candidate_checkpoint_r1/run_rehash.py'),
        '--contract',contract,'--contract-sha256',value['contract_sha256'],'--action',value['action'],'--work',str(work)]
    if qualification is not None:
        cli.extend(['--qualification-sha256',qualification])
    require(report['schema'] == 'sfl-candidate-native-run-v1'
        and report['status'] == 'CAPTURED_REQUIRES_INDEPENDENT_READBACK'
        and report['action'] == value['action'] and report['contract_path'] == contract
        and report['contract_sha256'] == value['contract_sha256'] and report['controller_argv'] == cli
        and report['qualification_sha256'] == qualification and report['errors'] == []
        and report['checkpoint_recovery'] is False and report['automatic_retries'] == 0
        and [row['name'] for row in report['phases']] == [row['name'] for row in value['stages']],
        'Bound controller report/qualification CLI differs')
    lineage = report['controller_identity']
    own,parent = lineage['self'],lineage['parent']
    require(lineage['schema'] == 'sfl-live-controller-lineage-v1' and lineage['inherited_job_confirmed'] is True,
        'Bound controller lineage/job missing')
    for identity in (own,parent):
        require(type(identity['pid']) is int and identity['pid'] > 0
            and type(identity['created_filetime']) is int and identity['created_filetime'] > 0
            and identity['observed_live'] is True, 'Bound controller lineage identity missing')
    first = bound(value['stages'][0]['name']+'/owned-process.json')['created_filetime']
    before,after = lineage['captured_before_filetime'],lineage['captured_after_filetime']
    images = {name for name in old['files'] if name.lower().endswith('python.exe')}
    require(type(before) is int and type(after) is int and report['controller_pid'] == own['pid']
        and root['created_filetime'] <= own['created_filetime'] <= before <= after < first
        and after < root['exited_filetime'] and parent['created_filetime'] <= own['created_filetime']
        and own['pid'] != parent['pid'] and own['executable'] in images and root['executable'] in images,
        'Bound controller lineage timing/image differs')
    held = own if own['pid'] == root['pid'] else parent
    require(all(held[key] == root[key] for key in ('pid','created_filetime','executable'))
        and (own['pid'] == root['pid'] or own['executable'] != root['executable']),
        'Controller is not the held root or its direct child')
    last = root['created_filetime']
    for row in value['stages']:
        stage = bound(row['name']+'/final-held-memory.json')
        require(last <= stage['times']['created'] < stage['times']['exited'] <= root['exited_filetime'],
            'Bound stages exceed sequential controller lifetime')
        last = stage['times']['exited']


def fixture_admission(plan, old):
    filename = PureWindowsPath(plan['input_directory']).parent/'fixture-readback.json'
    value = read_verified_json(win_path(filename),FIXTURE_SHA)
    require(value['status'] == 'CANDIDATE_NATIVE_CONDITIONS_VERIFIED_REQUIRES_SOURCE_POSTCHECK'
        and value['action'] == 'fixture' and value['contract_sha256'] == CONTRACT_SHA
        and value['consumer_sha256'] == plan['source_pins'][COLLECTOR]
        and value['work'] == plan['works']['fixture']
        and type(value['full_conditions_completed']) is int and value['full_conditions_completed'] == 0
        and value['final_owned_active'] == 0 and value['minimum_ram'] == 'NOT_VERIFIED'
        and value['per_phase_closure_guard'] is True and value['whole_task_or_product_pass'] is False
        and [row['name'] for row in value['stages']] == ['flags','sizing','fixture']
        and all(type(row['actual_exit']) is int and row['actual_exit'] == 0 for row in value['stages'])
        and value['stages'][-1]['observed'] == [17637,5916,0], 'Exact bounded fixture admission scope differs')
    for name,digest in value['evidence_sha256'].items():
        require(sha(win_path(name)) == digest, 'Bounded fixture admission evidence changed: '+name)
    controller_handoff(value,plan,old)
    complete_inventories(value,plan)


def actual_class_origins(text,plan):
    jar = 'file:/'+MANIFEST.parent.as_posix()+'/tools/tla2tools-v1.7.4.jar'
    overlay = 'file:/'+PureWindowsPath(plan['closed_trees']['overlay']['root']).as_posix()+'/'
    for name in ('tlc2.TLC','tlc2.TLCGlobals','tlc2.tool.liveness.GraphNode'):
        require(re.findall(re.escape(name)+r' source: ([^\r\n]+)',text) == [jar],
                'Required original class origin differs: '+name)
    for name in ('tlc2.tool.ModelChecker','tlc2.tool.liveness.TableauNodePtrTable',
                 'tlc2.tool.liveness.TableauDiskGraph','tlc2.tool.liveness.LiveWorker'):
        require(re.findall(re.escape(name)+r' source: ([^\r\n]+)',text) == [overlay],
                'Required21 class origin differs: '+name)


def raw_handoff(value,plan,old):
    work = PureWindowsPath(value['work'])
    outer = read(win_path(work/'outer-owned-job-result.json'))
    require(outer['status'] == 'PASS' and outer['actual_exit_code'] == 0 and not outer['errors']
        and outer['termination_requested'] is False and outer['created_suspended'] is True
        and outer['job_assigned_before_resume'] is True and outer['job_after_cleanup'][1] == 0
        and outer['job_drain']['idle_confirmed'] is True,'Raw owned controller did not complete')
    for row in value['stages']:
        name = row['name']
        folder = work/name
        identity,execution,command,held,terminal,memory = (read(win_path(folder/filename)) for filename in
            ('owned-process.json','execution-result.json','command.json','final-held-memory.json','terminal-resource.json','terminal-owned-memory.json'))
        raw_path = win_path(folder/'stdout-stderr.log')
        argv = expected_argv(plan,old,work,name)
        require(identity['pid'] == row['pid'] and identity['created_filetime'] == row['created_filetime']
            and command == dict(argv=argv,cwd=str(folder),automatic_retries=0) and identity['argv'] == argv
            and identity['executable'] == argv[0] and execution['actual_java_exit'] == 0 and execution['reason'] is None
            and execution['log_sha256'] == sha(raw_path),'Raw execution/receipt association differs')
        require(held['available'] is True and held['actual_exit'] == 0 and held['errors'] == [] and held['pid'] == row['pid']
            and held['times']['created'] == row['created_filetime'] and held['times']['exited'] > row['created_filetime']
            and terminal['owned_java_process_times_utc'] == held['times'] and terminal['terminal_java_exit'] == 0
            and terminal['terminal_counter_utc_coverage_confirmed'] is True and terminal['terminal_owned_memory'] == memory,
            'Raw held/terminal completion differs')
        for key in ('peak_resident_bytes','peak_commit_bytes'):
            require(held['memory'][key] == memory[key] == row[key],'Raw terminal peak differs')
        raw = raw_path.read_text(encoding='utf-8')
        if name == 'flags':
            pairs = [(key,val) for key,val in re.findall(r'^\s*\w+\s+(\w+)\s+=\s+(\S+)',raw,re.M) if key in FLAGS]
            observed = {key:val == 'true' if val in ('true','false') else int(val) for key,val in pairs}
            require(len(pairs) == len(FLAGS) and typed_equal(observed,FLAGS),'Raw effective JVM flags differ')
        elif name == 'sizing':
            require(json.loads(raw) == row['observed'],'Raw FP sizing differs')
        else:
            case_log(raw,name,row['pid'],row['observed'],plan['cases'][name])
            actual_class_origins(win_path(folder/'classload.log').read_text(encoding='utf-8'),plan)


def native_inputs(contract,contract_sha,receipts):
    require(contract_sha == CONTRACT_SHA,'Exact reviewed candidate contract required')
    require(type(contract_sha) is str and re.fullmatch(r'[a-f0-9]{64}',contract_sha), 'Exact candidate contract required')
    plan = read_verified_json(contract,contract_sha)
    fixed_contract(plan)
    require(set(receipts) == {'shipped','pair'},'Both native conditions required')
    # Refuse partial/fixture receipts before scanning the historical raw files.
    values = {}
    for action,(filename,digest) in receipts.items():
        require(type(digest) is str and re.fullmatch(r'[a-f0-9]{64}',digest), 'Exact completed native receipt required')
        value = read_verified_json(filename,digest)
        terminal_receipt(value,action,plan,contract_sha)
        values[action] = value
    old_manifest = win_path(MANIFEST)
    require(sha(old_manifest) == MANIFEST_SHA,'Original native manifest changed')
    old = read(old_manifest)
    require(len(old['files']) == 563 and len(old['current_source_pins']) == 32,'Original source/tool closure differs')
    for name,digest in old['current_source_pins'].items():
        require(sha(win_path(str(REPO/name))) == digest,'Current source changed before source postcheck')
    for mapping in (old['files'],plan['source_pins'],plan['input_pins'],plan['evidence_pins'],
                    plan['dependency_pins'],plan['source_snapshots'],plan['checker_qualification_refs'],plan['qualification_raw_pins']):
        for name,digest in mapping.items():
            require(sha(win_path(name)) == digest,'Bound source/evidence changed: '+name)
    closed_trees(plan)
    qualified_overlay(plan)
    collector = win_path(COLLECTOR)
    require(sha(collector) == plan['source_pins'][COLLECTOR],'Actual candidate reader source changed')
    fixture_admission(plan,old)
    for value in values.values():
        for name,expected in value['evidence_sha256'].items():
            require(sha(win_path(name)) == expected,'Native evidence changed: '+name)
        controller_handoff(value,plan,old)
        raw_handoff(value,plan,old)
        complete_inventories(value,plan)
    identities = [(row['pid'],row['created_filetime']) for value in values.values() for row in value['stages']]
    require(len(set(identities)) == len(identities),'Different conditions reuse the same Java execution')
    return plan,values


def run(contract,contract_sha,receipts,output):
    require(sys.flags.optimize == 0 and os.name == 'posix'
        and 'microsoft' in Path('/proc/sys/kernel/osrelease').read_text().lower(),'Reviewed nonoptimized WSL execution required')
    driver_sha = sha(Path(__file__))
    evidence_started = time.monotonic()
    plan,values = native_inputs(contract,contract_sha,receipts)
    preflight_elapsed = time.monotonic()-evidence_started
    require(preflight_elapsed < EVIDENCE_SECONDS,'Native evidence preflight budget exhausted')
    work = win_path(plan['works']['pair'])
    require(work.resolve() == work and not work.is_symlink() and not work.is_junction()
        and output.resolve().parent == work and not output.exists(),'New postcheck in the pair work required')
    fd_path = output.with_name(output.stem+'-fd.json')
    require(not fd_path.exists(),'New root FD record required')
    reference,old = load_reference()
    package,hashes = old.preparation()
    sys.path.insert(0,str(package))
    import approval_gates as gates
    require(Path(gates.__file__).resolve() == (package/'approval_gates.py').resolve(),'Original gate module origin differs')
    snapshot = read(package/'identity-manifest.json')
    gate_started = time.monotonic()
    deadline = gate_started+120
    gates.protected_identity(snapshot)
    require(time.monotonic() < deadline,'Protected source budget exhausted')
    binding = gates.original_source_binding(snapshot)
    require(time.monotonic() < deadline,'Original binding budget exhausted')
    gates.fd_gate(fd_path)
    require(time.monotonic() < deadline,'Root FD budget exhausted')
    gates.protected_identity(snapshot)
    require(time.monotonic() < deadline,'Final protected source budget exhausted')
    require(old.preparation()[1] == hashes and sha(win_path(REFERENCE)) == REFERENCE_SHA
        and sha(win_path(reference.OLD)) == reference.OLD_SHA,'Original gate bytes changed during execution')
    fd_sha = sha(fd_path)
    require(sha(Path(__file__)) == driver_sha,'Postcheck driver changed during gates')
    gate_elapsed = time.monotonic()-gate_started
    require(gate_elapsed < 120,'Final source-postcheck verification budget exhausted')
    # The large native-evidence scan has its own budget; it is not one of the
    # original four Linux gates. No COMPLETE is written if its inputs changed.
    seal_started = time.monotonic()
    final_plan,final_values = native_inputs(contract,contract_sha,receipts)
    require(final_plan == plan and final_values == values,'Native evidence binding changed during gates')
    require(sha(Path(__file__)) == driver_sha and sha(fd_path) == fd_sha,
        'Postcheck driver or FD record changed during final evidence seal')
    require(old.preparation()[1] == hashes and sha(win_path(REFERENCE)) == REFERENCE_SHA
        and sha(win_path(reference.OLD)) == reference.OLD_SHA,'Original gate bytes changed during final seal')
    seal_elapsed = time.monotonic()-seal_started
    require(seal_elapsed < EVIDENCE_SECONDS,'Native evidence seal budget exhausted')
    result = dict(schema='sfl-rehash-original-source-postcheck-v1',
        status='OLD_SOURCE_AND_FD_POSTCHECK_COMPLETE_CURRENT_BINDING_PENDING',
        candidate_contract_sha256=contract_sha,native_receipt_sha256={key:digest for key,(_path,digest) in receipts.items()},
        fixture_admission_sha256=FIXTURE_SHA,
        native_conditions=['shipped','pair'],original_preparation_sha256=old.PREP_SHA,
        helper_hashes=hashes,old_source_binding=binding,root_fd_record_sha256=fd_sha,
        linux_source_postcheck_executed=True,current_source_commit_binding='NOT_EVALUATED',whole_task_or_product_pass=False,
        native_evidence_revalidated_after_gates=True,evidence_phase_budget_seconds=EVIDENCE_SECONDS,
        evidence_preflight_elapsed_seconds=preflight_elapsed,evidence_seal_elapsed_seconds=seal_elapsed,
        observed_utc=datetime.now(timezone.utc).isoformat(),driver_sha256=driver_sha,
        elapsed_seconds=gate_elapsed)
    with output.open('x',encoding='utf-8') as stream:
        json.dump(result,stream,indent=2)
        stream.write('\n')
    return result


if __name__ == '__main__':
    parser = argparse.ArgumentParser()
    modes = parser.add_mutually_exclusive_group(required=True)
    modes.add_argument('--prepared',action='store_true')
    modes.add_argument('--run',action='store_true')
    parser.add_argument('--contract',type=Path)
    parser.add_argument('--contract-sha256')
    parser.add_argument('--shipped-receipt',type=Path)
    parser.add_argument('--shipped-sha256')
    parser.add_argument('--pair-receipt',type=Path)
    parser.add_argument('--pair-sha256')
    parser.add_argument('--output',type=Path)
    args = parser.parse_args()
    if args.prepared:
        _reference,old = load_reference()
        package,hashes = old.preparation()
        result = dict(status='PREPARED_NO_LINUX_SOURCE_GATE_EXECUTED',package=str(package),helper_hashes=hashes,
            linux_source_postcheck_executed=False,current_source_commit_binding='NOT_EVALUATED')
    else:
        require(all(value is not None for value in (args.contract,args.contract_sha256,args.shipped_receipt,
            args.shipped_sha256,args.pair_receipt,args.pair_sha256,args.output)),'Both exact completed receipts and new output required')
        result = run(args.contract,args.contract_sha256,
            dict(shipped=(args.shipped_receipt,args.shipped_sha256),pair=(args.pair_receipt,args.pair_sha256)),args.output)
    print(json.dumps(result))
