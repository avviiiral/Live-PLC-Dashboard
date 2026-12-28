import { ChangeDetectionStrategy, Component, computed, inject, signal } from '@angular/core';
import { takeUntilDestroyed } from '@angular/core/rxjs-interop';
import { HttpErrorResponse } from '@angular/common/http';
import { ActivatedRoute, RouterLink } from '@angular/router';
import {
  BehaviorSubject, EMPTY, catchError, distinctUntilChanged, exhaustMap, filter, interval, map, of, switchMap, timeout,
  timer,
} from 'rxjs';
import { AuthService } from '../../services/auth.service';
import {
  DashboardFilters, DashboardService, DashboardSnapshot, FailureReason, Hierarchy, HourlyBucket, LivePlc, MonthlyProduction, PlcStatus, ProductionFigures, StationStatusResponse,
} from '../../services/dashboard.service';
import { ComparisonChart, ComparisonRow } from './charts/comparison-chart';
import { CycleTimeChart } from './charts/cycle-time-chart';
import { DistributionChart } from './charts/distribution-chart';
import { HourlyChart } from './charts/hourly-chart';
import { failureReasonColor } from './charts/failure-reason-colors';
import { HourlyOeeChart } from './charts/hourly-oee-chart';
import { HourlyFailureChart } from './charts/hourly-failure-chart';
import { MachineStateChart } from './charts/machine-state-chart';
import { MonthlyProductionChart } from './charts/monthly-production-chart';
import {
  ALL_FILTERS, findLine, findPlant, findStation, sameFilters, sanitizeFilters, withLine, withPlant, withStation,
} from './dashboard-state';
import {
  formatClock, formatCount, formatDay, formatDuration, formatPercent, formatSeconds, relativeAge,
} from './format';
import { MachineAlerts } from './machine-alerts';
import { ProductionInactivityStatusComponent } from './production-inactivity-status';

export const POLL_INTERVAL_MS = 4000;
export const STALE_AFTER_MS = 3 * POLL_INTERVAL_MS;
export const HIERARCHY_REFRESH_MS = 60000;
export const REQUEST_TIMEOUT_MS = 15000;

type PollResult =
  | { filters: DashboardFilters; data: DashboardSnapshot; error: null }
  | { filters: DashboardFilters; data: null; error: unknown };

const STATUS_TEXT: Record<PlcStatus, string> = {
  CONNECTED: 'Connected',
  STALE: 'No recent reading',
  ERROR: 'Connection error',
  DISCONNECTED: 'Disconnected',
  UNKNOWN: 'Not polled yet',
};
const CHILD_LABEL = { plant: 'Plant', line: 'Line', station: 'Station', plc: 'PLC' } as const;

function isAuthError(error: unknown): boolean {
  if (!(error instanceof HttpErrorResponse)) return false;
  if (error.status === 401) return true;
  // DRF SessionAuthentication can report unauthenticated requests as 403.
  const detail = String(error.error?.detail ?? '').toLowerCase();
  return error.status === 403 && (
    detail.includes('authentication credentials were not provided') ||
    detail.includes('not authenticated') ||
    detail.includes('authentication credentials')
  );
}

function pageVisible(): boolean {
  return typeof document === 'undefined' || document.visibilityState !== 'hidden';
}

@Component({
  selector: 'app-overview',
  standalone: true,
  changeDetection: ChangeDetectionStrategy.OnPush,
  imports: [
    RouterLink, HourlyChart, HourlyOeeChart, HourlyFailureChart, MonthlyProductionChart, CycleTimeChart, DistributionChart, ComparisonChart,
    MachineStateChart, MachineAlerts, ProductionInactivityStatusComponent,
  ],
  templateUrl: './overview.html',
  styleUrl: './overview.scss',
})
export class Overview {
  private readonly api = inject(DashboardService);
  private readonly route = inject(ActivatedRoute);
  protected readonly auth = inject(AuthService);

