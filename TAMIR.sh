#!/bin/sh
echo "===== MC Launcher TAMIR ====="
"$(cd "$(dirname "$0")" && pwd)/mcl.sh" doctor --fix
printf "Bitti. Enter'a bas... "; read _
