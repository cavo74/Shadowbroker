"""Your own car from the Pandora alarm / telematics service, read-only.

Pandora Online (pandora-on.com, same service as pro.p-on.ru) has no public
API; this uses the endpoints of its web and mobile apps, the same ones the
open-source pandora-cas library uses. Only reads: the device list and the
current state. No remote commands are ever sent.

Credentials come from PANDORA_USERNAME / PANDORA_PASSWORD; nothing is logged
except counts and errors without the request URL (the token rides in it).
"""

from __future__ import annotations

import logging
import os
import threading
import time
from typing import Any

import requests

from services.fetchers._store import _data_lock, _mark_fresh, latest_data

logger = logging.getLogger(__name__)

BASE_URL = os.environ.get("PANDORA_BASE_URL", "https://pandora-on.com").rstrip("/")
# Public client id of the Pandora web/mobile apps (as in pandora-cas), not a user secret.
_OAUTH_HEADER = "Basic cGNvbm5lY3Q6SW5mXzRlUm05X2ZfaEhnVl9zNg=="
_DEVICES_REFRESH_S = 6 * 60 * 60
_TIMEOUT = 20

# bit_state_1 flags (pandora_cas.enums.BitStatus)
_LOCKED, _ALARM, _ENGINE, _IGNITION = 1 << 0, 1 << 1, 1 << 2, 1 << 3
_AUTOSTART = 1 << 4
_DOORS = (("driver", 1 << 21), ("passenger", 1 << 22), ("back_left", 1 << 23), ("back_right", 1 << 24))
_TRUNK, _HOOD, _HANDBRAKE = 1 << 25, 1 << 26, 1 << 27
_SERVICE_MODE = 1 << 34

# Primary event ids of the event feed (pandora_cas.enums.PrimaryEventID) worth showing.
_EVENTS = {
    1: "locked", 2: "unlocked", 3: "alarm", 4: "engine_start", 5: "engine_stop", 9: "refuel",
    10: "collision", 13: "failed_start", 16: "power_loss", 17: "trunk", 19: "power_dip",
    34: "alarm", 179: "tire_pressure",
}
_HISTORY_TTL_S = 300
_history: dict[str, tuple[float, dict[str, Any]]] = {}

_lock = threading.Lock()
_state: dict[str, Any] = {"token": None, "devices": {}, "devices_at": 0.0, "warned": False}
_http = requests.Session()


class AuthError(Exception):
    pass


def configured() -> bool:
    return bool(os.environ.get("PANDORA_USERNAME") and os.environ.get("PANDORA_PASSWORD"))


def _headers() -> dict[str, str]:
    from services.network_utils import outbound_user_agent

    return {"User-Agent": outbound_user_agent("pandora"), "Accept": "application/json"}


def _login() -> str:
    resp = _http.post(f"{BASE_URL}/oauth/token", headers={**_headers(), "Authorization": _OAUTH_HEADER}, timeout=_TIMEOUT)
    if resp.status_code != 200:
        raise AuthError(f"token HTTP {resp.status_code}")
    token = (resp.json() or {}).get("access_token")
    if not token:
        raise AuthError("no access token")
    resp = _http.post(
        f"{BASE_URL}/api/users/login",
        headers=_headers(),
        data={
            "login": os.environ["PANDORA_USERNAME"],
            "password": os.environ["PANDORA_PASSWORD"],
            "lang": "en",
            "v": "3",
            "utc_offset": 0,
            "access_token": token,
        },
        timeout=_TIMEOUT,
    )
    body = resp.json() if resp.headers.get("content-type", "").startswith("application/json") else {}
    if resp.status_code != 200 or not body.get("user_id"):
        raise AuthError(f"login HTTP {resp.status_code}: {str(body.get('status') or body.get('error_text') or '')[:80]}")
    return token


def _get(path: str, params: dict[str, Any] | None = None) -> Any:
    """GET with the session token, logging in again once when it has expired."""
    for attempt in (0, 1):
        if not _state["token"]:
            _state["token"] = _login()
        resp = _http.get(
            f"{BASE_URL}{path}",
            params={**(params or {}), "access_token": _state["token"]},
            headers=_headers(),
            timeout=_TIMEOUT,
        )
        if resp.status_code in (401, 403) and attempt == 0:
            _state["token"] = None
            continue
        if resp.status_code != 200:
            raise ConnectionError(f"{path} HTTP {resp.status_code}")
        return resp.json()
    raise AuthError("session rejected after a fresh login")


