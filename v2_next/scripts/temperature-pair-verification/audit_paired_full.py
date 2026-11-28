"""Read actual terminal evidence for BOTH original full obligations.

One paired result completes one original matrix condition, subject to the old
Linux source/FD gates and current-source/commit binding. No self-reported
member-verification flag or partial large state count grants acceptance.
"""
import argparse
import json
from pathlib import Path
import re
import time

import full_contract as c


def owned_outer(value):
    """Same frozen owned-job predicates, explicit new 87600-second contract."""
    c.require(value['status'] == 'PASS' and value['actual_exit_code'] == 0
              and not value['termination_requested'] and not value['errors'], 'Outer controller did not finish cleanly')
    c.require(value['created_suspended'] and value['job_assigned_before_resume'], 'Suspended owned startup missing')
    c.require(value['job_after_cleanup'][1] == 0 and value['job_drain']['idle_confirmed'], 'Owned processes remain')
    drain = value['job_drain']
    c.require(drain['budget_seconds'] == 2 and bool(drain['observations']), 'Original two-second drain missing')
    previous = -1
    for index, item in enumerate(drain['observations']):
        elapsed, accounting = item['elapsed_ms'], item['accounting']
        c.require(previous <= elapsed <= 2000 and elapsed >= 0
                  and len(accounting) == 3 and all(type(n) is int and n >= 0 for n in accounting), 'Invalid drain ordering/accounting')
        c.require((accounting[1] == 0) == (index == len(drain['observations'])-1), 'Final first-zero idle missing')
        previous = elapsed
    c.require(drain['elapsed_ms'] >= previous, 'Drain summary predates final observation')
    observation = value['job_observation_before_cleanup']
    c.require(observation['schema'] == 'sfl-owned-job-observation-v1'
              and observation['sequence_not_atomic'] is True, 'Unknown diagnostic job snapshot')
    root = observation['root']
    c.require(root['owned'] and root['signaled'] and root['exit_code'] == 0
              and root['pid'] == value['pid'] and root['error'] is None, 'Held root handle identity/exit missing')
    c.require(Path(root['executable']).resolve() == c.REPO/'backend/.venv/Scripts/python.exe', 'Wrong outer executable')
    c.require(root['exited_filetime'] >= root['created_filetime'] > 0
              and (root['exited_filetime']-root['created_filetime'])/10_000_000 <= c.POLICY['parent_seconds']
              and 0 < value['elapsed_seconds'] <= c.POLICY['parent_seconds'], 'New fixed outer budget exceeded')
    return root


def stable_startup(value, pins, digest):
    wrapper = str(c.REPO/'scripts/temperature-pair-verification/invoke-paired-full.ps1')
    c.require(value['status'] == 'THREE_CONSECUTIVE_NATIVE_SAMPLES_ONE_CHILD_HANDOFF'
              and value['wrapper_sha256'] == pins['source_pins'][wrapper]
              and value['full_pins_sha256'] == c.OLD_SHA and value['paired_contract_sha256'] == digest,
              'Stable startup identity changed')
    c.require(value['required_bytes'] == c.POLICY['stable_startup_bytes'] and value['consecutive_required'] == 3
              and value['decision_budget_seconds'] == 90 and value['automatic_child_retries'] == 0,
              'Stable startup policy changed')
    c.require(len(value['samples']) >= 3 and 0 < value['elapsed_seconds'] <= 90, 'Startup did not finish in budget')
    consecutive, previous = 0, -1
    for item in value['samples']:
        consecutive = consecutive+1 if item['available_bytes'] >= c.POLICY['stable_startup_bytes'] else 0
        c.require(item['consecutive'] == consecutive and previous < item['elapsed_seconds'] <= 90,
                  'Startup sample continuity changed')
        previous = item['elapsed_seconds']
    c.require(consecutive == 3 and previous <= value['elapsed_seconds'], 'Three final startup samples missing')


