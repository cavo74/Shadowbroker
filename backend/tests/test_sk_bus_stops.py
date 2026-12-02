"""Placing CIS timetable stops that have no coordinates from OSM names."""

from services.fetchers.sk_bus_stops import Index, parse_overpass, split_cis

PLACES = [
    ["Nitra", 48.3076, 18.0845],
    ["Mlynárce", 48.3121, 18.0573],
    ["Alekšince", 48.3600, 17.8950],
    ["Obid", 47.8040, 18.6620],
    ["Štúrovo", 47.7990, 18.7170],
    ["Radvaň nad Dunajom", 47.7440, 18.3830],
]
STOPS = [
    ["Braneckého", 48.309469, 18.076377],
    ["Autobusová stanica Nitra", 48.30444, 18.084105],
    ["Alekšince, obchod", 48.3611, 17.8962],
    ["Obid, železničná stanica", 47.8225, 18.7645],
    ["Železničná stanica Štúrovo", 47.8010, 18.7020],
    ["Rázcestie", 47.7470, 18.3730],
]
REGION = (48.0, 18.3)


def index() -> Index:
    return Index(STOPS, PLACES)


def test_split_cis():
    assert split_cis("Nitra,,Braneckého") == ("Nitra", ["Braneckého"])
    assert split_cis("Nitra,Mlynárce") == ("Nitra", ["Mlynárce"])
    assert split_cis("Lehota") == ("Lehota", [])


def test_resolves_city_stop_by_street_name():
    assert index().resolve("Nitra,,Braneckého", REGION) == (48.309469, 18.076377)


def test_expands_abbreviations():
    idx = index()
    assert idx.resolve("Nitra,,AS", REGION) == (48.30444, 18.084105)
    assert idx.resolve("Radvaň n.Dunajom,,rázc.", REGION) == (47.747, 18.373)


def test_village_prefixed_stop():
    assert index().resolve("Alekšince,,obchod", REGION) == (48.3611, 17.8962)


def test_ignores_station_of_another_village():
    # Obid's station is an exact tail match but belongs to Obid, not Štúrovo.
    assert index().resolve("Štúrovo,,ŽST", REGION) == (47.8010, 18.7020)


def test_town_part_then_town_fallback():
    idx = index()
    assert idx.resolve("Nitra,Mlynárce", REGION) == (48.3121, 18.0573)
    assert idx.resolve("Alekšince,,č.18", REGION) == (48.3600, 17.8950)
    assert idx.resolve("Neznáma Obec,,AS", REGION) is None


def test_parse_overpass_splits_stops_and_places():
    out = parse_overpass([
        {"lat": 48.3, "lon": 18.0, "tags": {"name": "Braneckého", "highway": "bus_stop"}},
        {"lat": 48.3, "lon": 18.0, "tags": {"name": "Nitra", "place": "city"}},
        {"lat": 48.3, "lon": 18.0, "tags": {"highway": "bus_stop"}},
    ])
    assert out == {"stops": [["Braneckého", 48.3, 18.0]], "places": [["Nitra", 48.3, 18.0]]}
