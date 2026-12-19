import { describe, expect, it } from 'vitest';
import { buildSpotImageUrl, parseSpotDiagnosticJournal } from './spotService.mapper';
import { parseStoragePersistenceStatus } from '../../../shared/api/storagePersistence';

describe('SPOT image route mapping', () => {
  it('uses the budgeted operator-live application route', () => {
    expect(buildSpotImageUrl('http://127.0.0.1:8000')).toBe(
      'http://127.0.0.1:8000/api/spot/live_image.jpg'
    );
  });

  it('keeps the snapshot route as a compatibility fallback and rejects unknown paths', () => {
    expect(buildSpotImageUrl('', '/api/spot/image.jpg')).toBe('/api/spot/image.jpg');
    expect(buildSpotImageUrl('', 'https://example.invalid/image.jpg')).toBe(
      '/api/spot/live_image.jpg'
    );
  });
});

describe('storage status wire contract', () => {
  const destination = { sink_id: 'image_jpeg', config_generation: 2, destination_key: 'a'.repeat(64),
    current_storage_availability: 'available' };
  const recovered = { contract_version: 'STORAGE_PERSISTENCE_STATUS_V1', current_storage_availability: 'available',
    pressure_state: 'NORMAL', pending_recovery: 0, destinations: [destination],
    historical_integrity: { scope: 'runtime_failure_counters', status: 'FAILURE_OBSERVED', counts: { csv: {
      write_failure_count: 2,
    } } } };

  it('preserves earlier failures after availability returns', () => {
    expect(parseStoragePersistenceStatus(recovered)).toMatchObject({
      current_storage_availability: 'available', pending_recovery: 0,
      historical_integrity: { status: 'FAILURE_OBSERVED', counts: { csv: { write_failure_count: 2 } } },
    });
  });

  it('keeps missing recovery, binding, and older response evidence unknown', () => {
    expect(parseStoragePersistenceStatus({ pending_recovery: 0 })).toBeNull();
    expect(parseStoragePersistenceStatus({ ...recovered, pending_recovery: undefined,
      destinations: [{ ...destination, destination_key: 'C:/private/path' }] })).toMatchObject({
      current_storage_availability: 'unknown', pending_recovery: null,
      destinations: [{ destination_key: null, stage_due_monotonic: null }],
    });
    expect(parseStoragePersistenceStatus({ ...recovered, destinations: [destination, {
      ...destination, config_generation: 1, current_storage_availability: 'blocked', required_for_new_writes: false,
    }] })?.current_storage_availability).toBe('blocked');
  });

  it('preserves checked deadlines from the backend clock domain without passing raw paths', () => {
    const clockDomain = '36044:36044:4bb8c99cd5a049b587ac5677ea80cc07';
    const timing = { probe_checked_monotonic: 18520.75, last_probe_success_monotonic: 18520.75,
      stage_due_monotonic: 18508.062, stage_overdue_seconds: 13.968999999997322 };
    const recorded = { ...destination, ...timing, clock_domain: clockDomain };
    expect(parseStoragePersistenceStatus({ ...recovered, destinations: [recorded] })?.destinations[0])
      .toMatchObject({ ...timing, clock_domain: clockDomain });
    expect(parseStoragePersistenceStatus({ ...recovered, destinations: [
      { ...recorded, clock_domain: 'C:/private/path' },
    ] })?.destinations[0]).toMatchObject({ clock_domain: null, probe_checked_monotonic: null,
      last_probe_success_monotonic: null, stage_due_monotonic: null, stage_overdue_seconds: null });
  });

  it('keeps restored diagnostic suppression out of timeout failures', () => {
    const recoveredJournal = { schema_version: 'spot-diagnostic-request-journal-v2',
      pre_dispatch_suppressed_count: 1, failure_count_total: 1, active_request_count: 0,
      recovered_event_count: 5, recovered_failure_count: 1, outcome_counts: { storage_pressure: 1, timeout: 1 } };
    expect(parseSpotDiagnosticJournal(recoveredJournal)).toMatchObject({
      pre_dispatch_suppressed_count: 1, failure_count_total: 1, active_request_count: 0,
      recovered_failure_count: 1, outcome_counts: { storage_pressure: 1, timeout: 1 },
    });
    expect(parseSpotDiagnosticJournal({ ...recoveredJournal, schema_version: 'spot-diagnostic-request-journal-v1' }))
      .toMatchObject({ pre_dispatch_suppressed_count: null, failure_count_total: 1,
        outcome_counts: { storage_pressure: null, timeout: 1 } });
  });

  it('preserves data already written while its evidence is pending', () => {
    const outputs = { contract_version: 'REQUIRED_SINK_CURRENT_STATES_V1', scope: 'runtime_sink',
      counts_reconciled: true, counts: { COMMITTED: 0, DATA_WRITTEN_EVIDENCE_PENDING: 1,
        RECOVERY_PENDING: 0, UNCERTAIN: 0, PENDING: 0, FAILED: 0 } };
    expect(parseStoragePersistenceStatus({ ...recovered,
      destinations: [{ ...destination, output_states: outputs }] })?.destinations[0].output_states).toEqual(outputs);
    expect(parseStoragePersistenceStatus({ ...recovered, destinations: [{ ...destination,
      output_states: { ...outputs, counts: { COMMITTED: 0 } } }] })?.destinations[0].output_states).toBeNull();
    expect(parseStoragePersistenceStatus({ ...recovered, image_manifest_pending: true,
      image_manual_recovery_required: false })).toMatchObject({ image_manifest_pending: true, image_manual_recovery_required: false });
  });
});
