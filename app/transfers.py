"""Transfers: requested -> picked -> in_transit -> arrived.

Picked units stay at the source, held for the transfer. Dispatch moves them to TRANSIT.
Only a scan at the destination (confirm_arrival) moves them on.
Callers wrap these functions in db.transaction().
"""
import json
from collections import Counter
from datetime import datetime

from .config import Config
from .forecast import shortage
from .stock import (StockError, add_units, log_event, pickable, require_place,
                    take_units)


def get(conn, transfer_id: int) -> dict:
    row = conn.execute("SELECT * FROM transfers WHERE id = ?", (transfer_id,)).fetchone()
    if not row:
        raise StockError(f"no transfer {transfer_id}")
    return _as_dict(row)


def _as_dict(row) -> dict:
    return {**dict(row), "lines": json.loads(row["lines"]), "simulated": bool(row["simulated"])}


def request(conn, cfg: Config, *, source: str, destination: str, lines: list[dict], who: str,
            now: datetime, simulated: bool = False) -> int:
    for place in (source, destination):
        if not cfg.locations.get(place, {}).get("drawers"):
            raise StockError(f"unknown location: {place}")
    if source == destination:
        raise StockError("source and destination are the same")
    wanted = Counter()
    for line in lines:
        if line["item"] not in cfg.items:
            raise StockError(f"unknown item: {line['item']}")
        if line["qty"] < 1:
            raise StockError("quantity must be at least 1")
        wanted[line["item"]] += line["qty"]
    if not wanted:
        raise StockError("nothing to transfer")
    cursor = conn.execute(
        "INSERT INTO transfers (source, destination, status, lines, requested_by,"
        " requested_at, simulated) VALUES (?,?,'requested',?,?,?,?)",
        (source, destination, json.dumps([{"item": i, "qty": q} for i, q in wanted.items()]),
         who, now.isoformat(), simulated),
    )
    for item, qty in wanted.items():
        log_event(conn, now=now, type="planned_transfer", item=item, qty=qty, source=source,
                  destination=destination, who=who, simulated=simulated)
    return cursor.lastrowid


def pick(conn, cfg: Config, *, transfer_id: int, who: str, now: datetime) -> None:
    """Hold verified batches at the source, earliest acceptable expiry first."""
    transfer = _expect(conn, transfer_id, "requested")
    source = transfer["source"]
    for line in transfer["lines"]:
        # Checked again at approval: a ward must not be left at risk by giving.
        if cfg.locations[source]["kind"] == "trolley" and shortage(
                conn, cfg, line["item"], source, now, giving=line["qty"])["alert"]:
            raise StockError(f"unsafe donor: {source} would be at risk of running short"
                             f" of {line['item']}")
        need = line["qty"]
        for batch in pickable(conn, cfg, line["item"], source, now):
            if not need:
                break
            n = min(need, batch["qty"])
            take_units(conn, batch, n)
            add_units(conn, item=batch["item"], lot=batch["lot"], expiry=batch["expiry"],
                      qty=n, location=batch["location"], drawer=batch["drawer"],
                      last_verified=batch["last_verified"], transfer_id=transfer_id,
                      simulated=bool(batch["simulated"]))
            _log(conn, "picked", batch, n, transfer, who, now)
            need -= n
        if need:
            raise StockError(
                f"{transfer['source']} is {need} unit(s) short of usable {line['item']}")
    conn.execute("UPDATE transfers SET status = 'picked', picked_at = ? WHERE id = ?",
                 (now.isoformat(), transfer_id))


def dispatch(conn, *, transfer_id: int, who: str, now: datetime) -> None:
    transfer = _expect(conn, transfer_id, "picked")
    for batch in _held(conn, transfer_id):
        _log(conn, "dispatched", batch, batch["qty"], transfer, who, now)
    conn.execute("UPDATE batches SET location = 'TRANSIT', drawer = NULL WHERE transfer_id = ?",
                 (transfer_id,))
    conn.execute("UPDATE transfers SET status = 'in_transit', dispatched_at = ? WHERE id = ?",
                 (now.isoformat(), transfer_id))


