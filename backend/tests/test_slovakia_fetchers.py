"""Parsers and store wiring for the Slovakia feeds (SSC roads, OSM points, MeshCore, Windy)."""

import json
from datetime import datetime, timezone
from types import SimpleNamespace

import pytest

from services.fetchers import slovakia
from services.fetchers._store import _data_lock, latest_data

SK = (47.70, 16.80, 49.65, 22.60)


def _ssc_page(icons, details):
    return (
        "<html><script>var mapScales = [1,2]; var mapEnvelope = {\"left\":1};"
        f" var mapObjectsIcons = {json.dumps(icons)}; var mapObjectsDetails = {json.dumps(details)};"
        " var other = 1;</script></html>"
    )


# Nitra (48.30465 N, 18.07849 E) in UTM 34N.
NITRA = {"x": 283365.38757633104, "y": 5354287.454882132}


def test_utm_to_wgs84_matches_reference_points():
    lat, lng = slovakia.utm_to_wgs84(NITRA["x"], NITRA["y"])
    assert lat == pytest.approx(48.30465, abs=1e-5)
    assert lng == pytest.approx(18.07849, abs=1e-5)
    lat, lng = slovakia.utm_to_wgs84(500000, 5428081.77)
    assert lng == pytest.approx(21.0, abs=1e-9)
    assert lat == pytest.approx(49.0, abs=0.01)


def test_parse_ssc_map_builds_situations_conditions_and_weather():
    icons = {
        "situations.all": [
            {"domain": "situation", "guid": "s1", **NITRA, "color": "red", "icon": "times"},
            {"domain": "situation", "guid": "s2", **NITRA, "color": "green", "icon": "exclamation"},
        ],
        "surface.status": [
            {"domain": "conditions", "guid": "c1", **NITRA, "color": "teal", "icon": "grip lines"},
            {"domain": "conditions", "guid": "c-ok", **NITRA, "color": "green", "icon": "check"},
        ],
        "surface.frost": [{"domain": "conditions", "guid": "c1", **NITRA, "color": "red", "icon": "asterisk"}],
        "meteo.weather": [{"domain": "weather", "guid": "w1", **NITRA, "color": "blue", "icon": "cloud"}],
        "meteo.temperature": [{"domain": "weather", "guid": "w1", **NITRA, "color": "violet", "label": "-3"}],
    }
    details = {
        "situation": {
            "s1": {"header": "Nitra: Staničná", "content": "<P>Úsek uzatvorený.</P>\n<P>Obchádzka.</P>"},
            "s2": {"header": "D1 km 10", "content": "<P>Práce.</P><P>(očakávaná alebo plánovaná situácia)</P>"},
        },
        "conditions": {"c1": {"header": "I/18 km 687", "content": "zľadovatený sneh, 1&nbsp;cm"}},
        "weather": {"w1": {"header": "Nitra", "content": "-3&nbsp;°C, hmla"}},
    }
    records = {r["id"]: r for r in slovakia.parse_ssc_map(_ssc_page(icons, details), SK)}

    closure = records["ssc-situation-s1"]
    assert closure["kind"] == "situation" and closure["subtype"] == "closure"
    assert closure["severity"] == "critical" and closure["planned"] is False
    assert closure["description"] == "Úsek uzatvorený.\nObchádzka."
    assert closure["lat"] == pytest.approx(48.30465, abs=1e-5)

    planned = records["ssc-situation-s2"]
    assert planned["planned"] is True and planned["severity"] == "info"

    # The same road section in two condition layers keeps the most severe colour.
    cond = records["ssc-condition-c1"]
    assert cond["severity"] == "critical" and cond["subtype"] == "frost"
    assert cond["description"] == "zľadovatený sneh, 1 cm"
    assert "ssc-condition-c-ok" not in records

    station = records["ssc-weather-w1"]
    assert station["temperature_c"] == -3.0 and station["description"] == "-3 °C, hmla"


def test_parse_ssc_map_drops_points_outside_bbox():
    icons = {"situations.all": [{"guid": "s1", **NITRA, "color": "red", "icon": "times"}]}
    assert slovakia.parse_ssc_map(_ssc_page(icons, {}), (40.0, 0.0, 41.0, 1.0)) == []


def test_parse_ssc_map_raises_when_page_layout_changes():
    with pytest.raises(ValueError):
        slovakia.parse_ssc_map("<html>no map objects</html>", SK)


def test_parse_osm_elements_maps_speed_cameras_and_police():
    elements = [
        {"type": "node", "id": 1, "lat": 48.1, "lon": 17.1, "tags": {"highway": "speed_camera", "maxspeed": "90"}},
        {"type": "way", "id": 2, "center": {"lat": 48.2, "lon": 17.2},
         "tags": {"amenity": "police", "name": "OO PZ Ružinov", "addr:city": "Bratislava"}},
        {"type": "node", "id": 3, "tags": {"amenity": "police"}},
    ]
    cam, police = slovakia.parse_osm_elements(elements)
    assert cam["kind"] == "speed_camera" and cam["title"] == "Rýchlostný radar (90 km/h)"
    assert police["id"] == "osm-way-2" and police["title"] == "OO PZ Ružinov"
    assert police["description"] == "Bratislava"


