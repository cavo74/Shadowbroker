"""ShadowBroker MCP server (self-host).

A remote MCP server (Streamable HTTP) that lets Claude (claude.ai, Claude
Desktop, the mobile apps and Claude Code) query this ShadowBroker install:
"find the nearest aircraft over Nitra", "which ships are near Split", "what is
the ISS doing", and so on.

* Read-only. Each tool maps to one read command of the backend's OpenClaw agent
  channel (POST /api/ai/channel/command), signed with the OpenClaw HMAC secret
  that the backend keeps in its data volume.
* OAuth 2.1 for the MCP clients, as claude.ai requires. Approval happens on
  /mcp-consent, which the reverse proxy puts behind the same tinyauth login as
  the dashboard, so this service handles no passwords. The proxy also injects a
  gate header on that route only; the consent handler refuses requests without
  it.
"""
from __future__ import annotations

import asyncio
import hashlib
import hmac
import html
import json
import logging
import math
import os
import re
import secrets
import threading
import time
from pathlib import Path
from typing import Any, Literal
from urllib.parse import urlsplit

import httpx2 as httpx
from datetime import datetime, timedelta, timezone
from zoneinfo import ZoneInfo
import uvicorn
from pydantic import AnyUrl
from starlette.requests import Request
from starlette.responses import HTMLResponse, JSONResponse, RedirectResponse, Response

from mcp.server.auth.provider import (
    AccessToken,
    AuthorizationCode,
    AuthorizationParams,
    RefreshToken,
    RegistrationError,
    TokenError,
    construct_redirect_uri,
)
from mcp.server.auth.settings import AuthSettings, ClientRegistrationOptions, RevocationOptions
from mcp.server.mcpserver import MCPServer
from mcp.server.transport_security import TransportSecuritySettings
from mcp.shared.auth import OAuthClientInformationFull, OAuthToken
from mcp.types import ToolAnnotations

log = logging.getLogger("shadowbroker-mcp")

PUBLIC_URL = os.environ["MCP_PUBLIC_URL"].rstrip("/")  # e.g. https://shadowbroker.example.org
BACKEND_URL = os.environ.get("SB_BACKEND_URL", "http://backend:8000").rstrip("/")
OPENCLAW_ENV_FILE = Path(os.environ.get("OPENCLAW_ENV_FILE", "/sbdata/openclaw.env"))
STATE_FILE = Path(os.environ.get("MCP_STATE_FILE", "/state/oauth.json"))
CONSENT_GATE = os.environ["MCP_CONSENT_GATE"]  # injected by the proxy on /mcp-consent only
RESOURCE_URL = f"{PUBLIC_URL}/mcp"
SCOPE = "shadowbroker.read"

ACCESS_TTL = 8 * 3600
REFRESH_TTL = 90 * 86400
CODE_TTL = 300
PENDING_TTL = 600

# Only the OAuth callbacks of Claude and ChatGPT and loopback redirects (Claude Code, Codex) may register.
ALLOWED_REDIRECT_PREFIXES = (
    "https://claude.ai/api/mcp/auth_callback",
    "https://claude.com/api/mcp/auth_callback",
    "https://chatgpt.com/connector_platform_oauth_redirect",
)
# ChatGPT connectors call back to a per-connector path: https://chatgpt.com/connector/oauth/<id>
CHATGPT_CONNECTOR_CALLBACK = re.compile(r"https://chatgpt\.com/connector/oauth/[A-Za-z0-9_-]{1,64}")
LOOPBACK_HOSTS = {"localhost", "127.0.0.1", "[::1]", "::1"}


def redirect_allowed(uri: str) -> bool:
    if any(uri == p or uri.startswith(p + "?") for p in ALLOWED_REDIRECT_PREFIXES):
        return True
    if CHATGPT_CONNECTOR_CALLBACK.fullmatch(uri):
        return True
    parts = urlsplit(uri)
    return parts.scheme == "http" and (parts.hostname or "") in LOOPBACK_HOSTS


# --------------------------------------------------------------------------- OAuth


class Store:
    """OAuth clients and tokens, persisted to a JSON file so restarts keep connectors working."""

    def __init__(self, path: Path):
        self.path = path
        self.lock = threading.Lock()
        self.data: dict[str, dict[str, Any]] = {"clients": {}, "codes": {}, "access": {}, "refresh": {}, "pending": {}}
        try:
            loaded = json.loads(path.read_text())
            for key in self.data:
                self.data[key].update(loaded.get(key, {}))
        except FileNotFoundError:
            pass
        except Exception:  # corrupt file: start clean rather than crash
            log.exception("could not read %s", path)

    def save(self) -> None:
        now = time.time()
        for bucket in ("codes", "access", "refresh", "pending"):
            self.data[bucket] = {
                k: v for k, v in self.data[bucket].items() if not v.get("expires_at") or v["expires_at"] > now
            }
        self.path.parent.mkdir(parents=True, exist_ok=True)
        tmp = self.path.with_suffix(".tmp")
        tmp.write_text(json.dumps(self.data))
        os.chmod(tmp, 0o600)
        tmp.replace(self.path)


class ShadowBrokerOAuth:
    def __init__(self, store: Store):
        self.store = store

    async def get_client(self, client_id: str) -> OAuthClientInformationFull | None:
        raw = self.store.data["clients"].get(client_id)
        return OAuthClientInformationFull.model_validate(raw) if raw else None

    async def register_client(self, client_info: OAuthClientInformationFull) -> None:
        uris = [str(u) for u in (client_info.redirect_uris or [])]
        if not uris or not all(redirect_allowed(u) for u in uris):
            log.warning("registration refused for %r: redirect_uris %s", client_info.client_name, uris)
            raise RegistrationError(
                "invalid_redirect_uri", "Only Claude and ChatGPT callbacks and loopback redirects are accepted"
            )
        with self.store.lock:
            self.store.data["clients"][client_info.client_id] = client_info.model_dump(mode="json")
            self.store.save()

    async def authorize(self, client: OAuthClientInformationFull, params: AuthorizationParams) -> str:
        request_id = secrets.token_urlsafe(24)
        with self.store.lock:
            self.store.data["pending"][request_id] = {
                "client_id": client.client_id,
                "params": params.model_dump(mode="json"),
                "expires_at": time.time() + PENDING_TTL,
            }
            self.store.save()
        return f"{PUBLIC_URL}/mcp-consent?req={request_id}"

    def issue_code(self, request_id: str) -> str:
        with self.store.lock:
            pending = self.store.data["pending"].pop(request_id, None)
            if not pending or pending["expires_at"] < time.time():
                raise KeyError(request_id)
            params = AuthorizationParams.model_validate(pending["params"])
            code = secrets.token_urlsafe(32)
            self.store.data["codes"][code] = AuthorizationCode(
                code=code,
                scopes=[SCOPE],
                expires_at=time.time() + CODE_TTL,
                client_id=pending["client_id"],
                code_challenge=params.code_challenge,
                redirect_uri=params.redirect_uri,
                redirect_uri_provided_explicitly=params.redirect_uri_provided_explicitly,
                resource=RESOURCE_URL,
                subject="operator",
            ).model_dump(mode="json")
            self.store.save()
        return construct_redirect_uri(str(params.redirect_uri), code=code, state=params.state)

    def deny(self, request_id: str) -> str | None:
        with self.store.lock:
            pending = self.store.data["pending"].pop(request_id, None)
            self.store.save()
        if not pending:
            return None
        params = AuthorizationParams.model_validate(pending["params"])
        return construct_redirect_uri(str(params.redirect_uri), error="access_denied", state=params.state)

    async def load_authorization_code(self, client: OAuthClientInformationFull, authorization_code: str) -> AuthorizationCode | None:
        raw = self.store.data["codes"].get(authorization_code)
        if not raw or raw["client_id"] != client.client_id or raw["expires_at"] < time.time():
            return None
        return AuthorizationCode.model_validate(raw)

    def _issue_tokens(self, client_id: str) -> OAuthToken:
        access = secrets.token_urlsafe(32)
        refresh = secrets.token_urlsafe(32)
        now = int(time.time())
        common = {"client_id": client_id, "scopes": [SCOPE], "resource": RESOURCE_URL, "subject": "operator"}
        self.store.data["access"][access] = {**common, "token": access, "expires_at": now + ACCESS_TTL}
        self.store.data["refresh"][refresh] = {**common, "token": refresh, "expires_at": now + REFRESH_TTL}
        self.store.save()
        return OAuthToken(access_token=access, expires_in=ACCESS_TTL, scope=SCOPE, refresh_token=refresh)

    async def exchange_authorization_code(self, client: OAuthClientInformationFull, authorization_code: AuthorizationCode) -> OAuthToken:
        with self.store.lock:
            if self.store.data["codes"].pop(authorization_code.code, None) is None:
                raise TokenError("invalid_grant", "authorization code already used")
            return self._issue_tokens(client.client_id)

    async def load_refresh_token(self, client: OAuthClientInformationFull, refresh_token: str) -> RefreshToken | None:
        raw = self.store.data["refresh"].get(refresh_token)
        if not raw or raw["client_id"] != client.client_id or raw["expires_at"] < time.time():
            return None
        return RefreshToken.model_validate(raw)

    async def exchange_refresh_token(self, client: OAuthClientInformationFull, refresh_token: RefreshToken, scopes: list[str]) -> OAuthToken:
        with self.store.lock:
            if self.store.data["refresh"].pop(refresh_token.token, None) is None:
                raise TokenError("invalid_grant", "refresh token already used")
            return self._issue_tokens(client.client_id)

    async def load_access_token(self, token: str) -> AccessToken | None:
        raw = self.store.data["access"].get(token)
        if not raw or raw["expires_at"] < time.time():
            return None
        return AccessToken.model_validate(raw)

    async def revoke_token(self, token: AccessToken | RefreshToken) -> None:
        with self.store.lock:
            self.store.data["access"].pop(token.token, None)
            self.store.data["refresh"].pop(token.token, None)
            self.store.save()


store = Store(STATE_FILE)
oauth = ShadowBrokerOAuth(store)

server = MCPServer(
    name="ShadowBroker",
    instructions=(
        "Read-only access to a live ShadowBroker OSINT map: aircraft (ADS-B), ships (AIS), satellites, "
        "drones, earthquakes, news and Telegram OSINT. Coordinates are WGS84 decimal degrees; resolve "
        "place names to coordinates yourself (for example Nitra is about 48.31 N, 18.09 E) and call "
        "`nearby`. Use `search_aircraft` / `search_ships` for a known callsign, registration, MMSI or "
        "name, `entity_details` for one object's full profile and recent track, `road_conditions` "
        "for Slovak road closures, roadworks and conditions around a place or along a trip, `airports` "
        "to find airports and airfields, `airport_traffic` for aircraft landing at, taking off from "
        "or flying low around an airport, `train_departures` / `train_connections` for train "
        "timetables and journeys in Slovakia and across Europe, and `bus_departures` for coaches and "
        "long-distance buses (set include_buses=true on train_connections for mixed journeys), "
        "`fuel_stations` for petrol stations and EV chargers in Slovakia (filter by fuel or connector), "
        "`parcel_lockers` for parcel lockers (Packeta Z-BOX, SPS balíkovo, GLS, AlzaBox, BalíkoBOX, DPD) near a point, "
        "`road_stops` for rest areas, public toilets, truck parking and motorway emergency bays "
        "and `weather` for current conditions and the forecast anywhere, `my_car` for where the "
        "owner's own car is and its state (Pandora alarm, read-only), and `watch_charger` to push "
        "a phone notification (ntfy) when a busy EV charger frees up (`charger_watches` lists them, "
        "`cancel_charger_watch` stops them), `car_alerts` / `set_car_alert` for the car's phone "
        "notifications (moving without the owner, alarm, left unlocked, weak 12 V battery, charging, offline)."
    ),
    auth_server_provider=oauth,
    auth=AuthSettings(
        issuer_url=AnyUrl(PUBLIC_URL),
        resource_server_url=AnyUrl(RESOURCE_URL),
        validate_token_resource=True,
        required_scopes=[SCOPE],
        client_registration_options=ClientRegistrationOptions(enabled=True, valid_scopes=[SCOPE], default_scopes=[SCOPE]),
        revocation_options=RevocationOptions(enabled=True),
    ),
)

