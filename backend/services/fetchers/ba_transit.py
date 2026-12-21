"""Slovak buses, trams and trolleybuses placed by their timetables.

* DPB (Dopravný podnik Bratislava) city transport, CC-BY 4.0, published by
  the city (listed in the Mobility Database as tld-3363).
* Regional and long-distance bus operators (ARRIVA, SAD, Slovak Lines...),
  IDS BK and DPMP Prešov city transport from the community "transiq" GTFS
  mirrors at transiq.xhyrom.dev, the same sources Transitous uses.
* MHD Nitra, read from the operator's per-line PDF timetables (nitra_mhd).
  Most other city transport (e.g. Košice) has no open timetable.

Nobody publishes live vehicle positions, so vehicles are placed where the
timetable says they are, interpolated between consecutive stops along a
straight line. The DPB timetable is large (about 46 MB of stop times), so only
trips running yesterday, today or tomorrow are kept, in compact int arrays.
"""

from __future__ import annotations

import csv
import io
import logging
import math
import threading
import time
import zipfile
from array import array
from bisect import bisect_right
from dataclasses import dataclass
from datetime import date, datetime, timedelta
from pathlib import Path
from typing import Any
from zoneinfo import ZoneInfo

from services.fetchers import nitra_mhd
from services.fetchers._store import _data_lock, _mark_fresh, latest_data
from services.network_utils import fetch_with_curl

logger = logging.getLogger(__name__)

TZ = ZoneInfo("Europe/Bratislava")
FEEDS = {
    "dpb": {
        "label": "DPB Bratislava",
        "url": "https://www.arcgis.com/sharing/rest/content/items/aba12fd2cbac4843bc7406151bc66106/data",
    },
    "idsbk": {
        "label": "IDS BK",
        "url": "https://transiq.xhyrom.dev/gtfs/sk/ids-bk_regional.zip",
    },
}
_TRANSIQ = "https://transiq.xhyrom.dev/gtfs/sk/"
for _key, _label in (
    ("dpmp", "DPMP Prešov"),
    ("a-express-sro", "A-Express"),
    ("arriva-liorbus-as", "ARRIVA Liorbus"),
    ("arriva-michalovce-as", "ARRIVA Michalovce"),
    ("arriva-nitra-as", "ARRIVA Nitra"),
    ("arriva-nove-zamky-as", "ARRIVA Nové Zámky"),
    ("arriva-trnava-as", "ARRIVA Trnava"),
    ("cestovna-kancelaria-daka", "DAKA"),
    ("regiojet-as", "RegioJet"),
    ("sad-dunajska-streda-as", "SAD Dunajská Streda"),
    ("sad-humenne-as", "SAD Humenné"),
    ("sad-lucenec-as", "SAD Lučenec"),
    ("sad-poprad-as", "SAD Poprad"),
    ("sad-presov-sk", "SAD Prešov"),
    ("sad-prievidza-as", "SAD Prievidza"),
    ("sad-trencin-as", "SAD Trenčín"),
    ("sad-zilina-as", "SAD Žilina"),
    ("sad-zvolen-as", "SAD Zvolen"),
    ("slovak-lines-express-as", "Slovak Lines Express"),
):
    FEEDS[_key] = {"label": _label, "url": f"{_TRANSIQ}{_key}.zip"}
# Built locally instead of downloaded: "build" returns the GTFS zip, "place"
# positions a stop the timetable gives no coordinates for, near "region".
FEEDS["nitra-mhd"] = {
    "label": "MHD Nitra",
    "build": nitra_mhd.download,
    "place": nitra_mhd.place_stop,
    "region": nitra_mhd.REGION,
}
# City transport (trams, trolleybuses, city buses); every other feed is regional
# and long-distance buses. Each has its own map layer.
CITY_FEEDS = frozenset({"dpb", "dpmp", "nitra-mhd"})
LAYER_CITY = "ba_transit"
LAYER_REGIONAL = "sk_buses"


def feed_category(key: str) -> str:
    return "mhd" if key in CITY_FEEDS else "regional"


_DATA_DIR = Path(__file__).resolve().parents[2] / "data"
_REFRESH_S = 24 * 60 * 60

