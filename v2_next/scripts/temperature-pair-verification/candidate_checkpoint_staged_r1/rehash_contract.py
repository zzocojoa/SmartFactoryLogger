"""Fixed21-class checkpoint revision; keeps historical20 and original full obligations."""
import importlib.util
import hashlib
import os
from pathlib import Path
import re
import sys
import time

CODE = Path(__file__).resolve().parent
from policy_paths import expected_source_sha
REPO = CODE.parents[2]
PROFILE = Path(r'C:\Users\user\Desktop\SmartFactory\IDXHEAP4_20261120_b8912da3')
sys.path.insert(0, str(CODE.parent))
spec = importlib.util.spec_from_file_location('rehash_capped_profile', Path(__file__).with_name('capped_profile.py'))
p = importlib.util.module_from_spec(spec)
spec.loader.exec_module(p)
c = p.c
GIB = c.GIB
PROFILE_SHA = '10a8d00d9025f919af0ad15a622993d9bd750dbbbe23c8e7b8f9b9a299058f25'
PROFILE_RECEIPT_SHA = '740d2a982ac09adf44151cc54d5267fae6e8b228872fbca7b03d5f4a481233a3'
POLICY = dict(p.POLICY, resident_cap_bytes=11*GIB//2, private_commit_cap_bytes=11*GIB//2,
              java_prelaunch_bytes=9*GIB, body_startup_bytes=10*GIB,
              stable_startup_bytes=10*GIB+64*1024**2,
              parent_seconds=87600, stage_seconds=86400,
              finalization_reserve_seconds=20, disk_floor_bytes=50*GIB,
              artifact_cap_bytes=150*GIB, log_cap_bytes=64*1024**2)
