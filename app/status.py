"""Item and trolley status, and sign-off. Ordinary code, not AI. See spec section 8."""
import json
from datetime import datetime, timedelta

from .config import Config
from .forecast import shortage
from .stock import StockError, free_batches, is_expired, local_date

# Highest first: the first flag present is the one shown.
ORDER = ("expired", "short", "at_risk", "unverified", "expiring")
RED = {"expired", "short"}
REVIEW = {"unverified", "expiring"}  # amber, except at_risk


def item_status(conn, cfg: Config, item: str, location: str, now: datetime) -> dict:
    today = local_date(now)
    soon = (today + timedelta(days=cfg.settings["expiring_within_days"])).isoformat()
    batches = free_batches(conn, item, location)
    live = [b for b in batches if not is_expired(b["expiry"], today)]
    # Never verified: not counted as present. Date unread: present, but needs review.
    present = sum(b["qty"] for b in live if b["last_verified"])
    forecast = shortage(conn, cfg, item, location, now)
    found = {
        "expired": len(live) < len(batches),
        "short": present < cfg.items[item]["required"],
        "at_risk": forecast["alert"],
        "unverified": any(not b["expiry"] or not b["last_verified"] for b in live),
        "expiring": any(b["expiry"] and b["expiry"] <= soon for b in live),
    }
    flags = [f for f in ORDER if found[f]]
    return {"item": item, "status": flags[0] if flags else "ok", "flags": flags,
            "present": present, "required": cfg.items[item]["required"], "forecast": forecast}


def _checked(conn, cfg: Config, location: str) -> bool:
    drawers = {r[0] for r in conn.execute(
        "SELECT drawer FROM checks WHERE kind='scan' AND location=?"
        " AND confirmed_at IS NOT NULL", (location,))}
    return drawers >= set(cfg.locations[location]["drawers"])


def _scan_count(conn, location: str) -> int:
    return conn.execute("SELECT COUNT(*) FROM checks WHERE kind='scan' AND location=?"
                        " AND confirmed_at IS NOT NULL", (location,)).fetchone()[0]


def current_signoff(conn, location: str) -> dict | None:
    """The latest sign-off, unless anything has since been used, scanned, moved or removed."""
    row = conn.execute("SELECT * FROM checks WHERE kind='signoff' AND location=?"
                       " ORDER BY id DESC LIMIT 1", (location,)).fetchone()
    if not row:
        return None
    seen = json.loads(row["result"])
    changed = conn.execute(
        "SELECT 1 FROM events WHERE id > ? AND ("
        " (type IN ('used','removed_expired','corrected','picked') AND \"from\" = ?)"
        " OR (type IN ('arrived','received') AND \"to\" = ?))",
        (seen["after_event"], location, location)).fetchone()
    if changed or _scan_count(conn, location) != seen["scans"]:
        return None
    return {"who": row["who"], "at": row["confirmed_at"]}


def trolley_status(conn, cfg: Config, location: str, now: datetime) -> dict:
    items = [item_status(conn, cfg, item, location, now) for item in cfg.items]
    flags = {f for i in items for f in i["flags"]}
    signoff = current_signoff(conn, location)
    if not _checked(conn, cfg, location):
        state = "not checked"
    elif flags & RED:
        state = "not ready"
    elif flags & REVIEW:
        state = "needs review"
    elif signoff:
        state = "ready"
    else:
        state = "awaiting sign-off"
    return {"state": state, "items": items,
            "signoff": signoff if state == "ready" else None}


def sign_off(conn, cfg: Config, *, location: str, who: str, now: datetime) -> None:
    if cfg.locations.get(location, {}).get("kind") != "trolley":
        raise StockError(f"not a trolley: {location}")
    if not who.strip():
        raise StockError("sign-off needs a name")
    state = trolley_status(conn, cfg, location, now)["state"]
    if state != "awaiting sign-off":
        raise StockError(f"cannot sign off: trolley is {state}")
    last = conn.execute("SELECT COALESCE(MAX(id), 0) FROM events").fetchone()[0]
    conn.execute(
        "INSERT INTO checks (kind, location, started_at, confirmed_at, who, result)"
        " VALUES ('signoff',?,?,?,?,?)",
        (location, now.isoformat(), now.isoformat(), who.strip(),
         json.dumps({"after_event": last, "scans": _scan_count(conn, location)})))
