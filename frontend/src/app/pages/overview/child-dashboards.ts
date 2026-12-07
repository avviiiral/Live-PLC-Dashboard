import { ChangeDetectionStrategy, Component, DestroyRef, effect, inject, input, signal, untracked } from '@angular/core';
import { takeUntilDestroyed } from '@angular/core/rxjs-interop';
import { catchError, forkJoin, of, switchMap, timer } from 'rxjs';
import { DashboardFilters, DashboardService, BreakdownItem, Summary, Hourly, MachineUtilization, ProductionInactivityStatus } from '../../services/dashboard.service';
import { HourlyChart } from './charts/hourly-chart';
import { DistributionChart } from './charts/distribution-chart';
import { HourlyFailureChart } from './charts/hourly-failure-chart';
import { CycleTimeChart } from './charts/cycle-time-chart';
import { formatCount, formatDuration, formatSeconds } from './format';

type ChildLevel = 'plant' | 'line' | 'station';
interface ChildDashboard {
  id: number;
  name: string;
  summary: Summary | null;
  hourly: Hourly | null;
  machine: MachineUtilization | null;
  loading: boolean;
  error: boolean;
  inactivitySeconds: number | null;
  inactivityStation: string | null;
}
@Component({
  selector: 'app-child-dashboards',
  standalone: true,
  changeDetection: ChangeDetectionStrategy.OnPush,
  imports: [HourlyChart, DistributionChart, HourlyFailureChart, CycleTimeChart],
  template: `
    <section class="child-overviews" aria-label="Detailed child dashboards">
      <header class="section-heading">
        <div><h2>{{ heading() }}</h2><p>Each section is calculated from that plant, line or station's own production events and configuration</p></div>
        <span>Auto-refresh · 15 seconds</span>
      </header>
      @for (item of dashboards(); track item.id) {
        <article class="child-card">
          <header class="child-heading"><div><h3>{{ item.name }}</h3><p>{{ childContext(item.id) }}</p></div>
            @if (item.loading) { <span class="loading">Loading analytics…</span> }
            @else if (item.error) { <span class="error">Analytics unavailable · retrying</span> }
            @else { <span class="live">Live child analytics</span> }
          </header>
          @if (item.summary; as s) {
            <div class="metrics">
              <div><small>Total Cycle</small><strong>{{ count(s.production.total) }}</strong></div>
              <div><small>PASS</small><strong>{{ count(s.production.pass) }}</strong><em>{{ s.production.pass_rate ?? 0 }}% pass rate</em></div>
              <div><small>FAIL</small><strong>{{ count(s.production.fail) }}</strong></div>
              <div><small>Average cycle time</small><strong>{{ seconds(s.production.avg_cycle_time_seconds) }}</strong><em>{{ count(s.production.cycle_time_samples) }} measured samples</em></div>
              <div><small>Inputted cycle time</small><strong>{{ seconds(s.ideal.ideal_cycle_time_seconds) }}</strong><em>{{ s.ideal.configured ? 'PLC Configuration' : 'Not configured' }}</em></div>
              <div><small>Production inactivity</small><strong>{{ item.inactivitySeconds === null ? 'No data' : duration(item.inactivitySeconds) }}</strong><em>{{ item.inactivityStation ? 'Longest at ' + item.inactivityStation : 'Since latest PASS/FAIL' }}</em></div>
            </div>
            <div class="charts">
              <section class="panel"><h4>Hourly production</h4><app-hourly-chart [buckets]="item.hourly?.buckets ?? []" [target]="item.hourly?.target_units_per_hour ?? null" emptyMessage="No production recorded for this child in the selected period." /></section>
              <section class="panel"><h4>PASS / FAIL split</h4><app-distribution-chart [production]="s.production" /></section>
              <section class="panel"><h4>Hourly failures by reason</h4><app-hourly-failure-chart [buckets]="item.hourly?.buckets ?? []" /></section>
              <section class="panel"><h4>Average cycle time per hour</h4><app-cycle-time-chart [buckets]="item.hourly?.buckets ?? []" [ideal]="s.ideal.ideal_cycle_time_seconds" /></section>
              <section class="panel failure"><h4>Failure reason split</h4>
                <p>{{ count(s.failure_analysis.failed_events) }} failed products · {{ count(s.failure_analysis.failed_test_occurrences) }} failed test occurrences</p>
                @if (s.failure_analysis.reasons.length) {
                  <ul>@for (reason of s.failure_analysis.reasons; track reason.code) {
                    @if (reason.count > 0) { <li><span>{{ reason.name }}</span><b>{{ count(reason.count) }}</b><small>{{ reason.percentage }}%</small></li> }
                  }</ul>
                } @else { <p class="muted">No classified failure reasons in this period.</p> }
              </section>
              @if (item.machine?.status === 'available' && item.machine; as machine) {
                <section class="panel machine"><h4>Physical machine state</h4>
                  <div class="machine-metrics"><span>Running <b>{{ duration(machine.summary.running_seconds ?? 0) }}</b></span>
                    <span>Idle <b>{{ duration(machine.summary.idle_seconds ?? 0) }}</b></span>
                    <span>Utilization <b>{{ machine.summary.utilization_percent ?? 0 }}%</b></span>
                    <span>Unknown <b>{{ duration(machine.summary.unknown_seconds ?? 0) }}</b></span></div>
                  <p>Based only on configured machine-state PLC tags; production-result gaps are not treated as physical idle time.</p>
                </section>
              }
            </div>
          }
        </article>
      }
      @if (!dashboards().length) { <p class="empty">No active {{ childNoun() }} are configured in this scope.</p> }
    </section>
  `,
  styles: [`
    :host{display:block}.child-overviews{margin:22px 0}.section-heading{display:flex;justify-content:space-between;gap:16px;align-items:end;margin-bottom:12px}.section-heading h2{font-size:18px;margin:0}.section-heading p,.section-heading>span{font-size:12px;color:#68736a;margin:4px 0 0}
    .child-card{background:#f8faf7;border:1px solid #dfe6dd;border-radius:12px;padding:16px;margin:14px 0}.child-heading{display:flex;justify-content:space-between;align-items:center;gap:12px;margin-bottom:12px}.child-heading h3{font-size:16px;margin:0}.child-heading p{font-size:11px;color:#69756b;margin:4px 0 0}.live{color:#28734d;font-size:11px}.loading,.muted{color:#758076;font-size:11px}.error{color:#a34832;font-size:11px}
    .metrics{display:grid;grid-template-columns:repeat(auto-fit,minmax(145px,1fr));background:#202b25;color:#f2f5f1;border-radius:9px;overflow:hidden;margin-bottom:12px}.metrics>div{display:grid;gap:5px;padding:13px;border-right:1px solid #39463e;border-bottom:1px solid #39463e}.metrics small{color:#b6c2b8;font-size:11px}.metrics strong{font-size:21px;font-variant-numeric:tabular-nums}.metrics em{font-size:10px;color:#aab8ad;font-style:normal}
    .charts{display:grid;grid-template-columns:repeat(2,minmax(0,1fr));gap:10px}.panel{background:white;border:1px solid #e3e8e1;border-radius:8px;padding:14px;min-width:0}.panel h4{font-size:13px;margin:0 0 10px}.panel p{font-size:11px;color:#69756b}.failure ul{list-style:none;margin:8px 0;padding:0}.failure li{display:grid;grid-template-columns:1fr auto 42px;gap:10px;padding:7px 0;border-bottom:1px solid #edf0eb;font-size:11px}.failure li small{text-align:right;color:#69756b}.machine{grid-column:1/-1}.machine-metrics{display:flex;flex-wrap:wrap;gap:18px}.machine-metrics span{display:grid;gap:4px;font-size:11px;color:#68736a}.machine-metrics b{font-size:16px;color:#29352e}.empty{padding:16px;background:#fff;border-radius:8px;color:#69756b;font-size:13px}
    @media(max-width:760px){.charts{grid-template-columns:1fr}.section-heading,.child-heading{align-items:flex-start;flex-direction:column}}
  `],
})
export class ChildDashboards {
  readonly level = input.required<ChildLevel>();
  readonly items = input<BreakdownItem[]>([]);
  readonly filters = input.required<DashboardFilters>();
  readonly statuses = input<ProductionInactivityStatus[]>([]);
  readonly dashboards = signal<ChildDashboard[]>([]);
  private readonly api = inject(DashboardService);
  private readonly destroyRef = inject(DestroyRef);
  protected readonly count = formatCount;
  protected readonly duration = formatDuration;
  protected readonly seconds = formatSeconds;

