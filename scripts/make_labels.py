"""Printable prop labels for the demo: data/prop-labels.pdf. NOT medicines.

Pages 1-2 are the ED drawers as seeded. Page 3 holds spares to cut out and swap in.

Usage: uv run python scripts/make_labels.py
Lots match the seed scene, so arrivals from the pharmacy can be confirmed by photo.
Also writes data/labels-truth.json, what is printed on each page, for scripts/evaluate.py.
Dates depend on the day you run it: do not run it again after printing.
"""
import json
import sys
from datetime import date, timedelta
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from app import db, labels  # noqa: E402
from app.config import ROOT, load_config  # noqa: E402
from app.seed import seed  # noqa: E402


def main() -> None:
    cfg = load_config()
    conn = db.connect(":memory:")
    seed(conn, cfg)

    def label(item: str, lot: str, expiry: str) -> dict:
        return {"name": cfg.items[item]["name"], "strength": cfg.items[item]["strength"],
                "lot": lot, "expiry": expiry}

    pages, truth = [], {}

    def add_page(location: str, drawer: str, units: list[dict]) -> None:
        pages.append(labels.sheet(cfg, location, drawer, units))
        keys = {v["name"]: k for k, v in cfg.items.items()}
        truth[f"page{len(pages)}"] = {
            "marker": [location, drawer],
            # item null: a decoy that must not be read as anything.
            "units": [{"item": keys.get(u["name"]), "lot": u["lot"], "expiry": u["expiry"]}
                      for u in units]}

    for drawer in cfg.locations["ED"]["drawers"]:
        units = [label(r["item"], r["lot"], r["expiry"]) for r in conn.execute(
            "SELECT * FROM batches WHERE location='ED' AND drawer=? ORDER BY item", (drawer,))
            for _ in range(r["qty"])]
        add_page("ED", drawer, units)  # one drawer, one sheet
    # Spares to swap in: pharmacy deliveries, one expired label, one look-alike.
    spares = [label(r["item"], r["lot"], r["expiry"]) for r in conn.execute(
        "SELECT * FROM batches WHERE location='PHARM' AND item IN"
        " ('adrenaline','atropine','amiodarone','adenosine') ORDER BY item") for _ in range(2)]
    spares.append(label("adrenaline", "OLD001",
                        (date.today() - timedelta(days=30)).isoformat()))
    spares.append({**label("adrenaline", "NOR001", spares[0]["expiry"]),
                   "name": "Noradrenaline"})
    add_page("PHARM", "shelf", spares)

    out = ROOT / "data" / "prop-labels.pdf"
    out.parent.mkdir(exist_ok=True)
    pages[0].save(out, save_all=True, append_images=pages[1:], resolution=150)
    (out.parent / "labels-truth.json").write_text(json.dumps(truth, indent=1))
    print(f"{len(pages)} pages -> {out}")


if __name__ == "__main__":
    main()
