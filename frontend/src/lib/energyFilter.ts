// Which fuel stations and EV chargers the map shows (per browser, kept in localStorage).
import { useSyncExternalStore } from 'react';
import type { EnergyStation } from '@/types/dashboard';

export const FUEL_OPTIONS = ['petrol', 'diesel', 'lpg', 'cng', 'adblue'] as const;
export const CONNECTOR_OPTIONS = ['ccs', 'type2', 'chademo', 'tesla'] as const;
export const POWER_OPTIONS = [0, 22, 50, 150] as const;

export type EnergyFilter = {
  fuels: string[];
  connectors: string[];
  minKw: number;
};

const KEY = 'sb.energyFilter.v1';
const DEFAULT: EnergyFilter = {
  fuels: [...FUEL_OPTIONS],
  connectors: [...CONNECTOR_OPTIONS],
  minKw: 0,
};

let current: EnergyFilter = load();
const listeners = new Set<() => void>();

function load(): EnergyFilter {
  try {
    const raw = typeof window !== 'undefined' ? window.localStorage.getItem(KEY) : null;
    if (!raw) return DEFAULT;
    const parsed = JSON.parse(raw);
    return {
      fuels: Array.isArray(parsed.fuels) ? parsed.fuels : DEFAULT.fuels,
      connectors: Array.isArray(parsed.connectors) ? parsed.connectors : DEFAULT.connectors,
      minKw: Number.isFinite(parsed.minKw) ? parsed.minKw : 0,
    };
  } catch {
    return DEFAULT;
  }
}

export function getEnergyFilter(): EnergyFilter {
  return current;
}

export function setEnergyFilter(next: EnergyFilter): void {
  current = next;
  try {
    window.localStorage.setItem(KEY, JSON.stringify(next));
  } catch {
    /* private mode: keep it for this tab only */
  }
  listeners.forEach((fn) => fn());
}

function subscribe(fn: () => void): () => void {
  listeners.add(fn);
  return () => listeners.delete(fn);
}

export function useEnergyFilter(): EnergyFilter {
  return useSyncExternalStore(subscribe, getEnergyFilter, () => DEFAULT);
}

export function stationMatches(st: EnergyStation, f: EnergyFilter): boolean {
  if (st.kind === 'ev') {
    if (f.minKw > 0 && (st.max_kw ?? 0) < f.minKw) return false;
    return Object.keys(st.sockets || {}).some((c) => f.connectors.includes(c));
  }
  return (st.fuels || []).some((fuel) => f.fuels.includes(fuel));
}

export function filterEnergyStations(
  stations: EnergyStation[] | undefined,
  f: EnergyFilter,
): EnergyStation[] | undefined {
  if (!stations) return stations;
  return stations.filter((st) => stationMatches(st, f));
}
