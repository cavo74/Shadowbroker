"""Fire stations, hospitals, pharmacies and embassies parsed from OSM elements."""

from services.fetchers import sk_public_services as ps


def _el(i, **tags):
    return {"type": "node", "id": i, "lat": 48.1, "lon": 17.1, "tags": tags}


def test_parse_kinds_types_and_contacts():
    items = ps.parse_elements([
        _el(1, amenity="fire_station", name="OR HaZZ Nitra"),
        _el(2, amenity="fire_station", name="Požiarna zbrojnica Bobrovník"),
        _el(3, amenity="fire_station", name="ZHZ Chemosvit"),
        _el(4, amenity="fire_station", operator="Dobrovoľný hasičský zbor obce X"),
        _el(5, amenity="hospital", name="FN Nitra", emergency="yes", beds="900", phone="+421 37 654 1111"),
        _el(5, amenity="hospital", name="duplicate of 5"),
        _el(6, amenity="pharmacy", name="Dr.Max", opening_hours="Mo-Fr 08:00-18:00", **{"contact:email": "a@b.sk"}),
        _el(7, amenity="pharmacy", name="dm", dispensing="no"),
        _el(8, office="diplomatic", diplomatic="embassy", country="no", name="Veľvyslanectvo Nórska",
            phone="+421 2 1;+421 2 2", website="https://norway.no", **{"addr:street": "Palisády", "addr:housenumber": "29",
                                                                         "addr:city": "Bratislava"}),
        _el(9, office="diplomatic", diplomatic="residence", name="Residence"),
    ])
    by = {i["id"]: i for i in items}
    assert [by[f"osm-node-{n}"]["subtype"] for n in (1, 2, 3, 4)] == ["professional", "volunteer", "industrial", "volunteer"]
    assert by["osm-node-4"]["name"] == "Dobrovoľný hasičský zbor"
    h = by["osm-node-5"]
    assert (h["kind"], h["emergency"], h["beds"], h["name"]) == ("hospital", True, 900, "FN Nitra")
    assert by["osm-node-6"]["email"] == "a@b.sk" and "osm-node-7" not in by
    e = by["osm-node-8"]
    assert (e["kind"], e["country"], e["phone"], e["address"]) == ("embassy", "NO", "+421 2 1, +421 2 2", "Palisády 29, Bratislava")
    assert "osm-node-9" not in by


def test_fetch_splits_layers(monkeypatch, tmp_path):
    monkeypatch.setattr(ps, "_CACHE_FILE", tmp_path / "c.json")
    monkeypatch.setattr(ps, "_cache", {"fetched_at": 0.0, "items": [], "abroad_fetched_at": 0.0, "abroad": []})
    monkeypatch.setattr(ps, "_download", lambda: ps.parse_elements([
        _el(1, amenity="hospital", name="H"), _el(2, amenity="pharmacy", name="P"),
        _el(3, amenity="embassy", embassy="yes", country="AT", name="E"),
    ]))
    monkeypatch.setattr(ps, "_download_abroad", lambda: [{"id": "osm-node-9", "kind": "embassy", "host": "AT"}])
    ps.fetch_public_services()
    from services.fetchers._store import latest_data
    assert [len(latest_data[k]) for k in ("fire_stations", "hospitals", "pharmacies", "embassies")] == [0, 1, 1, 2]
    assert latest_data["embassies"][0]["subtype"] == "embassy"
    assert [e["host"] for e in latest_data["embassies"]] == ["SK", "AT"]


def test_fetch_keeps_home_layers_when_abroad_query_fails(monkeypatch, tmp_path):
    monkeypatch.setattr(ps, "_CACHE_FILE", tmp_path / "c.json")
    monkeypatch.setattr(ps, "_cache", {"fetched_at": 0.0, "items": [], "abroad_fetched_at": 0.0, "abroad": []})
    monkeypatch.setattr(ps, "_download", lambda: ps.parse_elements([_el(1, amenity="hospital", name="H")]))

    def boom():
        raise ConnectionError("busy")

    monkeypatch.setattr(ps, "_download_abroad", boom)
    ps.fetch_public_services()
    from services.fetchers._store import latest_data
    assert len(latest_data["hospitals"]) == 1 and latest_data["embassies"] == []


def test_parse_abroad_keeps_european_missions_outside_slovakia():
    def host(iso):
        return {"type": "host", "tags": {"iso": iso}}

    elements = [
        _el(1, office="diplomatic", diplomatic="embassy", country="SK", name="Botschaft"), host("AT"),
        _el(2, office="diplomatic", diplomatic="consulate", consulate="honorary_consulate", country="SK"), host("TR"),
        _el(3, office="diplomatic", diplomatic="embassy", country="SK", name="Embajada"), host("MX"),
        _el(4, office="diplomatic", diplomatic="embassy", country="SK", name="Unknown place"), host(""),
        _el(5, office="diplomatic", diplomatic="residence", country="SK"), host("DE"),
        _el(6, office="diplomatic", diplomatic="embassy", country="SK", name="Botschaft"), host("AT"),
        _el(1, office="diplomatic", diplomatic="embassy", country="SK", name="Botschaft"), host("AT"),
    ]
    got = ps.parse_abroad(elements)
    assert [(m["id"], m["host"], m["subtype"]) for m in got] == [
        ("osm-node-1", "AT", "embassy"), ("osm-node-2", "TR", "honorary_consulate"), ("osm-node-6", "AT", "embassy"),
    ]
