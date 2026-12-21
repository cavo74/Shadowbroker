"""Family locations pushed by OwnTracks."""

import base64
import hashlib
import json

import pytest

from services.fetchers import family as fam

T0 = 1_796_000_000  # some time in Dec 2026
HOME = (48.3200, 18.0700)
SCHOOL = (48.3100, 18.0900)


@pytest.fixture
def cfg(tmp_path, monkeypatch):
    path = tmp_path / "family.json"
    path.write_text(json.dumps({
        "members": [
            {"user": "anna", "name": "Anna", "tid": "AN", "color": "#22d3ee",
             "password_sha256": hashlib.sha256(b"secret-a").hexdigest()},
            {"user": "ben", "name": "Ben", "tid": "BE", "color": "#f472b6",
             "password_sha256": hashlib.sha256(b"secret-b").hexdigest()},
        ],
        "zones": [
            {"name": "Domov", "lat": HOME[0], "lon": HOME[1], "radius_m": 100},
            {"name": "Škola", "lat": SCHOOL[0], "lon": SCHOOL[1], "radius_m": 120},
        ],
        "retention_days": 7,
    }), encoding="utf-8")
    monkeypatch.setattr(fam, "CONFIG_FILE", path)
    monkeypatch.setattr(fam, "DB_FILE", tmp_path / "family.db")
    monkeypatch.setattr(fam, "_state", {"config": None, "config_mtime": None, "pruned_at": 0.0})
    monkeypatch.setattr(fam, "describe", lambda lat, lon: {})
    return path


def _loc(lat, lon, tst, acc=10, **extra):
    return {"_type": "location", "lat": lat, "lon": lon, "tst": tst, "acc": acc, **extra}


def test_password_check_and_member_lookup(cfg):
    assert fam.check_password("Anna", "secret-a")["name"] == "Anna"
    assert fam.check_password("anna", "wrong") is None
    assert fam.check_password("nobody", "secret-a") is None
    assert fam.find_member("anná")["user"] == "anna"
    assert fam.find_member("be")["user"] == "ben"
    assert fam.find_member("x") is None


def test_zone_events_with_hysteresis(cfg):
    now = T0 + 4000
    assert fam.record("ben", _loc(*HOME, T0), now)
    # walks out: 130 m from home is still home (100 m + leave margin), 400 m is out
    fam.record("ben", _loc(HOME[0] + 0.00117, HOME[1], T0 + 600), now)
    fam.record("ben", _loc(HOME[0] + 0.0036, HOME[1], T0 + 900), now)
    # an inaccurate fix next to school does not count
    fam.record("ben", _loc(*SCHOOL, T0 + 1500, acc=900), now)
    fam.record("ben", _loc(*SCHOOL, T0 + 1800), now)
    evs = [(e["zone"], e["kind"], e["tst"]) for e in fam.events(0)]
    assert evs == [("Škola", "enter", T0 + 1800), ("Domov", "leave", T0 + 900)]

    m = {x["user"]: x for x in fam.members_now(now)}["ben"]
    assert (m["zone"], m["since"], m["age_s"]) == ("Škola", T0 + 1800, now - T0 - 1800)


def test_rejects_bad_and_stale_fixes(cfg):
    now = T0
    assert not fam.record("anna", {"_type": "transition"}, now)
    assert not fam.record("anna", _loc(95, 18, now), now)
    assert not fam.record("anna", _loc(*HOME, now - 8 * 86400), now)
    assert not fam.record("anna", _loc(*HOME, now + 3600), now)
    assert fam.members_now(now) == []


def test_history_finds_stays_and_distance(cfg):
    now = T0 + 10000
    for i in range(5):  # 40 min at home
        fam.record("anna", _loc(HOME[0] + i * 0.00002, HOME[1], T0 + i * 600), now)
    fam.record("anna", _loc(48.315, 18.08, T0 + 2700), now)  # on the way
    for i in range(3):  # 20 min at school
        fam.record("anna", _loc(*SCHOOL, T0 + 3000 + i * 600), now)
    h = fam.history("anna", T0 - 1, now)
    assert [(s["zone"], s["minutes"]) for s in h["stays"]] == [("Domov", 40), ("Škola", 20)]
    assert 1.5 < h["distance_km"] < 3
    assert h["last_fix"]["zone"] == "Škola"
    geo = fam.track_geojson("anna", T0 - 1, now)
    assert geo["features"][0]["geometry"]["type"] == "LineString"
    assert len(geo["features"]) == 1 + 9


def test_friends_are_the_other_members(cfg):
    fam.record("anna", _loc(*HOME, T0, batt=80), T0)
    fam.record("ben", _loc(*SCHOOL, T0), T0)
    friends = fam.friends_for("ben")
    assert [f["_type"] for f in friends] == ["card", "location"]
    assert friends[1]["tid"] == "AN" and friends[1]["batt"] == 80 and friends[1]["topic"] == "owntracks/anna/iphone"


def test_owntracks_endpoint_auth_and_store(cfg, monkeypatch):
    from fastapi.testclient import TestClient
    from fastapi import FastAPI

    from limiter import limiter
    from routers.data import router

    monkeypatch.setattr(fam, "publish", lambda: None)
    app = FastAPI()
    app.state.limiter = limiter
    app.include_router(router)
    client = TestClient(app)

    def auth(user, pw):
        return {"Authorization": "Basic " + base64.b64encode(f"{user}:{pw}".encode()).decode()}

    import time

    body = _loc(*HOME, int(time.time()))
    assert client.post("/api/owntracks", json=body).status_code == 401
    assert client.post("/api/owntracks", json=body, headers=auth("anna", "nope")).status_code == 401
    r = client.post("/api/owntracks", json=body, headers=auth("anna", "secret-a"))
    assert r.status_code == 200 and r.json() == []
    assert fam.members_now()[0]["zone"] == "Domov"
    assert client.get("/api/family/track", params={"member": "nikto"}).status_code == 404
