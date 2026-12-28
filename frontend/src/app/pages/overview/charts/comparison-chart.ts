import { ChangeDetectionStrategy, Component, computed, input, output, signal } from '@angular/core';
import { formatCount, formatPercent, formatSeconds } from '../format';

export interface ComparisonRow {
  id: number;
  name: string;
  context?: string;
  /** Successful production count; displayed as Output. */
  total: number;
  /** Failed production count, shown as the red segment. */
  fail: number;
  pass_rate: number | null;
  avg_cycle_time_seconds: number | null;
  ideal_cycle_time_seconds?: number | null;
  /** Row can be opened (drill-down) by the parent. */
  selectable?: boolean;
}

const VISIBLE_ROWS = 12;

/** Ranked horizontal bars of output, with cycle time against each station's own ideal. */
@Component({
  selector: 'app-comparison-chart',
  changeDetection: ChangeDetectionStrategy.OnPush,
  template: `
    <div class="viz-toolbar">
      <span class="viz-note">Ranked by output in this period</span>
      <button type="button" class="viz-toggle" (click)="showTable.set(!showTable())" [attr.aria-pressed]="showTable()">
        {{ showTable() ? 'Chart view' : 'Table view' }}
      </button>
    </div>
    @if (!rows().length) {
      <div class="viz-empty compact" role="status"><strong>Nothing to compare</strong><span>{{ emptyMessage() }}</span></div>
    } @else if (showTable()) {
      <div class="viz-table-wrap">
        <table class="viz-table">
          <thead><tr>
            <th scope="col">{{ itemLabel() }}</th><th scope="col">Output (PASS)</th><th scope="col">FAIL</th><th scope="col">PASS rate</th>
            @if (showAverageCycleTime()) { <th scope="col">Avg cycle</th> }
            @if (showIdeal()) { <th scope="col">Ideal</th><th scope="col">Against ideal</th> }
          </tr></thead>
          <tbody>
            @for (row of ranked(); track row.id) {
              <tr>
                <th scope="row">
                  @if (row.selectable) {
                    <button type="button" class="table-name open" (click)="rowSelected.emit(row.id)" [attr.aria-label]="'Open ' + row.name">
                      {{ row.name }}@if (row.context) {<small>{{ row.context }}</small>}
                    </button>
                  } @else {
                    <span class="table-name">{{ row.name }}@if (row.context) {<small>{{ row.context }}</small>}</span>
                  }
                </th>
                <td>{{ count(row.total) }}</td><td>{{ count(row.fail) }}</td><td>{{ percent(row.pass_rate) }}</td>
                @if (showAverageCycleTime()) { <td>{{ seconds(row.avg_cycle_time_seconds) }}</td> }
                @if (showIdeal()) { <td>{{ idealText(row) }}</td><td>{{ deviation(row) }}</td> }
              </tr>
            }
          </tbody>
        </table>
      </div>
    } @else {
      <div class="comparison-grid" [class.with-ideal]="showIdeal()" [class.without-cycle-time]="!showAverageCycleTime()" role="list">
        <div class="comparison-head" aria-hidden="true">
          <span>{{ itemLabel() }}</span><span>Output (PASS)</span><span class="num">FAIL</span><span class="num">PASS rate</span>
          @if (showAverageCycleTime()) { <span class="num">Avg cycle</span> }
          @if (showIdeal()) { <span class="num">Ideal</span> }
        </div>
        @for (row of visible(); track row.id) {
          <div class="comparison-row" role="listitem">
            @if (row.selectable) {
              <button type="button" class="name open" (click)="rowSelected.emit(row.id)" [attr.aria-label]="'Open ' + row.name">
                <strong>{{ row.name }}</strong>@if (row.context) {<small>{{ row.context }}</small>}
              </button>
            } @else {
              <span class="name"><strong>{{ row.name }}</strong>@if (row.context) {<small>{{ row.context }}</small>}</span>
            }
            <span class="track" [class.track-hidden-average]="!showAverageCycleTime()" role="img" [attr.aria-label]="'PASS ' + count(row.total) + ', FAIL ' + count(row.fail)">
              @if (row.total + row.fail > 0) {
                <span class="stack" [style.width.%]="share(row)">
                  @if (row.total > 0) { <i class="bar pass-bar" [style.flex]="row.total"></i> }
                  @if (row.fail > 0) { <i class="bar fail-bar" [style.flex]="row.fail"></i> }
                </span>
              }
              <b>{{ count(row.total) }}</b>
            </span>
            <span class="num">{{ count(row.fail) }}</span>
            <span class="num">{{ percent(row.pass_rate) }}</span>
            @if (showAverageCycleTime()) { <span class="num">{{ seconds(row.avg_cycle_time_seconds) }}</span> }
            @if (showIdeal()) {
              <span class="num ideal" [class.unset]="row.ideal_cycle_time_seconds == null">
                {{ idealText(row) }}@if (deviation(row); as text) {<small>{{ text }}</small>}
              </span>
            }
          </div>
        }
      </div>
      @if (hidden() > 0) { <p class="viz-note more">{{ hidden() }} more in the table view.</p> }
    }
  `,
  styles: [`
    :host { display:block; min-width:0; max-width:100%; overflow-x:auto; }
    .comparison-grid { display:grid; gap:2px; width:100%; min-width:680px; }
    .comparison-head, .comparison-row {
      display:grid;
      grid-template-columns:minmax(145px,1.4fr) minmax(220px,2.4fr) 64px 86px 90px;
      gap:16px;
      align-items:center;
    }
    .with-ideal .comparison-head, .with-ideal .comparison-row {
      grid-template-columns:minmax(145px,1.35fr) minmax(190px,2.2fr) 58px 82px 82px 104px;
    }
    .without-cycle-time .comparison-head, .without-cycle-time .comparison-row {
      grid-template-columns:minmax(145px,1.4fr) minmax(260px,2.4fr) 64px 86px;
    }
    .with-ideal.without-cycle-time .comparison-head, .with-ideal.without-cycle-time .comparison-row {
      grid-template-columns:minmax(145px,1.35fr) minmax(220px,2.2fr) 58px 82px 104px;
    }
    .comparison-head { font-size:11px; color:var(--viz-muted); padding:0 0 6px; border-bottom:1px solid var(--viz-grid); }
    .comparison-row { padding:9px 0; border-bottom:1px solid var(--viz-grid); }
    .comparison-row:last-child { border-bottom:0; }
    .name { display:grid; min-width:0; text-align:left; }
    .open { border:0; background:none; padding:0; color:inherit; cursor:pointer; }
    .open:hover strong, .table-name.open:hover { text-decoration:underline; text-underline-offset:3px; }
    .table-name { display:inline-grid; gap:2px; text-align:left; font:inherit; font-weight:600; }
    .table-name small { color:var(--viz-muted); font-size:11px; font-weight:400; }
    .name strong { font-size:12.5px; font-weight:600; overflow:hidden; text-overflow:ellipsis; white-space:nowrap; }
    .name small { font-size:11px; color:var(--viz-muted); overflow:hidden; text-overflow:ellipsis; white-space:nowrap; }
    .track { display:flex; align-items:center; gap:8px; min-width:0; }
    .track-hidden-average { grid-column:2; }
    .stack { display:flex; flex:0 1 auto; min-width:0; max-width:calc(100% - 56px); height:14px; overflow:hidden; border-radius:0 4px 4px 0; }
    .bar { display:block; min-width:0; height:14px; }
    .pass-bar { background:#16a34a; }
    .fail-bar { background:var(--viz-fail, #D97706); }
    .track b { font-size:12px; font-weight:600; font-variant-numeric:tabular-nums; }
    .num { font-size:12px; text-align:right; font-variant-numeric:tabular-nums; }
    .ideal { display:grid; } .ideal small { font-size:10.5px; color:var(--viz-muted); }
    .ideal.unset { color:var(--viz-muted); }
    .more { margin:10px 0 0; }
    @media (max-width:700px) {
      .comparison-head { display:none; }
      .row, .with-ideal .comparison-row { grid-template-columns:1fr 64px 64px; row-gap:6px; }
      .comparison-row .name { grid-column:1 / -1; }
      .comparison-row .track { grid-column:1 / -1; order:0; }
      .track { grid-column:1 / -1; order:-1; }
    }
  `],
})
export class ComparisonChart {
  readonly rows = input.required<ComparisonRow[]>();
  readonly itemLabel = input('Station');
  readonly showIdeal = input(false);
  /** Whether the average measured cycle time column is displayed. */
  readonly showAverageCycleTime = input(true);
  readonly emptyMessage = input('No stations are configured in this view.');
  readonly rowSelected = output<number>();

