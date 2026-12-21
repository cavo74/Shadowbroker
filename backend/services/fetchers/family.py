"""Family locations, pushed by the OwnTracks iPhone app in HTTP mode.

Each family member runs OwnTracks (owntracks.org, open source) with their own
user name and password, and the app posts its location to /api/owntracks.
Nothing is fetched from anywhere: positions only arrive from phones whose owner
installed and configured the app.

The member list, password hashes and zones live in a JSON file on the server
(``FAMILY_CONFIG``, default ``data/family.json``), never in the repository:

    {
      "members": [{"user": "anna", "name": "Anna", "tid": "AN",
                   "color": "#22d3ee", "password_sha256": "<hex>"}],
      "zones": [{"name": "Domov", "lat": 48.3, "lon": 18.1, "radius_m": 120}],
      "retention_days": 7,
      "share_with_members": true
    }

Points are kept in SQLite (``data/family.db``) for ``retention_days``. Zone
arrivals and departures are worked out on the server from the points, with a
margin on the way out so GPS jitter at the edge does not flap.
"""

from __future__ import annotations

import hashlib
import hmac
import json
import logging
import math
import os
import sqlite3
import threading
import time
from datetime import datetime
from pathlib import Path
from typing import Any
from zoneinfo import ZoneInfo

from services.fetchers._store import _data_lock, _mark_fresh, latest_data

logger = logging.getLogger(__name__)

TZ = ZoneInfo("Europe/Bratislava")
_DATA_DIR = Path(__file__).resolve().parents[2] / "data"
CONFIG_FILE = Path(os.environ.get("FAMILY_CONFIG") or _DATA_DIR / "family.json")
DB_FILE = Path(os.environ.get("FAMILY_DB") or _DATA_DIR / "family.db")

_LEAVE_MARGIN_M = 75  # a member inside a zone leaves only beyond radius + this
_MAX_ZONE_ACC_M = 250  # fixes less accurate than this do not change the zone
_PRUNE_EVERY_S = 3600
_EVENTS_KEPT = 300

_lock = threading.RLock()
_state: dict[str, Any] = {"config": None, "config_mtime": None, "pruned_at": 0.0}


# --------------------------------------------------------------------------- config


def config() -> dict[str, Any]:
    """The family config, re-read when the file changes; empty when there is none."""
    try:
        mtime = CONFIG_FILE.stat().st_mtime
    except OSError:
        return {"members": [], "zones": []}
    if _state["config"] is None or _state["config_mtime"] != mtime:
        try:
            raw = json.loads(CONFIG_FILE.read_text(encoding="utf-8"))
        except (OSError, ValueError) as e:
            logger.warning("Family: cannot read %s: %s", CONFIG_FILE, e)
            return _state["config"] or {"members": [], "zones": []}
        members = []
        for m in raw.get("members") or []:
            user = str(m.get("user") or "").strip().lower()
            if user and m.get("password_sha256"):
                members.append({
                    "user": user,
                    "name": str(m.get("name") or user),
                    "tid": str(m.get("tid") or user[:2]).upper()[:2],
                    "color": str(m.get("color") or "#22d3ee"),
                    "password_sha256": str(m["password_sha256"]).lower(),
                })
        zones = [
            {"name": str(z["name"]), "lat": float(z["lat"]), "lon": float(z["lon"]),
             "radius_m": float(z.get("radius_m") or 120)}
            for z in raw.get("zones") or []
            if z.get("name") and z.get("lat") is not None and z.get("lon") is not None
        ]
        _state["config"] = {
            "members": members,
            "zones": zones,
            "retention_days": max(1, int(raw.get("retention_days") or 7)),
            "share_with_members": bool(raw.get("share_with_members", True)),
        }
        _state["config_mtime"] = mtime
    return _state["config"]


def configured() -> bool:
    return bool(config()["members"])


def member(user: str) -> dict[str, Any] | None:
    user = (user or "").strip().lower()
    return next((m for m in config()["members"] if m["user"] == user), None)


