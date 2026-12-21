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
COPY --chown=1001:0 backend/auth.py /app/auth.py
COPY --chown=1001:0 backend/main.py /app/main.py
COPY --chown=1001:0 backend/routers/data.py /app/routers/data.py
COPY --chown=1001:0 backend/routers/sigint.py /app/routers/sigint.py
COPY --chown=1001:0 backend/services/cctv_pipeline.py /app/services/cctv_pipeline.py
COPY --chown=1001:0 backend/services/data_fetcher.py /app/services/data_fetcher.py
COPY --chown=1001:0 backend/services/mem_watch.py /app/services/mem_watch.py
COPY --chown=1001:0 backend/services/layer_enable_refresh.py /app/services/layer_enable_refresh.py
COPY --chown=1001:0 backend/services/fetchers/_store.py /app/services/fetchers/_store.py
COPY --chown=1001:0 backend/services/fetchers/slovakia.py /app/services/fetchers/slovakia.py
COPY --chown=1001:0 backend/services/fetchers/sk_rail.py /app/services/fetchers/sk_rail.py
COPY --chown=1001:0 backend/services/fetchers/ba_transit.py /app/services/fetchers/ba_transit.py
COPY --chown=1001:0 backend/services/fetchers/nitra_mhd.py /app/services/fetchers/nitra_mhd.py
COPY --chown=1001:0 backend/services/fetchers/trains.py /app/services/fetchers/trains.py
COPY --chown=1001:0 backend/services/fetchers/transitous_trains.py /app/services/fetchers/transitous_trains.py
COPY --chown=1001:0 backend/services/fetchers/sk_energy.py /app/services/fetchers/sk_energy.py
COPY --chown=1001:0 backend/services/fetchers/sk_parcel_lockers.py /app/services/fetchers/sk_parcel_lockers.py
COPY --chown=1001:0 backend/services/fetchers/sk_road_stops.py /app/services/fetchers/sk_road_stops.py
COPY --chown=1001:0 backend/services/fetchers/sk_bus_stops.py /app/services/fetchers/sk_bus_stops.py
COPY --chown=1001:0 backend/services/fetchers/osm_transit_lines.py /app/services/fetchers/osm_transit_lines.py
COPY --chown=1001:0 backend/services/fetchers/pandora.py /app/services/fetchers/pandora.py
COPY --chown=1001:0 backend/services/fetchers/family.py /app/services/fetchers/family.py
COPY --chown=1001:0 backend/services/fetchers/airport_boards.py /app/services/fetchers/airport_boards.py
COPY --chown=1001:0 backend/services/fetchers/sk_public_services.py /app/services/fetchers/sk_public_services.py
COPY --chown=1001:0 backend/services/fetchers/ev_availability.py /app/services/fetchers/ev_availability.py
COPY --chown=1001:0 backend/services/fetchers/route_check.py /app/services/fetchers/route_check.py
COPY --chown=1001:0 backend/services/fetchers/sk_weather.py /app/services/fetchers/sk_weather.py
COPY --chown=1001:0 backend/services/fetchers/radiation.py /app/services/fetchers/radiation.py
COPY --chown=1001:0 backend/services/fetchers/earth_observation.py /app/services/fetchers/earth_observation.py
COPY --chown=1001:0 backend/services/telegram_translate.py /app/services/telegram_translate.py
COPY --chown=1001:0 backend/services/nearby.py /app/services/nearby.py
COPY --chown=1001:0 backend/services/app_weather.py /app/services/app_weather.py
COPY --chown=1001:0 backend/services/app_push.py /app/services/app_push.py
COPY --chown=1001:0 backend/services/car_alerts.py /app/services/car_alerts.py
COPY --chown=1001:0 backend/services/openclaw_channel.py /app/services/openclaw_channel.py
COPY --chown=1001:0 backend/services/fetchers/news.py /app/services/fetchers/news.py
COPY --chown=1001:0 backend/config/news_feeds.json /app/config/news_feeds.json
RUN python -c "import compileall, sys; sys.exit(not compileall.compile_dir('/app/services', quiet=1) or not compileall.compile_dir('/app/routers', quiet=1) or not compileall.compile_file('/app/auth.py', quiet=1) or not compileall.compile_file('/app/main.py', quiet=1))"
USER backenduser
