"""Rest areas, motorway services, toilets, truck parking and emergency bays in Slovakia.

The motorway operator (NDS) publishes no open list of its rest areas, so the
``road_stops`` layer comes from OpenStreetMap: ``highway=rest_area`` and
``highway=services`` (odpočívadlá, areas with fuel and food), ``amenity=toilets``
(public WC, with fee, access and wheelchair tags), ``amenity=parking`` marked for
lorries, and ``highway=emergency_bay`` (núdzové zálivy, mostly in tunnels and on
motorways without a hard shoulder). Refreshed weekly, checked daily; there is no
open source for free truck-parking spaces.
"""

from __future__ import annotations

import json
import logging
import time
from pathlib import Path
from typing import Any
from urllib.parse import quote

from services.fetchers._store import _data_lock, _mark_fresh, latest_data
from services.network_utils import fetch_with_curl

logger = logging.getLogger(__name__)

_REFRESH_S = 7 * 24 * 60 * 60
_STALE_MAX_S = 60 * 24 * 60 * 60
_CACHE_FILE = Path(__file__).resolve().parents[2] / "data" / "sk_road_stops.json"
_cache: dict[str, Any] = {"fetched_at": 0.0, "items": []}

QUERY = (
    "[out:json][timeout:180];"
    'area["ISO3166-1"="SK"][admin_level=2]->.sk;'
    "("
    'nwr["highway"~"^(rest_area|services|emergency_bay)$"](area.sk);'
    'nwr["amenity"="toilets"](area.sk);'
    'nwr["amenity"="parking"]["hgv"~"^(yes|designated)$"](area.sk);'
    ");out center tags;"
)

KINDS = ("rest_area", "services", "toilets", "truck_parking", "emergency_bay")
DEFAULT_NAMES = {
    "rest_area": "Odpočívadlo",
    "services": "Diaľničný areál",
    "toilets": "WC",
    "truck_parking": "Parkovisko pre kamióny",
    "emergency_bay": "Núdzový záliv",
}


def _point(el: dict[str, Any]) -> tuple[float, float] | None:
    lat = el.get("lat", (el.get("center") or {}).get("lat"))
    lng = el.get("lon", (el.get("center") or {}).get("lon"))
    if lat is None or lng is None:
        return None
    return round(float(lat), 6), round(float(lng), 6)


def _yes_no(value: str | None) -> bool | None:
    if value in ("yes", "designated", "limited"):
        return True
    if value == "no":
        return False
    return None


def _int(value: str | None) -> int | None:
    try:
        return int(str(value).strip())
    except (TypeError, ValueError):
        return None


def kind_of(tags: dict[str, str]) -> str | None:
    hw = tags.get("highway")
    if hw in ("rest_area", "services", "emergency_bay"):
        return hw
    if tags.get("amenity") == "toilets":
        return "toilets"
    if tags.get("amenity") == "parking" and tags.get("hgv") in ("yes", "designated"):
        return "truck_parking"
    return None


def parse_elements(elements: list[dict[str, Any]]) -> list[dict[str, Any]]:
    out: list[dict[str, Any]] = []
    seen: set[str] = set()
    for el in elements:
        tags = el.get("tags") or {}
        kind = kind_of(tags)
        oid = f"osm-{el.get('type', 'node')}-{el.get('id')}"
        pt = _point(el)
        if not kind or not pt or oid in seen:
            continue
        if tags.get("disused") == "yes" or tags.get("abandoned") == "yes":
            continue
        if kind == "toilets" and tags.get("access") in ("private", "no"):
            continue
        seen.add(oid)
        fee = tags.get("fee") or ""
        out.append({
            "id": oid,
            "kind": kind,
            "name": tags.get("name") or tags.get("operator") or DEFAULT_NAMES[kind],
            "named": bool(tags.get("name")),
            "lat": pt[0],
            "lng": pt[1],
            "operator": tags.get("operator") or tags.get("brand") or "",
            "opening_hours": tags.get("opening_hours") or "",
            # toilets: paid or free; parking: paid or free; "0.3€"-style values count as paid
            "fee": _yes_no(fee) if fee in ("yes", "no") else (True if fee else None),
            "fee_text": fee if fee not in ("yes", "no") else "",
            "customers_only": tags.get("access") == "customers",
            "wheelchair": _yes_no(tags.get("wheelchair")),
            "changing_table": _yes_no(tags.get("changing_table")),
            "toilets": True if kind == "toilets" else _yes_no(tags.get("toilets")),
            "capacity": _int(tags.get("capacity:hgv")) or _int(tags.get("capacity")),
            "road": tags.get("ref") or "",
            "source": "OpenStreetMap",
        })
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
                timeout=240,
                headers={"User-Agent": outbound_user_agent("sk-road-stops-osm"), "Accept": "application/json"},
            )
            if resp.status_code != 200:
                raise ConnectionError(f"HTTP {resp.status_code}")
            items = parse_elements(resp.json().get("elements") or [])
            if not any(i["kind"] == "toilets" for i in items):
                raise ValueError("no toilets in the answer")
            return items
        except Exception as e:  # noqa: BLE001 — try the next instance
            errors.append(f"{base}: {e}")
    raise ConnectionError("; ".join(errors))


def fetch_road_stops() -> None:
    """Weekly download, daily check; runs without a browser so the app and MCP have it."""
    _load_cache_file()
    now = time.time()
    if not _cache["items"] or now - float(_cache["fetched_at"] or 0) >= _REFRESH_S:
        try:
            _cache.update(items=_download(), fetched_at=now)
            try:
                _CACHE_FILE.parent.mkdir(parents=True, exist_ok=True)
                _CACHE_FILE.write_text(json.dumps(_cache), encoding="utf-8")
            except OSError as e:
                logger.warning("Road stops: could not save cache: %s", e)
        except Exception as e:  # noqa: BLE001
            logger.warning("Road stops: Overpass failed, %s: %s",
                           "serving cache" if _cache["items"] else "nothing cached", e)
            if _cache["items"] and now - float(_cache["fetched_at"] or 0) > _STALE_MAX_S:
                _cache["items"] = []
    items = list(_cache["items"])
    if not items:
        return
    with _data_lock:
        latest_data["road_stops"] = items
    _mark_fresh("road_stops")
    counts: dict[str, int] = {}
    for it in items:
        counts[it["kind"]] = counts.get(it["kind"], 0) + 1
    logger.info("Road stops: %d (%s)", len(items), ", ".join(f"{k} {v}" for k, v in sorted(counts.items())))
