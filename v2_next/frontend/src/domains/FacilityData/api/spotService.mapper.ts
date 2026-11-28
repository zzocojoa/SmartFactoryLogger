import { parseStoragePersistenceStatus } from '../../../shared/api/storagePersistence';
import type { SpotDiagnosticFieldStatus, SpotDiagnosticJournalSummary, SpotImageStorageDecision,
  SpotPublicImageDiagnostics } from '../../../shared/types';
import type { SpotConfigResponse } from './spotService.types';

const SPOT_OPERATOR_IMAGE_PATH = '/api/spot/live_image.jpg';
const SPOT_SNAPSHOT_IMAGE_PATH = '/api/spot/image.jpg';

export const buildSpotImageUrl = (
  apiBase: string,
  configuredPath: string = SPOT_OPERATOR_IMAGE_PATH
): string => {
  const imagePath = configuredPath === SPOT_SNAPSHOT_IMAGE_PATH
    ? SPOT_SNAPSHOT_IMAGE_PATH
    : SPOT_OPERATOR_IMAGE_PATH;
  return `${apiBase}${imagePath}`;
};

export const resolveSpotImageStorageDecision = (
  dispatch: unknown, suppressed: unknown, reason: unknown, retry: unknown,
): SpotImageStorageDecision => {
  const suppression = typeof suppressed === 'boolean' ? suppressed : null;
  const forStorage = suppression === true && reason === 'storage_pressure';
  const validDispatch = dispatch === 'dispatched' || dispatch === 'coalesced' || dispatch === 'not_dispatched';
  return {
    image_upstream_dispatch: validDispatch && (suppression !== true || dispatch === 'not_dispatched') ? dispatch : null,
    image_upstream_suppressed: suppression,
    suppression_reason: forStorage ? 'storage_pressure' : null,
    retry_after_sec: forStorage && typeof retry === 'number' && Number.isSafeInteger(retry) && retry > 0 ? retry : null,
  };
};

const record = (value: unknown): Record<string, unknown> =>
  value !== null && typeof value === 'object' && !Array.isArray(value) ? value as Record<string, unknown> : {};
const counter = (value: unknown): number | null =>
  typeof value === 'number' && Number.isSafeInteger(value) && value >= 0 ? value : null;

export const parseSpotDiagnosticJournal = (value: unknown): SpotDiagnosticJournalSummary | null => {
  const journal = record(value);
  const schema = journal.schema_version;
  if (schema !== 'spot-diagnostic-request-journal-v2' && schema !== 'spot-diagnostic-request-journal-v1') return null;
  const outcomes = record(journal.outcome_counts);
  const keys = ['success', 'missing', 'http_error', 'parse_error', 'transport_error', 'timeout', 'cancelled',
    'terminal_missing_after_restart', 'storage_pressure'];
  const current = schema === 'spot-diagnostic-request-journal-v2';
  return {
    schema_version: schema,
    pre_dispatch_suppressed_count: current ? counter(journal.pre_dispatch_suppressed_count) : null,
    failure_count_total: counter(journal.failure_count_total),
    recovered_event_count: counter(journal.recovered_event_count),
    recovered_failure_count: counter(journal.recovered_failure_count),
    active_request_count: counter(journal.active_request_count),
    outcome_counts: Object.fromEntries(keys.map(key => [key, !current && key === 'storage_pressure' ? null : counter(outcomes[key])])),
  };
};

const parseDiagnosticSweep = (value: unknown): SpotPublicImageDiagnostics['latest_diagnostic_sweep'] => {
  if (value === null || typeof value !== 'object' || Array.isArray(value)) return null;
  const sweep = record(value);
  const capture = sweep.capture_status;
  const fields = record(sweep.field_status);
  const fieldStatus: Record<string, SpotDiagnosticFieldStatus> = {};
  for (const key of ['alarmstatus', 'signalpc', 'd1temperature', 'd2temperature', 'e1out', 'e2out', 'itemperature', 'appnumber']) {
    const state = fields[key];
    if (state === 'success' || state === 'missing' || state === 'http_error' || state === 'timeout'
        || state === 'parse_error' || state === 'not_requested' || state === 'storage_pressure') {
      fieldStatus[key] = state;
    }
  }
  return {
    capture_status: capture === 'same_response' || capture === 'async_complete' || capture === 'async_partial'
      || capture === 'missing' || capture === 'error' ? capture : null,
    field_status: fieldStatus,
  };
};

export const normalizeSpotConfig = (config: SpotConfigResponse): SpotConfigResponse => ({
  ...config,
  ...(config.storage_persistence !== undefined && {
    storage_persistence: parseStoragePersistenceStatus(config.storage_persistence),
  }),
  ...(config.image && { image: {
    ...config.image,
    ...resolveSpotImageStorageDecision(config.image.image_upstream_dispatch, config.image.image_upstream_suppressed,
      config.image.suppression_reason, config.image.retry_after_sec),
    ...(config.image.diagnostic_request_journal !== undefined && {
      diagnostic_request_journal: parseSpotDiagnosticJournal(config.image.diagnostic_request_journal),
    }),
    ...(config.image.latest_diagnostic_sweep !== undefined && {
      latest_diagnostic_sweep: parseDiagnosticSweep(config.image.latest_diagnostic_sweep),
    }),
  } }),
});
