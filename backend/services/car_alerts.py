"""Phone notifications about the owner's own car, through ntfy.

Runs after every Pandora update (every 30 s) and compares the car's state with
the previous run, so each rule fires once per change rather than on every poll:

* moving_without_me: the car drives off and none of the owner's people
  (OwnTracks members) has a recent fix near it. Urgent.
* alarm: the alarm goes off, a door, the trunk or the hood opens while the car
  is locked, or Pandora's event feed reports a collision, a power loss of the
  unit or a tyre pressure warning. Urgent (tyres normal).
* unlocked_away: the car stays unlocked and the owner's phone is away from it.
* low_12v: the 12 V battery stays weak while the car is off, once a day.
* charging: charging finished, stopped early while still plugged in, or the
  traction battery reached a chosen level.
* offline: Pandora has not heard from the car for a while.

Non-urgent notifications wait until the quiet hours end. Settings live with the
state in ``CAR_ALERTS_FILE`` (default ``data/car_alerts.json``) and can be
changed through the agent channel (``car_alerts_get`` / ``car_alerts_set``).
Nothing is sent until ``NTFY_TOPIC`` is set.
"""

from __future__ import annotations

import copy
import json
import logging
import math
import os
import threading
import time
from datetime import datetime
from pathlib import Path
from typing import Any
from zoneinfo import ZoneInfo

import requests

logger = logging.getLogger(__name__)

TZ = ZoneInfo("Europe/Bratislava")
STATE_FILE = Path(os.environ.get("CAR_ALERTS_FILE") or Path(__file__).resolve().parents[1] / "data" / "car_alerts.json")
NTFY_URL = os.environ.get("NTFY_URL", "https://ntfy.sh").rstrip("/")
NTFY_TOPIC = os.environ.get("NTFY_TOPIC", "").strip()
NTFY_TOKEN = os.environ.get("NTFY_TOKEN", "").strip()

STALE_CAR_S = 300          # state older than this is not trusted for state rules
TRIP_END_S = 180           # parked this long ends a trip
TRIP_MIN_M = 400           # the car must be this far from where it was parked
NEAR_FIX_SLACK_S = 120     # a phone fix this long before the trip started still counts
UNLOCKED_LONG_MIN = 15     # unlocked this long is reported even without a phone fix
LOW_12V_HOLD_S = 600
LOW_12V_REPEAT_S = 24 * 3600
CHARGE_OFF_HOLD_S = 90
FEED_EVERY_S = 300
LOG_KEPT = 30

DEFAULT_SETTINGS: dict[str, Any] = {
    "moving_without_me": {"enabled": True, "distance_m": 1000, "grace_s": 240},
    "alarm": {"enabled": True},
    "unlocked_away": {"enabled": True, "minutes": 5, "distance_m": 150},
    "low_12v": {"enabled": True, "volts": 11.8},
    "charging": {"enabled": True, "target_soc": None},
    "offline": {"enabled": True, "minutes": 60},
    "quiet_hours": "22:00-07:00",
    "people": [p.strip().lower() for p in os.environ.get("CAR_ALERTS_PEOPLE", "").split(",") if p.strip()],
}
# the number each rule's "threshold" sets
THRESHOLDS = {
    "moving_without_me": "distance_m", "unlocked_away": "minutes", "low_12v": "volts",
    "charging": "target_soc", "offline": "minutes",
}
RULES = ("moving_without_me", "alarm", "unlocked_away", "low_12v", "charging", "offline")

_lock = threading.RLock()
_state: dict[str, Any] | None = None


# --------------------------------------------------------------------------- state


def _load() -> dict[str, Any]:
    global _state
    if _state is None:
        data: dict[str, Any] = {}
        try:
            data = json.loads(STATE_FILE.read_text(encoding="utf-8"))
        except FileNotFoundError:
            pass
        except (OSError, ValueError) as e:
            logger.warning("Car alerts: cannot read %s: %s", STATE_FILE, e)
        settings = copy.deepcopy(DEFAULT_SETTINGS)
        for key, value in (data.get("settings") or {}).items():
            if isinstance(settings.get(key), dict) and isinstance(value, dict):
                settings[key].update(value)
            elif key in settings:
                settings[key] = value
        _state = {"settings": settings, "cars": data.get("cars") or {}, "deferred": data.get("deferred") or [],
                  "log": data.get("log") or []}
    return _state


