import { useCallback, useEffect, useRef, useState } from 'react';
import type { SpotConfig, SpotPollingDiagnostics } from '../../../shared/types';
import { useDashboardStore } from '../../../store/useDashboardStore';
import type { SpotImageResponseMetadata } from '../api/spotService.types';
import {
  controlSpotAction,
  controlSpotActuator,
  controlSpotFocus,
  fetchSpotConfig,
  fetchSpotImageResponse,
} from './useSpotViewModel.service';
import {
  resolveSpotImageErrorMessage,
  resolveSpotImageLoadErrorMessage,
  resolveSpotImageResponseMetadata,
  resolveSpotImageSuccessAt,
  type SpotImageErrorDetail,
} from './useSpotViewModel.selectors';
import { useSpotViewModelEffects } from './useSpotViewModelEffects';
import type { SpotFocusResponse } from '../../../shared/api/transport/spotService.transport';
import {
  SpotImagePayloadValidationError,
  buildSpotImageValidationLog,
  isSpotImagePayloadRejectionCode,
  toPayloadRejectionValidationCode,
  validateSpotImagePayload,
} from '../utils/spotImagePayloadValidation.pure';
import {
  getNextSpotImageRetryDelayMs,
  isSpotImageFailureRetryable,
} from '../utils/spotImageRecoveryPolicy.pure';
import { resolveSpotOperatorImageRefreshIntervalMs } from '../utils/spotImageRefreshPolicy.pure';
import type { UseSpotViewModel } from './useSpotViewModel.types';

interface SpotImageState {
  imageUrl: string;
  imageError: string | null;
  lastSuccessAt: number | null;
  metadata: SpotImageResponseMetadata | null;
}

const areSpotConfigsEqual = (first: SpotConfig, second: SpotConfig): boolean => {
  return (
    first.image_url === second.image_url &&
    first.snapshot_image_url === second.snapshot_image_url &&
    first.image_refresh_interval === second.image_refresh_interval &&
    first.refresh_interval === second.refresh_interval &&
    first.crosshair_x === second.crosshair_x &&
    first.crosshair_y === second.crosshair_y &&
    first.crosshair_color === second.crosshair_color &&
    first.crosshair_thickness === second.crosshair_thickness &&
    first.crosshair_size === second.crosshair_size &&
    first.crosshair_gap === second.crosshair_gap &&
    first.widget_width === second.widget_width &&
    first.widget_height === second.widget_height &&
    first.focus_step === second.focus_step &&
    first.actuator_step === second.actuator_step &&
    first.focus_enabled === second.focus_enabled
  );
};

type SpotPollingDiagnosticsWithImage = SpotPollingDiagnostics & {
  last_image_status: string | null;
  last_image_source: string | null;
  last_image_latency_ms: number | null;
};

class SpotImageRequestError extends Error {
  readonly retryable: boolean;

  constructor(message: string, retryable: boolean) {
    super(message);
    this.name = 'SpotImageRequestError';
    this.retryable = retryable;
  }
}

const resolveSpotImageErrorDetail = async (response: Response): Promise<SpotImageErrorDetail | null> => {
  try {
    const payload: unknown = await response.json();
    if (!payload || typeof payload !== 'object') {
      return null;
    }
    const candidate = 'detail' in payload ? (payload as { detail?: unknown }).detail : payload;
    if (!candidate || typeof candidate !== 'object') {
      return null;
    }
    return candidate as SpotImageErrorDetail;
  } catch {
    return null;
  }
};

const INITIAL_SPOT_DIAGNOSTICS: SpotPollingDiagnosticsWithImage = {
  in_flight: false,
  refresh_interval_ms: null,
  fetch_count: 0,
  error_count: 0,
  automatic_retry_count: 0,
  consecutive_retry_attempt: 0,
  automatic_retry_pending: false,
  automatic_retry_exhausted: false,
  next_retry_scheduled_at: null,
  last_failure_retryable: null,
  last_fetch_started_at: null,
  last_fetch_completed_at: null,
  last_fetch_latency_ms: null,
  next_fetch_scheduled_at: null,
  last_fetch_reason: null,
  last_image_status: null,
  last_image_source: null,
  last_image_latency_ms: null,
};

const resolveSpotControlErrorMessage = (error: unknown, fallbackMessage: string): string => {
  if (error instanceof Error && error.message.trim()) {
    return error.message;
  }
  return fallbackMessage;
};

