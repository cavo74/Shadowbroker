# ShadowBroker MCP server (self-host). See README.md.
FROM python:3.14-slim

# uid 1001 matches the backend user, so the server can read openclaw.env (mode 600)
# from the read-only backend_data mount.
RUN useradd --uid 1001 --create-home mcp && mkdir -p /state && chown 1001 /state
WORKDIR /app
COPY requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt
COPY server.py .
USER 1001
EXPOSE 8765
HEALTHCHECK --interval=30s --timeout=5s CMD python -c "import urllib.request;urllib.request.urlopen('http://127.0.0.1:8765/mcp-health',timeout=4)"
CMD ["python", "server.py"]
