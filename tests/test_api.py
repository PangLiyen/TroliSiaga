import io

import pytest
from fastapi.testclient import TestClient
from PIL import Image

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


def test_find_page_offers_the_item_list_without_replacing_the_search(client):
    """A picker helps a nurse who cannot recall a name; typing must still work.

    The list is built from /api/state, so it cannot drift from config.yaml. Search and
    the separate grouping for look-alike names stay as they are.
    """
    page = client.get("/find").text
    assert "find.js" in page
    assert 'name="q"' in page  # the typo-tolerant search box is still the way in

    script = client.get("/static/find.js").text
    assert "itemPicker" in script  # the popup exists
    assert "s.items" in script  # fed from state, not a second hard-coded list
    assert "/api/find?q=" in script  # searching is unchanged
    # Choosing an item goes through the same search, so grouping is not bypassed.
    assert '"/find?q="' in script


def test_every_item_in_the_picker_can_be_found_by_its_own_name(client):
    """Picking an item must lead to results, never to "No item on the list matches".

    The picker sends the item's name. Each name therefore has to match itself.
    """
    items = client.get("/api/state").json()["items"]
    assert items, "the picker would be empty"
    for key, item in items.items():
        groups = client.get("/api/find", params={"q": item["name"]}).json()["groups"]
        assert groups, f"picking {item['name']} would find nothing"
        assert groups[0]["item"] == key, f"{item['name']} matched {groups[0]['item']} first"
        assert groups[0]["exact"], f"{item['name']} did not match exactly"


def test_scan_page_takes_a_photo_on_the_second_tap_not_the_first(client):
    """First tap aims, second tap captures. Nothing is photographed before the person aims.

    Opening the camera and immediately taking a frame photographs whatever the phone
    happened to be pointing at, so the two steps are separate: one button that opens
    the camera, then the same button captures once a picture is on screen.
    """
    script = client.get("/static/scan.js").text
    # One button drives the camera, not two.
    assert "Open live camera" not in script
    assert "Scan the drawer" in script
    # It waits for a real frame, so the second tap has a picture to take.
    assert "loadedmetadata" in script or "canplay" in script
    # A refused or unsupported camera explains itself and leaves the photo route open.
    assert "NotAllowedError" in script
    assert "Photo from camera app or file" in script
    # Confirmation still exists and is still a separate action (spec section 4).
    assert "Confirm and save" in script
    # No video leaves the device.
    assert "MediaRecorder" not in script


def test_scan_camera_does_not_capture_as_soon_as_it_opens(client):
    """The camera opens on the first tap and waits. Capturing is the next tap, not the same one.

    A single handler that opens the camera and then draws a frame cannot leave the person
    time to aim, so opening and capturing must be separate steps in the code as well.
    """
    script = client.get("/static/scan.js").text
    # The old combined helper opened the camera and captured in one go. It must be gone.
    assert "cameraAndCapture" not in script
    # Opening the camera must not lead straight into capture().
    for line in script.splitlines():
        if "openCamera" in line and "function" not in line and "async function" not in line:
            assert "capture()" not in line, f"openCamera is followed by a capture: {line.strip()}"
    # And capture() must not be reached from the streaming promise that follows openCamera.
    assert "await firstFrame();\n  await capture();" not in script
    # The second tap is what takes the photo.
    assert "capture" in script and "Close camera" in script


def test_find_picker_survives_a_background_refresh_while_it_is_open(client):
    """A refresh every 15 s must not wipe the list under the person's finger.

    The picker is open because the field is empty and focused. A timer or WebSocket
    redraw at that moment rebuilds #content and the list disappears mid-tap, so a
    background refresh is skipped while the picker is showing.
    """
    script = client.get("/static/find.js").text
    lines = script.splitlines()
    live_line = next((l for l in lines if l.startswith("live(")), "")
    assert live_line, "find.js no longer calls live()"
    assert "canRefresh" in live_line, "the background refresh is not gated at all"

    # The gate itself must name the open picker, or it would never hold anything back.
    start = next(i for i, l in enumerate(lines) if "function canRefresh" in l)
    body = "\n".join(lines[start:start + 4])
    assert "pickerOpen" in body, "a refresh would redraw the picker while it is open"
    # Typing must still refresh normally: the gate closes only on the open picker and the
    # open "I am at" menu, never on ordinary page use.
    assert "/api/find?q=" in script


