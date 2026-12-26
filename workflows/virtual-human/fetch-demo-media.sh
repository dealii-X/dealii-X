#!/usr/bin/env bash
# Install the dashboard previews and the heart rendering scene next to the organ workflows.
set -euo pipefail

workflow=$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd -P)
exec python3 -B "$workflow/fetch-demo-assets.py" \
  "$workflow/networks/explicit-pipelines/demo-media" --catalog demo-media "$@"
