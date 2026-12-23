#!/usr/bin/env bash
set -euo pipefail

workflow=$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd -P)
coral=${VH_CORAL_EXECUTABLE:-/usr/local/bin/coral-cpp-release}
if [[ -z ${VH_CORAL_EXECUTABLE:-} && ! -x "$coral" ]]; then
  coral=/usr/local/bin/coral-release
fi
plugin=${VH_BRAIN_CORAL_PLUGIN:-/opt/virtual-human-brain/lib/libvirtual_human_brain_coral.so}
parameters=$(realpath "${1:?Supply the checked brain PRM}")
native_graph=$(realpath "${2:-$workflow/brain-coral.network.json}")

if [[ ! -x "$coral" || ! -r "$plugin" ]]; then
  printf 'The CORAL runtime or coupled ImmersX brain plugin is missing: %s %s\n' "$coral" "$plugin" >&2
  exit 2
fi

# Platform launches MPI. Each rank sees the same run directory and parameter
# file. The first rank installs the link and later ranks verify its target.
if ! ln -s "$parameters" brain-coral.prm 2>/dev/null; then
  if [[ ! -L brain-coral.prm || $(readlink brain-coral.prm) != "$parameters" ]]; then
    printf 'A different brain-coral.prm already exists in %s\n' "$PWD" >&2
    exit 2
  fi
fi
exec "$coral" -p "$plugin" run "$native_graph" --touch-dir status
