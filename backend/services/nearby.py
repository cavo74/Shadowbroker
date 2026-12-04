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


def _places(data: dict[str, Any], lat: float, lon: float, radius_km: float) -> list[dict[str, Any]]:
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
        for d, it, pt in found[:PLACES_PER_KIND]:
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
        severity = "critical" if sev == "critical" else "info"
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
    }
