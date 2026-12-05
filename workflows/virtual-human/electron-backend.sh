#!/usr/bin/env bash
set -euo pipefail

workflow=$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd -P)
shared=$(cd "$workflow/../../.dealiix-tutorial/shared-data" && pwd -P)
if [[ ${1:-} == --configuration ]]; then
  config=${2:?Missing configuration path}
  shift 2
  if [[ "$config" != "$shared/"* ]]; then
    printf 'Backend configuration must be inside %s\n' "$shared" >&2
    exit 2
  fi
  set -- --configuration "/app/shared-data/${config#"$shared/"}" "$@"
fi

exec "$workflow/compose.sh" -f "$workflow/compose.electron.yaml" exec -T \
  -e DEALIIX_REGISTRY_PROGRESS electron-backend \
  /opt/workflow-service/tools/orchestrator/orchestrator "$@"
