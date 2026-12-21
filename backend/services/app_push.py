"""Push notifications to the ShadowBroker phone app through Apple (APNs).

The app registers its device token with its preferences (radius, saved places,
muted family members, which kinds to hear about) and last position. Every two
minutes the server looks for new serious alerts around the device and its places,
radiation anomalies, the car (alarm, charging finished, weak 12 V battery), family
arrivals and departures and SHMÚ warnings, and pushes what is new.

Nothing runs until APNS_KEY_P8, APNS_KEY_ID and APNS_TEAM_ID are set. The first check
for a device only remembers what already exists, so registering does not replay it.
"""

from __future__ import annotations

import base64
import json
import logging
import os
import sqlite3
import subprocess
import threading
import time
from pathlib import Path
from typing import Any

from cryptography.hazmat.primitives import hashes, serialization
from cryptography.hazmat.primitives.asymmetric import ec
from cryptography.hazmat.primitives.asymmetric.utils import decode_dss_signature

logger = logging.getLogger(__name__)

DB_FILE = Path(os.environ.get("APP_PUSH_DB") or Path(__file__).resolve().parents[1] / "data" / "app_push.db")
SAVED_PLACE_RADIUS_KM = 15
MAX_PER_RUN = 4
_lock = threading.Lock()
_jwt: dict[str, Any] = {"token": "", "at": 0.0}
# Car and family state between runs (shared by all devices); empty after a restart = priming.
_car_state: dict[str, dict[str, bool]] = {}
_family_seen: dict[str, float] = {"tst": 0.0}


# --------------------------------------------------------------------------- configuration


def _key_pem() -> str:
    raw = (os.environ.get("APNS_KEY_P8") or "").strip()
    if raw and "BEGIN" not in raw:
        try:
            raw = base64.b64decode(raw).decode()
        except ValueError:
            return ""
    return raw.replace("\\n", "\n")


def configured() -> bool:
    return bool(_key_pem() and os.environ.get("APNS_KEY_ID") and os.environ.get("APNS_TEAM_ID"))


def topic() -> str:
    return os.environ.get("APNS_TOPIC") or "sk.vytlacmi.shadowbroker"


# --------------------------------------------------------------------------- storage


def _db() -> sqlite3.Connection:
    DB_FILE.parent.mkdir(parents=True, exist_ok=True)
    conn = sqlite3.connect(DB_FILE, timeout=10)
    conn.execute(
        "CREATE TABLE IF NOT EXISTS devices (token TEXT PRIMARY KEY, env TEXT NOT NULL, prefs TEXT NOT NULL,"
        " lat REAL, lon REAL, primed INTEGER NOT NULL DEFAULT 0, updated REAL NOT NULL)"
    )
    conn.execute("CREATE TABLE IF NOT EXISTS sent (token TEXT NOT NULL, key TEXT NOT NULL, at REAL NOT NULL,"
                 " PRIMARY KEY (token, key))")
    return conn


def register(token: str, env: str, prefs: dict[str, Any], lat: float | None, lon: float | None) -> None:
    with _lock:
        conn = _db()
        try:
            conn.execute(
                "INSERT INTO devices (token, env, prefs, lat, lon, primed, updated) VALUES (?, ?, ?, ?, ?, 0, ?)"
                " ON CONFLICT(token) DO UPDATE SET env = excluded.env, prefs = excluded.prefs,"
                " lat = COALESCE(excluded.lat, devices.lat), lon = COALESCE(excluded.lon, devices.lon),"
                " updated = excluded.updated",
                (token, env, json.dumps(prefs), lat, lon, time.time()),
            )
            conn.commit()
        finally:
            conn.close()


def unregister(token: str) -> None:
    with _lock:
        conn = _db()
        try:
            conn.execute("DELETE FROM devices WHERE token = ?", (token,))
            conn.execute("DELETE FROM sent WHERE token = ?", (token,))
            conn.commit()
        finally:
            conn.close()


def devices() -> list[dict[str, Any]]:
    with _lock:
        conn = _db()
        try:
            rows = conn.execute("SELECT token, env, prefs, lat, lon, primed FROM devices").fetchall()
        finally:
            conn.close()
    return [{"token": t, "env": e, "prefs": json.loads(p or "{}"), "lat": la, "lon": lo, "primed": bool(pr)}
            for t, e, p, la, lo, pr in rows]


def _filter_unsent(token: str, keys: list[str]) -> set[str]:
    with _lock:
        conn = _db()
        try:
            seen = {k for (k,) in conn.execute(
                f"SELECT key FROM sent WHERE token = ? AND key IN ({','.join('?' * len(keys))})", (token, *keys))}
        finally:
            conn.close()
    return set(keys) - seen


