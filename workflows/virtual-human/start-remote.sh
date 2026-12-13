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

export VH_BOOTSTRAP_IMAGE=dealiix/virtual-human-bootstrap:1
if ! docker image inspect "$VH_BOOTSTRAP_IMAGE" >/dev/null 2>&1; then
  docker build --tag "$VH_BOOTSTRAP_IMAGE" - < "$workflow/bootstrap.Dockerfile"
fi
if [[ $# == 0 ]]; then
  set -- --docker-desktop
fi
exec "$workflow/start.sh" "$@"
