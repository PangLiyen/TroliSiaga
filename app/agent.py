"""The agent: ordinary rules, not a language model.

It saves a drawer scan on its own only when every unit agrees with MOR and nothing recorded
has disappeared, and it reserves pharmacy stock for the requests the system raises.
Anything doubtful is left for a person. It never signs off a trolley and never confirms an
arrival without a photo. Callers wrap these functions in db.transaction().
"""
from datetime import datetime

from . import mor, transfers
from .config import Config
from .stock import StockError, is_expired, local_date

AGENT = "agent"


def holds(conn, cfg: Config, review: dict, now: datetime) -> list[dict]:
    """Why a person must look at this reading. Empty means it can be saved."""
    found = []

    def hold(reason, item=None, lot=None, expiry=None, text=None):
        found.append({"reason": reason, "item": item, "lot": lot, "expiry": expiry, "text": text})

    location, drawer = review["location"], review["drawer"]
    if not location:
        hold("no drawer marker: choose the drawer")
    for unread in review["unread"]:
        hold(unread["reason"], text=unread["text"])
    if not review["units"]:
        hold("no label was read")
    for u in review["units"]:
        about = {"item": u["item"], "lot": u["lot"], "expiry": u["expiry"]}
        if (location and cfg.locations[location]["kind"] == "trolley"
                and cfg.items[u["item"]]["drawer"] != drawer):
            hold("belongs in another drawer", **about)
        if not u["strength_read"]:
            hold("strength not read", **about)
        if not u["lot"]:
            hold("lot not read", **about)
        if not u["expiry"]:
            hold("expiry not read", **about)
        elif is_expired(u["expiry"], local_date(now)):
            hold("past its expiry date: remove it", **about)
        if u["lot"]:
            known = mor.expiries(conn, u["item"], u["lot"])
            if not known:
                hold("lot is not in MOR", **about)
            elif u["expiry"] and u["expiry"] not in known:
                hold("expiry differs from MOR", **about)
    for gone in review["not_seen"]:
        hold(f"{gone['missing']} recorded unit(s) not seen", item=gone["item"])
    return found


def reserve(conn, cfg: Config, ids: list[int], now: datetime) -> list[int]:
    """Pick system requests from the pharmacy store. Ward donors still need a person."""
    if not cfg.settings.get("auto_reserve_from_store"):
        return []
    done = []
    for transfer_id in ids:
        transfer = transfers.get(conn, transfer_id)
        if (transfer["status"] != "requested"
                or cfg.locations[transfer["source"]]["kind"] != "store"):
            continue
        conn.execute("SAVEPOINT reserve")  # picking is all or nothing
        try:
            transfers.pick(conn, cfg, transfer_id=transfer_id, who=AGENT, now=now)
            done.append(transfer_id)
        except StockError:
            conn.execute("ROLLBACK TO reserve")
        conn.execute("RELEASE reserve")
    return done
