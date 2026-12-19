import type { StorageAvailability, StorageDestinationStatus, StoragePersistenceStatus } from '../types';

const asRecord = (value: unknown): Record<string, unknown> =>
  value !== null && typeof value === 'object' && !Array.isArray(value) ? value as Record<string, unknown> : {};
const finite = (value: unknown): number | null =>
  typeof value === 'number' && Number.isFinite(value) && value >= 0 ? value : null;
const count = (value: unknown): number | null =>
  typeof value === 'number' && Number.isSafeInteger(value) && value >= 0 ? value : null;
const flag = (value: unknown): boolean | null => typeof value === 'boolean' ? value : null;
const token = (value: unknown): string | null =>
  typeof value === 'string' && /^[A-Za-z0-9_.-]{1,80}$/.test(value) ? value : null;
const clockDomain = (value: unknown): string | null =>
  typeof value === 'string' && /^[0-9]{1,10}:[0-9]{1,10}:[0-9a-f]{32}$/.test(value)
    ? value
    : token(value);
const availability = (value: unknown): StorageAvailability =>
  value === 'available' || value === 'blocked' ? value : 'unknown';

const parseOutputStates = (value: unknown): StorageDestinationStatus['output_states'] => {
  const output = asRecord(value);
  const scope = output.scope;
  if (output.contract_version !== 'REQUIRED_SINK_CURRENT_STATES_V1'
    || (scope !== 'runtime_sink' && scope !== 'owner_generation')) return null;
  const source = asRecord(output.counts);
  const committed = count(source.COMMITTED);
  const evidencePending = count(source.DATA_WRITTEN_EVIDENCE_PENDING);
  const recovery = count(source.RECOVERY_PENDING);
  const uncertain = count(source.UNCERTAIN);
  const pending = count(source.PENDING);
  const failed = count(source.FAILED);
  if (committed === null || evidencePending === null || recovery === null || uncertain === null
      || pending === null || failed === null) return null;
  return { contract_version: 'REQUIRED_SINK_CURRENT_STATES_V1', scope,
    counts_reconciled: flag(output.counts_reconciled), counts: { COMMITTED: committed,
      DATA_WRITTEN_EVIDENCE_PENDING: evidencePending, RECOVERY_PENDING: recovery, UNCERTAIN: uncertain,
      PENDING: pending, FAILED: failed } };
};

const parseDestination = (value: unknown): StorageDestinationStatus | null => {
  const entry = asRecord(value);
  const sink = token(entry.sink_id);
  if (sink === null) return null;
  const generation = count(entry.config_generation);
  const key = typeof entry.destination_key === 'string' && /^[0-9a-f]{64}$/.test(entry.destination_key)
    ? entry.destination_key : null;
  const observed = availability(entry.current_storage_availability);
  const clock = clockDomain(entry.clock_domain);
  return {
    sink_id: sink,
    config_generation: generation,
    destination_key: key,
    required_for_new_writes: flag(entry.required_for_new_writes),
    current_storage_availability: observed === 'available' && (key === null || generation === null) ? 'unknown' : observed,
    pending_recovery: count(entry.pending_recovery),
    manual_recovery_required: flag(entry.manual_recovery_required),
    pending_count: count(entry.pending_count),
    pending_bytes: count(entry.pending_bytes),
    probe_status: availability(entry.probe_status),
    probe_checked_monotonic: clock === null ? null : finite(entry.probe_checked_monotonic),
    last_probe_success_monotonic: clock === null ? null : finite(entry.last_probe_success_monotonic),
    last_error_code: token(entry.last_error_code),
    clock_domain: clock,
    stage_due_monotonic: clock === null ? null : finite(entry.stage_due_monotonic),
    stage_overdue_seconds: clock === null ? null : finite(entry.stage_overdue_seconds),
    output_states: parseOutputStates(entry.output_states),
  };
};

const parseHistory = (value: unknown): StoragePersistenceStatus['historical_integrity'] => {
  const history = asRecord(value);
  if (history.scope !== 'runtime_failure_counters') return null;
  const sources = asRecord(history.counts);
  const readCounts = (name: string, keys: string[]) => Object.fromEntries(
    keys.map(key => [key, count(asRecord(sources[name])[key])]),
  );
  const counts = {
    csv: readCounts('csv', ['write_failure_count', 'processing_failure_count', 'metadata_failure_count', 'trace_failure_count']),
    temperature: readCounts('temperature', ['write_or_rejection_count', 'trace_failure_count']),
    images: readCounts('images', ['write_failure_count', 'retry_error_count', 'dropped_count', 'trace_failure_count']),
  };
  const failure = history.status === 'FAILURE_OBSERVED'
    || Object.values(counts).some(source => Object.values(source).some(value => value !== null && value > 0));
  return { scope: 'runtime_failure_counters', status: failure ? 'FAILURE_OBSERVED' : 'NOT_EVALUATED', counts };
};

export const parseStoragePersistenceStatus = (value: unknown): StoragePersistenceStatus | null => {
  const status = asRecord(value);
  if (status.contract_version !== 'STORAGE_PERSISTENCE_STATUS_V1') return null;
  const inputs: unknown[] = Array.isArray(status.destinations) ? status.destinations : [];
  const destinations = inputs.map(parseDestination).filter((entry): entry is StorageDestinationStatus => entry !== null);
  const advertised = availability(status.current_storage_availability);
  const allAvailable = destinations.length > 0 && inputs.length === destinations.length
    && destinations.every(entry => entry.current_storage_availability === 'available');
  const blocked = advertised === 'blocked' || destinations.some(entry => entry.current_storage_availability === 'blocked');
  const pressure = status.pressure_state;
  return {
    contract_version: 'STORAGE_PERSISTENCE_STATUS_V1',
    current_storage_availability: blocked ? 'blocked' : advertised === 'available' && allAvailable ? 'available' : 'unknown',
    pressure_state: pressure === 'NORMAL' || pressure === 'PRESSURED' || pressure === 'PERSISTENCE_BLOCKED' ? pressure : null,
    sample_age_seconds: finite(status.sample_age_seconds),
    pending_recovery: destinations.length > 0 ? count(status.pending_recovery) : null,
    ...(status.image_manifest_pending !== undefined && { image_manifest_pending: flag(status.image_manifest_pending) }),
    ...(status.image_manual_recovery_required !== undefined && { image_manual_recovery_required: flag(status.image_manual_recovery_required) }),
    destinations,
    historical_integrity: parseHistory(status.historical_integrity),
  };
};
