"""Places and alerts around a point for the phone and CarPlay apps."""

from services.nearby import latest_news, nearby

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
