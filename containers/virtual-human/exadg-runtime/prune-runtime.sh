#!/bin/bash
set -euo pipefail

export LD_LIBRARY_PATH=/opt/exadg/lib

# The SDK installed deal.II locally. Its external runtime dependencies
# must survive the removal of the SDK and the distribution's deal.II.
runtime_packages=$(
  ldd /opt/exadg/bin/alveolar_hex /usr/sbin/sshd /usr/bin/mpirun |
    awk '$2 == "=>" && $3 ~ /^\/(usr\/)?lib\// && $3 !~ /^\/usr\/local\// { print $3 }' |
    sed 's@^/usr/@@; s@^/@@' | sort -u |
    while IFS= read -r library; do
      library=$(readlink -f "/usr/$library")
      dpkg-query -S "$library" 2>/dev/null || dpkg-query -S "${library#/usr}"
    done | sed 's@: /.*@@' | sort -u
)
sdk_packages=$(
  apt-mark showmanual |
    awk '/-dev$/ || /^(cmake|g\+\+|gcc|git|ninja-build|numdiff|python-is-python3|python3|python3-matplotlib|python3-pybind11|python3-scipy|software-properties-common|wget)$/'
)
apt-mark auto $sdk_packages >/dev/null
apt-mark manual openmpi-bin libprrte-bin openssh-server openssh-client $runtime_packages >/dev/null
if [[ ${1:-} == --simulate ]]; then
  apt-get -s --purge autoremove
  exit
fi
DEBIAN_FRONTEND=noninteractive apt-get -y --purge autoremove

# These local SDK files have no package owner.
rm -rf /usr/local/include /usr/local/lib/cmake /usr/local/lib/mold \
  /usr/local/lib/python3.14 /usr/local/examples /root/.cache /root/.ssh \
  /var/lib/apt/lists/* /var/cache/apt/archives/* /tmp/*
rm -f /usr/local/lib/libdeal_II.g.so* /usr/local/{summary,detailed}.log \
  /usr/local/bin/{clang-format,ld.mold,mold,register-host-key,ssh-worker} \
  /etc/ssh/ssh_host_* /var/log/{apt/*,dpkg.log,alternatives.log}

install -d /usr/local/share/exadg
dpkg-query -W -f='${binary:Package}\t${Version}\t${source:Package}\t${source:Version}\n' |
  sort > /usr/local/share/exadg/runtime-packages.tsv
ldd /opt/exadg/bin/alveolar_hex > /tmp/exadg-ldd
if grep -F 'not found' /tmp/exadg-ldd; then
  exit 1
fi
rm /tmp/exadg-ldd