def _mark_sent(token: str, keys: list[str], primed: bool = False) -> None:
    now = time.time()
    with _lock:
        conn = _db()
        try:
            conn.executemany("INSERT OR IGNORE INTO sent VALUES (?, ?, ?)", [(token, k, now) for k in keys])
            if primed:
                conn.execute("UPDATE devices SET primed = 1 WHERE token = ?", (token,))
            conn.execute("DELETE FROM sent WHERE at < ?", (now - 14 * 86400,))
            conn.commit()
        finally:
            conn.close()


# --------------------------------------------------------------------------- what is new


def _serious(a: dict[str, Any]) -> bool:
    return (a.get("severity") in ("critical", "high") or a.get("subtype") == "anomaly") and not a.get("planned")


def alert_events(data: dict[str, Any], device: dict[str, Any]) -> list[dict[str, Any]]:
    """Serious alerts around the device and its saved places, nearest place named."""
    from services.nearby import nearby

    prefs = device["prefs"]
    if prefs.get("alerts") is False:
        return []
    hidden = set(prefs.get("hidden") or [])
    points: list[tuple[str | None, float, float, float]] = []
    if device.get("lat") is not None and device.get("lon") is not None:
        points.append((None, device["lat"], device["lon"], float(prefs.get("radius_km") or 40)))
    for p in prefs.get("places") or []:
        try:
            points.append((str(p.get("name") or "miesto"), float(p["lat"]), float(p["lon"]), SAVED_PLACE_RADIUS_KM))
        except (KeyError, TypeError, ValueError):
            continue
    out: dict[str, dict[str, Any]] = {}
    for name, lat, lon, radius in points:
        for a in nearby(data, lat, lon, radius_km=radius, limit=80)["alerts"]:
            if not _serious(a) or a.get("kind") in hidden or f"alert:{a['id']}" in out:
                continue
            where = f"{a['distance_km']:.0f} km" + (f" od {name}" if name else "")
            label = {"road": "Doprava", "radiation": "Radiácia", "earthquake": "Zemetrasenie"}.get(a.get("kind"), "Upozornenie")
            out[f"alert:{a['id']}"] = {
                "key": f"alert:{a['id']}",
                "title": f"{label} · {'KRITICKÉ' if a.get('severity') == 'critical' else 'VYSOKÉ'}",
                "body": f"{a.get('title') or ''} ({where})",
                "lat": a.get("lat"), "lon": a.get("lng"),
            }
    return list(out.values())


def car_events(cars: list[dict[str, Any]], state: dict[str, dict[str, bool]]) -> list[dict[str, Any]]:
    """Alarm on, charging finished, 12 V battery weak, since the previous run (updates ``state``)."""
    out = []
    for car in cars:
        cid = str(car.get("id"))
        now = {
            "alarm": bool(car.get("alarm")),
            "charging": bool(car.get("charging")),
            "low_voltage": (car.get("voltage") or 13) < 11.8,
        }
        before = state.get(cid)
        state[cid] = now
        if before is None:
            continue
        name = car.get("name") or "Auto"
        stamp = int(time.time())
        common = {"lat": car.get("lat"), "lon": car.get("lng")}
        if now["alarm"] and not before["alarm"]:
            out.append({"key": f"car:alarm:{cid}:{stamp}", "title": f"🚨 {name}", "body": "Spustil sa poplach.", **common})
        if before["charging"] and not now["charging"]:
            soc = f" Batéria {int(car['battery_soc'])} %." if car.get("battery_soc") else ""
            out.append({"key": f"car:charged:{cid}:{stamp}", "title": name, "body": "Nabíjanie skončilo." + soc, **common})
        if now["low_voltage"] and not before["low_voltage"]:
            out.append({"key": f"car:voltage:{cid}:{stamp}", "title": name,
                        "body": f"Slabý akumulátor: {car.get('voltage'):.1f} V.", **common})
    return out


def family_events(events: list[dict[str, Any]], seen: dict[str, float]) -> list[dict[str, Any]]:
    """Zone arrivals and departures newer than the previous run (updates ``seen``)."""
    newest = max((e.get("tst") or 0 for e in events), default=0)
    last = seen.get("tst", 0.0)
    if newest > last:
        seen["tst"] = newest
    if not last:
        return []
    out = []
    for e in sorted((e for e in events if (e.get("tst") or 0) > last), key=lambda e: e["tst"]):
        verb = "prišiel(a) do zóny" if e.get("kind") == "enter" else "odišiel(a) zo zóny"
        when = f" o {str(e.get('time'))[-5:]}" if e.get("time") else ""
        out.append({"key": f"family:{e.get('user')}:{e['tst']}:{e.get('kind')}", "user": e.get("user"),
                    "title": f"Rodina · {e.get('name')}", "body": f"{e.get('name')} {verb} {e.get('zone')}{when}"})
    return out


