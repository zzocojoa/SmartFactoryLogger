import type { WidgetType } from '../scenes/DashboardSceneModel';
export type { WidgetType };

export interface FactoryData {
    // System
    Time: string;
    Status: string;
    timestamp_ms?: number | null;
    history_instance_id?: string | null;
    history_sequence?: number | null;
    
    // KPIs
    Speed: number | null;
    Press: number | null;
    Count: number | null;
    EndPos: number | null;
    Billet_Length: number | null;
    MainRamPosition_D0010?: number | null;
    ContainerPosition_D0012?: number | null;
    Die_ID?: string | null;
    Billet_Cycle_ID?: string | null;
    Product_No_operator?: string | null;
    Mold_No_operator?: string | null;
    operator_metadata_valid?: boolean | null;
    operator_metadata_missing_fields?: string[] | null;
    operator_metadata_updated_at?: string | null;
    
    // Temperatures
    Spot: number | null;
    Temp_F: number | null;
    Temp_B: number | null;
    Billet_Temp: number | null;
    
    // Molds
    Mold1: number | null;
    Mold2: number | null;
    Mold3: number | null;
    Mold4: number | null;
    Mold5: number | null;
    Mold6: number | null;
    
    // Environment
    At_Temp: number | null;
    At_Pre: number | null;

    // Computed status (backend-derived)
    Computed?: ComputedStatus;
}

export interface ThresholdHits {
    speed: boolean;
    press: boolean;
    spot: boolean;
    temp_f: boolean;
    temp_b: boolean;
    billet: boolean;
    billet_temp: boolean;
    at_temp: boolean;
    at_pre: boolean;
    count: boolean;
    endpos: boolean;
}

export interface ComputedStatus {
    speed_level?: string;
    press_level?: string;
    spot_level?: string;
    spot_warning?: boolean;
    env_temp_level?: string;
    env_pre_level?: string;
    mold_levels?: Record<string, string>;
    jam_level?: string;
    thresholds?: ThresholdHits;
}

export interface OperatorMetadata {
  product_no: string;
  operator_mold_no: string;
  valid: boolean;
  missing_fields: string[];
  updated_at?: string | null;
  source: string;
  history: OperatorMetadataHistoryEntry[];
}

export interface OperatorMetadataHistoryEntry {
  product_no: string;
  operator_mold_no: string;
  updated_at?: string | null;
}

export interface OperatorMetadataPayload {
  product_no: string;
  operator_mold_no: string;
}

export interface CsvSettingsIdentity {
  contract_version: 'CSV_PERSISTENCE_IDENTITY_V1';
  settings_source: 'applied_csv_writer_config';
  producer_instance_id: string;
  config_generation: number;
  build_git_commit: string | null;
  settings_fingerprint_sha256: string;
  settings: {
    auto_save: boolean;
    required_sinks: ('csv_v1' | 'csv_v2')[];
    sidecar_enabled: boolean;
    v1_header_sha256: string | null;
    v2_schema_version: string | null;
    v2_column_sha256: string | null;
    v2_operational_fields_enabled: boolean | null;
    v2_temperature_hardening_enabled: boolean | null;
    flush_interval_ms: number;
  };
}

export interface TemperatureSettingsIdentity {
  contract_version: 'SPOT_TEMPERATURE_PERSISTENCE_IDENTITY_V1';
  settings_source: 'applied_temperature_observation_config';
  build_git_commit: string | null;
  observation_key: string;
  settings_fingerprint_sha256: string;
  settings: {
    low_signal_alarm_enabled: boolean;
    low_signal_comparator_verified: boolean;
    low_signal_threshold_pc: number | null;
    low_signal_comparator: 'lt' | 'lte' | null;
    spot_range_min_c: number | null;
    spot_range_max_c: number | null;
  };
}

export interface ImageSettingsIdentity {
  contract_version: 'SPOT_IMAGE_PERSISTENCE_IDENTITY_V1';
  settings_source: 'applied_image_capture_config';
  capture_id: string;
  config_generation: number;
  build_git_commit: string | null;
  settings_fingerprint_sha256: string;
  settings: {
    mode: 'all' | 'event' | 'interval';
    max_bytes: number;
    min_interval_sec: number;
    retention_days: number;
    link_to_observation: boolean;
    link_stale_threshold_ms: number;
  };
}

