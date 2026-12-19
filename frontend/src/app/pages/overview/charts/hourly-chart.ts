import {
  ChangeDetectionStrategy, Component, DestroyRef, ElementRef, computed, inject, input, signal,
} from '@angular/core';
import { HourlyBucket } from '../../../services/dashboard.service';
import { formatCount, formatPercent, formatSeconds, formatTick, niceTicks } from '../format';
import { CHART_HEIGHT, clamp, columnPath, trackWidth } from './chart-utils';

const MARGIN = { top: 14, right: 8, bottom: 30, left: 44 };
const SEGMENT_GAP = 2;
const MIN_SEGMENT = 1.5;

interface HourBar {
  index: number;
  bucket: HourlyBucket;
  x: number;
  center: number;
  bandX: number;
  passPath: string;
  failPath: string;
  showLabel: boolean;
  hourLabel: string;
}

/** Hourly production as stacked PASS/FAIL columns, one per reporting hour. */
@Component({
  selector: 'app-hourly-chart',
  changeDetection: ChangeDetectionStrategy.OnPush,
  template: `
    <div class="viz-toolbar">
      <div class="viz-legend" aria-label="Legend">
        <span><i class="viz-swatch pass"></i>PASS</span>
        <span><i class="viz-swatch fail"></i>FAIL</span>
        @if (hasProduction() && target() !== null && target()! > 0) { <span><i class="viz-swatch target"></i>Target / hour</span> }
      </div>
      <button type="button" class="viz-toggle" (click)="showTable.set(!showTable())" [attr.aria-pressed]="showTable()">
        {{ showTable() ? 'Chart view' : 'Table view' }}
      </button>
    </div>
    @if (!hasProduction()) {
      <div class="viz-empty" role="status">
        <strong>No production in this period</strong>
        <span>{{ emptyMessage() }}</span>
      </div>
    } @else if (showTable()) {
      <div class="viz-table-wrap">
        <table class="viz-table">
          <thead><tr><th scope="col">Hour</th><th scope="col">Total</th><th scope="col">PASS</th><th scope="col">FAIL</th><th scope="col">PASS rate</th><th scope="col">Avg cycle</th><th scope="col">Target / hour</th></tr></thead>
          <tbody>
            @for (bucket of availableBuckets(); track bucket.hour_start) {
              <tr [class.muted]="!bucket.total">
                <th scope="row">{{ bucket.label }}</th><td>{{ count(bucket.total) }}</td><td>{{ count(bucket.pass) }}</td>
                <td>{{ count(bucket.fail) }}</td><td>{{ percent(bucket.pass_rate) }}</td><td>{{ seconds(bucket.avg_cycle_time_seconds) }}</td><td>{{ target() === null ? "—" : count(target()) }}</td>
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
          @for (bar of bars(); track bar.bucket.hour_start) {
            @if (bar.bucket.is_current) {
              <rect class="now-band" [attr.x]="bar.bandX" [attr.y]="margin.top" [attr.width]="band()" [attr.height]="plotHeight()" />
            }
            <path class="viz-pass" [attr.d]="bar.passPath" [class.dim]="active() !== null && active() !== bar.index" />
            <path class="viz-fail" [attr.d]="bar.failPath" [class.dim]="active() !== null && active() !== bar.index" />
            @if (bar.showLabel) {
              <text class="viz-tick" [attr.x]="bar.center" [attr.y]="height - 10" text-anchor="middle">{{ bar.hourLabel }}</text>
            }
            <rect class="viz-hit" [attr.x]="bar.bandX" [attr.y]="margin.top" [attr.width]="band()" [attr.height]="plotHeight()"
                  (pointerenter)="active.set(bar.index)" />
          }
          @if (target() !== null && target()! > 0) {
            <line class="viz-target" [attr.x1]="margin.left" [attr.x2]="width() - margin.right" [attr.y1]="targetY()" [attr.y2]="targetY()" />
          }
          <line class="viz-axis" [attr.x1]="margin.left" [attr.x2]="width() - margin.right" [attr.y1]="baseline()" [attr.y2]="baseline()" />
        </svg>
        @if (activeBar(); as bar) {
          <div class="viz-tooltip" [style.left.px]="tooltipLeft()" [class.flip]="tooltipFlip()">
            <div class="viz-tooltip-title">{{ bar.bucket.label }}{{ bar.bucket.is_current ? ' (current hour)' : '' }}</div>
            <div class="viz-tooltip-row"><strong>{{ count(bar.bucket.total) }}</strong><span>units</span></div>
            <div class="viz-tooltip-row"><strong>{{ count(bar.bucket.pass) }}</strong><span><i class="viz-key pass"></i>PASS</span></div>
            <div class="viz-tooltip-row"><strong>{{ count(bar.bucket.fail) }}</strong><span><i class="viz-key fail"></i>FAIL</span></div>
            <div class="viz-tooltip-row"><strong>{{ seconds(bar.bucket.avg_cycle_time_seconds) }}</strong><span>avg cycle</span></div>
            @if (target() !== null) { <div class="viz-tooltip-row"><strong>{{ count(target()) }}</strong><span>target / hour</span></div> }
          </div>
        }
      </div>
    }
  `,
  styles: [`
    :host { display:block; min-width:0; }
    .now-band { fill:#f2f5ef; }
    .viz-target { stroke:#d28a22; stroke-width:2.5; stroke-dasharray:7 4; vector-effect:non-scaling-stroke; }
    .viz-legend .viz-swatch.target { display:inline-block; height:3px; border-radius:0; background:#d28a22; }
    .dim { opacity:.45; }
  `],
})
export class HourlyChart {
  readonly buckets = input.required<HourlyBucket[]>();
  readonly emptyMessage = input('PASS and FAIL results appear here as the collector records completed cycles.');
  readonly target = input<number | null>(null);

