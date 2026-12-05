// EV chargers TomTom knows but OpenStreetMap lacks, fetched for the zoomed-in viewport.
import { useEffect, useRef, useState } from 'react';
import { API_BASE } from '@/lib/api';
import type { EnergyStation } from '@/types/dashboard';

export const TOMTOM_MIN_ZOOM = 12;
const MAX_KEPT = 1500;

/** Centre and radius (m, capped at 10 km) that cover [west, south, east, north]. */
export function boundsQuery(b: [number, number, number, number]): { lat: number; lng: number; radius: number } {
  const [w, s, e, n] = b;
  const lat = (s + n) / 2;
  const lng = (w + e) / 2;
  const dy = ((n - s) / 2) * 111_320;
  const dx = ((e - w) / 2) * 111_320 * Math.cos((lat * Math.PI) / 180);
  return { lat, lng, radius: Math.min(10_000, Math.max(500, Math.round(Math.hypot(dx, dy)))) };
}

export function useTomTomChargers(
  enabled: boolean,
  zoom: number,
  bounds: [number, number, number, number],
): EnergyStation[] {
  const [stations, setStations] = useState<EnergyStation[]>([]);
  const seen = useRef(new Map<string, EnergyStation>());
  const fetched = useRef(new Set<string>());
  const active = enabled && zoom >= TOMTOM_MIN_ZOOM;
  const [w, s, e, n] = bounds;

  useEffect(() => {
    if (!active) return;
    const q = boundsQuery([w, s, e, n]);
    // Same cell and radius bucket the backend caches by.
    const cell = `${q.lat.toFixed(2)},${q.lng.toFixed(2)},${Math.ceil(q.radius / 1000)}`;
    if (fetched.current.has(cell)) return;
    const timer = setTimeout(() => {
      fetched.current.add(cell);
      const params = new URLSearchParams({ lat: q.lat.toFixed(5), lng: q.lng.toFixed(5), radius: String(q.radius) });
      fetch(`${API_BASE}/api/energy/tomtom-chargers?${params}`, { cache: 'no-store' })
        .then((r) => (r.ok ? r.json() : null))
        .then((j: { stations?: EnergyStation[] } | null) => {
          if (!j?.stations?.length) return;
          for (const st of j.stations) seen.current.set(st.id, st);
          if (seen.current.size > MAX_KEPT) {
            const drop = seen.current.size - MAX_KEPT;
            Array.from(seen.current.keys()).slice(0, drop).forEach((k) => seen.current.delete(k));
          }
          setStations(Array.from(seen.current.values()));
        })
        .catch(() => fetched.current.delete(cell));
    }, 700);
    return () => clearTimeout(timer);
  }, [active, w, s, e, n]);

  return enabled ? stations : [];
}