# --------------------------------------------------------------------------- consent page

PAGE = """<!doctype html><html lang="sk"><head><meta charset="utf-8">
<meta name="viewport" content="width=device-width,initial-scale=1"><title>ShadowBroker MCP</title>
<style>body{{font-family:system-ui,sans-serif;background:#0b1220;color:#d7e3f4;display:grid;place-items:center;min-height:100vh;margin:0;padding:16px}}
.card{{max-width:440px;background:#111b2e;border:1px solid #23395d;border-radius:12px;padding:24px}}
h1{{font-size:18px;margin:0 0 12px}}p{{line-height:1.5;margin:8px 0}}code{{color:#7dd3fc}}
.row{{display:flex;gap:8px;margin-top:20px}}button{{flex:1;padding:10px;border-radius:8px;border:1px solid #2b4a75;font-size:15px;cursor:pointer}}
.ok{{background:#0e7490;color:#fff;border-color:#0e7490}}.no{{background:transparent;color:#d7e3f4}}</style></head>
<body><div class="card">{body}</div></body></html>"""


def consent_gate_ok(request: Request) -> bool:
    return hmac.compare_digest(request.headers.get("x-sb-consent-gate", ""), CONSENT_GATE)


@server.custom_route("/mcp-consent", methods=["GET", "POST"])
async def consent(request: Request) -> Response:
    if not consent_gate_ok(request):
        return Response("Forbidden", status_code=403)
    if request.method == "GET":
        request_id = request.query_params.get("req", "")
        pending = store.data["pending"].get(request_id)
        if not pending or pending["expires_at"] < time.time():
            return HTMLResponse(PAGE.format(body="<h1>Žiadosť vypršala</h1><p>Spustite pripojenie v Claude znova.</p>"), status_code=400)
        client = store.data["clients"].get(pending["client_id"], {})
        name = html.escape(str(client.get("client_name") or pending["client_id"]))
        target = html.escape(urlsplit(pending["params"]["redirect_uri"]).netloc)
        body = (
            "<h1>Pripojiť ShadowBroker k Claude?</h1>"
            f"<p>Aplikácia <b>{name}</b> žiada prístup na <b>čítanie</b> dát ShadowBrokera "
            "(lietadlá, lode, satelity, správy). Nemôže nič meniť.</p>"
            f"<p>Po schválení sa vrátite na <code>{target}</code>.</p>"
            '<form method="post"><input type="hidden" name="req" value="'
            + html.escape(request_id)
            + '"><div class="row"><button class="no" name="action" value="deny">Zamietnuť</button>'
            '<button class="ok" name="action" value="allow">Povoliť</button></div></form>'
        )
        return HTMLResponse(PAGE.format(body=body), headers={"Cache-Control": "no-store", "X-Frame-Options": "DENY"})

    # POST: only from our own page.
    origin = request.headers.get("origin") or request.headers.get("referer") or ""
    if not origin.startswith(PUBLIC_URL):
        return Response("Forbidden", status_code=403)
    form = await request.form()
    request_id = str(form.get("req", ""))
    if form.get("action") != "allow":
        target = oauth.deny(request_id)
        return RedirectResponse(target, status_code=302) if target else HTMLResponse(PAGE.format(body="<h1>Zamietnuté</h1>"))
    try:
        return RedirectResponse(oauth.issue_code(request_id), status_code=302)
    except KeyError:
        return HTMLResponse(PAGE.format(body="<h1>Žiadosť vypršala</h1><p>Spustite pripojenie v Claude znova.</p>"), status_code=400)


@server.custom_route("/mcp-health", methods=["GET"])
async def health(request: Request) -> Response:
    return JSONResponse({"ok": True})


# --------------------------------------------------------------------------- backend


def hmac_secret() -> str:
    for line in OPENCLAW_ENV_FILE.read_text().splitlines():
        if line.startswith("OPENCLAW_HMAC_SECRET="):
            return line.split("=", 1)[1].strip().strip('"').strip("'")
    raise RuntimeError("OPENCLAW_HMAC_SECRET not found")


http = httpx.AsyncClient(timeout=30)


async def sb_command(cmd: str, args: dict[str, Any]) -> Any:
    path = "/api/ai/channel/command"
    body = json.dumps({"cmd": cmd, "args": args}, separators=(",", ":"), sort_keys=True).encode()
    ts = str(int(time.time()))
    nonce = secrets.token_hex(16)
    message = f"POST|{path}|{ts}|{nonce}|{hashlib.sha256(body).hexdigest()}"
    signature = hmac.new(hmac_secret().encode(), message.encode(), hashlib.sha256).hexdigest()
    resp = await http.post(
        BACKEND_URL + path,
        content=body,
        headers={
            "Content-Type": "application/json",
            "X-SB-Timestamp": ts,
            "X-SB-Nonce": nonce,
            "X-SB-Signature": signature,
            "User-Agent": "shadowbroker-mcp/1",
        },
    )
    if resp.status_code != 200:
        raise RuntimeError(f"ShadowBroker returned {resp.status_code}: {resp.text[:200]}")
    payload = resp.json()
    # The channel answers {"ok", "command_id", "status", "result": {"ok", "data"}}.
    result = payload.get("result", payload)
    if not payload.get("ok", True) or not result.get("ok", True):
        raise RuntimeError(str(result.get("detail") or payload.get("detail") or "command failed"))
    return result.get("data", result)


# ShadowBroker keeps aircraft altitude in metres (the ADS-B feed's feet times
# 0.3048) but labels it "alt_ft" in profiles and trails and "altitude" in search
# results. Give clients both units under explicit names.
ALTITUDE_KEYS = ("alt_ft", "altitude")


def aircraft_altitudes(node: Any) -> Any:
    if isinstance(node, list):
        return [aircraft_altitudes(item) for item in node]
    if not isinstance(node, dict):
        return node
    out: dict[str, Any] = {}
    for key, value in node.items():
        if key in ALTITUDE_KEYS and isinstance(value, (int, float)) and not isinstance(value, bool):
            out["alt_m"] = round(value)
            out["alt_ft"] = round(value / 0.3048)
        else:
            out[key] = aircraft_altitudes(value)
    return out


# --------------------------------------------------------------------------- tools

Kind = Literal[
    "aircraft",
    "commercial_flights",
    "private_flights",
    "private_jets",
    "military_flights",
    "tracked_flights",
    "uavs",
    "ships",
    "fishing",
    "satellites",
    "earthquakes",
    "news",
    "telegram",
    "uap",
]
KIND_TO_TYPES: dict[str, list[str]] = {
    "aircraft": ["commercial", "private", "jets", "military", "tracked"],
    "commercial_flights": ["commercial"],
    "private_flights": ["private"],
    "private_jets": ["jets"],
    "military_flights": ["military"],
    "tracked_flights": ["tracked"],
    "uavs": ["uavs"],
    "ships": ["ships"],
    "fishing": ["fishing"],
    "satellites": ["satellites"],
    "earthquakes": ["earthquakes"],
    "news": ["news"],
    "telegram": ["telegram"],
    "uap": ["uap"],
}
READ_ONLY = ToolAnnotations(readOnlyHint=True, openWorldHint=True)


@server.tool(annotations=READ_ONLY)
async def nearby(
    lat: float,
    lon: float,
    kinds: list[Kind] | None = None,
    radius_km: float = 50,
    limit: int = 10,
) -> dict[str, Any]:
    """Live objects closest to a point, nearest first.

    kinds: what to look for; default ["aircraft"] (all flights). Mix freely, e.g.
    ["ships", "fishing"] or ["satellites"]. Satellites match by ground track.
    radius_km: search radius, 1-5000. limit: max results, 1-50.
    Each result has label (callsign/name), type, id (ICAO24/MMSI/NORAD), lat, lng,
    distance_km and source_layer.
    """
    types = sorted({t for k in (kinds or ["aircraft"]) for t in KIND_TO_TYPES[k]})
    limit = max(1, min(50, int(limit)))
    radius = max(1.0, min(5000.0, float(radius_km)))
    # The backend stops at 100 hits in layer order, not distance order, so when it
    # truncates, shrink the radius until the nearest objects are all inside the answer.
    for _ in range(6):
        data = await sb_command("entities_near", {"lat": lat, "lng": lon, "radius_km": radius, "entity_types": types, "limit": 100})
        if not data.get("truncated") or radius <= 2:
            break
        radius = max(1.0, radius / 2)
    results = sorted(data.get("results", []), key=lambda r: r.get("distance_km", 0))
    return {"center": {"lat": lat, "lon": lon}, "radius_km": radius, "count": len(results), "results": results[:limit]}


@server.tool(annotations=READ_ONLY)
async def search_aircraft(query: str, limit: int = 10) -> dict[str, Any]:
    """Find aircraft by callsign, registration (tail number), ICAO24 hex, owner or operator.

    Altitudes come as alt_m (metres) and alt_ft (feet).
    """
    return aircraft_altitudes(await sb_command("find_flights", {"query": query, "limit": max(1, min(50, int(limit)))}))


@server.tool(annotations=READ_ONLY)
async def search_ships(query: str, limit: int = 10) -> dict[str, Any]:
    """Find ships by name, MMSI or IMO number."""
    return await sb_command("find_ships", {"query": query, "limit": max(1, min(50, int(limit)))})


@server.tool(annotations=READ_ONLY)
async def entity_details(
    query: str,
    entity_type: Literal["", "aircraft", "ship", "satellite"] = "",
) -> dict[str, Any]:
    """Full profile of one aircraft, ship or satellite (identity, owner, position, recent track).

    query: callsign, registration, ICAO24, MMSI, IMO, NORAD id or name.
    Aircraft altitudes come as alt_m (metres) and alt_ft (feet).
    """
    profile = await sb_command("get_entity_profile", {"query": query, "entity_type": entity_type, "max_trail_points": 30})
    if isinstance(profile, dict) and profile.get("entity_kind") == "aircraft":
        profile = aircraft_altitudes(profile)
    return profile


@server.tool(annotations=READ_ONLY)
async def search_news(query: str, limit: int = 10) -> dict[str, Any]:
    """Search current news, GDELT events and Telegram OSINT posts by keyword."""
    return await sb_command("search_news", {"query": query, "limit": max(1, min(50, int(limit)))})


@server.tool(annotations=READ_ONLY)
async def area_brief(lat: float, lon: float, radius_km: float = 50) -> dict[str, Any]:
    """Situation brief for an area: nearby objects plus local news and events."""
    return await sb_command("brief_area", {"lat": lat, "lng": lon, "radius_km": max(1.0, min(5000.0, float(radius_km)))})


RoadKind = Literal["closures_and_works", "conditions", "weather", "speed_cameras", "police"]
ROAD_KIND_TO_RECORD = {
    "closures_and_works": "situation",
    "conditions": "condition",
    "weather": "weather",
    "speed_cameras": "speed_camera",
    "police": "police",
}


def _local_xy(lat: float, lon: float, lat0: float, lon0: float) -> tuple[float, float]:
    """Equirectangular projection in km around (lat0, lon0); fine for national distances."""
    k = 111.32
    return (lon - lon0) * k * math.cos(math.radians(lat0)), (lat - lat0) * k


def route_position(lat: float, lon: float, a: tuple[float, float], b: tuple[float, float]) -> tuple[float, float]:
    """(km along A->B of the closest point, km off the A->B line) for a point."""
    bx, by = _local_xy(b[0], b[1], a[0], a[1])
    px, py = _local_xy(lat, lon, a[0], a[1])
    length2 = bx * bx + by * by
    t = 0.0 if length2 == 0 else max(0.0, min(1.0, (px * bx + py * by) / length2))
    cx, cy = t * bx, t * by
    return t * math.sqrt(length2), math.hypot(px - cx, py - cy)


