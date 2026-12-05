#!/bin/sh
set -eu
install -d -m 700 /root/.ssh
install -m 600 /run/tutorial-ssh/id_ed25519.pub /root/.ssh/authorized_keys
mkdir -p /run/sshd
/usr/local/bin/register-host-key "$VH_HOSTNAME"
exec /usr/sbin/sshd -D -e -o PasswordAuthentication=no -o PermitRootLogin=prohibit-password
