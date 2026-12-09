#!/bin/sh
#
# This script will set the RTC from the wall clock
# every hour.
echo "RTC is tracking NTP via PID $$"
while :
do
  /sbin/drclock --systohc
  sleep 3600
done
