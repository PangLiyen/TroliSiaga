"""Gateway reports, usage by hour and the runner's task list."""
from datetime import timedelta

import pytest
from fastapi.testclient import TestClient

from app import db, stock, tracking
from app.main import app
from app.seed import seed

from conftest import NOW


@pytest.fixture
def client(tmp_path, monkeypatch):
    monkeypatch.setenv("TROLI_DB", str(tmp_path / "api.db"))
    with TestClient(app) as test_client:
        assert test_client.post("/api/demo/reset").status_code == 200
        yield test_client


def report(client, gateway, *assets, **extra):
    return client.post("/api/gateway/reports",
                       json={"gateway": gateway, "assets": list(assets), **extra})


def asset(state, key):
    return next(a for a in state["tracking"]["assets"] if a["asset"] == key)


# --- gateway reports ----------------------------------------------------------

def test_expected_assets_are_trolleys_and_deliveries_on_the_move(client):
    found = client.get("/api/state").json()["tracking"]
    # The seeded scene has one transfer already in transit.
    assert {a["asset"] for a in found["assets"]} == {"trolley:ED", "trolley:WARD5A",
                                                    "trolley:ICU", "transfer:1"}
    assert (found["reporting"], found["expected"]) == (0, 4)
    assert asset({"tracking": found}, "trolley:ED")["gateway"] is None


def test_a_report_says_where_an_asset_is(client):
    assert report(client, "GW-CORR-A", "transfer:1", simulated=True).status_code == 200
    state = client.get("/api/state").json()
    seen = asset(state, "transfer:1")
    assert (seen["zone"], seen["reporting"], seen["simulated"]) == ("Corridor A", True, True)
    assert state["tracking"]["reporting"] == 1


def test_reports_change_no_stock_and_confirm_nothing(client):
    before = client.get("/api/state").json()
    report(client, "GW-ICU", "transfer:1")  # at the destination, but nobody scanned it
    after = client.get("/api/state").json()
    assert after["batches"] == before["batches"]
    assert after["events"] == before["events"]
    assert after["transfers"][0]["status"] == "in_transit"
    assert after["locations"]["ICU"]["last_verified"] == before["locations"]["ICU"]["last_verified"]


@pytest.mark.parametrize("gateway, key", [
    ("GW-NOPE", "trolley:ED"), ("GW-ED", "trolley:NOPE"), ("GW-ED", "transfer:999"),
    ("GW-ED", "trolley:PHARM"), ("GW-ED", "nonsense")])
def test_unknown_gateway_or_asset_is_rejected(client, gateway, key):
    assert report(client, gateway, "trolley:ED", key).status_code == 409
    # All or nothing: the valid asset in the same report was not recorded either.
    assert client.get("/api/state").json()["tracking"]["reporting"] == 0


def test_silence_and_time_in_one_zone(conn, cfg):
    seed(conn, cfg, NOW)
    tracking.report(conn, cfg, "GW-CORR-A", ["transfer:1"], False, NOW)
    later = NOW + timedelta(seconds=45)
    tracking.report(conn, cfg, "GW-CORR-A", ["transfer:1"], False, later)
    seen = asset({"tracking": tracking.summary(conn, cfg, later + timedelta(seconds=10))},
                 "transfer:1")
    assert (seen["seconds_ago"], seen["in_zone_seconds"], seen["reporting"]) == (10, 55, True)
    quiet = asset({"tracking": tracking.summary(conn, cfg, later + timedelta(seconds=61))},
                  "transfer:1")
    assert not quiet["reporting"] and quiet["zone"] == "Corridor A"  # last known, not current
    # A new zone restarts the clock.
    tracking.report(conn, cfg, "GW-ICU", ["transfer:1"], False, later + timedelta(seconds=70))
    moved = asset({"tracking": tracking.summary(conn, cfg, later + timedelta(seconds=70))},
                  "transfer:1")
    assert moved["in_zone_seconds"] == 0


def test_reset_forgets_positions(client):
    report(client, "GW-ED", "trolley:ED")
    client.post("/api/demo/reset")
    assert client.get("/api/state").json()["tracking"]["reporting"] == 0


def test_open_pages_hear_only_about_movement(client):
    with client.websocket_connect("/ws") as socket:
        report(client, "GW-ED", "trolley:ED")
        assert socket.receive_json() == {"tracking": True}
        report(client, "GW-ED", "trolley:ED")  # same place: nothing to redraw
        report(client, "GW-CORR-A", "trolley:ED")
        assert socket.receive_json() == {"tracking": True}
        client.post("/api/demo/reset")
        assert "alert" in socket.receive_json()  # and no extra message in between


# --- usage by hour ------------------------------------------------------------

def test_use_is_counted_by_local_hour(conn, cfg):
    stock.receive(conn, cfg, item="adrenaline", lot="A1", expiry="2027-06-30", qty=9,
                  location="ED", drawer="1", who="t", now=NOW)
    for at, qty in ((NOW, 2), (NOW + timedelta(hours=1), 1), (NOW - timedelta(days=40), 1)):
        stock.record_use(conn, cfg, item="adrenaline", location="ED", qty=qty, who="t", now=at)
    hours = tracking.usage_by_hour(conn, cfg, NOW + timedelta(hours=2))
    # NOW is 09:00 UTC, 17:00 in Malaysia. The use 40 days ago is outside the window.
    assert hours["ED"]["hours"][17] == 2 and hours["ED"]["hours"][18] == 1
    assert sum(hours["ED"]["hours"]) == 3
    assert hours["ED"]["simulated"] == 0
    assert sum(hours["ICU"]["hours"]) == 0


def test_seeded_use_is_spread_over_the_day_and_marked(conn, cfg):
    seed(conn, cfg, NOW)
    hours = tracking.usage_by_hour(conn, cfg, NOW)["ED"]
    assert sum(1 for n in hours["hours"] if n) > 6
    assert hours["simulated"] == sum(hours["hours"])
    total = sum(stock.used_in_window(conn, item, "ED", NOW, cfg.settings["usage_window_days"])
                for item in cfg.items)
    assert sum(hours["hours"]) == total


# --- the runner ---------------------------------------------------------------

def test_runner_page_and_walking_time(client):
    assert client.get("/runner").status_code == 200
    [transfer] = client.get("/api/state").json()["transfers"]
    assert transfer["walk_minutes"] == 5  # pharmacy to ICU


def test_picking_alerts_the_runner(client):
    made = client.post("/api/transfers", json={
        "source": "PHARM", "destination": "ED", "who": "P",
        "lines": [{"item": "adrenaline", "qty": 1}]}).json()
    with client.websocket_connect("/ws") as socket:
        client.post(f"/api/transfers/{made['id']}/status", json={"status": "picked", "who": "P"})
        assert socket.receive_json()["alert"]