export type StorageAvailability = 'available' | 'blocked' | 'unknown';
export type SpotImageUpstreamDispatch = 'dispatched' | 'coalesced' | 'not_dispatched';

export interface SpotImageStorageDecision {
  image_upstream_dispatch?: SpotImageUpstreamDispatch | null;
  image_upstream_suppressed?: boolean | null;
  suppression_reason?: 'storage_pressure' | null;
  retry_after_sec?: number | null;
}

export interface SpotDiagnosticJournalSummary {
  schema_version: 'spot-diagnostic-request-journal-v1' | 'spot-diagnostic-request-journal-v2';
  pre_dispatch_suppressed_count: number | null;
  failure_count_total: number | null;
  recovered_event_count: number | null;
  recovered_failure_count: number | null;
  active_request_count: number | null;
  outcome_counts: Record<string, number | null>;
}

export type SpotDiagnosticFieldStatus = 'success' | 'missing' | 'http_error' | 'timeout'
  | 'parse_error' | 'not_requested' | 'storage_pressure';

export interface SpotPublicImageDiagnostics extends SpotImageStorageDecision {
  diagnostic_request_journal?: SpotDiagnosticJournalSummary | null;
  latest_diagnostic_sweep?: {
    capture_status: 'same_response' | 'async_complete' | 'async_partial' | 'missing' | 'error' | null;
    field_status: Record<string, SpotDiagnosticFieldStatus>;
  } | null;
}

export interface StorageDestinationStatus {
  sink_id: string;
  config_generation: number | null;
  destination_key: string | null;
  required_for_new_writes: boolean | null;
  current_storage_availability: StorageAvailability;
  pending_recovery: number | null;
  manual_recovery_required: boolean | null;
  pending_count: number | null;
  pending_bytes: number | null;
  probe_status: StorageAvailability;
  probe_checked_monotonic: number | null;
  last_probe_success_monotonic: number | null;
  last_error_code: string | null;
  clock_domain: string | null;
  stage_due_monotonic: number | null;
  stage_overdue_seconds: number | null;
  output_states: {
    contract_version: 'REQUIRED_SINK_CURRENT_STATES_V1';
    scope: 'runtime_sink' | 'owner_generation';
    counts_reconciled: boolean | null;
    counts: Record<'COMMITTED' | 'DATA_WRITTEN_EVIDENCE_PENDING' | 'RECOVERY_PENDING' | 'UNCERTAIN' | 'PENDING' | 'FAILED', number>;
  } | null;
}

export interface StoragePersistenceStatus {
  contract_version: 'STORAGE_PERSISTENCE_STATUS_V1';
  current_storage_availability: StorageAvailability;
  pressure_state: 'NORMAL' | 'PRESSURED' | 'PERSISTENCE_BLOCKED' | null;
  sample_age_seconds: number | null;
  pending_recovery: number | null;
  image_manifest_pending?: boolean | null;
  image_manual_recovery_required?: boolean | null;
  destinations: StorageDestinationStatus[];
  historical_integrity: {
    scope: 'runtime_failure_counters';
    status: 'FAILURE_OBSERVED' | 'NOT_EVALUATED';
    counts: Record<'csv' | 'temperature' | 'images', Record<string, number | null>>;
  } | null;
}

export interface SpotConfig {
    image_url: string;
    snapshot_image_url?: string;
    image_refresh_interval?: number;
    refresh_interval: number;
    crosshair_x: number;
    crosshair_y: number;
    crosshair_color: string;
    crosshair_thickness: number;
    crosshair_size: number;
    crosshair_gap: number;
    widget_width: number;
    widget_height: number;
    focus_step: number;
    actuator_step: number;
    focus_enabled: boolean;
    csv_settings_identity?: CsvSettingsIdentity;
    temperature_settings_identity?: TemperatureSettingsIdentity | null;
    image_capture?: { settings_identity?: ImageSettingsIdentity | null };
    image?: SpotPublicImageDiagnostics;
    storage_persistence?: StoragePersistenceStatus | null;
}

export type SpotImageCaptureMode = 'off' | 'event' | 'interval' | 'all';

export interface SpotImageCaptureConfig {
  enabled: boolean;
  mode: SpotImageCaptureMode;
  path: string;
  min_interval_sec: number;
  max_bytes: number;
  retention_days: number;
  link_to_observation: boolean;
}

