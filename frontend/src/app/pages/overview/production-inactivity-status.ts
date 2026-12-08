import { ChangeDetectionStrategy, Component, computed, input } from '@angular/core';
import { StationStatus } from '../../services/dashboard.service';
import { formatDuration, formatClock } from './format';

type ScopeLevel = 'all' | 'plant' | 'line' | 'station';
interface StatusRow { id: string; label: string; context: string; latest: StationStatus; }

@Component({
  selector: 'app-production-inactivity-status',
  standalone: true,
  changeDetection: ChangeDetectionStrategy.OnPush,
  template: `
    <section class="panel" aria-label="Station status overview">
      <header>
        <div><h2>Station Status</h2><p>{{ subtitle() }} · LIVE if a PLC records PASS/FAIL within 60 seconds</p></div>
        <div class="totals"><span class="live">{{ liveCount() }} LIVE</span><span class="idle">{{ idleCount() }} IDLE</span><span class="maintenance-total">{{ maintenanceCount() }} MAINTENANCE</span><span class="nodata">{{ noDataCount() }} NO DATA</span></div>
      </header>
      @if (rows().length) {
        <div class="status-list">
          @for (row of rows(); track row.id) {
            <article class="status-row" [class.is-idle]="row.latest.status === 'idle'" [class.is-no-data]="row.latest.status === 'no_data'" [class.is-maintenance]="row.latest.status === 'maintenance'">
              <div class="station"><strong>{{ row.label }}</strong><small>{{ row.context }}</small></div>
              <div class="activity">
                <span class="state" [attr.data-status]="row.latest.status">{{ row.latest.status === 'live' ? 'LIVE' : row.latest.status === 'idle' ? 'IDLE' : row.latest.status === 'maintenance' ? 'UNDER MAINTENANCE' : 'NO DATA' }}</span>
                @if (row.latest.status === 'maintenance' && row.latest.maintenance_until) {
                  <strong class="elapsed">Idle tracking paused</strong>
                  <small>Monitoring resumes {{ clock(row.latest.maintenance_until) }}</small>
                } @else if (row.latest.elapsed_seconds !== null) {
                  <strong class="elapsed">{{ format(row.latest.elapsed_seconds) }}</strong>
                  <small>Since last production result · {{ clock(row.latest.last_result_at) }}</small>
                } @else { <small>No production result recorded yet</small> }
              </div>
              <div class="connection"><small>PLC communication</small><strong [attr.data-connection]="row.latest.connection_status">{{ connectionLabel(row.latest.connection_status) }}</strong></div>
              @if (row.latest.status === 'idle' && row.latest.elapsed_seconds !== null && row.latest.elapsed_seconds >= 120) {
                <div class="alert-note">Idle for {{ format(row.latest.elapsed_seconds) }} · push alert due every 2 minutes</div>
              }
            </article>
          }
        </div>
      } @else { <p class="empty">No active stations are configured in this scope.</p> }
      <p class="note">Station production status and PLC communication health are independent. A recent result from any PLC keeps the station LIVE.</p>
    </section>
  `,
  styles: [`
    :host{display:block;margin-bottom:16px}.panel{background:#fff;border:1px solid #e3e8e1;border-radius:10px;padding:16px 18px}header{display:flex;justify-content:space-between;align-items:center;gap:12px;margin-bottom:12px}h2{margin:0;font-size:15px;font-weight:700}header p{margin:4px 0 0;color:#5d685f;font-size:12px}.totals{display:flex;gap:12px;flex-wrap:wrap;font-size:11px;font-weight:700}.live{color:#26734d}.idle{color:#a0601d}.nodata{color:#69756b}.status-list{display:grid;gap:8px}.status-row{display:grid;grid-template-columns:minmax(140px,1.1fr) minmax(190px,1.1fr) minmax(150px,.8fr);gap:12px;align-items:center;padding:10px 12px;border:1px solid #e3e8e1;border-radius:7px}.status-row.is-idle{border-left:4px solid #d78b35;background:#fffaf1}.status-row.is-no-data{background:#fafbf9}.status-row.is-maintenance{border-left:4px solid #b7791f;background:#fffaf0}.station,.activity,.connection{display:grid;gap:4px;min-width:0}.station strong{font-size:13px}.station small,.activity small,.connection small{font-size:11px;color:#68736a}.state{width:max-content;font-size:10px;font-weight:800;padding:4px 7px;border-radius:5px;background:#edf1ed;color:#58635b}.state[data-status=live]{background:#e8f4eb;color:#26734d}.state[data-status=idle]{background:#fff0d9;color:#985b13}.state[data-status=no_data]{background:#eef0ee;color:#68736a}.state[data-status=maintenance]{background:#fff0d4;color:#87530d}.maintenance-total{color:#87530d}.elapsed{font-size:18px;font-variant-numeric:tabular-nums;color:#26342b}.connection strong{font-size:12px;color:#435248}.connection strong[data-connection=connected]{color:#26734d}.connection strong[data-connection=stale],.connection strong[data-connection=error],.connection strong[data-connection=disconnected]{color:#a34832}.alert-note{grid-column:1/-1;color:#9a5e18;font-size:11px;font-weight:600}.empty,.note{color:#5d685f;font-size:12px}.note{margin:12px 0 0}@media(max-width:700px){header{align-items:flex-start;flex-direction:column}.status-row{grid-template-columns:1fr;gap:8px}.alert-note{grid-column:auto}}
  `],
})
export class ProductionInactivityStatusComponent {
  readonly statuses = input<StationStatus[]>([]);
  readonly scopeLevel = input<ScopeLevel>('all');
  readonly rows = computed<StatusRow[]>(() => {
    const level = this.scopeLevel();
    return this.statuses().map((item) => ({
      id: item.id,
      label: level === 'all' ? item.station.name : item.station.name,
      context: `${item.plant.name} / ${item.line.name}`,
      latest: item,
    })).sort((a, b) => a.label.localeCompare(b.label));
  });
  readonly liveCount = computed(() => this.statuses().filter((item) => item.status === 'live').length);
  readonly idleCount = computed(() => this.statuses().filter((item) => item.status === 'idle').length);
  readonly noDataCount = computed(() => this.statuses().filter((item) => item.status === 'no_data').length);
  readonly maintenanceCount = computed(() => this.statuses().filter((item) => item.status === 'maintenance').length);
  readonly subtitle = computed(() => ({ all: 'All active stations across every plant', plant: 'Stations in the selected plant', line: 'Stations in the selected production line', station: 'Selected station' } as Record<ScopeLevel, string>)[this.scopeLevel()]);
  format(value: number): string { return formatDuration(value); }
  clock(value: string | null): string { return value ? formatClock(value, 'Asia/Kolkata') : '—'; }
  connectionLabel(value: string): string { return ({ connected: 'Connected', stale: 'Stale', error: 'Connection error', disconnected: 'Disconnected', unknown: 'Unknown', no_plcs: 'No PLCs configured' } as Record<string,string>)[value] ?? value; }
}
