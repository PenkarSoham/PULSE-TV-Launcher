#!/bin/sh
# Part of PULSE TV Launcher. Copyright 2026 Soham Penkar.
# SPDX-License-Identifier: Apache-2.0
# Runs PULSE and restarts it if it crashes. "Exit to desktop" ends the loop.
DIR=$(cd "$(dirname "$0")" && pwd)
cd "$DIR" || exit 1
export DISPLAY="${DISPLAY:-:0}"
if [ -x "$DIR/.venv/bin/python" ]; then PY="$DIR/.venv/bin/python"
elif [ -x "$DIR/pulse/bin/python" ]; then PY="$DIR/pulse/bin/python"
else PY=python3; fi

failures=0
while :; do
  started=$(date +%s)
  "$PY" "$DIR/app.py" "$@"
  code=$?
  [ "$code" -eq 0 ] && exit 0
  [ "$code" -eq 75 ] && continue
  if [ $(($(date +%s) - started)) -gt 300 ]; then failures=0; fi
  failures=$((failures + 1))
  [ "$failures" -ge 5 ] && { echo "PULSE failed 5 times; see ~/.local/share/pulse/pulse.log" >&2; exit "$code"; }
  sleep $((failures * 2))
done