# GTFS route_type (basic and extended) -> vehicle kind; None for modes this
# layer does not draw (trains come from the ŽSR timetable, ferries etc.).
def vehicle_kind(route_type: int) -> str | None:
    if route_type == 0 or 900 <= route_type < 1000:
        return "tram"
    if route_type == 11 or 800 <= route_type < 900:
        return "trolleybus"
    if route_type == 3 or 200 <= route_type < 300 or 700 <= route_type < 800:
        return "bus"
    return None


@dataclass
class Trip:
    line: str
    kind: str
    headsign: str
    agency: str
    service_id: str
    # Flattened (stop_index, arrival_s, departure_s) per stop, in stop order.
    times: array

    @property
    def first_dep(self) -> int:
        return self.times[2]

    @property
    def last_arr(self) -> int:
        return self.times[-2]


@dataclass
class Feed:
    key: str
    label: str
    names: list[str]
    lats: array
    lons: array
    trips: list[Trip]
    calendar: dict[str, tuple[tuple[bool, ...], date, date]]
    exceptions: dict[tuple[str, date], int]
    built_for: date
    loaded_at: float

    def runs_on(self, service_id: str, day: date) -> bool:
        exc = self.exceptions.get((service_id, day))
        if exc == 1:
            return True
        if exc == 2:
            return False
        cal = self.calendar.get(service_id)
        return bool(cal and cal[1] <= day <= cal[2] and cal[0][day.weekday()])


_lock = threading.Lock()
_feeds: dict[str, Feed] = {}


def _rows(zf: zipfile.ZipFile, name: str):
    with zf.open(name) as fh:
        yield from csv.DictReader(io.TextIOWrapper(fh, encoding="utf-8-sig"))


def _secs(hms: str) -> int | None:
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


# Every feed here serves Slovakia and its neighbours (long-distance coaches
# reach Prague, Budapest, Vienna...); anything outside is a placeholder.
def _plausible(lat: float, lon: float) -> bool:
    return 42.0 <= lat <= 55.0 and 9.0 <= lon <= 28.0


def _place_stops(
    unplaced: list[tuple[str, str]], region: tuple[float, float], place: Any = None
) -> list[tuple[str, str, tuple[float, float]]]:
    """OSM positions for stops the feed leaves at (-1, -1); the rest stay skipped
    and vehicles interpolate between the neighbouring known stops."""
    try:
        from services.fetchers.sk_bus_stops import get_index

        index = get_index()
    except Exception as e:  # noqa: BLE001 — placing stops is a bonus
        logger.warning("BA transit: stop index unavailable: %s", e)
        return []
    if index is None:
        return []
    out = []
    for stop_id, name in unplaced:
        pt = place(index, name) if place else index.resolve(name, region)
        if pt and _plausible(*pt):
            out.append((stop_id, name, pt))
    return out


