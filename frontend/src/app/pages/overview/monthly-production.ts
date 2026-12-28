import { ChangeDetectionStrategy, Component, computed, inject, signal } from '@angular/core';
import { Router } from '@angular/router';
import { takeUntilDestroyed } from '@angular/core/rxjs-interop';
import { catchError, distinctUntilChanged, finalize, forkJoin, map, of, Subject, switchMap } from 'rxjs';
import {
  DashboardFilters,
  DashboardService,
  Hierarchy,
  MonthlyDay,
  MonthlyProduction,
} from '../../services/dashboard.service';
import {
  findLine,
  findPlant,
  findStation,
  withLine,
  withPlant,
  withStation,
} from './dashboard-state';
import { MonthlyProductionChart } from './charts/monthly-production-chart';
import { MonthlyPassAreaChart } from './charts/monthly-pass-area-chart';

interface MonthlyQuery {
  filters: DashboardFilters;
  month: string;
}

interface DailyProductionRow extends MonthlyDay {
  weekday: string;
  passRate: number | null;
  cumulativePass: number;
}

function localMonth(): string {
  const now = new Date();
  return `${now.getFullYear()}-${String(now.getMonth() + 1).padStart(2, '0')}`;
}

function previousMonth(value: string): string {
  const [year, month] = value.split('-').map(Number);
  const date = new Date(Date.UTC(year, month - 2, 1));
  return `${date.getUTCFullYear()}-${String(date.getUTCMonth() + 1).padStart(2, '0')}`;
}

function daysInMonth(value: string): number {
  const [year, month] = value.split('-').map(Number);
  return new Date(Date.UTC(year, month, 0)).getUTCDate();
}

function sameQuery(a: MonthlyQuery, b: MonthlyQuery): boolean {
  return a.month === b.month &&
    a.filters.plantId === b.filters.plantId &&
    a.filters.lineId === b.filters.lineId &&
    a.filters.stationId === b.filters.stationId;
}

@Component({
  selector: 'app-monthly-production-page',
  standalone: true,
  changeDetection: ChangeDetectionStrategy.OnPush,
  imports: [MonthlyProductionChart, MonthlyPassAreaChart],
  templateUrl: './monthly-production.html',
  styleUrl: './monthly-production.scss',
})
export class MonthlyProductionPage {
  private readonly api = inject(DashboardService);
  private readonly router = inject(Router);
  private readonly query$ = new Subject<MonthlyQuery>();

  readonly hierarchy = signal<Hierarchy | null>(null);
  readonly filters = signal<DashboardFilters>({
    plantId: null,
    lineId: null,
    stationId: null,
    date: null,
  });
  readonly month = signal(localMonth());
  readonly currentMonth = localMonth();
  readonly monthly = signal<MonthlyProduction | null>(null);
  readonly previousMonthly = signal<MonthlyProduction | null>(null);
  readonly loading = signal(true);
  readonly error = signal('');

  readonly plants = computed(() => this.hierarchy()?.plants ?? []);
  readonly lines = computed(() =>
    findPlant(this.hierarchy(), this.filters().plantId)?.lines ?? [],
  );
  readonly stations = computed(() => {
    const selected = this.filters();
    return findLine(this.hierarchy(), selected.plantId, selected.lineId)?.stations ?? [];
  });
  readonly selectedPlant = computed(() =>
    findPlant(this.hierarchy(), this.filters().plantId),
  );
  readonly selectedLine = computed(() =>
    findLine(this.hierarchy(), this.filters().plantId, this.filters().lineId),
  );
  readonly selectedStation = computed(() => {
    const selected = this.filters();
    return findStation(this.hierarchy(), selected.plantId, selected.lineId, selected.stationId);
  });

  readonly monthLabel = computed(() => {
    const [year, month] = this.month().split('-').map(Number);
    return new Intl.DateTimeFormat('en-IN', {
      month: 'long',
      year: 'numeric',
      timeZone: 'UTC',
    }).format(new Date(Date.UTC(year, month - 1, 1)));
  });

  readonly previousMonthLabel = computed(() => {
    const [year, month] = previousMonth(this.month()).split('-').map(Number);
    return new Intl.DateTimeFormat('en-IN', {
      month: 'long',
      year: 'numeric',
      timeZone: 'UTC',
    }).format(new Date(Date.UTC(year, month - 1, 1)));
  });

  readonly comparisonDay = computed(() => {
    if (this.month() !== this.currentMonth) return daysInMonth(this.month());
    const now = new Date();
    return Math.min(now.getDate(), daysInMonth(previousMonth(this.month())));
  });

  readonly currentComparisonTotal = computed(() => {
    const cutoff = this.comparisonDay();
    return (this.monthly()?.days ?? []).filter((day) => day.day <= cutoff)
      .reduce((total, day) => total + day.total, 0);
  });

  readonly previousComparisonTotal = computed(() => {
    const cutoff = this.comparisonDay();
    return (this.previousMonthly()?.days ?? []).filter((day) => day.day <= cutoff)
      .reduce((total, day) => total + day.total, 0);
  });

