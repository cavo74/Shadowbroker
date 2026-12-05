"""Places and alerts around a point for the phone and CarPlay apps."""

from services.nearby import frontline, in_bbox, latest_news, nearby

DATA = {
    "hospitals": [
        {"id": "h1", "name": "Near", "lat": 48.15, "lng": 17.11, "emergency": True},
        {"id": "h2", "name": "Far away", "lat": 49.5, "lng": 20.0},
    ],
    "pharmacies": [{"id": f"p{i}", "name": f"P{i}", "lat": 48.14 + i * 0.001, "lng": 17.1} for i in range(8)],
    "sk_roads": [
        {"id": "r1", "kind": "situation", "subtype": "closure", "severity": "critical", "lat": 48.16, "lng": 17.07, "title": "Tunel Sitina"},
        {"id": "r2", "kind": "police", "subtype": "station", "severity": "info", "lat": 48.15, "lng": 17.1},
        {"id": "r3", "kind": "condition", "subtype": "status", "severity": "caution", "lat": 48.15, "lng": 17.1},
    ],
    "radiation": [
        {"id": "x1", "name": "Koliba", "lat": 48.17, "lng": 17.1, "usv_h": 0.1, "level": "normal", "anomaly": False},
        {"id": "x2", "name": "Jaslovské Bohunice", "lat": 48.49, "lng": 17.68, "usv_h": 0.4, "level": "elevated",
         "anomaly": True, "usual_usv_h": 0.1, "network": "SHMÚ"},
    ],
    "earthquakes": [{"id": "q1", "mag": 4.2, "lat": 47.6, "lng": 18.5, "place": "Hungary"},
                    {"id": "q2", "mag": 2.0, "lat": 48.1, "lng": 17.1, "place": "tiny"}],
}


def test_nearby_filters_and_sorts():
    got = nearby(DATA, 48.148, 17.107, radius_km=80)
    assert [a["id"] for a in got["alerts"]] == ["r1", "x2", "q1"]
    assert [p["id"] for p in got["places"] if p["kind"] == "hospital"] == ["h1"]
    assert sum(p["kind"] == "pharmacy" for p in got["places"]) == 5
    assert got["counts"]["by_severity"] == {"critical": 1, "medium": 2}


def test_roadwork_restrictions_are_high_not_critical():
    data = {"sk_roads": [
        {"id": "a", "kind": "situation", "subtype": "restriction", "severity": "critical", "lat": 48.15, "lng": 17.1},
        {"id": "b", "kind": "situation", "subtype": "detour", "severity": "critical", "lat": 48.15, "lng": 17.1},
    ]}
    got = nearby(data, 48.15, 17.1, radius_km=10)
    assert [(a["id"], a["severity"]) for a in got["alerts"]] == [("b", "critical"), ("a", "high")]


def test_earthquakes_have_a_wider_radius():
    got = nearby(DATA, 48.148, 17.107, radius_km=30)
    assert [a["id"] for a in got["alerts"]] == ["r1", "q1"]


def test_nearest_radiation_stations_whatever_the_level():
    got = nearby(DATA, 48.148, 17.107, radius_km=5)
    assert [r["id"] for r in got["radiation_stations"]] == ["x1", "x2"]
    assert got["radiation_stations"][0]["level"] == "normal"


def test_latest_news_trims_fields():
    items = [{"title": "A", "link": "l", "source": "S", "risk_score": 7, "coords": [48.1, 17.1], "cluster_count": 3},
             {"link": "no title"}]
    assert latest_news(items) == [{"title": "A", "link": "l", "published": "", "source": "S", "risk_score": 7,
                                   "lat": 48.1, "lng": 17.1, "articles": 3}]


def test_bbox_world_view_has_alerts_but_no_places():
    data = {**DATA, "news": [{"title": "War", "link": "x", "risk_score": 9, "coords": [15.5, 48.5]},
                             {"title": "Calm", "link": "y", "risk_score": 2, "coords": [10.0, 10.0]}]}
    world = in_bbox(data, -80, -180, 80, 180)
    assert {a["kind"] for a in world["alerts"]} == {"road", "radiation", "earthquake", "news"}
    assert world["places"] == []
    city = in_bbox(data, 48.0, 16.9, 48.4, 17.4)
    assert "h1" in [p["id"] for p in city["places"]] and "h2" not in [p["id"] for p in city["places"]]
    assert [a["id"] for a in city["alerts"]] == ["r1"]


def test_bbox_vehicles_conflicts_and_weather():
    data = {
        "military_flights": [{"callsign": "RCH1", "lat": 48.2, "lng": 17.2, "alt": 9000, "heading": 90, "military_type": "cargo"}],
        "trains": [{"id": "t1", "name": "R 601", "lat": 48.3, "lng": 18.1, "speed_kmh": 80.4, "route": "Nitra → Bratislava"}],
        "ships": [{"name": "Far", "lat": 10, "lng": 10}],
        "liveuamap": [{"id": "c1", "title": "Shelling", "lat": 48.25, "lng": 17.5, "link": "u", "region": "Ukraine"}],
        "weather_alerts": [{"id": "w1", "event": "Flood Warning", "severity": "Severe",
                            "geometry": {"type": "Polygon", "coordinates": [[[17.0, 48.0], [18.0, 48.0], [18.0, 49.0], [17.0, 49.0]]]}}],
    }
    got = in_bbox(data, 48.0, 16.9, 48.6, 18.4)
    assert [(v["kind"], v["name"]) for v in got["vehicles"]] == [("military", "RCH1"), ("train", "R 601")]
    assert got["vehicles"][1]["detail"] == "Nitra → Bratislava · 80 km/h"
    assert {(a["kind"], a["severity"]) for a in got["alerts"]} == {("conflict", "high"), ("weather", "high")}


