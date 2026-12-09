#!/bin/sh
# hostname MARVELL_LINUX
# Now we use a script to set the Hostname
# based on the netbios name in /etc/sled/sled.conf
# if it exists otherwise it is set to DroboShare
/usr/bin/setHostname
 HOME=/root

 # Set the wall clock from the RTC
 /sbin/drclock --hctosys

 insmod /lib/modules/ufsd.ko

 mount -t proc   proc /proc
 mount -t sysfs  none /sys
 mount -t tmpfs -o size=20M /dev/shm /dev/shm
 mount -t devpts none /dev/pts mode=0622

# We turn off ssh for final release
# SQA can turn it on by hand if needed
#dropbear

# Tweak the kernel VM params now.
/bin/busybox sysctl -w vm.dirty_background_ratio=3
/bin/busybox sysctl -w vm.dirty_ratio=80

# Check if the reset switch is set. If so go back to default config
/bin/MVSled_Switch

retVal=$?
echo $retVal
if [ $retVal -eq 1 ]; then
  echo !!!!!!!!!!!!!!!!!!!!!!!!!!!!!!!!!
  echo !    Factory Reset Pressed
  echo !!!!!!!!!!!!!!!!!!!!!!!!!!!!!!!!!
  rm -Rf /etc/sled
  if [ -f /var/log/sledd.log ]; then
    rm -f /var/log/sledd.log
  fi
  if [ -f /var/log/sledd-b4-boot.log ]; then
    rm -f /var/log/sledd-b4-boot.log
  fi
  if [ -f /var/log/smb.log ]; then
    rm -f /var/log/smb.log
  fi
  if [ -f /var/log/smb-b4-boot.log ]; then
    rm -f /var/log/smb-b4-boot.log
  fi
  date -s 010100001970
  /sbin/drclock --systohc
fi

# We now do the udevstart here so we can get
# /dev/random and /dev/rtc before we do anything
# else
rm -f /dev/sd*

sleep 3
udevstart
udevd --verbose &
# this makes sure that all devices show up in /dev
mdev -s

#httpd -h /usr/htdocs/

#Scan for any USB WiFi dongles.
/usr/local/boot_load_wifi_drivers.sh

# Start the network interface
/sbin/ifconfig lo 127.0.0.1

rm -f /tmp/tasks

# Save off any log files from the last boot.
 if [ -f /var/log/smb.log ]
 then
 echo Saving smb.log
 mv -f /var/log/smb.log /var/log/smb-b4-boot.log
 rm -f /var/log/smb.log
 fi

 if [ -f /var/log/sledd.log ]
 then
 echo Saving sledd.log
 mv -f /var/log/sledd.log /var/log/sledd-b4-boot.log
 fi

# print logo
uname -nrsv
cat /etc/motd
# start udhcpc on egiga0
#udhcpc -n -b -i egiga0 -s /etc/udhcpc.sh
# Setup the IP based on configuration
if [ -f /etc/sled/sled_iptype ]; then
  read inputline < /etc/sled/sled_iptype;
  echo $inputline
  if [ $inputline == "static" ]; then
    if [ -f /etc/sled/set_static_ip.sh ]; then
       /etc/sled/set_static_ip.sh
    else
      udhcpc -b -i egiga0 -s /etc/udhcpc.sh
    fi
  else
    udhcpc -b -i egiga0 -s /etc/udhcpc.sh
  fi
else
  udhcpc -b -i egiga0 -s /etc/udhcpc.sh
fi

# Bring up any WiFi interfaces, for now we only
# support DHCP on WiFi. This is temporary until
# we do the TM work. We also only support a single
# dongle at a time.
ifconfig -a | grep rausb0
if [ $? -eq 0 ]
then
  WIFI=rausb0
fi

ifconfig -a | grep ra0
if [ $? -eq 0 ]
then
  WIFI=ra0
fi

if [ ! -z ${WIFI} ]
then
  echo "Bringing up DHCP on ${WIFI} interface"
  # Up the interface and give a few seconds to join 
  # the WLAN before we start DHCP.
  ifconfig ${WIFI} up
  sleep 3
  udhcpc -b -i ${WIFI} -s /etc/udhcpc.sh
fi


sleep 3

# IMPORTANT NOTE: udhcpc doesn't deal with negative
# time in seconds from epoch so well so we don't set
# the timezone till here. But we need to redo the
# --hctosys to get the right local time after setting
# the timezone.
# Now the network is up we do the ntp setting and 
# timezone setting
export TZ='PST +8PDT,M4.1.0/2,M10.5.0/2'

# Set the wall clock from the RTC
/sbin/drclock --hctosys

#ntpclient -s -i 86400 -h pool.ntp.org  &

# Set the wall clock from NTP if we can. Note that this
# script will be blocking if the clock wasn't set from 
# the RTC. If the clock is already reasonable the time
# is updated from NTP in the background
/usr/local/set_clock_from_ntp.sh

/etc/print_serial.sh

/usr/sbin/sledd

sleep 5

# NOTE: We no longer start smbd and nmbd here anymore.
#       It will get started by sledd after it is ready.
#       This has to do with new security code which requires
#       we wait till sledd is done before starting smbd.
#smbd -s /etc/smb.conf
#nmbd -s /etc/smb.conf

#This the the log rotate for sledd
nohup /usr/bin/sleddLogRotate > /var/log/sleddLogRotate.log &

exec /bin/sh

