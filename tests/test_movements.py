"""Milestone 1: stock follows movements; planned moves are not usage; stalled is flagged."""
import sqlite3
from datetime import timedelta

import pytest

from app import db, stock, transfers
from app.seed import seed

from conftest import NOW


def put(conn, cfg, location, drawer, lot, qty, days=200, item="adrenaline"):
    stock.receive(conn, cfg, item=item, lot=lot,
                  expiry=(NOW.date() + timedelta(days=days)).isoformat(), qty=qty,
                  location=location, drawer=drawer, who="t", now=NOW)


def units(conn, location, item="adrenaline"):
    return conn.execute("SELECT COALESCE(SUM(qty), 0) FROM batches WHERE location=? AND item=?",
                        (location, item)).fetchone()[0]


def send(conn, cfg, qty, now=NOW, source="PHARM", destination="ED"):
    tid = transfers.request(conn, cfg, source=source, destination=destination,
                            lines=[{"item": "adrenaline", "qty": qty}], who="t", now=now)
    transfers.pick(conn, cfg, transfer_id=tid, who="t", now=now)
    transfers.dispatch(conn, transfer_id=tid, who="t", now=now)
    return tid


def test_stock_follows_movements(conn, cfg):
    put(conn, cfg, "PHARM", "shelf", "A1", 10)
    tid = send(conn, cfg, 3)
    assert (units(conn, "PHARM"), units(conn, "TRANSIT"), units(conn, "ED")) == (7, 3, 0)

    done = transfers.confirm_arrival(conn, cfg, destination="ED", drawer="1",
                                     seen={("adrenaline", "A1"): 3}, who="t", now=NOW)
    assert done == [tid]
    assert (units(conn, "TRANSIT"), units(conn, "ED")) == (0, 3)
    types = [r[0] for r in conn.execute("SELECT type FROM events ORDER BY id")]
    assert types == ["received", "planned_transfer", "picked", "dispatched", "arrived"]


def test_partial_or_wrong_lot_scan_stays_in_transit(conn, cfg):
    put(conn, cfg, "PHARM", "shelf", "A1", 10)
    tid = send(conn, cfg, 3)
    assert transfers.confirm_arrival(conn, cfg, destination="ED", drawer="1",
                                     seen={("adrenaline", "ZZ"): 3}, who="t", now=NOW) == []
    assert transfers.confirm_arrival(conn, cfg, destination="ED", drawer="1",
                                     seen={("adrenaline", "A1"): 2}, who="t", now=NOW) == []
    assert (units(conn, "TRANSIT"), units(conn, "ED")) == (1, 2)
    assert transfers.get(conn, tid)["status"] == "in_transit"


def test_units_already_in_drawer_are_not_an_arrival(conn, cfg):
    put(conn, cfg, "PHARM", "shelf", "A1", 10)
    put(conn, cfg, "ED", "1", "A1", 2)
    send(conn, cfg, 1)
    transfers.confirm_arrival(conn, cfg, destination="ED", drawer="1",
                              seen={("adrenaline", "A1"): 2}, who="t", now=NOW)
    assert (units(conn, "TRANSIT"), units(conn, "ED")) == (1, 2)


def test_pick_takes_earliest_expiry_beyond_30_days(conn, cfg):
    put(conn, cfg, "PHARM", "shelf", "SOON", 5, days=20)
    put(conn, cfg, "PHARM", "shelf", "LATE", 5, days=300)
    put(conn, cfg, "PHARM", "shelf", "NEXT", 1, days=60)
    send(conn, cfg, 2)
    picked = dict(conn.execute("SELECT lot, qty FROM batches WHERE location='TRANSIT'"))
    assert picked == {"NEXT": 1, "LATE": 1}


def test_short_pick_changes_nothing(conn, cfg):
    put(conn, cfg, "PHARM", "shelf", "A1", 1)
    tid = transfers.request(conn, cfg, source="PHARM", destination="ED",
                            lines=[{"item": "adrenaline", "qty": 2}], who="t", now=NOW)
    with pytest.raises(stock.StockError), db.transaction(conn):
        transfers.pick(conn, cfg, transfer_id=tid, who="t", now=NOW)
    assert units(conn, "PHARM") == 1
    assert transfers.get(conn, tid)["status"] == "requested"


def test_planned_moves_restocks_and_corrections_are_not_usage(conn, cfg):
    put(conn, cfg, "PHARM", "shelf", "A1", 10)
    put(conn, cfg, "ED", "1", "A1", 8)
    send(conn, cfg, 2)
    send(conn, cfg, 1, source="ED", destination="ICU")
    batch_id = conn.execute("SELECT id FROM batches WHERE location='ED'").fetchone()[0]
    stock.correct(conn, batch_id=batch_id, qty=3, who="t", reason="miscount", now=NOW)
    assert stock.used_in_window(conn, "adrenaline", "ED", NOW, 30) == 0

    stock.record_use(conn, cfg, item="adrenaline", location="ED", qty=1, who="t", now=NOW)
    assert stock.used_in_window(conn, "adrenaline", "ED", NOW, 30) == 1
    assert units(conn, "ED") == 2


def test_expired_stock_cannot_be_recorded_as_used(conn, cfg):
    put(conn, cfg, "ED", "1", "OLD", 2, days=-1)
    with pytest.raises(stock.StockError):
        stock.record_use(conn, cfg, item="adrenaline", location="ED", qty=1, who="t", now=NOW)


def test_stalled_is_flagged_after_twice_walk_plus_five(conn, cfg):
    put(conn, cfg, "PHARM", "shelf", "A1", 10)
    send(conn, cfg, 1)  # PHARM -> ED walks 4 min, so the limit is 13 min
    stalled = lambda minutes: transfers.listing(
        conn, cfg, NOW + timedelta(minutes=minutes))[0]["stalled"]
    assert not stalled(13)
    assert stalled(14)


def test_event_log_is_append_only(conn, cfg):
    put(conn, cfg, "PHARM", "shelf", "A1", 1)
    for sql in ("DELETE FROM events", "UPDATE events SET qty = 0"):
        with pytest.raises(sqlite3.IntegrityError):
            conn.execute(sql)


def test_seed_is_all_simulated_and_repeatable(conn, cfg):
    seed(conn, cfg, NOW)
    first = conn.execute("SELECT COUNT(*) FROM events").fetchone()[0]
    seed(conn, cfg, NOW)
    assert conn.execute("SELECT COUNT(*) FROM events").fetchone()[0] == first
    for table in ("batches", "events", "transfers"):
        assert conn.execute(f"SELECT COUNT(*) FROM {table} WHERE simulated=0").fetchone()[0] == 0
    assert transfers.listing(conn, cfg, NOW)[0]["stalled"]