  readonly monthOverMonthChange = computed(() => {
    const previous = this.previousComparisonTotal();
    return previous > 0 ? ((this.currentComparisonTotal() - previous) / previous) * 100 : null;
  });

  readonly targetAchievement = computed(() => {
    const target = this.monthly()?.target;
    return target?.status === 'available' && target.target && target.target > 0
      ? (this.monthly()!.totals.total / target.target) * 100
      : null;
  });

  readonly targetVariance = computed(() => {
    const target = this.monthly()?.target;
    return target?.status === 'available' && target.target !== null
      ? this.monthly()!.totals.total - target.target
      : null;
  });

  readonly passRate = computed(() => {
    const totals = this.monthly()?.totals;
    return totals && totals.total > 0 ? (totals.pass / totals.total) * 100 : null;
  });

  readonly dailyRows = computed<DailyProductionRow[]>(() => {
    let cumulativePass = 0;
    return (this.monthly()?.days ?? []).map((day) => {
      cumulativePass += day.pass;
      const [year, month, date] = day.date.split('-').map(Number);
      const utcDate = new Date(Date.UTC(year, month - 1, date));
      return {
        ...day,
        weekday: new Intl.DateTimeFormat('en-IN', {
          weekday: 'short',
          timeZone: 'UTC',
        }).format(utcDate),
        passRate: day.total > 0 ? (day.pass / day.total) * 100 : null,
        cumulativePass,
      };
    });
  });

  protected readonly number = new Intl.NumberFormat('en-IN', { maximumFractionDigits: 2 });
  protected readonly math = Math;

  constructor() {
    this.query$.pipe(
      distinctUntilChanged(sameQuery),
      switchMap(({ filters, month }) => {
        this.loading.set(true);
        this.monthly.set(null);
        this.previousMonthly.set(null);
        this.error.set('');
        const previous = previousMonth(month);
        return forkJoin({
          current: this.api.monthlyProduction(filters, month),
          previous: this.api.monthlyProduction(filters, previous),
        }).pipe(
          map(({ current, previous: previousData }) => ({
            data: current,
            previousData,
            error: '',
          })),
          catchError((error: unknown) => of({
            data: null,
            previousData: null,
            error: this.errorMessage(error),
          })),
          finalize(() => this.loading.set(false)),
        );
      }),
      takeUntilDestroyed(),
    ).subscribe((result) => {
      this.monthly.set(result.data);
      this.previousMonthly.set(result.previousData);
      this.error.set(result.error);
    });

    this.api.hierarchy().pipe(takeUntilDestroyed()).subscribe({
      next: (hierarchy) => {
        this.hierarchy.set(hierarchy);
        this.loadMonthly();
      },
      error: (error: unknown) => {
        this.loading.set(false);
        this.error.set(this.errorMessage(error));
      },
    });
  }

  openOverviewForDate(date: string): void {
    void this.router.navigate(['/overview'], {
      queryParams: {
        date,
        plantId: this.filters().plantId,
        lineId: this.filters().lineId,
        stationId: this.filters().stationId,
      },
    });
  }

  selectPlant(value: string): void {
    const plantId = this.idOrNull(value);
    let next = withPlant(this.filters(), plantId);
    if (this.hierarchy()?.scope_level === 'line' && plantId !== null) {
      const firstLine = findPlant(this.hierarchy(), plantId)?.lines[0];
      if (firstLine) next = { ...next, lineId: firstLine.id };
    }
    this.filters.set(next);
    this.loadMonthly();
  }

  selectLine(value: string): void {
    this.filters.set(withLine(this.filters(), this.idOrNull(value)));
    this.loadMonthly();
  }

  selectStation(value: string): void {
    this.filters.set(withStation(this.filters(), this.idOrNull(value)));
    this.loadMonthly();
  }

  selectMonth(value: string): void {
    if (!/^\d{4}-\d{2}$/.test(value) || value > this.currentMonth) return;
    this.month.set(value);
    this.loadMonthly();
  }

  displayDate(value: string): string {
    const [year, month, day] = value.split('-').map(Number);
    return new Intl.DateTimeFormat('en-IN', {
      day: '2-digit',
      month: 'short',
      year: 'numeric',
      timeZone: 'UTC',
    }).format(new Date(Date.UTC(year, month - 1, day)));
  }

  displayPercent(value: number | null): string {
    return value === null ? '—' : `${value.toFixed(1)}%`;
  }

  displayNumber(value: number | null): string {
    return value === null ? '—' : this.number.format(value);
  }

  private loadMonthly(): void {
    this.query$.next({ filters: this.filters(), month: this.month() });
  }

  private idOrNull(value: string): number | null {
    const id = Number(value);
    return value && Number.isInteger(id) && id > 0 ? id : null;
  }

  private errorMessage(error: unknown): string {
    const detail = (error as { error?: { detail?: unknown } })?.error?.detail;
    return typeof detail === 'string'
      ? detail
      : 'Monthly production data could not be loaded. Check the connection and try again.';
  }
}
