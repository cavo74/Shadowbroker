'use client';

// Next timetable departures at a bus/tram stop (backend GTFS feeds) and the lines stopping there (OSM).
import React, { useEffect, useState } from 'react';
import { useTx } from '@/i18n';
import { API_BASE } from '@/lib/api';
import { transitColor } from '@/components/map/geoJSONBuilders';
import StopTimetable from '@/components/StopTimetable';

type Departure = { time: string; in_min: number; line: string; kind: string; headsign: string; operator: string };
export type StopLine = { ref: string; mode: string; network: string; colour: string; to: string[]; route_ids: number[] };

/** Lines (OpenStreetMap) stopping here; clicking one asks the map to draw its route. */
function StopLines({ lat, lng, onShowRoute }: {
  lat: number;
  lng: number;
  onShowRoute?: (line: StopLine | null) => void;
}) {
  const tx = useTx();
  const [lines, setLines] = useState<StopLine[] | null>(null);
  const [active, setActive] = useState('');

  useEffect(() => {
    let alive = true;
    setLines(null);
    setActive('');
    const q = new URLSearchParams({ lat: lat.toFixed(6), lng: lng.toFixed(6) });
    fetch(`${API_BASE}/api/transit/lines?${q}`, { cache: 'no-store' })
      .then((r) => (r.ok ? r.json() : { lines: [] }))
      .then((j: { lines?: StopLine[] }) => alive && setLines(j.lines || []))
      .catch(() => alive && setLines([]));
    return () => {
      alive = false;
    };
  }, [lat, lng]);

  if (!lines?.length) return null;
  const network = lines[0].network;
  return (
    <div className="mt-1 border-t border-gray-700/50 pt-1">
      <div className="text-[10px] text-[var(--text-muted)] mb-0.5">
        {tx('Lines stopping here')}{network ? ` · ${network}` : ''}
      </div>
      <div className="space-y-0.5 max-h-40 overflow-y-auto">
        {lines.map((l) => {
          const key = `${l.network}-${l.mode}-${l.ref}`;
          const on = active === key;
          return (
            <button
              key={key}
              type="button"
              onClick={() => {
                setActive(on ? '' : key);
                onShowRoute?.(on ? null : l);
              }}
              className={`flex gap-1.5 items-baseline text-[11px] w-full text-left rounded px-0.5 ${on ? 'bg-white/10' : 'hover:bg-white/5'}`}
              title={tx('Show route on map')}
            >
              <span
                className="px-1 rounded text-white font-bold text-[10px] min-w-[1.6rem] text-center"
                style={{ background: transitColor(l.mode) }}
              >
                {l.ref}
              </span>
              <span className="text-[var(--text-secondary)] truncate">{l.to.length ? `→ ${l.to.join(', ')}` : ''}</span>
            </button>
          );
        })}
      </div>
      <div className="text-[10px] text-[var(--text-muted)]">{tx('Routes from OpenStreetMap; click a line to show its route.')}</div>
    </div>
  );
}

export default function StopDepartures({ lat, lng, name, onShowRoute }: {
  lat: number;
  lng: number;
  name: string;
  onShowRoute?: (line: StopLine | null) => void;
}) {
  return (
    <>
      <Departures lat={lat} lng={lng} name={name} />
      <StopTimetable lat={lat} lng={lng} name={name} />
      <StopLines lat={lat} lng={lng} onShowRoute={onShowRoute} />
    </>
  );
}

function Departures({ lat, lng, name }: { lat: number; lng: number; name: string }) {
  const tx = useTx();
  const [deps, setDeps] = useState<Departure[] | null | 'error'>(null);
  const [loading, setLoading] = useState(false);
  const [attempt, setAttempt] = useState(0);

  useEffect(() => {
    let alive = true;
    setDeps(null);
    const q = new URLSearchParams({ lat: lat.toFixed(6), lng: lng.toFixed(6), name });
    fetch(`${API_BASE}/api/transit/departures?${q}`, { cache: 'no-store' })
      .then((r) => (r.ok ? r.json() : Promise.reject(new Error(String(r.status)))))
      .then((j: { departures?: Departure[]; loading?: boolean }) => {
        if (!alive) return;
        setDeps(j.departures || []);
        setLoading(!!j.loading);
      })
      .catch(() => alive && setDeps('error'));
    return () => {
      alive = false;
    };
  }, [lat, lng, name, attempt]);

  // Timetables still loading on the server: ask again in a little while.
  useEffect(() => {
    if (!loading || attempt >= 8) return;
    const timer = setTimeout(() => setAttempt((a) => a + 1), 15000);
    return () => clearTimeout(timer);
  }, [loading, attempt]);

  if (deps === null) return <div className="map-popup-row text-[var(--text-muted)]">{tx('Loading departures…')}</div>;
  if (deps === 'error') return <div className="map-popup-row text-[var(--text-muted)]">{tx('Departures could not be loaded.')}</div>;
  if (!deps.length) {
    return (
      <div className="map-popup-row text-[10px] text-[var(--text-muted)]">
        {loading
          ? tx('Loading timetables on the server, departures will appear in a minute…')
          : tx('No timetable departures in the next 90 minutes (city timetables only for Bratislava, Prešov and Nitra).')}
      </div>
    );
  }
  return (
    <div className="mt-1 space-y-0.5">
      {deps.map((d) => (
        <div key={`${d.time}-${d.line}-${d.headsign}`} className="flex gap-1.5 items-baseline text-[11px]">
          <span className="font-mono text-white w-10">{d.time}</span>
          <span
            className="px-1 rounded text-white font-bold text-[10px] min-w-[1.6rem] text-center"
            style={{ background: transitColor(d.kind) }}
          >
            {d.line}
          </span>
          <span className="text-[var(--text-secondary)] truncate">{d.headsign}</span>
          <span className="ml-auto text-[var(--text-muted)] text-[10px]">{d.in_min === 0 ? tx('now') : `${d.in_min} min`}</span>
        </div>
      ))}
      <div className="text-[10px] text-[var(--text-muted)]">{tx('Timetable times, without delays.')}</div>
    </div>
  );
}
