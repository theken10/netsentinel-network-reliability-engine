#!/usr/bin/env bash
set -euo pipefail
source "$(dirname "$0")/../lib.sh"
action=""; if [[ $# -gt 0 ]]; then action="$1"; fi
case "$action" in
  apply) command -v tc >/dev/null || { echo "tc is required (install iproute2)." >&2; exit 1; }; ip netns exec ns-r1 tc qdisc replace dev r1-left root netem loss 10%; echo "10% loss applied inside ns-r1." ;;
  clear) ip netns exec ns-r1 tc qdisc del dev r1-left root 2>/dev/null || true; echo "Netem qdisc cleared." ;;
  *) echo "Usage: sudo bash $0 {apply|clear}" >&2; exit 2 ;;
esac
