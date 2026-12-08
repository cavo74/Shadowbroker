from services.fetchers import route_check as rc


def _line():
    # About 11 km due east along latitude 48.1.
    return rc.Polyline([(48.1, 17.0 + i * 0.015) for i in range(11)])


def _inc(coords, **props):
    return {"geometry": {"type": "LineString", "coordinates": [[lng, lat] for lat, lng in coords]},
            "properties": {"id": str(len(coords)) + str(coords[0]), "iconCategory": 6, **props}}


def test_polyline_length_and_nearest():
    line = _line()
    assert 11_000 < line.length_m < 11_300
    d, along = line.nearest(48.1005, 17.075)  # ~55 m north of the route, half way
    assert 40 < d < 70 and 5_400 < along < 5_800
    assert line.nearest(48.2, 17.075)[0] == float("inf")


def test_incident_on_route_kept_crossing_and_opposite_dropped():
    line = _line()
    along_route = _inc([(48.1003, 17.03 + i * 0.002) for i in range(10)], delay=240, roadNumbers=["D1"])
    against = _inc([(48.0997, 17.10 - i * 0.002) for i in range(10)])
    crossing = _inc([(48.08 + i * 0.004, 17.06) for i in range(10)])
    got = rc.incidents_on_route(line, [along_route, against, crossing])
    assert len(got) == 1
    g = got[0]
    assert (g["type"], g["road"], g["delay_min"], g["on_route"]) == ("jam", "D1", 4, "likely")
    assert 2.0 < g["km_along"] < 2.5


def test_point_incident_is_only_near():
    line = _line()
    point = {"geometry": {"type": "Point", "coordinates": [17.09, 48.1002]},
             "properties": {"id": "p", "iconCategory": 8}}
    got = rc.incidents_on_route(line, [point])
    assert got[0]["type"] == "road_closed" and got[0]["on_route"] == "near"


def test_sk_roads_filter_by_distance_and_severity():
    line = _line()
    items = [
        {"kind": "situation", "subtype": "closure", "lat": 48.101, "lng": 17.05, "title": "A", "severity": "critical"},
        {"kind": "situation", "subtype": "closure", "lat": 48.12, "lng": 17.05, "title": "far"},
        {"kind": "condition", "subtype": "status", "lat": 48.1, "lng": 17.06, "title": "wet", "severity": "caution"},
        {"kind": "condition", "subtype": "status", "lat": 48.1, "lng": 17.07, "title": "snow", "severity": "warning"},
        {"kind": "speed_camera", "lat": 48.1, "lng": 17.08},
    ]
    got = rc.sk_roads_on_route(line, items)
    assert [g["title"] for g in got] == ["A", "snow"]


def test_chunks_stay_under_bbox_limit():
    long_line = rc.Polyline([(48.0 + i * 0.05, 17.0 + i * 0.05) for i in range(60)])  # ~400 km diagonal
    boxes = long_line.chunks()
    assert len(boxes) > 1
    assert all(rc._area_km2(b) < rc._MAX_BBOX_KM2 * 1.3 for b in boxes)


def test_geocode_passes_coordinates_through():
    assert rc.geocode("48.1, 17.2") == {"lat": 48.1, "lon": 17.2, "name": "48.10000,17.20000"}


def test_links_pin_alternatives_only():
    line = _line()
    main = rc._links((48.1, 17.0), (48.1, 17.15), line, pin=False)
    alt = rc._links((48.1, 17.0), (48.1, 17.15), line, pin=True)
    assert main["waze"] == "https://waze.com/ul?ll=48.100000,17.150000&navigate=yes"
    assert "waypoints" not in main["google_maps"] and "waypoints=48.10000,17.05045|48.10000,17.10091" in alt["google_maps"]


def test_budget_stops_checks(monkeypatch):
    monkeypatch.setattr(rc, "_budget", {"day": "", "calls": 0})
    monkeypatch.setattr(rc, "_DAILY_CALLS", 2)
    rc._spend()
    rc._spend()
    try:
        rc._spend()
    except rc.RouteError as e:
        assert "budget" in str(e)
    else:
        raise AssertionError("budget not enforced")