@server.tool(annotations=READ_ONLY)
async def road_conditions(
    lat: float,
    lon: float,
    to_lat: float | None = None,
    to_lon: float | None = None,
    corridor_km: float = 5,
    radius_km: float = 20,
    kinds: list[RoadKind] | None = None,
    limit: int = 25,
) -> dict[str, Any]:
    """Slovak road situation from the road administration (SSC, zjazdnost.sk): closures,
    roadworks, detours and restrictions, road surface conditions, road weather stations,
    plus fixed speed cameras and police stations from OpenStreetMap. Slovakia only.

    Around a point: give lat/lon and radius_km. Along a trip: give the start as lat/lon and
    the destination as to_lat/to_lon; results within corridor_km of the straight line are
    returned in driving order (km_along). Roads curve, so use 5-10 km for longer trips.
    kinds defaults to ["closures_and_works", "conditions"].
    """
    wanted = {ROAD_KIND_TO_RECORD[k] for k in (kinds or ["closures_and_works", "conditions"])}
    data = await sb_command("get_layer_slice", {"layers": ["sk_roads"]})
    layer = (data.get("layers") or {}).get("sk_roads")
    items = layer if isinstance(layer, list) else (layer or {}).get("items", []) if isinstance(layer, dict) else []
    route = to_lat is not None and to_lon is not None
    corridor = max(0.5, min(50.0, float(corridor_km)))
    radius = max(1.0, min(400.0, float(radius_km)))
    out: list[dict[str, Any]] = []
    for item in items:
        if item.get("kind") not in wanted or item.get("lat") is None or item.get("lng") is None:
            continue
        entry = {
            "kind": item.get("kind"),
            "subtype": item.get("subtype"),
            "title": item.get("title"),
            "description": str(item.get("description") or "")[:600],
            "severity": item.get("severity"),
            "planned": item.get("planned"),
            "lat": item["lat"],
            "lng": item["lng"],
        }
        if route:
            along, off = route_position(item["lat"], item["lng"], (lat, lon), (to_lat, to_lon))
            if off > corridor:
                continue
            entry["km_along"] = round(along, 1)
            entry["km_off_route"] = round(off, 1)
        else:
            x, y = _local_xy(item["lat"], item["lng"], lat, lon)
            distance = math.hypot(x, y)
            if distance > radius:
                continue
            entry["distance_km"] = round(distance, 1)
        out.append(entry)
    out.sort(key=lambda e: e.get("km_along", e.get("distance_km", 0)))
    limit = max(1, min(100, int(limit)))
    return {
        "source": "SSC zjazdnost.sk + OpenStreetMap",
        "mode": "route" if route else "area",
        "count": len(out),
        "truncated": len(out) > limit,
        "results": out[:limit],
    }


# --------------------------------------------------------------------------- airports

AirportSize = Literal["large", "medium", "small"]
FLIGHT_LAYERS = ["commercial_flights", "private_flights", "private_jets", "military_flights", "tracked_flights"]
_AIRFIELD_CACHE: dict[str, Any] = {"at": 0.0, "items": []}
_AIRFIELD_TTL_S = 3600
_SIZE_RANK = {"large": 0, "medium": 1, "small": 2}


def haversine_km(lat1: float, lon1: float, lat2: float, lon2: float) -> float:
    r = 6371.0088
    p1, p2 = math.radians(lat1), math.radians(lat2)
    dp, dl = p2 - p1, math.radians(lon2 - lon1)
    a = math.sin(dp / 2) ** 2 + math.cos(p1) * math.cos(p2) * math.sin(dl / 2) ** 2
    return 2 * r * math.asin(min(1.0, math.sqrt(a)))


def bearing_deg(lat1: float, lon1: float, lat2: float, lon2: float) -> float:
    p1, p2 = math.radians(lat1), math.radians(lat2)
    dl = math.radians(lon2 - lon1)
    x = math.sin(dl) * math.cos(p2)
    y = math.cos(p1) * math.sin(p2) - math.sin(p1) * math.cos(p2) * math.cos(dl)
    return (math.degrees(math.atan2(x, y)) + 360) % 360


async def load_airfields() -> list[dict[str, Any]]:
    """Airfields from the ShadowBroker ``airfields`` layer (OurAirports), cached for an hour."""
    if _AIRFIELD_CACHE["items"] and time.time() - _AIRFIELD_CACHE["at"] < _AIRFIELD_TTL_S:
        return _AIRFIELD_CACHE["items"]
    data = await sb_command("get_layer_slice", {"layers": ["airfields"]})
    items = (data.get("layers") or {}).get("airfields") or []
    if items:
        _AIRFIELD_CACHE.update(at=time.time(), items=items)
    return items


def airfield_summary(apt: dict[str, Any], distance_km: float | None = None) -> dict[str, Any]:
    out = {
        "name": apt.get("name"),
        "icao": apt.get("icao") or apt.get("ident"),
        "iata": apt.get("iata") or None,
        "size": apt.get("size"),
        "municipality": apt.get("municipality"),
        "country": apt.get("country"),
        "lat": apt.get("lat"),
        "lon": apt.get("lng"),
        "elevation_m": apt.get("elevation_m"),
        "scheduled_service": apt.get("scheduled_service"),
        "longest_runway_m": apt.get("runway_length_m"),
        "runway_surface": apt.get("runway_surface") or None,
        "runway_lighted": apt.get("runway_lighted"),
    }
    if distance_km is not None:
        out["distance_km"] = round(distance_km, 1)
    return out


def match_airfields(items: list[dict[str, Any]], query: str) -> list[dict[str, Any]]:
    """Exact ICAO/IATA/ident hits first, then name or town matches, bigger airports first."""
    q = query.strip().lower()
    if not q:
        return []
    exact = [a for a in items if q in {str(a.get(k) or "").lower() for k in ("icao", "iata", "ident")}]
    if exact:
        return sorted(exact, key=lambda a: _SIZE_RANK.get(a.get("size"), 3))
    words = q.split()
    fuzzy = [
        a for a in items
        if all(w in f"{a.get('name', '')} {a.get('municipality', '')}".lower() for w in words)
    ]
    return sorted(fuzzy, key=lambda a: (_SIZE_RANK.get(a.get("size"), 3), str(a.get("name"))))


@server.tool(annotations=READ_ONLY)
async def airports(
    lat: float | None = None,
    lon: float | None = None,
    query: str = "",
    radius_km: float = 50,
    sizes: list[AirportSize] | None = None,
    limit: int = 10,
) -> dict[str, Any]:
    """Find airports and airfields, nearest first, or by name / ICAO / IATA code.

    Give lat+lon for the nearest airfields (e.g. Nitra 48.31, 18.09), or query
    ("LZIB", "BTS", "Piešťany", "Vienna"). sizes: large, medium, small (default all).
    Large and medium airports cover the world; small airfields only Slovakia and
    its neighbourhood. Each result has codes, size, elevation, longest runway and
    distance_km.
    """
    items = await load_airfields()
    if not items:
        return {"count": 0, "results": [], "note": "Airfield data is not loaded yet; try again in a few minutes."}
    wanted = set(sizes or ["large", "medium", "small"])
    limit = max(1, min(50, int(limit)))
    if query.strip():
        found = [a for a in match_airfields(items, query) if a.get("size") in wanted]
        results = []
        for a in found[:limit]:
            dist = haversine_km(lat, lon, a["lat"], a["lng"]) if lat is not None and lon is not None else None
            results.append(airfield_summary(a, dist))
        return {"query": query, "count": len(found), "results": results}
    if lat is None or lon is None:
        raise ValueError("Give lat and lon, or a query.")
    radius = max(1.0, min(2000.0, float(radius_km)))
    near = []
    for a in items:
        if a.get("size") not in wanted:
            continue
        d = haversine_km(lat, lon, a["lat"], a["lng"])
        if d <= radius:
            near.append((d, a))
    near.sort(key=lambda pair: pair[0])
    return {
        "center": {"lat": lat, "lon": lon},
        "radius_km": radius,
        "count": len(near),
        "results": [airfield_summary(a, d) for d, a in near[:limit]],
    }


def _route_code(name: Any) -> str:
    # Route names look like "BTS: M. R. Stefanik Airport".
    text = str(name or "")
    return text.split(":", 1)[0].strip().upper() if ":" in text else ""


@server.tool(annotations=READ_ONLY)
async def airport_traffic(
    airport: str,
    radius_km: float = 25,
    max_altitude_m: float = 3000,
    limit: int = 20,
) -> dict[str, Any]:
    """Aircraft landing at, taking off from or flying low around an airport right now.

    airport: ICAO, IATA or name ("LZIB", "BTS", "Bratislava", "Vienna").
    radius_km: how far from the airport to look (default 25). max_altitude_m: ignore
    aircraft above this height (default 3000 m, i.e. approach and climb-out).
    Each aircraft gets phase: arriving / departing (from the route database when it
    matches this airport), approaching (low and heading to the field), on_ground, or low_nearby.
    """
    items = await load_airfields()
    candidates = match_airfields(items, airport)
    if not candidates:
        return {"airport": airport, "found": False, "note": "No airport matches that name or code."}
    apt = candidates[0]
    codes = {str(apt.get(k) or "").upper() for k in ("iata", "icao", "ident")} - {""}
    radius = max(2.0, min(150.0, float(radius_km)))
    ceiling = max(100.0, float(max_altitude_m))
    data = await sb_command("get_layer_slice", {"layers": FLIGHT_LAYERS})
    layers = data.get("layers") or {}
    seen: dict[str, dict[str, Any]] = {}
    for layer in FLIGHT_LAYERS:
        for f in layers.get(layer) or []:
            lat, lng = f.get("lat"), f.get("lng")
            if not isinstance(lat, (int, float)) or not isinstance(lng, (int, float)):
                continue
            dist = haversine_km(apt["lat"], apt["lng"], lat, lng)
            if dist > radius:
                continue
            alt = f.get("alt")
            alt = float(alt) if isinstance(alt, (int, float)) else None
            if alt is not None and alt > ceiling:
                continue
            speed = f.get("speed_knots")
            origin, dest = _route_code(f.get("origin_name")), _route_code(f.get("dest_name"))
            if dest and dest in codes:
                phase = "arriving"
            elif origin and origin in codes:
                phase = "departing"
            elif (alt is None or alt < 50) and (not isinstance(speed, (int, float)) or speed < 60):
                phase = "on_ground"
            else:
                heading = f.get("heading")
                to_field = bearing_deg(lat, lng, apt["lat"], apt["lng"])
                diff = abs(((heading or 0) - to_field + 180) % 360 - 180) if isinstance(heading, (int, float)) else 180
                phase = "approaching" if diff < 45 else "low_nearby"
            key = str(f.get("icao24") or f.get("callsign") or f"{lat},{lng}")
            seen.setdefault(key, {
                "callsign": (f.get("callsign") or "").strip() or None,
                "icao24": f.get("icao24"),
                "model": f.get("model") or None,
                "category": layer,
                "phase": phase,
                "distance_km": round(dist, 1),
                "alt_m": round(alt) if alt is not None else None,
                "alt_ft": round(alt / 0.3048) if alt is not None else None,
                "speed_knots": speed,
                "heading_deg": f.get("heading"),
                "origin": f.get("origin_name") if f.get("origin_name") not in (None, "", "UNKNOWN") else None,
                "destination": f.get("dest_name") if f.get("dest_name") not in (None, "", "UNKNOWN") else None,
            })
    traffic = sorted(seen.values(), key=lambda t: t["distance_km"])
    return {
        "airport": airfield_summary(apt),
        "radius_km": radius,
        "max_altitude_m": ceiling,
        "count": len(traffic),
        "aircraft": traffic[: max(1, min(50, int(limit)))],
        "note": "Live ADS-B; small aircraft without transponders and aircraft on the ground are often missing.",
    }


# --------------------------------------------------------------------------- airport boards (AeroDataBox)
# Departure/arrival boards with delays. The backend fetches them from AeroDataBox
# (RapidAPI, free plan: 400 units a month, a board costs 2) and caches them for
# 15 minutes, shared with the map's airport popup. Attribution is required.


