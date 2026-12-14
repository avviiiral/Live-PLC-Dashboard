import { ComponentFixture, TestBed } from '@angular/core/testing';
import { ConfigurationService, LineSchedule, ShiftConfig, StationSchedule } from '../../services/configuration.service';
import { StationsPage } from './stations';
import { AuthService } from '../../services/auth.service';

const dayShift = (): ShiftConfig => ({
  id: 1, name: 'Shift 1', start_time: '08:00', end_time: '17:00', working_days: [1, 2, 3, 4, 5, 6], is_enabled: true,
  breaks: [{ id: 2, name: 'Lunch', start_time: '13:00', end_time: '13:30', is_enabled: true }],
});

const lineSchedule = (overrides: Partial<LineSchedule> = {}): LineSchedule => ({
  line: { id: 2, line_id: '20-AMP', name: '20 Amp Manual', plant: { id: 1, name: 'BGLIIN' } },
  default_ideal_cycle_time_seconds: 45,
  timezone: 'Asia/Kolkata',
  shifts: [dayShift()],
  inheriting_stations: [{ id: 5, station_id: 'MT', name: 'Middle Testing', inherits_cycle_time: true, inherits_schedule: true }],
  ...overrides,
});

const stationSchedule = (overrides: Partial<StationSchedule> = {}): StationSchedule => ({
  station: {
    id: 5, station_id: 'MT', name: 'Middle Testing', is_active: true,
    line: { id: 2, line_id: '20-AMP', name: '20 Amp Manual' }, plant: { id: 1, name: 'BGLIIN' },
  },
  cycle_time_mode: 'INHERIT',
  ideal_cycle_time_seconds: null,
  idle_timeout_minutes: 2,
  schedule_mode: 'INHERIT',
  shifts: [],
  line_defaults: { default_ideal_cycle_time_seconds: 45, shifts: [dayShift()] },
  effective: {
    cycle_time_seconds: 45, cycle_time_source: 'line', idle_timeout_minutes: 2,
    idle_threshold_seconds: 120, repeat_notification_seconds: 120, schedule_source: 'line',
    shifts: [{ name: 'Shift 1', start_time: '08:00', end_time: '17:00', working_days: [1, 2, 3, 4, 5, 6],
      breaks: [{ name: 'Lunch', start_time: '13:00', end_time: '13:30' }] }],
    working_days: [1, 2, 3, 4, 5, 6], timezone: 'Asia/Kolkata', monitoring_enabled: true, issues: [],
  },
  ...overrides,
});

