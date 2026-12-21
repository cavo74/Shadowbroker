import { describe, expect, it } from 'vitest';
import { buildParcelLockersGeoJSON } from '@/components/map/geoJSONBuilders';
import { PARCEL_LOCKER_ICONS } from '@/components/map/icons/AircraftIcons';
import { filterParcelLockers, PARCEL_CARRIERS } from '@/lib/parcelLockerFilter';
import type { ParcelLocker } from '@/types/dashboard';

const box = (id: string, carrier: string, active = true): ParcelLocker => ({
  id, kind: 'parcel_locker', carrier, network: '', name: id, lat: 48.3, lng: 18.1,
  address: '', opening_hours: '24/7', active, source: 'test',
});
const lockers = [box('z1', 'packeta'), box('s1', 'sps', false), box('g1', 'gls'), box('x1', 'tamburi')];

describe('parcel lockers layer', () => {
  it('picks an icon per carrier, grey when out of service, and every icon exists', () => {
    const fc = buildParcelLockersGeoJSON(lockers);
    const icons = fc!.features.map((f) => f.properties.icon);
    expect(icons).toEqual([
      'svgParcelLocker_packeta', 'svgParcelLocker_inactive', 'svgParcelLocker_gls', 'svgParcelLocker_other',
    ]);
    icons.forEach((name) => expect(PARCEL_LOCKER_ICONS[name]).toBeTruthy());
    expect(fc!.features[1].properties.rank).toBeGreaterThan(fc!.features[0].properties.rank);
  });

  it('filters by carrier, unknown networks count as "other"', () => {
    const ids = (l?: ParcelLocker[]) => (l || []).map((b) => b.id);
    expect(ids(filterParcelLockers(lockers, [...PARCEL_CARRIERS]))).toEqual(['z1', 's1', 'g1', 'x1']);
    expect(ids(filterParcelLockers(lockers, ['packeta', 'sps']))).toEqual(['z1', 's1']);
    expect(ids(filterParcelLockers(lockers, ['other']))).toEqual(['x1']);
    expect(buildParcelLockersGeoJSON([])).toBeNull();
  });
});
