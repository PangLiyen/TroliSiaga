"""Batches and the event log. Every stock change writes an event.

Functions here do not open transactions; the caller wraps them in db.transaction().
"""
import sqlite3
from datetime import date, datetime, timedelta, timezone

from .config import Config, get_config


class StockError(ValueError):
    """A request that the recorded stock does not support."""


def log_event(conn, *, now: datetime, type: str, item: str, qty: int, who: str,
              lot: str | None = None, expiry: str | None = None,
              source: str | None = None, destination: str | None = None,
              reason: str | None = None, simulated: bool = False) -> None:
    conn.execute(
        'INSERT INTO events (ts, type, item, lot, expiry, qty, "from", "to", who, reason, simulated)'
        " VALUES (?,?,?,?,?,?,?,?,?,?,?)",
        (now.isoformat(), type, item, lot, expiry, qty, source, destination, who, reason,
         simulated),
    )


def require_place(cfg: Config, item: str, location: str, drawer: str) -> None:
    if item not in cfg.items:
        raise StockError(f"unknown item: {item}")
    if drawer not in cfg.locations.get(location, {}).get("drawers", {}):
        raise StockError(f"unknown drawer: {location}/{drawer}")


def add_units(conn, *, item: str, lot: str | None, expiry: str | None, qty: int,
              location: str, drawer: str | None, last_verified: str | None,
              transfer_id: int | None = None, simulated: bool = False) -> None:
    """Put units into a batch, merging with an identical one. No event: see callers."""
    row = conn.execute(
        "SELECT id, last_verified FROM batches WHERE item = ? AND lot IS ? AND expiry IS ?"
        " AND location = ? AND drawer IS ? AND transfer_id IS ? AND simulated = ?",
        (item, lot, expiry, location, drawer, transfer_id, simulated),
    ).fetchone()
    if row:
        # A merged batch is only as fresh as its oldest part.
        stamps = (row["last_verified"], last_verified)
        merged = None if None in stamps else min(stamps)
        conn.execute("UPDATE batches SET qty = qty + ?, last_verified = ? WHERE id = ?",
                     (qty, merged, row["id"]))
    else:
        conn.execute(
            "INSERT INTO batches (item, lot, expiry, qty, location, drawer, last_verified,"
            " transfer_id, simulated) VALUES (?,?,?,?,?,?,?,?,?)",
            (item, lot, expiry, qty, location, drawer, last_verified, transfer_id, simulated),
        )


def take_units(conn, batch: sqlite3.Row, qty: int) -> None:
    if qty == batch["qty"]:
        conn.execute("DELETE FROM batches WHERE id = ?", (batch["id"],))
    else:
        conn.execute("UPDATE batches SET qty = qty - ? WHERE id = ?", (qty, batch["id"]))


def free_batches(conn, item: str, location: str) -> list[sqlite3.Row]:
    """Batches not held for a transfer, earliest expiry first, unknown expiry last."""
    return conn.execute(
        "SELECT * FROM batches WHERE item = ? AND location = ? AND transfer_id IS NULL"
        " ORDER BY expiry IS NULL, expiry, id",
        (item, location),
    ).fetchall()


def pickable(conn, cfg: Config, item: str, location: str,
             now: datetime) -> list[sqlite3.Row]:
    """Verified batches a transfer may take, earliest expiry first.

    A store only sends stock with more than the configured days left.
    """
    min_days = (cfg.settings["pick_min_days_to_expiry"]
                if cfg.locations[location]["kind"] == "store" else 0)
    after = (local_date(now) + timedelta(days=min_days)).isoformat()
    return [b for b in free_batches(conn, item, location)
            if b["lot"] and b["last_verified"] and b["expiry"] and b["expiry"] > after]


def local_date(now: datetime) -> date:
    """The date on the wall in the building. Timestamps are stored in UTC."""
    offset = timedelta(hours=get_config().settings["utc_offset_hours"])
    return now.astimezone(timezone(offset)).date()


def is_expired(expiry: str | None, today: date) -> bool:
    """An item is usable up to and including its expiry date."""
    return expiry is not None and date.fromisoformat(expiry) < today


def receive(conn, cfg: Config, *, item: str, lot: str, expiry: str, qty: int, location: str,
            drawer: str, who: str, now: datetime, simulated: bool = False) -> None:
    require_place(cfg, item, location, drawer)
    if qty < 1:
        raise StockError("quantity must be at least 1")
    add_units(conn, item=item, lot=lot, expiry=expiry, qty=qty, location=location,
              drawer=drawer, last_verified=now.isoformat(), simulated=simulated)
    log_event(conn, now=now, type="received", item=item, lot=lot, expiry=expiry, qty=qty,
              destination=location, who=who, simulated=simulated)


def record_use(conn, cfg: Config, *, item: str, location: str, qty: int, who: str,
               now: datetime, lot: str | None = None) -> None:
    """Take used units, earliest in-date expiry first unless a lot is named."""
    if qty < 1:
        raise StockError("quantity must be at least 1")
    batches = [b for b in free_batches(conn, item, location)
               if not is_expired(b["expiry"], local_date(now)) and (lot is None or b["lot"] == lot)]
    available = sum(b["qty"] for b in batches)
    if available < qty:
        raise StockError(f"only {available} in-date unit(s) of {item} recorded at {location}")
    for batch in batches:
        n = min(qty, batch["qty"])
        take_units(conn, batch, n)
        log_event(conn, now=now, type="used", item=item, lot=batch["lot"],
                  expiry=batch["expiry"], qty=n, source=location, who=who,
                  simulated=bool(batch["simulated"]))
        qty -= n
        if not qty:
            break


def _free_batch(conn, batch_id: int) -> sqlite3.Row:
    batch = conn.execute("SELECT * FROM batches WHERE id = ? AND transfer_id IS NULL",
                         (batch_id,)).fetchone()
    if not batch:
        raise StockError(f"no free batch {batch_id}")
    return batch


def remove_expired(conn, *, batch_id: int, who: str, now: datetime) -> None:
    batch = _free_batch(conn, batch_id)
    if not is_expired(batch["expiry"], local_date(now)):
        raise StockError("batch is not past its date")
    take_units(conn, batch, batch["qty"])
    log_event(conn, now=now, type="removed_expired", item=batch["item"], lot=batch["lot"],
              expiry=batch["expiry"], qty=batch["qty"], source=batch["location"], who=who,
              simulated=bool(batch["simulated"]))


def correct(conn, *, batch_id: int, qty: int, who: str, reason: str, now: datetime) -> None:
    """Set a batch to the counted quantity. The event qty is the signed difference."""
    batch = _free_batch(conn, batch_id)
    if qty < 0:
        raise StockError("quantity cannot be negative")
    if qty == 0:
        conn.execute("DELETE FROM batches WHERE id = ?", (batch_id,))
    else:
        conn.execute("UPDATE batches SET qty = ? WHERE id = ?", (qty, batch_id))
    log_event(conn, now=now, type="corrected", item=batch["item"], lot=batch["lot"],
              expiry=batch["expiry"], qty=qty - batch["qty"], source=batch["location"],
              who=who, reason=reason, simulated=bool(batch["simulated"]))


def used_in_window(conn, item: str, location: str, now: datetime, days: float) -> int:
    """Only 'used' events count: transfers, restocks and corrections are not usage."""
    since = (now - timedelta(days=days)).isoformat()
    return conn.execute(
        "SELECT COALESCE(SUM(qty), 0) FROM events"
        " WHERE type = 'used' AND item = ? AND \"from\" = ? AND ts >= ?",
        (item, location, since),
    ).fetchone()[0]
