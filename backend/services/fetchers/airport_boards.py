"""Airport departure and arrival boards with delays, from AeroDataBox (RapidAPI).

Fetched only on request (the map's airport popup and the MCP ``airport_board``
tool both come here) and cached per airport for 15 minutes: the free Basic plan
has 400 API units a month and one board costs 2. Attribution to AeroDataBox is
required wherever the data is shown.
"""

from __future__ import annotations

import logging
import os
import re
import threading
import time
from datetime import datetime
from typing import Any
from zoneinfo import ZoneInfo

import requests

logger = logging.getLogger(__name__)

URL = "https://aerodatabox.p.rapidapi.com/flights/airports/icao/{icao}"
TTL_S = 15 * 60
TZ = ZoneInfo("Europe/Bratislava")
ICAO_RE = re.compile(r"^[A-Z0-9]{4}$")
SOURCE = "AeroDataBox (aerodatabox.com)"

_cache: dict[str, tuple[float, dict[str, Any]]] = {}
_locks: dict[str, threading.Lock] = {}
_locks_guard = threading.Lock()


class BoardError(Exception):
    """A board could not be fetched; the message is safe to show."""


def _key() -> str:
    return os.environ.get("AERODATABOX_RAPIDAPI_KEY", "").strip()


def configured() -> bool:
    return bool(_key())


def _raw(icao: str) -> dict[str, Any]:
    """The airport's flights from 90 minutes ago to 10.5 hours ahead, cached."""
    with _locks_guard:
        lock = _locks.setdefault(icao, threading.Lock())
    with lock:
        hit = _cache.get(icao)
        if hit and time.time() - hit[0] < TTL_S:
            return hit[1]
        try:
            resp = requests.get(
                URL.format(icao=icao),
                params={
                    "offsetMinutes": -90, "durationMinutes": 720, "withLeg": "true", "direction": "Both",
                    "withCancelled": "true", "withCodeshared": "false", "withCargo": "false",
                    "withPrivate": "true", "withLocation": "false",
                },
                headers={"X-RapidAPI-Key": _key(), "X-RapidAPI-Host": "aerodatabox.p.rapidapi.com"},
                timeout=30,
            )
        except requests.RequestException as e:
            raise BoardError("AeroDataBox is not reachable") from e
        if resp.status_code == 204:
            data: dict[str, Any] = {}
        elif resp.status_code == 429:
            raise BoardError("AeroDataBox monthly quota or rate limit reached")
        elif resp.status_code in (400, 404):
            data = {}
        elif resp.status_code != 200:
            logger.warning("AeroDataBox %s: HTTP %s", icao, resp.status_code)
            raise BoardError(f"AeroDataBox returned HTTP {resp.status_code}")
        else:
            data = resp.json()
        _cache[icao] = (time.time(), data)
        return data


def _utc(movement: dict[str, Any], key: str) -> datetime | None:
    raw = ((movement.get(key) or {}).get("utc") or "").strip()
    if not raw:
        return None
    try:
        return datetime.fromisoformat(raw.replace("Z", "+00:00"))
    except ValueError:
        return None


def row(flight: dict[str, Any], direction: str) -> dict[str, Any]:
    """One board line: the other airport, scheduled and expected local times and the delay."""
    here = flight.get("departure" if direction == "departures" else "arrival") or {}
    there = flight.get("arrival" if direction == "departures" else "departure") or {}
    other = there.get("airport") or {}
    scheduled = _utc(here, "scheduledTime")
    expected = _utc(here, "runwayTime") or _utc(here, "revisedTime")
    delay = round((expected - scheduled).total_seconds() / 60) if scheduled and expected else None
    aircraft = flight.get("aircraft") or {}
    return {
        "flight": flight.get("number"),
        "airline": (flight.get("airline") or {}).get("name"),
        "place": other.get("name") or other.get("municipalityName"),
        "airport_code": other.get("iata") or other.get("icao"),
        "scheduled": scheduled.astimezone(TZ).strftime("%H:%M") if scheduled else None,
        "expected": expected.astimezone(TZ).strftime("%H:%M") if expected else None,
        "delay_min": delay,
        "status": flight.get("status"),
        "terminal": here.get("terminal"),
        "gate": here.get("gate"),
        "aircraft": aircraft.get("model"),
        "registration": aircraft.get("reg"),
        "ts": int(scheduled.timestamp()) if scheduled else 0,
    }


def board(icao: str, hours_ahead: float = 4, now: float | None = None) -> dict[str, Any]:
    """Departures and arrivals with a delay summary for each."""
    icao = (icao or "").strip().upper()
    if not ICAO_RE.match(icao):
        raise BoardError("invalid ICAO code")
    if not configured():
        raise BoardError("airport boards are not configured")
    data = _raw(icao)
    now = time.time() if now is None else now
    until = now + max(0.5, min(10.0, float(hours_ahead))) * 3600
    out: dict[str, Any] = {"icao": icao, "fetched_at": int(_cache[icao][0]), "source": SOURCE}
    for d in ("departures", "arrivals"):
        rows = sorted((row(f, d) for f in data.get(d) or []), key=lambda r: r["ts"])
        rows = [r for r in rows if r["ts"] <= until]
        recent = [r["delay_min"] for r in rows if r["delay_min"] is not None and r["ts"] <= now + 3600]
        out[d] = rows
        out[f"{d}_summary"] = {
            "flights": len(rows),
            "canceled": sum(1 for r in rows if str(r["status"] or "").lower().startswith("cancel")),
            "late_15_plus": sum(1 for x in recent if x >= 15),
            "avg_delay_min_now": round(sum(recent) / len(recent)) if recent else None,
        }
    return out
