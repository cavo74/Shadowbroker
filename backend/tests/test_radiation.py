import time

from services.fetchers import radiation as rad

SHMU = {"type": "FeatureCollection", "features": [
    {"type": "Feature", "id": "11803", "properties": {"name": "Trenčín", "prop_state": "default", "value": 117},
     "geometry": {"type": "Point", "coordinates": [18, 48.86667]}},
    {"type": "Feature", "id": "11856", "properties": {"name": "Mochovce", "prop_state": "alarm", "value": 420},
     "geometry": {"type": "Point", "coordinates": [18.45, 48.29]}},
]}
TABLE = ('<td ><a href="?page=1894&amp;station_id=11803">Trenčín</a></td>'
         '<td class="text-center" >04.12.2026 14:00</td><td class="text-center" >117</td>')


def test_parse_shmu_converts_nsv_and_reads_time_and_alarm():
    got = rad.parse_shmu(SHMU, TABLE)
    t, m = got
    assert (t["id"], t["usv_h"], t["country"], t["lat"], t["lng"]) == ("shmu-11803", 0.117, "SK", 48.86667, 18.0)
    assert t["measured_at"] == "2026-12-04T13:00:00Z" and t["alarm"] is False
    assert m["alarm"] is True and m["measured_at"] is None


def test_parse_bfs_skips_stations_out_of_service():
    data = {"features": [
        {"geometry": {"coordinates": [9.47, 49.45]}, "properties": {"kenn": "082250821", "name": "Rosenberg", "site_status": 1,
                                                                    "value": 0.119, "end_measure": "2026-12-04T13:00:00Z"}},
        {"geometry": {"coordinates": [9.0, 49.0]}, "properties": {"kenn": "1", "name": "Defekt", "site_status": 2, "value": 0.1}},
    ]}
    got = rad.parse_bfs(data)
    assert [(g["id"], g["usv_h"], g["country"]) for g in got] == [("bfs-082250821", 0.119, "DE")]


def test_parse_safecast_converts_cpm_and_drops_stale_and_air_sensors():
    now = time.time()
    fresh = time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime(now - 600))
    old = time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime(now - 3 * 86400))
    devices = [
        {"device_urn": "a", "when_captured": fresh, "loc_lat": 37.7, "loc_lon": 140.7, "loc_country": "JP", "lnd_7318c": 33.4},
        {"device_urn": "b", "when_captured": fresh, "loc_lat": 50.0, "loc_lon": 30.0, "loc_country": "UA", "lnd_7128ec": 21.6},
        {"device_urn": "c", "when_captured": old, "loc_lat": 1, "loc_lon": 1, "lnd_7318u": 40},
        {"device_urn": "d", "when_captured": fresh, "loc_lat": 1, "loc_lon": 1, "pms_pm02_5": 3},
    ]
    got = rad.parse_safecast(devices, now)
    assert [(g["id"], g["usv_h"], g["country"]) for g in got] == [("safecast-a", 0.1, "JP"), ("safecast-b", 0.2, "UA")]


def test_parse_rosatom_converts_hundredths_and_skips_service_and_stale():
    now = 1_800_000_000
    xml = (
        '<?xml version="1.0" encoding="utf-8" ?><response status="ok"><sensor_list>'
        f'<sensor id="7_1" terrId="7" lat="52.09" lng="47.95" icon="green" name="г. Балаково" value="8" time="{now - 600}" />'
        f'<sensor id="7_2" terrId="7" lat="52.1" lng="47.9" icon="service" name="Сервис" time="{now - 600}" />'
        f'<sensor id="7_3" terrId="7" lat="52.1" lng="47.9" icon="green" name="Старый" value="9" time="{now - 3 * 86400}" />'
        '</sensor_list><territory_list><territory index="7" name="Балаковская АЭС" /></territory_list></response>'
    )
    got = rad.parse_rosatom(xml, now)
    assert [(g["id"], g["usv_h"], g["country"], g["name"]) for g in got] == [
        ("rosatom-7_1", 0.08, "RU", "г. Балаково (Балаковская АЭС)"),
    ]


def test_level_classes():
    assert [rad.level(v) for v in (0.1, 0.3, 1.0, 12, None)] == ["normal", "elevated", "high", "very_high", "unknown"]


def test_anomaly_against_the_stations_usual_level(monkeypatch):
    monkeypatch.setattr(rad, "_baseline", {})
    t0 = 1_800_000_000
    for i in range(rad._MIN_SAMPLES):
        s = [{"id": "x", "usv_h": 0.10, "measured_at": rad._iso(t0 + i * 3600)}]
        rad.annotate(s)
        assert s[0]["anomaly"] is False
    rain = [{"id": "x", "usv_h": 0.13, "measured_at": rad._iso(t0 + 20 * 3600)}]
    rad.annotate(rain)
    assert rain[0]["anomaly"] is False and rain[0]["usual_usv_h"] == 0.1
    spike = [{"id": "x", "usv_h": 0.25, "measured_at": rad._iso(t0 + 21 * 3600)}]
    rad.annotate(spike)
    assert spike[0]["anomaly"] is True and 2.4 < spike[0]["ratio"] < 2.5  # the rain hour nudged the usual level up
    # The spike does not raise the usual level; a station alarm counts as an anomaly too.
    assert rad._baseline["x"][0] < 0.11
    alarm = [{"id": "y", "usv_h": 0.1, "measured_at": None, "alarm": True}]
    rad.annotate(alarm)
    assert alarm[0]["anomaly"] is True
