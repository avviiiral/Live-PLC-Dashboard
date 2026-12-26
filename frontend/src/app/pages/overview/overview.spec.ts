import { ComponentFixture, TestBed } from '@angular/core/testing';
import { provideHttpClient } from '@angular/common/http';
import {
  HttpTestingController,
  TestRequest,
  provideHttpClientTesting,
} from '@angular/common/http/testing';
import { provideRouter } from '@angular/router';
import { Overview, POLL_INTERVAL_MS, STALE_AFTER_MS } from './overview';
import {
  HIERARCHY,
  eventsFor,
  hourlyFor,
  idleAlert,
  liveFor,
  machineFor,
  summaryFor,
} from '../../../testing/dashboard-fixtures';
import { MachineUtilization, ScopeInfo, StationStatus } from '../../services/dashboard.service';
import { ProductionInactivityAlerts } from './production-inactivity-alerts';

describe('Overview dashboard', () => {
  let http: HttpTestingController;
  let fixture: ComponentFixture<Overview>;

  const element = () => fixture.nativeElement as HTMLElement;
  const text = () => element().textContent ?? '';
  const selects = () =>
    Array.from(element().querySelectorAll('.filters select')) as HTMLSelectElement[];
  /** Takes (and removes) the open, non-cancelled requests for one endpoint. */
  const take = (path: string) =>
    http
      .match((req) => req.url.endsWith(`/dashboard/${path}/`))
      .filter((request) => !request.cancelled);

  function choose(index: number, value: string) {
    const select = selects()[index];
    select.value = value;
    select.dispatchEvent(new Event('change'));
    fixture.detectChanges();
  }

  function tick(ms = 0) {
    vi.advanceTimersByTime(ms);
    fixture.detectChanges();
  }

  function respond(
    level: ScopeInfo['level'],
    produced = true,
    summary?: TestRequest,
    machine: MachineUtilization = machineFor(level),
  ): void {
    (summary ?? take('summary')[0]).flush(summaryFor(level, produced));
    take('hourly')[0].flush(hourlyFor(level, produced));
    take('recent-events')[0].flush(eventsFor(produced));
    take('machine-utilization')[0].flush(machine);
    if (level === 'station') take('station-live')[0].flush(liveFor());
    fixture.detectChanges();
  }
  const readout = (label: string) =>
    Array.from(element().querySelectorAll('.machine-readout .figure')).find(
      (figure) => figure.querySelector('.label')?.textContent?.trim() === label,
    );

  function nextSummary(): TestRequest {
    const requests = take('summary');
    expect(requests.length).toBe(1);
    return requests[0];
  }

  function start() {
    fixture = TestBed.createComponent(Overview);
    fixture.detectChanges();
    tick();
    take('hierarchy')[0].flush(HIERARCHY);
    fixture.detectChanges();
  }

  beforeEach(async () => {
    localStorage.clear();
    vi.useFakeTimers();
    await TestBed.configureTestingModule({
      imports: [Overview],
      providers: [provideHttpClient(), provideHttpClientTesting(), provideRouter([])],
    }).compileComponents();
    http = TestBed.inject(HttpTestingController);
  });

  afterEach(() => {
    fixture?.destroy();
    vi.useRealTimers();
  });

  it('loads the hierarchy and shows every plant by default', () => {
    start();
    respond('all');
    const plantOptions = Array.from(selects()[0].options).map((option) =>
      option.textContent?.trim(),
    );
    expect(plantOptions).toEqual(['All plants', 'BGLIIN', 'Pune Assembly']);
    expect(selects()[1].disabled).toBe(true);
    expect(selects()[2].disabled).toBe(true);
    expect(text()).toContain('All plants');
    expect(text()).toContain('Total Cycle');
    expect(element().querySelector('.readout .hero .value')?.textContent?.trim()).toBe('100');
  });

  it('cascades plant, line and station selections into the API scope', () => {
    start();
    respond('all');

    choose(0, '1');
    tick();
    let summary = nextSummary();
    expect(summary.request.params.get('plant_id')).toBe('1');
    respond('plant', true, summary);
    expect(Array.from(selects()[1].options).map((option) => option.textContent?.trim())).toEqual([
      'All lines',
      '20 Amp Manual',
      '32 Amp Auto',
    ]);

    choose(1, '11');
    tick();
    summary = nextSummary();
    expect(summary.request.params.get('line_id')).toBe('11');
    respond('line', true, summary);
    expect(Array.from(selects()[2].options).map((option) => option.textContent?.trim())).toEqual([
      'All stations',
      'Middle Testing',
      'Final Testing',
    ]); // server order is kept

    choose(2, '101');
    tick();
    summary = nextSummary();
    expect(summary.request.params.get('station_id')).toBe('101');
    expect(summary.request.params.has('line_id')).toBe(false);
    respond('station', true, summary);
    expect(text()).not.toContain('PLC devices');
    expect(text()).not.toContain('Physical machine state');
    expect(text()).not.toContain('Recent production');
    expect(text()).not.toContain('Monthly production');
    expect(text()).not.toContain('Tester 2');
    expect(text()).toContain('Capacity at inputted cycle time');
    expect(text()).toContain('Inputted cycle time (backend)');
    expect(text()).toContain('12.0 s');
    expect(text()).toContain('Actual is 0.80 s slower (+6.7% vs input)');
  });

  it('resets line and station when an upstream filter changes', () => {
    start();
    respond('all');
    choose(0, '1');
    tick();
    respond('plant');
    choose(1, '11');
    tick();
    respond('line');
    choose(2, '101');
    tick();
    respond('station');

    choose(0, '2');
    expect(fixture.componentInstance.filters()).toEqual({
      plantId: 2,
      lineId: null,
      stationId: null,
      date: null,
    });
    expect(selects()[2].disabled).toBe(true);
    tick();
    const summary = nextSummary();
    expect(summary.request.params.get('plant_id')).toBe('2');
    http.expectNone((req) => req.url.endsWith('/station-live/'));
    respond('plant', true, summary);
  });

  it('renders charts from the API response', () => {
    start();
    respond('all');
    expect(element().querySelectorAll('app-hourly-chart rect.viz-hit').length).toBe(3);
    expect(element().querySelectorAll('app-hourly-chart path.viz-fail[d^="M"]').length).toBe(1);
    expect(
      element().querySelector('app-cycle-time-chart path.viz-line')?.getAttribute('d'),
    ).toMatch(/^M/);
    expect(element().querySelectorAll('app-comparison-chart .row').length).toBe(HIERARCHY.plants.length);
    expect(text()).toContain('Plant comparison');
    expect(text()).toContain('Pune Assembly');
    expect(text()).toContain('Recent production');
    expect(text()).toContain('FAIL');
    expect(text()).toContain('98 / 100 cycles measured');
    expect(text()).toContain('Avg. Calibration Per Piece');
    const production = fixture.componentInstance.summary()!.production;
    expect(text()).toContain((production.total / production.pass).toFixed(2));
  });

  it('shows every configured plant, including plants with no production, and opens the selected plant', () => {
    start();
    respond('all');

    const rows = fixture.componentInstance.plantComparisonRows();
    expect(rows.map((row) => row.name)).toEqual(['BGLIIN', 'Pune Assembly']);
    expect(rows.find((row) => row.id === 2)).toMatchObject({
      total: 0, fail: 0, pass_rate: null, avg_cycle_time_seconds: null,
    });

    const plantButton = element().querySelector(
      'app-comparison-chart button[aria-label="Open Pune Assembly"]',
    ) as HTMLButtonElement;
    expect(plantButton).not.toBeNull();
    plantButton.click();
    fixture.detectChanges();

    expect(fixture.componentInstance.filters()).toEqual({
      plantId: 2, lineId: null, stationId: null, date: null,
    });

    tick();
    const summary = nextSummary();
    expect(summary.request.params.get('plant_id')).toBe('2');
    expect(summary.request.params.has('line_id')).toBe(false);
  });

  it('shows the configured PLC cycle time when the overview contains one station', () => {
    start();
    const summary = nextSummary();
    const data = summaryFor('all');
    data.stations = [data.stations[0]];
    data.hierarchy.stations = 1;
    summary.flush(data);
    take('hourly')[0].flush(hourlyFor('all'));
    take('recent-events')[0].flush(eventsFor(true));
    take('machine-utilization')[0].flush(machineFor('all'));
    fixture.detectChanges();

    expect(text()).toContain('Inputted cycle time (PLC Configuration)');
    expect(text()).toContain('12.0 s');
    expect(element().querySelector('app-cycle-time-chart line.ideal-line')).not.toBeNull();
    expect(text()).toContain('Inputted cycle time (backend)');
  });

  it('shows LIVE and IDLE words in the station-status KPI instead of numeric counts', () => {
    fixture = TestBed.createComponent(Overview);
    const page = fixture.componentInstance;
    page.stationStatus.set({
      scope: { level: 'all' },
      statuses: [{ status: 'idle' } as StationStatus],
      alerts: [],
      thresholds: { repeat_notification_seconds: 120 },
      generated_at: '2026-12-14T05:00:00+00:00',
    });
    expect(page.stationStatusKpi()).toBe('IDLE');
    expect(page.stationStatusSummary()).toBe('1 IDLE');

    page.stationStatus.set({
      scope: { level: 'all' },
      statuses: [{ status: 'live' } as StationStatus, { status: 'idle' } as StationStatus],
      alerts: [],
      thresholds: { repeat_notification_seconds: 120 },
      generated_at: '2026-12-14T05:00:00+00:00',
    });
    expect(page.stationStatusKpi()).toBe('LIVE / IDLE');
    expect(page.stationStatusSummary()).toBe('1 LIVE · 1 IDLE');
  });

  it('limits PASS/FAIL and failure reason splits to the current hour', () => {
    start();
    const summary = take('summary')[0];
    summary.flush(summaryFor('all'));
    const hourly = hourlyFor('all');
    const current = hourly.buckets.find((bucket) => bucket.is_current)!;
    current.pass = 5;
    current.fail = 2;
    current.total = 7;
    current.pass_rate = 71.43;
    current.failure_reasons = [
      { code: 'coil_short', name: 'Coil Short', count: 2 },
    ];
    take('hourly')[0].flush(hourly);
    take('recent-events')[0].flush(eventsFor(true));
    take('machine-utilization')[0].flush(machineFor('all'));
    fixture.detectChanges();

    const split = element().querySelector('app-distribution-chart') as HTMLElement;
    expect(split.textContent).toContain('PASS 5');
    expect(split.textContent).toContain('FAIL 2');
    expect(split.textContent).not.toContain('PASS 96');
    expect(split.textContent).not.toContain('FAIL 4');

    expect(text()).toContain('Current hour');
    expect(text()).toContain('Coil Short');
    expect(text()).not.toContain('Continuity ON');
  });

  it('uses full-day PASS/FAIL and failure-reason totals for a historical date', () => {
    start();
    const summary = summaryFor('all');
    summary.period = { ...summary.period, is_today: false };
    summary.production = {
      ...summary.production, total: 30, pass: 25, fail: 5, pass_rate: 83.33,
    };
    take('summary')[0].flush(summary);

    const hourly = hourlyFor('all');
    const morning = hourly.buckets.find((bucket) => bucket.label.startsWith('09:'))!;
    morning.pass = 10;
    morning.fail = 2;
    morning.total = 12;
    morning.pass_rate = 83.33;
    morning.failure_reasons = [{ code: 'coil_short', name: 'Coil Short', count: 2 }];

    const later = hourly.buckets.find((bucket) => bucket.label.startsWith('10:'))!;
    later.pass = 15;
    later.fail = 3;
    later.total = 18;
    later.pass_rate = 83.33;
    later.failure_reasons = [
      { code: 'coil_short', name: 'Coil Short', count: 1 },
      { code: 'continuity_on', name: 'Continuity ON', count: 2 },
    ];
    take('hourly')[0].flush(hourly);
    take('recent-events')[0].flush(eventsFor(true));
    take('machine-utilization')[0].flush(machineFor('all'));
    fixture.detectChanges();

    const split = element().querySelector('app-distribution-chart') as HTMLElement;
    expect(split.textContent).toContain('PASS 25');
    expect(split.textContent).toContain('FAIL 5');
    expect(text()).toContain('Selected day');
    expect(text()).toContain('Coil Short');
    expect(text()).toContain('3');
    expect(text()).toContain('Continuity ON');
    expect(text()).toContain('2');
    expect(text()).toContain('occurrence(s) this day');
  });

  it('renders hourly failure reasons and the current-hour failure split from the API response', () => {
    start();
    take('summary')[0].flush(summaryFor('all'));
    const hourly = hourlyFor('all');
    const current = hourly.buckets.find((bucket) => bucket.is_current)!;
    current.fail = 2;
    current.total = 2;
    current.pass = 0;
    current.pass_rate = 0;
    current.failure_reasons = [{ code: 'coil_short', name: 'Coil Short', count: 2 }];
    take('hourly')[0].flush(hourly);
    take('recent-events')[0].flush(eventsFor(true));
    take('machine-utilization')[0].flush(machineFor('all'));
    fixture.detectChanges();

    expect(element().querySelector('app-hourly-failure-chart')).not.toBeNull();
    expect(element().querySelector('.failure-pie')).not.toBeNull();
    expect(text()).toContain('Hourly failures by reason');
    expect(text()).toContain('Failure reason split');
    expect(
      element().querySelectorAll('app-hourly-failure-chart path[tabindex="0"]').length,
    ).toBeGreaterThan(0);
  });

  it('polls every few seconds without overlapping requests', () => {
    start();
    respond('all');
    tick(POLL_INTERVAL_MS);
    const inFlight = nextSummary();
    tick(POLL_INTERVAL_MS * 2); // the previous refresh has not answered yet
    expect(take('summary').length).toBe(0);
    respond('all', true, inFlight);
    tick(POLL_INTERVAL_MS);
    respond('all', true, nextSummary());
  });

  it('cancels an in-flight refresh when the filters change', () => {
    start();
    const [stale] = take('summary');
    choose(0, '1');
    tick();
    expect(stale.cancelled).toBe(true);
    const summary = nextSummary();
    expect(summary.request.params.get('plant_id')).toBe('1');
    respond('plant', true, summary);
  });

  it('shows empty states when nothing has been produced', () => {
    start();
    respond('all', false);
    expect(text()).toContain('No production in this period');
    expect(text()).toContain('No cycle-time or idle-gap measurements in this period');
    expect(text()).toContain('No cycles recorded yet');
    expect(element().querySelector('app-hourly-chart svg')).toBeNull();
  });

  it('explains an unreachable backend', () => {
    start();
    take('summary')[0].error(new ProgressEvent('error'), {
      status: 0,
      statusText: 'Unknown Error',
    });
    fixture.detectChanges();
    expect(text()).toContain('Production data could not be loaded');
    expect(text()).toContain('Django is running');
  });
  it('asks the user to sign in when the API rejects the session', () => {
    fixture = TestBed.createComponent(Overview);
    fixture.detectChanges();
    tick();
    take('hierarchy')[0].flush(
      { detail: 'Authentication credentials were not provided.' },
      { status: 403, statusText: 'Forbidden' },
    );
    take('summary')[0].flush(
      { detail: 'Authentication credentials were not provided.' },
      { status: 403, statusText: 'Forbidden' },
    );
    fixture.detectChanges();
    expect(text()).toContain('Sign in to see production analytics');
  });

  it('marks data as stale when refreshes stop succeeding', () => {
    start();
    respond('all');
    expect(element().querySelector('.freshness')?.classList).toContain('live');
    for (let elapsed = 0; elapsed <= STALE_AFTER_MS; elapsed += POLL_INTERVAL_MS) {
      tick(POLL_INTERVAL_MS);
      for (const request of take('summary')) {
        request.flush({ detail: 'Server error' }, { status: 500, statusText: 'Server Error' });
      }
      fixture.detectChanges();
    }
    tick(1000);
    expect(text()).toContain('Live updates paused');
    expect(element().querySelector('.freshness')?.classList).toContain('is-stale');
    expect(element().querySelector('.readout .hero .value')?.textContent?.trim()).toBe('100');
  });

  it('shows machine running, idle, utilization and unknown time', () => {
    start();
    respond('all');
    expect(readout('Physical machine running time')?.querySelector('.value')?.textContent?.trim()).toBe(
      '2h 15m',
    );
    expect(readout('Physical machine idle time')?.querySelector('.value')?.textContent?.trim()).toBe('30m');
    expect(readout('Physical machine utilization')?.querySelector('.value')?.textContent?.trim()).toBe(
      '81.8%',
    );
    expect(
      readout('Unknown / unmonitored time')?.querySelector('.value')?.textContent?.trim(),
    ).toBe('10h 15m');
    expect(element().querySelectorAll('app-machine-state-chart rect.viz-hit').length).toBe(24);
  });

  it('reloads machine-state analytics for the selected scope', () => {
    start();
    respond('all');
    choose(0, '1');
    choose(1, '11');
    choose(2, '101');
    tick();
    const [request] = take('machine-utilization');
    expect(request.request.params.get('station_id')).toBe('101');
    request.flush(machineFor('station'));
    nextSummary().flush(summaryFor('station'));
    take('hourly')[0].flush(hourlyFor('station'));
    take('recent-events')[0].flush(eventsFor(true));
    take('station-live')[0].flush(liveFor());
    fixture.detectChanges();
    expect(element().querySelector('.machine-readout')).toBeNull();
    expect(text()).not.toContain('Physical machine state');
  });

  it('explains a missing machine-state tag instead of showing zero', () => {
    start();
    respond('all', true, undefined, machineFor('all', 'not_configured'));
    expect(readout('Physical machine idle time')?.querySelector('.value')?.textContent?.trim()).toBe('—');
    expect(readout('Physical machine idle time')?.querySelector('.sub')?.textContent?.trim()).toBe(
      'Machine state tag not configured',
    );
    expect(element().querySelector('app-machine-state-chart')?.textContent).toContain(
      'Machine state tag not configured',
    );
    expect(element().querySelector('.machine-readout')?.textContent).not.toContain('0s');
  });

  it('keeps production figures when the machine-state request fails', () => {
    start();
    take('summary')[0].flush(summaryFor('all'));
    take('hourly')[0].flush(hourlyFor('all'));
    take('recent-events')[0].flush(eventsFor(true));
    take('machine-utilization')[0].flush(
      { detail: 'error' },
      { status: 500, statusText: 'Server Error' },
    );
    fixture.detectChanges();
    expect(element().querySelector('.readout .hero .value')?.textContent?.trim()).toBe('100');
    expect(element().querySelector('.machine-readout')).toBeNull();
  });

  it('notifies once per idle episode and again on recovery', () => {
    const toasts = () => Array.from(element().querySelectorAll('app-machine-alerts .toast'));
    start();
    respond('all', true, undefined, machineFor('all', 'available', [idleAlert()]));
    expect(toasts().map((toast) => toast.querySelector('strong')?.textContent)).toEqual([
      'Machine Idle Alert',
    ]);
    tick(POLL_INTERVAL_MS);
    respond('all', true, nextSummary(), machineFor('all', 'available', [idleAlert()]));
    expect(toasts().length).toBe(1);
    tick(POLL_INTERVAL_MS);
    respond('all', true, nextSummary(), machineFor('all', 'available', [idleAlert('recovered')]));
    expect(toasts().map((toast) => toast.querySelector('strong')?.textContent)).toEqual([
      'Machine Recovered',
      'Machine Idle Alert',
    ]);
  });

  it('keeps the monthly production panel at the bottom of the overview', () => {
    start();
    respond('all');
    const panels = Array.from(element().querySelectorAll('.grid > section.panel'));
    expect(panels[panels.length - 1].querySelector('h2')?.textContent).toBe('Monthly production');
    expect(
      panels.findIndex((panel) => panel.querySelector('h2')?.textContent === 'Machine state'),
    ).toBeLessThan(panels.length - 1);
  });

  it('opens the selected station chart in a modal and closes it on request', () => {
    start();
    respond('all');
    choose(0, '1');
    tick();
    respond('plant', true, nextSummary());
    choose(1, '11');
    tick();
    respond('line', true, nextSummary());
    choose(2, '101');
    tick();
    respond('station', true, nextSummary());

    const launch = Array.from(element().querySelectorAll('.chart-launcher button'))
      .find((button) => button.textContent?.trim() === 'Hourly production') as HTMLButtonElement;
    expect(launch).toBeTruthy();
    launch.click();
    fixture.detectChanges();
    expect(element().querySelector('[role="dialog"] h2')?.textContent).toBe('Hourly production');

    (element().querySelector('.chart-modal-close') as HTMLButtonElement).click();
    fixture.detectChanges();
    expect(element().querySelector('[role="dialog"]')).toBeNull();
  });

  it('shows OEE breakdown values for the selected historical production date', () => {
    start();
    respond('all');
    const input = element().querySelector('.filters input[type=date]') as HTMLInputElement;
    input.value = '2026-11-30';
    input.dispatchEvent(new Event('change'));
    tick();

    const summaryRequest = nextSummary();
    expect(summaryRequest.request.params.get('date_from')).toBe('2026-11-30');
    expect(summaryRequest.request.params.get('date_to')).toBe('2026-11-30');

    const historical = summaryFor('all');
    historical.period = {
      ...historical.period, date_from: '2026-11-30', date_to: '2026-11-30', is_today: false,
    };
    historical.production = {
      ...historical.production, total: 30, pass: 27, fail: 3, pass_rate: 90,
    };
    historical.stations = [{
      ...historical.stations[0],
      total: 30, pass: 27, fail: 3,
      ideal_cycle_time_seconds: 11.4,
      oee: {
        availability_percent: 90,
        performance_percent: 95,
        quality_percent: 90,
        oee_percent: 76.95,
        scheduled_seconds: 480,
        maintenance_excluded_seconds: 80,
        idle_seconds: 40,
        operating_seconds: 360,
        ideal_cycle_time_seconds: 11.4,
        reason: null,
      },
    }];
    summaryRequest.flush(historical);
    take('hourly')[0].flush(hourlyFor('all'));
    take('recent-events')[0].flush(eventsFor(true));
    take('machine-utilization')[0].flush(machineFor('all'));
    fixture.detectChanges();

    expect(text()).toContain('Historical report');
    expect(text()).toContain('30 Nov 2026');
    expect(text()).toContain('77.0%');
    expect(text()).toContain('90.0%');
    expect(text()).toContain('95.0%');
    expect(text()).toContain('Maintenance excluded');
    expect(text()).toContain('8m');
    expect(text()).toContain('1m 20s');
    expect(text()).toContain('40s');
    expect(text()).toContain('6m');
  });
});
