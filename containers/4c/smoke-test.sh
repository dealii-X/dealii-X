#!/usr/bin/env bash
set -euo pipefail

for application in 4C post_processor post_monitor; do
  libraries=$(LD_LIBRARY_PATH=/opt/4c/lib ldd "/opt/4c/bin/$application")
  if grep 'not found' <<< "$libraries"; then
    printf 'Missing shared library for %s\n' "$application" >&2
    exit 1
  fi
done

work=$(mktemp -d)
trap 'rm -rf -- "$work"' EXIT
cd "$work"
export OPENBLAS_NUM_THREADS=1 OMP_NUM_THREADS=1
for ranks in 1 3; do
  printf '4C reference lung with %s MPI rank(s)\n' "$ranks"
  if ! mpirun --oversubscribe -np "$ranks" \
    4C /opt/4c/share/dealiix/reference-lung.4C.yaml "lung-$ranks" > "lung-$ranks.log" 2>&1 ||
    ! grep -Fx 'OK (18)' "lung-$ranks.log"; then
    tail -n 120 "lung-$ranks.log" >&2
    exit 1
  fi
done
