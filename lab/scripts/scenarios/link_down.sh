#!/usr/bin/env bash
set -euo pipefail
source "$(dirname "$0")/../lib.sh"
action=""; if [[ $# -gt 0 ]]; then action="$1"; fi
case "$action" in
  down|up) ip -n ns-r1 link set dev r1-left "$action"; echo "Set ns-r1/r1-left $action." ;;
  *) echo "Usage: sudo bash $0 {down|up}" >&2; exit 2 ;;
esac
