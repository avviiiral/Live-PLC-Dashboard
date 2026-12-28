import { Injectable, inject } from '@angular/core';
import { HttpClient, HttpParams } from '@angular/common/http';
import { Observable, catchError, forkJoin, of } from 'rxjs';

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
export interface Hierarchy { plants: PlantNode[]; timezone: string; today: string; scope_level?: 'all' | 'plant' | 'line'; }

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
export interface StationOee {
  availability_percent: number | null;
  performance_percent: number | null;
  quality_percent: number | null;
  oee_percent: number | null;
  scheduled_seconds: number | null;
  maintenance_excluded_seconds: number | null;
  idle_seconds: number;
  operating_seconds: number | null;
  ideal_cycle_time_seconds: number | null;
  reason: string | null;
}
export interface StationPerformance extends BreakdownItem {
  line: { id: number; name: string };
  plant: { id: number; name: string };
  active_plcs: number;
  ideal_cycle_time_seconds: number | null;
  capacity: Capacity;
  oee: StationOee;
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
    daily_production_ideal_time_seconds?: number | null;
    daily_scheduled_time_seconds?: number | null;
    maintenance_excluded_seconds?: number | null;
    daily_ideal_time_date?: string | null;
  };
  connectivity: Connectivity;
  collector: CollectorInfo;
  breakdown: { level: 'plant' | 'line' | 'station' | 'plc'; items: BreakdownItem[] };
  stations: StationPerformance[];
  generated_at: string;
}
export interface HourlyFailureReason { code: string; name: string; count: number; }
export interface HourlyOee {
  availability_percent: number | null;
  performance_percent: number | null;
  quality_percent: number | null;
  oee_percent: number | null;
  scheduled_seconds: number | null;
  maintenance_excluded_seconds: number | null;
  idle_seconds: number | null;
  operating_seconds: number | null;
  ideal_output_seconds?: number | null;
  total: number;
  pass: number;
  station_count: number;
  reason: string | null;
}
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
  oee: HourlyOee;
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

export type MachineState = 'RUNNING' | 'IDLE' | 'UNKNOWN';
/** Machine-seconds; all null when machine state is not configured. */
export interface MachineFigures {
  running_seconds: number | null;
  idle_seconds: number | null;
  unknown_seconds: number | null;
  monitored_seconds: number | null;
  elapsed_seconds: number | null;
  utilization_percent: number | null;
  idle_percent: number | null;
}
export interface MachineHour extends MachineFigures {
  hour_start: string;
  hour_end: string;
  label: string;
  is_current: boolean;
  is_future: boolean;
  total_production: number;
  avg_cycle_time_seconds: number | null;
}
export interface MachineAlert {
  /** One alert per idle episode and threshold. */
  id: string;
  episode_id: number;
  status: 'active' | 'recovered';
  current_state: MachineState;
  plant: Ref;
  line: Ref;
  station: Ref;
  plc: Ref;
  idle_started_at: string;
  alerted_at: string;
  recovered_at: string | null;
  idle_seconds: number;
  threshold_seconds: number;
}
export interface MachineUtilization {
  scope: ScopeInfo;
  period: Period;
  date: string;
  timezone: string;
  status: 'available' | 'not_configured';
  message: string | null;
  configuration: { stations: number; configured_stations: number; machines: number; default_idle_alert_threshold_seconds: number };
  summary: MachineFigures;
  hourly: MachineHour[];
  alerts: MachineAlert[];
  generated_at: string;
}

export interface MonthlyDay { date: string; day: number; total: number; pass: number; fail: number; }
export interface MonthlyTargetStation {
  station_id: number;
  station: string;
  line: string;
  target_per_hour: number;
  scheduled_hours: number;
  maintenance_excluded_hours: number;
  net_shift_hours: number;
  target: number;
}
export interface MonthlyTarget {
  status: 'available' | 'not_configured';
  target: number | null;
  station_count: number;
  configured_station_count: number;
  missing_station_count: number;
  stations: MonthlyTargetStation[];
  missing_stations: { station_id: number; station: string; reason: string }[];
}
export interface MonthlyProduction {
  scope: ScopeInfo;
  month: string;
  timezone: string;
  totals: { total: number; pass: number; fail: number };
  target: MonthlyTarget;
  days: MonthlyDay[];
}

export interface DashboardSnapshot {
  summary: Summary;
  hourly: Hourly;
  events: RecentEvents;
  live: StationLive | null;
  /** Null when the machine-state request failed; production figures still load. */
  machine: MachineUtilization | null;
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

  stationMaintenance(): Observable<StationMaintenanceList> {
    return this.http.get<StationMaintenanceList>(`${apiBase()}/dashboard/station-maintenance/`, { withCredentials: true });
  }

