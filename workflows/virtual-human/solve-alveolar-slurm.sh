#!/bin/sh
set -eu

test "$#" -eq 2
ln -s -- "$2" cell.msh 2>/dev/null || test "$(readlink cell.msh)" = "$2"

runtime=/app/shared-data/virtual-human/runtime/exadg-slurm
libraries="$runtime/usr/lib/aarch64-linux-gnu:$runtime/usr/local/lib:$runtime/opt/exadg/lib:$runtime/lib/aarch64-linux-gnu"
export OMPI_MCA_mca_base_component_path="$runtime/usr/lib/aarch64-linux-gnu/openmpi/lib/openmpi"
export PMIX_MCA_mca_base_component_path="$runtime/usr/lib/aarch64-linux-gnu/pmix2/lib/pmix"
solver="$runtime/opt/exadg/bin/alveolar_hex"
exec "$runtime/lib/ld-linux-aarch64.so.1" --inhibit-cache --library-path "$libraries" "$solver" "$1"
