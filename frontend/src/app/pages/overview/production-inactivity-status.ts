import { ChangeDetectionStrategy, Component, input } from '@angular/core';

import { ProductionInactivityStatus } from '../../services/dashboard.service';
import { formatDuration, formatClock } from './format';

@Component({
  selector: 'app-production-inactivity-status',
  standalone: true,
  changeDetection: ChangeDetectionStrategy.OnPush,
  template: `
    <section class="panel" aria-label="Production inactivity time">
      <header>
        <h2>Production inactivity</h2>
        <p>Current time − last PASS/FAIL timestamp · refreshed with live dashboard polling</p>
      </header>

      @if (statuses().length) {
        <div class="status-list">
          @for (item of statuses(); track item.station.id) {
            <article class="status-row" [class.alert]="item.status === 'active'">
              <div class="station">
                <strong>{{ item.station.name }}</strong>
                <small>{{ item.plant.name }} / {{ item.line.name }}</small>
              </div>
              <div class="elapsed">
                <strong>{{ format(item.elapsed_seconds) }}</strong>
                <small>Since last {{ item.last_result }} · {{ clock(item.last_result_at) }}</small>
              </div>
              <div class="threshold">
                <span>{{ item.status === 'active' ? 'Threshold exceeded' : 'Within threshold' }}</span>
                <small>Alert at {{ format(item.threshold_seconds) }}</small>
              </div>
            </article>
          }
        </div>
      } @else {
        <p class="empty">No configured station with a recorded PASS/FAIL baseline is available in this scope.</p>
      }
      <p class="note">This is production-result inactivity, not confirmed physical machine idle time.</p>
    </section>
  `,
  styles: [`
    :host { display:block; margin-bottom:16px; }
    .panel { background:#fff; border:1px solid #e3e8e1; border-radius:10px; padding:16px 18px; }
    header { margin-bottom:12px; }
    h2 { margin:0; font-size:15px; font-weight:700; }
    header p { margin:4px 0 0; color:#5d685f; font-size:12px; }
    .status-list { display:grid; gap:8px; }
    .status-row { display:grid; grid-template-columns:minmax(130px,1fr) minmax(180px,1.2fr) minmax(130px,.8fr); gap:12px; align-items:center; padding:10px 12px; border:1px solid #e3e8e1; border-radius:7px; }
    .status-row.alert { border-left:4px solid #d78b35; background:#fffaf1; }
    .station, .elapsed, .threshold { display:grid; gap:3px; min-width:0; }
    strong { font-size:13px; }
    .elapsed strong { font-size:18px; font-variant-numeric:tabular-nums; }
    small, .threshold span { color:#5d685f; font-size:11px; }
    .threshold span { font-weight:700; color:#3f6a3a; }
    .alert .threshold span { color:#a0601d; }
    .empty, .note { color:#5d685f; font-size:12px; }
    .note { margin:12px 0 0; }
    @media (max-width:700px) { .status-row { grid-template-columns:1fr; gap:7px; } }
  `],
})
export class ProductionInactivityStatusComponent {
  readonly statuses = input<ProductionInactivityStatus[]>([]);

  format(seconds: number): string { return formatDuration(seconds); }
  clock(value: string): string { return formatClock(value, 'Asia/Kolkata'); }
}