  readonly hierarchy = signal<Hierarchy | null>(null);
  readonly filters = signal<DashboardFilters>(ALL_FILTERS);
  readonly snapshot = signal<DashboardSnapshot | null>(null);
  /** Filters the displayed snapshot was loaded for (differs from `filters` while switching). */
  readonly snapshotFilters = signal<DashboardFilters | null>(null);
  readonly lastSuccessAt = signal<number | null>(null);
  readonly lastFailureAt = signal<number | null>(null);
  readonly failureMessage = signal('');
  readonly authRequired = signal(false);
  readonly now = signal(Date.now());
  readonly expandedEvent = signal<string | null>(null);
  readonly selectedChart = signal<string | null>(null);
  readonly monthlyData = signal<MonthlyProduction | null>(null);
  readonly stationStatus = signal<StationStatusResponse | null>(null);

  readonly stationStatusKpi = computed(() => {
    const statuses = this.stationStatus()?.statuses ?? [];
    if (!statuses.length) return '—';
    const distinct = new Set(statuses.map((item) => item.status));
    return [...distinct].map((status) => status.replace(/_/g, ' ').toUpperCase()).join(' / ');
  });
  readonly stationStatusSummary = computed(() => {
    const statuses = this.stationStatus()?.statuses ?? [];
    if (!statuses.length) return 'No live status data';
    const live = statuses.filter((item) => item.status === 'live').length;
    const idle = statuses.filter((item) => item.status === 'idle').length;
    const other = statuses.length - live - idle;
    return [
      live ? `${live} LIVE` : '',
      idle ? `${idle} IDLE` : '',
      other ? `${other} OTHER` : '',
    ].filter(Boolean).join(' · ');
  });
  readonly month = signal(new Date().toISOString().slice(0, 7));

  private readonly filters$ = new BehaviorSubject<DashboardFilters>(ALL_FILTERS);

  protected readonly count = formatCount;
  protected readonly percent = formatPercent;
  protected readonly seconds = formatSeconds;
  protected readonly duration = formatDuration;
  protected readonly day = formatDay;
  protected readonly statusText = STATUS_TEXT;
  protected readonly pollSeconds = POLL_INTERVAL_MS / 1000;

  readonly timezone = computed(() => this.hierarchy()?.timezone ?? 'Asia/Kolkata');
  readonly today = computed(() => this.hierarchy()?.today ?? '');
  readonly plants = computed(() => this.hierarchy()?.plants ?? []);
  readonly lines = computed(() => findPlant(this.hierarchy(), this.filters().plantId)?.lines ?? []);
  readonly stations = computed(() => {
    const { plantId, lineId } = this.filters();
    return findLine(this.hierarchy(), plantId, lineId)?.stations ?? [];
  });
  readonly selectedPlant = computed(() => findPlant(this.hierarchy(), this.filters().plantId));
  readonly selectedLine = computed(() => findLine(this.hierarchy(), this.filters().plantId, this.filters().lineId));
  readonly selectedStation = computed(() => {
    const { plantId, lineId, stationId } = this.filters();
    return findStation(this.hierarchy(), plantId, lineId, stationId);
  });
  readonly level = computed(() => this.snapshot()?.summary.scope.level ?? 'all');

  readonly switching = computed(() => {
    const loaded = this.snapshotFilters();
    return loaded !== null && !sameFilters(loaded, this.filters());
  });
  /** No successful refresh for three polling intervals (failed, hung or paused requests). */
  readonly stale = computed(() => {
    const last = this.lastSuccessAt();
    return last !== null && this.now() - last > STALE_AFTER_MS;
  });
  readonly unreachable = computed(() => this.snapshot() === null && this.lastFailureAt() !== null && !this.authRequired());
  readonly lastUpdatedText = computed(() => {
    const last = this.lastSuccessAt();
    return last === null ? '' : formatClock(new Date(last).toISOString(), this.timezone());
  });

  readonly failurePieBackground = computed(() => {
    const reasons = this.failureReasons();
    const total = this.failureReasonTotal();
    if (!total) return 'conic-gradient(#e8ece7 0% 100%)';
    let cursor = 0;
    const slices = reasons.map((reason, index) => {
      const start = cursor;
      cursor += (reason.count / total) * 100;
      return `${failureReasonColor(reason.code)} ${start}% ${cursor}%`;
    });
    return `conic-gradient(${slices.join(', ')})`;
  });