CASES = {
    'fixture': dict(cfg='direct1.cfg', workers=8, fp=116, seed='-8572661684580612463',
                    seconds=120, branches=2, distinct=5916, temporal_distinct=11832),
    'shipped-small3': dict(cfg='shipped-small3.cfg', workers=8, fp=17, seed='-4685286266038446160',
                          seconds=43200, branches=2, distinct=36202260, temporal_distinct=72404520),
    'DrainTerminates': dict(cfg='DrainTerminates.cfg', workers=8, fp=116, seed='-8572661684580612463',
                           seconds=86400, branches=1, distinct=None, temporal_distinct=None),
    'CallerReturns': dict(cfg='CallerReturns.cfg', workers=8, fp=116, seed='-8572661684580612463',
                         seconds=86400, branches=1, distinct=None, temporal_distinct=None),
}
ACTIONS = {
    'fixture': dict(cases=['fixture'], parent_seconds=300, prefix='IDXCFX_'),
    'shipped': dict(cases=['shipped-small3'], parent_seconds=44400, prefix='IDXSHIP_'),
    'drain': dict(cases=['DrainTerminates'], parent_seconds=87600, prefix='IDXDIRECT_'),
    'caller': dict(cases=['CallerReturns'], parent_seconds=87600, prefix='IDXDIRECT_'),
}
SOURCES = ('native_artifact_policy.py', 'artifact_inventory_scan.py', 'audit_rehash.py', 'capped_profile.py', 'historical_contract.py', 'invoke-rehash.ps1', 'invoke-shell-launch.ps1', 'policy_paths.py', 'reference_profile.py', 'rehash_contract.py', 'rehash_memory_capture.py', 'run_rehash.py', 'runtime_readback.py')
POLICY_BINDING = {'active_path': 'C:\\Users\\user\\Documents\\GitHub\\SmartFactoryLogger\\v2_next\\AGENTS.md', 'active_sha256': 'fadf9ed76e0d84c714d34df4b9d3afadee9f85a01d0e9e922a0971fdbbe4bae3', 'historical_path': 'C:\\Users\\user\\Documents\\GitHub\\SmartFactoryLogger\\v2_next\\artifacts\\temperature-policy-binding\\20261122\\binding-26be159d\\AGENTS.historical.md', 'historical_sha256': '3ef503f6fd1907c59a97ad238d0f8021f4584eeec43901a1fd7edc0f785d24e2', 'evidence_path': 'C:\\Users\\user\\Documents\\GitHub\\SmartFactoryLogger\\v2_next\\artifacts\\temperature-policy-binding\\20261122\\binding-26be159d\\binding-readback.json', 'evidence_sha256': '93cd1871e102b5a5bce67a0d227e5245fc25bdddab4f4ccc5f5ddebce6e003fd'}
SMALL = c.DESKTOP/'IDXRSMALL_20261120_0526cfb3'
Q2 = c.DESKTOP/'IDXREHASH_OWNER_20261120_613c7d94'
COMPOSITION = c.DESKTOP/'STACKJOIN_20261120_c264e871/readback.json'
FACTORY_FORMAL = c.DESKTOP/'STACK_FORMAL_20261120_f9d791e1/factory-formal-readback.json'
QUALIFICATION_REFS = {
    c.DESKTOP/'IDXRSMALL_20261120_0526cfb3/verification.json':'7defcb74df377c220fd97abbeca7146576ad73263fb399ce3d38dbdcd3a4d4b8',
    c.DESKTOP/'IDXRSMALL_20261120_0526cfb3/parity-readback-r2.json':'3891935ec4e0ebf9ded46ea3e78ef2f5c1e52f3509fe5d09dc9eee5a9d7e66df',
    c.DESKTOP/'IDXRSMALL_20261120_0526cfb3/gates-readback-r2.json':'8b477985728b76cbb63743aab3fe5fbc3ae619fe639c9f1757d5af1547d7a35d',
    c.DESKTOP/'IDXRSMALL_20261120_0526cfb3/profile-reuse-review.json':'ccccf0ae908eab2aca1f31724f6a7cc2728848403261250fa7c3646da3c8410a',
    c.DESKTOP/'IDXREHASH_OWNER_20261120_613c7d94/compile-readback.json':'1da3d5778566cf68d93a2abd91857a4b901dae2d58fd9dbfb4d3bd5eecf3365c',
    c.DESKTOP/'IDXREHASH_OWNER_20261120_613c7d94/qualify-readback.json':'52a04b37ddf7df61c62ac6bcd94daefdb88b7bca8a33ba1be990654ab2ef19e5',
    c.DESKTOP/'IDXREHASH_OWNER_20261120_613c7d94/plan.json':'4fbd0fd75b1f8305ff31265f27e88652661830556d0d1e426e879786ad744e0b',
    c.DESKTOP/'KEYCOHER_20261119_69ed4a20/verification.json':'4052bdfdfe44dc176a3c18cfe8b32167a574122a7e53888923b7fefa6d55513b',
    c.DESKTOP/'TRCOPY_R2_20261119_a092b6d1/readback.json':'18f09e083d912f516f7a000f68ebfb6d3ba3458f1fbd3bf0143a22f6ba35f282',
    c.DESKTOP/'IDXKEY_AUDIT_20261119_9194e7a2/source-inputs-r2.json':'652b8bbf744c5313eee9f2bbad7b42cf6e9a13a1aca3e3a059afff5c62aa341a',
    c.DESKTOP/'IDXREHASH_OWNER_20261119_584a1f1a/capacity-component-readback.json':'cad5212c6290f48d3a3c15ddf7a3b9570ad0eb898a1ac511ad5357f2d036c138',
    c.DESKTOP/'IDXREHASH_OWNER_20261119_584a1f1a/source-correspondence-review.json':'55cee87de04024505fb82a3fdf3150ccff98ae8c2c400269700a03e093c070f6',
    c.DESKTOP/'IDXREHASH_OWNER_20261119_584a1f1a/class-difference-review.json':'e5aaf10f152b5eefdf561a7d68b116140b712faf39d9b918ffc908a68d63b265',
    c.DESKTOP/'IDXREHASH_OWNER_20261119_584a1f1a/native-selection-report.json':'38b00bd985eb03f7a9a0c93cb789f1a456bb9f8328431a30bba70e21b438c9f2',
    c.DESKTOP/'IDXREHASH_OWNER_20261120_613c7d94/selected-source-mirror.json':'8b697e1a11c68f9667c972ea483fa0ee5de19be64a664fd7e181ef20cccf2339',
    c.DESKTOP/'IDXRSMALL_20261120_0526cfb3/plan.json':'becfde206391f9427c648058e74878ab8045d63a2a67c9381ba608f6d717fb55',
    c.DESKTOP/'IDXREHASH_OWNER_20261120_613c7d94/native-source-review.json':'4d066c94d24d6b07083d1228705f3bde89fa72bc1e7f7b03cbf954a8ddb9f15c',
    c.DESKTOP/'IDXREHASH_OWNER_20261120_8d912c7f/formal-readback.json':'5776ebed75307fb01e3371e31ac954726b2ec345d9aa18e2d085d9126302d9be',
}
QUALIFICATION_REFS[COMPOSITION] = 'd20cd71cb8230039082bbc95f0959458367d0b3f76019691dee741ab86a3a2da'
QUALIFICATION_REFS[FACTORY_FORMAL] = '724dd08c5b45b124686b188e39ac065c395be9b843744294dc1f0c3be6202996'
CHECKPOINT = c.DESKTOP/'CHKPT_20261121_70b7c2a1'
CHECKPOINT_CLASS = 'tlc2\\tool\\ModelChecker.class'
CHECKPOINT_CLASS_SHA = '414baf75374d763ad8e0c23608033bdfb1f5777aa9fba65fb74ffbe3a2d4fbb1'
CHECKPOINT_REFS = {
    CHECKPOINT/'qualification-readback-r1.json':'3dec5aacc07769c3dc710c3980f0ea3c8007aec572c1bb3573eaf7a3d1b8e75c',
    CHECKPOINT/'periodic-readback-r4.json':'718cfaab78d2a331bb69b3bac1476441b2e62cb0d77d2cc14d3c73aaf0e3cd17',
    CHECKPOINT/'composed21-r1/readback.json':'0e2ee34b59120a9bf06237ec1e38e1e714714ddc3da13c0efd0d4cd84202c114',
    CHECKPOINT/'composition-independent-r1.json':'9d0a462c4ca25c1be52f93228d4a615839a3184793fda54dae4396e874aabbac',
}