def test_find_picker_is_placed_below_the_search_field(client):
    """A tap on the search box must show the list on screen, not further down the page.

    The search box sits in the header. A list appended to the end of <main> lands below
    the page title, off a phone screen, so the tap looks like it did nothing.
    """
    script = client.get("/static/find.js").text
    # The picker is tied to the search field, not only to #content.
    assert "searchBox" in script
    assert "itemPicker" in script
    # It is anchored to the field it belongs to.
    assert "after(" in script or "position" in script or "popup" in script.lower()

    style = client.get("/static/style.css").text
    assert ".picker" in style, "the picker needs its own placement rules"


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


@pytest.mark.parametrize("colour", ["white", "black"])
def test_photo_without_a_marker_is_read_not_rejected(client, colour):
    buffer = io.BytesIO()
    Image.new("RGB", (800, 600), colour).save(buffer, "JPEG")
    check = client.post("/api/checks", json={"who": "A"}).json()["id"]
    review = client.post(f"/api/checks/{check}/photos",
                         files={"photo": ("a.jpg", buffer.getvalue(), "image/jpeg")})
    assert review.status_code == 200
    assert (review.json()["location"], review.json()["units"]) == (None, [])


def test_bad_photo_refused(client):
    check = client.post("/api/checks", json={"who": "A"}).json()["id"]
    sent = client.post(f"/api/checks/{check}/photos",
                       files={"photo": ("a.jpg", b"not a picture", "image/jpeg")})
    assert sent.status_code == 422


def test_find_metrics_and_live_updates(client):
    found = client.get("/api/find", params={"q": "adrenaline", "here": "ED"}).json()
    assert found["groups"][0]["results"][0]["location"] == "ED"
    metrics = client.get("/api/metrics").json()
    assert (metrics["timings"], metrics["recording"]) == ([], False)
    with client.websocket_connect("/ws") as socket:
        client.post("/api/usage", json={"item": "glucose", "location": "ED", "who": "A"})
        assert "alert" in socket.receive_json()


def test_timings_only_recorded_when_hosted(client, monkeypatch):
    sample = {"kind": "photo_bytes", "value": 1000, "network": "5G"}
    assert client.post("/api/metrics", json=sample).json() == {"recorded": False}
    monkeypatch.setenv("TROLI_RECORD_METRICS", "1")
    assert client.post("/api/metrics", json=sample).json() == {"recorded": True}
    assert client.post("/api/metrics", json={**sample, "network": "6G"}).status_code == 422
    client.post("/api/demo/reset")  # measured timings survive a demo reset
    [row] = client.get("/api/metrics").json()["summary"]
    assert (row["network"], row["count"], row["median"]) == ("5G", 1, 1000)


def test_new_timings_are_pushed_to_open_pages(client, monkeypatch):
    monkeypatch.setenv("TROLI_RECORD_METRICS", "1")
    with client.websocket_connect("/ws") as socket:
        for value in (10, 30):
            client.post("/api/metrics", json={"kind": "photo_bytes", "value": value,
                                              "network": "5G"})
            assert socket.receive_json() == {"metrics": True}
    [row] = client.get("/api/metrics").json()["summary"]
    assert (row["median"], row["latest"]) == (20, 30)


def test_alert_delivery_is_timed_once_per_screen(client, monkeypatch):
    monkeypatch.setenv("TROLI_RECORD_METRICS", "1")
    with client.websocket_connect("/ws") as socket:
        client.post("/api/transfers", json={"source": "PHARM", "destination": "ED", "who": "A",
                                            "lines": [{"item": "glucose", "qty": 1}]})
        message = socket.receive_json()
        assert message["alert"]
        for _ in range(2):
            socket.send_json({"ack": message["id"], "network": "4G"})
        socket.send_text("not json")
        assert socket.receive_json() == {"metrics": True}
        client.post("/api/usage", json={"item": "magnesium_sulfate", "location": "ICU",
                                        "who": "A", "qty": 1})
        socket.receive_json()
    timings = client.get("/api/metrics").json()["timings"]
    assert [t["kind"] for t in timings] == ["alert_delivery_ms"]


def test_live_connection_timings(client, monkeypatch):
    assert client.get("/api/ping").json() == {}
    monkeypatch.setenv("TROLI_RECORD_METRICS", "1")
    for value in range(120):
        client.post("/api/metrics", json={"kind": "ping_ms", "value": value, "network": "Wi-Fi"})
    body = client.get("/api/metrics").json()
    [row] = body["summary"]
    assert (row["count"], row["latest"]) == (120, 119)  # the summary covers every sample
    assert len(body["timings"]) == 100  # the list sent to pages does not grow without end
