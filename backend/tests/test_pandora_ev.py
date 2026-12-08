"""Pandora vehicle parsing and TomTom charger availability parsing."""

from services.fetchers import ev_availability
from services.fetchers.ev_availability import parse_availability, pick_station, tomtom_station
from services.fetchers.pandora import parse_vehicles


def test_parse_vehicles_reads_position_and_status_bits():
    devices = {123: {"id": 123, "name": "Octavia", "model": "DX-91"}}
    updates = {
        "stats": {
            "123": {
                "x": "48.3208", "y": "18.0923", "speed": 0, "rot": 270, "move": 0,
                "bit_state_1": 1 | 4,  # locked, engine running
                "engine_temp": 74, "cabin_temp": 18, "out_temp": -3, "voltage": 14.1,
                "fuel": 55, "mileage": 123456.7, "gsm_level": 3, "online": 1, "dtime": 8200, "dtime_rec": 1000,
                "can": {"mileage_CAN": 123460, "SOC": 37.5, "CAN_mileage_by_battery": 4, "charging_connect": True},
            }
        },
        "time": {"123": {"onlined": 990}},
    }
    [car] = parse_vehicles(devices, updates, now=1060)
    assert car["id"] == "pandora-123"
    assert (car["lat"], car["lng"]) == (48.3208, 18.0923)
    assert car["locked"] and car["engine_running"] and not car["alarm"]
    assert car["mileage_km"] == 123460
    assert car["age_s"] == 60
    assert car["fuel_pct"] == 55
    assert car["battery_soc"] == 37.5 and car["ev_range_km"] == 4
    assert car["plugged_in"] and not car["charging"]


def test_parse_vehicles_skips_devices_without_position():
    devices = {1: {"id": 1}, 2: {"id": 2}}
    updates = {"stats": {"1": {"x": 0, "y": 0}, "2": {"speed": 5}}}
    assert parse_vehicles(devices, updates, now=0) == []


def test_pick_station_takes_nearest_with_availability_id():
    results = [
        {"position": {"lat": 48.3300, "lon": 18.0900}, "dataSources": {"chargingAvailability": {"id": "far"}}},
        {"position": {"lat": 48.3209, "lon": 18.0924}, "poi": {"name": "ejoin", "brands": [{"name": "ejoin"}]},
         "dataSources": {"chargingAvailability": {"id": "near"}}},
        {"position": {"lat": 48.3208, "lon": 18.0923}},  # no id
    ]
    st = pick_station(results, 48.3208, 18.0923)
    assert st["availability_id"] == "near"
    assert st["operator"] == "ejoin"
    assert st["distance_m"] < 20


def test_pick_station_prefers_same_operator_further_away():
    results = [
        {"position": {"lat": 48.3214, "lon": 18.0940}, "poi": {"name": "GreenWay"},
         "dataSources": {"chargingAvailability": {"id": "gw"}}},  # ~140 m
        {"position": {"lat": 48.3226, "lon": 18.0943}, "poi": {"name": "ejoin", "brands": [{"name": "ejoin"}]},
         "dataSources": {"chargingAvailability": {"id": "ej"}}},  # ~250 m
    ]
    assert pick_station(results, 48.3208, 18.0923, "ejoin")["availability_id"] == "ej"
    # without an operator match only a charger within 150 m counts
    assert pick_station(results, 48.3208, 18.0923, "ZSE Drive")["availability_id"] == "gw"
    assert pick_station(results[1:], 48.3208, 18.0923, "") is None


def test_parse_availability_counts_per_connector():
    body = {
        "connectors": [
            {
                "type": "IEC62196Type2CCS",
                "total": 2,
                "availability": {
                    "current": {"available": 1, "occupied": 1, "reserved": 0, "unknown": 0, "outOfService": 0},
                    "perPowerLevel": [{"powerKW": 150.0, "available": 1}, {"powerKW": 50.0, "occupied": 1}],
                },
            },
            {"type": "IEC62196Type2Outlet", "total": 1, "availability": {"current": {"outOfService": 1}}},
        ]
    }
    ccs, t2 = parse_availability(body)
    assert ccs["group"] == "ccs" and ccs["available"] == 1 and ccs["occupied"] == 1
    assert ccs["power_kw"] == [50.0, 150.0]
    assert t2["group"] == "type2" and t2["out_of_service"] == 1 and t2["available"] == 0


