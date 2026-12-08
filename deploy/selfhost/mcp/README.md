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
