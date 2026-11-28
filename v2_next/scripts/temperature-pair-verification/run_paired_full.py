"""Two original full singleton searches; native readback and Linux gates follow.

The original frozen collector is called through a pinned resource envelope. Each run is
fresh, sequential, same full bounds/fairness/invariants, with both properties
required. Default CLI has no execution without explicit contract/work/hash.
"""
import argparse
import json
from pathlib import Path
import time

import full_contract as c
import native_envelope


def run(contract, digest, work):
    pins, old = c.check_contract(contract, digest)
    c.check_lifecycle(pins, digest)
    c.require(work.parent == c.DESKTOP and work.name.startswith('TPAIR_FULL_'), 'Unexpected full run path')
    native = c.load_native()
    native.assert_current_job()
    native.check_pins(old)
    report = dict(schema='sfl-temperature-paired-full-run-v1',
                  status='NOT_VERIFIED', scope='TWO_FULL_ORIGINAL_OBLIGATIONS_NATIVE_ONLY',
                  contract_path=str(contract), contract_sha256=digest, old_full_manifest_sha256=c.OLD_SHA,
                  checkpoint_recovery=False, automatic_retries=0, cases=[], errors=[],
                  model_result='NOT_EVALUATED', linux_source_postcheck='NOT_EVALUATED',
                  current_source_commit_binding='NOT_EVALUATED')
    started = time.monotonic()
    try:
        with native.WindowsResources() as resources:
            base = native.saved_baseline(resources, work/'paging-baseline.json')
            previous = base
            for number in range(3):
                time.sleep(1)
                sample = native.saved_sample(resources, previous, work/f'readiness-{number}.json')
                native.resource_guard(base, previous, sample, host_floor=c.POLICY['body_startup_bytes'])
                c.require(sample['system_commit_available_bytes'] >= c.POLICY['body_startup_bytes'],
                          'Startup system-commit margin missing')
                previous = sample
            sizing = c.sizing_arguments()
            result, previous = native_envelope.run_java(native, old, sizing, work, 'sizing', 30, resources, base, previous)
            c.require(result['actual_java_exit'] == 0, 'Actual sizing failed')
            sizing_value = json.loads((work/'sizing/stdout-stderr.log').read_text(encoding='utf-8'))
            c.require(sizing_value['derived_aggregate_max_table_count'] == 33554432, 'Original FP sizing changed')
            native.save(work/'resource-configuration.json', sizing_value)
            for name in c.PROPERTIES:
                c.check_contract(contract, digest)
                before = native.saved_sample(resources, previous, work/(name+'-prelaunch.json'))
                native.resource_guard(base, previous, before, host_floor=c.POLICY['java_prelaunch_bytes'])
                previous = before
                c.require(time.monotonic()-started < c.POLICY['parent_seconds']-c.POLICY['stage_seconds'],
                          'Insufficient remaining parent budget for a full stage')
                result, previous = native_envelope.run_java(native, old, c.java_arguments(old, work, contract, name),
                    work, name, c.POLICY['stage_seconds'], resources, base, previous)
                c.require(result['actual_java_exit'] == 0, 'Actual full Java did not exit0')
                counts = c.full_log((work/name/'stdout-stderr.log').read_text(encoding='utf-8'))
                report['cases'].append(dict(property=name, execution=result, final_counts=counts))
                print(name+'=FULL_OBLIGATION_COMPLETE_REQUIRES_READBACK', flush=True)
            c.require(report['cases'][0]['final_counts'][1] == report['cases'][1]['final_counts'][1],
                      'Same transition configuration has different complete reachable state counts')
            c.check_contract(contract, digest)
            report['status'] = 'TWO_FULL_OBLIGATIONS_COMPLETE_REQUIRES_ROOT_READBACK'
            report['model_result'] = 'TWO_FULL_OBLIGATIONS_REQUIRE_NATIVE_LINUX_AND_SOURCE_BINDING'
    except Exception as error:
        report['errors'].append(repr(error))
    report['elapsed_seconds'] = time.monotonic()-started
    native.save(work/'paired-result.json', report)
    print(json.dumps(report), flush=True)
    return 0 if not report['errors'] and report['status'] == 'TWO_FULL_OBLIGATIONS_COMPLETE_REQUIRES_ROOT_READBACK' else 1


if __name__ == '__main__':
    parser = argparse.ArgumentParser()
    parser.add_argument('--contract', required=True, type=Path)
    parser.add_argument('--contract-sha256', required=True)
    parser.add_argument('--work', required=True, type=Path)
    args = parser.parse_args()
    raise SystemExit(run(args.contract, args.contract_sha256, args.work))
