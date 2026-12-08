"""Replenishment and redistribution. Ordinary code, not AI. See spec section 8.

Nothing here moves stock. It creates requests, which a person approves by picking.
"""
import json
import math
from datetime import date, datetime, timedelta

from . import transfers
from .config import Config
from .forecast import shortage, target_level, usage_rate, wards
from .stock import free_batches, local_date, log_event, pickable

SYSTEM = "system"


def _open_quantity(conn, item: str, *, destination: str | None = None,
                   source: str | None = None) -> int:
    """Units already promised: on the way to a destination, or requested from a source."""
    total = 0
    for row in conn.execute("SELECT * FROM transfers WHERE status != 'arrived'").fetchall():
        if source is not None:
            # Once picked, units are held and no longer count as the source's free stock.
            if row["source"] == source and row["status"] == "requested":
                total += sum(l["qty"] for l in json.loads(row["lines"]) if l["item"] == item)
        elif row["destination"] == destination:
            if row["status"] == "in_transit":
                total += conn.execute(
                    "SELECT COALESCE(SUM(qty), 0) FROM batches WHERE transfer_id=? AND item=?",
                    (row["id"], item)).fetchone()[0]
            else:
                total += sum(l["qty"] for l in json.loads(row["lines"]) if l["item"] == item)
    return total


def _spare_at(conn, cfg: Config, item: str, source: str, now: datetime) -> int:
    """How many units a source can give. A ward must stay safe after giving."""
    free = sum(b["qty"] for b in pickable(conn, cfg, item, source, now))
    promised = _open_quantity(conn, item, source=source)
    free -= promised
    if cfg.locations[source]["kind"] == "store":
        return max(free, 0)
    give = 0
    while give < free and not shortage(conn, cfg, item, source, now,
                                       giving=promised + give + 1)["alert"]:
        give += 1
    return give


def plan(conn, cfg: Config, now: datetime) -> tuple[dict, list[dict]]:
    """Returns ({(source, destination): {item: qty}}, escalations)."""
    proposals: dict[tuple[str, str], dict[str, int]] = {}
    taken: dict[tuple[str, str], int] = {}
    escalations = []
    stores = [k for k, v in cfg.locations.items() if v["kind"] == "store"]
    for destination in wards(cfg):
        for item in cfg.items:
            forecast = shortage(conn, cfg, item, destination, now)
            if not forecast["alert"]:
                continue
            need = (target_level(cfg, item, forecast["rate"]) - forecast["usable"]
                    - _open_quantity(conn, item, destination=destination))
            donors = sorted((w for w in wards(cfg) if w != destination),
                            key=lambda w: cfg.walk_minutes(w, destination))
            for source in stores + donors:
                if need <= 0:
                    break
                spare = _spare_at(conn, cfg, item, source, now) - taken.get((source, item), 0)
                n = min(need, spare)
                if n > 0:
                    lines = proposals.setdefault((source, destination), {})
                    lines[item] = lines.get(item, 0) + n
                    taken[source, item] = taken.get((source, item), 0) + n
                    need -= n
            if need > 0:
                escalations.append({"item": item, "location": destination, "qty": need,
                                    "reason": "no safe source"})
    return proposals, escalations


def run(conn, cfg: Config, now: datetime) -> list[int]:
    """Turn alerts into requests, adding to an unpicked request for the same route."""
    proposals, _ = plan(conn, cfg, now)
    ids = []
    for (source, destination), items in proposals.items():
        lines = [{"item": i, "qty": q} for i, q in items.items()]
        row = conn.execute(
            "SELECT * FROM transfers WHERE status='requested' AND source=? AND destination=?"
            " AND requested_by=?", (source, destination, SYSTEM)).fetchone()
        if not row:
            ids.append(transfers.request(conn, cfg, source=source, destination=destination,
                                         lines=lines, who=SYSTEM, now=now))
            continue
        merged = {l["item"]: l["qty"] for l in json.loads(row["lines"])}
        for item, qty in items.items():
            merged[item] = merged.get(item, 0) + qty
            log_event(conn, now=now, type="planned_transfer", item=item, qty=qty,
                      source=source, destination=destination, who=SYSTEM)
        conn.execute("UPDATE transfers SET lines=? WHERE id=?",
                     (json.dumps([{"item": i, "qty": q} for i, q in merged.items()]), row["id"]))
        ids.append(row["id"])
    return ids


def expiry_moves(conn, cfg: Config, now: datetime) -> list[dict]:
    """Suggest moving soon-to-expire stock where it is more likely to be used."""
    today = local_date(now)
    limit = (today + timedelta(days=cfg.settings["redistribute_within_days"])).isoformat()
    stores = [k for k, v in cfg.locations.items() if v["kind"] == "store"]
    suggestions = []
    for holder in wards(cfg):
        for item in cfg.items:
            promised = _open_quantity(conn, item, source=holder)
            for batch in free_batches(conn, item, holder):
                # Units already requested from this ward go earliest expiry first.
                requested = min(promised, batch["qty"])
                promised -= requested
                if requested == batch["qty"]:
                    continue
                expiry = batch["expiry"]
                if not (expiry and batch["lot"] and batch["last_verified"]
                        and today.isoformat() < expiry <= limit):
                    continue
                days = (date.fromisoformat(expiry) - today).days
                chance = {w: 1 - math.exp(-usage_rate(conn, cfg, item, w, now)["rate"] * days)
                          for w in wards(cfg)}
                best = max((w for w in chance if w != holder), key=chance.get)
                if chance[best] - chance[holder] < cfg.settings["redistribute_min_gain"]:
                    continue
                # The holder only gives it up if the pharmacy can replace it.
                for store in stores:
                    qty = min(batch["qty"] - requested, _spare_at(conn, cfg, item, store, now))
                    if qty:
                        suggestions.append({
                            "item": item, "lot": batch["lot"], "expiry": expiry, "qty": qty,
                            "from": holder, "to": best, "replacement_from": store,
                            "chance_used_here": chance[holder],
                            "chance_used_there": chance[best]})
                        break
    return suggestions
