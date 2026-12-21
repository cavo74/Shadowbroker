#!/bin/sh
# Rebuild the self-host backend image from the fork checkout (run in the repo root).
#   deploy/selfhost/build-backend.sh <rollback-tag-suffix>
set -eu
TAG=shadowbroker-backend-selfhosted
SUFFIX=${1:-prev}
docker tag "$TAG:slovakia" "$TAG:slovakia-$SUFFIX"
docker build -q -f deploy/selfhost/backend-flatten.Dockerfile --build-arg SOURCE_IMAGE="$TAG:slovakia-$SUFFIX" -t "$TAG:flatbase" .
docker build -q -f deploy/selfhost/backend-overlay.Dockerfile --build-arg BASE_IMAGE="$TAG:flatbase" -t "$TAG:slovakia" .
docker image inspect -f 'layers: {{len .RootFS.Layers}}' "$TAG:slovakia"
