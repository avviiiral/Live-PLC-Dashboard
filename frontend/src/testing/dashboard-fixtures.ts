import {
  BreakdownItem, Hierarchy, Hourly, HourlyBucket, MachineAlert, MachineHour, MachineUtilization, RecentEvents, ScopeInfo,
  StationLive, Summary,
} from '../app/services/dashboard.service';

export const HIERARCHY: Hierarchy = {
  timezone: 'Asia/Kolkata',
  today: '2026-12-02',
  plants: [
    {
      id: 1, code: 'BGLIIN', name: 'BGLIIN',
      lines: [
        {
          id: 11, code: '20-AMP-MANUAL', name: '20 Amp Manual',
          stations: [
            { id: 101, code: 'MIDDLE-TESTING', name: 'Middle Testing', ideal_cycle_time_seconds: 12, polling_interval_ms: 1000, active_plcs: 2 },
            { id: 102, code: 'FINAL-TESTING', name: 'Final Testing', ideal_cycle_time_seconds: null, polling_interval_ms: 1000, active_plcs: 1 },
          ],
        },
        { id: 12, code: '32-AMP-AUTO', name: '32 Amp Auto', stations: [] },
      ],
    },
    {
      id: 2, code: 'PUNE', name: 'Pune Assembly',
      lines: [{ id: 21, code: 'RELAY', name: 'Relay Line', stations: [] }],
    },
  ],
};

const SCOPES: Record<ScopeInfo['level'], ScopeInfo> = {
  all: { level: 'all', plant: null, line: null, station: null },
  plant: { level: 'plant', plant: { id: 1, code: 'BGLIIN', name: 'BGLIIN' }, line: null, station: null },
  line: {
    level: 'line', plant: { id: 1, code: 'BGLIIN', name: 'BGLIIN' },
    line: { id: 11, code: '20-AMP-MANUAL', name: '20 Amp Manual' }, station: null,
  },
  station: {
    level: 'station', plant: { id: 1, code: 'BGLIIN', name: 'BGLIIN' },
    line: { id: 11, code: '20-AMP-MANUAL', name: '20 Amp Manual' },
    station: { id: 101, code: 'MIDDLE-TESTING', name: 'Middle Testing' },
  },
};

const PERIOD = {
  date_from: '2026-12-02', date_to: '2026-12-02', start: '2026-12-01T18:30:00+00:00',
  end: '2026-12-02T18:30:00+00:00', timezone: 'Asia/Kolkata', is_today: true,
};

export function bucket(hour: number, pass = 0, fail = 0, avg: number | null = null): HourlyBucket {
  const pad = (value: number) => String(value).padStart(2, '0');
  const total = pass + fail;
  return {
    hour_start: `2026-12-02T${pad(hour)}:00:00+05:30`, hour_end: `2026-12-02T${pad((hour + 1) % 24)}:00:00+05:30`,
    date: '2026-12-02', label: `${pad(hour)}:00–${pad((hour + 1) % 24)}:00`, is_current: hour === 12, is_future: hour > 12,
    total, pass, fail, pass_rate: total ? Math.round((pass * 10000) / total) / 100 : null,
    avg_cycle_time_seconds: avg, cycle_time_samples: avg === null ? 0 : total,
    failure_reasons: fail ? [{ code: 'coil_short', name: 'Coil Short', count: fail }] : [],
    unclassified_failures: 0,
    oee: {
      availability_percent: null, performance_percent: null, quality_percent: null, oee_percent: null,
      scheduled_seconds: null, maintenance_excluded_seconds: null, idle_seconds: null, operating_seconds: null,
      ideal_output_seconds: null, total: 0, pass: 0, station_count: 0, reason: null,
    },
  };
}

function item(id: number, name: string, pass: number, fail: number): BreakdownItem {
  const total = pass + fail;
  return {
    id, code: name.toUpperCase(), name, is_active: true, total, pass, fail,
    pass_rate: total ? Math.round((pass * 10000) / total) / 100 : null, avg_cycle_time_seconds: total ? 12.5 : null,
    cycle_time_samples: total,
  };
}