  constructor() {
    effect((onCleanup) => {
      // Parent overview refreshes its snapshot every 4 seconds and supplies a new
      // breakdown array each time. Read that array untracked so child dashboards
      // do not tear down and restart their polling on every parent refresh.
      const items = untracked(() => this.items());
      const filters = this.filters();
      const level = this.level();
      if (!items.length) { this.dashboards.set([]); return; }
      this.dashboards.set(items.map((item) => ({
        id: item.id, name: item.name, summary: null, hourly: null, machine: null, loading: true,
        error: false, ...this.inactivityFor(item.id, untracked(() => this.statuses()), level),
      })));
      const sub = timer(0, 15000).pipe(
        switchMap(() => forkJoin(items.map((item) => {
          const childFilters: DashboardFilters = level === 'plant'
            ? { plantId: item.id, lineId: null, stationId: null, date: filters.date }
            : level === 'line'
              ? { plantId: filters.plantId, lineId: item.id, stationId: null, date: filters.date }
              : { plantId: filters.plantId, lineId: filters.lineId, stationId: item.id, date: filters.date };
          return forkJoin({
            summary: this.api.summary(childFilters),
            hourly: this.api.hourly(childFilters),
            machine: this.api.machineUtilization(childFilters).pipe(catchError(() => of(null))),
          }).pipe(catchError(() => of(null)));
        }))),
        takeUntilDestroyed(this.destroyRef),
      ).subscribe((results) => {
        this.dashboards.set(items.map((item, index) => {
          const result = results[index] as any;
          return {
            id: item.id, name: item.name, summary: result?.summary ?? null, hourly: result?.hourly ?? null,
            machine: result?.machine ?? null, loading: false, error: !result,
            ...this.inactivityFor(item.id, untracked(() => this.statuses()), level),
          };
        }));
      });
      onCleanup(() => sub.unsubscribe());
    });
  }

  heading(): string { return this.level() === 'plant' ? 'Plant-wise production dashboards' : this.level() === 'line' ? 'Line-wise production dashboards' : 'Station-wise production dashboards'; }
  childNoun(): string { return this.level() === 'plant' ? 'plants' : this.level() === 'line' ? 'lines' : 'stations'; }
  childContext(id: number): string {
    const item = this.items().find((entry) => entry.id === id);
    return item ? (item.is_active ? 'Active configuration' : 'Inactive configuration · historical production') : '';
  }
  private inactivityFor(id: number, statuses: ProductionInactivityStatus[], level: ChildLevel) {
    const matched = statuses.filter((status) => level === 'plant' ? status.plant.id === id : level === 'line' ? status.line.id === id : status.station.id === id);
    const measured = matched.filter((status) => status.elapsed_seconds !== null)
      .sort((a, b) => (b.elapsed_seconds ?? 0) - (a.elapsed_seconds ?? 0))[0];
    return { inactivitySeconds: measured?.elapsed_seconds ?? null, inactivityStation: measured?.station.name ?? null };
  }
}
