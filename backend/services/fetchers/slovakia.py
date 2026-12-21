"""Regional feeds for Slovakia (and any area set with ``SB_REGION_BBOX``).

* ``sk_roads`` — Slovak road administration (SSC) map at zjazdnost.sk:
  closures, works and detours ("situations"), road surface conditions and
  road weather stations, plus fixed speed cameras and police stations from
  OpenStreetMap.
* ``meshcore_nodes`` — MeshCore LoRa mesh nodes from the public MeshCore map
  API (map.meshcore.io), filtered to the region.

The SSC page embeds its map objects as JavaScript literals
(``var mapObjectsIcons = {...}`` and ``var mapObjectsDetails = {...}``) with
coordinates in UTM zone 34N (EPSG:32634); they are converted to WGS84 here.
"""

from __future__ import annotations

import html
import json
import logging
import math
import os
import re
import time
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Any
from urllib.parse import quote

from services.fetchers._store import _data_lock, _mark_fresh, latest_data
from services.network_utils import fetch_with_curl

logger = logging.getLogger(__name__)

SSC_MAP_URL = "https://www.zjazdnost.sk/map/view.html"
MESHCORE_NODES_URL = "https://map.meshcore.io/api/v1/nodes"
OVERPASS_URL = "https://overpass-api.de/api/interpreter"
# Tried in order; the main instance often answers 502 under load.
OVERPASS_URLS = (OVERPASS_URL, "https://maps.mail.ru/osm/tools/overpass/api/interpreter")

# south, west, north, east — Slovakia with a small margin.
_DEFAULT_BBOX = (47.70, 16.80, 49.65, 22.60)

_OSM_REFRESH_S = 24 * 60 * 60
_osm_cache: dict[str, Any] = {"fetched_at": 0.0, "items": []}
# Survives restarts so a failing Overpass does not empty the layer (backend_data volume).
_OSM_CACHE_FILE = Path(__file__).resolve().parents[2] / "data" / "sk_osm_points.json"
_OSM_STALE_MAX_S = 14 * 24 * 60 * 60


def _user_agent(purpose: str) -> str:
    from services.network_utils import outbound_user_agent

    return outbound_user_agent(purpose)


def region_bbox() -> tuple[float, float, float, float]:
    """Return (south, west, north, east) from ``SB_REGION_BBOX`` or the Slovakia default."""
    raw = os.environ.get("SB_REGION_BBOX", "").strip()
    if raw:
        try:
            south, west, north, east = (float(p) for p in raw.split(","))
            if -90 <= south < north <= 90 and -180 <= west < east <= 180:
                return south, west, north, east
        except ValueError:
            pass
        logger.warning("SB_REGION_BBOX=%r is not 'south,west,north,east'; using Slovakia", raw)
    return _DEFAULT_BBOX


def _in_bbox(lat: float, lng: float, bbox: tuple[float, float, float, float]) -> bool:
    south, west, north, east = bbox
    return south <= lat <= north and west <= lng <= east


# ---------------------------------------------------------------------------
# UTM -> WGS84 (inverse transverse Mercator, Krüger series; sub-metre accuracy)
# ---------------------------------------------------------------------------
_WGS84_A = 6378137.0
_WGS84_F = 1 / 298.257223563
_UTM_K0 = 0.9996


def utm_to_wgs84(x: float, y: float, zone: int = 34, northern: bool = True) -> tuple[float, float]:
    """Convert UTM easting/northing (metres) to (lat, lng) in degrees."""
    n = _WGS84_F / (2 - _WGS84_F)
    big_a = _WGS84_A / (1 + n) * (1 + n**2 / 4 + n**4 / 64)
    beta = (
        n / 2 - 2 * n**2 / 3 + 37 * n**3 / 96,
        n**2 / 48 + n**3 / 15,
        17 * n**3 / 480,
    )
    delta = (
        2 * n - 2 * n**2 / 3 - 2 * n**3,
        7 * n**2 / 3 - 8 * n**3 / 5,
        56 * n**3 / 15,
    )
    xi = (y - (0 if northern else 10_000_000)) / (_UTM_K0 * big_a)
    eta = (x - 500_000) / (_UTM_K0 * big_a)
    xi_p = xi - sum(b * math.sin(2 * j * xi) * math.cosh(2 * j * eta) for j, b in enumerate(beta, 1))
    eta_p = eta - sum(b * math.cos(2 * j * xi) * math.sinh(2 * j * eta) for j, b in enumerate(beta, 1))
    chi = math.asin(math.sin(xi_p) / math.cosh(eta_p))
    lat = chi + sum(d * math.sin(2 * j * chi) for j, d in enumerate(delta, 1))
    lng0 = math.radians(zone * 6 - 183)
    lng = lng0 + math.atan2(math.sinh(eta_p), math.cos(xi_p))
    return math.degrees(lat), math.degrees(lng)


