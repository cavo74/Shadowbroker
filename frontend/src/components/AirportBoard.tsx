'use client';

// Departure and arrival board of an airport (AeroDataBox via the backend). The airport popup
// shows a button; the board opens in a modal so the whole table fits.
import React, { useCallback, useEffect, useState } from 'react';
import { createPortal } from 'react-dom';
import { useTx } from '@/i18n';
import { API_BASE } from '@/lib/api';

export type BoardFlight = {
  flight: string | null;
  airline: string | null;
  place: string | null;
  airport_code: string | null;
  scheduled: string | null;
  expected: string | null;
  delay_min: number | null;
  status: string | null;
  terminal: string | null;
  gate: string | null;
  aircraft: string | null;
  registration?: string | null;
};
type Summary = { flights: number; canceled: number; late_15_plus: number; avg_delay_min_now: number | null };
type Board = {
  departures: BoardFlight[];
  arrivals: BoardFlight[];
  departures_summary: Summary;
  arrivals_summary: Summary;
  fetched_at: number;
  source: string;
};
type Direction = 'departures' | 'arrivals';

/** AeroDataBox status codes as English phrases for translation ("Expected" means on schedule). */
const STATUS_LABELS: Record<string, string> = {
  Expected: 'on schedule', EnRoute: 'en route', CheckIn: 'check-in', GateClosed: 'gate closed',
  CanceledUncertain: 'maybe cancelled', Unknown: 'unknown',
};
export const statusLabel = (status: string | null) => (status ? STATUS_LABELS[status] ?? status : '');

const isCancelled = (f: Pick<BoardFlight, 'status'>) => /^cancel/i.test(f.status || '');

/** Colour for a delay: green on time or early, amber a little late, red 15+ minutes or cancelled. */
export function delayClass(f: Pick<BoardFlight, 'delay_min' | 'status'>): string {
  if (isCancelled(f)) return 'text-red-400';
  if (f.delay_min == null) return 'text-[var(--text-secondary)]';
  if (f.delay_min >= 15) return 'text-red-400';
  if (f.delay_min >= 5) return 'text-amber-300';
  return 'text-emerald-300';
}

function BoardTable({ flights, direction, tx }: { flights: BoardFlight[]; direction: Direction; tx: (s: string) => string }) {
  if (!flights.length) return <div className="p-4 text-sm text-[var(--text-muted)]">{tx('No flights')}</div>;
  return (
    <table className="w-full text-xs">
      <thead className="sticky top-0 bg-[#0b1220] text-[var(--text-muted)] text-[10px] uppercase tracking-wide">
        <tr className="text-left">
          <th className="py-1.5 px-2">{tx('Scheduled')}</th>
          <th className="py-1.5 px-2">{tx('Actual / estimate')}</th>
          <th className="py-1.5 px-2">{tx('Flight')}</th>
          <th className="py-1.5 px-2">{direction === 'departures' ? tx('To') : tx('From')}</th>
          <th className="py-1.5 px-2">{tx('Airline')}</th>
          <th className="py-1.5 px-2">{tx('Terminal / gate')}</th>
          <th className="py-1.5 px-2">{tx('Status')}</th>
          <th className="py-1.5 px-2">{tx('Aircraft')}</th>
        </tr>
      </thead>
      <tbody>
        {flights.map((f, i) => (
          <tr key={`${f.flight}-${f.scheduled}-${i}`} className="border-t border-gray-800 hover:bg-white/5">
            <td className="py-1 px-2 text-white tabular-nums">{f.scheduled ?? '–'}</td>
            <td className={`py-1 px-2 tabular-nums ${delayClass(f)}`}>
              {isCancelled(f) ? '✕' : f.expected ?? ''}
              {f.delay_min != null && f.delay_min >= 5 && !isCancelled(f) ? ` (+${f.delay_min}′)` : ''}
            </td>
            <td className="py-1 px-2 text-cyan-300 whitespace-nowrap">{f.flight}</td>
            <td className="py-1 px-2 text-white">
              {f.place ?? '?'}
              {f.airport_code ? <span className="text-[var(--text-muted)]"> {f.airport_code}</span> : null}
            </td>
            <td className="py-1 px-2 text-[var(--text-secondary)]">{f.airline}</td>
            <td className="py-1 px-2 text-[var(--text-secondary)]">{[f.terminal, f.gate].filter(Boolean).join(' / ')}</td>
            <td className={`py-1 px-2 ${delayClass(f)}`}>{tx(statusLabel(f.status))}</td>
            <td className="py-1 px-2 text-[var(--text-muted)]" title={f.registration || ''}>{f.aircraft}</td>
          </tr>
        ))}
      </tbody>
    </table>
  );
}

