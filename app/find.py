"""Locate stock by item name. Ordinary code, not AI. See spec section 6."""
from datetime import datetime
from difflib import SequenceMatcher

from .config import Config
from .matching import _letters
from .stock import is_expired, local_date

SIMILAR = 0.6


def matching_items(cfg: Config, query: str) -> list[tuple[str, float]]:
    """Typo tolerant. Each item stays separate, best match first."""
    wanted = _letters(query)
    if not wanted or wanted in {_letters(n) for n in cfg.other_names}:
        return []  # a name known not to be stocked must not lead to a look-alike
    result = []
    for key, item in cfg.items.items():
        name = _letters(item["name"])
        score = SequenceMatcher(None, wanted, name, autojunk=False).ratio()
        if name.startswith(wanted) or any(
                _letters(word).startswith(wanted) for word in item["name"].split()):
            score = max(score, 0.9 if len(wanted) >= 3 else SIMILAR)
        if score >= SIMILAR:
            result.append((key, score))
    return sorted(result, key=lambda r: (-r[1], r[0]))


def items(conn, cfg: Config, now: datetime) -> list[dict]:
    """Every item by name, with how many usable units are recorded and in how many places."""
    listed = []
    for key, info in sorted(cfg.items.items(), key=lambda i: i[1]["name"]):
        [group] = find(conn, cfg, "", None, now, item=key)
        usable = [r for r in group["results"] if r["usable"]]
        listed.append({"item": key, "name": info["name"], "strength": info["strength"],
                       "usable": sum(r["qty"] for r in usable),
                       "places": len({r["location"] for r in usable})})
    return listed


def find(conn, cfg: Config, query: str, here: str | None, now: datetime,
         item: str | None = None) -> list[dict]:
    """item: one chosen from the list, shown alone. Otherwise search by the typed name."""
    here = here if cfg.locations.get(here, {}).get("drawers") else None
    groups = []
    if item is None:
        wanted = matching_items(cfg, query)
    else:
        wanted = [(item, 1.0)] if item in cfg.items else []
    for key, score in wanted:
        results = []
        for b in conn.execute("SELECT * FROM batches WHERE item=?", (key,)).fetchall():
            in_transit = b["location"] == "TRANSIT"
            expired = is_expired(b["expiry"], local_date(now))
            verified = bool(b["last_verified"] and b["expiry"])
            walk = (None if here is None or in_transit
                    else cfg.walk_minutes(here, b["location"]))
            age = ((now - datetime.fromisoformat(b["last_verified"])).total_seconds() / 3600
                   * cfg.demo_speed if b["last_verified"] else None)
            results.append({
                "location": b["location"], "drawer": b["drawer"], "qty": b["qty"],
                "lot": b["lot"], "expiry": b["expiry"], "last_verified": b["last_verified"],
                "age_hours": age,
                "stale": age is None or age > cfg.settings["stale_after_hours"],
                "walk_minutes": walk, "expired": expired, "verified": verified,
                "held": b["transfer_id"] is not None and not in_transit,
                "in_transit": in_transit, "simulated": bool(b["simulated"]),
                "usable": verified and not expired and b["transfer_id"] is None,
            })
        # In date and verified first, then nearest, then earliest expiry. Expired last.
        results.sort(key=lambda r: (not r["usable"], r["expired"],
                                    r["walk_minutes"] if r["walk_minutes"] is not None else 999,
                                    r["expiry"] or "9999"))
        groups.append({"item": key, "name": cfg.items[key]["name"],
                       "strength": cfg.items[key]["strength"],
                       "exact": item is not None
                       or _letters(query) == _letters(cfg.items[key]["name"]),
                       "results": results})
    return groups
