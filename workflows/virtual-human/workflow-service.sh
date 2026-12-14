#!/usr/bin/env bash
set -euo pipefail

workflow=$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd -P)
revision=${VH_WORKFLOW_SERVICE_REV:-bf21c82194c139cba64b5e2fdd83dfd58481c290}
cache="$workflow/.workflow-services"
service="$cache/$revision-runtime"
entry=tools/orchestrator/orchestrator

if [[ ${1:-} == --prepare ]]; then
  if [[ -x "$service/$entry" ]]; then
    exit 0
  fi
  mkdir -p "$cache"
  scratch=$(mktemp -d "$cache/.download.XXXXXX")
  trap 'rm -rf "$scratch"' EXIT
  mkdir "$scratch/source"
  platform="$workflow/../../tools/dealiiX-platform"
  if [[ -f "$platform/$entry" ]] && git -C "$platform" cat-file -e "$revision^{commit}" 2>/dev/null; then
    git -C "$platform" archive "$revision" tools/orchestrator schemas |
      tar --exclude=tools/orchestrator/examples -xf - -C "$scratch/source"
  else
    archive="$scratch/platform.tar.gz"
    curl --fail --location --silent --show-error --retry 3 \
      "https://codeload.github.com/2listic/dealiiX-platform/tar.gz/$revision" -o "$archive"
    archive_root="dealiiX-platform-$revision"
    tar --exclude="*/tools/orchestrator/examples" -xzf "$archive" -C "$scratch/source" --strip-components=1 \
      "$archive_root/tools/orchestrator" "$archive_root/schemas"
  fi
  test -x "$scratch/source/$entry"
  python3 - "$scratch/source" "$service" <<'PY'
import errno
import os
import sys

try:
    os.rename(sys.argv[1], sys.argv[2])
except OSError as error:
    if error.errno not in (errno.EEXIST, errno.ENOTEMPTY):
        raise
PY
  test -x "$service/$entry"
  exit 0
fi

# Older images have PyYAML in the system Python, outside the backend venv.
if [[ -d /usr/lib/python3/dist-packages/yaml ]] && ! python3 -c 'import yaml' 2>/dev/null; then
  packages=$(python3 -c 'import sysconfig; print(sysconfig.get_path("purelib"))')
  export PYTHONPATH="$packages:/usr/lib/python3/dist-packages${PYTHONPATH:+:$PYTHONPATH}"
fi

exec "$service/$entry" "$@"
