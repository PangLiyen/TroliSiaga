"""Confirming a check replaces one drawer, matches arrivals and never invents usage."""
from datetime import timedelta

import pytest

from app import checks, status, stock, transfers

from conftest import NOW

DATE = (NOW.date() + timedelta(days=200)).isoformat()


def unit(item="adrenaline", qty=1, lot="A1", expiry=DATE):
    return {"item": item, "lot": lot, "expiry": expiry, "qty": qty, "strength_read": True}


def scan(conn, cfg, units, photo=True, mode="check", reductions=None, location="ED"):
    drawer = "shelf" if location == "PHARM" else "1"
    check_id = checks.start(conn, cfg, location=None if photo else location,
                            drawer=None if photo else drawer, who="n", mode=mode, now=NOW)
    if photo:
        reading = {"units": [u for u in units for _ in range(u["qty"])], "unread": []}
        checks.add_photo(conn, cfg, check_id=check_id, reading=reading,
                         markers=[(location, drawer)])
    return checks.confirm(conn, cfg, check_id=check_id, units=units, who="n", now=NOW,
                          reductions=reductions)


def events(conn, type):
    return conn.execute("SELECT COALESCE(SUM(qty),0) FROM events WHERE type=?",
                        (type,)).fetchone()[0]


def recorded(conn, location="ED"):
    return {(r["lot"], r["expiry"]): r["qty"] for r in conn.execute(
        "SELECT * FROM batches WHERE location=?", (location,))}


def test_confirm_replaces_only_that_drawer(conn, cfg):
    stock.receive(conn, cfg, item="glucose", lot="G", expiry=DATE, qty=2, location="ED",
                  drawer="2", who="t", now=NOW)
    scan(conn, cfg, [unit(qty=5)])
    scan(conn, cfg, [unit(qty=4)])
    assert recorded(conn) == {("A1", DATE): 4, ("G", DATE): 2}
    assert events(conn, "used") == 0  # missing is not "used"
    reason = conn.execute("SELECT reason FROM events WHERE qty < 0").fetchone()[0]
    assert reason == "not seen at scan"


def test_after_use_needs_every_reduction_explained(conn, cfg):
    scan(conn, cfg, [unit(qty=5)])
    with pytest.raises(stock.StockError):
        scan(conn, cfg, [unit(qty=2)], mode="after_use")
    scan(conn, cfg, [unit(qty=2)], mode="after_use",
         reductions={"adrenaline": {"used": 2, "moved": 1}})
    assert events(conn, "used") == 2


def test_expired_unit_taken_out_is_logged_as_removed(conn, cfg):
    old = (NOW.date() - timedelta(days=1)).isoformat()
    scan(conn, cfg, [unit(qty=1), unit(lot="OLD", expiry=old)])
    scan(conn, cfg, [unit(qty=1)])
    assert events(conn, "removed_expired") == 1


def arriving(conn, cfg):
    scan(conn, cfg, [unit(qty=10, lot="P1")], location="PHARM")
    tid = transfers.request(conn, cfg, source="PHARM", destination="ED",
                            lines=[{"item": "adrenaline", "qty": 1}], who="t", now=NOW)
    transfers.pick(conn, cfg, transfer_id=tid, who="t", now=NOW)
    transfers.dispatch(conn, transfer_id=tid, who="t", now=NOW)
    return tid


def test_destination_photo_confirms_arrival_without_double_counting(conn, cfg):
    tid = arriving(conn, cfg)
    assert scan(conn, cfg, [unit(lot="P1")])["arrived"] == [tid]
    assert recorded(conn) == {("P1", DATE): 1}
    assert not conn.execute("SELECT 1 FROM events WHERE reason='found at scan'"
                            " AND \"to\"='ED'").fetchone()


def test_typed_entry_cannot_confirm_arrival(conn, cfg):
    tid = arriving(conn, cfg)
    assert scan(conn, cfg, [unit(lot="P1")], photo=False)["arrived"] == []
    assert transfers.get(conn, tid)["status"] == "in_transit"


def test_scan_cancels_signoff_and_unread_date_needs_review(conn, cfg):
    for key, item in cfg.items.items():
        stock.receive(conn, cfg, item=key, lot="S", expiry=DATE, qty=item["required"] + 3,
                      location="ED", drawer=item["drawer"], who="t", now=NOW)
    first_drawer = [unit(k, v["required"] + 3, lot="S") for k, v in cfg.items.items()
                    if v["drawer"] == "1"]
    scan(conn, cfg, first_drawer)
    conn.execute("INSERT INTO checks (location, drawer, started_at, confirmed_at)"
                 " VALUES ('ED','2',?,?)", (NOW.isoformat(), NOW.isoformat()))
    status.sign_off(conn, cfg, location="ED", who="Nurse A", now=NOW)
    first_drawer[0]["expiry"] = None
    first_drawer.append(unit(first_drawer[0]["item"], cfg.items[first_drawer[0]["item"]]
                             ["required"], lot="T"))
    scan(conn, cfg, first_drawer)
    assert status.trolley_status(conn, cfg, "ED", NOW)["state"] == "needs review"


def test_marker_must_agree_with_chosen_drawer(conn, cfg):
    check_id = checks.start(conn, cfg, location="ED", drawer="2", who="n", mode="check", now=NOW)
    with pytest.raises(stock.StockError, match="marker"):
        checks.add_photo(conn, cfg, check_id=check_id, reading={"units": [], "unread": []},
                         markers=[("ED", "1")])


def test_overlapping_photos_do_not_double_count():
    photo = {"units": [unit(), unit()]}
    assert checks.combined_units([photo, {"units": [unit(expiry=None)]}])[0]["qty"] == 2


@pytest.mark.parametrize("photo", [True, False])
def test_refused_after_use_check_says_what_to_explain(conn, cfg, photo):
    scan(conn, cfg, [unit(qty=5)])
    with pytest.raises(checks.Unexplained) as refused:
        scan(conn, cfg, [unit(qty=3)], mode="after_use", photo=photo)
    assert refused.value.not_seen == [
        {"item": "adrenaline", "recorded": 5, "seen": 3, "missing": 2}]
