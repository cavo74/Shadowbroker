"""Rest areas, toilets, truck parking and emergency bays from OpenStreetMap."""

from services.fetchers import sk_road_stops as r
from services.nearby import nearby, road_stop_detail


def _el(i, **tags):
    return {"type": "node", "id": i, "lat": 48.3, "lon": 18.1, "tags": tags}


def test_kinds_and_skipped_elements():
    items = r.parse_elements([
        _el(1, highway="rest_area", name="Odpočívadlo Rakoľuby", toilets="yes"),
        _el(2, highway="services", name="OMV Ivachnová"),
        _el(3, amenity="toilets", fee="0.3€", wheelchair="yes", changing_table="yes"),
        _el(4, amenity="toilets", access="private"),
        _el(5, amenity="parking", hgv="designated", **{"capacity:hgv": "40"}, fee="no"),
        _el(6, highway="emergency_bay"),
        _el(7, amenity="parking"),  # cars only
        {"type": "way", "id": 8, "center": {"lat": 48.1, "lon": 17.1}, "tags": {"highway": "rest_area"}},
    ])
    assert [(i["id"], i["kind"]) for i in items] == [
        ("osm-node-1", "rest_area"), ("osm-node-2", "services"), ("osm-node-3", "toilets"),
        ("osm-node-5", "truck_parking"), ("osm-node-6", "emergency_bay"), ("osm-way-8", "rest_area")]
    rest, _, wc, park, bay, unnamed = items
    assert rest["toilets"] is True and rest["named"]
    assert (wc["fee"], wc["fee_text"], wc["wheelchair"], wc["name"]) == (True, "0.3€", True, "WC")
    assert park["capacity"] == 40 and park["fee"] is False
    assert bay["name"] == "Núdzový záliv" and unnamed["name"] == "Odpočívadlo" and not unnamed["named"]


def test_detail_text():
    wc, park = r.parse_elements([
        _el(1, amenity="toilets", fee="0.3€", wheelchair="yes", changing_table="yes"),
        _el(2, amenity="parking", hgv="yes", capacity="25", access="customers"),
    ])
    assert road_stop_detail(wc) == "platené 0.3€ · bezbariérové · prebaľovací pult"
    assert road_stop_detail(park) == "len pre zákazníkov · 25 miest"


def test_nearby_kinds():
    data = {"road_stops": r.parse_elements([
        _el(1, highway="rest_area", toilets="no"), _el(2, amenity="toilets"),
        _el(3, amenity="parking", hgv="yes"), _el(4, highway="emergency_bay"),
    ])}
    kinds = sorted(p["kind"] for p in nearby(data, 48.3, 18.1, 5)["places"])
    assert kinds == ["bay", "rest", "truckpark", "wc"]
