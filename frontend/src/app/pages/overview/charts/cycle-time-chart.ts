import {
  ChangeDetectionStrategy, Component, DestroyRef, ElementRef, computed, inject, input, signal,
} from '@angular/core';
import { HourlyBucket } from '../../../services/dashboard.service';
import { formatDuration, formatSeconds, niceTicks } from '../format';
import { CHART_HEIGHT, clamp, trackWidth } from './chart-utils';

const MARGIN = { top: 16, right: 64, bottom: 30, left: 52 };

interface Point { index: number; bucketIndex: number; x: number; y: number; bucket: HourlyBucket; }

/** Hourly average cycle time, against the cycle time entered for one station. */
@Component({
  selector: 'app-cycle-time-chart',
  changeDetection: ChangeDetectionStrategy.OnPush,
  template: `
    <div class="viz-toolbar">
      <div class="viz-legend" aria-label="Legend">
        <span><i class="viz-line-key measure"></i>Average cycle time</span>
        @if (points().length && ideal() !== null) { <span><i class="viz-line-key ideal"></i>Inputted cycle time (backend)</span> }
      </div>
      <button type="button" class="viz-toggle" (click)="showTable.set(!showTable())" [attr.aria-pressed]="showTable()">
        {{ showTable() ? 'Chart view' : 'Table view' }}
      </button>
    </div>
    @if (!availableBuckets().length) {
      <div class="viz-empty" role="status">
        <strong>No cycle-time or idle-gap measurements in this period</strong>
        <span>Hours appear when PLC-measured cycle-time samples or idle-gap measurements are available. Empty hours are omitted.</span>
      </div>
    } @else if (showTable()) {
      <div class="viz-table-wrap">
        <table class="viz-table">
          <thead><tr><th scope="col">Hour</th><th scope="col">Average cycle time</th><th scope="col">Samples / total</th><th scope="col">Inputted cycle time (backend)</th><th scope="col">Idle time</th></tr></thead>
          <tbody>
            @for (bucket of availableBuckets(); track bucket.hour_start) {
              <tr [class.muted]="!bucket.cycle_time_samples">
                <th scope="row">{{ bucket.label }}</th><td>{{ seconds(bucket.avg_cycle_time_seconds) }}</td>
                <td>{{ bucket.cycle_time_samples }} / {{ bucket.total }}</td><td>{{ seconds(ideal()) }}</td><td>{{ duration(bucket.idle_time_seconds ?? 0) }}</td>
              </tr>
            }
          </tbody>
        </table>
      </div>
    } @else {
      @if (!points().length) {
        <p class="viz-empty-note" role="status">No actual cycle-time samples in this period. Idle gaps, when present, are available in the table view.</p>
      }
      <div class="viz-plot" tabindex="0" role="img" [attr.aria-label]="ariaLabel()"
           (keydown)="onKey($event)" (blur)="active.set(null)" (pointerleave)="active.set(null)">
        <svg [attr.width]="width()" [attr.height]="height" [attr.viewBox]="'0 0 ' + width() + ' ' + height" aria-hidden="true">
          @for (tick of ticks(); track tick.value) {
            <line class="viz-grid" [attr.x1]="margin.left" [attr.x2]="width() - margin.right" [attr.y1]="tick.y" [attr.y2]="tick.y" />
            <text class="viz-tick" [attr.x]="margin.left - 8" [attr.y]="tick.y + 3.5" text-anchor="end">{{ tick.label }}</text>
          }
          @for (label of xLabels(); track label.x) {
            <text class="viz-tick" [attr.x]="label.x" [attr.y]="height - 10" text-anchor="middle">{{ label.text }}</text>
          }
          <line class="viz-axis" [attr.x1]="margin.left" [attr.x2]="width() - margin.right" [attr.y1]="baseline()" [attr.y2]="baseline()" />
          @if (points().length && idealY() !== null) {
            <line class="ideal-line" [attr.x1]="margin.left" [attr.x2]="width() - margin.right" [attr.y1]="idealY()" [attr.y2]="idealY()" />
            <text class="viz-tick ideal-label" [attr.x]="width() - margin.right + 6" [attr.y]="idealY()! + 3.5">Inputted {{ seconds(ideal()) }}</text>
          }
          @if (activePoint(); as point) {
            <line class="viz-crosshair" [attr.x1]="point.x" [attr.x2]="point.x" [attr.y1]="margin.top" [attr.y2]="baseline()" />
          }
          <path class="viz-line" [attr.d]="linePath()" />
          @for (point of markers(); track point.index) {
            <circle class="viz-marker" [attr.cx]="point.x" [attr.cy]="point.y" r="4" />
          }
          @if (activePoint(); as point) {
            <circle class="viz-marker" [attr.cx]="point.x" [attr.cy]="point.y" r="5" />
          }
          @if (lastPoint(); as point) {
            <text class="viz-end-label" [attr.x]="point.x + 9" [attr.y]="point.y + 4">{{ seconds(point.bucket.avg_cycle_time_seconds) }}</text>
          }
          <rect class="viz-hit" [attr.x]="margin.left" [attr.y]="margin.top" [attr.width]="plotWidth()" [attr.height]="plotHeight()"
                (pointermove)="onPointer($event)" />
        </svg>
        @if (activeBucket(); as bucket) {
          <div class="viz-tooltip" [style.left.px]="tooltipLeft()" [class.flip]="tooltipFlip()">
            <div class="viz-tooltip-title">{{ bucket.label }}</div>
            @if (bucket.cycle_time_samples) {
              <div class="viz-tooltip-row"><strong>{{ seconds(bucket.avg_cycle_time_seconds) }}</strong><span><i class="viz-line-key measure"></i>average cycle time</span></div>
              <div class="viz-tooltip-row"><strong>{{ bucket.cycle_time_samples }} / {{ bucket.total }}</strong><span>valid cycle-time samples</span></div>
            } @else {
              <div class="viz-tooltip-row"><span>No valid cycle-time samples</span></div>
            }
            @if (ideal() !== null) {
              <div class="viz-tooltip-row"><strong>{{ seconds(ideal()) }}</strong><span><i class="viz-line-key ideal"></i>inputted cycle time</span></div>
            }
            @if (bucket.idle_gap_count) {
              <div class="viz-tooltip-row"><strong>{{ duration(bucket.idle_time_seconds ?? 0) }}</strong><span>excess idle time ({{ bucket.idle_gap_count }} gap{{ bucket.idle_gap_count === 1 ? '' : 's' }})</span></div>
            }
          </div>
        }
      </div>
    }
  `,
  styles: [`
    :host { display:block; min-width:0; }
    .ideal-line { stroke:#5d685f; stroke-width:1.5; stroke-dasharray:5 4; }
    .ideal-label { fill:#4f5a52; font-weight:600; }
    .viz-empty-note { margin:0 0 8px; color:var(--viz-muted); font-size:12px; }
  `],
})
export class CycleTimeChart {
  readonly buckets = input.required<HourlyBucket[]>();
  readonly ideal = input<number | null>(null);