def _num(value: Any) -> float | None:
    try:
        return None if value is None or value == "" else float(value)
    except (TypeError, ValueError):
        return None


def parse_vehicles(devices: dict[int, dict[str, Any]], updates: dict[str, Any], now: float) -> list[dict[str, Any]]:
    """One record per device with a known position."""
    stats = updates.get("stats") or {}
    times = updates.get("time") or {}
    out = []
    for dev_id, dev in devices.items():
        st = dict(stats.get(str(dev_id)) or stats.get(dev_id) or {})
        # CAN-bus values (fuel, mileage) arrive in a nested block on some cars.
        for nested in ("can", "heater"):
            if isinstance(st.get(nested), dict):
                st = {**st[nested], **st}
        lat, lng = _num(st.get("x")), _num(st.get("y"))
        if lat is None or lng is None or (lat == 0 and lng == 0):
            continue
        bits = int(_num(st.get("bit_state_1")) or 0)
        t = times.get(str(dev_id)) or times.get(dev_id) or {}
        # dtime is the unit's local clock; dtime_rec and time.online are UTC epochs.
        updated = _num(st.get("dtime_rec")) or _num(t.get("online"))
        soc = _num(st.get("SOC"))
        tires = {k: _num(st.get(f"CAN_TMPS_{k}")) for k in ("forvard_left", "forvard_right", "back_left", "back_right")}
        out.append({
            "id": f"pandora-{dev_id}",
            "name": dev.get("name") or dev.get("model") or "Auto",
            "model": dev.get("model") or "",
            "lat": round(lat, 6),
            "lng": round(lng, 6),
            "speed_kmh": _num(st.get("speed")),
            "heading": _num(st.get("rot")),
            "moving": bool(st.get("move")),
            "locked": bool(bits & _LOCKED),
            "alarm": bool(bits & _ALARM),
            "engine_running": bool(bits & _ENGINE),
            "ignition": bool(bits & _IGNITION),
            "engine_temp": _num(st.get("engine_temp")),
            "cabin_temp": _num(st.get("cabin_temp")),
            "outside_temp": _num(st.get("out_temp")),
            "voltage": _num(st.get("voltage")),
            "fuel_pct": _num(st.get("fuel")) or None,
            # plug-in hybrids / EVs report the traction battery over CAN
            "battery_soc": soc if soc else None,
            "ev_range_km": _num(st.get("CAN_mileage_by_battery")) if soc else None,
            "range_km": _num(st.get("CAN_mileage_to_empty")) or None,
            "charging": bool(st.get("charging_slow") or st.get("charging_fast")),
            "plugged_in": bool(st.get("charging_connect")),
            "mileage_km": _num(st.get("mileage_CAN")) or _num(st.get("mileage")),
            "doors_open": [name for name, bit in _DOORS if bits & bit],
            "trunk_open": bool(bits & _TRUNK),
            "hood_open": bool(bits & _HOOD),
            "handbrake": bool(bits & _HANDBRAKE),
            "autostart": bool(bits & _AUTOSTART),
            "service_mode": bool(bits & _SERVICE_MODE),
            "engine_rpm": _num(st.get("engine_rpm")) or None,
            "battery_temp": _num(st.get("battery_temperature")) or None,
            "battery_soh": _num(st.get("SOH")) or None,
            # CAN values that read 0 when the car does not report them
            "tire_pressure": {k.replace("forvard", "front"): v for k, v in tires.items() if v} or None,
            "km_to_service": _num(st.get("CAN_mileage_to_maintenance")) or None,
            "days_to_service": _num(st.get("CAN_days_to_maintenance")) or None,
            "consumption": _num(st.get("CAN_consumption")) or None,
            "gsm_level": _num(st.get("gsm_level")),
            "online": bool(st.get("online")),
            "updated": int(updated) if updated else None,
            "age_s": max(0, int(now - updated)) if updated else None,
            "source": "Pandora Online",
        })
    return out


