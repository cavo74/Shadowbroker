"""Fuel stations and EV charging points in Slovakia from OpenStreetMap.

Slovakia publishes neither station fuel prices nor live charger availability
as open data (the AFIR national access point is not public yet), so this
layer is static: where the stations are, which fuels and connectors they
offer, charger power and opening hours, refreshed once a day from Overpass.
"""

from __future__ import annotations

import json
import logging
import re
import time
from pathlib import Path
from typing import Any
from urllib.parse import quote

from services.fetchers._store import _data_lock, _mark_fresh, latest_data
from services.network_utils import fetch_with_curl

logger = logging.getLogger(__name__)

_REFRESH_S = 24 * 60 * 60
_STALE_MAX_S = 30 * 24 * 60 * 60
_CACHE_FILE = Path(__file__).resolve().parents[2] / "data" / "sk_energy_stations.json"
_cache: dict[str, Any] = {"fetched_at": 0.0, "items": []}

QUERY = (
    "[out:json][timeout:120];"
    'area["ISO3166-1"="SK"][admin_level=2]->.sk;'
    '(nwr["amenity"="fuel"](area.sk);nwr["amenity"="charging_station"](area.sk););'
    "out center tags;"
)

# OSM fuel:* keys -> filter groups shown in the dashboard.
FUEL_GROUPS = {
    "petrol": ("octane_95", "octane_98", "octane_100", "octane_91", "e10", "e5", "vpower"),
    "diesel": ("diesel", "GTL_diesel", "HGV_diesel", "v-power_diesel", "diesel_plus", "biodiesel"),
    "lpg": ("lpg",),
    "cng": ("cng", "biogas"),
    "adblue": ("adblue",),
}
# OSM socket:* keys -> connector groups.
SOCKET_GROUPS = {
    "ccs": ("type2_combo", "ccs"),
    "type2": ("type2", "type2_cable"),
    "chademo": ("chademo",),
    "tesla": ("tesla_supercharger", "tesla_destination", "tesla"),
    "schuko": ("schuko", "typee"),
}
_KW = re.compile(r"(\d+(?:[.,]\d+)?)\s*(kW|W)?", re.I)


def _kw(value: str | None) -> float | None:
    """Largest power in an OSM output value ("400 kW;320 kW", "22", "3700 W")."""
    best = None
    for num, unit in _KW.findall(value or ""):
        kw = float(num.replace(",", "."))
        if unit and unit.lower() == "w" or kw > 1000:
            kw /= 1000
        if best is None or kw > best:
            best = kw
    return round(best, 1) if best else None


def _count(value: str | None) -> int:
    try:
        return max(1, int(str(value).split(";")[0]))
    except (TypeError, ValueError):
        return 1


def _point(el: dict[str, Any]) -> tuple[float, float] | None:
    lat = el.get("lat", (el.get("center") or {}).get("lat"))
    lng = el.get("lon", (el.get("center") or {}).get("lon"))
    if lat is None or lng is None:
        return None
    return round(float(lat), 6), round(float(lng), 6)


def _fuel(el: dict[str, Any], tags: dict[str, str]) -> dict[str, Any] | None:
    pt = _point(el)
    if not pt:
        return None
    fuels = [g for g, keys in FUEL_GROUPS.items() if any(tags.get(f"fuel:{k}") == "yes" for k in keys)]
    known = any(k.startswith("fuel:") for k in tags)
    if not any(g in fuels for g in ("petrol", "diesel")) and not (known and fuels):
        # Practically every Slovak station sells both; OSM often omits it.
        fuels = ["petrol", "diesel"] + fuels
    brand = tags.get("brand") or tags.get("operator") or ""
    sockets = {}
    if tags.get("fuel:electricity") == "yes":
        sockets["type2"] = 1
    return {
        "id": f"osm-{el.get('type', 'node')}-{el.get('id')}",
        "kind": "fuel",
        "name": tags.get("name") or brand or "Čerpacia stanica",
        "brand": brand,
        "lat": pt[0],
        "lng": pt[1],
        "fuels": fuels,
        "fuels_listed": known,
        "sockets": sockets,
        "max_kw": None,
        "opening_hours": tags.get("opening_hours") or "",
        "shop": tags.get("shop") == "convenience" or tags.get("shop") == "yes",
        "address": ", ".join(p for p in (tags.get("addr:street"), tags.get("addr:city")) if p),
        "source": "OpenStreetMap",
    }


