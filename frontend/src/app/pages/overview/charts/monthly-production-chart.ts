import { ChangeDetectionStrategy, Component, computed, input } from '@angular/core';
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
          <div class="day-column" [title]="d.date + ' | Total: ' + d.total + ' | PASS: ' + d.pass + ' | FAIL: ' + d.fail">
            <div class="bars">
              <div class="stacked-bar" [style.height.%]="height(d.total)">
                <i class="pass" [style.height.%]="segmentHeight(d.pass, d.total)"></i>
                <i class="fail" [style.height.%]="segmentHeight(d.fail, d.total)"></i>
              </div>
            </div>
            <small>{{ d.day % 5 === 0 || d.day === 1 || d.day === days().length ? d.day : '' }}</small>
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
    .chart{height:230px;min-width:760px;display:grid;gap:5px;align-items:end;border-bottom:1px solid #dfe5dd}
    .day-column{height:100%;display:flex;flex-direction:column;justify-content:flex-end;align-items:center;gap:7px;min-width:0}
    .bars{height:195px;width:100%;display:flex;align-items:flex-end;justify-content:center}
    .stacked-bar{width:58%;min-height:0;display:flex;flex-direction:column-reverse;overflow:hidden;border-radius:3px 3px 0 0}
    .stacked-bar i{display:block;width:100%;min-height:0;flex:0 0 auto}
    .day-column small{height:15px;font-size:10px;color:#68746b}
    .viz-toolbar{display:flex;justify-content:space-between;align-items:center;margin-bottom:8px}
    .viz-toggle{border:1px solid #d6ddd4;border-radius:6px;background:#fff;padding:6px 10px;font-size:11px;color:#3f5a3c;cursor:pointer}
  `],
})
export class MonthlyProductionChart {
  readonly days = input.required<MonthlyDay[]>();
  table = false;
  protected readonly hasProduction = computed(() => this.days().some(day => day.total > 0));
  protected readonly count = formatCount;
  protected height(value: number): number {
    const max = Math.max(1, ...this.days().map(d => d.total));
    return value > 0 ? Math.max(2, value / max * 100) : 0;
  }
  protected segmentHeight(value: number, total: number): number {
    return total > 0 ? value / total * 100 : 0;
  }
}