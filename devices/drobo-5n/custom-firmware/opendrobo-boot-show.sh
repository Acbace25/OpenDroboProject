#!/bin/sh
# OpenDroboProject 5N / 5N2 Boot LED Show Script (`/usr/local/bin/opendrobo-boot-show.sh`)
# Reads persistent `/var/opendrobo/boot_show.conf` presets:
#   PRESET=cylon | knight | pulse | solid | off
#   DURATION_SEC=60
#   BRIGHTNESS=50       (1..64 MSP430 PWM scale)
#   STEP_DELAY=1        (tenths of a second / integer sleep fallback)
#
# Exits cleanly after DURATION_SEC and restores stock BeyondRAID drive-health LEDs
# (zero resident memory overhead after boot!).
# License: GNU GPL-3.0 (OpenDroboProject)

CONF="/var/opendrobo/boot_show.conf"
PRESET="cylon"
DURATION_SEC=60
BRIGHTNESS=50

if [ -f "$CONF" ]; then
    # shellcheck disable=SC1090
    . "$CONF"
fi

ESA="/usr/bin/esa"
[ -x "$ESA" ] || exit 0

case "$PRESET" in
    off|OFF|none|0)
        exit 0
        ;;
esac

restore_leds() {
    "$ESA" ledseq capacity stop >/dev/null 2>&1 || true
    "$ESA" ledseq power stop >/dev/null 2>&1 || true
    "$ESA" ledtest bays restore >/dev/null 2>&1 || "$ESA" ledtest bays 1fff >/dev/null 2>&1 || true
    "$ESA" ledLevel 50 >/dev/null 2>&1 || true
}
trap restore_leds EXIT INT TERM

"$ESA" ledLevel "$BRIGHTNESS" >/dev/null 2>&1 || true

START_TS=$(date +%s 2>/dev/null || echo 0)
END_TS=$((START_TS + DURATION_SEC))

case "$PRESET" in
    cylon)
        # Classic 5-bay green Larson scanner (0 -> 4 -> 0)
        PATTERNS="0001 0004 0010 0040 0100 0040 0010 0004"
        ;;
    knight)
        # Knight Rider red scanner across all 5 bays
        PATTERNS="0002 0008 0020 0080 0200 0080 0020 0008"
        ;;
    pulse)
        # Breathing amber/green pulse across all 5 bays
        PATTERNS="0155 03ff 02aa 03ff"
        ;;
    solid)
        # Steady all-green welcome hold for DURATION_SEC
        "$ESA" ledtest bays 0155 >/dev/null 2>&1 || true
        sleep "$DURATION_SEC"
        exit 0
        ;;
    *)
        PATTERNS="0001 0004 0010 0040 0100 0040 0010 0004"
        ;;
esac

while :; do
    NOW_TS=$(date +%s 2>/dev/null || echo "$END_TS")
    [ "$NOW_TS" -ge "$END_TS" ] && break
    for pat in $PATTERNS; do
        "$ESA" ledtest bays "$pat" >/dev/null 2>&1 || true
        usleep 120000 2>/dev/null || sleep 1
        NOW_TS=$(date +%s 2>/dev/null || echo "$END_TS")
        [ "$NOW_TS" -ge "$END_TS" ] && break
    done
done

exit 0
