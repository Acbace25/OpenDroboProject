#!/usr/bin/env sh
#
# update script

prog_dir="$(dirname "$(realpath "${0}")")"

/bin/sh "${prog_dir}/service.sh" stop
