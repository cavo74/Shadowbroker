"""Places and alerts around a point, for the phone and CarPlay apps.

Reads the layers the backend already keeps (public services, Slovak road reports,
radiation, earthquakes) and returns the nearest places per kind plus the alerts
within the radius, sorted by severity and distance.
"""

from __future__ import annotations

import math
import time
from datetime import datetime, timezone
from typing import Any

PLACE_LAYERS = {"hospitals": "hospital", "pharmacies": "pharmacy", "fire_stations": "fire", "embassies": "embassy",
                "energy_stations": "fuel", "parcel_lockers": "parcel", "road_stops": "stop", "sk_roads": "road"}
# Layers holding several kinds: each item's own kind decides, and kinds not listed are left out.
ITEM_KINDS = {
    "energy_stations": {"fuel": "fuel", "ev": "charger"},
    "road_stops": {"rest_area": "rest", "services": "rest", "toilets": "wc", "truck_parking": "truckpark",
                   "emergency_bay": "bay"},
    "sk_roads": {"speed_camera": "speedcam", "police": "police", "weather": "roadweather"},
}
# Reference points shown at any zoom, the nearest to the middle of the view.
WORLD_PLACE_LAYERS = (("military_bases", "base"), ("volcanoes", "volcano"))
WORLD_PLACES_PER_KIND = 300
PLACES_PER_KIND = 5
PLACES_PER_KIND_BBOX = 60
PLACES_MAX_SPAN_DEG = 1.2
NEWS_MIN_RISK = 5
SEVERITY_RANK = {"critical": 0, "high": 1, "medium": 2, "low": 3, "info": 4}
EARTHQUAKE_MIN_MAG = 3.0
EARTHQUAKE_RADIUS_KM = 300.0


def distance_km(lat1: float, lon1: float, lat2: float, lon2: float) -> float:
    p1, p2 = math.radians(lat1), math.radians(lat2)
    a = math.sin((p2 - p1) / 2) ** 2 + math.cos(p1) * math.cos(p2) * math.sin(math.radians(lon2 - lon1) / 2) ** 2
    return 6371.0 * 2 * math.asin(math.sqrt(min(1.0, a)))


def _point(item: dict[str, Any]) -> tuple[float, float] | None:
    lat = item.get("lat")
    lng = item.get("lng", item.get("lon"))
    if not isinstance(lat, (int, float)) or not isinstance(lng, (int, float)):
        return None
    return float(lat), float(lng)


def _places(data: dict[str, Any], lat: float, lon: float, radius_km: float,
            per_kind: int = PLACES_PER_KIND) -> list[dict[str, Any]]:
    out: list[dict[str, Any]] = []
    found: dict[str, list] = {}
    for layer, kind in PLACE_LAYERS.items():
        for it in data.get(layer) or []:
            pt = _point(it)
            if pt is None:
                continue
            d = distance_km(lat, lon, *pt)
            if d <= radius_km:
                k = ITEM_KINDS[layer].get(it.get("kind")) if layer in ITEM_KINDS else kind
                if k:
                    found.setdefault(k, []).append((d, it, pt))
    for kind, items in found.items():
        items.sort(key=lambda x: x[0])
        out.extend(_place(kind, it, pt, d) for d, it, pt in items[:per_kind])
    out.sort(key=lambda p: p["distance_km"])
    return out


def road_stop_detail(it: dict[str, Any]) -> str:
    """Short Slovak summary of a rest area, toilet or parking: fee, access, wheelchair, capacity."""
    parts = []
    if it.get("kind") == "services":
        parts.append("areál so službami")
    if it.get("kind") in ("rest_area", "services") and it.get("toilets") is not None:
        parts.append("WC áno" if it["toilets"] else "bez WC")
    if it.get("fee") is True:
        parts.append(f"platené {it['fee_text']}".strip() if it.get("fee_text") else "platené")
    elif it.get("fee") is False:
        parts.append("zadarmo")
    if it.get("customers_only"):
        parts.append("len pre zákazníkov")
    if it.get("wheelchair") is True:
        parts.append("bezbariérové")
    if it.get("changing_table") is True:
        parts.append("prebaľovací pult")
    if it.get("capacity"):
        parts.append(f"{it['capacity']} miest")
    return " · ".join(parts)


