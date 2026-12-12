#!/usr/bin/env bash
set -Eeuo pipefail

ROOT="$(cd "$(dirname "$0")/../.." && pwd)"
TMP_DIR="$(mktemp -d)"
export NETSENTINEL_DB="$TMP_DIR/netsentinel.sqlite3"
export NETSENTINEL_SOCKET="$TMP_DIR/agent.sock"
API_PORT=8765
API_PID=""
AGENT_PID_FILE="$TMP_DIR/agent.pid"

cleanup() {
  if [[ -s "$AGENT_PID_FILE" ]]; then
    pid="$(cat "$AGENT_PID_FILE" || true)"
    if [[ "$pid" =~ ^[0-9]+$ ]]; then sudo kill -TERM "$pid" 2>/dev/null || true; fi
  fi
  if [[ -f /run/netsentinel/lab-owned ]]; then
    sudo bash "$ROOT/lab/scripts/cleanup_lab.sh" || true
  fi
  if [[ -n "$API_PID" ]]; then kill "$API_PID" 2>/dev/null || true; fi
  rm -rf "$TMP_DIR"
}
trap cleanup EXIT

cd "$ROOT"
bash -n lab/scripts/*.sh lab/scripts/scenarios/*.sh
cmake -S agent -B build
cmake --build build --parallel 2

cd backend
uvicorn netsentinel.main:app --host 127.0.0.1 --port "$API_PORT" --log-level warning > "$TMP_DIR/api.log" 2>&1 &
API_PID=$!
cd "$ROOT"

for attempt in $(seq 1 30); do
  if curl -fsS "http://127.0.0.1:$API_PORT/health" >/dev/null; then break; fi
  if [[ "$attempt" -eq 30 ]]; then cat "$TMP_DIR/api.log"; exit 1; fi
  sleep 1
done

sudo bash "$ROOT/lab/scripts/setup_lab.sh"
sudo bash "$ROOT/lab/scripts/verify_lab.sh"

sudo ip netns exec ns-r1 "$ROOT/build/netsentinel-agent" \
  --socket "$NETSENTINEL_SOCKET" --device-id lab-r1 --interval 1 \
  --pid-file "$AGENT_PID_FILE" > "$TMP_DIR/agent.log" 2>&1 &
for attempt in $(seq 1 30); do
  if [[ -s "$AGENT_PID_FILE" ]]; then break; fi
  sleep 1
done
[[ -s "$AGENT_PID_FILE" ]] || { cat "$TMP_DIR/agent.log"; echo "Collector did not start." >&2; exit 1; }

python - "$API_PORT" <<'PY'
import json
import sys
import time
from urllib.request import urlopen

port = int(sys.argv[1])
url = f"http://127.0.0.1:{port}/api/v1/interfaces?device_id=lab-r1"
for _ in range(30):
    with urlopen(url, timeout=3) as response:
        interfaces = json.loads(response.read())
    names = {item["name"] for item in interfaces}
    if {"r1-left", "r1-right"}.issubset(names):
        print("PASS: C rtnetlink collector telemetry reached FastAPI/SQLite.")
        break
    time.sleep(1)
else:
    raise SystemExit("FAIL: expected router interfaces were not ingested.")
PY

sudo bash "$ROOT/lab/scripts/scenarios/link_down.sh" down
python - "$API_PORT" <<'PY'
import json
import sys
import time
from urllib.request import urlopen

port = int(sys.argv[1])
url = f"http://127.0.0.1:{port}/api/v1/alerts"
for _ in range(20):
    with urlopen(url, timeout=3) as response:
        alerts = json.loads(response.read())
    if any(a["rule_id"] == "LINK_DOWN" and a["status"] == "OPEN" for a in alerts):
        print("PASS: controlled link-down fault created a LINK_DOWN alert.")
        break
    time.sleep(0.5)
else:
    raise SystemExit("FAIL: expected LINK_DOWN alert was not created.")
PY

sudo bash "$ROOT/lab/scripts/scenarios/link_down.sh" up
python - "$API_PORT" <<'PY'
import json
import sys
import time
from urllib.request import urlopen

port = int(sys.argv[1])
url = f"http://127.0.0.1:{port}/api/v1/alerts"
for _ in range(20):
    with urlopen(url, timeout=3) as response:
        alerts = json.loads(response.read())
    if any(a["rule_id"] == "LINK_DOWN" and a["status"] == "RESOLVED" for a in alerts):
        print("PASS: link recovery resolved the active alert.")
        break
    time.sleep(0.5)
else:
    raise SystemExit("FAIL: LINK_DOWN alert did not resolve after recovery.")
PY
