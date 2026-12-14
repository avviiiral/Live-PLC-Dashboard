import { Injectable, inject } from '@angular/core';
import { HttpClient } from '@angular/common/http';
import { firstValueFrom } from 'rxjs';

export interface PlantOption {
  id: number;
  plant_id: string;
  name: string;
}
export interface LineOption {
  id: number;
  line_id: string;
  name: string;
}
export interface StationOption {
  id: number;
  station_id: string;
  name: string;
  polling_interval_ms: number;
  reconnect_interval_ms: number;
  ideal_cycle_time_seconds: number | null;
  machine_state_config?: MachineStateConfig | null;
  no_result_alert_threshold_seconds: number | null;
}
export interface MachineStateConfig {
  running_values: number[];
  stopped_values: number[];
  idle_alert_threshold_seconds: number | null;
}
export interface StationDetail extends StationOption {
  plant: string;
  line: string;
  plc_count: number;
  tag_count: number;
  table_name: string | null;
  table_columns: number;
  machine_state_tag_count?: number;
  collector_reload?: string;
}
export interface PLCPreview {
  plc_id: string;
  name: string;
  ip_address: string;
  protocol: string;
  rack: number;
  slot: number;
  tags: { name: string; address: string; data_type: string; role: string }[];
}
export interface ImportPreview {
  valid: boolean;
  station: { id: number; name: string; line: string; plant: string };
  plc_count: number;
  tag_count: number;
  plcs: PLCPreview[];
  semantics: 'replace';
}
export interface ImportResult {
  saved: boolean;
  semantics: 'replace';
  stats: Record<string, number>;
  collector_reload: string;
  collector_reload_error: string | null;
}
export type ConfigMode = 'INHERIT' | 'CUSTOM';
export type ConfigSource = 'line' | 'station';
export interface ShiftBreakConfig {
  id?: number;
  name: string;
  start_time: string;
  end_time: string;
  is_enabled: boolean;
}
export interface ShiftConfig {
  id?: number;
  name: string;
  start_time: string;
  end_time: string;
  /** ISO weekdays of the day the shift starts, Monday = 1. */
  working_days: number[];
  is_enabled: boolean;
  breaks: ShiftBreakConfig[];
}
export interface LineSchedule {
  line: { id: number; line_id: string; name: string; plant: { id: number; name: string } };
  default_ideal_cycle_time_seconds: number | null;
  timezone: string;
  shifts: ShiftConfig[];
  inheriting_stations: {
    id: number;
    station_id: string;
    name: string;
    inherits_cycle_time: boolean;
    inherits_schedule: boolean;
  }[];
}
export interface EffectiveShift {
  name: string;
  start_time: string;
  end_time: string;
  working_days: number[];
  breaks: { name: string; start_time: string; end_time: string }[];
}
export interface EffectiveProductionConfig {
  cycle_time_seconds: number | null;
  cycle_time_source: ConfigSource;
  idle_timeout_minutes: number | null;
  idle_threshold_seconds: number | null;
  repeat_notification_seconds: number;
  schedule_source: ConfigSource;
  shifts: EffectiveShift[];
  working_days: number[];
  timezone: string;
  monitoring_enabled: boolean;
  issues: string[];
}
export interface StationSchedule {
  station: {
    id: number;
    station_id: string;
    name: string;
    is_active: boolean;
    line: { id: number; line_id: string; name: string };
    plant: { id: number; name: string };
  };
  cycle_time_mode: ConfigMode;
  ideal_cycle_time_seconds: number | null;
  idle_timeout_minutes: number | null;
  schedule_mode: ConfigMode;
  shifts: ShiftConfig[];
  line_defaults: { default_ideal_cycle_time_seconds: number | null; shifts: ShiftConfig[] };
  effective: EffectiveProductionConfig;
}
export interface StationScheduleUpdate {
  cycle_time_mode: ConfigMode;
  ideal_cycle_time_seconds: number | null;
  idle_timeout_minutes: number | null;
  schedule_mode: ConfigMode;
  shifts: ShiftConfig[];
}
const apiBase = () => `${window.location.protocol}//${window.location.hostname}:8000/api/v1`;