def _save() -> None:
    try:
        STATE_FILE.parent.mkdir(parents=True, exist_ok=True)
        tmp = STATE_FILE.with_suffix(".tmp")
        tmp.write_text(json.dumps(_state, ensure_ascii=False), encoding="utf-8")
        tmp.replace(STATE_FILE)
    except OSError as e:
        logger.warning("Car alerts: cannot write %s: %s", STATE_FILE, e)


def configured() -> bool:
    return bool(NTFY_TOPIC)


# --------------------------------------------------------------------------- helpers


def _metres(lat1: float, lon1: float, lat2: float, lon2: float) -> float:
    dy = (lat2 - lat1) * 111_320
    dx = (lon2 - lon1) * 111_320 * math.cos(math.radians((lat1 + lat2) / 2))
    return math.hypot(dx, dy)


def _distance_text(m: float) -> str:
    return f"{m / 1000:.1f} km" if m >= 1000 else f"{int(round(m, -1))} m"


def in_quiet_hours(spec: str, now: float) -> bool:
    try:
        start, end = (datetime.strptime(p.strip(), "%H:%M").time() for p in str(spec).split("-"))
    except ValueError:
        return False
    t = datetime.fromtimestamp(now, TZ).time()
    return (start <= t < end) if start <= end else (t >= start or t < end)


def _ntfy(title: str, message: str, priority: int, tags: str, lat: float | None, lon: float | None) -> bool:
    if not NTFY_TOPIC:
        return False
    payload: dict[str, Any] = {"topic": NTFY_TOPIC, "title": title, "message": message,
                               "priority": priority, "tags": [tags]}
    if lat is not None and lon is not None:
        nav = f"https://maps.apple.com/?daddr={lat:.6f},{lon:.6f}"
        payload["click"] = nav
        payload["actions"] = [{"action": "view", "label": "Kde je auto", "url": nav, "clear": True}]
    headers = {"Authorization": f"Bearer {NTFY_TOKEN}"} if NTFY_TOKEN else {}
    try:
        resp = requests.post(NTFY_URL, json=payload, headers=headers, timeout=15)
    except requests.RequestException as e:
        logger.warning("Car alerts: ntfy failed: %s", type(e).__name__)
        return False
    if resp.status_code >= 300:
        logger.warning("Car alerts: ntfy returned %s", resp.status_code)
    return resp.status_code < 300


def _notify(rule: str, title: str, message: str, now: float, *, urgent: bool = False, priority: int = 3,
            tags: str = "car", car: dict[str, Any] | None = None) -> None:
    """Send now, or keep it for the end of the quiet hours unless urgent."""
    state = _load()
    item = {"rule": rule, "title": title, "message": message, "priority": 5 if urgent else priority,
            "tags": tags, "lat": (car or {}).get("lat"), "lon": (car or {}).get("lng"), "at": int(now)}
    if not urgent and in_quiet_hours(state["settings"]["quiet_hours"], now):
        state["deferred"] = [d for d in state["deferred"] if d["title"] != title][-20:] + [item]
        return
    _deliver(item, now)


def _deliver(item: dict[str, Any], now: float) -> None:
    message = item["message"]
    if now - item["at"] > 120:
        message += f" (o {datetime.fromtimestamp(item['at'], TZ):%H:%M})"
    sent = _ntfy(item["title"], message, item["priority"], item["tags"], item.get("lat"), item.get("lon"))
    state = _load()
    state["log"] = (state["log"] + [{"at": int(now), "rule": item["rule"], "title": item["title"],
                                     "message": message, "sent": sent}])[-LOG_KEPT:]


def _people_fixes(people: list[str], members: list[dict[str, Any]]) -> list[dict[str, Any]]:
    wanted = set(people)
    return [m for m in members if (not wanted or m.get("user") in wanted)
            and m.get("lat") is not None and m.get("lng") is not None and m.get("updated")]


# --------------------------------------------------------------------------- rules


