"""End-to-end contract checks using pinned collector files and offline output audits."""

import hashlib
import json
from pathlib import Path
import subprocess
import sys

import pytest

import assess_persistence_operation as assessment
import field_http_sampling
from test_field_http_sampling import local_server
from backend.FacilityData.persistence_identity import (
    ImagePersistenceIdentity, build_csv_persistence_identity, temperature_persistence_identity,
)


ROOT = Path(__file__).resolve().parents[2]
COMMIT = 'a' * 40


def write_json(path, value):
    data = json.dumps(value).encode()
    path.write_bytes(data)
    return {'bytes': len(data), 'sha256': hashlib.sha256(data).hexdigest()}


def health_body():
    csv = build_csv_persistence_identity(
        producer='test', generation=1, build_commit=COMMIT, auto_save=True, required_sinks=('csv_v2',),
        sidecar_enabled=True, v1_header=(), v2_schema_version='v2', v2_column_sha256='0' * 64,
        v2_operational_fields_enabled=True, v2_temperature_hardening_enabled=True, flush_interval_ms=1000,
    )
    temp = temperature_persistence_identity({
        'config_source': 'runtime_config_attestation', 'spot_service_instance_id': 'test', 'spot_poll_seq': 1,
        'build_git_commit': COMMIT, 'low_signal_alarm_enabled': False, 'low_signal_comparator_verified': False,
        'low_signal_threshold_pc': 2, 'low_signal_comparator': 'lt', 'spot_range_min_c': 200, 'spot_range_max_c': 900,
    })
    image = ImagePersistenceIdentity('image', 2, COMMIT, 'all', 200000, 1.0, 2, True, 2000.0).public_fields()
    return {'csv_settings_identity': csv, 'image_settings_identity': image,
            'spot_temperature': {'settings_identity': temp, 'v2_4_operational': {'observation_fact_enabled': True}},
            'storage_persistence': {'contract_version': assessment.STORAGE_CONTRACT,
                'destinations': [{'sink_id': sink, 'required_for_new_writes': True} for sink in
                                 ('csv_v2', 'temperature_fact', 'image_fact', 'image_jpeg')]}}


def sample_window(folder, body, *, status=200, health_ms=200):
    folder.mkdir()
    start = duration = 1_000_000_000
    files = {}
    files['origin.json'] = write_json(folder / 'origin.json', dict(origin_ns=start, duration_ns=duration,
        expected_slots={'health': 1, 'data': 1}, period_ns={'health': duration, 'data': duration}))
    files['summary.json'] = write_json(folder / 'summary.json', dict(origin_ns=start, duration_ns=duration))
    for endpoint, path, value, ms in (('health', '/health', body, health_ms), ('data', '/api/data', {}, 500)):
        stem = endpoint + '-00000'
        response = files[stem + '.body'] = write_json(folder / (stem + '.body'), value)
        files[stem + '.json'] = write_json(folder / (stem + '.json'), dict(
            kind='request', sequence=0, endpoint=endpoint, path=path, scheduled_ns=start,
            start_lateness_ms=0, started_ns=start, response_finished_ns=start + ms * 1000000,
            finished_ns=start + ms * 1000000, client_request_and_body_ms=ms,
            status=status if endpoint == 'health' else 200, request_success=True, timeout=False,
            body_complete=True, decode_complete=True, body_file=stem + '.body',
            body_sha256=response['sha256'], body_bytes=response['bytes']))
    return write_json(folder / 'manifest.json', {'schema_version': 'sfl-field-http-component-v1', 'files': files})['sha256']


