"""Coordinates for bus stops that Slovak timetables publish without them.

The regional bus feeds converted from the national timetable system (CIS CP,
via transiq) leave about a third of their stops at (-1, -1). Their names
follow the CIS pattern "Town,Part,Stop" ("Nitra,,Braneckého",
"Alekšince,,obchod", "Nitra,Mlynárce"), so a stop can be found again in
OpenStreetMap: first the town (place nodes), then a bus stop with the same
name near it, and failing that the town or town-part itself, which for a
village stop is only a few hundred metres off.

OSM bus stops and places for Slovakia are fetched weekly from Overpass and
cached on disk.
"""

from __future__ import annotations

import json
import logging
import math
import re
import threading
import time
import unicodedata
from pathlib import Path
from typing import Any
from urllib.parse import quote

from services.network_utils import fetch_with_curl

logger = logging.getLogger(__name__)

_CACHE_FILE = Path(__file__).resolve().parents[2] / "data" / "sk_bus_stops.json"
_REFRESH_S = 7 * 24 * 60 * 60
_RETRY_S = 6 * 60 * 60
QUERY = (
    "[out:json][timeout:180];"
    'area["ISO3166-1"="SK"][admin_level=2]->.sk;'
    "("
    'node["highway"="bus_stop"](area.sk);'
    'node["public_transport"="platform"]["bus"="yes"](area.sk);'
    'node["public_transport"="platform"]["trolleybus"="yes"](area.sk);'
    'node["railway"="tram_stop"](area.sk);'
    'nwr["amenity"="bus_station"](area.sk);'
    'node["place"~"^(city|town|village|hamlet|suburb|quarter|neighbourhood|locality|isolated_dwelling)$"](area.sk);'
    ");out center;"
)
_STOP_RADIUS_KM = 6.0
_TOWN_FROM_REGION_KM = 80.0

# CIS abbreviations -> the words OSM names use.
_ABBREVIATIONS = (
    (r"\bžst\b\.?", "železničná stanica"),
    (r"\bžel\.\s*st\b\.?", "železničná stanica"),
    (r"\bžel\.\s*zast\b\.?", "železničná zastávka"),
    (r"\bas\b", "autobusová stanica"),
    (r"\bauto\.\s*st\b\.?", "autobusová stanica"),
    (r"\brázc\b\.?", "rázcestie"),
    (r"\bnám\b\.", "námestie"),
    (r"\bocú\b", "obecný úrad"),
    (r"\bmsú\b", "mestský úrad"),
    (r"\bzš\b", "základná škola"),
    (r"\bžst\b", "železničná stanica"),
)

_lock = threading.Lock()
_index: dict[str, Any] = {"stops": None, "display": None, "places": None, "named": None, "loaded_at": 0.0, "tried_at": 0.0}


def norm(text: str) -> str:
    text = unicodedata.normalize("NFKD", text.lower())
    return "".join(c for c in text if c.isalnum())


def _expand(text: str) -> list[str]:
    """The text plus its spelled-out form (abbreviations, "n." for nad/pod)."""
    low = text.lower().strip()
    out = {low}
    full = low
    for pattern, repl in _ABBREVIATIONS:
        full = re.sub(pattern, repl, full)
    out.add(full)
    for word in ("nad", "pod", "pri"):
        out.add(re.sub(r"\b(n|p)\.\s*", f"{word} ", full))
    return [x for x in out if x]


def split_cis(name: str) -> tuple[str, list[str]]:
    """'Nitra,,Braneckého' -> ('Nitra', ['Braneckého']); 'Nitra,Mlynárce' -> ('Nitra', ['Mlynárce'])."""
    parts = [p.strip() for p in name.split(",")]
    return parts[0], [p for p in parts[1:] if p]


def _cell(lat: float, lon: float) -> tuple[int, int]:
    return int(math.floor(lat / 0.05)), int(math.floor(lon / 0.05))


