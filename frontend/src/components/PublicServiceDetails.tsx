'use client';

// Popup body for a fire station, hospital, pharmacy or embassy (OpenStreetMap), with contacts.
import React from 'react';
import { useTx } from '@/i18n';
import type { PublicService } from '@/types/dashboard';

export const PUBLIC_SERVICE_COLORS: Record<PublicService['kind'], string> = {
  fire: '#f87171',
  hospital: '#93c5fd',
  pharmacy: '#4ade80',
  embassy: '#c084fc',
};

/** Flag emoji for an ISO 3166-1 alpha-2 code ("AT" -> 🇦🇹). */
export function flagEmoji(code: string | undefined): string {
  if (!code || !/^[A-Za-z]{2}$/.test(code)) return '';
  return String.fromCodePoint(...[...code.toUpperCase()].map((c) => 0x1f1a5 + c.charCodeAt(0)));
}

export function countryName(code: string | undefined, locale = 'sk'): string {
  if (!code || !/^[A-Za-z]{2}$/.test(code)) return '';
  try {
    return new Intl.DisplayNames([locale], { type: 'region' }).of(code.toUpperCase()) || code;
  } catch {
    return code;
  }
}

/** Phone numbers listed in one OSM value ("+421 2 1, +421 2 2") as tel: links. */
export function phoneLinks(phone: string): { label: string; href: string }[] {
  return phone
    .split(/[,;]/)
    .map((p) => p.trim())
    .filter(Boolean)
    .map((p) => ({ label: p, href: `tel:${p.replace(/[^\d+]/g, '')}` }));
}

const webHref = (url: string) => (/^https?:\/\//i.test(url) ? url : `https://${url}`);

export default function PublicServiceDetails({ s }: { s: PublicService }) {
  const tx = useTx();
  const subtitle: Record<string, string> = {
    professional: tx('Fire and Rescue Service (HaZZ)'),
    volunteer: tx('Volunteer fire brigade'),
    industrial: tx('Company fire brigade'),
    other: tx('Fire station'),
    hospital: tx('Hospital'),
    pharmacy: tx('Pharmacy'),
    embassy: tx('Embassy'),
    consulate: tx('Consulate'),
    honorary_consulate: tx('Honorary consulate'),
    consulate_general: tx('Consulate general'),
    delegation: tx('Delegation'),
    permanent_mission: tx('Permanent mission'),
    liaison: tx('Liaison office'),
  };
  const country = s.kind === 'embassy' ? countryName(s.country) : '';
  const phones = phoneLinks(s.phone || '');
  const noContact = !phones.length && !s.email && !s.website;
  return (
    <>
      <div className="map-popup-subtitle text-[#8899aa] border-b border-gray-700/50 pb-1">
        {subtitle[s.subtype] || subtitle[s.kind] || s.subtype}
        {country ? ` · ${flagEmoji(s.country)} ${country}` : ''}
        {s.operator && s.operator !== s.name ? ` · ${s.operator}` : ''}
      </div>
      {s.kind === 'hospital' && s.emergency != null && (
        <div className="map-popup-row">
          {tx('Emergency department:')}{' '}
          <span className={s.emergency ? 'text-red-300 font-bold' : 'text-white'}>{s.emergency ? tx('yes') : tx('no')}</span>
        </div>
      )}
      {s.kind === 'hospital' && s.beds != null && (
        <div className="map-popup-row">{tx('Beds:')} <span className="text-white">{s.beds}</span></div>
      )}
      {s.speciality && (
        <div className="map-popup-row">{tx('Specialities:')} <span className="text-white">{s.speciality}</span></div>
      )}
      {s.address && (
        <div className="map-popup-row">{tx('Address:')} <span className="text-white">{s.address}</span></div>
      )}
      {s.kind === 'embassy' && s.host && s.host !== 'SK' && (
        <div className="map-popup-row">
          {tx('Country:')} <span className="text-white">{flagEmoji(s.host)} {countryName(s.host)}</span>
        </div>
      )}
      {s.opening_hours && (
        <div className="map-popup-row">
          {tx('Opening hours:')}{' '}
          <span className="text-white">{s.opening_hours === '24/7' ? 'NONSTOP' : s.opening_hours.replace(/;\s*/g, '; ')}</span>
        </div>
      )}
      {phones.length > 0 && (
        <div className="map-popup-row">
          {tx('Phone:')}{' '}
          {phones.map((p, i) => (
            <React.Fragment key={p.href}>
              {i > 0 && ', '}
              <a href={p.href} className="text-cyan-300 underline">{p.label}</a>
            </React.Fragment>
          ))}
        </div>
      )}
      {s.email && (
        <div className="map-popup-row">
          {tx('E-mail:')} <a href={`mailto:${s.email}`} className="text-cyan-300 underline break-all">{s.email}</a>
        </div>
      )}
      {s.website && (
        <div className="map-popup-row">
          {tx('Web:')}{' '}
          <a href={webHref(s.website)} target="_blank" rel="noopener noreferrer" className="text-cyan-300 underline break-all">
            {s.website.replace(/^https?:\/\/(www\.)?/i, '').replace(/\/$/, '')}
          </a>
        </div>
      )}
      <div className="map-popup-row flex gap-3">
        <a href={`https://www.google.com/maps/dir/?api=1&destination=${s.lat},${s.lng}`} target="_blank"
          rel="noopener noreferrer" className="text-cyan-300 underline">{tx('Navigate')}</a>
        {noContact && s.name && (
          <a href={`https://www.google.com/search?q=${encodeURIComponent(`${s.name} ${tx('contact')}`)}`} target="_blank"
            rel="noopener noreferrer" className="text-cyan-300 underline">{tx('Find contact')}</a>
        )}
      </div>
      <div className="mt-1 text-[10px] text-[var(--text-muted)]">
        OpenStreetMap{noContact ? ` · ${tx('no contact listed in OSM')}` : ''}
      </div>
    </>
  );
}