export function summaryFor(level: ScopeInfo['level'], produced = true, overrides: Partial<Summary> = {}): Summary {
  const pass = produced ? 96 : 0;
  const fail = produced ? 4 : 0;
  return {
    scope: SCOPES[level],
    period: PERIOD,
    hierarchy: { plants: 2, lines: 3, stations: 2, plcs: 3 },
    production: {
      total: pass + fail, pass, fail, pass_rate: produced ? 96 : null,
      avg_cycle_time_seconds: produced ? 12.8 : null, cycle_time_samples: produced ? 98 : 0,
      min_cycle_time_seconds: produced ? 11 : null, max_cycle_time_seconds: produced ? 15 : null,
    },
    failure_analysis: {
      failed_events: fail,
      classified_failed_events: produced ? 3 : 0,
      unclassified_failed_events: produced ? 1 : 0,
      multiple_reason_events: produced ? 1 : 0,
      failed_test_occurrences: produced ? 4 : 0,
      percentage_basis: 'failed_test_occurrences',
      reasons: [
        { code: 'coil_short', name: 'Coil Short', count: produced ? 3 : 0, percentage: produced ? 75 : 0 },
        { code: 'continuity_on', name: 'Continuity ON', count: produced ? 1 : 0, percentage: produced ? 25 : 0 },
        { code: 'aging_test', name: 'Aging Test', count: 0, percentage: 0 },
        { code: 'coil_to_cont_com', name: 'Coil to Cont COM', count: 0, percentage: 0 },
        { code: 'coil_to_cont_no', name: 'Coil to Cont NO', count: 0, percentage: 0 },
        { code: 'pull_in', name: 'Pull-In', count: 0, percentage: 0 },
        { code: 'drop_out_v', name: 'Drop-Out V', count: 0, percentage: 0 },
        { code: 'coil_resistance', name: 'Coil Resistance', count: 0, percentage: 0 },
      ],
    },
    ideal: level === 'station'
      ? { ideal_cycle_time_seconds: 12, configured: true, capacity: { per_hour: 600 }, stations_missing_ideal: 0 }
      : { ideal_cycle_time_seconds: null, configured: null, capacity: null, stations_missing_ideal: 1 },
    connectivity: { active_plcs: 3, connected: 2, disconnected: 1, by_status: { CONNECTED: 2, STALE: 1, ERROR: 0, DISCONNECTED: 0, UNKNOWN: 0 } },
    collector: { enabled: true, running_in_this_process: true, mode: 'mock' },
    breakdown: {
      level: level === 'all' ? 'plant' : level === 'plant' ? 'line' : level === 'line' ? 'station' : 'plc',
      items: produced ? [item(1, 'First', 60, 2), item(2, 'Second', 36, 2)] : [],
    },
    stations: [
      {
        ...item(101, 'Middle Testing', produced ? 70 : 0, produced ? 3 : 0), line: { id: 11, name: '20 Amp Manual' },
        plant: { id: 1, name: 'BGLIIN' }, active_plcs: 2, ideal_cycle_time_seconds: 12,
        capacity: { per_hour: 600 },
        oee: {
          availability_percent: produced ? 95 : null,
          performance_percent: produced ? 90 : null,
          quality_percent: produced ? 95.89 : null,
          oee_percent: produced ? 81.98595 : null,
          scheduled_seconds: produced ? 28800 : null,
          maintenance_excluded_seconds: produced ? 0 : null,
          idle_seconds: produced ? 1440 : 0,
          operating_seconds: produced ? 27360 : null,
          ideal_cycle_time_seconds: 12,
          reason: produced ? null : 'No production measurements are available.',
        },
      },
      {
        ...item(102, 'Final Testing', produced ? 26 : 0, produced ? 1 : 0), line: { id: 11, name: '20 Amp Manual' },
        plant: { id: 1, name: 'BGLIIN' }, active_plcs: 1, ideal_cycle_time_seconds: null,
        capacity: { per_hour: null },
        oee: {
          availability_percent: null, performance_percent: null, quality_percent: produced ? 96.3 : null,
          oee_percent: null, scheduled_seconds: null, maintenance_excluded_seconds: null,
          idle_seconds: 0, operating_seconds: null, ideal_cycle_time_seconds: null,
          reason: 'Ideal cycle time is not configured.',
        },
      },
    ],
    generated_at: '2026-12-02T06:30:00+00:00',
    ...overrides,
  };
}

export function hourlyFor(level: ScopeInfo['level'], produced = true): Hourly {
  return {
    scope: SCOPES[level], period: PERIOD, ideal_cycle_time_seconds: level === 'station' ? 12 : null,
    target_units_per_hour: level === 'station' ? 600 : null,
    mixed_stations: level !== 'station',
    buckets: Array.from({ length: 24 }, (_, hour) =>
      produced && hour >= 9 && hour <= 11 ? bucket(hour, 30 + hour, hour === 10 ? 4 : 0, 12 + hour / 10) : bucket(hour)),
    generated_at: '2026-12-02T06:30:00+00:00',
  };
}

export function eventsFor(produced = true): RecentEvents {
  return {
    generated_at: '2026-12-02T06:30:00+00:00',
    events: produced ? [{
      event_uuid: 'e1', occurred_at: '2026-12-02T06:29:58+00:00', result: 'FAIL',
      failure_reasons: [{ code: 'coil_short', name: 'Coil Short' }], cycle_time_seconds: 13.4,
      cycle_start_at: '2026-12-02T06:29:45+00:00', hour_bucket_start: '2026-12-02T06:30:00+00:00',
      plc: { id: 1, code: 'PLC_01', name: 'Tester 1' }, station: { id: 101, name: 'Middle Testing' },
      line: { id: 11, name: '20 Amp Manual' }, plant: { id: 1, name: 'BGLIIN' },
      tag_values: { Result_MW3112: 2, Coil_Short_MW3008: 131 },
    }] : [],
  };
}

