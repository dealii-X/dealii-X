#!/usr/bin/env bash
set -euo pipefail

workflow=$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd -P)
if [[ ${1:-} == --help && $# == 1 ]]; then
  printf 'Usage: %s [--prepare-only]\n' "$0"
  exit 0
fi
if [[ $# -gt 1 || ( $# -eq 1 && $1 != --prepare-only ) ]]; then
  printf 'Usage: %s [--prepare-only]\n' "$0" >&2
  exit 2
fi

if ! docker compose version >/dev/null 2>&1; then
  printf 'Install Docker Engine and its Compose plugin to start Virtual Human.\n' >&2
  exit 1
fi

if [[ ${VH_WORKFLOW_MODE:-demo} == demo ]]; then
  export VH_PULMONARY_DOCKER=${VH_PULMONARY_DOCKER:-1}
  if [[ -z ${VH_BRAIN_RUNTIME_IMAGE:-} && -z ${VH_BRAIN_APP_DIR:-} ]]; then
    brain_image=dealiix/virtual-human-execution:z-anatomy-paper-brain-coral
    brain_source=${VH_PAPER_ROOT:-"$workflow/../../../virtual-human/detailed-campaign"}/inputs/brain-coral-source
    if docker image inspect "$brain_image" >/dev/null 2>&1; then
      export VH_BRAIN_RUNTIME_IMAGE="$brain_image"
    elif [[ -f "$brain_source/app.cc" ]]; then
      export VH_BRAIN_APP_DIR="$brain_source"
    fi
  fi
  if [[ $# -eq 0 && -z ${VH_BRAIN_RUNTIME_IMAGE:-} && -z ${VH_BRAIN_APP_DIR:-} ]]; then
    printf 'Load the CORAL worker image, set VH_BRAIN_RUNTIME_IMAGE, or set VH_BRAIN_APP_DIR to its source.\n' >&2
    exit 1
  fi
fi

export VH_BOOTSTRAP_IMAGE=dealiix/virtual-human-bootstrap:1
if ! docker image inspect "$VH_BOOTSTRAP_IMAGE" >/dev/null 2>&1; then
  docker build --tag "$VH_BOOTSTRAP_IMAGE" - < "$workflow/bootstrap.Dockerfile"
fi
exec "$workflow/start.sh" "$@"
