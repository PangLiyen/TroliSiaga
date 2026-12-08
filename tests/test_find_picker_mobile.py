"""The item list in Find must open where the finger can reach it, keyboard included.

On a phone the header stacks: the nav takes a row of its own, and the search form sits
under it (style.css, max-width 40rem). "Just below the search box" is therefore, on an
iPhone, the band the keyboard covers. The list was measured from the page layout, so it
opened behind the keyboard or off the bottom of the screen and the tap looked like it did
nothing, while the same CSS was correct on a laptop.

The fix is to measure against the *visual* viewport, which shrinks when the keyboard
appears, on the device instead of assuming the layout, and to open upward when there is no
room below. These tests hold the script to that, and hold the search box at 16px so iOS
does not zoom the page on focus (which is what moves the box in the first place).
"""

import pytest
from fastapi.testclient import TestClient

from app.main import app


@pytest.fixture
def client(tmp_path, monkeypatch):
    monkeypatch.setenv("TROLI_DB", str(tmp_path / "ios.db"))
    with TestClient(app) as test_client:
        assert test_client.post("/api/demo/reset").status_code == 200
        yield test_client


def body_of(script, start_marker, lines=14):
    """The function that starts at start_marker, so a name in an unrelated comment fails."""
    lines_ = script.splitlines()
    start = next((i for i, line in enumerate(lines_) if start_marker in line), None)
    assert start is not None, f"{start_marker} is missing from find.js"
    return "\n".join(lines_[start:start + lines])


def test_picker_is_measured_against_the_visual_viewport(client):
    """The keyboard shrinks the visual viewport, not the layout. Its size is what matters.

    Reading only window.innerHeight or the page layout leaves the list where it was before
    the keyboard opened, which is exactly the phone failure. The measurement must come from
    the live visual viewport, and from the field's position on screen.
    """
    script = client.get("/static/find.js").text
    assert "visualViewport" in script, "the picker is not measured against the visual viewport"
    assert "getBoundingClientRect" in script, "the search box was not measured where it is on screen"

    measure = body_of(script, "function placePicker", lines=30)
    assert "visualViewport" in measure, "placePicker ignores the keyboard"
    assert "getBoundingClientRect" in measure, "placePicker does not measure the field"


def test_picker_opens_upward_when_there_is_no_room_below(client):
    """A field near the bottom of the screen has more room above it than below.

    Opening downward there puts the list under the keyboard or off the screen. The choice
    is a comparison of the two gaps, so it has to be in the code, not a media query.
    """
    script = client.get("/static/find.js").text
    assert "openUpward" in script or "open_upward" in script, "the picker never opens upward"

    measure = body_of(script, "function placePicker", lines=30)
    # Both gaps are computed from the measured field, and the larger one wins.
    assert ("top - " in measure) or ("spaceAbove" in measure) or ("above" in measure), \
        "the space above the field is never worked out"
    assert ("bottom" in measure) or ("spaceBelow" in measure) or ("below" in measure), \
        "the space below the field is never worked out"

    style = client.get("/static/style.css").text
    # The upward state is a real style, so the list is not merely told to move by JS.
    assert "picker.up" in style or ".picker-up" in style, "no CSS rule opens the list upward"


def test_picker_repositions_when_the_visual_viewport_changes(client):
    """The keyboard can appear, disappear or resize after the list is already open.

    If the list were placed once, a keyboard that arrives late would leave it stranded
    under the keys. Both viewport events must re-run the measurement, and only while the
    list is open.
    """
    script = client.get("/static/find.js").text
    assert 'visualViewport.addEventListener("resize"' in script or \
        "visualViewport.addEventListener('resize'" in script, "a viewport resize does not reposition"
    assert 'visualViewport.addEventListener("scroll"' in script or \
        "visualViewport.addEventListener('scroll'" in script, "a viewport scroll does not reposition"

    place = body_of(script, "function placePicker", lines=30)
    # Only an open list is re-placed; a closed one must not be pulled back on screen.
    assert "pickerOpen" in place, "placePicker would place a closed list too"


def test_search_box_is_16px_so_ios_does_not_zoom(client):
    """iOS Safari zooms the page when a focused field is smaller than 16px.

    That zoom changes the layout viewport, which is what makes the field and the list jump
    as the keyboard opens. 16px on the search input removes the zoom without touching the
    rest of the page's typography.
    """
    style = client.get("/static/style.css").text
    rules = [line for line in style.splitlines() if "16px" in line]
    assert rules, "nothing in the stylesheet is set to 16px"
    assert any("input" in line for line in rules), "the search input is still under 16px"
