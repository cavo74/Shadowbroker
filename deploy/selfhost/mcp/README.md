# ShadowBroker MCP server

Remote MCP server (Streamable HTTP, OAuth 2.1) that lets Claude query a
self-hosted ShadowBroker: `nearby` (aircraft, ships, satellites, drones,
earthquakes, news… around a point), `search_aircraft`, `search_ships`,
`entity_details`, `search_news`, `area_brief` and `overview`. All tools are
read-only and call the backend's OpenClaw agent channel with the HMAC secret
from the backend data volume (`openclaw.env`).

OAuth approval happens on `/mcp-consent`, which the reverse proxy must put
behind the dashboard login and give a secret `X-SB-Consent-Gate` header; every
other OAuth/MCP path is public and protected by the bearer tokens. Only Claude's
callbacks (`https://claude.ai|claude.com/api/mcp/auth_callback`), ChatGPT's
(`https://chatgpt.com/connector_platform_oauth_redirect` and
`https://chatgpt.com/connector/oauth/<id>`) and loopback redirects
(Claude Code, Codex) can register as clients. Refused registrations are logged
with their redirect URIs.

## Run (docker compose override, Traefik)

```yaml
services:
  mcp:
    image: shadowbroker-mcp-selfhosted:1   # docker build -t … deploy/selfhost/mcp
    pull_policy: never
    container_name: shadowbroker-mcp
    restart: unless-stopped
    environment:
      MCP_PUBLIC_URL: https://${SB_DOMAIN}
      SB_BACKEND_URL: http://backend:8000
      MCP_CONSENT_GATE: ${MCP_CONSENT_GATE}   # openssl rand -hex 32
      NTFY_TOPIC: ${NTFY_TOPIC}               # optional, enables watch_charger
    volumes:
      - backend_data:/sbdata:ro
      - mcp_state:/state
    networks: [default, web]
    labels:
      traefik.enable: "true"
      traefik.docker.network: web
      traefik.http.routers.sb-mcp.rule: Host(`${SB_DOMAIN}`) && (Path(`/mcp`) || PathPrefix(`/.well-known/oauth-`) || Path(`/authorize`) || Path(`/token`) || Path(`/register`) || Path(`/revoke`))
      traefik.http.routers.sb-mcp.priority: "100"
      traefik.http.routers.sb-mcp-consent.rule: Host(`${SB_DOMAIN}`) && Path(`/mcp-consent`)
      traefik.http.routers.sb-mcp-consent.middlewares: <dashboard-login>,sb-mcp-gate
      traefik.http.middlewares.sb-mcp-gate.headers.customrequestheaders.X-SB-Consent-Gate: ${MCP_CONSENT_GATE}
volumes:
  mcp_state:
```

Connect: claude.ai → Settings → Connectors → Add custom connector →
`https://<domain>/mcp`; Claude Code: `claude mcp add --transport http shadowbroker https://<domain>/mcp`.

## Charger watch (ntfy)

`watch_charger` watches one EV charger's live availability (TomTom, through the
backend's `/api/energy/availability`) and pushes an [ntfy](https://ntfy.sh)
notification when a point of the requested connector group frees up; it also
notifies when the watch times out (default 120 min, at most 8 h) or the live
status stays unavailable. `charger_watches` lists active watches and
`cancel_charger_watch` stops them. A background thread polls once a minute;
watches are kept in `/state/charger_watches.json` and survive restarts.

Environment:

- `NTFY_TOPIC` (required for the feature): a long random topic name, e.g.
  `sb-ev-$(openssl rand -hex 12)`. Anyone who knows it can read and post to it
  on the public server, so treat it as a secret.
- `NTFY_URL` (default `https://ntfy.sh`): set it to a self-hosted ntfy server.
- `NTFY_TOKEN` (optional): access token for a protected topic.

Subscribe to the topic in the ntfy app (iOS / Android) on the same server.

## Car alerts (ntfy)

`car_alerts` and `set_car_alert` read and change the backend's car notification
rules (`backend/services/car_alerts.py`, run after every Pandora update): moving
without the owner (OwnTracks people in `CAR_ALERTS_PEOPLE`), alarm and opening
while locked, left unlocked while away, weak 12 V battery, charging and offline.
The backend needs the same `NTFY_TOPIC` (and optionally `NTFY_URL`,
`NTFY_TOKEN`) in its environment; settings persist in `data/car_alerts.json`.