def test_build_osm_query_uses_bbox():
    q = slovakia.build_osm_query(SK)
    assert '"highway"="speed_camera"](47.7,16.8,49.65,22.6)' in q


def test_parse_meshcore_nodes_filters_region_and_age():
    now = datetime(2026, 11, 29, 12, tzinfo=timezone.utc)
    nodes = [
        {"public_key": "aa" * 32, "type": 2, "adv_name": "BA-Repeater", "adv_lat": 48.15, "adv_lon": 17.11,
         "last_advert": "2026-11-28T10:00:00.000Z", "params": {"freq": 869.618, "sf": 8, "bw": 62.5, "cr": 8}},
        {"public_key": "bb" * 32, "type": 1, "adv_lat": 48.15, "adv_lon": 17.11,
         "last_advert": "2026-10-01T10:00:00.000Z"},  # too old
        {"public_key": "cc" * 32, "type": 3, "adv_lat": 52.5, "adv_lon": 13.4,
         "last_advert": "2026-11-28T10:00:00.000Z"},  # Berlin
        {"public_key": "dd" * 32, "type": 2, "adv_lat": 0, "adv_lon": 0,
         "last_advert": "2026-11-28T10:00:00.000Z"},  # no position
    ]
    records = slovakia.parse_meshcore_nodes(nodes, SK, max_age_days=14, now=now)
    assert [r["name"] for r in records] == ["BA-Repeater"]
    assert records[0]["node_type"] == "repeater" and records[0]["freq_mhz"] == 869.618
    assert records[0]["id"] == "meshcore-" + "aa" * 8


def test_region_bbox_env_override(monkeypatch):
    monkeypatch.setenv("SB_REGION_BBOX", "48,17,49,18")
    assert slovakia.region_bbox() == (48.0, 17.0, 49.0, 18.0)
    monkeypatch.setenv("SB_REGION_BBOX", "nonsense")
    assert slovakia.region_bbox() == SK


def test_fetch_sk_roads_keeps_cached_ssc_records_when_ssc_fails(monkeypatch):
    cached = {"id": "ssc-situation-old", "kind": "situation", "source": "SSC zjazdnost.sk"}
    with _data_lock:
        latest_data["sk_roads"] = [cached]
    monkeypatch.setattr(slovakia, "fetch_ssc_roads", lambda bbox: (_ for _ in ()).throw(ConnectionError("down")))
    monkeypatch.setattr(
        slovakia, "fetch_osm_road_points",
        lambda bbox: [{"id": "osm-node-1", "kind": "speed_camera", "source": "OpenStreetMap"}],
    )
    slovakia.fetch_sk_roads()
    with _data_lock:
        ids = sorted(r["id"] for r in latest_data["sk_roads"])
    assert ids == ["osm-node-1", "ssc-situation-old"]


def test_fetch_meshcore_keeps_cache_on_error(monkeypatch):
    with _data_lock:
        latest_data["meshcore_nodes"] = [{"id": "meshcore-cached"}]
    monkeypatch.setattr(slovakia, "fetch_with_curl", lambda *a, **k: SimpleNamespace(status_code=502))
    slovakia.fetch_meshcore_nodes()
    with _data_lock:
        assert latest_data["meshcore_nodes"] == [{"id": "meshcore-cached"}]


def test_windy_fetches_priority_countries_before_global(monkeypatch):
    from services import cctv_pipeline

    calls = []

    def fake_get(url, params, headers, timeout):
        calls.append(dict(params))
        country = params.get("countries")
        if params["offset"] > 0:
            return SimpleNamespace(status_code=200, json=lambda: {"webcams": []})
        cams = [
            {"webcamId": 1 if country else 2, "title": "Cam",
             "location": {"latitude": 48.1, "longitude": 17.1, "city": "Bratislava"},
             "images": {"current": {"preview": "https://img/1.jpg"}}},
            {"webcamId": 1, "title": "Dup",
             "location": {"latitude": 48.1, "longitude": 17.1},
             "images": {"current": {"preview": "https://img/1.jpg"}}},
        ]
        return SimpleNamespace(status_code=200, json=lambda: {"webcams": cams})

    monkeypatch.setenv("WINDY_API_KEY", "test")
    monkeypatch.setenv("WINDY_WEBCAM_COUNTRIES", "SK, cz ,bad1")
    monkeypatch.setattr(cctv_pipeline.requests, "get", fake_get)
    cams = cctv_pipeline.WindyWebcamsIngestor().fetch_data()

    assert [c.get("countries") for c in calls] == ["SK", "CZ", None]
    assert sorted(c["id"] for c in cams) == ["WINDY-1", "WINDY-2"]
    assert cams[0]["source_agency"] == "Windy: Bratislava"
