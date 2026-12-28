import {
  ChangeDetectionStrategy, Component, DestroyRef, ElementRef, computed, inject, input, signal,
} from '@angular/core';
import { HourlyBucket } from '../../../services/dashboard.service';
import { formatCount, formatDuration, formatPercent, formatTick } from '../format';
import { CHART_HEIGHT, clamp, columnPath, trackWidth } from './chart-utils';

const MARGIN = { top: 14, right: 8, bottom: 30, left: 44 };

interface OeeBar {
  index: number;
  bucket: HourlyBucket;
  center: number;
  bandX: number;
  path: string;
  showLabel: boolean;
  hourLabel: string;
}

/** Hourly OEE as vertical columns, matching the hourly production chart. */
@Component({
  selector: 'app-hourly-oee-chart',
  changeDetection: ChangeDetectionStrategy.OnPush,
  template: `
    <div class="viz-toolbar">
      <div class="viz-legend" aria-label="Legend">
        <span><i class="viz-swatch oee"></i>OEE</span>
      </div>
      <button type="button" class="viz-toggle" (click)="showTable.set(!showTable())" [attr.aria-pressed]="showTable()">
        {{ showTable() ? 'Chart view' : 'Table view' }}
      </button>
    </div>
    @if (!buckets().length) {
      <div class="viz-empty" role="status">
        <strong>No shift hours in this period</strong>
        <span>Hourly OEE is displayed only for hours covered by an active station shift schedule.</span>
      </div>
    } @else if (showTable()) {
      <div class="viz-table-wrap">
        <table class="viz-table">
          <thead><tr><th scope="col">Hour</th><th scope="col">OEE</th><th scope="col">Availability</th><th scope="col">Performance</th><th scope="col">Quality</th><th scope="col">Net scheduled</th><th scope="col">Estimated idle</th><th scope="col">Ideal output</th><th scope="col">Operating time</th><th scope="col">Maintenance</th><th scope="col">PASS</th><th scope="col">Total</th></tr></thead>
          <tbody>
            @for (bucket of buckets(); track bucket.hour_start) {
              <tr [class.muted]="bucket.oee.oee_percent === null">
                <th scope="row">{{ bucket.label }}</th>
                <td>{{ percent(bucket.oee.oee_percent) }}</td>
                <td>{{ percent(bucket.oee.availability_percent) }}</td>
                <td>{{ percent(bucket.oee.performance_percent) }}</td>
                <td>{{ percent(bucket.oee.quality_percent) }}</td>
                <td>{{ duration(bucket.oee.scheduled_seconds) }}</td>
                <td>{{ duration(bucket.oee.idle_seconds) }}</td>
                <td>{{ duration(bucket.oee.ideal_output_seconds) }}</td>
                <td>{{ duration(bucket.oee.operating_seconds) }}</td>
                <td>{{ duration(bucket.oee.maintenance_excluded_seconds) }}</td>
                <td>{{ count(bucket.oee.pass) }}</td>
                <td>{{ count(bucket.oee.total) }}</td>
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
            <text class="viz-tick" [attr.x]="margin.left - 8" [attr.y]="tick.y + 3.5" text-anchor="end">{{ tick.label }}%</text>
          }
          @for (bar of bars(); track bar.bucket.hour_start) {
            @if (bar.bucket.is_current) {
              <rect class="now-band" [attr.x]="bar.bandX" [attr.y]="margin.top" [attr.width]="band()" [attr.height]="plotHeight()" />
            }
            <path class="viz-oee" [attr.d]="bar.path" [class.dim]="active() !== null && active() !== bar.index" [class.unavailable]="bar.bucket.oee.oee_percent === null" />
            @if (bar.showLabel) {
              <text class="viz-tick" [attr.x]="bar.center" [attr.y]="height - 10" text-anchor="middle">{{ bar.hourLabel }}</text>
            }
            <rect class="viz-hit" [attr.x]="bar.bandX" [attr.y]="margin.top" [attr.width]="band()" [attr.height]="plotHeight()"
                  (pointerenter)="active.set(bar.index)" />
          }
          <line class="viz-axis" [attr.x1]="margin.left" [attr.x2]="width() - margin.right" [attr.y1]="baseline()" [attr.y2]="baseline()" />
        </svg>
        @if (activeBar(); as bar) {
          <div class="viz-tooltip" [style.left.px]="tooltipLeft()" [class.flip]="tooltipFlip()">
            <div class="viz-tooltip-title">{{ bar.bucket.label }}{{ bar.bucket.is_current ? ' · LIVE' : '' }}</div>
            <div class="viz-tooltip-row"><strong>{{ percent(bar.bucket.oee.oee_percent) }}</strong><span>OEE</span></div>
            <div class="viz-tooltip-row"><strong>{{ percent(bar.bucket.oee.availability_percent) }}</strong><span>Availability</span></div>
            <div class="viz-tooltip-row"><strong>{{ percent(bar.bucket.oee.performance_percent) }}</strong><span>Performance</span></div>
            <div class="viz-tooltip-row"><strong>{{ percent(bar.bucket.oee.quality_percent) }}</strong><span>Quality</span></div>
            <div class="viz-tooltip-row"><strong>{{ duration(bar.bucket.oee.scheduled_seconds) }}</strong><span>Net scheduled time</span></div>
            <div class="viz-tooltip-row"><strong>{{ duration(bar.bucket.oee.idle_seconds) }}</strong><span>Estimated idle deducted</span></div>
            <div class="viz-tooltip-row"><strong>{{ duration(bar.bucket.oee.ideal_output_seconds) }}</strong><span>Ideal output time</span></div>
            <div class="viz-tooltip-row"><strong>{{ duration(bar.bucket.oee.operating_seconds) }}</strong><span>Operating = net scheduled − idle</span></div>
            <div class="viz-tooltip-row"><strong>{{ duration(bar.bucket.oee.maintenance_excluded_seconds) }}</strong><span>Maintenance excluded</span></div>
            <div class="viz-tooltip-row"><strong>{{ count(bar.bucket.oee.pass) }} / {{ count(bar.bucket.oee.total) }}</strong><span>PASS / total</span></div>
            @if (bar.bucket.oee.reason) { <small>{{ bar.bucket.oee.reason }}</small> }
          </div>
        }
      </div>
    }
  `,
  styles: [`
    :host { display:block; min-width:0; }
    .now-band { fill:#f2f5ef; }
    .viz-oee { fill:#2f7654; transition:opacity .15s ease; }
    .viz-oee.unavailable { fill:#b8c4ba; }
    .dim { opacity:.45; }
    .viz-legend .viz-swatch.oee { background:#2f7654; }
  `],
})
export class HourlyOeeChart {
  readonly buckets = input.required<HourlyBucket[]>();

