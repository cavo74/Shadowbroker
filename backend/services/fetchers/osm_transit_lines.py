"""City transport lines at a stop, and their routes, from OpenStreetMap.

Several Slovak cities (Nitra among them) publish no open timetable, but
OpenStreetMap maps their bus, trolleybus and tram lines as route relations
with the stops they serve (network "MHD Nitra", "MHD Žilina", ...). That
gives which lines stop where and the path each one takes, though no times.

The relations and their stop nodes for Slovakia are fetched weekly from
Overpass in a background thread and cached on disk; a route's path is
fetched on demand when someone opens it and kept in memory.
"""

from __future__ import annotations

import json
import logging
import math
import re
import threading
import time
from pathlib import Path
from typing import Any
from urllib.parse import quote

from services.network_utils import fetch_with_curl

logger = logging.getLogger(__name__)

_CACHE_FILE = Path(__file__).resolve().parents[2] / "data" / "sk_transit_lines.json"
_REFRESH_S = 7 * 24 * 60 * 60
_RETRY_S = 6 * 60 * 60
_NEAR_M = 60
_SHAPE_TTL_S = 7 * 24 * 60 * 60
_MAX_IDS = 12
QUERY = (
    "[out:json][timeout:180];"
    'area["ISO3166-1"="SK"][admin_level=2]->.sk;'
    'rel["type"="route"]["route"~"^(bus|trolleybus|tram)$"]["network"~"MHD|IDS",i](area.sk)->.r;'
    ".r out body;"
    'node(r.r:"platform");out skel;'
    'node(r.r:"stop");out skel;'
    'node(r.r:"platform_entry_only");out skel;'
    'node(r.r:"platform_exit_only");out skel;'
)
_STOP_ROLES = {"platform", "stop", "platform_entry_only", "platform_exit_only", "stop_entry_only", "stop_exit_only"}

_lock = threading.Lock()
_state: dict[str, Any] = {"index": None, "loaded_at": 0.0, "tried_at": 0.0, "loading": False}
_shapes: dict[tuple[int, ...], tuple[float, dict[str, Any]]] = {}


def _cell(lat: float, lon: float) -> tuple[int, int]:
    return int(math.floor(lat / 0.01)), int(math.floor(lon / 0.01))


def _m(lat1: float, lon1: float, lat2: float, lon2: float) -> float:
    dy = (lat2 - lat1) * 111320
    dx = (lon2 - lon1) * 111320 * math.cos(math.radians((lat1 + lat2) / 2))
    return math.hypot(dx, dy)


def parse_overpass(elements: list[dict[str, Any]]) -> dict[str, Any]:
    """Compact form: routes by id and stop nodes with the routes that serve them."""
    coords: dict[int, tuple[float, float]] = {}
    for el in elements:
        if el.get("type") == "node" and el.get("lat") is not None:
            coords[int(el["id"])] = (round(float(el["lat"]), 6), round(float(el["lon"]), 6))
    routes: dict[str, dict[str, Any]] = {}
    served: dict[int, set[int]] = {}
    for el in elements:
        if el.get("type") != "relation":
            continue
        tags = el.get("tags") or {}
        ref = (tags.get("ref") or "").strip()
        if not ref:
            continue
        rid = int(el["id"])
        routes[str(rid)] = {
            "ref": ref,
            "mode": tags.get("route") or "bus",
            "network": (tags.get("network") or "").split(";")[0].strip(),
            "to": (tags.get("to") or "").strip(),
            "from": (tags.get("from") or "").strip(),
            "colour": (tags.get("colour") or "").strip(),
        }
        for m in el.get("members") or []:
            if m.get("type") == "node" and m.get("role") in _STOP_ROLES:
                served.setdefault(int(m["ref"]), set()).add(rid)
    stops = [[*coords[n], sorted(rids)] for n, rids in served.items() if n in coords]
    return {"routes": routes, "stops": stops}


class Index:
    def __init__(self, data: dict[str, Any]):
        self.routes: dict[int, dict[str, Any]] = {int(k): v for k, v in data["routes"].items()}
        self.grid: dict[tuple[int, int], list[tuple[float, float, list[int]]]] = {}
        for lat, lon, rids in data["stops"]:
            self.grid.setdefault(_cell(lat, lon), []).append((lat, lon, rids))

    def lines_near(self, lat: float, lng: float, within_m: float = _NEAR_M) -> list[dict[str, Any]]:
        """Lines serving stops within ``within_m``, one entry per line number and mode."""
        ci, cj = _cell(lat, lng)
        rids: set[int] = set()
        for i in (ci - 1, ci, ci + 1):
            for j in (cj - 1, cj, cj + 1):
                for slat, slon, ids in self.grid.get((i, j), ()):
                    if _m(lat, lng, slat, slon) <= within_m:
                        rids.update(ids)
        lines: dict[tuple[str, str, str], dict[str, Any]] = {}
        for rid in rids:
            r = self.routes.get(rid)
            if not r:
                continue
            key = (r["network"], r["mode"], r["ref"])
            line = lines.setdefault(key, {
                "ref": r["ref"], "mode": r["mode"], "network": r["network"],
                "colour": r["colour"], "to": [], "route_ids": [],
            })
            if r["to"] and r["to"] not in line["to"]:
                line["to"].append(r["to"])
            line["route_ids"].append(rid)
        out = list(lines.values())
        for line in out:
            line["to"].sort()
            line["route_ids"].sort()
        out.sort(key=lambda x: (x["network"], _natural(x["ref"])))
        return out


