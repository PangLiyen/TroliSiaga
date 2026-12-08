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


def body_of(script, start_marker, lines=None):
    """The function that starts at start_marker, so a name in an unrelated comment fails.

    The body is taken up to the line that closes it, not a fixed number of lines: a
    function that grew by a comment should not silently fall outside the window and make
    its own test pass by looking at nothing. `lines` still caps it, for safety.
    """
    lines_ = script.splitlines()
    start = next((i for i, line in enumerate(lines_) if start_marker in line), None)
    assert start is not None, f"{start_marker} is missing from find.js"
    end = start + 1
    while end < len(lines_) and lines_[end] != "}":
        end += 1
    end = min(len(lines_), end + 1)
    if lines is not None:
        end = min(end, start + lines)
    return "\n".join(lines_[start:end])


def test_picker_is_measured_against_the_visual_viewport(client):
    """The keyboard shrinks the visual viewport, not the layout. Its size is what matters.

    Reading only window.innerHeight or the page layout leaves the list where it was before
    the keyboard opened, which is exactly the phone failure. The measurement must come from
    the live visual viewport, and from the field's position on screen.
    """
    script = client.get("/static/find.js").text
    assert "visualViewport" in script, "the picker is not measured against the visual viewport"
    assert "getBoundingClientRect" in script, "the search box was not measured where it is on screen"

    measure = body_of(script, "function placePicker")
    assert "visualViewport" in measure, "placePicker ignores the keyboard"
    assert "getBoundingClientRect" in measure, "placePicker does not measure the field"


def test_picker_opens_upward_when_there_is_no_room_below(client):
    """A field near the bottom of the screen has more room above it than below.

    Opening downward there puts the list under the keyboard or off the screen. The choice
    is a comparison of the two gaps, so it has to be in the code, not a media query.
    """
    script = client.get("/static/find.js").text
    assert "openUpward" in script or "open_upward" in script, "the picker never opens upward"

    measure = body_of(script, "function placePicker")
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

    place = body_of(script, "function placePicker")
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


def test_picker_does_not_inherit_the_stylesheet_margin_when_placed(client):
    """The height is set from the measured gap, so the stylesheet's margin has to go.

    The stylesheet keeps `margin-top: 0.35rem` so the list is not flush with the box before
    the script runs. But placePicker sets `top` from the very gap that margin already covers,
    and `max-height` to the space that is left. A margin still in effect is therefore added
    on top of both: the list starts lower than the target and ends below it by exactly the
    margin's height, which is the last row of the list cut off at the bottom of the screen.
    Measured at 390x844 with a 508px visual viewport: 12px of the list sat under the edge.

    The parts are written in one cssText for this reason, so the margin must be named there.
    """
    script = client.get("/static/find.js").text
    place = body_of(script, "function placePicker")
    assert "cssText" in script, "the placement is written piecemeal, leaving stale parts behind"
    assert "margin" in place, \
        "placePicker does not clear the stylesheet margin, so the list hangs past the gap it was given"


def test_picker_height_is_only_the_space_that_exists(client):
    """The height must come from the measurement alone, never raised to a comfortable size.

    Two ways of getting this wrong both put the list off the bottom of the screen. Adding
    the gap back to the measured space counted the same 6px twice. And a floor -- "at least
    enoughToRead tall" -- grants space that is not there: on a 150px viewport, 31px of room
    became a 96px list, 65px of it below the screen.

    Neither is visible in a passing browser run, because both only show up when the viewport
    is small enough to be tight. So the height expression is checked directly: the measured
    space is used as it is.
    """
    script = client.get("/static/find.js").text
    place = body_of(script, "function placePicker")

    room_line = next((line for line in place.splitlines() if "const room" in line), None)
    assert room_line is not None, "placePicker no longer works out a room to fill"
    assert "enoughToRead" not in room_line, \
        "the height is floored at a comfortable size, so it overflows a short viewport"
    assert "+ gap" not in room_line, \
        "the gap is added to the measured space after it was already subtracted"