export interface HealthSnapshot {
  running: boolean;
  thread_alive: boolean;
  driver_thread_alive?: boolean;
  last_update: number | null;
  driver_connected: boolean;
  mode: string;
  driver_snapshot_at?: number | null;
  driver_snapshot_age_sec?: number | null;
  driver_last_error?: string | null;
  app_version?: string;
  runtime_kind?: string;
  executable_path?: string;
  executable_mtime?: string | null;
  comm?: CommMetrics;
  spot_temperature?: SpotTemperatureHealth;
  csv_settings_identity?: CsvSettingsIdentity;
  image_settings_identity?: ImageSettingsIdentity | null;
  storage_persistence?: StoragePersistenceStatus | null;
}

export interface HealthReceiptTiming {
  receivedAtMonotonicMs: number;
  ageAtReceiptMs: number | null;
}

export interface SpotTemperatureHealth {
  diagnostics_available?: boolean;
  settings_identity?: TemperatureSettingsIdentity | null;
  spot_service_instance_id?: string | null;
  spot_poll_seq?: number | null;
  spot_poll_status?: 'success' | 'timeout' | 'connection_error' | 'http_error' | 'config_missing' | 'not_attempted';
  spot_raw_validity?: 'valid_temperature' | 'verified_no_target' | 'empty_body' | 'parse_error' | 'invalid_sentinel' | 'out_of_range' | 'not_received' | 'not_evaluated';
  spot_source_freshness?: 'fresh' | 'stale' | 'unknown';
  spot_device_status_code?: string | null;
  temperature_status_shadow?: 'ok' | 'no_target' | 'startup_pending' | 'source_error' | 'invalid_value' | 'stale' | 'unknown_missing';
  spot_cache_status?: 'fresh' | 'reused' | 'expired' | 'empty' | 'invalidated' | 'available_not_used';
  temperature_value_origin?: 'current_observation' | 'cached_observation' | 'none';
  cache_fallback_allowed?: boolean;
  spot_snapshot_age_ms?: number | null;
  spot_value_age_ms?: number | null;
  spot_poll_freshness_threshold_sec?: number | null;
  spot_cache_expiry_threshold_sec?: number | null;
  temperature_last_success_at?: number | null;
  temperature_last_error_at?: number | null;
  temperature_last_error_code?: string | null;
}

export interface CommChannelMetrics {
  connected?: boolean;
  connect_attempts?: number;
  connect_failures?: number;
  read_failures?: number;
  invalid_responses?: number;
  skipped_reads?: number;
  backoff_count?: number;
  backoff_sec?: number;
  next_retry_at?: number;
  last_error?: string | null;
  last_error_time?: number | null;
  last_success_time?: number | null;
  last_recovery_sec?: number | null;
  recovery_count?: number;
  total_downtime_sec?: number;
  current_downtime_sec?: number;
  last_disconnect_time?: number | null;
  last_recovery_at?: number | null;
  merge_blocks?: boolean;
  merge_failures?: number;
}

export interface CommSpotMetrics {
  last_value?: number | null;
  read_failures?: number;
  last_error_time?: number | null;
  last_success_time?: number | null;
  timeout_sec?: number;
}

export interface CommMetrics {
  extruder?: CommChannelMetrics;
  ls_plc?: CommChannelMetrics;
  spot?: CommSpotMetrics;
}

export interface CentralSyncResult {
  status: string;
  message: string;
  version: string | null;
  at?: number | null;
}

export interface CentralStatus {
  configured: boolean;
  running: boolean;
  server: string | null;
  device_id: string | null;
  backoff_sec: number;
  last_result: CentralSyncResult;
  meta?: ConfigSnapshot['meta'];
}

export interface CommLogInfo {
  path: string | null;
}

export interface PerformanceThresholdValue {
  target?: number | null;
  warning?: number | null;
  failure?: number | null;
}

export interface PerformanceThresholds {
  operational: Record<string, PerformanceThresholdValue>;
  regression_budget: Record<string, number>;
  resource_growth: Record<string, number>;
}

