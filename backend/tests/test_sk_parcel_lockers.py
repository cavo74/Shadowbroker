"""Parcel lockers from SPS, GLS and OpenStreetMap, merged into one layer."""

from services.fetchers import sk_parcel_lockers as p
from services.fetchers._store import latest_data


def _el(i, **tags):
    return {"type": "node", "id": i, "lat": 48.3, "lon": 18.1, "tags": {"amenity": "parcel_locker", **tags}}


def test_carrier_from_brand_operator_or_name():
    assert p.carrier_of("Z-Box") == "packeta"
    assert p.carrier_of(None, "Packeta Slovakia") == "packeta"
    assert p.carrier_of("balíkovo box") == "sps"
    assert p.carrier_of("GLS Balíkomat") == "gls"
    assert p.carrier_of("AlzaBox") == "alza"
    assert p.carrier_of("BalíkoBOX") == "posta"
    assert p.carrier_of("DPD Pickup Station") == "dpd"
    assert p.carrier_of("GymBeam Box") == "other"


def test_osm_lockers():
    items = p.parse_osm([
        _el(1, brand="Z-Box", name="Z-BOX Nitra, Štúrova", **{"addr:street": "Štúrova", "addr:housenumber": "5",
                                                              "addr:city": "Nitra"}),
        _el(2, brand="GymBeam Box"),
        _el(3, brand="AlzaBox", disused="yes"),
        {"type": "way", "id": 4, "center": {"lat": 48.1, "lon": 17.1}, "tags": {"amenity": "parcel_locker"}},
        {"type": "node", "id": 5, "lat": 50.1, "lon": 14.4, "tags": {"amenity": "parcel_locker"}},  # Prague
    ])
    assert [i["id"] for i in items] == ["osm-node-1", "osm-node-2", "osm-way-4"]
    z = items[0]
    assert (z["carrier"], z["network"], z["address"], z["source"]) == ("packeta", "Packeta Z-BOX", "Štúrova 5, Nitra",
                                                                       "OpenStreetMap")
    assert items[1]["network"] == "GymBeam Box"
    assert items[2]["name"] == "Výdajný box"


def test_sps_keeps_balikovo_boxes_only():
    rows = [
        {"place_id": "SPS-A0415", "name": "balíkovo box – Ihľany - Ihľany 275 (COOP Jednota)",
         "address": "Ihľany 275, Ihľany, 05994", "lat": 49.180468, "lng": 20.546248, "type_box": 1, "status": 1,
         "opening_hours": "00:00 – 23:59"},
        {"place_id": "SPS-A0366", "name": "balíkovo box – Spišský Štiavnik", "address": ", Spišský Štiavnik, 05914",
         "lat": 48.99, "lng": 20.35, "type_box": 1, "status": 0, "opening_hours": "00:00 – 23:59"},
        {"place_id": "8006-10673543", "name": "ABOX ACE", "lat": 49.78, "lng": 18.52, "type_box": 1, "status": 1},
        {"place_id": "PS-123", "name": "ParcelShop", "lat": 48.1, "lng": 17.1, "type_box": 0, "status": 1},
    ]
    items = p.parse_sps(rows)
    assert [i["id"] for i in items] == ["sps-SPS-A0415", "sps-SPS-A0366"]
    assert items[0]["name"] == "Ihľany - Ihľany 275 (COOP Jednota)"
    assert items[0]["opening_hours"] == "24/7" and items[0]["active"]
    assert not items[1]["active"] and items[1]["address"] == "Spišský Štiavnik, 05914"


def test_gls_lockers_and_alzaboxes():
    def gls(i, provider, hours):
        return {"id": i, "name": f"Box {i}", "type": "parcel-locker", "parcelLockerExternalProvider": provider,
                "contact": {"countryCode": "SK", "city": "Bratislava", "address": "Lamačská 1"},
                "location": [48.17, 17.06], "hours": hours}

    always = [[d, "00:00", "24:00"] for d in range(1, 8)]
    items = p.parse_gls([
        gls("a", 8, always),
        gls("b", 2, [[1, "08:00", "16:00"], [2, "08:00", "16:00"]]),
        {"id": "c", "type": "parcel-shop", "location": [48.1, 17.1]},
    ])
    assert [(i["id"], i["carrier"]) for i in items] == [("gls-a", "gls"), ("gls-b", "alza")]
    assert items[0]["opening_hours"] == "24/7"
    assert items[1]["opening_hours"] == "Mo 08:00-16:00; Tu 08:00-16:00"
    assert items[0]["address"] == "Lamačská 1, Bratislava"


