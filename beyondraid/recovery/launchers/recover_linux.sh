#!/usr/bin/env bash
# OpenDroboProject — Linux External Caddy Read-Only Recovery & Stage 4A Mount Launcher
set -euo pipefail

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
REPO_ROOT="$(cd "${SCRIPT_DIR}/../../.." && pwd)"
cd "${REPO_ROOT}"

PYTHON_BIN="${PYTHON_BIN:-python3}"
if ! command -v "${PYTHON_BIN}" >/dev/null 2>&1; then
    echo "[ERROR] python3 (3.10+) not found in PATH." >&2
    exit 1
fi

echo "==========================================================================="
echo "  OpenDroboProject — Strictly Read-Only External Caddy Recovery (Linux)"
echo "==========================================================================="
if [[ "${EUID}" -ne 0 ]]; then
    echo "  TIP: Run with sudo (sudo $0) to access live /dev/sd* caddy drives"
    echo "       and mount read-only /dev/nbd0 block devices!"
fi
echo "==========================================================================="
echo

echo "[Step 1] Scanning plugged-in physical drives for BeyondRAID packs..."
"${PYTHON_BIN}" -m beyondraid.recovery live-scan || true
echo

while true; do
    echo "Choose a read-only recovery action:"
    echo "  [1] Stage 4A: Mount Plugged-In Caddy via Read-Only NBD (/dev/nbd0 -> /mnt/opendrobo)"
    echo "  [2] Stage 4A: Start Read-Only Virtual Drive Server (NBD :10809 + WebDAV :8089)"
    echo "  [3] Launch Desktop Recovery GUI (browse & copy files visually, ext4 & NTFS)"
    echo "  [4] Re-Scan Plugged-In Drives"
    echo "  [0] Exit"
    read -r -p "Select option [1]: " CHOICE
    CHOICE="${CHOICE:-1}"

    case "${CHOICE}" in
        1)
            if [[ "${EUID}" -ne 0 ]]; then
                echo "[!] Option 1 needs root (sudo) for modprobe nbd + nbd-client + mount -o ro."
                continue
            fi
            if ! command -v nbd-client >/dev/null 2>&1; then
                echo "[!] nbd-client not installed. Install via: sudo apt install nbd-client"
                echo "    (Or use Option 2 for zero-dependency WebDAV/browser mounting!)"
                continue
            fi
            MNT_DIR="/mnt/opendrobo"
            NBD_DEV="/dev/nbd0"
            mkdir -p "${MNT_DIR}"
            modprobe nbd max_part=16
            echo "[+] Starting OpenDrobo Stage 4A Read-Only NBD server..."
            "${PYTHON_BIN}" -m beyondraid.recovery mount --live-disks --mode nbd --nbd-port 10809 &
            SRV_PID=$!
            cleanup_nbd() {
                echo
                echo "[+] Unmounting and detaching ${NBD_DEV}..."
                umount "${MNT_DIR}" 2>/dev/null || true
                nbd-client -d "${NBD_DEV}" 2>/dev/null || true
                kill "${SRV_PID}" 2>/dev/null || true
                wait "${SRV_PID}" 2>/dev/null || true
            }
            trap cleanup_nbd INT TERM
            sleep 2
            nbd-client 127.0.0.1 10809 "${NBD_DEV}" -r -N drobo
            sleep 1
            partprobe "${NBD_DEV}" 2>/dev/null || true
            # Auto-pick the largest partition (skips Windows 16 MiB MSR on Drobo 5D!)
            PART_DEV="$(lsblk -nrpo NAME,SIZE -b "${NBD_DEV}" | awk 'NR>1' | sort -k2 -nr | head -n1 | awk '{print $1}')"
            if [[ -n "${PART_DEV}" ]]; then
                echo "[+] Mounting ${PART_DEV} strictly READ-ONLY at ${MNT_DIR}..."
                if mount -o ro,noload "${PART_DEV}" "${MNT_DIR}" 2>/dev/null || mount -o ro "${PART_DEV}" "${MNT_DIR}"; then
                    echo "[OK] Mounted read-only at: ${MNT_DIR}"
                    echo "     Copy your files out now. Press ENTER (or Ctrl+C) to unmount cleanly."
                    read -r _
                else
                    echo "[!] Auto-mount failed (filesystem may be HFS+/APFS/exFAT — install hfsprogs/ntfs-3g)."
                    echo "    Block device is STILL live & read-only at ${PART_DEV}! Press ENTER to detach."
                    read -r _
                fi
            else
                echo "[!] No partitions detected automatically. Raw LUN is live at ${NBD_DEV}. Press ENTER to detach."
                read -r _
            fi
            cleanup_nbd
            trap - INT TERM
            ;;
        2)
            "${PYTHON_BIN}" -m beyondraid.recovery mount --live-disks
            ;;
        3)
            "${PYTHON_BIN}" -m beyondraid.recovery gui
            ;;
        4)
            "${PYTHON_BIN}" -m beyondraid.recovery live-scan || true
            ;;
        0)
            exit 0
            ;;
        *)
            echo "Invalid option."
            ;;
    esac
    echo
done