def _rule_moving(car: dict[str, Any], cs: dict[str, Any], s: dict[str, Any], fixes: list[dict[str, Any]],
                 now: float) -> None:
    moving = bool(car.get("moving")) or (car.get("speed_kmh") or 0) > 5
    parked = not moving and not car.get("engine_running")
    if parked:
        cs["park"] = {"lat": car["lat"], "lon": car["lng"]}
        trip = cs.get("trip")
        if trip and now - trip.get("last_move", trip["start"]) >= TRIP_END_S:
            cs["trip"] = None
        return
    if not moving:
        return
    trip = cs.get("trip")
    if not trip:
        park = cs.get("park") or {"lat": car["lat"], "lon": car["lng"]}
        trip = cs["trip"] = {"start": now, "lat": park["lat"], "lon": park["lon"], "alerted": False}
    trip["last_move"] = now
    if not s["enabled"] or trip["alerted"] or now - trip["start"] < s["grace_s"]:
        return
    if _metres(trip["lat"], trip["lon"], car["lat"], car["lng"]) < TRIP_MIN_M:
        return
    recent = [f for f in fixes if f["updated"] >= trip["start"] - NEAR_FIX_SLACK_S]
    if any(_metres(f["lat"], f["lng"], car["lat"], car["lng"]) <= s["distance_m"] for f in recent):
        return
    trip["alerted"] = True
    if fixes:
        nearest = min(fixes, key=lambda f: _metres(f["lat"], f["lng"], car["lat"], car["lng"]))
        d = _metres(nearest["lat"], nearest["lng"], car["lat"], car["lng"])
        age = max(0, int((now - nearest["updated"]) / 60))
        phone = f"Tvoj telefón je {_distance_text(d)} od auta (poloha spred {age} min)."
    else:
        phone = "Polohu tvojho telefónu nepoznám."
    speed = car.get("speed_kmh")
    went = _distance_text(_metres(trip["lat"], trip["lon"], car["lat"], car["lng"]))
    _notify("moving_without_me", f"🚨 {car.get('name') or 'Auto'} sa hýbe bez teba",
            f"Je {went} od miesta parkovania" + (f", ide {int(speed)} km/h" if speed else "") + f". {phone}",
            now, urgent=True, tags="rotating_light", car=car)


def _rule_alarm(car: dict[str, Any], prev: dict[str, Any], s: dict[str, Any], now: float) -> None:
    if not s["enabled"]:
        return
    name = car.get("name") or "Auto"
    if car.get("alarm") and not prev.get("alarm"):
        _notify("alarm", f"🚨 {name}: poplach", "Spustil sa alarm.", now, urgent=True, tags="rotating_light", car=car)
    if car.get("locked") and prev.get("locked"):
        opened = [d for d in car.get("doors_open") or [] if d not in (prev.get("doors_open") or [])]
        labels = {"driver": "dvere vodiča", "passenger": "dvere spolujazdca", "back_left": "zadné ľavé dvere",
                  "back_right": "zadné pravé dvere"}
        parts = [labels.get(d, d) for d in opened]
        if car.get("trunk_open") and not prev.get("trunk_open"):
            parts.append("kufor")
        if car.get("hood_open") and not prev.get("hood_open"):
            parts.append("kapota")
        if parts:
            _notify("alarm", f"🚨 {name}: otvorené pri zamknutom aute", "Otvorené: " + ", ".join(parts) + ".",
                    now, urgent=True, tags="rotating_light", car=car)


def _rule_feed(car: dict[str, Any], cs: dict[str, Any], s: dict[str, Any], now: float) -> None:
    """Collision, power loss and tyre pressure come only from the event feed."""
    if not s["enabled"] or now - cs.get("feed_at", 0) < FEED_EVERY_S:
        return
    cs["feed_at"] = now
    from services.fetchers.pandora import history

    try:
        feed = history(str(car.get("id")), 1)
    except Exception as e:  # noqa: BLE001
        logger.debug("Car alerts: event feed failed: %s", e)
        return
    events = (feed or {}).get("events") or []
    seen = cs.get("feed_seen")
    newest = max((e["time"] for e in events), default=seen or 0)
    cs["feed_seen"] = max(newest, seen or 0)
    if seen is None:  # first look only remembers
        return
    name = car.get("name") or "Auto"
    texts = {"collision": ("🚨 {}: náraz", "Pandora hlási náraz alebo otras.", True),
             "power_loss": ("🚨 {}: výpadok napájania", "Jednotka Pandora stratila napájanie.", True),
             "tire_pressure": ("{}: tlak v pneumatikách", "Auto hlási nízky tlak v pneumatikách.", False)}
    for ev in sorted(events, key=lambda e: e["time"]):
        if ev["time"] <= seen or ev["kind"] not in texts:
            continue
        title, body, urgent = texts[ev["kind"]]
        at = datetime.fromtimestamp(ev["time"], TZ).strftime("%H:%M")
        _notify("alarm", title.format(name), f"{body} ({at})", now, urgent=urgent, priority=4,
                tags="rotating_light" if urgent else "warning", car=car)


