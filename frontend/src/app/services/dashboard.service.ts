import { Injectable, inject } from '@angular/core';
import { HttpClient, HttpParams } from '@angular/common/http';
import { Observable, forkJoin, of } from 'rxjs';

export interface StationNode {
  id: number;
  code: string;
  name: string;
  ideal_cycle_time_seconds: number | null;
  polling_interval_ms: number;
  active_plcs: number;
}
export interface LineNode { id: number; code: string; name: string; stations: StationNode[]; }
export interface PlantNode { id: number; code: string; name: string; lines: LineNode[]; }
export interface Hierarchy { plants: PlantNode[]; timezone: string; today: string; }

export interface Ref { id: number; code: string; name: string; }
export interface ScopeInfo {
  level: 'all' | 'plant' | 'line' | 'station';
  plant: Ref | null;
  line: Ref | null;
  station: Ref | null;
}
export interface Period {
  date_from: string;
  date_to: string;
  start: string;
  end: string;
  timezone: string;
  is_today: boolean;
}
export interface ProductionFigures {
  total: number;
  pass: number;
  fail: number;
  pass_rate: number | null;
  avg_cycle_time_seconds: number | null;
  cycle_time_samples: number;
  idle_time_seconds?: number;
  idle_gap_count?: number;
  max_idle_time_seconds?: number;
}
export interface Capacity { per_hour: number | null; }
export interface BreakdownItem extends ProductionFigures {
  id: number;
  code: string;
  name: string;
  is_active: boolean;
}
export interface StationPerformance extends BreakdownItem {
  line: { id: number; name: string };
  plant: { id: number; name: string };
  active_plcs: number;
  ideal_cycle_time_seconds: number | null;
  capacity: Capacity;
}
export interface Connectivity {
  active_plcs: number;
  connected: number;
  disconnected: number;
  by_status: Record<string, number>;
}
export interface CollectorInfo { enabled: boolean; running_in_this_process: boolean; mode: string; }
export interface FailureReason { code: string; name: string; count: number; percentage: number; }
export interface FailureAnalysis {
  failed_events: number;
  classified_failed_events: number;
  unclassified_failed_events: number;
  multiple_reason_events: number;
  failed_test_occurrences: number;
  percentage_basis: 'failed_test_occurrences';
  reasons: FailureReason[];
}
export interface Summary {
  scope: ScopeInfo;
  period: Period;
  hierarchy: { plants: number; lines: number; stations: number; plcs: number };
  production: ProductionFigures & { min_cycle_time_seconds: number | null; max_cycle_time_seconds: number | null };
  failure_analysis: FailureAnalysis;
  ideal: {
    ideal_cycle_time_seconds: number | null;
    configured: boolean | null;
    capacity: Capacity | null;
    stations_missing_ideal: number;
  };
  connectivity: Connectivity;
  collector: CollectorInfo;
  breakdown: { level: 'plant' | 'line' | 'station' | 'plc'; items: BreakdownItem[] };
  stations: StationPerformance[];
  generated_at: string;
}
export interface HourlyFailureReason { code: string; name: string; count: number; }
export interface HourlyBucket extends ProductionFigures {
  hour_start: string;
  hour_end: string;
  date: string;
  label: string;
  is_current: boolean;
  is_future: boolean;
  failure_reasons: HourlyFailureReason[];
  unclassified_failures: number;
  idle_time_seconds?: number;
  idle_gap_count?: number;
  max_idle_time_seconds?: number;
}
export interface Hourly {
  scope: ScopeInfo;
  period: Period;
  ideal_cycle_time_seconds: number | null;
  target_units_per_hour: number | null;
  mixed_stations: boolean;
  buckets: HourlyBucket[];
  generated_at: string;
}
export interface LiveTag { name: string; role: string; data_type: string; value: number | null; address?: string; }
export type PlcStatus = 'CONNECTED' | 'STALE' | 'ERROR' | 'DISCONNECTED' | 'UNKNOWN';
export interface LivePlc {
  id: number;
  code: string;
  name: string;
  protocol: string;
  station: { id: number; name: string };
  status: PlcStatus;
  reported_status: string | null;
  last_success_at: string | null;
  last_attempt_at: string | null;
  last_error: string;
  stale_after_seconds: number;
  tags: LiveTag[];
  ip_address?: string;
}
export interface StationLive {
  scope: ScopeInfo;
  plcs: LivePlc[];
  truncated: boolean;
  collector: CollectorInfo;
  station?: {
    id: number;
    code: string;
    name: string;
    polling_interval_ms: number;
    ideal_cycle_time_seconds: number | null;
    table_name?: string | null;
  };
  generated_at: string;
}
export interface ProductionEventItem {
  event_uuid: string;
  occurred_at: string;
  result: 'PASS' | 'FAIL';
  failure_reasons: { code: string; name: string }[];
  cycle_time_seconds: number | null;
  cycle_start_at: string | null;
  hour_bucket_start: string | null;
  plc: Ref;
  station: { id: number; name: string };
  line: { id: number; name: string };
  plant: { id: number; name: string };
  tag_values?: Record<string, number>;
}
export interface RecentEvents { events: ProductionEventItem[]; generated_at: string; }

