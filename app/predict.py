"""The predictive agent: learns use from the log, checks itself, forecasts and acts.

Statistical learning (Bayesian Gamma-Poisson), not a language model or a neural network.

Learn    each trolley's use rate for each item, starting from the assumed rate, and when in
         the day each ward uses stock.
Check    hide the last 7 days and let each model predict them. Keep the better learner, and
         report how a fixed assumed rate would have done, so the learning can be judged.
Predict  the chance of dropping below the required quantity over the coming days.
Act      ask the pharmacy for stock before that happens, and reserve it.

On the seeded demo history this shows how it works, not how well it would do in a hospital.
Callers wrap act() in db.transaction().
"""
import math
from datetime import datetime, timedelta, timezone

from . import agent, transfers
from .config import Config
from .forecast import wards
from .stock import free_batches, local_date, pickable

# name -> half-life in days of a past use (None: all count equally)
MODELS = {"30-day average": None, "recent use counts more": 7}
BASELINE = "fixed assumed rate"  # ignores the log, so it is a yardstick and never chosen
TEST_DAYS = 7
LEAD_DAYS = 3        # act this far ahead
ACT_AT = 0.5         # when the chance of running short within the lead time reaches this
SAFE_BELOW = 0.3     # and bring it back under this
BLOCK_HOURS = 4