describe('StationsPage production schedule', () => {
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
      lineSchedule: vi.fn().mockResolvedValue(lineSchedule()),
      saveLineSchedule: vi.fn().mockImplementation(async (_id: number, cycle: number | null, shifts: ShiftConfig[]) =>
        lineSchedule({ default_ideal_cycle_time_seconds: cycle, shifts })),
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
              authenticated: true,
              is_superuser: true,
              can_edit_schedule: true,
              can_edit_maintenance: true,
            }),
          },
        },
      ],
    });
    fixture = TestBed.createComponent(StationsPage);
    page = fixture.componentInstance;
    vi.spyOn(window, 'confirm').mockReturnValue(true);
  });

  afterEach(() => vi.restoreAllMocks());

  it('shows the access error for non-superusers', async () => {
    api['plants'].mockRejectedValue({ status: 403, error: {} });
    await render();
    expect(text()).toContain('Access denied');
  });

  it('shows line defaults and that IDLE timeout is configured per station', async () => {
    await render();
    await page.onPlantChange(1);
    await page.onLineChange(2);
    await render();
    expect(page.lineCycleDraft).toBe('45');
    expect(text()).toContain('Set the IDLE timeout separately for each station in minutes.');
    expect(text()).toContain('Middle Testing · cycle time and schedule');
    expect(text()).toContain('Breaks in Shift 1');
  });

  it('shows a loading state and API errors for the line schedule', async () => {
    let finish!: (value: LineSchedule) => void;
    api['lineSchedule'].mockReturnValue(new Promise((resolve) => (finish = resolve)));
    page.onLineChange(2);
    await render();
    expect(text()).toContain('Loading production line schedule');
    finish(lineSchedule());
    await render();
    expect(text()).not.toContain('Loading production line schedule');

    api['lineSchedule'].mockRejectedValue({ status: 500, error: { detail: 'Server unavailable.' } });
    await page.onLineChange(2);
    await render();
    expect(text()).toContain('Server unavailable.');
  });

  it('adds, edits and deletes shifts and breaks through the editor', async () => {
    await page.onLineChange(2);
    await render();
    buttons('+ Add shift')[0].click();
    await render();
    expect(page.lineShifts.length).toBe(2);
    expect(page.lineState.dirty()).toBe(true);
    // The new 08:00-17:00 default overlaps Shift 1 until it is moved.
    expect(text()).toContain('Enabled shifts must not overlap on any working day.');
    Object.assign(page.lineShifts[1], { name: 'Night', start_time: '22:00', end_time: '06:00' });
    buttons('+ Add break')[1].click();
    Object.assign(page.lineShifts[1].breaks[0], { start_time: '02:00', end_time: '02:30' });
    await render();
    expect(page.lineProblems()).toEqual([]);
    expect(text()).toContain('Overnight: ends next day');

    buttons('Delete break')[0].click();
    await render();
    expect(page.lineShifts[0].breaks).toEqual([]);
    buttons('Delete shift')[1].click();
    await render();
    expect(page.lineShifts.map((shift) => shift.name)).toEqual(['Shift 1']);
  });

  it('validates the line form before calling the API', async () => {
    await page.onLineChange(2);
    page.lineCycleDraft = '0';
    page.lineShifts[0].breaks[0].start_time = '16:45';
    page.lineShifts[0].breaks[0].end_time = '17:15';
    await page.saveLine();
    expect(api['saveLineSchedule']).not.toHaveBeenCalled();
    expect(page.lineState.errors()).toEqual([
      'Default ideal cycle time must be a positive number of seconds, or empty.',
      'Shift 1 (Shift 1), break 1: must fall entirely inside 08:00–17:00.',
    ]);
  });

  it('confirms before saving line defaults that inheriting stations use', async () => {
    await page.onLineChange(2);
    page.lineCycleDraft = '60';
    page.lineState.dirty.set(true);
    vi.mocked(window.confirm).mockReturnValueOnce(false);
    await page.saveLine();
    expect(api['saveLineSchedule']).not.toHaveBeenCalled();

    await page.saveLine();
    expect(window.confirm).toHaveBeenLastCalledWith(expect.stringContaining('Middle Testing'));
    const [, cycle, shifts] = api['saveLineSchedule'].mock.calls[0];
    expect(cycle).toBe(60);
    expect(shifts[0]).not.toHaveProperty('id');
    expect(page.lineState.message()).toBe('Line defaults saved.');
    expect(page.lineState.dirty()).toBe(false);
  });

  it('reports server validation errors', async () => {
    await page.onLineChange(2);
    page.lineState.dirty.set(true);
    api['saveLineSchedule'].mockRejectedValue({ status: 400, error: { errors: ['Enabled shifts must not overlap on any working day.'] } });
    await page.saveLine();
    expect(page.lineState.errors()).toEqual(['Enabled shifts must not overlap on any working day.']);
  });

  it('shows inherited station values and the effective configuration', async () => {
    await openStation();
    expect(page.cycleMode).toBe('INHERIT');
    expect(text()).toContain('Inherit from line (45 s)');
    expect(text()).toContain('Inherited from line');
    expect(text()).toContain('Effective configuration');
    expect(text()).toContain('Mon, Tue, Wed, Thu, Fri, Sat');
    expect(text()).toContain('Asia/Kolkata');
    expect(text()).toContain('Lunch 13:00–13:30');
  });

  it('overrides the cycle time and schedule, starting from the line values', async () => {
    await openStation();
    page.setCycleMode('CUSTOM');
    expect(page.stationCycleDraft).toBe('45');
    page.stationCycleDraft = '60';
    page.stationIdleTimeoutDraft = '2.5';
    page.setScheduleMode('CUSTOM');
    expect(page.stationShifts[0].name).toBe('Shift 1');
    await render();
    expect(text()).toContain('Custom station override');
    expect(text()).toContain('Unsaved changes');

    await page.saveStation();
    expect(api['saveStationSchedule']).toHaveBeenCalledWith(5, expect.objectContaining({
      cycle_time_mode: 'CUSTOM', ideal_cycle_time_seconds: 60, idle_timeout_minutes: 2.5, schedule_mode: 'CUSTOM',
      shifts: [expect.objectContaining({ name: 'Shift 1', start_time: '08:00' })],
    }));
    expect(page.stationState.message()).toBe('Station configuration saved.');
  });

  it('rejects an invalid custom cycle time without calling the API', async () => {
    await openStation();
    page.setCycleMode('CUSTOM');
    for (const value of ['0', '-5', 'abc']) {
      page.stationCycleDraft = value;
      await page.saveStation();
      expect(page.stationState.errors()).toEqual(['Custom ideal cycle time must be a positive number of seconds.']);
    }
    expect(api['saveStationSchedule']).not.toHaveBeenCalled();
  });

  it('restores cycle-time and schedule defaults while preserving the station timeout', async () => {
    api['stationSchedule'].mockResolvedValue(stationSchedule({
      cycle_time_mode: 'CUSTOM', ideal_cycle_time_seconds: 60, schedule_mode: 'CUSTOM', shifts: [dayShift()],
    }));
    await openStation();
    buttons('Restore line defaults')[0].click();
    await render();
    expect(api['saveStationSchedule']).toHaveBeenCalledWith(5, {
      cycle_time_mode: 'INHERIT', ideal_cycle_time_seconds: null, idle_timeout_minutes: 2, schedule_mode: 'INHERIT', shifts: [],
    });
    expect(page.stationState.message()).toBe('Line defaults restored.');
  });

  it('rejects an invalid user-entered idle timeout', async () => {
    await openStation();
    page.stationIdleTimeoutDraft = '0';
    await page.saveStation();
    expect(api['saveStationSchedule']).not.toHaveBeenCalled();
    expect(page.stationState.errors()).toContain(
      'Idle timeout must be a positive number of minutes no greater than 1440, or empty.',
    );
  });
});
