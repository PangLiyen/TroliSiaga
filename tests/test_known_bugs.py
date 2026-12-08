"""The known bugs from docs/CHECKLIST.md (found 8 Dec), one section each."""
from datetime import timedelta

import pytest
from fastapi.testclient import TestClient

from app import checks, db, replenish, stock, transfers
from app.main import app
from app.seed import seed

from conftest import NOW

EXPIRY = (NOW.date() + timedelta(days=200)).isoformat()


def put(conn, cfg, location, qty, item="adrenaline", lot="A1"):
    drawer = "shelf" if location == "PHARM" else cfg.items[item]["drawer"]
    stock.receive(conn, cfg, item=item, lot=lot, expiry=EXPIRY, qty=qty, location=location,
                  drawer=drawer, who="t", now=NOW)


def held(conn, location, item="adrenaline"):
    return conn.execute("SELECT COALESCE(SUM(qty), 0) FROM batches WHERE location=? AND item=?",
                        (location, item)).fetchone()[0]


@pytest.fixture
def client(tmp_path, monkeypatch):
    monkeypatch.setenv("TROLI_DB", str(tmp_path / "api.db"))
    with TestClient(app) as test_client:
        assert test_client.post("/api/demo/reset").status_code == 200
        yield test_client


# 1. "Used 1" tapped between a photo and its confirmation

def photo(conn, cfg, check, qty, item="adrenaline"):
    unit = {"item": item, "lot": "A1", "expiry": EXPIRY, "strength_read": True}
    checks.add_photo(conn, cfg, check_id=check, markers=[("ED", "1")],
                     reading={"units": [dict(unit) for _ in range(qty)], "unread": []})


def start(conn, cfg, mode="check"):
    return checks.start(conn, cfg, location=None, drawer=None, who="t", mode=mode, now=NOW)


def use(conn, cfg):
    stock.record_use(conn, cfg, item="adrenaline", location="ED", qty=1, who="t", now=NOW)


def confirm(conn, cfg, check):
    units = checks.review(conn, cfg, check, NOW)["units"]
    return checks.confirm(conn, cfg, check_id=check, units=units, who="t", now=NOW)


@pytest.mark.parametrize("mode", ["check", "after_use"])
def test_use_after_the_photo_survives_confirmation(conn, cfg, mode):
    put(conn, cfg, "ED", 5)
    check = start(conn, cfg, mode)
    photo(conn, cfg, check, 5)
    use(conn, cfg)
    done = confirm(conn, cfg, check)
    assert held(conn, "ED") == 4
    assert done["used_since_photo"] == 1
    # The use is logged once, and is not undone by a "found at scan" correction.
    logged = [tuple(r) for r in conn.execute(
        "SELECT type, qty FROM events WHERE type IN ('used','corrected')")]
    assert logged == [("used", 1)]


def test_a_second_photo_does_not_bring_the_used_unit_back(conn, cfg):
    put(conn, cfg, "ED", 5)
    check = start(conn, cfg)
    photo(conn, cfg, check, 5)
    use(conn, cfg)
    photo(conn, cfg, check, 4)
    confirm(conn, cfg, check)
    assert held(conn, "ED") == 4


def test_use_before_the_photo_is_not_taken_twice(conn, cfg):
    put(conn, cfg, "ED", 5)
    check = start(conn, cfg)
    use(conn, cfg)
    photo(conn, cfg, check, 4)
    assert confirm(conn, cfg, check)["used_since_photo"] == 0
    assert held(conn, "ED") == 4


def test_use_after_the_photo_cannot_fake_an_arrival(conn, cfg):
    put(conn, cfg, "ED", 5)
    put(conn, cfg, "PHARM", 5)
    sent = transfers.request(conn, cfg, source="PHARM", destination="ED", who="t", now=NOW,
                             lines=[{"item": "adrenaline", "qty": 1}])
    transfers.pick(conn, cfg, transfer_id=sent, who="t", now=NOW)
    transfers.dispatch(conn, transfer_id=sent, who="t", now=NOW)
    check = start(conn, cfg)
    photo(conn, cfg, check, 5)
    use(conn, cfg)
    assert confirm(conn, cfg, check)["arrived"] == []


