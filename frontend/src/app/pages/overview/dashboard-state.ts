import { DashboardFilters, Hierarchy, LineNode, PlantNode, StationNode } from '../../services/dashboard.service';

export const ALL_FILTERS: DashboardFilters = { plantId: null, lineId: null, stationId: null, date: null };

export function findPlant(hierarchy: Hierarchy | null, plantId: number | null): PlantNode | null {
  return hierarchy?.plants.find((plant) => plant.id === plantId) ?? null;
}

export function findLine(hierarchy: Hierarchy | null, plantId: number | null, lineId: number | null): LineNode | null {
  return findPlant(hierarchy, plantId)?.lines.find((line) => line.id === lineId) ?? null;
}

export function findStation(
  hierarchy: Hierarchy | null, plantId: number | null, lineId: number | null, stationId: number | null,
): StationNode | null {
  return findLine(hierarchy, plantId, lineId)?.stations.find((station) => station.id === stationId) ?? null;
}

/** Changing the plant always clears the line and station below it. */
export function withPlant(filters: DashboardFilters, plantId: number | null): DashboardFilters {
  return { ...filters, plantId, lineId: null, stationId: null };
}

/** Changing the line always clears the station below it. */
export function withLine(filters: DashboardFilters, lineId: number | null): DashboardFilters {
  return { ...filters, lineId: filters.plantId ? lineId : null, stationId: null };
}

export function withStation(filters: DashboardFilters, stationId: number | null): DashboardFilters {
  return { ...filters, stationId: filters.lineId ? stationId : null };
}

/** Drop selections that no longer exist in the hierarchy (and everything below them). */
export function sanitizeFilters(hierarchy: Hierarchy, filters: DashboardFilters): DashboardFilters {
  const plant = findPlant(hierarchy, filters.plantId);
  if (!plant) return { ...filters, plantId: null, lineId: null, stationId: null };
  const line = plant.lines.find((item) => item.id === filters.lineId);
  if (!line) return { ...filters, lineId: null, stationId: null };
  const station = line.stations.find((item) => item.id === filters.stationId);
  if (!station) return { ...filters, stationId: null };
  return filters;
}

export function sameFilters(a: DashboardFilters, b: DashboardFilters): boolean {
  return a.plantId === b.plantId && a.lineId === b.lineId && a.stationId === b.stationId && a.date === b.date;
}
