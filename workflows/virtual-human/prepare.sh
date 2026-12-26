#!/usr/bin/env bash
set -euo pipefail

workflow=$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd -P)
cd "$workflow/../.."
state="$PWD/.dealiix-tutorial"
paper_root=${VH_PAPER_ROOT:-"$HOME/dealii-X/virtual-human/detailed-campaign"}

install_release_archive() {
  local catalog=$1 archive destination
  archive=$(jq -er '.filename | sub("\\.tar\\.gz$"; "")' "$workflow/$catalog.json") || return
  destination="$state/assets/$archive"
  python3 -B "$workflow/fetch-demo-assets.py" "$destination" --catalog "$catalog" || return
  printf '%s\n' "$destination"
}

./scripts/tutorial-init.sh
brain_context=()
if [[ -n ${VH_BRAIN_APP_DIR:-} ]]; then
  brain_context=(--brain-source "$VH_BRAIN_APP_DIR")
fi
workflow_mode=${VH_WORKFLOW_MODE:-demo}
case "$workflow_mode" in
  demo)
    "$workflow/fetch-demo-media.sh"
    if [[ -n ${VH_BRAIN_RUNTIME_IMAGE:-} ]]; then
      brain_context=(--brain-image "$VH_BRAIN_RUNTIME_IMAGE")
    elif [[ -z ${VH_BRAIN_APP_DIR:-} ]]; then
      brain_source=$(install_release_archive brain-driver)
      brain_context=(--brain-source "$brain_source")
    fi
    if [[ -n ${VH_DEMO_ASSETS:-} ]]; then
      demo_assets=$VH_DEMO_ASSETS
      python3 -B "$workflow/fetch-demo-assets.py" "$demo_assets" --verify-only
    else
      demo_assets=$(install_release_archive demo-assets)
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
