# NetSentinel

**Linux Network Reliability, Telemetry & Fault Diagnostics Platform**

NetSentinel is an independent systems-engineering portfolio project. It observes a disposable Linux network lab, collects interface state and counters through Linux rtnetlink, and uses a Python service to derive metrics and publish evidence-backed alerts.

> This is not Cisco IOS XE, Cisco proprietary software, or a production network controller. Linux namespaces are virtual Linux interfaces, not Cisco devices. The collector is read-only; the fault scripts are confined to the project's namespaces.

## MVP components

- C11 collector using NETLINK_ROUTE (RTM_GETLINK snapshots and RTMGRP_LINK notifications).
- JSON Lines telemetry over a local Unix-domain socket.
- FastAPI ingestion and query API with SQLite persistence.
- Counter-delta handling that marks missing/reset counters unknown rather than zero.
- Deterministic link-down, error and drop alerts with deduplication and recovery.
- Three-namespace client-router-server lab and six controlled scenarios.
- Python unit tests and GitHub Actions build/test workflow.

## Requirements

Ubuntu 24.04 LTS or recent Linux, GCC/Clang, CMake, Python 3.11+, iproute2, and root access only for namespace setup and lab faults.

## Setup

### Build the C collector
```bash
sudo apt update
sudo apt install -y build-essential cmake python3-venv iproute2 iputils-ping
cmake -S agent -B build
cmake --build build --parallel 2
```

### Create and verify the isolated lab
```bash
sudo bash lab/scripts/setup_lab.sh
sudo bash lab/scripts/verify_lab.sh
```

### Start the backend
```bash
cd backend
python3 -m venv .venv
source .venv/bin/activate
pip install -e '.[dev]'
uvicorn netsentinel.main:app --host 127.0.0.1 --port 8000
```

### Start the C collector inside the router namespace
From a second terminal at the repository root:
```bash
sudo ip netns exec ns-r1 ./build/netsentinel-agent --socket /tmp/netsentinel.sock --device-id lab-r1 --interval 5
```

### Query the API
```bash
curl http://127.0.0.1:8000/health
curl http://127.0.0.1:8000/api/v1/interfaces
curl http://127.0.0.1:8000/api/v1/alerts
curl http://127.0.0.1:8000/api/v1/events
```

### Run lab-only fault scenarios
```bash
sudo bash lab/scripts/scenarios/link_down.sh down
sudo bash lab/scripts/scenarios/link_down.sh up
sudo bash lab/scripts/scenarios/packet_loss.sh apply
sudo bash lab/scripts/scenarios/packet_loss.sh clear
sudo bash lab/scripts/scenarios/latency.sh apply
sudo bash lab/scripts/scenarios/latency.sh clear
sudo bash lab/scripts/scenarios/bandwidth.sh apply
sudo bash lab/scripts/scenarios/bandwidth.sh clear
sudo bash lab/scripts/scenarios/route_interruption.sh remove
sudo bash lab/scripts/scenarios/route_interruption.sh restore
```

Collector interruption:
```bash
sudo bash lab/scripts/scenarios/collector_disconnect.sh stop
sudo bash lab/scripts/scenarios/collector_disconnect.sh start
```
The start command runs the collector in the foreground.

### Clean up
```bash
sudo bash lab/scripts/cleanup_lab.sh
```

## API routes

- GET /health
- GET /api/v1/interfaces
- GET /api/v1/interfaces/{device_id}/{interface_name}/samples
- GET /api/v1/alerts
- GET /api/v1/incidents
- GET /api/v1/events
- POST /api/v1/ingest
- POST /api/v1/alerts/{alert_id}/acknowledge

## Tests

```bash
cd backend
pytest
```

CI builds the C agent and runs Python tests. Linux-only collector and namespace behaviour must be verified on an actual Linux/WSL2 instance before claiming an end-to-end pass.

## Safety and limitations

- Never run lab faults on host physical interfaces or production networks.
- No arbitrary shell-command API exists.
- Keep the API on loopback; do not expose it publicly without authentication and TLS.
- Rules are deterministic heuristics, not a trained ML model or a guarantee of root cause.
- Linux interface counters are not identical to Cisco hardware counters.
- IOS XE, gNMI, NETCONF, RESTCONF and YANG integration are not implemented or tested.
- Do not publish performance, accuracy, coverage or deployment numbers without measured evidence.

## Validation status

GitHub Actions verifies three layers on Ubuntu:
- CMake configuration and C11 collector compilation.
- Python backend unit tests.
- Isolated Linux end-to-end smoke test: creates the three namespaces, confirms the C collector's interface samples reach the FastAPI/SQLite backend, injects a link-down fault, verifies a LINK_DOWN alert, restores the link, and verifies alert resolution.

The automated runner test does not replace reproducing the setup on the developer's own WSL/Linux machine. Record local demo output and screenshots before presenting a personal machine run as verified.

## Reliability engineering extension

A standalone Python package now demonstrates bounded exponential-backoff retries and a thread-safe in-process circuit breaker, with deterministic unit tests. See [the extension design and validation plan](docs/oracle-reliability-extension.md). Run `pytest -q tests/test_reliability_lab.py` after installing pytest. These primitives are a learning-lab component; the circuit breaker is process-local and retries should only wrap operations safe to repeat.
