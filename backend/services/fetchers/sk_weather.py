"""Weather in Slovak districts: current conditions and official warnings.

* Warnings: SHMÚ via Meteoalarm (EUMETNET), issued per district (okres).
* Current conditions: Open-Meteo for each district seat.
* District seats are geocoded once (Open-Meteo geocoding) and cached on disk.

One record per district carries the weather and its active warnings, so the
map can show a temperature label and, where warned, a coloured badge.
"""

from __future__ import annotations

import json
import logging
import time
import unicodedata
from datetime import datetime, timezone
from pathlib import Path
from typing import Any
from urllib.parse import urlencode

from services.fetchers._store import _data_lock, _mark_fresh, latest_data
from services.network_utils import fetch_with_curl

logger = logging.getLogger(__name__)

METEOALARM_URL = "https://feeds.meteoalarm.org/api/v1/warnings/feeds-slovakia"
OPEN_METEO_URL = "https://api.open-meteo.com/v1/forecast"
_DISTRICTS_FILE = Path(__file__).resolve().parents[2] / "data" / "sk_districts.json"
_WEATHER_REFRESH_S = 30 * 60  # 72 districts per call; keeps Open-Meteo use modest
# Meteoalarm warning areas (SHMÚ issues per district; Bratislava I-V and
# Košice I-IV are one area each) and the town used for the weather reading.
DISTRICTS = [
    "Bratislava", "Malacky", "Pezinok", "Senec",
    "Dunajská Streda", "Galanta", "Hlohovec", "Piešťany", "Senica", "Skalica", "Trnava",
    "Bánovce nad Bebravou", "Ilava", "Myjava", "Nové Mesto nad Váhom", "Partizánske",
    "Považská Bystrica", "Prievidza", "Púchov", "Trenčín",
    "Komárno", "Levice", "Nitra", "Nové Zámky", "Šaľa", "Topoľčany", "Zlaté Moravce",
    "Bytča", "Čadca", "Dolný Kubín", "Kysucké Nové Mesto", "Liptovský Mikuláš", "Martin",
    "Námestovo", "Ružomberok", "Turčianske Teplice", "Tvrdošín", "Žilina",
    "Banská Bystrica", "Banská Štiavnica", "Brezno", "Detva", "Krupina", "Lučenec", "Poltár",
    "Revúca", "Rimavská Sobota", "Veľký Krtíš", "Zvolen", "Žarnovica", "Žiar nad Hronom",
    "Bardejov", "Humenné", "Kežmarok", "Levoča", "Medzilaborce", "Poprad", "Prešov", "Sabinov",
    "Snina", "Stará Ľubovňa", "Stropkov", "Svidník", "Vranov nad Topľou",
    "Gelnica", "Košice", "Košice okolie", "Michalovce", "Rožňava", "Sobrance",
    "Spišská Nová Ves", "Trebišov",
]
# Districts not named after a town: a point inside them instead.
_FIXED = {"Košice okolie": (48.70, 21.05)}
GEOCODE_URL = "https://geocoding-api.open-meteo.com/v1/search"
LEVELS = {1: "green", 2: "yellow", 3: "orange", 4: "red"}
WMO_SK = {
    0: "jasno", 1: "prevažne jasno", 2: "polojasno", 3: "zamračené", 45: "hmla", 48: "námrazová hmla",
    51: "slabé mrholenie", 53: "mrholenie", 55: "silné mrholenie", 56: "mrznúce mrholenie", 57: "mrznúce mrholenie",
    61: "slabý dážď", 63: "dážď", 65: "silný dážď", 66: "mrznúci dážď", 67: "mrznúci dážď",
    71: "slabé sneženie", 73: "sneženie", 75: "silné sneženie", 77: "snehové zrná",
    80: "prehánky", 81: "prehánky", 82: "silné prehánky", 85: "snehové prehánky", 86: "silné snehové prehánky",
    95: "búrka", 96: "búrka s krupobitím", 99: "silná búrka s krupobitím",
}

_districts: list[dict[str, Any]] = []
_weather: dict[str, Any] = {"at": 0.0, "by_id": {}}


def norm(name: str) -> str:
    text = unicodedata.normalize("NFKD", name.lower().replace("okres", ""))
    return "".join(c for c in text if c.isalnum())


def _ua(tag: str) -> dict[str, str]:
    from services.network_utils import outbound_user_agent

    return {"User-Agent": outbound_user_agent(tag), "Accept": "application/json"}


def load_districts() -> list[dict[str, Any]]:
    """District seats with coordinates, geocoded once and cached on disk."""
    global _districts
    if _districts:
        return _districts
    try:
        cached = json.loads(_DISTRICTS_FILE.read_text(encoding="utf-8"))
        if isinstance(cached, list) and len(cached) == len(DISTRICTS):
            _districts = cached
            return _districts
    except (OSError, ValueError):
        pass
    found = []
    for name in DISTRICTS:
        if name in _FIXED:
            lat, lng = _FIXED[name]
        else:
            try:
                resp = fetch_with_curl(
                    f"{GEOCODE_URL}?{urlencode({'name': name, 'count': 5, 'language': 'sk', 'countryCode': 'SK'})}",
                    timeout=20,
                    headers=_ua("sk-weather"),
                )
                hits = [h for h in (resp.json().get("results") or []) if h.get("feature_code", "").startswith("PPL")]
            except Exception as e:  # noqa: BLE001
                logger.warning("SK weather: geocoding %s failed: %s", name, e)
                return []
            if not hits:
                logger.warning("SK weather: %s not found", name)
                continue
            best = max(hits, key=lambda h: h.get("population") or 0)
            lat, lng = best["latitude"], best["longitude"]
        found.append({"id": f"okres-{norm(name)}", "name": name, "lat": round(lat, 4), "lng": round(lng, 4)})
    if len(found) == len(DISTRICTS):
        try:
            _DISTRICTS_FILE.parent.mkdir(parents=True, exist_ok=True)
            _DISTRICTS_FILE.write_text(json.dumps(found, ensure_ascii=False), encoding="utf-8")
        except OSError:
            pass
        _districts = found
    return found