export interface StatsSnapshot {
  performance_contract_version?: string;
  thresholds?: PerformanceThresholds;
  uptime_sec: number;
  total_requests: number;
  avg_latency_ms: number | null;
  error_count: number;
  total_http_error_count?: number;
  total_http_4xx_count?: number;
  total_http_5xx_count?: number;
  last: {
    latency_ms: number | null;
    path: string | null;
    status: number | null;
    timestamp: number | null;
  };
  window?: {
    window_sec: number;
    request_count: number;
    error_count: number;
    http_error_count?: number;
    http_4xx_count?: number;
    http_5xx_count?: number;
    error_rate: number | null;
    avg_latency_ms: number | null;
    p95_latency_ms: number | null;
    requests_per_sec?: number;
    top_paths?: Array<{
      path: string;
      count: number;
      error_rate: number | null;
      avg_latency_ms: number | null;
    }>;
  };
  errors?: {
    queue_size: number;
    repeat_total?: number;
    last_error_at?: number | null;
    last_error_source?: string | null;
    last_error_message?: string | null;
    last_error_repeat?: number | null;
    source_counts?: Record<string, number>;
    source_repeat_counts?: Record<string, number>;
    type_counts?: Record<string, number>;
    status_counts?: Record<string, number>;
    path_counts?: Record<string, number>;
    route_status_counts?: Record<string, number>;
    top_sources?: Array<{ key: string; count: number }>;
    top_types?: Array<{ key: string; count: number }>;
    top_messages?: Array<{ key: string; count: number }>;
    top_statuses?: Array<{ key: string; count: number }>;
    top_paths?: Array<{ key: string; count: number }>;
    top_route_statuses?: Array<{ key: string; count: number }>;
  };
  polling?: {
    window_sec: number;
    paths: Record<string, {
      count: number;
      requests_per_sec: number;
      avg_latency_ms?: number | null;
      error_rate?: number | null;
      http_4xx_count?: number;
      http_5xx_count?: number;
      unique_clients: number;
      top_clients: Array<{
        client: string;
        count: number;
      }>;
      success_count?: number;
      failure_count?: number;
    }>;
  };
}

export interface ObservabilityErrorItem {
  time: number;
  time_iso?: string;
  source: string;
  message: string;
  detail?: string | null;
  path?: string | null;
  status_code?: number | null;
  error_type?: string | null;
  level?: string | null;
  repeat?: number;
}

export interface ObservabilityErrorsResponse {
  items: ObservabilityErrorItem[];
  summary: {
    queue_size: number;
    last_error_at?: number | null;
    last_error_source?: string | null;
    last_error_message?: string | null;
    last_error_repeat?: number | null;
    source_counts?: Record<string, number>;
    repeat_total?: number;
    source_repeat_counts?: Record<string, number>;
    type_counts?: Record<string, number>;
    status_counts?: Record<string, number>;
    path_counts?: Record<string, number>;
    route_status_counts?: Record<string, number>;
    top_sources?: Array<{ key: string; count: number }>;
    top_types?: Array<{ key: string; count: number }>;
    top_messages?: Array<{ key: string; count: number }>;
    top_statuses?: Array<{ key: string; count: number }>;
    top_paths?: Array<{ key: string; count: number }>;
    top_route_statuses?: Array<{ key: string; count: number }>;
  };
}

export type MemoryCollectorStatus = 'ok' | 'slow' | 'error' | 'stale' | string;
export type MemoryCollectorSource = 'backend' | 'frontend' | 'electron' | string;
export type MemorySeverity = 'ok' | 'warn' | 'critical' | string;
export type MemoryExactness =
  | 'exact'
  | 'observed'
  | 'estimated'
  | 'estimated-enumerated'
  | 'unavailable'
  | (string & {});

export interface MemoryBudget {
  warn_bytes?: number;
  critical_bytes?: number;
  warn_items_ratio?: number;
  critical_items_ratio?: number;
  warn_growth_per_min?: number;
  [key: string]: number | string | boolean | null | undefined;
}

export interface MemoryCollectorRuntimeFields {
  latency_ms?: number | null;
  status?: MemoryCollectorStatus | null;
  last_ok_at?: string | null;
  last_error_at?: string | null;
  error_count?: number | null;
  stale?: boolean | null;
  source?: MemoryCollectorSource | null;
}

export interface MemoryCollectorBudgetFields {
  severity?: MemorySeverity | null;
  severity_reasons?: string[];
  budget?: MemoryBudget | null;
  items_ratio?: number | null;
  items_capacity?: number | null;
  growth_bytes_per_min?: number | null;
}

