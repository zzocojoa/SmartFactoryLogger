"""Read actual full/fresh terminal evidence; no partial count grants a pass."""
import argparse
import hashlib
import json
from pathlib import Path
import re
import time

import rehash_contract as k


def frozen_json(path, expected):
    """Bind parsed root metadata to the bytes pinned before validation."""
    k.require(path.stat().st_size <= 64*1024**2, 'Root metadata exceeds fixed64MiB bound')
    body = path.read_bytes()
    k.require(len(body) <= 64*1024**2 and hashlib.sha256(body).hexdigest() == expected,
              'Root metadata changed before/during its semantic read')
    return json.loads(body)


def readback_deadline(started):
    k.require(time.monotonic()-started < 1800, 'Full readback exceeded fixed1800-second budget')


def finish_readback(value, started):
    # Include the last consumer hash I/O in the declared reader budget.
    value['consumer_sha256'] = k.sha(__file__)
    readback_deadline(started)
    return value


def audit_requeries(folder, native, identity, memories, held):
    count = 0
    expected_files = set()
    retry_rows = {}
    sequence = 0
    with (folder/'memory-observation-ledger.jsonl').open(encoding='utf-8') as ledger:
        for line in ledger:
            row = json.loads(line)
            sequence += 1
            k.require(sequence <= len(memories) and type(row['sequence']) is int and row['sequence'] == sequence
                and row['pid'] == identity['pid'] and row['created_filetime'] == identity['created_filetime']
                and row['status'] == 'SELECTED' and type(row['attempt_count']) is int and 1 <= row['attempt_count'] <= 3
                and row['selected_index'] == row['attempt_count']-1
                and all(memories[sequence-1][key] == value for key,value in row['raw'].items())
                and not native.owned_memory_issues(row['raw'],k.POLICY['resident_cap_bytes'],k.POLICY['private_commit_cap_bytes']), 'Memory ledger/selected observation differs')
            k.require(len(row['identity_observations']) == 2*row['attempt_count'], 'Memory ledger identity observations missing')
            last_identity_exit = 0
            for observed in row['identity_observations']:
                k.require(observed['pid'] == identity['pid'] and observed['times']['created'] == identity['created_filetime']
                    and observed['times']['exited'] in (0,held['times']['exited'])
                    and observed['times']['exited'] >= last_identity_exit, 'Memory ledger identity differs')
                last_identity_exit = observed['times']['exited']
            if row['attempt_count'] == 1:
                k.require(row['retry_file'] is None and row['retry_sha256'] is None, 'Unexpected retry for one raw read')
            else:
                filename = folder/('memory-requery-'+str(sequence)+'.json')
                k.require(row['retry_file'] == filename.name and k.sha(filename) == row['retry_sha256'], 'Required retry raw file missing/changed')
                expected_files.add(filename)
                retry_rows[filename] = row
    k.require(sequence == len(memories) and set(folder.glob('memory-requery-*.json')) == expected_files,
        'Memory ledger/retry file set incomplete')
    for filename in expected_files:
        record = k.c.read(filename)
        attempts = record['attempts']
        ledger_row = retry_rows[filename]
        sequence = record['observation_sequence']
        k.require(type(sequence) is int and 1 <= sequence <= len(memories)
            and filename.name == 'memory-requery-'+str(sequence)+'.json'
            and record['schema'] == 'sfl-owned-memory-consistency-v1' and record['status'] == 'SELECTED'
            and record['pid'] == identity['pid'] and record['created_filetime'] == identity['created_filetime']
            and record['limits'] == dict(max_reads=3,budget_seconds=.05,max_skew_bytes=4096,retry_delay_seconds=.005)
            and 2 <= len(attempts) <= 3 and 0 <= record['elapsed_seconds'] < .05
            and record['selected_index'] == len(attempts)-1 and record['error'] is None and record['timing_error'] is None,
            'Bounded re-query record differs')
        identities = record['identity_observations']
        k.require(len(identities) == 2*len(attempts) and ledger_row['attempt_count'] == len(attempts)
            and ledger_row['identity_observations'] == identities, 'Re-query/ledger held identity observations incomplete')
        for observation in identities:
            k.require(observation['pid'] == identity['pid'] and observation['times']['created'] == identity['created_filetime']
                and observation['times']['exited'] in (0, held['times']['exited']), 'Re-query identity differs')
        elapsed = -1
        for index, attempt in enumerate(attempts):
            raw = attempt['raw']
            issues = native.owned_memory_issues(raw,k.POLICY['resident_cap_bytes'],k.POLICY['private_commit_cap_bytes'])
            k.require(attempt['index'] == index and attempt['raw_available'] is True
                and attempt['identity_before'] == attempt['identity_after'] == 'PASS'
                and attempt['read_error'] is None and attempt['identity_after_error'] is None
                and attempt['classification'] == issues
                and 0 <= attempt['elapsed_seconds'] and elapsed <= attempt['elapsed_seconds'] <= record['elapsed_seconds'],
                'Re-query raw acquisition differs')
            elapsed = attempt['elapsed_seconds']
            if index < len(attempts)-1:
                skew = max(raw['resident_bytes']-raw['peak_resident_bytes'],raw['private_commit_bytes']-raw['peak_commit_bytes'])
                k.require(issues == ['Owned peak metrics inconsistent'] and 0 < skew <= 4096,
                    'Re-query hid a real resource issue')
            else:
                k.require(issues == [] and all(memories[sequence-1][key] == value for key,value in raw.items()),
                    'Selected raw sample not used in native observation')
        count += 1
    return count


