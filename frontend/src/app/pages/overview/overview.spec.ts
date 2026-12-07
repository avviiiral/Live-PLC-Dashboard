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
  liveFor,
  summaryFor,
} from '../../../testing/dashboard-fixtures';
import { ScopeInfo } from '../../services/dashboard.service';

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

  function respond(level: ScopeInfo['level'], produced = true, summary?: TestRequest): void {
    (summary ?? take('summary')[0]).flush(summaryFor(level, produced));
    take('hourly')[0].flush(hourlyFor(level, produced));
    take('recent-events')[0].flush(eventsFor(produced));
    if (level === 'station') take('station-live')[0].flush(liveFor());
    fixture.detectChanges();
  }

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
    expect(text()).toContain('PLC devices');
    expect(text()).toContain('Tester 2');
    expect(text()).toContain('Connection error');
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
    expect(element().querySelectorAll('app-hourly-chart rect.viz-hit').length).toBe(24);
    expect(element().querySelectorAll('app-hourly-chart path.viz-fail[d^="M"]').length).toBe(1);
    expect(
      element().querySelector('app-cycle-time-chart path.viz-line')?.getAttribute('d'),
    ).toMatch(/^M/);
    expect(element().querySelectorAll('app-comparison-chart .row').length).toBe(2);
    expect(text()).toContain('Recent production');
    expect(text()).toContain('FAIL');
    expect(text()).toContain('98 / 100 cycles measured');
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
    fixture.detectChanges();

    expect(text()).toContain('Inputted cycle time (PLC Configuration)');
    expect(text()).toContain('12.0 s');
    expect(element().querySelector('app-cycle-time-chart line.ideal-line')).not.toBeNull();
    expect(text()).toContain('Inputted cycle time (backend)');
  });

  it('renders hourly failure reasons from the hourly API response', () => {
    start();
    respond('all');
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
    expect(text()).toContain('No actual cycle-time samples in this period');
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

  it('requests the selected historical date', () => {
    start();
    respond('all');
    const input = element().querySelector('.filters input[type=date]') as HTMLInputElement;
    input.value = '2026-11-30';
    input.dispatchEvent(new Event('change'));
    tick();
    const summary = nextSummary();
    expect(summary.request.params.get('date_from')).toBe('2026-11-30');
    expect(summary.request.params.get('date_to')).toBe('2026-11-30');
    respond('all', true, summary);
  });
});