def _natural(ref: str) -> tuple[Any, ...]:
    return tuple(int(p) if p.isdigit() else p for p in re.split(r"(\d+)", ref.upper()) if p)


def _overpass(query: str, timeout: int) -> dict[str, Any]:
    from services.fetchers.slovakia import OVERPASS_URLS
    from services.network_utils import outbound_user_agent

    errors = []
    for base in OVERPASS_URLS:
        try:
            resp = fetch_with_curl(
                f"{base}?data={quote(query, safe='')}",
                timeout=timeout,
                headers={"User-Agent": outbound_user_agent("sk-transit-lines"), "Accept": "application/json"},
            )
            if resp.status_code != 200:
                raise ConnectionError(f"HTTP {resp.status_code}")
            return resp.json()
        except Exception as e:  # noqa: BLE001 — try the next instance
            errors.append(f"{base}: {e}")
    raise ConnectionError("; ".join(errors))


def _refresh() -> None:
    try:
        data = parse_overpass(_overpass(QUERY, 200).get("elements") or [])
        if len(data["routes"]) < 200:
            raise ValueError(f"only {len(data['routes'])} routes")
        now = time.time()
        _CACHE_FILE.parent.mkdir(parents=True, exist_ok=True)
        _CACHE_FILE.write_text(json.dumps({"fetched_at": now, **data}, ensure_ascii=False), encoding="utf-8")
        with _lock:
            _state.update(index=Index(data), loaded_at=now)
        logger.info("SK transit lines: %s routes, %s stops from OSM", len(data["routes"]), len(data["stops"]))
    except Exception as e:  # noqa: BLE001
        logger.warning("SK transit lines: Overpass failed: %s", e)
    finally:
        with _lock:
            _state["loading"] = False


def get_index() -> tuple[Index | None, bool]:
    """The line index (None until loaded) and whether a download is running."""
    with _lock:
        now = time.time()
        if _state["index"] is None and not _state["loaded_at"]:
            try:
                data = json.loads(_CACHE_FILE.read_text(encoding="utf-8"))
                _state.update(index=Index(data), loaded_at=float(data.get("fetched_at") or 0) or 1.0)
            except (OSError, ValueError, KeyError):
                pass
        stale = now - _state["loaded_at"] > _REFRESH_S
        if stale and not _state["loading"] and now - _state["tried_at"] > _RETRY_S:
            _state.update(tried_at=now, loading=True)
            threading.Thread(target=_refresh, name="sk-transit-lines", daemon=True).start()
        return _state["index"], _state["loading"]


def lines_at(lat: float, lng: float) -> dict[str, Any]:
    index, loading = get_index()
    if index is None:
        return {"lines": [], "loading": loading}
    return {"lines": index.lines_near(lat, lng), "loading": False}


def parse_shape(elements: list[dict[str, Any]]) -> dict[str, Any]:
    """Ways of the routes as LineStrings and their stops as points (GeoJSON)."""
    features = []
    seen_ways: set[int] = set()
    for el in elements:
        if el.get("type") == "way" and el.get("geometry") and int(el["id"]) not in seen_ways:
            seen_ways.add(int(el["id"]))
            coords = [[round(p["lon"], 6), round(p["lat"], 6)] for p in el["geometry"]]
            if len(coords) >= 2:
                features.append({"type": "Feature", "geometry": {"type": "LineString", "coordinates": coords},
                                 "properties": {"kind": "path"}})
    seen_stops: set[tuple[float, float]] = set()
    for el in elements:
        if el.get("type") == "node" and el.get("lat") is not None:
            pt = (round(el["lon"], 6), round(el["lat"], 6))
            if pt in seen_stops:
                continue
            seen_stops.add(pt)
            features.append({"type": "Feature", "geometry": {"type": "Point", "coordinates": list(pt)},
                             "properties": {"kind": "stop", "name": (el.get("tags") or {}).get("name", "")}})
    return {"type": "FeatureCollection", "features": features}


def route_shape(route_ids: list[int]) -> dict[str, Any]:
    ids = tuple(sorted({int(i) for i in route_ids if int(i) > 0}))[:_MAX_IDS]
    if not ids:
        return {"status": "error", "shape": None}
    hit = _shapes.get(ids)
    if hit and time.time() - hit[0] < _SHAPE_TTL_S:
        return {"status": "ok", "shape": hit[1]}
    id_list = ",".join(str(i) for i in ids)
    query = (
        f"[out:json][timeout:60];rel(id:{id_list})->.r;"
        "way(r.r);out geom;"
        'node(r.r:"platform");out body;'
        'node(r.r:"stop");out body;'
    )
    try:
        shape = parse_shape(_overpass(query, 70).get("elements") or [])
    except Exception as e:  # noqa: BLE001
        logger.warning("SK transit route shape: %s", e)
        return {"status": "error", "shape": None}
    _shapes[ids] = (time.time(), shape)
    if len(_shapes) > 300:
        for k in sorted(_shapes, key=lambda k: _shapes[k][0])[:100]:
            _shapes.pop(k, None)
    return {"status": "ok", "shape": shape}
