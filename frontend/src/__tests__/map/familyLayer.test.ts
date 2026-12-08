import { describe, expect, it } from 'vitest';
import { buildFamilyGeoJSON, FAMILY_STALE_S } from '@/components/map/geoJSONBuilders';
import type { FamilyMember } from '@/types/dashboard';

const member = (over: Partial<FamilyMember>): FamilyMember => ({
  id: 'family-anna', user: 'anna', name: 'Anna', tid: 'AN', color: '#22d3ee', lat: 48.31, lng: 18.08,
  acc_m: 10, speed_kmh: 0, heading: null, battery: 80, charging: false, zone: 'Domov', left_zone: null,
  since: 1000, updated: 10_000, updated_local: '', age_s: 0, ...over,
});

describe('buildFamilyGeoJSON', () => {
  it('returns null without members', () => {
    expect(buildFamilyGeoJSON(undefined)).toBeNull();
    expect(buildFamilyGeoJSON([])).toBeNull();
  });

  it('marks stale members and guards the colour', () => {
    const fc = buildFamilyGeoJSON(
      [member({}), member({ id: 'family-ben', tid: 'BE', updated: 10_000 - FAMILY_STALE_S - 1, color: 'red;x' })],
      10_000,
    )!;
    expect(fc.features.map((f) => f.properties)).toEqual([
      { id: 'family-anna', type: 'family_member', name: 'Anna', tid: 'AN', color: '#22d3ee', stale: 0 },
      { id: 'family-ben', type: 'family_member', name: 'Anna', tid: 'BE', color: '#22d3ee', stale: 1 },
    ]);
  });
});