def test_tomtom_station_maps_connectors_and_power():
    st = tomtom_station({
        "id": "abc",
        "position": {"lat": 48.32172, "lon": 18.035457},
        "poi": {"name": "ZSE Drive", "brands": [{"name": "ZSE Drive"}]},
        "address": {"streetName": "Hlohovecká", "municipality": "Nitra"},
        "chargingPark": {"connectors": [
            {"connectorType": "Chademo", "ratedPowerKW": 50},
            {"connectorType": "IEC62196Type2CCS", "ratedPowerKW": 50},
            {"connectorType": "IEC62196Type2Outlet", "ratedPowerKW": 22},
        ]},
    })
    assert st["id"] == "tt-abc" and st["source"] == "TomTom" and st["kind"] == "ev"
    assert st["sockets"] == {"chademo": 1, "ccs": 1, "type2": 1}
    assert st["max_kw"] == 50
    assert st["address"] == "Hlohovecká, Nitra"


def test_missing_chargers_drops_those_osm_has(monkeypatch):
    monkeypatch.setenv("TOMTOM_API_KEY", "x" * 32)
    found = [
        {"id": "tt-1", "kind": "ev", "lat": 48.32293, "lng": 18.03725},  # OSM "e.on", 10 m away
        {"id": "tt-2", "kind": "ev", "lat": 48.32172, "lng": 18.035457},
    ]
    ev_availability._areas[(48.32, 18.04, 3)] = (ev_availability.time.time(), found)
    osm = [{"kind": "ev", "lat": 48.322932, "lng": 18.037248}, {"kind": "fuel", "lat": 48.32172, "lng": 18.035457}]
    out = ev_availability.missing_chargers(48.3218, 18.0368, 3000, osm)
    assert [s["id"] for s in out["stations"]] == ["tt-2"]


def test_dedupe_sites_keeps_first_of_a_doubled_site():
    a = {"id": "tt-a", "lat": 48.32172, "lng": 18.035457}
    b = {"id": "tt-b", "lat": 48.321719, "lng": 18.035457}
    c = {"id": "tt-c", "lat": 48.323013, "lng": 18.037134}
    assert [s["id"] for s in ev_availability.dedupe_sites([a, b, c])] == ["tt-a", "tt-c"]


def test_parse_vehicles_reads_doors_trunk_and_handbrake():
    devices = {7: {"id": 7, "name": "Car"}}
    bits = 1 | (1 << 21) | (1 << 25) | (1 << 27)
    updates = {"stats": {"7": {"x": 48.1, "y": 17.1, "bit_state_1": bits, "can": {"CAN_TMPS_forvard_left": 2.4}}}}
    [car] = parse_vehicles(devices, updates, now=0)
    assert car["doors_open"] == ["driver"]
    assert car["trunk_open"] and car["handbrake"] and not car["hood_open"]
    assert car["tire_pressure"] == {"front_left": 2.4}
    assert car["km_to_service"] is None


def test_parse_history_shifts_unit_clock_and_sums_trips():
    from services.fetchers.pandora import parse_history

    now = 1_000_000
    feed = [
        {"type": 2, "obj": {"start": now - 3600 + 7200, "end": now - 1800 + 7200, "dtime_rec": now - 3600 + 5,
                            "len": 12.34, "speed": 88, "start_x": 48302631, "start_y": 18059345,
                            "end_x": 48309459, "end_y": 18104179, "alarm": 0}},
        {"type": 2, "obj": {"start": now - 10 * 86400, "end": now - 10 * 86400 + 600, "len": 5}},
        {"type": 0, "obj": {"time": now - 60 + 7200, "dtime_rec": now - 55, "eventid1": 3, "x": 48.3, "y": 18.0}},
        {"type": 0, "obj": {"time": now - 30, "eventid1": 999}},
    ]
    h = parse_history(feed, now)
    assert h["trips"][0]["start"] == now - 3600
    assert h["trips"][0]["from"] == [48.302631, 18.059345]
    assert h["today"] == {"trips": 1, "km": 12.3, "drive_s": 1800}
    assert h["month"]["trips"] == 2
    assert h["events"] == [{"time": now - 60, "kind": "alarm", "at": [48.3, 18.0]}]


def test_parse_history_drops_repeated_entries():
    from services.fetchers.pandora import parse_history

    trip = {"type": 2, "obj": {"id": 5, "start": 100, "end": 400, "len": 3}}
    assert len(parse_history([trip, trip], now=500)["trips"]) == 1
