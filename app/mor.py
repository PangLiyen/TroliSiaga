"""MOR: the reference library the agent cross-checks against.

Items (name, strength, other spellings) come from config.yaml. Registered lots are every
lot the hospital's own records hold, with its expiry date. Prototype data, not a real
formulary.
"""
from datetime import datetime

from .config import Config
from .forecast import usable_units


def _lots(conn, item: str) -> dict[str, set[str]]:
    found: dict[str, set[str]] = {}
    for row in conn.execute(
            "SELECT lot, expiry FROM batches WHERE item=? AND lot IS NOT NULL"
            " AND expiry IS NOT NULL UNION SELECT lot, expiry FROM events"
            " WHERE item=? AND lot IS NOT NULL AND expiry IS NOT NULL", (item, item)):
        found.setdefault(row[0], set()).add(row[1])
    return found


def expiries(conn, item: str, lot: str) -> set[str]:
    return _lots(conn, item).get(lot.upper(), set())


def library(conn, cfg: Config, now: datetime) -> dict:
    stores = [k for k, v in cfg.locations.items() if v["kind"] == "store"]
    return {
        "items": [{"item": key, "name": v["name"], "strength": v["strength"],
                   "aliases": v.get("aliases", []),
                   "store_units": sum(usable_units(conn, key, s, now) for s in stores),
                   "lots": [{"lot": lot, "expiry": sorted(dates)}
                            for lot, dates in sorted(_lots(conn, key).items())]}
                  for key, v in cfg.items.items()],
        "never_accepted": cfg.other_names,
    }