@server.tool(annotations=READ_ONLY)
async def airport_board(
    airport: str,
    direction: Literal["departures", "arrivals", "both"] = "both",
    hours_ahead: float = 4,
    limit: int = 25,
) -> dict[str, Any]:
    """Departure and arrival boards of an airport with delays (scheduled flights).

    airport: ICAO, IATA or name ("LZIB", "BTS", "Košice", "Vienna"). Covers airports
    with scheduled traffic; small airfields usually have no board. Shows flights from
    90 minutes ago up to ``hours_ahead`` (max 10). Each flight: flight number, airline,
    place (destination or origin), scheduled and expected local time, delay_min
    (positive = late), status (Expected, Departed, Arrived, Delayed, Canceled...),
    terminal, gate, aircraft. Cached for 15 minutes. Data: AeroDataBox (cite it).
    """
    items = await load_airfields()
    candidates = [a for a in match_airfields(items, airport) if str(a.get("icao") or a.get("ident") or "").strip()]
    if not candidates:
        return {"airport": airport, "found": False, "note": "No airport with an ICAO code matches that."}
    apt = candidates[0]
    resp = await http.get(
        f"{BACKEND_URL}/api/airports/board",
        params={"icao": str(apt.get("icao") or apt.get("ident")).upper(), "hours": max(0.5, min(10.0, float(hours_ahead)))},
        timeout=40,
    )
    data = resp.json()
    if resp.status_code != 200:
        return {"airport": airfield_summary(apt), "error": data.get("detail") or f"HTTP {resp.status_code}"}
    out: dict[str, Any] = {"airport": airfield_summary(apt)}
    for d in ("departures", "arrivals"):
        if direction in (d, "both"):
            out[d] = [{k: v for k, v in r.items() if k != "ts"} for r in data.get(d) or []][: max(1, min(60, int(limit)))]
            out[f"{d}_summary"] = data.get(f"{d}_summary")
    out["source"] = data.get("source")
    return out


# --------------------------------------------------------------------------- radiation


