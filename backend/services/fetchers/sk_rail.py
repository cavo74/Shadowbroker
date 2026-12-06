"""Slovak passenger trains and stations from the ŽSR GTFS timetable.

ŽSR publishes the national passenger timetable ("Grafikon vlakovej dopravy
vo formáte GTFS", CC0) in the National Open Data Catalogue. There is no open
live-position feed, so trains are placed where the timetable says they should
be right now: interpolated between consecutive stops along a straight line,
without delays. Records are marked ``telemetry_quality = "scheduled"``.

* ``scheduled_positions()`` feeds the shared ``trains`` layer (see trains.py).
* ``fetch_rail_stations()`` fills ``rail_stations`` with every stop and its
  next departures.
"""

from __future__ import annotations

import csv
import io
import logging
import math
import threading
import time
import zipfile
from bisect import bisect_right
from dataclasses import dataclass, field
from datetime import date, datetime, timedelta
from pathlib import Path
from typing import Any
from zoneinfo import ZoneInfo

from services.fetchers._store import _data_lock, _mark_fresh, latest_data
from services.network_utils import fetch_with_curl

logger = logging.getLogger(__name__)

TZ = ZoneInfo("Europe/Bratislava")
SPARQL_URL = "https://data.slovensko.sk/api/sparql"
DATASET_TITLE = "Grafikon vlakovej dopravy vo formáte GTFS"
# Known catalogue download (used when the SPARQL lookup fails).
FALLBACK_URL = "https://data.slovensko.sk/download?id=556da5af-9e8a-4674-95f8-d0005299fe90"
_CACHE_FILE = Path(__file__).resolve().parents[2] / "data" / "sk_gtfs.zip"
_REFRESH_S = 24 * 60 * 60
_DEPARTURES_PER_STATION = 6
_DEPARTURE_WINDOW_S = 3 * 60 * 60

_lock = threading.Lock()


@dataclass
class Trip:
    trip_id: str
    service_id: str
    name: str
    number: str
    headsign: str
    operator: str
    # (stop_id, arrival_s, departure_s) in stop order; seconds after service-day midnight.
    stops: list[tuple[str, int, int]] = field(default_factory=list)


@dataclass
class Timetable:
    stops: dict[str, tuple[str, float, float]]
    trips: list[Trip]
    calendar: dict[str, tuple[tuple[bool, ...], date, date]]
    exceptions: dict[tuple[str, date], int]
    valid_to: date | None
    loaded_at: float

    def runs_on(self, service_id: str, day: date) -> bool:
        exc = self.exceptions.get((service_id, day))
        if exc == 1:
            return True
        if exc == 2:
            return False
        cal = self.calendar.get(service_id)
        return bool(cal and cal[1] <= day <= cal[2] and cal[0][day.weekday()])


_timetable: Timetable | None = None


def _seconds(hms: str) -> int | None:
    try:
        h, m, s = (int(p) for p in hms.strip().split(":"))
    except ValueError:
        return None
    return h * 3600 + m * 60 + s


def _day(value: str) -> date | None:
    try:
        return datetime.strptime(value.strip(), "%Y%m%d").date()
    except ValueError:
        return None


def _rows(zf: zipfile.ZipFile, name: str):
    with zf.open(name) as fh:
        yield from csv.DictReader(io.TextIOWrapper(fh, encoding="utf-8-sig"))


def _title(text: str) -> str:
    # Route long names come in capitals ("VALAŠSKÝ EXPRES").
    return text.title() if text.isupper() else text