  readonly summary = computed(() => this.snapshot()?.summary ?? null);
  readonly avgCalibrationPerPiece = computed<number | null>(() => {
    const production = this.summary()?.production;
    return production && production.pass > 0 ? production.total / production.pass : null;
  });
  readonly oeeMetrics = computed(() => {
    const summary = this.summary();
    if (!summary) return null;
    const rows = summary.stations.filter((station) => station.is_active);
    if (!rows.length) return null;

    const metrics = rows.map((station) => station.oee);
    const scheduleInputsAvailable = metrics.every((item) =>
      item.scheduled_seconds !== null && item.scheduled_seconds !== undefined &&
      item.maintenance_excluded_seconds !== null && item.maintenance_excluded_seconds !== undefined
    );
    const idealInputsAvailable = rows.every((station) =>
      station.ideal_cycle_time_seconds !== null && station.ideal_cycle_time_seconds > 0
    );

    // Aggregate additive inputs first. Do not average station percentages.
    const scheduledTotal = metrics.reduce((sum, item) => sum + Math.max(0, item.scheduled_seconds ?? 0), 0);
    const maintenanceExcludedTotal = metrics.reduce(
      (sum, item) => sum + Math.max(0, item.maintenance_excluded_seconds ?? 0), 0,
    );
    const netScheduledSeconds = Math.max(0, scheduledTotal - maintenanceExcludedTotal);
    const idleSeconds = metrics.reduce((sum, item) => sum + Math.max(0, item.idle_seconds ?? 0), 0);
    const total = rows.reduce((sum, station) => sum + station.total, 0);
    const pass = rows.reduce((sum, station) => sum + station.pass, 0);
    const fail = rows.reduce((sum, station) => sum + station.fail, 0);
    const idealOutputSeconds = idealInputsAvailable
      ? rows.reduce((sum, station) => sum + (station.ideal_cycle_time_seconds ?? 0) * station.total, 0)
      : null;
    // Match the backend: operating time is net scheduled time less estimated idle.
    // Calculate per station before summing so one station's idle cannot consume another's schedule.
    const operatingSeconds = scheduleInputsAvailable
      ? rows.reduce((sum, station) => {
          const stationNetScheduled = Math.max(
            0,
            (station.oee.scheduled_seconds ?? 0) - (station.oee.maintenance_excluded_seconds ?? 0),
          );
          const stationIdle = Math.min(
            stationNetScheduled,
            Math.max(0, station.oee.idle_seconds ?? 0),
          );
          return sum + Math.max(0, stationNetScheduled - stationIdle);
        }, 0)
      : null;

    const availabilityPercent = scheduleInputsAvailable && operatingSeconds !== null && netScheduledSeconds > 0
      ? operatingSeconds / netScheduledSeconds * 100
      : null;
    const performancePercent = idealOutputSeconds !== null && operatingSeconds !== null && operatingSeconds > 0
      ? idealOutputSeconds / operatingSeconds * 100
      : null;
    const qualityPercent = total > 0 ? pass / total * 100 : null;
    const value = availabilityPercent !== null && performancePercent !== null && qualityPercent !== null
      ? availabilityPercent * performancePercent * qualityPercent / 10000
      : null;

    const invalidStation = rows.find((station) => station.oee.oee_percent === null);
    let reason = invalidStation?.oee.reason ?? null;
    if (!reason && !scheduleInputsAvailable) reason = 'Shift schedule inputs are incomplete for one or more active stations.';
    if (!reason && !idealInputsAvailable) reason = 'Configure an ideal cycle time for every active station to calculate Performance.';
    if (!reason && operatingSeconds !== null && operatingSeconds <= 0) reason = 'No operating time remains after subtracting estimated idle time.';
    if (!reason && total <= 0) reason = 'No completed PASS/FAIL cycles are available for the selected period.';

    return {
      value,
      availabilityPercent,
      performancePercent,
      qualityPercent,
      scheduledSeconds: scheduleInputsAvailable ? scheduledTotal : null,
      maintenanceExcludedSeconds: scheduleInputsAvailable ? maintenanceExcludedTotal : null,
      netScheduledSeconds: scheduleInputsAvailable ? netScheduledSeconds : null,
      idleSeconds,
      operatingSeconds,
      idealOutputSeconds,
      weightedIdealCycleTimeSeconds: idealOutputSeconds !== null && total > 0
        ? idealOutputSeconds / total
        : null,
      pass,
      fail,
      total,
      stationCount: rows.length,
      reason,
    };
  });

