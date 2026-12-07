"""Measures label reading on real photos of the printed prop labels.

Usage: uv run python scripts/evaluate.py [folder]      (default: data/photos/test)

Use photos that were NOT used while developing or tuning. Try things out in another
folder, such as data/photos/dev, and add --no-record.

Truth for each photo, whichever is found first:
  1. <photo name>.yaml beside it, for a rearranged drawer:
         marker: [ED, "1"]          # or null
         units:
           - {item: adrenaline, lot: SIM01T, expiry: 2027-06-25}
           - {item: null}           # a decoy that must not be read as anything
  2. a name starting page1, page2 or page3: that page of data/labels-truth.json
"""
import argparse
import json
import re
import sys
from datetime import datetime, timezone
from pathlib import Path

import yaml

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from app import matching, vision  # noqa: E402
from app.config import ROOT, load_config  # noqa: E402

IMAGES = {".jpg", ".jpeg", ".png"}
COUNTS = ("labels", "correct", "incomplete", "unread", "wrong", "wrong_name", "wrong_detail",
          "decoys")


def score(truth: list[dict], read: list[dict]) -> tuple[dict, list[str]]:
    """Compare one photo's reading with what is printed.

    correct: name, lot and expiry right. incomplete: name right, lot or date not read.
    unread: the label was not read. wrong: anything read that is not what is printed.
    """
    expected = [{**u, "expiry": str(u["expiry"]) if u.get("expiry") else None}
                for u in truth if u.get("item")]
    counts = dict.fromkeys(COUNTS, 0)
    counts["labels"], counts["decoys"] = len(expected), len(truth) - len(expected)
    problems = []
    left = list(read)

    def take(matches, kind):
        for unit in list(left):
            for want in expected:
                if want["item"] == unit["item"] and matches(want, unit):
                    expected.remove(want)
                    left.remove(unit)
                    counts[kind] += 1
                    if kind == "wrong_detail":
                        problems.append(f"wrong lot or date: read {unit['item']} "
                                        f"{unit['lot']} {unit['expiry']}, printed "
                                        f"{want.get('lot')} {want['expiry']}")
                    break

    fields = ("lot", "expiry")
    take(lambda w, u: all(u[f] == w.get(f) for f in fields), "correct")
    take(lambda w, u: all(u[f] in (None, w.get(f)) for f in fields), "incomplete")
    take(lambda w, u: True, "wrong_detail")
    for unit in left:
        counts["wrong_name"] += 1
        problems.append(f"wrong name: read {unit['item']} {unit['lot']} where none is printed")
    counts["unread"] = len(expected)
    counts["wrong"] = counts["wrong_name"] + counts["wrong_detail"]
    return counts, problems


def truth_for(photo: Path, printed: dict) -> dict | None:
    sidecar = photo.with_suffix(".yaml")
    if sidecar.exists():
        return yaml.safe_load(sidecar.read_text())
    page = re.match(r"page\d+", photo.stem.lower())
    return printed.get(page.group()) if page else None


def evaluate(folder: Path, printed: dict, cfg) -> dict:
    totals = dict.fromkeys(COUNTS, 0)
    markers = {"expected": 0, "found": 0, "wrong": 0}
    photos, skipped = [], []
    for path in sorted(folder.iterdir()):
        if path.suffix.lower() in (".heic", ".heif"):
            skipped.append(f"{path.name}: HEIC, convert with  sips -s format jpeg IN --out OUT.jpg")
        if path.suffix.lower() not in IMAGES:
            continue
        truth = truth_for(path, printed)
        if truth is None:
            skipped.append(f"{path.name}: no truth (name it page1..., or add a .yaml file)")
            continue
        image = vision.upright(vision.decode(path.read_bytes()))
        reading = matching.read_units(vision.read_lines(image), cfg)
        counts, problems = score(truth["units"], reading["units"])
        for key in COUNTS:
            totals[key] += counts[key]
        found = vision.marker_places(image, cfg)
        if truth.get("marker"):
            want = [(truth["marker"][0], str(truth["marker"][1]))]
            markers["expected"] += 1
            markers["found"] += found == want
            markers["wrong"] += bool(found) and found != want
        photos.append({"photo": path.name, **counts, "problems": problems})
    return {"totals": totals, "markers": markers, "photos": photos, "skipped": skipped}


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    parser.add_argument("folder", nargs="?", default=ROOT / "data" / "photos" / "test", type=Path)
    parser.add_argument("--no-record", action="store_true", help="print only")
    args = parser.parse_args()
    truth_file = ROOT / "data" / "labels-truth.json"
    printed = json.loads(truth_file.read_text()) if truth_file.exists() else {}
    if not args.folder.is_dir():
        sys.exit(f"no such folder: {args.folder}")

    result = evaluate(args.folder, printed, load_config())
    for line in result["skipped"]:
        print("skipped", line)
    if not result["photos"]:
        sys.exit("no photos to measure; nothing recorded")
    for photo in result["photos"]:
        print(f"{photo['photo']}: {photo['correct']}/{photo['labels']} correct, "
              f"{photo['wrong']} WRONG, {photo['incomplete']} incomplete, {photo['unread']} unread")
        for problem in photo["problems"]:
            print("   ", problem)
    t, m = result["totals"], result["markers"]
    print(f"\nTOTAL over {len(result['photos'])} photo(s), {t['labels']} labels")
    print(f"  wrong      {t['wrong']}  (name {t['wrong_name']}, lot or date {t['wrong_detail']})")
    print(f"  correct    {t['correct']}")
    print(f"  incomplete {t['incomplete']}")
    print(f"  unread     {t['unread']}")
    print(f"  markers    {m['found']}/{m['expected']} found, {m['wrong']} wrong")
    if not args.no_record:
        out = ROOT / "docs" / "reading-results.json"
        out.write_text(json.dumps({
            "measured_at": datetime.now(timezone.utc).isoformat(),
            "photos": len(result["photos"]), "totals": t, "markers": m,
            "limit": "Prop lot numbers mostly avoid 0 and 1; real lot numbers may be misread more often.",
            "per_photo": result["photos"]}, indent=1))
        print(f"recorded -> {out}")


if __name__ == "__main__":
    main()