def parse_gtfs(blob: bytes) -> Timetable:
    zf = zipfile.ZipFile(io.BytesIO(blob))
    agencies = {r["agency_id"]: r.get("agency_name", "").strip() for r in _rows(zf, "agency.txt")}
    stops: dict[str, tuple[str, float, float]] = {}
    for r in _rows(zf, "stops.txt"):
        try:
            stops[r["stop_id"]] = (r["stop_name"].strip(), float(r["stop_lat"]), float(r["stop_lon"]))
        except (KeyError, ValueError):
            continue
    routes = {r["route_id"]: r for r in _rows(zf, "routes.txt")}
    trips: dict[str, Trip] = {}
    for r in _rows(zf, "trips.txt"):
        route = routes.get(r["route_id"], {})
        short = (route.get("route_short_name") or "").strip()
        long_name = _title((route.get("route_long_name") or "").strip())
        trips[r["trip_id"]] = Trip(
            trip_id=r["trip_id"],
            service_id=r["service_id"],
            name=f"{short} {long_name}".strip() or short,
            number=(r.get("trip_short_name") or short).strip(),
            headsign=(r.get("trip_headsign") or "").strip(),
            operator=agencies.get(route.get("agency_id", ""), ""),
        )
    rows: dict[str, list[tuple[int, str, int, int]]] = {}
    for r in _rows(zf, "stop_times.txt"):
        trip = trips.get(r["trip_id"])
        if trip is None or r["stop_id"] not in stops:
            continue
        arr = _seconds(r.get("arrival_time") or r.get("departure_time") or "")
        dep = _seconds(r.get("departure_time") or r.get("arrival_time") or "")
        if arr is None or dep is None:
            continue
        rows.setdefault(trip.trip_id, []).append((int(r["stop_sequence"]), r["stop_id"], arr, dep))
    for trip_id, items in rows.items():
        items.sort()
        trips[trip_id].stops = [(stop_id, arr, dep) for _, stop_id, arr, dep in items]
    calendar: dict[str, tuple[tuple[bool, ...], date, date]] = {}
    for r in _rows(zf, "calendar.txt"):
        start, end = _day(r["start_date"]), _day(r["end_date"])
        if start and end:
            days = tuple(r[d] == "1" for d in ("monday", "tuesday", "wednesday", "thursday", "friday", "saturday", "sunday"))
            calendar[r["service_id"]] = (days, start, end)
    exceptions: dict[tuple[str, date], int] = {}
    if "calendar_dates.txt" in zf.namelist():
        for r in _rows(zf, "calendar_dates.txt"):
            d = _day(r["date"])
            if d:
                exceptions[(r["service_id"], d)] = int(r["exception_type"])
    valid_to = None
    if "feed_info.txt" in zf.namelist():
        for r in _rows(zf, "feed_info.txt"):
            valid_to = _day(r.get("feed_end_date") or "")
    return Timetable(
        stops=stops,
        trips=[t for t in trips.values() if len(t.stops) >= 2],
        calendar=calendar,
        exceptions=exceptions,
        valid_to=valid_to,
        loaded_at=time.time(),
    )


def _catalogue_urls() -> list[str]:
    """Download URLs of the dataset in the national catalogue, newest catalogue entries first."""
    query = (
        "PREFIX dct: <http://purl.org/dc/terms/> PREFIX dcat: <http://www.w3.org/ns/dcat#> "
        "SELECT ?url WHERE { ?d a dcat:Dataset ; dct:title ?t ; dcat:distribution ?x . "
        "?x dcat:downloadURL ?url . "
        f'FILTER(STR(?t) = "{DATASET_TITLE}") }}'
    )
    from urllib.parse import urlencode

    resp = fetch_with_curl(
        f"{SPARQL_URL}?{urlencode({'query': query})}",
        timeout=30,
        headers={"Accept": "application/sparql-results+json", "User-Agent": _user_agent()},
    )
    if resp.status_code != 200:
        raise ConnectionError(f"SPARQL HTTP {resp.status_code}")
    urls = [b["url"]["value"] for b in resp.json().get("results", {}).get("bindings", [])]
    # The catalogue's own download links serve the zip; the ŽSR site link now redirects to a web page.
    return sorted(set(urls), key=lambda u: "data.slovensko.sk" not in u)


def _user_agent() -> str:
    from services.network_utils import outbound_user_agent

    return outbound_user_agent("sk-rail")


def _download() -> bytes:
    try:
        urls = _catalogue_urls()
    except Exception as e:  # noqa: BLE001 — fall back to the known link
        logger.warning("SK rail: catalogue lookup failed: %s", e)
        urls = []
    if FALLBACK_URL not in urls:
        urls.append(FALLBACK_URL)
    errors = []
    for url in urls:
        try:
            resp = fetch_with_curl(url, timeout=120, headers={"User-Agent": _user_agent()}, follow_redirects=True)
            blob = resp.content
            if resp.status_code == 200 and blob[:2] == b"PK":
                return blob
            errors.append(f"{url}: HTTP {resp.status_code}, not a zip")
        except Exception as e:  # noqa: BLE001
            errors.append(f"{url}: {e}")
    raise ConnectionError("; ".join(errors))


