"""Push notifications for the phone app: what counts as new, and the APNs token."""

import base64
import json

import pytest
from cryptography.hazmat.primitives import serialization
from cryptography.hazmat.primitives.asymmetric import ec

from services import app_push

ROADS = [
    {"id": "r1", "lat": 48.31, "lng": 18.09, "severity": "critical", "title": "Uzávierka", "subtype": "closure"},
    {"id": "r2", "lat": 48.15, "lng": 17.11, "severity": "critical", "title": "Ďaleko", "subtype": "closure"},
]


@pytest.fixture
def db(tmp_path, monkeypatch):
    monkeypatch.setattr(app_push, "DB_FILE", tmp_path / "push.db")


def test_alerts_around_device_and_saved_places(monkeypatch):
    import services.nearby as nb

    def fake_nearby(data, lat, lon, radius_km=30, limit=50):
        near = [dict(r, distance_km=1.0) for r in ROADS if abs(r["lat"] - lat) < 0.1]
        return {"alerts": [dict(a, kind="road") for a in near]}

    monkeypatch.setattr(nb, "nearby", fake_nearby)
    dev = {"lat": 48.30, "lon": 18.08, "prefs": {"radius_km": 20, "places": [{"name": "Rodičia", "lat": 48.15, "lon": 17.1}]}}
    got = app_push.alert_events({}, dev)
    assert [e["key"] for e in got] == ["alert:r1", "alert:r2"]
    assert got[1]["body"].endswith("(1 km od Rodičia)")
    dev["prefs"]["hidden"] = ["road"]
    assert app_push.alert_events({}, dev) == []


def test_car_events_need_a_previous_state():
    state = {}
    car = {"id": "c", "name": "Mazda", "alarm": False, "charging": True, "voltage": 12.5}
    assert app_push.car_events([car], state) == []
    car.update(alarm=True, charging=False, battery_soc=96)
    kinds = [e["key"].split(":")[1] for e in app_push.car_events([car], state)]
    assert kinds == ["alarm", "charged"]
    assert app_push.car_events([car], state) == []


def test_family_events_after_priming():
    seen = {"tst": 0.0}
    old = [{"user": "lu", "name": "Lu", "tst": 100, "zone": "Domov", "kind": "enter"}]
    assert app_push.family_events(old, seen) == []
    new = old + [{"user": "lu", "name": "Lu", "tst": 200, "zone": "Domov", "kind": "leave", "time": "2026-12-05 08:10"}]
    got = app_push.family_events(new, seen)
    assert len(got) == 1 and got[0]["body"] == "Lu odišiel(a) zo zóny Domov o 08:10"


def test_register_and_dedupe(db):
    app_push.register("ab" * 32, "development", {"radius_km": 10}, 48.3, 18.1)
    dev = app_push.devices()[0]
    assert dev["env"] == "development" and not dev["primed"]
    app_push._mark_sent(dev["token"], ["a"], primed=True)
    assert app_push._filter_unsent(dev["token"], ["a", "b"]) == {"b"}
    assert app_push.devices()[0]["primed"]


def test_provider_token_is_es256(monkeypatch):
    key = ec.generate_private_key(ec.SECP256R1())
    pem = key.private_bytes(serialization.Encoding.PEM, serialization.PrivateFormat.PKCS8, serialization.NoEncryption())
    monkeypatch.setenv("APNS_KEY_P8", base64.b64encode(pem).decode())
    monkeypatch.setenv("APNS_KEY_ID", "KEY123")
    monkeypatch.setenv("APNS_TEAM_ID", "TEAM456")
    monkeypatch.setattr(app_push, "_jwt", {"token": "", "at": 0.0})
    assert app_push.configured()
    head, claims, sig = app_push.provider_token(1000).split(".")
    pad = lambda s: s + "=" * (-len(s) % 4)  # noqa: E731
    assert json.loads(base64.urlsafe_b64decode(pad(head))) == {"alg": "ES256", "kid": "KEY123"}
    assert json.loads(base64.urlsafe_b64decode(pad(claims))) == {"iss": "TEAM456", "iat": 1000}
    assert len(base64.urlsafe_b64decode(pad(sig))) == 64
