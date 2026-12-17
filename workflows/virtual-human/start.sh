#!/usr/bin/env bash
set -euo pipefail

workflow=$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd -P)
cd "$workflow/../.."

compose="$workflow/compose.sh"
service=dealiix-platform
extra_compose=()
case ${1:-} in
  "") exec "$workflow/start-electron.sh" ;;
  --help)
    printf 'Usage: %s [--prepare-only]\n' "$0"
    printf 'Starts native Electron with Docker services. Use start-remote.sh for the Docker desktop.\n'
    exit 0
    ;;
  --prepare-only|--docker-desktop) ;;
  --electron-backend)
    service=electron-backend
    extra_compose=(-f "$workflow/compose.electron.yaml")
    ;;
  *) printf 'Usage: %s [--prepare-only]\n' "$0" >&2; exit 2 ;;
esac

if [[ ${VH_WORKFLOW_MODE:-demo} == demo ]]; then
  export VH_PULMONARY_DOCKER=${VH_PULMONARY_DOCKER:-1}
  if [[ -z ${VH_BRAIN_RUNTIME_IMAGE:-} && -z ${VH_BRAIN_APP_DIR:-} ]]; then
    brain_image=dealiix/virtual-human-execution:z-anatomy-paper-brain-coral
    if docker image inspect "$brain_image" >/dev/null 2>&1; then
      export VH_BRAIN_RUNTIME_IMAGE="$brain_image"
    fi
  fi
fi

export VH_WORKFLOW_SERVICE_REV=${VH_WORKFLOW_SERVICE_REV:-bf21c82194c139cba64b5e2fdd83dfd58481c290}

if [[ ${VH_WORKFLOW_MODE:-demo} == demo ]]; then
  export VH_NETWORK_FILE=${VH_NETWORK_FILE:-virtual-human-simple.network.json}
fi

json_command=(jq)
if [[ -n ${VH_BOOTSTRAP_IMAGE:-} ]]; then
  json_command=(docker run --rm -i "$VH_BOOTSTRAP_IMAGE" jq)
  # The generated Compose file uses absolute paths on the Docker host.
  bootstrap_mounts=(--volume "$PWD:$PWD")
  if [[ ${VH_WORKFLOW_MODE:-demo} == paper ]]; then
    export VH_PAPER_ROOT=${VH_PAPER_ROOT:-"$HOME/dealii-X/virtual-human/detailed-campaign"}
    input_variables=(VH_PAPER_ROOT)
  else
    input_variables=(VH_DEMO_ASSETS)
  fi
  if [[ ${VH_WORKFLOW_MODE:-demo} == paper || -z ${VH_BRAIN_RUNTIME_IMAGE:-} ]]; then
    input_variables+=(VH_BRAIN_APP_DIR)
  fi
  for variable in "${input_variables[@]}"; do
    if [[ -n ${!variable:-} ]]; then
      source_dir=$(cd "${!variable}" && pwd -P)
      export "$variable=$source_dir"
      if [[ $source_dir != "$PWD" ]]; then
        bootstrap_mounts+=(--volume "$source_dir:$source_dir:ro")
      fi
    fi
  done
  # ssh-keygen needs a passwd entry, and the generated files belong to the caller.
  docker run --rm \
    -e VH_WORKFLOW_MODE -e VH_NETWORK_FILE -e VH_DEMO_ASSETS -e VH_PAPER_ROOT \
    -e VH_BRAIN_APP_DIR -e VH_BRAIN_RUNTIME_IMAGE \
    "${bootstrap_mounts[@]}" "$VH_BOOTSTRAP_IMAGE" bash -ec '
      if ! getent passwd "$1" >/dev/null; then
        printf "vh-bootstrap:x:%s:%s:Virtual Human:/tmp:/bin/bash\n" "$1" "$2" >> /etc/passwd
      fi
      exec setpriv --reuid "$1" --regid "$2" --clear-groups bash "$3"
    ' bash "$(id -u)" "$(id -g)" "$workflow/prepare.sh"
else
  bash "$workflow/prepare.sh"
fi
if [[ ${1:-} == --prepare-only ]]; then
  exit 0
fi

if [[ ${VH_WORKFLOW_MODE:-demo} == demo && -n ${VH_BRAIN_RUNTIME_IMAGE:-} ]]; then
  if ! docker image inspect -- "$VH_BRAIN_RUNTIME_IMAGE" >/dev/null 2>&1; then
    docker pull -- "$VH_BRAIN_RUNTIME_IMAGE"
  fi
  if ! docker run --rm --network none --entrypoint /bin/bash "$VH_BRAIN_RUNTIME_IMAGE" -ec '
    coral=/usr/local/bin/coral-cpp-release
    if [[ ! -x "$coral" ]]; then coral=/usr/local/bin/coral-release; fi
    plugin=/opt/virtual-human-brain/lib/libvirtual_human_brain_coral.so
    test -x "$coral"
    test -r "$plugin"
    "$coral" -p "$plugin" register --registry-path /tmp/brain-coral-registry.json
    python3 -c "import json; d=json.load(open(\"/tmp/brain-coral-registry.json\")); assert \"ImmersX::BrainMetricFlowXElastodynamics::run\" in d"
  '; then
    printf 'Image %s could not register the coupled CORAL brain operation.\n' "$VH_BRAIN_RUNTIME_IMAGE" >&2
    exit 1
  fi
