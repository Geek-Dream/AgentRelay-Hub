#!/bin/sh
set -eu
RUN_DIR=$(CDPATH= cd -- "$(dirname -- "$0")" && pwd)
exec python3 "$RUN_DIR/run.py" "$@"