  protected readonly margin = MARGIN;
  protected readonly height = CHART_HEIGHT;
  protected readonly width = signal(720);
  protected readonly active = signal<number | null>(null);
  protected readonly showTable = signal(false);
  protected readonly seconds = formatSeconds;
  protected readonly duration = formatDuration;

  protected readonly plotWidth = computed(() => Math.max(1, this.width() - MARGIN.left - MARGIN.right));
  protected readonly plotHeight = computed(() => CHART_HEIGHT - MARGIN.top - MARGIN.bottom);
  protected readonly baseline = computed(() => MARGIN.top + this.plotHeight());
  /** Keep hours with measured cycle samples or recorded idle-gap measurements. */
  protected readonly availableBuckets = computed(() => this.buckets().filter((bucket) =>
    bucket.cycle_time_samples > 0 || (bucket.idle_gap_count ?? 0) > 0
  ));

  private readonly band = computed(() => this.plotWidth() / Math.max(1, this.buckets().length));
  private readonly tickValues = computed(() => {
    const measured = this.availableBuckets().map((bucket) => bucket.avg_cycle_time_seconds ?? 0);
    return niceTicks(Math.max(...measured, this.ideal() ?? 0) * 1.1, 4);
  });
  private readonly yMax = computed(() => this.tickValues()[this.tickValues().length - 1]);
  protected readonly ticks = computed(() => this.tickValues().map((value) => ({
    value, label: `${Number(value.toPrecision(4))} s`, y: this.y(value),
  })));