def model_log(raw, name, pid):
    case = k.CASES[name]
    banners = re.findall(r'^Running breadth-first search Model-Checking with fp (\d+) and seed (-?\d+) with (\d+) workers\b[^\r\n]*\[pid: (\d+)\]',raw,re.M)
    k.require(banners == [(str(case['fp']),case['seed'],str(case['workers']),str(pid))], 'Actual TLC banner differs')
    k.require(not any(word in raw for word in ('Starting recovery from checkpoint','OutOfMemoryError',
        'SFL_INDEX_STORAGE_FATAL','SFL_TABLEAU_STORAGE_FATAL','Deadlock reached','Parsing or semantic analysis failed',
        'java.io.IOException','java.io.EOFException','Exception in thread'))
        and re.search(r'^Error:',raw,re.M) is None, 'Error/recovery is not completion')
    if name in k.c.PROPERTIES:
        return k.c.full_log(raw)
    k.require('Finished computing initial states: 1 distinct state' in raw
        and re.findall(r'^Implied-temporal checking--satisfiability problem has (\d+) branches\.$',raw,re.M) == ['2']
        and 'Checking 2 branches of temporal properties for the complete state space' in raw
        and 'Finished checking temporal properties' in raw
        and 'Model checking completed. No error has been found.' in raw, 'Joint final temporal graph incomplete')
    rows = re.findall(r'^([0-9,]+) states generated, ([0-9,]+) distinct states found, ([0-9,]+) states left on queue\.$',raw,re.M)
    k.require(len(rows) == 1, 'Terminal count missing/duplicated')
    counts = [int(value.replace(',','')) for value in rows[0]]
    temporal = re.findall(r'^Checking 2 branches of temporal properties for the complete state space with ([0-9,]+) total distinct states at ',raw,re.M)
    k.require(counts[0] >= counts[1] == case['distinct'] and counts[2] == 0
        and len(temporal) == 1 and int(temporal[0].replace(',','')) == case['temporal_distinct'], 'Full joint graph differs')
    return counts


