"""Parcel lockers (Packeta Z-BOX, SPS balíkovo, GLS, AlzaBox, BalíkoBOX, DPD …) in Slovakia.

Four sources feed one ``parcel_lockers`` layer:

* Packeta's pickup point feed (needs ``PACKETA_API_KEY``) lists every Z-BOX with
  its state; without the key Z-BOXes come from OpenStreetMap;
* SPS's own site API (``/places/all-boxes``) lists every balíkovo box with its
  state, no key needed;
* GLS's public map feed lists its Balíkomaty and the AlzaBoxes it serves, which
  is the fullest AlzaBox list available without a key;
* OpenStreetMap (``amenity=parcel_locker``) covers the rest: Packeta Z-BOX,
  Slovenská pošta BalíkoBOX, DPD and the smaller networks.

OSM lockers of a carrier that came from its own source are dropped, so a box is
not drawn twice. Each source is cached on its own and refreshed once a day; a
failed download keeps the previous list for up to a month.
"""

from __future__ import annotations

import json
import logging
import os
import re
import time
from pathlib import Path
from typing import Any, Callable
from urllib.parse import quote

from services.fetchers._store import _data_lock, _mark_fresh, latest_data
from services.network_utils import fetch_with_curl

logger = logging.getLogger(__name__)

_REFRESH_S = 24 * 60 * 60
_STALE_MAX_S = 30 * 24 * 60 * 60
_CACHE_FILE = Path(__file__).resolve().parents[2] / "data" / "sk_parcel_lockers.json"
_SOURCES = ("osm", "sps", "gls", "packeta")
_cache: dict[str, Any] = {s: [] for s in _SOURCES} | {f"{s}_fetched_at": 0.0 for s in _SOURCES}

SPS_URL = "https://backend.sps-sro.sk/api/places/all-boxes"
GLS_URL = "https://map.gls-slovakia.com/data/deliveryPoints/sk.json"
PACKETA_URL = "https://pickup-point.api.packeta.com/v5/{key}/box/json?lang=sk"
# Packeta status ids: 1 in service, 2 temporarily not accepting parcels (full), 5 closed for good.
_PACKETA_CLOSED = {"5"}
OSM_QUERY = (
    "[out:json][timeout:120];"
    'area["ISO3166-1"="SK"][admin_level=2]->.sk;'
    'nwr["amenity"="parcel_locker"](area.sk);'
    "out center tags;"
)
# GLS feed: parcelLockerExternalProvider 2 is an AlzaBox, the rest are GLS Balíkomaty.
_GLS_ALZA_PROVIDER = 2

CARRIER_LABELS = {
    "packeta": "Packeta Z-BOX",
    "sps": "SPS balíkovo",
    "gls": "GLS Balíkomat",
    "alza": "AlzaBox",
    "posta": "Slovenská pošta BalíkoBOX",
    "dpd": "DPD Pickup",
    "other": "",
}
# Carriers whose own source replaces their OSM lockers, by the source that brings them.
_OWNED_BY_SOURCE = {"packeta": ("packeta",), "sps": ("sps",), "gls": ("gls", "alza")}

_CARRIER_PATTERNS = (
    ("packeta", re.compile(r"packeta|z-?box|z[aá]sielkov|z[aá]silkov", re.I)),
    ("sps", re.compile(r"bal[ií]kovo|slovak parcel service|\bsps\b", re.I)),
    ("gls", re.compile(r"\bgls\b|bal[ií]komat", re.I)),
    ("alza", re.compile(r"alza", re.I)),
    ("posta", re.compile(r"bal[ií]ko ?box|slovensk[aá] po[sš]ta|\bposta\b", re.I)),
    ("dpd", re.compile(r"\bdpd\b", re.I)),
)
_DAYS = ("Mo", "Tu", "We", "Th", "Fr", "Sa", "Su")


def carrier_of(*texts: str | None) -> str:
    """Network a locker belongs to, from its brand, operator or name."""
    text = " ".join(t for t in texts if t)
    for carrier, pattern in _CARRIER_PATTERNS:
        if pattern.search(text):
            return carrier
    return "other"


def _locker(source: str, oid: str, carrier: str, name: str, lat: Any, lng: Any, **extra: Any) -> dict[str, Any] | None:
    try:
        lat_f, lng_f = round(float(lat), 6), round(float(lng), 6)
    except (TypeError, ValueError):
        return None
    if not (47.6 < lat_f < 49.7 and 16.7 < lng_f < 22.7):
        return None
    return {
        "id": f"{source}-{oid}",
        "kind": "parcel_locker",
        "carrier": carrier,
        "network": CARRIER_LABELS[carrier] or extra.get("brand") or "",
        "name": name or CARRIER_LABELS[carrier] or "Výdajný box",
        "lat": lat_f,
        "lng": lng_f,
        "address": extra.get("address") or "",
        "opening_hours": extra.get("opening_hours") or "",
        "active": extra.get("active", True),
        "note": extra.get("note") or "",
        "source": extra.get("source_label") or source,
    }


