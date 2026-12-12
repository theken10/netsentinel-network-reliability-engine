#!/usr/bin/env bash
set -euo pipefail
if [[ "$EUID" -ne 0 ]]; then echo "Run with sudo." >&2; exit 1; fi
[[ -f /run/netsentinel/lab-owned ]] || { echo "Ownership marker missing; refusing to inspect lab." >&2; exit 1; }
for spec in "ns-client c0" "ns-r1 r1-left" "ns-r1 r1-right" "ns-server s0"; do
  read -r ns iface <<< "$spec"; ip -n "$ns" link show dev "$iface" >/dev/null
done
ip netns exec ns-client ping -c 2 -W 2 10.10.2.2
echo "Namespace topology and end-to-end ICMP connectivity verified."
