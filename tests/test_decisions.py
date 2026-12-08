"""Milestone 2: unsafe donor refused; expired never suggested; sign-off cancels on use."""
from datetime import timedelta

import pytest

from app import db, forecast, replenish, status, stock, transfers
from app.seed import seed

from conftest import NOW


def put(conn, cfg, location, qty, item="adrenaline", days=200, lot="A1"):
    drawer = "shelf" if location == "PHARM" else cfg.items[item]["drawer"]
    stock.receive(conn, cfg, item=item, lot=lot,
                  expiry=(NOW.date() + timedelta(days=days)).isoformat(), qty=qty,
                  location=location, drawer=drawer, who="t", now=NOW)


def fill(conn, cfg, location, spare=3):
    """A checked trolley holding every item with some to spare."""
    for key, item in cfg.items.items():
        put(conn, cfg, location, item["required"] + spare, item=key)
    for drawer in cfg.locations[location]["drawers"]:
        conn.execute("INSERT INTO checks (location, drawer, started_at, confirmed_at)"
                     " VALUES (?,?,?,?)",
                     (location, drawer, NOW.isoformat(), NOW.isoformat()))


def requests(conn, cfg):
    return {(t["source"], t["destination"]): {l["item"]: l["qty"] for l in t["lines"]}
            for t in transfers.listing(conn, cfg, NOW)}


def test_forecast_formula(conn, cfg):
    assert forecast.usage_rate(conn, cfg, "adrenaline", "ED", NOW)["rate"] == 1.0
    assert forecast.poisson_above(1.0, -1) == 1.0
    assert forecast.poisson_above(1.0, 0) == pytest.approx(0.6321, abs=1e-4)
    assert forecast.poisson_above(1.0, 1) == pytest.approx(0.2642, abs=1e-4)
    put(conn, cfg, "ED", 7)
    stock.record_use(conn, cfg, item="adrenaline", location="ED", qty=1, who="t", now=NOW)
    later = NOW + timedelta(days=6)
    rate = forecast.usage_rate(conn, cfg, "adrenaline", "ED", later)
    assert rate["rate"] == pytest.approx((1.0 * 14 + 1) / (14 + 6))
    assert rate["basis"] == "mostly assumption"


def test_alert_requests_from_pharmacy_once(conn, cfg):
    put(conn, cfg, "PHARM", 30)
    put(conn, cfg, "ED", 4)
    for key in cfg.items:  # keep other wards out of the picture
        for ward in ("WARD5A", "ICU"):
            put(conn, cfg, ward, 10, item=key)
    replenish.run(conn, cfg, NOW)
    replenish.run(conn, cfg, NOW)
    mine = [t for t in transfers.listing(conn, cfg, NOW) if t["destination"] == "ED"]
    adrenaline = [l for t in mine for l in t["lines"] if l["item"] == "adrenaline"]
    assert adrenaline == [{"item": "adrenaline", "qty": 2}]  # up to 6: below the alert line


def test_safe_ward_donates_when_pharmacy_is_empty(conn, cfg):
    put(conn, cfg, "ICU", 12)
    put(conn, cfg, "ED", 5)
    replenish.run(conn, cfg, NOW)
    assert requests(conn, cfg)[("ICU", "ED")]["adrenaline"] == 1


def test_unsafe_donor_refused(conn, cfg):
    put(conn, cfg, "ICU", 6)  # one above required, but giving it would leave ICU at risk
    put(conn, cfg, "ED", 5)
    replenish.run(conn, cfg, NOW)
    assert "adrenaline" not in requests(conn, cfg).get(("ICU", "ED"), {})
    escalated = replenish.plan(conn, cfg, NOW)[1]
    assert any(e["item"] == "adrenaline" and e["location"] == "ED" for e in escalated)
    # A request made by hand is refused at approval too.
    tid = transfers.request(conn, cfg, source="ICU", destination="ED",
                            lines=[{"item": "adrenaline", "qty": 1}], who="t", now=NOW)
    with pytest.raises(stock.StockError, match="unsafe donor"), db.transaction(conn):
        transfers.pick(conn, cfg, transfer_id=tid, who="t", now=NOW)


