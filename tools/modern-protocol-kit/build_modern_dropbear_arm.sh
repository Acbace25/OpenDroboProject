#!/usr/bin/env bash
# OpenDrobo Modern Protocol Upgrade Kit — Static ARMv5TE Dropbear Builder
# Builds a self-contained modern Dropbear (Ed25519 + ChaCha20-Poly1305) binary
# for legacy Drobo FS (1.2.7) and Drobo B800fs (2.1.8) Linux 2.6.22.18 units.
#
# Usage:
#   bash tools/modern-protocol-kit/build_modern_dropbear_arm.sh --out ./dist/dropbearmulti
#
# Requirements on build host (Linux / WSL):
#   curl, tar, make, and an ARMv5TE static cross-compiler (default: arm-linux-musleabi-gcc
#   or arm-linux-gnueabi-gcc).

set -euo pipefail

DROPBEAR_VER="${DROPBEAR_VER:-2024.86}"
ARCH="${ARCH:-armv5te}"
OUT_BIN="${OUT_BIN:-./dropbearmulti}"
CROSS_PREFIX="${CROSS_PREFIX:-arm-linux-musleabi-}"
WORK_DIR="${WORK_DIR:-/tmp/opendrobo-dropbear-build}"

while [[ $# -gt 0 ]]; do
  case "$1" in
    --version) DROPBEAR_VER="$2"; shift 2 ;;
    --arch) ARCH="$2"; shift 2 ;;
    --cross-prefix) CROSS_PREFIX="$2"; shift 2 ;;
    --out) OUT_BIN="$2"; shift 2 ;;
    --help|-h)
      echo "Usage: $0 [--version 2024.86] [--arch armv5te] [--cross-prefix arm-linux-musleabi-] [--out ./dropbearmulti]"
      exit 0
      ;;
    *) echo "Unknown argument: $1" >&2; exit 2 ;;
  esac
done

CC="${CROSS_PREFIX}gcc"
STRIP="${CROSS_PREFIX}strip"

if ! command -v "$CC" >/dev/null 2>&1; then
  echo "[ERROR] Cross-compiler '$CC' not found in PATH." >&2
  echo "        Install arm-linux-musleabi toolchain (e.g. musl.cc) or pass --cross-prefix arm-linux-gnueabi-" >&2
  exit 1
fi

mkdir -p "$WORK_DIR"
cd "$WORK_DIR"

TARBALL="dropbear-${DROPBEAR_VER}.tar.bz2"
if [[ ! -f "$TARBALL" ]]; then
  echo "[1/4] Downloading Dropbear ${DROPBEAR_VER}..."
  curl -fsSL "https://matt.ucc.asn.au/dropbear/releases/${TARBALL}" -o "$TARBALL"
fi

rm -rf "dropbear-${DROPBEAR_VER}"
tar -xjf "$TARBALL"
cd "dropbear-${DROPBEAR_VER}"

cat > localoptions.h <<'EOF'
/* OpenDrobo Modern Protocol Kit — Lean Ed25519 + ChaCha20-Poly1305 for ARMv5TE */
#define DROPBEAR_ED25519 1
#define DROPBEAR_CHACHA20POLY1305 1
#define DROPBEAR_CURVE25519 1
#define DROPBEAR_RSA 1
#define DROPBEAR_ECDSA 0
#define DROPBEAR_DSS 0
#define DROPBEAR_3DES 0
#define DROPBEAR_SHA1_HMAC 0
#define DROPBEAR_SHA1_96_HMAC 0
#define DROPBEAR_SMALL_CODE 1
#define DO_HOST_LOOKUP 0
#define DROPBEAR_SFTPSERVER 1
EOF

echo "[2/4] Configuring Dropbear ${DROPBEAR_VER} for ${ARCH} (static)..."
CFLAGS="-Os -march=${ARCH} -static -ffunction-sections -fdata-sections" \
LDFLAGS="-static -Wl,--gc-sections" \
./configure \
  --host="${CROSS_PREFIX%-}" \
  --disable-zlib \
  --disable-utmp \
  --disable-utmpx \
  --disable-wtmp \
  --disable-wtmpx \
  --disable-lastlog \
  --enable-static

echo "[3/4] Compiling dropbearmulti (dropbear + dropbearkey + dbclient + scp)..."
make -j"$(nproc 2>/dev/null || echo 2)" PROGRAMS="dropbear dbclient dropbearkey scp" MULTI=1 STATIC=1

echo "[4/4] Stripping and installing to ${OUT_BIN}..."
"$STRIP" dropbearmulti || true
mkdir -p "$(dirname "$OUT_BIN")"
cp dropbearmulti "$OUT_BIN"
ls -lh "$OUT_BIN"
echo "[OK] Built modern static Dropbear ${DROPBEAR_VER} (${ARCH}) -> ${OUT_BIN}"