def artifact_cap_gib(case):
    return POLICY['artifact_cap_bytes'] // GIB if case in c.PROPERTIES else 96


def require(value, message):
    c.require(value, message)


def save(path, value):
    p.save(path, value)


def sha(path):
    """Large native state/index artifacts must never be read into one bytes object."""
    value = hashlib.sha256()
    with Path(path).open('rb') as stream:
        for block in iter(lambda:stream.read(1024*1024),b''):
            value.update(block)
    return value.hexdigest()


def overlay_from_receipts(compiled, qualified, small):
    require(compiled['status'] == 'COMPILE_BYTES_VERIFIED_REQUIRES_QUALIFICATION'
            and qualified['status'] == 'REHASH_NATIVE_PROBES_VERIFIED_REQUIRES_FORMAL_AND_MODEL_CHECKS'
            and compiled['plan_sha256'] == qualified['plan_sha256'] == QUALIFICATION_REFS[Q2/'plan.json']
            and compiled['class_trees'] == qualified['class_trees'], 'Q2 compiled/qualified class roles differ')
    core = compiled['class_trees']['overlay']
    composition = c.read(COMPOSITION)
    require(sha(COMPOSITION) == QUALIFICATION_REFS[COMPOSITION]
            and composition['status'] == 'COMPOSED20_BYTES_VERIFIED_REQUIRES_ORIGINAL_SMALL_AND_FULL_GATES'
            and composition['core19_unchanged'] is True and composition['no_recompilation_claim'] is True,
            'Separate core19/factory composition qualification missing')
    tree = composition['classes']
    factory = 'tlc2\\tool\\liveness\\LiveWorker.class'
    require(len(core['files']) == 19 and tree['files'].get(factory) ==
            'e385377aed0cc5ded79a13a51cbc9806ffee77023247a5b81bb7ae53347ce425'
            and {name: value for name, value in tree['files'].items() if name != factory} == core['files'],
            'Qualified native19 and one pinned factory must compose exactly')
    require(small['status'] == 'REHASH_ORIGINAL_SMALL_GATES_QUALIFIED_FULL_PENDING'
            and small['classes'] == tree and len(tree['files']) == 20
            and all(name.replace('\\','/').startswith('tlc2/tool/liveness/') for name in tree['files'])
            and typed_equal([small['new_actual_parity_cases'],small['reused_stock_cases'],small['new_actual_gate_cases']],[5,5,56])
            and typed_equal([small['full_conditions_completed'],small['full_adoption'],small['whole8_3_complete'],small['minimum_ram']],
                            [0,False,False,'NOT_VERIFIED']),
            'Actual small model qualification is missing or has another scope')
    return tree


