import { describe, expect, it } from 'vitest';

import { snapBounds } from '@/components/map/hooks/useBusStops';

describe('snapBounds', () => {
  it('snaps outwards so small pans reuse the same box', () => {
    expect(snapBounds([18.031, 48.301, 18.079, 48.329], 0.02)).toEqual([18.02, 48.3, 18.08, 48.34]);
    expect(snapBounds([18.032, 48.302, 18.078, 48.328], 0.02)).toEqual([18.02, 48.3, 18.08, 48.34]);
  });
});
