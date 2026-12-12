#!/usr/bin/env bash
set -euo pipefail
require_lab() {
  if [[ "$EUID" -ne 0 ]]; then echo "Run with sudo." >&2; exit 1; fi
  [[ -f /run/netsentinel/lab-owned ]] || { echo "NetSentinel lab not initialized; run setup_lab.sh." >&2; exit 1; }
  ip netns list | awk '{print $1}' | grep -Fxq ns-r1 || { echo "Owned router namespace is missing." >&2; exit 1; }
}
require_lab