def audit(path, digest, action):
    started = time.monotonic()
    plan, old = k.check(path, digest)
    k.require(action in k.ACTIONS, 'Fixed audit action required')
    work = Path(plan['works'][action])
    action_policy = k.ACTIONS[action]
    root_pins = {str(member):k.sha(member) for member in work.iterdir() if member.is_file()}
    def read_root(member):
        return frozen_json(member,root_pins[str(member)])
    outer = read_root(work/'outer-owned-job-result.json')
    report = read_root(work/'candidate-result.json')
    import audit_paired_full
    root = audit_paired_full.owned_outer(outer)
    k.require(outer['job_drain']['elapsed_ms'] <= 2000
        and outer['elapsed_seconds'] <= action_policy['parent_seconds']
        and (root['exited_filetime']-root['created_filetime'])/10_000_000 <= action_policy['parent_seconds'],
        'Action owner budget exceeded')
    names = ['flags','sizing',*action_policy['cases']]
    k.require(report['schema'] == 'sfl-candidate-native-run-v1' and report['status'] == 'CAPTURED_REQUIRES_INDEPENDENT_READBACK'
        and report['contract_sha256'] == digest and report['contract_path'] == str(path)
        and report['action'] == action and report['errors'] == [] and report['checkpoint_recovery'] is False
        and report['automatic_retries'] == 0 and report['minimum_ram'] == 'NOT_VERIFIED'
        and report['model_result'] == 'NOT_VERIFIED' and [row['name'] for row in report['phases']] == names
        and [row['name'] for row in report['cases']] == action_policy['cases'], 'Candidate run incomplete')
    expected_cli = [str(k.CODE/'run_rehash.py'),'--contract',str(path),'--contract-sha256',digest,
                    '--action',action,'--work',str(work)]
    if action != 'fixture':
        k.admission(path,digest,plan,report['qualification_sha256'])
        expected_cli.extend(['--qualification-sha256',report['qualification_sha256']])
    else:
        k.require(report['qualification_sha256'] is None, 'Fixture admission must be absent')
    k.require(report['controller_argv'] == expected_cli, 'Actual controller CLI differs')
    k.p.runtime.check_controller(report['controller_identity'],root,report['controller_pid'],
        dict(controller_executable_pins={name:sha for name,sha in old['files'].items() if name.lower().endswith('python.exe')}),
        k.c.read(work/'flags/owned-process.json')['created_filetime'])
    stable = read_root(work/'stable-startup-result.json')
    k.require(stable['status'] == 'THREE_CONSECUTIVE_NATIVE_SAMPLES_ONE_CHILD_HANDOFF'
        and stable['wrapper_sha256'] == plan['source_pins'][str(k.CODE/'invoke-rehash.ps1')]
        and stable['paired_contract_sha256'] == digest and stable['full_pins_sha256'] == k.c.OLD_SHA
        and stable['required_bytes'] == k.POLICY['stable_startup_bytes'] and stable['consecutive_required'] == 3
        and stable['decision_budget_seconds'] == 90 and stable['automatic_child_retries'] == 0,
        'Stable candidate startup differs')
    consecutive, previous_elapsed = 0, -1
    for row in stable['samples']:
        consecutive = consecutive+1 if row['available_bytes'] >= k.POLICY['stable_startup_bytes'] else 0
        k.require(row['consecutive'] == consecutive and previous_elapsed < row['elapsed_seconds'] <= 90, 'Startup continuity differs')
        previous_elapsed = row['elapsed_seconds']
    k.require(consecutive == 3 and previous_elapsed <= stable['elapsed_seconds'] <= 90, 'Three final startup samples missing')
    life = Path(plan['lifecycle_work'])
    lifecycle_pins = {str(member):k.sha(member) for member in life.rglob('*') if member.is_file()}
    lifecycle = k.check_lifecycle(plan, digest)
    k.check_qualification_evidence(plan)
    native, post = k.c.load_native(), k.c.load_post()
    base = read_root(work/'paging-baseline.json')
    post.check_resource_shape(base)
    k.require(not native.utc_metadata_issues(base,base), 'Invalid baseline UTC')
    previous, last_exit, identities, stages, evidence = base, root['created_filetime'], set(), [], list(lifecycle)
    def sample(filename, floor=3*k.GIB):
        nonlocal previous
        readback_deadline(started)
        value = read_root(filename) if filename.parent == work else k.c.read(filename)
        post.check_resource_shape(value)
        native.resource_guard(base,previous,value,host_floor=floor)
        previous = value
        evidence.append(filename)
        return value
    for index in range(3):
        value = sample(work/f'readiness-{index}.json',k.POLICY['body_startup_bytes'])
        k.require(value['system_commit_available_bytes'] >= k.POLICY['body_startup_bytes'], 'Body commit margin missing')
    previous_after = root['created_filetime']
    expected_inventory = {**root_pins,**lifecycle_pins}
    for index,name in enumerate(names):
        folder = work/name
        execution,identity,command = (k.c.read(folder/filename) for filename in ('execution-result.json','owned-process.json','command.json'))
        held,memory,terminal = (k.c.read(folder/filename) for filename in ('final-held-memory.json','terminal-owned-memory.json','terminal-resource.json'))
        budget = 30 if name in ('flags','sizing') else k.CASES[name]['seconds']
        argv = k.arguments(plan,old,work,name)
        k.require(command == dict(argv=argv,cwd=str(folder),automatic_retries=0) and identity['argv'] == argv
            and identity['executable'] == argv[0] and execution['actual_java_exit'] == 0 and execution['reason'] is None
            and 0 < execution['elapsed_seconds'] < budget and execution['work'] == str(folder)
            and execution['log_sha256'] == k.sha(folder/'stdout-stderr.log')
            and report['phases'][index]['execution'] == execution, 'Native execution differs')
        phase_previous_exit = last_exit
        key = (identity['pid'],identity['created_filetime'])
        k.require(key not in identities and held['available'] and held['errors'] == [] and held['actual_exit'] == 0
            and held['pid'] == identity['pid'] and held['times']['created'] == identity['created_filetime']
            and last_exit <= held['times']['created'] < held['times']['exited'] <= root['exited_filetime']
            and (held['times']['exited']-held['times']['created'])/10_000_000 < budget
            and native.terminal_covered(terminal,held['times']) and terminal['terminal_java_exit'] == 0
            and terminal['terminal_counter_utc_coverage_confirmed'] is True
            and terminal['owned_java_process_times_utc'] == held['times'] and terminal['terminal_owned_memory'] == memory,
            'Actual held child/terminal coverage missing')
        identities.add(key)
        last_exit = held['times']['exited']
        for field in ('peak_resident_bytes','peak_commit_bytes'):
            k.require(held['memory'][field] == memory[field], 'Final held peak differs')
        k.require(not native.owned_memory_issues(held['memory'],k.POLICY['resident_cap_bytes'],k.POLICY['private_commit_cap_bytes']), 'Final held raw memory invalid')
        sample(folder/'prelaunch-resource.json',k.POLICY['java_prelaunch_bytes'])
        samples = sorted((folder/'resource-samples').glob('*.json'),key=lambda p:int(p.stem))
        k.require(type(execution['memory_samples']) is int and execution['memory_samples'] > 0
            and [int(p.stem) for p in samples] == list(range(execution['memory_samples'])), 'Resource sequence missing')
        for filename in samples:
            sample(filename)
        for filename in folder.glob('terminal-coverage-*.json'):
            k.require(re.fullmatch(r'terminal-coverage-[1-9][0-9]*\.json',filename.name) is not None,
                'Canonical positive terminal coverage timestamp required')
        coverage = sorted(folder.glob('terminal-coverage-*.json'),key=lambda p:int(p.stem.rsplit('-',1)[1]))
        for filename in coverage:
            sample(filename)
        k.require(execution['last_resource_sample'] == str((coverage or samples)[-1])
            and all(terminal[key] == value for key,value in previous.items()), 'Final resource chain differs')
        live = sorted(folder.glob('owned-memory-*.json'),key=lambda p:int(p.stem.rsplit('-',1)[1]))
        k.require([int(p.stem.rsplit('-',1)[1]) for p in live] == list(range(1,len(samples))), 'Live memory mapping missing')
        memories = []
        for filename in live:
            value = k.c.read(filename)
            number = int(filename.stem.rsplit('-',1)[1])
            k.require(value['resource_sample_path'] == str(samples[number-1]), 'Live resource association differs')
            memories.append(value)
        memories.append(memory)
        for value in memories:
            k.require(value['pid'] == identity['pid'] and value['created_filetime'] == identity['created_filetime']
                and value['per_process_swap'] == 'UNAVAILABLE_NOT_INFERRED_FROM_COMMIT'
                and not native.owned_memory_issues(value,k.POLICY['resident_cap_bytes'],k.POLICY['private_commit_cap_bytes']), 'Native process resource cap/scope differs')
        k.require(memory['peak_resident_bytes'] >= max(v['peak_resident_bytes'] for v in memories)
            and memory['peak_commit_bytes'] >= max(v['peak_commit_bytes'] for v in memories), 'Final peak regressed')
        retries = audit_requeries(folder,native,identity,memories,held)
        before,after = (read_root(work/(name+'-closure-'+side+'.json')) for side in ('before','after'))
        trees = k.closure(plan,digest)['trees']
        for closure in (before,after):
            k.require(closure['contract_sha256'] == digest and closure['trees'] == trees, 'Phase input tree differs')
        def filetime(ns):
            return ns//100+116444736000000000
        k.require(root['created_filetime'] <= phase_previous_exit <= filetime(before['observed_unix_ns']) <= held['times']['created']
            and previous_after <= filetime(before['observed_unix_ns'])
            and held['times']['exited'] <= filetime(after['observed_unix_ns']) <= root['exited_filetime'], 'Input closure outside phase lifetime')
        previous_after = filetime(after['observed_unix_ns'])
        inventory_path = work/(name+'-evidence-inventory.json')
        inventory = read_root(inventory_path)
        folders = [folder] + ([work/('index-'+name)] if name in k.CASES else [])
        actual_files = {str(member.relative_to(work)) for directory in folders
                        for member in directory.rglob('*') if member.is_file()}
        k.require(set(inventory['files']) == actual_files and actual_files
            and previous_after <= filetime(inventory['observed_unix_ns']) <= root['exited_filetime'],
            'Complete phase inventory/lifetime differs')
        expected_inventory.update({str(work/member):value for member,value in inventory['files'].items()})
        raw = (folder/'stdout-stderr.log').read_text(encoding='utf-8')
        if name == 'flags':
            observed = k.p.validate_flags(raw)
        elif name == 'sizing':
            observed = k.p.validate_sizing(raw)
            loaded = (folder/'classload.log').read_text(encoding='utf-8')
            origin = 'file:/'+Path(plan['closed_trees']['sizing_classes']['root']).as_posix()+'/'
            k.require(re.findall(r'tlc2\.tool\.fp\.ResourceSizingProbe source: ([^\r\n]+)',loaded) == [origin], 'Sizing probe origin differs')
        else:
            observed = model_log(raw,name,identity['pid'])
            k.class_origins((folder/'classload.log').read_text(encoding='utf-8'),plan,require_tableau=True)
        k.require(report['phases'][index]['observed'] == observed, 'Derived phase result differs')
        if name in k.CASES:
            k.require(next(row for row in report['cases'] if row['name'] == name)['final_counts'] == observed, 'Derived model result differs')
        native.storage_guard(work,folder/'stdout-stderr.log')
        evidence.extend(filename for filename in folder.iterdir() if filename.is_file())
        stages.append(dict(name=name,actual_exit=0,observed=observed,memory_samples=len(memories),requery_count=retries,
            pid=identity['pid'],created_filetime=identity['created_filetime'],peak_resident_bytes=memory['peak_resident_bytes'],
            peak_commit_bytes=memory['peak_commit_bytes']))
    if action == 'pair':
        k.require(stages[-2]['observed'][1] == stages[-1]['observed'][1], 'Two complete original domains differ')
    k.check(path,digest)
    k.check_qualification_evidence(plan)
    evidence.extend(filename for filename in work.iterdir() if filename.is_file())
    evidence.append(path)
    hashes = {}
    for filename in dict.fromkeys([*evidence,*(Path(value) for value in expected_inventory)]):
        readback_deadline(started)
        hashes[str(filename)] = k.sha(filename)
        readback_deadline(started)
        k.require(str(filename) not in expected_inventory or hashes[str(filename)] == expected_inventory[str(filename)],
            'Verified phase raw changed during readback')
    return finish_readback(dict(status='CANDIDATE_NATIVE_CONDITIONS_VERIFIED_REQUIRES_SOURCE_POSTCHECK',action=action,work=str(work),
        contract_sha256=digest,stages=stages,evidence_sha256=hashes,
        full_conditions_completed=0 if action == 'fixture' else 1,final_owned_active=0,per_phase_closure_guard=True,
        minimum_ram='NOT_VERIFIED',whole_task_or_product_pass=False,linux_source_postcheck='NOT_EVALUATED',
        current_source_commit_binding='NOT_EVALUATED'), started)


if __name__ == '__main__':
    parser = argparse.ArgumentParser()
    parser.add_argument('--contract',type=Path,required=True)
    parser.add_argument('--contract-sha256',required=True)
    parser.add_argument('--action',choices=tuple(k.ACTIONS),required=True)
    parser.add_argument('--output',type=Path,required=True)
    options = parser.parse_args()
    value = audit(options.contract,options.contract_sha256,options.action)
    k.save(options.output,value)
    print(value['status'])