export interface CsvLoggerRuntimeFields {
  queue_size?: number | null;
  queue_maxsize?: number | null;
  queue_ratio?: number | null;
  drop_count?: number | null;
  last_drop_at?: number | null;
  last_enqueue_at?: number | null;
  writer_lag_sec?: number | null;
  estimated_queue_bytes?: number | null;
}

export interface MemoryCollectorItem extends MemoryCollectorRuntimeFields, MemoryCollectorBudgetFields, CsvLoggerRuntimeFields {
  name: string;
  kind: string;
  exactness: MemoryExactness;
  bytes: number;
  items?: number | null;
  note?: string | null;
}

export interface MemoryCollectorDeltaItem extends MemoryCollectorRuntimeFields, MemoryCollectorBudgetFields, CsvLoggerRuntimeFields {
  name: string;
  kind: string;
  exactness: MemoryExactness;
  bytes: number;
  delta_bytes: number;
  share_ratio: number;
  items?: number | null;
  note?: string | null;
}

export interface MemoryLeakSuspect {
  name: string;
  source: 'process' | 'collector' | string;
  classification: 'leak_suspect' | string;
  slope_bytes_per_min: number;
  monotonic_ratio: number;
  baseline_bytes: number;
  latest_bytes: number;
  increase_ratio: number;
  sample_count: number;
  budget?: MemoryBudget | null;
}

export interface MemoryAlertItem {
  key: string;
  severity: 'info' | 'warn' | 'error';
  title: string;
  detail: string;
}

export interface MemorySamplingInfo {
  sample_interval_sec: number;
  history_limit: number;
  collector_history_limit: number;
  detail_refresh_interval_sec?: number;
}

export interface BackendMemorySample {
  captured_at: number;
  captured_at_iso: string;
  rss_bytes: number;
  vms_bytes: number;
  uss_bytes?: number | null;
  private_bytes?: number | null;
  thread_count: number;
  open_files_count?: number | null;
  handle_count?: number | null;
  gc_gen0: number;
  gc_gen1: number;
  gc_gen2: number;
}

export interface MemoryGCSnapshot {
  captured_at: string;
  latency_ms: number;
  collected: {
    gen0: number;
    gen1: number;
    gen2: number;
    total: number;
  };
  before: Partial<BackendMemorySample>;
  after: Partial<BackendMemorySample>;
  delta: {
    rss_bytes?: number | null;
    uss_bytes?: number | null;
    private_bytes?: number | null;
  };
}

export interface MemoryProfilerState {
  enabled: boolean;
  started_at?: string | null;
  last_snapshot_at?: string | null;
  last_diff_at?: string | null;
  already_running?: boolean;
  expires_at?: string | null;
  remaining_ttl_sec?: number | null;
  max_runtime_sec?: number | null;
}

export interface TracemallocDiffItem {
  trace: string;
  size_diff_bytes: number;
  size_bytes: number;
  count_diff: number;
  count: number;
}

export interface MemoryStateResponse {
  summary: BackendMemorySample;
  history: BackendMemorySample[];
  profiler: MemoryProfilerState;
  sampling: MemorySamplingInfo;
}

export interface MemoryDetailsResponse {
  backend_top_consumers: MemoryCollectorItem[];
  backend_growth: MemoryCollectorDeltaItem[];
  collector_history: Array<{
    captured_at: number;
    items: MemoryCollectorItem[];
  }>;
  leak_suspects: MemoryLeakSuspect[];
  latest_gc_snapshot?: MemoryGCSnapshot | null;
  latest_tracemalloc_diff: TracemallocDiffItem[];
}

export interface MemoryTabLeaderState {
  tab_id: string;
  mode: 'leader' | 'follower' | 'recovering' | 'standalone';
  leader_tab_id: string | null;
  last_broadcast_at: number | null;
}

export interface DashboardLeaderState {
  tab_id: string;
  mode: 'leader' | 'follower' | 'recovering' | 'standalone';
  leader_tab_id: string | null;
  last_broadcast_at: number | null;
}

export interface MemoryActionState {
  refresh: boolean;
  snapshot: boolean;
  gc?: boolean;
  profiler_action: 'start' | 'stop' | null;
  export: boolean;
}

