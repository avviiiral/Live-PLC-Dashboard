import {
  ChangeDetectionStrategy, Component, DestroyRef, ElementRef, computed, inject, input, signal,
} from '@angular/core';
import { HourlyBucket, HourlyFailureReason } from '../../../services/dashboard.service';
import { formatCount, formatTick, niceTicks } from '../format';
import { CHART_HEIGHT, clamp, columnPath, trackWidth } from './chart-utils';
import { failureReasonColor } from './failure-reason-colors';

const MARGIN = { top: 14, right: 8, bottom: 30, left: 42 };

interface FailureSegment {
  code: string;
  name: string;
  count: number;
  path: string;
  color: string;
}
interface FailureBar {
  bucket: HourlyBucket;
  index: number;
  center: number;
  bandX: number;
  showLabel: boolean;
  hourLabel: string;
  segments: FailureSegment[];
  total: number;
}

@Component({
  selector: 'app-hourly-failure-chart',
  changeDetection: ChangeDetectionStrategy.OnPush,
  template: `
    <div class="viz-toolbar">
      <div class="viz-legend" aria-label="Failure reason legend">
        @for (reason of reasons(); track reason.code) {
          <button type="button" class="reason-legend" [class.selected]="selectedReason() === reason.code"
            [attr.aria-pressed]="selectedReason() === reason.code"
            [attr.aria-label]="'Show only ' + reason.name + ' failures'"
            (click)="toggleReason(reason.code)">
            <i class="reason-swatch" [style.background]="color(reason.code)"></i>{{ reason.name }}
          </button>
        }
      </div>
      <button type="button" class="viz-toggle" (click)="showTable.set(!showTable())" [attr.aria-pressed]="showTable()">
        {{ showTable() ? 'Chart view' : 'Table view' }}
      </button>
    </div>
    @if (!hasFailures()) {
      <div class="viz-empty" role="status">
        <strong>{{ hasFailedProducts() ? 'No classified failure reasons in this period' : 'No failed products in this period' }}</strong>
        <span>{{ hasFailedProducts() ? 'Failed products were recorded, but no configured failure reason is available for these hours.' : 'Hourly failure reasons will appear when the PLC records NG results.' }}</span>
      </div>
    } @else if (showTable()) {
      <div class="viz-table-wrap">
        <table class="viz-table">
          <thead><tr><th scope="col">Hour</th><th scope="col">{{ selectedReason() ? 'Reason occurrences' : 'Failed products' }}</th>
            @for (reason of visibleReasons(); track reason.code) { <th scope="col">{{ reason.name }}</th> }
          </tr></thead>
          <tbody>
            @for (bar of bars(); track bar.bucket.hour_start) {
              <tr [class.muted]="!bar.bucket.fail">
                <th scope="row">{{ bar.bucket.label }}</th><td>{{ count(displayedTotal(bar.bucket)) }}</td>
                @for (reason of visibleReasons(); track reason.code) {
                  <td>{{ count(reasonCount(bar.bucket.failure_reasons, reason.code)) }}</td>
                }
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
            @for (segment of bar.segments; track segment.code) {
              <path [attr.d]="segment.path" [attr.fill]="segment.color"
                [class.dim]="active() !== null && (active()?.hour !== bar.index || active()?.code !== segment.code)"
                (pointerenter)="active.set({ hour: bar.index, code: segment.code })"
                [attr.aria-label]="bar.bucket.label + ', ' + segment.name + ': ' + count(segment.count)"
                tabindex="0" (focus)="active.set({ hour: bar.index, code: segment.code })" />
            }
            @if (bar.showLabel) {
              <text class="viz-tick" [attr.x]="bar.center" [attr.y]="height - 10" text-anchor="middle">{{ bar.hourLabel }}</text>
            }
          }
          <line class="viz-axis" [attr.x1]="margin.left" [attr.x2]="width() - margin.right" [attr.y1]="baseline()" [attr.y2]="baseline()" />
        </svg>
        @if (activeSegment(); as segment) {
          <div class="viz-tooltip" [style.left.px]="activeBar()?.center ?? 0" [class.flip]="(activeBar()?.center ?? 0) > width() - 190">
            <div class="viz-tooltip-title">{{ activeBar()?.bucket?.label }}</div>
            <div class="viz-tooltip-row"><strong>{{ count(segment.count) }}</strong><span>{{ segment.name }}</span></div>
            <div class="viz-tooltip-row"><strong>{{ count(displayedTotal(activeBar()?.bucket)) }}</strong><span>{{ selectedReason() ? 'Occurrences for selected reason' : 'Failed products this hour' }}</span></div>
            <p class="tooltip-note">A product with multiple NG tests is counted under each applicable reason.</p>
          </div>
        }
      </div>
    }
    <p class="chart-note">@if (selectedReason(); as selected) { Showing only {{ reasonName(selected) }} failures. Click the selected legend again to show all reasons. } @else { Click a legend to isolate that failure reason. Only hours with classified NG reason occurrences are plotted. }</p>
  `,
  styles: [`
    :host { display:block; min-width:0; }
    .reason-legend { display:inline-flex; align-items:center; border:1px solid transparent; border-radius:5px; padding:3px 6px; background:transparent; color:inherit; font:inherit; cursor:pointer; }
    .reason-legend.selected { border-color:currentColor; background:color-mix(in srgb, currentColor 9%, transparent); font-weight:600; }
    .reason-legend:focus-visible { outline:2px solid currentColor; outline-offset:2px; }
    .reason-swatch { display:inline-block; width:9px; height:9px; border-radius:2px; margin-right:6px; }
    .now-band { fill:#f2f5ef; }
    .dim { opacity:.28; }
    path[tabindex="0"] { cursor:pointer; outline:none; }
    path[tabindex="0"]:focus { stroke:#17212b; stroke-width:1.5; }
    .tooltip-note { margin:7px 0 0; font-size:11px; color:#66716a; max-width:190px; }
    .chart-note { margin:8px 0 0; color:#737d75; font-size:11px; }
  `],
})
export class HourlyFailureChart {
  readonly buckets = input.required<HourlyBucket[]>();
  protected readonly margin = MARGIN;
  protected readonly height = CHART_HEIGHT;
  protected readonly width = signal(720);
  protected readonly showTable = signal(false);
  protected readonly active = signal<{ hour: number; code: string } | null>(null);
  protected readonly selectedReason = signal<string | null>(null);
  protected readonly count = formatCount;

