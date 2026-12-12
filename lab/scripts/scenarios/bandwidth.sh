#!/usr/bin/env bash
set -euo pipefail
source "$(dirname "$0")/../lib.sh"
action=""; if [[ $# -gt 0 ]]; then action="$1"; fi
case "$action" in
  apply) command -v tc >/dev/null || { echo "tc is required (install iproute2)." >&2; exit 1; }; ip netns exec ns-r1 tc qdisc replace dev r1-left root tbf rate 2mbit burst 32kbit latency 400ms; echo "2 Mbit/s shaping applied inside ns-r1." ;;
  clear) ip netns exec ns-r1 tc qdisc del dev r1-left root 2>/dev/null || true; echo "Traffic shaping cleared." ;;
  *) echo "Usage: sudo bash $0 {apply|clear}" >&2; exit 2 ;;
esac
