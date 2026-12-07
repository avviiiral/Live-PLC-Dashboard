import {
  ChangeDetectionStrategy, Component, DestroyRef, ElementRef, computed, inject, input, signal,
} from '@angular/core';
import { MachineHour } from '../../../services/dashboard.service';
import { formatDuration, formatPercent, formatTick, niceTicks } from '../format';
import { CHART_HEIGHT, clamp, columnPath, trackWidth } from './chart-utils';

const MARGIN = { top: 14, right: 8, bottom: 30, left: 44 };
const SEGMENTS = ['running', 'idle', 'unknown'] as const;
type Segment = typeof SEGMENTS[number];

interface HourColumn {
  index: number;
  hour: MachineHour;
  bandX: number;
  center: number;
  paths: { segment: Segment; d: string }[];
  showLabel: boolean;
}

/** Running, idle and unknown machine time per reporting hour, stacked in minutes. */
@Component({
  selector: 'app-machine-state-chart',
  changeDetection: ChangeDetectionStrategy.OnPush,
  template: `
    <div class="viz-toolbar">
      <div class="viz-legend" aria-label="Legend">
        <span><i class="viz-swatch running"></i>Running</span>
        <span><i class="viz-swatch idle"></i>Idle</span>
        <span><i class="viz-swatch unknown"></i>Unknown / unmonitored</span>
      </div>
      <button type="button" class="viz-toggle" (click)="showTable.set(!showTable())" [attr.aria-pressed]="showTable()">
        {{ showTable() ? 'Chart view' : 'Table view' }}
      </button>
    </div>
    @if (!configured()) {
      <div class="viz-empty" role="status">
        <strong>Machine state tag not configured</strong>
        <span>Give one tag per PLC the <code>machine_state</code> role and set its running and stopped values in PLC Configuration. Production event gaps are never shown as machine idle time.</span>
      </div>
    } @else if (showTable()) {
      <div class="viz-table-wrap">
        <table class="viz-table">
          <thead><tr><th scope="col">Hour</th><th scope="col">Running</th><th scope="col">Idle</th><th scope="col">Unknown</th><th scope="col">Utilization</th><th scope="col">Idle %</th></tr></thead>
          <tbody>
            @for (hour of hours(); track hour.hour_start) {
              <tr [class.muted]="!hour.monitored_seconds">
                <th scope="row">{{ hour.label }}</th><td>{{ duration(hour.running_seconds) }}</td><td>{{ duration(hour.idle_seconds) }}</td>
                <td>{{ duration(hour.unknown_seconds) }}</td><td>{{ percent(hour.utilization_percent) }}</td><td>{{ percent(hour.idle_percent) }}</td>
              </tr>
            }
          </tbody>
        </table>
      </div>
    } @else {
      <div class="viz-plot" tabindex="0" role="img" [attr.aria-label]="ariaLabel()"
           (keydown)="onKey($event)" (blur)="active.set(null)" (pointerleave)="active.set(null)">
        <svg [attr.width]="width()" [attr.height]="height" [attr.viewBox]="'0 0 ' + width() + ' ' + height" aria-hidden="true">
          @for (tick of ticks(); track tick.value) {
            <line class="viz-grid" [attr.x1]="margin.left" [attr.x2]="width() - margin.right" [attr.y1]="tick.y" [attr.y2]="tick.y" />
            <text class="viz-tick" [attr.x]="margin.left - 8" [attr.y]="tick.y + 3.5" text-anchor="end">{{ tick.label }}</text>
          }
          @for (column of columns(); track column.hour.hour_start) {
            @for (part of column.paths; track part.segment) {
              <path [attr.class]="'seg ' + part.segment" [attr.d]="part.d" [class.dim]="active() !== null && active() !== column.index" />
            }
            @if (column.showLabel) {
              <text class="viz-tick" [attr.x]="column.center" [attr.y]="height - 10" text-anchor="middle">{{ column.hour.label.slice(0, 5) }}</text>
            }
            <rect class="viz-hit" [attr.x]="column.bandX" [attr.y]="margin.top" [attr.width]="band()" [attr.height]="plotHeight()"
                  (pointerenter)="active.set(column.index)" />
          }
          <line class="viz-axis" [attr.x1]="margin.left" [attr.x2]="width() - margin.right" [attr.y1]="baseline()" [attr.y2]="baseline()" />
        </svg>
        @if (activeColumn(); as column) {
          <div class="viz-tooltip" [style.left.px]="column.center" [class.flip]="column.center > width() - 190">
            <div class="viz-tooltip-title">{{ column.hour.label }}{{ column.hour.is_current ? ' (current hour)' : '' }}</div>
            <div class="viz-tooltip-row"><strong>{{ duration(column.hour.running_seconds) }}</strong><span><i class="viz-swatch running"></i> running</span></div>
            <div class="viz-tooltip-row"><strong>{{ duration(column.hour.idle_seconds) }}</strong><span><i class="viz-swatch idle"></i> idle</span></div>
            <div class="viz-tooltip-row"><strong>{{ duration(column.hour.unknown_seconds) }}</strong><span><i class="viz-swatch unknown"></i> unknown</span></div>
            <div class="viz-tooltip-row"><strong>{{ percent(column.hour.utilization_percent) }}</strong><span>utilization</span></div>
          </div>
        }
      </div>
      <p class="viz-note">Minutes of machine time per hour{{ machines() > 1 ? ', summed over ' + machines() + ' machines' : '' }}. Unknown time is excluded from utilization.</p>
    }
  `,
  styles: [`
    :host { display:block; min-width:0; }
    .seg.running, .viz-swatch.running { fill:#2a9d8f; background:#2a9d8f; }
    .seg.idle, .viz-swatch.idle { fill:#d78b35; background:#d78b35; }
    .seg.unknown, .viz-swatch.unknown { fill:#c9d0c7; background:#c9d0c7; }
    .dim { opacity:.45; }
  `],
})
export class MachineStateChart {
  readonly hours = input.required<MachineHour[]>();
  readonly configured = input(true);
  readonly machines = input(1);

