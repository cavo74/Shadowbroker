'use client';

// Waze's official live map embed (embed.waze.com) in a modal: drivers' reports (police,
// accidents, hazards, closures) and jams around a place. View only; its data is not read.
import React, { useEffect, useState } from 'react';
import { createPortal } from 'react-dom';
import { useTx } from '@/i18n';

/** The embed URL for a place; Waze takes zoom 3-17. */
export function wazeEmbedUrl(lat: number, lon: number, zoom: number): string {
  const z = Math.max(3, Math.min(17, Math.round(zoom)));
  return `https://embed.waze.com/iframe?zoom=${z}&lat=${lat.toFixed(5)}&lon=${lon.toFixed(5)}&ct=livemap`;
}

function WazeModal({ lat, lon, zoom, onClose }: { lat: number; lon: number; zoom: number; onClose: () => void }) {
  const tx = useTx();
  useEffect(() => {
    const onKey = (e: KeyboardEvent) => e.key === 'Escape' && onClose();
    window.addEventListener('keydown', onKey);
    return () => window.removeEventListener('keydown', onKey);
  }, [onClose]);
  return createPortal(
    <div className="fixed inset-0 z-[10000] flex items-center justify-center bg-black/60 p-4" onClick={onClose}>
      <div
        role="dialog"
        aria-label={tx('Waze live map')}
        className="w-full max-w-5xl h-[85vh] flex flex-col rounded-lg border border-cyan-800/60 bg-[#0b1220] shadow-2xl"
        onClick={(e) => e.stopPropagation()}
      >
        <div className="flex items-center justify-between px-4 py-2 border-b border-gray-800">
          <div className="text-sm font-bold text-cyan-300">{tx('Waze live map')}</div>
          <button type="button" onClick={onClose} className="text-[var(--text-secondary)] hover:text-white text-lg px-2">✕</button>
        </div>
        <iframe
          title={tx('Waze live map')}
          src={wazeEmbedUrl(lat, lon, zoom)}
          className="flex-1 w-full border-0 bg-white"
          allowFullScreen
          referrerPolicy="no-referrer-when-downgrade"
        />
        <div className="px-4 py-1.5 border-t border-gray-800 text-[10px] text-[var(--text-muted)]">
          {tx('Map and reports: Waze (embedded live map)')}
        </div>
      </div>
    </div>,
    document.body,
  );
}

/** A button that opens the Waze live map around the given place. */
export default function WazeLiveMap({
  lat, lon, zoom, className, label,
}: { lat: number; lon: number; zoom: number; className?: string; label?: React.ReactNode }) {
  const tx = useTx();
  const [open, setOpen] = useState(false);
  return (
    <>
      <button type="button" onClick={() => setOpen(true)} className={className} title={tx('Waze live map: police, accidents, jams')}>
        {label ?? 'WAZE'}
      </button>
      {open && <WazeModal lat={lat} lon={lon} zoom={zoom} onClose={() => setOpen(false)} />}
    </>
  );
}
