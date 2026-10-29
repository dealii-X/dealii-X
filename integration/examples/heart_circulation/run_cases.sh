#!/usr/bin/env bash
set -euo pipefail
directory=$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)
for condition in normal_pressure severe_hypertension; do
  "${PYTHON:-python3}" "$directory/workflow.py" adan56 --case "$condition" "$@"
done