def test_merge_drops_osm_lockers_an_own_source_covers():
    osm = p.parse_osm([_el(1, brand="Z-Box"), _el(2, brand="balíkovo"), _el(3, brand="AlzaBox"), _el(4, brand="GLS")])
    sps = [{"id": "sps-1", "carrier": "sps"}]
    gls = [{"id": "gls-1", "carrier": "gls"}, {"id": "gls-2", "carrier": "alza"}]
    assert [i["id"] for i in p.merge({"osm": osm, "sps": sps, "gls": gls})] == ["osm-node-1", "sps-1", "gls-1", "gls-2"]
    # Without the GLS feed, OSM's GLS and AlzaBox lockers stay.
    assert [i["id"] for i in p.merge({"osm": osm, "sps": sps, "gls": []})] == [
        "osm-node-1", "osm-node-3", "osm-node-4", "sps-1"]


def test_fetch_keeps_cache_when_a_source_fails(monkeypatch, tmp_path):
    monkeypatch.setattr(p, "_CACHE_FILE", tmp_path / "lockers.json")
    monkeypatch.setattr(p, "_cache", {s: [] for s in p._SOURCES} | {f"{s}_fetched_at": 0.0 for s in p._SOURCES})

    def boom():
        raise ConnectionError("down")

    monkeypatch.setattr(p, "_DOWNLOADS", {"osm": lambda: p.parse_osm([_el(1, brand="Z-Box")]), "sps": boom,
                                          "gls": lambda: [{"id": "gls-1", "carrier": "gls"}], "packeta": lambda: []})
    p.fetch_parcel_lockers()
    assert [i["id"] for i in latest_data["parcel_lockers"]] == ["osm-node-1", "gls-1"]
    assert (tmp_path / "lockers.json").exists()


def test_packeta_zboxes_with_state_and_hours():
    def zbox(i, country="sk", sid="1", desc="V prevádzke", hours="00:00–23:59"):
        return {"type": "zbox", "id": i, "name": f"Z-BOX Nitra, Štúrova {i}", "street": f"Štúrova {i}", "city": "Nitra",
                "country": country, "latitude": "48.31", "longitude": "18.09",
                "status": {"statusId": sid, "description": desc},
                "openingHours": {"regular": {d: hours for d in ("monday", "tuesday", "wednesday", "thursday", "friday",
                                                                 "saturday", "sunday")}}}

    items = p.parse_packeta([
        zbox("1"),
        zbox("2", sid="2", desc="Dočasne neprijíma zásielky z kapacitných dôvodov", hours="06:00–22:00"),
        zbox("3", sid="5", desc="Pobočka ukončila spoluprácu"),
        zbox("4", country="cz"),
    ])
    assert [i["id"] for i in items] == ["packeta-1", "packeta-2"]
    first, full = items
    assert (first["name"], first["address"], first["opening_hours"], first["note"]) == (
        "Nitra, Štúrova 1", "Štúrova 1, Nitra", "24/7", "")
    assert full["active"] and full["note"].startswith("Dočasne")
    assert full["opening_hours"].startswith("Mo 06:00-22:00; Tu")


def test_packeta_without_key_falls_back_to_osm(monkeypatch):
    monkeypatch.delenv("PACKETA_API_KEY", raising=False)
    assert p._download_packeta() == []
    osm = p.parse_osm([_el(1, brand="Z-Box")])
    assert [i["id"] for i in p.merge({"osm": osm, "packeta": []})] == ["osm-node-1"]
    assert [i["id"] for i in p.merge({"osm": osm, "packeta": [{"id": "packeta-1", "carrier": "packeta"}]})] == [
        "packeta-1"]


def test_packeta_error_hides_the_key(monkeypatch):
    monkeypatch.setenv("PACKETA_API_KEY", "secretkey1234567")

    def fail(url, label, timeout=60):
        raise ConnectionError(f"curl failed for {url}")

    monkeypatch.setattr(p, "_get_json", fail)
    try:
        p._download_packeta()
    except ConnectionError as e:
        assert "secretkey1234567" not in str(e) and "***" in str(e)
    else:
        raise AssertionError("expected ConnectionError")
