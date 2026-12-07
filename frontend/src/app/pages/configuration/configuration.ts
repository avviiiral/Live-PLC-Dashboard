import { CommonModule } from '@angular/common';
import { Component, OnInit, inject, signal } from '@angular/core';
import { FormsModule } from '@angular/forms';
import {
  ConfigurationService,
  ImportPreview,
  PLCPreview,
  PlantOption,
  LineOption,
  StationOption,
  StationDetail,
  MachineStateConfig,
} from '../../services/configuration.service';

readonly inactivityMessage = signal('');
readonly inactivityError = signal('');
readonly savingInactivity = signal(false);

inactivityThresholdDraft = '';

/** "1, 3" -> [1, 3]; null when any entry is not an INT16 integer. */
function parseValues(raw: string): number[] | null {
  const values = raw.split(',').map((item) => item.trim()).filter(Boolean).map(Number);
  return values.length && values.every((value) => Number.isInteger(value) && value >= -32768 && value <= 32767) ? values : null;
}

@Component({
  selector: 'app-configuration',
  standalone: true,
  imports: [CommonModule, FormsModule],
  templateUrl: './configuration.html',
  styleUrl: './configuration.scss',
})
export class ConfigurationPage implements OnInit {
  private readonly api = inject(ConfigurationService);
  readonly plants = signal<PlantOption[]>([]);
  readonly lines = signal<LineOption[]>([]);
  readonly stations = signal<StationOption[]>([]);
  readonly currentPlcs = signal<PLCPreview[]>([]);
  readonly selectedPlant = signal<number | null>(null);
  readonly selectedLine = signal<number | null>(null);
  readonly selectedStation = signal<number | null>(null);
  readonly file = signal<File | null>(null);
  readonly preview = signal<ImportPreview | null>(null);
  readonly errors = signal<any[]>([]);
  readonly message = signal('');
  readonly busy = signal(false);
  readonly apiError = signal('');
  readonly createType = signal<'plant' | 'line' | 'station' | null>(null);
  readonly stationDetail = signal<StationDetail | null>(null);
  readonly idealMessage = signal('');
  readonly idealError = signal('');
  readonly savingIdeal = signal(false);
  readonly stateMessage = signal('');
  readonly stateError = signal('');
  readonly savingState = signal(false);
  readonly inactivityMessage = signal('');
  readonly inactivityError = signal('');
  readonly savingInactivity = signal(false);
  inactivityThresholdDraft = '';
  draftName = '';
  idealDraft = '';
  runningDraft = '';
  stoppedDraft = '';
  thresholdDraft = '';

  showCreate(type: 'plant' | 'line' | 'station') {
    this.createType.set(type);
    this.draftName = '';
  }

  cancelCreate() { this.createType.set(null); }

  async createSelected() {
    const type = this.createType();
    if (!type || !this.draftName.trim()) return;
    this.busy.set(true);
    this.errors.set([]);
    try {
      if (type === 'plant') {
        const created = await this.api.createPlant(this.draftName);
        this.plants.set(await this.api.plants());
        this.selectedPlant.set(created.id);
        this.lines.set([]);
        this.stations.set([]);
        this.selectedLine.set(null);
        this.selectedStation.set(null);
      } else if (type === 'line') {
        const plantId = this.selectedPlant();
        if (!plantId) return;
        const created = await this.api.createLine(plantId, this.draftName);
        this.lines.set(await this.api.lines(plantId));
        this.selectedLine.set(created.id);
        this.stations.set([]);
        this.selectedStation.set(null);
      } else {
        const lineId = this.selectedLine();
        if (!lineId) return;
        const created = await this.api.createStation(lineId, this.draftName);
        this.stations.set(await this.api.stations(lineId));
        this.selectedStation.set(created.id);
        this.currentPlcs.set([]);
      }
      this.createType.set(null);
      this.message.set(`${type[0].toUpperCase()}${type.slice(1)} created successfully.`);
    } catch (error: any) {
      this.errors.set([{ row: 0, field: type, message: error?.error?.detail ?? `Could not create ${type}.` }]);
    } finally {
      this.busy.set(false);
    }
  }

  async ngOnInit() {
    try {
      this.plants.set(await this.api.plants());
    } catch (error: any) {
      this.apiError.set(
        error?.status === 403
          ? 'Access denied. Sign in with a superuser account.'
          : 'Could not load plants. Confirm the backend is running and the database has been bootstrapped.',
      );
    }
  }

  async onPlantChange(value: string | number | null) {
    const id = value ? Number(value) : null;
    this.selectedPlant.set(id);
    this.selectedLine.set(null);
    this.selectedStation.set(null);
    this.lines.set([]);
    this.stations.set([]);
    this.currentPlcs.set([]);
    this.resetPreview();
    if (id) await this.loadOptions(() => this.api.lines(id), (lines) => this.lines.set(lines), 'production lines');
  }

