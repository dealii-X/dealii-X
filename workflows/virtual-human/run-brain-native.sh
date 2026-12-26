#!/usr/bin/env bash
set -euo pipefail

workflow=$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd -P)
parameters=${1:?Supply the brain PRM}
inputs=${2:?Supply the brain atlas and MPI input manifest}
native_graph=${3:?Supply the native Coral graph}

ranks=$(python3 - "$inputs" <<'PY'
import json
import sys
from pathlib import Path

rank_count = json.loads(Path(sys.argv[1]).read_text())["mpi_ranks"]
if type(rank_count) is not int or rank_count < 1:
    raise ValueError("Invalid MPI rank count in the atlas manifest")
print(rank_count)
PY
)

export OMP_NUM_THREADS=1 OPENBLAS_NUM_THREADS=1 DEAL_II_NUM_THREADS=1
exec "${VH_DEMO_MPIRUN:-mpirun}" --bind-to none --map-by slot:OVERSUBSCRIBE \
  -np "$ranks" /bin/bash "$workflow/solve-brain-coral.sh" "$parameters" "$native_graph"