def find_member(text: str) -> dict[str, Any] | None:
    """A member by user name or display name (case and accents ignored)."""
    key = _fold(text)
    if not key:
        return None
    members = config()["members"]
    for m in members:
        if key in (_fold(m["user"]), _fold(m["name"])):
            return m
    hits = [m for m in members if _fold(m["name"]).startswith(key) or _fold(m["user"]).startswith(key)]
    return hits[0] if len(hits) == 1 else None


def _fold(text: str) -> str:
    import unicodedata

    text = unicodedata.normalize("NFKD", str(text or "").strip().lower())
    return "".join(c for c in text if not unicodedata.combining(c))


def check_password(user: str, password: str) -> dict[str, Any] | None:
    m = member(user)
    digest = hashlib.sha256((password or "").encode("utf-8")).hexdigest()
    if m and hmac.compare_digest(digest, m["password_sha256"]):
        return m
    # same work for unknown users
    hmac.compare_digest(digest, "0" * 64)
    return None


# --------------------------------------------------------------------------- storage


def _db() -> sqlite3.Connection:
    DB_FILE.parent.mkdir(parents=True, exist_ok=True)
    conn = sqlite3.connect(DB_FILE, timeout=10)
    conn.execute(
        "CREATE TABLE IF NOT EXISTS points (user TEXT NOT NULL, tst INTEGER NOT NULL, lat REAL NOT NULL,"
        " lon REAL NOT NULL, acc REAL, alt REAL, vel REAL, cog REAL, batt INTEGER, bs INTEGER, conn TEXT,"
        " zone TEXT, PRIMARY KEY (user, tst))"
    )
    conn.execute(
        "CREATE TABLE IF NOT EXISTS events (user TEXT NOT NULL, tst INTEGER NOT NULL, zone TEXT NOT NULL,"
        " kind TEXT NOT NULL, PRIMARY KEY (user, tst, zone, kind))"
    )
    return conn


def _metres(lat1: float, lon1: float, lat2: float, lon2: float) -> float:
    dy = (lat2 - lat1) * 111_320
    dx = (lon2 - lon1) * 111_320 * math.cos(math.radians((lat1 + lat2) / 2))
    return math.hypot(dx, dy)


def zone_at(lat: float, lon: float, acc: float | None, previous: str | None) -> str | None:
    """The zone a fix falls in; staying needs less than entering (hysteresis)."""
    if acc is not None and acc > _MAX_ZONE_ACC_M:
        return previous
    best = None
    for z in config()["zones"]:
        d = _metres(lat, lon, z["lat"], z["lon"])
        limit = z["radius_m"] + (_LEAVE_MARGIN_M if z["name"] == previous else 0)
        if d <= limit and (best is None or d < best[0]):
            best = (d, z["name"])
    return best[1] if best else None


def _num(value: Any) -> float | None:
    try:
        f = float(value)
    except (TypeError, ValueError):
        return None
    return f if math.isfinite(f) else None


def record(user: str, msg: dict[str, Any], now: float | None = None) -> bool:
    """Store one OwnTracks location message; False when it is not a usable fix."""
    now = time.time() if now is None else now
    if msg.get("_type") != "location":
        return False
    lat, lon, tst = _num(msg.get("lat")), _num(msg.get("lon")), _num(msg.get("tst"))
    if lat is None or lon is None or tst is None or not (-90 <= lat <= 90 and -180 <= lon <= 180):
        return False
    tst = int(tst)
    retention_s = config().get("retention_days", 7) * 86400
    if tst > now + 600 or tst < now - retention_s:
        return False
    acc = _num(msg.get("acc"))
    with _lock:
        conn = _db()
        try:
            prev = conn.execute(
                "SELECT tst, zone FROM points WHERE user = ? AND tst < ? ORDER BY tst DESC LIMIT 1", (user, tst)
            ).fetchone()
            prev_zone = prev[1] if prev else None
            zone = zone_at(lat, lon, acc, prev_zone)
            later = conn.execute("SELECT 1 FROM points WHERE user = ? AND tst > ? LIMIT 1", (user, tst)).fetchone()
            batt = _num(msg.get("batt"))
            bs = _num(msg.get("bs"))
            conn.execute(
                "INSERT OR REPLACE INTO points VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
                (user, tst, round(lat, 6), round(lon, 6), acc, _num(msg.get("alt")), _num(msg.get("vel")),
                 _num(msg.get("cog")), int(batt) if batt is not None else None, int(bs) if bs is not None else None,
                 str(msg.get("conn") or "")[:2] or None, zone),
            )
            # Zone changes only from fixes that extend the track (queued old fixes arrive in order).
            if prev and not later and zone != prev_zone:
                if prev_zone:
                    conn.execute("INSERT OR IGNORE INTO events VALUES (?, ?, ?, 'leave')", (user, tst, prev_zone))
                if zone:
                    conn.execute("INSERT OR IGNORE INTO events VALUES (?, ?, ?, 'enter')", (user, tst, zone))
            if now - _state["pruned_at"] > _PRUNE_EVERY_S:
                cutoff = int(now - retention_s)
                conn.execute("DELETE FROM points WHERE tst < ?", (cutoff,))
                conn.execute("DELETE FROM events WHERE tst < ?", (cutoff,))
                _state["pruned_at"] = now
            conn.commit()
        finally:
            conn.close()
    return True


