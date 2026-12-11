import { TestBed } from '@angular/core/testing';
import { StationStatus } from '../../services/dashboard.service';
import { ProductionInactivityStatusComponent } from './production-inactivity-status';

const status = (overrides: Partial<StationStatus>): StationStatus => ({
  id: 'station:1', station: { id: 1, code: 'S1', name: 'Station 1' },
  line: { id: 1, code: 'L', name: 'Line' }, plant: { id: 1, code: 'P', name: 'Plant' },
  last_result: 'PASS', last_result_at: '2026-12-07T06:30:00+00:00', elapsed_seconds: 30, active_idle_seconds: 30,
  current_shift_idle_seconds: 0, current_shift_scheduled_seconds: 3600, current_shift_idle_percent: 0,
  status: 'live', connection_status: 'connected', next_notification_at: null,
  effective_cycle_time_seconds: 45, idle_multiplier: 2, idle_grace_seconds: 30, idle_threshold_seconds: 120,
  cycle_time_mode: 'INHERIT', schedule_mode: 'INHERIT', effective_schedule_source: 'line',
  current_shift: { name: 'Day', start_time: '08:00', end_time: '17:00' }, current_break: null,
  monitoring_enabled: true, configuration_issues: [],
  ...overrides,
});

describe('Station status panel', () => {
  it('shows an empty state and zero LIVE/IDLE totals without stations', () => {
    const fixture = TestBed.createComponent(ProductionInactivityStatusComponent);
    fixture.componentRef.setInput('statuses', []);
    fixture.detectChanges();
    const text = (fixture.nativeElement as HTMLElement).textContent ?? '';
    expect(text).toContain('0 LIVE');
    expect(text).toContain('0 IDLE');
    expect(text).toContain('No active stations are configured in this scope.');
  });

  it('marks a station IDLE exactly at the threshold the backend reports', () => {
    const fixture = TestBed.createComponent(ProductionInactivityStatusComponent);
    fixture.componentRef.setInput('statuses', [
      status({ id: 'below', status: 'live', active_idle_seconds: 119, station: { id: 1, code: 'A', name: 'Below' } }),
      status({ id: 'at', status: 'idle', active_idle_seconds: 120, station: { id: 2, code: 'B', name: 'At' } }),
    ]);
    fixture.detectChanges();
    const notes = (fixture.nativeElement as HTMLElement).querySelectorAll('.alert-note');
    expect(notes.length).toBe(1);
    expect(notes[0].textContent).toContain('Idle for 2m');
  });

  it('shows cumulative idle time and percentage for the current shift', () => {
    const fixture = TestBed.createComponent(ProductionInactivityStatusComponent);
    fixture.componentRef.setInput('statuses', [
      status({
        current_shift_idle_seconds: 4500,
        current_shift_scheduled_seconds: 30600,
        current_shift_idle_percent: 14.71,
      }),
    ]);
    fixture.detectChanges();
    const text = (fixture.nativeElement as HTMLElement).textContent ?? '';
    expect(text).toContain('Idle this shift');
    expect(text).toContain('1h 15m');
    expect(text).toContain('14.71% of scheduled shift time');
  });

  it('distinguishes every schedule-aware state', () => {
    const fixture = TestBed.createComponent(ProductionInactivityStatusComponent);
    fixture.componentRef.setInput('statuses', [
      status({ id: 'a', station: { id: 1, code: 'A', name: 'A live' } }),
      status({ id: 'b', station: { id: 2, code: 'B', name: 'B idle' }, status: 'idle', active_idle_seconds: 150 }),
      status({ id: 'c', station: { id: 3, code: 'C', name: 'C break' }, status: 'on_break',
        current_break: { name: 'Lunch', start_time: '13:00', end_time: '13:30' } }),
      status({ id: 'd', station: { id: 4, code: 'D', name: 'D outside' }, status: 'outside_shift', current_shift: null }),
      status({ id: 'e', station: { id: 5, code: 'E', name: 'E unconfigured' }, status: 'not_configured',
        active_idle_seconds: null, monitoring_enabled: false, configuration_issues: ['Ideal cycle time is not configured.'] }),
      status({ id: 'f', station: { id: 6, code: 'F', name: 'F maintenance' }, status: 'maintenance',
        active_idle_seconds: null, maintenance_until: '2026-12-07T07:00:00+00:00' }),
    ]);
    fixture.detectChanges();
    const text = (fixture.nativeElement as HTMLElement).textContent ?? '';
    for (const label of ['1 LIVE', '1 IDLE', '1 ON BREAK', '1 OUTSIDE SHIFT', '1 SCHEDULE NOT CONFIGURED', '1 UNDER MAINTENANCE']) {
      expect(text).toContain(label);
    }
    expect(text).not.toContain('NO DATA');
    expect(text).toContain('Idle clock paused · Lunch until 13:30');
    expect(text).toContain('Idle clock paused · outside shift');
    expect(text).toContain('Ideal cycle time is not configured. Configure it on the Stations page.');
    expect(text).toContain('push alert at the threshold, then every 2 minutes of scheduled time');
    const idleRows = (fixture.nativeElement as HTMLElement).querySelectorAll('.alert-note');
    expect(idleRows.length).toBe(1);
  });
});