@Injectable({ providedIn: 'root' })
export class ConfigurationService {
  private readonly http = inject(HttpClient);
  plants() {
    return firstValueFrom(
      this.http.get<PlantOption[]>(`${apiBase()}/config/plants/`, { withCredentials: true }),
    );
  }
  lines(plantId: number) {
    return firstValueFrom(
      this.http.get<LineOption[]>(`${apiBase()}/config/lines/`, {
        params: { plant_id: plantId },
        withCredentials: true,
      }),
    );
  }
  stations(lineId: number) {
    return firstValueFrom(
      this.http.get<StationOption[]>(`${apiBase()}/config/stations/`, {
        params: { line_id: lineId },
        withCredentials: true,
      }),
    );
  }
  createPlant(name: string) {
    return firstValueFrom(
      this.http.post<PlantOption>(
        `${apiBase()}/config/plants/`,
        { name: name.trim() },
        { withCredentials: true },
      ),
    );
  }
  createLine(plant_id: number, name: string) {
    return firstValueFrom(
      this.http.post<LineOption>(
        `${apiBase()}/config/lines/`,
        { plant_id, name: name.trim() },
        { withCredentials: true },
      ),
    );
  }
  createStation(line_id: number, name: string) {
    return firstValueFrom(
      this.http.post<StationOption>(
        `${apiBase()}/config/stations/`,
        { line_id, name: name.trim() },
        { withCredentials: true },
      ),
    );
  }
  stationDetail(stationId: number) {
    return firstValueFrom(
      this.http.get<StationDetail>(`${apiBase()}/config/stations/${stationId}/`, {
        withCredentials: true,
      }),
    );
  }
  updateIdealCycleTime(stationId: number, seconds: number | null) {
    return firstValueFrom(
      this.http.patch<StationDetail>(
        `${apiBase()}/config/stations/${stationId}/`,
        { ideal_cycle_time_seconds: seconds },
        { withCredentials: true },
      ),
    );
  }
  updateMachineState(stationId: number, config: MachineStateConfig | null) {
    return firstValueFrom(
      this.http.patch<StationDetail>(
        `${apiBase()}/config/stations/${stationId}/`,
        { machine_state_config: config },
        { withCredentials: true },
      ),
    );
  }
  plcs(stationId: number) {
    return firstValueFrom(
      this.http.get<PLCPreview[]>(`${apiBase()}/config/stations/${stationId}/plcs/`, {
        withCredentials: true,
      }),
    );
  }
  preview(stationId: number, file: File) {
    const body = new FormData();
    body.set('station_id', String(stationId));
    body.set('file', file);
    return firstValueFrom(
      this.http.post<ImportPreview>(`${apiBase()}/config/plc-import/preview/`, body, {
        withCredentials: true,
      }),
    );
  }
  confirm(stationId: number, file: File) {
    const body = new FormData();
    body.set('station_id', String(stationId));
    body.set('file', file);
    return firstValueFrom(
      this.http.post<ImportResult>(`${apiBase()}/config/plc-import/confirm/`, body, {
        withCredentials: true,
      }),
    );
  }
  async downloadTemplate() {
    const blob = await firstValueFrom(
      this.http.get(`${apiBase()}/config/plc-import/template/`, {
        withCredentials: true,
        responseType: 'blob',
      }),
    );
    const url = URL.createObjectURL(blob);
    const anchor = document.createElement('a');
    anchor.href = url;
    anchor.download = 'PLC_Configuration_Template.xlsx';
    anchor.click();
    URL.revokeObjectURL(url);
  }
  lineSchedule(lineId: number) {
    return firstValueFrom(
      this.http.get<LineSchedule>(`${apiBase()}/config/lines/${lineId}/production-schedule/`, {
        withCredentials: true,
      }),
    );
  }
  saveLineSchedule(lineId: number, defaultIdealCycleTime: number | null, shifts: ShiftConfig[]) {
    return firstValueFrom(
      this.http.put<LineSchedule>(
        `${apiBase()}/config/lines/${lineId}/production-schedule/`,
        { default_ideal_cycle_time_seconds: defaultIdealCycleTime, shifts },
        { withCredentials: true },
      ),
    );
  }
  stationSchedule(stationId: number) {
    return firstValueFrom(
      this.http.get<StationSchedule>(`${apiBase()}/config/stations/${stationId}/production-schedule/`, {
        withCredentials: true,
      }),
    );
  }
  saveStationSchedule(stationId: number, update: StationScheduleUpdate) {
    return firstValueFrom(
      this.http.put<StationSchedule>(
        `${apiBase()}/config/stations/${stationId}/production-schedule/`,
        update,
        { withCredentials: true },
      ),
    );
  }
  updateInactivityThreshold(stationId: number, seconds: number | null) {
    return firstValueFrom(
      this.http.patch<StationDetail>(
        `${apiBase()}/config/stations/${stationId}/`,
        {
          no_result_alert_threshold_seconds: seconds,
        },
        { withCredentials: true },
      ),
    );
  }
}
