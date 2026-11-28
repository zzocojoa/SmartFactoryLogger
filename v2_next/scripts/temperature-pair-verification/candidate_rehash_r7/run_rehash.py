"""Run only the fixed experimental cases, fresh and sequential under ownership."""
import argparse
import os
from pathlib import Path
import sys
import time

import rehash_contract as k
from rehash_memory_capture import phase


def remaining_budget(elapsed, action, name):
    seconds = 30 if name in ('flags','sizing') else k.CASES[name]['seconds']
    k.require(elapsed >= 0 and elapsed+seconds+k.POLICY['finalization_reserve_seconds'] < k.ACTIONS[action]['parent_seconds'],
        'Insufficient remaining parent budget for fixed phase')


def run(path, digest, action, work, qualification_sha256=None):
    plan, old = k.check(path, digest)
    k.require(action in k.ACTIONS and str(work) == plan['works'][action], 'Fixed action/work required')
    k.check_lifecycle(plan, digest)
    k.check_qualification_evidence(plan)
    if action != 'fixture':
        k.admission(path, digest, plan, qualification_sha256)
    else:
        k.require(qualification_sha256 is None, 'Fixture does not consume its own admission')
    native = k.c.load_native()
    native.assert_current_job()
    k.p.active_checker_zero()
    report = dict(schema='sfl-candidate-native-run-v1', contract_path=str(path), contract_sha256=digest,
        action=action, status='NOT_VERIFIED', qualification_sha256=qualification_sha256,
        controller_pid=os.getpid(), controller_argv=list(sys.argv),
        controller_identity=k.p.runtime.capture_controller_identity(), phases=[], cases=[], errors=[],
        checkpoint_recovery=False, automatic_retries=0, model_result='NOT_VERIFIED', minimum_ram='NOT_VERIFIED',
        linux_source_postcheck='NOT_EVALUATED', current_source_commit_binding='NOT_EVALUATED')
    started = time.monotonic()
    try:
        with native.WindowsResources() as resources:
            base = native.saved_baseline(resources, work/'paging-baseline.json')
            previous = base
            for index in range(3):
                time.sleep(1)
                sample = native.saved_sample(resources, previous, work/f'readiness-{index}.json')
                native.resource_guard(base, previous, sample, host_floor=k.POLICY['body_startup_bytes'])
                k.require(sample['system_commit_available_bytes'] >= k.POLICY['body_startup_bytes'], 'Startup commit margin missing')
                previous = sample
            for name in ('flags','sizing',*k.ACTIONS[action]['cases']):
                k.check(path, digest)
                k.p.active_checker_zero()
                remaining_budget(time.monotonic()-started, action, name)
                if name in k.CASES:
                    (work/('index-'+name)).mkdir()
                budget = 30 if name in ('flags','sizing') else k.CASES[name]['seconds']
                result, previous = phase(native, old, work, plan, digest, name, budget, resources, base, previous)
                raw = (work/name/'stdout-stderr.log').read_text(encoding='utf-8')
                if name == 'flags':
                    observed = k.p.validate_flags(raw)
                elif name == 'sizing':
                    observed = k.p.validate_sizing(raw)
                else:
                    observed = k.final_log(raw, name)
                    k.class_origins((work/name/'classload.log').read_text(encoding='utf-8'), plan, require_tableau=True)
                    report['cases'].append(dict(name=name, final_counts=observed))
                report['phases'].append(dict(name=name, execution=result, observed=observed))
                print(name+'=COMPLETE_REQUIRES_INDEPENDENT_READBACK', flush=True)
            if action == 'pair':
                k.require(report['cases'][0]['final_counts'][1] == report['cases'][1]['final_counts'][1],
                    'Same full transition graph has different complete counts')
        k.check(path, digest)
        report['status'] = 'CAPTURED_REQUIRES_INDEPENDENT_READBACK'
    except Exception as error:
        report['errors'].append(repr(error))
    report['elapsed_seconds'] = time.monotonic()-started
    k.save(work/'candidate-result.json', report)
    print(report['status'], flush=True)
    return 0 if not report['errors'] else 1


if __name__ == '__main__':
    parser = argparse.ArgumentParser()
    parser.add_argument('--contract', type=Path, required=True)
    parser.add_argument('--contract-sha256', required=True)
    parser.add_argument('--action', choices=tuple(k.ACTIONS), required=True)
    parser.add_argument('--work', type=Path, required=True)
    parser.add_argument('--qualification-sha256')
    options = parser.parse_args()
    raise SystemExit(run(options.contract, options.contract_sha256, options.action, options.work, options.qualification_sha256))
