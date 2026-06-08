#!/bin/bash
set -e

IMAGE=ghcr.io/ewasjon/enl-tunnel
TAG=${1:-latest}
HASH=$(git rev-parse --short HEAD)

docker buildx build \
    --pull \
    --platform linux/arm64 \
    -f Dockerfile \
    -t ${IMAGE}:${TAG} \
    -t ${IMAGE}:${HASH} \
    --push \
    .

echo "Pushed ${IMAGE}:${TAG} and ${IMAGE}:${HASH}"
