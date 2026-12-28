import { ChangeDetectionStrategy, Component, computed, input } from '@angular/core';
import { MonthlyDay } from '../../../services/dashboard.service';
import { formatCount } from '../format';

@Component({
  selector: 'app-monthly-pass-area-chart',
  changeDetection: ChangeDetectionStrategy.OnPush,
  template: `
    @if (days().length) {
      <div class="area-wrap">
        <svg viewBox="0 0 1000 330" role="img" aria-label="Cumulative PASS production by date">
          @for (tick of yTicks(); track tick) {
            <line x1="62" x2="970" [attr.y1]="y(tick)" [attr.y2]="y(tick)" stroke="#e8eee7" stroke-width="1"/>
            <text x="52" [attr.y]="y(tick)+4" text-anchor="end" fill="#78857b" font-size="12">{{ count(tick) }}</text>
          }
          <polygon [attr.points]="areaPoints()" fill="#3e8f55" opacity=".14"/>
          <polyline [attr.points]="linePoints()" fill="none" stroke="#3e8f55" stroke-width="3" stroke-linejoin="round" stroke-linecap="round"/>
          @for (point of points(); track point.date) {
            <g>
              <circle [attr.cx]="point.x" [attr.cy]="point.y" r="5" fill="#fff" stroke="#34834b" stroke-width="3">
                <title>{{ point.label }} | Daily PASS: {{ count(point.pass) }} | PASS month-to-date: {{ count(point.cumulative) }}</title>
              </circle>
              @if (point.showLabel) {
                <text [attr.x]="point.x" y="315" text-anchor="middle" fill="#68746b" font-size="11">{{ point.shortDate }}</text>
              }
            </g>
          }
          <line x1="62" y1="286" x2="970" y2="286" stroke="#cfd9ce"/>
        </svg>
      </div>
      <div class="area-caption"><span>Daily PASS accumulates across the selected month.</span><strong>Month total: {{ count(totalPass()) }} PASS</strong></div>
    } @else {
      <p class="empty">No daily production data available.</p>
    }
  `,
  styles: [`
    :host{display:block;min-width:0}.area-wrap{width:100%;overflow-x:auto}
    svg{display:block;width:100%;min-width:680px;height:auto;overflow:visible}
    .area-caption{display:flex;justify-content:space-between;gap:12px;margin-top:8px;color:#78847a;font-size:10px}
    .area-caption strong{color:#34834b}.empty{color:#78847a;font-size:11px}
    @media(max-width:600px){.area-caption{flex-direction:column}}
  `],
})
export class MonthlyPassAreaChart {
  readonly days = input.required<MonthlyDay[]>();
  protected readonly count = formatCount;
  protected readonly points = computed(() => {
    let cumulative = 0;
    const days = this.days();
    const max = Math.max(1, ...days.map(day => day.pass));
    return days.map((day, index) => {
      cumulative += day.pass;
      const x = 62 + (days.length <= 1 ? 454 : index * 908 / (days.length - 1));
      const y = 286 - cumulative / Math.max(1, ...days.map(item => item.pass).reduce((acc, value, index) => {
        acc.push(days.slice(0, index + 1).reduce((sum, item) => sum + item.pass, 0)); return acc;
      }, [] as number[])) * 250;
      const [year, month, date] = day.date.split('-').map(Number);
      const label = new Intl.DateTimeFormat('en-IN', {day:'2-digit',month:'short',year:'numeric',timeZone:'UTC'}).format(new Date(Date.UTC(year,month-1,date)));
      return {date:day.date,pass:day.pass,cumulative,x,y,label,shortDate:String(date),showLabel:index===0||index===days.length-1||index%5===0};
    });
  });
  protected readonly totalPass = computed(() => this.days().reduce((sum, day) => sum + day.pass, 0));
  protected readonly yTicks = computed(() => {
    const total = this.totalPass();
    return [0, .25, .5, .75, 1].map(f => Math.round(total * f));
  });
  protected y(value: number): number {
    const max = Math.max(1, this.totalPass());
    return 286 - value / max * 250;
  }
  protected linePoints(): string { return this.points().map(point => point.x + ',' + point.y).join(' '); }
  protected areaPoints(): string {
    const points = this.points();
    return points.length ? '62,286 ' + this.linePoints() + ' 970,286' : '';
  }
}