# --------------------------------------------------------------------------- reading


def _local(tst: int) -> str:
    return datetime.fromtimestamp(tst, TZ).strftime("%Y-%m-%d %H:%M")


def describe(lat: float, lon: float) -> dict[str, Any]:
    """Nearest named OSM stop and place, to say where a point is without a geocoder."""
    try:
        from services.fetchers.sk_bus_stops import nearest_names

        return nearest_names(lat, lon)
    except Exception:  # noqa: BLE001 — a description is optional
        return {}


def members_now(now: float | None = None) -> list[dict[str, Any]]:
    """Latest fix of every member, with zone, since-when and battery."""
    now = time.time() if now is None else now
    cfg = config()
    out = []
    with _lock:
        conn = _db()
        try:
            for m in cfg["members"]:
                row = conn.execute(
                    "SELECT tst, lat, lon, acc, vel, cog, batt, bs, zone FROM points WHERE user = ?"
                    " ORDER BY tst DESC LIMIT 1", (m["user"],),
                ).fetchone()
                if not row:
                    continue
                tst, lat, lon, acc, vel, cog, batt, bs, zone = row
                last = conn.execute(
                    "SELECT tst, zone, kind FROM events WHERE user = ? ORDER BY tst DESC LIMIT 1", (m["user"],)
                ).fetchone()
                since = last[0] if last and ((zone and last[1] == zone) or (not zone and last[2] == "leave")) else None
                item = {
                    "id": f"family-{m['user']}",
                    "user": m["user"],
                    "name": m["name"],
                    "tid": m["tid"],
                    "color": m["color"],
                    "lat": lat,
                    "lng": lon,
                    "acc_m": round(acc) if acc is not None else None,
                    "speed_kmh": round(vel) if vel is not None else None,
                    "heading": round(cog) if cog is not None else None,
                    "battery": batt,
                    "charging": bs in (2, 3),
                    "zone": zone,
                    "left_zone": last[1] if since and not zone else None,
                    "since": since,
                    "updated": tst,
                    "updated_local": _local(tst),
                    "age_s": max(0, int(now - tst)),
                }
                item.update(describe(lat, lon))
                out.append(item)
        finally:
            conn.close()
    return out


def events(since: float, user: str | None = None) -> list[dict[str, Any]]:
    names = {m["user"]: m["name"] for m in config()["members"]}
    with _lock:
        conn = _db()
        try:
            rows = conn.execute(
                "SELECT user, tst, zone, kind FROM events WHERE tst >= ?" + (" AND user = ?" if user else "")
                + " ORDER BY tst DESC LIMIT ?",
                (int(since), *([user] if user else []), _EVENTS_KEPT),
            ).fetchall()
        finally:
            conn.close()
    return [
        {"user": u, "name": names.get(u, u), "time": _local(t), "tst": t, "zone": z, "kind": k}
        for u, t, z, k in rows
    ]


def points(user: str, since: float, until: float) -> list[tuple]:
    with _lock:
        conn = _db()
        try:
            return conn.execute(
                "SELECT tst, lat, lon, acc, vel, zone FROM points WHERE user = ? AND tst BETWEEN ? AND ?"
                " ORDER BY tst", (user, int(since), int(until)),
            ).fetchall()
        finally:
            conn.close()


