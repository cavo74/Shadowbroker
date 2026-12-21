"""Transitous map/trips -> regional train positions."""

from types import SimpleNamespace

import pytest

from services.fetchers import transitous_trains as tt



def _encode(points, precision=5):
    out, prev = [], (0, 0)
    for lat, lon in points:
        cur = (round(lat * 10**precision), round(lon * 10**precision))
        for d in (cur[0] - prev[0], cur[1] - prev[1]):
            v = ~(d << 1) if d < 0 else d << 1
            while v >= 0x20:
                out.append(chr((0x20 | (v & 0x1F)) + 63))
                v >>= 5
            out.append(chr(v + 63))
        prev = cur
    return "".join(out)


# Breclav -> Wien Hbf, straight two-point track.
TRACK = _encode([(48.75393, 16.89317), (48.18518, 16.37714)])


def _seg(trip_id, name, dep, arr, mode="HIGHSPEED_RAIL", realtime=False, polyline=TRACK):
    return {
        "trips": [{"tripId": trip_id, "routeShortName": name}],
        "mode": mode,
        "departure": dep,
        "arrival": arr,
        "realTime": realtime,
        "from": {"name": "Breclav", "lat": 48.75393, "lon": 16.89317},
        "to": {"name": "Wien Hbf", "lat": 48.18518, "lon": 16.37714},
        "polyline": polyline,
    }


def test_decode_polyline_reference_example():
    # Example from Google's polyline documentation.
    pts = tt.decode_polyline("_p~iF~ps|U_ulLnnqC_mqNvxq`@")
    assert pts == [(38.5, -120.2), (40.7, -120.95), (43.252, -126.453)]


def test_parse_segments_keeps_foreign_rail_only():
    raw = [
        _seg("20261201_22:55_at-Railway-2026_x", "RJ 177", "2026-12-01T21:55:00Z", "2026-12-01T22:51:00Z"),
        _seg("20261201_22:55_sk-zsr_1", "EC 280", "2026-12-01T21:55:00Z", "2026-12-01T22:51:00Z"),
        _seg("20261201_22:55_at-Bus_2", "123", "2026-12-01T21:55:00Z", "2026-12-01T22:51:00Z", mode="BUS"),
    ]
    segs = tt.parse_segments(raw)
    assert [s["name"] for s in segs] == ["RJ 177"]
    assert segs[0]["dataset"] == "at-Railway-2026"
    assert segs[0]["cum"][-1] > 50


@pytest.fixture
def window(monkeypatch):
    raw = [
        _seg("20261201_22:00_at-Railway-2026_x", "RJ 177", "2026-12-01T22:00:00Z", "2026-12-01T23:00:00Z"),
        _seg("20261201_22:00_de-DELFI_y", "RJ 177", "2026-12-01T22:00:00Z", "2026-12-01T23:00:00Z", realtime=True),
        _seg("20261201_22:00_cz-CZPTT_z", "EC 280", "2026-12-01T22:00:00Z", "2026-12-01T23:00:00Z"),
    ]
    monkeypatch.setattr(tt, "fetch_with_curl", lambda *a, **k: SimpleNamespace(status_code=200, json=lambda: raw))
    monkeypatch.setattr(tt, "_cache", {"fetched_at": 0.0, "until": 0.0, "segments": []})
    from datetime import datetime

    return datetime.fromisoformat("2026-12-01T22:30:00+00:00").timestamp()


def test_positions_follow_track_dedupe_and_skip_slovak_copies(window):
    trains = tt.positions(exclude_names={"EC 280"}, now=window)
    assert [t["name"] for t in trains] == ["RJ 177"]
    rj = trains[0]
    assert rj["realtime"] is True  # the real-time copy wins
    assert rj["lat"] == pytest.approx((48.75393 + 48.18518) / 2, abs=0.01)
    assert rj["route"] == "Breclav → Wien Hbf"
    assert rj["operator"] == "DB / Germany"
    assert rj["speed_kmh"] > 50 and 180 < rj["heading"] < 270


def test_positions_keep_last_window_when_refresh_fails(window, monkeypatch):
    first = tt.positions(now=window)
    monkeypatch.setattr(tt, "fetch_with_curl", lambda *a, **k: SimpleNamespace(status_code=503))
    again = tt.positions(now=window + tt._REFRESH_S + 1)
    assert {t["name"] for t in again} == {t["name"] for t in first}