def parse_feed(key: str, label: str, blob: bytes, today: date) -> Feed:
    """Parse a GTFS zip, keeping only trips that run yesterday, today or tomorrow."""
    zf = zipfile.ZipFile(io.BytesIO(blob))
    names: list[str] = []
    lats, lons = array("d"), array("d")
    stop_index: dict[str, int] = {}
    unplaced: list[tuple[str, str]] = []
    for r in _rows(zf, "stops.txt"):
        try:
            lat, lon = float(r["stop_lat"]), float(r["stop_lon"])
        except (KeyError, ValueError):
            continue
        if not _plausible(lat, lon):
            # transiq feeds mark stops the national timetable has no position
            # for as (-1, -1); place them from OSM below where possible.
            unplaced.append((r["stop_id"], r["stop_name"].strip()))
            continue
        stop_index[r["stop_id"]] = len(names)
        names.append(r["stop_name"].strip())
        lats.append(lat)
        lons.append(lon)
    spec = FEEDS.get(key, {})
    region = (sum(lats) / len(lats), sum(lons) / len(lons)) if names else spec.get("region")
    if unplaced and region:
        placed = _place_stops(unplaced, region, spec.get("place"))
        for stop_id, name, (lat, lon) in placed:
            stop_index[stop_id] = len(names)
            names.append(name)
            lats.append(lat)
            lons.append(lon)
        logger.info("BA transit: %s placed %s of %s stops without coordinates", key, len(placed), len(unplaced))
    agencies = {r.get("agency_id", ""): r.get("agency_name", "").strip() for r in _rows(zf, "agency.txt")}
    default_agency = next(iter(agencies.values()), label)
    routes = {}
    for r in _rows(zf, "routes.txt"):
        try:
            rtype = int(r.get("route_type") or 3)
        except ValueError:
            rtype = 3
        kind = vehicle_kind(rtype)
        if kind is None:
            continue
        routes[r["route_id"]] = (
            (r.get("route_short_name") or r.get("route_long_name") or "").strip(),
            kind,
            agencies.get(r.get("agency_id", ""), default_agency),
        )
    calendar: dict[str, tuple[tuple[bool, ...], date, date]] = {}
    if "calendar.txt" in zf.namelist():
        for r in _rows(zf, "calendar.txt"):
            start, end = _day(r["start_date"]), _day(r["end_date"])
            if start and end:
                days = tuple(r[d] == "1" for d in ("monday", "tuesday", "wednesday", "thursday", "friday", "saturday", "sunday"))
                calendar[r["service_id"]] = (days, start, end)
    # Only yesterday..tomorrow matter (the feed is re-filtered daily); bus
    # operators list a year of holidays per service, which adds up across feeds.
    window = {today - timedelta(days=1), today, today + timedelta(days=1)}
    exceptions: dict[tuple[str, date], int] = {}
    if "calendar_dates.txt" in zf.namelist():
        for r in _rows(zf, "calendar_dates.txt"):
            d = _day(r["date"])
            if d in window:
                exceptions[(r["service_id"], d)] = int(r["exception_type"])
    feed = Feed(key, label, names, lats, lons, [], calendar, exceptions, today, time.time())
    days = [today - timedelta(days=1), today, today + timedelta(days=1)]
    meta: dict[str, tuple[str, str, str, str, str]] = {}
    for r in _rows(zf, "trips.txt"):
        sid = r["service_id"]
        if not any(feed.runs_on(sid, d) for d in days):
            continue
        route = routes.get(r["route_id"])
        if route:
            meta[r["trip_id"]] = (route[0], route[1], (r.get("trip_headsign") or "").strip(), route[2], sid)
    rows: dict[str, list[tuple[int, int, int, int]]] = {}
    for r in _rows(zf, "stop_times.txt"):
        tid = r["trip_id"]
        if tid not in meta:
            continue
        idx = stop_index.get(r["stop_id"])
        arr = _secs(r.get("arrival_time") or r.get("departure_time") or "")
        dep = _secs(r.get("departure_time") or r.get("arrival_time") or "")
        if idx is None or arr is None or dep is None:
            continue
        rows.setdefault(tid, []).append((int(r["stop_sequence"]), idx, arr, dep))
    for tid, items in rows.items():
        if len(items) < 2:
            continue
        items.sort()
        flat = array("i")
        for _, idx, arr, dep in items:
            flat.extend((idx, arr, dep))
        line, kind, headsign, agency, sid = meta[tid]
        feed.trips.append(Trip(line, kind, headsign or names[items[-1][1]], agency, sid, flat))
    return feed


def _download(key: str) -> bytes:
    from services.network_utils import outbound_user_agent

    if "build" in FEEDS[key]:
        return FEEDS[key]["build"]()
    resp = fetch_with_curl(
        FEEDS[key]["url"], timeout=180, headers={"User-Agent": outbound_user_agent("ba-transit")}, follow_redirects=True
    )
    blob = resp.content
    if resp.status_code != 200 or blob[:2] != b"PK":
        raise ConnectionError(f"HTTP {resp.status_code}, not a zip")
    return blob


# Parsing every feed takes about a minute of CPU; spread it over several runs
# so the API stays responsive. A feed built for yesterday still covers today.
_MAX_LOADS_PER_RUN = 3


def _is_fresh(feed: Feed | None, today: date) -> bool:
    return bool(feed and feed.built_for == today and time.time() - feed.loaded_at < _REFRESH_S)