export interface FrontendMemorySupport {
  mode: 'uasm' | 'performance-memory' | 'unsupported';
  supported: boolean;
  exactness: MemoryExactness;
  used_bytes?: number | null;
  total_bytes?: number | null;
  limit_bytes?: number | null;
  breakdown?: Array<{
    name: string;
    bytes: number;
  }>;
}

export type ElectronMemorySource = 'electron' | 'browser';

export interface ElectronMetricValueMap {
  [key: string]: number | string | boolean | null | undefined;
}

export interface ElectronProcessMemoryInfo extends ElectronMetricValueMap {
  workingSetSize?: number | null;
  peakWorkingSetSize?: number | null;
  privateBytes?: number | null;
  sharedBytes?: number | null;
}

export interface ElectronProcessMetric {
  pid: number;
  type: string;
  name?: string;
  serviceName?: string;
  creationTime?: number;
  cpu?: ElectronMetricValueMap | null;
  memory?: ElectronMetricValueMap | null;
  sandboxed?: boolean;
  integrityLevel?: string;
}

export interface ElectronMemorySnapshot {
  supported: boolean;
  source: ElectronMemorySource;
  captured_at: number;
  process: ElectronProcessMemoryInfo | null;
  metrics: ElectronProcessMetric[];
  v8_heap?: ElectronMetricValueMap | null;
  error?: string | null;
}

export type SmartFactoryStartupEventName =
  | 'renderer.preload-start'
  | 'renderer.preload-bridge-exposed'
  | 'renderer.splash-first-paint'
  | 'renderer.index-html-inline-script'
  | 'renderer.index-boot'
  | 'renderer.index-render'
  | 'renderer.app-import-start'
  | 'renderer.app-module-evaluated'
  | 'renderer.app-import-end'
  | 'renderer.app-render-start'
  | 'renderer.polling-interval-resolved'
  | 'renderer.app-render-end'
  | 'renderer.native-surface-import-start'
  | 'renderer.native-surface-module-evaluated'
  | 'renderer.native-surface-import-end'
  | 'renderer.native-surface-render-start'
  | 'renderer.native-surface-render-end'
  | 'renderer.dashboard-ready'
  | 'renderer.dashboard-paint-fallback'
  | 'renderer.backend-health-ready'
  | 'renderer.first-data-snapshot'
  | 'renderer.first-live-data'
  | 'renderer.dashboard-operational-timeout'
  | 'renderer.dashboard-operational-ready';

export type SmartFactoryStartupEventPayload = Record<string, string | number | boolean | null | undefined>;

export interface SmartFactoryStartupEventResult {
  ok: boolean;
  reason?: string;
}

export type ElectronStartupStatus =
  | 'loading'
  | 'ready'
  | 'degraded'
  | 'timeout'
  | 'error';

export interface ElectronStartupState {
  schema_version: 'electron-startup-state-v1';
  session_id: string;
  sequence: number;
  status: ElectronStartupStatus;
  phase: string;
  message: string;
  progress: number;
  elapsed_ms: number;
  backend_health_ready: boolean;
  data_snapshot_ready: boolean;
  live_data_ready: boolean;
  data_running: boolean;
  dashboard_paint_ready: boolean;
  can_retry: boolean;
  can_continue_offline: boolean;
  can_exit: boolean;
  reason: string;
}

export interface SmartFactoryElectronBridge {
  getMemory: () => Promise<ElectronMemorySnapshot>;
  getStartupState?: () => Promise<ElectronStartupState | null>;
  onStartupStateChanged?: (
    listener: (state: ElectronStartupState) => void
  ) => (() => void);
  isShuttingDown?: () => boolean;
  onShutdownStateChanged?: (
    listener: (stopping: boolean) => void | Promise<void>
  ) => (() => void);
  retryStartup?: () => Promise<SmartFactoryStartupEventResult>;
  continueStartupOffline?: () => Promise<SmartFactoryStartupEventResult>;
  exitStartup?: () => Promise<SmartFactoryStartupEventResult>;
  testConnection?: (payload: Record<string, unknown>) => Promise<unknown>;
  recordStartupEvent: (
    name: SmartFactoryStartupEventName,
    payload?: SmartFactoryStartupEventPayload
  ) => Promise<SmartFactoryStartupEventResult>;
}