  protected readonly points = computed<Point[]>(() => this.availableBuckets().flatMap((bucket, bucketIndex) => {
    const index = this.buckets().findIndex((item) => item.hour_start === bucket.hour_start);
    return bucket.avg_cycle_time_seconds === null || !bucket.cycle_time_samples ? [] : [{
      index, bucketIndex, bucket, x: this.xAt(index), y: this.y(bucket.avg_cycle_time_seconds),
    }];
  }));

  /** Hours without measurements break the line instead of being joined across. */
  protected readonly linePath = computed(() => {
    let path = '';
    let previous: number | null = null;
    for (const point of this.points()) {
      path += `${previous !== null && point.index === previous + 1 ? 'L' : 'M'}${point.x},${point.y}`;
      previous = point.index;
    }
    return path;
  });

  /** Markers only where a point has no neighbour to form a line, plus the latest point. */
  protected readonly markers = computed(() => {
    const indexes = new Set(this.points().map((point) => point.index));
    const last = this.points().at(-1);
    return this.points().filter((point) =>
      point === last || (!indexes.has(point.index - 1) && !indexes.has(point.index + 1)));
  });
  protected readonly lastPoint = computed(() => this.points().at(-1) ?? null);

  protected readonly idealY = computed(() => {
    const ideal = this.ideal();
    return ideal === null ? null : this.y(ideal);
  });
  protected readonly xLabels = computed(() => {
    const every = Math.max(1, Math.ceil(40 / this.band()));
    return this.availableBuckets().flatMap((bucket) => {
      const index = this.buckets().findIndex((item) => item.hour_start === bucket.hour_start);
      return index % every === 0 ? [{ x: this.xAt(index), text: bucket.label.slice(0, 5) }] : [];
    });
  });
  protected readonly activeBucket = computed(() => {
    const index = this.active();
    return index === null ? null : this.availableBuckets()[index] ?? null;
  });
  protected readonly activePoint = computed(() => this.points().find((point) => point.bucketIndex === this.active()) ?? null);
  protected readonly tooltipLeft = computed(() => {
    const bucket = this.activeBucket();
    if (!bucket) return 0;
    return this.xAt(this.buckets().findIndex((item) => item.hour_start === bucket.hour_start));
  });
  protected readonly tooltipFlip = computed(() => this.tooltipLeft() > this.width() - 200);
  protected readonly ariaLabel = computed(() => {
    const ideal = this.ideal();
    return `Average cycle time per hour${ideal !== null ? `, inputted cycle time ${formatSeconds(ideal)}` : ''}. `
      + 'Cycle time uses measured PLC durations or same-PLC event intervals up to the 60-second idle threshold. Longer gaps are shown as idle time. Use arrow keys to read each hour, or switch to the table view.';
  });

  constructor() {
    trackWidth(inject(ElementRef), inject(DestroyRef), this.width);
  }

  private xAt(index: number): number {
    return MARGIN.left + (index + 0.5) * this.band();
  }

  private y(value: number): number {
    return MARGIN.top + this.plotHeight() - (value / this.yMax()) * this.plotHeight();
  }

  protected onPointer(event: PointerEvent): void {
    const target = event.currentTarget as SVGRectElement;
    const box = target.getBoundingClientRect();
    const allBuckets = this.buckets();
    if (!allBuckets.length) return;
    const timelineIndex = clamp(
      Math.floor((event.clientX - box.left) / Math.max(1, box.width / allBuckets.length)),
      0, allBuckets.length - 1,
    );
    const hourStart = allBuckets[timelineIndex].hour_start;
    const availableIndex = this.availableBuckets().findIndex((bucket) => bucket.hour_start === hourStart);
    this.active.set(availableIndex >= 0 ? availableIndex : null);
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
