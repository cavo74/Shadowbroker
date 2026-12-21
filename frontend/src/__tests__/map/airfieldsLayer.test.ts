import { describe, expect, it } from 'vitest';

import { airfieldColor, buildAirfieldsGeoJSON } from '@/components/map/geoJSONBuilders';
import type { Airfield } from '@/types/dashboard';

const airfield = (over: Partial<Airfield>): Airfield => ({
  id: 'apt-LZIB',
  ident: 'LZIB',
  icao: 'LZIB',
  iata: 'BTS',
  name: 'M. R. Stefanik Airport',
  size: 'large',
  municipality: 'Bratislava',
  country: 'SK',
  lat: 48.17,
  lng: 17.2127,
  source: 'OurAirports',
  ...over,
});

describe('buildAirfieldsGeoJSON', () => {
  it('returns null for no airfields', () => {
    expect(buildAirfieldsGeoJSON(undefined)).toBeNull();
    expect(buildAirfieldsGeoJSON([])).toBeNull();
  });

  it('maps airfields to clickable features labelled with the best code', () => {
    const fc = buildAirfieldsGeoJSON([
      airfield({}),
      airfield({ id: 'apt-LZNI', ident: 'LZNI', icao: 'LZNI', iata: '', size: 'small' }),
      airfield({ id: 'apt-XX', ident: 'XX01', icao: '', iata: '', size: 'medium' }),
      airfield({ id: 'bad', lat: Number.NaN }),
    ]);
    expect(fc?.features).toHaveLength(3);
    const [bts, nitra, strip] = fc!.features;
    expect(bts.properties).toMatchObject({ id: 'apt-LZIB', type: 'airfield', code: 'BTS', size: 'large' });
    expect(bts.geometry).toEqual({ type: 'Point', coordinates: [17.2127, 48.17] });
    expect(nitra.properties).toMatchObject({ code: 'LZNI', color: airfieldColor('small') });
    expect(strip.properties).toMatchObject({ code: 'XX01' });
  });

  it('falls back to a neutral colour for unknown sizes', () => {
    expect(airfieldColor('heliport')).toBe('#94a3b8');
    expect(airfieldColor('large')).toBe('#38bdf8');
  });
});