@pytest.mark.parametrize('case,expectation,exit_code', [
    ('valid', 'PASS', 0), ('diagnostic-only', 'NOT_EVALUATED', 2),
    ('flags-off', 'NOT_EVALUATED', 2), ('unknown-build', 'NOT_EVALUATED', 2),
    ('build-mismatch', 'NOT_EVALUATED', 2), ('settings-mismatch', 'NOT_EVALUATED', 2),
    ('csv-metadata-off', 'NOT_EVALUATED', 2), ('storage-session-mismatch', 'PASS', 2),
    ('legacy-budget', 'NOT_EVALUATED', 2), ('runtime-contract', 'NOT_EVALUATED', 2),
    ('validator-contract', 'NOT_EVALUATED', 2), ('expired-input-hash', 'NOT_EVALUATED', 2),
    ('high-latency', 'FAIL', 1), ('storage-and-unapproved-budget', 'NOT_EVALUATED', 1),
    ('response-failure-no-budget', 'NOT_EVALUATED', 1), ('missing-storage-with-http-error', 'NOT_EVALUATED', 1),
])
def test_integrated_contract(tmp_path, case, expectation, exit_code):
    body = health_body()
    context, reason = assessment.health_context(body)
    assert reason is None
    candidate = {key: context[key] for key in ('build_git_commit', 'settings_fingerprints_sha256')}
    candidate.update(storage_contract=assessment.STORAGE_CONTRACT, validator_contract=assessment.PERSISTENCE_OUTPUT_AUDIT_CONTRACT)
    budget = {'schema': assessment.BUDGET_SCHEMA, 'policy_id': 'fixture-budget', 'approval': {'approved': True},
              'candidate': candidate, 'operational_criteria': {'percentile_method': 'nearest_rank',
                        'health_latency_p99_ms_inclusive': 200, 'data_latency_p99_ms_inclusive': 500}}
    storage = {'contract_version': assessment.PERSISTENCE_OUTPUT_AUDIT_CONTRACT, 'status': 'VERIFIED',
               'gates': dict.fromkeys(assessment.STORAGE_CHANNELS, 'VERIFIED'),
               'settings_identity': {'status': 'VERIFIED'},
               'csv_settings_identity': {'latest': health_body()['csv_settings_identity']}}
    if case == 'flags-off':
        body['spot_temperature']['v2_4_operational']['observation_fact_enabled'] = False
    elif case == 'unknown-build':
        body['csv_settings_identity']['build_git_commit'] = None
    elif case == 'csv-metadata-off':
        body['csv_settings_identity']['settings']['sidecar_enabled'] = False
    elif case == 'storage-session-mismatch':
        storage['csv_settings_identity']['latest']['producer_instance_id'] = 'another-run'
    elif case == 'build-mismatch':
        candidate['build_git_commit'] = 'b' * 40
    elif case == 'settings-mismatch':
        candidate['settings_fingerprints_sha256']['csv'] = 'c' * 64
    elif case == 'legacy-budget':
        budget['schema'] = 'sfl-approved-release-policy-v1'
    elif case == 'runtime-contract':
        body['storage_persistence']['contract_version'] = 'future'
    elif case == 'validator-contract':
        storage['contract_version'] = 'future'
    elif case == 'storage-and-unapproved-budget':
        budget['approval']['approved'] = False
        storage['gates']['csv'] = storage['status'] = 'FAIL'
    budget_sha = write_json(tmp_path / 'budget.json', budget)['sha256']
    storage_sha = write_json(tmp_path / 'audit.json', storage)['sha256']
    output = tmp_path / 'result.json'
    observed_http_error = case in ('response-failure-no-budget', 'missing-storage-with-http-error')
    digest = sample_window(tmp_path / 'http', body, status=503 if observed_http_error else 200,
                           health_ms=201 if case == 'high-latency' else 200)
    command = [sys.executable, str(Path(assessment.__file__)), '--http', str(tmp_path / 'http'),
        '--http-manifest-sha256', digest, '--storage-audit', str(tmp_path / 'audit.json'),
        '--storage-audit-sha256', '0' * 64 if case == 'missing-storage-with-http-error' else storage_sha,
        '--out', str(output)]
    if case not in ('diagnostic-only', 'response-failure-no-budget'):
        command.extend(('--budget', str(tmp_path / 'budget.json'), '--budget-sha256',
                        '0' * 64 if case == 'expired-input-hash' else budget_sha))
    result = subprocess.run(command, capture_output=True, timeout=30, check=False)
    assert result.returncode == exit_code, (result.stdout, result.stderr)
    report = json.loads(output.read_bytes())
    assert report['operational_performance'] == expectation
    assert report['release_gate'] == 'HOLD' and not report['promotion_allowed']
    assert report['diagnostic']['channels']['health']['diagnostic_reference_ms'] == 200
    assert report['diagnostic']['channels']['data']['diagnostic_reference_ms'] == 500
    if expectation == 'NOT_EVALUATED':
        assert report['operational_budget'] is None and report['budget_unavailable_reason']
    if observed_http_error:
        assert report['diagnostic']['request_status'] == 'FAIL'
        assert report['diagnostic']['channels']['health']['legacy_status'] == 'PASS'
    if case == 'storage-and-unapproved-budget':
        assert report['storage_gates']['csv'] == report['status'] == 'FAIL'
    if case == 'valid':
        assert report['approved_http_channels']['health']['policy_id'] == 'fixture-budget'
        assert report['csv_storage_identity_matches_http'] is True
    if case == 'storage-session-mismatch':
        assert report['csv_storage_identity_matches_http'] is False


def test_review_reads_original_sampler_files(tmp_path):
    folder = tmp_path / 'observed'
    with local_server() as server:
        collected = field_http_sampling.collect_http_window(
            server.server_port, folder, duration_seconds=0.12, endpoints=field_http_sampling.ENDPOINTS[:2],
            include_native_timing=False, operational_assessment=True,
        )
    digest = hashlib.sha256((folder / 'manifest.json').read_bytes()).hexdigest()
    observed = assessment.read_http_window(folder, digest)
    report = assessment.assess_operation(*observed, {}, None, 'budget-not-provided')
    assert report['diagnostic'] == collected['operational_assessment']
    assert report['runtime_identity_reason'] == 'runtime-contract-mismatch'
    assert report['operational_performance'] == 'NOT_EVALUATED'


@pytest.mark.parametrize('stream', ['temperature', 'image'])
@pytest.mark.parametrize('status,expected', [('REJECTED_FULL', 'FAIL'), ('DISABLED', 'INCOMPLETE')])
def test_trace_admission_failure_even_when_no_output_files_exist(tmp_path, stream, status, expected):
    trace = tmp_path / 'trace.jsonl'
    trace.write_text('\n'.join(map(json.dumps, (
        {'schema_version': 1, 'producer_instance_id': 'test', 'writer_instance_id': 'writer', 'segment_id': 1},
        {'kind': stream + '_disposition_range', 'scope_id': 'scope', 'first_producer_seq': 1,
         'last_producer_seq': 1, 'status': status},
    ))) + '\n', encoding='utf-8')
    output = tmp_path / 'audit'
    result = subprocess.run([sys.executable, str(ROOT / 'scripts/validate_persistence_outputs.py'),
                             '--output-dir', str(output), '--' + stream + '-trace', str(trace)],
                            capture_output=True, timeout=30, check=False)
    assert result.returncode == 1, result.stderr
    report = json.loads((output / 'summary.json').read_bytes())
    assert report['status'] == report['gates']['images' if stream == 'image' else stream] == expected
