#!/bin/sh
set -eu
ln -s "$2" cell.msh 2>/dev/null || test "$(readlink cell.msh)" = "$2"
exec /opt/exadg/bin/alveolar_hex "$1"
