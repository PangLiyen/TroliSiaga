"""Milestone 3: reads a generated label sheet; look-alike and wrong strength refused."""
from datetime import date

import cv2
import numpy as np
import pytest

from app import labels, matching, vision
from app.matching import Line, match_name, parse_dates, read_units

SHEET = [
    ("Adrenaline", "1 mg/mL", "AB101", "2027-03-31", "2027-03-31"),
    ("Adenosine", "6 mg/2 mL", "CD202", "31/03/2027", "2027-03-31"),
    ("Atropine", "0.6 mg/mL", "EF303", "03/2027", "2027-03-31"),
    ("Amiodarone", "150 mg/3 mL", "GH404", "MAR 2027", "2027-03-31"),
    ("Calcium gluconate", "10%", "IJ505", "2027-06-30", "2027-06-30"),
    ("Sodium bicarbonate", "8.4%", "KL606", "2028-01-15", "2028-01-15"),
    ("Glucose", "50%", "MN707", "2025-01-31", "2025-01-31"),
    ("Magnesium sulfate", "50%", "OP808", "2027-12-31", "2027-12-31"),
]


def png(image) -> np.ndarray:
    return cv2.cvtColor(np.array(image), cv2.COLOR_RGB2BGR)


def test_reads_generated_sheet(cfg):
    image = png(labels.sheet(cfg, "ED", "1", [
        {"name": n, "strength": s, "lot": l, "expiry": e} for n, s, l, e, _ in SHEET]))
    assert vision.marker_places(image, cfg) == [("ED", "1")]
    result = matching.read_units(vision.read_lines(image), cfg)
    got = {(u["item"], u["lot"], u["expiry"]) for u in result["units"]}
    keys = {v["name"]: k for k, v in cfg.items.items()}
    assert got == {(keys[n], l, iso) for n, _, l, _, iso in SHEET}
    assert result["unread"] == []


@pytest.mark.parametrize("turn", [cv2.ROTATE_90_CLOCKWISE, cv2.ROTATE_180,
                                  cv2.ROTATE_90_COUNTERCLOCKWISE])
def test_turned_photo_is_set_upright(cfg, turn):
    image = png(labels.sheet(cfg, "ED", "1", [
        {"name": "Adrenaline", "strength": "1 mg/mL", "lot": "AB101", "expiry": "2027-03-31"}]))
    straight = vision.upright(cv2.rotate(image, turn))
    assert np.array_equal(straight, image)


def test_look_alike_and_wrong_strength_on_a_sheet(cfg):
    image = png(labels.sheet(cfg, "ED", "1", [
        {"name": "Noradrenaline", "strength": "1 mg/mL", "lot": "X1", "expiry": "2027-01-31"},
        {"name": "Adrenaline", "strength": "0.1 mg/mL", "lot": "X2", "expiry": "2027-01-31"},
    ]))
    result = matching.read_units(vision.read_lines(image), cfg)
    assert result["units"] == []
    assert len(result["unread"]) == 2


@pytest.mark.parametrize("text,expected", [
    ("Adrenaline", "adrenaline"), ("ADRENALIN", "adrenaline"), ("Adrenaline 1mg/mL", "adrenaline"),
    ("Atropine", "atropine"), ("Adenosine", "adenosine"), ("Amiodarone", "amiodarone"),
    ("Magnesium sulphate", "magnesium_sulfate"),
    ("Noradrenaline", None), ("Noradrenalin", None), ("Levoadrenaline", None),
    ("Amlodipine", None), ("Apomorphine", None), ("Calcium chloride", None),
    ("Adr", None), ("A ine", None), ("", None),
])
def test_names(cfg, text, expected):
    assert match_name(text, cfg) == expected


@pytest.mark.parametrize("text,expected", [
    ("EXP 2027-03-31", date(2027, 3, 31)), ("EXP:31/03/2027", date(2027, 3, 31)),
    ("03/2027", date(2027, 3, 31)), ("EXP MAR 2027", date(2027, 3, 31)),
    ("EXPFEB2028", date(2028, 2, 29)),
])
def test_dates(text, expected):
    assert parse_dates(text) == [expected]


@pytest.mark.parametrize("text", ["31/02/2027", "13/2027", "2027-13-01", "LOT 202703", "10%"])
def test_not_dates(text):
    assert parse_dates(text) == []


def column(*texts, x=0, top=0):
    return [Line(t, x, top + i * 40, x + 300, top + i * 40 + 30) for i, t in enumerate(texts)]


def test_details_go_to_the_nearest_name_above(cfg):
    lines = column("Adrenaline", "LOT A1", "EXP 2027-01-31") + \
        column("Atropine", "LOT B2", "EXP 2027-02-28", top=200)
    assert [(u["item"], u["lot"], u["expiry"]) for u in read_units(lines, cfg)["units"]] == [
        ("adrenaline", "A1", "2027-01-31"), ("atropine", "B2", "2027-02-28")]


def test_unrecognised_name_keeps_its_own_details(cfg):
    lines = column("Adrenaline") + column("Furosemide", "LOT Z9", "EXP 2029-01-31", top=60)
    [unit] = read_units(lines, cfg)["units"]
    assert (unit["lot"], unit["expiry"]) == (None, None)


def test_conflicting_dates_are_left_unread(cfg):
    lines = column("Adrenaline", "EXP 2027-01-31", "EXP 2029-01-31")
    assert read_units(lines, cfg)["units"][0]["expiry"] is None


@pytest.mark.parametrize("text,expected", [
    ("EXP 01 MAR 2027", date(2027, 3, 1)), ("EXP 15-MAR-2027", date(2027, 3, 15)),
    ("EXP15MAR2027", date(2027, 3, 15)), ("1ST MARCH 2027", date(2027, 3, 1)),
])
def test_day_before_the_month_is_kept(text, expected):
    assert parse_dates(text) == [expected]


@pytest.mark.parametrize("text", ["31 APR 2027", "TR222 MAR 2027", "115 MAR 2027"])
def test_doubtful_day_is_not_guessed(text):
    assert parse_dates(text) == []


@pytest.mark.parametrize("strength", ["1:10000", "1 in 10,000", "100 micrograms/mL",
                                      "100 \u00b5g/mL", "100ug per mL"])
def test_other_strength_written_another_way_is_refused(cfg, strength):
    assert read_units(column("Adrenaline", strength), cfg)["units"] == []


@pytest.mark.parametrize("name,strength", [
    ("Adrenaline", "1:1000"), ("Adrenaline", "1 mg per mL"),
    ("Atropine", "600 micrograms/mL"), ("Amiodarone", "150 mg/3 mLPROP"),
])
def test_same_strength_written_another_way_is_accepted(cfg, name, strength):
    [unit] = read_units(column(name, strength), cfg)["units"]
    assert unit["strength_read"]


@pytest.mark.parametrize("other", ["Propofol", "Propranolol"])
def test_drug_starting_with_prop_is_not_taken_for_a_prop_stamp(cfg, other):
    lines = column("Adrenaline") + column(other, "LOT Z9", "EXP 2029-01-31", top=60)
    result = read_units(lines, cfg)
    assert (result["units"][0]["lot"], result["units"][0]["expiry"]) == (None, None)
    assert [u["text"] for u in result["unread"]] == [other]