# 2. A drawer confirmed empty shows "never verified"

def test_location_confirmed_empty_shows_when_it_was_verified(client):
    for drawer in ("1", "2"):
        check = client.post("/api/checks", json={
            "who": "A", "location": "ED", "drawer": drawer}).json()["id"]
        assert client.post(f"/api/checks/{check}/confirm",
                           json={"who": "A", "units": []}).status_code == 200
    ed = client.get("/api/state").json()["locations"]["ED"]
    assert ed["last_verified"] and not ed["stale"]


# 3. A name made only of spaces

@pytest.mark.parametrize("url, body", [
    ("/api/usage", {"item": "adrenaline", "location": "ED"}),
    ("/api/checks", {}),
    ("/api/checks/1/confirm", {"units": []}),
    ("/api/transfers", {"source": "PHARM", "destination": "ED",
                        "lines": [{"item": "adrenaline", "qty": 1}]}),
    ("/api/transfers/1/status", {"status": "picked"}),
    ("/api/trolleys/ED/signoff", {}),
])
def test_blank_name_is_rejected(client, url, body):
    assert client.post(url, json={**body, "who": "   "}).status_code == 422


# 4. A page refreshing during "Reset demo"

def test_reset_is_never_seen_half_done(tmp_path, cfg, monkeypatch):
    path = str(tmp_path / "reset.db")
    writer, reader = db.connect(path), db.connect(path)
    seed(writer, cfg, NOW)
    count = lambda: reader.execute("SELECT COUNT(*) FROM batches").fetchone()[0]
    before, during = count(), []
    log_event = stock.log_event
    monkeypatch.setattr(stock, "log_event", lambda *a, **k: (during.append(count()),
                                                             log_event(*a, **k)))
    seed(writer, cfg, NOW)
    assert during and set(during) == {before}
    assert count() == before


# 5. A request the pharmacy can no longer fill hides the escalation

def emptied_pharmacy(conn, cfg):
    """ED is short, the pharmacy has a request for it, then loses its adrenaline."""
    for ward, adrenaline in (("WARD5A", 5), ("ICU", 6)):  # not short, nothing to spare
        for key in cfg.items:
            put(conn, cfg, ward, adrenaline if key == "adrenaline" else 10, item=key)
    for key in cfg.items:
        if key not in ("adrenaline", "atropine"):
            put(conn, cfg, "ED", 10, item=key)
    put(conn, cfg, "ED", 4)
    put(conn, cfg, "ED", 1, item="atropine")
    put(conn, cfg, "PHARM", 10)
    put(conn, cfg, "PHARM", 10, item="atropine")
    [first] = replenish.run(conn, cfg, NOW)
    batch = conn.execute("SELECT id FROM batches WHERE location='PHARM'"
                         " AND item='adrenaline'").fetchone()[0]
    stock.correct(conn, batch_id=batch, qty=0, who="t", reason="broken", now=NOW)
    return first


def escalated(conn, cfg):
    return {(e["item"], e["location"]) for e in replenish.plan(conn, cfg, NOW)[1]}


def test_unfillable_request_does_not_hide_the_escalation(conn, cfg):
    emptied_pharmacy(conn, cfg)
    assert ("adrenaline", "ED") in escalated(conn, cfg)


def test_other_items_on_an_unfillable_request_are_requested_again_once(conn, cfg):
    first = emptied_pharmacy(conn, cfg)
    [second] = replenish.run(conn, cfg, NOW)
    assert second != first
    lines = transfers.get(conn, second)["lines"]
    assert [l["item"] for l in lines] == ["atropine"]
    assert replenish.run(conn, cfg, NOW) == []  # it does not grow on every change
    assert transfers.get(conn, second)["lines"] == lines
