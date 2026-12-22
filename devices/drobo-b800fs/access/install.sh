#!/bin/sh
# install script — stage root's authorized_keys for key-based SSH.
# Added by homelab 2026-12-21; runs once as root via nasd/DroboApps.sh at boot.
prog_dir="$(dirname "$(realpath "$0")")"
HOME_DIR=/mnt/DroboFS
AK="${HOME_DIR}/.ssh/authorized_keys"
mkdir -p "${HOME_DIR}/.ssh"
if ! grep -qF -f "${prog_dir}/authorized_keys" "${AK}" 2>/dev/null; then
  cat "${prog_dir}/authorized_keys" >> "${AK}"
fi
chmod 700 "${HOME_DIR}/.ssh"
chmod 600 "${AK}"
chown -R root:root "${HOME_DIR}/.ssh" 2>/dev/null
