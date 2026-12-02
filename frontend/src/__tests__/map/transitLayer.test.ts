import { describe, expect, it } from 'vitest';

import { buildTransitGeoJSON, transitColor } from '@/components/map/geoJSONBuilders';
import type { TransitVehicle } from '@/types/dashboard';

const vehicle = (over: Partial<TransitVehicle>): TransitVehicle => ({
  id: 'dpb-20261202-25',
  line: '1',
  kind: 'tram',
  headsign: 'Nám. Ľ. Štúra',
  operator: 'DPB',
  lat: 48.1405,
  lng: 17.1103,
  heading: 204,
  status: 'Ďalšia zastávka Nám. Ľ. Štúra o 07:30',
  source: 'DPB Bratislava',
  ...over,
});

describe('buildTransitGeoJSON', () => {
  it('returns null for no vehicles', () => {
    expect(buildTransitGeoJSON(undefined)).toBeNull();
    expect(buildTransitGeoJSON([])).toBeNull();
  });

  it('colours vehicles by kind and labels them with the line', () => {
    const fc = buildTransitGeoJSON([
      vehicle({}),
      vehicle({ id: 'b', line: '93', kind: 'bus' }),
      vehicle({ id: 'x', lat: Number.NaN }),
    ]);
    expect(fc?.features).toHaveLength(2);
    expect(fc!.features[0].properties).toMatchObject({ type: 'transit_vehicle', line: '1', color: '#dc2626' });
    expect(fc!.features[1].properties).toMatchObject({ line: '93', color: transitColor('bus') });
    expect(transitColor('ferry')).toBe('#64748b');
  });

  it('picks a bus, tram or trolleybus icon by kind', () => {
    const fc = buildTransitGeoJSON([
      vehicle({}),
      vehicle({ id: 'b', kind: 'bus' }),
      vehicle({ id: 't', kind: 'trolleybus' }),
      vehicle({ id: 'u', kind: 'ferry' }),
    ]);
    expect(fc!.features.map((f) => f.properties?.icon)).toEqual(['svgTram', 'svgBus', 'svgTrolleybus', 'svgBus']);
  });
});
