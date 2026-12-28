#!/usr/bin/env bash
# ==============================================================================
# OpenDrobo Universal Linux NAS Appliance Installer
# Works on: Netgear ReadyNAS OS 6 (Debian ARMv7/x86_64), OpenMediaVault,
#           Proxmox, Debian/Ubuntu Server, Raspberry Pi OS, TrueNAS SCALE VM
#
# SAFE BY DEFAULT: Never wipes or formats any physical disk automatically!
# License: GNU GPL-3.0 (OpenDroboProject)
# ==============================================================================
set -euo pipefail

INSTALL_DIR="${INSTALL_DIR:-/opt/opendrobo}"
CONFIG_DIR="/etc/opendrobo"
CONFIG_FILE="${CONFIG_DIR}/appliance.json"
MODE="${1:-obr1}"
MODEL="${2:-5n}"

if [[ "${EUID:-$(id -u)}" -ne 0 ]]; then
    echo "ERROR: Please run as root (e.g. sudo bash $0 [obr1|legacy-ro] [5n|5n2|b800fs])" >&2
    exit 1
fi

if ! command -v python3 >/dev/null 2>&1; then
    echo "ERROR: python3 is required (Python 3.8+)." >&2
    echo "  Debian / ReadyNAS OS 6 / OMV: apt-get update && apt-get install -y python3" >&2
    exit 1
fi

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
REPO_SRC="$(cd "${SCRIPT_DIR}/../.." && pwd)"

echo "=== OpenDrobo Universal Linux NAS Appliance Installer ==="
echo "  Source Repo : ${REPO_SRC}"
echo "  Install Dir : ${INSTALL_DIR}"
echo "  Mode        : ${MODE}"
echo "  Drobo Model : ${MODEL}"
echo ""

# 1. Stage repository cleanly into /opt/opendrobo (skip if already running from there)
if [[ "${REPO_SRC}" != "${INSTALL_DIR}" ]]; then
    mkdir -p "${INSTALL_DIR}"
    if command -v rsync >/dev/null 2>&1; then
        rsync -a --delete --exclude '.git' --exclude 'target' "${REPO_SRC}/" "${INSTALL_DIR}/"
    else
        cp -a "${REPO_SRC}/." "${INSTALL_DIR}/"
    fi
fi

# 2. Run non-destructive host doctor (checks nbd.ko, nbd-client, Samba, ReadyNAS md0, Rust OBR2)
echo "--- Host Diagnostics (opendrobo_nas_appliance.py doctor) ---"
python3 "${INSTALL_DIR}/emulation/linux-nas-appliance/opendrobo_nas_appliance.py" doctor
echo ""

# 3. Create default safe config directory & starter config (NEVER formats physical disks!)
mkdir -p "${CONFIG_DIR}" /var/lib/opendrobo /mnt/opendrobo
if [[ ! -f "${CONFIG_FILE}" ]]; then
    if [[ "${MODE}" == "legacy-ro" ]]; then
        cat > "${CONFIG_FILE}" <<EOF
{
  "mode": "legacy-ro",
  "model": "${MODEL}",
  "name": "OpenDrobo-Linux-NAS-RO",
  "disks": [],
  "nbd_port": 10809,
  "webdav_port": 8088,
  "iscsi_port": null
}
EOF
    else
        echo "[INFO] Creating safe starter mixed-size .img demo pool under /var/lib/opendrobo ..."
        for spec in "bay0:16" "bay1:24" "bay2:32" "bay3:48"; do
            name="${spec%%:*}"
            mb="${spec##*:}"
            img="/var/lib/opendrobo/${name}_${mb}m.img"
            if [[ ! -f "${img}" ]]; then
                truncate -s "${mb}M" "${img}"
            fi
        done
        python3 "${INSTALL_DIR}/emulation/linux-nas-appliance/opendrobo_nas_appliance.py" init \
            --disks /var/lib/opendrobo/bay0_16m.img \
                    /var/lib/opendrobo/bay1_24m.img \
                    /var/lib/opendrobo/bay2_32m.img \
                    /var/lib/opendrobo/bay3_48m.img \
            --redundancy 1 \
            --model "${MODEL}" \
            --name "OpenDrobo-Linux-NAS" \
            --config "${CONFIG_FILE}"
    fi
fi

# 4. Install systemd service (or SysV init script on older embedded Linux / legacy ReadyNAS)
if command -v systemctl >/dev/null 2>&1 && [[ -d /run/systemd/system ]]; then
    python3 "${INSTALL_DIR}/emulation/linux-nas-appliance/opendrobo_nas_appliance.py" emit-systemd \
        --install-dir "${INSTALL_DIR}" \
        --config "${CONFIG_FILE}" \
        > /etc/systemd/system/opendrobo-nas-appliance.service
    systemctl daemon-reload
    systemctl enable --now opendrobo-nas-appliance.service
    echo "[OK] Installed & started systemd service: opendrobo-nas-appliance.service"
    systemctl --no-pager status opendrobo-nas-appliance.service || true
else
    cat > /etc/init.d/opendrobo-nas <<EOF
#!/bin/sh
### BEGIN INIT INFO
# Provides:          opendrobo-nas
# Required-Start:    \$network \$local_fs
# Required-Stop:     \$network \$local_fs
# Default-Start:     2 3 4 5
# Default-Stop:      0 1 6
# Short-Description: OpenDrobo Universal Linux NAS Appliance
### END INIT INFO
case "\$1" in
  start)
    nohup /usr/bin/python3 ${INSTALL_DIR}/emulation/linux-nas-appliance/opendrobo_nas_appliance.py run --config ${CONFIG_FILE} >/var/log/opendrobo-nas.log 2>&1 &
    echo \$! > /var/run/opendrobo-nas.pid
    ;;
  stop)
    [ -f /var/run/opendrobo-nas.pid ] && kill -INT "\$(cat /var/run/opendrobo-nas.pid)" 2>/dev/null || true
    rm -f /var/run/opendrobo-nas.pid
    ;;
  *)
    echo "Usage: \$0 {start|stop}"
    exit 1
    ;;
esac
EOF
    chmod +x /etc/init.d/opendrobo-nas
    echo "[OK] Installed SysV init script: /etc/init.d/opendrobo-nas (start with: /etc/init.d/opendrobo-nas start)"
fi

echo ""
echo "=== Next Steps ==="
echo "1. Open Official Drobo Dashboard (or OpenDrobo Web Dashboard) on your LAN — your NAS now appears as a Drobo!"
echo "2. To mount your OBR1 pool locally via Linux NBD (if nbd.ko is available):"
echo "     modprobe nbd max_part=8 && nbd-client 127.0.0.1 10810 /dev/nbd0 -N obr1"
echo "3. To use real spare drives instead of the starter .img pool, run:"
echo "     python3 ${INSTALL_DIR}/emulation/linux-nas-appliance/opendrobo_nas_appliance.py init --disks /dev/sdX1 /dev/sdY1 --redundancy 1 --confirm-format --config ${CONFIG_FILE}"
echo "   (WARNING on Netgear ReadyNAS OS 6: NEVER overwrite /dev/md0 OS partitions!)"
