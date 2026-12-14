import { ChangeDetectionStrategy, Component, computed, input } from '@angular/core';
import { StationActivity, StationStatus } from '../../services/dashboard.service';
import { formatDuration, formatClock, formatPercent } from './format';

type ScopeLevel = 'all' | 'plant' | 'line' | 'station';
interface StatusRow { id: string; label: string; context: string; latest: StationStatus; }

const LABELS: Record<StationActivity, string> = {
  live: 'LIVE', idle: 'IDLE', maintenance: 'UNDER MAINTENANCE', outside_shift: 'OUTSIDE SHIFT',
  on_break: 'ON BREAK', no_data: 'NO DATA', not_configured: 'SCHEDULE NOT CONFIGURED',
};

@Component({
  selector: 'app-production-inactivity-status',
  standalone: true,
  changeDetection: ChangeDetectionStrategy.OnPush,
  template: `
    <section class="panel" aria-label="Station status overview">
      <header>
        <div><h2>Station Status</h2><p>{{ subtitle() }} · IDLE after each station's configured timeout in minutes of scheduled shift time without a PASS/FAIL result</p></div>
        <div class="totals">
          @for (total of totals(); track total.status) { <span [attr.data-status]="total.status">{{ total.count }} {{ total.label }}</span> }
        </div>
      </header>
      @if (rows().length) {
        <div class="status-list">
          @for (row of rows(); track row.id) {
            <article class="status-row" [attr.data-status]="row.latest.status">
              <div class="station"><strong>{{ row.label }}</strong><small>{{ row.context }}</small></div>
              <div class="activity">
                <span class="state" [attr.data-status]="row.latest.status">{{ label(row.latest.status) }}</span>
                @if (row.latest.status === 'maintenance' && row.latest.maintenance_until) {
                  <strong class="elapsed">Idle tracking paused</strong>
                  <small>Monitoring resumes {{ clock(row.latest.maintenance_until) }}</small>
                } @else if (row.latest.status === 'not_configured') {
                  <strong class="elapsed">Idle monitoring off</strong>
                  <small>{{ row.latest.configuration_issues.join(' ') }} Configure it on the Stations page.</small>
                } @else if (row.latest.active_idle_seconds !== null) {
                  <strong class="elapsed">{{ format(row.latest.active_idle_seconds) }}</strong>
                  <small>{{ clockNote(row.latest) }}</small>
                  <small>Last result {{ clock(row.latest.last_result_at) }} · timeout {{ row.latest.idle_timeout_minutes ?? 'not configured' }} min</small>
                } @else { <small>No production result recorded yet</small> }
              </div>
              <div class="shift-idle">
                <small>Idle this shift</small>
                <strong class="shift-idle-value">
                  {{ row.latest.current_shift_idle_seconds === null ? '—' : format(row.latest.current_shift_idle_seconds) }}
                </strong>
                <small>
                  {{ row.latest.current_shift_idle_percent === null ? 'No active shift' : formatPercent(row.latest.current_shift_idle_percent) + ' of scheduled shift time' }}
                </small>
              </div>
              <div class="connection"><small>PLC communication</small><strong [attr.data-connection]="row.latest.connection_status">{{ connectionLabel(row.latest.connection_status) }}</strong></div>
              @if (row.latest.status === 'idle') {
                <div class="alert-note">Idle for {{ format(row.latest.active_idle_seconds ?? 0) }} of scheduled time · push alert at the threshold, then every 2 minutes of scheduled time</div>
              }
            </article>
          }
        </div>
      } @else { <p class="empty">No active stations are configured in this scope.</p> }
      <p class="note">The idle clock counts only shift time outside breaks and maintenance. A result from any PLC of the station resets it; PLC communication health is shown separately.</p>
    </section>
  `,
  styles: [`
    :host{display:block;margin-bottom:16px}.panel{background:#fff;border:1px solid #e3e8e1;border-radius:10px;padding:16px 18px}header{display:flex;justify-content:space-between;align-items:center;gap:12px;margin-bottom:12px}h2{margin:0;font-size:15px;font-weight:700}header p{margin:4px 0 0;color:#5d685f;font-size:12px}.totals{display:flex;gap:12px;flex-wrap:wrap;font-size:11px;font-weight:700;color:#69756b}.totals [data-status=live]{color:#26734d}.totals [data-status=idle]{color:#a0601d}.totals [data-status=maintenance]{color:#87530d}.totals [data-status=not_configured]{color:#8d3f35}.status-list{display:grid;gap:8px}.status-row{display:grid;grid-template-columns:minmax(130px,1fr) minmax(170px,1.1fr) minmax(120px,.8fr) minmax(135px,.9fr);gap:12px;align-items:center;padding:10px 12px;border:1px solid #e3e8e1;border-radius:7px}.status-row[data-status=idle]{border-left:4px solid #d78b35;background:#fffaf1}.status-row[data-status=no_data],.status-row[data-status=outside_shift],.status-row[data-status=on_break]{background:#fafbf9}.status-row[data-status=maintenance]{border-left:4px solid #b7791f;background:#fffaf0}.status-row[data-status=not_configured]{border-left:4px solid #c9867c}.station,.activity,.connection{display:grid;gap:4px;min-width:0}.station strong{font-size:13px}.station small,.activity small,.connection small{font-size:11px;color:#68736a}.state{width:max-content;font-size:10px;font-weight:800;padding:4px 7px;border-radius:5px;background:#edf1ed;color:#58635b}.state[data-status=live]{background:#e8f4eb;color:#26734d}.state[data-status=idle]{background:#fff0d9;color:#985b13}.state[data-status=maintenance]{background:#fff0d4;color:#87530d}.state[data-status=on_break],.state[data-status=outside_shift]{background:#eaf0f7;color:#3d5878}.state[data-status=not_configured]{background:#fbecea;color:#8d3f35}.elapsed{font-size:18px;font-variant-numeric:tabular-nums;color:#26342b}.connection strong{font-size:12px;color:#435248}.connection strong[data-connection=connected]{color:#26734d}.connection strong[data-connection=stale],.connection strong[data-connection=error],.connection strong[data-connection=disconnected]{color:#a34832}.alert-note{grid-column:1/-1;color:#9a5e18;font-size:11px;font-weight:600}.empty,.note{color:#5d685f;font-size:12px}.note{margin:12px 0 0}@media(max-width:700px){header{align-items:flex-start;flex-direction:column}.status-row{grid-template-columns:repeat(2,minmax(0,1fr));gap:8px}.alert-note{grid-column:auto}}
  `],
})
export class ProductionInactivityStatusComponent {
  readonly statuses = input<StationStatus[]>([]);
  readonly scopeLevel = input<ScopeLevel>('all');
  readonly rows = computed<StatusRow[]>(() => this.statuses().map((item) => ({
    id: item.id,
    label: item.station.name,
    context: `${item.plant.name} / ${item.line.name}`,
    latest: item,
  })).sort((a, b) => a.label.localeCompare(b.label)));
  /** LIVE and IDLE always; other states only when a station is in them. */
  readonly totals = computed(() => (Object.keys(LABELS) as StationActivity[])
    .map((status) => ({ status, label: LABELS[status], count: this.statuses().filter((item) => item.status === status).length }))
    .filter((total) => total.count || total.status === 'live' || total.status === 'idle'));
  readonly subtitle = computed(() => ({ all: 'All active stations across every plant', plant: 'Stations in the selected plant', line: 'Stations in the selected production line', station: 'Selected station' } as Record<ScopeLevel, string>)[this.scopeLevel()]);
  label(status: StationActivity): string { return LABELS[status] ?? status; }
  clockNote(item: StationStatus): string {
    if (item.status === 'on_break' && item.current_break) return `Idle clock paused · ${item.current_break.name} until ${item.current_break.end_time}`;
    if (item.status === 'outside_shift') return 'Idle clock paused · outside shift';
    return `Scheduled idle time${item.current_shift ? ` · ${item.current_shift.name}` : ''}`;
  }
  format(value: number): string { return formatDuration(value); }
  formatPercent(value: number): string { return formatPercent(value, 2); }
  clock(value: string | null): string { return value ? formatClock(value, 'Asia/Kolkata') : '—'; }
  connectionLabel(value: string): string { return ({ connected: 'Connected', stale: 'Stale', error: 'Connection error', disconnected: 'Disconnected', unknown: 'Unknown', no_plcs: 'No PLCs configured' } as Record<string,string>)[value] ?? value; }
}
