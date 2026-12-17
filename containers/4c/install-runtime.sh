#!/usr/bin/env bash
set -euo pipefail

# Both standalone 4C and the Coral execution image use Noble's OpenMPI.
# Private 4C solver libraries are selected only in the executable launcher.
. /etc/os-release
[[ "${VERSION_CODENAME:-}" == noble ]]
apt-get -o Acquire::Retries=3 update
apt-get -o Acquire::Retries=3 install -y --no-install-recommends \
  openmpi-bin libblas3 liblapack3 libcln6 libhdf5-openmpi-hl-100t64 libmetis5 \
  libmumps-5.6t64 libnetcdf19t64 libparmetis4.0 libscalapack-openmpi2.2 libumfpack6 libvtk9.1t64
rm -rf /var/lib/apt/lists/*
for application in 4C post_processor post_monitor; do
  ln -s /opt/4c/share/dealiix/run-4c.sh "/usr/local/bin/$application"
done
