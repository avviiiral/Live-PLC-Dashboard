import { ComponentFixture, TestBed } from '@angular/core/testing';
import { Type } from '@angular/core';
import { bucket, machineFor, summaryFor } from '../../../../testing/dashboard-fixtures';
import { ComparisonChart } from './comparison-chart';
import { CycleTimeChart } from './cycle-time-chart';
import { DistributionChart } from './distribution-chart';
import { HourlyChart } from './hourly-chart';
import { HourlyFailureChart } from './hourly-failure-chart';
import { MachineStateChart } from './machine-state-chart';

function render<T>(component: Type<T>, inputs: Record<string, unknown>): ComponentFixture<T> {
  const fixture = TestBed.createComponent(component);
  for (const [name, value] of Object.entries(inputs)) fixture.componentRef.setInput(name, value);
  fixture.detectChanges();
  return fixture;
}

const text = (fixture: ComponentFixture<unknown>) => (fixture.nativeElement as HTMLElement).textContent ?? '';
const all = (fixture: ComponentFixture<unknown>, selector: string) =>
  Array.from((fixture.nativeElement as HTMLElement).querySelectorAll(selector));

describe('HourlyChart', () => {
  const buckets = [bucket(8), bucket(9, 40, 2, 12.1), bucket(10, 0, 3, 13), bucket(11)];

  it('draws one stacked column per hour with PASS and FAIL segments', () => {
    const fixture = render(HourlyChart, { buckets });
    const pass = all(fixture, 'path.viz-pass').filter((path) => path.getAttribute('d'));
    const fail = all(fixture, 'path.viz-fail').filter((path) => path.getAttribute('d'));
    expect(all(fixture, 'rect.viz-hit').length).toBe(2);
    expect(pass.length).toBe(1);
    expect(fail.length).toBe(2);
    expect(text(fixture)).toContain('PASS');
  });

  it('shows the hour readout on hover and has a table view', () => {
    const fixture = render(HourlyChart, { buckets });
    all(fixture, 'rect.viz-hit')[0].dispatchEvent(new Event('pointerenter'));
    fixture.detectChanges();
    expect(text(fixture)).toContain('09:00–10:00');
    expect(text(fixture)).toContain('42');
    (fixture.nativeElement.querySelector('.viz-toggle') as HTMLButtonElement).click();
    fixture.detectChanges();
    expect(all(fixture, 'tbody tr').length).toBe(2);
  });

  it('supports keyboard reading', () => {
    const fixture = render(HourlyChart, { buckets });
    const plot = fixture.nativeElement.querySelector('.viz-plot') as HTMLElement;
    plot.dispatchEvent(new KeyboardEvent('keydown', { key: 'ArrowRight' }));
    plot.dispatchEvent(new KeyboardEvent('keydown', { key: 'ArrowRight' }));
    fixture.detectChanges();
    expect(fixture.nativeElement.querySelector('.viz-tooltip-title').textContent).toContain('10:00');
  });

  it('shows an empty state instead of an empty chart', () => {
    const fixture = render(HourlyChart, { buckets: [bucket(8), bucket(9)], target: 120, emptyMessage: 'Nothing today.' });
    expect(fixture.nativeElement.querySelector('svg')).toBeNull();
    expect(text(fixture)).toContain('No production in this period');
    expect(text(fixture)).toContain('Nothing today.');
  });
});

