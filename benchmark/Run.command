#!/bin/zsh
set -eu
cd "$(dirname "$0")"
exec "${BLENDER_BIN:-/Applications/Blender.app/Contents/MacOS/Blender}" -b --factory-startup --disable-autoexec --python-exit-code 1 --python benchmark.py -- "${1:-auto}"