def _place(kind: str, it: dict[str, Any], pt: tuple[float, float], d: float) -> dict[str, Any]:
    name = it.get("name") or it.get("title") or ""
    detail = it.get("description") or ""
    if kind == "base":
        detail = " · ".join(x for x in (it.get("operator"), it.get("country")) if x)
    elif kind in ("rest", "wc", "truckpark", "bay"):
        detail = road_stop_detail(it)
    elif kind == "parcel":
        detail = "mimo prevádzky" if it.get("active") is False else it.get("note") or ""
    elif kind == "volcano":
        year = it.get("last_eruption_year")
        detail = " · ".join(str(x) for x in (it.get("type"), it.get("country"),
                                              f"posledná erupcia {year}" if year else None) if x)
    return {
        "id": str(it.get("id") or f"{kind}-{pt[0]:.4f}-{pt[1]:.4f}"),
        "kind": kind,
        "subtype": it.get("subtype") or it.get("branch") or it.get("carrier") or "",
        "name": name,
        "lat": pt[0],
        "lng": pt[1],
        "distance_km": round(d, 2),
        "address": it.get("address") or "",
        "phone": it.get("phone") or "",
        "website": it.get("website") or "",
        "opening_hours": it.get("opening_hours") or "",
        "emergency": it.get("emergency"),
        "country": it.get("country") or "",
        "brand": it.get("brand") or it.get("network") or "",
        "fuels": it.get("fuels") or [],
        "max_kw": it.get("max_kw"),
        "sockets": it.get("sockets") or {},
        "detail": detail,
        "temperature_c": it.get("temperature_c"),
    }


def _road_alert(it: dict[str, Any]) -> dict[str, Any] | None:
    kind, sev = it.get("kind"), it.get("severity")
    if kind == "situation":
        # Only closures and detours stay critical; SSC marks every roadwork restriction critical too.
        if sev != "critical":
            severity = "info"
        elif it.get("subtype") in ("closure", "detour"):
            severity = "critical"
        else:
            severity = "high"
    elif kind == "condition" and sev in ("warning", "critical"):
        severity = "high" if sev == "critical" else "medium"
    elif kind == "weather" and sev == "warning":
        severity = "medium"
    else:
        return None  # police stations, speed cameras, wet roads, ordinary weather stations
    return {
        "kind": "road",
        "subtype": it.get("subtype") or kind,
        "severity": severity,
        "title": it.get("title") or "",
        "description": it.get("description") or "",
        "source": it.get("source") or "SSC",
        "planned": bool(it.get("planned")),
    }


def _radiation_alert(it: dict[str, Any]) -> dict[str, Any] | None:
    level = it.get("level")
    if not it.get("anomaly") and level in (None, "normal", "unknown"):
        return None
    severity = {"very_high": "critical", "high": "high", "elevated": "medium"}.get(level or "", "medium")
    usv = it.get("usv_h")
    usual = it.get("usual_usv_h")
    text = f"{usv} µSv/h" + (f", usual {usual} µSv/h" if usual else "")
    return {
        "kind": "radiation",
        "subtype": "anomaly" if it.get("anomaly") else level,
        "severity": severity,
        "title": f"Radiation {it.get('name') or ''}".strip(),
        "description": text,
        "source": it.get("network") or "",
        "time": it.get("measured_at"),
    }


def _earthquake_alert(it: dict[str, Any]) -> dict[str, Any] | None:
    mag = it.get("mag")
    if not isinstance(mag, (int, float)) or mag < EARTHQUAKE_MIN_MAG:
        return None
    severity = "critical" if mag >= 6 else "high" if mag >= 5 else "medium" if mag >= 4 else "low"
    return {
        "kind": "earthquake",
        "subtype": "earthquake",
        "severity": severity,
        "title": f"M{mag:.1f} {it.get('place') or ''}".strip(),
        "description": "",
        "source": "USGS",
        "time": str(it["time"]) if it.get("time") is not None else None,
    }


def _news_alert(it: dict[str, Any]) -> dict[str, Any] | None:
    risk = it.get("risk_score")
    if not isinstance(risk, (int, float)) or risk < NEWS_MIN_RISK:
        return None
    severity = "high" if risk >= 8 else "medium" if risk >= 6 else "low"
    return {
        "kind": "news",
        "subtype": "news",
        "severity": severity,
        "title": it.get("title") or "",
        "description": it.get("link") or "",
        "source": it.get("source") or "",
        "time": it.get("published") or None,
    }