  protected readonly margin = MARGIN;
  protected readonly height = CHART_HEIGHT;
  protected readonly width = signal(720);
  protected readonly active = signal<number | null>(null);
  protected readonly showTable = signal(false);

  protected readonly count = formatCount;
  protected readonly percent = formatPercent;
  protected readonly seconds = formatSeconds;

  /** Plot only reporting hours with recorded PASS or FAIL results. */
  protected readonly availableBuckets = computed(() => this.buckets().filter((bucket) => bucket.total > 0));

  protected readonly hasProduction = computed(() => this.availableBuckets().length > 0);
  protected readonly plotHeight = computed(() => CHART_HEIGHT - MARGIN.top - MARGIN.bottom);
  protected readonly baseline = computed(() => MARGIN.top + this.plotHeight());
  protected readonly band = computed(() => {
    const count = Math.max(1, this.availableBuckets().length);
    return Math.max(1, (this.width() - MARGIN.left - MARGIN.right) / count);
  });
  private readonly tickValues = computed(() =>
    niceTicks(Math.max(...this.availableBuckets().map((bucket) => bucket.total), this.target() ?? 0, 1), 4, true));
  private readonly yMax = computed(() => this.tickValues()[this.tickValues().length - 1]);
  protected readonly targetY = computed(() => this.target() === null ? this.baseline() : this.y(this.target()!));
  protected readonly ticks = computed(() => this.tickValues().map((value) => ({
    value, label: formatTick(value), y: this.y(value),
  })));

  protected readonly bars = computed<HourBar[]>(() => {
    const band = this.band();
    const barWidth = clamp(band * 0.62, 2, 24);
    const labelEvery = Math.max(1, Math.ceil(40 / band));
    const bottom = this.baseline();
    return this.availableBuckets().map((bucket, index) => {
      const bandX = MARGIN.left + index * band;
      const x = bandX + (band - barWidth) / 2;
      const passHeight = bucket.pass ? Math.max(MIN_SEGMENT, bottom - this.y(bucket.pass)) : 0;
      const failHeight = bucket.fail ? Math.max(MIN_SEGMENT, this.y(bucket.pass) - this.y(bucket.total)) : 0;
      const gap = passHeight && failHeight ? SEGMENT_GAP / 2 : 0;
      const passTop = bottom - passHeight;
      const failBottom = passTop - gap;
      return {
        index, bucket, x, bandX, center: bandX + band / 2,
        passPath: passHeight ? columnPath(x, passTop + gap, barWidth, bottom, failHeight ? 0 : 4) : '',
        failPath: failHeight ? columnPath(x, failBottom - failHeight + gap, barWidth, failBottom, 4) : '',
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
    const total = this.availableBuckets().reduce((sum, bucket) => sum + bucket.total, 0);
    return `Hourly production, ${total} units. Use the arrow keys to read each hour, or switch to the table view.`;
  });

  constructor() {
    trackWidth(inject(ElementRef), inject(DestroyRef), this.width);
  }

  private y(value: number): number {
    return MARGIN.top + this.plotHeight() - (value / this.yMax()) * this.plotHeight();
  }

  protected onKey(event: KeyboardEvent): void {
    const last = this.availableBuckets().length - 1;
    if (last < 0) return;
    const current = this.active();
    if (event.key === 'ArrowRight') this.active.set(current === null ? 0 : Math.min(last, current + 1));
    else if (event.key === 'ArrowLeft') this.active.set(current === null ? last : Math.max(0, current - 1));
    else if (event.key === 'Escape') this.active.set(null);
    else return;
    event.preventDefault();
  }
}
