// Which kinds of road stops (rest areas, WC, truck parking, emergency bays) the map shows,
// per browser, kept in localStorage.
import { useSyncExternalStore } from 'react';
import type { RoadStop } from '@/types/dashboard';

export const ROAD_STOP_KINDS = ['rest_area', 'services', 'toilets', 'truck_parking', 'emergency_bay'] as const;

const KEY = 'sb.roadStopKinds.v1';
const DEFAULT: string[] = [...ROAD_STOP_KINDS];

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

export function getRoadStopKinds(): string[] {
  return current;
}

export function setRoadStopKinds(next: string[]): void {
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

export function useRoadStopKinds(): string[] {
  return useSyncExternalStore(subscribe, getRoadStopKinds, () => DEFAULT);
}

export function filterRoadStops(stops: RoadStop[] | undefined, kinds: string[]): RoadStop[] | undefined {
  if (!stops || kinds.length === ROAD_STOP_KINDS.length) return stops;
  const on = new Set(kinds);
  return stops.filter((s) => on.has(s.kind));
}
