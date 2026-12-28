import { ChangeDetectionStrategy, Component, computed, input, output } from '@angular/core';
import { MonthlyDay } from '../../../services/dashboard.service';
import { formatCount } from '../format';
@Component({
  selector: 'app-monthly-production-chart',
  changeDetection: ChangeDetectionStrategy.OnPush,
  template: `
    <div class="viz-toolbar">
      <div class="viz-legend"><span><i class="swatch pass"></i>PASS</span><span><i class="swatch fail"></i>FAIL</span></div>
      <button type="button" class="viz-toggle" (click)="table = !table">{{ table ? 'Chart view' : 'Table view' }}</button>
    </div>
    @if (table) {
      <div class="viz-table-wrap"><table class="viz-table"><thead><tr><th>Date</th><th>Production</th><th>PASS</th><th>FAIL</th></tr></thead><tbody>
        @for (d of days(); track d.date) { <tr><th>{{ d.date }}</th><td>{{ count(d.total) }}</td><td>{{ count(d.pass) }}</td><td>{{ count(d.fail) }}</td></tr> }
      </tbody></table></div>
    } @else if (!hasProduction()) { <div class="viz-empty"><strong>No production in this month</strong><span>Completed PASS and FAIL events will appear here.</span></div> } @else {
      <div class="chart-scroll"><div class="chart" [style.gridTemplateColumns]="'repeat(' + days().length + ', minmax(22px, 1fr))'">
        @for (d of days(); track d.date) {
          <div class="day-column" tabindex="0" role="button" (click)="selectDay(d.date)" (keydown.enter)="selectDay(d.date)" (keydown.space)="selectDay(d.date); $event.preventDefault()" [attr.aria-label]="dateLabel(d.date) + '. Total ' + count(d.total) + ', PASS ' + count(d.pass) + ', FAIL ' + count(d.fail)">
            <div class="day-tooltip" role="tooltip">
              <strong>{{ dateLabel(d.date) }}</strong>
              <span>Total production <b>{{ count(d.total) }}</b></span>
              <span class="tooltip-pass">PASS <b>{{ count(d.pass) }}</b></span>
              <span class="tooltip-fail">FAIL <b>{{ count(d.fail) }}</b></span>
            </div>
            <div class="bars">
              <div class="stacked-bar" [style.height.%]="height(d.total)">
                <i class="pass" [style.height.%]="segmentHeight(d.pass, d.total)"></i>
                <i class="fail" [style.height.%]="segmentHeight(d.fail, d.total)"></i>
              </div>
            </div>
            <small>{{ dateLabel(d.date) }}</small>
          </div>
        }
      </div></div>
    }
  `,
  styles: [`
    :host{display:block;min-width:0}
    .viz-legend{display:flex;gap:16px;align-items:center;font-size:11px;color:#59665c}
    .viz-legend span{display:flex;gap:6px;align-items:center}
    .swatch{width:9px;height:9px;border-radius:2px}
    .swatch.pass,.stacked-bar .pass{background:#3e8f55}
    .swatch.fail,.stacked-bar .fail{background:#c65d45}
    .chart-scroll{overflow-x:auto;padding:12px 0 0}
    .chart{height:285px;min-width:1100px;display:grid;gap:5px;align-items:end;border-bottom:1px solid #dfe5dd}
    .day-column{height:100%;position:relative;cursor:pointer;display:flex;flex-direction:column;justify-content:flex-end;align-items:center;gap:8px;min-width:0;outline:none}
    .bars{height:195px;width:100%;display:flex;align-items:flex-end;justify-content:center}
    .stacked-bar{width:58%;min-height:0;display:flex;flex-direction:column-reverse;overflow:hidden;border-radius:3px 3px 0 0}
    .stacked-bar i{display:block;width:100%;min-height:0;flex:0 0 auto}
    .day-column small{height:48px;width:76px;flex:0 0 48px;display:block;font-size:9px;line-height:1;color:#68746b;white-space:nowrap;transform:rotate(-48deg);transform-origin:top center;padding-top:5px;text-align:left}
    .day-tooltip{display:none;position:absolute;z-index:5;left:50%;bottom:78px;transform:translateX(-50%);width:150px;padding:9px 10px;border:1px solid #dce5da;border-radius:7px;background:#fff;box-shadow:0 5px 18px #1a2a1a20;color:#435247;font-size:10px;pointer-events:none}
    .day-tooltip strong{display:block;margin-bottom:6px;color:#293d2e;font-size:11px}
    .day-tooltip span{display:flex;justify-content:space-between;gap:8px;margin-top:3px}
    .day-tooltip .tooltip-pass{color:#34834b}.day-tooltip .tooltip-fail{color:#bd604d}
    .day-column:hover .day-tooltip,.day-column:focus-visible .day-tooltip{display:block}\n    .day-column:focus-visible .stacked-bar{outline:2px solid #344f39;outline-offset:2px}
    .viz-toolbar{display:flex;justify-content:space-between;align-items:center;margin-bottom:8px}
    .viz-toggle{border:1px solid #d6ddd4;border-radius:6px;background:#fff;padding:6px 10px;font-size:11px;color:#3f5a3c;cursor:pointer}
  `],
})
export class MonthlyProductionChart {
  readonly days = input.required<MonthlyDay[]>();
  readonly daySelected = output<string>();
  table = false;
  protected readonly hasProduction = computed(() => this.days().some(day => day.total > 0));
  protected readonly count = formatCount;
  protected selectDay(date: string): void { this.daySelected.emit(date); }
  protected height(value: number): number {
    const max = Math.max(1, ...this.days().map(d => d.total));
    return value > 0 ? Math.max(2, value / max * 100) : 0;
  }
  protected segmentHeight(value: number, total: number): number {
    return total > 0 ? value / total * 100 : 0;
  }
  protected dateLabel(value: string): string {
    const [year, month, day] = value.split('-').map(Number);
    return new Intl.DateTimeFormat('en-IN', {
      day: '2-digit',
      month: 'short',
      year: 'numeric',
      timeZone: 'UTC',
    }).format(new Date(Date.UTC(year, month - 1, day)));
  }
}