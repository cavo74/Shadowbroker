"""Places and alerts around a point for the phone and CarPlay apps."""

from services.nearby import in_bbox, latest_news, nearby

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
