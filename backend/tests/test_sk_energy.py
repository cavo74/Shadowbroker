"""Fuel stations and EV chargers from OpenStreetMap."""

from services.fetchers import sk_energy as e


def _el(i, **tags):
    return {"type": "node", "id": i, "lat": 48.3, "lon": 18.1, "tags": tags}


def test_charger_sockets_power_and_access():
    items = e.parse_elements([
        _el(1, amenity="charging_station", operator="GreenWay", **{
            "socket:type2_combo": "2", "socket:type2_combo:output": "150 kW",
            "socket:chademo": "1", "socket:chademo:output": "50 kW", "socket:type2": "1",
        }),
        _el(2, amenity="charging_station", **{"socket:type2": "2", "socket:type2:output": "22000 W"}),
        _el(3, amenity="charging_station", access="private"),
        _el(4, amenity="charging_station"),
        _el(5, amenity="charging_station", access="customers", operator="ejoin"),
    ])
    assert [i["id"] for i in items] == ["osm-node-1", "osm-node-2", "osm-node-4", "osm-node-5"]
    assert items[3]["customers_only"] and not items[0]["customers_only"]
    gw = items[0]
    assert gw["sockets"] == {"ccs": 2, "type2": 1, "chademo": 1}
    assert gw["max_kw"] == 150.0 and gw["brand"] == "GreenWay"
    assert items[1]["max_kw"] == 22.0
    assert items[2]["sockets"] == {"type2": 0}  # connectors unknown


def test_fuel_types_with_and_without_osm_tags():
    tagged, bare = e.parse_elements([
        _el(1, amenity="fuel", brand="Slovnaft", **{"fuel:diesel": "yes", "fuel:octane_95": "yes", "fuel:lpg": "yes"}),
        _el(2, amenity="fuel", name="Jurki"),
    ])
    assert tagged["fuels"] == ["petrol", "diesel", "lpg"] and tagged["fuels_listed"]
    assert bare["fuels"] == ["petrol", "diesel"] and not bare["fuels_listed"]


def test_kw_parsing():
    assert e._kw("400 kW;320 kW") == 400.0
    assert e._kw("22") == 22.0
    assert e._kw("3700 W") == 3.7
    assert e._kw("yes") is None