def _news_point(it: dict[str, Any]) -> tuple[float, float] | None:
    c = it.get("coords")
    if isinstance(c, list) and len(c) == 2 and all(isinstance(v, (int, float)) for v in c):
        return float(c[0]), float(c[1])
    return None


def _conflict_alert(it: dict[str, Any]) -> dict[str, Any] | None:
    if not it.get("title"):
        return None
    return {
        "kind": "conflict",
        "subtype": it.get("category") or "event",
        "severity": "high",
        "title": str(it.get("title"))[:200],
        "description": it.get("link") or "",
        "source": "Liveuamap" + (f" · {it['region']}" if it.get("region") else ""),
        "time": it.get("date") or None,
    }


WEATHER_SEVERITY = {"Extreme": "critical", "Severe": "high", "Moderate": "medium", "Minor": "low"}


def _weather_alert(it: dict[str, Any]) -> dict[str, Any] | None:
    return {
        "kind": "weather",
        "subtype": it.get("event") or "",
        "severity": WEATHER_SEVERITY.get(it.get("severity") or "", "low"),
        "title": it.get("event") or it.get("headline") or "",
        "description": it.get("headline") or "",
        "source": "NWS",
        "time": it.get("expires") or None,
    }


def _fire_alert(it: dict[str, Any]) -> dict[str, Any] | None:
    frp = it.get("frp")
    if not isinstance(frp, (int, float)):
        return None
    severity = "high" if frp >= 100 else "medium" if frp >= 30 else "low"
    when = " ".join(x for x in (it.get("acq_date"), _hhmm(it.get("acq_time"))) if x)
    return {
        "kind": "wildfire",
        "subtype": "hotspot",
        "severity": severity,
        "title": f"Požiar ({frp:.0f} MW)",
        "description": f"Tepelná anomália z družice VIIRS{', ' + when + ' UTC' if when else ''}.",
        "source": "NASA FIRMS",
        "time": when or None,
    }


def _hhmm(v: Any) -> str:
    s = str(v or "").zfill(4)
    return f"{s[:2]}:{s[2:]}" if s.isdigit() and v not in (None, "") else ""


def _jamming_alert(it: dict[str, Any]) -> dict[str, Any] | None:
    sev = it.get("severity")
    if sev not in ("low", "medium", "high"):
        return None
    return {
        "kind": "jamming",
        "subtype": sev,
        "severity": sev,
        "title": "Rušenie GPS",
        "description": f"{it.get('degraded')} z {it.get('total')} lietadiel v tejto oblasti hlási zhoršenú presnosť polohy.",
        "source": "ADS-B",
        "time": None,
    }


def _centroid(it: dict[str, Any]) -> tuple[float, float] | None:
    """Middle of a GeoJSON polygon's outer ring (weather alert areas)."""
    geom = it.get("geometry") or {}
    coords = geom.get("coordinates") or []
    ring = coords[0] if geom.get("type") == "Polygon" and coords else coords[0][0] if geom.get("type") == "MultiPolygon" and coords else []
    pts = [p for p in ring if isinstance(p, (list, tuple)) and len(p) >= 2]
    if not pts:
        return None
    return sum(p[1] for p in pts) / len(pts), sum(p[0] for p in pts) / len(pts)


ALERT_LAYERS = (
    ("sk_roads", _road_alert, _point),
    ("radiation", _radiation_alert, _point),
    ("earthquakes", _earthquake_alert, _point),
    ("news", _news_alert, _news_point),
    ("liveuamap", _conflict_alert, _point),
    ("weather_alerts", _weather_alert, _centroid),
    ("firms_fires", _fire_alert, _point),
    ("gps_jamming", _jamming_alert, _point),
)
# Layers that would crowd out the rest: only the ones nearest the middle of the view.
ALERT_CAPS = {"firms_fires": 300, "gps_jamming": 150}

# Moving things: (layer, kind); each capped to the ones nearest the middle of the view.
VEHICLE_LAYERS = (
    ("military_flights", "military"),
    ("private_jets", "jet"),
    ("commercial_flights", "aircraft"),
    ("trains", "train"),
    ("ships", "ship"),
    ("ba_transit", "bus"),
)
VEHICLES_PER_KIND = 250


