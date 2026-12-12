# Architecture and data flow

1. Linux lab: three namespaces (ns-client, ns-r1, ns-server) connected by veth pairs. The topology is disposable and isolated from physical host network configuration.
2. C collector: runs inside ns-r1, subscribes to NETLINK_ROUTE link notifications, and periodically requests RTM_GETLINK snapshots. It reads interface metadata and available rtnl_link_stats64 counters.
3. Local transport: JSON Lines over a Unix-domain stream socket. The Python service validates each event.
4. Python backend: FastAPI endpoints, SQLite persistence, counter-delta derivation, and deterministic link/error/drop rules.
5. Operator API: read-only query endpoints plus alert acknowledgement.

## Data integrity

- observed_at and collected_at are sampled from the same system clock reading; they are not an independent event-latency measure.
- Unavailable counters are JSON null.
- A decreasing counter is treated as a reset/discontinuity. Its delta is null, never negative.
- Alerts describe observed counter/state changes. They do not assert a definitive physical root cause.
- An UP state resolves an active LINK_DOWN alert for that device/interface.

## Privilege boundary

Only namespace setup and lab fault scripts require root. The API should run as an ordinary user on loopback. The collector runs inside ns-r1 and only sees that network namespace's interfaces. The collector is read-only. Do not expose the API remotely without authentication, TLS, audit and request controls.