  readonly activeFailureReasonCode = signal<string | null>(null);
  readonly currentHourBucket = computed<HourlyBucket | null>(() =>
    this.hourly()?.buckets.find((bucket) => bucket.is_current) ?? null
  );
  readonly currentHourProduction = computed<ProductionFigures>(() => this.currentHourBucket() ?? ({
    total: 0, pass: 0, fail: 0, pass_rate: null, avg_cycle_time_seconds: null, cycle_time_samples: 0,
  }));
  /** Historical date selections show whole-day totals; today's live view stays on the current hour. */
  readonly displayedProduction = computed<ProductionFigures>(() =>
    this.isHistorical() ? (this.summary()?.production ?? this.currentHourProduction()) : this.currentHourProduction()
  );
  readonly failureReasons = computed<FailureReason[]>(() => {
    const buckets = this.isHistorical()
      ? (this.hourly()?.buckets ?? [])
      : [this.currentHourBucket()].filter((bucket): bucket is HourlyBucket => bucket !== null);
    const totals = new Map<string, { code: string; name: string; count: number }>();
    for (const bucket of buckets) {
      for (const reason of bucket.failure_reasons ?? []) {
        if (reason.code === '__unclassified__' || reason.name.toLowerCase() === 'unclassified' || reason.count <= 0) continue;
        const existing = totals.get(reason.code);
        if (existing) existing.count += reason.count;
        else totals.set(reason.code, { code: reason.code, name: reason.name, count: reason.count });
      }
    }
    const reasons = [...totals.values()];
    const total = reasons.reduce((sum, reason) => sum + reason.count, 0);
    return reasons.map((reason) => ({
      ...reason, percentage: total ? (reason.count * 100) / total : 0,
    }));
  });
  readonly topNotOkReason = computed(() => {
    const reasons = this.failureReasons();
    if (!reasons.length) return null;
    return [...reasons].sort((a, b) => b.count - a.count || a.name.localeCompare(b.name))[0];
  });
  readonly activeFailureReason = computed(() =>
    this.failureReasons().find((reason) => reason.code === this.activeFailureReasonCode()) ?? null
  );
  readonly failureReasonTotal = computed(() => this.failureReasons().reduce((sum, reason) => sum + reason.count, 0));
  readonly hourly = computed(() => this.snapshot()?.hourly ?? null);
  /** Show OEE bars only for reporting hours that overlap an active station shift. */
  readonly hourlyOeeBuckets = computed(() =>
    (this.hourly()?.buckets ?? []).filter((bucket) => (bucket.oee?.scheduled_seconds ?? 0) > 0)
  );
  readonly live = computed(() => this.snapshot()?.live ?? null);
  readonly machine = computed(() => this.snapshot()?.machine ?? null);
  /** Durations are only meaningful once something was actually observed; zero is not shown as a measurement. */
  readonly machineMeasured = computed(() => (this.machine()?.summary.monitored_seconds ?? 0) > 0);
  readonly machineNote = computed(() => {
    const machine = this.machine();
    if (machine?.status !== 'available') return machine?.message ?? 'Machine state tag not configured';
    return this.machineMeasured() ? null : 'No machine-state readings in this period';
  });
  readonly events = computed(() => this.snapshot()?.events.events ?? []);
  readonly isHistorical = computed(() => {
    const period = this.summary()?.period;
    return period ? !period.is_today : this.filters().date !== null;
  });
  readonly breakdownLabel = computed(() => CHILD_LABEL[this.summary()?.breakdown.level ?? 'plant']);
  readonly breakdownNoun = computed(() => {
    const level = this.summary()?.breakdown.level ?? 'plant';
    return level === 'plc' ? 'PLC' : level;
  });

