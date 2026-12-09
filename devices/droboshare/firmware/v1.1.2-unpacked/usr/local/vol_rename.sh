#!/bin/sh
#
# This script will rename a volume of type NTFS, FAT32/VFAT, EXT3 or HFS+.
#
# Usage:
#
# vol_rename device_node "new volume label"
#
# e.g.
#		vol_rename /dev/sda2 "Punky-McFudbunker"
#
# The filesystem residing in the device node must be mounted and unmountable,
# i.e. Not held busy.
#

#################################################################
#
# Defines 
#

NTFS_ROOT=/proc/fs/ufsd
HFS_PLUS_ROOT=/proc/fs/hfsplus

#################################################################
#
# Usage and other helpers
#

usage ()
{

	echo "Usage:"
	echo -e '\tvol_rename device_node "new volume label"'
	echo -e '\te.g.'
	echo -e '\t\tvol_rename /dev/sda2 "Punky-McFudbunker"'
}

missing ()
{
	echo "${0}:${1} is missing"
}

#################################################################
#
# Main funcs
#
rename_ntfs ()
{
	# To rename on NTFS we simply echo the new into the proc fs so first make
	# sure the FS interface is mounted.

	procFile=${NTFS_ROOT}/`basename ${1}`/label

	if [ ! -r ${procFile} ]
	then
		echo "{0}:UFSD proc interface is missing, bad karma!"
		exit 98
	fi

	# And now the rename is trivial
	echo "${2}" > ${procFile}
	
	# Now check the new label is in place.
	newLabel=`/sbin/vol_id -l ${1}`

	if [ ! -z ${newLabel} ]
	then
		echo "${0}:NTFS in [${1}] successfully renamed to [${newLabel}]"
	else
		echo "${0}:FAILED TO RENAME NTFS in [${1}]"
	fi
}

rename_hfsplus ()
{
	# To rename on HFS+ we simply echo the new into the proc fs so first make
	# sure the FS interface is mounted.

	procFile=${HFS_PLUS_ROOT}/`basename ${1}`/vol-label

	if [ ! -r ${procFile} ]
	then
		echo "{0}:HFS+ proc interface is missing, bad karma!"
		exit 97
	fi

	# And now the rename is trivial
	echo "${2}" > ${procFile}
	
	# Now check the new label is in place.
	newLabel=`/sbin/vol_id -l ${1}`
	newLabel=`cat ${procFile}`

	if [ ! -z ${newLabel} ]
	then
		echo "${0}:NTFS in [${1}] successfully renamed to [${newLabel}]"
	else
		echo "${0}:FAILED TO RENAME HFS+ in [${1}]"
	fi
}

rename_vfat ()
{
	# To rename on vfat we call /sbin/mlabel -i device_node ::newlabel
	/sbin/mlabel -i ${1} "::${2}"
	
	# Now check the new label is in place.
	newLabel=`/sbin/vol_id -l ${1}`

	if [ ! -z ${newLabel} ]
	then
		echo "${0}:FAT32 in [${1}] successfully renamed to [${newLabel}]"
	else
		echo "${0}:FAILED TO RENAME FAT32 in [${1}]"
	fi
}

rename_ext ()
{
	# To rename on ext3 we execute /sbin/tune2fs -L new-label device_node
	/sbin/tune2fs -L "${2}" ${1}

	# Now check the new label is in place.
	newLabel=`/sbin/vol_id -l ${1}`

	if [ ! -z ${newLabel} ]
	then
		echo "${0}:EXT3 in [${1}] successfully renamed to [${newLabel}]"
	else
		echo "${0}:FAILED TO RENAME EXT3 in [${1}]"
	fi
}


#################################################################
#
# Main prog
#

# Make sure the binaries we need are present.
if [ ! -x /sbin/vol_id ]
then
	missing /sbin/vol_id
	exit 2
fi

if [ ! -x /sbin/mlabel ]
then
	missing /sbin/mlabel
	exit 2
fi

if [ ! -x /sbin/tune2fs ]
then
	missing /sbin/tune2fs
	exit 2
fi

# Validate our args.
if [ $# -ne 2 ]
then
	usage
	exit 1
fi

# Ensure the node is the right thing.
if [ ! -b ${1} ]
then
	echo "${0}:${1} is NOT a block special file"
	usage 
	exit 3
fi

# First identify the FS type and make sure it's something we can handle
fsType=`/sbin/vol_id -t ${1}`

if [ -z ${fsType} ]
then
	echo "${0}:Oh bugger! fsType is empty!"
	exit 99
fi

echo "${0}:Renaming ${fsType} in [${1}] to [${2}"]

case ${fsType} in
	ntfs)
		rename_ntfs ${1} "${2}"
		;;
	hfsplus)
		rename_hfsplus ${1} "${2}"
		;;
	vfat)
		rename_vfat ${1} "${2}"
		;;
	ext3)
		rename_ext ${1} "${2}"
		;;
	*)
		echo "${0}:Unknown FS type [${fsType}]"
		exit 4
		;;
esac

# Now unmount the volume so the caller always knows what we did.
sync;sync
umount ${1}

if [ $? -ne 0 ]
then
	echo "${0}:WARNING: unmount on ${1} failed, but rename still good"
fi

exit 0