def historical_checker_qualification():
    for path, expected in QUALIFICATION_REFS.items():
        require(sha(path) == expected, 'Qualified checker receipt changed: '+str(path))
    compiled, qualified, small = (c.read(path) for path in (
        Q2/'compile-readback.json',Q2/'qualify-readback.json',SMALL/'verification.json'))
    tree = overlay_from_receipts(compiled,qualified,small)
    parity, gates = (c.read(SMALL/(action+'-readback-r2.json')) for action in ('parity','gates'))
    require(parity['status'] == 'REHASH_ORIGINAL_SMALL_PARITY_VERIFIED_FULL_PENDING'
            and gates['status'] == 'REHASH_ORIGINAL_SMALL_GATES_VERIFIED_FULL_PENDING'
            and parity['classes'] == gates['classes'] == tree
            and len(parity['rows']) == 5 and len(gates['rows']) == 56
            and parity['full_conditions_completed'] == gates['full_conditions_completed'] == 0,
            'Separate original small conditions incomplete')
    reuse = c.read(SMALL/'profile-reuse-review.json')
    require(reuse['status'] == 'UNCHANGED_FLAGS_AND_SIZING_DEPENDENCIES_REVIEWED'
            and reuse['required_future_jvm_exactly'] == p.REFERENCE_JVM
            and reuse['prior_profile_receipt_sha256'] == p.REFERENCE_RECEIPT_SHA
            and reuse['runtime_probes_reused'] is False and reuse['current_new20_classes'] == tree,
            'Existing JVM/sizing qualification does not apply to this revision')
    component_review = p.component_evidence()
    require(component_review['classes'] == tree
            and component_review['original_checker_qualification_refs'] ==
                {str(path): value for path, value in QUALIFICATION_REFS.items()},
            'Unchanged gate scope review does not bind the selected20 classes')
    inputs, raw = {}, {}
    for receipt in (compiled,qualified,parity,gates,c.read(COMPOSITION),c.read(FACTORY_FORMAL)):
        for filename, expected in receipt['evidence_sha256'].items():
            require(filename not in raw or raw[filename] == expected, 'Conflicting raw checker evidence')
            raw[filename] = expected
    qplan = c.read(Q2/'plan.json')
    for group in ('source_pins','input_pins','dependency_pins'):
        inputs.update(qplan[group])
    small_plan = c.read(SMALL/'plan.json')
    require(small_plan['classes'] == tree, 'Selected small plan classes differ')
    for filename, expected in small_plan['source_pins'].items():
        require(sha(filename) == expected, 'Selected small tooling source changed: '+filename)
        inputs[filename] = expected
    inputs.update(small_plan['dependency_pins'])
    for name, expected in small_plan['package_tree'].items():
        filename = str(SMALL/'source-snapshots'/name)
        require(sha(filename) == expected, 'Selected small source snapshot changed: '+filename)
        inputs[filename] = expected
    for filename, expected in small['evidence_sha256'].items():
        require(sha(filename) == expected, 'Selected small metadata evidence changed: '+filename)
        raw[filename] = expected
    mirror = c.read(Q2/'selected-source-mirror.json')
    require(mirror['status'] == 'SELECTED_CHECKER_SOURCE_MIRROR_MATCHES_ACTUAL_COMPILE_INPUTS'
            and mirror['recompiled_from_mirror'] is False and len(mirror['source_pins']) == 11,
            'Selected source mirror scope differs')
    for filename, expected in mirror['source_pins'].items():
        require(expected_source_sha(filename, expected) == expected, 'Selected repository source changed: '+filename)
        inputs[filename] = expected
    for receipt_path in (p.CONFIG_ROOT/'qualify-readback.json',p.FP_ROOT/'qualify-readback.json'):
        for filename, expected in c.read(receipt_path)['evidence_sha256'].items():
            require(filename not in raw or raw[filename] == expected, 'Conflicting capped component raw')
            raw[filename] = expected
    refs = {str(path):value for path,value in {**QUALIFICATION_REFS,**p.COMPONENT_REFS}.items()}
    return dict(overlay=tree,refs=refs,input_pins=inputs,raw_pins=raw)


