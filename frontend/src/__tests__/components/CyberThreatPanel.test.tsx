import React from 'react';
import { act, cleanup, render, screen } from '@testing-library/react';
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';

import CyberThreatPanel from '@/components/CyberThreatPanel';

vi.mock('@/i18n', () => ({
  useTranslation: () => ({ t: () => 'Cyber Threats' }),
  useTx: () => (text: string) => text,
}));

const KEV = {
  id: 'CVE-2026-1',
  name: 'GeoServer XML Injection',
  vendor: 'OSGeo',
  product: 'GeoServer',
  severity: 'CRITICAL',
  date: '2026-11-27',
  due: '2026-11-30',
  source: 'CISA KEV',
};

function jsonResponse(body: unknown) {
  return Promise.resolve({ ok: true, json: () => Promise.resolve(body) } as Response);
}

async function flush() {
  await act(async () => {
    await Promise.resolve();
    await Promise.resolve();
  });
}

describe('CyberThreatPanel', () => {
  beforeEach(() => {
    vi.useFakeTimers();
  });

  afterEach(() => {
    cleanup();
    vi.unstubAllGlobals();
    vi.useRealTimers();
  });

  it('retries soon while the backend has not fetched the CISA feed yet', async () => {
    const fetchMock = vi
      .fn()
      // Layer just enabled: backend cache still empty (no timestamp).
      .mockImplementationOnce(() => jsonResponse({ threats: [], stats: {} }))
      .mockImplementation(() =>
        jsonResponse({ threats: [KEV], stats: { threat_level: 'HIGH' }, timestamp: '2026-11-29T15:00:00Z' }),
      );
    vi.stubGlobal('fetch', fetchMock);

    render(<CyberThreatPanel layerEnabled />);
    await flush();
    expect(fetchMock).toHaveBeenCalledTimes(1);
    expect(screen.queryByText('1 ACTIVE')).toBeNull();

    await act(async () => {
      vi.advanceTimersByTime(10_000);
    });
    await flush();
    expect(fetchMock).toHaveBeenCalledTimes(2);
    expect(screen.getByText('1 ACTIVE')).toBeTruthy();

    // Once the feed has been fetched, only the regular 5-minute poll remains.
    await act(async () => {
      vi.advanceTimersByTime(60_000);
    });
    expect(fetchMock).toHaveBeenCalledTimes(2);
  });

  it('does not retry an empty but fetched feed', async () => {
    const fetchMock = vi.fn(() => jsonResponse({ threats: [], stats: {}, timestamp: '2026-11-29T15:00:00Z' }));
    vi.stubGlobal('fetch', fetchMock);

    render(<CyberThreatPanel layerEnabled />);
    await flush();
    await act(async () => {
      vi.advanceTimersByTime(60_000);
    });
    expect(fetchMock).toHaveBeenCalledTimes(1);
  });
});
