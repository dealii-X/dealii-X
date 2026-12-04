#!/bin/sh
set -eu
host=$1
directory=/app/shared-data/virtual-human/known-hosts
install -d "$directory"
ssh-keygen -A
temporary=$(mktemp "$directory/$host.XXXXXX")
read -r algorithm key comment </etc/ssh/ssh_host_ed25519_key.pub
printf '%s %s %s\n' "$host" "$algorithm" "$key" >"$temporary"
chmod 644 "$temporary"
mv -f "$temporary" "$directory/$host"