def track_geojson(user: str, since: float, until: float) -> dict[str, Any]:
    """The member's path as one line plus the fixes, for the map."""
    pts = [p for p in points(user, since, until) if p[3] is None or p[3] <= 500]
    features: list[dict[str, Any]] = []
    if len(pts) >= 2:
        features.append({
            "type": "Feature",
            "properties": {"kind": "line"},
            "geometry": {"type": "LineString", "coordinates": [[p[2], p[1]] for p in pts]},
        })
    for p in pts:
        features.append({
            "type": "Feature",
            "properties": {"kind": "fix", "time": _local(p[0])[-5:]},
            "geometry": {"type": "Point", "coordinates": [p[2], p[1]]},
        })
    return {"type": "FeatureCollection", "features": features}


def history(user: str, since: float, until: float, stay_m: float = 150, stay_min_s: int = 600) -> dict[str, Any]:
    """Where a member stayed (at least ``stay_min_s`` within ``stay_m``) and how far they went."""
    pts = [p for p in points(user, since, until) if p[3] is None or p[3] <= 300]
    stays: list[dict[str, Any]] = []
    distance = 0.0
    anchor = None  # [first tst, last tst, sum lat, sum lon, n, zone]
    for i, (tst, lat, lon, _acc, _vel, zone) in enumerate(pts):
        if i:
            distance += _metres(pts[i - 1][1], pts[i - 1][2], lat, lon)
        if anchor and _metres(anchor[2] / anchor[4], anchor[3] / anchor[4], lat, lon) <= stay_m:
            anchor[1] = tst
            anchor[2] += lat
            anchor[3] += lon
            anchor[4] += 1
            anchor[5] = anchor[5] or zone
            continue
        if anchor and anchor[1] - anchor[0] >= stay_min_s:
            stays.append(_stay(anchor))
        anchor = [tst, tst, lat, lon, 1, zone]
    if anchor and anchor[1] - anchor[0] >= stay_min_s:
        stays.append(_stay(anchor))
    last = pts[-1] if pts else None
    return {
        "fixes": len(pts),
        "distance_km": round(distance / 1000, 1),
        "stays": stays,
        "events": [e for e in events(since, user) if e["tst"] <= until],
        "last_fix": {"time": _local(last[0]), "lat": last[1], "lon": last[2], "zone": last[5]} if last else None,
    }


def _stay(anchor: list) -> dict[str, Any]:
    lat, lon = anchor[2] / anchor[4], anchor[3] / anchor[4]
    out = {
        "from": _local(anchor[0]),
        "to": _local(anchor[1]),
        "minutes": round((anchor[1] - anchor[0]) / 60),
        "lat": round(lat, 5),
        "lon": round(lon, 5),
        "zone": anchor[5],
    }
    out.update(describe(lat, lon))
    return out


# --------------------------------------------------------------------------- OwnTracks and the map


def friends_for(user: str) -> list[dict[str, Any]]:
    """The other members' last fixes and names, as OwnTracks shows friends in its app."""
    if not config().get("share_with_members", True):
        return []
    out: list[dict[str, Any]] = []
    for m in members_now():
        if m["user"] == user:
            continue
        topic = f"owntracks/{m['user']}/iphone"
        out.append({"_type": "card", "name": m["name"], "tid": m["tid"], "topic": topic})
        loc = {"_type": "location", "lat": m["lat"], "lon": m["lng"], "tst": m["updated"], "tid": m["tid"],
               "topic": topic}
        if m["acc_m"] is not None:
            loc["acc"] = m["acc_m"]
        if m["battery"] is not None:
            loc["batt"] = m["battery"]
        out.append(loc)
    return out


def publish() -> None:
    """Refresh the map layer and the MCP view from the database."""
    if not configured():
        return
    now = time.time()
    try:
        current = members_now(now)
        recent = events(now - 7 * 86400)
    except sqlite3.Error as e:
        logger.warning("Family: database read failed: %s", e)
        return
    with _data_lock:
        latest_data["family_members"] = current
        latest_data["family_events"] = recent
    _mark_fresh("family_members", "family_events")


def fetch_family() -> None:
    """Scheduled: keeps ages current and loads the layer after a restart."""
    publish()
