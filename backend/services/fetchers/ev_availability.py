"""Live EV charger availability from TomTom, looked up on demand.

Slovakia publishes no open charger status, so availability comes from
TomTom's EV Charging Stations Availability API (aggregated per connector
type and power, refreshed every few minutes). A lookup is two calls: a POI
search near the OSM charger (category 7309) for TomTom's availability id,
then the availability itself. Ids are cached for a day and answers for
three minutes, so a busy day stays well inside the free 2,500 calls.

Needs TOMTOM_API_KEY; without it every lookup answers {"status": "no_key"}.
"""

from __future__ import annotations

import logging
import math
import os
import threading
import time
from typing import Any

import requests

logger = logging.getLogger(__name__)

SEARCH_URL = "https://api.tomtom.com/search/2/nearbySearch/.json"
AVAILABILITY_URL = "https://api.tomtom.com/search/2/chargingAvailability.json"
EV_CATEGORY = "7309"
_SEARCH_RADIUS_M = 300  # OSM and TomTom points of one site can sit ~200 m apart
_NEAREST_MAX_M = 150  # without an operator match, only trust a charger this close
_ID_TTL_S = 24 * 60 * 60
_STATUS_TTL_S = 3 * 60
_TIMEOUT = 12

_lock = threading.Lock()
_ids: dict[tuple[float, float, str], tuple[float, dict[str, Any] | None]] = {}
_answers: dict[str, tuple[float, dict[str, Any]]] = {}
_http = requests.Session()

# TomTom connector types -> the groups the energy layer uses.
CONNECTOR_GROUPS = {
    "IEC62196Type2CCS": "ccs",
    "IEC62196Type1CCS": "ccs",
    "IEC62196Type2Outlet": "type2",
    "IEC62196Type2CableAttached": "type2",
    "IEC62196Type1": "type1",
    "Chademo": "chademo",
    "Tesla": "tesla",
    "StandardHouseholdCountrySpecific": "schuko",
    "IEC60309AC1PhaseBlue": "cee",
    "IEC60309AC3PhaseRed": "cee",
}


def _key() -> str:
    return os.environ.get("TOMTOM_API_KEY", "").strip()


def _headers() -> dict[str, str]:
    from services.network_utils import outbound_user_agent

    return {"User-Agent": outbound_user_agent("ev-availability"), "Accept": "application/json"}


def _dist_m(lat1: float, lon1: float, lat2: float, lon2: float) -> float:
    r = 6371000.0
    p1, p2 = math.radians(lat1), math.radians(lat2)
    dp, dl = p2 - p1, math.radians(lon2 - lon1)
    a = math.sin(dp / 2) ** 2 + math.cos(p1) * math.cos(p2) * math.sin(dl / 2) ** 2
    return 2 * r * math.asin(math.sqrt(a))


def _norm(text: str) -> str:
    return "".join(ch for ch in text.lower() if ch.isalnum())


def _same_operator(operator: str, names: list[str]) -> bool:
    want = _norm(operator)
    if len(want) < 3:
        return False
    return any(n and (want in n or n in want) for n in (_norm(x) for x in names) if len(n) >= 3)


def pick_station(
    results: list[dict[str, Any]], lat: float, lng: float, operator: str = ""
) -> dict[str, Any] | None:
    """The TomTom charger behind an OSM one: the nearest with the same operator
    within the search radius, otherwise the nearest within _NEAREST_MAX_M."""
    matched = [s for s in _candidates(results, lat, lng) if operator and _same_operator(operator, s["names"])]
    pool = matched or [s for s in _candidates(results, lat, lng) if s["distance_m"] <= _NEAREST_MAX_M]
    if not pool:
        return None
    best = min(pool, key=lambda s: s["distance_m"])
    return {k: best[k] for k in ("availability_id", "name", "operator", "distance_m")}


def _candidates(results: list[dict[str, Any]], lat: float, lng: float) -> list[dict[str, Any]]:
    out = []
    for r in results:
        cid = ((r.get("dataSources") or {}).get("chargingAvailability") or {}).get("id")
        pos = r.get("position") or {}
        if not cid or pos.get("lat") is None:
            continue
        poi = r.get("poi") or {}
        brands = [b.get("name", "") for b in poi.get("brands") or []]
        out.append({
            "availability_id": cid,
            "name": poi.get("name") or "",
            "operator": ", ".join(brands),
            "names": [poi.get("name") or "", *brands],
            "distance_m": round(_dist_m(lat, lng, float(pos["lat"]), float(pos["lon"]))),
        })
    return out


def parse_availability(body: dict[str, Any]) -> list[dict[str, Any]]:
    out = []
    for c in body.get("connectors") or []:
        cur = (c.get("availability") or {}).get("current") or {}
        out.append({
            "type": c.get("type") or "",
            "group": CONNECTOR_GROUPS.get(c.get("type") or "", "other"),
            "total": int(c.get("total") or 0),
            "available": int(cur.get("available") or 0),
            "occupied": int(cur.get("occupied") or 0),
            "reserved": int(cur.get("reserved") or 0),
            "out_of_service": int(cur.get("outOfService") or 0),
            "unknown": int(cur.get("unknown") or 0),
            "power_kw": sorted({float(p["powerKW"]) for p in (c.get("availability") or {}).get("perPowerLevel") or [] if p.get("powerKW")}),
        })
    return out


def _station_for(lat: float, lng: float, operator: str, key: str) -> dict[str, Any] | None:
    cache_key = (round(lat, 4), round(lng, 4), _norm(operator))
    hit = _ids.get(cache_key)
    if hit and time.time() - hit[0] < _ID_TTL_S:
        return hit[1]
    resp = _http.get(
        SEARCH_URL,
        params={"key": key, "lat": lat, "lon": lng, "radius": _SEARCH_RADIUS_M, "categorySet": EV_CATEGORY, "limit": 10},
        headers=_headers(),
        timeout=_TIMEOUT,
    )
    if resp.status_code != 200:
        raise ConnectionError(f"TomTom search HTTP {resp.status_code}")
    station = pick_station(resp.json().get("results") or [], lat, lng, operator)
    _ids[cache_key] = (time.time(), station)
    return station


def charger_availability(lat: float, lng: float, operator: str = "") -> dict[str, Any]:
    key = _key()
    if not key:
        return {"status": "no_key"}
    try:
        with _lock:
            station = _station_for(lat, lng, operator[:60], key)
            if not station:
                return {"status": "not_found"}
            cid = station["availability_id"]
            hit = _answers.get(cid)
            if hit and time.time() - hit[0] < _STATUS_TTL_S:
                return hit[1]
            resp = _http.get(
                AVAILABILITY_URL,
                params={"key": key, "chargingAvailability": cid},
                headers=_headers(),
                timeout=_TIMEOUT,
            )
            if resp.status_code != 200:
                raise ConnectionError(f"TomTom availability HTTP {resp.status_code}")
            connectors = parse_availability(resp.json())
            answer = {
                "status": "ok" if connectors else "no_data",
                "name": station["name"],
                "operator": station["operator"],
                "distance_m": station["distance_m"],
                "connectors": connectors,
                "available": sum(c["available"] for c in connectors),
                "total": sum(c["total"] for c in connectors),
                "checked_at": int(time.time()),
                "source": "TomTom",
            }
            _answers[cid] = (time.time(), answer)
            return answer
    except Exception as e:  # noqa: BLE001 — never echo the URL, it holds the key
        logger.warning("EV availability: %s", str(e) if "key=" not in str(e) else type(e).__name__)
        return {"status": "error"}
