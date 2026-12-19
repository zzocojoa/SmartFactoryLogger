import { useMemo } from 'react';
import type { SpotImageResponseMetadata } from '../../FacilityData/api/spotService.types';
import type {
  HealthSnapshot,
  HealthReceiptTiming,
  StatsSnapshot,
  SpotConfig,
  CommChannelMetrics,
  SettingsFormState,
  StorageDestinationStatus,
} from '../../../shared/types';
import { CommBadge, SpotStatusDetail, buildCommBadge, buildSpotStatusBadges, getCameraStatus } from '../../../shared/utils/commBadge';
import {
  calcRecoverySec,
  formatOptionalNumber,
  formatOptionalSeconds,
  formatTime,
  formatTimeFromSec,
} from '../../../shared/utils/formatters';
import * as LOGIC from '../../../shared/constants/logic';

const {
  STATUS_WARN_MS,
  STATUS_OFFLINE_MS,
  STATUS_ERROR_RATE_WARN,
  STATUS_P95_WARN_MS,
  STATUS_RECENT_ERROR_MS,
} = LOGIC;

/* ─── Types ────────────────────────────────────────────────── */

export interface StatusPanelInput {
  health: HealthSnapshot | null;
  healthReceipt?: HealthReceiptTiming | null;
  stats: StatsSnapshot | null;
  nowTick: number;
  lastDataAt: number | null;
  connected: boolean;
  dataPollingDegraded: boolean;
  dataPollingIntervalMs: number;
  dataPollingFailureCount: number;
  healthPollingDegraded: boolean;
  healthPollingIntervalMs: number;
  healthPollingFailureCount: number;
  statsPollingDegraded: boolean;
  statsPollingIntervalMs: number;
  statsPollingFailureCount: number;
  spotConfig: SpotConfig | null;
  spotImageUrl: string;
  spotImageLoading: boolean;
  spotImageError: string | null;
  spotLastSuccessAt: number | null;
  spotImageMetadata: SpotImageResponseMetadata | null;
  settingsBaseline: SettingsFormState | null;
}

export type StatusPanelSource = Omit<
  StatusPanelInput,
  | 'nowTick'
  | 'lastDataAt'
  | 'connected'
  | 'dataPollingDegraded'
  | 'dataPollingIntervalMs'
  | 'dataPollingFailureCount'
>;

type StorageNotice = { label: string; detail: string; severity: 'warn' | 'error' };

export interface StatusPanelOutput {
  // Status badge
  statusLabel: string;
  statusClass: string;
  statusTitle: string;

  // Text values for header
  lastUpdateText: string;
  avgLatencyText: string;
  errorCountText: string;
  errorQueueText: string;
  errorQueueTitle: string;
  latencyText: string;
  ageText: string;

  // Comm badges (for header)
  commSnapshot: any;
  commBadges: CommBadge[];
  spotTemperatureBadge: CommBadge;
  spotStatusDetails: SpotStatusDetail[];
  storageNotice: StorageNotice | null;
  commDetail: any;
  commSummaryItems: any[];

  // Window stats
  statsWindow: any;
  windowErrorRate: number | null;
  hasWindowIssue: boolean;
  windowP95Text: string;

  // Error queue
  errorQueueSize: number | null;
  lastErrorAt: number | null;

  // Camera
  cameraStatus: { type: string; title: string; detail?: string } | null;
}

type CommSeverity = 'idle' | 'ok' | 'warn' | 'error';

