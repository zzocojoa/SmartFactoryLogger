"""Assess scheduled HTTP measurements and offline storage evidence without granting promotion.

The caller supplies independently recorded digests for the evidence and approved
budget. Budget eligibility comes from the recorded /health bodies for the run.
"""

import argparse
import hashlib
import json
from pathlib import Path
import sys

from approved_release_assessment import assess_http, numeric
from field_http_sampling import ENDPOINTS
from field_operational_assessment import assess_channel, combine, recorded_response_failure

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))
from backend.FacilityData.persistence_identity import (  # noqa: E402
    image_persistence_identity_digest, is_csv_persistence_identity, temperature_persistence_identity_digest,
)
from backend.version import validate_git_commit  # noqa: E402
from scripts.persistence_audit_inputs import parse_json_object, reject_links, trace_digest  # noqa: E402
from scripts.validate_persistence_outputs import PERSISTENCE_OUTPUT_AUDIT_CONTRACT  # noqa: E402

REPORT_CONTRACT = 'PERSISTENCE_OPERATION_ASSESSMENT_V1'
BUDGET_SCHEMA = 'sfl-approved-persistence-budget-v1'
STORAGE_CONTRACT = 'STORAGE_PERSISTENCE_STATUS_V1'
STORAGE_CHANNELS = ('csv', 'temperature', 'images')
HTTP_LIMITS = {'health': 'health_latency_p99_ms_inclusive', 'data': 'data_latency_p99_ms_inclusive'}


def object_value(value):
    return value if isinstance(value, dict) else {}


def read_pinned(path, digest, limit):
    reject_links(path.absolute())
    if not path.is_file() or not trace_digest(digest):
        raise ValueError('invalid-pinned-input')
    with path.open('rb') as handle:
        raw = handle.read(limit + 1)
    if len(raw) > limit or hashlib.sha256(raw).hexdigest() != digest:
        raise ValueError('input-size-or-digest-mismatch')
    return raw


def read_json(path, digest, limit=16 * 1024**2):
    return parse_json_object(read_pinned(path, digest, limit).decode('utf-8-sig'))


def load_budget(path, digest):
    if path is None:
        return None, 'budget-not-provided'
    policy = read_json(path, digest, 65536)
    candidate = object_value(policy.get('candidate'))
    fingerprints = object_value(candidate.get('settings_fingerprints_sha256'))
    limits = object_value(policy.get('operational_criteria'))
    if (policy.get('schema') != BUDGET_SCHEMA
            or candidate.get('storage_contract') != STORAGE_CONTRACT
            or candidate.get('validator_contract') != PERSISTENCE_OUTPUT_AUDIT_CONTRACT):
        return None, 'budget-contract-mismatch'
    if (object_value(policy.get('approval')).get('approved') is not True
            or not isinstance(policy.get('policy_id'), str) or not policy['policy_id'].strip()):
        return None, 'budget-not-approved'
    if (validate_git_commit(candidate.get('build_git_commit')) is None
            or any(not trace_digest(fingerprints.get(name)) for name in STORAGE_CHANNELS)
            or limits.get('percentile_method') != 'nearest_rank'
            or any(not numeric(limits.get(key)) or limits[key] <= 0 for key in HTTP_LIMITS.values())):
        return None, 'budget-identity-or-limit-unknown'
    return policy, None


def health_context(body):
    csv = object_value(body.get('csv_settings_identity'))
    temperature = object_value(body.get('spot_temperature'))
    temp = object_value(temperature.get('settings_identity'))
    image = object_value(body.get('image_settings_identity'))
    storage = object_value(body.get('storage_persistence'))
    if storage.get('contract_version') != STORAGE_CONTRACT:
        return None, 'runtime-contract-mismatch'
    csv_settings = object_value(csv.get('settings'))
    facts_enabled = object_value(temperature.get('v2_4_operational')).get('observation_fact_enabled')
    image_mode = object_value(image.get('settings')).get('mode')
    required_flags = [csv_settings.get(key) for key in ('auto_save', 'sidecar_enabled',
                      'v2_operational_fields_enabled', 'v2_temperature_hardening_enabled')] + [facts_enabled]
    destinations = storage.get('destinations')
    active_sinks = {
        entry['sink_id'] for entry in destinations if isinstance(entry, dict)
        and isinstance(entry.get('sink_id'), str) and entry.get('required_for_new_writes') is True
    } if isinstance(destinations, list) else set()
    if any(flag is False for flag in required_flags) or image_mode == 'off':
        return None, 'persistence-disabled'
    if (any(flag is not True for flag in required_flags)
            or not {'csv_v2', 'temperature_fact', 'image_fact', 'image_jpeg'} <= active_sinks):
        return None, 'persistence-flags-unknown'
    if (not is_csv_persistence_identity(csv) or temperature_persistence_identity_digest(temp) is None
            or image_persistence_identity_digest(image) is None):
        return None, 'runtime-settings-identity-unknown'
    commit = validate_git_commit(csv.get('build_git_commit'))
    if commit is None or any(item.get('build_git_commit') != commit for item in (temp, image)):
        return None, 'runtime-build-unknown-or-inconsistent'
    return {'build_git_commit': commit,
            'settings_fingerprints_sha256': {name: value['settings_fingerprint_sha256']
                                            for name, value in zip(STORAGE_CHANNELS, (csv, temp, image))},
            'csv_producer': csv['producer_instance_id'], 'csv_generation': csv['config_generation'],
            'temperature_producer': temp['observation_key'].rsplit(':', 1)[0],
            'image_generation': image['config_generation']}, None