fi

select_pulmonary_runtime() {
  local solver=$1 requested_platform=$2 entry platform legacy image filename bytes sha256 cached
  entry=$("${json_command[@]}" -er --arg solver "$solver" '
    .[$solver] | [.platform, .legacy_image, .image, .filename, .bytes, .sha256] | @tsv
  ' < "$workflow/pulmonary-runtimes.json") || return
  IFS=$'\t' read -r platform legacy image filename bytes sha256 <<< "$entry"

  if [[ $requested_platform != "$platform" ]]; then
    printf '%s\n' "$legacy"
    return
  fi
  for cached in "$legacy" "$image"; do
    if [[ $(docker image inspect --format '{{.Os}}/{{.Architecture}}' "$cached" 2>/dev/null) == "$platform" ]]; then
      printf '%s\n' "$cached"
      return
    fi
  done

  (
    archive_dir=$(mktemp -d "$PWD/.dealiix-tutorial/.runtime-XXXXXX") || exit
    trap 'rm -rf -- "$archive_dir"' EXIT
    downloader=(python3)
    if [[ -n ${VH_BOOTSTRAP_IMAGE:-} ]]; then
      downloader=(docker run --rm --user "$(id -u):$(id -g)" --volume "$PWD:$PWD" "$VH_BOOTSTRAP_IMAGE" python3)
    fi
    printf 'Installing %s from the Virtual Human assets release.\n' "$image" >&2
    "${downloader[@]}" -B "$workflow/release_assets.py" "$archive_dir/$filename" "$filename" "$bytes" "$sha256" || exit
    docker load --input "$archive_dir/$filename" >&2 || exit
    if [[ $(docker image inspect --format '{{.Os}}/{{.Architecture}}' "$image" 2>/dev/null) != "$platform" ]]; then
      printf 'The imported image %s did not provide %s.\n' "$image" "$platform" >&2
      exit 1
    fi
  ) || return
  printf '%s\n' "$image"
}

if [[ ${VH_WORKFLOW_MODE:-demo} == demo && $VH_PULMONARY_DOCKER == 1 ]]; then
  if [[ -z ${VH_FOURC_RUNTIME_IMAGE:-} ]]; then
    VH_FOURC_RUNTIME_IMAGE=$(select_pulmonary_runtime fourc "${VH_FOURC_RUNTIME_PLATFORM:-linux/amd64}")
    export VH_FOURC_RUNTIME_IMAGE
  fi
  if [[ -z ${VH_EXADG_RUNTIME_IMAGE:-} ]]; then
    VH_EXADG_RUNTIME_IMAGE=$(select_pulmonary_runtime exadg "${VH_EXADG_RUNTIME_PLATFORM:-linux/amd64}")
    export VH_EXADG_RUNTIME_IMAGE
  fi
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
build_services=$("${json_command[@]}" -r '.services | to_entries[] | select(.value.build) |
  [.key, .value.image, (.value.platform // "")] | @tsv' <<< "$config")
missing=()
while IFS=$'\t' read -r build_service image platform; do
  actual=$(docker image inspect --format '{{.Os}}/{{.Architecture}}' "$image" 2>/dev/null) || actual=
  if [[ -z "$actual" || ( -n "$platform" && "$actual" != "$platform" ) ]]; then
    missing+=("$build_service")
  fi
done <<< "$build_services"

if ! "${run_compose[@]}" pull --ignore-buildable --policy missing "${services[@]}"; then
  if [[ ${VH_PULMONARY_DOCKER:-0} == 1 ]]; then
    printf 'For unavailable pulmonary images, use docker load or set VH_FOURC_RUNTIME_IMAGE and VH_EXADG_RUNTIME_IMAGE to accessible tags.\n' >&2
  fi
  exit 1
fi
if (( ${#missing[@]} )); then
  "${run_compose[@]}" build "${missing[@]}"
fi
"${run_compose[@]}" up --no-build -d --wait "$service"

if [[ $service == dealiix-platform ]]; then
  printf '\nVirtual Human desktop: http://%s\n' "$("$compose" port dealiix-platform 6080)"
fi
printf 'Network: /app/shared-data/virtual-human/%s\n' "${VH_NETWORK_FILE:-virtual-human.network.json}"
