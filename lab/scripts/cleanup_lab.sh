#!/usr/bin/env bash
set -euo pipefail
if [[ "$EUID" -ne 0 ]]; then echo "Run with sudo." >&2; exit 1; fi
MARKER="/run/netsentinel/lab-owned"
[[ -f "$MARKER" ]] || { echo "No NetSentinel ownership marker; refusing to delete namespaces." >&2; exit 1; }
ip netns del ns-client 2>/dev/null || true
ip netns del ns-r1 2>/dev/null || true
ip netns del ns-server 2>/dev/null || true
rm -f "$MARKER"; rmdir /run/netsentinel 2>/dev/null || true
echo "NetSentinel namespaces cleaned up."