  async onLineChange(value: string | number | null) {
    const id = value ? Number(value) : null;
    this.selectedLine.set(id);
    this.selectedStation.set(null);
    this.stations.set([]);
    this.currentPlcs.set([]);
    this.resetPreview();
    if (id) await this.loadOptions(() => this.api.stations(id), (stations) => this.stations.set(stations), 'stations');
  }

  async onStationChange(value: string | number | null) {
    const id = value ? Number(value) : null;
    this.selectedStation.set(id);
    this.currentPlcs.set([]);
    this.stationDetail.set(null);
    this.resetPreview();
    if (id) {
      try {
        this.currentPlcs.set(await this.api.plcs(id));
      } catch (error: any) {
        this.errors.set([{
          row: 0, field: 'station',
          message: error?.error?.detail ?? 'Could not load the PLCs of this station. Reload the page to try again.',
        }]);
      }
      await this.loadStationDetail(id);
    }
  }

  /** Loads selector options; shows an error instead of leaving an unhandled rejection. */
  private async loadOptions<T>(load: () => Promise<T>, apply: (value: T) => void, label: string) {
    try {
      apply(await load());
    } catch (error: any) {
      this.errors.set([{
        row: 0, field: 'hierarchy',
        message: error?.error?.detail ?? `Could not load ${label}. Check that the backend is running and reload the page.`,
      }]);
    }
  }

  /** Never throws: a failed detail load must not be reported as a failed import. */
  private async loadStationDetail(id: number) {
    this.idealMessage.set('');
    this.idealError.set('');
    try {
      const detail = await this.api.stationDetail(id);
      if (this.selectedStation() !== id) return;
      this.stationDetail.set(detail);
      this.idealDraft = detail.ideal_cycle_time_seconds === null ? '' : String(detail.ideal_cycle_time_seconds);
      this.showMachineState(detail.machine_state_config ?? null);
      this.inactivityThresholdDraft =
        detail.no_result_alert_threshold_seconds === null
          ? ''
          : String(detail.no_result_alert_threshold_seconds);
    } catch (error: any) {
      this.stationDetail.set(null);
      this.errors.set([{
        row: 0, field: 'station',
        message: error?.error?.detail ?? 'Could not load the station analytics settings. Reload the page to try again.',
      }]);
      this.inactivityThresholdDraft =
    detail.no_result_alert_threshold_seconds === null
        ? ''
        : String(detail.no_result_alert_threshold_seconds);
    }
  }

  async saveInactivityThreshold() {
    const stationId = this.selectedStation();

    if (!stationId) return;

    const raw = String(
        this.inactivityThresholdDraft ?? ''
    ).trim();

    const seconds = raw === '' ? null : Number(raw);

    if (
        seconds !== null &&
        (!Number.isInteger(seconds) || seconds < 1)
    ) {
        this.inactivityError.set(
            'Enter a positive whole number of seconds or leave empty to disable monitoring.'
        );
        return;
    }

    this.savingInactivity.set(true);
    this.inactivityError.set('');
    this.inactivityMessage.set('');

    try {
        const detail = await this.api.updateInactivityThreshold(
            stationId,
            seconds
        );

        this.stationDetail.set(detail);

        this.inactivityThresholdDraft =
            detail.no_result_alert_threshold_seconds === null
                ? ''
                : String(detail.no_result_alert_threshold_seconds);

        this.inactivityMessage.set(
            seconds === null
                ? 'Production inactivity monitoring disabled.'
                : 'Production inactivity threshold saved.'
        );

    } catch (error: any) {
        this.inactivityError.set(
            error?.error?.detail ??
            'Could not save the production inactivity threshold.'
        );
    } finally {
        this.savingInactivity.set(false);
    }
}
  async saveIdealCycleTime() {
    const stationId = this.selectedStation();
    if (!stationId) return;
    const raw = String(this.idealDraft ?? '').trim();
    const seconds = raw === '' ? null : Number(raw);
    if (seconds !== null && (!Number.isFinite(seconds) || seconds <= 0)) {
      this.idealError.set('Enter a positive number of seconds, or leave the field empty to clear it.');
      return;
    }
    this.savingIdeal.set(true);
    this.idealError.set('');
    this.idealMessage.set('');
    try {
      const detail = await this.api.updateIdealCycleTime(stationId, seconds);
      this.stationDetail.set(detail);
      this.idealDraft = detail.ideal_cycle_time_seconds === null ? '' : String(detail.ideal_cycle_time_seconds);
      this.idealMessage.set(detail.ideal_cycle_time_seconds === null ? 'Configured cycle time cleared.' : 'Configured cycle time saved.');
    } catch (error: any) {
      this.idealError.set(error?.error?.detail ?? 'Could not save the ideal cycle time.');
    } finally {
      this.savingIdeal.set(false);
    }
  }

