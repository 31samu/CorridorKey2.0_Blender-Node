#!/bin/zsh
set -eu
cd "$(dirname "$0")"
if [ "$#" -eq 0 ]; then set -- auto; fi
exec "${BLENDER_BIN:-/Applications/Blender.app/Contents/MacOS/Blender}" -b --factory-startup --disable-autoexec --python-exit-code 1 --python benchmark.py -- "$@"
