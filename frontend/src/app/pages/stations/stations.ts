import { Component, OnInit, inject, signal } from '@angular/core';
import { FormsModule } from '@angular/forms';
import { firstValueFrom } from 'rxjs';
import {
  ConfigMode,
  ConfigurationService,
  LineOption,
  LineSchedule,
  PlantOption,
  ShiftConfig,
  StationOption,
  StationSchedule,
} from '../../services/configuration.service';
import { ShiftEditor } from './shift-editor';
import { AuthService } from '../../services/auth.service';
import { DashboardService, StationMaintenanceItem } from '../../services/dashboard.service';
import { copyShifts, dayLabels, scheduleProblems } from './schedule';

/** Loading, saving and feedback state of one editor panel. */
class EditState {
  readonly loading = signal(false);
  readonly saving = signal(false);
  readonly dirty = signal(false);
  readonly message = signal('');
  readonly errors = signal<string[]>([]);

  start() {
    this.message.set('');
    this.errors.set([]);
  }
}

/** API error body -> messages: schedule validation lists every problem, other errors one detail. */
function errorMessages(error: any, fallback: string): string[] {
  if (error?.status === 403) return ['Your account does not have permission to access this plant or production line.'];
  return error?.error?.errors ?? [error?.error?.detail ?? fallback];
}

/** '' -> null (not configured); a positive number -> that number; anything else -> undefined (invalid). */
function cycleValue(draft: string | number | null): number | null | undefined {
  const raw = String(draft ?? '').trim();
  if (raw === '') return null;
  const value = Number(raw);
  return Number.isFinite(value) && value > 0 ? value : undefined;
}

@Component({
  selector: 'app-stations',
  standalone: true,
  imports: [FormsModule, ShiftEditor],
  templateUrl: './stations.html',
  styleUrls: ['../configuration/configuration.scss', './stations.scss'],
})
export class StationsPage implements OnInit {
  private readonly api = inject(ConfigurationService);
  private readonly dashboardApi = inject(DashboardService);
  readonly auth = inject(AuthService);

  canEditSchedule(): boolean {
    return !!this.auth.user()?.can_edit_schedule;
  }
  protected readonly dayLabels = dayLabels;
  readonly plants = signal<PlantOption[]>([]);
  readonly lines = signal<LineOption[]>([]);
  readonly stations = signal<StationOption[]>([]);
  readonly selectedPlant = signal<number | null>(null);
  readonly selectedLine = signal<number | null>(null);
  readonly selectedStation = signal<number | null>(null);
  readonly accessError = signal('');
  readonly hierarchyError = signal('');
  readonly maintenance = signal<StationMaintenanceItem | null>(null);
  readonly maintenanceLoading = signal(false);
  readonly maintenanceSaving = signal(false);
  readonly maintenanceError = signal('');
  readonly maintenanceMessage = signal('');
  maintenanceDuration: number | null = null;

  readonly line = signal<LineSchedule | null>(null);
  readonly lineState = new EditState();
  lineCycleDraft = '';
  lineShifts: ShiftConfig[] = [];

  readonly station = signal<StationSchedule | null>(null);
  readonly stationState = new EditState();
  cycleMode: ConfigMode = 'INHERIT';
  stationCycleDraft = '';
  stationIdleTimeoutDraft = '';
  scheduleMode: ConfigMode = 'INHERIT';
  stationShifts: ShiftConfig[] = [];

  async ngOnInit() {
    try {
      this.plants.set(await this.api.plants());
    } catch (error: any) {
      this.accessError.set(
        error?.status === 403
          ? 'Access denied. Sign in with an account that has access to an assigned plant or production line.'
          : 'Could not load plants. Confirm the backend is running.',
      );
    }
  }

  async onPlantChange(value: number | null) {
    this.selectedPlant.set(value);
    this.selectedLine.set(null);
    this.selectedStation.set(null);
    this.lines.set([]);
    this.stations.set([]);
    this.line.set(null);
    this.station.set(null);
    this.maintenance.set(null);
    this.maintenanceError.set('');
    this.maintenanceMessage.set('');
    if (value) await this.loadHierarchy(() => this.api.lines(value), (lines) => this.lines.set(lines));
  }

  async onLineChange(value: number | null) {
    this.selectedLine.set(value);
    this.selectedStation.set(null);
    this.stations.set([]);
    this.station.set(null);
    this.line.set(null);
    this.maintenance.set(null);
    this.maintenanceError.set('');
    if (!value) return;
    await Promise.all([
      this.loadHierarchy(() => this.api.stations(value), (stations) => this.stations.set(stations)),
      this.loadLine(value),
    ]);
  }

