import { ChangeDetectionStrategy, Component, computed, input, signal } from '@angular/core';
import { BreakdownItem, ProductionFigures } from '../../../services/dashboard.service';
import { formatCount, formatPercent } from '../format';

/** PASS vs FAIL distribution shown as a doughnut chart. */
@Component({
  selector: 'app-distribution-chart',
  changeDetection: ChangeDetectionStrategy.OnPush,
  template: `
    <div class="viz-toolbar">
      <div class="viz-legend" aria-label="Legend">
        <span><i class="viz-swatch pass"></i>PASS {{ count(production().pass) }}</span>
        <span><i class="viz-swatch fail"></i>FAIL {{ count(production().fail) }}</span>
      </div>
      <button type="button" class="viz-toggle" (click)="showTable.set(!showTable())" [attr.aria-pressed]="showTable()">
        {{ showTable() ? 'Chart view' : 'Table view' }}
      </button>
    </div>
    @if (!production().total) {
      <div class="viz-empty compact" role="status">
        <strong>No results to split yet</strong>
        <span>The PASS/FAIL split appears after the first completed cycle in this period.</span>
      </div>
    } @else if (showTable()) {
      <div class="viz-table-wrap">
        <table class="viz-table">
          <thead><tr><th scope="col">{{ itemLabel() }}</th><th scope="col">Total</th><th scope="col">PASS</th><th scope="col">FAIL</th><th scope="col">PASS rate</th></tr></thead>
          <tbody>
            <tr class="total-row"><th scope="row">All in view</th><td>{{ count(production().total) }}</td><td>{{ count(production().pass) }}</td><td>{{ count(production().fail) }}</td><td>{{ percent(production().pass_rate) }}</td></tr>
            @for (item of items(); track item.id) {
              <tr><th scope="row">{{ item.name }}</th><td>{{ count(item.total) }}</td><td>{{ count(item.pass) }}</td><td>{{ count(item.fail) }}</td><td>{{ percent(item.pass_rate) }}</td></tr>
            }
          </tbody>
        </table>
      </div>
    } @else {
      <div class="pie-layout">
        <div class="pie" role="img" [style.background]="pieBackground()" [attr.aria-label]="ariaLabel()">
          <div class="pie-hole"><strong>{{ count(production().total) }}</strong><span>Total units</span></div>
        </div>
        <ul class="pie-values">
          <li><i class="pass"></i><span>PASS</span><b>{{ count(production().pass) }}</b><small>{{ percent(passShare()) }}</small></li>
          <li><i class="fail"></i><span>FAIL</span><b>{{ count(production().fail) }}</b><small>{{ percent(failShare()) }}</small></li>
        </ul>
      </div>
      @if (items().length > 1) {
        <ul class="rows">
          @for (item of items(); track item.id) {
            <li>
              <span class="name">{{ item.name }}</span>
              <span class="thin" [attr.aria-label]="item.name + ': ' + item.pass + ' PASS, ' + item.fail + ' FAIL'">
                @if (item.total) {
                  @if (item.pass) { <i class="pass" [style.flex-grow]="item.pass"></i> }
                  @if (item.fail) { <i class="fail" [style.flex-grow]="item.fail"></i> }
                } @else { <i class="none"></i> }
              </span>
              <span class="figure">{{ count(item.total) }}</span>
              <span class="figure rate">{{ percent(item.pass_rate) }}</span>
            </li>
          }
        </ul>
      }
    }
  `,
  styles: [`
    :host { display:block; }
    .pie-layout { display:flex; align-items:center; justify-content:center; gap:clamp(18px,5vw,42px); min-height:150px; padding:10px 0; }
    .pie { width:142px; height:142px; flex:0 0 142px; border-radius:50%; display:grid; place-items:center; }
    .pie-hole { width:88px; height:88px; border-radius:50%; background:var(--viz-panel, #fff); display:flex; flex-direction:column; align-items:center; justify-content:center; }
    .pie-hole strong { font-size:21px; color:var(--viz-ink); font-variant-numeric:tabular-nums; }
    .pie-hole span { font-size:10px; color:var(--viz-muted); }
    .pie-values { list-style:none; margin:0; padding:0; display:grid; gap:13px; min-width:145px; }
    .pie-values li { display:grid; grid-template-columns:10px 1fr auto auto; align-items:center; gap:8px; font-size:12px; color:var(--viz-ink); }
    .pie-values i { width:9px; height:9px; border-radius:50%; }
    .pie-values i.pass { background:var(--viz-pass); } .pie-values i.fail { background:var(--viz-fail); }
    .pie-values b { font-variant-numeric:tabular-nums; }
    .pie-values small { color:var(--viz-muted); min-width:42px; text-align:right; }
    .rows { list-style:none; margin:18px 0 0; padding:0; display:grid; gap:11px; }
    .rows li { display:grid; grid-template-columns:minmax(80px,1.1fr) minmax(70px,2fr) 54px 54px; align-items:center; gap:12px; }
    .name { font-size:12px; color:var(--viz-ink); line-height:1.3; overflow-wrap:anywhere; }
    .thin { display:flex; gap:2px; height:8px; }
    .thin i { border-radius:4px; min-width:2px; } .thin .pass { background:var(--viz-pass); } .thin .fail { background:var(--viz-fail); }
    .thin .none { flex:1; background:var(--viz-grid); }
    .figure { font-size:12px; text-align:right; font-variant-numeric:tabular-nums; color:var(--viz-ink); }
    .figure.rate { color:var(--viz-muted); }
    .total-row th, .total-row td { font-weight:700; }
  `],
})
export class DistributionChart {
  readonly production = input.required<ProductionFigures>();
  readonly items = input<BreakdownItem[]>([]);
  readonly itemLabel = input('Item');

  protected readonly showTable = signal(false);
  protected readonly count = formatCount;
  protected readonly percent = formatPercent;

  protected readonly passShare = computed(() => {
    const { total, pass } = this.production();
    return total ? (pass * 100) / total : 0;
  });
  protected readonly failShare = computed(() => {
    const { total, fail } = this.production();
    return total ? (fail * 100) / total : 0;
  });
  protected readonly pieBackground = computed(() =>
    `conic-gradient(var(--viz-pass) 0% ${this.passShare()}%, var(--viz-fail) ${this.passShare()}% 100%)`
  );
  protected readonly ariaLabel = computed(() => {
    const { pass, fail } = this.production();
    return `${pass} PASS (${formatPercent(this.passShare())}) and ${fail} FAIL (${formatPercent(this.failShare())}).`;
  });
}
