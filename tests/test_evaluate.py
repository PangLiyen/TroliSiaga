import sys

from app import labels
from app.config import ROOT

sys.path.insert(0, str(ROOT / "scripts"))
from evaluate import evaluate, score  # noqa: E402


def unit(item="adrenaline", lot="A1", expiry="2027-01-31"):
    return {"item": item, "lot": lot, "expiry": expiry}


def test_wrong_is_counted_apart_from_unread():
    truth = [unit(), unit(lot="A2"), unit("atropine"), unit("adenosine"), {"item": None}]
    read = [unit(),                          # correct
            unit(lot="A2", expiry=None),     # incomplete
            unit("atropine", lot="ZZ"),      # wrong lot
            unit("amiodarone")]              # wrong name: nothing like it is printed
    counts, problems = score(truth, read)
    assert counts == {"labels": 4, "decoys": 1, "correct": 1, "incomplete": 1, "unread": 1,
                      "wrong": 2, "wrong_name": 1, "wrong_detail": 1}
    assert len(problems) == 2


def test_evaluates_a_folder(cfg, tmp_path):
    labels.sheet(cfg, "ED", "1", [
        {"name": "Adrenaline", "strength": "1 mg/mL", "lot": "A1", "expiry": "2027-01-31"},
        {"name": "Noradrenaline", "strength": "1 mg/mL", "lot": "N1", "expiry": "2027-01-31"},
    ]).save(tmp_path / "page1-a.jpg")
    (tmp_path / "unknown.jpg").write_bytes(b"")
    printed = {"page1": {"marker": ["ED", "1"], "units": [unit(), {"item": None}]}}
    result = evaluate(tmp_path, printed, cfg)
    assert (result["totals"]["correct"], result["totals"]["wrong"]) == (1, 0)
    assert result["markers"] == {"expected": 1, "found": 1, "wrong": 0}
    assert len(result["skipped"]) == 1
