#!/usr/bin/env bash
set -euo pipefail

tag=$STAGING_TAG-$ARCH
publisher="$GITHUB_SERVER_URL/$GITHUB_REPOSITORY"

# Use the Docker Engine builder so dependent builds can use images in the
# local store. Only push the architecture images once the build and test pass.
build_component() {
  local component=$1 repository=$2 dockerfile=$3 revision
  shift 3
  local context="sources/$component"
  revision=$(git -C "$context" rev-parse HEAD)
  docker build --platform "linux/$ARCH" --tag "$IMAGE/$component:$tag" \
    --file "$context/$dockerfile" \
    --label "org.opencontainers.image.source=$publisher" \
    --label "org.opencontainers.image.revision=$revision" \
    --label "org.dealii-x.upstream.source=$GITHUB_SERVER_URL/$repository" \
    "$@" "$context"
}

# Reject older recipes that would silently ignore the selected SDK images.
for arg in CORAL_IMAGE METRIC_FLOW_X_IMAGE; do
  if ! grep -Eq "^ARG ${arg}([=[:space:]]|$)" sources/immersx/Dockerfile; then
    printf 'The selected ImmersX revision needs a Dockerfile accepting %s.\n' "$arg" >&2
    exit 1
  fi
done

coral_image="$IMAGE/coral:$tag"
metric_flow_x_image="$IMAGE/metric-flow-x:$tag"
immersx_image="$IMAGE/immersx:$tag"

# Discard intermediate build layers on this runner while keeping tagged images.
build_component coral 2listic/coral Dockerfile
docker builder prune --all --force
build_component metric-flow-x luca-heltai/metric-flow-x Dockerfile
docker builder prune --all --force
build_component immersx luca-heltai/immersx Dockerfile \
  --build-arg "CORAL_IMAGE=$coral_image" \
  --build-arg "METRIC_FLOW_X_IMAGE=$metric_flow_x_image"
docker builder prune --all --force

build_component dealiix-platform 2listic/dealiiX-platform docker/platform.Dockerfile
build_component coral-visualizer 2listic/coral-visualizer Dockerfile

docker build --platform "linux/$ARCH" --tag "$IMAGE:$tag" \
  --build-arg "IMMERSX_IMAGE=$immersx_image" \
  --label "org.opencontainers.image.source=$publisher" \
  --label "org.opencontainers.image.revision=$GITHUB_SHA" \
  --label "org.opencontainers.image.base.name=$immersx_image" \
  --label "org.dealii-x.coral-visualizer=$IMAGE/coral-visualizer:$tag" \
  --label "org.dealii-x.platform=$IMAGE/dealiix-platform:$tag" containers/execution
