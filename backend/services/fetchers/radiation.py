"""Gamma dose rate stations: Slovakia (SHMÚ), Germany (BfS) and Safecast sensors worldwide.

* SHMÚ: the 30 stations of its radiation monitoring network, hourly averages in
  nSv/h with SHMÚ's own alarm state (shmu.sk, for own use).
* BfS ODL: about 1,700 German stations, hourly values in µSv/h (open data,
  Datenlizenz Deutschland – Namensnennung 2.0).
* Safecast: volunteers' real-time Geiger counters worldwide (CC0); counts per
  minute are converted with the tube's calibration factor, so values are approximate.
* Rosatom ASKRO: about 220 probes around 21 Russian nuclear plants and sites, from
  the public map russianatom.ru (values in hundredths of µSv/h).

Every value is also compared with the station's own usual level (a slow moving
average kept on disk), because natural background differs a lot between places:
rain washing radon out of the air raises it by tens of percent for a few hours,
so only a rise of at least 50 % and 0.05 µSv/h counts as an anomaly.

EURDEP (5,500 European stations) is not used: its terms forbid reuse without the
data providers' written agreement and the map sits behind a CAPTCHA.
"""

from __future__ import annotations

import html
import json
import logging
import re
import time
from datetime import datetime, timezone
from pathlib import Path
from typing import Any
from zoneinfo import ZoneInfo

from services.fetchers._store import _data_lock, _mark_fresh, latest_data
from services.network_utils import fetch_with_curl

logger = logging.getLogger(__name__)

SHMU_URL = "https://www.shmu.sk/popups/meteo/radiacia_get_stations_geojson.php"
SHMU_TABLE_URL = "https://www.shmu.sk/sk/?page=1894"
BFS_URL = (
    "https://www.imis.bfs.de/ogc/opendata/ows?service=WFS&version=1.1.0&request=GetFeature"
    "&typeName=opendata:odlinfo_odl_1h_latest&outputFormat=application/json"
)
SAFECAST_URL = "https://tt.safecast.org/devices"
ROSATOM_URL = "https://www.russianatom.ru/data_source/last_indications.php"

# Counts per minute for 1 µSv/h (Safecast's calibration for its tubes).
CPM_PER_USVH = {"lnd_7318u": 334.0, "lnd_7318c": 334.0, "lnd_7128ec": 108.0, "lnd_712u": 108.0, "lnd_78017": 334.0}
SAFECAST_MAX_AGE_S = 24 * 3600
ROSATOM_MAX_AGE_S = 24 * 3600
_BASELINE_FILE = Path(__file__).resolve().parents[2] / "data" / "radiation_baseline.json"
_ALPHA = 0.05  # moving average weight of a new hourly value
_MIN_SAMPLES = 12  # before this many values a station has no usual level yet

_baseline: dict[str, list[float]] = {}  # id -> [usual µSv/h, samples, last measured_at epoch]
_baseline_loaded = False


def level(usv_h: float | None) -> str:
    """Absolute class; outdoor background is roughly 0.05-0.3 µSv/h."""
    if usv_h is None:
        return "unknown"
    if usv_h >= 10:
        return "very_high"
    if usv_h >= 1:
        return "high"
    if usv_h >= 0.3:
        return "elevated"
    return "normal"


def _epoch(text: str | None) -> float | None:
    if not text:
        return None
    try:
        return datetime.fromisoformat(text.replace("Z", "+00:00")).timestamp()
    except ValueError:
        return None


