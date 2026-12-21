// Which parcel locker networks the map shows (per browser, kept in localStorage).
import { useSyncExternalStore } from 'react';
import type { ParcelLocker } from '@/types/dashboard';

export const PARCEL_CARRIERS = ['packeta', 'sps', 'gls', 'alza', 'posta', 'dpd', 'other'] as const;

export const PARCEL_CARRIER_LABELS: Record<string, string> = {
  packeta: 'Packeta Z-BOX',
  sps: 'SPS balíkovo',
  gls: 'GLS',
  alza: 'AlzaBox',
  posta: 'Pošta BalíkoBOX',
  dpd: 'DPD',
  other: '',
};

const KEY = 'sb.parcelLockerCarriers.v1';
const DEFAULT: string[] = [...PARCEL_CARRIERS];

let current: string[] = load();
const listeners = new Set<() => void>();

function load(): string[] {
  try {
    const raw = typeof window !== 'undefined' ? window.localStorage.getItem(KEY) : null;
    const parsed = raw ? JSON.parse(raw) : null;
    return Array.isArray(parsed) ? parsed.filter((c) => typeof c === 'string') : DEFAULT;
  } catch {
    return DEFAULT;
  }
}

export function getParcelCarriers(): string[] {
  return current;
}

export function setParcelCarriers(next: string[]): void {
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

export function useParcelCarriers(): string[] {
  return useSyncExternalStore(subscribe, getParcelCarriers, () => DEFAULT);
}

export function filterParcelLockers(
  lockers: ParcelLocker[] | undefined,
  carriers: string[],
): ParcelLocker[] | undefined {
  if (!lockers || carriers.length === PARCEL_CARRIERS.length) return lockers;
  const on = new Set(carriers);
  return lockers.filter((l) => on.has((PARCEL_CARRIERS as readonly string[]).includes(l.carrier) ? l.carrier : 'other'));
}
