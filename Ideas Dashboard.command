#!/bin/sh
# Double-click launcher for macOS.
DIR=$(CDPATH= cd -- "$(dirname -- "$0")" && pwd) || { echo "Cannot open this folder"; exit 1; }
cd "$DIR" || exit 1
if command -v python3 >/dev/null 2>&1; then PY=python3
elif command -v python >/dev/null 2>&1; then PY=python
else echo "Python 3.10 or later is required. Install it and try again."; exit 1
fi
exec "$PY" "$DIR/launch.py" start --fixed-port "$@"