def _km(lat1: float, lon1: float, lat2: float, lon2: float) -> float:
    dy = (lat2 - lat1) * 111.32
    dx = (lon2 - lon1) * 111.32 * math.cos(math.radians((lat1 + lat2) / 2))
    return math.hypot(dx, dy)


class Index:
    """Name lookups over OSM bus stops and places."""

    def __init__(self, stops: list[list[Any]], places: list[list[Any]]):
        # Stops bucketed on a 0.05-degree grid: (lookup keys, village prefix, lat, lon).
        self.grid: dict[tuple[int, int], list[tuple[tuple[str, ...], str, float, float]]] = {}
        for name, lat, lon in stops:
            keys = {norm(name)}
            prefix = ""
            if "," in name:
                head, tail = name.split(",", 1)
                prefix = norm(head)
                keys.add(norm(tail))  # "Alekšince, obchod" -> "obchod"
            keys.discard("")
            if keys:
                self.grid.setdefault(_cell(lat, lon), []).append((tuple(keys), prefix, lat, lon))
        self.places: dict[str, list[tuple[float, float]]] = {}
        for name, lat, lon in places:
            k = norm(name)
            if k:
                self.places.setdefault(k, []).append((lat, lon))

    def place(self, name: str, near: tuple[float, float], max_km: float) -> tuple[float, float] | None:
        best = None
        for variant in _expand(name):
            for pt in self.places.get(norm(variant), []):
                d = _km(near[0], near[1], *pt)
                if d <= max_km and (best is None or d < best[0]):
                    best = (d, pt)
        return best[1] if best else None

    def stop(
        self, names: list[str], near: tuple[float, float], max_km: float, town: str = ""
    ) -> tuple[float, float] | None:
        """Nearest OSM stop called like any of ``names``; exact names first, then containment.
        A stop named "Village, ..." only counts for that village."""
        town_key = norm(town)
        wanted = {norm(v) for n in names for v in _expand(n)}
        wanted.discard("")
        if not wanted:
            return None
        ci, cj = _cell(*near)
        span = int(max_km / 5.5) + 1  # a cell is ~5.5 km north-south, less east-west
        nearby = [
            (keys, lat, lon)
            for i in range(ci - span, ci + span + 1)
            for j in range(cj - span * 2, cj + span * 2 + 1)
            for keys, prefix, lat, lon in self.grid.get((i, j), ())
            if not (prefix and town_key and prefix != town_key and not prefix.startswith(town_key))
        ]
        for exact in (True, False):
            best = None
            for keys, lat, lon in nearby:
                if exact:
                    hit = any(k in wanted for k in keys)
                else:
                    hit = any(len(w) >= 5 and w in k for w in wanted for k in keys)
                if not hit:
                    continue
                d = _km(near[0], near[1], lat, lon)
                if d <= max_km and (best is None or d < best[0]):
                    best = (d, (lat, lon))
            if best:
                return best[1]
        return None

    def resolve(self, cis_name: str, region: tuple[float, float]) -> tuple[float, float] | None:
        """Coordinates for a CIS stop name, searching near ``region`` (the feed's known stops)."""
        town, rest = split_cis(cis_name)
        town_pt = self.place(town, region, _TOWN_FROM_REGION_KM)
        if town_pt is None:
            return None
        if rest:
            stop_names = [rest[-1], " ".join(rest), f"{town} {rest[-1]}"]
            hit = self.stop(stop_names, town_pt, _STOP_RADIUS_KM, town)
            if hit:
                return hit
            part = self.place(rest[0], town_pt, _STOP_RADIUS_KM)
            if part:
                return part
        else:
            hit = self.stop([town], town_pt, 2.0, town)
            if hit:
                return hit
        return town_pt