  /** Keep only hours with at least one classified NG test occurrence. */
  protected readonly availableBuckets = computed(() => this.buckets().filter((bucket) =>
    (bucket.failure_reasons ?? []).some((reason) => reason.count > 0 && reason.code !== '__unclassified__' && reason.name.toLowerCase() !== 'unclassified')
  ));
  protected readonly hasFailedProducts = computed(() => this.buckets().some((bucket) => bucket.fail > 0));

  protected readonly reasons = computed(() => {
    const seen = new Map<string, HourlyFailureReason>();
    for (const bucket of this.availableBuckets()) {
      for (const reason of bucket.failure_reasons ?? []) {
        if (reason.code === '__unclassified__' || reason.name.toLowerCase() === 'unclassified') continue;
        if (!seen.has(reason.code)) seen.set(reason.code, reason);
      }
    }
    return [...seen.values()];
  });
  protected readonly visibleReasons = computed(() => {
    const selected = this.selectedReason();
    return selected ? this.reasons().filter((reason) => reason.code === selected) : this.reasons();
  });
  protected readonly displayedBuckets = computed(() => {
    const selected = this.selectedReason();
    return selected
      ? this.availableBuckets().filter((bucket) => this.reasonCount(bucket.failure_reasons, selected) > 0)
      : this.availableBuckets();
  });
  protected readonly hasFailures = computed(() => this.displayedBuckets().length > 0);
  protected readonly plotHeight = computed(() => CHART_HEIGHT - MARGIN.top - MARGIN.bottom);
  protected readonly baseline = computed(() => MARGIN.top + this.plotHeight());
  protected readonly band = computed(() => Math.max(1, (this.width() - MARGIN.left - MARGIN.right) / Math.max(1, this.displayedBuckets().length)));
  protected readonly maximum = computed(() => Math.max(1, ...this.displayedBuckets().map((bucket) =>
    this.visibleReasons().reduce((sum, reason) => sum + this.reasonCount(bucket.failure_reasons, reason.code), 0))));
  private readonly tickValues = computed(() => niceTicks(this.maximum(), 4, true));
  protected readonly ticks = computed(() => this.tickValues().map((value) => ({
    value, label: formatTick(value), y: this.y(value),
  })));
  protected readonly bars = computed<FailureBar[]>(() => {
    const band = this.band();
    const barWidth = clamp(band * 0.62, 2, 24);
    const labelEvery = Math.max(1, Math.ceil(40 / band));
    return this.displayedBuckets().map((bucket, index) => {
      const bandX = MARGIN.left + index * band;
      const x = bandX + (band - barWidth) / 2;
      const values = this.visibleReasons().map((reason) => ({
        code: reason.code, name: reason.name, count: this.reasonCount(bucket.failure_reasons, reason.code),
        color: this.color(reason.code),
      })).filter((reason) => reason.count > 0);
      let accumulated = 0;
      const segments = values.map((value, segmentIndex) => {
        const bottom = this.y(accumulated);
        accumulated += value.count;
        const top = this.y(accumulated);
        return { ...value, path: columnPath(x, top, barWidth, bottom, segmentIndex === values.length - 1 ? 3 : 0) };
      });
      return {
        bucket, index, center: bandX + band / 2, bandX, showLabel: index % labelEvery === 0,
        hourLabel: bucket.label.slice(0, 5), segments,
        total: values.reduce((sum, value) => sum + value.count, 0),
      };
    });
  });
  protected readonly activeBar = computed(() => {
    const selection = this.active();
    return selection ? this.bars()[selection.hour] ?? null : null;
  });
  protected readonly activeSegment = computed(() => {
    const selection = this.active();
    return selection ? this.activeBar()?.segments.find((segment) => segment.code === selection.code) ?? null : null;
  });
  protected readonly ariaLabel = computed(() => {
    const total = this.displayedBuckets().reduce((sum, bucket) =>
      sum + this.visibleReasons().reduce((reasonTotal, reason) => reasonTotal + this.reasonCount(bucket.failure_reasons, reason.code), 0), 0);
    return `Hourly failures by reason, ${total} classified test occurrences. Focus a bar segment for its hour and reason.`;
  });

