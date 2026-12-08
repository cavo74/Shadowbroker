# Squash the running self-host backend image into one layer, keeping its
# runtime config. The overlay is rebuilt on top of the result, because
# building each overlay FROM the previous one hits Docker's layer limit and
# the server's daily `docker image prune -af --filter until=24h` drops base
# tags older than a day. Old fork files in the source are overwritten by the
# overlay's COPY lines.
ARG SOURCE_IMAGE=shadowbroker-backend-selfhosted:slovakia
FROM ${SOURCE_IMAGE} AS src

FROM scratch
COPY --from=src / /
ENV PATH=/root/.local/bin:/usr/local/bin:/usr/local/sbin:/usr/sbin:/usr/bin:/sbin:/bin \
    LANG=C.UTF-8 \
    PYTHON_VERSION=3.11.18 \
    UV_PROJECT_ENVIRONMENT=/usr/local \
    PLAYWRIGHT_BROWSERS_PATH=/ms-playwright \
    PRIVACY_CORE_LIB=/app/libprivacy_core.so
LABEL org.opencontainers.image.revision=7d0803988426aa7d60e9c57d529b884c9826ac83
WORKDIR /app
USER backenduser
EXPOSE 8000
ENTRYPOINT ["/app/docker-entrypoint.sh"]
CMD ["uvicorn", "main:app", "--host", "0.0.0.0", "--port", "8000", "--timeout-keep-alive", "120"]
