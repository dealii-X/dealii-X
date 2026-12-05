#!/usr/bin/env bash
set -euo pipefail

workflow=$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd -P)
if [[ $# != 1 || ! -f "$1/package.json" ]]; then
  printf 'Usage: %s /path/to/dealiiX-platform\n' "$0" >&2
  exit 2
fi
platform=$(cd "$1" && pwd -P)

"$workflow/start.sh" --prepare-only
"$workflow/compose.sh" -f "$workflow/compose.electron.yaml" up --no-build -d --wait electron-backend

state=$(cd "$workflow/../../.dealiix-tutorial" && pwd -P)
shared="$state/shared-data/virtual-human"
export ELECTRON_USERDATA="$state/electron-dev"
export DEALIIX_BACKEND_COMMAND
DEALIIX_BACKEND_COMMAND=$(jq -cn --arg command "$workflow/electron-backend.sh" '[$command]')
export DEALIIX_CONFIGURATION="$shared/backend.config.json"
export DEALIIX_SETTINGS_PRESET="$state/electron-dev-preset.json"
visualizer=$("$workflow/compose.sh" port coral-visualizer 8080)
jq -n --arg url "http://$visualizer" '{settings:{urlVisualizer:$url}}' > "$DEALIIX_SETTINGS_PRESET"
printf 'Network: %s/virtual-human.network.json\n' "$shared"

cd "$platform"
if [[ ! -x node_modules/.bin/electron ]]; then
  npm ci
fi
exec npm run dev