def get_timetable(force: bool = False) -> Timetable | None:
    """The parsed timetable, refreshed daily; falls back to the copy on disk."""
    global _timetable
    with _lock:
        if _timetable and not force and time.time() - _timetable.loaded_at < _REFRESH_S:
            return _timetable
        blob = None
        try:
            blob = _download()
            _CACHE_FILE.parent.mkdir(parents=True, exist_ok=True)
            _CACHE_FILE.write_bytes(blob)
        except Exception as e:  # noqa: BLE001
            logger.warning("SK rail: GTFS download failed: %s", e)
            if _timetable:
                _timetable.loaded_at = time.time() - _REFRESH_S + 3600  # retry in an hour
                return _timetable
            try:
                blob = _CACHE_FILE.read_bytes()
            except OSError:
                return None
        try:
            _timetable = parse_gtfs(blob)
        except Exception as e:  # noqa: BLE001
            logger.warning("SK rail: GTFS parse failed: %s", e)
            return _timetable
        logger.info(
            "SK rail: timetable with %s trips, %s stops (valid to %s)",
            len(_timetable.trips), len(_timetable.stops), _timetable.valid_to,
        )
        return _timetable


def _haversine_km(lat1: float, lon1: float, lat2: float, lon2: float) -> float:
    p1, p2 = math.radians(lat1), math.radians(lat2)
    a = math.sin((p2 - p1) / 2) ** 2 + math.cos(p1) * math.cos(p2) * math.sin(math.radians(lon2 - lon1) / 2) ** 2
    return 2 * 6371.0 * math.asin(min(1.0, math.sqrt(a)))


def _bearing(lat1: float, lon1: float, lat2: float, lon2: float) -> float:
    p1, p2 = math.radians(lat1), math.radians(lat2)
    dl = math.radians(lon2 - lon1)
    x = math.sin(dl) * math.cos(p2)
    y = math.cos(p1) * math.sin(p2) - math.sin(p1) * math.cos(p2) * math.cos(dl)
    return (math.degrees(math.atan2(x, y)) + 360) % 360


def _hhmm(seconds: int) -> str:
    seconds %= 24 * 3600
    return f"{seconds // 3600:02d}:{seconds % 3600 // 60:02d}"


def trip_position(tt: Timetable, trip: Trip, t: int) -> dict[str, Any] | None:
    """Where ``trip`` is ``t`` seconds after its service-day midnight, or None if not running."""
    stops = trip.stops
    if t < stops[0][2] or t > stops[-1][1]:
        return None
    # Last stop reached by t; the train either dwells there or is on the way to the next one.
    i = max(0, bisect_right([s[1] for s in stops], t) - 1)
    stop_id, _arr, dep = stops[i]
    name, lat, lon = tt.stops[stop_id]
    if t <= dep or i + 1 >= len(stops):
        nxt = stops[i + 1] if i + 1 < len(stops) else None
        return {
            "lat": lat, "lng": lon, "speed": 0.0, "heading": None, "at": name,
            "next": tt.stops[nxt[0]][0] if nxt else None, "next_time": nxt[1] if nxt else None,
        }
    n_id, n_arr, _ = stops[i + 1]
    n_name, n_lat, n_lon = tt.stops[n_id]
    span = max(1, n_arr - dep)
    frac = min(1.0, (t - dep) / span)
    return {
        "lat": lat + (n_lat - lat) * frac,
        "lng": lon + (n_lon - lon) * frac,
        "speed": round(_haversine_km(lat, lon, n_lat, n_lon) / (span / 3600), 1),
        "heading": round(_bearing(lat, lon, n_lat, n_lon), 1),
        "at": None,
        "next": n_name,
        "next_time": n_arr,
    }


def _service_clock(now: datetime) -> list[tuple[date, int]]:
    """(service day, seconds since that day's midnight) for today and yesterday (trips past 24:00)."""
    local = now.astimezone(TZ)
    out = []
    for back in (0, 1):
        day = local.date() - timedelta(days=back)
        midnight = datetime(day.year, day.month, day.day, tzinfo=TZ)
        out.append((day, int((local - midnight).total_seconds())))
    return out


