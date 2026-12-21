import { describe, expect, it } from 'vitest';
import { buildSkWeatherGeoJSON, temperatureColor, warningColor } from '@/components/map/geoJSONBuilders';
import type { SkWeatherDistrict } from '@/types/dashboard';

const district = (over: Partial<SkWeatherDistrict>): SkWeatherDistrict => ({
  id: 'okres-nitra', name: 'Nitra', lat: 48.31, lng: 18.09, warnings: [], max_level: 0, source: 'test', ...over,
});

describe('Slovak weather layer', () => {
  it('labels temperature and colours warnings', () => {
    const fc = buildSkWeatherGeoJSON([district({ temp: -5.4 }), district({ id: 'okres-bytca', name: 'Bytča', max_level: 3 })]);
    const props = fc?.features.map((f) => f.properties);
    expect(props?.[0]?.label).toBe('-5°');
    expect(props?.[1]?.label).toBe('Bytča');
    expect(props?.[1]?.warnColor).toBe(warningColor(3));
    expect(temperatureColor(-12)).not.toBe(temperatureColor(25));
  });
});