def _iso(epoch: float | None) -> str | None:
    return datetime.fromtimestamp(epoch, timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ") if epoch else None


# --------------------------------------------------------------------------- parsers


def parse_shmu(geojson: Any, table_html: str = "") -> list[dict[str, Any]]:
    """SHMÚ stations; the measurement time comes from the public table (the GeoJSON has none)."""
    times: dict[str, float] = {}
    for sid, stamp in re.findall(
        r"station_id=(\d+)\">[^<]*</a></td><td[^>]*>(\d{2}\.\d{2}\.\d{4} \d{2}:\d{2})</td>", table_html or ""
    ):
        try:
            local = datetime.strptime(stamp, "%d.%m.%Y %H:%M")
            times[sid] = local.replace(tzinfo=ZoneInfo("Europe/Bratislava")).timestamp()
        except ValueError:
            pass
    feats = geojson.get("features") if isinstance(geojson, dict) else geojson
    out = []
    for f in feats or []:
        props = f.get("properties") or {}
        coords = (f.get("geometry") or {}).get("coordinates") or []
        value = props.get("value")
        if len(coords) < 2 or value is None:
            continue
        sid = str(f.get("id") or props.get("id") or "")
        usv = round(float(value) / 1000, 4)
        out.append({
            "id": f"shmu-{sid}",
            "network": "SHMÚ",
            "name": html.unescape(str(props.get("name") or sid)),
            "country": "SK",
            "lat": round(float(coords[1]), 5),
            "lng": round(float(coords[0]), 5),
            "usv_h": usv,
            "measured_at": _iso(times.get(sid)),
            "alarm": props.get("prop_state") == "alarm",
            "sensor": "SHMÚ gamma probe, 1-hour average",
            "url": f"https://www.shmu.sk/sk/?page=1894&station_id={sid}",
        })
    return out


def parse_bfs(geojson: dict[str, Any]) -> list[dict[str, Any]]:
    out = []
    for f in geojson.get("features") or []:
        p = f.get("properties") or {}
        coords = (f.get("geometry") or {}).get("coordinates") or []
        if len(coords) < 2 or p.get("value") is None or p.get("site_status") != 1:
            continue  # out of service or in test
        kenn = str(p.get("kenn") or p.get("id") or "")
        out.append({
            "id": f"bfs-{kenn}",
            "network": "BfS ODL",
            "name": str(p.get("name") or kenn),
            "country": "DE",
            "lat": round(float(coords[1]), 5),
            "lng": round(float(coords[0]), 5),
            "usv_h": round(float(p["value"]), 4),
            "measured_at": p.get("end_measure"),
            "alarm": False,
            "sensor": f"BfS probe, 1-hour average, {p.get('height_above_sea')} m a.s.l." if p.get("height_above_sea") else "BfS probe, 1-hour average",
            "url": f"https://odlinfo.bfs.de/ODL/EN/topics/location-of-measuring-stations/map/map_node.html?kennz={kenn}",
        })
    return out


def parse_safecast(devices: list[dict[str, Any]], now: float | None = None) -> list[dict[str, Any]]:
    now = time.time() if now is None else now
    out = []
    for d in devices or []:
        when = _epoch(d.get("when_captured"))
        lat, lng = d.get("loc_lat"), d.get("loc_lon")
        if when is None or now - when > SAFECAST_MAX_AGE_S or lat is None or lng is None:
            continue
        tube = next((k for k in CPM_PER_USVH if isinstance(d.get(k), (int, float))), None)
        if tube is None:
            continue  # air quality sensor without a Geiger tube
        cpm = float(d[tube])
        if cpm <= 0:
            continue
        name = d.get("loc_name") or d.get("device_sn") or str(d.get("device"))
        out.append({
            "id": f"safecast-{d.get('device_urn') or d.get('device')}",
            "network": "Safecast",
            "name": str(name),
            "country": (d.get("loc_country") or "").upper()[:2],
            "lat": round(float(lat), 5),
            "lng": round(float(lng), 5),
            "usv_h": round(cpm / CPM_PER_USVH[tube], 4),
            "measured_at": _iso(when),
            "alarm": False,
            "sensor": f"volunteer Geiger counter ({tube.replace('lnd_', 'LND ')}, {round(cpm)} CPM), approximate",
            "url": d.get("dev_dashboard") or "https://map.safecast.org/",
        })
    return out


def parse_rosatom(xml_text: str, now: float | None = None) -> list[dict[str, Any]]:
    """Rosatom's ASKRO probes; ``value`` is in hundredths of µSv/h, ``time`` epoch seconds,
    probes in service mode (no value) and readings older than a day are dropped."""
    import defusedxml.ElementTree as ET

    now = time.time() if now is None else now
    root = ET.fromstring(xml_text)
    sites = {t.get("index"): t.get("name") or "" for t in root.iter("territory")}
    out = []
    for el in root.iter("sensor"):
        a = el.attrib
        try:
            value, when = float(a["value"]), float(a["time"])
            lat, lng = float(a["lat"]), float(a["lng"])
        except (KeyError, ValueError):
            continue
        if now - when > ROSATOM_MAX_AGE_S:
            continue
        site = sites.get(a.get("terrId"), "")
        name = a.get("name") or a.get("id") or ""
        out.append({
            "id": f"rosatom-{a.get('id')}",
            "network": "Rosatom ASKRO",
            "name": f"{name} ({site})" if site else name,
            "country": "RU",
            "lat": round(lat, 5),
            "lng": round(lng, 5),
            "usv_h": round(value / 100, 4),
            "measured_at": _iso(when),
            "alarm": False,
            "sensor": f"Rosatom ASKRO probe near {site}" if site else "Rosatom ASKRO probe",
            "url": "https://www.russianatom.ru/",
        })
    return out


# --------------------------------------------------------------------------- anomaly detection


def _load_baseline() -> None:
    global _baseline_loaded
    if _baseline_loaded:
        return
    _baseline_loaded = True
    try:
        data = json.loads(_BASELINE_FILE.read_text(encoding="utf-8"))
        if isinstance(data, dict):
            _baseline.update({k: v for k, v in data.items() if isinstance(v, list) and len(v) == 3})
    except (OSError, ValueError):
        pass


def _save_baseline() -> None:
    try:
        _BASELINE_FILE.parent.mkdir(parents=True, exist_ok=True)
        _BASELINE_FILE.write_text(json.dumps(_baseline), encoding="utf-8")
    except OSError as e:
        logger.warning("Radiation: could not save baselines: %s", e)


def is_anomaly(value: float, usual: float) -> bool:
    return value >= usual * 1.5 and value - usual >= 0.05


def annotate(stations: list[dict[str, Any]]) -> None:
    """Adds level, usual_usv_h, ratio and anomaly; learns each station's usual level
    from new measurements only, and not from anomalous ones."""
    for s in stations:
        v = s["usv_h"]
        s["level"] = level(v)
        rec = _baseline.get(s["id"])
        when = _epoch(s.get("measured_at")) or 0.0
        usual = rec[0] if rec and rec[1] >= _MIN_SAMPLES else None
        anomaly = usual is not None and is_anomaly(v, usual)
        s["usual_usv_h"] = round(usual, 4) if usual is not None else None
        s["ratio"] = round(v / usual, 2) if usual else None
        s["anomaly"] = anomaly or bool(s.get("alarm"))
        if rec is None:
            _baseline[s["id"]] = [v, 1, when]
        elif when > rec[2] and not anomaly:
            rec[0] = rec[0] + _ALPHA * (v - rec[0]) if rec[1] >= 3 else (rec[0] * rec[1] + v) / (rec[1] + 1)
            rec[1] += 1
            rec[2] = when


# --------------------------------------------------------------------------- fetch


def _get_json(url: str, label: str) -> Any:
    from services.network_utils import outbound_user_agent

    resp = fetch_with_curl(url, timeout=60, headers={"User-Agent": outbound_user_agent(label), "Accept": "application/json"})
    if resp.status_code != 200:
        raise ConnectionError(f"HTTP {resp.status_code}")
    return resp.json()


def _get_text(url: str, label: str) -> str:
    from services.network_utils import outbound_user_agent

    resp = fetch_with_curl(url, timeout=60, headers={"User-Agent": outbound_user_agent(label)})
    if resp.status_code != 200:
        raise ConnectionError(f"HTTP {resp.status_code}")
    return resp.text


def _shmu_table() -> str:
    """The public table only adds measurement times; without it the values still count."""
    try:
        return _get_text(SHMU_TABLE_URL, "radiation-shmu")
    except Exception as e:  # noqa: BLE001
        logger.info("Radiation: SHMÚ table unavailable: %s", e)
        return ""


def fetch_radiation() -> None:
    """Every 30 minutes, also without a browser (the MCP reads the layer)."""
    _load_baseline()
    with _data_lock:
        previous = list(latest_data.get("radiation") or [])
    stations: list[dict[str, Any]] = []
    for network, load in (
        ("SHMÚ", lambda: parse_shmu(_get_json(SHMU_URL, "radiation-shmu"), _shmu_table())),
        ("BfS ODL", lambda: parse_bfs(_get_json(BFS_URL, "radiation-bfs"))),
        ("Safecast", lambda: parse_safecast(_get_json(SAFECAST_URL, "radiation-safecast"))),
        ("Rosatom ASKRO", lambda: parse_rosatom(_get_text(ROSATOM_URL, "radiation-rosatom"))),
    ):
        try:
            got = load()
            if not got:
                raise ValueError("no stations in the answer")
            stations.extend(got)
        except Exception as e:  # noqa: BLE001 — keep the other networks and this one's last values
            logger.warning("Radiation: %s failed: %s", network, e)
            stations.extend(s for s in previous if s.get("network") == network)
    if not stations:
        return
    annotate(stations)
    _save_baseline()
    with _data_lock:
        latest_data["radiation"] = stations
    _mark_fresh("radiation")
    counts: dict[str, int] = {}
    for s in stations:
        counts[s["network"]] = counts.get(s["network"], 0) + 1
    logger.info("Radiation: %s stations %s, %s anomalies", len(stations), counts, sum(1 for s in stations if s["anomaly"]))