def test_expired_never_suggested(conn, cfg):
    put(conn, cfg, "PHARM", 20, days=-1, lot="OLD")
    put(conn, cfg, "ICU", 20, days=-1, lot="OLD")
    put(conn, cfg, "ED", 4)
    replenish.run(conn, cfg, NOW)
    assert not any("adrenaline" in lines for lines in requests(conn, cfg).values())
    assert not [m for m in replenish.expiry_moves(conn, cfg, NOW) if m["lot"] == "OLD"]
    assert status.item_status(conn, cfg, "adrenaline", "ICU", NOW)["status"] == "expired"


def test_signoff_cancels_on_use(conn, cfg):
    fill(conn, cfg, "ED")
    assert status.trolley_status(conn, cfg, "ED", NOW)["state"] == "awaiting sign-off"
    status.sign_off(conn, cfg, location="ED", who="Nurse A", now=NOW)
    assert status.trolley_status(conn, cfg, "ED", NOW)["state"] == "ready"
    stock.record_use(conn, cfg, item="adrenaline", location="ED", qty=1, who="t", now=NOW)
    assert status.trolley_status(conn, cfg, "ED", NOW)["state"] == "awaiting sign-off"


def test_signoff_cancels_on_rescan(conn, cfg):
    fill(conn, cfg, "ED")
    status.sign_off(conn, cfg, location="ED", who="Nurse A", now=NOW)
    conn.execute("INSERT INTO checks (location, drawer, started_at, confirmed_at)"
                 " VALUES ('ED','1',?,?)", (NOW.isoformat(), NOW.isoformat()))
    assert status.trolley_status(conn, cfg, "ED", NOW)["state"] == "awaiting sign-off"


def test_trolley_states(conn, cfg):
    state = lambda: status.trolley_status(conn, cfg, "ED", NOW)["state"]
    assert state() == "not checked"
    with pytest.raises(stock.StockError):
        status.sign_off(conn, cfg, location="ED", who="Nurse A", now=NOW)
    fill(conn, cfg, "ED")
    put(conn, cfg, "ED", 1, days=10, lot="SOON")
    assert state() == "needs review"
    put(conn, cfg, "ED", 1, days=-1, lot="OLD")
    assert state() == "not ready"


def test_expiry_move_goes_to_busier_ward(conn, cfg):
    put(conn, cfg, "PHARM", 10, lot="NEW")
    put(conn, cfg, "WARD5A", 2, days=5, lot="SOON")
    [move] = replenish.expiry_moves(conn, cfg, NOW)
    assert (move["from"], move["to"], move["qty"]) == ("WARD5A", "ED", 2)
    assert transfers.listing(conn, cfg, NOW) == []  # never automatic


def test_demo_step_5(conn, cfg):
    seed(conn, cfg, NOW)
    for ward in forecast.wards(cfg):
        assert status.trolley_status(conn, cfg, ward, NOW)["state"] == "awaiting sign-off"
    assert not any(c["warn"] for c in forecast.pharmacy_cover(conn, cfg, NOW))
    before = forecast.shortage(conn, cfg, "adrenaline", "ED", NOW)
    stock.record_use(conn, cfg, item="adrenaline", location="ED", qty=2, who="t", now=NOW)
    after = status.item_status(conn, cfg, "adrenaline", "ED", NOW)
    assert after["forecast"]["probability"] > before["probability"]
    assert after["status"] == "at_risk"


def test_approved_expiry_move_is_not_offered_again(conn, cfg):
    for location, drawer, lot, days, qty in (("PHARM", "shelf", "P", 400, 30),
                                             ("WARD5A", "1", "SOON", 5, 2)):
        stock.receive(conn, cfg, item="adrenaline", lot=lot,
                      expiry=(NOW.date() + timedelta(days=days)).isoformat(), qty=qty,
                      location=location, drawer=drawer, who="t", now=NOW)
    [move] = replenish.expiry_moves(conn, cfg, NOW)
    transfers.request(conn, cfg, source=move["from"], destination=move["to"], who="c", now=NOW,
                      lines=[{"item": move["item"], "qty": move["qty"]}])
    assert replenish.expiry_moves(conn, cfg, NOW) == []
