"""Trains around the region from Transitous (open European journey planner).

Transitous (transitous.org, MOTIS) merges open timetables from across Europe
(ÖBB, MÁV, Správa železnic, PKP, Ukrzaliznytsia, DB...) and real-time data where
operators publish it. Its ``map/trips`` endpoint returns every trip segment
(stop to stop, with times and the track as a polyline) inside a box and a time
window. We ask once per ``_REFRESH_S`` for the next ``_WINDOW_S`` around the
region and place trains along the track between those calls, so the shared
community service sees one small request every ten minutes.

Slovak trains come from the local ŽSR GTFS (sk_rail.py); Transitous copies of
them are dropped to avoid duplicates.
"""

from __future__ import annotations

import logging
import math
import threading
import time
from datetime import datetime, timedelta, timezone
from typing import Any
from zoneinfo import ZoneInfo

from services.network_utils import fetch_with_curl

logger = logging.getLogger(__name__)

TRANSITOUS_URL = "https://api.transitous.org/api/v1/map/trips"
_REFRESH_S = 10 * 60
_WINDOW_S = 15 * 60
_MARGIN_DEG = 1.5
RAIL_MODES = {
    "RAIL", "HIGHSPEED_RAIL", "LONG_DISTANCE", "NIGHT_RAIL",
    "REGIONAL_RAIL", "REGIONAL_FAST_RAIL", "SUBURBAN",
}
# Dataset prefix of the trip id -> operator shown in the popup.
_OPERATORS = {
    "at-": "ÖBB / Austria",
    "hu-mav": "MÁV",
    "hu-": "Hungary",
    "cz-": "Správa železnic (CZ)",
    "pl-": "PKP / Poland",
    "ua-": "Ukrzaliznytsia",
    "ro-": "CFR / Romania",
    "de-": "DB / Germany",
}

_LOCAL_TZ = ZoneInfo("Europe/Bratislava")
_lock = threading.Lock()
_cache: dict[str, Any] = {"fetched_at": 0.0, "until": 0.0, "segments": []}


def decode_polyline(text: str, precision: int = 5) -> list[tuple[float, float]]:
    """Google encoded polyline -> [(lat, lon)]."""
    out: list[tuple[float, float]] = []
    idx = lat = lng = 0
    factor = 10 ** precision
    while idx < len(text):
        for which in (0, 1):
            shift = result = 0
            while True:
                b = ord(text[idx]) - 63
                idx += 1
                result |= (b & 0x1F) << shift
                shift += 5
                if b < 0x20:
                    break
            delta = ~(result >> 1) if result & 1 else result >> 1
            if which == 0:
                lat += delta
            else:
                lng += delta
        out.append((lat / factor, lng / factor))
    return out


def _ts(iso: str | None) -> float | None:
    if not iso:
        return None
    try:
        return datetime.fromisoformat(iso.replace("Z", "+00:00")).timestamp()
    except ValueError:
        return None


def _dataset(trip_id: str) -> str:
    # "20261201_22:55_de-DELFI_3501222255" -> "de-DELFI"
    parts = trip_id.split("_", 3)
    return parts[2] if len(parts) > 2 else ""


def _operator(dataset: str) -> str:
    for prefix, name in _OPERATORS.items():
        if dataset.startswith(prefix):
            return name
    return dataset


def _km(a: tuple[float, float], b: tuple[float, float]) -> float:
    p1, p2 = math.radians(a[0]), math.radians(b[0])
    h = math.sin((p2 - p1) / 2) ** 2 + math.cos(p1) * math.cos(p2) * math.sin(math.radians(b[1] - a[1]) / 2) ** 2
    return 2 * 6371.0 * math.asin(min(1.0, math.sqrt(h)))


def _bearing(a: tuple[float, float], b: tuple[float, float]) -> float:
    p1, p2 = math.radians(a[0]), math.radians(b[0])
    dl = math.radians(b[1] - a[1])
    x = math.sin(dl) * math.cos(p2)
    y = math.cos(p1) * math.sin(p2) - math.sin(p1) * math.cos(p2) * math.cos(dl)
    return (math.degrees(math.atan2(x, y)) + 360) % 360