def _rule_unlocked(car: dict[str, Any], cs: dict[str, Any], s: dict[str, Any], fixes: list[dict[str, Any]],
                   now: float) -> None:
    open_car = not car.get("locked") and not car.get("engine_running") and not car.get("moving")
    if not open_car:
        cs["unlocked"] = None
        return
    u = cs.get("unlocked") or {"since": now, "away_sent": False, "long_sent": False}
    cs["unlocked"] = u
    if not s["enabled"]:
        return
    minutes = (now - u["since"]) / 60
    name = car.get("name") or "Auto"
    doors = car.get("doors_open") or []
    extra = " Otvorené dvere." if doors else (" Otvorený kufor." if car.get("trunk_open") else "")
    if not u["away_sent"] and minutes >= s["minutes"]:
        fresh = [f for f in fixes if f["updated"] >= u["since"]]
        if fresh:
            nearest = min(_metres(f["lat"], f["lng"], car["lat"], car["lng"]) for f in fresh)
            if nearest > s["distance_m"]:
                u["away_sent"] = u["long_sent"] = True
                _notify("unlocked_away", f"{name} je odomknuté",
                        f"Si {_distance_text(nearest)} od auta a je odomknuté už {int(minutes)} min.{extra}",
                        now, priority=4, tags="unlock", car=car)
                return
    if not u["long_sent"] and minutes >= max(UNLOCKED_LONG_MIN, s["minutes"]):
        u["long_sent"] = True
        _notify("unlocked_away", f"{name} je odomknuté", f"Auto je odomknuté už {int(minutes)} min.{extra}",
                now, priority=3, tags="unlock", car=car)


def _rule_low_12v(car: dict[str, Any], cs: dict[str, Any], s: dict[str, Any], now: float) -> None:
    v = car.get("voltage")
    if v is None:
        return
    weak = v < s["volts"] and not car.get("engine_running") and not car.get("charging")
    if not weak:
        if v >= s["volts"] + 0.3:
            cs["low_v_since"] = None
        return
    cs["low_v_since"] = cs.get("low_v_since") or now
    if (s["enabled"] and now - cs["low_v_since"] >= LOW_12V_HOLD_S
            and now - cs.get("low_v_sent", 0) >= LOW_12V_REPEAT_S):
        cs["low_v_sent"] = now
        _notify("low_12v", f"{car.get('name') or 'Auto'}: slabá 12 V batéria",
                f"Akumulátor má {v:.1f} V (prah {s['volts']:.1f} V).", now, priority=3, tags="battery", car=car)


def _rule_charging(car: dict[str, Any], cs: dict[str, Any], s: dict[str, Any], now: float) -> None:
    charging, soc = bool(car.get("charging")), car.get("battery_soc")
    name = car.get("name") or "Auto"
    ch = cs.setdefault("charge", {"on": False, "off_since": None, "target_sent": False})
    if charging:
        if not ch["on"]:
            ch["target_sent"] = False
        ch.update(on=True, off_since=None)
        target = s.get("target_soc")
        if s["enabled"] and target and soc is not None and soc >= float(target) and not ch["target_sent"]:
            ch["target_sent"] = True
            _notify("charging", f"{name}: batéria {int(soc)} %", f"Nabíjanie dosiahlo {int(soc)} % (cieľ {int(target)} %).",
                    now, priority=3, tags="battery", car=car)
        return
    if not ch["on"]:
        return
    ch["off_since"] = ch.get("off_since") or now
    if now - ch["off_since"] < CHARGE_OFF_HOLD_S:
        return
    ch.update(on=False, off_since=None)
    if not s["enabled"] or not car.get("plugged_in"):
        return  # unplugged by hand: nothing to say
    level = f" Batéria {int(soc)} %." if soc is not None else ""
    if soc is None or soc >= 95:
        _notify("charging", f"{name}: nabíjanie dokončené", "Nabíjanie skončilo." + level, now, priority=3,
                tags="white_check_mark", car=car)
    else:
        _notify("charging", f"{name}: nabíjanie sa prerušilo", "Auto je zapojené, ale prestalo sa nabíjať." + level,
                now, priority=4, tags="warning", car=car)


def _age(car: dict[str, Any], now: float) -> float | None:
    """Seconds since Pandora last heard from the car (the layer's age_s is only as fresh as the last fetch)."""
    return max(0.0, now - car["updated"]) if car.get("updated") else None


def _rule_offline(car: dict[str, Any], cs: dict[str, Any], s: dict[str, Any], now: float) -> None:
    age = _age(car, now)
    if age is None:
        return
    if age < s["minutes"] * 60:
        if cs.get("offline_sent"):
            cs["offline_sent"] = False
            if s["enabled"]:
                _notify("offline", f"{car.get('name') or 'Auto'} je opäť online", "Pandora znova hlási stav auta.",
                        now, priority=2, tags="signal_strength", car=car)
        return
    if s["enabled"] and not cs.get("offline_sent"):
        cs["offline_sent"] = True
        _notify("offline", f"{car.get('name') or 'Auto'} je offline",
                f"Pandora sa neozvala {int(age / 60)} min. Posledná poloha je v odkaze.", now, priority=3,
                tags="warning", car=car)


