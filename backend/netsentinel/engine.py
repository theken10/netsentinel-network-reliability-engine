"""SQLite persistence and deterministic telemetry rules."""
from __future__ import annotations
import json
import os
import sqlite3
from pathlib import Path
from typing import Any

DB_PATH = os.getenv("NETSENTINEL_DB", "netsentinel.sqlite3")
COUNTER_FIELDS = ("rx_bytes","tx_bytes","rx_packets","tx_packets","rx_errors","tx_errors","rx_dropped","tx_dropped")


def connect(db_path: str | Path = DB_PATH) -> sqlite3.Connection:
    conn = sqlite3.connect(str(db_path), timeout=10.0)
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA foreign_keys=ON")
    return conn


def initialize(conn: sqlite3.Connection) -> None:
    conn.executescript("""
    CREATE TABLE IF NOT EXISTS interfaces (
      device_id TEXT NOT NULL,name TEXT NOT NULL,ifindex INTEGER,admin_state TEXT,
      oper_state TEXT,mtu INTEGER,last_seen TEXT NOT NULL,PRIMARY KEY(device_id,name));
    CREATE TABLE IF NOT EXISTS samples (
      id INTEGER PRIMARY KEY AUTOINCREMENT,device_id TEXT NOT NULL,interface_name TEXT NOT NULL,
      observed_at TEXT NOT NULL,payload TEXT NOT NULL);
    CREATE INDEX IF NOT EXISTS idx_samples_interface_time ON samples(device_id,interface_name,id DESC);
    CREATE TABLE IF NOT EXISTS events (
      id INTEGER PRIMARY KEY AUTOINCREMENT,device_id TEXT NOT NULL,message_type TEXT NOT NULL,
      observed_at TEXT NOT NULL,payload TEXT NOT NULL);
    CREATE TABLE IF NOT EXISTS alerts (
      id INTEGER PRIMARY KEY AUTOINCREMENT,rule_id TEXT NOT NULL,severity TEXT NOT NULL,status TEXT NOT NULL,
      entity TEXT NOT NULL,first_seen TEXT NOT NULL,last_seen TEXT NOT NULL,payload TEXT NOT NULL);
    CREATE INDEX IF NOT EXISTS idx_alerts_status_time ON alerts(status,last_seen DESC);
    """)
    conn.commit()


def validate_event(event: dict[str, Any]) -> None:
    if event.get("schema_version") != "1.0":
        raise ValueError("unsupported or missing schema_version")
    if event.get("message_type") not in {"interface_sample","link_event"}:
        raise ValueError("message_type must be interface_sample or link_event")
    if not isinstance(event.get("device_id"),str) or not event["device_id"].strip():
        raise ValueError("device_id is required")
    if not isinstance(event.get("observed_at"),str) or not isinstance(event.get("collected_at"),str):
        raise ValueError("observed_at and collected_at timestamps are required")
    if event["message_type"] == "interface_sample":
        interface,counters=event.get("interface"),event.get("counters")
        if not isinstance(interface,dict) or not isinstance(interface.get("name"),str):
            raise ValueError("interface.name is required")
        if not isinstance(counters,dict):
            raise ValueError("counters object is required")
        for key in COUNTER_FIELDS:
            value=counters.get(key)
            if value is not None and (not isinstance(value,int) or isinstance(value,bool) or value<0):
                raise ValueError(f"{key} must be a non-negative integer or null")
    elif not isinstance(event.get("interface_name"),str) or event.get("current_oper_state") not in {"UP","DOWN","UNKNOWN"}:
        raise ValueError("link event requires interface_name and a valid current_oper_state")


def counter_deltas(previous: dict[str,Any] | None,current: dict[str,Any]) -> dict[str,int | None]:
    """Resets and unavailable values produce unknown deltas, never negative values."""
    result={}
    for key in COUNTER_FIELDS:
        old=previous.get(key) if previous else None
        new=current.get(key)
        result[key]=new-old if isinstance(old,int) and not isinstance(old,bool) and isinstance(new,int) and not isinstance(new,bool) and new>=old else None
    return result


def _upsert_alert(conn,rule_id,severity,entity,timestamp,evidence):
    row=conn.execute("SELECT id,payload FROM alerts WHERE rule_id=? AND entity=? AND status IN ('OPEN','ACKNOWLEDGED') ORDER BY id DESC LIMIT 1",(rule_id,entity)).fetchone()
    if row:
        payload=json.loads(row["payload"]); payload.setdefault("evidence",[]).append(evidence)
        conn.execute("UPDATE alerts SET last_seen=?,payload=? WHERE id=?",(timestamp,json.dumps(payload),row["id"]))
        return int(row["id"])
    payload={"rule_id":rule_id,"explanation":evidence.get("explanation",rule_id),"evidence":[evidence],
             "observed_facts":evidence.get("observed_facts",[]),
             "hypothesis":evidence.get("hypothesis","Insufficient evidence to confirm a root cause."),
             "recommended_checks":evidence.get("recommended_checks",[])}
    cur=conn.execute("INSERT INTO alerts(rule_id,severity,status,entity,first_seen,last_seen,payload) VALUES(?,?,?,?,?,?,?)",
                     (rule_id,severity,"OPEN",entity,timestamp,timestamp,json.dumps(payload)))
    return int(cur.lastrowid)