def test_fuel_stations_and_chargers_are_separate_kinds():
    data = {"energy_stations": [
        {"id": "f1", "kind": "fuel", "name": "Station", "brand": "Brand", "lat": 48.15, "lng": 17.1,
         "fuels": ["petrol", "diesel", "lpg"]},
        {"id": "e1", "kind": "ev", "name": "Charger", "lat": 48.151, "lng": 17.1, "max_kw": 150, "sockets": {"ccs": 2}},
    ]}
    got = nearby(data, 48.15, 17.1, radius_km=5)
    by_id = {p["id"]: p for p in got["places"]}
    assert by_id["f1"]["kind"] == "fuel" and by_id["f1"]["fuels"] == ["petrol", "diesel", "lpg"]
    assert by_id["e1"]["kind"] == "charger" and by_id["e1"]["max_kw"] == 150 and by_id["e1"]["sockets"] == {"ccs": 2}


def test_speed_cameras_police_and_road_weather_are_places():
    data = {"sk_roads": [
        {"id": "c1", "kind": "speed_camera", "subtype": "fixed", "lat": 48.15, "lng": 17.1, "title": "Radar (90 km/h)"},
        {"id": "p1", "kind": "police", "subtype": "station", "lat": 48.151, "lng": 17.1, "title": "Polícia"},
        {"id": "w1", "kind": "weather", "subtype": "station", "lat": 48.152, "lng": 17.1, "title": "Nitra",
         "description": "-3 °C, hmla", "severity": "info", "temperature_c": -3.0},
        {"id": "s1", "kind": "condition", "subtype": "status", "severity": "info", "lat": 48.15, "lng": 17.1},
    ]}
    got = {p["id"]: p for p in nearby(data, 48.15, 17.1, radius_km=5)["places"]}
    assert set(got) == {"c1", "p1", "w1"}
    assert got["c1"]["kind"] == "speedcam" and got["c1"]["name"] == "Radar (90 km/h)"
    assert got["w1"]["kind"] == "roadweather" and got["w1"]["temperature_c"] == -3.0 and got["w1"]["detail"] == "-3 °C, hmla"


def test_map_shows_fires_jamming_buses_and_world_places():
    data = {
        "firms_fires": [{"lat": 48.1, "lng": 17.1, "frp": 120.0, "acq_date": "2026-12-05", "acq_time": "0130"}]
                       + [{"lat": 48.0 + i * 0.001, "lng": 17.0, "frp": 2.0} for i in range(400)],
        "gps_jamming": [{"lat": 48.5, "lng": 17.5, "severity": "high", "ratio": 0.8, "degraded": 9, "total": 10}],
        "ba_transit": [{"id": "t1", "line": "4", "kind": "tram", "headsign": "Dúbravka", "operator": "DPB",
                        "lat": 48.14, "lng": 17.1, "heading": 90, "status": "Na zastávke X"},
                       {"id": "b1", "line": "12", "kind": "trolleybus", "headsign": "Klokočina", "operator": "MHD Nitra",
                        "lat": 48.3, "lng": 18.08, "heading": None, "status": ""}],
        "military_bases": [{"name": "Base", "country": "Slovakia", "operator": "OS SR", "branch": "air_force",
                            "lat": 48.4, "lng": 17.2}],
        "volcanoes": [{"name": "Far", "type": "Stratovolcano", "country": "Italy", "last_eruption_year": 2024,
                       "lat": 37.7, "lng": 15.0}],
    }
    got = in_bbox(data, 47.0, 16.0, 49.0, 19.0)
    fires = [a for a in got["alerts"] if a["kind"] == "wildfire"]
    assert len(fires) == 300 and fires[0]["severity"] == "high" and "01:30" in fires[0]["description"]
    assert [a["title"] for a in got["alerts"] if a["kind"] == "jamming"] == ["Rušenie GPS"]
    buses = {v["id"]: v for v in got["vehicles"]}
    assert buses["t1"]["kind"] == "tram" and buses["t1"]["name"] == "4 → Dúbravka"
    assert buses["b1"]["kind"] == "bus" and buses["b1"]["detail"] == "MHD Nitra"
    # bases show even zoomed out; the volcano is outside the box
    assert [(p["kind"], p["detail"]) for p in got["places"]] == [("base", "OS SR · Slovakia")]


def test_frontline_rings_are_lat_lng_and_thinned():
    ring = [[30 + i * 0.001, 48 + (i % 2) * 0.01] for i in range(2000)]
    geo = {"features": [{"properties": {"name": "occupied"}, "geometry": {"type": "MultiPolygon", "coordinates": [[ring]]}}]}
    areas = frontline(geo)
    assert len(areas) == 1 and areas[0]["name"] == "occupied"
    assert len(areas[0]["ring"]) <= 401 and areas[0]["ring"][0] == [48.0, 30.0]


def test_parcel_lockers_are_places_with_carrier_and_network():
    data = {"parcel_lockers": [
        {"id": "sps-1", "carrier": "sps", "network": "SPS balíkovo", "name": "Nitra, Štúrova",
         "lat": 48.31, "lng": 18.09, "address": "Štúrova 5, Nitra", "opening_hours": "24/7", "active": True},
        {"id": "sps-2", "carrier": "sps", "network": "SPS balíkovo", "name": "Nitra, Mostná",
         "lat": 48.312, "lng": 18.09, "address": "", "opening_hours": "", "active": False},
    ]}
    places = nearby(data, 48.31, 18.09, 5)["places"]
    box, broken = places
    assert (box["kind"], box["subtype"], box["brand"], box["opening_hours"]) == ("parcel", "sps", "SPS balíkovo", "24/7")
    assert broken["detail"] == "mimo prevádzky" and not box["detail"]
