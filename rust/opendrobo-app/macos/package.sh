#!/bin/bash
# Build a native, ad-hoc signed OpenDrobo.app and preserve its bundle in a ZIP.
set -euo pipefail

if [[ $(uname -s) != Darwin ]]; then
    echo 'Build OpenDrobo.app on macOS with Rust and Xcode Command Line Tools.' >&2
    exit 1
fi
cd "$(dirname "$0")/../.."

# Compile the embedded shaders at runtime; no separate Metal toolchain required.
cargo build --release --locked -p opendrobo-app --features gpui/runtime_shaders --target-dir target
pkg=$(cargo pkgid --locked -p opendrobo-app)
version=${pkg##*[@#]}
version=${version%%[-+]*}
binary=target/release/opendrobo-app
arch=$(lipo -archs "$binary")
archive="OpenDrobo-macOS-$arch.zip"

stage=$(mktemp -d "$PWD/target/opendrobo.XXXXXXXX")
trap 'rm -rf "$stage"' EXIT
app="$stage/OpenDrobo.app"
icons="$stage/OpenDrobo.iconset"
mkdir -p "$app/Contents/MacOS" "$app/Contents/Resources" "$icons"
install -m 755 "$binary" "$app/Contents/MacOS/OpenDrobo"

for size in 16 32 128 256 512; do
    base="$icons/icon_${size}x${size}"
    sips -Z "$size" opendrobo-app/macos/OpenDrobo.png --out "$base.png" >/dev/null
    sips -Z "$((2 * size))" opendrobo-app/macos/OpenDrobo.png --out "$base@2x.png" >/dev/null
done
iconutil -c icns "$icons" -o "$app/Contents/Resources/OpenDrobo.icns"

cat > "$app/Contents/Info.plist" <<EOF
<?xml version="1.0" encoding="UTF-8"?>
<!DOCTYPE plist PUBLIC "-//Apple//DTD PLIST 1.0//EN" "http://www.apple.com/DTDs/PropertyList-1.0.dtd">
<plist version="1.0">
<dict>
    <key>CFBundleIdentifier</key><string>org.opendroboproject.OpenDrobo</string>
    <key>CFBundleName</key><string>OpenDrobo</string>
    <key>CFBundleExecutable</key><string>OpenDrobo</string>
    <key>CFBundleIconFile</key><string>OpenDrobo.icns</string>
    <key>CFBundlePackageType</key><string>APPL</string>
    <key>CFBundleShortVersionString</key><string>$version</string>
    <key>CFBundleVersion</key><string>$version</string>
    <key>NSHighResolutionCapable</key><true/>
</dict>
</plist>
EOF
plutil -lint "$app/Contents/Info.plist"
codesign --force --sign - --timestamp=none "$app"
ditto -c -k --sequesterRsrc --keepParent "$app" "$stage/$archive"

# Test the actual download, not just the staging tree. --list-themes exits before
# opening a window, contacting a daemon, or creating any local pools.
ditto -x -k "$stage/$archive" "$stage/unpacked"
restored="$stage/unpacked/OpenDrobo.app"
codesign --verify --strict "$restored"
"$restored/Contents/MacOS/OpenDrobo" --list-themes
mv "$stage/$archive" "target/$archive"
echo "Built $PWD/target/$archive"
