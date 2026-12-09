import { ShiftConfig } from '../../services/configuration.service';
import { copyShifts, dayLabels, idleThreshold, scheduleProblems } from './schedule';

const shift = (start: string, end: string, extra: Partial<ShiftConfig> = {}): ShiftConfig => ({
  name: 'Shift', start_time: start, end_time: end, working_days: [1, 2, 3, 4, 5], is_enabled: true, breaks: [],
  ...extra,
});
const brk = (start: string, end: string, is_enabled = true) => ({ name: 'Break', start_time: start, end_time: end, is_enabled });

describe('production schedule helpers', () => {
  it('computes the idle threshold as 2 × cycle time + 30 s', () => {
    expect(idleThreshold(45)).toBe(120);
    expect(idleThreshold(60)).toBe(150);
    expect(idleThreshold(0)).toBeNull();
    expect(idleThreshold(-1)).toBeNull();
    expect(idleThreshold(null)).toBeNull();
  });

  it('accepts overnight shifts, midnight ends and breaks inside them', () => {
    expect(scheduleProblems([
      shift('08:00', '17:00', { breaks: [brk('13:00', '13:30'), brk('16:00', '16:15')] }),
      shift('17:00', '00:00', { breaks: [brk('23:30', '00:00')] }),
      shift('00:00', '08:00', { working_days: [2, 3, 4, 5, 6] }),
    ])).toEqual([]);
  });

  it('rejects overlapping shifts, including over midnight and from Sunday into Monday', () => {
    expect(scheduleProblems([shift('08:00', '17:00'), shift('16:00', '20:00')])).toContain(
      'Enabled shifts must not overlap on any working day.',
    );
    expect(scheduleProblems([shift('22:00', '06:00', { working_days: [1] }), shift('05:00', '13:00', { working_days: [2] })]).length).toBe(1);
    expect(scheduleProblems([shift('22:00', '06:00', { working_days: [7] }), shift('05:00', '13:00', { working_days: [1] })]).length).toBe(1);
    expect(scheduleProblems([shift('08:00', '17:00'), shift('16:00', '20:00', { is_enabled: false })])).toEqual([]);
  });

  it('rejects breaks outside their shift or overlapping each other', () => {
    expect(scheduleProblems([shift('08:00', '17:00', { breaks: [brk('16:45', '17:15')] })])[0]).toContain('inside');
    expect(scheduleProblems([shift('22:00', '06:00', { breaks: [brk('06:30', '07:00')] })])[0]).toContain('inside');
    expect(scheduleProblems([shift('08:00', '17:00', { breaks: [brk('13:00', '13:30'), brk('13:15', '13:45')] })])).toEqual([
      'Shift 1 (Shift): enabled breaks must not overlap.',
    ]);
    expect(scheduleProblems([shift('08:00', '17:00', { breaks: [brk('13:00', '13:30'), brk('13:15', '13:45', false)] })])).toEqual([]);
  });

  it('reports missing names, times and days', () => {
    const problems = scheduleProblems([shift('', '17:00', { name: '', working_days: [], breaks: [brk('', '')] })]);
    expect(problems).toEqual([
      'Shift 1: enter a name.',
      'Shift 1: select at least one working day.',
      'Shift 1: enter a start and an end time.',
    ]);
  });

  it('copies shifts without ids and labels days', () => {
    const original: ShiftConfig[] = [{ ...shift('08:00', '17:00', { breaks: [{ id: 4, ...brk('13:00', '13:30') }] }), id: 3 }];
    const copy = copyShifts(original);
    expect(copy[0]).not.toHaveProperty('id');
    expect(copy[0].breaks[0]).not.toHaveProperty('id');
    copy[0].working_days.push(6);
    expect(original[0].working_days).toEqual([1, 2, 3, 4, 5]);
    expect(dayLabels([1, 2, 3, 4, 5, 6, 7])).toBe('Every day');
    expect(dayLabels([1, 3])).toBe('Mon, Wed');
  });
});