  constructor() { trackWidth(inject(ElementRef), inject(DestroyRef), this.width); }

  protected color(code: string): string { return failureReasonColor(code); }
  protected toggleReason(code: string): void {
    this.selectedReason.update((current) => current === code ? null : code);
    this.active.set(null);
  }
  protected reasonName(code: string): string {
    return this.reasons().find((reason) => reason.code === code)?.name ?? code;
  }
  protected displayedTotal(bucket?: HourlyBucket): number {
    if (!bucket) return 0;
    const selected = this.selectedReason();
    return selected ? this.reasonCount(bucket.failure_reasons, selected) : bucket.fail;
  }
  protected reasonCount(reasons: HourlyFailureReason[] | undefined, code: string): number {
    if (code === '__unclassified__') return 0;
    return reasons?.find((reason) => reason.code === code && reason.name.toLowerCase() !== 'unclassified')?.count ?? 0;
  }
  private y(value: number): number {
    return MARGIN.top + this.plotHeight() - (value / this.maximum()) * this.plotHeight();
  }
  protected onKey(event: KeyboardEvent): void {
    const last = this.displayedBuckets().length - 1;
    if (last < 0) return;
    const current = this.active();
    if (event.key === 'ArrowRight') {
      const next = current === null ? 0 : Math.min(last, current.hour + 1);
      const first = this.bars()[next]?.segments[0];
      if (first) this.active.set({ hour: next, code: first.code });
    } else if (event.key === 'ArrowLeft') {
      const next = current === null ? last : Math.max(0, current.hour - 1);
      const first = this.bars()[next]?.segments[0];
      if (first) this.active.set({ hour: next, code: first.code });
    } else if (event.key === 'Escape') this.active.set(null);
    else return;
    event.preventDefault();
  }
}