# ---------------------------------------------------------------------------
# SSC zjazdnost.sk
# ---------------------------------------------------------------------------
_TAG_RE = re.compile(r"<[^>]+>")
_WS_RE = re.compile(r"\s+")

# Colours the SSC map uses, most to least severe.
_SEVERITY_BY_COLOR = {
    "red": "critical",
    "purple": "warning",
    "violet": "warning",
    "orange": "warning",
    "yellow": "warning",
    "teal": "caution",
    "blue": "caution",
    "green": "ok",
}
_SEVERITY_RANK = {"critical": 3, "warning": 2, "caution": 1, "ok": 0}

_SITUATION_KIND = {
    "times": "closure",
    "exchange alternate": "detour",
    "exclamation": "restriction",
}

_CONDITION_LAYERS = ("surface.status", "surface.passes", "surface.snow", "surface.frost")


def _plain_text(value: str | None) -> str:
    if not value:
        return ""
    text = _TAG_RE.sub(" ", value.replace("<br>", "\n").replace("</P>", "\n").replace("</p>", "\n"))
    text = html.unescape(text).replace("\xa0", " ")
    lines = [_WS_RE.sub(" ", line).strip() for line in text.splitlines()]
    return "\n".join(line for line in lines if line)


def _extract_js_object(page: str, name: str) -> Any:
    marker = f"var {name} = "
    start = page.find(marker)
    if start == -1:
        raise ValueError(f"{name} not found in SSC map page")
    obj, _end = json.JSONDecoder().raw_decode(page[start + len(marker):])
    return obj


def parse_ssc_map(page: str, bbox: tuple[float, float, float, float] | None = None) -> list[dict[str, Any]]:
    """Turn the SSC map page into ``sk_roads`` records (situations, conditions, weather)."""
    icons = _extract_js_object(page, "mapObjectsIcons")
    details = _extract_js_object(page, "mapObjectsDetails")
    situation_details = details.get("situation") or {}
    condition_details = details.get("conditions") or {}
    weather_details = details.get("weather") or {}

    def coords(obj: dict[str, Any]) -> tuple[float, float] | None:
        try:
            lat, lng = utm_to_wgs84(float(obj["x"]), float(obj["y"]))
        except (KeyError, TypeError, ValueError):
            return None
        if bbox and not _in_bbox(lat, lng, bbox):
            return None
        return round(lat, 6), round(lng, 6)

    records: list[dict[str, Any]] = []

    for obj in icons.get("situations.all") or []:
        guid = obj.get("guid")
        detail = situation_details.get(guid) or {}
        pos = coords(obj)
        if not guid or not pos:
            continue
        description = _plain_text(detail.get("content"))
        planned = obj.get("color") == "green" or "plánovaná situácia" in description
        records.append(
            {
                "id": f"ssc-situation-{guid}",
                "kind": "situation",
                "subtype": _SITUATION_KIND.get(str(obj.get("icon") or ""), "restriction"),
                "lat": pos[0],
                "lng": pos[1],
                "title": _plain_text(detail.get("header")) or "Dopravná situácia",
                "description": description,
                "severity": "info" if planned else "critical",
                "planned": planned,
                "source": "SSC zjazdnost.sk",
            }
        )

    conditions: dict[str, dict[str, Any]] = {}
    for layer in _CONDITION_LAYERS:
        for obj in icons.get(layer) or []:
            guid = obj.get("guid")
            severity = _SEVERITY_BY_COLOR.get(str(obj.get("color") or ""), "caution")
            if not guid or severity == "ok":
                continue
            pos = coords(obj)
            if not pos:
                continue
            existing = conditions.get(guid)
            if existing and _SEVERITY_RANK[existing["severity"]] >= _SEVERITY_RANK[severity]:
                continue
            detail = condition_details.get(guid) or {}
            conditions[guid] = {
                "id": f"ssc-condition-{guid}",
                "kind": "condition",
                "subtype": layer.split(".", 1)[1],
                "lat": pos[0],
                "lng": pos[1],
                "title": _plain_text(detail.get("header")) or "Zjazdnosť",
                "description": _plain_text(detail.get("content")),
                "severity": severity,
                "planned": False,
                "source": "SSC zjazdnost.sk",
            }
    records.extend(conditions.values())

    stations: dict[str, dict[str, Any]] = {}
    for layer in ("meteo.weather", "meteo.temperature", "meteo.visibility"):
        for obj in icons.get(layer) or []:
            guid = obj.get("guid")
            if not guid:
                continue
            station = stations.get(guid)
            if station is None:
                pos = coords(obj)
                if not pos:
                    continue
                detail = weather_details.get(guid) or {}
                station = stations[guid] = {
                    "id": f"ssc-weather-{guid}",
                    "kind": "weather",
                    "subtype": "station",
                    "lat": pos[0],
                    "lng": pos[1],
                    "title": _plain_text(detail.get("header")) or "Meteostanica",
                    "description": _plain_text(detail.get("content")),
                    "severity": "info",
                    "planned": False,
                    "source": "SSC zjazdnost.sk",
                }
            if layer == "meteo.temperature" and obj.get("label") is not None:
                try:
                    station["temperature_c"] = float(str(obj["label"]).replace(",", "."))
                except ValueError:
                    pass
            if layer == "meteo.visibility":
                station["severity"] = "warning"
    records.extend(stations.values())
    return records


