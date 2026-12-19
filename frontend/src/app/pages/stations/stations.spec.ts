import { ComponentFixture, TestBed } from '@angular/core/testing';
import { ConfigurationService, ShiftConfig, StationSchedule } from '../../services/configuration.service';
import { StationsPage } from './stations';
import { AuthService } from '../../services/auth.service';

const dayShift = (): ShiftConfig => ({
  id: 1, name: 'Shift 1', start_time: '08:00', end_time: '17:00', working_days: [1, 2, 3, 4, 5, 6], is_enabled: true,
  breaks: [{ id: 2, name: 'Lunch', start_time: '13:00', end_time: '13:30', is_enabled: true }],
});

const stationSchedule = (overrides: Partial<StationSchedule> = {}): StationSchedule => ({
  station: {
    id: 5, station_id: 'MT', name: 'Middle Testing', is_active: true,
    line: { id: 2, line_id: '20-AMP', name: '20 Amp Manual' }, plant: { id: 1, name: 'BGLIIN' },
  },
  cycle_time_mode: 'CUSTOM',
  ideal_cycle_time_seconds: 45,
  idle_timeout_minutes: 2,
  schedule_mode: 'CUSTOM',
  shifts: [dayShift()],
  line_defaults: { default_ideal_cycle_time_seconds: 45, shifts: [dayShift()] },
  effective: {
    cycle_time_seconds: 45, cycle_time_source: 'station', idle_timeout_minutes: 2,
    idle_threshold_seconds: 120, repeat_notification_seconds: 120, schedule_source: 'station',
    shifts: [{ name: 'Shift 1', start_time: '08:00', end_time: '17:00', working_days: [1, 2, 3, 4, 5, 6],
      breaks: [{ name: 'Lunch', start_time: '13:00', end_time: '13:30' }] }],
    working_days: [1, 2, 3, 4, 5, 6], timezone: 'Asia/Kolkata', monitoring_enabled: true, issues: [],
  },
  ...overrides,
});

describe('StationsPage station-level production configuration', () => {
  let api: Record<string, ReturnType<typeof vi.fn>>;
  let fixture: ComponentFixture<StationsPage>;
  let page: StationsPage;
  const text = () => (fixture.nativeElement as HTMLElement).textContent ?? '';
  const buttons = (label: string) =>
    Array.from((fixture.nativeElement as HTMLElement).querySelectorAll('button'))
      .filter((button) => button.textContent?.trim() === label);

  async function render() {
    fixture.detectChanges();
    await fixture.whenStable();
    fixture.detectChanges();
  }

  async function openStation() {
    await page.onPlantChange(1);
    await page.onLineChange(2);
    await page.onStationChange(5);
    await render();
  }

  beforeEach(() => {
    api = {
      plants: vi.fn().mockResolvedValue([{ id: 1, plant_id: 'BGLIIN', name: 'BGLIIN' }]),
      lines: vi.fn().mockResolvedValue([{ id: 2, line_id: '20-AMP', name: '20 Amp Manual' }]),
      stations: vi.fn().mockResolvedValue([{ id: 5, station_id: 'MT', name: 'Middle Testing' }]),
      lineSchedule: vi.fn(),
      saveLineSchedule: vi.fn(),
      stationSchedule: vi.fn().mockResolvedValue(stationSchedule()),
      saveStationSchedule: vi.fn().mockResolvedValue(stationSchedule()),
    };
    TestBed.configureTestingModule({
      imports: [StationsPage],
      providers: [
        { provide: ConfigurationService, useValue: api },
        {
          provide: AuthService,
          useValue: {
            user: () => ({
              authenticated: true, is_superuser: true,
              can_edit_schedule: true, can_edit_maintenance: true,
            }),
          },
        },
      ],
    });
    fixture = TestBed.createComponent(StationsPage);
    page = fixture.componentInstance;
  });

  it('shows station-level inputs and does not expose line-wide schedule editing', async () => {
    await page.onPlantChange(1);
    await page.onLineChange(2);
    await render();
    expect(api['lineSchedule']).not.toHaveBeenCalled();
    expect(text()).not.toContain('Production line defaults');
    await page.onStationChange(5);
    await render();
    expect(text()).toContain('Ideal cycle time');
    expect(text()).toContain('IDLE timeout');
    expect(text()).toContain('Shifts and breaks');
    expect(text()).toContain('Save station configuration');
  });

  it('loads the station schedule and maintenance configuration independently', async () => {
    await openStation();
    expect(api['stationSchedule']).toHaveBeenCalledWith(5);
    expect(page.cycleMode).toBe('CUSTOM');
    expect(page.scheduleMode).toBe('CUSTOM');
    expect(page.stationCycleDraft).toBe('45');
    expect(page.stationIdleTimeoutDraft).toBe('2');
    expect(page.stationShifts[0].name).toBe('Shift 1');
    expect(text()).toContain('Effective configuration');
    expect(text()).toContain('Asia/Kolkata');
  });

  it('saves cycle time, idle timeout and shifts as station-owned settings', async () => {
    await openStation();
    page.stationCycleDraft = '60';
    page.stationIdleTimeoutDraft = '2.5';
    page.stationShifts[0].breaks[0].start_time = '12:30';
    page.stationState.dirty.set(true);
    await page.saveStation();
    expect(api['saveStationSchedule']).toHaveBeenCalledWith(5, expect.objectContaining({
      cycle_time_mode: 'CUSTOM', ideal_cycle_time_seconds: 60,
      idle_timeout_minutes: 2.5, schedule_mode: 'CUSTOM',
      shifts: [expect.objectContaining({
        name: 'Shift 1', start_time: '08:00',
        breaks: [expect.objectContaining({ start_time: '12:30' })],
      })],
    }));
    expect(page.stationState.message()).toBe('Station configuration saved.');
  });

  it('rejects invalid cycle time and idle timeout values', async () => {
    await openStation();
    page.stationCycleDraft = '0';
    await page.saveStation();
    expect(page.stationState.errors()).toContain('Custom ideal cycle time must be a positive number of seconds.');
    expect(api['saveStationSchedule']).not.toHaveBeenCalled();

    page.stationCycleDraft = '45';
    page.stationIdleTimeoutDraft = '1441';
    await page.saveStation();
    expect(page.stationState.errors()).toContain(
      'Idle timeout must be a positive number of minutes no greater than 1440, or empty.',
    );
    expect(api['saveStationSchedule']).not.toHaveBeenCalled();
  });

  it('rejects invalid shift and break configurations', async () => {
    await openStation();
    page.stationShifts[0].breaks[0].start_time = '16:45';
    page.stationShifts[0].breaks[0].end_time = '17:15';
    await page.saveStation();
    expect(page.stationState.errors()).toContain(
      'Shift 1 (Shift 1), break 1: must fall entirely inside 08:00–17:00.',
    );
    expect(api['saveStationSchedule']).not.toHaveBeenCalled();
  });
});