describe('HourlyFailureChart', () => {
  it('shows hourly reason segments and details on hover', () => {
    const fixture = render(HourlyFailureChart, { buckets: [bucket(9, 0, 2), bucket(10, 0, 1), bucket(11)] });
    const segments = all(fixture, 'path[tabindex="0"]');
    expect(segments.length).toBe(2);
    segments[0].dispatchEvent(new Event('pointerenter'));
    fixture.detectChanges();
    expect(text(fixture)).toContain('Coil Short');
    expect(text(fixture)).toContain('09:00–10:00');
    expect(text(fixture)).toContain('Failed products this hour');
  });

  it('shows hourly reason counts in the table view', () => {
    const fixture = render(HourlyFailureChart, { buckets: [bucket(9, 0, 2)] });
    (fixture.nativeElement.querySelector('.viz-toggle') as HTMLButtonElement).click();
    fixture.detectChanges();
    expect(text(fixture)).toContain('Coil Short');
    expect(all(fixture, 'tbody tr').length).toBe(1);
  });

  it('plots only classified failure reasons and excludes Unclassified from the chart and table', () => {
    const data = bucket(9, 0, 3);
    data.failure_reasons = [{ code: 'coil_short', name: 'Coil Short', count: 2 }];
    data.unclassified_failures = 1;
    const fixture = render(HourlyFailureChart, { buckets: [bucket(8), data, bucket(10)] });

    expect(text(fixture)).not.toContain('Unclassified');
    expect(all(fixture, 'path[tabindex="0"]').length).toBe(1);
    all(fixture, 'path[tabindex="0"]')[0].dispatchEvent(new Event('pointerenter'));
    fixture.detectChanges();
    expect(text(fixture)).toContain('Coil Short');
    expect(text(fixture)).toContain('09:00–10:00');

    (fixture.nativeElement.querySelector('.viz-toggle') as HTMLButtonElement).click();
    fixture.detectChanges();
    expect(text(fixture)).not.toContain('Unclassified');
    expect(all(fixture, 'thead th').length).toBe(3);
    expect(all(fixture, 'tbody tr').length).toBe(1);
    expect(all(fixture, 'tbody tr td').map((cell) => cell.textContent?.trim())).toEqual(['3', '2']);
  });

  it('filters chart and table to the clicked failure-reason legend', () => {
    const first = bucket(9, 0, 3);
    first.failure_reasons = [
      { code: 'coil_short', name: 'Coil Short', count: 2 },
      { code: 'continuity_on', name: 'Continuity ON', count: 1 },
    ];
    const second = bucket(10, 0, 2);
    second.failure_reasons = [
      { code: 'coil_short', name: 'Coil Short', count: 1 },
      { code: 'continuity_on', name: 'Continuity ON', count: 1 },
    ];
    const fixture = render(HourlyFailureChart, { buckets: [first, second] });
    const legends = all(fixture, '.reason-legend') as HTMLButtonElement[];
    expect(legends.length).toBe(2);

    legends[1].click();
    fixture.detectChanges();
    expect(legends[1].getAttribute('aria-pressed')).toBe('true');
    expect(all(fixture, 'path[tabindex="0"]').length).toBe(2);
    expect(text(fixture)).toContain('Showing only Continuity ON failures');
    (fixture.nativeElement.querySelector('.viz-toggle') as HTMLButtonElement).click();
    fixture.detectChanges();
    expect(all(fixture, 'thead th').map((cell) => cell.textContent?.trim())).toEqual([
      'Hour', 'Reason occurrences', 'Continuity ON',
    ]);
    expect(all(fixture, 'tbody tr td').map((cell) => cell.textContent?.trim())).toEqual(['1', '1', '1', '1']);

    (fixture.nativeElement.querySelector('.viz-toggle') as HTMLButtonElement).click();
    fixture.detectChanges();
    legends[1].click();
    fixture.detectChanges();
    const activeLegend = all(fixture, '.reason-legend').find((button) =>
      button.getAttribute('aria-pressed') === 'true',
    );
    expect(activeLegend).toBeUndefined();
    expect(all(fixture, 'path[tabindex="0"]').length).toBe(4);
  });

  it('explains when failures exist but no classified reason data is available', () => {
    const data = bucket(9, 0, 1);
    data.failure_reasons = [];
    data.unclassified_failures = 1;
    const fixture = render(HourlyFailureChart, { buckets: [bucket(8), data, bucket(10)] });

    expect(fixture.nativeElement.querySelector('svg')).toBeNull();
    expect(text(fixture)).toContain('No classified failure reasons in this period');
    expect(text(fixture)).toContain('no configured failure reason is available');
  });

  it('shows an empty state when there are no failures', () => {
    const fixture = render(HourlyFailureChart, { buckets: [bucket(9)] });
    expect(fixture.nativeElement.querySelector('svg')).toBeNull();
    expect(text(fixture)).toContain('No failed products in this period');
  });
});