def _history(conn, cfg: Config, now: datetime):
    """{(ward, item): [age in days of each unit used]}, the days covered, and by hour."""
    since = (now - timedelta(days=cfg.settings["usage_window_days"])).isoformat()
    offset = timezone(timedelta(hours=cfg.settings["utc_offset_hours"]))
    uses: dict = {}
    blocks = {w: [0] * (24 // BLOCK_HOURS) for w in wards(cfg)}
    for row in conn.execute("SELECT ts, item, qty, \"from\" AS ward FROM events"
                            " WHERE type='used' AND ts >= ?", (since,)):
        if row["ward"] not in blocks:
            continue
        at = datetime.fromisoformat(row["ts"])
        age = max((now - at).total_seconds() / 86400, 0)
        uses.setdefault((row["ward"], row["item"]), []).extend([age] * row["qty"])
        blocks[row["ward"]][at.astimezone(offset).hour // BLOCK_HOURS] += row["qty"]
    first = conn.execute("SELECT MIN(ts) FROM events").fetchone()[0]
    logged = (now - datetime.fromisoformat(first)).total_seconds() / 86400 if first else 0
    return uses, min(max(logged, 0), cfg.settings["usage_window_days"]), blocks


def _posterior(prior: float, weight: float, ages: list, days: float, half_life) -> tuple:
    """Gamma(shape, rate) belief about units used per day."""
    shape, rate = max(prior * weight, 1e-6), weight
    if half_life == 0:  # the baseline
        return shape, rate
    if half_life is None:
        return shape + len(ages), rate + days
    decay = math.log(2) / half_life
    return (shape + sum(math.exp(-decay * a) for a in ages),
            rate + (1 - math.exp(-decay * days)) / decay)


def _probabilities(shape: float, rate: float, days: float):
    """Chance of exactly 0, 1, 2... units being used in `days` (negative binomial)."""
    p = (rate / (rate + days)) ** shape
    n = 0
    while True:
        yield p
        n += 1
        p *= (shape + n - 1) / n * days / (rate + days)


def chance_above(shape: float, rate: float, days: float, spare: int) -> float:
    """Chance that more than `spare` units are used. spare < 0: already short."""
    if spare < 0:
        return 1.0
    total = 0.0
    for n, p in enumerate(_probabilities(shape, rate, days)):
        total += p
        if n >= spare:
            return max(0.0, 1.0 - total)


def self_test(conn, cfg: Config, now: datetime) -> list[dict]:
    """Each model predicts the last TEST_DAYS from what came before. Best first."""
    uses, days, _ = _history(conn, cfg, now)
    train = days - TEST_DAYS
    if train < TEST_DAYS:
        return []
    weight = cfg.settings["prior_weight_days"]
    results = []
    for name, half_life in {**MODELS, BASELINE: 0}.items():
        error = surprise = count = 0
        for ward in wards(cfg):
            for item, info in cfg.items.items():
                ages = uses.get((ward, item), [])
                actual = sum(a < TEST_DAYS for a in ages)
                shape, rate = _posterior(info["prior_use"][ward], weight,
                                         [a - TEST_DAYS for a in ages if a >= TEST_DAYS],
                                         train, half_life)
                error += abs(shape / rate * TEST_DAYS - actual)
                for n, p in enumerate(_probabilities(shape, rate, TEST_DAYS)):
                    if n == actual:
                        surprise -= math.log(max(p, 1e-12))
                        break
                count += 1
        results.append({"model": name, "off_by": error / count, "surprise": surprise / count,
                        "learns": name in MODELS})
    return sorted(results, key=lambda r: r["surprise"])


def _effective_days(profile: list, offset_hours: int, now: datetime, days: float) -> float:
    """Days weighted by how busy the ward is at those hours (1.0 = an average hour)."""
    total = sum(profile) + len(profile) * 5  # smoothing: a quiet block is not "never"
    weights = [(n + 5) * len(profile) / total for n in profile]
    start = now.astimezone(timezone(timedelta(hours=offset_hours))).hour
    full_days = int(days)
    hours = round((days - full_days) * 24)
    return full_days + sum(weights[(start + h) % 24 // BLOCK_HOURS] for h in range(hours)) / 24


def outlook(conn, cfg: Config, now: datetime, horizon: int = 30) -> dict:
    """Every trolley and item: when it is expected to run short. Soonest first."""
    uses, days, blocks = _history(conn, cfg, now)
    tests = self_test(conn, cfg, now)
    model = next((t["model"] for t in tests if t["learns"]), "30-day average")
    weight = cfg.settings["prior_weight_days"]
    offset = cfg.settings["utc_offset_hours"]
    rows = []
    for ward in wards(cfg):
        for item, info in cfg.items.items():
            ages = uses.get((ward, item), [])
            shape, rate = _posterior(info["prior_use"][ward], weight, ages, days, MODELS[model])
            held = [b for b in free_batches(conn, item, ward)
                    if b["last_verified"] and b["expiry"]]

            def units(after: float) -> int:
                on = local_date(now + timedelta(days=after)).isoformat()
                return sum(b["qty"] for b in held if b["expiry"] >= on)

            def chance(after: float, extra: int = 0) -> float:
                return chance_above(shape, rate,
                                    _effective_days(blocks[ward], offset, now, after),
                                    units(after) + extra - info["required"])

            act = likely = None
            for step in range(horizon * 4 + 1):
                p = chance(step / 4)
                if act is None and p >= SAFE_BELOW:
                    act = step / 4
                if p >= ACT_AT:
                    likely = step / 4
                    break
            at = lambda d: None if d is None else (now + timedelta(days=d)).isoformat()
            coming = _coming(conn, item, ward)
            soon = chance(LEAD_DAYS, coming)
            top_up = 0
            if soon >= ACT_AT:
                while chance(LEAD_DAYS, coming + top_up) >= SAFE_BELOW:
                    top_up += 1
            rows.append({
                "item": item, "location": ward, "usable": units(0),
                "required": info["required"], "rate": shape / rate,
                "used_30_days": len(ages), "coming": coming,
                "act_by": at(act), "likely": at(likely), "likely_days": likely,
                "within_lead": soon, "within_7_days": chance(7), "top_up": top_up,
                "expiry_matters": units(horizon) < units(0)})
    rows.sort(key=lambda r: (r["likely_days"] is None, r["likely_days"] or 0,
                             -r["within_7_days"]))
    simulated = conn.execute("SELECT 1 FROM events WHERE type='used' AND simulated").fetchone()
    return {"model": model, "tests": tests, "test_days": TEST_DAYS, "lead_days": LEAD_DAYS,
            "includes_simulated": simulated is not None, "rows": rows}


def _coming(conn, item: str, ward: str) -> int:
    """Units already requested for or on the way to this trolley."""
    total = 0
    for row in conn.execute("SELECT id, status FROM transfers WHERE destination=?"
                            " AND status != 'arrived'", (ward,)).fetchall():
        transfer = transfers.get(conn, row["id"])
        total += sum(l["qty"] for l in transfer["lines"] if l["item"] == item)
    return total


def act(conn, cfg: Config, now: datetime, only: tuple[str, str] | None = None) -> list[int]:
    """Request and reserve pharmacy stock for predicted shortages. Never from a ward."""
    stores = [k for k, v in cfg.locations.items() if v["kind"] == "store"]
    wanted: dict[tuple[str, str], list] = {}
    taken: dict[tuple[str, str], int] = {}
    for row in outlook(conn, cfg, now)["rows"]:
        if not row["top_up"] or (only and (row["location"], row["item"]) != only):
            continue
        for store in stores:
            free = sum(b["qty"] for b in pickable(conn, cfg, row["item"], store, now))
            free -= taken.get((store, row["item"]), 0) + sum(
                l["qty"] for r in conn.execute(
                    "SELECT lines, id FROM transfers WHERE source=? AND status='requested'",
                    (store,)).fetchall()
                for l in transfers.get(conn, r["id"])["lines"] if l["item"] == row["item"])
            n = min(row["top_up"], free)
            if n > 0:
                wanted.setdefault((store, row["location"]), []).append(
                    {"item": row["item"], "qty": n})
                taken[store, row["item"]] = taken.get((store, row["item"]), 0) + n
                break
    ids = [transfers.request(conn, cfg, source=source, destination=destination, lines=lines,
                             who=agent.AGENT, now=now)
           for (source, destination), lines in wanted.items()]
    agent.reserve(conn, cfg, ids, now)
    return ids
