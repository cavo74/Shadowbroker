import { describe, expect, it } from 'vitest';
import { colourRoute } from '@/components/map/hooks/useStopRoute';
import type { StopLine } from '@/components/StopDepartures';

const line: StopLine = { ref: '4', mode: 'bus', network: 'MHD Nitra', colour: '', to: ['Kmeťova'], route_ids: [3838240] };
const shape: GeoJSON.FeatureCollection = {
  type: 'FeatureCollection',
  features: [
    { type: 'Feature', geometry: { type: 'LineString', coordinates: [[18.07, 48.3], [18.08, 48.31]] }, properties: { kind: 'path' } },
    { type: 'Feature', geometry: { type: 'Point', coordinates: [18.0764, 48.3094] }, properties: { kind: 'stop', name: 'Braneckého' } },
  ],
};

describe('colourRoute', () => {
  it('paints every feature in the mode colour when OSM has no line colour', () => {
    const fc = colourRoute(shape, line)!;
    expect(fc.features.map((f) => f.properties?.color)).toEqual(['#2563eb', '#2563eb']);
    expect(fc.features[1].properties).toMatchObject({ kind: 'stop', name: 'Braneckého', ref: '4' });
  });

  it('uses the OSM colour when it is a hex colour', () => {
    expect(colourRoute(shape, { ...line, colour: '#ff8800' })!.features[0].properties?.color).toBe('#ff8800');
    expect(colourRoute(shape, { ...line, colour: 'red' })!.features[0].properties?.color).toBe('#2563eb');
  });

  it('returns null for an empty or missing shape', () => {
    expect(colourRoute(null, line)).toBeNull();
    expect(colourRoute({ type: 'FeatureCollection', features: [] }, line)).toBeNull();
  });
});
