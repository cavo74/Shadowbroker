"""Bratislava region transit from GTFS timetables."""

import io
import zipfile
from datetime import date, datetime

import pytest

from services.fetchers import ba_transit as bt

FILES = {
    "agency.txt": "agency_id,agency_name,agency_url,agency_timezone\n1,DPB,https://dpb.sk,Europe/Bratislava\n",
    "stops.txt": "stop_id,stop_name,stop_lat,stop_lon\nA,Hodžovo nám.,48.150,17.107\nB,Poštová,48.146,17.108\nC,Nám. SNP,48.144,17.111\n",
    "routes.txt": "route_id,agency_id,route_short_name,route_type\nT1,1,1,0\nB93,1,93,3\nTR,1,201,11\n",
    "trips.txt": (
        "route_id,service_id,trip_id,trip_headsign\n"
        "T1,wd,t1,Nám. SNP\nB93,we,b1,Nám. SNP\nTR,wd,tr1,\n"
    ),
    "stop_times.txt": (
        "trip_id,arrival_time,departure_time,stop_id,stop_sequence\n"
        "t1,07:28:00,07:28:00,A,1\nt1,07:30:00,07:31:00,B,2\nt1,07:33:00,07:33:00,C,3\n"
        "b1,07:28:00,07:28:00,A,1\nb1,07:33:00,07:33:00,C,2\n"
        "tr1,23:58:00,23:58:00,A,1\ntr1,24:04:00,24:04:00,C,2\n"
    ),
    "calendar.txt": (
        "service_id,monday,tuesday,wednesday,thursday,friday,saturday,sunday,start_date,end_date\n"
        "wd,1,1,1,1,1,0,0,20261201,20261231\nwe,0,0,0,0,0,1,1,20261201,20261231\n"
    ),
}


def _zip() -> bytes:
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w") as zf:
        for name, text in FILES.items():
            zf.writestr(name, text)
    return buf.getvalue()


@pytest.fixture
def feed(monkeypatch):
    f = bt.parse_feed("dpb", "DPB Bratislava", _zip(), date(2026, 12, 2))
    monkeypatch.setattr(bt, "FEEDS", {"dpb": {"label": "DPB Bratislava", "url": "x"}})
    monkeypatch.setattr(bt, "_feeds", {"dpb": f})
    monkeypatch.setattr(bt, "_DATA_DIR", __import__("pathlib").Path("/nonexistent"))

    def no_network(key):
        raise ConnectionError("offline")

    monkeypatch.setattr(bt, "_download", no_network)
    return f


def _at(day, hh, mm):
    return datetime(2026, 12, day, hh, mm, tzinfo=bt.TZ)


def test_parse_keeps_only_trips_near_today(feed):
    # Wednesday 2 Dec: the weekend-only bus is outside yesterday..tomorrow.
    assert sorted(t.line for t in feed.trips) == ["1", "201"]
    kinds = {t.line: t.kind for t in feed.trips}
    assert kinds == {"1": "tram", "201": "trolleybus"}
    trolley = next(t for t in feed.trips if t.line == "201")
    assert trolley.headsign == "Nám. SNP"  # falls back to the last stop


def test_positions_interpolate_and_dwell(feed):
    moving = bt.positions(_at(2, 7, 29))
    assert len(moving) == 1 and moving[0]["kind"] == "tram"
    assert moving[0]["lat"] == pytest.approx(48.148)
    assert moving[0]["status"] == "Ďalšia zastávka Poštová o 07:30"
    dwell = bt.positions(_at(2, 7, 30))[0]
    assert (dwell["lat"], dwell["status"]) == (48.146, "Na zastávke Poštová")
    assert bt.positions(_at(2, 7, 40)) == []


def test_trips_after_midnight_run_on_the_previous_service_day(feed):
    late = bt.positions(_at(3, 0, 1))
    assert [v["line"] for v in late] == ["201"]
    assert late[0]["id"].startswith("dpb-20261202-")