def confirm_arrival(conn, cfg: Config, *, destination: str, drawer: str,
                    seen: dict[tuple[str, str], int], who: str, now: datetime) -> list[int]:
    """Match a destination scan, {(item, lot): units seen}, against what is in transit.

    Call before the scan replaces the drawer's records. Only units seen beyond those
    already recorded in the drawer count as arrivals. Anything unmatched stays in
    transit. Returns the ids of transfers that are now complete.
    """
    completed = []
    for (item, lot), count in seen.items():
        require_place(cfg, item, destination, drawer)
        recorded = conn.execute(
            "SELECT COALESCE(SUM(qty), 0) FROM batches WHERE item = ? AND lot = ?"
            " AND location = ? AND drawer = ? AND transfer_id IS NULL",
            (item, lot, destination, drawer),
        ).fetchone()[0]
        extra = count - recorded
        incoming = conn.execute(
            "SELECT b.* FROM batches b JOIN transfers t ON t.id = b.transfer_id"
            " WHERE b.item = ? AND b.lot = ? AND b.location = 'TRANSIT' AND t.destination = ?"
            " ORDER BY t.dispatched_at, b.id",
            (item, lot, destination),
        ).fetchall()
        for batch in incoming:
            if extra < 1:
                break
            n = min(extra, batch["qty"])
            transfer = get(conn, batch["transfer_id"])
            take_units(conn, batch, n)
            add_units(conn, item=item, lot=lot, expiry=batch["expiry"], qty=n,
                      location=destination, drawer=drawer, last_verified=now.isoformat(),
                      simulated=bool(batch["simulated"]))
            _log(conn, "arrived", batch, n, transfer, who, now)
            extra -= n
            if not _held(conn, transfer["id"]):
                conn.execute(
                    "UPDATE transfers SET status = 'arrived', arrived_at = ? WHERE id = ?",
                    (now.isoformat(), transfer["id"]))
                completed.append(transfer["id"])
    return completed


def stalled_after_minutes(cfg: Config, source: str, destination: str) -> int:
    return 2 * cfg.walk_minutes(source, destination) + 5


def listing(conn, cfg: Config, now: datetime) -> list[dict]:
    result = []
    for row in conn.execute("SELECT * FROM transfers ORDER BY id").fetchall():
        transfer = _as_dict(row)
        transfer["stalled"] = False
        transfer["walk_minutes"] = cfg.walk_minutes(transfer["source"], transfer["destination"])
        if transfer["status"] == "in_transit":
            sent = datetime.fromisoformat(transfer["dispatched_at"])
            minutes = (now - sent).total_seconds() / 60 * cfg.demo_speed
            transfer["stalled"] = minutes > stalled_after_minutes(
                cfg, transfer["source"], transfer["destination"])
        transfer["auto_reserved"] = bool(transfer["picked_at"] and conn.execute(
            "SELECT 1 FROM events WHERE type='picked' AND who='agent' AND ts=?",
            (transfer["picked_at"],)).fetchone())
        transfer["units"] = [
            {k: b[k] for k in ("item", "lot", "expiry", "qty", "location", "drawer")}
            for b in _held(conn, transfer["id"])
        ]
        result.append(transfer)
    return result


def _expect(conn, transfer_id: int, status: str) -> dict:
    transfer = get(conn, transfer_id)
    if transfer["status"] != status:
        raise StockError(f"transfer {transfer_id} is {transfer['status']}, not {status}")
    return transfer


def _held(conn, transfer_id: int) -> list:
    return conn.execute("SELECT * FROM batches WHERE transfer_id = ? ORDER BY id",
                        (transfer_id,)).fetchall()


def _log(conn, type: str, batch, qty: int, transfer: dict, who: str, now: datetime) -> None:
    log_event(conn, now=now, type=type, item=batch["item"], lot=batch["lot"],
              expiry=batch["expiry"], qty=qty, source=transfer["source"],
              destination=transfer["destination"], who=who, simulated=transfer["simulated"])
