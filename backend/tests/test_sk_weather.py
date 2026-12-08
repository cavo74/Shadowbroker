"""SHMÚ warnings (Meteoalarm) per Slovak district."""

from services.fetchers import sk_weather as w


def _info(lang, area, level, expires="2099-01-01T00:00:00Z", event="Výstraha pred nízkymi teplotami"):
    return {
        "language": lang,
        "event": event,
        "onset": "2026-12-01T22:00:00-00:00",
        "expires": expires,
        "area": [{"areaDesc": area}],
        "parameter": [{"valueName": "awareness_level", "value": f"{level}; x; y"},
                      {"valueName": "awareness_type", "value": "6; low-temperature"}],
    }


def test_active_slovak_warnings_by_district():
    feed = {"warnings": [
        {"alert": {"info": [_info("sk", "Bytča", 2), _info("en", "Bytča", 2)]}},
        {"alert": {"info": [_info("sk", "Košice okolie", 3, event="Výstraha pred vetrom")]}},
        {"alert": {"info": [_info("sk", "Nitra", 2, expires="2020-01-01T00:00:00Z")]}},
        {"alert": {"info": [_info("sk", "Senec", 1)]}},
    ]}
    out = w.parse_warnings(feed, now=1_800_000_000)
    assert set(out) == {"bytca", "kosiceokolie"}
    assert len(out["bytca"]) == 1 and out["bytca"][0]["color"] == "yellow"
    assert out["kosiceokolie"][0]["level"] == 3 and out["kosiceokolie"][0]["type"] == "low-temperature"


def test_district_names_match_warning_areas():
    assert w.norm("okres Košice okolie") == w.norm("Košice okolie") == "kosiceokolie"
    assert len(w.DISTRICTS) == len({w.norm(d) for d in w.DISTRICTS}) == 72
