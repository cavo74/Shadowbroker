'use client';

// Live availability of one EV charger, fetched when its popup opens (TomTom via the backend).
import React, { useEffect, useState } from 'react';
import { useTx } from '@/i18n';
import { API_BASE } from '@/lib/api';

type Connector = {
  type: string;
  group: string;
  total: number;
  available: number;
  occupied: number;
  reserved: number;
  out_of_service: number;
  unknown: number;
  power_kw: number[];
};

type Availability = {
  status: 'ok' | 'no_data' | 'not_found' | 'no_key' | 'error';
  name?: string;
  operator?: string;
  distance_m?: number;
  connectors?: Connector[];
  available?: number;
  total?: number;
  checked_at?: number;
};

const GROUP_LABELS: Record<string, string> = {
  ccs: 'CCS',
  type2: 'Type 2',
  type1: 'Type 1',
  chademo: 'CHAdeMO',
  tesla: 'Tesla',
  schuko: 'Schuko',
  cee: 'CEE',
};

export function availabilityColor(available: number, total: number): string {
  if (total <= 0) return '#94a3b8';
  if (available === 0) return '#f87171';
  return available / total < 0.5 ? '#fbbf24' : '#34d399';
}

export default function EvAvailability({ lat, lng, operator = '' }: { lat: number; lng: number; operator?: string }) {
  const tx = useTx();
  const [state, setState] = useState<Availability | 'loading'>('loading');

  useEffect(() => {
    let alive = true;
    setState('loading');
    const q = new URLSearchParams({ lat: lat.toFixed(6), lng: lng.toFixed(6), operator });
    fetch(`${API_BASE}/api/energy/availability?${q}`, { cache: 'no-store' })
      .then((r) => (r.ok ? r.json() : { status: 'error' }))
      .then((j: Availability) => alive && setState(j))
      .catch(() => alive && setState({ status: 'error' }));
    return () => {
      alive = false;
    };
  }, [lat, lng, operator]);

  const mapsLink = (
    <a
      href={`https://www.google.com/maps/search/?api=1&query=${lat},${lng}`}
      target="_blank"
      rel="noopener noreferrer"
      className="text-cyan-400 hover:text-cyan-300 underline"
    >
      {tx('Google Maps')}
    </a>
  );

  if (state === 'loading') {
    return <div className="map-popup-row text-[var(--text-muted)]">{tx('Checking availability…')}</div>;
  }
  if (state.status !== 'ok' || !state.connectors?.length) {
    const reason =
      state.status === 'no_key'
        ? tx('Live availability is not set up (TomTom key missing).')
        : state.status === 'error'
          ? tx('Availability could not be loaded.')
          : tx('The operator does not share live status for this charger.');
    return (
      <div className="map-popup-row text-[10px] text-[var(--text-muted)]">
        {reason} {tx('Try')} {mapsLink}.
      </div>
    );
  }
  const available = state.available ?? 0;
  const total = state.total ?? 0;
  const checked = state.checked_at
    ? new Date(state.checked_at * 1000).toLocaleTimeString('sk-SK', { hour: '2-digit', minute: '2-digit' })
    : '';
  return (
    <div className="mt-1 border-t border-gray-700/50 pt-1">
      <div className="map-popup-row">
        {tx('Free now:')}{' '}
        <span className="font-bold" style={{ color: availabilityColor(available, total) }}>
          {available} / {total}
        </span>
      </div>
      {state.connectors.map((c) => {
        const broken = c.out_of_service ? ` · ${c.out_of_service} ${tx('out of order')}` : '';
        const unknown = c.unknown ? ` · ${c.unknown} ${tx('unknown')}` : '';
        const power = c.power_kw.length ? ` · ${c.power_kw.map((p) => Math.round(p)).join('/')} kW` : '';
        return (
          <div key={c.type} className="text-[10px] text-[var(--text-secondary)]">
            {GROUP_LABELS[c.group] || c.type}:{' '}
            <span style={{ color: availabilityColor(c.available, c.total) }}>
              {c.available}/{c.total} {tx('free')}
            </span>
            {power}
            {broken}
            {unknown}
          </div>
        );
      })}
      <div className="text-[10px] text-[var(--text-muted)]">
        TomTom{state.distance_m != null && state.distance_m > 40 ? ` (${state.name || tx('charger')} ${state.distance_m} m)` : ''}
        {checked ? ` · ${checked}` : ''}
      </div>
    </div>
  );
}