const resolveStorageNotice = (health: HealthSnapshot | null, refreshDelayed: boolean): StorageNotice | null => {
  if (!health) return null;
  const storage = health.storage_persistence;
  const notice = (label: string, detail: string, severity: StorageNotice['severity'] = 'warn'): StorageNotice => ({
    label,
    detail: refreshDelayed ? `마지막으로 받은 상태입니다. ${detail}` : detail,
    severity,
  });
  if (storage) {
    const destinations = storage.destinations;
    const hasOutput = (state: keyof NonNullable<StorageDestinationStatus['output_states']>['counts']) =>
      destinations.some(destination => (destination.output_states?.counts[state] ?? 0) > 0);
    if (storage.image_manual_recovery_required || destinations.some(destination => destination.manual_recovery_required)) {
      return notice('저장 복구 필요', '자동 복구로 처리할 수 없는 기록이 있습니다.', 'error');
    }
    if (hasOutput('FAILED')) {
      return notice('저장 실패 감지', '저장하지 못한 기록이 있습니다.', 'error');
    }
    if (storage.current_storage_availability === 'blocked') {
      return notice('저장 경로 사용 불가', '사용할 수 없는 저장 경로가 있습니다.', 'error');
    }
    if (storage.pressure_state === 'PERSISTENCE_BLOCKED' && storage.sample_age_seconds !== null) {
      return notice('저장 작업 제한', '저장 대기 작업을 보호하기 위해 일부 요청을 제한하고 있습니다.');
    }
    if (hasOutput('UNCERTAIN') || destinations.some(destination => destination.output_states?.counts_reconciled === false)) {
      return notice('저장 결과 확인 필요', '일부 기록의 저장 결과를 확인해야 합니다.');
    }
    if ((storage.pending_recovery ?? 0) > 0 || hasOutput('RECOVERY_PENDING')) {
      return notice('저장 복구 대기', '복구가 필요한 기록이 남아 있습니다.');
    }
    if (hasOutput('DATA_WRITTEN_EVIDENCE_PENDING')) {
      return notice('저장 확인 대기', '파일은 기록됐고 저장을 확인하는 기록은 아직 작성되지 않았습니다.');
    }
    if (storage.image_manifest_pending) {
      return notice('저장 확인 대기', '이미지 원장 준비 또는 저장 확인 중입니다.');
    }
    if (storage.pressure_state === 'PRESSURED') {
      return notice('저장 부하 높음', '저장 대기량이나 처리 시간이 제한에 가까워졌습니다.');
    }
    if (storage.historical_integrity?.status === 'FAILURE_OBSERVED') {
      return notice('이전 저장 실패 기록', '이번 앱 실행에서 저장 관련 오류가 기록됐습니다.');
    }
  }
  if (refreshDelayed || storage?.current_storage_availability !== 'available' || storage.sample_age_seconds === null) {
    return {label: '저장 상태 미확인', detail: '현재 저장 상태를 확인할 수 없습니다.', severity: 'warn'};
  }
  return null;
};

const parseStatusThresholdMs = (
  value: string | null | undefined,
  fallbackMs: number
): number => {
  if (!value) {
    return fallbackMs;
  }
  const parsed = parseInt(value, 10);
  return Number.isFinite(parsed) ? parsed : fallbackMs;
};

const resolveEffectiveAgeMs = (
  ageMs: number | null,
  healthAgeMs: number | null,
  driverSnapshotAgeSec: number | null | undefined
): number | null => {
  if (driverSnapshotAgeSec !== null && driverSnapshotAgeSec !== undefined) {
    return Math.max(0, driverSnapshotAgeSec * 1000);
  }
  if (healthAgeMs !== null && ageMs !== null) {
    return Math.min(healthAgeMs, ageMs);
  }
  return healthAgeMs ?? ageMs;
};

const resolveCommSeverity = (
  health: HealthSnapshot | null,
  nowTick: number
): CommSeverity => {
  const comm = health?.comm;
  if (!comm) {
    return 'idle';
  }

  const states = [
    buildCommBadge('EX', comm.extruder, nowTick).state,
    buildCommBadge('LS', comm.ls_plc, nowTick).state,
  ];
  if (states.includes('error')) {
    return 'error';
  }
  if (states.includes('warn')) {
    return 'warn';
  }
  return 'ok';
};

