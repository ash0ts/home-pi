#!/bin/bash
set -eu
case "${BASH_SOURCE[0]}" in
  */*) cd -- "${BASH_SOURCE[0]%/*}" ;;
esac
status=0
python3 -I -B scripts/mac_setup.py "$@" || status=$?
if [[ $# -eq 0 && -t 0 ]]; then
  read -r -p "Press Return to close this window. " || true
fi
exit "$status"