  async onStationChange(value: number | null) {
    this.selectedStation.set(value);
    this.station.set(null);
    this.maintenance.set(null);
    this.maintenanceError.set('');
    this.maintenanceMessage.set('');
    this.maintenanceDuration = null;
    if (value) {
      await Promise.all([this.loadStation(value), this.loadStationMaintenance(value)]);
    }
  }

  private async loadStationMaintenance(stationId: number): Promise<void> {
    this.maintenanceLoading.set(true);
    this.maintenanceError.set('');
    try {
      const response = await firstValueFrom(this.dashboardApi.stationMaintenance());
      if (this.selectedStation() === stationId) {
        this.maintenance.set(response.stations.find((item) => item.id === stationId) ?? null);
      }
    } catch (error: any) {
      this.maintenanceError.set(error?.error?.detail ?? 'Could not load station maintenance status.');
    } finally {
      this.maintenanceLoading.set(false);
    }
  }

  async updateMaintenance(enabled: boolean): Promise<void> {
    const stationId = this.selectedStation();
    if (!stationId || !this.auth.user()?.can_edit_maintenance) return;
    this.maintenanceSaving.set(true);
    this.maintenanceError.set('');
    this.maintenanceMessage.set('');
    try {
      await firstValueFrom(this.dashboardApi.setStationMaintenance(
        stationId,
        enabled,
        undefined,
        enabled ? (this.maintenanceDuration ?? undefined) : undefined,
      ));
      this.maintenanceMessage.set(
        enabled
          ? (this.maintenanceDuration ? `Maintenance started for ${this.maintenanceDuration} minutes.` : 'Maintenance started.')
          : 'Maintenance ended.',
      );
      await this.loadStationMaintenance(stationId);
    } catch (error: any) {
      this.maintenanceError.set(error?.error?.detail ?? 'Could not update station maintenance.');
    } finally {
      this.maintenanceSaving.set(false);
    }
  }

  private async loadHierarchy<T>(load: () => Promise<T>, apply: (value: T) => void) {
    this.hierarchyError.set('');
    try {
      apply(await load());
    } catch (error: any) {
      this.hierarchyError.set(errorMessages(error, 'Could not load the plant hierarchy.')[0]);
    }
  }

  // Production-line defaults -------------------------------------------------

  private async loadLine(lineId: number) {
    this.lineState.start();
    this.lineState.loading.set(true);
    try {
      const data = await this.api.lineSchedule(lineId);
      if (this.selectedLine() === lineId) this.applyLine(data);
    } catch (error) {
      this.lineState.errors.set(errorMessages(error, 'Could not load the production line schedule.'));
    } finally {
      this.lineState.loading.set(false);
    }
  }

  private applyLine(data: LineSchedule) {
    this.lineCycleDraft = data.default_ideal_cycle_time_seconds === null ? '' : String(data.default_ideal_cycle_time_seconds);
    this.lineShifts = copyShifts(data.shifts);
    this.lineState.dirty.set(false);
    this.line.set(data);
  }

  lineCycleTime(): number | null | undefined {
    return cycleValue(this.lineCycleDraft);
  }

  lineProblems(): string[] {
    const problems = this.lineCycleTime() === undefined
      ? ['Default ideal cycle time must be a positive number of seconds, or empty.'] : [];
    return [...problems, ...scheduleProblems(this.lineShifts)];
  }

  async saveLine() {
    const lineId = this.selectedLine();
    const current = this.line();
    if (!lineId || !current) return;
    this.lineState.start();
    const problems = this.lineProblems();
    if (problems.length) {
      this.lineState.errors.set(problems);
      return;
    }
    const affected = current.inheriting_stations.map((item) => item.name);
    if (affected.length && !window.confirm(
      `These stations inherit the line defaults and will use the new values immediately: ${affected.join(', ')}. Save?`,
    )) return;
    this.lineState.saving.set(true);
    try {
      this.applyLine(await this.api.saveLineSchedule(lineId, this.lineCycleTime() ?? null, this.lineShifts));
      this.lineState.message.set('Line defaults saved.');
      const stationId = this.selectedStation();
      if (stationId && !this.stationState.dirty()) await this.loadStation(stationId);
    } catch (error) {
      this.lineState.errors.set(errorMessages(error, 'Could not save the production line defaults.'));
    } finally {
      this.lineState.saving.set(false);
    }
  }

  // Station configuration ----------------------------------------------------

  private async loadStation(stationId: number) {
    this.stationState.start();
    this.stationState.loading.set(true);
    try {
      const data = await this.api.stationSchedule(stationId);
      if (this.selectedStation() === stationId) this.applyStation(data);
    } catch (error) {
      this.stationState.errors.set(errorMessages(error, 'Could not load the station configuration.'));
    } finally {
      this.stationState.loading.set(false);
    }
  }

