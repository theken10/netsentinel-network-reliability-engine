"""Local FastAPI API and Unix-domain telemetry receiver."""
from __future__ import annotations
import json
import logging
import os
import socket
import sqlite3
import threading
from pathlib import Path
from typing import Any
from fastapi import FastAPI, HTTPException, Query
from .engine import DB_PATH, connect, ingest_event, init_db

logging.basicConfig(level=logging.INFO)
LOG=logging.getLogger("netsentinel")
SOCKET_PATH=os.getenv("NETSENTINEL_SOCKET","/tmp/netsentinel.sock")
_socket_thread: threading.Thread | None=None


def _process(payload: dict[str,Any]):
    with connect(DB_PATH) as conn: return ingest_event(conn,payload)


def _client(connection: socket.socket):
    pending=b""
    with connection:
        while True:
            chunk=connection.recv(4096)
            if not chunk: break
            pending+=chunk
            if len(pending)>1_048_576:
                LOG.warning("oversized telemetry frame rejected"); return
            while b"\n" in pending:
                line,pending=pending.split(b"\n",1)
                if not line.strip(): continue
                try:
                    item=json.loads(line.decode("utf-8"))
                    if not isinstance(item,dict): raise ValueError("frame must be an object")
                    _process(item)
                except (UnicodeDecodeError,json.JSONDecodeError,ValueError,sqlite3.Error) as exc:
                    LOG.warning("telemetry rejected: %s",exc)


def _listen(sock: socket.socket):
    while True:
        try:
            conn,_=sock.accept()
            threading.Thread(target=_client,args=(conn,),daemon=True).start()
        except OSError as exc:
            LOG.error("telemetry socket stopped: %s",exc); return


def _start_socket():
    global _socket_thread
    if _socket_thread is not None and _socket_thread.is_alive(): return
    path=Path(SOCKET_PATH); path.parent.mkdir(parents=True,exist_ok=True)
    if path.exists():
        probe=socket.socket(socket.AF_UNIX,socket.SOCK_STREAM)
        try: probe.connect(str(path))
        except OSError: path.unlink(missing_ok=True)
        else:
            probe.close()
            raise RuntimeError(f"another telemetry listener is active at {path}")
    server=socket.socket(socket.AF_UNIX,socket.SOCK_STREAM)
    server.bind(str(path)); os.chmod(path,0o600); server.listen(16)
    _socket_thread=threading.Thread(target=_listen,args=(server,),daemon=True); _socket_thread.start()
    LOG.info("telemetry socket listening at %s",path)


app=FastAPI(title="NetSentinel API",version="0.1.0",
            description="Read-only telemetry and deterministic diagnostics for an isolated Linux lab.")


@app.on_event("startup")
def startup():
    init_db(DB_PATH); _start_socket()


@app.get("/health")
def health():
    with connect(DB_PATH) as conn: conn.execute("SELECT 1").fetchone()
    return {"status":"ok","database":"ok","telemetry_socket":SOCKET_PATH}


@app.post("/api/v1/ingest")
def ingest(payload: dict[str,Any]):
    try: return _process(payload)
    except ValueError as exc: raise HTTPException(status_code=422,detail=str(exc)) from exc


@app.get("/api/v1/interfaces")
def interfaces(device_id: str | None=None):
    query="SELECT * FROM interfaces"; args=()
    if device_id: query+=" WHERE device_id=?"; args=(device_id,)
    with connect(DB_PATH) as conn: return [dict(r) for r in conn.execute(query+" ORDER BY device_id,name",args).fetchall()]


@app.get("/api/v1/interfaces/{device_id}/{interface_name}/samples")
def samples(device_id: str,interface_name: str,limit: int=Query(default=100,ge=1,le=1000)):
    with connect(DB_PATH) as conn:
        rows=conn.execute("SELECT id,observed_at,payload FROM samples WHERE device_id=? AND interface_name=? ORDER BY id DESC LIMIT ?",
                          (device_id,interface_name,limit)).fetchall()
    return [{"id":r["id"],"observed_at":r["observed_at"],"sample":json.loads(r["payload"])} for r in rows]


@app.get("/api/v1/alerts")
def alerts(status: str | None=None,limit: int=Query(default=100,ge=1,le=1000)):
    query="SELECT * FROM alerts"; args=[]
    if status: query+=" WHERE status=?"; args.append(status.upper())
    query+=" ORDER BY last_seen DESC LIMIT ?"; args.append(limit)
    with connect(DB_PATH) as conn: rows=conn.execute(query,tuple(args)).fetchall()
    return [{**dict(r),"details":json.loads(r["payload"])} for r in rows]


@app.get("/api/v1/incidents")
def incidents(limit: int=Query(default=100,ge=1,le=1000)):
    return alerts(status="OPEN",limit=limit)


@app.post("/api/v1/alerts/{alert_id}/acknowledge")
def acknowledge(alert_id: int):
    with connect(DB_PATH) as conn:
        cur=conn.execute("UPDATE alerts SET status='ACKNOWLEDGED' WHERE id=? AND status='OPEN'",(alert_id,)); conn.commit()
        if cur.rowcount==0:
            row=conn.execute("SELECT status FROM alerts WHERE id=?",(alert_id,)).fetchone()
            if row is None: raise HTTPException(status_code=404,detail="alert not found")
            raise HTTPException(status_code=409,detail=f"alert is {row['status']}")
    return {"id":alert_id,"status":"ACKNOWLEDGED"}


@app.get("/api/v1/events")
def events(limit: int=Query(default=100,ge=1,le=1000)):
    with connect(DB_PATH) as conn: rows=conn.execute("SELECT * FROM events ORDER BY id DESC LIMIT ?",(limit,)).fetchall()
    return [{**dict(r),"event":json.loads(r["payload"])} for r in rows]
