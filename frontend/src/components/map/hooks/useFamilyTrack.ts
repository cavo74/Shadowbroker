// Path of one family member (OwnTracks fixes), drawn while their popup is open.
import { useEffect, useState } from 'react';
import { API_BASE } from '@/lib/api';

type FC = GeoJSON.FeatureCollection;

/** The member's track for the last ``hours``, coloured like their marker; null when nothing is selected. */
export function useFamilyTrack(user: string | null, hours: number, color: string): FC | null {
  const [geojson, setGeojson] = useState<FC | null>(null);

  useEffect(() => {
    setGeojson(null);
    if (!user) return;
    let alive = true;
    const load = () =>
      fetch(`${API_BASE}/api/family/track?member=${encodeURIComponent(user)}&hours=${hours}`, { cache: 'no-store' })
        .then((r) => (r.ok ? r.json() : null))
        .then((j: FC | null) => {
          if (!alive || !j?.features) return;
          setGeojson({
            type: 'FeatureCollection',
            features: j.features.map((f) => ({ ...f, properties: { ...(f.properties || {}), color } })),
          });
        })
        .catch(() => undefined);
    load();
    const timer = setInterval(load, 60_000);
    return () => {
      alive = false;
      clearInterval(timer);
    };
  }, [user, hours, color]);

  return geojson;
}