  protected readonly showTable = signal(false);
  protected readonly count = formatCount;
  protected readonly percent = formatPercent;
  protected readonly seconds = formatSeconds;

  protected readonly ranked = computed(() =>
    [...this.rows()].sort((a, b) => b.total - a.total || a.name.localeCompare(b.name)));
  protected readonly visible = computed(() => this.ranked().slice(0, VISIBLE_ROWS));
  protected readonly hidden = computed(() => Math.max(0, this.rows().length - VISIBLE_ROWS));
  private readonly maxTotal = computed(() => Math.max(1, ...this.rows().map((row) => row.total)));

  protected share(row: ComparisonRow): number {
    const outputTotal = row.total + row.fail;
    const maxOutput = Math.max(1, ...this.rows().map((item) => item.total + item.fail));
    return Math.max(0.8, (outputTotal / maxOutput) * 100);
  }

  protected idealText(row: ComparisonRow): string {
    return row.ideal_cycle_time_seconds == null ? 'Not set' : formatSeconds(row.ideal_cycle_time_seconds);
  }

  protected deviation(row: ComparisonRow): string {
    const ideal = row.ideal_cycle_time_seconds;
    const actual = row.avg_cycle_time_seconds;
    if (ideal == null || actual == null || ideal <= 0) return '';
    const percent = ((actual - ideal) / ideal) * 100;
    if (Math.abs(percent) < 0.5) return 'at ideal';
    return `${Math.abs(percent).toFixed(1)}% ${percent > 0 ? 'above' : 'below'}`;
  }
}