function BoardModal({ icao, name, onClose }: { icao: string; name: string; onClose: () => void }) {
  const tx = useTx();
  const [board, setBoard] = useState<Board | null>(null);
  const [error, setError] = useState('');
  const [tab, setTab] = useState<Direction>('departures');

  const load = useCallback(() => {
    setError('');
    fetch(`${API_BASE}/api/airports/board?icao=${encodeURIComponent(icao)}&hours=10`, { cache: 'no-store' })
      .then(async (r) => {
        const j = await r.json().catch(() => ({}));
        if (!r.ok) throw new Error(j.detail || `HTTP ${r.status}`);
        setBoard(j as Board);
      })
      .catch((e: Error) => setError(e.message));
  }, [icao]);

  useEffect(load, [load]);
  useEffect(() => {
    const onKey = (e: KeyboardEvent) => e.key === 'Escape' && onClose();
    window.addEventListener('keydown', onKey);
    return () => window.removeEventListener('keydown', onKey);
  }, [onClose]);

  const summary = board?.[`${tab}_summary`];
  return createPortal(
    <div className="fixed inset-0 z-[10000] flex items-center justify-center bg-black/60 p-4" onClick={onClose}>
      <div
        role="dialog"
        aria-label={`${name} – ${tx('Departures and arrivals')}`}
        className="w-full max-w-4xl max-h-[85vh] flex flex-col rounded-lg border border-cyan-800/60 bg-[#0b1220] text-[var(--text-primary)] shadow-2xl"
        onClick={(e) => e.stopPropagation()}
      >
        <div className="flex items-center justify-between px-4 py-2 border-b border-gray-800">
          <div>
            <div className="text-sm font-bold text-cyan-300">{name}</div>
            <div className="text-[10px] text-[var(--text-muted)]">{icao} · {tx('from 90 minutes ago, next 10 hours')}</div>
          </div>
          <button type="button" onClick={onClose} className="text-[var(--text-secondary)] hover:text-white text-lg px-2">✕</button>
        </div>
        <div className="flex items-center gap-4 px-4 pt-2 text-sm">
          {(['departures', 'arrivals'] as const).map((d) => (
            <button key={d} type="button" onClick={() => setTab(d)}
              className={tab === d ? 'text-cyan-300 font-bold border-b-2 border-cyan-400 pb-1' : 'text-cyan-600 hover:text-cyan-300 pb-1'}>
              {d === 'departures' ? tx('Departures') : tx('Arrivals')}{board ? ` (${board[d].length})` : ''}
            </button>
          ))}
          {summary && (
            <div className="ml-auto text-[11px] text-[var(--text-secondary)]">
              {summary.avg_delay_min_now != null && `${tx('Average delay now:')} ${summary.avg_delay_min_now} min`}
              {summary.late_15_plus > 0 && ` · ${tx('late 15+ min:')} ${summary.late_15_plus}`}
              {summary.canceled > 0 && ` · ${tx('cancelled:')} ${summary.canceled}`}
            </div>
          )}
        </div>
        <div className="flex-1 overflow-y-auto mt-1">
          {error ? (
            <div className="p-4 text-sm text-red-400">{error}</div>
          ) : !board ? (
            <div className="p-4 text-sm text-[var(--text-muted)]">{tx('Loading…')}</div>
          ) : (
            <BoardTable flights={board[tab]} direction={tab} tx={tx} />
          )}
        </div>
        <div className="px-4 py-1.5 border-t border-gray-800 text-[10px] text-[var(--text-muted)]">
          {tx('Data:')} AeroDataBox
          {board && ` · ${tx('updated')} ${new Date(board.fetched_at * 1000).toLocaleTimeString('sk-SK', { hour: '2-digit', minute: '2-digit' })}`}
          {' · '}{tx('refreshed at most every 15 minutes')}
        </div>
      </div>
    </div>,
    document.body,
  );
}

/** Button for the airport popup; opens the board in a modal. */
export default function AirportBoard({ icao, name }: { icao: string; name: string }) {
  const tx = useTx();
  const [open, setOpen] = useState(false);
  return (
    <div className="map-popup-row">
      <button type="button" onClick={() => setOpen(true)} className="text-cyan-400 hover:text-cyan-300 underline">
        ✈ {tx('Departures and arrivals')}
      </button>
      {open && <BoardModal icao={icao} name={name} onClose={() => setOpen(false)} />}
    </div>
  );
}
