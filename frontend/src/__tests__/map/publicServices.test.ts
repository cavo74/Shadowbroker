import { describe, expect, it } from 'vitest';
import { buildPublicServicesGeoJSON, publicServiceIcon } from '@/components/map/geoJSONBuilders';
import { countryName, flagEmoji, phoneLinks } from '@/components/PublicServiceDetails';
import type { PublicService } from '@/types/dashboard';

const ps = (over: Partial<PublicService>): PublicService => ({
  id: 'osm-node-1', kind: 'fire', subtype: 'professional', name: 'X', operator: '', lat: 48, lng: 17,
  address: '', phone: '', email: '', website: '', opening_hours: '', source: 'OpenStreetMap', ...over,
});

describe('public services layer', () => {
  it('picks icons and hides minor places until zoomed in', () => {
    expect(publicServiceIcon(ps({}))).toMatchObject({ icon: 'svgFireStation', minor: false });
    expect(publicServiceIcon(ps({ subtype: 'volunteer' }))).toMatchObject({ icon: 'svgFireVolunteer', minor: true });
    expect(publicServiceIcon(ps({ kind: 'hospital', subtype: 'hospital', emergency: true })).icon).toBe('svgHospitalEr');
    expect(publicServiceIcon(ps({ kind: 'pharmacy', subtype: 'pharmacy' })).minor).toBe(true);
    expect(publicServiceIcon(ps({ kind: 'embassy', subtype: 'embassy' })).icon).toBe('svgEmbassy');
  });

  it('merges the enabled lists into one collection', () => {
    const fc = buildPublicServicesGeoJSON([ps({})], undefined, [ps({ id: 'p', kind: 'pharmacy' }), ps({ id: 'bad', lat: NaN })]);
    expect(fc?.features.map((f) => [f.properties.id, f.properties.type])).toEqual([['osm-node-1', 'public_service'], ['p', 'public_service']]);
    expect(buildPublicServicesGeoJSON(undefined, [])).toBeNull();
  });

  it('formats embassy country and phone links', () => {
    expect(flagEmoji('at')).toBe('🇦🇹');
    expect(flagEmoji('')).toBe('');
    expect(countryName('NO')).toBe('Nórsko');
    expect(phoneLinks('+421 2 5910 0111; +421 905 123 456')).toEqual([
      { label: '+421 2 5910 0111', href: 'tel:+421259100111' },
      { label: '+421 905 123 456', href: 'tel:+421905123456' },
    ]);
  });
});
