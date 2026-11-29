# Thin self-host image: the official backend image plus this fork's changed
# Python files. The official image carries the compiled privacy-core library,
# the Python and Node dependencies and Playwright's Chromium, so nothing heavy
# is rebuilt. Only valid while BASE_IMAGE is built from the same upstream
# commit this branch is based on (check its org.opencontainers.image.revision
# label) and the fork changes no dependencies.
#
#   docker build -f deploy/selfhost/backend-overlay.Dockerfile \
#     --build-arg BASE_IMAGE=ghcr.io/bigbodycobain/shadowbroker-backend:latest \
#     -t shadowbroker-backend-selfhosted:slovakia .
ARG BASE_IMAGE=ghcr.io/bigbodycobain/shadowbroker-backend:latest
FROM ${BASE_IMAGE}

USER root
COPY --chown=backenduser backend/routers/data.py /app/routers/data.py
COPY --chown=backenduser backend/services/cctv_pipeline.py /app/services/cctv_pipeline.py
COPY --chown=backenduser backend/services/data_fetcher.py /app/services/data_fetcher.py
COPY --chown=backenduser backend/services/layer_enable_refresh.py /app/services/layer_enable_refresh.py
COPY --chown=backenduser backend/services/fetchers/_store.py /app/services/fetchers/_store.py
COPY --chown=backenduser backend/services/fetchers/slovakia.py /app/services/fetchers/slovakia.py
RUN python -c "import compileall, sys; sys.exit(not compileall.compile_dir('/app/services', quiet=1) or not compileall.compile_dir('/app/routers', quiet=1))"
USER backenduser