def parse_osm(elements: list[dict[str, Any]]) -> list[dict[str, Any]]:
    out: list[dict[str, Any]] = []
    seen: set[str] = set()
    for el in elements:
        tags = el.get("tags") or {}
        if tags.get("disused") == "yes" or tags.get("abandoned") == "yes":
            continue
        oid = f"{el.get('type', 'node')}-{el.get('id')}"
        if oid in seen:
            continue
        seen.add(oid)
        center = el.get("center") or {}
        brand = tags.get("brand") or tags.get("operator") or ""
        carrier = carrier_of(tags.get("brand"), tags.get("operator"), tags.get("name"))
        street = " ".join(p for p in (tags.get("addr:street") or tags.get("addr:place"),
                                      tags.get("addr:housenumber") or tags.get("addr:conscriptionnumber")) if p)
        item = _locker(
            "osm", oid, carrier, tags.get("name") or brand,
            el.get("lat", center.get("lat")), el.get("lon", center.get("lon")),
            brand=brand,
            address=", ".join(p for p in (street, tags.get("addr:city")) if p),
            opening_hours=tags.get("opening_hours") or "",
            source_label="OpenStreetMap",
        )
        if item:
            out.append(item)
    return out


def parse_sps(rows: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """balíkovo boxes; SPS also lists CZ partner points and AlzaBoxes it serves, left out here."""
    out: list[dict[str, Any]] = []
    for r in rows:
        pid = str(r.get("place_id") or "")
        if not pid.startswith("SPS-") or not r.get("type_box"):
            continue
        name = str(r.get("name") or "")
        name = re.sub(r"^bal[ií]kovo box\s*[–-]\s*", "", name).strip() or name
        item = _locker(
            "sps", pid, "sps", name, r.get("lat"), r.get("lng"),
            address=str(r.get("address") or "").lstrip(", "),
            opening_hours="24/7" if r.get("opening_hours") == "00:00 – 23:59" else str(r.get("opening_hours") or ""),
            active=r.get("status") == 1,
            source_label="SPS",
        )
        if item:
            out.append(item)
    return out


def _gls_hours(hours: list[Any]) -> str:
    """[[1,"00:00","24:00"],…] -> "24/7" or "Mo 08:00-16:00; …" (OSM style)."""
    spans = []
    for h in hours or []:
        try:
            day, start, end = int(h[0]), str(h[1]), str(h[2])
        except (TypeError, ValueError, IndexError):
            continue
        if 1 <= day <= 7:
            spans.append((day, start, end))
    if len(spans) == 7 and all(s == "00:00" and e in ("24:00", "23:59") for _, s, e in spans):
        return "24/7"
    return "; ".join(f"{_DAYS[d - 1]} {s}-{e}" for d, s, e in sorted(spans))


def parse_gls(items: list[dict[str, Any]]) -> list[dict[str, Any]]:
    out: list[dict[str, Any]] = []
    for it in items:
        if it.get("type") != "parcel-locker":
            continue
        contact = it.get("contact") or {}
        if (contact.get("countryCode") or "SK") != "SK":
            continue
        loc = it.get("location") or [None, None]
        carrier = "alza" if it.get("parcelLockerExternalProvider") == _GLS_ALZA_PROVIDER else "gls"
        item = _locker(
            "gls", str(it.get("id")), carrier, str(it.get("name") or ""), loc[0], loc[1],
            address=", ".join(p for p in (contact.get("address"), contact.get("city")) if p),
            opening_hours=_gls_hours(it.get("hours") or []),
            source_label="GLS",
        )
        if item:
            out.append(item)
    return out


_WEEK = (("monday", "Mo"), ("tuesday", "Tu"), ("wednesday", "We"), ("thursday", "Th"), ("friday", "Fr"),
         ("saturday", "Sa"), ("sunday", "Su"))


def _packeta_hours(hours: Any) -> str:
    regular = (hours or {}).get("regular") if isinstance(hours, dict) else None
    if not isinstance(regular, dict):
        return ""
    days = [(short, str(regular.get(day) or "").replace("–", "-").strip()) for day, short in _WEEK]
    if all(h in ("00:00-23:59", "00:00-24:00") for _, h in days):
        return "24/7"
    return "; ".join(f"{short} {h}" for short, h in days if h)


def parse_packeta(rows: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """Slovak Z-BOXes from the Packeta box feed; boxes closed for good are left out."""
    out: list[dict[str, Any]] = []
    for r in rows:
        if str(r.get("country") or "").lower() != "sk" or r.get("type", "zbox") != "zbox":
            continue
        status = r.get("status") or {}
        sid = str(status.get("statusId") or "1")
        if sid in _PACKETA_CLOSED:
            continue
        name = str(r.get("name") or "")
        item = _locker(
            "packeta", str(r.get("id")), "packeta", re.sub(r"^Z-BOX\s+", "", name) or name,
            r.get("latitude"), r.get("longitude"),
            address=", ".join(p for p in (r.get("street"), r.get("city")) if p),
            opening_hours=_packeta_hours(r.get("openingHours")),
            note="" if sid == "1" else str(status.get("description") or ""),
            source_label="Packeta",
        )
        if item:
            out.append(item)
    return out


def merge(cache: dict[str, Any]) -> list[dict[str, Any]]:
    """All lockers; OSM ones of a carrier another source covers are left out."""
    owned = {c for src, carriers in _OWNED_BY_SOURCE.items() if cache.get(src) for c in carriers}
    items = [it for it in cache.get("osm") or [] if it["carrier"] not in owned]
    for src in _OWNED_BY_SOURCE:
        items.extend(cache.get(src) or [])
    return items


def _get_json(url: str, label: str, timeout: int = 60) -> Any:
    from services.network_utils import outbound_user_agent

    resp = fetch_with_curl(url, timeout=timeout,
                           headers={"User-Agent": outbound_user_agent(label), "Accept": "application/json"})
    if resp.status_code != 200:
        raise ConnectionError(f"HTTP {resp.status_code}")
    return resp.json()


def _download_osm() -> list[dict[str, Any]]:
    from services.fetchers.slovakia import OVERPASS_URLS

    errors = []
    for base in OVERPASS_URLS:
        try:
            data = _get_json(f"{base}?data={quote(OSM_QUERY, safe='')}", "sk-parcel-lockers-osm", timeout=180)
            items = parse_osm(data.get("elements") or [])
            if not items:
                raise ValueError("no lockers in the answer")
            return items
        except Exception as e:  # noqa: BLE001 — try the next instance
            errors.append(f"{base}: {e}")
    raise ConnectionError("; ".join(errors))


def _download_sps() -> list[dict[str, Any]]:
    data = _get_json(SPS_URL, "sk-parcel-lockers-sps")
    items = parse_sps(data if isinstance(data, list) else (data or {}).get("data") or [])
    if not items:
        raise ValueError("no balíkovo boxes in the answer")
    return items


def _download_packeta() -> list[dict[str, Any]]:
    key = os.environ.get("PACKETA_API_KEY", "").strip()
    if not key:
        return []  # Z-BOXes then come from OpenStreetMap
    try:
        data = _get_json(PACKETA_URL.format(key=key), "sk-parcel-lockers-packeta", timeout=120)
    except Exception as e:  # noqa: BLE001 — never log the key that is part of the URL
        raise ConnectionError(str(e).replace(key, "***")) from None
    items = parse_packeta(data if isinstance(data, list) else [])
    if not items:
        raise ValueError("no Slovak Z-BOXes in the answer")
    return items


def _download_gls() -> list[dict[str, Any]]:
    items = parse_gls((_get_json(GLS_URL, "sk-parcel-lockers-gls") or {}).get("items") or [])
    if not items:
        raise ValueError("no GLS lockers in the answer")
    return items


_DOWNLOADS: dict[str, Callable[[], list[dict[str, Any]]]] = {
    "osm": _download_osm, "sps": _download_sps, "gls": _download_gls, "packeta": _download_packeta,
}


def _load_cache_file() -> None:
    if any(_cache[s] for s in _SOURCES):
        return
    try:
        data = json.loads(_CACHE_FILE.read_text(encoding="utf-8"))
        for s in _SOURCES:
            if isinstance(data.get(s), list):
                _cache.update({s: data[s], f"{s}_fetched_at": float(data.get(f"{s}_fetched_at") or 0)})
    except (OSError, ValueError, AttributeError):
        pass


def _refresh(source: str, now: float) -> bool:
    """Re-download one source when a day old; keep the old list on failure. True when it changed."""
    stamp = f"{source}_fetched_at"
    if _cache[source] and now - float(_cache[stamp] or 0) < _REFRESH_S:
        return False
    try:
        _cache.update({source: _DOWNLOADS[source](), stamp: now})
        return True
    except Exception as e:  # noqa: BLE001
        logger.warning("Parcel lockers (%s): download failed, %s: %s", source,
                       "serving cache" if _cache[source] else "nothing cached", e)
        if _cache[source] and now - float(_cache[stamp] or 0) > _STALE_MAX_S:
            _cache[source] = []
        return False


def fetch_parcel_lockers() -> None:
    """Daily; runs without a browser too, so the layer is ready when switched on."""
    _load_cache_file()
    now = time.time()
    changed = [s for s in _SOURCES if _refresh(s, now)]
    if changed:
        try:
            _CACHE_FILE.parent.mkdir(parents=True, exist_ok=True)
            _CACHE_FILE.write_text(json.dumps(_cache), encoding="utf-8")
        except OSError as e:
            logger.warning("Parcel lockers: could not save cache: %s", e)
    items = merge(_cache)
    if not items:
        return
    with _data_lock:
        latest_data["parcel_lockers"] = items
    _mark_fresh("parcel_lockers")
    counts: dict[str, int] = {}
    for it in items:
        counts[it["carrier"]] = counts.get(it["carrier"], 0) + 1
    logger.info("Parcel lockers: %d (%s)", len(items), ", ".join(f"{k} {v}" for k, v in sorted(counts.items())))
