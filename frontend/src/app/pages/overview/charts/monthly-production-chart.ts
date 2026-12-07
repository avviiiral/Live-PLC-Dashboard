import { ChangeDetectionStrategy, Component, computed, input } from '@angular/core';
import { MonthlyDay } from '../../../services/dashboard.service';
import { formatCount } from '../format';
@Component({
  selector: 'app-monthly-production-chart',
  changeDetection: ChangeDetectionStrategy.OnPush,
  template: `
    <div class="viz-toolbar">
      <div class="viz-legend"><span><i class="swatch total"></i>Production</span><span><i class="swatch pass"></i>PASS</span><span><i class="swatch fail"></i>FAIL</span></div>
      <button type="button" class="viz-toggle" (click)="table = !table">{{ table ? 'Chart view' : 'Table view' }}</button>
    </div>
    @if (table) {
      <div class="viz-table-wrap"><table class="viz-table"><thead><tr><th>Date</th><th>Production</th><th>PASS</th><th>FAIL</th></tr></thead><tbody>
        @for (d of days(); track d.date) { <tr><th>{{ d.date }}</th><td>{{ count(d.total) }}</td><td>{{ count(d.pass) }}</td><td>{{ count(d.fail) }}</td></tr> }
      </tbody></table></div>
    } @else if (!hasProduction()) { <div class="viz-empty"><strong>No production in this month</strong><span>Completed PASS and FAIL events will appear here.</span></div> } @else {
      <div class="chart-scroll"><div class="chart" [style.gridTemplateColumns]="'repeat(' + days().length + ', minmax(22px, 1fr))'">
        @for (d of days(); track d.date) {
          <div class="day-column" [title]="d.date + ' | Production: ' + d.total + ' | PASS: ' + d.pass + ' | FAIL: ' + d.fail">
            <div class="bars"><i class="total" [style.height.%]="height(d.total)"></i><i class="pass" [style.height.%]="height(d.pass)"></i><i class="fail" [style.height.%]="height(d.fail)"></i></div>
            <small>{{ d.day % 5 === 0 || d.day === 1 || d.day === days().length ? d.day : '' }}</small>
          </div>
        }
      </div></div>
    }
  `,
  styles: [`
    :host{display:block;min-width:0}.viz-legend{display:flex;gap:16px;align-items:center;font-size:11px;color:#59665c}.viz-legend span{display:flex;gap:6px;align-items:center}.swatch{width:9px;height:9px;border-radius:2px}.swatch.total,.bars .total{background:#526b54}.swatch.pass,.bars .pass{background:#3e8f88}.swatch.fail,.bars .fail{background:#c65d45}.chart-scroll{overflow-x:auto;padding:12px 0 0}.chart{height:230px;min-width:760px;display:grid;gap:5px;align-items:end;border-bottom:1px solid #dfe5dd}.day-column{height:100%;display:flex;flex-direction:column;justify-content:flex-end;align-items:center;gap:7px;min-width:0}.bars{height:195px;width:100%;display:flex;align-items:flex-end;justify-content:center;gap:2px}.bars i{width:25%;min-height:0;border-radius:3px 3px 0 0}.day-column small{height:15px;font-size:10px;color:#68746b}.viz-toolbar{display:flex;justify-content:space-between;align-items:center;margin-bottom:8px}.viz-toggle{border:1px solid #d6ddd4;border-radius:6px;background:#fff;padding:6px 10px;font-size:11px;color:#3f5a3c;cursor:pointer}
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
}