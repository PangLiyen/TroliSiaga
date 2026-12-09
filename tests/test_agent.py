"""The agent saves and reserves only what agrees with MOR."""
import io
from datetime import timedelta

import pytest
from fastapi.testclient import TestClient

from app import agent, db, forecast, labels, mor, predict, stock, transfers
from app.main import app
from app.matching import match_name
from app.seed import seed

from conftest import NOW


@pytest.fixture
def client(tmp_path, monkeypatch):
    monkeypatch.setenv("TROLI_DB", str(tmp_path / "agent.db"))
    with TestClient(app) as test_client:
        test_client.post("/api/demo/reset")
        yield test_client


def drawer_one(client, cfg, change=lambda units: units):
    """Send a generated picture of ED drawer 1 as it is recorded, after `change`."""
    state = client.get("/api/state").json()
    units = [{"name": cfg.items[b["item"]]["name"], "strength": cfg.items[b["item"]]["strength"],
              "lot": b["lot"], "expiry": b["expiry"]}
             for b in state["batches"] if (b["location"], b["drawer"]) == ("ED", "1")
             for _ in range(b["qty"])]
    buffer = io.BytesIO()
    labels.sheet(cfg, "ED", "1", change(units)).save(buffer, "JPEG", quality=92)
    check = client.post("/api/checks", json={"who": "Nurse A"}).json()["id"]
    return client.post(f"/api/checks/{check}/photos", data={"auto": "true"},
                       files={"photo": ("a.jpg", buffer.getvalue(), "image/jpeg")}).json()


def test_clean_scan_saves_itself_but_does_not_sign_off(client, cfg):
    review = drawer_one(client, cfg)
    assert review["holds"] == [] and review["saved"]["location"] == "ED"
    assert client.get("/api/state").json()["trolleys"]["ED"]["state"] == "awaiting sign-off"


@pytest.mark.parametrize("change,reason", [
    (lambda u: u[1:], "not seen"),
    (lambda u: [{**u[0], "lot": "ZZ999"}, *u[1:]], "lot is not in MOR"),
    (lambda u: [{**u[0], "expiry": "2029-01-31"}, *u[1:]], "expiry differs from MOR"),
    (lambda u: [{**u[0], "expiry": "2020-01-31"}, *u[1:]], "past its expiry date"),
])
def test_doubtful_scan_waits_for_a_person(client, cfg, change, reason):
    before = client.get("/api/state").json()["batches"]
    review = drawer_one(client, cfg, change)
    assert review["saved"] is None
    assert any(reason in h["reason"] for h in review["holds"])
    assert client.get("/api/state").json()["batches"] == before


def test_pharmacy_stock_is_reserved_not_sent(client):
    for _ in range(2):
        used = client.post("/api/usage", json={"item": "adrenaline", "location": "ED",
                                               "who": "A"}).json()
        if used["reserved"]:
            break
    [transfer] = [t for t in client.get("/api/state").json()["transfers"]
                  if t["id"] in used["reserved"]]
    assert (transfer["status"], transfer["auto_reserved"]) == ("picked", True)


def test_ward_donor_is_left_for_a_person(conn, cfg):
    seed(conn, cfg, now=NOW)
    with db.transaction(conn):
        made = transfers.request(conn, cfg, source="ICU", destination="ED", who="system",
                                 lines=[{"item": "glucose", "qty": 1}], now=NOW)
        assert agent.reserve(conn, cfg, [made], NOW) == []


@pytest.mark.parametrize("text,expected", [
    ("Epinephrine", "adrenaline"), ("Dextrose", "glucose"),
    ("Norepinephrine", None), ("Epinephrin", None),
])
def test_mor_spellings_must_be_exact(cfg, text, expected):
    assert match_name(text, cfg) == expected


def test_mor_lists_registered_lots(conn, cfg):
    seed(conn, cfg, now=NOW)
    [item] = [i for i in mor.library(conn, cfg, NOW)["items"] if i["item"] == "atropine"]
    assert {"PH333", "TR333"} <= {l["lot"] for l in item["lots"]}


def row(conn, cfg, location, item):
    [found] = [r for r in predict.outlook(conn, cfg, NOW)["rows"]
               if (r["location"], r["item"]) == (location, item)]
    return found


def test_forecast_dates_a_shortage(conn, cfg):
    seed(conn, cfg, now=NOW)
    first = predict.outlook(conn, cfg, NOW)["rows"][0]
    assert first["likely_days"] is not None and first["act_by"] <= first["likely"]
    with db.transaction(conn):
        stock.record_use(conn, cfg, item=first["item"], location=first["location"],
                         qty=first["usable"] - first["required"] + 1, who="t", now=NOW)
    assert row(conn, cfg, first["location"], first["item"])["likely_days"] == 0


def test_heavier_use_is_learned(conn, cfg):
    seed(conn, cfg, now=NOW)
    before = row(conn, cfg, "ED", "adrenaline")
    with db.transaction(conn):
        for _ in range(12):
            stock.log_event(conn, now=NOW - timedelta(days=1), type="used",
                            item="adrenaline", qty=1, source="ED", who="t")
    after = row(conn, cfg, "ED", "adrenaline")
    assert after["rate"] > before["rate"] and after["within_7_days"] >= before["within_7_days"]


def test_agent_checks_itself_and_picks_the_best_model(conn, cfg):
    seed(conn, cfg, now=NOW)
    tests = predict.self_test(conn, cfg, NOW)
    assert {t["model"] for t in tests} == {*predict.MODELS, predict.BASELINE}
    assert predict.outlook(conn, cfg, NOW)["model"] == next(
        t["model"] for t in tests if t["learns"])
    assert [t["surprise"] for t in tests] == sorted(t["surprise"] for t in tests)


def test_agent_restocks_ahead_once_and_only_from_the_pharmacy(conn, cfg):
    seed(conn, cfg, now=NOW)
    with db.transaction(conn):
        made = predict.act(conn, cfg, NOW)
        assert made and predict.act(conn, cfg, NOW) == []  # what is coming is counted
    for transfer in (transfers.get(conn, i) for i in made):
        assert (transfer["source"], transfer["status"]) == ("PHARM", "picked")


def test_chance_is_certain_when_already_short_and_grows_with_time():
    assert predict.chance_above(2, 14, 1, -1) == 1.0
    assert predict.chance_above(2, 14, 1, 1) < predict.chance_above(2, 14, 7, 1)


def test_trends_cover_four_weeks(conn, cfg):
    seed(conn, cfg, now=NOW + timedelta())
    assert all(len(t["weeks"]) == 4 and min(t["weeks"]) >= 0
               for t in forecast.trends(conn, cfg, NOW))