  readonly comparisonRows = computed<ComparisonRow[]>(() => {
    const summary = this.summary();
    if (!summary) return [];
    if (summary.scope.level === 'station') {
      return summary.breakdown.items.map((item) => ({
        id: item.id, name: item.name, context: item.code, total: item.pass, fail: item.fail,
        pass_rate: item.pass_rate, avg_cycle_time_seconds: item.avg_cycle_time_seconds, selectable: false,
      }));
    }
    const showContext = summary.scope.level !== 'line';
    return summary.stations.map((station) => ({
      id: station.id, name: station.name, total: station.pass, fail: station.fail, pass_rate: station.pass_rate, selectable: true,
      avg_cycle_time_seconds: station.avg_cycle_time_seconds,
      ideal_cycle_time_seconds: station.ideal_cycle_time_seconds,
      context: showContext ? `${station.plant.name} / ${station.line.name}` : undefined,
    }));
  });

  /** Aggregate production by every configured plant, including plants with no recorded cycles yet. */
  readonly plantComparisonRows = computed<ComparisonRow[]>(() => {
    const summary = this.summary();
    if (!summary || summary.scope.level !== 'all') return [];

    const grouped = new Map<number, {
      id: number; name: string; total: number; fail: number; cycleSamples: number;
      weightedCycleTotal: number;
    }>();
    for (const plant of this.plants()) {
      grouped.set(plant.id, {
        id: plant.id, name: plant.name, total: 0, fail: 0,
        cycleSamples: 0, weightedCycleTotal: 0,
      });
    }

    for (const station of summary.stations) {
      const plant = grouped.get(station.plant.id);
      if (!plant) continue;
      plant.total += station.pass;
      plant.fail += station.fail;
      plant.cycleSamples += station.cycle_time_samples;
      if (station.avg_cycle_time_seconds !== null && station.cycle_time_samples > 0) {
        plant.weightedCycleTotal += station.avg_cycle_time_seconds * station.cycle_time_samples;
      }
    }

    return [...grouped.values()].map((plant) => ({
      id: plant.id,
      name: plant.name,
      total: plant.total,
      fail: plant.fail,
      pass_rate: (plant.total + plant.fail) > 0 ? (plant.total / (plant.total + plant.fail)) * 100 : null,
      avg_cycle_time_seconds: plant.cycleSamples > 0 ? plant.weightedCycleTotal / plant.cycleSamples : null,
      selectable: true,
    }));
  });

  /** Aggregate station metrics by production line for the plant-level comparison. */
  readonly lineComparisonRows = computed<ComparisonRow[]>(() => {
    const summary = this.summary();
    if (!summary || summary.scope.level !== 'plant') return [];
    const grouped = new Map<number, {
      id: number; name: string; total: number; fail: number; cycleSamples: number;
      weightedCycleTotal: number;
    }>();
    for (const station of summary.stations) {
      const line = grouped.get(station.line.id) ?? {
        id: station.line.id, name: station.line.name, total: 0, fail: 0,
        cycleSamples: 0, weightedCycleTotal: 0,
      };
      line.total += station.pass;
      line.fail += station.fail;
      line.cycleSamples += station.cycle_time_samples;
      if (station.avg_cycle_time_seconds !== null && station.cycle_time_samples > 0) {
        line.weightedCycleTotal += station.avg_cycle_time_seconds * station.cycle_time_samples;
      }
      grouped.set(station.line.id, line);
    }
    return [...grouped.values()].map((line) => ({
      id: line.id,
      name: line.name,
      total: line.total,
      fail: line.fail,
      pass_rate: (line.total + line.fail) > 0 ? (line.total / (line.total + line.fail)) * 100 : null,
      avg_cycle_time_seconds: line.cycleSamples > 0 ? line.weightedCycleTotal / line.cycleSamples : null,
      selectable: true,
    }));
  });

  readonly statusRows = computed(() => {
    const byStatus = this.summary()?.connectivity.by_status ?? {};
    return (Object.keys(STATUS_TEXT) as PlcStatus[]).map((status) => ({
      status, label: STATUS_TEXT[status], count: byStatus[status] ?? 0,
    }));
  });

