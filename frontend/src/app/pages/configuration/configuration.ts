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
} from '../../services/configuration.service';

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
  draftPlantId = '';
  draftLineId = '';
  draftStationId = '';
  draftName = '';

  showCreate(type: 'plant' | 'line' | 'station') {
    this.createType.set(type);
    this.draftPlantId = '';
    this.draftLineId = '';
    this.draftStationId = '';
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
        if (!this.draftPlantId.trim()) return;
        const created = await this.api.createPlant(this.draftPlantId, this.draftName);
        this.plants.set(await this.api.plants());
        this.selectedPlant.set(created.id);
        this.lines.set([]);
        this.stations.set([]);
        this.selectedLine.set(null);
        this.selectedStation.set(null);
      } else if (type === 'line') {
        const plantId = this.selectedPlant();
        if (!plantId || !this.draftLineId.trim()) return;
        const created = await this.api.createLine(plantId, this.draftLineId, this.draftName);
        this.lines.set(await this.api.lines(plantId));
        this.selectedLine.set(created.id);
        this.stations.set([]);
        this.selectedStation.set(null);
      } else {
        const lineId = this.selectedLine();
        if (!lineId || !this.draftStationId.trim()) return;
        const created = await this.api.createStation(lineId, this.draftStationId, this.draftName);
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
    if (id) this.lines.set(await this.api.lines(id));
  }

  async onLineChange(value: string | number | null) {
    const id = value ? Number(value) : null;
    this.selectedLine.set(id);
    this.selectedStation.set(null);
    this.stations.set([]);
    this.currentPlcs.set([]);
    this.resetPreview();
    if (id) this.stations.set(await this.api.stations(id));
  }

  async onStationChange(value: string | number | null) {
    const id = value ? Number(value) : null;
    this.selectedStation.set(id);
    this.currentPlcs.set([]);
    this.resetPreview();
    if (id) this.currentPlcs.set(await this.api.plcs(id));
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
