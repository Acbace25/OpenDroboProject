#!/bin/sh
echo
echo
echo
echo "#########################################################"
if [ -f /version/version ]; then
  if [ -s /version/version ]; then
    echo SLED FIRMWARE VERSION IS:
    cat /version/version
  else
    echo
    echo ERROR: SLED FIRMWARE VERSION FILE IS EMTPY
    echo
  fi
else
  echo
  echo ERROR: NO SLED FIRMWARE VERSION NUMBER FILE
  echo
fi

if [ -f /serial/serial ]; then
  if [ -s /serial/serial ]; then
    echo SERIAL NUMBER IS:
    cat /serial/serial
  else
    echo ERROR: SERIAL NUMBER FILE EMTPY
    echo ERROR: SERIAL NUMBER FILE EMPTY
    echo ERROR: SERIAL NUMBER FILE EMPTY
  fi
else
  echo ERROR: NO SERIAL NUMBER FILE FOUND
  echo ERROR: NO SERIAL NUMBER FILE FOUND
  echo ERROR: NO SERIAL NUMBER FILE FOUND
fi
echo "#########################################################"
echo
echo