def _vehicle(kind: str, it: dict[str, Any], pt: tuple[float, float]) -> dict[str, Any]:
    if kind == "bus":
        kind = "tram" if it.get("kind") == "tram" else "bus"
        name = " → ".join(str(x) for x in (it.get("line"), it.get("headsign")) if x)
        bits = [it.get("operator"), it.get("status")]
    elif kind == "train":
        name = it.get("name") or it.get("number") or ""
        bits = [it.get("route"), f"{round(it['speed_kmh'])} km/h" if isinstance(it.get("speed_kmh"), (int, float)) else None,
                it.get("operator"), it.get("status")]
    elif kind == "ship":
        name = it.get("name") or ""
        bits = [it.get("type") if it.get("type") not in (None, "unknown", "other") else None,
                f"{it['sog']} kn" if isinstance(it.get("sog"), (int, float)) and it["sog"] else None, it.get("desc")]
    else:
        name = it.get("callsign") or it.get("registration") or ""
        alt = it.get("alt")
        bits = [it.get("military_type"), f"{round(alt)} m" if isinstance(alt, (int, float)) else None,
                " → ".join(x for x in (it.get("origin_name"), it.get("dest_name")) if x and x != "UNKNOWN") or None]
    heading = it.get("heading")
    return {
        "id": str(it.get("id") or it.get("icao24") or it.get("mmsi") or f"{kind}-{name}-{pt[0]:.3f}-{pt[1]:.3f}"),
        "kind": kind,
        "name": str(name),
        "lat": pt[0],
        "lng": pt[1],
        "heading": heading if isinstance(heading, (int, float)) else None,
        "detail": " · ".join(str(b) for b in bits if b),
        "country": it.get("country") or "",
    }