def _ts(value: str | None) -> float | None:
    if not value:
        return None
    try:
        return datetime.fromisoformat(value.replace("Z", "+00:00")).timestamp()
    except ValueError:
        return None


def parse_warnings(feed: dict[str, Any], now: float) -> dict[str, list[dict[str, Any]]]:
    """Active Slovak-language warnings keyed by normalised district name."""
    out: dict[str, list[dict[str, Any]]] = {}
    seen: set[tuple[str, str, str]] = set()
    for w in feed.get("warnings") or []:
        for info in (w.get("alert") or {}).get("info") or []:
            if info.get("language") != "sk":
                continue
            expires = _ts(info.get("expires"))
            if expires is not None and expires < now:
                continue
            params = {p.get("valueName"): p.get("value", "") for p in info.get("parameter") or []}
            try:
                level = int(str(params.get("awareness_level", "1")).split(";")[0])
            except ValueError:
                level = 1
            if level < 2:
                continue
            onset = info.get("onset") or info.get("effective")
            for area in info.get("area") or []:
                key = norm(area.get("areaDesc") or "")
                dedupe = (key, info.get("event") or "", onset or "")
                if not key or dedupe in seen:
                    continue
                seen.add(dedupe)
                out.setdefault(key, []).append({
                    "event": info.get("event") or "",
                    "level": level,
                    "color": LEVELS.get(level, "yellow"),
                    "type": str(params.get("awareness_type", "")).split(";")[-1].strip(),
                    "onset": onset,
                    "expires": info.get("expires"),
                    "description": (info.get("description") or "").strip(),
                    "instruction": (info.get("instruction") or "").strip(),
                })
    for items in out.values():
        items.sort(key=lambda x: (-x["level"], x["onset"] or ""))
    return out


def _fetch_weather(districts: list[dict[str, Any]], now: float) -> None:
    if now - _weather["at"] < _WEATHER_REFRESH_S and _weather["by_id"]:
        return
    params = {
        "latitude": ",".join(str(d["lat"]) for d in districts),
        "longitude": ",".join(str(d["lng"]) for d in districts),
        "current": "temperature_2m,apparent_temperature,precipitation,weather_code,wind_speed_10m,wind_gusts_10m,snow_depth",
        "timezone": "Europe/Bratislava",
    }
    resp = fetch_with_curl(f"{OPEN_METEO_URL}?{urlencode(params)}", timeout=40, headers=_ua("sk-weather"))
    if resp.status_code != 200:
        raise ConnectionError(f"Open-Meteo HTTP {resp.status_code}")
    data = resp.json()
    rows = data if isinstance(data, list) else [data]
    by_id = {}
    for d, row in zip(districts, rows):
        cur = row.get("current") or {}
        by_id[d["id"]] = {
            "temp": cur.get("temperature_2m"),
            "feels_like": cur.get("apparent_temperature"),
            "precip_mm": cur.get("precipitation"),
            "weather_code": cur.get("weather_code"),
            "summary": WMO_SK.get(cur.get("weather_code"), ""),
            "wind_kmh": cur.get("wind_speed_10m"),
            "gusts_kmh": cur.get("wind_gusts_10m"),
            "snow_cm": round(cur["snow_depth"] * 100) if cur.get("snow_depth") is not None else None,
            "observed": cur.get("time"),
        }
    _weather.update(at=now, by_id=by_id)


def fetch_sk_weather() -> None:
    """Every 10 minutes: warnings each run, weather every 30 minutes."""
    from services.fetchers._store import is_any_active

    if not is_any_active("sk_weather"):
        return
    districts = load_districts()
    if not districts:
        logger.warning("SK weather: no district list yet")
        return
    now = time.time()
    try:
        _fetch_weather(districts, now)
    except Exception as e:  # noqa: BLE001 — keep the previous readings
        logger.warning("SK weather: Open-Meteo failed: %s", e)
    warnings: dict[str, list[dict[str, Any]]] = {}
    try:
        resp = fetch_with_curl(METEOALARM_URL, timeout=30, headers=_ua("sk-weather"))
        if resp.status_code != 200:
            raise ConnectionError(f"HTTP {resp.status_code}")
        warnings = parse_warnings(resp.json(), now)
    except Exception as e:  # noqa: BLE001
        logger.warning("SK weather: Meteoalarm failed: %s", e)
        prev = {d["id"]: d.get("warnings") or [] for d in latest_data.get("sk_weather") or []}
        warnings = {norm(d["name"]): prev.get(d["id"], []) for d in districts}
    records = []
    for d in districts:
        w = warnings.get(norm(d["name"]), [])
        records.append({
            **d,
            **_weather["by_id"].get(d["id"], {}),
            "warnings": w,
            "max_level": max((x["level"] for x in w), default=0),
            "source": "SHMÚ / Meteoalarm, Open-Meteo",
        })
    with _data_lock:
        latest_data["sk_weather"] = records
    _mark_fresh("sk_weather")
    warned = sum(1 for r in records if r["max_level"] >= 2)
    logger.info("SK weather: %s districts, %s with warnings", len(records), warned)