const isNoMovementFocusStatus = (status: string): boolean => {
  const normalizedStatus = status.trim().toLowerCase();
  return (
    normalizedStatus === 'noop' ||
    normalizedStatus === 'no-op' ||
    normalizedStatus === 'limit' ||
    normalizedStatus === 'limited' ||
    normalizedStatus === 'unchanged' ||
    normalizedStatus.includes('limit')
  );
};

const isNoMovementFocusMessage = (message: string | undefined): boolean => {
  if (!message) {
    return false;
  }
  const normalizedMessage = message.trim().toLowerCase();
  return (
    normalizedMessage.includes('limit') ||
    normalizedMessage.includes('no-op') ||
    normalizedMessage.includes('noop') ||
    normalizedMessage.includes('unchanged') ||
    normalizedMessage.includes('clamp')
  );
};

const buildSpotFocusResponseContext = (steps: number, response: SpotFocusResponse): string => {
  const values = [
    `requested_steps=${steps}`,
    `status=${response.status}`,
    response.request_steps === undefined ? null : `response_steps=${response.request_steps}`,
    response.focus_step === undefined ? null : `focus_step=${response.focus_step}`,
    response.current === undefined ? null : `current=${response.current}`,
    response.new === undefined ? null : `new=${response.new}`,
    response.message?.trim() ? `message=${response.message.trim()}` : null,
  ];
  return values.filter((value): value is string => value !== null).join('; ');
};

const resolveSpotFocusResponseMessage = (steps: number, response: SpotFocusResponse): string | null => {
  const normalizedStatus = response.status.trim().toLowerCase();
  const hasNoPositionChange =
    response.current !== undefined &&
    response.new !== undefined &&
    response.current === response.new;
  const hasNoMovementStatus = isNoMovementFocusStatus(response.status);
  const hasNoMovementMessage = isNoMovementFocusMessage(response.message);
  const responseContext = buildSpotFocusResponseContext(steps, response);

  if (normalizedStatus !== 'ok' && normalizedStatus !== 'success') {
    return `SPOT focus response was not successful; ${responseContext}`;
  }
  if (hasNoPositionChange || hasNoMovementStatus || hasNoMovementMessage) {
    return `SPOT focus did not move; ${responseContext}`;
  }
  return null;
};

