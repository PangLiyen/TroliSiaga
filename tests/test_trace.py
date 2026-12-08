"""Batch traceability: a read-only movement history for one (item, lot).

The trace is looked up by (item, lot), never by batch id: batches are split and merged
by scans, so an id does not name a lot. Nothing here may change stock or the event log.
"""
from datetime import timedelta

import pytest

from app import db, stock, transfers, trace
from app.config import load_config
from app.seed import seed

from conftest import NOW


def put(conn, cfg, location, qty, lot="AB777", item="adrenaline", days=200):
    drawer = "shelf" if location == "PHARM" else cfg.items[item]["drawer"]
    stock.receive(conn, cfg, item=item, lot=lot,
                  expiry=(NOW.date() + timedelta(days=days)).isoformat(), qty=qty,
                  location=location, drawer=drawer, who="t", now=NOW)


def send(conn, cfg, qty, lot="AB777", now=NOW, source="PHARM", destination="ED"):
    tid = transfers.request(conn, cfg, source=source, destination=destination,
                            lines=[{"item": "adrenaline", "qty": qty}], who="t", now=now)
    transfers.pick(conn, cfg, transfer_id=tid, who="t", now=now)
    transfers.dispatch(conn, transfer_id=tid, who="t", now=now)
    return tid


def types(history):
    return [e["type"] for e in history["events"]]


def at(history, location):
    return conn_holders(history)[location]


def conn_holders(history):
    return {h["location"]: h["qty"] for h in history["holders"]}


# --- ordering -----------------------------------------------------------------

def test_full_lifecycle_is_in_order(conn, cfg):
    """received -> picked -> dispatched -> arrived -> used, each step a little later."""
    put(conn, cfg, "PHARM", 5)
    send(conn, cfg, 2, now=NOW + timedelta(minutes=10))
    transfers.confirm_arrival(conn, cfg, destination="ED", drawer="1",
                              seen={("adrenaline", "AB777"): 2},
                              who="N", now=NOW + timedelta(minutes=20))
    stock.record_use(conn, cfg, item="adrenaline", location="ED", qty=1, who="N",
                     now=NOW + timedelta(minutes=30), lot="AB777")

    history = trace.history(conn, cfg, "adrenaline", "AB777", NOW + timedelta(hours=1))
    assert types(history) == ["received", "picked", "dispatched", "arrived", "used"]


def test_same_timestamp_keeps_insertion_order(conn, cfg):
    """A seeded lifecycle shares one timestamp, so id must break the tie."""
    put(conn, cfg, "PHARM", 5)
    send(conn, cfg, 2)  # same NOW for request, pick and dispatch
    history = trace.history(conn, cfg, "adrenaline", "AB777", NOW)
    assert types(history) == ["received", "picked", "dispatched"]
    assert [e["id"] for e in history["events"]] == sorted(e["id"] for e in history["events"])


# --- the lookup key -----------------------------------------------------------

def test_lookup_by_item_and_lot_survives_a_rescan(conn, cfg):
    """A rescan replaces the drawer, deleting and re-adding batches. The trace must not move."""
    put(conn, cfg, "PHARM", 5)
    send(conn, cfg, 2, now=NOW + timedelta(minutes=5))
    transfers.confirm_arrival(conn, cfg, destination="ED", drawer="1",
                              seen={("adrenaline", "AB777"): 2},
                              who="N", now=NOW + timedelta(minutes=10))
    before = trace.history(conn, cfg, "adrenaline", "AB777", NOW + timedelta(minutes=20))

    with db.transaction(conn):
        conn.execute("DELETE FROM batches WHERE location='PHARM' AND item='adrenaline'")
        stock.add_units(conn, item="adrenaline", lot="AB777", expiry=None, qty=3,
                        location="PHARM", drawer="shelf", last_verified=NOW.isoformat())

    after = trace.history(conn, cfg, "adrenaline", "AB777", NOW + timedelta(minutes=20))
    assert types(after) == types(before)
    assert [e["id"] for e in after["events"]] == [e["id"] for e in before["events"]]


def test_lot_lookup_ignores_case_and_spacing(conn, cfg):
    put(conn, cfg, "PHARM", 5, lot="AB777")
    for query in ("AB777", "ab777", "  Ab777  "):
        assert types(trace.history(conn, cfg, "adrenaline", query, NOW)) == ["received"]


def test_a_lot_less_item_is_not_traced_as_lot_none(conn, cfg):
    """Seeded usage has no lot. Tracing must never return every lot-less event."""
    seed(conn, cfg, NOW)
    with pytest.raises(stock.StockError):
        trace.history(conn, cfg, "adrenaline", None, NOW)
    with pytest.raises(stock.StockError):
        trace.history(conn, cfg, "adrenaline", "   ", NOW)


def test_unknown_item_is_rejected(conn, cfg):
    put(conn, cfg, "PHARM", 5)
    with pytest.raises(stock.StockError):
        trace.history(conn, cfg, "not_a_drug", "AB777", NOW)


# --- read-only guarantees -----------------------------------------------------

