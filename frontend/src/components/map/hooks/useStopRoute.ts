// Route of one city transport line (OpenStreetMap), drawn while a stop popup has it selected.
import { useEffect, useState } from 'react';
import { API_BASE } from '@/lib/api';
import { transitColor } from '@/components/map/geoJSONBuilders';
import type { StopLine } from '@/components/StopDepartures';

type FC = GeoJSON.FeatureCollection;

/** The backend's route shape with the line's colour on every feature. */
export function colourRoute(shape: FC | null | undefined, line: StopLine): FC | null {
  if (!shape?.features?.length) return null;
  const color = /^#[0-9a-f]{6}$/i.test(line.colour) ? line.colour : transitColor(line.mode);
  return {
    type: 'FeatureCollection',
    features: shape.features.map((f) => ({ ...f, properties: { ...(f.properties || {}), color, ref: line.ref } })),
  };
}

/** Selected line and its route; cleared whenever ``resetKey`` (the open stop) changes. */
export function useStopRoute(resetKey: string): { geojson: FC | null; show: (line: StopLine | null) => void } {
  const [line, setLine] = useState<StopLine | null>(null);
  const [geojson, setGeojson] = useState<FC | null>(null);

  useEffect(() => {
    setLine(null);
  }, [resetKey]);

  useEffect(() => {
    setGeojson(null);
    if (!line?.route_ids.length) return;
    let alive = true;
    const ids = line.route_ids.slice(0, 12).join(',');
    fetch(`${API_BASE}/api/transit/route?ids=${ids}`, { cache: 'no-store' })
      .then((r) => (r.ok ? r.json() : null))
      .then((j: { shape?: FC | null } | null) => alive && setGeojson(colourRoute(j?.shape, line)))
      .catch(() => undefined);
    return () => {
      alive = false;
    };
  }, [line]);

  return { geojson, show: setLine };
}