def get_feed(key: str, today: date) -> Feed | None:
    """Parsed feed for ``today``; downloads daily, re-filters when the date changes, falls back to disk."""
    with _lock:
        feed = _feeds.get(key)
        if _is_fresh(feed, today):
            return feed
        path = _DATA_DIR / f"ba_transit_{key}.zip"
        blob = None
        stale = not path.exists() or time.time() - path.stat().st_mtime > _REFRESH_S
        if stale:
            try:
                blob = _download(key)
                path.parent.mkdir(parents=True, exist_ok=True)
                path.write_bytes(blob)
            except Exception as e:  # noqa: BLE001
                logger.warning("BA transit: %s download failed: %s", key, e)
        if blob is None:
            try:
                blob = path.read_bytes()
            except OSError:
                return feed
        try:
            started = time.perf_counter()
            feed = parse_feed(key, FEEDS[key]["label"], blob, today)
        except Exception as e:  # noqa: BLE001
            logger.warning("BA transit: %s parse failed: %s", key, e)
            return _feeds.get(key)
        _feeds[key] = feed
        logger.info(
            "BA transit: %s loaded, %s trips for %s, %.1fs", key, len(feed.trips), today, time.perf_counter() - started
        )
        return feed


def _bearing(lat1: float, lon1: float, lat2: float, lon2: float) -> float:
    p1, p2 = math.radians(lat1), math.radians(lat2)
    dl = math.radians(lon2 - lon1)
    x = math.sin(dl) * math.cos(p2)
    y = math.cos(p1) * math.sin(p2) - math.sin(p1) * math.cos(p2) * math.cos(dl)
    return (math.degrees(math.atan2(x, y)) + 360) % 360


def _hhmm(s: int) -> str:
    s %= 24 * 3600
    return f"{s // 3600:02d}:{s % 3600 // 60:02d}"


def vehicle_position(feed: Feed, trip: Trip, t: int) -> dict[str, Any] | None:
    times = trip.times
    if t < trip.first_dep or t > trip.last_arr:
        return None
    n = len(times) // 3
    arrivals = [times[3 * k + 1] for k in range(n)]
    i = max(0, bisect_right(arrivals, t) - 1)
    stop, dep = times[3 * i], times[3 * i + 2]
    lat, lon = feed.lats[stop], feed.lons[stop]
    if t <= dep or i + 1 >= n:
        nxt = times[3 * (i + 1)] if i + 1 < n else None
        return {"lat": lat, "lng": lon, "heading": None, "at": feed.names[stop],
                "next": feed.names[nxt] if nxt is not None else None,
                "next_time": times[3 * (i + 1) + 1] if nxt is not None else None}
    nstop, narr = times[3 * (i + 1)], times[3 * (i + 1) + 1]
    nlat, nlon = feed.lats[nstop], feed.lons[nstop]
    frac = min(1.0, (t - dep) / max(1, narr - dep))
    return {"lat": lat + (nlat - lat) * frac, "lng": lon + (nlon - lon) * frac,
            "heading": round(_bearing(lat, lon, nlat, nlon), 1), "at": None,
            "next": feed.names[nstop], "next_time": narr}


def positions(now: datetime | None = None, categories: set[str] | None = None) -> list[dict[str, Any]]:
    now = (now or datetime.now(TZ)).astimezone(TZ)
    today = now.date()
    out: list[dict[str, Any]] = []
    loads = 0
    for key in FEEDS:
        if categories is not None and feed_category(key) not in categories:
            continue
        feed = _feeds.get(key)
        usable = feed is not None and feed.built_for >= today - timedelta(days=1)
        if not _is_fresh(feed, today) and (loads < _MAX_LOADS_PER_RUN or not usable):
            if loads >= _MAX_LOADS_PER_RUN:
                continue  # not loaded yet; a later run picks it up
            loads += 1
            feed = get_feed(key, today)
        if feed is None:
            continue
        for back in (0, 1):
            day = today - timedelta(days=back)
            midnight = datetime(day.year, day.month, day.day, tzinfo=TZ)
            t = int((now - midnight).total_seconds())
            for n, trip in enumerate(feed.trips):
                if t < trip.first_dep or t > trip.last_arr or not feed.runs_on(trip.service_id, day):
                    continue
                pos = vehicle_position(feed, trip, t)
                if pos is None:
                    continue
                if pos["at"]:
                    status = f"Na zastávke {pos['at']}"
                elif pos["next"]:
                    status = f"Ďalšia zastávka {pos['next']} o {_hhmm(pos['next_time'])}"
                else:
                    status = ""
                out.append({
                    "id": f"{key}-{day:%Y%m%d}-{n}",
                    "line": trip.line,
                    "kind": trip.kind,
                    "headsign": trip.headsign,
                    "operator": trip.agency or feed.label,
                    "lat": round(pos["lat"], 6),
                    "lng": round(pos["lng"], 6),
                    "heading": pos["heading"],
                    "status": status,
                    "source": feed.label,
                    "category": feed_category(key),
                })
    return out


