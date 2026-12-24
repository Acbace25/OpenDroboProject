#!/bin/sh
# Rebuild dropbear.tgz from the files in this dir. Output is git-ignored.
# Copy the result into the unit's DroboApps SMB share, then reboot.
set -e
here="$(cd "$(dirname "$0")" && pwd)"
out="${1:-$here/dropbear.tgz}"
( cd "$here" && tar czf "$out" enable_dropbear install.sh service.sh uninstall.sh update.sh authorized_keys )
echo "built $out"; sha256sum "$out" 2>/dev/null || shasum -a 256 "$out"