def audit(contract, digest, work):
    started = time.monotonic()
    pins, old = c.check_contract(contract, digest)
    lifecycle_paths = c.check_lifecycle(pins, digest)
    c.require(work.resolve() == work and work.parent == c.DESKTOP
              and re.fullmatch(r'TPAIR_FULL_[a-f0-9]{12}', work.name) is not None, 'Wrong full work directory')
    report = c.read(work/'paired-result.json')
    c.require(report['schema'] == 'sfl-temperature-paired-full-run-v1'
              and report['status'] == 'TWO_FULL_OBLIGATIONS_COMPLETE_REQUIRES_ROOT_READBACK'
              and report['scope'] == 'TWO_FULL_ORIGINAL_OBLIGATIONS_NATIVE_ONLY'
              and report['contract_path'] == str(contract) and report['contract_sha256'] == digest
              and report['old_full_manifest_sha256'] == c.OLD_SHA
              and report['checkpoint_recovery'] is False and report['automatic_retries'] == 0
              and not report['errors'] and 0 < report['elapsed_seconds'] <= c.POLICY['parent_seconds'],
              'Two full searches are not terminally complete')
    c.require([x['property'] for x in report['cases']] == list(c.PROPERTIES), 'Missing/duplicate/full obligation')
    outer = c.read(work/'outer-owned-job-result.json')
    root = owned_outer(outer)
    stable_startup(c.read(work/'stable-startup-result.json'), pins, digest)
    post, native = c.load_post(), c.load_native()
    base = c.read(work/'paging-baseline.json')
    post.check_resource_shape(base)
    c.require(not native.utc_metadata_issues(base, base), 'Invalid baseline UTC')
    previous, previous_exit = base, root['created_filetime']
    identities, evidence, stages = set(), list(lifecycle_paths), []
    sample_count, memory_count = 0, 0

    def sample(path, floor=3*c.GIB):
        nonlocal previous, sample_count
        c.require(time.monotonic()-started < 600, 'Native readback exceeded fixed600-second budget')
        value = c.read(path)
        post.check_resource_shape(value)
        native.resource_guard(base, previous, value, host_floor=floor)
        previous = value
        sample_count += 1
        evidence.append(path)
        return value

    for i in range(3):
        sample(work/f'readiness-{i}.json', c.POLICY['body_startup_bytes'])
    for name in ('sizing', *c.PROPERTIES):
        if name != 'sizing':
            sample(work/(name+'-prelaunch.json'), c.POLICY['java_prelaunch_bytes'])
        folder = work/name
        result, identity, command = (c.read(folder/x) for x in ('execution-result.json', 'owned-process.json', 'command.json'))
        budget = 30 if name == 'sizing' else c.POLICY['stage_seconds']
        c.require(result['actual_java_exit'] == 0 and result['reason'] is None
                  and Path(result['work']).resolve() == folder and 0 < result['elapsed_seconds'] < budget,
                  'Actual Java exit/path/budget failure')
        expected = ([old['java'], *c.sizing_arguments()] if name == 'sizing'
                    else [old['java'], *c.java_arguments(old, work, contract, name)])
        c.require(command['argv'] == identity['argv'] == expected and command['automatic_retries'] == 0
                  and Path(command['cwd']).resolve() == folder
                  and Path(identity['executable']).resolve() == Path(old['java']).resolve(), 'Actual Java argv/identity mismatch')
        raw_path = folder/'stdout-stderr.log'
        c.require(c.sha(raw_path) == result['log_sha256'], 'Raw Java log changed')
        raw = raw_path.read_text(encoding='utf-8')
        counts = None
        if name == 'sizing':
            sizing = json.loads(raw)
            c.require(sizing['derived_aggregate_max_table_count'] == 33554432
                      and c.read(work/'resource-configuration.json') == sizing, 'Original FP sizing mismatch')
        else:
            counts = c.full_log(raw)
            summary = report['cases'][list(c.PROPERTIES).index(name)]
            c.require(summary['execution'] == result and summary['final_counts'] == counts, 'Member summary differs from actual run')
            c.require(re.findall(r'\[pid: (\d+)\]', raw) == [str(identity['pid'])], 'TLC banner PID differs from actual Java')
        sample(folder/'prelaunch-resource.json', c.POLICY['java_prelaunch_bytes'])
        samples = sorted((folder/'resource-samples').glob('*.json'), key=lambda x:int(x.stem))
        c.require(type(result['memory_samples']) is int
                  and [int(x.stem) for x in samples] == list(range(result['memory_samples'])), 'Resource observation sequence gap')
        for path in samples:
            sample(path)
        for path in sorted(folder.glob('terminal-coverage-*.json'), key=lambda x:int(x.stem.rsplit('-', 1)[1])):
            sample(path)
        terminal, final_memory = c.read(folder/'terminal-resource.json'), c.read(folder/'terminal-owned-memory.json')
        times = terminal['owned_java_process_times_utc']
        c.require(all(terminal.get(k) == v for k, v in previous.items())
                  and terminal['terminal_java_exit'] == 0 and terminal['terminal_counter_utc_coverage_confirmed'] is True
                  and native.terminal_covered(terminal, times) and times['created'] == identity['created_filetime']
                  and 0 < (times['exited']-times['created'])/10_000_000 < budget, 'Terminal provider/exit coverage missing')
        key = (identity['pid'], identity['created_filetime'])
        c.require(key not in identities and previous_exit <= times['created'] < times['exited'] <= root['exited_filetime'],
                  'Java identity reused or lifetime outside sequential owned controller')
        identities.add(key)
        previous_exit = times['exited']
        live = sorted(folder.glob('owned-memory-*.json'), key=lambda x:int(x.stem.rsplit('-', 1)[1]))
        # Frozen collector does not record its rare NoSuchProcess omission.
        # Such a gap is NOT VERIFIED rather than silently filling evidence.
        c.require([int(x.stem.rsplit('-', 1)[1]) for x in live] == list(range(1, len(samples))), 'Live memory observation map incomplete')
        c.require(terminal['terminal_owned_memory'] == final_memory, 'Terminal OS memory changed')
        memories = []
        for path in live:
            value = c.read(path)
            number = int(path.stem.rsplit('-', 1)[1])
            c.require(Path(value['resource_sample_path']).resolve() == samples[number-1], 'Live memory/resource association changed')
            memories.append(value)
            evidence.append(path)
        memories.append(final_memory)
        memory_count += len(memories)
        for value in memories:
            c.require(value['pid'] == identity['pid'] and value['created_filetime'] == identity['created_filetime']
                      and value['per_process_swap'] == 'UNAVAILABLE_NOT_INFERRED_FROM_COMMIT'
                      and not native.owned_memory_issues(value, c.POLICY['resident_cap_bytes'],
                                                        c.POLICY['private_commit_cap_bytes']), 'Owned memory/cap/scope failure')
        c.require(final_memory['peak_resident_bytes'] >= max(x['peak_resident_bytes'] for x in memories)
                  and final_memory['peak_commit_bytes'] >= max(x['peak_commit_bytes'] for x in memories), 'Terminal peak regressed')
        native.storage_guard(work, raw_path)
        evidence.extend(folder/x for x in ('command.json', 'execution-result.json', 'owned-process.json',
                                          'stdout-stderr.log', 'terminal-resource.json', 'terminal-owned-memory.json'))
        stages.append(dict(name=name, actual_java_exit=0, final_counts=counts,
                           run_id=str(identity['pid'])+':'+str(identity['created_filetime']),
                           execution_sha256=c.sha(folder/'execution-result.json'), actual_process_times=times))
    members = [dict(property=x['name'], native_verified=True, binding_sha256=digest,
                    run_id=x['run_id'], receipt_sha256=x['execution_sha256'], distinct_states=x['final_counts'][1])
               for x in stages[1:]]
    c.require(c.projection.normalized_pair_has_coverage(members, digest), 'Original two-property coverage not established')
    c.check_contract(contract, digest)
    evidence.extend([contract, work/'paired-result.json', work/'outer-owned-job-result.json',
                     work/'stable-startup-result.json', work/'paging-baseline.json', work/'resource-configuration.json'])
    hashes = {}
    for path in evidence:
        c.require(time.monotonic()-started < 600, 'Native receipt hashing budget exhausted')
        hashes[str(path)] = c.sha(path)
    return dict(schema='sfl-temperature-paired-full-root-v1',
                status='PAIRED_NATIVE_FULL_COMPLETE_REQUIRES_LINUX_AND_SOURCE_BINDING',
                scope='ONE_ORIGINAL_FULL_DIRECT5_CONDITION_TWO_OBLIGATIONS', work=str(work),
                contract_path=str(contract), contract_sha256=digest, old_full_manifest_sha256=c.OLD_SHA,
                original_conditions_completed=1, properties=list(c.PROPERTIES), members=members, stages=stages,
                unchanged_old_tools=563, unchanged_current_sources=32, final_owned_active=0,
                resource_samples=sample_count, owned_memory_samples=memory_count,
                evidence_sha256=hashes, collector_sha256=c.sha(Path(__file__)),
                linux_source_postcheck='NOT_EVALUATED', current_source_commit_binding='NOT_EVALUATED',
                whole_task_or_product_pass=False, elapsed_seconds=time.monotonic()-started)


if __name__ == '__main__':
    parser = argparse.ArgumentParser()
    parser.add_argument('--contract', required=True, type=Path)
    parser.add_argument('--contract-sha256', required=True)
    parser.add_argument('--work', required=True, type=Path)
    parser.add_argument('--output', required=True, type=Path)
    args = parser.parse_args()
    value = audit(args.contract, args.contract_sha256, args.work)
    with args.output.open('x', encoding='utf-8') as stream:
        json.dump(value, stream, indent=2)
        stream.write('\n')
    print(json.dumps(dict(status=value['status'], stages=value['stages'], output=str(args.output))))
