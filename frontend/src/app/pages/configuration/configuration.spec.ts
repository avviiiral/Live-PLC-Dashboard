import { TestBed } from '@angular/core/testing';
import { ConfigurationPage } from './configuration';
import { ConfigurationService } from '../../services/configuration.service';

describe('ConfigurationPage station analytics settings', () => {
  const detail = {
    id: 5,
    station_id: 'S',
    name: 'Station',
    polling_interval_ms: 1000,
    reconnect_interval_ms: 3000,
    ideal_cycle_time_seconds: 12,
    plant: 'P',
    line: 'L',
    plc_count: 1,
    tag_count: 2,
    table_name: 'production_station_p_l_s_s5',
    table_columns: 2,
  };
  let api: Record<string, ReturnType<typeof vi.fn>>;

  beforeEach(() => {
    api = {
      plants: vi.fn().mockResolvedValue([]),
      plcs: vi.fn().mockResolvedValue([]),
      stationDetail: vi.fn().mockResolvedValue(detail),
      updateIdealCycleTime: vi.fn().mockResolvedValue({ ...detail, ideal_cycle_time_seconds: 9.5 }),
      updateMachineState: vi.fn().mockImplementation(async (_id: number, config: unknown) => ({ ...detail, machine_state_config: config })),
      confirm: vi.fn().mockResolvedValue({
        saved: true,
        semantics: 'replace',
        collector_reload: 'not_running',
        collector_reload_error: null,
        stats: { plcs_created: 1, plcs_updated: 0, plcs_deactivated: 0 },
      }),
    };
    TestBed.configureTestingModule({
      imports: [ConfigurationPage],
      providers: [{ provide: ConfigurationService, useValue: api }],
    });
  });

  it('loads and saves the ideal cycle time', async () => {
    const page = TestBed.createComponent(ConfigurationPage).componentInstance;
    await page.onStationChange(5);
    expect(page.idealDraft).toBe('12');
    page.idealDraft = '9.5';
    await page.saveIdealCycleTime();
    expect(api['updateIdealCycleTime']).toHaveBeenCalledWith(5, 9.5);
    expect(page.idealMessage()).toBe('Configured cycle time saved.');
  });

  it('rejects non-positive values without calling the API', async () => {
    const page = TestBed.createComponent(ConfigurationPage).componentInstance;
    await page.onStationChange(5);
    page.idealDraft = '-1';
    await page.saveIdealCycleTime();
    expect(api['updateIdealCycleTime']).not.toHaveBeenCalled();
    expect(page.idealError()).toContain('positive number');
  });

  it('saves and clears the machine state mapping', async () => {
    const page = TestBed.createComponent(ConfigurationPage).componentInstance;
    await page.onStationChange(5);
    page.runningDraft = '1, 3';
    page.stoppedDraft = '0';
    page.thresholdDraft = '15';
    await page.saveMachineState();
    expect(api['updateMachineState']).toHaveBeenCalledWith(5, {
      running_values: [1, 3], stopped_values: [0], idle_alert_threshold_seconds: 900,
    });
    expect(page.stateMessage()).toBe('Machine state mapping saved.');
    expect(page.thresholdDraft).toBe('15');
    page.runningDraft = '';
    page.stoppedDraft = '';
    await page.saveMachineState();
    expect(api['updateMachineState']).toHaveBeenLastCalledWith(5, null);
    expect(page.stateMessage()).toBe('Machine state mapping cleared.');
  });

  it('rejects an incomplete machine state mapping without calling the API', async () => {
    const page = TestBed.createComponent(ConfigurationPage).componentInstance;
    await page.onStationChange(5);
    page.runningDraft = '1';
    page.stoppedDraft = 'stopped';
    await page.saveMachineState();
    expect(api['updateMachineState']).not.toHaveBeenCalled();
    expect(page.stateError()).toContain('comma-separated whole numbers');
  });

  it('reports failed line and station option loads', async () => {
    api['lines'] = vi.fn().mockRejectedValue({ status: 0, error: {} });
    api['stations'] = vi.fn().mockResolvedValue([{ id: 5, station_id: 'S', name: 'Station' }]);
    const page = TestBed.createComponent(ConfigurationPage).componentInstance;
    await page.onPlantChange(1);
    expect(page.errors()[0].message).toContain('Could not load production lines');
    expect(page.lines()).toEqual([]);
    await page.onLineChange(2);
    expect(page.stations().length).toBe(1);
  });

  it('reports a failed PLC list load and still loads the settings', async () => {
    api['plcs'].mockRejectedValue({ status: 500, error: {} });
    const page = TestBed.createComponent(ConfigurationPage).componentInstance;
    await page.onStationChange(5);
    expect(page.errors()[0].message).toContain('Could not load the PLCs of this station');
    expect(page.stationDetail()?.table_name).toBe('production_station_p_l_s_s5');
  });

  it('reports a failed settings load without claiming the import failed', async () => {
    const page = TestBed.createComponent(ConfigurationPage).componentInstance;
    await page.onStationChange(5);
    api['stationDetail'].mockRejectedValue({ status: 500, error: {} });
    page.file.set(new File(['x'], 'plc.xlsx'));
    page.preview.set({ valid: true } as never);
    vi.spyOn(window, 'confirm').mockReturnValue(true);
    await page.confirmImport();
    expect(page.message()).toContain('Import saved.');
    expect(page.errors()[0].message).toContain('Could not load the station analytics settings');
    expect(
      page.errors().some((item: { message: string }) => item.message.includes('Import failed')),
    ).toBe(false);
  });
});