def _resolve(conn,rule_id,entity,timestamp):
    conn.execute("UPDATE alerts SET status='RESOLVED',last_seen=? WHERE rule_id=? AND entity=? AND status IN ('OPEN','ACKNOWLEDGED')",
                 (timestamp,rule_id,entity))


def ingest_event(conn: sqlite3.Connection,event: dict[str,Any]) -> dict[str,Any]:
    validate_event(event)
    device,timestamp=event["device_id"],event["observed_at"]
    if event["message_type"]=="link_event":
        name=event["interface_name"]; entity=f"{device}/{name}"
        cur=conn.execute("INSERT INTO events(device_id,message_type,observed_at,payload) VALUES(?,?,?,?)",
                         (device,"link_event",timestamp,json.dumps(event)))
        evidence={"event_id":cur.lastrowid,"observed_facts":[f"Interface {name} reported {event['current_oper_state']}."],
                  "hypothesis":"A local interface or virtual-link interruption is possible; inspect the peer and path before confirming cause.",
                  "recommended_checks":["Inspect peer interface state.","Run a path reachability probe.","Review adjacent link events."],
                  "explanation":"A rtnetlink link-state event reported the interface down."}
        alert_id=None
        if event["current_oper_state"]=="DOWN": alert_id=_upsert_alert(conn,"LINK_DOWN","CRITICAL",entity,timestamp,evidence)
        elif event["current_oper_state"]=="UP": _resolve(conn,"LINK_DOWN",entity,timestamp)
        conn.commit()
        return {"accepted":True,"event_id":cur.lastrowid,"alert_id":alert_id}

    interface,counters=event["interface"],event["counters"]; name=interface["name"]; entity=f"{device}/{name}"
    previous_row=conn.execute("SELECT payload FROM samples WHERE device_id=? AND interface_name=? ORDER BY id DESC LIMIT 1",(device,name)).fetchone()
    previous=json.loads(previous_row["payload"]).get("counters") if previous_row else None
    deltas=counter_deltas(previous,counters)
    cur=conn.execute("INSERT INTO samples(device_id,interface_name,observed_at,payload) VALUES(?,?,?,?)",
                     (device,name,timestamp,json.dumps(event)))
    conn.execute("""INSERT INTO interfaces(device_id,name,ifindex,admin_state,oper_state,mtu,last_seen)
      VALUES(?,?,?,?,?,?,?) ON CONFLICT(device_id,name) DO UPDATE SET ifindex=excluded.ifindex,
      admin_state=excluded.admin_state,oper_state=excluded.oper_state,mtu=excluded.mtu,last_seen=excluded.last_seen""",
      (device,name,interface.get("ifindex"),interface.get("admin_state"),interface.get("oper_state"),interface.get("mtu"),timestamp))
    ids=[]
    rules={"rx_errors":"RX_ERROR_DELTA","tx_errors":"TX_ERROR_DELTA","rx_dropped":"RX_DROP_DELTA","tx_dropped":"TX_DROP_DELTA"}
    for field,rule in rules.items():
        delta=deltas[field]
        if delta is not None and delta>0:
            evidence={"sample_id":cur.lastrowid,"observed_facts":[f"{field} increased by {delta} since previous valid sample."],
                      "hypothesis":"This counter increase indicates an interface-level error or drop; it does not by itself prove congestion or identify root cause.",
                      "recommended_checks":["Compare peer interface counters.","Inspect driver and kernel logs.","Correlate with packet-loss and latency probes."],
                      "explanation":f"Valid counter delta detected for {field}.","counter_deltas":deltas}
            ids.append(_upsert_alert(conn,rule,"WARNING",entity,timestamp,evidence))
    if interface.get("oper_state")=="DOWN":
        evidence={"sample_id":cur.lastrowid,"observed_facts":["Latest interface sample reports oper_state=DOWN."],
                  "hypothesis":"The interface may be unavailable; verify the peer and whether this is an intentional lab fault.",
                  "recommended_checks":["Inspect link events.","Check peer interface.","Run end-to-end reachability probe."],
                  "explanation":"Interface sample reports operational state DOWN."}
        ids.append(_upsert_alert(conn,"LINK_DOWN","CRITICAL",entity,timestamp,evidence))
    elif interface.get("oper_state")=="UP": _resolve(conn,"LINK_DOWN",entity,timestamp)
    conn.commit()
    return {"accepted":True,"sample_id":cur.lastrowid,"counter_deltas":deltas,"alert_ids":ids}


def init_db(db_path: str | Path = DB_PATH) -> None:
    path=Path(db_path)
    if str(path)!=":memory:": path.parent.mkdir(parents=True,exist_ok=True)
    with connect(path) as conn: initialize(conn)
