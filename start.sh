#!/bin/sh
DIR=$(CDPATH= cd -- "$(dirname -- "$0")" && pwd) || exit 1
cd "$DIR" || exit 1
if command -v python3 >/dev/null 2>&1; then
  PY=python3
elif command -v python >/dev/null 2>&1; then
  PY=python
else
  echo "Python 3.10 or later is required, and was not found on PATH."
  echo "Install Python and try again. See INSTALL.txt."
  exit 1
fi
exec "$PY" "$DIR/launch.py" start "$@"
