#!/usr/bin/env bash
set -euo pipefail

with_exabrain=${2:-false}
backend=$(docker run -d --hostname slurm "$1")
# The EXIT trap calls this function.
# shellcheck disable=SC2329
cleanup() {
  local status=$1
  if (( status != 0 )); then
    docker logs "$backend" || true
    docker exec "$backend" scontrol ping || true
    if docker cp "$backend:/var/log/slurm" "$RUNNER_TEMP/slurm-logs"; then
      find "$RUNNER_TEMP/slurm-logs" -type f -exec tail -n 80 {} +
    fi
  fi
  docker rm -f "$backend" >/dev/null
}
trap 'cleanup "$?"' EXIT
for ((attempt = 1; attempt <= 30; attempt++)); do
  if docker exec "$backend" ssh -i /tutorial-ssh/id_ed25519 \
    -o BatchMode=yes -o StrictHostKeyChecking=accept-new -o ConnectTimeout=2 \
    root@localhost 'coral-release --help >/dev/null && scontrol ping'; then
    timeout 60 docker exec "$backend" srun --mpi=none -n 1 /bin/true
    if [[ "$with_exabrain" == true ]]; then
      for config in Release Debug; do
        timeout 120 docker exec --user 1000:1000 "$backend" bash /opt/exabrain/share/exabrain/smoke-test.sh "$config"
      done
    fi
    exit
  fi
  if [[ "$(docker inspect --format '{{.State.Running}}' "$backend")" == false ]]; then
    exit 1
  fi
  sleep 2
done
exit 1
