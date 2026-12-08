"""Movement history for one lot: a read-only trace of the event log.

Looked up by (item, lot), never by batch id: a scan can split or merge a batch, so an
id does not name a lot. Ordinary code, not AI. See spec section 5.

Nothing here writes: no stock is changed and no event is appended.
"""
from datetime import datetime

from .config import Config
from .stock import StockError, is_expired, local_date


def normalise_lot(value: str | None) -> str:
    """Lots are compared case- and whitespace-insensitively.

    Callers of log_event do not all normalise (checks.py does, seed.py and receive do
    not), so the stored side is normalised in SQL as well as the query here.
    """
    return (value or "").strip().upper()


def _events(conn, item: str, lot: str) -> list[dict]:
    """Every event for this lot, deduplicated: one meaning per (batch, type, destination).

    A single use of one unit in a four-unit batch logs four identical rows, and a scan
    logs one corrected row per accepted difference. Summing those would overstate the
    movement, so they are collapsed on (expiry, qty, from, to, reason) and counted.
    """
    rows = conn.execute(
        "SELECT MIN(id) AS id, MIN(ts) AS ts, type, item, expiry, qty, \"from\", \"to\","
        " who, reason, simulated, COUNT(*) AS repeats"
        " FROM events WHERE item = ? AND lot IS NOT NULL"
        " AND UPPER(TRIM(lot)) = ?"
        ' GROUP BY type, expiry, qty, "from", "to", who, reason, simulated'
        " ORDER BY ts, id",
        (item, lot),
    ).fetchall()
    return [{**dict(r), "simulated": bool(r["simulated"])} for r in rows]


def _holders(conn, item: str, lot: str, now: datetime) -> list[dict]:
    """Where the lot is recorded now, and whether it is in date. Read, never changed."""
    today = local_date(now)
    rows = conn.execute(
        "SELECT location, drawer, SUM(qty) AS qty, MIN(expiry) AS expiry,"
        " MAX(last_verified) AS last_verified, MAX(transfer_id IS NOT NULL) AS held,"
        " MAX(simulated) AS simulated"
        " FROM batches WHERE item = ? AND lot IS NOT NULL AND UPPER(TRIM(lot)) = ?"
        " GROUP BY location, drawer ORDER BY location, drawer",
        (item, lot),
    ).fetchall()
    return [{"location": r["location"], "drawer": r["drawer"], "qty": r["qty"],
             "expiry": r["expiry"], "last_verified": r["last_verified"],
             "held_for_transfer": bool(r["held"]),
             "expired": is_expired(r["expiry"], today),
             "simulated": bool(r["simulated"])}
            for r in rows]


def _movement(events: list[dict], holders: list[dict]) -> dict:
    """Historical quantities. These are not current stock and need not net to zero.

    A picked -> dispatched -> arrived sequence is one transfer of the same units, not
    three movements, so it is counted once, from its 'arrived' event. Units dispatched
    but not yet arrived are in transit, counted from what is recorded at TRANSIT.

    Dispatched is deliberately not added to in transit: dispatching already moves the
    units into a TRANSIT batch, so the event and the batch describe the same units.
    Adding both would report a four-unit transfer as eight.
    """
    arrived = sum(e["qty"] for e in events if e["type"] == "arrived")
    return {
        "received": sum(e["qty"] for e in events if e["type"] == "received"),
        "moved": arrived,  # completed transfers, counted once at arrival
        "in_transit": sum(h["qty"] for h in holders if h["location"] == "TRANSIT"),
        "used": sum(e["qty"] for e in events if e["type"] == "used"),
        "removed_expired": sum(e["qty"] for e in events if e["type"] == "removed_expired"),
        # used + removed_expired: units that are gone, not units that remain. The stock
        # still present is "current" below, which is a different figure from this one.
        "consumed_or_removed": sum(e["qty"] for e in events
                                   if e["type"] in ("used", "removed_expired")),
    }


def history(conn, cfg: Config, item: str, lot: str | None, now: datetime) -> dict:
    """An ordered timeline for one lot, plus what is recorded present now.

    Read-only: two SELECTs and nothing else.
    """
    if item not in cfg.items:
        raise StockError(f"unknown item: {item}")
    key = normalise_lot(lot)
    if not key:
        raise StockError("a lot number is needed to trace a batch")

    events = _events(conn, item, key)
    holders = _holders(conn, item, key, now)
    return {
        "item": item, "name": cfg.items[item]["name"],
        "strength": cfg.items[item]["strength"], "lot": key,
        # What the append-only log says happened, in order, with repeats counted.
        # Named apart from "current" below, because the two are different figures.
        "events": events,
        "history": _movement(events, holders),
        # What is recorded present right now. A different figure from the movement above.
        "holders": holders,
        "current": {
            "verified_units": sum(h["qty"] for h in holders
                                  if h["last_verified"] and h["expiry"]),
            "recorded_units": sum(h["qty"] for h in holders),
            "locations": {h["location"]: h["qty"] for h in holders},
            "expired_units": sum(h["qty"] for h in holders if h["expired"]),
        },
        "simulated": (any(e["simulated"] for e in events)
                      or any(h["simulated"] for h in holders)),
    }