def weather_events(device: dict[str, Any]) -> list[dict[str, Any]]:
    if device["prefs"].get("weather") is False or device.get("lat") is None:
        return []
    from services.app_weather import _district_warnings

    district, warnings = _district_warnings(device["lat"], device["lon"])
    return [{"key": f"warn:{district}:{w.get('event')}:{w.get('onset')}", "title": f"SHMÚ · okres {district}",
             "body": f"{w.get('event')}" + (f" do {str(w.get('expires'))[11:16]}" if w.get("expires") else "")}
            for w in warnings if (w.get("level") or 0) >= 2]


# --------------------------------------------------------------------------- APNs


def _b64(data: bytes) -> str:
    return base64.urlsafe_b64encode(data).rstrip(b"=").decode()


def provider_token(now: float | None = None) -> str:
    """ES256 JWT for APNs, reused for 50 minutes (Apple allows one per 20–60)."""
    now = now or time.time()
    if _jwt["token"] and now - _jwt["at"] < 50 * 60:
        return _jwt["token"]
    key = serialization.load_pem_private_key(_key_pem().encode(), password=None)
    head = _b64(json.dumps({"alg": "ES256", "kid": os.environ["APNS_KEY_ID"]}).encode())
    claims = _b64(json.dumps({"iss": os.environ["APNS_TEAM_ID"], "iat": int(now)}).encode())
    der = key.sign(f"{head}.{claims}".encode(), ec.ECDSA(hashes.SHA256()))
    r, s = decode_dss_signature(der)
    token = f"{head}.{claims}.{_b64(r.to_bytes(32, 'big') + s.to_bytes(32, 'big'))}"
    _jwt.update(token=token, at=now)
    return token


def payload(event: dict[str, Any]) -> dict[str, Any]:
    body: dict[str, Any] = {"aps": {"alert": {"title": event["title"], "body": event["body"]}, "sound": "default",
                                    "thread-id": event["key"].split(":")[0]}}
    if event.get("lat") is not None and event.get("lon") is not None:
        body["lat"], body["lon"] = event["lat"], event["lon"]
    return body


def send(token: str, env: str, event: dict[str, Any]) -> tuple[int, str]:
    """HTTP/2 POST through curl (the Python stack here has no HTTP/2)."""
    host = "api.sandbox.push.apple.com" if env == "development" else "api.push.apple.com"
    proc = subprocess.run(
        ["curl", "--http2", "-sS", "-m", "15", "-w", "\n%{http_code}", "-X", "POST",
         "-H", f"authorization: bearer {provider_token()}", "-H", f"apns-topic: {topic()}",
         "-H", "apns-push-type: alert", "-H", "apns-priority: 10",
         "--data-binary", "@-", f"https://{host}/3/device/{token}"],
        input=json.dumps(payload(event)).encode(), capture_output=True, timeout=20, check=False,
    )
    text = proc.stdout.decode(errors="replace").rsplit("\n", 1)
    status = int(text[-1]) if text[-1].strip().isdigit() else 0
    return status, text[0] if len(text) > 1 else proc.stderr.decode(errors="replace")


# --------------------------------------------------------------------------- the job


def check_and_push() -> None:
    if not configured():
        return
    devs = devices()
    if not devs:
        return
    from services.fetchers._store import _data_lock, latest_data

    with _data_lock:
        data = {k: list(latest_data.get(k) or []) for k in
                ("hospitals", "pharmacies", "fire_stations", "embassies", "sk_roads", "radiation", "earthquakes",
                 "pandora_vehicles", "family_events")}
    cars = car_events(data["pandora_vehicles"], _car_state)
    family = family_events(data["family_events"], _family_seen)
    for dev in devs:
        prefs = dev["prefs"]
        events = alert_events(data, dev) + weather_events(dev)
        if prefs.get("car") is not False:
            events += cars
        if prefs.get("family") is not False:
            muted = set(prefs.get("muted_family") or [])
            events += [e for e in family if e.get("user") not in muted]
        if not events:
            if not dev["primed"]:
                _mark_sent(dev["token"], [], primed=True)
            continue
        fresh = _filter_unsent(dev["token"], [e["key"] for e in events])
        if not dev["primed"]:
            _mark_sent(dev["token"], [e["key"] for e in events], primed=True)
            continue
        new = [e for e in events if e["key"] in fresh]
        for e in new[:MAX_PER_RUN]:
            status, reason = send(dev["token"], dev["env"], e)
            if status == 410 or "BadDeviceToken" in reason or "Unregistered" in reason:
                logger.info("App push: removing a stale device")
                unregister(dev["token"])
                break
            if status != 200:
                logger.warning("App push: APNs %s %s", status, reason[:200])
        if len(new) > MAX_PER_RUN:
            send(dev["token"], dev["env"], {"key": "summary", "title": "ShadowBroker",
                                            "body": f"Ďalších {len(new) - MAX_PER_RUN} nových upozornení."})
        _mark_sent(dev["token"], [e["key"] for e in new])