def fetch_pandora() -> None:
    """Every 30 s when credentials are set; feeds the map layer and the MCP tool."""
    if not configured():
        if not _state["warned"]:
            logger.info("Pandora: PANDORA_USERNAME/PANDORA_PASSWORD not set, layer disabled")
            _state["warned"] = True
        return
    if not _lock.acquire(blocking=False):
        return
    try:
        now = time.time()
        if not _state["devices"] or now - _state["devices_at"] > _DEVICES_REFRESH_S:
            devices = _get("/api/devices")
            if isinstance(devices, list):
                _state["devices"] = {int(d["id"]): d for d in devices if d.get("id") is not None}
                _state["devices_at"] = now
        updates = _get("/api/updates", {"ts": -1})
        vehicles = parse_vehicles(_state["devices"], updates if isinstance(updates, dict) else {}, now)
        with _data_lock:
            latest_data["pandora_vehicles"] = vehicles
        _mark_fresh("pandora_vehicles")
        logger.debug("Pandora: %s vehicle(s)", len(vehicles))
    except AuthError as e:
        _state["token"] = None
        logger.warning("Pandora: login failed: %s", e)
    except Exception as e:  # noqa: BLE001 — keep the last known position
        logger.warning("Pandora: update failed: %s", type(e).__name__ if "access_token" in str(e) else e)
    finally:
        _lock.release()
    from services import car_alerts

    car_alerts.run_after_pandora()


def _utc(local: Any, received: Any) -> int | None:
    """Event feed times are on the unit's own clock; shift them by its whole-quarter-hour
    offset from the server's receive time, which is UTC."""
    t, rec = _num(local), _num(received)
    if t is None:
        return None
    if rec is None:
        return int(t)
    return int(t - round((t - rec) / 900) * 900)


def _point(x: Any, y: Any) -> list[float] | None:
    lat, lng = _num(x), _num(y)
    if lat is None or lng is None or (lat == 0 and lng == 0):
        return None
    if abs(lat) > 90 or abs(lng) > 180:  # trips carry micro-degrees
        lat, lng = lat / 1e6, lng / 1e6
    return [round(lat, 6), round(lng, 6)]


def parse_history(feed: list[dict[str, Any]], now: float) -> dict[str, Any]:
    """Trips and notable events from the unit's event feed, newest first, with totals."""
    trips, events, seen = [], [], set()
    for entry in feed or []:
        obj = entry.get("obj") or {}
        # the feed repeats some entries; each carries its own id
        key = (entry.get("type"), obj.get("id"))
        if obj.get("id") is not None and key in seen:
            continue
        seen.add(key)
        rec = obj.get("dtime_rec")
        if entry.get("type") == 2:
            start = _utc(obj.get("start"), rec)
            if start is None:
                continue
            # the trip is recorded when it starts: shift its end by the same offset
            end = _num(obj.get("end"))
            end = int(end - (_num(obj.get("start")) - start)) if end is not None else None
            trips.append({
                "start": start,
                "end": end,
                "km": round(_num(obj.get("len")) or 0, 1),
                "max_kmh": _num(obj.get("speed")),
                "from": _point(obj.get("start_x"), obj.get("start_y")),
                "to": _point(obj.get("end_x"), obj.get("end_y")),
                "alarm": bool(obj.get("alarm")),
            })
        elif entry.get("type") == 0:
            kind = _EVENTS.get(int(_num(obj.get("eventid1")) or 0))
            at = _utc(obj.get("time") or entry.get("time"), rec)
            if not kind or at is None:
                continue
            events.append({"time": at, "kind": kind, "at": _point(obj.get("x"), obj.get("y"))})
    trips.sort(key=lambda t: -t["start"])
    events.sort(key=lambda e: -e["time"])

    def totals(days: int) -> dict[str, Any]:
        since = now - days * 86400
        recent = [t for t in trips if t["start"] >= since]
        return {
            "trips": len(recent),
            "km": round(sum(t["km"] for t in recent), 1),
            "drive_s": sum(max(0, (t["end"] or t["start"]) - t["start"]) for t in recent),
        }

    return {"trips": trips, "events": events, "today": totals(1), "week": totals(7), "month": totals(30)}


def history(car_id: str, days: int = 30) -> dict[str, Any] | None:
    """The car's trips and events over the last days, cached for five minutes.
    None when the car is not one of the owner's."""
    if not configured() or not car_id.startswith("pandora-"):
        return None
    try:
        dev_id = int(car_id.removeprefix("pandora-"))
    except ValueError:
        return None
    if dev_id not in _state["devices"]:
        return None
    key = f"{dev_id}:{days}"
    cached = _history.get(key)
    now = time.time()
    if cached and now - cached[0] < _HISTORY_TTL_S:
        return cached[1]
    with _lock:
        body = _get("/api/lenta", {"id": dev_id, "from": int(now - days * 86400), "to": int(now)})
    result = parse_history((body or {}).get("lenta") or [], now)
    _history[key] = (now, result)
    return result
