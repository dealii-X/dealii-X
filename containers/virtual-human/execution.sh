#!/bin/sh
set -eu
/usr/local/bin/register-host-key coral-ssh-slurm
exec /usr/local/bin/dealiix-execution "$@"
