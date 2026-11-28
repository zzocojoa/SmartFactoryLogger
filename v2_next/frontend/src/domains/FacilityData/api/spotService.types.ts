import type { SpotConfig, SpotImageStorageDecision } from '../../../shared/types';

export interface SpotImageResponseMetadata extends SpotImageStorageDecision {
  source: string | null;
  captured_at: number | null;
  age_ms?: number | null;
  internal_temperature?: number | null;
  internal_temperature_at?: number | null;
  internal_temperature_status?: string | null;
  received_at: number;
  latency_ms: number;
}

export interface SpotControlPayload {
  action: string;
  value?: number;
}

export interface SpotActuatorPayload {
  step: number;
}

export type SpotConfigResponse = SpotConfig;
