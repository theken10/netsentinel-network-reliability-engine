#!/usr/bin/env bash
set -euo pipefail
source "$(dirname "$0")/../lib.sh"
action=""; if [[ $# -gt 0 ]]; then action="$1"; fi
case "$action" in
  remove) ip -n ns-client route del 10.10.2.0/24 via 10.10.1.1 dev c0; echo "Client route removed." ;;
  restore) ip -n ns-client route replace 10.10.2.0/24 via 10.10.1.1 dev c0; echo "Client route restored." ;;
  *) echo "Usage: sudo bash $0 {remove|restore}" >&2; exit 2 ;;
esac