def checkpoint_overlay(historical, composition, independent, periodic, primary):
    """Separate metadata semantics from raw hash checks for focused denial tests."""
    tree = composition['classes']
    require(composition['status'] == 'COMPOSED21_AND_CONDITIONAL_REUSE_REQUIRES_NEW_FULL_CONTRACT'
        and composition['selected20'] == historical['overlay']
        and composition['selected20_unchanged'] is True and composition['no_recompilation'] is True
        and composition['added_class'] == CHECKPOINT_CLASS
        and composition['candidate_class_sha256'] == CHECKPOINT_CLASS_SHA
        and Path(tree['root']) == CHECKPOINT/'composed21-r1/classes-overlay'
        and len(historical['overlay']['files']) == 20 and len(tree['files']) == 21
        and tree['files'].get(CHECKPOINT_CLASS) == CHECKPOINT_CLASS_SHA
        and {name:value for name,value in tree['files'].items() if name != CHECKPOINT_CLASS} == historical['overlay']['files'],
        'Exact qualified20 plus one checkpoint class required')
    require(independent['status'] == 'SELECTED20_UNCHANGED_ADDED1_AND_STRICT_PERIODIC_BINDING_VERIFIED'
        and independent['classes'] == tree and independent['selected20_unchanged'] is True
        and independent['added_class'] == CHECKPOINT_CLASS
        and independent['composition_sha256'] == CHECKPOINT_REFS[CHECKPOINT/'composed21-r1/readback.json']
        and independent['periodic_sha256'] == CHECKPOINT_REFS[CHECKPOINT/'periodic-readback-r4.json']
        and typed_equal([independent['historical_raw_files'],independent['historical_non_checkpoint_reuse'],
                         independent['new21_historical_executions'],independent['frozen_inputs'],independent['periodic_raw_files']],
                        [244,61,0,141,172]), 'Independent21 reuse/periodic binding differs')
    require(typed_equal([composition['new21_historical_executions'],composition['reused_prior_non_checkpoint_cases'],
                         composition['actual_new21_periodic_fixture_cases'],composition['default_checkpoint_ms'],
                         composition['normal_default_cleanup_checkpoint_enabled']],[0,61,1,1800042,False])
        and len(composition['historical_cases']) == 61 and len(composition['historical_raw_pins']) == 244
        and len(composition['input_pins']) == 141
        and typed_equal(composition['input_file_types'],{'.cfg':61,'.tla':80}),
        'Historical reuse is not a new21 execution')
    require(primary['status'] == 'NATIVE_FORMAL_VECTOR_AND_RAW_WITNESSES_VERIFIED'
        and primary['candidate_class_sha256'] == CHECKPOINT_CLASS_SHA
        and primary['all_class_bytes_reconstructed'] is True and primary['source_unchanged'] is True
        and typed_equal([primary['pc_vectors'],primary['line_vectors'],primary['metadata_vectors']],[124,16,3]),
        'Native/formal checkpoint byte correspondence missing')
    require(periodic['status'] == 'STOCK_AND_SELECTED20_PARTIAL_CHECKPOINTS_REPRODUCED_SELECTED21_PREFIXES_VERIFIED'
        and periodic['exact_entire_model_argv'] is True and periodic['mandatory_selected20_origins'] is True
        and [row['label'] for row in periodic['rows']] == ['stock','selected20','selected21']
        and all(type(row['actual_exit']) is int and row['actual_exit'] == 0 and len(row['branches']) == 2
                for row in periodic['rows'])
        and all(branch['checkpoint']['status'] == 'COMPLETE_RECORD_BOUNDARIES'
                and branch['checkpoint']['records'] > 0 and branch['final']['records'] > 0
                for branch in periodic['rows'][2]['branches']), 'Strict actual periodic checkpoint evidence missing')
    for record in (composition,independent,periodic,primary):
        require(typed_equal([record['full_conditions_completed'],record['full_adoption'],record['minimum_ram']],
                            [0,False,'NOT_VERIFIED']), 'Checkpoint qualification cannot grant full completion')
    return tree


