'use client';

import React from 'react';
import { useTx } from '@/i18n';
import {
  CONNECTOR_OPTIONS,
  FUEL_OPTIONS,
  POWER_OPTIONS,
  setEnergyFilter,
  useEnergyFilter,
} from '@/lib/energyFilter';

const CONNECTOR_LABELS: Record<string, string> = {
  ccs: 'CCS',
  type2: 'Type 2',
  chademo: 'CHAdeMO',
  tesla: 'Tesla',
};

function Chip({ on, onClick, children }: { on: boolean; onClick: () => void; children: React.ReactNode }) {
  return (
    <button
      type="button"
      onClick={onClick}
      aria-pressed={on}
      className={`px-1.5 py-0.5 rounded border text-[10px] font-mono transition ${
        on
          ? 'border-emerald-500/60 bg-emerald-500/15 text-emerald-200'
          : 'border-gray-700 bg-transparent text-[var(--text-muted)] hover:text-[var(--text-secondary)]'
      }`}
    >
      {children}
    </button>
  );
}

export default function EnergyFilterControls() {
  const tx = useTx();
  const filter = useEnergyFilter();
  const fuelLabels: Record<string, string> = {
    petrol: tx('Petrol'),
    diesel: tx('Diesel'),
    lpg: 'LPG',
    cng: 'CNG',
    adblue: 'AdBlue',
  };
  const toggle = (list: string[], value: string) =>
    list.includes(value) ? list.filter((v) => v !== value) : [...list, value];

  return (
    <div className="ml-7 mt-2 space-y-1.5" onClick={(e) => e.stopPropagation()}>
      <div className="flex flex-wrap items-center gap-1">
        <span className="text-[9px] uppercase tracking-wider text-[var(--text-muted)] w-14">{tx('Fuel')}</span>
        {FUEL_OPTIONS.map((f) => (
          <Chip key={f} on={filter.fuels.includes(f)} onClick={() => setEnergyFilter({ ...filter, fuels: toggle(filter.fuels, f) })}>
            {fuelLabels[f]}
          </Chip>
        ))}
      </div>
      <div className="flex flex-wrap items-center gap-1">
        <span className="text-[9px] uppercase tracking-wider text-[var(--text-muted)] w-14">{tx('Electric')}</span>
        {CONNECTOR_OPTIONS.map((c) => (
          <Chip
            key={c}
            on={filter.connectors.includes(c)}
            onClick={() => setEnergyFilter({ ...filter, connectors: toggle(filter.connectors, c) })}
          >
            {CONNECTOR_LABELS[c]}
          </Chip>
        ))}
      </div>
      <div className="flex flex-wrap items-center gap-1">
        <span className="text-[9px] uppercase tracking-wider text-[var(--text-muted)] w-14">{tx('Power')}</span>
        {POWER_OPTIONS.map((kw) => (
          <Chip key={kw} on={filter.minKw === kw} onClick={() => setEnergyFilter({ ...filter, minKw: kw })}>
            {kw === 0 ? tx('any') : `≥${kw} kW`}
          </Chip>
        ))}
      </div>
      <div className="text-[9px] text-[var(--text-muted)] leading-snug">
        {tx('Click a charger for live availability (TomTom, where the operator shares it). No live fuel prices.')}
      </div>
    </div>
  );
}
