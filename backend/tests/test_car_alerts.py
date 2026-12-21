from datetime import datetime
from zoneinfo import ZoneInfo

import pytest

from services import car_alerts

TZ = ZoneInfo("Europe/Bratislava")
NOON = datetime(2026, 12, 21, 12, 0, tzinfo=TZ).timestamp()
NIGHT = datetime(2026, 12, 21, 23, 0, tzinfo=TZ).timestamp()
HOME = (48.3027, 18.0590)


@pytest.fixture
def sent(monkeypatch, tmp_path):
    out = []
    monkeypatch.setattr(car_alerts, "STATE_FILE", tmp_path / "car_alerts.json")
    monkeypatch.setattr(car_alerts, "NTFY_TOPIC", "test")
    monkeypatch.setattr(car_alerts, "_state", None)
    monkeypatch.setattr(car_alerts, "_ntfy", lambda title, message, priority, tags, lat, lon: out.append(
        {"title": title, "message": message, "priority": priority}) or True)
    monkeypatch.setattr(car_alerts, "_rule_feed", lambda *a, **k: None)
    car_alerts._load()["settings"]["people"] = ["lubos"]
    return out


def car(now, lat=HOME[0], lon=HOME[1], **kw):
    base = {"id": "pandora-1", "name": "Mazda", "lat": lat, "lng": lon, "locked": True, "alarm": False,
            "moving": False, "speed_kmh": 0, "engine_running": False, "doors_open": [], "trunk_open": False,
            "hood_open": False, "voltage": 12.4, "charging": False, "plugged_in": False, "battery_soc": 50,
            "updated": now - 10}
    base.update(kw)
    return base


def me(updated, lat=HOME[0], lon=HOME[1]):
    return {"user": "lubos", "lat": lat, "lng": lon, "updated": updated}


def test_first_run_only_remembers(sent):
    car_alerts.evaluate([car(NOON, alarm=True)], [], NOON)
    assert sent == []


def test_alarm_is_urgent_even_at_night(sent):
    car_alerts.evaluate([car(NIGHT)], [], NIGHT)
    car_alerts.evaluate([car(NIGHT + 30, alarm=True)], [], NIGHT + 30)
    assert len(sent) == 1 and sent[0]["priority"] == 5 and "poplach" in sent[0]["title"]


def test_trunk_opened_while_locked(sent):
    car_alerts.evaluate([car(NOON)], [], NOON)
    car_alerts.evaluate([car(NOON + 30, trunk_open=True)], [], NOON + 30)
    assert "kufor" in sent[0]["message"]


def test_moving_without_me(sent):
    t = NOON
    car_alerts.evaluate([car(t)], [me(t - 3600)], t)
    car_alerts.evaluate([car(t + 30, moving=True, speed_kmh=30)], [me(t - 3600)], t + 30)
    # four minutes later, 2 km away; my phone still at home
    car_alerts.evaluate([car(t + 300, lat=HOME[0] + 0.018, moving=True, speed_kmh=50)], [me(t - 3600)], t + 300)
    assert len(sent) == 1 and sent[0]["priority"] == 5 and "bez teba" in sent[0]["title"]
    car_alerts.evaluate([car(t + 330, lat=HOME[0] + 0.02, moving=True)], [me(t - 3600)], t + 330)
    assert len(sent) == 1  # once per trip


def test_moving_with_me_is_quiet(sent):
    t = NOON
    far = (HOME[0] + 0.018, HOME[1])
    car_alerts.evaluate([car(t)], [me(t - 3600)], t)
    car_alerts.evaluate([car(t + 30, moving=True)], [me(t - 3600)], t + 30)
    car_alerts.evaluate([car(t + 300, lat=far[0], moving=True)], [me(t + 280, lat=far[0] + 0.001)], t + 300)
    assert sent == []


