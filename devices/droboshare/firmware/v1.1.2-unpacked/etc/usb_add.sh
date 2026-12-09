#!/bin/sh
#
MOD_PATH=/lib/modules
RT73_DRIVER=rt73.ko
RT2870_DRIVER=rt2870sta.ko

#echo "$0: Device: devpath=$1" > /dev/console

if [ ! -f /sys/${1}/idProduct ]
then
	exit 0
fi

PRODUCT=`cat /sys/${1}/idProduct`

if [ -z ${PRODUCT} ]
then
	exit 0
fi

MAKER=`cat /sys/${1}/manufacturer`

echo "Device ${PRODUCT} from ${MAKER} detected" > /dev/console

if [ ${PRODUCT} = "1723" ]
then
	DRIVER=${RT73_DRIVER}
fi

if [ ${PRODUCT} = "2870" ]
then
	DRIVER=${RT2870_DRIVER}
fi

if [ -z ${DRIVER} ]
then
	# Not a device we are interested in today.
	exit 0
fi

echo "Loading ${DRIVER} driver" > /dev/console

if [ ! -f ${MOD_PATH}/${DRIVER} ]
then
	# Driver is missing, we are borked!
	echo "Can't find ${MOD_PATH}/${DRIVER}, ABORTING" > /dev/console 
	exit -1
fi
	
insmod ${MOD_PATH}/${DRIVER}
STATUS=$?
	
if [ ${STATUS} -ne 0 ]
then
	# Something went wrong. Oops!
	echo "Something went wrong during load, status=${STATUS}" > /dev/console
	exit ${STATUS}
fi
	
echo "SUCCESSFULLY LOADED ${MOD_PATH}/${DRIVER}" > /dev/console 
