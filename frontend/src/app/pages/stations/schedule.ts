import { ShiftConfig } from '../../services/configuration.service';

/** ISO weekdays, Monday = 1. */
export const WEEKDAYS = [
  { day: 1, label: 'Mon' }, { day: 2, label: 'Tue' }, { day: 3, label: 'Wed' }, { day: 4, label: 'Thu' },
  { day: 5, label: 'Fri' }, { day: 6, label: 'Sat' }, { day: 7, label: 'Sun' },
];
const DAY = 1440;
const WEEK = 7 * DAY;
const TIME = /^([01]\d|2[0-3]):[0-5]\d$/;

const minutes = (time: string) => Number(time.slice(0, 2)) * 60 + Number(time.slice(3, 5));
/** Minutes from `origin` forward to `time` on a 24-hour dial. */
const after = (time: string, origin: string) => (minutes(time) - minutes(origin) + DAY) % DAY;

/** True when two [start, end, owner] spans of different owners overlap. */
function overlaps(spans: [number, number, number][]): boolean {
  const ordered = [...spans].sort((a, b) => a[0] - b[0] || a[1] - b[1]);
  return ordered.some((a, i) => ordered.slice(i + 1).some((b) => b[0] < a[1] && a[2] !== b[2]));
}

/** Idle threshold the backend applies: 2 × ideal cycle time + 30 s. */
export function idleThreshold(cycleTime: number | null): number | null {
  return cycleTime !== null && Number.isFinite(cycleTime) && cycleTime > 0 ? cycleTime * 2 + 30 : null;
}

/** Same rules as the backend schedule validation, so problems show while editing. */
export function scheduleProblems(shifts: ShiftConfig[]): string[] {
  const problems: string[] = [];
  const week: [number, number, number][] = [];
  shifts.forEach((shift, index) => {
    const label = `Shift ${index + 1}${shift.name.trim() ? ` (${shift.name.trim()})` : ''}`;
    if (!shift.name.trim()) problems.push(`${label}: enter a name.`);
    if (!shift.working_days.length) problems.push(`${label}: select at least one working day.`);
    if (!TIME.test(shift.start_time) || !TIME.test(shift.end_time)) {
      problems.push(`${label}: enter a start and an end time.`);
      return;
    }
    // An end at or before the start continues into the next day; equal times are 24 hours.
    const length = after(shift.end_time, shift.start_time) || DAY;
    const breaks: [number, number, number][] = [];
    shift.breaks.forEach((item, breakIndex) => {
      const breakLabel = `${label}, break ${breakIndex + 1}`;
      if (!item.name.trim()) problems.push(`${breakLabel}: enter a name.`);
      if (!TIME.test(item.start_time) || !TIME.test(item.end_time)) {
        problems.push(`${breakLabel}: enter a start and an end time.`);
        return;
      }
      const start = after(item.start_time, shift.start_time);
      const end = after(item.end_time, shift.start_time) || DAY;
      if (item.start_time === item.end_time || !(start < end && end <= length)) {
        problems.push(`${breakLabel}: must fall entirely inside ${shift.start_time}–${shift.end_time}.`);
      } else if (item.is_enabled) {
        breaks.push([start, end, breakIndex]);
      }
    });
    if (overlaps(breaks)) problems.push(`${label}: enabled breaks must not overlap.`);
    if (!shift.is_enabled) return;
    for (const day of shift.working_days) {
      const begin = (day - 1) * DAY + minutes(shift.start_time);
      week.push([begin, Math.min(begin + length, WEEK), index]);
      if (begin + length > WEEK) week.push([0, begin + length - WEEK, index]); // Sunday night into Monday
    }
  });
  if (overlaps(week)) problems.push('Enabled shifts must not overlap on any working day.');
  return problems;
}

export function newShift(existing: ShiftConfig[]): ShiftConfig {
  return {
    name: `Shift ${existing.length + 1}`, start_time: '08:00', end_time: '17:00',
    working_days: [1, 2, 3, 4, 5, 6], is_enabled: true, breaks: [],
  };
}

/** Deep copy without ids, e.g. to start a custom station schedule from the line defaults. */
export function copyShifts(shifts: ShiftConfig[]): ShiftConfig[] {
  return shifts.map(({ id: _id, breaks, working_days, ...shift }) => ({
    ...shift,
    working_days: [...working_days],
    breaks: breaks.map(({ id: _breakId, ...item }) => ({ ...item })),
  }));
}

export function dayLabels(days: number[]): string {
  if (days.length === 7) return 'Every day';
  return WEEKDAYS.filter((item) => days.includes(item.day)).map((item) => item.label).join(', ') || 'No days';
}