const buildDegradedPollingText = (
  dataPollingDegraded: boolean,
  dataPollingIntervalMs: number,
  dataPollingFailureCount: number,
  healthPollingDegraded: boolean,
  healthPollingIntervalMs: number,
  healthPollingFailureCount: number,
  statsPollingDegraded: boolean,
  statsPollingIntervalMs: number,
  statsPollingFailureCount: number
): string => {
  const degradedPollingParts: string[] = [];
  if (dataPollingDegraded) {
    degradedPollingParts.push(`data ${dataPollingIntervalMs}ms x${dataPollingFailureCount}`);
  }
  if (healthPollingDegraded) {
    degradedPollingParts.push(`health ${healthPollingIntervalMs}ms x${healthPollingFailureCount}`);
  }
  if (statsPollingDegraded) {
    degradedPollingParts.push(`stats ${statsPollingIntervalMs}ms x${statsPollingFailureCount}`);
  }
  return degradedPollingParts.length
    ? `Polling ${degradedPollingParts.join(', ')}`
    : 'Polling normal';
};

/* ─── Hook ─────────────────────────────────────────────────── */

export function useStatusPanel(input: StatusPanelInput): StatusPanelOutput {
  const {
    health,
    healthReceipt,
    stats,
    nowTick,
    lastDataAt,
    connected,
    dataPollingDegraded,
    dataPollingIntervalMs,
    dataPollingFailureCount,
    healthPollingDegraded,
    healthPollingIntervalMs,
    healthPollingFailureCount,
    statsPollingDegraded,
    statsPollingIntervalMs,
    statsPollingFailureCount,
    spotConfig,
    spotImageUrl,
    spotImageLoading,
    spotImageError,
    spotLastSuccessAt,
    spotImageMetadata,
    settingsBaseline,
  } = input;

  // --- Age & timing ---
  const ageMs = lastDataAt ? Math.max(0, nowTick - lastDataAt) : null;
  const lastUpdateMs = health?.last_update ? health.last_update * 1000 : null;
  const healthAgeMs = lastUpdateMs ? Math.max(0, nowTick - lastUpdateMs) : null;
  const effectiveAgeMs = resolveEffectiveAgeMs(ageMs, healthAgeMs, health?.driver_snapshot_age_sec);
  const dynWarnMs = parseStatusThresholdMs(settingsBaseline?.statusWarnMs, STATUS_WARN_MS);
  const dynOfflineMs = parseStatusThresholdMs(settingsBaseline?.statusOfflineMs, STATUS_OFFLINE_MS);

  // --- Window stats ---
  const statsWindow = stats?.window;
  const windowRequestCount = statsWindow?.request_count ?? 0;
  const windowErrorRate = statsWindow?.error_rate ?? null;
  const windowErrorCount = statsWindow?.http_error_count ?? statsWindow?.error_count ?? null;
  const windowP95 = statsWindow?.p95_latency_ms ?? null;
  const errorQueueSize = stats?.errors?.queue_size ?? null;
  const lastErrorAt = stats?.errors?.last_error_at ?? null;
  const sourceCounts = stats?.errors?.source_counts ?? {};
  const lastErrorAgeMs = lastErrorAt ? Math.max(0, nowTick - lastErrorAt * 1000) : null;
  const hasRecentError =
    lastErrorAgeMs !== null && lastErrorAgeMs <= STATUS_RECENT_ERROR_MS;
  const hasWindowIssue =
    windowRequestCount >= 5 &&
    ((windowErrorRate !== null && windowErrorRate >= STATUS_ERROR_RATE_WARN) ||
      (windowP95 !== null && windowP95 >= STATUS_P95_WARN_MS) ||
      (windowErrorCount !== null && windowErrorCount >= 3));

  // --- Comm severity ---
  const commSeverity = resolveCommSeverity(health, nowTick);

  // --- Status label & class ---
  let statusLabel = 'Offline';
  let statusClass = 'status-offline';
  if (effectiveAgeMs !== null) {
    if (effectiveAgeMs <= dynWarnMs) {
      statusLabel = 'Running';
      statusClass = 'status-ok';
    } else if (effectiveAgeMs <= dynOfflineMs) {
      statusLabel = 'Warning';
      statusClass = 'status-warn';
    }
  } else if (connected) {
    statusLabel = 'Running';
    statusClass = 'status-ok';
  }
  if (health && (!health.running || !health.thread_alive)) {
    statusLabel = 'Offline';
    statusClass = 'status-offline';
  } else if (health && !health.driver_connected && statusLabel === 'Running') {
    statusLabel = 'Warning';
    statusClass = 'status-warn';
  } else if (statusLabel === 'Running') {
    if (commSeverity === 'error' || commSeverity === 'warn' || hasWindowIssue || hasRecentError) {
      statusLabel = 'Warning';
      statusClass = 'status-warn';
    }
  }

  // --- Text values ---
  const latencyMs = stats?.last?.latency_ms ?? null;
  const latencyText = latencyMs === null ? '--' : `${latencyMs}ms`;
  const ageText = ageMs === null ? '--' : `${Math.round(ageMs)}ms`;
  const avgLatencyText =
    stats?.avg_latency_ms === null || stats?.avg_latency_ms === undefined
      ? '--'
      : `${Math.round(stats.avg_latency_ms)}ms`;
  const windowHttpErrorCount = statsWindow?.http_error_count ?? statsWindow?.error_count ?? null;
  const errorCountText = windowHttpErrorCount === null || windowHttpErrorCount === undefined
    ? '--'
    : `${windowHttpErrorCount}`;
  const windowP95Text = windowP95 === null || windowP95 === undefined ? '--' : `${Math.round(windowP95)}ms`;
  const errorQueueText = errorQueueSize === null ? '--' : `${errorQueueSize}`;
  const lastUpdateText = lastUpdateMs ? formatTime(lastUpdateMs) : '--:--:--';
  const sourceSummaryText = Object.entries(sourceCounts).length
    ? Object.entries(sourceCounts)
        .map(([source, count]) => `${source} ${count}`)
        .join(', ')
    : '--';
  const degradedPollingText = buildDegradedPollingText(
    dataPollingDegraded,
    dataPollingIntervalMs,
    dataPollingFailureCount,
    healthPollingDegraded,
    healthPollingIntervalMs,
    healthPollingFailureCount,
    statsPollingDegraded,
    statsPollingIntervalMs,
    statsPollingFailureCount
  );
  const windowSummaryText = statsWindow
    ? `Win ${statsWindow.window_sec}s req ${statsWindow.request_count}, err ${windowHttpErrorCount ?? '--'}, 4xx ${statsWindow.http_4xx_count ?? '--'}, 5xx ${statsWindow.http_5xx_count ?? '--'}, p95 ${windowP95Text}`
    : 'Win --';
  const errorSummaryText = lastErrorAt
    ? `ErrQ ${errorQueueText}, last ${formatTimeFromSec(lastErrorAt)}, src ${sourceSummaryText}`
    : `ErrQ ${errorQueueText}, src ${sourceSummaryText}`;
  const errorQueueTitle = `Queue ${errorQueueText} | Sources ${sourceSummaryText}`;
  const statusTitle = health
    ? `Mode ${health.mode} | Driver ${health.driver_connected ? 'OK' : 'Down'} | Thread ${health.thread_alive ? 'Alive' : 'Stopped'} | Last ${lastUpdateText} | Avg ${avgLatencyText} | Errors ${errorCountText} | Latency ${latencyText} | Age ${ageText} | ${windowSummaryText} | ${errorSummaryText} | ${degradedPollingText}`
    : `Last ${lastUpdateText} | Avg ${avgLatencyText} | Errors ${errorCountText} | Latency ${latencyText} | Age ${ageText} | ${windowSummaryText} | ${errorSummaryText} | ${degradedPollingText}`;

  // --- Comm badges ---
  const commSnapshot = health?.comm;
  const refreshMs = spotConfig ? spotConfig.refresh_interval * 1000 : null;
  const { commBadge: spotCommBadge, temperatureBadge: spotTemperatureBadge, details: spotStatusDetails } = buildSpotStatusBadges({
    observation: health?.spot_temperature,
    metrics: commSnapshot?.spot,
    receipt: healthReceipt,
    monotonicNowMs: performance.now(),
    refreshMs,
    apiDegraded: healthPollingDegraded,
  });
  const commBadges = useMemo(() => {
    const comm = commSnapshot;
    if (!comm && !health) return [];
    return [
      buildCommBadge('EX', comm?.extruder, nowTick),
      buildCommBadge('LS', comm?.ls_plc, nowTick),
      spotCommBadge,
    ];
  }, [commSnapshot, health, nowTick, spotCommBadge]);

  const commDetail = useMemo(() => {
    return {
      extruder: {
        metrics: commSnapshot?.extruder,
        badge: buildCommBadge('EX', commSnapshot?.extruder, nowTick),
      },
      ls_plc: {
        metrics: commSnapshot?.ls_plc,
        badge: buildCommBadge('LS', commSnapshot?.ls_plc, nowTick),
      },
      spot: {
        metrics: commSnapshot?.spot,
        badge: spotCommBadge,
        refreshMs,
      },
    };
  }, [commSnapshot, nowTick, refreshMs, spotCommBadge]);

  const commSummaryItems = useMemo(() => {
    const list = [
      { label: 'Extruder', metrics: commDetail.extruder.metrics, badge: commDetail.extruder.badge },
      { label: 'LS PLC', metrics: commDetail.ls_plc.metrics, badge: commDetail.ls_plc.badge },
      { label: 'SPOT', metrics: commDetail.spot.metrics, badge: commDetail.spot.badge },
    ];
    return list.map((item) => {
      const recoverySec = calcRecoverySec(item.metrics);
      const channelMetrics =
        item.metrics && 'backoff_sec' in item.metrics ? (item.metrics as CommChannelMetrics) : undefined;
      return {
        ...item,
        lastError: formatTimeFromSec(item.metrics?.last_error_time ?? null),
        lastOk: formatTimeFromSec(item.metrics?.last_success_time ?? null),
        recovery: formatOptionalSeconds(recoverySec),
        recoveryCount: formatOptionalNumber(channelMetrics?.recovery_count),
        totalDowntime: formatOptionalSeconds(channelMetrics?.total_downtime_sec ?? null),
        currentDowntime: formatOptionalSeconds(channelMetrics?.current_downtime_sec ?? null),
        lastDisconnect: formatTimeFromSec(channelMetrics?.last_disconnect_time ?? null),
        lastRecoveryAt: formatTimeFromSec(channelMetrics?.last_recovery_at ?? null),
      };
    });
  }, [commDetail]);

  // --- Camera status ---
  const cameraStatus = getCameraStatus({
    spotConfig,
    spotImageUrl,
    spotImageLoading,
    spotImageError,
    spotLastSuccessAt,
    spotImageMetadata,
  });

  return {
    statusLabel,
    statusClass,
    statusTitle,
    lastUpdateText,
    avgLatencyText,
    errorCountText,
    errorQueueText,
    errorQueueTitle,
    latencyText,
    ageText,
    commSnapshot,
    commBadges,
    spotTemperatureBadge,
    spotStatusDetails,
    storageNotice: resolveStorageNotice(health, healthPollingDegraded || healthPollingFailureCount > 0),
    commDetail,
    commSummaryItems,
    statsWindow,
    windowErrorRate,
    hasWindowIssue,
    windowP95Text,
    errorQueueSize,
    lastErrorAt,
    cameraStatus,
  };
}