  constructor() {
    this.route.queryParamMap.pipe(takeUntilDestroyed()).subscribe((params) => {
      const dateValue = params.get('date');
      const date = dateValue && /^\d{4}-\d{2}-\d{2}$/.test(dateValue) && dateValue !== this.today()
        ? dateValue
        : null;
      const hasScope = ['plantId', 'lineId', 'stationId'].some((key) => params.has(key));
      if (!dateValue && !hasScope) return;
      const current = this.filters();
      const next: DashboardFilters = {
        plantId: hasScope ? this.idOrNull(params.get('plantId') ?? '') : current.plantId,
        lineId: hasScope ? this.idOrNull(params.get('lineId') ?? '') : current.lineId,
        stationId: hasScope ? this.idOrNull(params.get('stationId') ?? '') : current.stationId,
        date,
      };
      this.applyFilters(next);
    });

    this.filters$.pipe(
      distinctUntilChanged(sameFilters),
      switchMap((filters) => timer(0, POLL_INTERVAL_MS).pipe(
        filter((tick) => tick === 0 || pageVisible()),
        exhaustMap(() => this.api.stationStatus(filters).pipe(
          timeout(REQUEST_TIMEOUT_MS),
          catchError(() => of(null)),
        )),
      )),
      takeUntilDestroyed(),
    ).subscribe((response) => this.stationStatus.set(response));

    timer(0, HIERARCHY_REFRESH_MS).pipe(
      switchMap(() => this.api.hierarchy().pipe(catchError((error) => {
        this.recordFailure(error);
        return EMPTY;
      }))),
      takeUntilDestroyed(),
    ).subscribe((hierarchy) => {
      this.hierarchy.set(hierarchy);
      const current = this.filters();
      if (hierarchy.scope_level === 'plant' && current.plantId === null && hierarchy.plants.length > 0) {
        this.applyFilters(withPlant(current, hierarchy.plants[0].id));
        return;
      }
      if (hierarchy.scope_level === 'line' && current.lineId === null) {
        const plant = hierarchy.plants.find((item) => item.id === current.plantId && item.lines.length > 0)
          ?? hierarchy.plants.find((item) => item.lines.length > 0);
        const line = plant?.lines[0];
        if (plant && line) {
          this.applyFilters({ ...withPlant(current, plant.id), lineId: line.id, stationId: null });
          return;
        }
      }
      if (hierarchy.plants.length === 1 && current.plantId === null) {
        this.applyFilters(withPlant(current, hierarchy.plants[0].id));
        return;
      }
      const sanitized = sanitizeFilters(hierarchy, this.filters());
      if (!sameFilters(sanitized, this.filters())) this.applyFilters(sanitized);
    });

    // One request set at a time: exhaustMap drops ticks while a refresh is in
    // flight, switchMap cancels it when the filters change.
    this.filters$.pipe(
      distinctUntilChanged(sameFilters),
      switchMap((filters) => timer(0, POLL_INTERVAL_MS).pipe(
        filter((tick) => tick === 0 || pageVisible()),
        exhaustMap(() => this.api.snapshot(filters).pipe(
          timeout(REQUEST_TIMEOUT_MS),
          map((data): PollResult => ({ filters, data, error: null })),
          catchError((error) => of<PollResult>({ filters, data: null, error })),
        )),
      )),
      takeUntilDestroyed(),
    ).subscribe((result) => this.onResult(result));

    this.filters$.pipe(
      map((filters) => ({ filters, key: [filters.plantId, filters.lineId, filters.stationId].join(':') })),
      distinctUntilChanged((a, b) => a.key === b.key),
      switchMap(({ filters }) => this.api.monthlyProduction(filters, this.month()).pipe(catchError(() => of(null)))),
      takeUntilDestroyed(),
    ).subscribe((data) => this.monthlyData.set(data));

    interval(1000).pipe(takeUntilDestroyed()).subscribe(() => this.now.set(Date.now()));
  }

  private onResult(result: PollResult): void {
    if (result.error === null) {
      this.snapshot.set(result.data);
      this.snapshotFilters.set(result.filters);
      this.lastSuccessAt.set(Date.now());
      this.lastFailureAt.set(null);
      this.failureMessage.set('');
      this.authRequired.set(false);
      return;
    }
    this.recordFailure(result.error);
  }

