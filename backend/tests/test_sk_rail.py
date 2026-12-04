"""ŽSR GTFS timetable: parsing, scheduled positions and station departures."""

import io
import time
import zipfile
from datetime import datetime

import pytest

from services.fetchers import sk_rail

FILES = {
    "agency.txt": "agency_id,agency_name,agency_url,agency_timezone\n0,ZSSK,https://www.slovakrail.sk,Europe/Bratislava\n",
    "stops.txt": (
        "stop_id,stop_name,stop_lat,stop_lon\n"
        "A,Nitra,48.30,18.08\n"
        "B,Lužianky,48.34,18.04\n"
        "C,Leopoldov,48.44,17.77\n"
    ),
    "routes.txt": "route_id,agency_id,route_short_name,route_long_name,route_type\n1,0,REX 1804,,2\n2,0,Os 9999,NOČNÝ VLAK,2\n",
    "trips.txt": (
        "trip_id,route_id,service_id,trip_headsign,trip_short_name\n"
        "t1,1,weekday,Leopoldov,1804\n"
        "t2,2,weekday,Leopoldov,9999\n"
    ),
    "stop_times.txt": (
        "trip_id,arrival_time,departure_time,stop_id,stop_sequence\n"
        "t1,07:50:00,07:51:00,A,0\n"
        "t1,07:58:00,08:00:00,B,1\n"
        "t1,08:30:00,08:30:00,C,2\n"
        "t2,23:50:00,23:50:00,A,0\n"
        "t2,24:20:00,24:20:00,C,1\n"
    ),
    "calendar.txt": (
        "service_id,monday,tuesday,wednesday,thursday,friday,saturday,sunday,start_date,end_date\n"
        "weekday,1,1,1,1,1,0,0,20261201,20261212\n"
    ),
    "calendar_dates.txt": "service_id,date,exception_type\nweekday,20261203,2\n",
    "feed_info.txt": "feed_publisher_name,feed_publisher_url,feed_lang,feed_start_date,feed_end_date\nx,https://x,sk,20251214,20261212\n",
}


def _zip() -> bytes:
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w") as zf:
        for name, text in FILES.items():
            zf.writestr(name, text)
    return buf.getvalue()


@pytest.fixture
def timetable(monkeypatch):
    tt = sk_rail.parse_gtfs(_zip())
    tt.loaded_at = time.time()
    monkeypatch.setattr(sk_rail, "_timetable", tt)
    return tt


def _at(day: int, hh: int, mm: int) -> datetime:
    return datetime(2026, 12, day, hh, mm, tzinfo=sk_rail.TZ)


def test_parse_reads_trips_calendar_and_exceptions(timetable):
    assert len(timetable.trips) == 2 and len(timetable.stops) == 3
    assert timetable.valid_to.isoformat() == "2026-12-12"
    assert timetable.runs_on("weekday", _at(2, 0, 0).date())
    assert not timetable.runs_on("weekday", _at(3, 0, 0).date())  # removed by calendar_dates
    assert not timetable.runs_on("weekday", _at(5, 0, 0).date())  # Saturday
    names = {t.number: t.name for t in timetable.trips}
    assert names["9999"] == "Os 9999 Nočný Vlak"


def test_positions_interpolate_between_stops_and_dwell_at_stations(timetable):
    moving = {p["number"]: p for p in sk_rail.scheduled_positions(_at(2, 7, 54))}["1804"]
    # 3 of 7 minutes from Nitra to Lužianky.
    assert moving["lat"] == pytest.approx(48.30 + 0.04 * 3 / 7)
    assert moving["speed_kmh"] > 0 and moving["route"] == "Nitra → Leopoldov"
    assert moving["status"].startswith("Ďalšia zastávka Lužianky o 07:58")
    dwelling = {p["number"]: p for p in sk_rail.scheduled_positions(_at(2, 7, 59))}["1804"]
    assert (dwelling["lat"], dwelling["lng"], dwelling["speed_kmh"]) == (48.34, 18.04, 0.0)
    assert dwelling["status"] == "V stanici Lužianky"
    assert sk_rail.scheduled_positions(_at(2, 9, 0)) == []
    assert sk_rail.scheduled_positions(_at(3, 7, 54)) == []  # not running that day


def test_trips_past_midnight_belong_to_the_previous_service_day(timetable):
    night = sk_rail.scheduled_positions(_at(3, 0, 5))
    assert [p["number"] for p in night] == ["9999"]
    assert night[0]["id"].endswith("-20261202")


def test_station_departures_lists_upcoming_trains(timetable):
    deps = sk_rail.station_departures(timetable, _at(2, 7, 30))
    assert deps["A"] == [{"time": "07:51", "train": "REX 1804", "to": "Leopoldov"}]
    assert deps["B"][0]["time"] == "08:00"
    assert "C" not in deps  # terminus: arrivals only


def test_fetch_rail_stations_keeps_cache_without_timetable(monkeypatch):
    from services.fetchers._store import _data_lock, latest_data

    with _data_lock:
        latest_data["rail_stations"] = [{"id": "cached"}]
    monkeypatch.setattr(sk_rail, "get_timetable", lambda force=False: None)
    sk_rail.fetch_rail_stations()
    with _data_lock:
        assert latest_data["rail_stations"] == [{"id": "cached"}]


def test_trip_timetable_marks_stops_already_left(timetable):
    got = sk_rail.trip_timetable(timetable, "SK-t1-20261202", _at(2, 7, 59))
    assert [(x["name"], x["departure"], x["passed"]) for x in got["stops"]] == [
        ("Nitra", "07:51", True), ("Lužianky", "08:00", False), ("Leopoldov", "08:30", False)]
    assert got["name"] == "REX 1804"
    assert sk_rail.trip_timetable(timetable, "TR-whatever", _at(2, 8, 0)) is None
    assert sk_rail.trip_timetable(timetable, "SK-nope-20261202", _at(2, 8, 0)) is None
