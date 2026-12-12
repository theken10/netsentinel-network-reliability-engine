#!/usr/bin/env bash
set -Eeuo pipefail
if [[ "$EUID" -ne 0 ]]; then echo "Run with sudo." >&2; exit 1; fi
command -v ip >/dev/null || { echo "iproute2 is required." >&2; exit 1; }
LAB_DIR="/run/netsentinel"; MARKER="$LAB_DIR/lab-owned"
if [[ -f "$MARKER" ]]; then echo "NetSentinel lab already exists; run verify_lab.sh."; exit 0; fi
for ns in ns-client ns-r1 ns-server; do
  if ip netns list | awk '{print $1}' | grep -Fxq "$ns"; then echo "Refusing to use pre-existing namespace $ns." >&2; exit 1; fi
done
for dev in c0 r1-left r1-right s0; do
  if ip link show dev "$dev" >/dev/null 2>&1; then echo "Host interface-name collision: $dev" >&2; exit 1; fi
done
mkdir -p "$LAB_DIR"
cleanup_partial() { ip netns del ns-client 2>/dev/null || true; ip netns del ns-r1 2>/dev/null || true; ip netns del ns-server 2>/dev/null || true; }
trap cleanup_partial ERR
ip netns add ns-client; ip netns add ns-r1; ip netns add ns-server
ip link add c0 type veth peer name r1-left
ip link set c0 netns ns-client; ip link set r1-left netns ns-r1
ip link add r1-right type veth peer name s0
ip link set r1-right netns ns-r1; ip link set s0 netns ns-server
for ns in ns-client ns-r1 ns-server; do ip -n "$ns" link set lo up; done
ip -n ns-client addr add 10.10.1.2/24 dev c0
ip -n ns-r1 addr add 10.10.1.1/24 dev r1-left
ip -n ns-r1 addr add 10.10.2.1/24 dev r1-right
ip -n ns-server addr add 10.10.2.2/24 dev s0
ip -n ns-client link set c0 up; ip -n ns-r1 link set r1-left up
ip -n ns-r1 link set r1-right up; ip -n ns-server link set s0 up
ip netns exec ns-r1 sysctl -q -w net.ipv4.ip_forward=1
ip -n ns-client route replace 10.10.2.0/24 via 10.10.1.1 dev c0
ip -n ns-server route replace 10.10.1.0/24 via 10.10.2.1 dev s0
printf 'created_by=netsentinel\ncreated_at=%s\n' "$(date -u +%FT%TZ)" > "$MARKER"
trap - ERR
echo "NetSentinel client-router-server namespace lab created."
