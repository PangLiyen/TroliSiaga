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


def test_stored_lot_with_spacing_is_found_by_a_clean_query(conn, cfg):
    """Not every writer normalises the lot, so stored values must be normalised too."""
    put(conn, cfg, "PHARM", 5, lot="AB777")
    stock.log_event(conn, now=NOW, type="used", item="adrenaline", lot="  ab777  ", qty=1,
                    who="t", source="PHARM")
    history = trace.history(conn, cfg, "adrenaline", "AB777", NOW)
    assert types(history) == ["received", "used"]
    # And the query finds it whichever way it is typed.
    assert types(trace.history(conn, cfg, "adrenaline", " ab777 ", NOW)) == ["received", "used"]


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


# --- how a completed transfer is counted --------------------------------------

def test_completed_transfer_counts_as_moved_once(conn, cfg):
    """picked + dispatched + arrived is one movement of the same units, not three."""
    put(conn, cfg, "PHARM", 6)
    send(conn, cfg, 4, now=NOW + timedelta(minutes=5))
    transfers.confirm_arrival(conn, cfg, destination="ED", drawer="1",
                              seen={("adrenaline", "AB777"): 4},
                              who="N", now=NOW + timedelta(minutes=10))

    history = trace.history(conn, cfg, "adrenaline", "AB777", NOW + timedelta(hours=1))
    assert history["history"]["moved"] == 4  # the four units, once
    # All three steps stay visible in the timeline.
    assert types(history) == ["received", "picked", "dispatched", "arrived"]


def test_dispatched_but_not_arrived_is_in_transit_not_moved(conn, cfg):
    put(conn, cfg, "PHARM", 6)
    send(conn, cfg, 4, now=NOW + timedelta(minutes=5))

    history = trace.history(conn, cfg, "adrenaline", "AB777", NOW + timedelta(minutes=10))
    assert history["history"]["moved"] == 0  # no arrival yet
    # Four, not eight: the dispatched event and the TRANSIT batch are the same units.
    assert history["history"]["in_transit"] == 4
    assert types(history) == ["received", "picked", "dispatched"]
    assert at(history, "TRANSIT") == 4


def test_in_transit_matches_the_units_actually_held_at_transit(conn, cfg):
    """One figure, one source: what is recorded at TRANSIT, however it got there."""
    put(conn, cfg, "PHARM", 6)
    send(conn, cfg, 2, now=NOW + timedelta(minutes=5))
    send(conn, cfg, 3, now=NOW + timedelta(minutes=8))

    history = trace.history(conn, cfg, "adrenaline", "AB777", NOW + timedelta(minutes=10))
    assert history["history"]["in_transit"] == at(history, "TRANSIT") == 5


def test_consumed_or_removed_counts_what_is_gone_not_what_remains(conn, cfg):
    """Used and expired units are gone. Nothing in the summary may read as "stock left"."""
    put(conn, cfg, "PHARM", 3, lot="AB111", days=-1)  # already past its date
    put(conn, cfg, "PHARM", 6, lot="AB777")
    stock.record_use(conn, cfg, item="adrenaline", location="PHARM", qty=2, who="N",
                     now=NOW + timedelta(minutes=5), lot="AB777")
    expired_id = conn.execute("SELECT id FROM batches WHERE lot='AB111'").fetchone()[0]
    stock.remove_expired(conn, batch_id=expired_id, who="N", now=NOW + timedelta(minutes=6))

    history = trace.history(conn, cfg, "adrenaline", "AB777", NOW + timedelta(minutes=10))
    assert history["history"]["used"] == 2
    assert history["history"]["consumed_or_removed"] == 2  # AB111 is a different lot
    assert "left" not in history["history"]  # would read as remaining stock
    # Two gone from this lot, four remaining: separate figures, both true.
    assert history["current"]["recorded_units"] == 4


def test_picked_but_never_sent_is_not_in_transit(conn, cfg):
    """Picked units stay at the source, held. They are not moving yet."""
    put(conn, cfg, "PHARM", 6)
    tid = transfers.request(conn, cfg, source="PHARM", destination="ED",
                            lines=[{"item": "adrenaline", "qty": 4}], who="t", now=NOW)
    transfers.pick(conn, cfg, transfer_id=tid, who="t", now=NOW)

    history = trace.history(conn, cfg, "adrenaline", "AB777", NOW)
    assert history["history"]["moved"] == 0
    assert history["history"]["in_transit"] == 0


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
    response = client.get("/api/trace", params={"item": "adrenaline", "lot": lot})
    assert response.status_code == 200  # otherwise "nothing was written" proves nothing
    after = client.get("/api/state").json()
    assert [b["qty"] for b in after["batches"]] == [b["qty"] for b in before["batches"]]
    assert len(after["events"]) == len(before["events"])


# --- identical entries and expired stock --------------------------------------

def test_identical_uses_are_each_counted_and_listed(conn, cfg):
    """Three "Used 1" taps by one nurse are three uses, even if the rows look alike."""
    put(conn, cfg, "ED", 5)
    for minute in (1, 2, 3):
        stock.record_use(conn, cfg, item="adrenaline", location="ED", qty=1, who="N",
                         now=NOW + timedelta(minutes=minute))
    history = trace.history(conn, cfg, "adrenaline", "AB777", NOW + timedelta(hours=1))
    assert history["history"]["used"] == 3
    assert history["history"]["consumed_or_removed"] == 3
    assert types(history) == ["received", "used", "used", "used"]
    assert len({e["ts"] for e in history["events"]}) == 4  # each keeps its own time


def test_expired_units_are_not_verified_stock(conn, cfg):
    put(conn, cfg, "PHARM", 3, days=-1)
    history = trace.history(conn, cfg, "adrenaline", "AB777", NOW)
    assert history["current"]["verified_units"] == 0
    assert history["current"]["expired_units"] == 3
    assert history["current"]["recorded_units"] == 3


def test_only_the_verified_part_of_a_drawer_is_counted(conn, cfg):
    """The same lot twice in one drawer: one part dated and seen, one never verified."""
    put(conn, cfg, "PHARM", 2)
    stock.add_units(conn, item="adrenaline", lot="AB777", expiry=None, qty=3,
                    location="PHARM", drawer="shelf", last_verified=None)
    history = trace.history(conn, cfg, "adrenaline", "AB777", NOW)
    assert history["current"]["verified_units"] == 2
    assert history["current"]["recorded_units"] == 5
