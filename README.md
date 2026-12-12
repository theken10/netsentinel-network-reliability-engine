# NetSentinel

**Linux Network Reliability, Telemetry & Fault Diagnostics Platform**

NetSentinel is an independent systems-engineering portfolio project. It observes a disposable Linux network lab, collects interface state/counters through Linux rtnetlink, and uses a Python service to derive metrics and surface evidence-backed alerts.

> This is **not Cisco IOS XE**, Cisco proprietary software, or a production network controller. The Linux namespaces below are virtual Linux interfaces, not Cisco devices. Collection is read-only; lab faults are explicitly allow-listed and confined to the project's namespaces.

## What this MVP contains

- C11 Linux collector using `NETLINK_ROUTE` for interface snapshots and link notifications.
- JSON Lines telemetry sent to a local Unix-domain socket.
- Python/FastAPI ingestion service with SQLite persistence.
- Deterministic link-down and counter-delta checks. Missing or discontinuous counter data is not treated as zero.
- Namespace-only lab scripts for a client–router–server virtual topology and controlled faults.
- Unit tests and GitHub Actions workflow.

## Architecture

```text
Linux network namespaces / veth lab
          |
          v
C collector (NETLINK_ROUTE)
  RTM_GETLINK + RTMGRP_LINK
          |
          | JSONL over /run/netsentinel/agent.sock
          v
Python ingestion service (FastAPI)
  validation -> SQLite -> counter deltas -> rules -> alerts
          |
          v
Read-only REST API / OpenAPI docs
```

## Requirements

- Ubuntu 24.04 LTS (or a recent Linux distribution with rtnetlink support)
- CMake, GCC/Clang, Python 3.11+
- `iproute2`; `tc` for netem scenarios
- Root privileges only for creating/removing the isolated network namespaces and injecting lab faults

## Quick start

### 1. Build the collector

```bash
sudo apt update
sudo apt install -y build-essential cmake python3-venv iproute2 iputils-ping
cmake -S agent -B build
cmake --build build --config Release
```

### 2. Create and verify the isolated lab

```bash
sudo bash lab/scripts/setup_lab.sh
sudo bash lab/scripts/verify_lab.sh
```

The scripts only create the fixed `ns-client`, `ns-r1`, and `ns-server` namespaces and their project veth links. They refuse to take ownership of pre-existing namespaces.

### 3. Start the API

```bash
cd backend
python3 -m venv .venv
source .venv/bin/activate
pip install -e '.[dev]'
uvicorn netsentinel.main:app --host 127.0.0.1 --port 8000
```

### 4. Start the C collector

In another terminal:

```bash
sudo ./build/netsentinel-agent --socket /run/netsentinel/agent.sock --device-id lab-r1 --interval 5
```

The collector connects to the local socket and publishes interface snapshots and link events. The API listens only on loopback by default.

### 5. Inspect telemetry

```bash
curl http://127.0.0.1:8000/health
curl http://127.0.0.1:8000/api/v1/interfaces
curl http://127.0.0.1:8000/api/v1/alerts
```

### 6. Exercise a lab-only fault

```bash
sudo bash lab/scripts/scenarios/link_down.sh down
sleep 3
sudo bash lab/scripts/scenarios/link_down.sh up
```

Then inspect alerts and telemetry through the API. Other scenario scripts are provided for packet loss, latency, bandwidth shaping, and route interruption. Run them only against this disposable lab.

### 7. Clean up

```bash
sudo bash lab/scripts/cleanup_lab.sh
```

## Tests

```bash
cd backend
pytest
```

C build and Python tests are also run by GitHub Actions. Linux-only collector and namespace behaviour must be verified on an actual Linux/WSL2 environment before claiming a successful end-to-end run.

## Safety and limitations

- Never run the lab scripts against physical host interfaces or a production network.
- No arbitrary shell-command API exists.
- The API is local-only by default. Do not expose it publicly without authentication and TLS.
- The initial rules are deterministic heuristics, not a trained ML model or a guarantee of root cause.
- Linux interface counters differ from hardware/platform-specific counters on network devices.
- Cisco IOS XE, gNMI, NETCONF, RESTCONF, and YANG integration are **not implemented or tested** in this MVP.
- Do not add performance, accuracy, coverage, or deployment claims until measured.

## Current validation status

This repository is being built in milestones. CI results and local Linux test evidence are the source of truth; a code upload alone is not proof that the system has run successfully.
