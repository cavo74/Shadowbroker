"""Fire stations, hospitals, pharmacies and embassies in Slovakia from OpenStreetMap.

One weekly Overpass query feeds four map layers (``fire_stations``,
``hospitals``, ``pharmacies``, ``embassies``); the MCP reads them too. A second
weekly query adds Slovakia's own embassies and consulates elsewhere in Europe to
``embassies``, each with the country it is in (``host``). Fire stations are told
apart as professional (Hasičský a záchranný zbor), volunteer (DHZ) or
industrial (company brigades), hospitals carry whether OSM marks an emergency
department, embassies the represented country; all carry the contacts and
opening hours OSM has.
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

_REFRESH_S = 7 * 24 * 60 * 60
_STALE_MAX_S = 60 * 24 * 60 * 60
_CACHE_FILE = Path(__file__).resolve().parents[2] / "data" / "sk_public_services.json"
_cache: dict[str, Any] = {"fetched_at": 0.0, "items": [], "abroad_fetched_at": 0.0, "abroad": []}
KEYS = {"fire": "fire_stations", "hospital": "hospitals", "pharmacy": "pharmacies", "embassy": "embassies"}

QUERY = (
    "[out:json][timeout:180];"
    'area["ISO3166-1"="SK"][admin_level=2]->.sk;'
    "("
    'nwr["amenity"="fire_station"](area.sk);'
    'nwr["amenity"="hospital"](area.sk);'
    'nwr["healthcare"="hospital"](area.sk);'
    'nwr["amenity"="pharmacy"](area.sk);'
    'nwr["office"="diplomatic"](area.sk);'
    'nwr["amenity"="embassy"](area.sk);'
    ");out center tags;"
)

# Slovak missions anywhere; after each one a "host" element carries the ISO code of the
# country it stands in (is_in on its nodes; a relation's through its ways).
ABROAD_QUERY = (
    "[out:json][timeout:240];"
    '(nwr["office"="diplomatic"]["country"="SK"];nwr["amenity"="embassy"]["country"="SK"];)->.m;'
    "foreach.m->.e("
    ".e out center tags;"
    "(node.e;way(r.e);)->.x;(node.x;node(w.e);node(w.x);)->.p;"
    ".p is_in->.a;"
    'area.a["ISO3166-1"][admin_level=2];'
    'make host iso=set(t["ISO3166-1"]);out;'
    ");"
)
# Council of Europe members and observers in Europe, plus Belarus, Russia, Kosovo, Vatican.
EUROPE = frozenset(
    "AD AL AM AT AZ BA BE BG BY CH CY CZ DE DK EE ES FI FR GB GE GR HR HU IE IS IT LI LT LU LV MC MD ME "
    "MK MT NL NO PL PT RO RS RU SE SI SM TR UA VA XK".split()
)

_VOLUNTEER = re.compile(r"dobrovo|\bdhz|\bdhzo|\bdpo\b|volunteer|zbrojnic", re.I)
_PROFESSIONAL = re.compile(r"hasičsk\w* a záchrann|\bhazz\b|hasičská stanica|riaditeľstvo", re.I)
_INDUSTRIAL = re.compile(r"závodn|podnikov|\bzhú\b|\bzhz\b|\bhú\b|letisk|airport|u\.\s*s\.\s*steel|slovnaft|mochovce|bohunice", re.I)
_EMBASSY_TYPES = {"embassy", "consulate", "honorary_consulate", "delegation", "permanent_mission", "high_commission",
                  "consulate_general", "liaison"}


def _point(el: dict[str, Any]) -> tuple[float, float] | None:
    lat = el.get("lat", (el.get("center") or {}).get("lat"))
    lng = el.get("lon", (el.get("center") or {}).get("lon"))
    if lat is None or lng is None:
        return None
    return round(float(lat), 6), round(float(lng), 6)


def _address(tags: dict[str, str]) -> str:
    street = " ".join(p for p in (tags.get("addr:street") or tags.get("addr:place"), tags.get("addr:housenumber")
                                  or tags.get("addr:conscriptionnumber")) if p)
    return ", ".join(p for p in (street, tags.get("addr:city")) if p)


def fire_type(tags: dict[str, str]) -> str:
    kind = (tags.get("fire_station:type") or tags.get("fire_station:type:FR") or "").lower()
    text = " ".join(tags.get(k) or "" for k in ("name", "operator", "official_name", "short_name", "description"))
    if kind == "volunteer" or _VOLUNTEER.search(text):
        return "volunteer"
    if _INDUSTRIAL.search(text) or kind in ("industrial", "company", "airport"):
        return "industrial"
    if kind in ("professional", "state") or _PROFESSIONAL.search(text):
        return "professional"
    return "other"


def _beds(value: str | None) -> int | None:
    try:
        return int(str(value).strip())
    except (TypeError, ValueError):
        return None


def parse_elements(elements: list[dict[str, Any]]) -> list[dict[str, Any]]:
    out: list[dict[str, Any]] = []
    seen: set[str] = set()
    for el in elements:
        tags = el.get("tags") or {}
        pt = _point(el)
        oid = f"osm-{el.get('type', 'node')}-{el.get('id')}"
        if not pt or oid in seen:
            continue
        seen.add(oid)
        base = {
            "id": oid,
            "name": tags.get("name") or tags.get("official_name") or "",
            "operator": tags.get("operator") or "",
            "lat": pt[0],
            "lng": pt[1],
            "address": _address(tags),
            "phone": (tags.get("phone") or tags.get("contact:phone") or tags.get("contact:mobile") or "").replace(";", ", "),
            "email": tags.get("email") or tags.get("contact:email") or "",
            "website": tags.get("website") or tags.get("contact:website") or "",
            "opening_hours": tags.get("opening_hours") or "",
            "source": "OpenStreetMap",
        }
        if tags.get("amenity") == "fire_station":
            sub = fire_type(tags)
            out.append({**base, "kind": "fire", "subtype": sub,
                        "name": base["name"] or ("Dobrovoľný hasičský zbor" if sub == "volunteer" else "Hasičská stanica")})
        elif tags.get("amenity") == "pharmacy":
            if tags.get("disused") == "yes" or tags.get("dispensing") == "no":
                continue  # drugstores without prescriptions
            out.append({**base, "kind": "pharmacy", "subtype": "pharmacy",
                        "name": base["name"] or tags.get("brand") or "Lekáreň",
                        "brand": tags.get("brand") or ""})
        elif tags.get("amenity") == "hospital" or tags.get("healthcare") == "hospital":
            if tags.get("disused") == "yes" or tags.get("abandoned") == "yes":
                continue
            emergency = tags.get("emergency")
            out.append({**base, "kind": "hospital", "subtype": "hospital",
                        "name": base["name"] or "Nemocnica",
                        "emergency": True if emergency == "yes" else False if emergency == "no" else None,
                        "beds": _beds(tags.get("beds")),
                        "speciality": (tags.get("healthcare:speciality") or "").replace(";", ", ")})
        else:
            sub = (tags.get("diplomatic") or tags.get("embassy") or "embassy").lower()
            if tags.get("amenity") == "embassy" and sub == "yes":
                sub = "embassy"
            if sub == "consulate" and tags.get("consulate") in ("honorary_consulate", "consulate_general"):
                sub = tags["consulate"]
            if sub not in _EMBASSY_TYPES:
                continue  # e.g. diplomatic=residence, ambassador's home
            country = (tags.get("country") or "").upper()[:2]
            out.append({**base, "kind": "embassy", "subtype": sub, "country": country,
                        "name": base["name"] or f"Embassy {country}".strip()})
    return out


def parse_abroad(elements: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """Slovak missions in Europe outside Slovakia from the ABROAD_QUERY answer."""
    out: list[dict[str, Any]] = []
    last: dict[str, Any] | None = None
    for el in elements:
        if el.get("type") == "host":
            iso = ((el.get("tags") or {}).get("iso") or "").upper().split(";")[0]
            if last is not None and iso in EUROPE and iso != "SK":
                out.append({**last, "host": iso})
            last = None
            continue
        parsed = parse_elements([el])
        last = parsed[0] if parsed and parsed[0]["kind"] == "embassy" else None
    seen: set[str] = set()
    return [m for m in out if not (m["id"] in seen or seen.add(m["id"]))]


def _load_cache_file() -> None:
    if _cache["items"]:
        return
    try:
        data = json.loads(_CACHE_FILE.read_text(encoding="utf-8"))
        if isinstance(data.get("items"), list):
            _cache.update(fetched_at=float(data.get("fetched_at") or 0), items=data["items"])
        if isinstance(data.get("abroad"), list):
            _cache.update(abroad_fetched_at=float(data.get("abroad_fetched_at") or 0), abroad=data["abroad"])
    except (OSError, ValueError, AttributeError):
        pass


def _overpass(query: str, label: str) -> list[dict[str, Any]]:
    from services.fetchers.slovakia import OVERPASS_URLS
    from services.network_utils import outbound_user_agent

    errors = []
    for base in OVERPASS_URLS:
        try:
            resp = fetch_with_curl(
                f"{base}?data={quote(query, safe='')}",
                timeout=260,
                headers={"User-Agent": outbound_user_agent(label), "Accept": "application/json"},
            )
            if resp.status_code != 200:
                raise ConnectionError(f"HTTP {resp.status_code}")
            return resp.json().get("elements") or []
        except Exception as e:  # noqa: BLE001 — try the next instance
            errors.append(f"{base}: {e}")
    raise ConnectionError("; ".join(errors))


def _download() -> list[dict[str, Any]]:
    items = parse_elements(_overpass(QUERY, "sk-public-services-osm"))
    if not any(i["kind"] == "hospital" for i in items):
        raise ValueError("no hospitals in the answer")
    return items


def _download_abroad() -> list[dict[str, Any]]:
    items = parse_abroad(_overpass(ABROAD_QUERY, "sk-missions-osm"))
    if not items:
        raise ValueError("no Slovak missions in the answer")
    return items


def _refresh(name: str, download: Any, now: float) -> None:
    """Re-download one cached list when it is a week old; keep the old one on failure."""
    stamp = "fetched_at" if name == "items" else f"{name}_fetched_at"
    if _cache.get(name) and now - float(_cache.get(stamp) or 0) < _REFRESH_S:
        return
    try:
        _cache.update({name: download(), stamp: now})
    except Exception as e:  # noqa: BLE001
        logger.warning("Public services (%s): Overpass failed, %s: %s", name,
                       "serving cache" if _cache.get(name) else "nothing cached", e)
        if _cache.get(name) and now - float(_cache.get(stamp) or 0) > _STALE_MAX_S:
            _cache[name] = []
        return
    try:
        _CACHE_FILE.parent.mkdir(parents=True, exist_ok=True)
        _CACHE_FILE.write_text(json.dumps(_cache), encoding="utf-8")
    except OSError as e:
        logger.warning("Public services: could not save cache: %s", e)


def fetch_public_services() -> None:
    """Weekly; runs without a browser too, the MCP reads the layers."""
    _load_cache_file()
    now = time.time()
    _refresh("items", _download, now)
    _refresh("abroad", _download_abroad, now)
    if not _cache["items"] and not _cache.get("abroad"):
        return
    split: dict[str, list[dict[str, Any]]] = {k: [] for k in KEYS.values()}
    for it in _cache["items"]:
        split[KEYS[it["kind"]]].append({**it, "host": "SK"} if it["kind"] == "embassy" else it)
    split["embassies"].extend(_cache.get("abroad") or [])
    with _data_lock:
        latest_data.update(split)
    for key in split:
        _mark_fresh(key)
    logger.info("Public services: %s (%s abroad)", ", ".join(f"{len(v)} {k}" for k, v in split.items()),
                len(_cache.get("abroad") or []))