def read_http_window(folder, manifest_digest):
    manifest = read_json(folder / 'manifest.json', manifest_digest)
    files = object_value(manifest.get('files'))
    if manifest.get('schema_version') != 'sfl-field-http-component-v1' or not files:
        return {}, None, 'http-contract-mismatch', False

    def member(name, limit):
        entry = object_value(files.get(name))
        if type(entry.get('bytes')) is not int or not 0 <= entry['bytes'] <= limit or entry.get('failed_write'):
            raise ValueError('invalid-http-member')
        raw = read_pinned(folder / name, entry.get('sha256'), entry['bytes'])
        if len(raw) != entry['bytes']:
            raise ValueError('http-member-length-mismatch')
        return parse_json_object(raw.decode('utf-8-sig'))

    origin = member('origin.json', 65536)
    summary = member('summary.json', 1024 * 1024)
    expected = object_value(origin.get('expected_slots'))
    start, duration = origin.get('origin_ns'), origin.get('duration_ns')
    periods = object_value(origin.get('period_ns'))
    if (type(start) is not int or start <= 0 or type(duration) is not int or duration <= 0
            or start != summary.get('origin_ns') or duration != summary.get('duration_ns')):
        raise ValueError('http-window-mismatch')
    context, reason, channels = None, None, {}
    for endpoint in ENDPOINTS:
        count = expected.get(endpoint.name)
        if count is None:
            continue
        step = periods.get(endpoint.name)
        if (type(count) is not int or not 0 < count <= 50000 or type(step) is not int or step <= 0
                or count != (duration + step - 1) // step):
            raise ValueError('invalid-http-slot-count')
        rows = []
        for sequence in range(count):
            stem = f'{endpoint.name}-{sequence:05d}'
            if f'{stem}.json' not in files:
                continue
            try:
                row = member(f'{stem}.json', 65536)
                if (type(row.get('sequence')) is not int or row['sequence'] != sequence
                        or row.get('scheduled_ns') != start + sequence * step):
                    raise ValueError('http-slot-identity-mismatch')
                if row.get('kind') == 'request' and (row.get('endpoint'), row.get('path')) != (endpoint.name, endpoint.path):
                    raise ValueError('http-endpoint-mismatch')
                rows.append(row)
                if row.get('kind') != 'request' or row.get('request_success') is not True or recorded_response_failure(row):
                    continue
                if (type(row.get('status')) is not int or row['status'] != 200 or row.get('body_complete') is not True
                        or row.get('decode_complete') is not True or row.get('timeout') is not False):
                    reason = reason or 'http-response-identity-unknown'
                elif endpoint.name == 'health':
                    body_name = f'{stem}.body'
                    body = member(body_name, endpoint.max_body_bytes)
                    if (files[body_name]['sha256'] != row.get('body_sha256')
                            or files[body_name]['bytes'] != row.get('body_bytes') or row.get('body_file') != body_name):
                        raise ValueError('health-body-binding-mismatch')
                    observed, problem = health_context(body)
                    reason = reason or problem or ('runtime-identity-changed' if context is not None and context != observed else None)
                    context = observed
            except (OSError, ValueError, RecursionError):
                reason = reason or 'http-member-unconfirmed'
        channels[endpoint.name] = (endpoint, rows, count)
    collector_failed = bool(summary.get('worker_errors') or summary.get('persistence_errors') or summary.get('stop_requested'))
    return channels, context, reason or ('runtime-identity-missing' if context is None else None), collector_failed


def assess_operation(channels, context, reason, collector_failed, storage, policy, budget_reason):
    diagnostics = combine({name: assess_channel(*values) for name, values in channels.items()},
                          collector_errors=collector_failed)
    storage_values = object_value(storage.get('gates'))
    storage_gates = {name: storage_values.get(name) if storage_values.get(name) in
                     ('FAIL', 'VERIFIED', 'INCOMPLETE', 'NOT_EVALUATED') else 'NOT_EVALUATED' for name in STORAGE_CHANNELS}
    storage_contract_ok = storage.get('contract_version') == PERSISTENCE_OUTPUT_AUDIT_CONTRACT
    storage_failed = 'FAIL' in storage_gates.values() or storage.get('status') == 'FAIL'
    if not storage_contract_ok:
        storage_gates = {name: ('FAIL' if value == 'FAIL' else 'NOT_EVALUATED') for name, value in storage_gates.items()}
    budget_reason = budget_reason or reason
    if not budget_reason and not storage_contract_ok:
        budget_reason = 'validator-contract-mismatch'
    if not budget_reason and policy is not None:
        candidate = policy['candidate']
        if any(context[key] != candidate[key] for key in ('build_git_commit', 'settings_fingerprints_sha256')):
            budget_reason = 'runtime-does-not-match-approved-budget'
    results = {}
    operational = 'NOT_EVALUATED'
    if not budget_reason and policy is not None:
        results = {name: assess_http(*channels[name], policy) for name in HTTP_LIMITS if name in channels}
        if collector_failed or any(value['status'] == 'FAIL' for value in results.values()):
            operational = 'FAIL'
        elif set(results) == HTTP_LIMITS.keys() and all(value['status'] == 'PASS' for value in results.values()):
            operational = 'PASS'
        else:
            operational = 'INCOMPLETE'
    failed = diagnostics['collection_status'] == 'FAIL' or storage_failed or operational == 'FAIL'
    stored_csv = object_value(object_value(storage.get('csv_settings_identity')).get('latest'))
    csv_binding = bool(context and not reason and is_csv_persistence_identity(stored_csv)
                       and stored_csv['producer_instance_id'] == context['csv_producer']
                       and stored_csv['config_generation'] == context['csv_generation']
                       and stored_csv['build_git_commit'] == context['build_git_commit']
                       and stored_csv['settings_fingerprint_sha256'] == context['settings_fingerprints_sha256']['csv'])
    complete = (diagnostics['collection_status'] == 'COMPLETE' and operational == 'PASS' and csv_binding
                and storage.get('status') == 'VERIFIED' and set(storage_gates.values()) == {'VERIFIED'}
                and object_value(storage.get('settings_identity')).get('status') == 'VERIFIED')
    return {'contract_version': REPORT_CONTRACT, 'status': 'FAIL' if failed else 'COMPONENTS_VERIFIED' if complete else 'INCOMPLETE',
            'scope': 'SCHEDULED_HTTP_AND_SUPPLIED_STORAGE_COMPONENTS',
            'diagnostic': diagnostics, 'operational_performance': operational,
            'operational_budget': None if budget_reason or policy is None else {
                'policy_id': policy['policy_id'], 'criteria': policy['operational_criteria']},
            'budget_unavailable_reason': budget_reason, 'runtime_identity_status': 'unknown' if reason else 'observed',
            'runtime_identity_reason': reason, 'approved_http_channels': results, 'storage_gates': storage_gates,
            'csv_storage_identity_matches_http': csv_binding,
            'release_gate': 'HOLD', 'promotion_allowed': False}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--http', type=Path)
    parser.add_argument('--http-manifest-sha256')
    parser.add_argument('--storage-audit', type=Path, required=True)
    parser.add_argument('--storage-audit-sha256', required=True)
    parser.add_argument('--budget', type=Path)
    parser.add_argument('--budget-sha256')
    parser.add_argument('--out', type=Path, required=True)
    args = parser.parse_args()
    if bool(args.http) != bool(args.http_manifest_sha256) or bool(args.budget) != bool(args.budget_sha256):
        parser.error('HTTP and budget inputs each require a separately recorded SHA256')
    input_issues = []
    try:
        storage = read_json(args.storage_audit, args.storage_audit_sha256)
    except (OSError, ValueError, RecursionError):
        storage = {}
        input_issues.append('storage-audit-unconfirmed')
    observed = ({}, None, 'http-not-provided', False)
    if args.http:
        try:
            observed = read_http_window(args.http, args.http_manifest_sha256)
        except (OSError, ValueError, RecursionError):
            observed = ({}, None, 'http-input-unconfirmed', False)
            input_issues.append('http-input-unconfirmed')
    try:
        policy, reason = load_budget(args.budget, args.budget_sha256)
    except (OSError, ValueError, OverflowError, RecursionError):
        policy, reason = None, 'budget-input-unconfirmed'
        input_issues.append(reason)
    try:
        report = assess_operation(*observed, storage, policy, reason)
        report['input_issues'] = input_issues
        report['input_sha256'] = {'http_manifest': args.http_manifest_sha256, 'storage_audit': args.storage_audit_sha256,
                                  'budget': args.budget_sha256}
        reject_links(args.out.absolute().parent)
        with args.out.open('x', encoding='utf-8', newline='\n') as handle:
            json.dump(report, handle, ensure_ascii=False, indent=2, allow_nan=False)
            handle.write('\n')
    except (OSError, ValueError, RecursionError) as error:
        print(json.dumps({'status': 'INCOMPLETE', 'error_type': type(error).__name__, 'release_gate': 'HOLD'}))
        return 2
    print(json.dumps({key: report[key] for key in ('status', 'operational_performance', 'release_gate')}))
    return {'COMPONENTS_VERIFIED': 0, 'FAIL': 1, 'INCOMPLETE': 2}[report['status']]


if __name__ == '__main__':
    raise SystemExit(main())