def test_unlocked_and_walked_away(sent):
    t = NOON
    car_alerts.evaluate([car(t)], [], t)
    car_alerts.evaluate([car(t + 30, locked=False)], [], t + 30)
    car_alerts.evaluate([car(t + 400, locked=False)], [me(t + 380, lat=HOME[0] + 0.005)], t + 400)
    assert len(sent) == 1 and "odomknuté" in sent[0]["title"]


def test_unlocked_long_without_phone_fix(sent):
    t = NOON
    car_alerts.evaluate([car(t)], [], t)
    car_alerts.evaluate([car(t + 30, locked=False)], [], t + 30)
    car_alerts.evaluate([car(t + 400, locked=False)], [], t + 400)
    assert sent == []
    car_alerts.evaluate([car(t + 16 * 60, locked=False)], [], t + 16 * 60)
    assert len(sent) == 1


def test_low_12v_waits_for_morning(sent):
    t = NIGHT
    car_alerts.evaluate([car(t)], [], t)
    car_alerts.evaluate([car(t + 30, voltage=11.5)], [], t + 30)
    car_alerts.evaluate([car(t + 700, voltage=11.5)], [], t + 700)
    assert sent == []
    assert car_alerts.status()["waiting_for_morning"]
    morning = datetime(2026, 12, 22, 7, 5, tzinfo=TZ).timestamp()
    car_alerts.evaluate([car(morning, voltage=11.5)], [], morning)
    assert len(sent) == 1 and "12 V" in sent[0]["title"]


def test_charging_finished_and_interrupted(sent):
    t = NOON
    car_alerts.evaluate([car(t, charging=True, plugged_in=True, battery_soc=90)], [], t)
    car_alerts.evaluate([car(t + 30, charging=False, plugged_in=True, battery_soc=100)], [], t + 30)
    car_alerts.evaluate([car(t + 150, charging=False, plugged_in=True, battery_soc=100)], [], t + 150)
    assert len(sent) == 1 and "dokončené" in sent[0]["title"]
    car_alerts.evaluate([car(t + 200, charging=True, plugged_in=True, battery_soc=40)], [], t + 200)
    car_alerts.evaluate([car(t + 230, plugged_in=True, battery_soc=40)], [], t + 230)
    car_alerts.evaluate([car(t + 330, plugged_in=True, battery_soc=40)], [], t + 330)
    assert len(sent) == 2 and "prerušilo" in sent[1]["title"]


def test_unplugged_by_hand_is_quiet(sent):
    t = NOON
    car_alerts.evaluate([car(t, charging=True, plugged_in=True, battery_soc=60)], [], t)
    car_alerts.evaluate([car(t + 30, plugged_in=False, battery_soc=60)], [], t + 30)
    car_alerts.evaluate([car(t + 150, plugged_in=False, battery_soc=60)], [], t + 150)
    assert sent == []


def test_charging_target(sent):
    car_alerts.update("charging", threshold=80)
    t = NOON
    car_alerts.evaluate([car(t, charging=True, plugged_in=True, battery_soc=70)], [], t)
    car_alerts.evaluate([car(t + 30, charging=True, plugged_in=True, battery_soc=81)], [], t + 30)
    car_alerts.evaluate([car(t + 60, charging=True, plugged_in=True, battery_soc=82)], [], t + 60)
    assert len(sent) == 1 and "81 %" in sent[0]["title"]


def test_offline_once(sent):
    t = NOON
    car_alerts.evaluate([car(t)], [], t)
    stale = car(t, updated=t - 3700)
    car_alerts.evaluate([stale], [], t + 30)
    car_alerts.evaluate([stale], [], t + 60)
    assert len(sent) == 1 and "offline" in sent[0]["title"]


def test_disabled_rule_and_bad_settings(sent):
    car_alerts.update("alarm", enabled=False)
    car_alerts.evaluate([car(NOON)], [], NOON)
    car_alerts.evaluate([car(NOON + 30, alarm=True)], [], NOON + 30)
    assert sent == []
    with pytest.raises(ValueError):
        car_alerts.update("nonsense")
    with pytest.raises(ValueError):
        car_alerts.update("quiet_hours", quiet_hours="night")
