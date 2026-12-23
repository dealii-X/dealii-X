#!/bin/sh
set -eu

solver=${1:-}
shift
case "$solver" in
    fourc)
        test "$#" -eq 1
        cp -- "$1" lung.4C.yaml
        exec /opt/virtual-human/pulmonary-mpi.sh -np "${FOURC_RANKS:-4}" \
            /opt/virtual-human/solve-fourc.sh lung.4C.yaml lung
        ;;
    exadg)
        test "$#" -eq 2
        cp -- "$1" input.json
        cp -- "$2" cell.msh
        exec /opt/virtual-human/pulmonary-mpi.sh -np "${EXADG_RANKS:-2}" \
            /opt/virtual-human/solve-alveolar.sh input.json
        ;;
    *)
        printf 'Expected the fourc or exadg solver\n' >&2
        exit 2
        ;;
esac
