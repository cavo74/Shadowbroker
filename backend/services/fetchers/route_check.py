"""Check a car trip before leaving: TomTom routes with live traffic, and what is on them.

``check()`` asks TomTom Routing for the fastest route and alternatives with live
and predicted traffic, then lists what lies on each one: TomTom traffic incidents
(jams, accidents, roadworks, closures, with descriptions) and the Slovak road
administration's situations and road conditions from the ``sk_roads`` layer.
Each route carries links to drive it in Waze (destination only, Waze picks its
own way) or Google Maps (alternatives pinned with two waypoints).

Fetched on request only. TomTom's free tier has 2,500 non-tile calls a day shared
with the charger lookups; a check costs one routing call plus one incident call
per ~9,000 km² of route corridor, answers are cached for three minutes, and a
daily budget stops checks before the charger lookups are starved.
"""

from __future__ import annotations

import logging
import math
import os
import threading
import time
from datetime import datetime
from typing import Any
from urllib.parse import quote, urlencode
from zoneinfo import ZoneInfo

import requests

logger = logging.getLogger(__name__)

ROUTE_URL = "https://api.tomtom.com/routing/1/calculateRoute/{locations}/json"
INCIDENTS_URL = "https://api.tomtom.com/traffic/services/5/incidentDetails"
GEOCODE_URL = "https://api.tomtom.com/search/2/geocode/{query}.json"
TZ = ZoneInfo("Europe/Bratislava")
SOURCE = "TomTom (routes, traffic incidents); SSC zjazdnost.sk (Slovak road situations)"

_TTL_S = 3 * 60
_GEOCODE_TTL_S = 24 * 60 * 60
_DAILY_CALLS = 800
_MAX_BBOX_KM2 = 9000.0
_MAX_CHUNKS = 12
_ON_ROUTE_M = 120.0
_SK_ROADS_M = 250.0
_TIMEOUT = 25

ICON_CATEGORY = {
    0: "unknown", 1: "accident", 2: "fog", 3: "dangerous_conditions", 4: "rain", 5: "ice", 6: "jam",
    7: "lane_closed", 8: "road_closed", 9: "roadworks", 10: "wind", 11: "flooding", 14: "broken_down_vehicle",
}
MAGNITUDE = {0: "unknown", 1: "minor", 2: "moderate", 3: "major", 4: "undefined"}

_http = requests.Session()
_lock = threading.Lock()
_cache: dict[Any, tuple[float, Any]] = {}
_budget = {"day": "", "calls": 0}


class RouteError(Exception):
    """A route could not be checked; the message is safe to show."""


def _key() -> str:
    return os.environ.get("TOMTOM_API_KEY", "").strip()


def configured() -> bool:
    return bool(_key())


def _spend(calls: int = 1) -> None:
    today = datetime.now(TZ).strftime("%Y-%m-%d")
    with _lock:
        if _budget["day"] != today:
            _budget.update(day=today, calls=0)
        if _budget["calls"] + calls > _DAILY_CALLS:
            raise RouteError("daily route check budget used up; try again tomorrow")
        _budget["calls"] += calls


def _cached(key: Any, ttl: float) -> Any:
    with _lock:
        hit = _cache.get(key)
    return hit[1] if hit and time.time() - hit[0] < ttl else None


def _store(key: Any, value: Any) -> Any:
    with _lock:
        if len(_cache) > 500:
            for k in sorted(_cache, key=lambda k: _cache[k][0])[:250]:
                _cache.pop(k, None)
        _cache[key] = (time.time(), value)
    return value


def _get(url: str, params: dict[str, Any] | list[tuple[str, Any]], what: str = "TomTom") -> dict[str, Any]:
    from services.network_utils import outbound_user_agent

    items = list(params.items()) if isinstance(params, dict) else list(params)
    _spend()
    try:
        resp = _http.get(url, params=[*items, ("key", _key())], timeout=_TIMEOUT,
                         headers={"User-Agent": outbound_user_agent("route-check"), "Accept": "application/json"})
    except requests.RequestException as e:
        raise RouteError("TomTom is not reachable") from e
    if resp.status_code == 429 or resp.status_code == 403:
        raise RouteError("TomTom quota or rate limit reached")
    if resp.status_code != 200:
        detail = ""
        try:
            detail = (resp.json().get("error") or {}).get("description") or resp.json().get("detailedError", {}).get("message", "")
        except (ValueError, AttributeError):
            pass
        logger.warning("TomTom %s: HTTP %s %s", what, resp.status_code, detail)
        raise RouteError(f"{what}: HTTP {resp.status_code}{': ' + detail if detail else ''}")
    return resp.json()