def scheduled_positions(now: datetime | None = None) -> list[dict[str, Any]]:
    """Trains running right now according to the timetable (raw records for trains.py)."""
    tt = get_timetable()
    if tt is None:
        return []
    now = now or datetime.now(TZ)
    out: list[dict[str, Any]] = []
    for day, t in _service_clock(now):
        for trip in tt.trips:
            if not tt.runs_on(trip.service_id, day):
                continue
            pos = trip_position(tt, trip, t)
            if pos is None:
                continue
            first = tt.stops[trip.stops[0][0]][0]
            last = tt.stops[trip.stops[-1][0]][0]
            if pos["at"]:
                status = f"V stanici {pos['at']}"
            elif pos["next"]:
                status = f"Ďalšia zastávka {pos['next']} o {_hhmm(pos['next_time'])}"
            else:
                status = "Podľa cestovného poriadku"
            out.append(
                {
                    "id": f"SK-{trip.trip_id}-{day:%Y%m%d}",
                    "name": trip.name,
                    "number": trip.number,
                    "operator": trip.operator,
                    "lat": pos["lat"],
                    "lng": pos["lng"],
                    "speed_kmh": pos["speed"],
                    "heading": pos["heading"],
                    "route": f"{first} → {last}",
                    "status": status,
                }
            )
    return out


def trip_timetable(tt: Timetable, train_id: str, now: datetime | None = None) -> dict[str, Any] | None:
    """All stops of a running Slovak train (id ``SK-<trip_id>-<YYYYMMDD>`` from the trains
    layer) with scheduled times, and which of them it has already left."""
    if not train_id.startswith("SK-") or len(train_id) < 13:
        return None
    trip_id, day_text = train_id[3:-9], train_id[-8:]
    day = _day(day_text)
    trip = next((t for t in tt.trips if t.trip_id == trip_id), None)
    if trip is None or day is None:
        return None
    now = now or datetime.now(TZ)
    midnight = datetime(day.year, day.month, day.day, tzinfo=TZ)
    t = int((now.astimezone(TZ) - midnight).total_seconds())
    stops = []
    for stop_id, arr, dep in trip.stops:
        name, lat, lon = tt.stops[stop_id]
        stops.append({"name": name, "arrival": _hhmm(arr), "departure": _hhmm(dep),
                      "lat": lat, "lng": lon, "passed": dep < t})
    return {"id": train_id, "name": trip.name, "number": trip.number, "operator": trip.operator,
            "headsign": trip.headsign, "stops": stops}


def station_departures(tt: Timetable, now: datetime) -> dict[str, list[dict[str, str]]]:
    """Next departures per stop within the window (all trips, today and yesterday's late ones)."""
    window: dict[str, list[tuple[int, dict[str, str]]]] = {}
    for day, t in _service_clock(now):
        for trip in tt.trips:
            if trip.stops[-1][1] < t or trip.stops[0][2] > t + _DEPARTURE_WINDOW_S:
                continue
            if not tt.runs_on(trip.service_id, day):
                continue
            last_stop = tt.stops[trip.stops[-1][0]][0]
            for idx, (stop_id, _arr, dep) in enumerate(trip.stops[:-1]):
                if t <= dep <= t + _DEPARTURE_WINDOW_S:
                    window.setdefault(stop_id, []).append(
                        (dep - t, {"time": _hhmm(dep), "train": trip.name, "to": trip.headsign or last_stop})
                    )
    return {
        stop_id: [d for _, d in sorted(items, key=lambda x: x[0])[:_DEPARTURES_PER_STATION]]
        for stop_id, items in window.items()
    }


def fetch_rail_stations() -> None:
    """Refresh ``rail_stations`` (every stop in the GTFS feed plus its next departures)."""
    tt = get_timetable()
    if tt is None:
        logger.warning("SK rail: no timetable, keeping cached stations")
        return
    now = datetime.now(TZ)
    deps = station_departures(tt, now)
    today = now.date()
    daily: dict[str, int] = {}
    for trip in tt.trips:
        if tt.runs_on(trip.service_id, today):
            for stop_id, _a, _d in trip.stops:
                daily[stop_id] = daily.get(stop_id, 0) + 1
    records = [
        {
            "id": f"sk-rail-{stop_id}",
            "name": name,
            "lat": round(lat, 6),
            "lng": round(lon, 6),
            "trains_today": daily.get(stop_id, 0),
            "next_departures": deps.get(stop_id, []),
            "source": "ŽSR GTFS",
        }
        for stop_id, (name, lat, lon) in tt.stops.items()
    ]
    with _data_lock:
        latest_data["rail_stations"] = records
        latest_data["rail_timetable_valid_to"] = tt.valid_to.isoformat() if tt.valid_to else None
    _mark_fresh("rail_stations")
    logger.info("SK rail: %s stations", len(records))