  protected readonly margin = MARGIN;
  protected readonly height = CHART_HEIGHT;
  protected readonly width = signal(720);
  protected readonly active = signal<number | null>(null);
  protected readonly showTable = signal(false);
  protected readonly count = formatCount;
  protected readonly duration = formatDuration;
  protected readonly percent = formatPercent;

  protected readonly plotHeight = computed(() => CHART_HEIGHT - MARGIN.top - MARGIN.bottom);
  protected readonly baseline = computed(() => MARGIN.top + this.plotHeight());
  protected readonly band = computed(() => {
    const count = Math.max(1, this.buckets().length);
    return Math.max(1, (this.width() - MARGIN.left - MARGIN.right) / count);
  });
  protected readonly yMax = computed(() => {
    const highest = Math.max(100, ...this.buckets()
      .map((bucket) => bucket.oee.oee_percent ?? 0)
      .filter((value) => Number.isFinite(value)));
    return Math.ceil(highest / 25) * 25;
  });
  protected readonly ticks = computed(() => {
    const max = this.yMax();
    return Array.from({ length: 5 }, (_, index) => {
      const value = (max / 4) * index;
      return { value, label: formatTick(value), y: this.y(value) };
    });
  });
  protected readonly bars = computed<OeeBar[]>(() => {
    const band = this.band();
    const barWidth = clamp(band * 0.62, 2, 24);
    const labelEvery = Math.max(1, Math.ceil(40 / band));
    const bottom = this.baseline();
    return this.buckets().map((bucket, index) => {
      const bandX = MARGIN.left + index * band;
      const x = bandX + (band - barWidth) / 2;
      const value = bucket.oee.oee_percent;
      const barHeight = value === null ? 0 : Math.max(0, bottom - this.y(Math.max(0, value)));
      return {
        index, bucket, bandX, center: bandX + band / 2,
        path: barHeight ? columnPath(x, bottom - barHeight, barWidth, bottom, 4) : '',
        showLabel: index % labelEvery === 0,
        hourLabel: bucket.label.slice(0, 5),
      };
    });
  });
  protected readonly activeBar = computed(() => {
    const index = this.active();
    return index === null ? null : this.bars()[index] ?? null;
  });
  protected readonly tooltipLeft = computed(() => this.activeBar()?.center ?? 0);
  protected readonly tooltipFlip = computed(() => this.tooltipLeft() > this.width() - 190);
  protected readonly ariaLabel = computed(() => {
    const available = this.buckets().filter((bucket) => bucket.oee.oee_percent !== null);
    return `Hourly OEE, ${available.length} hours with available OEE measurements. The highlighted current-hour bar updates live. Use arrow keys to read each hour, or switch to the table view.`;
  });

  constructor() {
    trackWidth(inject(ElementRef), inject(DestroyRef), this.width);
  }

  private y(value: number): number {
    return MARGIN.top + this.plotHeight() - (value / this.yMax()) * this.plotHeight();
  }

  protected onKey(event: KeyboardEvent): void {
    const last = this.buckets().length - 1;
    if (last < 0) return;
    const current = this.active();
    if (event.key === 'ArrowRight') this.active.set(current === null ? 0 : Math.min(last, current + 1));
    else if (event.key === 'ArrowLeft') this.active.set(current === null ? last : Math.max(0, current - 1));
    else if (event.key === 'Escape') this.active.set(null);
    else return;
    event.preventDefault();
  }
}
