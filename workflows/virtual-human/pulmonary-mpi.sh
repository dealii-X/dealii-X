#!/usr/bin/env bash
set -euo pipefail

if [[ $# -lt 4 || $1 != -np || ! $2 =~ ^[1-9][0-9]*$ ]]; then
  printf 'Expected -np followed by the rank count and a pulmonary solver\n' >&2
  exit 2
fi
ranks=$2
case "$3" in
  /opt/virtual-human/solve-fourc.sh)
    [[ $# == 5 && $4 == lung.4C.yaml && $5 == lung ]] || exit 2
    stage=fourc
    ;;
  /opt/virtual-human/solve-alveolar.sh)
    [[ $# == 4 && $4 == input.json ]] || exit 2
    stage=exadg
    ;;
  *) printf 'The requested executable is outside the pulmonary workflow\n' >&2; exit 2 ;;
esac
directory=$(pwd -P)
if [[ ! $directory =~ ^/app/shared-data/virtual-human/[a-zA-Z0-9._/-]+$ ]]; then
  printf 'Expected a stage directory in the shared Virtual Human workspace\n' >&2
  exit 2
fi

exec ssh -T -i /tutorial-ssh/id_ed25519 -o BatchMode=yes -o IdentitiesOnly=yes \
  -o StrictHostKeyChecking=yes -o "UserKnownHostsFile=/run/tutorial-pulmonary/$stage" \
  "root@pulmonary-$stage" "run $ranks $directory"