# --------------------------------------------------------------------------- entry points


def evaluate(cars: list[dict[str, Any]], members: list[dict[str, Any]], now: float | None = None) -> None:
    """Called after every Pandora update with the cars and the OwnTracks members."""
    if not configured():
        return
    now = time.time() if now is None else now
    with _lock:
        state = _load()
        settings = state["settings"]
        if state["deferred"] and not in_quiet_hours(settings["quiet_hours"], now):
            pending, state["deferred"] = state["deferred"], []
            for item in pending:
                _deliver(item, now)
        fixes = _people_fixes(settings["people"], members)
        for car in cars:
            if car.get("lat") is None or car.get("lng") is None:
                continue
            cid = str(car.get("id"))
            cs = state["cars"].setdefault(cid, {})
            _rule_offline(car, cs, settings["offline"], now)
            fresh = (_age(car, now) or 0) <= STALE_CAR_S
            prev = cs.get("prev")
            if fresh and prev is not None:
                _rule_alarm(car, prev, settings["alarm"], now)
                _rule_moving(car, cs, settings["moving_without_me"], fixes, now)
                _rule_unlocked(car, cs, settings["unlocked_away"], fixes, now)
                _rule_low_12v(car, cs, settings["low_12v"], now)
                _rule_charging(car, cs, settings["charging"], now)
            elif fresh:  # first sight: remember, say nothing
                cs["park"] = {"lat": car["lat"], "lon": car["lng"]}
                target, soc = settings["charging"].get("target_soc"), car.get("battery_soc")
                cs["charge"] = {"on": bool(car.get("charging")), "off_since": None,
                                "target_sent": bool(target and soc is not None and soc >= float(target))}
            _rule_feed(car, cs, settings["alarm"], now)
            if fresh:
                cs["prev"] = {k: car.get(k) for k in ("alarm", "locked", "doors_open", "trunk_open", "hood_open")}
        _save()


def run_after_pandora() -> None:
    """Hook for fetch_pandora; never raises."""
    if not configured():
        return
    try:
        from services.fetchers._store import _data_lock, latest_data

        with _data_lock:
            cars = list(latest_data.get("pandora_vehicles") or [])
            members = list(latest_data.get("family_members") or [])
        evaluate(cars, members)
    except Exception:  # noqa: BLE001
        logger.exception("Car alerts: evaluation failed")


def status() -> dict[str, Any]:
    with _lock:
        state = _load()
        log = [{**entry, "at": datetime.fromtimestamp(entry["at"], TZ).strftime("%Y-%m-%d %H:%M")}
               for entry in state["log"][-10:]]
        return {"configured": configured(), "settings": copy.deepcopy(state["settings"]),
                "waiting_for_morning": [d["title"] for d in state["deferred"]], "recent": log[::-1]}


def update(rule: str, enabled: bool | None = None, threshold: float | None = None,
           quiet_hours: str | None = None, people: list[str] | None = None) -> dict[str, Any]:
    """Change one rule (enabled / its threshold), the quiet hours or the watched people."""
    with _lock:
        state = _load()
        settings = state["settings"]
        if rule == "quiet_hours":
            if quiet_hours is None or (quiet_hours and not _valid_hours(quiet_hours)):
                raise ValueError("quiet_hours must look like 22:00-07:00, or be empty to switch them off")
            settings["quiet_hours"] = quiet_hours
        elif rule == "people":
            if not isinstance(people, list):
                raise ValueError("people must be a list of OwnTracks user names")
            settings["people"] = [str(p).strip().lower() for p in people if str(p).strip()]
        elif rule in RULES:
            if enabled is not None:
                settings[rule]["enabled"] = bool(enabled)
            if threshold is not None:
                key = THRESHOLDS.get(rule)
                if not key:
                    raise ValueError(f"{rule} has no threshold")
                settings[rule][key] = None if (key == "target_soc" and threshold <= 0) else float(threshold)
        else:
            raise ValueError(f"unknown rule: {rule}")
        _save()
    return status()


def _valid_hours(spec: str) -> bool:
    try:
        a, b = spec.split("-")
        datetime.strptime(a.strip(), "%H:%M")
        datetime.strptime(b.strip(), "%H:%M")
        return True
    except ValueError:
        return False