declare global {
  interface Window {
    smartFactoryElectron?: SmartFactoryElectronBridge;
  }
}

export interface FrontendMemorySnapshot {
  captured_at: number;
  support: FrontendMemorySupport;
  electron?: ElectronMemorySnapshot | null;
  top_consumers: MemoryCollectorItem[];
  growth: MemoryCollectorDeltaItem[];
  alerts: MemoryAlertItem[];
  last_refresh_at: number;
  last_export_at?: number | null;
  last_summary_at?: number | null;
  last_details_at?: number | null;
  last_export_meta_at?: number | null;
  summary_request_count?: number;
  details_request_count?: number;
  last_summary_reason?: string | null;
  refresh_error?: string | null;
  history: Array<{
    captured_at: number;
    app_bytes: number;
    heap_used_bytes?: number | null;
    heap_total_bytes?: number | null;
  }>;
}

export interface SpotPollingDiagnostics {
  in_flight: boolean;
  refresh_interval_ms: number | null;
  fetch_count: number;
  error_count: number;
  automatic_retry_count: number;
  consecutive_retry_attempt: number;
  automatic_retry_pending: boolean;
  automatic_retry_exhausted: boolean;
  next_retry_scheduled_at: number | null;
  last_failure_retryable: boolean | null;
  last_fetch_started_at: number | null;
  last_fetch_completed_at: number | null;
  last_fetch_latency_ms: number | null;
  next_fetch_scheduled_at: number | null;
  last_fetch_reason: string | null;
}

export interface FrontendErrorEntry {
  time: number;
  type: 'error' | 'unhandledrejection';
  message: string;
  detail?: string;
  stack?: string;
}

export type NotificationLevel = 'info' | 'warn' | 'error';
export type NotificationLifecycle = 'active' | 'resolved' | 'history';

export interface NotificationPushOptions {
  groupKey?: string;
  lifecycle?: NotificationLifecycle;
  detail?: string;
}

export interface NotificationItem {
  id: string;
  time: number;
  title: string;
  message: string;
  level: NotificationLevel;
  groupKey?: string;
  lifecycle?: NotificationLifecycle;
  detail?: string;
  resolvedAt?: number;
}

export interface ConfigSnapshot {
  config_path: string;
  encoding: string | null;
  config_writable?: boolean;
  restart_required: boolean;
  pending?: {
    path?: string;
    created_at?: string;
    source?: string;
    reason?: string;
  } | null;
  apply?: {
    applied?: string[];
    pending?: string[];
  };
  meta?: {
    device_id?: string | null;
    version?: string | null;
    last_sync?: string | null;
    source?: string | null;
    override_enabled?: boolean;
    override_by?: string | null;
    override_at?: string | null;
  };
  values: {
    extruder: { ip: string; port: number };
    ls_plc: { ip: string; port: number };
    spot: {
      ip: string;
      url?: string | null;
      refresh_interval: number;
      crosshair_x?: number | null;
      crosshair_y?: number | null;
      crosshair_color?: string | null;
      crosshair_thickness?: number | null;
      crosshair_size?: number | null;
      crosshair_gap?: number | null;
      widget_width?: number | null;
      widget_height?: number | null;
      focus_step?: number | null;
      focus_url?: string | null;
      actuator_ip?: string | null;
      actuator_step?: number | null;
      actuator_url?: string | null;
      focus_enabled?: boolean | null;
      image_capture?: SpotImageCaptureConfig | null;
    };
    thresholds?: {
      values?: {
        speed?: string;
        press?: string;
        spot?: string;
        temp_f?: string;
        temp_b?: string;
        billet?: string;
        billet_temp?: string;
        at_temp?: string;
        at_pre?: string;
        count?: string;
        endpos?: string;
      };
      enable?: {
        master_on?: boolean;
        speed?: boolean;
        press?: boolean;
        spot?: boolean;
        temp_f?: boolean;
        temp_b?: boolean;
        billet?: boolean;
        billet_temp?: boolean;
        at_temp?: boolean;
        at_pre?: boolean;
        count?: boolean;
        endpos?: boolean;
      };
    };
    settings: {
      logpath: string;
      snapshotpath: string;
      autosave: boolean;
      password_set: boolean;
      operator_metadata_downtime_reset_hours?: number;
    };
    system?: {
      interval_sec?: number;
      status_warn_ms?: number;
      status_offline_ms?: number;
    };
  };
}