def in_bbox(data: dict[str, Any], s: float, w: float, n: float, e: float, limit: int = 400) -> dict[str, Any]:
    """Everything on the visible map: alerts anywhere in the box, places only when zoomed in
    to a region (they number in the thousands)."""
    clat, clon = (s + n) / 2, (w + e) / 2

    def inside(pt: tuple[float, float]) -> bool:
        lat, lon = pt
        return s <= lat <= n and (w <= lon <= e if w <= e else (lon >= w or lon <= e))

    alerts: list[dict[str, Any]] = []
    for layer, build, locate in ALERT_LAYERS:
        found = []
        for it in data.get(layer) or []:
            pt = locate(it)
            if pt is None or not inside(pt):
                continue
            alert = build(it)
            if alert is None:
                continue
            found.append({"id": str(it.get("id") or it.get("link") or f"{layer}-{pt[0]:.4f}-{pt[1]:.4f}"), **alert,
                          "lat": pt[0], "lng": pt[1], "distance_km": round(distance_km(clat, clon, *pt), 2)})
        if layer in ALERT_CAPS:
            found = sorted(found, key=lambda a: a["distance_km"])[:ALERT_CAPS[layer]]
        alerts.extend(found)
    alerts.sort(key=lambda a: (SEVERITY_RANK.get(a["severity"], 9), a["distance_km"]))
    vehicles: list[dict[str, Any]] = []
    for layer, kind in VEHICLE_LAYERS:
        found = []
        for it in data.get(layer) or []:
            pt = _point(it)
            if pt is not None and inside(pt):
                found.append((distance_km(clat, clon, *pt), it, pt))
        found.sort(key=lambda x: x[0])
        vehicles.extend(_vehicle(kind, it, pt) for _, it, pt in found[:VEHICLES_PER_KIND])
    places: list[dict[str, Any]] = []
    if n - s <= PLACES_MAX_SPAN_DEG:
        radius = distance_km(clat, clon, n, e)
        places = [p for p in _places(data, clat, clon, radius, per_kind=PLACES_PER_KIND_BBOX)
                  if inside((p["lat"], p["lng"]))]
    for layer, kind in WORLD_PLACE_LAYERS:
        found = []
        for it in data.get(layer) or []:
            pt = _point(it)
            if pt is not None and inside(pt):
                found.append((distance_km(clat, clon, *pt), it, pt))
        found.sort(key=lambda x: x[0])
        places.extend(_place(kind, it, pt, d) for d, it, pt in found[:WORLD_PLACES_PER_KIND])
    counts: dict[str, int] = {}
    for a in alerts:
        counts[a["severity"]] = counts.get(a["severity"], 0) + 1
    return {
        "generated_at": datetime.fromtimestamp(time.time(), timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"),
        "counts": {"alerts": len(alerts), "places": len(places), "by_severity": counts},
        "alerts": alerts[:limit],
        "places": places,
        "vehicles": vehicles,
        "radiation_stations": [],
    }


def _alerts(data: dict[str, Any], lat: float, lon: float, radius_km: float) -> list[dict[str, Any]]:
    out: list[dict[str, Any]] = []
    for layer, build, radius in (
        ("sk_roads", _road_alert, radius_km),
        ("radiation", _radiation_alert, radius_km),
        ("earthquakes", _earthquake_alert, max(radius_km, EARTHQUAKE_RADIUS_KM)),
    ):
        for it in data.get(layer) or []:
            pt = _point(it)
            if pt is None:
                continue
            d = distance_km(lat, lon, *pt)
            if d > radius:
                continue
            alert = build(it)
            if alert is None:
                continue
            out.append({"id": str(it.get("id")), **alert, "lat": pt[0], "lng": pt[1], "distance_km": round(d, 2)})
    out.sort(key=lambda a: (SEVERITY_RANK.get(a["severity"], 9), a["distance_km"]))
    return out


RADIATION_STATIONS = 6


def _radiation_stations(data: dict[str, Any], lat: float, lon: float) -> list[dict[str, Any]]:
    """The nearest dose rate stations whatever their level, so the app can show the background."""
    found = []
    for it in data.get("radiation") or []:
        pt = _point(it)
        if pt is None or not isinstance(it.get("usv_h"), (int, float)):
            continue
        found.append((distance_km(lat, lon, *pt), it, pt))
    found.sort(key=lambda x: x[0])
    return [{
        "id": str(it.get("id")),
        "name": it.get("name") or "",
        "network": it.get("network") or "",
        "country": it.get("country") or "",
        "usv_h": it["usv_h"],
        "usual_usv_h": it.get("usual_usv_h"),
        "level": it.get("level") or "unknown",
        "anomaly": bool(it.get("anomaly")),
        "measured_at": it.get("measured_at"),
        "lat": pt[0],
        "lng": pt[1],
        "distance_km": round(d, 2),
    } for d, it, pt in found[:RADIATION_STATIONS]]


def nearby(data: dict[str, Any], lat: float, lon: float, radius_km: float = 30.0, limit: int = 50) -> dict[str, Any]:
    alerts = _alerts(data, lat, lon, radius_km)
    places = _places(data, lat, lon, radius_km)
    counts: dict[str, int] = {}
    for a in alerts:
        counts[a["severity"]] = counts.get(a["severity"], 0) + 1
    return {
        "generated_at": datetime.fromtimestamp(time.time(), timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"),
        "center": {"lat": lat, "lng": lon},
        "radius_km": radius_km,
        "counts": {"alerts": len(alerts), "places": len(places), "by_severity": counts},
        "alerts": alerts[:limit],
        "places": places[:limit],
        "radiation_stations": _radiation_stations(data, lat, lon),
    }


def latest_news(items: list[dict[str, Any]], limit: int = 30) -> list[dict[str, Any]]:
    """Headlines in the server's own order, trimmed to what the app shows."""
    out = []
    for it in items[:limit]:
        if not it.get("title"):
            continue
        coords = it.get("coords") if isinstance(it.get("coords"), list) and len(it.get("coords")) == 2 else None
        out.append({
            "title": it.get("title"),
            "link": it.get("link") or "",
            "published": it.get("published") or "",
            "source": it.get("source") or "",
            "risk_score": it.get("risk_score") if isinstance(it.get("risk_score"), (int, float)) else 0,
            "lat": coords[0] if coords else None,
            "lng": coords[1] if coords else None,
            "articles": int(it.get("cluster_count") or 1),
        })
    return out


FRONTLINE_MAX_POINTS = 400


def frontline(geojson: dict[str, Any] | None) -> list[dict[str, Any]]:
    """Occupied areas from the DeepState GeoJSON as plain rings of [lat, lng], thinned for a phone."""
    out: list[dict[str, Any]] = []
    for f in (geojson or {}).get("features") or []:
        geom = f.get("geometry") or {}
        polys = [geom.get("coordinates")] if geom.get("type") == "Polygon" else \
            geom.get("coordinates") if geom.get("type") == "MultiPolygon" else []
        name = (f.get("properties") or {}).get("name") or ""
        for poly in polys or []:
            if not poly or len(poly[0]) < 4:
                continue
            ring = poly[0]
            step = max(1, len(ring) // FRONTLINE_MAX_POINTS)
            pts = [[round(p[1], 4), round(p[0], 4)] for p in ring[::step] if len(p) >= 2]
            if len(pts) >= 4:
                out.append({"name": name, "ring": pts})
    return out
