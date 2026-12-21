'use client';

// Popup body of a gamma dose rate station (SHMÚ, BfS ODL, Safecast or Rosatom ASKRO).
import React from 'react';
import { useTx } from '@/i18n';
import type { RadiationStation } from '@/types/dashboard';
import { countryName, flagEmoji } from '@/components/PublicServiceDetails';

/** Marker colour by dose rate (µSv/h); outdoor background is roughly 0.05-0.3. */
/** Map icon colours by dose rate; the map layer picks `radiation-<name>` with the same thresholds. */
export const RADIATION_ICON_COLORS: ReadonlyArray<readonly [string, string]> = [
  ['normal', '#22c55e'],
  ['raised', '#facc15'],
  ['elevated', '#f97316'],
  ['high', '#ef4444'],
];

export function radiationColor(usvH: number): string {
  if (usvH >= 1) return RADIATION_ICON_COLORS[3][1];
  if (usvH >= 0.3) return RADIATION_ICON_COLORS[2][1];
  if (usvH >= 0.2) return RADIATION_ICON_COLORS[1][1];
  return RADIATION_ICON_COLORS[0][1];
}

/** Dose rate with a sensible unit: nSv/h below 1 µSv/h. */
export function formatDose(usvH: number): string {
  return usvH < 1 ? `${Math.round(usvH * 1000)} nSv/h` : `${usvH.toFixed(2)} µSv/h`;
}

export default function RadiationDetails({ s }: { s: RadiationStation }) {
  const tx = useTx();
  const levelLabel: Record<string, string> = {
    normal: tx('normal background'),
    elevated: tx('elevated'),
    high: tx('high'),
    very_high: tx('very high'),
  };
  const when = s.measured_at ? new Date(s.measured_at).toLocaleString('sk-SK', { day: 'numeric', month: 'numeric', hour: '2-digit', minute: '2-digit' }) : null;
  return (
    <>
      <div className="map-popup-subtitle text-[#8899aa] border-b border-gray-700/50 pb-1">
        {s.network}
        {s.country ? ` · ${flagEmoji(s.country)} ${countryName(s.country)}` : ''}
      </div>
      <div className="map-popup-row">
        {tx('Dose rate:')}{' '}
        <span className="font-bold" style={{ color: radiationColor(s.usv_h) }}>{formatDose(s.usv_h)}</span>
        <span className="text-[var(--text-secondary)]"> · {levelLabel[s.level] || s.level}</span>
      </div>
      {s.usual_usv_h != null && (
        <div className="map-popup-row">
          {tx('Usual here:')} <span className="text-white">{formatDose(s.usual_usv_h)}</span>
          {s.ratio != null && <span className="text-[var(--text-secondary)]"> ({s.ratio}×)</span>}
        </div>
      )}
      {s.anomaly && (
        <div className="map-popup-row text-red-300 font-bold">
          {s.alarm ? tx('Alarm state reported by the network') : tx('Clearly above this station’s usual level')}
        </div>
      )}
      {when && <div className="map-popup-row">{tx('Measured:')} <span className="text-white">{when}</span></div>}
      <div className="map-popup-row text-[var(--text-secondary)]">{s.sensor}</div>
      {s.url && (
        <div className="map-popup-row">
          <a href={s.url} target="_blank" rel="noopener noreferrer" className="text-cyan-300 underline">{tx('Station page')}</a>
        </div>
      )}
      <div className="mt-1 text-[10px] text-[var(--text-muted)]">
        {tx('Unvalidated measurements; rain raises readings for a few hours. Official warnings: ÚVZ SR / SHMÚ.')}
      </div>
    </>
  );
}
