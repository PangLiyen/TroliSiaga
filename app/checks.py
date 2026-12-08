"""A drawer check: photos are read, a person reviews, confirm replaces that drawer.

Callers wrap these functions in db.transaction().
"""
import json
from collections import Counter
from datetime import date, datetime

from . import transfers
from .config import Config
from .stock import (StockError, add_units, is_expired, local_date,
                    log_event)

MODES = ("check", "after_use")
REASONS = {"used": "used", "moved": "moved elsewhere", "error": "record error"}


class Unexplained(StockError):
    """Missing units and their explanations do not match. Carries what to ask about."""

    def __init__(self, message: str, not_seen: list[dict]):
        super().__init__(message)
        self.not_seen = not_seen


def _drawer(cfg: Config, location: str | None, drawer: str | None) -> None:
    if drawer not in cfg.locations.get(location, {}).get("drawers", {}):
        raise StockError(f"unknown drawer: {location}/{drawer}")


def start(conn, cfg: Config, *, location: str | None, drawer: str | None, who: str,
          mode: str, now: datetime) -> int:
    if location or drawer:
        _drawer(cfg, location, drawer)
    return conn.execute(
        "INSERT INTO checks (location, drawer, started_at, who, result) VALUES (?,?,?,?,?)",
        (location, drawer, now.isoformat(), who, json.dumps({"mode": mode, "photos": []})),
    ).lastrowid


def _open_check(conn, check_id: int) -> tuple[dict, dict]:
    row = conn.execute("SELECT * FROM checks WHERE id=? AND kind='scan'", (check_id,)).fetchone()
    if not row:
        raise StockError(f"no check {check_id}")
    if row["confirmed_at"]:
        raise StockError("this check is already confirmed")
    return dict(row), json.loads(row["result"])


def last_event(conn) -> int:
    return conn.execute("SELECT COALESCE(MAX(id), 0) FROM events").fetchone()[0]


def add_photo(conn, cfg: Config, *, check_id: int, reading: dict,
              markers: list[tuple[str, str]], after_event: int | None = None) -> None:
    """after_event: the newest event when the photo arrived, before it was read."""
    check, result = _open_check(conn, check_id)
    location, drawer = check["location"], check["drawer"]
    if len(markers) > 1:
        raise StockError("more than one location marker in the photo: show one drawer only")
    if markers:
        if location and (location, drawer) != markers[0]:
            raise StockError(f"the marker says {'/'.join(markers[0])}, but this check is for"
                             f" {location}/{drawer}")
        location, drawer = markers[0]
    result["photos"].append({**reading, "marker": bool(markers),
                             "after_event": last_event(conn) if after_event is None
                             else after_event})
    conn.execute("UPDATE checks SET location=?, drawer=?, result=? WHERE id=?",
                 (location, drawer, json.dumps(result), check_id))


def _best(photos: list[dict]) -> dict[str, tuple[list, dict]]:
    """{item: (units, photo)}: per item, the photo showing the most wins."""
    best: dict[str, tuple[list, dict]] = {}
    complete = lambda units: (len(units), sum(bool(u["lot"]) + bool(u["expiry"]) for u in units))
    for photo in photos:
        by_item: dict[str, list] = {}
        for unit in photo["units"]:
            by_item.setdefault(unit["item"], []).append(unit)
        for item, units in by_item.items():
            if item not in best or complete(units) > complete(best[item][0]):
                best[item] = units, photo
    return best


def combined_units(photos: list[dict]) -> list[dict]:
    """Merge photos without double counting."""
    counts = Counter((u["item"], u["lot"], u["expiry"], u["strength_read"])
                     for units, _ in _best(photos).values() for u in units)
    return [{"item": i, "lot": l, "expiry": e, "strength_read": s, "qty": n}
            for (i, l, e, s), n in counts.items()]


