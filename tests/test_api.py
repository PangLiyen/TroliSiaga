import io

import pytest
from fastapi.testclient import TestClient

from app import labels
from app.main import PAGES, app


@pytest.fixture
def client(tmp_path, monkeypatch):
    monkeypatch.setenv("TROLI_DB", str(tmp_path / "api.db"))
    with TestClient(app) as test_client:
        assert test_client.post("/api/demo/reset").status_code == 200
        yield test_client


def test_pages_serve(client):
    for page in PAGES:
        assert client.get(f"/{page}").status_code == 200


def test_state_use_and_transfer(client):
    state = client.get("/api/state").json()
    assert state["locations"]["ICU"]["stale"] and not state["locations"]["ED"]["stale"]

    use = {"item": "adrenaline", "location": "ED", "who": "Nurse A"}
    assert client.post("/api/usage", json=use).status_code == 200
    assert client.post("/api/usage", json={**use, "qty": 99}).status_code == 409

    made = client.post("/api/transfers", json={
        "source": "PHARM", "destination": "ED", "who": "Pharmacist",
        "lines": [{"item": "adrenaline", "qty": 1}]})
    assert made.status_code == 201
    url = f"/api/transfers/{made.json()['id']}/status"
    for status in ("picked", "in_transit"):
        assert client.post(url, json={"status": status, "who": "P"}).json()["status"] == status
    # Arrival cannot be declared by hand.
    assert client.post(url, json={"status": "arrived", "who": "P"}).status_code == 422


def test_photo_to_confirm(client, cfg):
    sheet = labels.sheet(cfg, "ED", "1", [
        {"name": "Adrenaline", "strength": "1 mg/mL", "lot": "OLD001", "expiry": "2020-01-31"}])
    buffer = io.BytesIO()
    sheet.save(buffer, "JPEG")
    check = client.post("/api/checks", json={"who": "Nurse A"}).json()["id"]
    review = client.post(f"/api/checks/{check}/photos",
                         files={"photo": ("a.jpg", buffer.getvalue(), "image/jpeg")}).json()
    assert (review["location"], review["drawer"]) == ("ED", "1")
    # Nothing changes until a person confirms.
    assert client.get("/api/state").json()["trolleys"]["ED"]["state"] == "awaiting sign-off"
    done = client.post(f"/api/checks/{check}/confirm",
                       json={"who": "Nurse A", "units": review["units"]}).json()
    assert done["transfer_requests"]
    assert client.get("/api/state").json()["trolleys"]["ED"]["state"] == "not ready"


def test_bad_photo_refused(client):
    check = client.post("/api/checks", json={"who": "A"}).json()["id"]
    sent = client.post(f"/api/checks/{check}/photos",
                       files={"photo": ("a.jpg", b"not a picture", "image/jpeg")})
    assert sent.status_code == 422


def test_find_metrics_and_live_updates(client):
    found = client.get("/api/find", params={"q": "adrenaline", "here": "ED"}).json()
    assert found["groups"][0]["results"][0]["location"] == "ED"
    assert client.get("/api/metrics").json() == {"timings": [], "reading_accuracy": None}
    with client.websocket_connect("/ws") as socket:
        client.post("/api/usage", json={"item": "glucose", "location": "ED", "who": "A"})
        assert socket.receive_text() == "changed"