def parse_overpass(elements: list[dict[str, Any]]) -> dict[str, list[list[Any]]]:
    stops, places, stations = [], [], []
    for el in elements:
        tags = el.get("tags") or {}
        name = (tags.get("name") or "").strip()
        lat = el.get("lat", (el.get("center") or {}).get("lat"))
        lon = el.get("lon", (el.get("center") or {}).get("lon"))
        if not name or lat is None or lon is None:
            continue
        row = [name, round(float(lat), 6), round(float(lon), 6)]
        if "place" in tags:
            places.append(row)
        elif tags.get("amenity") == "bus_station":
            stations.append(row)
        else:
            stops.append(row)
    return {"stops": stops, "places": places, "stations": stations}


def _dedupe(rows: list[list[Any]], within_km: float = 0.04) -> list[list[Any]]:
    """One point per stop: OSM often has a platform and a stop node side by side."""
    seen: dict[tuple[str, int, int], list[list[Any]]] = {}
    out = []
    for row in rows:
        name, lat, lon = row
        key = (norm(name), *_cell(lat, lon))
        if any(_km(lat, lon, o[1], o[2]) <= within_km for o in seen.get(key, ())):
            continue
        seen.setdefault(key, []).append(row)
        out.append(row)
    return out


def in_bbox(s: float, w: float, n: float, e: float, include_stops: bool, limit: int = 4000) -> dict[str, Any]:
    """Bus stations (always) and stops (when asked) inside a bounding box, for the map."""
    data = _index["display"]
    if data is None:
        get_index()
        data = _index["display"]
    if data is None:
        return {"stations": [], "stops": [], "truncated": False}

    def pick(rows: list[list[Any]], cap: int) -> tuple[list[dict[str, Any]], bool]:
        out = []
        for name, lat, lon in rows:
            if s <= lat <= n and w <= lon <= e:
                if len(out) >= cap:
                    return out, True
                out.append({"name": name, "lat": lat, "lng": lon})
        return out, False

    stations, _ = pick(data["stations"], 500)
    stops, truncated = pick(data["stops"], limit) if include_stops else ([], False)
    return {"stations": stations, "stops": stops, "truncated": truncated}


def _download() -> dict[str, list[list[Any]]]:
    from services.fetchers.slovakia import OVERPASS_URLS
    from services.network_utils import outbound_user_agent

    errors = []
    for base in reversed(OVERPASS_URLS):  # the mirror is less often at capacity
        try:
            resp = fetch_with_curl(
                f"{base}?data={quote(QUERY, safe='')}",
                timeout=200,
                headers={"User-Agent": outbound_user_agent("sk-bus-stops"), "Accept": "application/json"},
            )
            if resp.status_code != 200:
                raise ConnectionError(f"HTTP {resp.status_code}")
            data = parse_overpass(resp.json().get("elements") or [])
            if len(data["stops"]) < 1000 or len(data["places"]) < 1000:
                raise ValueError(f"only {len(data['stops'])} stops, {len(data['places'])} places")
            return data
        except Exception as e:  # noqa: BLE001 — try the next instance
            errors.append(f"{base}: {e}")
    raise ConnectionError("; ".join(errors))


def _use(data: dict[str, Any], loaded_at: float) -> None:
    _index.update(
        stops=Index(data["stops"], data["places"]),
        display={"stops": _dedupe(data["stops"]), "stations": _dedupe(data.get("stations") or [], 0.2)},
        places=data["places"],
        named=None,
        loaded_at=loaded_at,
    )


def _words_match(words: list[str], name: str) -> bool:
    """Every query word starts a word of the name, or an abbreviated name word starts it."""
    have = [norm(w) for w in re.split(r"[\s,.]+", name) if norm(w)]
    return all(any(h.startswith(w) or (len(h) >= 3 and w.startswith(h)) for h in have) for w in words)


