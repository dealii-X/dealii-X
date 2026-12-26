#!/bin/sh
set -eu
ln -s "$1" lung.4C.yaml 2>/dev/null || test "$(readlink lung.4C.yaml)" = "$1"
exec /usr/local/bin/4C lung.4C.yaml lung
