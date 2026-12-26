#!/bin/sh
# Linux / macOS: ./mcl.sh doctor --fix   (derlenmis program varsa onu, yoksa python3'u kullanir)
D="$(cd "$(dirname "$0")" && pwd)"
if [ -x "$D/MCLauncher" ]; then exec "$D/MCLauncher" "$@"; fi
exec python3 "$D/app.py" "$@"