@server.tool(annotations=READ_ONLY)
async def radiation(
    lat: float | None = None,
    lon: float | None = None,
    radius_km: float = 100,
    country: str = "",
    network: Literal["", "SHMÚ", "BfS ODL", "Safecast", "Rosatom ASKRO"] = "",
    anomalies_only: bool = False,
    limit: int = 20,
) -> dict[str, Any]:
    """Gamma dose rate (radiation) from monitoring stations: Slovakia (SHMÚ, 30 stations),
    Germany (BfS, about 1,600), Russia (Rosatom ASKRO, about 200 probes around 21 nuclear
    plants and sites, e.g. Balakovo NPP in Saratov oblast, Leningrad, Kursk) and Safecast
    volunteer Geiger counters worldwide (mostly Japan, Ukraine, the Americas; approximate). Values in µSv/h; outdoor background is roughly
    0.05-0.3. level: normal / elevated (>=0.3) / high (>=1) / very_high (>=10). anomaly: the
    value is at least 1.5x and 0.05 µSv/h above the station's own usual level (usual_usv_h),
    or SHMÚ flags an alarm. Rain raises readings for a few hours (radon washout); a single
    Safecast sensor can be faulty, so check neighbours before concluding anything. Official
    warnings come from the national authorities (in Slovakia ÚVZ SR / SHMÚ), not from this tool.

    Near a point: lat/lon with radius_km. Or filter by country ("SK", "DE", "RU", "JP") / network.
    Always returns a summary per network (stations, median, max, anomalies).
    """
    data = await sb_command("get_layer_slice", {"layers": ["radiation"]})
    items = (data.get("layers") or {}).get("radiation") or []
    if not items:
        return {"count": 0, "results": [], "note": "Data is not loaded yet; try again in a few minutes."}
    summary: dict[str, Any] = {}
    for net in sorted({i.get("network") for i in items}):
        vals = sorted(i["usv_h"] for i in items if i.get("network") == net)
        top = max((i for i in items if i.get("network") == net), key=lambda i: i["usv_h"])
        summary[net] = {
            "stations": len(vals), "median_usv_h": vals[len(vals) // 2], "max_usv_h": vals[-1],
            "max_at": f"{top.get('name')} ({top.get('country')})",
            "anomalies": sum(1 for i in items if i.get("network") == net and i.get("anomaly")),
        }
    want = country.strip().upper()[:2]
    near = lat is not None and lon is not None
    radius = max(1.0, min(2000.0, float(radius_km)))
    rows = []
    for it in items:
        if want and it.get("country") != want:
            continue
        if network and it.get("network") != network:
            continue
        if anomalies_only and not it.get("anomaly"):
            continue
        d = haversine_km(lat, lon, it["lat"], it["lng"]) if near else None
        if d is not None and d > radius:
            continue
        rows.append((d, it))
    rows.sort(key=lambda r: (r[0] if r[0] is not None else 0.0) if near else -r[1]["usv_h"])
    results = []
    for d, it in rows[: max(1, min(100, int(limit)))]:
        row = {k: it.get(k) for k in ("name", "network", "country", "usv_h", "level", "anomaly", "usual_usv_h",
                                       "ratio", "measured_at", "sensor", "url")}
        row.update(lat=it["lat"], lon=it["lng"])
        if d is not None:
            row["distance_km"] = round(d, 1)
        results.append(row)
    return {"summary": summary, "count": len(rows), "results": results,
            "order": "nearest first" if near else "highest first",
            "source": "SHMÚ (shmu.sk), BfS ODL (dl-de/by-2-0), Safecast (CC0), Rosatom (russianatom.ru)"}


# --------------------------------------------------------------------------- car trip check


@server.tool(annotations=READ_ONLY)
async def route_check(
    origin: str,
    destination: str,
    depart_at: str = "",
    alternatives: int = 2,
) -> dict[str, Any]:
    """Check a car trip before leaving: routes with live traffic and what is on each one.

    origin / destination: a place or address ("Nitra", "Stephansplatz, Wien", "Hlavná 1, Košice")
    or "lat,lon" (e.g. from my_car or family_locations). depart_at: local ISO time
    ("2026-12-05T07:30") for predicted traffic, empty for now. alternatives: 0-3.
    Each route: via (road numbers in order), countries, distance_km, duration_min,
    extra_vs_fastest_min, traffic_delay_min, usual_min, departure/arrival (local),
    motorway_km, toll_sections (motorway vignettes needed in SK, AT, CZ, HU, SI),
    incidents (TomTom: jams, accidents, roadworks, lane or road closures, with km_along,
    delay_min, description, until; on_route="near" means a short or point incident that may
    be on a crossing road or ramp), slovak_road_reports (road administration closures,
    detours, snow/ice), and links: waze (destination only, Waze picks its own route) and
    google_maps (alternatives pinned with two waypoints). Recommend a route and give the link.
    Data: TomTom, SSC zjazdnost.sk.
    """
    depart = depart_at.strip()
    if depart and depart != "now" and len(depart) <= 19:
        try:
            depart = datetime.fromisoformat(depart).replace(tzinfo=LOCAL_TZ).isoformat(timespec="seconds")
        except ValueError:
            return {"error": "depart_at must look like 2026-12-05T07:30"}
    resp = await http.get(
        f"{BACKEND_URL}/api/trip/check",
        params={"origin": origin, "destination": destination, "depart_at": depart,
                "alternatives": max(0, min(3, int(alternatives)))},
        timeout=90,
    )
    data = resp.json()
    if resp.status_code != 200:
        return {"error": data.get("detail") or f"HTTP {resp.status_code}"}
    for r in data.get("routes") or []:
        r.pop("polyline", None)
        for inc in r.get("incidents") or []:
            inc.pop("lat", None), inc.pop("lon", None)
    return data


# --------------------------------------------------------------------------- trains (Transitous)
# Transitous (transitous.org) is a community-run, MOTIS-based journey planner
# over open timetables from across Europe, including the ŽSR GTFS feed. Free
# for light non-commercial use; keep requests small.
TRANSITOUS_URL = os.environ.get("TRANSITOUS_URL", "https://api.transitous.org/api/v1")
LOCAL_TZ = ZoneInfo("Europe/Bratislava")
RAIL_MODES = {"RAIL", "HIGHSPEED_RAIL", "LONG_DISTANCE", "NIGHT_RAIL", "REGIONAL_RAIL", "REGIONAL_FAST_RAIL", "SUBURBAN", "METRO"}
BUS_MODES = {"BUS", "COACH", "TROLLEYBUS"}
transit_http = httpx.AsyncClient(
    timeout=30, headers={"User-Agent": "shadowbroker-mcp/1 (self-hosted, personal use)"}
)


async def transitous(path: str, params: dict[str, Any]) -> Any:
    resp = await transit_http.get(f"{TRANSITOUS_URL}/{path}", params=params)
    if resp.status_code != 200:
        raise RuntimeError(f"Transitous returned {resp.status_code}: {resp.text[:200]}")
    return resp.json()


def parse_when(when: str) -> datetime | None:
    """'' (now), 'HH:MM' (today, or tomorrow if already past), 'YYYY-MM-DD HH:MM' or ISO 8601; local Slovak time."""
    text = (when or "").strip()
    if not text:
        return None
    now = datetime.now(LOCAL_TZ)
    for fmt in ("%H:%M", "%Y-%m-%d %H:%M", "%Y-%m-%dT%H:%M", "%d.%m.%Y %H:%M"):
        try:
            parsed = datetime.strptime(text, fmt)
        except ValueError:
            continue
        if fmt == "%H:%M":
            out = now.replace(hour=parsed.hour, minute=parsed.minute, second=0, microsecond=0)
            return out + timedelta(days=1) if out < now - timedelta(minutes=30) else out
        return parsed.replace(tzinfo=LOCAL_TZ)
    out = datetime.fromisoformat(text)
    return out if out.tzinfo else out.replace(tzinfo=LOCAL_TZ)


def local_time(iso: str | None, tz: str | None = None) -> str | None:
    """'HH:MM' in the stop's own time zone (with the date when it is not today)."""
    if not iso:
        return None
    zone = ZoneInfo(tz) if tz else LOCAL_TZ
    t = datetime.fromisoformat(iso.replace("Z", "+00:00")).astimezone(zone)
    today = datetime.now(zone).date()
    return t.strftime("%H:%M") if t.date() == today else t.strftime("%Y-%m-%d %H:%M")


def delay_min(scheduled: str | None, actual: str | None) -> int | None:
    if not scheduled or not actual:
        return None
    a = datetime.fromisoformat(actual.replace("Z", "+00:00"))
    s_ = datetime.fromisoformat(scheduled.replace("Z", "+00:00"))
    return round((a - s_).total_seconds() / 60)


async def find_stop(name: str) -> dict[str, Any]:
    hits = await transitous("geocode", {"text": name, "type": "STOP"})
    if not hits:
        raise ValueError(f"No station matches {name!r}.")
    # Prefer an exact name match, otherwise the first (best-ranked) hit.
    exact = [h for h in hits if str(h.get("name", "")).lower() == name.strip().lower()]
    return (exact or hits)[0]


def leg_summary(leg: dict[str, Any]) -> dict[str, Any]:
    frm, to = leg.get("from", {}), leg.get("to", {})
    return {
        "train": leg.get("routeShortName") or leg.get("displayName") or leg.get("mode"),
        "mode": leg.get("mode"),
        "operator": leg.get("agencyName"),
        "direction": leg.get("headsign"),
        "from": frm.get("name"),
        "departure": local_time(frm.get("departure") or leg.get("startTime"), frm.get("tz")),
        "departure_track": frm.get("track") or frm.get("scheduledTrack"),
        "to": to.get("name"),
        "arrival": local_time(to.get("arrival") or leg.get("endTime"), to.get("tz")),
        "arrival_track": to.get("track") or to.get("scheduledTrack"),
        "delay_min": delay_min(leg.get("scheduledStartTime"), leg.get("startTime")) if leg.get("realTime") else None,
    }


async def stop_departures(station: str, when: str, limit: int, modes: set[str] | None) -> dict[str, Any]:
    stop = await find_stop(station)
    limit = max(1, min(40, int(limit)))
    params: dict[str, Any] = {"stopId": stop["id"], "n": limit * (3 if modes else 1)}
    at = parse_when(when)
    if at:
        params["time"] = at.astimezone(timezone.utc).isoformat().replace("+00:00", "Z")
    data = await transitous("stoptimes", params)
    out = []
    for st in data.get("stopTimes", []):
        if modes and st.get("mode") not in modes:
            continue
        place = st.get("place", {})
        out.append({
            "time": local_time(place.get("scheduledDeparture") or place.get("departure"), place.get("tz")),
            "expected": local_time(place.get("departure"), place.get("tz")) if st.get("realTime") else None,
            "delay_min": delay_min(place.get("scheduledDeparture"), place.get("departure")) if st.get("realTime") else None,
            "line": st.get("routeShortName") or st.get("displayName"),
            "mode": st.get("mode"),
            "direction": st.get("headsign"),
            "operator": st.get("agencyName"),
            "track": place.get("track") or place.get("scheduledTrack"),
            "cancelled": bool(place.get("cancelled")),
        })
        if len(out) >= limit:
            break
    return {"station": stop.get("name"), "country": stop.get("country"), "count": len(out), "departures": out,
            "source": "Transitous (open European timetables)"}


@server.tool(annotations=READ_ONLY)
async def bus_departures(station: str, when: str = "", limit: int = 10) -> dict[str, Any]:
    """Bus and coach departures from a bus station or stop (Slovakia and Europe).

    station: e.g. "Nitra, AS", "Bratislava, Mlynské nivy", "Košice, AS", "Wien Erdberg".
    when: "" for now, "HH:MM" or "YYYY-MM-DD HH:MM" (Slovak local time).
    Coverage: long-distance and interregional lines (SAD, ARRIVA, FlixBus, RegioJet...)
    and Bratislava region; many local Slovak regional buses have no open timetable.
    """
    return await stop_departures(station, when, limit, BUS_MODES)


@server.tool(annotations=READ_ONLY)
async def city_stop_departures(
    stop: str,
    town: str = "",
    hours: float = 1.5,
    whole_day: bool = False,
    limit: int = 40,
) -> dict[str, Any]:
    """Timetable departures at a city transport / bus stop from ShadowBroker's own timetables.

    Covers MHD Bratislava (DPB), Prešov (DPMP), Nitra (Transdev) and regional buses
    (IDS BK, ARRIVA, SAD... from the national timetables). stop: stop name as on the
    sign ("CENTRUM, Mlyny", "Hodžovo nám.", "Palárikova"); town narrows it ("Nitra").
    hours: how far ahead (max 24), or whole_day for today's full timetable (past
    departures marked past). Each departure: time, in_min, line, kind (bus/tram/
    trolleybus), headsign, operator. Timetable times only, not live positions. Use
    bus_departures for long-distance coaches outside these feeds.
    """
    found = await http.get(f"{BACKEND_URL}/api/transit/stops/search",
                           params={"q": stop[:80], "town": town[:80], "limit": 5}, timeout=30)
    stops = (found.json().get("stops") or []) if found.status_code == 200 else []
    if not stops:
        return {"stop": stop, "found": False, "note": "No stop with that name" + (f" in {town}" if town else "") + "."}
    s = stops[0]
    window = max(15, min(1440, round(float(hours) * 60)))
    resp = await http.get(
        f"{BACKEND_URL}/api/transit/departures",
        params={"lat": s["lat"], "lng": s["lng"], "name": s["name"], "window": window,
                "day": "true" if whole_day else "false", "limit": max(1, min(300, int(limit)))},
        timeout=60,
    )
    data = resp.json() if resp.status_code == 200 else {}
    out: dict[str, Any] = {
        "stop": s["name"],
        "lat": s["lat"],
        "lon": s["lng"],
        "departures": data.get("departures") or [],
        "other_matches": [x["name"] for x in stops[1:]],
        "source": "ShadowBroker timetables (DPB, DPMP, Transdev Nitra, CIS/transiq GTFS)",
    }
    if data.get("loading"):
        out["note"] = "Timetables are still loading after a restart (a few minutes); the list may be incomplete."
    return out


@server.tool(annotations=READ_ONLY)
async def train_departures(station: str, when: str = "", limit: int = 10, include_buses: bool = False) -> dict[str, Any]:
    """Departures from a railway station in Slovakia or anywhere in Europe.

    station: name ("Nitra", "Bratislava hl.st.", "Wien Hauptbahnhof", "Praha hl.n.").
    when: "" for now, "HH:MM", or "YYYY-MM-DD HH:MM" (Slovak local time).
    Times are in the station's local time; delay_min is set only where the
    operator publishes live data (Slovak trains are timetable-only).
    """
    result = await stop_departures(station, when, limit, None if include_buses else RAIL_MODES)
    for d in result["departures"]:
        d["train"] = d.pop("line")
    return result


@server.tool(annotations=READ_ONLY)
async def train_connections(
    from_station: str,
    to_station: str,
    when: str = "",
    arrive_by: bool = False,
    limit: int = 3,
    include_buses: bool = False,
) -> dict[str, Any]:
    """Train journeys between two stations in Slovakia or across Europe, with transfers.

    when: "" for now, "HH:MM" or "YYYY-MM-DD HH:MM" (Slovak local time);
    arrive_by=true treats it as the latest arrival. Each journey lists its legs
    (train, platforms, times in local time of each station) and the number of transfers.
    """
    a, b = await find_stop(from_station), await find_stop(to_station)
    params: dict[str, Any] = {"fromPlace": a["id"], "toPlace": b["id"], "numItineraries": max(1, min(6, int(limit)))}
    if not include_buses:
        params["transitModes"] = "RAIL"
    at = parse_when(when)
    if at:
        params["time"] = at.astimezone(timezone.utc).isoformat().replace("+00:00", "Z")
        params["arriveBy"] = "true" if arrive_by else "false"
    data = await transitous("plan", params)
    journeys = []
    for it in data.get("itineraries", [])[: params["numItineraries"]]:
        legs = [leg_summary(l) for l in it.get("legs", []) if l.get("mode") != "WALK"]
        if not legs:
            continue
        journeys.append({
            "departure": legs[0]["departure"],
            "arrival": legs[-1]["arrival"],
            "duration_min": round((it.get("duration") or 0) / 60),
            "transfers": it.get("transfers"),
            "legs": legs,
        })
    return {"from": a.get("name"), "to": b.get("name"), "count": len(journeys), "journeys": journeys,
            "source": "Transitous (open European timetables)"}


# --------------------------------------------------------------------------- fuel and charging

# --------------------------------------------------------------------------- fire stations, hospitals, pharmacies, embassies
PUBLIC_SERVICE_LAYERS = {"fire_station": "fire_stations", "hospital": "hospitals", "pharmacy": "pharmacies",
                         "embassy": "embassies"}
_PS_CACHE: dict[str, tuple[float, list[dict[str, Any]]]] = {}
_OH_DAYS = ["mo", "tu", "we", "th", "fr", "sa", "su"]
_OH_RULE = re.compile(r"^\s*(?:(?P<days>[A-Za-z]{2}(?:\s*[-,]\s*[A-Za-z]{2})*)\s+)?(?P<times>off|closed|\d{1,2}:\d{2}\s*-\s*\d{1,2}:\d{2}(?:\s*,\s*\d{1,2}:\d{2}\s*-\s*\d{1,2}:\d{2})*)\s*$", re.I)


def open_now(hours: str, now: datetime) -> bool | None:
    """Whether simple OSM opening_hours ("Mo-Fr 08:00-18:00; Sa 08:00-12:00", "24/7") say open now.
    None when the value is missing or too complex (public holidays, months, weeks)."""
    hours = (hours or "").strip()
    if not hours:
        return None
    if hours == "24/7":
        return True
    today, minute = now.weekday(), now.hour * 60 + now.minute
    state: bool | None = False
    for rule in hours.split(";"):
        if not rule.strip() or rule.strip().upper().startswith("PH"):
            continue  # public-holiday rules: today is treated as an ordinary day
        m = _OH_RULE.match(rule)
        if not m:
            return None
        days: set[int] = set(range(7)) if not m["days"] else set()
        for part in (m["days"] or "").split(","):
            ends = [d.strip().lower() for d in part.split("-")]
            if not ends[0] or ends == ["ph"]:
                continue
            if any(d not in _OH_DAYS for d in ends):
                return None
            a, b = _OH_DAYS.index(ends[0]), _OH_DAYS.index(ends[-1])
            days.update(range(a, b + 1) if a <= b else [*range(a, 7), *range(0, b + 1)])
        if today not in days:
            continue
        if m["times"].lower() in ("off", "closed"):
            state = False  # later rules override earlier ones for the same day
            continue
        state = False
        for span in m["times"].split(","):
            start, end = (int(h) * 60 + int(mm) for h, mm in (t.strip().split(":") for t in span.split("-")))
            if start <= minute < (end if end > start else end + 1440):
                state = True
    return state


async def load_public_services(kind: str) -> list[dict[str, Any]]:
    layer = PUBLIC_SERVICE_LAYERS[kind]
    hit = _PS_CACHE.get(layer)
    if hit and time.time() - hit[0] < 3600:
        return hit[1]
    data = await sb_command("get_layer_slice", {"layers": [layer]})
    items = (data.get("layers") or {}).get(layer) or []
    if items:
        _PS_CACHE[layer] = (time.time(), items)
    return items


def _fold(text: str) -> str:
    import unicodedata

    return "".join(c for c in unicodedata.normalize("NFKD", (text or "").lower()) if c.isalnum() or c == " ")


@server.tool(annotations=READ_ONLY)
async def public_services(
    kind: Literal["fire_station", "hospital", "pharmacy", "embassy"],
    lat: float | None = None,
    lon: float | None = None,
    query: str = "",
    country: str = "",
    in_country: str = "",
    radius_km: float = 15,
    emergency_only: bool = False,
    open_now_only: bool = False,
    include_volunteer: bool = True,
    limit: int = 10,
) -> dict[str, Any]:
    """Fire stations, hospitals, pharmacies and embassies/consulates in Slovakia (OpenStreetMap), with contacts.

    Embassies also include Slovakia's own embassies and consulates elsewhere in Europe (Slovak
    embassy in Vienna, honorary consulates in Turkey...): use country="SK" with in_country, or
    with lat/lon of a foreign city.
    Give lat/lon for the nearest ones (within radius_km), and/or query to match the name,
    operator or address ("Dr.Max", "FN Nitra", "Palisády"). country: ISO code of the country an
    embassy represents ("DE", "US"). in_country: ISO code of the country the office is in ("AT",
    "SK" for foreign embassies in Slovakia). emergency_only: leaves out hospitals OSM says have no emergency department
(emergency true = confirmed, null = not stated in OSM; big hospitals often are not tagged).
    open_now_only: places whose opening hours say open now (Slovak time; places without parsable
    hours are left out). include_volunteer=False keeps only professional (HaZZ) and company fire
    stations. Each result: name, type, operator, address, phone, email, website, opening_hours,
    open_now (true/false/null), and distance_km when lat/lon is given. Contacts are as complete as
    OpenStreetMap is (foreign embassies in Slovakia about 40 %, Slovak missions abroad about 70 %).
    """
    items = await load_public_services(kind)
    if not items:
        return {"count": 0, "results": [], "note": "Data is not loaded yet; try again in a few minutes."}
    now = datetime.now(LOCAL_TZ)
    q = _fold(query)
    want_country = country.strip().upper()[:2]
    want_host = in_country.strip().upper()[:2]
    near_point = lat is not None and lon is not None
    radius = max(0.5, min(400.0, float(radius_km)))
    rows = []
    for it in items:
        if q and not all(w in _fold(" ".join((it.get("name") or "", it.get("operator") or "", it.get("address") or "",
                                              it.get("brand") or ""))) for w in q.split()):
            continue
        if want_country and (it.get("country") or "") != want_country:
            continue
        if want_host and (it.get("host") or "SK") != want_host:
            continue
        if kind == "hospital" and emergency_only and it.get("emergency") is False:
            continue
        if kind == "fire_station" and not include_volunteer and it.get("subtype") in ("volunteer", "other"):
            continue
        is_open = open_now(it.get("opening_hours") or "", now)
        if open_now_only and is_open is not True:
            continue
        d = haversine_km(lat, lon, it["lat"], it["lng"]) if near_point else None
        if d is not None and d > radius and not (q or want_country or want_host):
            continue
        rows.append((d if d is not None else 0.0, it, is_open))
    rows.sort(key=lambda r: r[0])
    results = []
    for d, it, is_open in rows[: max(1, min(50, int(limit)))]:
        row = {
            "name": it.get("name"),
            "type": it.get("subtype"),
            "operator": it.get("operator") or None,
            "address": it.get("address") or None,
            "phone": it.get("phone") or None,
            "email": it.get("email") or None,
            "website": it.get("website") or None,
            "opening_hours": it.get("opening_hours") or None,
            "open_now": is_open,
            "lat": it["lat"],
            "lon": it["lng"],
        }
        if kind == "hospital":
            row.update(emergency=it.get("emergency"), beds=it.get("beds"), speciality=it.get("speciality") or None)
        if kind == "embassy":
            row.update(country=it.get("country") or None, in_country=it.get("host") or "SK")
        if near_point:
            row.update(distance_km=round(d, 1), bearing_deg=round(bearing_deg(lat, lon, it["lat"], it["lng"])))
        results.append(row)
    return {"kind": kind, "count": len(rows), "results": results, "local_time": now.strftime("%a %H:%M"),
            "source": "OpenStreetMap"}


EnergyFilter = Literal["petrol", "diesel", "lpg", "cng", "adblue", "electric", "ccs", "type2", "chademo", "tesla"]
_ENERGY_CACHE: dict[str, Any] = {"at": 0.0, "items": []}
_CONNECTORS = {"ccs", "type2", "chademo", "tesla"}


async def load_energy_stations() -> list[dict[str, Any]]:
    if _ENERGY_CACHE["items"] and time.time() - _ENERGY_CACHE["at"] < 3600:
        return _ENERGY_CACHE["items"]
    data = await sb_command("get_layer_slice", {"layers": ["energy_stations"]})
    items = (data.get("layers") or {}).get("energy_stations") or []
    if items:
        _ENERGY_CACHE.update(at=time.time(), items=items)
    return items


def energy_matches(st: dict[str, Any], wanted: set[str], min_kw: float) -> bool:
    if min_kw and (st.get("max_kw") or 0) < min_kw:
        return False
    if not wanted:
        return True
    fuels = set(st.get("fuels") or [])
    sockets = set((st.get("sockets") or {}).keys())
    for w in wanted:
        if w in _CONNECTORS and w in sockets:
            return True
        if w == "electric" and (st.get("kind") == "ev" or sockets):
            return True
        if w in fuels:
            return True
    return False


@server.tool(annotations=READ_ONLY)
async def fuel_stations(
    lat: float,
    lon: float,
    radius_km: float = 10,
    filters: list[EnergyFilter] | None = None,
    min_kw: float = 0,
    limit: int = 10,
) -> dict[str, Any]:
    """Petrol stations and EV charging points in Slovakia, nearest first (OpenStreetMap).

    filters (any match): petrol, diesel, lpg, cng, adblue, electric, or a connector
    ccs, type2, chademo, tesla. min_kw keeps chargers of at least that power (e.g.
    50 for fast charging). Each result: name, brand/operator, fuels, sockets with
    counts (0 = count unknown), max_kw, opening_hours, distance_km. The nearest EV chargers
    (up to 5) also carry live availability from TomTom when the operator shares it:
    free / total points per connector. There are no live fuel prices.
    """
    items = await load_energy_stations()
    if not items:
        return {"count": 0, "results": [], "note": "Station data is not loaded yet; try again in a few minutes."}
    wanted = set(filters or [])
    radius = max(0.5, min(300.0, float(radius_km)))
    if radius <= 10:
        # chargers TomTom knows that OpenStreetMap lacks
        items = items + await tomtom_extra(lat, lon, int(radius * 1000))
    near = []
    for st in items:
        d = haversine_km(lat, lon, st["lat"], st["lng"])
        if d <= radius and energy_matches(st, wanted, float(min_kw or 0)):
            near.append((d, st))
    near.sort(key=lambda pair: pair[0])
    results = []
    for d, st in near[: max(1, min(50, int(limit)))]:
        results.append({
            "name": st.get("name"),
            "kind": "EV charger" if st.get("kind") == "ev" else "fuel station",
            "brand": st.get("brand") or None,
            "fuels": st.get("fuels"),
            "fuels_listed_in_osm": st.get("fuels_listed"),
            "sockets": st.get("sockets") or None,
            "max_kw": st.get("max_kw"),
            "opening_hours": st.get("opening_hours") or None,
            "address": st.get("address") or None,
            "listed_by": st.get("source") or "OpenStreetMap",
            "lat": st["lat"],
            "lon": st["lng"],
            "distance_km": round(d, 1),
            "bearing_deg": round(bearing_deg(lat, lon, st["lat"], st["lng"])),
        })
    ev_rows = [r for r in results if r["kind"] == "EV charger"][:5]
    if ev_rows:
        live = await asyncio.gather(*(charger_live(r["lat"], r["lon"], r.get("brand") or r.get("name") or "") for r in ev_rows))
        for row, info in zip(ev_rows, live):
            row["availability"] = info
    return {"center": {"lat": lat, "lon": lon}, "radius_km": radius, "count": len(near), "results": results,
            "source": "OpenStreetMap and TomTom (locations); TomTom (live charger availability where shared)"}


# --------------------------------------------------------------------------- parcel lockers
ParcelCarrier = Literal["packeta", "sps", "gls", "alza", "posta", "dpd", "other"]
_LOCKER_CACHE: dict[str, Any] = {"at": 0.0, "items": []}


async def load_parcel_lockers() -> list[dict[str, Any]]:
    if _LOCKER_CACHE["items"] and time.time() - _LOCKER_CACHE["at"] < 3600:
        return _LOCKER_CACHE["items"]
    data = await sb_command("get_layer_slice", {"layers": ["parcel_lockers"]})
    items = (data.get("layers") or {}).get("parcel_lockers") or []
    if items:
        _LOCKER_CACHE.update(at=time.time(), items=items)
    return items


@server.tool(annotations=READ_ONLY)
async def parcel_lockers(
    lat: float,
    lon: float,
    radius_km: float = 3,
    carriers: list[ParcelCarrier] | None = None,
    include_out_of_service: bool = False,
    limit: int = 10,
) -> dict[str, Any]:
    """Parcel lockers (výdajné boxy) in Slovakia, nearest first.

    carriers (any match): packeta (Packeta / Zásielkovňa Z-BOX), sps (SPS balíkovo box),
    gls (GLS Balíkomat), alza (AlzaBox), posta (Slovenská pošta BalíkoBOX), dpd (DPD Pickup),
    other (Tamburi, GymBeam, Direct4me …). Each result: network, name, address,
    opening_hours, distance_km, bearing_deg, whether it is in service (SPS reports that;
    others are assumed in service) and a note such as Packeta's "temporarily not accepting
    parcels" (full). Sources: Packeta, SPS and GLS (incl. AlzaBox) from the carriers, the
    rest from OpenStreetMap, refreshed daily; no live free-compartment counts.
    """
    items = await load_parcel_lockers()
    if not items:
        return {"count": 0, "results": [], "note": "Locker data is not loaded yet; try again in a few minutes."}
    wanted = set(carriers or [])
    radius = max(0.2, min(100.0, float(radius_km)))
    near = []
    for box in items:
        if wanted and box.get("carrier") not in wanted:
            continue
        if not include_out_of_service and box.get("active") is False:
            continue
        d = haversine_km(lat, lon, box["lat"], box["lng"])
        if d <= radius:
            near.append((d, box))
    near.sort(key=lambda pair: pair[0])
    results = [{
        "network": box.get("network") or None,
        "carrier": box.get("carrier"),
        "name": box.get("name"),
        "address": box.get("address") or None,
        "opening_hours": box.get("opening_hours") or None,
        "in_service": box.get("active") is not False,
        "note": box.get("note") or None,
        "listed_by": box.get("source"),
        "lat": box["lat"],
        "lon": box["lng"],
        "distance_km": round(d, 2),
        "bearing_deg": round(bearing_deg(lat, lon, box["lat"], box["lng"])),
    } for d, box in near[: max(1, min(50, int(limit)))]]
    return {"center": {"lat": lat, "lon": lon}, "radius_km": radius, "count": len(near), "results": results,
            "source": "Packeta, SPS, GLS (incl. AlzaBox) and OpenStreetMap"}


# --------------------------------------------------------------------------- rest areas, WC, truck parking
RoadStopKind = Literal["rest_area", "services", "toilets", "truck_parking", "emergency_bay"]
_ROAD_STOP_CACHE: dict[str, Any] = {"at": 0.0, "items": []}


async def load_road_stops() -> list[dict[str, Any]]:
    if _ROAD_STOP_CACHE["items"] and time.time() - _ROAD_STOP_CACHE["at"] < 3600:
        return _ROAD_STOP_CACHE["items"]
    data = await sb_command("get_layer_slice", {"layers": ["road_stops"]})
    items = (data.get("layers") or {}).get("road_stops") or []
    if items:
        _ROAD_STOP_CACHE.update(at=time.time(), items=items)
    return items


@server.tool(annotations=READ_ONLY)
async def road_stops(
    lat: float,
    lon: float,
    radius_km: float = 10,
    kinds: list[RoadStopKind] | None = None,
    free_only: bool = False,
    limit: int = 10,
) -> dict[str, Any]:
    """Rest areas (odpočívadlá), motorway services, public toilets (WC), truck parking and
    motorway emergency bays (núdzové zálivy) in Slovakia, nearest first (OpenStreetMap).

    kinds (any match): rest_area, services, toilets, truck_parking, emergency_bay.
    free_only keeps places OSM marks as free of charge. Each result: kind, name, operator,
    toilets (rest areas), fee / fee_text, customers_only, wheelchair, changing_table,
    capacity (parking spaces), opening_hours, distance_km, bearing_deg. OSM coverage of
    fees and accessibility is partial (null = unknown); there are no live free spaces.
    """
    items = await load_road_stops()
    if not items:
        return {"count": 0, "results": [], "note": "Road stop data is not loaded yet; try again in a few minutes."}
    wanted = set(kinds or [])
    radius = max(0.2, min(200.0, float(radius_km)))
    near = []
    for st in items:
        if wanted and st.get("kind") not in wanted:
            continue
        if free_only and st.get("fee") is not False:
            continue
        d = haversine_km(lat, lon, st["lat"], st["lng"])
        if d <= radius:
            near.append((d, st))
    near.sort(key=lambda pair: pair[0])
    keys = ("kind", "name", "operator", "toilets", "fee", "fee_text", "customers_only", "wheelchair",
            "changing_table", "capacity", "opening_hours")
    results = [{**{k: (st.get(k) if st.get(k) not in ("",) else None) for k in keys},
                "lat": st["lat"], "lon": st["lng"], "distance_km": round(d, 2),
                "bearing_deg": round(bearing_deg(lat, lon, st["lat"], st["lng"]))}
               for d, st in near[: max(1, min(50, int(limit)))]]
    return {"center": {"lat": lat, "lon": lon}, "radius_km": radius, "count": len(near), "results": results,
            "source": "OpenStreetMap"}


async def tomtom_extra(lat: float, lon: float, radius_m: int) -> list[dict[str, Any]]:
    try:
        resp = await http.get(
            f"{BACKEND_URL}/api/energy/tomtom-chargers",
            params={"lat": lat, "lng": lon, "radius": max(500, min(10000, radius_m))},
            timeout=20,
        )
        return (resp.json().get("stations") or []) if resp.status_code == 200 else []
    except (httpx.HTTPError, ValueError):
        return []


async def charger_live(lat: float, lon: float, operator: str = "") -> dict[str, Any] | str:
    try:
        resp = await http.get(
            f"{BACKEND_URL}/api/energy/availability",
            params={"lat": lat, "lng": lon, "operator": operator[:80]},
            timeout=20,
        )
        info = resp.json() if resp.status_code == 200 else {"status": "error"}
    except (httpx.HTTPError, ValueError):
        info = {"status": "error"}
    status = info.get("status")
    if status == "ok":
        return {
            "free": info.get("available"),
            "total": info.get("total"),
            "connectors": [
                {k: c.get(k) for k in ("group", "available", "total", "occupied", "out_of_service", "unknown", "power_kw")}
                for c in info.get("connectors") or []
            ],
            "checked_at": info.get("checked_at"),
        }
    return {
        "no_key": "live availability not configured",
        "not_found": "operator does not share live status",
        "no_data": "operator does not share live status",
    }.get(status or "", "availability lookup failed")


# --------------------------------------------------------------------------- charger watch (ntfy)
# A watch polls one charger's live availability in a background thread and pushes an
# ntfy notification when a matching connector frees up, so the owner hears about it
# without keeping a Claude conversation open. Watches survive restarts (MCP_WATCH_FILE).

NTFY_URL = os.environ.get("NTFY_URL", "https://ntfy.sh").rstrip("/")
NTFY_TOPIC = os.environ.get("NTFY_TOPIC", "").strip()
NTFY_TOKEN = os.environ.get("NTFY_TOKEN", "").strip()
WATCH_FILE = Path(os.environ.get("MCP_WATCH_FILE", str(STATE_FILE.parent / "charger_watches.json")))
WATCH_POLL_S = 60          # backend caches TomTom answers for 3 minutes, so this is plenty
WATCH_MAX_MINUTES = 8 * 60
WATCH_MAX_ACTIVE = 10
WATCH_MAX_FAILURES = 15    # consecutive failed lookups before giving up
ConnectorGroup = Literal["any", "type2", "ccs", "chademo", "tesla", "type1"]
WRITE = ToolAnnotations(readOnlyHint=False, destructiveHint=False, idempotentHint=False, openWorldHint=True)


def free_points(connectors: list[dict[str, Any]], connector: str) -> tuple[int, int]:
    """(available, total) for one connector group, or for all of them with 'any'."""
    rows = [c for c in connectors if connector == "any" or c.get("group") == connector]
    return sum(int(c.get("available") or 0) for c in rows), sum(int(c.get("total") or 0) for c in rows)


def ntfy_send(title: str, message: str, lat: float, lon: float, priority: int = 4, tags: str = "electric_plug") -> bool:
    if not NTFY_TOPIC:
        log.warning("charger watch: NTFY_TOPIC is not set, notification dropped: %s", title)
        return False
    nav = f"https://maps.apple.com/?daddr={lat:.6f},{lon:.6f}"
    payload = {
        "topic": NTFY_TOPIC, "title": title, "message": message, "priority": priority,
        "tags": [tags], "click": nav,
        "actions": [{"action": "view", "label": "Navigovať", "url": nav, "clear": True}],
    }
    headers = {"Authorization": f"Bearer {NTFY_TOKEN}"} if NTFY_TOKEN else {}
    try:
        resp = httpx.post(NTFY_URL, json=payload, headers=headers, timeout=15)
        if resp.status_code >= 300:
            log.warning("charger watch: ntfy returned %s: %s", resp.status_code, resp.text[:200])
        return resp.status_code < 300
    except httpx.HTTPError:
        log.exception("charger watch: ntfy request failed")
        return False


class ChargerWatches:
    def __init__(self, path: Path):
        self.path = path
        self.lock = threading.Lock()
        self.items: dict[str, dict[str, Any]] = {}
        self.thread: threading.Thread | None = None
        try:
            self.items = json.loads(path.read_text())
        except FileNotFoundError:
            pass
        except Exception:
            log.exception("could not read %s", path)

    def save(self) -> None:  # caller holds the lock
        self.path.parent.mkdir(parents=True, exist_ok=True)
        tmp = self.path.with_suffix(".tmp")
        tmp.write_text(json.dumps(self.items))
        tmp.replace(self.path)

    def ensure_thread(self) -> None:
        with self.lock:
            if self.thread and self.thread.is_alive():
                return
            self.thread = threading.Thread(target=self.run, name="charger-watch", daemon=True)
            self.thread.start()

    def add(self, watch: dict[str, Any]) -> None:
        with self.lock:
            self.items[watch["id"]] = watch
            self.save()
        self.ensure_thread()

    def remove(self, watch_id: str) -> dict[str, Any] | None:
        with self.lock:
            gone = self.items.pop(watch_id, None)
            self.save()
            return gone

    def snapshot(self) -> list[dict[str, Any]]:
        with self.lock:
            return [dict(w) for w in self.items.values()]

    def run(self) -> None:
        client = httpx.Client(timeout=20)
        while True:
            time.sleep(WATCH_POLL_S)
            if not self.snapshot():
                continue
            for watch in self.snapshot():
                try:
                    self.check(client, watch)
                except Exception:
                    log.exception("charger watch %s failed", watch.get("id"))

    def check(self, client: httpx.Client, watch: dict[str, Any]) -> None:
        name, lat, lon = watch["name"], watch["lat"], watch["lon"]
        label = "konektor" if watch["connector"] == "any" else watch["connector"].upper().replace("TYPE", "Type ")
        if time.time() > watch["expires_at"]:
            self.remove(watch["id"])
            ntfy_send(f"{name}: stále obsadené", f"Sledovanie ({label}) skončilo po {watch['max_minutes']} min, "
                      "nič sa neuvoľnilo.", lat, lon, priority=3, tags="hourglass")
            return
        info: dict[str, Any] = {}
        try:
            resp = client.get(f"{BACKEND_URL}/api/energy/availability",
                              params={"lat": lat, "lng": lon, "operator": watch["operator"][:80]})
            info = resp.json() if resp.status_code == 200 else {}
        except (httpx.HTTPError, ValueError):
            pass
        if info.get("status") != "ok":
            with self.lock:
                live = self.items.get(watch["id"])
                if live is None:
                    return
                live["failures"] = live.get("failures", 0) + 1
                failures = live["failures"]
                self.save()
            if failures >= WATCH_MAX_FAILURES:
                self.remove(watch["id"])
                ntfy_send(f"{name}: sledovanie zlyhalo", "Živý stav nabíjačky sa nedá zistiť, sledovanie končím.",
                          lat, lon, priority=3, tags="warning")
            return
        free, total = free_points(info.get("connectors") or [], watch["connector"])
        with self.lock:
            live = self.items.get(watch["id"])
            if live is None:  # cancelled meanwhile
                return
            live.update(failures=0, last_check=int(time.time()), last_free=free, last_total=total)
            self.save()
        if free > 0:
            self.remove(watch["id"])
            ntfy_send(f"{name}: voľný {label} ({free}/{total})",
                      f"Uvoľnilo sa miesto na nabíjanie ({datetime.now(LOCAL_TZ):%H:%M}). Ťukni pre navigáciu.",
                      lat, lon)


watches = ChargerWatches(WATCH_FILE)
if watches.items:
    watches.ensure_thread()


@server.tool(annotations=WRITE)
async def watch_charger(
    lat: float,
    lon: float,
    name: str = "",
    operator: str = "",
    connector: ConnectorGroup = "type2",
    max_minutes: int = 120,
) -> dict[str, Any]:
    """Watch one EV charger and push a phone notification (ntfy) when a point frees up.

    Use when the owner asks to be told when a charger becomes free. Find the charger
    first with `fuel_stations` and pass its lat/lon, its brand as operator and a short
    name (e.g. "Promenáda ejoin"). connector: the group the car needs (plug-in hybrids
    charge on type2 only); "any" counts every connector. The server
    checks about once a minute (live data may lag up to 3 minutes), notifies once and
    stops; it also notifies when max_minutes pass with nothing free. If a point is free
    already, no watch is created and the result says so.
    """
    if not NTFY_TOPIC:
        return {"error": "Notifications are not configured on the server (NTFY_TOPIC)."}
    if len(watches.snapshot()) >= WATCH_MAX_ACTIVE:
        return {"error": f"Already {WATCH_MAX_ACTIVE} active watches; cancel one first."}
    label = (name or operator or f"{lat:.4f}, {lon:.4f}").strip()[:60]
    live = await charger_live(lat, lon, operator or name)
    if not isinstance(live, dict):
        return {"error": f"Cannot watch this charger: {live}."}
    free, total = free_points(live.get("connectors") or [], connector)
    if total == 0:
        groups = sorted({c.get("group") for c in live.get("connectors") or []})
        return {"error": f"This charger reports no {connector} points (it has: {', '.join(groups) or 'none'})."}
    if free > 0:
        return {"status": "free_now", "name": label, "free": free, "total": total, "availability": live}
    minutes = max(5, min(WATCH_MAX_MINUTES, int(max_minutes)))
    watch = {
        "id": secrets.token_hex(4), "name": label, "lat": lat, "lon": lon, "operator": operator or name,
        "connector": connector, "max_minutes": minutes, "created_at": int(time.time()),
        "expires_at": int(time.time()) + minutes * 60, "last_free": free, "last_total": total, "failures": 0,
    }
    watches.add(watch)
    return {"status": "watching", "watch_id": watch["id"], "name": label, "connector": connector,
            "free": free, "total": total, "until": datetime.fromtimestamp(watch["expires_at"], LOCAL_TZ).strftime("%H:%M"),
            "note": "A phone notification (ntfy) will arrive when a point frees up."}


@server.tool(annotations=READ_ONLY)
async def charger_watches() -> dict[str, Any]:
    """Active charger watches: id, name, connector, last seen free/total points, until when."""
    out = []
    for w in watches.snapshot():
        out.append({
            "watch_id": w["id"], "name": w["name"], "connector": w["connector"],
            "free": w.get("last_free"), "total": w.get("last_total"),
            "last_check": datetime.fromtimestamp(w["last_check"], LOCAL_TZ).strftime("%H:%M") if w.get("last_check") else None,
            "until": datetime.fromtimestamp(w["expires_at"], LOCAL_TZ).strftime("%H:%M"),
        })
    return {"count": len(out), "watches": out}


@server.tool(annotations=WRITE)
async def cancel_charger_watch(watch_id: str = "") -> dict[str, Any]:
    """Stop a charger watch by id; with no id, stop all of them."""
    ids = [watch_id] if watch_id else [w["id"] for w in watches.snapshot()]
    cancelled = [w["name"] for w in (watches.remove(i) for i in ids) if w]
    return {"cancelled": cancelled, "count": len(cancelled)}


# --------------------------------------------------------------------------- car alerts (ntfy)
CarAlertRule = Literal["moving_without_me", "alarm", "unlocked_away", "low_12v", "charging", "offline",
                       "quiet_hours", "people"]


@server.tool(annotations=READ_ONLY)
async def car_alerts() -> dict[str, Any]:
    """The owner's car notification rules (pushed to the phone through ntfy), their
    settings, notifications waiting for the end of the quiet hours and the last ones sent.

    Rules: moving_without_me (the car drives off while none of the owner's people,
    from OwnTracks, is near it; distance_m), alarm (alarm, door/trunk/hood opened while
    locked, collision, unit power loss, tyre pressure), unlocked_away (unlocked for
    `minutes` while the phone is more than distance_m away; also after 15 min without a
    phone fix), low_12v (12 V battery below `volts` for 10 min, once a day), charging
    (finished, stopped early while plugged in, or reached target_soc), offline (no
    report for `minutes`). Urgent ones (moving, alarm) ignore the quiet hours.
    """
    return await sb_command("car_alerts_get", {})


@server.tool(annotations=WRITE)
async def set_car_alert(
    rule: CarAlertRule,
    enabled: bool | None = None,
    threshold: float | None = None,
    quiet_hours: str | None = None,
    people: list[str] | None = None,
) -> dict[str, Any]:
    """Change one car notification rule: switch it on or off, or set its threshold
    (moving_without_me: metres, unlocked_away: minutes, low_12v: volts, charging:
    target battery % or 0 to clear, offline: minutes). rule="quiet_hours" with
    quiet_hours like "22:00-07:00" ("" switches them off); rule="people" with OwnTracks
    user names whose phones count as "with the car". Returns the new settings.
    """
    args: dict[str, Any] = {"rule": rule}
    for key, value in (("enabled", enabled), ("threshold", threshold), ("quiet_hours", quiet_hours), ("people", people)):
        if value is not None:
            args[key] = value
    return await sb_command("car_alerts_set", args)


# --------------------------------------------------------------------------- own car (Pandora)


@server.tool(annotations=READ_ONLY)
async def my_car() -> dict[str, Any]:
    """Where the owner's own car is and its state, from the Pandora alarm (read-only).

    Each car: name, lat/lon, locked, alarm, engine_running, moving, speed_kmh,
    cabin/outside/engine temperature, 12 V battery voltage, fuel_pct, plug-in hybrid
    traction battery (battery_soc %, ev_range_km, charging, plugged_in), range_km and
    mileage when the car reports them, online, and age_s (seconds since the last report).
    Body: doors_open (list: driver, passenger, back_left, back_right), trunk_open,
    hood_open, handbrake, service_mode. Resolve the address yourself from the
    coordinates if the user asks where it is. For trips and alarms use car_trips.
    """
    data = await sb_command("get_layer_slice", {"layers": ["pandora_vehicles"]})
    cars = (data.get("layers") or {}).get("pandora_vehicles") or []
    if not cars:
        return {"count": 0, "cars": [], "note": "No Pandora data (not configured or not loaded yet)."}
    out = []
    for c in cars:
        row = {k: c.get(k) for k in (
            "name", "model", "lat", "lng", "locked", "alarm", "engine_running", "ignition", "moving", "speed_kmh",
            "heading", "cabin_temp", "outside_temp", "engine_temp", "voltage", "fuel_pct", "battery_soc", "ev_range_km",
            "range_km", "charging", "plugged_in", "mileage_km", "online",
            "doors_open", "trunk_open", "hood_open", "handbrake", "service_mode",
            "tire_pressure", "km_to_service", "days_to_service",
            "updated", "age_s")}
        row["lon"] = row.pop("lng")
        if c.get("updated"):
            row["age_s"] = max(0, int(time.time() - c["updated"]))
        out.append(row)
    return {"count": len(out), "cars": out, "source": "Pandora Online"}


@server.tool(annotations=READ_ONLY)
async def car_trips(days: int = 7, limit: int = 20) -> dict[str, Any]:
    """The owner's car trips and security events from the Pandora alarm (read-only).

    days: how far back (1-90, default 7). limit: most trips/events listed (default 20).
    Totals for today, 7 and 30 days (trips, km, drive minutes). Each trip: start/end
    (local time), minutes, km, max_kmh, from/to lat/lon, alarm. Each event: time
    (local), kind (locked, unlocked, alarm, trunk, engine_start, engine_stop, refuel,
    collision, failed_start, power_loss, power_dip, tire_pressure), lat/lon. "trunk"
    means the trunk was opened while the car was armed. Resolve places yourself.
    """
    data = await sb_command("get_layer_slice", {"layers": ["pandora_vehicles"]})
    cars = (data.get("layers") or {}).get("pandora_vehicles") or []
    if not cars:
        return {"count": 0, "cars": [], "note": "No Pandora data (not configured or not loaded yet)."}
    days = max(1, min(90, int(days)))
    limit = max(1, min(100, int(limit)))

    def local(ts: Any) -> str | None:
        return datetime.fromtimestamp(ts, FAMILY_TZ).strftime("%Y-%m-%d %H:%M") if ts else None

    def totals(t: dict[str, Any]) -> dict[str, Any]:
        return {"trips": t.get("trips"), "km": t.get("km"), "drive_min": round((t.get("drive_s") or 0) / 60)}

    out = []
    for car in cars:
        # at least 30 days, so the month totals stay whole
        resp = await http.get(f"{BACKEND_URL}/api/app/cars/{car['id']}/history",
                              params={"days": max(days, 30)}, timeout=30)
        if resp.status_code != 200:
            out.append({"name": car.get("name"), "error": f"history HTTP {resp.status_code}"})
            continue
        h = resp.json()
        since = time.time() - days * 86400
        h["trips"] = [t for t in h.get("trips", []) if t["start"] >= since]
        h["events"] = [e for e in h.get("events", []) if e["time"] >= since]
        trips = [{
            "start": local(t["start"]), "end": local(t.get("end")),
            "minutes": round(((t.get("end") or t["start"]) - t["start"]) / 60),
            "km": t.get("km"), "max_kmh": t.get("max_kmh"),
            "from": t.get("from"), "to": t.get("to"), "alarm": t.get("alarm"),
        } for t in h.get("trips", [])[:limit]]
        events = [{"time": local(e["time"]), "kind": e["kind"], "at": e.get("at")} for e in h.get("events", [])[:limit]]
        alarms = [local(e["time"]) for e in h.get("events", []) if e["kind"] in ("alarm", "collision", "power_loss")]
        out.append({
            "name": car.get("name"),
            "today": totals(h.get("today") or {}), "week": totals(h.get("week") or {}), "month": totals(h.get("month") or {}),
            "alarms": alarms, "trips": trips, "events": events,
        })
    return {"days": days, "cars": out, "source": "Pandora Online", "timezone": "Europe/Bratislava"}


# --------------------------------------------------------------------------- family (OwnTracks)

FAMILY_TZ = ZoneInfo("Europe/Bratislava")


@server.tool(annotations=READ_ONLY)
async def family_locations() -> dict[str, Any]:
    """Where each family member is now, from the OwnTracks app on their iPhone (read-only).

    Each member: name, lat/lon, zone (e.g. "Domov", "Škola") or null when away,
    since (local time they entered the zone, or left the last one), near_stop and
    near_place (closest OSM bus stop and place), battery %, charging, speed_kmh,
    accuracy_m, updated (local time of the last fix) and age_min. A large age_min
    means the phone stopped reporting (app closed, location off, no signal or
    battery): say so instead of presenting the position as current.
    Also lists today's zone arrivals and departures.
    """
    data = await sb_command("get_layer_slice", {"layers": ["family_members", "family_events"]})
    layers = data.get("layers") or {}
    members = layers.get("family_members") or []
    if not members:
        return {"count": 0, "members": [], "note": "No family locations (OwnTracks not set up or no phone has reported)."}
    now = time.time()
    out = []
    for m in members:
        age = max(0, int(now - (m.get("updated") or now)))
        out.append({
            "name": m.get("name"),
            "lat": m.get("lat"),
            "lon": m.get("lng"),
            "zone": m.get("zone"),
            "since": datetime.fromtimestamp(m["since"], FAMILY_TZ).strftime("%H:%M") if m.get("since") else None,
            "left_zone": m.get("left_zone"),
            "near_stop": m.get("near_stop"),
            "near_place": m.get("near_place"),
            "battery": m.get("battery"),
            "charging": m.get("charging"),
            "speed_kmh": m.get("speed_kmh"),
            "accuracy_m": m.get("acc_m"),
            "updated": m.get("updated_local"),
            "age_min": round(age / 60),
            "stale": age > 3 * 3600,
        })
    today = datetime.now(FAMILY_TZ).strftime("%Y-%m-%d")
    events = [
        {k: e.get(k) for k in ("name", "time", "zone", "kind")}
        for e in layers.get("family_events") or []
        if str(e.get("time") or "").startswith(today)
    ]
    return {"count": len(out), "members": out, "today_events": events, "source": "OwnTracks"}


@server.tool(annotations=READ_ONLY)
async def family_history(member: str, date: str = "", hours: float = 24) -> dict[str, Any]:
    """Where a family member was: stays of 10+ minutes, zone arrivals/departures and distance.

    member: name as in family_locations (e.g. "Anna"). date: a local day as
    YYYY-MM-DD (whole day), otherwise the last ``hours`` (max 168; history is kept 7 days).
    Each stay: from/to (local), minutes, lat/lon, zone, near_stop, near_place.
    """
    now = datetime.now(FAMILY_TZ)
    if date.strip():
        try:
            day = datetime.strptime(date.strip(), "%Y-%m-%d").replace(tzinfo=FAMILY_TZ)
        except ValueError:
            raise ValueError("date must be YYYY-MM-DD") from None
        since, until = day, min(day + timedelta(days=1), now)
    else:
        since, until = now - timedelta(hours=max(0.5, min(168.0, float(hours)))), now
    resp = await http.get(
        f"{BACKEND_URL}/api/family/history",
        params={"member": member[:40], "since": since.timestamp(), "until": until.timestamp()},
        timeout=20,
    )
    if resp.status_code == 404:
        return {"error": f"Unknown member: {member}", **resp.json()}
    resp.raise_for_status()
    return {"from": since.strftime("%Y-%m-%d %H:%M"), "to": until.strftime("%Y-%m-%d %H:%M"), **resp.json()}


# --------------------------------------------------------------------------- weather

OPEN_METEO = "https://api.open-meteo.com/v1/forecast"
GEOCODE = "https://geocoding-api.open-meteo.com/v1/search"
WMO = {
    0: "jasno", 1: "prevažne jasno", 2: "polojasno", 3: "zamračené", 45: "hmla", 48: "námrazová hmla",
    51: "slabé mrholenie", 53: "mrholenie", 55: "silné mrholenie", 56: "mrznúce mrholenie", 57: "mrznúce mrholenie",
    61: "slabý dážď", 63: "dážď", 65: "silný dážď", 66: "mrznúci dážď", 67: "mrznúci dážď",
    71: "slabé sneženie", 73: "sneženie", 75: "silné sneženie", 77: "snehové zrná",
    80: "prehánky", 81: "prehánky", 82: "silné prehánky", 85: "snehové prehánky", 86: "silné snehové prehánky",
    95: "búrka", 96: "búrka s krupobitím", 99: "silná búrka s krupobitím",
}


@server.tool(annotations=READ_ONLY)
async def weather(place: str = "", lat: float | None = None, lon: float | None = None, days: int = 3) -> dict[str, Any]:
    """Current weather and the daily forecast (up to 7 days) for a place name or lat/lon.

    Data: Open-Meteo (national weather models, ICON-D2 / ALADIN for Central Europe).
    Times are local. Temperatures in °C, wind in km/h, precipitation in mm.
    """
    name = None
    if lat is None or lon is None:
        if not place.strip():
            raise ValueError("Give a place name or lat and lon.")
        geo = await transit_http.get(GEOCODE, params={"name": place, "count": 1, "language": "sk"})
        hits = (geo.json() or {}).get("results") or []
        if not hits:
            return {"error": f"Place not found: {place}"}
        lat, lon = hits[0]["latitude"], hits[0]["longitude"]
        name = ", ".join(p for p in (hits[0].get("name"), hits[0].get("admin1"), hits[0].get("country")) if p)
    resp = await transit_http.get(OPEN_METEO, params={
        "latitude": lat, "longitude": lon, "timezone": "auto", "forecast_days": max(1, min(7, int(days))),
        "current": "temperature_2m,apparent_temperature,relative_humidity_2m,precipitation,weather_code,"
                   "wind_speed_10m,wind_gusts_10m,wind_direction_10m",
        "daily": "weather_code,temperature_2m_max,temperature_2m_min,precipitation_sum,"
                 "precipitation_probability_max,wind_gusts_10m_max,sunrise,sunset",
    })
    if resp.status_code != 200:
        raise RuntimeError(f"Open-Meteo returned {resp.status_code}")
    data = resp.json()
    cur = data.get("current") or {}
    daily = data.get("daily") or {}
    forecast = []
    for i, day in enumerate(daily.get("time") or []):
        forecast.append({
            "date": day,
            "summary": WMO.get(daily["weather_code"][i], str(daily["weather_code"][i])),
            "temp_min": daily["temperature_2m_min"][i],
            "temp_max": daily["temperature_2m_max"][i],
            "precipitation_mm": daily["precipitation_sum"][i],
            "precipitation_probability": daily["precipitation_probability_max"][i],
            "gusts_kmh": daily["wind_gusts_10m_max"][i],
            "sunrise": (daily["sunrise"][i] or "")[-5:],
            "sunset": (daily["sunset"][i] or "")[-5:],
        })
    return {
        "place": name or f"{lat:.3f}, {lon:.3f}",
        "lat": lat,
        "lon": lon,
        "current": {
            "time": cur.get("time"),
            "summary": WMO.get(cur.get("weather_code"), str(cur.get("weather_code"))),
            "temperature": cur.get("temperature_2m"),
            "feels_like": cur.get("apparent_temperature"),
            "humidity": cur.get("relative_humidity_2m"),
            "precipitation_mm": cur.get("precipitation"),
            "wind_kmh": cur.get("wind_speed_10m"),
            "gusts_kmh": cur.get("wind_gusts_10m"),
            "wind_direction_deg": cur.get("wind_direction_10m"),
        },
        "forecast": forecast,
        "source": "Open-Meteo",
    }


@server.tool(annotations=READ_ONLY)
async def overview() -> dict[str, Any]:
    """Counts and freshness of every live layer (how many flights, ships, satellites... are tracked)."""
    return await sb_command("get_summary", {})


app = server.streamable_http_app(
    host="0.0.0.0",
    transport_security=TransportSecuritySettings(
        enable_dns_rebinding_protection=True,
        allowed_hosts=[urlsplit(PUBLIC_URL).netloc],
        allowed_origins=[PUBLIC_URL],
    ),
)

if __name__ == "__main__":
    uvicorn.run(app, host="0.0.0.0", port=int(os.environ.get("PORT", "8765")), proxy_headers=True, forwarded_allow_ips="*")