  private applyStation(data: StationSchedule) {
    this.cycleMode = data.cycle_time_mode;
    this.stationCycleDraft = data.ideal_cycle_time_seconds === null ? '' : String(data.ideal_cycle_time_seconds);
    this.stationIdleTimeoutDraft = data.idle_timeout_minutes === null ? '' : String(data.idle_timeout_minutes);
    this.scheduleMode = data.schedule_mode;
    this.stationShifts = copyShifts(data.shifts);
    this.stationState.dirty.set(false);
    this.station.set(data);
  }

  setCycleMode(mode: ConfigMode) {
    this.cycleMode = mode;
    const inherited = this.station()?.line_defaults.default_ideal_cycle_time_seconds;
    if (mode === 'CUSTOM' && !this.stationCycleDraft && inherited) this.stationCycleDraft = String(inherited);
    this.stationState.dirty.set(true);
  }

  setScheduleMode(mode: ConfigMode) {
    this.scheduleMode = mode;
    // A new custom schedule starts as a copy of the line shifts.
    if (mode === 'CUSTOM' && !this.stationShifts.length) {
      this.stationShifts = copyShifts(this.station()?.line_defaults.shifts ?? []);
    }
    this.stationState.dirty.set(true);
  }

  /** Cycle time the station will use once the current edits are saved. */
  draftCycleTime(): number | null | undefined {
    if (this.cycleMode === 'CUSTOM') return cycleValue(this.stationCycleDraft);
    return this.station()?.line_defaults.default_ideal_cycle_time_seconds ?? null;
  }

  /** Station-specific timeout in minutes; blank disables IDLE tracking. */
  draftIdleTimeoutMinutes(): number | null | undefined {
    const raw = String(this.stationIdleTimeoutDraft ?? '').trim();
    if (raw === '') return null;
    const value = Number(raw);
    return Number.isFinite(value) && value > 0 && value <= 1440 ? value : undefined;
  }

  stationProblems(): string[] {
    const problems: string[] = [];
    if (this.cycleMode === 'CUSTOM' && !this.draftCycleTime()) {
      problems.push('Custom ideal cycle time must be a positive number of seconds.');
    }
    if (this.draftIdleTimeoutMinutes() === undefined) {
      problems.push('Idle timeout must be a positive number of minutes no greater than 1440, or empty.');
    }
    if (this.scheduleMode === 'CUSTOM') problems.push(...scheduleProblems(this.stationShifts));
    return problems;
  }

  async saveStation() {
    this.stationState.start();
    const problems = this.stationProblems();
    if (problems.length) {
      this.stationState.errors.set(problems);
      return;
    }
    await this.persistStation('Station configuration saved.');
  }

  async restoreLineDefaults() {
    if (!window.confirm('Use the production line cycle time, shifts and breaks for this station? Custom cycle-time and schedule values are removed; the station IDLE timeout is preserved.')) return;
    this.cycleMode = 'INHERIT';
    this.scheduleMode = 'INHERIT';
    this.stationState.start();
    await this.persistStation('Line defaults restored.');
  }

  private async persistStation(message: string) {
    const stationId = this.selectedStation();
    if (!stationId) return;
    this.stationState.saving.set(true);
    try {
      this.applyStation(await this.api.saveStationSchedule(stationId, {
        cycle_time_mode: this.cycleMode,
        ideal_cycle_time_seconds: this.cycleMode === 'CUSTOM' ? this.draftCycleTime() ?? null : null,
        idle_timeout_minutes: this.draftIdleTimeoutMinutes() ?? null,
        schedule_mode: this.scheduleMode,
        shifts: this.scheduleMode === 'CUSTOM' ? this.stationShifts : [],
      }));
      this.stationState.message.set(message);
      const lineId = this.selectedLine();
      if (lineId && !this.lineState.dirty()) await this.loadLine(lineId);  // refresh the inheriting-stations preview
    } catch (error) {
      this.stationState.errors.set(errorMessages(error, 'Could not save the station configuration.'));
    } finally {
      this.stationState.saving.set(false);
    }
  }

  // Formatting ---------------------------------------------------------------


  seconds(value: number | null | undefined): string {
    return value === null || value === undefined ? 'Not configured' : `${Number(value.toFixed(3))} s`;
  }

  sourceLabel(source: 'line' | 'station' | ConfigMode): string {
    return source === 'line' || source === 'INHERIT' ? 'Inherited from line' : 'Custom station override';
  }
}
