import { useEffect, useState } from 'react';
import { API_BASE } from '@/lib/api';
import type { CarHistory } from '@/types/dashboard';

/** The selected car's trips and events from Pandora's feed, refreshed every five minutes. */
export function useCarHistory(carId: string | null): CarHistory | null {
  const [history, setHistory] = useState<CarHistory | null>(null);

  useEffect(() => {
    setHistory(null);
    if (!carId) return;
    let alive = true;
    const load = () =>
      fetch(`${API_BASE}/api/app/cars/${encodeURIComponent(carId)}/history?days=30`, { cache: 'no-store' })
        .then((r) => (r.ok ? r.json() : null))
        .then((j: CarHistory | null) => {
          if (alive && j?.trips) setHistory(j);
        })
        .catch(() => undefined);
    load();
    const timer = setInterval(load, 300_000);
    return () => {
      alive = false;
      clearInterval(timer);
    };
  }, [carId]);

  return history;
}