def _take_used_since(conn, cfg: Config, photos: list[dict], location: str, drawer: str,
                     seen: Counter, today: date) -> int:
    """Remove from seen the units recorded as used after the photo that shows them.

    If it is unclear, count fewer: a unit is never assumed to be present.
    """
    taken = 0
    for item, (_, photo) in _best(photos).items():
        if cfg.locations[location]["kind"] == "trolley" and cfg.items[item]["drawer"] != drawer:
            continue
        # Only "Used 1" taps: uses explained at a scan carry a reason.
        for used in conn.execute(
                "SELECT lot, expiry, qty FROM events WHERE id > ? AND type='used'"
                " AND item=? AND \"from\"=? AND reason IS NULL",
                (photo.get("after_event", float("inf")), item, location)).fetchall():
            keys = [k for k in seen if k[0] == item and not is_expired(k[2], today)]
            keys.sort(key=lambda k: (k[1:] != (used["lot"], used["expiry"]),
                                     k[2] is None, k[2] or ""))
            left = used["qty"]
            for key in keys:
                n = min(left, seen[key])
                seen[key] -= n
                left -= n
                taken += n
    return taken


def _records(conn, location: str, drawer: str) -> list:
    return conn.execute(
        "SELECT * FROM batches WHERE location=? AND drawer=? AND transfer_id IS NULL"
        " ORDER BY expiry IS NULL, expiry, id", (location, drawer)).fetchall()


def review(conn, cfg: Config, check_id: int, now: datetime) -> dict:
    """What was read, and how it differs from the record. Changes nothing."""
    check, result = _open_check(conn, check_id)
    location, drawer = check["location"], check["drawer"]
    units = combined_units(result["photos"])
    missing = []
    if location:
        seen = Counter()
        for u in units:
            seen[u["item"]] += u["qty"]
        recorded = Counter()
        for b in _records(conn, location, drawer):
            if not is_expired(b["expiry"], local_date(now)):
                recorded[b["item"]] += b["qty"]
        missing = [{"item": i, "recorded": n, "seen": seen[i], "missing": n - seen[i]}
                   for i, n in recorded.items() if n > seen[i]]
    return {"id": check_id, "location": location, "drawer": drawer, "mode": result["mode"],
            "units": units, "not_seen": missing,
            "unread": [u for p in result["photos"] for u in p["unread"]],
            "photos": len(result["photos"])}


