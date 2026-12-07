#!/usr/bin/env bash
set -euo pipefail

workflow=$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd -P)
state="$(cd "$workflow/../.." && pwd -P)/.dealiix-tutorial"
platform=${1:-"$state/platform-frontend"}
if [[ $# -gt 1 ]]; then
  printf 'Usage: %s [/path/to/dealiiX-platform]\n' "$0" >&2
  exit 2
fi
if [[ $# == 0 && ! -e "$platform" ]]; then
  mkdir -p "$state"
  source="$workflow/../../tools/dealiiX-platform"
  if [[ -f "$source/package.json" ]]; then
    git clone --single-branch "$source" "$platform"
  else
    git clone --single-branch --branch python-contract-desktop \
      https://github.com/2listic/dealiiX-platform.git "$platform"
  fi
fi
if [[ ! -f "$platform/package.json" ]]; then
  printf 'Platform checkout not found at %s\n' "$platform" >&2
  exit 2
fi
platform=$(cd "$platform" && pwd -P)

cd "$platform"
if [[ ! -x node_modules/.bin/electron ]]; then
  npm ci --cache "$state/npm-cache"
fi

"$workflow/start.sh" --prepare-only
"$workflow/compose.sh" -f "$workflow/compose.electron.yaml" up --no-build --no-recreate -d --wait electron-backend
printf '%s\n' '{"version":1,"operation":"describe"}' |
  "$workflow/electron-backend.sh" exchange |
  node "$workflow/check-electron-backend.cjs" "$platform"

shared="$state/shared-data/virtual-human"
export ELECTRON_USERDATA="$state/electron-dev"
export DEALIIX_BACKEND_COMMAND
DEALIIX_BACKEND_COMMAND=$(jq -cn --arg command "$workflow/electron-backend.sh" '[$command]')
export DEALIIX_CONFIGURATION="$shared/backend.config.json"
export DEALIIX_SETTINGS_PRESET="$state/electron-dev-preset.json"
visualizer=$("$workflow/compose.sh" port coral-visualizer 8080)
jq -n --arg url "http://$visualizer" '{settings:{urlVisualizer:$url}}' > "$DEALIIX_SETTINGS_PRESET"
printf 'Network: %s/virtual-human.network.json\n' "$shared"

exec npm run dev
