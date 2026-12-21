import { describe, expect, it } from 'vitest';

import { boundsQuery } from '@/components/map/hooks/useTomTomChargers';

describe('boundsQuery', () => {
  it('centres on the viewport and covers its corner', () => {
    const q = boundsQuery([18.02, 48.31, 18.06, 48.33]);
    expect(q.lat).toBeCloseTo(48.32, 5);
    expect(q.lng).toBeCloseTo(18.04, 5);
    expect(q.radius).toBeGreaterThan(1500);
    expect(q.radius).toBeLessThan(2000);
  });

  it('caps the radius at 10 km and floors it at 500 m', () => {
    expect(boundsQuery([17.0, 48.0, 18.0, 49.0]).radius).toBe(10_000);
    expect(boundsQuery([18.04, 48.32, 18.0401, 48.3201]).radius).toBe(500);
  });
});