def test_trace_changes_no_stock_and_no_events(conn, cfg):
    put(conn, cfg, "PHARM", 5)
    send(conn, cfg, 2, now=NOW + timedelta(minutes=5))
    before_batches = [dict(r) for r in conn.execute("SELECT * FROM batches ORDER BY id")]
    before_events = conn.execute("SELECT COUNT(*) FROM events").fetchone()[0]

    trace.history(conn, cfg, "adrenaline", "AB777", NOW + timedelta(minutes=10))

    assert [dict(r) for r in conn.execute("SELECT * FROM batches ORDER BY id")] == before_batches
    assert conn.execute("SELECT COUNT(*) FROM events").fetchone()[0] == before_events


def test_event_log_stays_append_only_after_a_trace(conn, cfg):
    import sqlite3
    put(conn, cfg, "PHARM", 5)
    trace.history(conn, cfg, "adrenaline", "AB777", NOW)
    for sql in ("DELETE FROM events", "UPDATE events SET qty = 0"):
        with pytest.raises(sqlite3.IntegrityError):
            conn.execute(sql)


# --- reconciliation: history vs. current stock --------------------------------

def test_split_lot_reports_history_and_current_stock_separately(conn, cfg):
    """5 received, 2 moved to ED and used there: history is not current stock."""
    put(conn, cfg, "PHARM", 5)
    send(conn, cfg, 2, now=NOW + timedelta(minutes=5))
    transfers.confirm_arrival(conn, cfg, destination="ED", drawer="1",
                              seen={("adrenaline", "AB777"): 2},
                              who="N", now=NOW + timedelta(minutes=10))
    stock.record_use(conn, cfg, item="adrenaline", location="ED", qty=1, who="N",
                     now=NOW + timedelta(minutes=15), lot="AB777")

    history = trace.history(conn, cfg, "adrenaline", "AB777", NOW + timedelta(hours=1))
    assert conn_holders(history) == {"PHARM": 3, "ED": 1}
    assert history["history"]["received"] == 5
    assert history["history"]["used"] == 1
    # Verified current stock and movement history are different figures, both shown.
    assert history["current"]["verified_units"] == 4
    assert history["current"]["locations"] == conn_holders(history)


def test_trace_flags_lot_held_for_a_transfer(conn, cfg):
    put(conn, cfg, "PHARM", 5)
    tid = transfers.request(conn, cfg, source="PHARM", destination="ED",
                            lines=[{"item": "adrenaline", "qty": 2}], who="t", now=NOW)
    transfers.pick(conn, cfg, transfer_id=tid, who="t", now=NOW)

    history = trace.history(conn, cfg, "adrenaline", "AB777", NOW)
    [holder] = history["holders"]
    assert holder["held_for_transfer"] is True


def test_seeded_lot_trace_shows_only_its_receipt(conn, cfg):
    """Seeded history carries no lot, so a seeded lot has no usage behind it. Say so."""
    seed(conn, cfg, NOW)
    lot = conn.execute("SELECT lot FROM batches WHERE location='ED' LIMIT 1").fetchone()[0]
    history = trace.history(conn, cfg, "adrenaline", lot, NOW)
    assert history["events"] == []  # seed writes batches directly, not a received event
    assert history["history"]["received"] == 0
    assert history["current"]["verified_units"] > 0


def test_simulated_events_are_flagged(conn, cfg):
    put(conn, cfg, "PHARM", 5)
    stock.log_event(conn, now=NOW, type="received", item="adrenaline", lot="AB777", qty=1,
                    who="seed", destination="PHARM", simulated=True)
    history = trace.history(conn, cfg, "adrenaline", "AB777", NOW)
    assert [e["simulated"] for e in history["events"]] == [False, True]


# --- the HTTP route -----------------------------------------------------------

@pytest.fixture
def client(tmp_path, monkeypatch):
    import io

    from fastapi.testclient import TestClient
    from PIL import Image

    from app.main import app

    monkeypatch.setenv("TROLI_DB", str(tmp_path / "trace.db"))
    with TestClient(app) as test_client:
        # Minimal image: no OCR stack needed, we only exercise the JSON route.
        assert test_client.post("/api/demo/reset").status_code == 200
        yield test_client


def test_trace_route_returns_a_timeline(client):
    state = client.get("/api/state").json()
    lot = next(b["lot"] for b in state["batches"] if b["lot"] and b["location"] == "PHARM")
    body = client.get("/api/trace", params={"item": "adrenaline", "lot": lot})
    assert body.status_code == 200
    assert body.json()["lot"] == lot
    assert body.json()["events"] == []


def test_trace_route_rejects_a_missing_lot(client):
    assert client.get("/api/trace", params={"item": "adrenaline"}).status_code == 422
    assert client.get("/api/trace", params={"item": "adrenaline", "lot": "  "}).status_code in (
        409, 422)


def test_trace_route_rejects_an_unknown_item(client):
    assert client.get("/api/trace", params={"item": "nope", "lot": "AB777"}).status_code == 409


def test_trace_route_writes_nothing(client):
    before = client.get("/api/state").json()
    lot = next(b["lot"] for b in before["batches"] if b["lot"] and b["location"] == "PHARM")
    client.get("/api/trace", params={"item": "adrenaline", "lot": lot})
    after = client.get("/api/state").json()
    assert [b["qty"] for b in after["batches"]] == [b["qty"] for b in before["batches"]]
    assert len(after["events"]) == len(before["events"])
