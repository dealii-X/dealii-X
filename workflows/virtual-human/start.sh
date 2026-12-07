#!/usr/bin/env bash
set -euo pipefail

workflow=$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd -P)
cd "$workflow/../.."

state="$PWD/.dealiix-tutorial"
venv="$state/virtual-human-venv"
compose="$workflow/compose.sh"

./scripts/tutorial-init.sh
if [[ ! -x "$venv/bin/python" ]]; then
  python3 -m venv "$venv"
fi
"$venv/bin/python" "$workflow/campaign_assets.py"
"$workflow/workflow-service.sh" --prepare
coral_inputs="$state/shared-data/virtual-human/compute"
mkdir -p "$coral_inputs"
coral_parameters="$workflow/coupled_poisson_linked.prm"
installed_parameters="$coral_inputs/coupled_poisson_linked.prm"
if [[ ! -e "$installed_parameters" ]] ||
   cmp -s "$installed_parameters" <(sed 's/{input:mesh}/{input:bulk-grid.vtk}/' "$coral_parameters"); then
  cp "$coral_parameters" "$installed_parameters"
fi
"$venv/bin/python" "$workflow/make_network.py" "$state/shared-data/virtual-human"
if [[ ${1:-} == --prepare-only ]]; then
  exit 0
fi

config=$("$compose" --profile images config --format json)
build_services=$(jq -r '.services | to_entries[] | select(.value.build) |
  [.key, .value.image, (.value.platform // "")] | @tsv' <<< "$config")
missing=()
while IFS=$'\t' read -r service image platform; do
  actual=$(docker image inspect --format '{{.Os}}/{{.Architecture}}' "$image" 2>/dev/null) || actual=
  if [[ -z "$actual" || ( -n "$platform" && "$actual" != "$platform" ) ]]; then
    missing+=("$service")
  fi
done <<< "$build_services"

"$compose" --profile images pull --ignore-buildable --policy missing
if (( ${#missing[@]} )); then
  "$compose" --profile images build "${missing[@]}"
fi
"$compose" up --no-build -d --wait dealiix-platform

printf '\nVirtual Human desktop: http://%s\n' "$("$compose" port dealiix-platform 6080)"
printf 'Network: /app/shared-data/virtual-human/virtual-human.network.json\n'
