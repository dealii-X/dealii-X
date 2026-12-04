#!/usr/bin/env bash
set -euo pipefail

export LD_LIBRARY_PATH=/opt/4c/lib
exec "/opt/4c/bin/${0##*/}" "$@"
