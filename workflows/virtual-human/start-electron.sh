#!/usr/bin/env bash
set -euo pipefail

workflow=$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd -P)
repo=$(cd "$workflow/../.." && pwd -P)
state="$repo/.dealiix-tutorial"
submodule=tools/dealiiX-platform
platform=${1:-"$repo/$submodule"}
if [[ $# -gt 1 ]]; then
  printf 'Usage: %s [/path/to/dealiiX-platform]\n' "$0" >&2
  exit 2
fi
pin=
if [[ $# == 0 ]] && pin=$(git -C "$repo" rev-parse --verify "HEAD:$submodule" 2>/dev/null); then
  current=
  if [[ -f "$platform/package.json" ]]; then
    current=$(git -C "$platform" rev-parse --verify HEAD)
  fi
  if [[ $current != "$pin" ]]; then
    if [[ -n $current && -n $(git -C "$platform" status --porcelain) ]]; then
      printf 'The Platform checkout at %s has local changes. Pass its path explicitly to use it.\n' "$platform" >&2
      exit 2
    fi
    if [[ $(git -C "$repo" rev-parse --verify ":$submodule") != "$pin" ]]; then
      printf 'The index pins a different Platform revision. Pass a frontend checkout explicitly.\n' >&2
      exit 2
    fi
    git -C "$repo" -c "submodule.$submodule.url=https://github.com/2listic/dealiiX-platform.git" \
      submodule update --init --checkout -- "$submodule"
  fi
fi
if [[ ! -f "$platform/package.json" ]]; then
  printf 'Platform checkout not found at %s\n' "$platform" >&2
  exit 2
fi
platform=$(cd "$platform" && pwd -P)

cd "$platform"
dependency_stamp=node_modules/.vh-package-lock.sha256
required_dependencies=
installed_dependencies=
if [[ -n $pin ]]; then
  required_dependencies=$(node -p 'require("node:crypto").createHash("sha256").update(require("node:fs").readFileSync("package-lock.json")).digest("hex")')
  if [[ -r $dependency_stamp ]]; then
    installed_dependencies=$(<"$dependency_stamp")
  fi
fi
if [[ ! -x node_modules/.bin/electron || $required_dependencies != "$installed_dependencies" ]]; then
  npm ci --cache "$state/npm-cache"
  if [[ -n $required_dependencies ]]; then
    printf '%s\n' "$required_dependencies" > "$dependency_stamp"
  fi
fi

if [[ ${VH_WORKFLOW_MODE:-demo} == demo ]]; then
  export VH_NETWORK_FILE=${VH_NETWORK_FILE:-virtual-human-simple.network.json}
fi

"$workflow/start.sh" --electron-backend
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
printf 'Network: %s/%s\n' "$shared" "${VH_NETWORK_FILE:-virtual-human.network.json}"

exec npm run dev
