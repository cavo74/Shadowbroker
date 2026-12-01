import { describe, expect, it } from 'vitest';

import {
  buildMeshcoreGeoJSON,
  buildSkRoadsGeoJSON,
  meshcoreColor,
  skRoadColor,
} from '@/components/map/geoJSONBuilders';
import type { MeshCoreNode, SkRoadItem } from '@/types/dashboard';

const road = (over: Partial<SkRoadItem>): SkRoadItem => ({
  id: 'ssc-situation-1',
  kind: 'situation',
  lat: 48.3,
  lng: 18.08,
  title: 'Nitra: Staničná',
  severity: 'critical',
  source: 'SSC zjazdnost.sk',
  ...over,
});

describe('buildSkRoadsGeoJSON', () => {
  it('returns null for no items', () => {
    expect(buildSkRoadsGeoJSON(undefined)).toBeNull();
    expect(buildSkRoadsGeoJSON([])).toBeNull();
  });

  it('maps items to clickable sk_road features with severity colours', () => {
    const fc = buildSkRoadsGeoJSON([
      road({ subtype: 'closure' }),
      road({ id: 'ssc-weather-1', kind: 'weather', severity: 'info', temperature_c: -3 }),
      road({ id: 'osm-node-1', kind: 'speed_camera', severity: 'info' }),
      road({ id: 'bad', lat: Number.NaN }),
    ]);
    expect(fc?.features).toHaveLength(3);
    const [closure, weather, camera] = fc!.features;
    expect(closure.properties).toMatchObject({
      id: 'ssc-situation-1',
      type: 'sk_road',
      subtype: 'closure',
      color: '#ef4444',
      sortKey: 3,
    });
    expect(closure.geometry).toEqual({ type: 'Point', coordinates: [18.08, 48.3] });
    expect(weather.properties).toMatchObject({ label: '-3°', color: '#22d3ee', temp: -3 });
    expect(camera.properties).not.toHaveProperty('temp');
    expect(camera.properties).toMatchObject({ color: '#facc15', sortKey: 1 });
  });

  it('falls back from kind:severity to kind to a neutral colour', () => {
    expect(skRoadColor({ kind: 'situation', severity: 'info' })).toBe('#f59e0b');
    expect(skRoadColor({ kind: 'police', severity: 'info' })).toBe('#3b82f6');
    expect(skRoadColor({ kind: 'unknown', severity: 'x' })).toBe('#94a3b8');
  });
});

describe('buildMeshcoreGeoJSON', () => {
  const node: MeshCoreNode = {
    id: 'meshcore-aaaa',
    public_key: 'aa'.repeat(32),
    name: 'BA-Repeater',
    node_type: 'repeater',
    lat: 48.15,
    lng: 17.11,
    source: 'MeshCore map',
  };

  it('maps nodes to meshcore features coloured by node type', () => {
    const fc = buildMeshcoreGeoJSON([node, { ...node, id: 'meshcore-bbbb', node_type: 'room' }]);
    expect(fc?.features.map((f) => f.properties?.color)).toEqual(['#10b981', '#a78bfa']);
    expect(fc?.features[0].properties).toMatchObject({ type: 'meshcore', name: 'BA-Repeater' });
  });

  it('uses a neutral colour for unknown node types and skips bad coordinates', () => {
    expect(meshcoreColor('mystery')).toBe('#94a3b8');
    expect(buildMeshcoreGeoJSON([{ ...node, lng: Number.NaN }])?.features).toHaveLength(0);
  });
});

describe('map data subscription', () => {
  it('subscribes the map to the Slovak road and MeshCore data keys', async () => {
    // MaplibreViewer only re-renders for the store keys listed in
    // MAP_EXTRA_DATA_KEYS; a layer whose key is missing never reaches the map.
    const { readFileSync } = await import('node:fs');
    const { resolve } = await import('node:path');
    const source = readFileSync(resolve(__dirname, '../../components/MaplibreViewer.tsx'), 'utf8');
    const block = source.slice(source.indexOf('const MAP_EXTRA_DATA_KEYS = ['), source.indexOf('] as const satisfies'));
    expect(block).toContain("'sk_roads'");
    expect(block).toContain("'meshcore_nodes'");
  });
});
