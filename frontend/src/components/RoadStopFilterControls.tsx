'use client';

import React from 'react';
import { useTx } from '@/i18n';
import { ROAD_STOP_KINDS, setRoadStopKinds, useRoadStopKinds } from '@/lib/roadStopFilter';

export default function RoadStopFilterControls() {
  const tx = useTx();
  const kinds = useRoadStopKinds();
  const labels: Record<string, string> = {
    rest_area: tx('Rest areas'),
    services: tx('Motorway services'),
    toilets: 'WC',
    truck_parking: tx('Truck parking'),
    emergency_bay: tx('Emergency bays'),
  };
  const toggle = (k: string) => setRoadStopKinds(kinds.includes(k) ? kinds.filter((v) => v !== k) : [...kinds, k]);

  return (
    <div className="ml-7 mt-2 space-y-1.5" onClick={(e) => e.stopPropagation()}>
      <div className="flex flex-wrap items-center gap-1">
        {ROAD_STOP_KINDS.map((k) => {
          const on = kinds.includes(k);
          return (
            <button
              key={k}
              type="button"
              onClick={() => toggle(k)}
              aria-pressed={on}
              className={`px-1.5 py-0.5 rounded border text-[10px] font-mono transition ${
                on
                  ? 'border-sky-500/60 bg-sky-500/15 text-sky-200'
                  : 'border-gray-700 bg-transparent text-[var(--text-muted)] hover:text-[var(--text-secondary)]'
              }`}
            >
              {labels[k]}
            </button>
          );
        })}
      </div>
      <div className="text-[9px] text-[var(--text-muted)] leading-snug">
        {tx('OpenStreetMap. WC and emergency bays from zoom 11. No live free truck-parking spaces.')}
      </div>
    </div>
  );
}
