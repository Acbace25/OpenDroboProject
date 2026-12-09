#!/bin/sh
#
# This script will set the wall clock from NTP and then
# arrange for NTP to lock the clock to the network time
# source. If the clock is successfully set we also launch
# a script to update the RTC with the wall clock time once
# per hour.
# If the wall clock is reasonable when this script is called
# all our work is done in the background. If the wall clock is
# not already set then we block until NTP times out.
#
# First, check the clock.
# We assume anything in the 21st century is a valid date.
echo -n "RTC has date: "
date | fgrep 200
if [ $? -eq 0 ]
then
  # Date was good, we'll work in the background
  echo "Date set from RTC looks reasonable"
  BACKGROUND="&"
else
  echo "Date set from RTC looks bad, we'll wait for NTP"
fi

# Now try to set the clock from NTP.
/bin/ntpclient -s -i 15 -h pool.ntp.org > /dev/null 2>&1 ${BACKGROUND}
if [ $? -eq 0 ]
then
  # Clock set was good, spawn clock tracker processes.
  /bin/ntpclient -l -h pool.ntp.org > /dev/null 2>&1 &
  /usr/local/lock_rtc_to_wall_clock.sh &
else
  echo "*** WARNING: NTP unavailable, time not being tracked ***"
fi

# We're done.
echo -n "Date now set to: "
date
exit 0
