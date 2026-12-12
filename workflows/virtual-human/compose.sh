#!/usr/bin/env bash
set -euo pipefail

root=$(cd "$(dirname "${BASH_SOURCE[0]}")/../.." && pwd -P)
artifact="$root/workflows/virtual-human/compose.special.json"
tag=platform-pr277-8d982c0-compatible
cd "$root"

json_command=(jq)
git_command=(git)
if [[ -n ${VH_BOOTSTRAP_IMAGE:-} ]]; then
  json_command=(docker run --rm -i "$VH_BOOTSTRAP_IMAGE" jq)
  git_command=(docker run --rm --volume "$root:$root:ro" "$VH_BOOTSTRAP_IMAGE" git -c "safe.directory=$root")
fi
VH_PLATFORM_UI_REV=$("${git_command[@]}" -C "$root" rev-parse --verify HEAD:tools/dealiiX-platform 2>/dev/null) || VH_PLATFORM_UI_REV=
images=$("${json_command[@]}" -er --arg tag "$tag" '
  [.services["coral-ssh-slurm"].image, .services["dealiix-platform"].image]
  | select(all(contains(":" + $tag + "@sha256:")))
  | @tsv' < "$artifact")
IFS=$'\t' read -r VH_EXECUTION_IMAGE VH_PLATFORM_IMAGE <<< "$images"

export VH_EXECUTION_IMAGE VH_PLATFORM_IMAGE VH_PLATFORM_UI_REV
export CORAL_SSH_PORT=${CORAL_SSH_PORT:-2223}
export VISUALIZER_PORT=${VISUALIZER_PORT:-8009}
export PLATFORM_PORT=${PLATFORM_PORT:-6081}
pulmonary=()
if [[ ${VH_PULMONARY_DOCKER:-0} == 1 ]]; then
  pulmonary=(-f "$root/workflows/virtual-human/compose.pulmonary.yaml")
fi

exec docker compose --project-directory "$root" --project-name "${COMPOSE_PROJECT_NAME:-dealiix-virtual-human-paper}" \
  -f "$artifact" -f "$root/compose.virtual-human.yaml" -f "$root/.dealiix-tutorial/paper-mounts.json" \
  ${pulmonary[@]+"${pulmonary[@]}"} "$@"
