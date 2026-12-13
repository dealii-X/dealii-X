#!/usr/bin/env bash
set -euo pipefail

workflow=$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd -P)
cd "$workflow/../.."
state="$PWD/.dealiix-tutorial"
paper_root=${VH_PAPER_ROOT:-"$HOME/dealii-X/virtual-human/detailed-campaign"}

./scripts/tutorial-init.sh
brain_context=()
if [[ -n ${VH_BRAIN_APP_DIR:-} ]]; then
  brain_context=(--brain-source "$VH_BRAIN_APP_DIR")
fi
workflow_mode=${VH_WORKFLOW_MODE:-demo}
case "$workflow_mode" in
  demo)
    if [[ -n ${VH_BRAIN_RUNTIME_IMAGE:-} ]]; then
      brain_context=(--brain-image "$VH_BRAIN_RUNTIME_IMAGE")
    fi
    if [[ -n ${VH_DEMO_ASSETS:-} ]]; then
      demo_assets=$VH_DEMO_ASSETS
      python3 -B "$workflow/fetch-demo-assets.py" "$demo_assets" --verify-only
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
