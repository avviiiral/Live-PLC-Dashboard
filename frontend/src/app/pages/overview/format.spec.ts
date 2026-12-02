import { formatClock, formatDay, formatPercent, formatSeconds, niceTicks, relativeAge } from './format';

describe('dashboard formatting', () => {
  it('formats times in the reporting timezone, not the browser timezone', () => {
    expect(formatClock('2026-12-02T04:30:05+00:00', 'Asia/Kolkata')).toBe('10:00:05');
    expect(formatClock('2026-12-02T04:30:05+00:00', 'Asia/Kolkata', false)).toBe('10:00');
    expect(formatClock(null, 'Asia/Kolkata')).toBe('—');
  });

  it('formats days without timezone shifts', () => {
    expect(formatDay('2026-12-02')).toBe('2 Dec 2026');
  });

  it('formats measurements and missing values', () => {
    expect(formatSeconds(9.456)).toBe('9.46 s');
    expect(formatSeconds(12.34)).toBe('12.3 s');
    expect(formatSeconds(null)).toBe('—');
    expect(formatPercent(96.444)).toBe('96.4%');
    expect(formatPercent(null)).toBe('—');
  });

  it('builds clean axis ticks', () => {
    expect(niceTicks(46, 4, true)).toEqual([0, 20, 40, 60]);
    expect(niceTicks(3, 4, true)).toEqual([0, 1, 2, 3]);
    expect(niceTicks(13.2, 4)).toEqual([0, 5, 10, 15]);
    expect(niceTicks(0)).toEqual([0, 1]);
  });

  it('describes reading age', () => {
    const now = Date.parse('2026-12-02T06:30:00Z');
    expect(relativeAge('2026-12-02T06:29:57Z', now)).toBe('3 s ago');
    expect(relativeAge('2026-12-02T06:20:00Z', now)).toBe('10 min ago');
    expect(relativeAge(null, now)).toBe('never');
  });
});
