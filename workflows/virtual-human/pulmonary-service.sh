#!/usr/bin/env bash
set -euo pipefail

stage=$VH_PULMONARY_STAGE
case "$stage" in
  fourc) command=(/usr/local/bin/4C lung.4C.yaml lung) ;;
  exadg) command=(/opt/exadg/bin/alveolar_hex input.json) ;;
  *) exit 2 ;;
esac
test -x "${command[0]}"

if [[ ${1:-} == serve ]]; then
  config=/run/tutorial-pulmonary-ssh
  install -d -m 700 "$config" /run/sshd
  if [[ ! -s "$config/host" ]]; then
    ssh-keygen -q -t ed25519 -N '' -f "$config/host" </dev/null
  fi
  ssh-keygen -y -f "$config/host" > "$config/host.pub"
  public_key=$(cat /run/tutorial-user-key.pub)
  printf 'restrict,command="/bin/bash /opt/virtual-human/pulmonary-service.sh" %s\n' "$public_key" \
    > "$config/authorized_keys"
  chmod 600 "$config/authorized_keys"
  read -r algorithm key _ < "$config/host.pub"
  marker=$(mktemp "/run/tutorial-pulmonary/$stage.XXXXXX")
  printf 'pulmonary-%s %s %s\n' "$stage" "$algorithm" "$key" > "$marker"
  chmod 644 "$marker"
  mv -f "$marker" "/run/tutorial-pulmonary/$stage"
  exec /usr/sbin/sshd -D -e -f /dev/null -h "$config/host" \
    -o "AuthorizedKeysFile=$config/authorized_keys" -o PermitRootLogin=prohibit-password \
    -o PasswordAuthentication=no -o KbdInteractiveAuthentication=no -o DisableForwarding=yes \
    -o "SetEnv=VH_PULMONARY_STAGE=$stage"
fi

if [[ ! ${SSH_ORIGINAL_COMMAND:-} =~ ^run\ ([1-9][0-9]*)\ (/app/shared-data/virtual-human/[a-zA-Z0-9._/-]+)$ ]]; then
  printf 'Invalid pulmonary solver request\n' >&2
  exit 2
fi
ranks=${BASH_REMATCH[1]}
cd -- "${BASH_REMATCH[2]}"
[[ $(pwd -P) == /app/shared-data/virtual-human/* ]] || exit 2
export OMP_NUM_THREADS=1 OPENBLAS_NUM_THREADS=1 DEAL_II_NUM_THREADS=1
export OMPI_ALLOW_RUN_AS_ROOT=1 OMPI_ALLOW_RUN_AS_ROOT_CONFIRM=1
exec mpirun --bind-to none --oversubscribe -np "$ranks" "${command[@]}"
