#!/bin/sh
# drobo-brightness: control master PWM front-panel LED brightness (0..31) & Night Mode on Drobo 5N / 5N2!
#
# Solves the "PCA9555 has no PWM, so brightness can't be set" limitation in mainline Debian 13:
# all 17 front-panel LEDs share a master PWM dimming rail driven by the TI MSP430F2252 PMU over
# `/dev/ttyS2` (38400 8N1) via `LT00`..`LT31` (target), `LDnn` (default), and `LA.` (actual).
#
# Usage:
#   drobo-brightness status        # query actual & target PWM level (LA. / LT.)
#   drobo-brightness night         # LT00 (Night Mode: all 17 front LEDs dark!)
#   drobo-brightness day           # LT25 (stock Drobo brightness)
#   drobo-brightness 0..31         # set exact PWM level (0=dark, 25=stock, 31=max)
set -eu

PMU_BIN="/usr/local/sbin/drobo-pmu"
send_pmu() {
  if [ -x "$PMU_BIN" ]; then
    "$PMU_BIN" "$1"
  else
    stty -F /dev/ttyS2 38400 cs8 -cstopb -parenb raw -echo -ixon -ixoff -crtscts clocal 2>/dev/null
    printf '%s\n' "$1" > /dev/ttyS2
  fi
}

arg="${1:-status}"
case "$arg" in
  status)
    send_pmu "LA."
    send_pmu "LT."
    ;;
  night|off)
    send_pmu "LT00"
    ;;
  day|default)
    send_pmu "LT25"
    ;;
  max)
    send_pmu "LT31"
    ;;
  *)
    case "$arg" in
      ''|*[!0-9]*) echo "usage: $0 [status|night|day|max|0..31]" >&2; exit 2 ;;
    esac
    if [ "$arg" -lt 0 ] || [ "$arg" -gt 31 ]; then
      echo "brightness must be 0..31 (got $arg)" >&2
      exit 2
    fi
    lvl=$(printf '%02d' "$arg")
    send_pmu "LT${lvl}"
    ;;
esac
