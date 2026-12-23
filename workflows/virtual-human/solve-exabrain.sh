#!/bin/sh
set -eu

test "$#" -eq 1
ln -s -- "$1" parameters.prm 2>/dev/null || test "$(readlink parameters.prm)" = "$1"
exec /app/shared-data/virtual-human/runtime/exabrain/nonlinear-poro-viscoelasticity
