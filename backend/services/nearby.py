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

PLACE_LAYERS = {"hospitals": "hospital", "pharmacies": "pharmacy", "fire_stations": "fire", "embassies": "embassy"}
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
    for layer, kind in PLACE_LAYERS.items():
        found = []
        for it in data.get(layer) or []:
            pt = _point(it)
            if pt is None:
                continue
            d = distance_km(lat, lon, *pt)
            if d <= radius_km:
                found.append((d, it, pt))
        found.sort(key=lambda x: x[0])
        for d, it, pt in found[:per_kind]:
            out.append({
                "id": str(it.get("id")),
                "kind": kind,
                "subtype": it.get("subtype") or "",
                "name": it.get("name") or "",
                "lat": pt[0],
                "lng": pt[1],
                "distance_km": round(d, 2),
                "address": it.get("address") or "",
                "phone": it.get("phone") or "",
                "website": it.get("website") or "",
                "opening_hours": it.get("opening_hours") or "",
                "emergency": it.get("emergency"),
                "country": it.get("country") or "",
            })
    out.sort(key=lambda p: p["distance_km"])
    return out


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


ALERT_LAYERS = (
    ("sk_roads", _road_alert, _point),
    ("radiation", _radiation_alert, _point),
    ("earthquakes", _earthquake_alert, _point),
    ("news", _news_alert, _news_point),
)


def in_bbox(data: dict[str, Any], s: float, w: float, n: float, e: float, limit: int = 400) -> dict[str, Any]:
    """Everything on the visible map: alerts anywhere in the box, places only when zoomed in
    to a region (they number in the thousands)."""
    clat, clon = (s + n) / 2, (w + e) / 2

    def inside(pt: tuple[float, float]) -> bool:
        lat, lon = pt
        return s <= lat <= n and (w <= lon <= e if w <= e else (lon >= w or lon <= e))

    alerts: list[dict[str, Any]] = []
    for layer, build, locate in ALERT_LAYERS:
        for it in data.get(layer) or []:
            pt = locate(it)
            if pt is None or not inside(pt):
                continue
            alert = build(it)
            if alert is None:
                continue
            alerts.append({"id": str(it.get("id") or it.get("link") or f"{layer}-{pt}"), **alert,
                           "lat": pt[0], "lng": pt[1], "distance_km": round(distance_km(clat, clon, *pt), 2)})
    alerts.sort(key=lambda a: (SEVERITY_RANK.get(a["severity"], 9), a["distance_km"]))
    places: list[dict[str, Any]] = []
    if n - s <= PLACES_MAX_SPAN_DEG:
        radius = distance_km(clat, clon, n, e)
        places = [p for p in _places(data, clat, clon, radius, per_kind=PLACES_PER_KIND_BBOX)
                  if inside((p["lat"], p["lng"]))]
    counts: dict[str, int] = {}
    for a in alerts:
        counts[a["severity"]] = counts.get(a["severity"], 0) + 1
    return {
        "generated_at": datetime.fromtimestamp(time.time(), timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"),
        "counts": {"alerts": len(alerts), "places": len(places), "by_severity": counts},
        "alerts": alerts[:limit],
        "places": places,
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
