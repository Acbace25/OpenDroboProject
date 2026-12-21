#!/usr/bin/env bash
set -euo pipefail
# Turnkey installer for mainline Debian 13 on real Drobo 5N / 5N2 hardware (`george-debian-drobo-5n`).
# Installs OpenDrobo Legacy Hardware & BeyondRAID Service (`drobo-svc`) as a systemd unit!

if [[ $EUID -ne 0 ]]; then
  echo "Please run as root (sudo bash install_debian_drobo5n.sh)" >&2
  exit 1
fi

MODEL="${1:-5n}"
SRC_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
REPO_ROOT="$(cd "${SRC_DIR}/../.." && pwd)"
DST_DIR="/opt/opendrobo-legacy-service"

echo "[1/4] Installing OpenDrobo Legacy Service to ${DST_DIR} (model=${MODEL})..."
mkdir -p "${DST_DIR}"
cp -r "${SRC_DIR}"/*.py "${DST_DIR}/"
mkdir -p "${DST_DIR}/beyondraid"
cp -r "${REPO_ROOT}/beyondraid/recovery" "${DST_DIR}/beyondraid/"

echo "[2/4] Configuring systemd service /etc/systemd/system/opendrobo-legacy.service..."
sed "s/--model 5n/--model ${MODEL}/g" "${SRC_DIR}/systemd/opendrobo-legacy.service" \
  > /etc/systemd/system/opendrobo-legacy.service

echo "[3/4] Enabling and starting opendrobo-legacy.service..."
systemctl daemon-reload
systemctl enable opendrobo-legacy.service
systemctl restart opendrobo-legacy.service

echo "[4/4] Done! Check live status with:"
echo "  systemctl status opendrobo-legacy.service"
echo "  curl -s http://127.0.0.1:8095/api/status"
