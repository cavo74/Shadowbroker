import { describe, expect, it } from 'vitest';
import { buildRadiationGeoJSON } from '@/components/map/geoJSONBuilders';
import { formatDose, radiationColor } from '@/components/RadiationDetails';
import type { RadiationStation } from '@/types/dashboard';

const st = (over: Partial<RadiationStation>): RadiationStation => ({
  id: 'x', network: 'SHMÚ', name: 'Trenčín', country: 'SK', lat: 48.87, lng: 18, usv_h: 0.117, level: 'normal',
  usual_usv_h: null, ratio: null, anomaly: false, alarm: false, measured_at: null, sensor: '', url: '', ...over,
});

describe('radiation layer', () => {
  it('builds points with label, anomaly and volunteer flags', () => {
    const fc = buildRadiationGeoJSON([st({}), st({ id: 'y', network: 'Safecast', usv_h: 1.87, anomaly: true })]);
    expect(fc?.features).toHaveLength(2);
    const [a, b] = fc!.features.map((f) => f.properties as Record<string, unknown>);
    expect(a).toMatchObject({ type: 'radiation', label: '117', anomaly: 0, volunteer: 0 });
    expect(b).toMatchObject({ label: '1.9', anomaly: 1, volunteer: 1 });
    expect((b.rank as number) < (a.rank as number)).toBe(true);
  });

  it('returns null without stations', () => {
    expect(buildRadiationGeoJSON([])).toBeNull();
    expect(buildRadiationGeoJSON(undefined)).toBeNull();
  });

  it('formats and colours dose rates', () => {
    expect(formatDose(0.117)).toBe('117 nSv/h');
    expect(formatDose(2.5)).toBe('2.50 µSv/h');
    expect([0.1, 0.25, 0.5, 3].map(radiationColor)).toEqual(['#22c55e', '#facc15', '#f97316', '#ef4444']);
  });
});
