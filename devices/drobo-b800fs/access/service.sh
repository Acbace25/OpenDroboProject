#!/bin/sh
#
# dropbear SSH service

. /etc/service.subr

prog_dir="$(dirname "$(realpath "$0")")"

name="dropbear"
version="2015.67.2"
description="SSH service"
framework_version="2.1"
pidfile="/tmp/DroboApps/dropbear/pid.txt"
depends=""
webui=""

# backwards compatibility
if [ -z "${FRAMEWORK_VERSION:-}" ] && [ -f "${prog_dir}/service.subr" ]; then
  # homelab 2026-12-21: original sourced ${prog_dir}/service.subr unconditionally.
  # The B800fs framework doesn't set FRAMEWORK_VERSION and the app ships no
  # bundled service.subr, so `.` (a POSIX special built-in) failed to open the
  # file and the non-interactive shell EXITED before start_service -> dropbear
  # never launched (.servicerc never created). /etc/service.subr is already
  # sourced above, so guard this on the bundled file actually existing.
  . "${prog_dir}/service.subr"
  framework_version="2.0"
fi

start() {
  if [ ! -f /etc/init.d/enable_dropbear ] || \
     echo "$(md5sum "${prog_dir}/enable_dropbear")" | md5sum -c -s --; then
   cp "${prog_dir}/enable_dropbear" "/etc/init.d/enable_dropbear"
  fi
  export DROPBEAR_PORT=22
  export DROPBEAR_PIDFILE="${pidfile}"
  /etc/init.d/enable_dropbear
}

case "$1" in
  start)    start_service ;;
  stop)     stop_service  ;;
  restart)  stop_service ; sleep 3 ; start_service ;;
  status)   status ;;
  *)   echo "Usage: $0 [start|stop|restart|status]" ; exit 1 ;;
esac