def fetch_ssc_roads(bbox: tuple[float, float, float, float] | None = None) -> list[dict[str, Any]]:
    resp = fetch_with_curl(
        SSC_MAP_URL,
        timeout=30,
        headers={"User-Agent": _user_agent("sk-roads"), "Accept": "text/html"},
        follow_redirects=True,
    )
    if resp.status_code != 200:
        raise ConnectionError(f"SSC map HTTP {resp.status_code}")
    return parse_ssc_map(resp.text, bbox)


# ---------------------------------------------------------------------------
# OpenStreetMap: speed cameras and police stations
# ---------------------------------------------------------------------------
def build_osm_query(bbox: tuple[float, float, float, float]) -> str:
    south, west, north, east = bbox
    b = f"{south},{west},{north},{east}"
    return (
        "[out:json][timeout:60];("
        f'node["highway"="speed_camera"]({b});'
        f'node["amenity"="police"]({b});'
        f'way["amenity"="police"]({b});'
        ");out center tags;"
    )


def parse_osm_elements(elements: list[dict[str, Any]]) -> list[dict[str, Any]]:
    records: list[dict[str, Any]] = []
    for el in elements:
        tags = el.get("tags") or {}
        lat = el.get("lat", (el.get("center") or {}).get("lat"))
        lng = el.get("lon", (el.get("center") or {}).get("lon"))
        if lat is None or lng is None:
            continue
        if tags.get("highway") == "speed_camera":
            maxspeed = tags.get("maxspeed")
            records.append(
                {
                    "id": f"osm-{el.get('type', 'node')}-{el.get('id')}",
                    "kind": "speed_camera",
                    "subtype": "fixed",
                    "lat": round(float(lat), 6),
                    "lng": round(float(lng), 6),
                    "title": "Rýchlostný radar" + (f" ({maxspeed} km/h)" if maxspeed else ""),
                    "description": tags.get("description") or tags.get("note") or "",
                    "severity": "info",
                    "planned": False,
                    "source": "OpenStreetMap",
                }
            )
        elif tags.get("amenity") == "police":
            records.append(
                {
                    "id": f"osm-{el.get('type', 'node')}-{el.get('id')}",
                    "kind": "police",
                    "subtype": "station",
                    "lat": round(float(lat), 6),
                    "lng": round(float(lng), 6),
                    "title": tags.get("name") or "Polícia",
                    "description": ", ".join(
                        p for p in (tags.get("addr:street"), tags.get("addr:city")) if p
                    ),
                    "severity": "info",
                    "planned": False,
                    "source": "OpenStreetMap",
                }
            )
    return records