# --------------------------------------------------------------------------- geometry


def _xy(lat: float, lng: float, lat0: float) -> tuple[float, float]:
    """Metres on a local plane (good enough for a few hundred km)."""
    return lng * 111_320.0 * math.cos(math.radians(lat0)), lat * 110_574.0


class Polyline:
    """A route resampled every ~100 m, with distance along it and a grid for nearest lookups."""

    CELL = 0.01  # degrees

    def __init__(self, points: list[tuple[float, float]]):
        self.lat0 = sum(p[0] for p in points) / max(1, len(points))
        self.pts: list[tuple[float, float]] = []
        self.along: list[float] = []
        self.src_index: list[int] = []
        total = 0.0
        prev = None
        for i, (lat, lng) in enumerate(points):
            if prev is not None:
                (plat, plng) = prev
                x0, y0 = _xy(plat, plng, self.lat0)
                x1, y1 = _xy(lat, lng, self.lat0)
                seg = math.hypot(x1 - x0, y1 - y0)
                steps = max(1, int(seg // 100))
                for s in range(1, steps + 1):
                    t = s / steps
                    self.pts.append((plat + (lat - plat) * t, plng + (lng - plng) * t))
                    self.along.append(total + seg * t)
                    self.src_index.append(i)
                total += seg
            else:
                self.pts.append((lat, lng))
                self.along.append(0.0)
                self.src_index.append(0)
            prev = (lat, lng)
        self.length_m = total
        self.grid: dict[tuple[int, int], list[int]] = {}
        for j, (lat, lng) in enumerate(self.pts):
            self.grid.setdefault((int(lat // self.CELL), int(lng // self.CELL)), []).append(j)

    def nearest(self, lat: float, lng: float) -> tuple[float, float]:
        """(distance in metres to the route, metres along the route); inf if not within ~1 km."""
        cy, cx = int(lat // self.CELL), int(lng // self.CELL)
        best, best_j = math.inf, -1
        x, y = _xy(lat, lng, self.lat0)
        for dy in (-1, 0, 1):
            for dx in (-1, 0, 1):
                for j in self.grid.get((cy + dy, cx + dx), ()):
                    px, py = _xy(*self.pts[j], self.lat0)
                    d = math.hypot(px - x, py - y)
                    if d < best:
                        best, best_j = d, j
        return (best, self.along[best_j]) if best_j >= 0 else (math.inf, math.inf)

    def point_at(self, fraction: float) -> tuple[float, float]:
        target = self.length_m * fraction
        for j, a in enumerate(self.along):
            if a >= target:
                return self.pts[j]
        return self.pts[-1]

    def chunks(self) -> list[tuple[float, float, float, float]]:
        """Bounding boxes (min lng, min lat, max lng, max lat) covering the route, each under TomTom's limit."""
        out = []
        box: list[float] | None = None
        for lat, lng in self.pts:
            if box is None:
                box = [lng, lat, lng, lat]
                continue
            grown = [min(box[0], lng), min(box[1], lat), max(box[2], lng), max(box[3], lat)]
            if _area_km2(grown) > _MAX_BBOX_KM2:
                out.append(tuple(box))
                box = [lng, lat, lng, lat]
            else:
                box = grown
        if box is not None:
            out.append(tuple(box))
        pad = 0.01
        return [(a - pad, b - pad, c + pad, d + pad) for a, b, c, d in out]


def _area_km2(box: list[float] | tuple[float, ...]) -> float:
    lng0, lat0, lng1, lat1 = box
    h = (lat1 - lat0 + 0.02) * 110.574
    w = (lng1 - lng0 + 0.02) * 111.320 * math.cos(math.radians((lat0 + lat1) / 2))
    return h * w


# --------------------------------------------------------------------------- TomTom calls


def geocode(text: str) -> dict[str, Any]:
    """A place or address as {lat, lon, name}; "48.14,17.11" passes through."""
    text = (text or "").strip()
    parts = [p.strip() for p in text.split(",")]
    if len(parts) == 2:
        try:
            lat, lon = float(parts[0]), float(parts[1])
            if -90 <= lat <= 90 and -180 <= lon <= 180:
                return {"lat": lat, "lon": lon, "name": f"{lat:.5f},{lon:.5f}"}
        except ValueError:
            pass
    if not text:
        raise RouteError("empty place")
    key = ("geo", text.lower())
    hit = _cached(key, _GEOCODE_TTL_S)
    if hit:
        return hit
    body = _get(GEOCODE_URL.format(query=quote(text, safe="")),
                {"limit": 1, "language": "sk-SK", "lat": 48.7, "lon": 19.5}, "place search")
    results = body.get("results") or []
    if not results:
        raise RouteError(f"place not found: {text}")
    r = results[0]
    pos = r.get("position") or {}
    return _store(key, {"lat": float(pos["lat"]), "lon": float(pos["lon"]),
                        "name": (r.get("address") or {}).get("freeformAddress") or text})


def _routes(origin: tuple[float, float], dest: tuple[float, float], depart_at: str, alternatives: int) -> dict[str, Any]:
    key = ("route", round(origin[0], 4), round(origin[1], 4), round(dest[0], 4), round(dest[1], 4), depart_at, alternatives)
    hit = _cached(key, _TTL_S)
    if hit:
        return hit
    params: list[tuple[str, Any]] = [
        ("traffic", "true"), ("travelMode", "car"), ("routeType", "fastest"), ("maxAlternatives", alternatives),
        ("computeTravelTimeFor", "all"), ("instructionsType", "coded"), ("language", "sk-SK"),
        ("departAt", depart_at or "now"),
    ]
    params += [("sectionType", s) for s in ("traffic", "country", "tollRoad", "motorway")]
    locations = f"{origin[0]},{origin[1]}:{dest[0]},{dest[1]}"
    return _store(key, _get(ROUTE_URL.format(locations=locations), params, "no route found"))


INCIDENT_LANGUAGE = "sk-SK"
_INCIDENT_FIELDS = (
    "{incidents{type,geometry{type,coordinates},properties{id,iconCategory,magnitudeOfDelay,"
    "events{description,code,iconCategory},startTime,endTime,from,to,length,delay,roadNumbers}}}"
)


def _incidents(box: tuple[float, float, float, float]) -> list[dict[str, Any]]:
    rounded = tuple(round(v, 2) for v in box)
    key = ("inc", rounded)
    hit = _cached(key, _TTL_S)
    if hit is not None:
        return hit
    body = _get(INCIDENTS_URL, {
        "bbox": ",".join(f"{v:.5f}" for v in box), "fields": _INCIDENT_FIELDS,
        "language": INCIDENT_LANGUAGE, "timeValidityFilter": "present",
    }, "traffic incidents")
    return _store(key, body.get("incidents") or [])


# --------------------------------------------------------------------------- matching


def _incident_coords(inc: dict[str, Any]) -> list[tuple[float, float]]:
    geom = inc.get("geometry") or {}
    coords = geom.get("coordinates") or []
    if geom.get("type") == "Point":
        coords = [coords]
    out = []
    for c in coords:
        if isinstance(c, (list, tuple)) and len(c) >= 2:
            out.append((float(c[1]), float(c[0])))
    return out


def incidents_on_route(line: Polyline, incidents: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """TomTom incidents lying on the route: most of their shape within ~120 m of it
    (a road crossing over or under the route touches it at one point only)."""
    out: dict[str, dict[str, Any]] = {}
    for inc in incidents:
        coords = _incident_coords(inc)
        if not coords:
            continue
        step = max(1, len(coords) // 25)
        sample = coords[::step]
        hits = [line.nearest(lat, lng) for lat, lng in sample]
        near = [h for h in hits if h[0] <= _ON_ROUTE_M]
        if not near or (len(sample) > 2 and len(near) / len(sample) < 0.5):
            continue
        if len(near) >= 2 and near[-1][1] - near[0][1] < -50:
            continue  # the other carriageway: the incident runs against the route
        p = inc.get("properties") or {}
        events = p.get("events") or []
        iid = str(p.get("id") or id(inc))
        start_m = min(h[1] for h in near)
        out[iid] = {
            "type": ICON_CATEGORY.get(int(p.get("iconCategory") or 0), "other"),
            "description": "; ".join(e.get("description") or "" for e in events if e.get("description")) or None,
            "road": ", ".join(p.get("roadNumbers") or []) or None,
            "from": p.get("from"),
            "to": p.get("to"),
            "delay_min": round((p.get("delay") or 0) / 60) if p.get("delay") else None,
            "length_km": round((p.get("length") or 0) / 1000, 1) if p.get("length") else None,
            "magnitude": MAGNITUDE.get(int(p.get("magnitudeOfDelay") or 0), "unknown"),
            "km_along": round(start_m / 1000, 1),
            # A short or point incident may sit on a crossing road or a ramp next to the route.
            "on_route": "likely" if len(near) >= 3 else "near",
            "until": p.get("endTime"),
            "lat": round(sample[0][0], 5),
            "lon": round(sample[0][1], 5),
            "source": "TomTom",
        }
    return sorted(out.values(), key=lambda r: r["km_along"])


def sk_roads_on_route(line: Polyline, items: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """Slovak road administration situations and snow/ice road conditions near the route (points)."""
    out = []
    for it in items:
        if it.get("kind") not in ("situation", "condition") or it.get("lat") is None:
            continue
        if it.get("kind") == "condition" and it.get("severity") not in ("warning", "critical"):
            continue  # "caution" is a wet road; only snow, ice and worse are worth a warning
        d, along = line.nearest(float(it["lat"]), float(it["lng"]))
        if d > _SK_ROADS_M:
            continue
        out.append({
            "type": it.get("subtype") if it.get("kind") == "situation" else f"condition:{it.get('subtype')}",
            "title": it.get("title"),
            "description": str(it.get("description") or "")[:500] or None,
            "severity": it.get("severity"),
            "planned": it.get("planned"),
            "km_along": round(along / 1000, 1),
            "distance_from_route_m": round(d),
            "lat": it["lat"],
            "lon": it["lng"],
            "source": "SSC zjazdnost.sk",
        })
    return sorted(out, key=lambda r: r["km_along"])


def _roads(route: dict[str, Any]) -> list[str]:
    """Main road numbers in driving order (D1, A6...), from the guidance."""
    seen: list[str] = []
    for ins in ((route.get("guidance") or {}).get("instructions") or []):
        for rn in ins.get("roadNumbers") or []:
            if rn and rn not in seen and not rn.startswith("E") and (rn[:1] in "DAMRSB" or rn[:1].isdigit()):
                seen.append(rn)
    return seen[:10]


def _local(iso: str | None) -> str | None:
    if not iso:
        return None
    try:
        return datetime.fromisoformat(iso).astimezone(TZ).strftime("%H:%M")
    except ValueError:
        return None


def _links(origin: tuple[float, float], dest: tuple[float, float], line: Polyline, pin: bool) -> dict[str, str]:
    g = {"api": "1", "origin": f"{origin[0]},{origin[1]}", "destination": f"{dest[0]},{dest[1]}", "travelmode": "driving"}
    if pin:
        g["waypoints"] = "|".join(f"{lat:.5f},{lng:.5f}" for lat, lng in (line.point_at(1 / 3), line.point_at(2 / 3)))
    return {
        "waze": f"https://waze.com/ul?ll={dest[0]:.6f},{dest[1]:.6f}&navigate=yes",
        "google_maps": "https://www.google.com/maps/dir/?" + urlencode(g, safe=",|"),
    }


def _sk_roads_items() -> list[dict[str, Any]]:
    from services.fetchers._store import _data_lock, latest_data

    with _data_lock:
        layer = latest_data.get("sk_roads")
    if isinstance(layer, dict):
        layer = layer.get("items")
    items = [i for i in layer or [] if i.get("kind") in ("situation", "condition")]
    if items:
        return items
    # The layer is refreshed only while someone has it on; fetch SSC directly, cached 10 min.
    hit = _cached("ssc", 600)
    if hit is not None:
        return hit
    from services.fetchers.slovakia import fetch_ssc_roads, region_bbox

    try:
        return _store("ssc", [i for i in fetch_ssc_roads(region_bbox()) if i.get("kind") in ("situation", "condition")])
    except Exception as e:  # noqa: BLE001 — the TomTom part still answers
        logger.warning("Route check: SSC fetch failed: %s", e)
        return []


def check(origin: str, destination: str, depart_at: str = "", alternatives: int = 2) -> dict[str, Any]:
    if not configured():
        raise RouteError("route checks are not configured (no TomTom key)")
    a, b = geocode(origin), geocode(destination)
    o, d = (a["lat"], a["lon"]), (b["lat"], b["lon"])
    data = _routes(o, d, depart_at.strip(), max(0, min(3, int(alternatives))))
    raw_routes = data.get("routes") or []
    if not raw_routes:
        raise RouteError("no route found")
    sk_items = _sk_roads_items()
    lines = []
    for r in raw_routes:
        pts = [(p["latitude"], p["longitude"]) for leg in r.get("legs") or [] for p in leg.get("points") or []]
        lines.append(Polyline(pts))
    # Incidents once for the union of all routes' corridors.
    boxes: list[tuple[float, float, float, float]] = []
    for line in lines:
        for box in line.chunks():
            if not any(all(abs(x - y) < 0.05 for x, y in zip(box, have)) for have in boxes):
                boxes.append(box)
    incidents: list[dict[str, Any]] = []
    warnings = []
    if len(boxes) > _MAX_CHUNKS:
        warnings.append(f"route is long; traffic incidents checked only on the first {_MAX_CHUNKS} sections")
    for box in boxes[:_MAX_CHUNKS]:
        try:
            incidents.extend(_incidents(box))
        except RouteError as e:
            warnings.append(str(e))
            break
    out_routes = []
    fastest = min((r.get("summary") or {}).get("travelTimeInSeconds") or 0 for r in raw_routes)
    for i, (r, line) in enumerate(zip(raw_routes, lines)):
        s = r.get("summary") or {}
        sections = r.get("sections") or []
        countries = []
        for sec in sections:
            c = sec.get("countryCode")
            if sec.get("sectionType") == "COUNTRY" and c and c not in countries:
                countries.append(c)
        motorway_km = sum(
            line.along[min(len(line.along) - 1, _resampled(line, sec.get("endPointIndex", 0)))]
            - line.along[min(len(line.along) - 1, _resampled(line, sec.get("startPointIndex", 0)))]
            for sec in sections if sec.get("sectionType") == "MOTORWAY"
        ) / 1000
        travel = int(s.get("travelTimeInSeconds") or 0)
        out_routes.append({
            "index": i,
            "label": "fastest" if i == 0 else f"alternative {i}",
            "via": _roads(r),
            "countries": countries,
            "distance_km": round((s.get("lengthInMeters") or 0) / 1000, 1),
            "duration_min": round(travel / 60),
            "extra_vs_fastest_min": round((travel - fastest) / 60),
            "traffic_delay_min": round((s.get("trafficDelayInSeconds") or 0) / 60),
            "without_traffic_min": round((s.get("noTrafficTravelTimeInSeconds") or 0) / 60) or None,
            "usual_min": round((s.get("historicTrafficTravelTimeInSeconds") or 0) / 60) or None,
            "departure": _local(s.get("departureTime")),
            "arrival": _local(s.get("arrivalTime")),
            "motorway_km": round(motorway_km),
            "toll_sections": any(sec.get("sectionType") == "TOLL_ROAD" for sec in sections),
            "incidents": incidents_on_route(line, incidents),
            "slovak_road_reports": sk_roads_on_route(line, sk_items),
            "links": _links(o, d, line, pin=i > 0),
            "polyline": [[round(lat, 5), round(lng, 5)] for lat, lng in _thin(line.pts, 400)],
        })
    return {
        "origin": a,
        "destination": b,
        "checked_at": datetime.now(TZ).strftime("%Y-%m-%d %H:%M"),
        "routes": out_routes,
        "warnings": warnings,
        "notes": [
            "Waze opens with the destination only and picks its own route; "
            "Google Maps links of alternatives pin the route with two waypoints.",
            "Slovak road reports are point locations within 250 m of the route, and an incident marked "
            "on_route=near may be on a crossing road or ramp: check the description and road.",
        ],
        "source": SOURCE,
    }


def _resampled(line: Polyline, src: int) -> int:
    """Index in the resampled polyline of the original point ``src``."""
    lo, hi = 0, len(line.src_index) - 1
    while lo < hi:
        mid = (lo + hi) // 2
        if line.src_index[mid] < src:
            lo = mid + 1
        else:
            hi = mid
    return lo


def _thin(pts: list[tuple[float, float]], n: int) -> list[tuple[float, float]]:
    if len(pts) <= n:
        return pts
    step = len(pts) / n
    out = [pts[int(i * step)] for i in range(n)]
    out.append(pts[-1])
    return out
