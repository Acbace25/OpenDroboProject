#!/bin/sh
#
# This script arranges for the drivers for any USB WiFi dongles present
# during system startup to be loaded.
#

# Simply find in the sys FS device path for platform ID files and pass
# them to the udev hot plug back-end handler.
#
HOTPLUG=/etc/usb_add.sh
PATH_ROOT=devices/platform

if [ ! -x ${HOTPLUG} ]
then
	echo "Hotplug script ${HOTPLUG} missing"
	exit 1
fi

if [ ! -d /sys/${PATH_ROOT} ]
then
	echo "Sys FS not configured in a way this script understands"
	exit 2
fi

cd /sys

find ${PATH_ROOT} -type d -exec ${HOTPLUG} {} \;
