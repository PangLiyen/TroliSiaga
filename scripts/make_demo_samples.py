"""Three drawer images for the demo, in data/demo/. Prop labels, NOT medicines.

Usage: uv run python scripts/make_demo_samples.py
All are Emergency Department, drawer 1. Upload them in order on the Scan page:
  1 a full drawer; 2 one atropine missing and one adrenaline expired;
  3 the expired label removed and the pharmacy's atropine added (confirms arrival).
These are clean generated images: they say nothing about accuracy on real photos.
"""
import sys
from datetime import timedelta
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from app import db, labels, stock  # noqa: E402
from app.config import ROOT, load_config  # noqa: E402
from app.seed import seed  # noqa: E402


def main() -> None:
    cfg = load_config()
    conn = db.connect(":memory:")
    seed(conn, cfg)

    def label(row) -> dict:
        item = cfg.items[row["item"]]
        return {"name": item["name"], "strength": item["strength"], "lot": row["lot"],
                "expiry": row["expiry"]}

    drawer = conn.execute("SELECT * FROM batches WHERE location='ED' AND drawer='1'"
                          " ORDER BY item").fetchall()
    full = [label(r) for r in drawer for _ in range(r["qty"])]

    problem = list(full)
    problem.remove(next(u for u in problem if u["name"] == "Atropine"))
    first = next(n for n, u in enumerate(problem) if u["name"] == "Adrenaline")
    expired = (stock.local_date(db.utcnow()) - timedelta(days=30)).isoformat()
    problem[first] = {**problem[first], "lot": "OLD222", "expiry": expired}

    pharmacy = conn.execute("SELECT * FROM batches WHERE location='PHARM'"
                            " AND item='atropine'").fetchone()
    delivered = [label(r) for r in drawer
                 for _ in range(r["qty"] - (r["item"] in ("adrenaline", "atropine")))]
    delivered.append(label(pharmacy))

    out = ROOT / "data" / "demo"
    out.mkdir(parents=True, exist_ok=True)
    for name, units in (("sample1-full-drawer", full), ("sample2-problem-drawer", problem),
                        ("sample3-after-delivery", delivered)):
        labels.sheet(cfg, "ED", "1", units).save(out / f"{name}.jpg", "JPEG", quality=92)
    print(f"3 images -> {out}")


if __name__ == "__main__":
    main()