export function liveFor(): StationLive {
  return {
    scope: SCOPES.station, truncated: false, generated_at: '2026-12-02T06:30:00+00:00',
    collector: { enabled: true, running_in_this_process: true, mode: 'mock' },
    station: { id: 101, code: 'MIDDLE-TESTING', name: 'Middle Testing', polling_interval_ms: 1000, ideal_cycle_time_seconds: 12 },
    plcs: [
      {
        id: 1, code: 'PLC_01', name: 'Tester 1', protocol: 'siemens_s7', station: { id: 101, name: 'Middle Testing' },
        status: 'CONNECTED', reported_status: 'CONNECTED', last_success_at: '2026-12-02T06:29:59+00:00',
        last_attempt_at: '2026-12-02T06:29:59+00:00', last_error: '', stale_after_seconds: 15,
        tags: [{ name: 'Result_MW3112', role: 'result', data_type: 'int16', value: 3 }],
      },
      {
        id: 2, code: 'PLC_02', name: 'Tester 2', protocol: 'siemens_s7', station: { id: 101, name: 'Middle Testing' },
        status: 'ERROR', reported_status: 'ERROR', last_success_at: null, last_attempt_at: '2026-12-02T06:29:59+00:00',
        last_error: 'Snap7 connection did not become active.', stale_after_seconds: 15,
        tags: [{ name: 'Result_MW3112', role: 'result', data_type: 'int16', value: null }],
      },
    ],
  };
}

export function machineHour(hour: number, running: number | null = 0, idle: number | null = 0, unknown: number | null = 3600): MachineHour {
  const pad = (value: number) => String(value).padStart(2, '0');
  const monitored = running === null || idle === null ? null : running + idle;
  const utilization = monitored ? Math.round((running! * 10000) / monitored) / 100 : null;
  return {
    hour_start: `2026-12-02T${pad(hour)}:00:00+05:30`, hour_end: `2026-12-02T${pad((hour + 1) % 24)}:00:00+05:30`,
    label: `${pad(hour)}:00–${pad((hour + 1) % 24)}:00`, is_current: hour === 12, is_future: hour > 12,
    running_seconds: running, idle_seconds: idle, unknown_seconds: unknown, monitored_seconds: monitored,
    elapsed_seconds: monitored === null ? null : monitored + unknown!, utilization_percent: utilization,
    idle_percent: utilization === null ? null : Math.round((100 - utilization) * 100) / 100,
    total_production: 0, avg_cycle_time_seconds: null,
  };
}

export function idleAlert(status: MachineAlert['status'] = 'active', episode = 7): MachineAlert {
  return {
    id: `${episode}:900`, episode_id: episode, status, current_state: status === 'active' ? 'IDLE' : 'RUNNING',
    plant: { id: 1, code: 'BGLIIN', name: 'BGLIIN' }, line: { id: 11, code: '20-AMP-MANUAL', name: '20 Amp Manual' },
    station: { id: 101, code: 'MIDDLE-TESTING', name: 'Middle Testing' }, plc: { id: 1, code: 'PLC_01', name: 'Tester 1' },
    idle_started_at: '2026-12-02T06:00:00+00:00', alerted_at: '2026-12-02T06:15:00+00:00',
    recovered_at: status === 'recovered' ? '2026-12-02T06:20:00+00:00' : null,
    idle_seconds: status === 'active' ? 900 : 1200, threshold_seconds: 900,
  };
}

/** 2h 15m running, 30m idle, the rest of the elapsed day unknown. */
export function machineFor(
  level: ScopeInfo['level'], status: MachineUtilization['status'] = 'available', alerts: MachineAlert[] = [],
): MachineUtilization {
  const configured = status === 'available';
  const hours = Array.from({ length: 24 }, (_, hour) => {
    if (!configured) return machineHour(hour, null, null, null);
    if (hour >= 9 && hour <= 11) return machineHour(hour, 2700, 600, 300);
    return hour > 12 ? machineHour(hour, 0, 0, 0) : machineHour(hour);
  });
  const sum = (key: 'running_seconds' | 'idle_seconds' | 'unknown_seconds') =>
    hours.reduce((total, hour) => total + (hour[key] ?? 0), 0);
  return {
    scope: SCOPES[level], period: PERIOD, date: '2026-12-02', timezone: 'Asia/Kolkata', status,
    message: configured ? null : 'Machine state tag not configured',
    configuration: { stations: 2, configured_stations: configured ? 1 : 0, machines: configured ? 1 : 0, default_idle_alert_threshold_seconds: 900 },
    summary: configured
      ? {
        running_seconds: sum('running_seconds'), idle_seconds: sum('idle_seconds'), unknown_seconds: sum('unknown_seconds'),
        monitored_seconds: 9900, elapsed_seconds: 9900 + sum('unknown_seconds'), utilization_percent: 81.82, idle_percent: 18.18,
      }
      : {
        running_seconds: null, idle_seconds: null, unknown_seconds: null, monitored_seconds: null,
        elapsed_seconds: null, utilization_percent: null, idle_percent: null,
      },
    hourly: hours, alerts, generated_at: '2026-12-02T06:30:00+00:00',
  };
}
