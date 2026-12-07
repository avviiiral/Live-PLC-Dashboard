import { TestBed } from '@angular/core/testing';
import { provideHttpClient } from '@angular/common/http';
import { HttpTestingController, provideHttpClientTesting } from '@angular/common/http/testing';
import { DashboardService, filterParams } from './dashboard.service';
import { eventsFor, hourlyFor, liveFor, machineFor, summaryFor } from '../../testing/dashboard-fixtures';

describe('DashboardService', () => {
  let http: HttpTestingController;
  let service: DashboardService;

  beforeEach(() => {
    TestBed.configureTestingModule({ providers: [provideHttpClient(), provideHttpClientTesting()] });
    http = TestBed.inject(HttpTestingController);
    service = TestBed.inject(DashboardService);
  });

  afterEach(() => http.verify());

  it('sends only the most specific scope id and the selected date', () => {
    const params = filterParams({ plantId: 1, lineId: 11, stationId: 101, date: '2026-12-01' });
    expect(params.get('station_id')).toBe('101');
    expect(params.has('plant_id')).toBe(false);
    expect(params.get('date_from')).toBe('2026-12-01');
    expect(params.get('date_to')).toBe('2026-12-01');
    expect(filterParams({ plantId: null, lineId: null, stationId: null, date: null }).keys()).toEqual([]);
  });

  it('loads a station snapshot including live PLC values', () => {
    let result: unknown;
    service.snapshot({ plantId: 1, lineId: 11, stationId: 101, date: null }).subscribe((value) => (result = value));
    http.expectOne((req) => req.url.endsWith('/dashboard/summary/') && req.params.get('station_id') === '101').flush(summaryFor('station'));
    http.expectOne((req) => req.url.endsWith('/dashboard/hourly/')).flush(hourlyFor('station'));
    const events = http.expectOne((req) => req.url.endsWith('/dashboard/recent-events/'));
    expect(events.request.params.get('limit')).toBe('15');
    expect(events.request.withCredentials).toBe(true);
    events.flush(eventsFor());
    http.expectOne((req) => req.url.endsWith('/dashboard/station-live/')).flush(liveFor());
    http.expectOne((req) => req.url.endsWith('/dashboard/machine-utilization/') && req.params.get('station_id') === '101')
      .flush(machineFor('station'));
    expect(result).toBeTruthy();
  });

  it('still loads production figures when machine-state analytics fail', () => {
    let result: { machine: unknown } | undefined;
    service.snapshot({ plantId: null, lineId: null, stationId: null, date: null }).subscribe((value) => (result = value));
    http.expectOne((req) => req.url.endsWith('/dashboard/summary/')).flush(summaryFor('all'));
    http.expectOne((req) => req.url.endsWith('/dashboard/hourly/')).flush(hourlyFor('all'));
    http.expectOne((req) => req.url.endsWith('/dashboard/recent-events/')).flush(eventsFor());
    http.expectOne((req) => req.url.endsWith('/dashboard/machine-utilization/'))
      .flush({ detail: 'error' }, { status: 500, statusText: 'Server Error' });
    expect(result?.machine).toBeNull();
  });

  it('skips the live PLC request outside the station view', () => {
    service.snapshot({ plantId: 1, lineId: null, stationId: null, date: null }).subscribe();
    http.expectOne((req) => req.url.endsWith('/dashboard/summary/')).flush(summaryFor('plant'));
    http.expectOne((req) => req.url.endsWith('/dashboard/hourly/')).flush(hourlyFor('plant'));
    http.expectOne((req) => req.url.endsWith('/dashboard/recent-events/')).flush(eventsFor());
    http.expectOne((req) => req.url.endsWith('/dashboard/machine-utilization/')).flush(machineFor('plant'));
    http.expectNone((req) => req.url.endsWith('/dashboard/station-live/'));
  });
});