def test_placeholder_stop_coordinates_are_skipped(monkeypatch):
    # No OSM stop index (offline): the stop is skipped and trips interpolate.
    monkeypatch.setattr("services.fetchers.sk_bus_stops.get_index", lambda: None)
    files = dict(FILES)
    files["stops.txt"] = FILES["stops.txt"].replace("B,Poštová,48.146,17.108", "B,Poštová,-1.0,-1.0")
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w") as zf:
        for name, text in files.items():
            zf.writestr(name, text)
    f = bt.parse_feed("x", "X", buf.getvalue(), date(2026, 12, 2))
    assert "Poštová" not in f.names
    tram = next(t for t in f.trips if t.line == "1")
    assert len(tram.times) == 6  # A and C only; the tram runs straight between them
    assert all(48 < lat < 49 for lat in f.lats)


def test_placeholder_stop_placed_from_osm_index(monkeypatch):
    from services.fetchers.sk_bus_stops import Index

    idx = Index([["Poštová", 48.1462, 17.1081]], [["Bratislava", 48.1486, 17.1077]])
    monkeypatch.setattr("services.fetchers.sk_bus_stops.get_index", lambda: idx)
    files = dict(FILES)
    files["stops.txt"] = FILES["stops.txt"].replace("B,Poštová,48.146,17.108", "B,\"Bratislava,,Poštová\",-1.0,-1.0")
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w") as zf:
        for name, text in files.items():
            zf.writestr(name, text)
    feed = bt.parse_feed("t", "Test", buf.getvalue(), date(2026, 12, 2))
    i = feed.names.index("Bratislava,,Poštová")
    assert (feed.lats[i], feed.lons[i]) == (48.1462, 17.1081)


def test_vehicles_carry_category_and_regional_filter_skips_city_feeds(feed):
    v = bt.positions(_at(2, 7, 29))
    assert v[0]["category"] == "mhd"
    assert bt.positions(_at(2, 7, 29), categories={"regional"}) == []
    assert bt.feed_category("arriva-nitra-as") == "regional"


def test_departures_at_a_stop(feed):
    deps = bt.departures(48.146, 17.108, "Poštová", now=_at(2, 7, 20))
    assert [(d["time"], d["line"], d["headsign"], d["in_min"]) for d in deps] == [("07:31", "1", "Nám. SNP", 11)]
    # nothing departs from the last stop, and the weekend bus does not run on Wednesday
    assert bt.departures(48.144, 17.111, now=_at(2, 7, 20)) == []


def test_transit_payload_filters_by_layer():
    from routers.data import _transit_payload

    d = {"ba_transit": [{"id": 1, "category": "mhd"}, {"id": 2, "category": "regional"}]}
    assert _transit_payload(d, {"ba_transit": True}) == [{"id": 1, "category": "mhd"}]
    assert _transit_payload(d, {"sk_buses": True}) == [{"id": 2, "category": "regional"}]
    assert len(_transit_payload(d, {"ba_transit": True, "sk_buses": True})) == 2
    assert _transit_payload(d, {}) == []


def test_departures_whole_day_and_longer_window(feed):
    # At 10:00 the 07:31 tram is gone from the next-90-min view but listed (past) for the whole day.
    assert bt.departures(48.146, 17.108, "Poštová", now=_at(2, 10, 0)) == []
    day = bt.departures(48.146, 17.108, "Poštová", now=_at(2, 10, 0), whole_day=True)
    assert [(d["time"], d["line"], d["past"]) for d in day] == [("07:31", "1", True)]
    # From 05:00 a 3-hour window reaches it, a 90-minute one does not.
    assert bt.departures(48.146, 17.108, now=_at(2, 5, 0)) == []
    assert [d["time"] for d in bt.departures(48.146, 17.108, now=_at(2, 5, 0), window_min=180)] == ["07:31"]


def test_departures_match_same_named_stop_further_away(feed):
    # OSM puts the stop ~220 m from the feed's platform: the name still finds it, a bare point does not.
    assert bt.departures(48.148, 17.108, now=_at(2, 7, 0)) == []
    assert [d["time"] for d in bt.departures(48.148, 17.108, "Poštová", now=_at(2, 7, 0))] == ["07:31"]
