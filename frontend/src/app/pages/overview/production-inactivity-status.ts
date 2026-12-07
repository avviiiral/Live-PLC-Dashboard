import { ChangeDetectionStrategy, Component, computed, input } from '@angular/core';

import { ProductionInactivityStatus } from '../../services/dashboard.service';
import { formatDuration, formatClock } from './format';

type ScopeLevel = 'all' | 'plant' | 'line' | 'station';
type GroupRow = {
  id: string;
  label: string;
  context: string;
  elapsedSeconds: number | null;
  latest: ProductionInactivityStatus | null;
  stationCount: number;
  noDataCount: number;
  thresholdMissingCount: number;
  activeCount: number;
};

@Component({
  selector: 'app-production-inactivity-status',
  standalone: true,
  changeDetection: ChangeDetectionStrategy.OnPush,
  template: `
    <section class="panel" aria-label="Production inactivity time">
      <header>
        <h2>Production inactivity</h2>
        <p>{{ subtitle() }} · refreshed with live dashboard polling</p>
      </header>
      @if (rows().length) {
        <div class="status-list">
          @for (row of rows(); track row.id) {
            <article class="status-row" [class.alert]="row.activeCount > 0" [class.no-data]="row.elapsedSeconds === null">
              <div class="station">
                <strong>{{ row.label }}</strong>
                <small>{{ row.context }}</small>
              </div>
              <div class="elapsed">
                @if (row.elapsedSeconds !== null && row.latest) {
                  <strong>{{ format(row.elapsedSeconds) }}</strong>
                  <small>Longest at {{ row.latest.station.name }} · last {{ row.latest.last_result }} {{ clock(row.latest.last_result_at) }}</small>
                } @else {
                  <strong>Not recorded</strong>
                  <small>No PASS/FAIL history in this {{ groupNoun() }}</small>
                }
              </div>
              <div class="threshold">
                @if (row.activeCount > 0) {
                  <span class="exceeded">{{ row.activeCount }} station(s) exceeded threshold</span>
                } @else if (row.thresholdMissingCount === row.stationCount) {
                  <span class="within">Alert threshold not configured</span>
                } @else {
                  <span class="within">No threshold exceeded</span>
                }
                <small>{{ row.noDataCount }} without production history · {{ row.thresholdMissingCount }} without threshold</small>
              </div>
            </article>
          }
        </div>
      } @else {
        <p class="empty">No active {{ groupNoun() }} or stations are configured in this scope.</p>
      }
      <p class="note">Group inactivity is the longest known time since PASS/FAIL at any station in that group. This is production-result inactivity, not confirmed physical machine idle time.</p>
    </section>
  `,
  styles: [`
    :host { display:block; margin-bottom:16px; }
    .panel { background:#fff; border:1px solid #e3e8e1; border-radius:10px; padding:16px 18px; }
    header { margin-bottom:12px; }
    h2 { margin:0; font-size:15px; font-weight:700; }
    header p { margin:4px 0 0; color:#5d685f; font-size:12px; }
    .status-list { display:grid; gap:8px; }
    .status-row { display:grid; grid-template-columns:minmax(130px,1fr) minmax(180px,1.2fr) minmax(160px,.9fr); gap:12px; align-items:center; padding:10px 12px; border:1px solid #e3e8e1; border-radius:7px; }
    .status-row.alert { border-left:4px solid #d78b35; background:#fffaf1; }
    .status-row.no-data { background:#fafbf9; }
    .station, .elapsed, .threshold { display:grid; gap:3px; min-width:0; }
    strong { font-size:13px; }
    .elapsed strong { font-size:18px; font-variant-numeric:tabular-nums; }
    small, .threshold span { color:#5d685f; font-size:11px; }
    .threshold span { font-weight:700; }
    .threshold .within { color:#3f6a3a; }
    .threshold .exceeded { color:#a0601d; }
    .empty, .note { color:#5d685f; font-size:12px; }
    .note { margin:12px 0 0; }
    @media (max-width:700px) { .status-row { grid-template-columns:1fr; gap:7px; } }
  `],
})
export class ProductionInactivityStatusComponent {
  readonly statuses = input<ProductionInactivityStatus[]>([]);
  readonly scopeLevel = input<ScopeLevel>('all');

  readonly rows = computed<GroupRow[]>(() => {
    const level = this.scopeLevel();
    const groups = new Map<string, ProductionInactivityStatus[]>();
    for (const item of this.statuses()) {
      const key = level === 'all' ? `plant:${item.plant.id}`
        : level === 'plant' ? `line:${item.line.id}`
        : `station:${item.station.id}`;
      const group = groups.get(key) ?? [];
      group.push(item);
      groups.set(key, group);
    }

    return [...groups.entries()].map(([id, items]) => {
      const label = level === 'all' ? items[0].plant.name
        : level === 'plant' ? items[0].line.name
        : items[0].station.name;
      const context = level === 'all' ? items[0].plant.code
        : level === 'plant' ? items[0].plant.name
        : `${items[0].plant.name} / ${items[0].line.name}`;
      const measured = items.filter((item): item is ProductionInactivityStatus & {
        elapsed_seconds: number; last_result_at: string; last_result: 'PASS' | 'FAIL';
      } => item.elapsed_seconds !== null && item.last_result_at !== null && item.last_result !== null);
      measured.sort((a, b) => b.elapsed_seconds - a.elapsed_seconds);
      const latest = measured[0] ?? null;
      return {
        id, label, context,
        elapsedSeconds: latest?.elapsed_seconds ?? null,
        latest,
        stationCount: items.length,
        noDataCount: items.filter((item) => item.status === 'no_data').length,
        thresholdMissingCount: items.filter((item) => item.threshold_seconds === null).length,
        activeCount: items.filter((item) => item.status === 'active').length,
      };
    }).sort((a, b) => a.label.localeCompare(b.label));
  });

  readonly subtitle = computed(() => ({
    all: 'Longest station inactivity grouped by plant',
    plant: 'Longest station inactivity grouped by production line',
    line: 'Inactivity for each station',
    station: 'Inactivity for the selected station',
  } as Record<ScopeLevel, string>)[this.scopeLevel()]);

  groupNoun(): string {
    return ({ all: 'plant', plant: 'line', line: 'station', station: 'station' } as Record<ScopeLevel, string>)[this.scopeLevel()];
  }

  format(seconds: number): string { return formatDuration(seconds); }
  clock(value: string | null): string { return value ? formatClock(value, 'Asia/Kolkata') : '—'; }
}