export interface SettingsFormState {
  extruderIp: string;
  extruderPort: string;
  lsIp: string;
  lsPort: string;
  spotIp: string;
  spotRefreshInterval: string;
  spotActuatorStep: string;
  spotImageCaptureEnabled: boolean;
  spotImageCaptureMode: SpotImageCaptureMode;
  spotImageCapturePath: string;
  spotImageCaptureMinIntervalSec: string;
  spotImageCaptureMaxBytes: string;
  spotImageCaptureRetentionDays: string;
  spotImageCaptureLinkToObservation: boolean;
  thresholdMasterOn: boolean;
  thresholdSpeedEnabled: boolean;
  thresholdSpeedValue: string;
  thresholdPressEnabled: boolean;
  thresholdPressValue: string;
  thresholdSpotEnabled: boolean;
  thresholdSpotValue: string;
  thresholdTempFEnabled: boolean;
  thresholdTempFValue: string;
  thresholdTempBEnabled: boolean;
  thresholdTempBValue: string;
  thresholdBilletEnabled: boolean;
  thresholdBilletValue: string;
  thresholdBilletTempEnabled: boolean;
  thresholdBilletTempValue: string;
  thresholdAtTempEnabled: boolean;
  thresholdAtTempValue: string;
  thresholdAtPreEnabled: boolean;
  thresholdAtPreValue: string;
  thresholdCountEnabled: boolean;
  thresholdCountValue: string;
  thresholdEndPosEnabled: boolean;
  thresholdEndPosValue: string;
  logPath: string;
  snapshotPath: string;
  autoSave: boolean;
  intervalSec: string;
  operatorMetadataDowntimeResetHours: string;
  statusWarnMs: string;
  statusOfflineMs: string;
  password: string;
  passwordSet: boolean;
}

export interface ConfigApplyResult {
  applied?: string[];
  pending?: string[];
}

export interface ConfigUpdateResponse {
  ok: boolean;
  restart_required: boolean;
  apply?: ConfigApplyResult;
  meta?: any;
  config?: any;
}

export type ThresholdKey =
  | 'speed'
  | 'press'
  | 'spot'
  | 'temp_f'
  | 'temp_b'
  | 'billet'
  | 'billet_temp'
  | 'at_temp'
  | 'at_pre'
  | 'count'
  | 'endpos';

export interface ThresholdEntry {
  enabled: boolean;
  value: number | null;
}

export interface ThresholdState {
  masterOn: boolean;
  entries: Record<ThresholdKey, ThresholdEntry>;
}

export type ConnectionTargetKey = 'extruder' | 'ls_plc' | 'spot';

export interface ThresholdItem {
  key: ThresholdKey;
  label: string;
  unit: string;
  enableField: keyof SettingsFormState;
  valueField: keyof SettingsFormState;
}

export interface ConnectionTestResult {
  ok: boolean;
  latency_ms: number | null;
  message: string;
  tested_at: number;
}

export type ConnectionTestState = Partial<Record<ConnectionTargetKey, ConnectionTestResult>>;

export interface ConnectionTestResponse {
  results: Record<string, { ok: boolean; latency_ms?: number; message?: string }>;
}

export interface PathHealthResult {
  status: 'OK' | 'WARN' | 'ERROR' | 'UNKNOWN';
  exists: boolean;
  writable: boolean;
  is_dir: boolean;
  is_network: boolean;
  latency_ms: number | null;
  message: string;
  checked_at: number;
}

export type PathHealthState = Partial<Record<'log' | 'snapshot', PathHealthResult>>;

export interface LayoutEntry {
  x: number;
  y: number;
  width: number;
  height: number;
  type?: WidgetType;
  title?: string;
  properties?: any;
}

export type LayoutMap = Record<string, LayoutEntry>;

export interface LayoutSnapshot {
  layout: LayoutMap;
  cols?: string | number | null;
  version?: string | null;
  updated_at?: string | null;
}

export interface LayoutSlotSummary {
  id: string;
  name: string;
  updated_at?: string | null;
  cols?: string | number | null;
}

export interface LayoutSlotsResponse {
  active_id?: string | null;
  slots: LayoutSlotSummary[];
}

