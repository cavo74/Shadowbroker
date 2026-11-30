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

import hashlib
import hmac
import html
import json
import logging
import os
import secrets
import threading
import time
from pathlib import Path
from typing import Any, Literal
from urllib.parse import urlsplit

import httpx2 as httpx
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

# Only Claude's OAuth callbacks and loopback redirects (Claude Code) may register.
ALLOWED_REDIRECT_PREFIXES = (
    "https://claude.ai/api/mcp/auth_callback",
    "https://claude.com/api/mcp/auth_callback",
)
LOOPBACK_HOSTS = {"localhost", "127.0.0.1", "[::1]", "::1"}


def redirect_allowed(uri: str) -> bool:
    if any(uri == p or uri.startswith(p + "?") for p in ALLOWED_REDIRECT_PREFIXES):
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
            raise RegistrationError("invalid_redirect_uri", "Only Claude callbacks and loopback redirects are accepted")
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
        "name, and `entity_details` for one object's full profile and recent track."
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
    """Find aircraft by callsign, registration (tail number), ICAO24 hex, owner or operator."""
    return await sb_command("find_flights", {"query": query, "limit": max(1, min(50, int(limit)))})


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
    """
    return await sb_command("get_entity_profile", {"query": query, "entity_type": entity_type, "max_trail_points": 30})


@server.tool(annotations=READ_ONLY)
async def search_news(query: str, limit: int = 10) -> dict[str, Any]:
    """Search current news, GDELT events and Telegram OSINT posts by keyword."""
    return await sb_command("search_news", {"query": query, "limit": max(1, min(50, int(limit)))})


@server.tool(annotations=READ_ONLY)
async def area_brief(lat: float, lon: float, radius_km: float = 50) -> dict[str, Any]:
    """Situation brief for an area: nearby objects plus local news and events."""
    return await sb_command("brief_area", {"lat": lat, "lng": lon, "radius_km": max(1.0, min(5000.0, float(radius_km)))})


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
