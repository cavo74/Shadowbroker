import { describe, expect, it } from 'vitest';
import { buildRoadStopsGeoJSON } from '@/components/map/geoJSONBuilders';
import { ROAD_STOP_ICONS } from '@/components/map/icons/AircraftIcons';
import { filterRoadStops, ROAD_STOP_KINDS } from '@/lib/roadStopFilter';
import type { RoadStop } from '@/types/dashboard';

const stop = (id: string, kind: RoadStop['kind'], named = false): RoadStop => ({
  id, kind, name: named ? `Stop ${id}` : 'WC', named, lat: 48.3, lng: 18.1, operator: '', opening_hours: '',
  fee: null, fee_text: '', customers_only: false, wheelchair: null, changing_table: null, toilets: null,
  capacity: null, source: 'OpenStreetMap',
});
const stops = [stop('r', 'rest_area', true), stop('w', 'toilets'), stop('t', 'truck_parking'), stop('b', 'emergency_bay')];

describe('road stops layer', () => {
  it('marks WC and emergency bays minor, hides generic names, and every icon exists', () => {
    const fc = buildRoadStopsGeoJSON(stops)!;
    expect(fc.features.map((f) => [f.properties.minor, f.properties.name])).toEqual([
      [0, 'Stop r'], [1, ''], [0, ''], [1, ''],
    ]);
    fc.features.forEach((f) => expect(ROAD_STOP_ICONS[f.properties.icon]).toBeTruthy());
  });

  it('filters by kind', () => {
    expect(filterRoadStops(stops, [...ROAD_STOP_KINDS])).toBe(stops);
    expect(filterRoadStops(stops, ['toilets', 'emergency_bay'])!.map((s) => s.id)).toEqual(['w', 'b']);
  });
});
