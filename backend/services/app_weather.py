"""Weather at a point for the phone app: Open-Meteo now, the next hours and days, and the
SHMÚ (Meteoalarm) warnings of the Slovak district the point lies in."""

from __future__ import annotations

import logging
import math
import threading
import time
from typing import Any
from urllib.parse import urlencode

from services.fetchers import sk_weather
from services.network_utils import fetch_with_curl

logger = logging.getLogger(__name__)

_CACHE_S = 10 * 60
_lock = threading.Lock()
_forecasts: dict[tuple[float, float], tuple[float, dict[str, Any]]] = {}
_warnings: dict[str, Any] = {"at": 0.0, "by_district": {}}


def _km(lat1: float, lon1: float, lat2: float, lon2: float) -> float:
    p1, p2 = math.radians(lat1), math.radians(lat2)
    a = math.sin((p2 - p1) / 2) ** 2 + math.cos(p1) * math.cos(p2) * math.sin(math.radians(lon2 - lon1) / 2) ** 2
    return 6371 * 2 * math.asin(math.sqrt(a))


def parse_forecast(data: dict[str, Any]) -> dict[str, Any]:
    """Current conditions, the next 12 hours and 3 days, with Slovak descriptions."""
    cur = data.get("current") or {}
    hourly = data.get("hourly") or {}
    daily = data.get("daily") or {}
    now_iso = cur.get("time") or ""
    times = hourly.get("time") or []
    start = next((i for i, t in enumerate(times) if t >= now_iso[:13]), 0)
    hours = []
    for i in range(start, min(start + 12, len(times))):
        code = (hourly.get("weather_code") or [None] * len(times))[i]
        hours.append({
            "time": times[i][-5:],
            "temp": (hourly.get("temperature_2m") or [None] * len(times))[i],
            "precip_prob": (hourly.get("precipitation_probability") or [None] * len(times))[i],
            "weather_code": code,
        })
    days = []
    for i, day in enumerate((daily.get("time") or [])[:3]):
        code = (daily.get("weather_code") or [None] * 3)[i]
        days.append({
            "date": day,
            "min": (daily.get("temperature_2m_min") or [None] * 3)[i],
            "max": (daily.get("temperature_2m_max") or [None] * 3)[i],
            "precip_mm": (daily.get("precipitation_sum") or [None] * 3)[i],
            "weather_code": code,
            "summary": sk_weather.WMO_SK.get(code, ""),
        })
    code = cur.get("weather_code")
    return {
        "temp": cur.get("temperature_2m"),
        "feels_like": cur.get("apparent_temperature"),
        "weather_code": code,
        "summary": sk_weather.WMO_SK.get(code, ""),
        "is_day": bool(cur.get("is_day", 1)),
        "wind_kmh": cur.get("wind_speed_10m"),
        "gusts_kmh": cur.get("wind_gusts_10m"),
        "humidity": cur.get("relative_humidity_2m"),
        "precip_mm": cur.get("precipitation"),
        "hours": hours,
        "days": days,
    }


def _forecast(lat: float, lon: float) -> dict[str, Any]:
    key = (round(lat, 2), round(lon, 2))
    now = time.time()
    with _lock:
        hit = _forecasts.get(key)
        if hit and now - hit[0] < _CACHE_S:
            return hit[1]
    params = {
        "latitude": key[0],
        "longitude": key[1],
        "current": "temperature_2m,apparent_temperature,relative_humidity_2m,precipitation,weather_code,"
                   "wind_speed_10m,wind_gusts_10m,is_day",
        "hourly": "temperature_2m,precipitation_probability,weather_code",
        "daily": "weather_code,temperature_2m_max,temperature_2m_min,precipitation_sum",
        "forecast_days": 3,
        "timezone": "auto",
    }
    resp = fetch_with_curl(f"{sk_weather.OPEN_METEO_URL}?{urlencode(params)}", timeout=20,
                           headers=sk_weather._ua("app-weather"))
    if resp.status_code != 200:
        raise ConnectionError(f"Open-Meteo HTTP {resp.status_code}")
    out = parse_forecast(resp.json())
    with _lock:
        if len(_forecasts) > 500:
            _forecasts.clear()
        _forecasts[key] = (now, out)
    return out


def _district_warnings(lat: float, lon: float) -> tuple[str | None, list[dict[str, Any]]]:
    """Warnings of the nearest Slovak district seat within 40 km (none outside Slovakia)."""
    districts = sk_weather.load_districts()
    if not districts:
        return None, []
    best = min(districts, key=lambda d: _km(lat, lon, d["lat"], d["lng"]))
    if _km(lat, lon, best["lat"], best["lng"]) > 40:
        return None, []
    now = time.time()
    with _lock:
        fresh = now - _warnings["at"] < _CACHE_S
    if not fresh:
        try:
            resp = fetch_with_curl(sk_weather.METEOALARM_URL, timeout=20, headers=sk_weather._ua("app-weather"))
            if resp.status_code == 200:
                parsed = sk_weather.parse_warnings(resp.json(), now)
                with _lock:
                    _warnings.update(at=now, by_district=parsed)
        except Exception as e:  # noqa: BLE001 — warnings are optional
            logger.warning("App weather: Meteoalarm failed: %s", e)
    with _lock:
        items = _warnings["by_district"].get(sk_weather.norm(best["name"]), [])
    return best["name"], [{k: w.get(k) for k in ("event", "level", "color", "onset", "expires", "description")}
                          for w in items]


def weather_at(lat: float, lon: float) -> dict[str, Any]:
    out = _forecast(lat, lon)
    district, warnings = _district_warnings(lat, lon)
    return {**out, "district": district, "warnings": warnings, "source": "Open-Meteo, SHMÚ / Meteoalarm"}