def _load_osm_cache_file() -> None:
    if _osm_cache["items"]:
        return
    try:
        data = json.loads(_OSM_CACHE_FILE.read_text(encoding="utf-8"))
        if isinstance(data.get("items"), list):
            _osm_cache.update(fetched_at=float(data.get("fetched_at") or 0), items=data["items"])
    except (OSError, ValueError, AttributeError):
        pass


def _save_osm_cache_file() -> None:
    try:
        _OSM_CACHE_FILE.parent.mkdir(parents=True, exist_ok=True)
        _OSM_CACHE_FILE.write_text(json.dumps(_osm_cache), encoding="utf-8")
    except OSError as e:
        logger.warning("SK roads: could not save OSM cache: %s", e)


def fetch_osm_road_points(bbox: tuple[float, float, float, float]) -> list[dict[str, Any]]:
    """Static OSM points, refreshed once a day (Overpass is a shared service).

    Tries each Overpass instance in turn; when all fail, serves the last
    good result (kept on disk) for up to two weeks.
    """
    _load_osm_cache_file()
    now = time.time()
    if _osm_cache["items"] and now - _osm_cache["fetched_at"] < _OSM_REFRESH_S:
        return list(_osm_cache["items"])
    query = quote(build_osm_query(bbox), safe="")
    errors: list[str] = []
    for base in OVERPASS_URLS:
        try:
            resp = fetch_with_curl(
                f"{base}?data={query}",
                timeout=90,
                headers={"User-Agent": _user_agent("sk-roads-osm"), "Accept": "application/json"},
            )
            if resp.status_code != 200:
                raise ConnectionError(f"HTTP {resp.status_code}")
            items = parse_osm_elements(resp.json().get("elements") or [])
        except Exception as e:  # noqa: BLE001 — try the next instance
            errors.append(f"{base}: {e}")
            continue
        _osm_cache.update(fetched_at=now, items=items)
        _save_osm_cache_file()
        return list(items)
    if _osm_cache["items"] and now - _osm_cache["fetched_at"] < _OSM_STALE_MAX_S:
        logger.warning("SK roads: Overpass unavailable, serving cached OSM points (%s)", "; ".join(errors))
        return list(_osm_cache["items"])
    raise ConnectionError("Overpass unavailable: " + "; ".join(errors))


def fetch_sk_roads() -> None:
    """Refresh the ``sk_roads`` layer (SSC situations/conditions/weather + OSM points)."""
    from services.fetchers._store import is_any_active

    if not is_any_active("sk_roads"):
        return
    bbox = region_bbox()
    records: list[dict[str, Any]] = []
    ssc_ok = osm_ok = False
    try:
        records.extend(fetch_ssc_roads(bbox))
        ssc_ok = True
    except Exception as e:  # noqa: BLE001 — keep the other source alive
        logger.warning("SK roads: SSC fetch failed: %s", e)
    try:
        records.extend(fetch_osm_road_points(bbox))
        osm_ok = True
    except Exception as e:  # noqa: BLE001
        logger.warning("SK roads: OSM fetch failed: %s", e)

    with _data_lock:
        previous = list(latest_data.get("sk_roads") or [])
    if not ssc_ok:
        records.extend(r for r in previous if r.get("source") != "OpenStreetMap")
    if not osm_ok:
        records.extend(r for r in previous if r.get("source") == "OpenStreetMap")

    with _data_lock:
        latest_data["sk_roads"] = records
    if ssc_ok or osm_ok:
        _mark_fresh("sk_roads")
    kinds: dict[str, int] = {}
    for r in records:
        kinds[r["kind"]] = kinds.get(r["kind"], 0) + 1
    logger.info("SK roads: %s records %s", len(records), kinds)


# ---------------------------------------------------------------------------
# MeshCore
# ---------------------------------------------------------------------------
_MESHCORE_TYPES = {1: "companion", 2: "repeater", 3: "room", 4: "sensor"}


def _parse_iso(value: str | None) -> datetime | None:
    if not value:
        return None
    try:
        return datetime.fromisoformat(value.replace("Z", "+00:00"))
    except ValueError:
        return None