def parse_segments(raw: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """Rail segments with decoded track, cumulative distances and epoch times."""
    out = []
    for seg in raw:
        if seg.get("mode") not in RAIL_MODES:
            continue
        trips = seg.get("trips") or []
        dep, arr = _ts(seg.get("departure")), _ts(seg.get("arrival"))
        if not trips or dep is None or arr is None or arr <= dep:
            continue
        trip_id = str(trips[0].get("tripId") or "")
        dataset = _dataset(trip_id)
        if dataset.startswith("sk-"):
            continue  # covered by the local ŽSR timetable
        frm, to = seg.get("from") or {}, seg.get("to") or {}
        track = decode_polyline(seg.get("polyline") or "")
        if len(track) < 2:
            track = [(frm.get("lat"), frm.get("lon")), (to.get("lat"), to.get("lon"))]
            if any(v is None for p in track for v in p):
                continue
        cum = [0.0]
        for i in range(1, len(track)):
            cum.append(cum[-1] + _km(track[i - 1], track[i]))
        out.append(
            {
                "trip_id": trip_id,
                "name": str(trips[0].get("routeShortName") or "").strip(),
                "dataset": dataset,
                "realtime": bool(seg.get("realTime")),
                "dep": dep,
                "arr": arr,
                "from": frm.get("name") or "",
                "to": to.get("name") or "",
                "track": track,
                "cum": cum,
            }
        )
    return out


def _region_box() -> tuple[float, float, float, float]:
    from services.fetchers.slovakia import region_bbox

    s, w, n, e = region_bbox()
    return s - _MARGIN_DEG, w - _MARGIN_DEG, n + _MARGIN_DEG, e + _MARGIN_DEG


def _refresh(now: float) -> None:
    s, w, n, e = _region_box()
    start = datetime.fromtimestamp(now, timezone.utc).replace(microsecond=0)
    fmt = "%Y-%m-%dT%H:%M:%SZ"
    from urllib.parse import urlencode
    from services.network_utils import outbound_user_agent

    params = {
        "min": f"{s},{w}",
        "max": f"{n},{e}",
        "startTime": start.strftime(fmt),
        "endTime": (start + timedelta(seconds=_WINDOW_S)).strftime(fmt),
        "zoom": 8,
    }
    resp = fetch_with_curl(
        f"{TRANSITOUS_URL}?{urlencode(params)}",
        timeout=45,
        headers={"User-Agent": outbound_user_agent("transitous-trains"), "Accept": "application/json"},
    )
    if resp.status_code != 200:
        raise ConnectionError(f"Transitous HTTP {resp.status_code}")
    segments = parse_segments(resp.json())
    _cache.update(fetched_at=now, until=now + _WINDOW_S, segments=segments)
    logger.info("Transitous trains: %s rail segments around the region", len(segments))


def _point_at(seg: dict[str, Any], now: float) -> tuple[tuple[float, float], float]:
    frac = (now - seg["dep"]) / (seg["arr"] - seg["dep"])
    target = frac * seg["cum"][-1]
    cum, track = seg["cum"], seg["track"]
    i = 1
    while i < len(cum) - 1 and cum[i] < target:
        i += 1
    span = cum[i] - cum[i - 1] or 1.0
    f = max(0.0, min(1.0, (target - cum[i - 1]) / span))
    a, b = track[i - 1], track[i]
    return (a[0] + (b[0] - a[0]) * f, a[1] + (b[1] - a[1]) * f), _bearing(a, b)


def _norm(name: str) -> str:
    return "".join(name.split()).upper()


def positions(exclude_names: set[str] | None = None, now: float | None = None) -> list[dict[str, Any]]:
    """Trains on the move right now around the region (raw records for trains.py)."""
    now = now or time.time()
    with _lock:
        if now - _cache["fetched_at"] >= _REFRESH_S or now >= _cache["until"]:
            try:
                _refresh(now)
            except Exception as e:  # noqa: BLE001 — keep the previous window
                logger.warning("Transitous trains: refresh failed: %s", e)
                _cache["fetched_at"] = now - _REFRESH_S + 120  # retry in two minutes
        segments = list(_cache["segments"])
    exclude = {_norm(n) for n in (exclude_names or set())}
    best: dict[str, dict[str, Any]] = {}
    for seg in segments:
        if not (seg["dep"] <= now <= seg["arr"]):
            continue
        key = _norm(seg["name"]) or seg["trip_id"]
        if key in exclude:
            continue
        # The same train often appears in several national datasets; keep one,
        # preferring real-time data.
        if key in best and (best[key]["realtime"] or not seg["realtime"]):
            continue
        best[key] = seg
    out = []
    for seg in best.values():
        (lat, lng), heading = _point_at(seg, now)
        hours = (seg["arr"] - seg["dep"]) / 3600
        arr_local = datetime.fromtimestamp(seg["arr"], timezone.utc).astimezone(_LOCAL_TZ)
        out.append(
            {
                "id": f"TR-{seg['trip_id']}",
                "name": seg["name"] or "Vlak",
                "number": seg["name"],
                "operator": _operator(seg["dataset"]),
                "lat": lat,
                "lng": lng,
                "speed_kmh": round(seg["cum"][-1] / hours, 1) if hours > 0 else None,
                "heading": round(heading, 1),
                "route": f"{seg['from']} → {seg['to']}",
                "status": f"Ďalšia zastávka {seg['to']} o {arr_local:%H:%M}",
                "realtime": seg["realtime"],
            }
        )
    return out
