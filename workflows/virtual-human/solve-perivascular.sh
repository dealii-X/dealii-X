#!/bin/sh
set -eu

test "$#" -eq 5
# Each MPI rank enters the same stage directory. Make the links idempotent.
stage_input() {
    ln -s -- "$1" "$2" 2>/dev/null || test "$(readlink "$2")" = "$1"
}

stage_input "$2" forcing.csv
stage_input "$3" forcing.csv.reference
stage_input "$4" forcing.csv.selection
stage_input "$5" annulus.inp
mkdir -p output
exec "${VH_PERIVASCULAR_EXECUTABLE:-/app/shared-data/virtual-human/runtime/exabrain/perivascular-replay}" 1 "$1"