  setStationMaintenance(
    stationId: number,
    underMaintenance: boolean,
    maintenanceStartedAt?: string,
    durationMinutes?: number,
  ): Observable<{ id: number; maintenance_active: boolean; maintenance_started_at: string | null; maintenance_until: string | null }> {
    return this.http.post<{ id: number; maintenance_active: boolean; maintenance_started_at: string | null; maintenance_until: string | null }>(
      `${apiBase()}/dashboard/station-maintenance/`,
      {
        station_id: stationId,
        under_maintenance: underMaintenance,
        maintenance_started_at: maintenanceStartedAt,
        duration_minutes: durationMinutes,
      },
      { withCredentials: true },
    );
  }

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

  machineUtilization(filters: DashboardFilters): Observable<MachineUtilization> {
    return this.http.get<MachineUtilization>(`${apiBase()}/dashboard/machine-utilization/`, {
      params: filterParams(filters), withCredentials: true,
    });
  }

  /** Everything the overview needs for one refresh; production figures fail as a unit. */
  snapshot(filters: DashboardFilters): Observable<DashboardSnapshot> {
    return forkJoin({
      summary: this.summary(filters),
      hourly: this.hourly(filters),
      events: this.recentEvents(filters),
      live: filters.stationId ? this.stationLive(filters) : of(null),
      machine: this.machineUtilization(filters).pipe(catchError(() => of(null))),
    });
  }

  stationStatus(filters: DashboardFilters): Observable<StationStatusResponse> {
    return this.http.get<StationStatusResponse>(
      `${apiBase()}/dashboard/production-inactivity/`,
      { params: filterParams({ ...filters, date: null }), withCredentials: true },
    );
  }
}

export type StationActivity =
  | 'live' | 'idle' | 'maintenance' | 'outside_shift' | 'on_break' | 'no_data' | 'not_configured';
export interface ScheduleWindow { name: string; start_time: string; end_time: string; }
export interface StationStatus {
  id: string;
  station: Ref;
  line: Ref;
  plant: Ref;
  last_result: 'PASS' | 'FAIL' | null;
  last_result_at: string | null;
  /** Same value as active_idle_seconds: scheduled time without a PASS/FAIL result. */
  elapsed_seconds: number | null;
  active_idle_seconds: number | null;
  /** Cumulative time beyond the idle threshold, bounded to the current shift. */
  current_shift_idle_seconds: number | null;
  current_shift_scheduled_seconds: number | null;
  current_shift_idle_percent: number | null;
  status: StationActivity;
  maintenance_until?: string | null;
  connection_status: 'connected' | 'stale' | 'error' | 'disconnected' | 'unknown' | 'no_plcs';
  next_notification_at: string | null;
  effective_cycle_time_seconds: number | null;
  idle_timeout_minutes?: number | null;
  idle_threshold_seconds: number | null;
  /** Legacy fields remain optional for compatibility with cached older payloads. */
  idle_multiplier?: number;
  idle_grace_seconds?: number;
  cycle_time_mode: 'INHERIT' | 'CUSTOM';
  schedule_mode: 'INHERIT' | 'CUSTOM';
  effective_schedule_source: 'line' | 'station';
  current_shift: ScheduleWindow | null;
  current_break: ScheduleWindow | null;
  monitoring_enabled: boolean;
  configuration_issues: string[];
}
export interface StationStatusResponse {
  scope: { level: 'all' | 'plant' | 'line' | 'station' };
  statuses: StationStatus[];
  alerts: StationStatus[];
  thresholds: { repeat_notification_seconds: number; idle_multiplier?: number; idle_grace_seconds?: number };
  generated_at: string;
}
export interface ProductionInactivityAlert {
  id: string;
  station: { id: number; name: string; code: string };
  line: { id: number; name: string; code: string };
  plant: { id: number; name: string; code: string };
  last_result: 'PASS' | 'FAIL';
  last_result_at: string;
  elapsed_seconds: number;
  threshold_seconds: number;
  status: 'active';
}

export interface ProductionInactivityStatus {
  id: string;
  station: { id: number; name: string; code: string };
  line: { id: number; name: string; code: string };
  plant: { id: number; name: string; code: string };
  last_result: 'PASS' | 'FAIL' | null;
  last_result_at: string | null;
  elapsed_seconds: number | null;
  threshold_seconds: number | null;
  status: 'normal' | 'active' | 'no_data';
}

export interface ProductionInactivityResponse {
  scope: {
    level: 'all' | 'plant' | 'line' | 'station';
  };
  statuses: ProductionInactivityStatus[];
  alerts: ProductionInactivityAlert[];
}


export interface StationMaintenanceItem {
  id: number;
  code: string;
  name: string;
  line: string;
  plant: string;
  maintenance_active: boolean;
  maintenance_started_at: string | null;
  maintenance_until: string | null;
  maintenance_duration_minutes: number | null;
  maintenance_started_at_local?: string | null;
}
export interface StationMaintenanceList {
  stations: StationMaintenanceItem[];
  duration_options: number[];
  maintenance_timezone: string;
  maintenance_now_local: string;
  generated_at: string;
}
export interface StationMaintenanceUpdate {
  station_id: number;
  under_maintenance: boolean;
  duration_minutes?: number;
}
