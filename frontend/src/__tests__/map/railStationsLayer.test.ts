import { describe, expect, it } from 'vitest';

import { buildRailStationsGeoJSON } from '@/components/map/geoJSONBuilders';
import type { RailStation } from '@/types/dashboard';

const station = (over: Partial<RailStation>): RailStation => ({
  id: 'sk-rail-5615306',
  name: 'Nitra',
  lat: 48.30245,
  lng: 18.079227,
  trains_today: 64,
  next_departures: [{ time: '07:51', train: 'REX 1804', to: 'Trnava' }],
  source: 'ŽSR GTFS',
  ...over,
});

describe('buildRailStationsGeoJSON', () => {
  it('returns null for no stations', () => {
    expect(buildRailStationsGeoJSON(undefined)).toBeNull();
    expect(buildRailStationsGeoJSON([])).toBeNull();
  });

  it('maps stations to clickable features, busier stations ranked first', () => {
    const fc = buildRailStationsGeoJSON([
      station({}),
      station({ id: 'sk-rail-2', name: 'Lužianky', trains_today: 3 }),
      station({ id: 'bad', lng: Number.NaN }),
    ]);
    expect(fc?.features).toHaveLength(2);
    expect(fc!.features[0].properties).toMatchObject({ id: 'sk-rail-5615306', type: 'rail_station', name: 'Nitra', rank: -64 });
    expect(fc!.features[1].properties).toMatchObject({ rank: -3 });
    expect(fc!.features[0].geometry).toEqual({ type: 'Point', coordinates: [18.079227, 48.30245] });
  });
});
