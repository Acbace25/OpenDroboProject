#!/bin/sh

BLOCK_ROOT=/sys/block
IOSCHED_PATH=queue/iosched

if [ $# -ne 1 ]
then
  echo "$0: bad params, num = $#"
  exit 1
fi

echo "Tuning on block device ${1}"

FULL_PATH=$BLOCK_ROOT/${1}/$IOSCHED_PATH

if [ ! -d $FULL_PATH ]
then
  echo "Can't tune I/O scheduler on ${1}, $FULL_PATH not found"
  exit 1
fi

# We want to tun front_merges and write_expire, make sure they exist.
if [ -f $FULL_PATH/front_merges ]
then
  echo "Tuning $FULL_PATH/front_merges to 0"
  echo 0 > $FULL_PATH/front_merges
else
  echo "NOT tuning $FULL_PATH/front_merges"
fi

if [ -f $FULL_PATH/write_expire ]
then
  echo "Tuning $FULL_PATH/write_expire to 1000"
  echo 1000 > $FULL_PATH/write_expire
else
  echo "NOT tuning $FULL_PATH/write_expire"
fi

exit 0