def find_stops(query: str, town: str = "", limit: int = 8) -> list[dict[str, Any]]:
    """OSM stops whose name matches ``query`` (accents and case ignored), exact names first;
    with ``town`` only stops within 10 km of that place. Platforms of one stop are merged."""
    if _index["display"] is None:
        get_index()
    display, index = _index["display"], _index["stops"]
    want = norm(query)
    if not display or not want:
        return []
    centres = index.places.get(norm(town), []) if (town and index) else []
    if town and not centres:
        return []
    words = [norm(w) for w in re.split(r"[\s,.]+", query) if norm(w)]
    hits: list[tuple[int, float, list[Any]]] = []
    for row in display["stops"]:
        key = norm(row[0])
        tail = norm(row[0].split(",", 1)[1]) if "," in row[0] else key
        if want in key:
            rank = 0 if want in (key, tail) else 1
        elif words and _words_match(words, row[0]):
            rank = 2  # "Hodžovo námestie" finds "Hodžovo nám."
        else:
            continue
        dist = min((_km(row[1], row[2], *c) for c in centres), default=0.0)
        if centres and dist > 10:
            continue
        hits.append((rank, dist, row))
    hits.sort(key=lambda h: (h[0], h[1], h[2][0]))
    out: list[dict[str, Any]] = []
    for _rank, _dist, (name, lat, lon) in hits:
        if any(o["name"] == name and _km(lat, lon, o["lat"], o["lng"]) < 0.3 for o in out):
            continue
        out.append({"name": name, "lat": lat, "lng": lon})
        if len(out) >= limit:
            break
    return out


def nearest_names(lat: float, lon: float, stop_km: float = 0.4, place_km: float = 3.0) -> dict[str, Any]:
    """The closest OSM stop (within ``stop_km``) and place (within ``place_km``) to a point."""
    if _index["display"] is None:
        get_index()
    with _lock:
        named = _index.get("named")
        if named is None and _index["display"] is not None:
            named = {"stops": {}, "places": {}}
            for kind, rows in (("stops", _index["display"]["stops"]), ("places", _index.get("places") or [])):
                for row in rows:
                    named[kind].setdefault(_cell(row[1], row[2]), []).append(row)
            _index["named"] = named
    if not named:
        return {}
    out: dict[str, Any] = {}
    ci, cj = _cell(lat, lon)
    for kind, limit in (("stops", stop_km), ("places", place_km)):
        best = None
        for i in (ci - 1, ci, ci + 1):
            for j in (cj - 1, cj, cj + 1):
                for name, plat, plon in named[kind].get((i, j), ()):
                    d = _km(lat, lon, plat, plon)
                    if d <= limit and (best is None or d < best[0]):
                        best = (d, name)
        if best and kind == "stops":
            out["near_stop"] = best[1]
            out["near_stop_m"] = round(best[0] * 1000)
        elif best:
            out["near_place"] = best[1]
    return out


def get_index() -> Index | None:
    """The stop index, or None when OSM data is not available yet."""
    with _lock:
        now = time.time()
        if _index["stops"] is None:
            try:
                data = json.loads(_CACHE_FILE.read_text(encoding="utf-8"))
                _use(data, float(data.get("fetched_at") or 0) if "stations" in data else 0.0)
            except (OSError, ValueError, KeyError):
                pass
        stale = now - _index["loaded_at"] > _REFRESH_S
        if (stale or _index["stops"] is None) and now - _index["tried_at"] > _RETRY_S:
            _index["tried_at"] = now
            try:
                data = _download()
                _CACHE_FILE.parent.mkdir(parents=True, exist_ok=True)
                _CACHE_FILE.write_text(json.dumps({"fetched_at": now, **data}, ensure_ascii=False), encoding="utf-8")
                _use(data, now)
                logger.info(
                    "SK bus stops: %s stops, %s stations, %s places from OSM",
                    len(data["stops"]), len(data["stations"]), len(data["places"]),
                )
            except Exception as e:  # noqa: BLE001
                logger.warning("SK bus stops: Overpass failed: %s", e)
        return _index["stops"]