export const useSpotViewModel = (): UseSpotViewModel => {
  const [config, setConfig] = useState<SpotConfig | null>(null);
  const [imageUrl, setImageUrl] = useState<string>('');
  const [imageError, setImageError] = useState<string | null>(null);
  const [imageLoading, setImageLoading] = useState(false);
  const [lastSuccessAt, setLastSuccessAt] = useState<number | null>(null);
  const [metadata, setMetadata] = useState<SpotImageResponseMetadata | null>(null);
  const [focusBusy, setFocusBusy] = useState(false);
  const [diagnostics, setDiagnostics] = useState<SpotPollingDiagnosticsWithImage>(INITIAL_SPOT_DIAGNOSTICS);

  const hasImageRef = useRef(false);
  const prevUrlRef = useRef<string | null>(null);
  const pendingImageUrlRef = useRef<string | null>(null);
  const pendingReceiptRef = useRef<string | undefined>(undefined);
  const loadedReceiptRef = useRef<string | undefined>(undefined);
  const pendingPreviousImageStateRef = useRef<SpotImageState | null>(null);
  const inFlightRef = useRef(false);
  const shutdownRef = useRef(false);
  const imageDrainWaitersRef = useRef<Array<() => void>>([]);
  const automaticRetryAttemptRef = useRef(0);
  const automaticRetryTimerRef = useRef<number | null>(null);
  const normalRefreshTimerRef = useRef<number | null>(null);
  const storagePressureTimerRef = useRef<number | null>(null);
  const runSpotFetchRef = useRef<(reason: string) => Promise<void>>(async () => undefined);
  const configRef = useRef<SpotConfig | null>(null);
  const imageRequestGenerationRef = useRef(0);
  const imageStateRef = useRef<SpotImageState>({
    imageUrl: '',
    imageError: null,
    lastSuccessAt: null,
    metadata: null,
  });

  const setDashboardSpotConfig = useDashboardStore((state) => state.setSpotConfig);
  const setDashboardSpotImageState = useDashboardStore((state) => state.setSpotImageState);
  const setDashboardSpotControlError = useDashboardStore((state) => state.setSpotControlError);

  configRef.current = config;

  const syncDashboardSpotImageState = useCallback(
    (
      nextImageUrl: string,
      nextLoading: boolean,
      nextImageError: string | null,
      nextLastSuccessAt: number | null,
      nextMetadata: SpotImageResponseMetadata | null
    ) => {
      setDashboardSpotImageState(nextImageUrl, nextLoading, nextImageError, nextLastSuccessAt, nextMetadata);
    },
    [setDashboardSpotImageState]
  );

  const cancelPendingImageRetry = useCallback((): void => {
    if (automaticRetryTimerRef.current !== null) {
      window.clearTimeout(automaticRetryTimerRef.current);
      automaticRetryTimerRef.current = null;
    }
    setDiagnostics((prev) => (
      !prev.automatic_retry_pending && prev.next_retry_scheduled_at === null
        ? prev
        : {
            ...prev,
            automatic_retry_pending: false,
            next_retry_scheduled_at: null,
          }
    ));
  }, []);

  const cancelNormalImageRefresh = useCallback((): void => {
    if (normalRefreshTimerRef.current !== null) {
      window.clearTimeout(normalRefreshTimerRef.current);
      normalRefreshTimerRef.current = null;
    }
    setDiagnostics((prev) => (
      prev.next_fetch_scheduled_at === null
        ? prev
        : { ...prev, next_fetch_scheduled_at: null }
    ));
  }, []);

  const cancelStoragePressureRecheck = useCallback((): void => {
    if (storagePressureTimerRef.current !== null) {
      window.clearTimeout(storagePressureTimerRef.current);
      storagePressureTimerRef.current = null;
    }
  }, []);

  const scheduleStoragePressureRecheck = useCallback((responseMetadata: SpotImageResponseMetadata): void => {
    cancelStoragePressureRecheck();
    cancelNormalImageRefresh();
    cancelPendingImageRetry();
    const currentConfig = configRef.current;
    if (
      shutdownRef.current || window.smartFactoryElectron?.isShuttingDown?.() ||
      !currentConfig?.image_url || document.visibilityState === 'hidden'
    ) return;
    const fallbackSec = Math.ceil(Math.max(1, resolveSpotOperatorImageRefreshIntervalMs(
      currentConfig.image_refresh_interval, currentConfig.refresh_interval
    ) / 1000));
    const delayMs = (responseMetadata.retry_after_sec ?? fallbackSec) * 1000;
    const deadline = performance.now() + delayMs;
    const recheckWhenDue = (): void => {
      storagePressureTimerRef.current = null;
      if (shutdownRef.current || window.smartFactoryElectron?.isShuttingDown?.() ||
        document.visibilityState === 'hidden') return;
      const remaining = deadline - performance.now();
      if (remaining > 0) {
        // Browser timers use a signed 32-bit delay; never overflow into a busy retry loop.
        storagePressureTimerRef.current = window.setTimeout(recheckWhenDue, Math.min(remaining, 2147483647));
        return;
      }
      void runSpotFetchRef.current('storage-pressure-recheck');
    };
    recheckWhenDue();
  }, [cancelNormalImageRefresh, cancelPendingImageRetry, cancelStoragePressureRecheck]);

  const scheduleNormalImageRefresh = useCallback((): void => {
    cancelNormalImageRefresh();
    const currentConfig = configRef.current;
    if (
      shutdownRef.current || window.smartFactoryElectron?.isShuttingDown?.() ||
      !currentConfig?.image_url ||
      automaticRetryTimerRef.current !== null ||
      storagePressureTimerRef.current !== null ||
      (typeof document !== 'undefined' && document.visibilityState === 'hidden')
    ) {
      return;
    }

    const intervalMs = resolveSpotOperatorImageRefreshIntervalMs(
      currentConfig.image_refresh_interval,
      currentConfig.refresh_interval
    );
    const scheduledAt = Date.now() + intervalMs;
    normalRefreshTimerRef.current = window.setTimeout(() => {
      normalRefreshTimerRef.current = null;
      setDiagnostics((prev) => ({
        ...prev,
        next_fetch_scheduled_at: null,
      }));
      void runSpotFetchRef.current('scheduled');
    }, intervalMs);
    setDiagnostics((prev) => ({
      ...prev,
      refresh_interval_ms: intervalMs,
      next_fetch_scheduled_at: scheduledAt,
    }));
  }, [cancelNormalImageRefresh]);

  const resetImageRecovery = useCallback((): void => {
    cancelPendingImageRetry();
    automaticRetryAttemptRef.current = 0;
    setDiagnostics((prev) => ({
      ...prev,
      consecutive_retry_attempt: 0,
      automatic_retry_pending: false,
      automatic_retry_exhausted: false,
      next_retry_scheduled_at: null,
      last_failure_retryable: null,
    }));
  }, [cancelPendingImageRetry]);

  const scheduleAutomaticImageRetry = useCallback((): void => {
    if (shutdownRef.current || window.smartFactoryElectron?.isShuttingDown?.() ||
      document.visibilityState === 'hidden' || automaticRetryTimerRef.current !== null) {
      return;
    }
    cancelNormalImageRefresh();

    const delayMs = getNextSpotImageRetryDelayMs(automaticRetryAttemptRef.current);
    if (delayMs === null) {
      setDiagnostics((prev) => ({
        ...prev,
        automatic_retry_pending: false,
        automatic_retry_exhausted: true,
        next_retry_scheduled_at: null,
        last_failure_retryable: true,
      }));
      return;
    }

    automaticRetryAttemptRef.current += 1;
    const scheduledAt = Date.now() + delayMs;
    automaticRetryTimerRef.current = window.setTimeout(() => {
      automaticRetryTimerRef.current = null;
      setDiagnostics((prev) => ({
        ...prev,
        automatic_retry_pending: false,
        next_retry_scheduled_at: null,
      }));
      void runSpotFetchRef.current('automatic-retry');
    }, delayMs);
    setDiagnostics((prev) => ({
      ...prev,
      automatic_retry_count: prev.automatic_retry_count + 1,
      consecutive_retry_attempt: automaticRetryAttemptRef.current,
      automatic_retry_pending: true,
      automatic_retry_exhausted: false,
      next_retry_scheduled_at: scheduledAt,
      last_failure_retryable: true,
    }));
  }, [cancelNormalImageRefresh]);

  const applySpotConfig = useCallback(
    (nextConfig: SpotConfig): void => {
      const previousConfig = configRef.current;
      if (previousConfig && areSpotConfigsEqual(previousConfig, nextConfig)) {
        return;
      }
      const pendingPressure = storagePressureTimerRef.current !== null ? imageStateRef.current.metadata : null;
      if (previousConfig?.image_url !== nextConfig.image_url) {
        imageRequestGenerationRef.current += 1;
        pendingReceiptRef.current = loadedReceiptRef.current = undefined;
        cancelNormalImageRefresh();
        cancelStoragePressureRecheck();
        resetImageRecovery();
        if (previousConfig) {
          const urls = new Set([prevUrlRef.current, pendingImageUrlRef.current,
            pendingPreviousImageStateRef.current?.imageUrl]);
          urls.forEach((url) => { if (url) URL.revokeObjectURL(url); });
          prevUrlRef.current = null;
          pendingImageUrlRef.current = null;
          pendingPreviousImageStateRef.current = null;
          hasImageRef.current = false;
          imageStateRef.current = { imageUrl: '', imageError: null, lastSuccessAt: null, metadata: null };
          setImageUrl('');
          setImageError(null);
          setLastSuccessAt(null);
          setMetadata(null);
          syncDashboardSpotImageState('', false, null, null, null);
        }
      } else if (
        previousConfig?.image_refresh_interval !== nextConfig.image_refresh_interval ||
        previousConfig?.refresh_interval !== nextConfig.refresh_interval
      ) {
        cancelNormalImageRefresh();
        cancelStoragePressureRecheck();
      }
      configRef.current = nextConfig;
      setConfig(nextConfig);
      setDashboardSpotConfig(nextConfig);
      setDiagnostics((prev) => ({
        ...prev,
        refresh_interval_ms: resolveSpotOperatorImageRefreshIntervalMs(
          nextConfig.image_refresh_interval,
          nextConfig.refresh_interval
        ),
        next_fetch_scheduled_at: null,
      }));
      if (previousConfig?.image_url === nextConfig.image_url && pendingPressure &&
        (previousConfig.image_refresh_interval !== nextConfig.image_refresh_interval ||
          previousConfig.refresh_interval !== nextConfig.refresh_interval)) {
        scheduleStoragePressureRecheck(pendingPressure);
      }
      if (
        previousConfig?.image_url === nextConfig.image_url &&
        (
          previousConfig.image_refresh_interval !== nextConfig.image_refresh_interval ||
          previousConfig.refresh_interval !== nextConfig.refresh_interval
        ) &&
        hasImageRef.current &&
        !inFlightRef.current &&
        automaticRetryTimerRef.current === null
      ) {
        scheduleNormalImageRefresh();
      }
    },
    [
      cancelNormalImageRefresh,
      cancelStoragePressureRecheck,
      resetImageRecovery,
      scheduleNormalImageRefresh,
      scheduleStoragePressureRecheck,
      setDashboardSpotConfig,
      syncDashboardSpotImageState,
    ]
  );

  const loadConfig = useCallback(async (): Promise<SpotConfig | null> => {
    try {
      return await fetchSpotConfig();
    } catch (error) {
      console.error('Failed to load spot config', error);
      return null;
    }
  }, []);

  const refreshConfig = useCallback(async (): Promise<void> => {
    const nextConfig = await loadConfig();
    if (!nextConfig) {
      return;
    }
    applySpotConfig(nextConfig);
  }, [applySpotConfig, loadConfig]);

  const publishImageFailure = useCallback(
    (
      nextImageError: string,
      nextMetadata: SpotImageResponseMetadata | null,
      retryable: boolean
    ): void => {
      cancelStoragePressureRecheck();
      const nextImageState = {
        ...imageStateRef.current,
        imageError: nextImageError,
        metadata: nextMetadata ?? imageStateRef.current.metadata,
      };
      imageStateRef.current = nextImageState;
      setImageError(nextImageError);
      setMetadata(nextImageState.metadata);
      syncDashboardSpotImageState(
        nextImageState.imageUrl,
        false,
        nextImageError,
        nextImageState.lastSuccessAt,
        nextImageState.metadata
      );
      setDiagnostics((prev) => ({
        ...prev,
        error_count: prev.error_count + 1,
        last_image_status: 'error',
        last_image_source: nextImageState.metadata?.source ?? prev.last_image_source,
        last_image_latency_ms: nextImageState.metadata?.latency_ms ?? prev.last_image_latency_ms,
        last_failure_retryable: retryable,
        automatic_retry_pending: retryable ? prev.automatic_retry_pending : false,
        automatic_retry_exhausted: false,
        next_retry_scheduled_at: retryable ? prev.next_retry_scheduled_at : null,
        consecutive_retry_attempt: retryable ? prev.consecutive_retry_attempt : 0,
      }));

      if (retryable) {
        scheduleAutomaticImageRetry();
        return;
      }
      cancelPendingImageRetry();
      automaticRetryAttemptRef.current = 0;
    },
    [cancelPendingImageRetry, cancelStoragePressureRecheck, scheduleAutomaticImageRetry, syncDashboardSpotImageState]
  );

  const runSpotFetch = useCallback(
    async (reason: string): Promise<void> => {
      const currentConfig = configRef.current;
      if (shutdownRef.current || window.smartFactoryElectron?.isShuttingDown?.() || !currentConfig?.image_url) {
        return;
      }
      if (typeof document !== 'undefined' && document.visibilityState === 'hidden') {
        return;
      }
      if (inFlightRef.current) {
        return;
      }
      cancelNormalImageRefresh();
      cancelStoragePressureRecheck();

      const startedAt = Date.now();
      const requestGeneration = imageRequestGenerationRef.current;
      const currentImageState = imageStateRef.current;
      let latestResponseMetadata: SpotImageResponseMetadata | null = null;
      let pressureRecheck: SpotImageResponseMetadata | null = null;

      inFlightRef.current = true;
      setDiagnostics((prev) => ({
        ...prev,
        in_flight: true,
        refresh_interval_ms: resolveSpotOperatorImageRefreshIntervalMs(
          currentConfig.image_refresh_interval,
          currentConfig.refresh_interval
        ),
        next_fetch_scheduled_at: null,
        fetch_count: prev.fetch_count + 1,
        last_fetch_started_at: startedAt,
        last_fetch_reason: reason,
      }));

      if (!hasImageRef.current) {
        setImageLoading(true);
        syncDashboardSpotImageState(
          currentImageState.imageUrl,
          true,
          currentImageState.imageError,
          currentImageState.lastSuccessAt,
          currentImageState.metadata
        );
      }

      try {
        const response = await fetchSpotImageResponse(currentConfig.image_url,
          reason === 'scheduled' ? loadedReceiptRef.current : undefined);
        const responseReceivedAt = Date.now();
        const responseMetadata = resolveSpotImageResponseMetadata(
          response.headers,
          responseReceivedAt,
          responseReceivedAt - startedAt
        );
        latestResponseMetadata = responseMetadata;
        if (response.status === 503 && responseMetadata.image_upstream_suppressed === true &&
          responseMetadata.suppression_reason === 'storage_pressure') {
          await response.arrayBuffer();
          if (requestGeneration !== imageRequestGenerationRef.current || shutdownRef.current) return;
          pressureRecheck = responseMetadata;
          cancelPendingImageRetry();
          const nextMetadata = {
            ...(imageStateRef.current.metadata ?? responseMetadata),
            image_upstream_suppressed: true,
            suppression_reason: responseMetadata.suppression_reason,
            retry_after_sec: responseMetadata.retry_after_sec,
          };
          imageStateRef.current = { ...imageStateRef.current, metadata: nextMetadata };
          setMetadata(nextMetadata);
          syncDashboardSpotImageState(currentImageState.imageUrl, false, currentImageState.imageError,
            currentImageState.lastSuccessAt, nextMetadata);
          setDiagnostics((prev) => ({ ...prev, last_image_status: 'storage_pressure' }));
          return;
        }
        if (!response.ok) {
          const detail = await resolveSpotImageErrorDetail(response);
          if (requestGeneration !== imageRequestGenerationRef.current || shutdownRef.current) return;
          if (isSpotImagePayloadRejectionCode(detail?.code)) {
            throw new SpotImagePayloadValidationError(
              toPayloadRejectionValidationCode(detail?.code),
              {
                requestUrl: currentConfig.image_url,
                status: response.status,
                contentType: response.headers.get('content-type') ?? null,
                contentLength: response.headers.has('content-length')
                  ? Number.parseInt(response.headers.get('content-length') ?? '0', 10)
                  : null,
                byteLength: 0,
                declaredCapturedAt: responseMetadata.captured_at,
              },
              detail?.message ?? resolveSpotImageErrorMessage(response.status, detail)
            );
          }
          throw new SpotImageRequestError(
            resolveSpotImageErrorMessage(response.status, detail),
            isSpotImageFailureRetryable({
              responseStatus: response.status,
              code: detail?.code,
              upstreamStatus: detail?.upstream_status,
            })
          );
        }

        const rawPayload = new Uint8Array(await response.arrayBuffer());
        if (requestGeneration !== imageRequestGenerationRef.current || shutdownRef.current) return;
        const validatedPayload = validateSpotImagePayload({
          bytes: rawPayload,
          status: response.status,
          headers: response.headers,
          metadata: responseMetadata,
          receivedAt: responseReceivedAt,
          requestUrl: currentConfig.image_url,
        });
        if (responseMetadata.image_upstream_suppressed === true &&
          responseMetadata.suppression_reason === 'storage_pressure') {
          pressureRecheck = responseMetadata;
          cancelPendingImageRetry();
        }
        setDiagnostics((prev) => ({
          ...prev,
          last_image_status: pressureRecheck ? 'storage_pressure' : 'ok',
          last_image_source: responseMetadata.source,
          last_image_latency_ms: responseMetadata.latency_ms,
        }));

        const effectiveAt = resolveSpotImageSuccessAt(responseMetadata, responseReceivedAt);
        const nextImageError = null;
        const nextImageUrl = URL.createObjectURL(new Blob([validatedPayload.bytes], { type: validatedPayload.mimeType }));
        const previousImageState = imageStateRef.current;
        const previousImageUrl = prevUrlRef.current;

        if (pendingImageUrlRef.current) {
          // Keep the last displayed fallback, not an unconfirmed response it replaced.
          URL.revokeObjectURL(pendingImageUrlRef.current);
        } else {
          pendingPreviousImageStateRef.current = previousImageUrl ? previousImageState : null;
        }
        prevUrlRef.current = nextImageUrl;
        pendingImageUrlRef.current = nextImageUrl;
        pendingReceiptRef.current = response.headers.get('X-Spot-Receipt') ?? undefined;
        imageStateRef.current = {
          imageUrl: nextImageUrl,
          imageError: nextImageError,
          lastSuccessAt: effectiveAt,
          metadata: responseMetadata,
        };
        hasImageRef.current = true;

        setImageUrl(nextImageUrl);
        setImageError(nextImageError);
        setLastSuccessAt(effectiveAt);
        setMetadata(responseMetadata);
        syncDashboardSpotImageState(nextImageUrl, false, nextImageError, effectiveAt, responseMetadata);
      } catch (error) {
        if (requestGeneration !== imageRequestGenerationRef.current || shutdownRef.current) {
          console.error('Image fetch failed', error);
          return;
        }
        if (error instanceof SpotImagePayloadValidationError) {
          console.error('Spot image payload validation failed', buildSpotImageValidationLog(error));
          publishImageFailure(error.message, latestResponseMetadata, false);
          return;
        }
        console.error('Image fetch failed', error);
        const nextImageError = error instanceof Error ? error.message : resolveSpotImageErrorMessage(0, null);
        const retryable = error instanceof SpotImageRequestError
          ? error.retryable
          : isSpotImageFailureRetryable({ transportException: true });
        publishImageFailure(nextImageError, latestResponseMetadata, retryable);
      } finally {
        const completedAt = Date.now();
        setImageLoading(false);
        inFlightRef.current = false;
        setDiagnostics((prev) => ({
          ...prev,
          in_flight: false,
          last_fetch_completed_at: completedAt,
          last_fetch_latency_ms: completedAt - startedAt,
        }));
        for (const resolve of imageDrainWaitersRef.current.splice(0)) resolve();
        if (requestGeneration !== imageRequestGenerationRef.current) {
          void runSpotFetchRef.current('config-changed');
        } else if (pressureRecheck) scheduleStoragePressureRecheck(pressureRecheck);
      }
    },
    [cancelNormalImageRefresh, cancelPendingImageRetry, cancelStoragePressureRecheck,
      publishImageFailure, scheduleStoragePressureRecheck, syncDashboardSpotImageState]
  );

  runSpotFetchRef.current = runSpotFetch;

  const fetchInitialImage = useCallback(async (): Promise<void> => {
    if (typeof document !== 'undefined' && document.visibilityState === 'hidden') {
      return;
    }
    await runSpotFetch('initial');
  }, [runSpotFetch]);

  const refreshImage = useCallback(() => {
    cancelNormalImageRefresh();
    resetImageRecovery();
    void runSpotFetch('manual');
  }, [cancelNormalImageRefresh, resetImageRecovery, runSpotFetch]);

  const resumeImageRefreshWhenVisible = useCallback((): void => {
    if (
      !configRef.current?.image_url ||
      inFlightRef.current ||
      automaticRetryTimerRef.current !== null ||
      storagePressureTimerRef.current !== null ||
      normalRefreshTimerRef.current !== null
    ) {
      return;
    }
    void runSpotFetchRef.current('visible-resume');
  }, []);

  const controlSpot = useCallback(async (action: string, value?: number) => {
    try {
      await controlSpotAction(action, value);
      return true;
    } catch (error) {
      console.error('Spot control failed', error);
      return false;
    }
  }, []);

  const controlFocus = useCallback(
    async (steps: number) => {
      if (focusBusy) {
        return;
      }
      setFocusBusy(true);
      try {
        const response = await controlSpotFocus(steps);
        const responseMessage = resolveSpotFocusResponseMessage(steps, response);
        setDashboardSpotControlError(responseMessage);
      } catch (error) {
        const nextControlError = resolveSpotControlErrorMessage(error, 'SPOT focus control failed');
        console.error('Spot focus failed', error);
        setDashboardSpotControlError(nextControlError);
      } finally {
        setFocusBusy(false);
      }
    },
    [focusBusy, setDashboardSpotControlError]
  );

  const controlActuator = useCallback(
    async (step: number) => {
      if (focusBusy) {
        return;
      }
      setFocusBusy(true);
      try {
        await controlSpotActuator(step);
        setDashboardSpotControlError(null);
      } catch (error) {
        const nextControlError = resolveSpotControlErrorMessage(error, 'SPOT actuator control failed');
        console.error('Spot actuator failed', error);
        setDashboardSpotControlError(nextControlError);
      } finally {
        setFocusBusy(false);
      }
    },
    [focusBusy, setDashboardSpotControlError]
  );

  useEffect(() => {
    let mounted = true;
    shutdownRef.current = window.smartFactoryElectron?.isShuttingDown?.() ?? false;
    const waitForImageDrain = (): Promise<void> => inFlightRef.current
      ? new Promise((resolve) => imageDrainWaitersRef.current.push(resolve))
      : Promise.resolve();
    const unsubscribe = window.smartFactoryElectron?.onShutdownStateChanged?.(async (stopping) => {
      if (!mounted) return waitForImageDrain();
      shutdownRef.current = stopping;
      if (stopping) {
        cancelPendingImageRetry();
        cancelNormalImageRefresh();
        cancelStoragePressureRecheck();
        await waitForImageDrain();
      } else {
        resumeImageRefreshWhenVisible();
      }
    });
    return () => {
      mounted = false;
      shutdownRef.current = true;
      cancelPendingImageRetry();
      cancelNormalImageRefresh();
      cancelStoragePressureRecheck();
      // An unmounted widget may still own a response; keep it in the drain handshake.
      void waitForImageDrain().then(() => unsubscribe?.());
      const pendingPreviousUrl = pendingPreviousImageStateRef.current?.imageUrl ?? null;
      if (pendingPreviousUrl && pendingPreviousUrl !== prevUrlRef.current) {
        URL.revokeObjectURL(pendingPreviousUrl);
      }
    };
  }, [cancelNormalImageRefresh, cancelPendingImageRetry, cancelStoragePressureRecheck, resumeImageRefreshWhenVisible]);

  useSpotViewModelEffects({
    config,
    fetchInitialImage,
    loadConfig,
    applySpotConfig,
    prevUrlRef,
    cancelPendingImageRetry,
    cancelNormalImageRefresh,
    cancelStoragePressureRecheck,
    resumeImageRefreshWhenVisible,
  });

  const handleImageLoad = useCallback((displayedImageUrl?: string) => {
    const currentImageState = imageStateRef.current;
    const loadedImageUrl = displayedImageUrl ?? currentImageState.imageUrl;
    if (shutdownRef.current || loadedImageUrl !== currentImageState.imageUrl) return;
    hasImageRef.current = true;
    setImageLoading(false);
    const pendingPreviousUrl = pendingPreviousImageStateRef.current?.imageUrl ?? null;
    const shouldRequestNext =
      pendingImageUrlRef.current === currentImageState.imageUrl &&
      loadedImageUrl === currentImageState.imageUrl;
    const isPressureImage = currentImageState.metadata?.image_upstream_suppressed === true &&
      currentImageState.metadata.suppression_reason === 'storage_pressure';
    if (shouldRequestNext) {
      // Only a successful load of this exact URL may advance the request cursor.
      // Physical presentation is measured separately by the browser observer.
      if (!isPressureImage) loadedReceiptRef.current = pendingReceiptRef.current;
      pendingReceiptRef.current = undefined;
      if (!isPressureImage) resetImageRecovery();
      if (pendingPreviousUrl && pendingPreviousUrl !== currentImageState.imageUrl) {
        URL.revokeObjectURL(pendingPreviousUrl);
      }
      pendingImageUrlRef.current = null;
      pendingPreviousImageStateRef.current = null;
    }
    syncDashboardSpotImageState(
      currentImageState.imageUrl,
      false,
      currentImageState.imageError,
      currentImageState.lastSuccessAt,
      currentImageState.metadata
    );
    if (shouldRequestNext && !isPressureImage) {
      scheduleNormalImageRefresh();
    }
  }, [resetImageRecovery, scheduleNormalImageRefresh, syncDashboardSpotImageState]);

  const handleImageError = useCallback((displayedImageUrl?: string) => {
    const currentImageState = imageStateRef.current;
    if (shutdownRef.current ||
      (displayedImageUrl ?? currentImageState.imageUrl) !== currentImageState.imageUrl) return;
    setImageLoading(false);
    const isPendingCurrentImage =
      pendingImageUrlRef.current === currentImageState.imageUrl &&
      (displayedImageUrl ?? currentImageState.imageUrl) === currentImageState.imageUrl;
    if (isPendingCurrentImage) {
      const failedImageUrl = currentImageState.imageUrl;
      const previousImageState = pendingPreviousImageStateRef.current;
      const nextImageError = resolveSpotImageLoadErrorMessage();
      const restoredImageState: SpotImageState = previousImageState ?? {
        imageUrl: '',
        imageError: null,
        lastSuccessAt: null,
        metadata: null,
      };

      URL.revokeObjectURL(failedImageUrl);
      pendingReceiptRef.current = undefined;
      pendingImageUrlRef.current = null;
      pendingPreviousImageStateRef.current = null;
      prevUrlRef.current = restoredImageState.imageUrl || null;
      imageStateRef.current = restoredImageState;
      hasImageRef.current = Boolean(restoredImageState.imageUrl);
      setImageUrl(restoredImageState.imageUrl);
      setLastSuccessAt(restoredImageState.lastSuccessAt);
      setMetadata(restoredImageState.metadata);
      publishImageFailure(nextImageError, restoredImageState.metadata, true);
      return;
    }
    if (!currentImageState.imageError) {
      const nextImageError = resolveSpotImageLoadErrorMessage();
      publishImageFailure(nextImageError, currentImageState.metadata, true);
      return;
    }
    syncDashboardSpotImageState(
      currentImageState.imageUrl,
      false,
      currentImageState.imageError,
      currentImageState.lastSuccessAt,
      currentImageState.metadata
    );
  }, [publishImageFailure, syncDashboardSpotImageState]);

  return {
    config,
    imageUrl,
    imageError,
    imageLoading,
    lastSuccessAt,
    metadata,
    diagnostics,
    focusBusy,
    refreshConfig,
    refreshImage,
    handleImageLoad,
    handleImageError,
    controlSpot,
    controlFocus,
    controlActuator,
  };
};