  protected readonly margin = MARGIN;
  protected readonly height = CHART_HEIGHT;
  protected readonly width = signal(720);
  protected readonly active = signal<number | null>(null);
  protected readonly showTable = signal(false);
  protected readonly duration = formatDuration;
  protected readonly percent = formatPercent;

  protected readonly plotHeight = computed(() => CHART_HEIGHT - MARGIN.top - MARGIN.bottom);
  protected readonly baseline = computed(() => MARGIN.top + this.plotHeight());
  protected readonly band = computed(() =>
    Math.max(1, (this.width() - MARGIN.left - MARGIN.right) / Math.max(1, this.hours().length)));
  private readonly tickValues = computed(() =>
    niceTicks(Math.max(60 * this.machines(), ...this.hours().map((hour) => (hour.elapsed_seconds ?? 0) / 60)), 4, true));
  private readonly yMax = computed(() => this.tickValues()[this.tickValues().length - 1]);
  protected readonly ticks = computed(() => this.tickValues().map((value) => ({ value, label: formatTick(value), y: this.y(value) })));

  protected readonly columns = computed<HourColumn[]>(() => {
    const band = this.band();
    const barWidth = clamp(band * 0.62, 2, 24);
    const labelEvery = Math.max(1, Math.ceil(40 / band));
    return this.hours().map((hour, index) => {
      const bandX = MARGIN.left + index * band;
      const x = bandX + (band - barWidth) / 2;
      const seconds = { running: hour.running_seconds, idle: hour.idle_seconds, unknown: hour.unknown_seconds };
      const filled = SEGMENTS.filter((segment) => (seconds[segment] ?? 0) > 0);
      let bottom = this.baseline();
      const paths = filled.map((segment) => {
        const top = bottom - (this.baseline() - this.y(seconds[segment]! / 60));
        const d = columnPath(x, top, barWidth, bottom, segment === filled[filled.length - 1] ? 4 : 0);
        bottom = top;
        return { segment, d };
      });
      return { index, hour, bandX, center: bandX + band / 2, paths, showLabel: index % labelEvery === 0 };
    });
  });
  protected readonly activeColumn = computed(() => {
    const index = this.active();
    return index === null ? null : this.columns()[index] ?? null;
  });
  protected readonly ariaLabel = computed(() => {
    const sum = (key: 'running_seconds' | 'idle_seconds' | 'unknown_seconds') =>
      this.hours().reduce((total, hour) => total + (hour[key] ?? 0), 0);
    return `Machine state per hour: ${formatDuration(sum('running_seconds'))} running, ${formatDuration(sum('idle_seconds'))} idle, `
      + `${formatDuration(sum('unknown_seconds'))} unknown. Use the arrow keys to read each hour, or switch to the table view.`;
  });

  constructor() {
    trackWidth(inject(ElementRef), inject(DestroyRef), this.width);
  }

  private y(minutes: number): number {
    return MARGIN.top + this.plotHeight() - (minutes / this.yMax()) * this.plotHeight();
  }

  protected onKey(event: KeyboardEvent): void {
    const last = this.hours().length - 1;
    if (last < 0) return;
    const current = this.active();
    if (event.key === 'ArrowRight') this.active.set(current === null ? 0 : Math.min(last, current + 1));
    else if (event.key === 'ArrowLeft') this.active.set(current === null ? last : Math.max(0, current - 1));
    else if (event.key === 'Escape') this.active.set(null);
    else return;
    event.preventDefault();
  }
}