export interface DashboardFilters {
  plantId: number | null;
  lineId: number | null;
  stationId: number | null;
  /** Local reporting date (YYYY-MM-DD); null follows "today" on the server. */
  date: string | null;
}

export interface MonthlyDay { date: string; day: number; total: number; pass: number; fail: number; }
export interface MonthlyProduction { scope: ScopeInfo; month: string; timezone: string; totals: { total: number; pass: number; fail: number }; days: MonthlyDay[]; }

export interface DashboardSnapshot {
  summary: Summary;
  hourly: Hourly;
  events: RecentEvents;
  live: StationLive | null;
}

export const RECENT_EVENT_LIMIT = 15;

const apiBase = () => `${window.location.protocol}//${window.location.hostname}:8000/api/v1`;

export function filterParams(filters: DashboardFilters): HttpParams {
  let params = new HttpParams();
  if (filters.stationId) params = params.set('station_id', filters.stationId);
  else if (filters.lineId) params = params.set('line_id', filters.lineId);
  else if (filters.plantId) params = params.set('plant_id', filters.plantId);
  if (filters.date) params = params.set('date_from', filters.date).set('date_to', filters.date);
  return params;
}

@Injectable({ providedIn: 'root' })
export class DashboardService {
  private readonly http = inject(HttpClient);

  monthlyProduction(filters: DashboardFilters, month: string): Observable<MonthlyProduction> {
    const params = filterParams({ ...filters, date: null }).set('month', month);
    return this.http.get<MonthlyProduction>(`${apiBase()}/dashboard/monthly-production/`, { params, withCredentials: true });
  }

  hierarchy(): Observable<Hierarchy> {
    return this.http.get<Hierarchy>(`${apiBase()}/dashboard/hierarchy/`, { withCredentials: true });
  }

  summary(filters: DashboardFilters): Observable<Summary> {
    return this.http.get<Summary>(`${apiBase()}/dashboard/summary/`, {
      params: filterParams(filters), withCredentials: true,
    });
  }

  hourly(filters: DashboardFilters): Observable<Hourly> {
    return this.http.get<Hourly>(`${apiBase()}/dashboard/hourly/`, {
      params: filterParams(filters), withCredentials: true,
    });
  }

  stationLive(filters: DashboardFilters): Observable<StationLive> {
    return this.http.get<StationLive>(`${apiBase()}/dashboard/station-live/`, {
      params: filterParams({ ...filters, date: null }), withCredentials: true,
    });
  }

  recentEvents(filters: DashboardFilters, limit = RECENT_EVENT_LIMIT): Observable<RecentEvents> {
    return this.http.get<RecentEvents>(`${apiBase()}/dashboard/recent-events/`, {
      params: filterParams(filters).set('limit', limit), withCredentials: true,
    });
  }

  /** Everything the overview needs for one refresh; fails as a unit. */
  snapshot(filters: DashboardFilters): Observable<DashboardSnapshot> {
    return forkJoin({
      summary: this.summary(filters),
      hourly: this.hourly(filters),
      events: this.recentEvents(filters),
      live: filters.stationId ? this.stationLive(filters) : of(null),
    });
  }
}