describe('CycleTimeChart', () => {
  it('breaks the measured line across hours without data and draws the ideal', () => {
    const fixture = render(CycleTimeChart, {
      buckets: [bucket(8, 5, 0, 11), bucket(9, 5, 0, 12), bucket(10), bucket(11, 5, 0, 14)], ideal: 12,
    });
    const path = fixture.nativeElement.querySelector('path.viz-line').getAttribute('d') as string;
    expect(path.match(/M/g)?.length).toBe(2);
    expect(path.match(/L/g)?.length).toBe(1);
    expect(fixture.nativeElement.querySelector('line.ideal-line')).not.toBeNull();
    expect(text(fixture)).toContain('Inputted 12.0 s');
    expect(text(fixture)).toContain('Inputted cycle time (backend)');
    (fixture.nativeElement.querySelector('.viz-toggle') as HTMLButtonElement).click();
    fixture.detectChanges();
    expect(text(fixture)).toContain('5 / 5');
    expect(text(fixture)).toContain('Samples / total');
  });

  it('shows only hours with measured cycle-time or idle-gap data in the chart and table', () => {
    const idleOnly = bucket(10);
    idleOnly.idle_gap_count = 1;
    idleOnly.idle_time_seconds = 75;
    const fixture = render(CycleTimeChart, {
      buckets: [bucket(8), bucket(9, 5, 0, 12), idleOnly, bucket(11, 4, 0, 14)], ideal: 12,
    });

    expect(all(fixture, 'circle.viz-marker').length).toBe(2);
    expect(all(fixture, '.viz-tick').map((node) => node.textContent?.trim()).join(' ')).toContain('09:00');
    expect(all(fixture, '.viz-tick').map((node) => node.textContent?.trim()).join(' ')).not.toContain('08:00');
    (fixture.nativeElement.querySelector('.viz-toggle') as HTMLButtonElement).click();
    fixture.detectChanges();
    expect(all(fixture, 'tbody tr').length).toBe(3);
    expect(text(fixture)).toContain('1m 15s');
  });

  it('shows an empty state when only the ideal cycle time is configured', () => {
    const fixture = render(CycleTimeChart, { buckets: [bucket(8), bucket(9)], ideal: 12 });
    expect(fixture.nativeElement.querySelector('svg')).toBeNull();
    expect(text(fixture)).toContain('No cycle-time or idle-gap measurements in this period');
  });

  it('omits the ideal when none is configured and explains missing measurements', () => {
    const withoutIdeal = render(CycleTimeChart, { buckets: [bucket(9, 5, 0, 12)], ideal: null });
    expect(withoutIdeal.nativeElement.querySelector('line.ideal-line')).toBeNull();
    const configuredOnly = render(CycleTimeChart, { buckets: [bucket(9, 5, 0, null)], ideal: 12 });
    expect(configuredOnly.nativeElement.querySelector('svg')).toBeNull();
    expect(text(configuredOnly)).toContain('No cycle-time or idle-gap measurements in this period');
  });
});

describe('DistributionChart', () => {
  it('splits PASS and FAIL with counts and percentages', () => {
    const summary = summaryFor('line');
    const fixture = render(DistributionChart, { production: summary.production, items: summary.breakdown.items, itemLabel: 'Station' });
    expect(all(fixture, '.pie').length).toBe(1);
    expect((fixture.nativeElement.querySelector('.pie') as HTMLElement).style.background).toContain('conic-gradient');
    expect(text(fixture)).toContain('PASS 96');
    expect(text(fixture)).toContain('FAIL 4');
    expect(all(fixture, '.rows li').length).toBe(2);
  });

  it('renders an empty state when nothing was produced', () => {
    const fixture = render(DistributionChart, { production: summaryFor('all', false).production });
    expect(all(fixture, '.pie').length).toBe(0);
    expect(text(fixture)).toContain('No results to split yet');
  });
});