def confirm(conn, cfg: Config, *, check_id: int, units: list[dict], who: str, now: datetime,
            location: str | None = None, drawer: str | None = None,
            reductions: dict | None = None) -> dict:
    """Replace the drawer's record with the reviewed units.

    reductions: {item: {"used": n, "moved": n, "error": n}} for units no longer there.
    Anything not explained is logged as "not seen at scan", never as used or lost.
    """
    check, result = _open_check(conn, check_id)
    location, drawer = check["location"] or location, check["drawer"] or drawer
    _drawer(cfg, location, drawer)
    seen: Counter = Counter()  # (item, lot, expiry) -> qty
    for u in units:
        if u["item"] not in cfg.items:
            raise StockError(f"unknown item: {u['item']}")
        if u["qty"] < 1:
            raise StockError("quantity must be at least 1")
        expiry = date.fromisoformat(u["expiry"]).isoformat() if u.get("expiry") else None
        lot = (u.get("lot") or "").strip().upper() or None
        seen[u["item"], lot, expiry] += u["qty"]
    # Before arrivals, so that a used unit cannot make room for one.
    used_since = _take_used_since(conn, cfg, result["photos"], location, drawer, seen,
                                  local_date(now))

    # Units held here for a transfer may still be in the drawer: they are already recorded.
    held = conn.execute("SELECT item, lot, qty FROM batches WHERE location=? AND drawer=?"
                        " AND transfer_id IS NOT NULL", (location, drawer)).fetchall()
    for h in held:
        spare = h["qty"]
        for key in [k for k in seen if k[:2] == (h["item"], h["lot"])]:
            n = min(spare, seen[key])
            seen[key] -= n
            spare -= n
    seen = +seen

    # Arrivals first, and only from a photo: typing an entry cannot confirm one.
    arrived = []
    if result["photos"]:
        by_lot: Counter = Counter()
        for (item, lot, _), qty in seen.items():
            if lot:
                by_lot[item, lot] += qty
        arrived = transfers.confirm_arrival(conn, cfg, destination=location, drawer=drawer,
                                            seen=by_lot, who=who, now=now)

    old = _records(conn, location, drawer)
    old_count, new_count = Counter(), Counter()
    for (item, _, expiry), qty in seen.items():
        if not is_expired(expiry, local_date(now)):
            new_count[item] += qty
    expired_seen = Counter()
    for (item, lot, expiry), qty in seen.items():
        if is_expired(expiry, local_date(now)):
            expired_seen[item, lot] += qty
    in_date = []
    for b in old:
        if is_expired(b["expiry"], local_date(now)):
            gone = b["qty"] - min(b["qty"], expired_seen[b["item"], b["lot"]])
            expired_seen[b["item"], b["lot"]] -= b["qty"] - gone
            if gone:
                log_event(conn, now=now, type="removed_expired", item=b["item"], lot=b["lot"],
                          expiry=b["expiry"], qty=gone, source=location, who=who)
        else:
            old_count[b["item"]] += b["qty"]
            in_date.append(b)

    reductions = reductions or {}
    for item in set(reductions) - set(old_count):
        raise StockError(f"no recorded units of {item} to explain")
    not_seen = [{"item": i, "recorded": n, "seen": new_count[i], "missing": n - new_count[i]}
                for i, n in old_count.items() if n > new_count[i]]
    new_lots = Counter()
    for (item, lot, _), qty in seen.items():
        new_lots[item, lot] += qty
    for item, before in old_count.items():
        missing = max(before - new_count[item], 0)
        explained = {k: v for k, v in reductions.get(item, {}).items() if v}
        if set(explained) - set(REASONS) or any(v < 0 for v in explained.values()):
            raise StockError("a reduction is used, moved or error")
        if sum(explained.values()) > missing:
            raise Unexplained(f"more {item} explained than are missing ({missing})", not_seen)
        if result["mode"] == "after_use" and sum(explained.values()) != missing:
            raise Unexplained(f"say what happened to each of the {missing} missing {item}",
                              not_seen)
        if not missing:
            continue
        # Attribute the loss to the lots that are no longer seen.
        remaining = Counter(new_lots)
        gone = []
        for b in reversed(in_date):  # latest expiry is matched to what is still there
            if b["item"] == item:
                kept = min(b["qty"], remaining[item, b["lot"]])
                remaining[item, b["lot"]] -= kept
                gone += [b] * (b["qty"] - kept)
        gone.reverse()
        gone = gone[:missing]
        for reason in [r for r, n in explained.items() for _ in range(n)] + \
                [None] * (missing - sum(explained.values())):
            b = gone.pop(0)
            log_event(conn, now=now, type="used" if reason == "used" else "corrected",
                      item=item, lot=b["lot"], expiry=b["expiry"],
                      qty=1 if reason == "used" else -1, source=location, who=who,
                      reason=REASONS.get(reason, "not seen at scan"))
    for item, after in new_count.items():
        if after > old_count[item]:
            log_event(conn, now=now, type="corrected", item=item,
                      qty=after - old_count[item], destination=location, source=location,
                      who=who, reason="found at scan")

    conn.execute("DELETE FROM batches WHERE location=? AND drawer=? AND transfer_id IS NULL",
                 (location, drawer))
    for (item, lot, expiry), qty in seen.items():
        add_units(conn, item=item, lot=lot, expiry=expiry, qty=qty, location=location,
                  drawer=drawer, last_verified=now.isoformat())
    result["confirmed_units"] = [
        {"item": i, "lot": l, "expiry": e, "qty": q} for (i, l, e), q in seen.items()]
    conn.execute("UPDATE checks SET location=?, drawer=?, confirmed_at=?, who=?, result=?"
                 " WHERE id=?", (location, drawer, now.isoformat(), who, json.dumps(result),
                                 check_id))
    return {"location": location, "drawer": drawer, "arrived": arrived,
            "used_since_photo": used_since}