def checker_qualification():
    historical = historical_checker_qualification()
    for path,expected in CHECKPOINT_REFS.items():
        require(sha(path) == expected, 'Pinned checkpoint qualification changed: '+str(path))
    composition,independent,periodic,primary = (c.read(path) for path in (
        CHECKPOINT/'composed21-r1/readback.json',CHECKPOINT/'composition-independent-r1.json',
        CHECKPOINT/'periodic-readback-r4.json',CHECKPOINT/'qualification-readback-r1.json'))
    tree = checkpoint_overlay(historical,composition,independent,periodic,primary)
    inputs,raw = dict(historical['input_pins']),dict(historical['raw_pins'])
    def merge(target, source):
        for name,digest in source.items():
            require(name not in target or target[name] == digest, 'Conflicting checkpoint evidence')
            target[name] = digest
    merge(raw,independent['evidence_sha256'])
    merge(raw,periodic['raw_pins'])
    merge(raw,composition['historical_raw_pins'])
    merge(inputs,composition['input_pins'])
    period_plan = c.read(CHECKPOINT/'periodic-plan-r3.json')
    require(sha(CHECKPOINT/'periodic-plan-r3.json') == periodic['plan_sha256'], 'Actual periodic plan changed')
    merge(inputs,period_plan['pins'])
    raw[str(CHECKPOINT/'periodic-plan-r3.json')] = periodic['plan_sha256']
    for label in ('builder-r1','native-r2'):
        path = CHECKPOINT/label/'result.json'
        expected = primary['builder_receipt_sha256' if label == 'builder-r1' else 'native_receipt_sha256']
        require(sha(path) == expected, 'Actual checkpoint native/builder result changed')
        raw[str(path)] = expected
        value = c.read(path)
        merge(inputs,value['sources' if label == 'builder-r1' else 'pins'])
        if label == 'native-r2':
            merge(raw,value['classes'])
    for name,record in primary['formal'].items():
        folder = CHECKPOINT/name
        require(sha(folder/'result.json') == record['result_sha256']
            and sha(folder/'child.stdout.log') == record['stdout_sha256'], 'Actual checkpoint formal result changed')
        formal = c.read(folder/'result.json')
        require(formal['actual_wsl_exit'] == 0 and formal['driver_result'] == 'PASS'
            and formal['owned_survivors'] == [] and formal['guard']['status'] == 'COMPLETE'
            and formal['guard']['actual_child_exit'] == 0
            and formal['source_sha256'] == formal['final_source_sha256'], 'Incomplete checkpoint formal execution')
        merge(inputs,formal['source_sha256'])
        merge(raw,{str(path):sha(path) for path in folder.rglob('*') if path.is_file()})
    refs = {**historical['refs'],**{str(path):value for path,value in CHECKPOINT_REFS.items()}}
    require(pin_tree(Path(tree['root'])) == tree, 'Actual composed21 byte closure differs')
    for name,expected in inputs.items():
        require(expected_source_sha(name, expected) == expected, 'Checkpoint input/source changed: '+name)
    return dict(overlay=tree,refs=refs,input_pins=inputs,raw_pins=raw)


def check_qualification_evidence(plan):
    """Once in an owned action; readback also checks again after its reads."""
    for filename, expected in plan['qualification_raw_pins'].items():
        require(sha(filename) == expected, 'Historical qualification raw changed: '+filename)