describe('ComparisonChart', () => {
  const rows = [
    { id: 1, name: 'Slow', total: 10, pass_rate: 90, avg_cycle_time_seconds: 13.2, ideal_cycle_time_seconds: 12, selectable: true },
    { id: 2, name: 'Busy', total: 50, pass_rate: 98, avg_cycle_time_seconds: 9, ideal_cycle_time_seconds: 10, selectable: true },
    { id: 3, name: 'New', total: 0, pass_rate: null, avg_cycle_time_seconds: null, ideal_cycle_time_seconds: null, selectable: true },
  ];

  it('ranks by output and compares cycle time with each ideal', () => {
    const fixture = render(ComparisonChart, { rows, showIdeal: true });
    const names = all(fixture, '.comparison-row .name strong').map((element) => element.textContent?.trim());
    expect(names).toEqual(['Busy', 'Slow', 'New']);
    expect(text(fixture)).toContain('10.0% below');
    expect(text(fixture)).toContain('10.0% above');
    expect(text(fixture)).toContain('Not set');
  });

  it('can hide average cycle time for the Output by PLC chart in chart and table views', () => {
    const fixture = render(ComparisonChart, { rows, showAverageCycleTime: false });

    expect(text(fixture)).not.toContain('Avg cycle');
    expect(all(fixture, '.comparison-head > span').length).toBe(4);
    const chartRows = all(fixture, '.comparison-row');
    expect(chartRows.length).toBe(rows.length);
    expect(chartRows.every((row) =>
      row.querySelectorAll(':scope > span, :scope > button').length === 4,
    )).toBe(true);

    (fixture.nativeElement.querySelector('.viz-toggle') as HTMLButtonElement).click();
    fixture.detectChanges();

    expect(text(fixture)).not.toContain('Avg cycle');
    expect(all(fixture, 'thead th').length).toBe(4);
    const tableRows = all(fixture, 'tbody tr');
    expect(tableRows.length).toBe(rows.length);
    expect(tableRows.every((row) =>
      row.querySelectorAll(':scope > th, :scope > td').length === 4,
    )).toBe(true);
  });

  it('emits the selected plant, line or station in both chart and table views', () => {
    const fixture = render(ComparisonChart, { rows });
    const opened: number[] = [];
    fixture.componentInstance.rowSelected.subscribe((id) => opened.push(id));

    (all(fixture, 'button.open')[1] as HTMLButtonElement).click();
    expect(opened).toEqual([1]);

    (fixture.nativeElement.querySelector('.viz-toggle') as HTMLButtonElement).click();
    fixture.detectChanges();
    const tableButton = fixture.nativeElement.querySelector('tbody button[aria-label="Open Busy"]') as HTMLButtonElement;
    expect(tableButton).not.toBeNull();
    tableButton.click();
    expect(opened).toEqual([1, 2]);
  });
});

describe('MachineStateChart', () => {
  it('draws every reporting hour, including hours without activity', () => {
    const fixture = render(MachineStateChart, { hours: machineFor('station').hourly });
    expect(all(fixture, 'rect.viz-hit').length).toBe(24);
    expect(all(fixture, 'path.seg.running').length).toBe(3);
    expect(all(fixture, 'path.seg.idle').length).toBe(3);
    expect(all(fixture, 'path.seg.unknown').length).toBe(13); // hours 0–12; future hours stay empty
  });

  it('shows unknown time separately in the tooltip and the table', () => {
    const fixture = render(MachineStateChart, { hours: machineFor('station').hourly });
    all(fixture, 'rect.viz-hit')[10].dispatchEvent(new Event('pointerenter'));
    fixture.detectChanges();
    expect(text(fixture)).toContain('10:00–11:00');
    expect(text(fixture)).toContain('45m running');
    expect(text(fixture)).toContain('10m idle');
    expect(text(fixture)).toContain('5m unknown');
    (fixture.nativeElement.querySelector('.viz-toggle') as HTMLButtonElement).click();
    fixture.detectChanges();
    expect(text(fixture)).toContain('Unknown');
    expect(text(fixture)).toContain('81.8%');
  });

  it('explains a missing machine-state tag instead of drawing zeros', () => {
    const fixture = render(MachineStateChart, { hours: machineFor('station', 'not_configured').hourly, configured: false });
    expect(text(fixture)).toContain('Machine state tag not configured');
    expect(fixture.nativeElement.querySelector('svg')).toBeNull();
  });
});
