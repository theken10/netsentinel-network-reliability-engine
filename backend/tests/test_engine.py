from netsentinel.engine import connect, counter_deltas, initialize, ingest_event


def counters(**changes):
    values={"rx_bytes":100,"tx_bytes":100,"rx_packets":10,"tx_packets":10,
            "rx_errors":0,"tx_errors":0,"rx_dropped":0,"tx_dropped":0}
    values.update(changes)
    return values


def sample(at,values,state="UP"):
    return {"schema_version":"1.0","message_type":"interface_sample","device_id":"lab-r1","source":"test",
            "interface":{"name":"veth-r1-left","ifindex":3,"admin_state":"UP","oper_state":state,"mtu":1500},
            "observed_at":at,"collected_at":at,"counter_source":"fixture","counters":values}


def test_counter_deltas_treat_reset_and_missing_as_unknown():
    result=counter_deltas(counters(rx_bytes=100,tx_bytes=200),counters(rx_bytes=140,tx_bytes=20,rx_errors=None))
    assert result["rx_bytes"]==40 and result["tx_bytes"] is None and result["rx_errors"] is None


def test_link_down_deduplicates_then_resolves():
    conn=connect(":memory:"); initialize(conn)
    down={"schema_version":"1.0","message_type":"link_event","device_id":"lab-r1","source":"test",
          "interface_name":"veth-r1-left","ifindex":3,"previous_oper_state":"UP","current_oper_state":"DOWN",
          "observed_at":"2026-12-12T00:00:00.000Z","collected_at":"2026-12-12T00:00:00.000Z"}
    ingest_event(conn,down); ingest_event(conn,{**down,"observed_at":"2026-12-12T00:00:01.000Z"})
    rows=conn.execute("SELECT * FROM alerts WHERE rule_id='LINK_DOWN'").fetchall()
    assert len(rows)==1 and rows[0]["status"]=="OPEN"
    ingest_event(conn,{**down,"current_oper_state":"UP","observed_at":"2026-12-12T00:00:05.000Z"})
    assert conn.execute("SELECT status FROM alerts WHERE rule_id='LINK_DOWN'").fetchone()["status"]=="RESOLVED"
    conn.close()


def test_error_and_drop_deltas_create_warnings():
    conn=connect(":memory:"); initialize(conn)
    ingest_event(conn,sample("2026-12-12T00:00:00.000Z",counters()))
    result=ingest_event(conn,sample("2026-12-12T00:00:05.000Z",counters(rx_errors=2,tx_dropped=4)))
    assert len(result["alert_ids"])==2
    rules={r["rule_id"] for r in conn.execute("SELECT rule_id FROM alerts")}
    assert rules=={"RX_ERROR_DELTA","TX_DROP_DELTA"}
    conn.close()


def test_missing_counter_is_not_zero():
    conn=connect(":memory:"); initialize(conn)
    ingest_event(conn,sample("2026-12-12T00:00:00.000Z",counters(rx_errors=None)))
    result=ingest_event(conn,sample("2026-12-12T00:00:05.000Z",counters(rx_errors=5)))
    assert result["counter_deltas"]["rx_errors"] is None
    conn.close()
