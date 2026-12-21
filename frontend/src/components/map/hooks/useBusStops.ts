// Bus stations and stops (OpenStreetMap) for the visible map area, fetched as the map moves.
import { useEffect, useRef, useState } from 'react';
import { API_BASE } from '@/lib/api';

export const STATIONS_MIN_ZOOM = 9;
export const STOPS_MIN_ZOOM = 13;

export type StopPoint = { name: string; lat: number; lng: number };
export type BusStopsData = { stations: StopPoint[]; stops: StopPoint[] };

const EMPTY: BusStopsData = { stations: [], stops: [] };

/** Bounds snapped outwards to a grid so small pans reuse the last answer. */
export function snapBounds(b: [number, number, number, number], step: number): [number, number, number, number] {
  const [w, s, e, n] = b;
  const down = (x: number) => Math.floor(x / step) * step;
  const up = (x: number) => Math.ceil(x / step) * step;
  const r = (x: number) => Math.round(x * 1e4) / 1e4;
  return [r(down(w)), r(down(s)), r(up(e)), r(up(n))];
}

export function useBusStops(
  enabled: boolean,
  zoom: number,
  bounds: [number, number, number, number],
): BusStopsData {
  const [data, setData] = useState<BusStopsData>(EMPTY);
  const lastKey = useRef('');
  const active = enabled && zoom >= STATIONS_MIN_ZOOM;
  const withStops = zoom >= STOPS_MIN_ZOOM;
  const [w, s, e, n] = snapBounds(bounds, withStops ? 0.02 : 0.2);

  useEffect(() => {
    if (!active) return;
    // Clamp to Slovakia's box (the API rejects anything outside it).
    const box = { s: Math.max(47, s), w: Math.max(16, w), n: Math.min(50.5, n), e: Math.min(23.5, e) };
    if (box.s >= box.n || box.w >= box.e) return;
    const params = new URLSearchParams({
      s: String(box.s), w: String(box.w), n: String(box.n), e: String(box.e), stops: withStops ? '1' : '0',
    });
    const key = params.toString();
    if (key === lastKey.current) return;
    const timer = setTimeout(() => {
      lastKey.current = key;
      fetch(`${API_BASE}/api/transit/stops?${params}`, { cache: 'no-store' })
        .then((r) => (r.ok ? r.json() : null))
        .then((j: BusStopsData | null) => {
          if (j) setData({ stations: j.stations || [], stops: j.stops || [] });
        })
        .catch(() => {
          lastKey.current = '';
        });
    }, 400);
    return () => clearTimeout(timer);
  }, [active, withStops, w, s, e, n]);

  if (!active) return EMPTY;
  return withStops ? data : { stations: data.stations, stops: [] };
}
