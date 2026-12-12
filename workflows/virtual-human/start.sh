#!/usr/bin/env bash
set -euo pipefail

workflow=$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd -P)
cd "$workflow/../.."

state="$PWD/.dealiix-tutorial"
compose="$workflow/compose.sh"
paper_root=${VH_PAPER_ROOT:-"$HOME/dealii-X/virtual-human/detailed-campaign"}
service=dealiix-platform
extra_compose=()
case ${1:-} in
  "") ;;
  --prepare-only) ;;
  --electron-backend)
    service=electron-backend
    extra_compose=(-f "$workflow/compose.electron.yaml")
    ;;
  *) printf 'Usage: %s [--prepare-only | --electron-backend]\n' "$0" >&2; exit 2 ;;
esac

./scripts/tutorial-init.sh
brain_context=()
if [[ -n ${VH_BRAIN_APP_DIR:-} ]]; then
  brain_context=(--brain-source "$VH_BRAIN_APP_DIR")
fi
workflow_mode=${VH_WORKFLOW_MODE:-demo}
case "$workflow_mode" in
  demo)
    if [[ -n ${VH_DEMO_ASSETS:-} ]]; then
      demo_assets=$VH_DEMO_ASSETS
    else
      archive=$(jq -er '.filename | sub("\\.tar\\.gz$"; "")' "$workflow/demo-assets.json")
      demo_assets="$state/assets/$archive"
      python3 -B "$workflow/fetch-demo-assets.py" "$demo_assets"
    fi
    python3 -B "$workflow/demo_runtime.py" --assets "$demo_assets" mounts "$state/paper-mounts.json" \
      ${brain_context[@]+"${brain_context[@]}"}
    graph_mode=()
    ;;
  paper)
    python3 -B "$workflow/paper_assets.py" --root "$paper_root" mounts "$state/paper-mounts.json" \
      ${brain_context[@]+"${brain_context[@]}"}
    graph_mode=(--paper-replay)
    ;;
  *) printf 'VH_WORKFLOW_MODE must be demo or paper\n' >&2; exit 2 ;;
esac
"$workflow/workflow-service.sh" --prepare
python3 -B "$workflow/make_network.py" "$state/shared-data/virtual-human" ${graph_mode[@]+"${graph_mode[@]}"}
if [[ ${1:-} == --prepare-only ]]; then
  exit 0
fi

services=("$service" coral-ssh-slurm coral-visualizer)
if [[ ${VH_PULMONARY_DOCKER:-0} == 1 ]]; then
  services+=(pulmonary-fourc pulmonary-exadg)
fi
if [[ $service == dealiix-platform ]]; then
  services+=(prepare-examples)
fi
run_compose=("$compose" ${extra_compose[@]+"${extra_compose[@]}"})
config=$("${run_compose[@]}" config --format json "${services[@]}")
build_services=$(jq -r '.services | to_entries[] | select(.value.build) |
  [.key, .value.image, (.value.platform // "")] | @tsv' <<< "$config")
missing=()
while IFS=$'\t' read -r build_service image platform; do
  actual=$(docker image inspect --format '{{.Os}}/{{.Architecture}}' "$image" 2>/dev/null) || actual=
  if [[ -z "$actual" || ( -n "$platform" && "$actual" != "$platform" ) ]]; then
    missing+=("$build_service")
  fi
done <<< "$build_services"

"${run_compose[@]}" pull --ignore-buildable --policy missing "${services[@]}"
if (( ${#missing[@]} )); then
  "${run_compose[@]}" build "${missing[@]}"
fi
"${run_compose[@]}" up --no-build -d --wait "$service"

if [[ $service == dealiix-platform ]]; then
  printf '\nVirtual Human desktop: http://%s\n' "$("$compose" port dealiix-platform 6080)"
fi
printf 'Network: /app/shared-data/virtual-human/%s\n' "${VH_NETWORK_FILE:-virtual-human.network.json}"
