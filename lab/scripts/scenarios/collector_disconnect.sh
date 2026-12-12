#!/usr/bin/env bash
set -euo pipefail
source "$(dirname "$0")/../lib.sh"
PID_FILE="/tmp/netsentinel-agent.pid"
action=""; if [[ $# -gt 0 ]]; then action="$1"; fi
case "$action" in
  stop)
    [[ -s "$PID_FILE" ]] || { echo "Collector PID file not found." >&2; exit 1; }
    pid="$(cat "$PID_FILE")"
    [[ "$pid" =~ ^[0-9]+$ && -e "/proc/$pid/exe" ]] || { echo "Stale/invalid PID file." >&2; exit 1; }
    exe="$(readlink -f "/proc/$pid/exe")"
    [[ "$(basename "$exe")" == "netsentinel-agent" ]] || { echo "PID is not netsentinel-agent; refusing to signal." >&2; exit 1; }
    kill -TERM "$pid"; echo "SIGTERM sent to verified NetSentinel collector."
    ;;
  start)
    [[ -x ./build/netsentinel-agent ]] || { echo "Build ./build/netsentinel-agent first." >&2; exit 1; }
    ip netns exec ns-r1 ./build/netsentinel-agent --socket /tmp/netsentinel.sock --device-id lab-r1 --interval 5
    ;;
  *) echo "Usage: sudo bash $0 {stop|start}; start runs in foreground." >&2; exit 2 ;;
esac