def parse_meshcore_nodes(
    nodes: list[dict[str, Any]],
    bbox: tuple[float, float, float, float],
    max_age_days: float,
    now: datetime | None = None,
) -> list[dict[str, Any]]:
    now = now or datetime.now(timezone.utc)
    cutoff = now - timedelta(days=max_age_days) if max_age_days > 0 else None
    records: list[dict[str, Any]] = []
    for node in nodes:
        try:
            lat = float(node.get("adv_lat"))
            lng = float(node.get("adv_lon"))
        except (TypeError, ValueError):
            continue
        if (lat == 0 and lng == 0) or not _in_bbox(lat, lng, bbox):
            continue
        last = _parse_iso(node.get("last_advert"))
        if cutoff and (last is None or last < cutoff):
            continue
        key = str(node.get("public_key") or "")
        if not key:
            continue
        params = node.get("params") or {}
        records.append(
            {
                "id": f"meshcore-{key[:16]}",
                "public_key": key,
                "name": str(node.get("adv_name") or key[:8])[:64],
                "node_type": _MESHCORE_TYPES.get(node.get("type"), "unknown"),
                "lat": round(lat, 5),
                "lng": round(lng, 5),
                "last_advert": node.get("last_advert"),
                "freq_mhz": params.get("freq"),
                "sf": params.get("sf"),
                "bw_khz": params.get("bw"),
                "cr": params.get("cr"),
                "source": "MeshCore map",
            }
        )
    return records


def fetch_meshcore_nodes() -> None:
    """Refresh ``meshcore_nodes`` from the public MeshCore map API."""
    from services.fetchers._store import is_any_active

    if not is_any_active("meshcore"):
        return
    try:
        max_age = float(os.environ.get("MESHCORE_MAX_AGE_DAYS", "14"))
    except ValueError:
        max_age = 14.0
    try:
        resp = fetch_with_curl(
            MESHCORE_NODES_URL,
            timeout=90,
            headers={
                "User-Agent": _user_agent("meshcore"),
                "Accept": "application/json",
                "Accept-Encoding": "gzip",
            },
            follow_redirects=True,
        )
        if resp.status_code != 200:
            raise ConnectionError(f"HTTP {resp.status_code}")
        nodes = resp.json()
        if not isinstance(nodes, list):
            raise ValueError("unexpected MeshCore API payload")
    except Exception as e:  # noqa: BLE001 — keep the cached nodes
        logger.warning("MeshCore: fetch failed, keeping cached nodes: %s", e)
        return
    records = parse_meshcore_nodes(nodes, region_bbox(), max_age)
    del nodes
    with _data_lock:
        latest_data["meshcore_nodes"] = records
    _mark_fresh("meshcore_nodes")
    logger.info("MeshCore: %s nodes in region", len(records))


# ---------------------------------------------------------------------------
# Airfields (OurAirports)
# ---------------------------------------------------------------------------
# OurAirports publishes public-domain CSV dumps; the GitHub mirror is the
# documented download location and is refreshed nightly.
OURAIRPORTS_AIRPORTS_URL = "https://davidmegginson.github.io/ourairports-data/airports.csv"
OURAIRPORTS_RUNWAYS_URL = "https://davidmegginson.github.io/ourairports-data/runways.csv"

# Large and medium airports are kept worldwide; small airfields only around
# the region (its bounding box widened by this many degrees).
_AIRFIELD_SMALL_MARGIN_DEG = 1.5
_AIRFIELD_TYPES = {"large_airport": "large", "medium_airport": "medium", "small_airport": "small"}
_FT_TO_M = 0.3048


def _airfield_region(bbox: tuple[float, float, float, float]) -> tuple[float, float, float, float]:
    south, west, north, east = bbox
    m = _AIRFIELD_SMALL_MARGIN_DEG
    return max(-90.0, south - m), max(-180.0, west - m), min(90.0, north + m), min(180.0, east + m)


def _float_or_none(value: str | None) -> float | None:
    try:
        return float(value) if value not in (None, "") else None
    except ValueError:
        return None


