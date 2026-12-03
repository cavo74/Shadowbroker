'use client';

// Full timetable of a stop (backend GTFS feeds) in a modal: the next hours or today's whole day.
import React, { useEffect, useMemo, useRef, useState } from 'react';
import { createPortal } from 'react-dom';
import { useTx } from '@/i18n';
import { API_BASE } from '@/lib/api';
import { transitColor } from '@/components/map/geoJSONBuilders';

export type TimetableDeparture = {
  time: string;
  in_min: number;
  past?: boolean;
  line: string;
  kind: string;
  headsign: string;
  operator: string;
};
type Range = '3h' | 'day';

/** Lines in natural order (2 before 10, numbers before letters). */
export function sortLines(lines: string[]): string[] {
  return [...new Set(lines)].sort((a, b) => a.localeCompare(b, 'sk', { numeric: true }));
}

function TimetableModal({ lat, lng, name, onClose }: { lat: number; lng: number; name: string; onClose: () => void }) {
  const tx = useTx();
  const [range, setRange] = useState<Range>('3h');
  const [deps, setDeps] = useState<TimetableDeparture[] | null>(null);
  const [error, setError] = useState('');
  const [line, setLine] = useState('');
  const nowRow = useRef<HTMLTableRowElement | null>(null);

  useEffect(() => {
    let alive = true;
    setDeps(null);
    setError('');
    const q = new URLSearchParams({
      lat: lat.toFixed(6), lng: lng.toFixed(6), name,
      window: range === '3h' ? '180' : '90', day: range === 'day' ? 'true' : 'false', limit: '3000',
    });
    fetch(`${API_BASE}/api/transit/departures?${q}`, { cache: 'no-store' })
      .then((r) => (r.ok ? r.json() : Promise.reject(new Error(`HTTP ${r.status}`))))
      .then((j: { departures?: TimetableDeparture[] }) => alive && setDeps(j.departures || []))
      .catch((e: Error) => alive && setError(e.message));
    return () => {
      alive = false;
    };
  }, [lat, lng, name, range]);

  useEffect(() => {
    const onKey = (e: KeyboardEvent) => e.key === 'Escape' && onClose();
    window.addEventListener('keydown', onKey);
    return () => window.removeEventListener('keydown', onKey);
  }, [onClose]);

  const lines = useMemo(() => sortLines((deps || []).map((d) => d.line)), [deps]);
  const shown = useMemo(() => (deps || []).filter((d) => !line || d.line === line), [deps, line]);
  const firstUpcoming = shown.findIndex((d) => !d.past);

  useEffect(() => {
    if (range === 'day') nowRow.current?.scrollIntoView({ block: 'center' });
  }, [range, shown.length]);

  return createPortal(
    <div className="fixed inset-0 z-[10000] flex items-center justify-center bg-black/60 p-4" onClick={onClose}>
      <div
        role="dialog"
        aria-label={`${name} – ${tx('Timetable')}`}
        className="w-full max-w-2xl max-h-[85vh] flex flex-col rounded-lg border border-cyan-800/60 bg-[#0b1220] text-[var(--text-primary)] shadow-2xl"
        onClick={(e) => e.stopPropagation()}
      >
        <div className="flex items-center justify-between px-4 py-2 border-b border-gray-800">
          <div>
            <div className="text-sm font-bold text-cyan-300">{name || tx('Stop')}</div>
            <div className="text-[10px] text-[var(--text-muted)]">{tx('Timetable')} · {tx('timetable times, not live')}</div>
          </div>
          <button type="button" onClick={onClose} className="text-[var(--text-secondary)] hover:text-white text-lg px-2">✕</button>
        </div>
        <div className="flex flex-wrap items-center gap-3 px-4 pt-2 text-sm">
          {(['3h', 'day'] as const).map((r) => (
            <button key={r} type="button" onClick={() => setRange(r)}
              className={range === r ? 'text-cyan-300 font-bold border-b-2 border-cyan-400 pb-1' : 'text-cyan-600 hover:text-cyan-300 pb-1'}>
              {r === '3h' ? tx('Next 3 hours') : tx('Whole day')}
            </button>
          ))}
        </div>
        {lines.length > 1 && (
          <div className="flex flex-wrap gap-1 px-4 pt-2">
            <button type="button" onClick={() => setLine('')}
              className={`text-[11px] px-1.5 rounded border ${!line ? 'border-cyan-400 text-cyan-200' : 'border-gray-700 text-[var(--text-secondary)]'}`}>
              {tx('All lines')}
            </button>
            {lines.map((l) => {
              const kind = deps?.find((d) => d.line === l)?.kind || 'bus';
              return (
                <button key={l} type="button" onClick={() => setLine(line === l ? '' : l)}
                  className={`text-[11px] px-1.5 rounded font-bold text-white ${line === l ? 'ring-2 ring-white' : 'opacity-80 hover:opacity-100'}`}
                  style={{ background: transitColor(kind) }}>
                  {l}
                </button>
              );
            })}
          </div>
        )}
        <div className="flex-1 overflow-y-auto mt-2">
          {error ? (
            <div className="p-4 text-sm text-red-400">{error}</div>
          ) : !deps ? (
            <div className="p-4 text-sm text-[var(--text-muted)]">{tx('Loading…')}</div>
          ) : !shown.length ? (
            <div className="p-4 text-sm text-[var(--text-muted)]">{tx('No departures')}</div>
          ) : (
            <table className="w-full text-xs">
              <thead className="sticky top-0 bg-[#0b1220] text-[var(--text-muted)] text-[10px] uppercase tracking-wide">
                <tr className="text-left">
                  <th className="py-1.5 px-2">{tx('Time')}</th>
                  <th className="py-1.5 px-2">{tx('Line')}</th>
                  <th className="py-1.5 px-2">{tx('Direction')}</th>
                  <th className="py-1.5 px-2">{tx('Operator')}</th>
                </tr>
              </thead>
              <tbody>
                {shown.map((d, i) => (
                  <tr key={`${d.time}-${d.line}-${d.headsign}-${i}`} ref={i === firstUpcoming ? nowRow : undefined}
                    className={`border-t border-gray-800 ${d.past ? 'opacity-40' : 'hover:bg-white/5'} ${i === firstUpcoming && range === 'day' ? 'border-t-2 border-t-cyan-500' : ''}`}>
                    <td className="py-1 px-2 font-mono text-white">
                      {d.time}
                      {!d.past && d.in_min <= 60 && <span className="text-[var(--text-muted)]"> · {d.in_min} min</span>}
                    </td>
                    <td className="py-1 px-2">
                      <span className="px-1 rounded text-white font-bold text-[10px]" style={{ background: transitColor(d.kind) }}>{d.line}</span>
                    </td>
                    <td className="py-1 px-2 text-white">{d.headsign}</td>
                    <td className="py-1 px-2 text-[var(--text-muted)]">{d.operator}</td>
                  </tr>
                ))}
              </tbody>
            </table>
          )}
        </div>
      </div>
    </div>,
    document.body,
  );
}

/** Button for the stop popup; opens the stop's timetable in a modal. */
export default function StopTimetable({ lat, lng, name }: { lat: number; lng: number; name: string }) {
  const tx = useTx();
  const [open, setOpen] = useState(false);
  return (
    <div className="map-popup-row">
      <button type="button" onClick={() => setOpen(true)} className="text-cyan-400 hover:text-cyan-300 underline">
        🕒 {tx('Timetable')}
      </button>
      {open && <TimetableModal lat={lat} lng={lng} name={name} onClose={() => setOpen(false)} />}
    </div>
  );
}
