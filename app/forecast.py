"""AI-2: a statistical (Poisson) forecast of shortages. See spec section 7."""
import math
from datetime import datetime, timedelta

from .config import Config
from .stock import free_batches, local_date, used_in_window


def wards(cfg: Config) -> list[str]:
    return [k for k, v in cfg.locations.items() if v["kind"] == "trolley"]


def usage_rate(conn, cfg: Config, item: str, location: str, now: datetime) -> dict:
    """Prior rate updated with the log: (r0 * 14 + used) / (14 + window_days)."""
    weight = cfg.settings["prior_weight_days"]
    first = conn.execute("SELECT MIN(ts) FROM events").fetchone()[0]
    logged = (now - datetime.fromisoformat(first)).total_seconds() / 86400 if first else 0
    window = min(max(logged, 0), cfg.settings["usage_window_days"])
    used = used_in_window(conn, item, location, now, window)
    prior = cfg.items[item]["prior_use"][location]
    simulated = conn.execute(
        "SELECT 1 FROM events WHERE type='used' AND simulated AND item=? AND \"from\"=?",
        (item, location)).fetchone()
    return {"rate": (prior * weight + used) / (weight + window),
            "basis": "mostly logged data" if window > weight else "mostly assumption",
            "includes_simulated": simulated is not None}


def usable_units(conn, item: str, location: str, now: datetime, horizon_days: float = 0) -> int:
    """Free, verified, in-date units that will still be in date after the horizon."""
    until = local_date(now + timedelta(days=horizon_days)).isoformat()
    return sum(b["qty"] for b in free_batches(conn, item, location)
               if b["last_verified"] and b["expiry"] and b["expiry"] >= until)


def poisson_above(mean: float, k: int) -> float:
    """P(X > k) for X ~ Poisson(mean). k < 0 means already short: 1.0."""
    if k < 0:
        return 1.0
    term = total = math.exp(-mean)
    for i in range(1, k + 1):
        term *= mean / i
        total += term
    return max(0.0, 1.0 - total)


def horizon_days(cfg: Config) -> float:
    return cfg.settings["resupply_horizon_hours"] / 24


def shortage(conn, cfg: Config, item: str, location: str, now: datetime,
             giving: int = 0) -> dict:
    """Chance of dropping below the required quantity, optionally after giving units away."""
    horizon = horizon_days(cfg)
    rate = usage_rate(conn, cfg, item, location, now)
    usable = usable_units(conn, item, location, now, horizon) - giving
    required = cfg.items[item]["required"]
    probability = poisson_above(rate["rate"] * horizon, usable - required)
    return {"item": item, "location": location, "usable": usable, "required": required,
            "probability": probability,
            "alert": probability >= cfg.settings["alert_probability"], **rate}


def target_level(cfg: Config, item: str, rate: float) -> int:
    """Smallest stock at which the forecast no longer alerts."""
    spare = 0
    while poisson_above(rate * horizon_days(cfg), spare) >= cfg.settings["alert_probability"]:
        spare += 1
    return cfg.items[item]["required"] + spare


def pharmacy_cover(conn, cfg: Config, now: datetime) -> list[dict]:
    result = []
    for item in cfg.items:
        total = sum(usage_rate(conn, cfg, item, w, now)["rate"] for w in wards(cfg))
        usable = sum(usable_units(conn, item, k, now)
                     for k, v in cfg.locations.items() if v["kind"] == "store")
        days = usable / total if total else None
        result.append({"item": item, "usable": usable, "building_rate": total,
                       "days_of_cover": days,
                       "warn": days is not None
                       and days < cfg.settings["pharmacy_min_cover_days"]})
    return result


def timeline(conn, cfg: Config, now: datetime, days: int = 30) -> list[dict]:
    """When each trolley is expected to drop below its requirement.

    The same Poisson model, read forward in six-hour steps; units pass out of use as they
    expire. "act_by" is the first step at the alert level, "likely" the first at 50%.
    """
    result = []
    for ward in wards(cfg):
        for item, info in cfg.items.items():
            rate = usage_rate(conn, cfg, item, ward, now)
            held = [b for b in free_batches(conn, item, ward)
                    if b["last_verified"] and b["expiry"]]

            def units(after: float) -> int:
                on = local_date(now + timedelta(days=after)).isoformat()
                return sum(b["qty"] for b in held if b["expiry"] >= on)

            def chance(after: float) -> float:
                return poisson_above(rate["rate"] * after, units(after) - info["required"])

            act = likely = None
            for step in range(days * 4 + 1):
                p = chance(step / 4)
                if act is None and p >= cfg.settings["alert_probability"]:
                    act = step / 4
                if p >= 0.5:
                    likely = step / 4
                    break
            at = lambda d: None if d is None else (now + timedelta(days=d)).isoformat()
            result.append({
                "item": item, "location": ward, "usable": units(0),
                "required": info["required"], "rate": rate["rate"],
                "act_by": at(act), "likely": at(likely), "likely_days": likely,
                "within_7_days": chance(7), "expiry_matters": units(days) < units(0),
                "basis": rate["basis"], "includes_simulated": rate["includes_simulated"]})
    result.sort(key=lambda r: (r["likely_days"] is None, r["likely_days"] or 0,
                               -r["within_7_days"]))
    return result


def trends(conn, cfg: Config, now: datetime) -> list[dict]:
    """Units used per week over four weeks, oldest first, for the whole building."""
    result = []
    for item in cfg.items:
        totals = [sum(used_in_window(conn, item, w, now, 7 * n) for w in wards(cfg))
                  for n in range(5)]
        weeks = [totals[n] - totals[n - 1] for n in range(4, 0, -1)]
        before = sum(weeks[:3]) / 3
        change = weeks[3] - before
        direction = ("rising" if change >= 2 and weeks[3] > before * 1.25
                     else "falling" if change <= -2 and weeks[3] < before * 0.75
                     else "steady")
        result.append({"item": item, "weeks": weeks, "direction": direction})
    return result
