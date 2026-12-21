import { describe, expect, it } from 'vitest';
import { buildEnergyStationsGeoJSON } from '@/components/map/geoJSONBuilders';
import { filterEnergyStations } from '@/lib/energyFilter';
import type { EnergyStation } from '@/types/dashboard';

const base = { brand: '', fuels_listed: true, opening_hours: '', address: '', source: 'OpenStreetMap' };
const stations: EnergyStation[] = [
  { ...base, id: 'f1', kind: 'fuel', name: 'Slovnaft', lat: 48.3, lng: 18.1, fuels: ['petrol', 'diesel', 'lpg'], sockets: {}, max_kw: null },
  { ...base, id: 'f2', kind: 'fuel', name: 'Jurki', lat: 48.3, lng: 18.1, fuels: ['petrol', 'diesel'], sockets: {}, max_kw: null },
  { ...base, id: 'e1', kind: 'ev', name: 'GreenWay', lat: 48.3, lng: 18.1, fuels: ['electric'], sockets: { ccs: 2, chademo: 1 }, max_kw: 150 },
  { ...base, id: 'e2', kind: 'ev', name: 'ZSE', lat: 48.3, lng: 18.1, fuels: ['electric'], sockets: { type2: 2 }, max_kw: 22 },
];
const ids = (list?: EnergyStation[]) => (list || []).map((s) => s.id);

describe('energy stations', () => {
  it('filters by fuel, connector and power', () => {
    expect(ids(filterEnergyStations(stations, { fuels: ['lpg'], connectors: [], minKw: 0 }))).toEqual(['f1']);
    expect(ids(filterEnergyStations(stations, { fuels: [], connectors: ['type2', 'ccs'], minKw: 0 }))).toEqual(['e1', 'e2']);
    expect(ids(filterEnergyStations(stations, { fuels: [], connectors: ['type2', 'ccs'], minKw: 50 }))).toEqual(['e1']);
    expect(ids(filterEnergyStations(stations, { fuels: ['diesel'], connectors: ['ccs'], minKw: 0 }))).toEqual(['f1', 'f2', 'e1']);
  });

  it('picks an icon per kind and charger power', () => {
    const fc = buildEnergyStationsGeoJSON(stations);
    expect(fc?.features.map((f) => f.properties?.icon)).toEqual(['svgFuelPump', 'svgFuelPump', 'svgEvFast', 'svgEvCharger']);
    expect(fc?.features[0].properties?.type).toBe('energy_station');
  });
});
