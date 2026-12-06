"""City transport lines at a stop and route shapes from OSM route relations."""

from services.fetchers.osm_transit_lines import Index, parse_overpass, parse_shape

ELEMENTS = [
    {"type": "relation", "id": 3838240, "tags": {"ref": "4", "route": "bus", "network": "MHD Nitra", "to": "Kmeťova"},
     "members": [{"type": "node", "ref": 1, "role": "platform"}, {"type": "node", "ref": 2, "role": "stop"},
                 {"type": "way", "ref": 9, "role": ""}]},
    {"type": "relation", "id": 19695568, "tags": {"ref": "4", "route": "bus", "network": "MHD Nitra", "to": "Dražovce"},
     "members": [{"type": "node", "ref": 1, "role": "platform"}]},
    {"type": "relation", "id": 3828751, "tags": {"ref": "9", "route": "bus", "network": "MHD Nitra", "to": "Nemocnica Zobor"},
     "members": [{"type": "node", "ref": 1, "role": "platform_entry_only"}]},
    {"type": "relation", "id": 3816654, "tags": {"ref": "10", "route": "bus", "network": "MHD Nitra", "to": "Lanovka"},
     "members": [{"type": "node", "ref": 3, "role": "platform"}]},
    {"type": "relation", "id": 5, "tags": {"route": "bus", "network": "MHD Nitra"},  # no ref: skipped
     "members": [{"type": "node", "ref": 1, "role": "platform"}]},
    {"type": "node", "id": 1, "lat": 48.30940, "lon": 18.07640},
    {"type": "node", "id": 2, "lat": 48.30945, "lon": 18.07660},
    {"type": "node", "id": 3, "lat": 48.32000, "lon": 18.09000},
]


def test_parse_keeps_routes_with_a_number_and_their_stops():
    data = parse_overpass(ELEMENTS)
    assert set(data["routes"]) == {"3838240", "19695568", "3828751", "3816654"}
    by_point = {(lat, lon): rids for lat, lon, rids in data["stops"]}
    assert by_point[(48.3094, 18.0764)] == [3828751, 3838240, 19695568]


def test_lines_near_a_stop_grouped_by_number_in_natural_order():
    idx = Index(parse_overpass(ELEMENTS))
    lines = idx.lines_near(48.30942, 18.07650)
    assert [x["ref"] for x in lines] == ["4", "9"]
    assert lines[0]["to"] == ["Dražovce", "Kmeťova"]
    assert lines[0]["route_ids"] == [3838240, 19695568]
    assert idx.lines_near(48.0, 18.0) == []


def test_shape_has_paths_and_named_stops_once():
    fc = parse_shape([
        {"type": "way", "id": 9, "geometry": [{"lat": 48.30, "lon": 18.07}, {"lat": 48.31, "lon": 18.08}]},
        {"type": "way", "id": 9, "geometry": [{"lat": 48.30, "lon": 18.07}, {"lat": 48.31, "lon": 18.08}]},
        {"type": "node", "id": 1, "lat": 48.3094, "lon": 18.0764, "tags": {"name": "Braneckého"}},
        {"type": "node", "id": 2, "lat": 48.3094, "lon": 18.0764, "tags": {"name": "Braneckého"}},
    ])
    kinds = [f["properties"]["kind"] for f in fc["features"]]
    assert kinds == ["path", "stop"]
    assert fc["features"][1]["properties"]["name"] == "Braneckého"
