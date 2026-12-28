import { ChangeDetectionStrategy, Component, computed, input, signal } from '@angular/core';
import { MonthlyDay } from '../../../services/dashboard.service';
import { formatCount } from '../format';

@Component({
  selector: 'app-monthly-pass-area-chart',
  changeDetection: ChangeDetectionStrategy.OnPush,
  template: `
    @if (days().length) {
      <div class="area-wrap">
        <svg [attr.viewBox]="'0 0 ' + chartWidth() + ' 350'" [style.width.px]="chartWidth()" role="img" aria-label="Cumulative PASS production by full date">
          @for (tick of yTicks(); track tick) {
            <line x1="62" [attr.x2]="chartWidth()-30" [attr.y1]="y(tick)" [attr.y2]="y(tick)" stroke="#e8eee7" stroke-width="1"/>
            <text x="52" [attr.y]="y(tick)+4" text-anchor="end" fill="#78857b" font-size="12">{{ count(tick) }}</text>
          }
          <polygon [attr.points]="areaPoints()" fill="#3e8f55" opacity=".14"/>
          <polyline [attr.points]="linePoints()" fill="none" stroke="#3e8f55" stroke-width="3" stroke-linejoin="round" stroke-linecap="round"/>
          @for (point of points(); track point.date) {
            <g (mouseenter)="activeDate.set(point.date)" (mouseleave)="activeDate.set(null)"
               (focusin)="activeDate.set(point.date)" (focusout)="activeDate.set(null)">
              <circle [attr.cx]="point.x" [attr.cy]="point.y" r="7" fill="#fff" stroke="#34834b" stroke-width="3"
                      tabindex="0" [attr.aria-label]="point.label + ', daily PASS ' + count(point.pass) + ', cumulative PASS ' + count(point.cumulative)">
                <title>{{ point.label }} | Daily PASS: {{ count(point.pass) }} | PASS month-to-date: {{ count(point.cumulative) }}</title>
              </circle>
              @if (activeDate() === point.date) {
                <g class="chart-tooltip" pointer-events="none">
                  <rect [attr.x]="tooltipX(point.x)" [attr.y]="tooltipY(point.y)" width="190" height="66" rx="7" fill="#17251b" stroke="#426b4b" stroke-width="1"/>
                  <text [attr.x]="tooltipX(point.x) + 10" [attr.y]="tooltipY(point.y) + 17" fill="#fff" font-size="11" font-weight="600">{{ point.label }}</text>
                  <text [attr.x]="tooltipX(point.x) + 10" [attr.y]="tooltipY(point.y) + 36" fill="#d8e8da" font-size="10">Daily PASS: {{ count(point.pass) }}</text>
                  <text [attr.x]="tooltipX(point.x) + 10" [attr.y]="tooltipY(point.y) + 52" fill="#9fe0ad" font-size="10">PASS month-to-date: {{ count(point.cumulative) }}</text>
                </g>
              }
              <text [attr.transform]="'translate(' + point.x + ',310) rotate(-42)'" text-anchor="end" fill="#68746b" font-size="10">{{ point.label }}</text>
            </g>
          }
          <line x1="62" [attr.x2]="chartWidth()-30" y1="286" y2="286" stroke="#cfd9ce"/>
        </svg>
      </div>
      <div class="area-caption"><span>Daily PASS accumulates across the selected month.</span><strong>Month total: {{ count(totalPass()) }} PASS</strong></div>
    } @else {
      <p class="empty">No daily production data available.</p>
    }
  `,
  styles: [`
    :host{display:block;min-width:0}.area-wrap{width:100%;overflow-x:auto;padding-bottom:4px}
    svg{display:block;max-width:none;height:350px;overflow:visible}
    .area-caption{display:flex;justify-content:space-between;gap:12px;margin-top:8px;color:#78847a;font-size:10px}
    .area-caption strong{color:#34834b}.empty{color:#78847a;font-size:11px}\n    .chart-tooltip{user-select:none;-webkit-user-select:none}\n    .chart-tooltip text{user-select:none;-webkit-user-select:none;dominant-baseline:auto}
    @media(max-width:600px){.area-caption{flex-direction:column}}
  `],
})
export class MonthlyPassAreaChart {
  readonly days = input.required<MonthlyDay[]>();
  protected readonly count = formatCount;
  protected readonly activeDate = signal<string | null>(null);
  protected tooltipX(pointX: number): number { return Math.min(Math.max(68, pointX - 95), this.chartWidth() - 228); }
  protected tooltipY(pointY: number): number { return Math.max(8, pointY - 76); }
  protected readonly chartWidth = computed(() => Math.max(1000, this.days().length * 82 + 92));
  protected readonly totalPass = computed(() => this.days().reduce((sum, day) => sum + day.pass, 0));
  protected readonly points = computed(() => {
    let cumulative = 0;
    const days = this.days();
    const width = this.chartWidth();
    return days.map((day, index) => {
      cumulative += day.pass;
      const x = 62 + (days.length <= 1 ? (width - 92) / 2 : index * (width - 92) / (days.length - 1));
      const y = 286 - cumulative / Math.max(1, this.totalPass()) * 250;
      const [year, month, date] = day.date.split('-').map(Number);
      const label = new Intl.DateTimeFormat('en-IN', {
        day: '2-digit', month: 'short', year: 'numeric', timeZone: 'UTC',
      }).format(new Date(Date.UTC(year, month - 1, date)));
      return { date: day.date, pass: day.pass, cumulative, x, y, label };
    });
  });
  protected readonly yTicks = computed(() => {
    const total = this.totalPass();
    return [0, .25, .5, .75, 1].map(f => Math.round(total * f));
  });
  protected y(value: number): number {
    return 286 - value / Math.max(1, this.totalPass()) * 250;
  }
  protected linePoints(): string { return this.points().map(point => point.x + ',' + point.y).join(' '); }
  protected areaPoints(): string {
    const points = this.points();
    return points.length ? '62,286 ' + this.linePoints() + ' ' + (this.chartWidth() - 30) + ',286' : '';
  }
}
