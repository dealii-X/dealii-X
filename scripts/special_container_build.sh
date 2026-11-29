#!/usr/bin/env bash
set -euo pipefail

tag=$STAGING_TAG-$ARCH
publisher="$GITHUB_SERVER_URL/$GITHUB_REPOSITORY"

reused_image() {
  jq -er --arg component "$1" '.[$component].source | strings' <<< "$PLAN"
}

component_image() {
  local component=$1 source digest
  source=$(reused_image "$component")
  if [[ -n "$source" ]]; then
    printf '%s\n' "$source"
    return
  fi

  # Use the actual native manifest digest, including when a staging tag is an
  # index with provenance. Downstream reuse checks the pinned image identity.
  digest=$(docker buildx imagetools inspect "$IMAGE/$component:$tag" --format '{{json .Manifest}}' |
    jq -er --arg arch "$ARCH" '
      if .manifests then
        .manifests[] | select(.platform.os == "linux" and .platform.architecture == $arch) | .digest
      else .digest end | select(test("^sha256:[0-9a-f]{64}$"))
    ')
  printf '%s/%s@%s\n' "$IMAGE" "$component" "$digest"
}

build_component() {
  local component=$1 repository=$2 dockerfile=$3 revision source
  shift 3
  source=$(reused_image "$component")
  if [[ -n "$source" ]]; then return; fi

  local context="sources/$component"
  revision=$(git -C "$context" rev-parse HEAD)
  docker build --platform "linux/$ARCH" --tag "$IMAGE/$component:$tag" \
    --file "$context/$dockerfile" \
    --label "org.opencontainers.image.source=$publisher" \
    --label "org.opencontainers.image.revision=$revision" \
    --label "org.dealii-x.upstream.source=$GITHUB_SERVER_URL/$repository" \
    "$@" "$context"
  docker push "$IMAGE/$component:$tag"
  case "$component" in
    coral|metric-flow-x|immersx) docker builder prune --all --force ;;
  esac
}

immersx_source=$(reused_image immersx)
if [[ -z "$immersx_source" ]]; then
  # Reject older recipes that would silently ignore the selected SDK images.
  for arg in CORAL_IMAGE METRIC_FLOW_X_IMAGE; do
    if ! grep -Eq "^ARG ${arg}([=[:space:]]|$)" sources/immersx/Dockerfile; then
      printf 'The selected ImmersX revision needs a Dockerfile accepting %s.\n' "$arg" >&2
      exit 1
    fi
  done
  build_component coral 2listic/coral Dockerfile
  build_component metric-flow-x luca-heltai/metric-flow-x Dockerfile
  coral_image=$(component_image coral)
  metric_flow_x_image=$(component_image metric-flow-x)
  build_component immersx luca-heltai/immersx Dockerfile \
    --build-arg "CORAL_IMAGE=$coral_image" \
    --build-arg "METRIC_FLOW_X_IMAGE=$metric_flow_x_image" \
    --label "io.github.luca-heltai.immersx.coral-image=$coral_image" \
    --label "io.github.luca-heltai.immersx.metric-flow-x-image=$metric_flow_x_image"
fi

build_component dealiix-platform 2listic/dealiiX-platform docker/platform.Dockerfile
build_component coral-visualizer 2listic/coral-visualizer Dockerfile

execution_source=$(reused_image execution)
if [[ -z "$execution_source" ]]; then
  immersx_image=$(component_image immersx)
  docker build --platform "linux/$ARCH" --tag "$IMAGE:$tag" \
    --build-arg "IMMERSX_IMAGE=$immersx_image" \
    --label "org.opencontainers.image.source=$publisher" \
    --label "org.opencontainers.image.revision=$GITHUB_SHA" \
    --label "org.opencontainers.image.base.name=$immersx_image" containers/execution
  bash scripts/test_execution_container.sh "$IMAGE:$tag"
  docker push "$IMAGE:$tag"
fi
