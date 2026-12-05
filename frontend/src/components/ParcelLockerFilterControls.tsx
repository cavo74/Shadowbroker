'use client';

import React from 'react';
import { useTx } from '@/i18n';
import { PARCEL_CARRIER_LABELS, PARCEL_CARRIERS, setParcelCarriers, useParcelCarriers } from '@/lib/parcelLockerFilter';
import { PARCEL_LOCKER_COLORS } from '@/components/map/icons/AircraftIcons';

export default function ParcelLockerFilterControls() {
  const tx = useTx();
  const carriers = useParcelCarriers();
  const toggle = (c: string) =>
    setParcelCarriers(carriers.includes(c) ? carriers.filter((v) => v !== c) : [...carriers, c]);

  return (
    <div className="ml-7 mt-2 space-y-1.5" onClick={(e) => e.stopPropagation()}>
      <div className="flex flex-wrap items-center gap-1">
        {PARCEL_CARRIERS.map((c) => {
          const on = carriers.includes(c);
          return (
            <button
              key={c}
              type="button"
              onClick={() => toggle(c)}
              aria-pressed={on}
              className={`flex items-center gap-1 px-1.5 py-0.5 rounded border text-[10px] font-mono transition ${
                on
                  ? 'border-gray-500 bg-white/5 text-[var(--text-primary)]'
                  : 'border-gray-700 bg-transparent text-[var(--text-muted)] hover:text-[var(--text-secondary)]'
              }`}
            >
              <span
                className="inline-block w-2 h-2 rounded-sm"
                style={{ background: on ? PARCEL_LOCKER_COLORS[c] : 'transparent', border: `1px solid ${PARCEL_LOCKER_COLORS[c]}` }}
              />
              {PARCEL_CARRIER_LABELS[c] || tx('Other')}
            </button>
          );
        })}
      </div>
      <div className="text-[9px] text-[var(--text-muted)] leading-snug">
        {tx('Packeta, SPS and GLS (incl. AlzaBox) from the carriers, the rest from OpenStreetMap. Grey box: out of service.')}
      </div>
    </div>
  );
}
