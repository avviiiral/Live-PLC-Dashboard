import { HIERARCHY } from '../../../testing/dashboard-fixtures';
import { ALL_FILTERS, sameFilters, sanitizeFilters, withLine, withPlant, withStation } from './dashboard-state';

describe('dashboard filter state', () => {
  const station = { plantId: 1, lineId: 11, stationId: 101, date: '2026-12-01' };

  it('clears line and station when the plant changes', () => {
    expect(withPlant(station, 2)).toEqual({ plantId: 2, lineId: null, stationId: null, date: '2026-12-01' });
    expect(withPlant(station, null)).toEqual({ ...ALL_FILTERS, date: '2026-12-01' });
  });

  it('clears the station when the line changes', () => {
    expect(withLine(station, 12)).toEqual({ ...station, lineId: 12, stationId: null });
  });

  it('ignores downstream selections without their parent', () => {
    expect(withLine(ALL_FILTERS, 11).lineId).toBeNull();
    expect(withStation({ ...ALL_FILTERS, plantId: 1 }, 101).stationId).toBeNull();
  });

  it('drops selections that no longer exist', () => {
    expect(sanitizeFilters(HIERARCHY, station)).toEqual(station);
    expect(sanitizeFilters(HIERARCHY, { ...station, stationId: 999 })).toEqual({ ...station, stationId: null });
    expect(sanitizeFilters(HIERARCHY, { ...station, lineId: 21 })).toEqual({ ...station, lineId: null, stationId: null });
    expect(sanitizeFilters(HIERARCHY, { ...station, plantId: 9 }).plantId).toBeNull();
  });

  it('compares filters by value', () => {
    expect(sameFilters(station, { ...station })).toBe(true);
    expect(sameFilters(station, { ...station, date: null })).toBe(false);
  });
});