def _charger(el: dict[str, Any], tags: dict[str, str]) -> dict[str, Any] | None:
    pt = _point(el)
    if not pt:
        return None
    sockets: dict[str, int] = {}
    max_kw = _kw(tags.get("charging_station:output"))
    for group, keys in SOCKET_GROUPS.items():
        for k in keys:
            if f"socket:{k}" not in tags or tags[f"socket:{k}"] in ("no", "0"):
                continue
            sockets[group] = sockets.get(group, 0) + _count(tags[f"socket:{k}"])
            kw = _kw(tags.get(f"socket:{k}:output"))
            if kw and (max_kw is None or kw > max_kw):
                max_kw = kw
    if not sockets:
        sockets["type2"] = 0  # unknown connectors; most public points are Type 2
    operator = tags.get("operator") or tags.get("network") or tags.get("brand") or ""
    fee = tags.get("fee")
    return {
        "id": f"osm-{el.get('type', 'node')}-{el.get('id')}",
        "kind": "ev",
        "name": tags.get("name") or operator or "Nabíjacia stanica",
        "brand": operator,
        "lat": pt[0],
        "lng": pt[1],
        "fuels": ["electric"],
        "fuels_listed": True,
        "sockets": sockets,
        "max_kw": max_kw,
        "capacity": _count(tags.get("capacity")) if tags.get("capacity") else None,
        "fee": None if fee is None else fee != "no",
        # e.g. shopping-centre car parks: public chargers, but for customers
        "customers_only": tags.get("access") == "customers",
        "opening_hours": tags.get("opening_hours") or "",
        "address": ", ".join(p for p in (tags.get("addr:street"), tags.get("addr:city")) if p),
        "source": "OpenStreetMap",
    }


def parse_elements(elements: list[dict[str, Any]]) -> list[dict[str, Any]]:
    out = []
    for el in elements:
        tags = el.get("tags") or {}
        if tags.get("access") in ("private", "no") and tags.get("amenity") == "charging_station":
            continue
        rec = _fuel(el, tags) if tags.get("amenity") == "fuel" else _charger(el, tags)
        if rec:
            out.append(rec)
    return out


def _load_cache_file() -> None:
    if _cache["items"]:
        return
    try:
        data = json.loads(_CACHE_FILE.read_text(encoding="utf-8"))
        if isinstance(data.get("items"), list):
            _cache.update(fetched_at=float(data.get("fetched_at") or 0), items=data["items"])
    except (OSError, ValueError, AttributeError):
        pass


def _download() -> list[dict[str, Any]]:
    from services.fetchers.slovakia import OVERPASS_URLS
    from services.network_utils import outbound_user_agent

    errors = []
    for base in OVERPASS_URLS:
        try:
            resp = fetch_with_curl(
                f"{base}?data={quote(QUERY, safe='')}",
                timeout=150,
                headers={"User-Agent": outbound_user_agent("sk-energy-osm"), "Accept": "application/json"},
            )
            if resp.status_code != 200:
                raise ConnectionError(f"HTTP {resp.status_code}")
            items = parse_elements(resp.json().get("elements") or [])
            if not items:
                raise ValueError("no stations")
            return items
        except Exception as e:  # noqa: BLE001 — try the next instance
            errors.append(f"{base}: {e}")
    raise ConnectionError("; ".join(errors))


def fetch_energy_stations() -> None:
    """Daily; runs without a browser too, the MCP tools read the layer."""
    _load_cache_file()
    now = time.time()
    items = _cache["items"]
    if not items or now - _cache["fetched_at"] >= _REFRESH_S:
        try:
            items = _download()
            _cache.update(fetched_at=now, items=items)
            try:
                _CACHE_FILE.parent.mkdir(parents=True, exist_ok=True)
                _CACHE_FILE.write_text(json.dumps(_cache), encoding="utf-8")
            except OSError as e:
                logger.warning("Energy stations: could not save cache: %s", e)
        except Exception as e:  # noqa: BLE001
            if not items or now - _cache["fetched_at"] > _STALE_MAX_S:
                logger.warning("Energy stations: Overpass failed, nothing cached: %s", e)
                return
            logger.warning("Energy stations: Overpass failed, serving cache: %s", e)
    with _data_lock:
        latest_data["energy_stations"] = list(items)
    _mark_fresh("energy_stations")
    fuel = sum(1 for i in items if i["kind"] == "fuel")
    logger.info("Energy stations: %s fuel, %s charging", fuel, len(items) - fuel)
