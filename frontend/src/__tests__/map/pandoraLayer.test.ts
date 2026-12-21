import { describe, expect, it } from 'vitest';

import { availabilityColor } from '@/components/EvAvailability';
import { buildPandoraGeoJSON } from '@/components/map/geoJSONBuilders';
import type { PandoraVehicle } from '@/types/dashboard';

const car = (over: Partial<PandoraVehicle>): PandoraVehicle => ({
  id: 'pandora-1',
  name: 'Octavia',
  model: 'DX-91',
  lat: 48.3208,
  lng: 18.0923,
  speed_kmh: 0,
  heading: 0,
  moving: false,
  locked: true,
  alarm: false,
  engine_running: false,
  ignition: false,
  engine_temp: null,
  cabin_temp: 18,
  outside_temp: -3,
  voltage: 12.6,
  fuel_pct: null,
  mileage_km: null,
  gsm_level: 3,
  online: true,
  updated: 1000,
  age_s: 30,
  source: 'Pandora Online',
  ...over,
});

describe('buildPandoraGeoJSON', () => {
  it('returns null without vehicles', () => {
    expect(buildPandoraGeoJSON(undefined)).toBeNull();
    expect(buildPandoraGeoJSON([])).toBeNull();
  });

  it('places each car with its name and alarm flag', () => {
    const fc = buildPandoraGeoJSON([car({}), car({ id: 'pandora-2', alarm: true }), car({ id: 'x', lng: Number.NaN })]);
    expect(fc?.features).toHaveLength(2);
    expect(fc!.features[0].properties).toMatchObject({ type: 'pandora_vehicle', name: 'Octavia', alarm: 0 });
    expect(fc!.features[1].properties).toMatchObject({ alarm: 1 });
    expect(fc!.features[0].geometry).toEqual({ type: 'Point', coordinates: [18.0923, 48.3208] });
  });
});

describe('availabilityColor', () => {
  it('is red when nothing is free, amber when under half, green otherwise', () => {
    expect(availabilityColor(0, 4)).toBe('#f87171');
    expect(availabilityColor(1, 4)).toBe('#fbbf24');
    expect(availabilityColor(3, 4)).toBe('#34d399');
    expect(availabilityColor(0, 0)).toBe('#94a3b8');
  });
});