  private showMachineState(config: MachineStateConfig | null) {
    this.stateMessage.set('');
    this.stateError.set('');
    this.runningDraft = config?.running_values.join(', ') ?? '';
    this.stoppedDraft = config?.stopped_values.join(', ') ?? '';
    const threshold = config?.idle_alert_threshold_seconds;
    this.thresholdDraft = threshold ? String(threshold / 60) : '';
  }

  /** Empty running and stopped values clear the mapping (machine state not configured). */
  async saveMachineState() {
    const stationId = this.selectedStation();
    if (!stationId) return;
    let config: MachineStateConfig | null = null;
    if (this.runningDraft.trim() || this.stoppedDraft.trim()) {
      const running = parseValues(this.runningDraft);
      const stopped = parseValues(this.stoppedDraft);
      const minutes = String(this.thresholdDraft ?? '').trim() === '' ? null : Number(this.thresholdDraft);
      if (!running || !stopped) {
        this.stateError.set('Enter running and stopped values as comma-separated whole numbers, for example 1 and 0.');
        return;
      }
      if (minutes !== null && !(minutes > 0)) {
        this.stateError.set('Enter a positive number of minutes, or leave the threshold empty to use the system default.');
        return;
      }
      config = {
        running_values: running, stopped_values: stopped,
        idle_alert_threshold_seconds: minutes === null ? null : Math.round(minutes * 60),
      };
    }
    this.savingState.set(true);
    this.stateError.set('');
    this.stateMessage.set('');
    try {
      const detail = await this.api.updateMachineState(stationId, config);
      this.stationDetail.set(detail);
      this.showMachineState(detail.machine_state_config ?? null);
      this.stateMessage.set(config ? 'Machine state mapping saved.' : 'Machine state mapping cleared.');
    } catch (error: any) {
      this.stateError.set(error?.error?.detail ?? 'Could not save the machine state mapping.');
    } finally {
      this.savingState.set(false);
    }
  }

  onFileChange(event: Event) {
    const input = event.target as HTMLInputElement;
    this.file.set(input.files?.[0] ?? null);
    this.resetPreview();
  }

  async downloadTemplate() {
    try {
      await this.api.downloadTemplate();
    } catch (error: any) {
      this.errors.set([
        {
          row: 0,
          field: 'template',
          message:
            error?.error?.detail ??
            'Could not download the Excel template. Sign in as a superuser.',
        },
      ]);
    }
  }

  async previewUpload() {
    const stationId = this.selectedStation();
    const file = this.file();
    if (!stationId || !file) return;
    this.busy.set(true);
    this.errors.set([]);
    this.message.set('');
    try {
      this.preview.set(await this.api.preview(stationId, file));
    } catch (error: any) {
      this.errors.set(
        error?.error?.errors ?? [
          {
            row: 0,
            field: 'upload',
            message: error?.error?.detail ?? 'Workbook validation failed.',
          },
        ],
      );
    } finally {
      this.busy.set(false);
    }
  }

  async confirmImport() {
    const stationId = this.selectedStation();
    const file = this.file();
    if (!stationId || !file || !this.preview()) return;
    const approved = window.confirm(
      'Replace this station’s complete active PLC configuration? PLCs and tags missing from the workbook will be deactivated. Historical production events will be preserved.',
    );
    if (!approved) return;
    this.busy.set(true);
    this.errors.set([]);
    try {
      const result = await this.api.confirm(stationId, file);
      this.preview.set(null);
      this.file.set(null);
      this.currentPlcs.set(await this.api.plcs(stationId));
      await this.loadStationDetail(stationId);
      this.message.set(
        `Import saved. ${result.stats['plcs_created']} PLC(s) added, ${result.stats['plcs_updated']} updated, ${result.stats['plcs_deactivated']} deactivated. Collector: ${result.collector_reload}.`,
      );
      if (result.collector_reload_error) {
        this.errors.set([
          {
            row: 0,
            field: 'collector',
            message: `Database was saved, but collector reload failed: ${result.collector_reload_error}`,
          },
        ]);
      }
    } catch (error: any) {
      this.errors.set(
        error?.error?.errors ?? [
          {
            row: 0,
            field: 'import',
            message:
              error?.error?.detail ?? 'Import failed. No partial database changes were applied.',
          },
        ],
      );
    } finally {
      this.busy.set(false);
    }
  }

  private resetPreview() {
    this.preview.set(null);
    this.errors.set([]);
    this.message.set('');
  }
}