  private recordFailure(error: unknown): void {
    this.lastFailureAt.set(Date.now());
    if (isAuthError(error)) {
      this.authRequired.set(true);
      this.snapshot.set(null);
      this.snapshotFilters.set(null);
      return;
    }
    const status = error instanceof HttpErrorResponse ? error.status : 0;
    const detail = error instanceof HttpErrorResponse ? error.error?.detail : null;
    this.failureMessage.set(
      status === 0
        ? 'The backend did not respond. Check that Django is running on port 8000.'
        : detail ?? `The backend returned an error (HTTP ${status}).`,
    );
    if (error instanceof HttpErrorResponse && error.status === 404) {
      // The selected plant, line or station was removed: fall back to all plants.
      this.applyFilters({ ...ALL_FILTERS, date: this.filters().date });
    }
  }

  private applyFilters(next: DashboardFilters): void {
    this.filters.set(next);
    this.expandedEvent.set(null);
    this.filters$.next(next);
  }

  private idOrNull(value: string): number | null {
    const id = Number(value);
    return value && Number.isInteger(id) && id > 0 ? id : null;
  }

  selectPlant(value: string): void {
    const plantId = this.idOrNull(value);
    const next = withPlant(this.filters(), plantId);
    if (this.hierarchy()?.scope_level === 'line' && plantId !== null) {
      const firstLine = findPlant(this.hierarchy(), plantId)?.lines[0];
      this.applyFilters(firstLine ? { ...next, lineId: firstLine.id, stationId: null } : next);
      return;
    }
    this.applyFilters(next);
  }
  selectLine(value: string): void { this.applyFilters(withLine(this.filters(), this.idOrNull(value))); }
  selectStation(value: string): void { this.applyFilters(withStation(this.filters(), this.idOrNull(value))); }

  selectDate(value: string): void {
    const date = /^\d{4}-\d{2}-\d{2}$/.test(value) && value !== this.today() ? value : null;
    this.applyFilters({ ...this.filters(), date });
  }

  showToday(): void { this.applyFilters({ ...this.filters(), date: null }); }

  selectMonth(value: string): void {
    if (!/^\d{4}-\d{2}$/.test(value)) return;
    this.month.set(value);
    this.api.monthlyProduction(this.filters(), value).pipe(catchError(() => of(null))).subscribe((data) => this.monthlyData.set(data));
  }

  /** Breadcrumb navigation back up the hierarchy. */
  goTo(level: 'all' | 'plant' | 'line'): void {
    const current = this.filters();
    const scopeLevel = this.hierarchy()?.scope_level;
    if (level === 'all') {
      if (scopeLevel === 'plant' && this.plants().length) {
        this.applyFilters(withPlant(current, this.plants()[0].id));
      } else if (scopeLevel === 'line') {
        const plant = findPlant(this.hierarchy(), current.plantId) ?? this.plants()[0];
        const line = plant?.lines[0];
        if (plant && line) this.applyFilters({ ...withPlant(current, plant.id), lineId: line.id, stationId: null });
      } else {
        this.applyFilters(withPlant(current, null));
      }
    } else if (level === 'plant') {
      if (scopeLevel === 'line') {
        const plant = findPlant(this.hierarchy(), current.plantId);
        const line = plant?.lines[0];
        if (plant && line) this.applyFilters({ ...withPlant(current, plant.id), lineId: line.id, stationId: null });
      } else {
        this.applyFilters(withPlant(current, current.plantId));
      }
    } else {
      this.applyFilters(withLine(current, current.lineId));
    }
  }

  /** Drill down from a station comparison row to that station. */
  openStation(stationId: number): void {
    const station = this.summary()?.stations.find((item) => item.id === stationId);
    if (!station) return;
    this.applyFilters({
      plantId: station.plant.id, lineId: station.line.id, stationId: station.id, date: this.filters().date,
    });
  }

  /** Drill down from the all-plants comparison to the selected plant. */
  openPlant(plantId: number): void {
    if (!this.hierarchy()?.plants.some((item) => item.id === plantId)) return;
    this.applyFilters({ ...withPlant(this.filters(), plantId), date: this.filters().date });
  }