def parse_runways(csv_text: str) -> dict[str, dict[str, Any]]:
    """Longest open runway per airport ident: {ident: {length_m, surface, lighted, count}}."""
    import csv
    import io

    best: dict[str, dict[str, Any]] = {}
    for row in csv.DictReader(io.StringIO(csv_text)):
        if row.get("closed") == "1":
            continue
        ident = row.get("airport_ident") or ""
        length_ft = _float_or_none(row.get("length_ft"))
        if not ident:
            continue
        entry = best.setdefault(ident, {"length_m": None, "surface": "", "lighted": False, "count": 0})
        entry["count"] += 1
        if length_ft is not None and (entry["length_m"] is None or length_ft * _FT_TO_M > entry["length_m"]):
            entry["length_m"] = round(length_ft * _FT_TO_M)
            entry["surface"] = (row.get("surface") or "").strip()
            entry["lighted"] = row.get("lighted") == "1"
    return best


def parse_airfields(
    csv_text: str,
    bbox: tuple[float, float, float, float],
    runways: dict[str, dict[str, Any]] | None = None,
) -> list[dict[str, Any]]:
    """OurAirports rows -> ``airfields`` records (large/medium worldwide, small near the region)."""
    import csv
    import io

    region = _airfield_region(bbox)
    runways = runways or {}
    records: list[dict[str, Any]] = []
    for row in csv.DictReader(io.StringIO(csv_text)):
        size = _AIRFIELD_TYPES.get(row.get("type") or "")
        if not size:
            continue
        lat = _float_or_none(row.get("latitude_deg"))
        lng = _float_or_none(row.get("longitude_deg"))
        if lat is None or lng is None:
            continue
        if size == "small" and not _in_bbox(lat, lng, region):
            continue
        ident = (row.get("ident") or "").strip()
        icao = (row.get("icao_code") or row.get("gps_code") or "").strip()
        elevation_ft = _float_or_none(row.get("elevation_ft"))
        runway = runways.get(ident) or {}
        records.append(
            {
                "id": f"apt-{ident}",
                "ident": ident,
                "icao": icao,
                "iata": (row.get("iata_code") or "").strip(),
                "name": (row.get("name") or "").strip(),
                "size": size,
                "municipality": (row.get("municipality") or "").strip(),
                "country": (row.get("iso_country") or "").strip(),
                "lat": round(lat, 5),
                "lng": round(lng, 5),
                "elevation_m": round(elevation_ft * _FT_TO_M) if elevation_ft is not None else None,
                "scheduled_service": row.get("scheduled_service") == "yes",
                "runway_length_m": runway.get("length_m"),
                "runway_surface": runway.get("surface", ""),
                "runway_lighted": bool(runway.get("lighted")),
                "runway_count": runway.get("count", 0),
                "wikipedia": (row.get("wikipedia_link") or "").strip(),
                "source": "OurAirports",
            }
        )
    return records


def _fetch_text(url: str, purpose: str) -> str:
    resp = fetch_with_curl(
        url,
        timeout=60,
        headers={"User-Agent": _user_agent(purpose), "Accept": "text/csv"},
        follow_redirects=True,
    )
    if resp.status_code != 200:
        raise ConnectionError(f"HTTP {resp.status_code}")
    return resp.text


def fetch_airfields() -> None:
    """Refresh ``airfields`` from OurAirports.

    Unlike the other regional layers this runs whether or not a browser has
    the layer on: the data is small, changes slowly and the agent channel
    (MCP ``airports`` tool) reads it too.
    """
    try:
        airports_csv = _fetch_text(OURAIRPORTS_AIRPORTS_URL, "airfields")
    except Exception as e:  # noqa: BLE001 — keep the cached airfields
        logger.warning("Airfields: airports.csv fetch failed, keeping cache: %s", e)
        return
    try:
        runways = parse_runways(_fetch_text(OURAIRPORTS_RUNWAYS_URL, "airfields"))
    except Exception as e:  # noqa: BLE001 — airfields without runway details
        logger.warning("Airfields: runways.csv fetch failed: %s", e)
        runways = {}
    records = parse_airfields(airports_csv, region_bbox(), runways)
    del airports_csv, runways
    if not records:
        logger.warning("Airfields: parsed no records, keeping cache")
        return
    with _data_lock:
        latest_data["airfields"] = records
    _mark_fresh("airfields")
    sizes: dict[str, int] = {}
    for r in records:
        sizes[r["size"]] = sizes.get(r["size"], 0) + 1
    logger.info("Airfields: %s records %s", len(records), sizes)
