import { ChangeDetectionStrategy, Component, computed, input, signal } from '@angular/core';
import { BreakdownItem, ProductionFigures } from '../../../services/dashboard.service';
import { formatCount, formatPercent } from '../format';

/** Minimum block width (px at a typical card width) before a share is printed inside. */
const LABEL_MIN_SHARE = 14;

/** PASS vs FAIL split: one tall segmented bar for the scope, thin bars per child. */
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
      <div class="tall" role="img" [attr.aria-label]="ariaLabel()">
        @if (passShare() > 0) {
          <div class="block pass" [style.flex-grow]="production().pass" [attr.title]="'PASS ' + count(production().pass)">
            @if (passShare() >= labelMin) { <span>{{ percent(passShare()) }}</span> }
          </div>
        }
        @if (failShare() > 0) {
          <div class="block fail" [style.flex-grow]="production().fail" [attr.title]="'FAIL ' + count(production().fail)">
            @if (failShare() >= labelMin) { <span>{{ percent(failShare()) }}</span> }
          </div>
        }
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
    .tall { display:flex; gap:2px; height:28px; margin:6px 0 4px; }
    .block { min-width:3px; border-radius:4px; display:flex; align-items:center; padding:0 9px; }
    .block span { color:#0f1a14; font-size:12px; font-weight:700; white-space:nowrap; }
    .block.pass { background:var(--viz-pass); } .block.fail { background:var(--viz-fail); }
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
  protected readonly labelMin = LABEL_MIN_SHARE;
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
  protected readonly ariaLabel = computed(() => {
    const { pass, fail } = this.production();
    return `${pass} PASS (${formatPercent(this.passShare())}) and ${fail} FAIL (${formatPercent(this.failShare())}).`;
  });
}