  /** Drill down from a plant-level line comparison to the selected line. */
  openLine(lineId: number): void {
    const plantId = this.filters().plantId;
    const line = this.selectedPlant()?.lines.find((item) => item.id === lineId);
    if (!plantId || !line) return;
    this.applyFilters({ plantId, lineId: line.id, stationId: null, date: this.filters().date });
  }

  openChart(chart: string): void { this.selectedChart.set(chart); }

  closeChart(): void { this.selectedChart.set(null); }

  toggleEvent(uuid: string): void {
    this.expandedEvent.set(this.expandedEvent() === uuid ? null : uuid);
  }

  failureColor(code: string): string { return failureReasonColor(code); }

  setActiveFailureReason(code: string): void { this.activeFailureReasonCode.set(code); }
  clearActiveFailureReason(): void { this.activeFailureReasonCode.set(null); }

  onFailurePiePointer(event: PointerEvent): void {
    const reasons = this.failureReasons();
    const total = this.failureReasonTotal();
    const element = event.currentTarget as HTMLElement;
    const rect = element.getBoundingClientRect();
    if (!total || !rect.width || !rect.height) {
      this.clearActiveFailureReason();
      return;
    }
    const radius = Math.min(rect.width, rect.height) / 2;
    const dx = event.clientX - (rect.left + rect.width / 2);
    const dy = event.clientY - (rect.top + rect.height / 2);
    const distance = Math.hypot(dx, dy);
    if (distance < radius * 0.54 || distance > radius) {
      this.clearActiveFailureReason();
      return;
    }
    const angle = (Math.atan2(dy, dx) * 180 / Math.PI + 450) % 360;
    let cursor = 0;
    let selected: FailureReason | null = null;
    for (const reason of reasons) {
      const sweep = (reason.count / total) * 360;
      if (angle >= cursor && angle < cursor + sweep) {
        selected = reason;
        break;
      }
      cursor += sweep;
    }
    this.activeFailureReasonCode.set(selected?.code ?? null);
  }

  calibrationPerPiece(): string {
    const value = this.avgCalibrationPerPiece();
    return value === null ? '—' : value.toFixed(2);
  }

  oeeDisplay(): string {
    const value = this.oeeMetrics()?.value;
    return value === null || value === undefined ? '—' : `${value.toFixed(1)}%`;
  }

  oeePercent(value: number | null | undefined): string {
    return value === null || value === undefined ? '—' : `${value.toFixed(1)}%`;
  }

  oeeDuration(value: number | null | undefined): string {
    return value === null || value === undefined ? '—' : this.duration(value);
  }

  oeeSubtext(): string {
    const metrics = this.oeeMetrics();
    if (!metrics) return 'Awaiting station metrics';
    if (metrics.reason) return metrics.reason;
    return 'Availability × Performance × Quality · breakdown below';
  }

  /** Compare the measured station average with its backend-entered cycle time. */
  cycleTimeComparison(actual: number | null, inputted: number | null): string {
    if (actual === null || actual === undefined) return 'No measured average yet';
    if (inputted === null || inputted === undefined || inputted <= 0) return 'No valid backend cycle time entered';
    const difference = actual - inputted;
    if (Math.abs(difference) < 0.005) return 'Actual average matches the inputted cycle time';
    const direction = difference > 0 ? 'slower' : 'faster';
    const sign = difference > 0 ? '+' : '−';
    const percentage = (Math.abs(difference) / inputted * 100).toFixed(1);
    return `Actual is ${Math.abs(difference).toFixed(2)} s ${direction} (${sign}${percentage}% vs input)`;
  }

  clock(iso: string | null | undefined, withSeconds = true): string {
    return formatClock(iso, this.timezone(), withSeconds);
  }

  age(iso: string | null | undefined): string {
    return relativeAge(iso, this.now());
  }

  tagEntries(values: Record<string, number> | undefined): { name: string; value: number }[] {
    return Object.entries(values ?? {}).map(([name, value]) => ({ name, value }));
  }

  plcTrack(_: number, plc: LivePlc): number { return plc.id; }
}
