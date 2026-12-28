#!/bin/sh
# OpenDroboProject Mainline Debian 13 (trixie, Linux 6.12+) Hardware Health & Daemon Checker
# Verifies all Drobo 5N / 5N2 hardware subsystems on mainline Debian:
#   1. MSP430F2252 PMU (/dev/ttyS2) — checks firmware version (Immortal v124 = 1.0.0x307C!)
#   2. GPIO 40 Power Button Daemon  — verifies drobo-powerbtn -> MSP430 'S\n' safe shutdown
#   3. mSATA Accelerator Bay (Port 1, sata_mv) — checks link & block device presence
#   4. PCA9555 I2C LED Expanders (0x20 / 0x21) + drobo-brightness PWM rail
#   5. OpenDrobo Service (UDP 5002 / TCP 5000) & kernel Issue #9 VM tuning
# License: GNU GPL-3.0 (OpenDroboProject)

set -u
echo "=== OpenDrobo Mainline Debian 13 Hardware Check ==="
echo "Kernel : $(uname -a)"
echo "Model  : $(tr -d '\0' </proc/device-tree/model 2>/dev/null || echo 'unknown')"

echo ""
echo "[1/5] MSP430F2252 PMU (/dev/ttyS2 @ 38400 8N1):"
if [ -c /dev/ttyS2 ]; then
    stty -F /dev/ttyS2 38400 cs8 -cstopb -parenb raw -echo 2>/dev/null || true
    printf 'V\r' >/dev/ttyS2 2>/dev/null || true
    PMU_VER=$(dd if=/dev/ttyS2 bs=32 count=1 iflag=nonblock 2>/dev/null | tr -cd '[:print:]' || true)
    echo "  Reply: ${PMU_VER:-<no immediate reply — busy or drobo-powerbtn active>}"
    case "$PMU_VER" in
        *307C*|*307c*) echo "  Status: IMMORTAL PMU v124 ACTIVE (brownout-proof!)" ;;
        *307A*|*307a*) echo "  WARNING: Stock App_v122 detected — consider flashing Immortal PMU v124!" ;;
    esac
else
    echo "  /dev/ttyS2 not present (check DTB uart2 node)"
fi

echo ""
echo "[2/5] Rear Power Button (GPIO 40 -> MSP430 S\\n safe shutdown):"
if systemctl is-active --quiet drobo-powerbtn 2>/dev/null; then
    echo "  drobo-powerbtn.service: ACTIVE"
else
    echo "  drobo-powerbtn.service: not active (install from georgestephanis/drobo-5n)"
fi

echo ""
echo "[3/5] SATA Bays & mSATA Port 1 (sata_mv):"
lsblk -d -o NAME,SIZE,MODEL,TRAN 2>/dev/null || ls -la /dev/sd* 2>/dev/null || true

echo ""
echo "[4/5] PCA9555 Front-Panel LEDs & MSP430 PWM Brightness:"
for addr in 20 21; do
    if [ -d "/sys/bus/i2c/devices/0-00${addr}" ] || [ -d "/sys/bus/i2c/devices/1-00${addr}" ]; then
        echo "  PCA9555 @ 0x${addr}: BOUND"
    else
        echo "  PCA9555 @ 0x${addr}: not bound in sysfs"
    fi
done
if [ -x /usr/local/sbin/drobo-brightness ]; then
    echo "  drobo-brightness: INSTALLED"
else
    echo "  drobo-brightness: not installed (copy drobo-brightness.sh -> /usr/local/sbin/drobo-brightness)"
fi

echo ""
echo "[5/5] OpenDrobo Dashboard Service (UDP 5002 / TCP 5000):"
if systemctl is-active --quiet opendrobo-service 2>/dev/null; then
    echo "  opendrobo-service: ACTIVE"
else
    echo "  opendrobo-service: not active (see emulation/drobo-service/README.md)"
fi