def pin_tree(root):
    return dict(root=str(root), files={str(path.relative_to(root)):sha(path)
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
        and re.fullmatch(r'IDXFULL_[a-f0-9]{12}', path.parent.name) and sha(path) == digest,
        'Exact new experimental full contract required')
    plan = c.read(path)
    require(plan['schema'] == 'sfl-experimental-checkpoint-staged-v1' and typed_equal(plan['policy'], POLICY)
        and typed_equal(plan['cases'], CASES) and typed_equal(plan['actions'], ACTIONS)
        and plan['reference_contract_sha256'] == p.REFERENCE_SHA
        and plan['profile_contract_sha256'] == PROFILE_SHA
        and plan['profile_receipt_sha256'] == PROFILE_RECEIPT_SHA,
        'Experimental checker policy/obligations differ')
    require(typed_equal(plan['policy_binding'], POLICY_BINDING), 'Policy binding changed')
    profile_plan, old, _ = p.check(PROFILE/'contract.json', PROFILE_SHA)
    require(sha(PROFILE/'profile-readback-r2.json') == PROFILE_RECEIPT_SHA, 'Qualified profile receipt changed')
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
        require(sha(snapshot) == plan['source_snapshots'][str(snapshot)] == plan['source_pins'][str(CODE/name)],
            'Archived source bytes differ')
    qualification = checker_qualification()
    require(plan['checker_qualification_refs'] == qualification['refs']
            and plan['qualification_raw_pins'] == qualification['raw_pins']
            and all(plan['dependency_pins'].get(name) == expected for name,expected in qualification['input_pins'].items())
            and plan['closed_trees']['overlay'] == qualification['overlay'], 'Qualified rehash overlay differs')
    require(plan['closed_trees']['sizing_classes'] == profile_plan['closed_trees']['sizing_classes'],
            'Qualified sizing class tree differs')
    require(plan['closed_trees']['profile_code'] == profile_plan['closed_trees']['code'], 'Qualified helper closure differs')
    for name, expected in {**plan['source_pins'],**plan['dependency_pins'],**plan['input_pins'],**plan['evidence_pins']}.items():
        require(expected_source_sha(name, expected) == expected, 'Experimental input changed: '+name)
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
    require(sha(inputs/'shipped-small3.cfg') == '4c26945757cb76c20474b1a0472023f30b921f841be935e3f772af8fb67ab0bb',
        'Original shipped input changed')
    require(sha(inputs/'direct1.cfg') == '15c5c58264d5b2c7d75e1a302b56ecb9a7e73af94bdb9fa4222c82e4c71ea06a',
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
        '-fpbits','1','-fpmem','0.17','-lncheck','final','-checkpoint','1',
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
    for name in ('tlc2.TLCGlobals','tlc2.tool.liveness.GraphNode'):
        require(re.findall(re.escape(name)+r' source: ([^\r\n]+)',text) == [jar],
            'Required original class origin differs: '+name)
    overlay = 'file:/'+Path(plan['closed_trees']['overlay']['root']).as_posix()+'/'
    seen = []
    for relative in plan['closed_trees']['overlay']['files']:
        name = str(Path(relative).with_suffix('')).replace('\\','.').replace('/','.')
        origins = re.findall(re.escape(name)+r' source: ([^\r\n]+)',text)
        if origins:
            require(origins == [overlay], 'Actual overlay class origin differs: '+name)
            seen.append(name)
    require('tlc2.tool.ModelChecker' in seen, 'Required checkpoint ModelChecker not loaded')
    require(not require_tableau or {'tlc2.tool.liveness.TableauNodePtrTable','tlc2.tool.liveness.TableauDiskGraph','tlc2.tool.liveness.LiveWorker'} <= set(seen),
        'Required tableau adapter not loaded')
    return seen


def admission(path, digest, plan, expected):
    receipt = path.parent/'fixture-readback.json'
    require(type(expected) is str and re.fullmatch(r'[a-f0-9]{64}',expected)
        and sha(receipt) == expected, 'Exact bounded qualification receipt hash required')
    value = c.read(receipt)
    require(value['status'] == 'CANDIDATE_NATIVE_CONDITIONS_VERIFIED_REQUIRES_SOURCE_POSTCHECK'
        and value['action'] == 'fixture' and value['contract_sha256'] == digest
        and value['consumer_sha256'] == sha(CODE/'audit_rehash.py')
        and value['full_conditions_completed'] == 0 and value['minimum_ram'] == 'NOT_VERIFIED'
        and value['work'] == plan['works']['fixture'], 'Bounded runner qualification missing')
    for filename, expected in value['evidence_sha256'].items():
        require(sha(filename) == expected, 'Bounded runner qualification evidence changed')
    return receipt


def check_lifecycle(plan, digest):
    paths = c.check_lifecycle(plan,digest)
    work = Path(plan['lifecycle_work'])
    value = c.read(work/'lifecycle-result.json')
    require(value['wrapper_sha256'] == plan['source_pins'][str(CODE/'invoke-rehash.ps1')]
            and value['source_sha256'] == 'd4237376c03afc729acd1158d206079c8a63bdfdb07c04d15ee9f1b75f3333ba',
            'Fresh lifecycle wrapper/template identity differs')
    for name,errors in (('normal',[]),('nonzero',[]),('deadline',['outer-deadline']),
                        ('descendant',['outer-descendants-remain'])):
        actual = c.read(work/name/'result.json')
        require(actual['errors'] == errors, 'Actual lifecycle stop reason differs')
    before,after = (c.read(work/'abandon'/name) for name in ('before-abandon.json','after-abandon.json'))
    require(before['status'] == 'OBSERVED' and before['root']['owned'] is True and before['members']
            and after['controller_exit'] == 23 and after['controller_pid'] > 0
            and 0 < after['controller_created_filetime'] < after['controller_exited_filetime']
            and after['controller_exited_filetime']-after['controller_created_filetime'] <= 200_000_000
            and after['checked_members'] == before['members'] and after['survivors'] == []
            and 0 <= after['survivor_wait_ms'] <= 5000, 'Actual abrupt-controller cleanup incomplete')
    return [*paths,work/'abandon/after-abandon.json']