def fetch_ba_transit() -> None:
    """Refresh ``ba_transit`` (only while a dashboard has the layer on; the timetables are big)."""
    from services.fetchers._store import is_any_active

    categories = {c for c, layer in (("mhd", LAYER_CITY), ("regional", LAYER_REGIONAL)) if is_any_active(layer)}
    if not categories:
        return
    vehicles = positions(categories=categories)
    if not vehicles and latest_data.get("ba_transit"):
        logger.warning("BA transit: no vehicles computed, keeping the previous snapshot")
        return
    with _data_lock:
        latest_data["ba_transit"] = vehicles
    _mark_fresh("ba_transit")
    kinds: dict[str, int] = {}
    for v in vehicles:
        kinds[v["kind"]] = kinds.get(v["kind"], 0) + 1
    logger.info("BA transit: %s vehicles %s", len(vehicles), kinds)


_warming = threading.Event()


def ensure_feeds_loaded() -> bool:
    """True when every feed is parsed for today; otherwise start loading them in the
    background (once) so a stop popup works with the bus layers switched off."""
    today = datetime.now(TZ).date()
    if all(_is_fresh(_feeds.get(k), today) for k in FEEDS):
        return True
    if not _warming.is_set():
        _warming.set()

        def load() -> None:
            try:
                for key in FEEDS:
                    get_feed(key, today)
            finally:
                _warming.clear()

        threading.Thread(target=load, name="transit-warm", daemon=True).start()
    return False


def departures(
    lat: float,
    lng: float,
    name: str = "",
    limit: int = 12,
    now: datetime | None = None,
    window_min: int = 90,
    whole_day: bool = False,
) -> list[dict[str, Any]]:
    """Departures (timetable) from loaded feeds at stops within ~120 m of a point,
    preferring stops whose name ends like ``name``: the next ``window_min`` minutes, or
    with ``whole_day`` today's whole service day (past ones marked ``past``)."""
    now = (now or datetime.now(TZ)).astimezone(TZ)
    today = now.date()
    t_now = int((now - datetime(today.year, today.month, today.day, tzinfo=TZ)).total_seconds())
    t_from = 0 if whole_day else t_now - 60
    t_to = 30 * 3600 if whole_day else t_now + max(1, window_min) * 60
    want = "".join(c for c in name.lower() if c.isalnum())
    cos = math.cos(math.radians(lat))
    out: list[dict[str, Any]] = []
    for key, feed in list(_feeds.items()):
        near, named = set(), set()
        for i, (slat, slon) in enumerate(zip(feed.lats, feed.lons)):
            if abs(slat - lat) > 0.004:
                continue
            d = math.hypot((slat - lat) * 111_320, (slon - lng) * 111_320 * cos)
            if d > 400:
                continue
            # Feeds and OSM place a stop's platforms apart: a stop of the same name counts up to 400 m away.
            if want and "".join(c for c in feed.names[i].lower() if c.isalnum()).endswith(want[-12:]):
                named.add(i)
            elif d <= 120:
                near.add(i)
        near = named or near
        if not near:
            continue
        for trip in feed.trips:
            if trip.first_dep > t_to or trip.last_arr < t_from:
                continue
            times = trip.times
            for j in range(0, len(times) - 3, 3):  # not the last stop: nothing departs there
                if times[j] in near and t_from <= times[j + 2] <= t_to:
                    if feed.runs_on(trip.service_id, today):
                        out.append({
                            "time": _hhmm(times[j + 2]),
                            "in_min": max(0, (times[j + 2] - t_now) // 60),
                            "past": times[j + 2] < t_now - 60,
                            "_t": times[j + 2],
                            "line": trip.line,
                            "kind": trip.kind,
                            "headsign": trip.headsign,
                            "operator": trip.agency or feed.label,
                        })
                    break
    out.sort(key=lambda d: (d["_t"], d["line"]))
    seen, uniq = set(), []
    for d in out:
        k = (d.pop("_t"), d["line"], d["headsign"])
        if k not in seen:
            seen.add(k)
            uniq.append(d)
    return uniq[:limit]
