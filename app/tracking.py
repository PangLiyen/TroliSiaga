"""Where trolleys and deliveries were last heard, and when stock is used.

Gateways report which assets are in range. A report says where a tag is, nothing more:
it never changes stock, verifies a drawer or confirms an arrival. Ordinary code, not AI.
"""
from datetime import datetime, timedelta, timezone

from .config import Config
from .forecast import wards
from .stock import StockError


def expected(conn, cfg: Config) -> dict[str, str]:
    """{asset: label} for everything that should be heard: trolleys and moving deliveries."""
    assets = {f"trolley:{w}": f"{cfg.locations[w]['name']} trolley" for w in wards(cfg)}
    for t in conn.execute("SELECT id, destination FROM transfers WHERE status='in_transit'"
                          " ORDER BY id"):
        assets[f"transfer:{t['id']}"] = (
            f"Delivery #{t['id']} to {cfg.locations[t['destination']]['name']}")
    return assets


def report(conn, cfg: Config, gateway: str, assets: list[str], simulated: bool,
           now: datetime) -> bool:
    """Record one gateway's report. True if anything is somewhere new or was silent."""
    if gateway not in cfg.gateways:
        raise StockError(f"unknown gateway: {gateway}")
    # A picked delivery may be tagged before it sets off.
    known = set(expected(conn, cfg)) | {f"transfer:{r['id']}" for r in conn.execute(
        "SELECT id FROM transfers WHERE status='picked'")}
    for asset in assets:
        if asset not in known:
            raise StockError(f"unknown or finished asset: {asset}")
    changed = False
    quiet_before = now - timedelta(seconds=cfg.report_within_seconds)
    for asset in assets:
        old = conn.execute("SELECT * FROM sightings WHERE asset=?", (asset,)).fetchone()
        same = old is not None and old["gateway"] == gateway
        if not same or datetime.fromisoformat(old["seen_at"]) < quiet_before:
            changed = True
        conn.execute(
            "INSERT OR REPLACE INTO sightings (asset, gateway, since, seen_at, simulated)"
            " VALUES (?,?,?,?,?)",
            (asset, gateway, old["since"] if same else now.isoformat(), now.isoformat(),
             simulated))
    return changed


def summary(conn, cfg: Config, now: datetime) -> dict:
    rows = {r["asset"]: r for r in conn.execute("SELECT * FROM sightings")}
    ago = lambda stamp: max(round((now - datetime.fromisoformat(stamp)).total_seconds()), 0)
    assets = []
    for key, label in expected(conn, cfg).items():
        row = rows.get(key)
        assets.append({
            "asset": key, "label": label,
            "gateway": row["gateway"] if row else None,
            "zone": cfg.gateways.get(row["gateway"], {}).get("name") if row else None,
            "seconds_ago": ago(row["seen_at"]) if row else None,
            "in_zone_seconds": ago(row["since"]) if row else None,
            "reporting": bool(row) and ago(row["seen_at"]) <= cfg.report_within_seconds,
            "simulated": bool(row["simulated"]) if row else False,
        })
    return {"assets": assets, "expected": len(assets),
            "reporting": sum(a["reporting"] for a in assets),
            "within_seconds": cfg.report_within_seconds}


def usage_by_hour(conn, cfg: Config, now: datetime) -> dict:
    """{ward: {"hours": [24 totals by local hour], "simulated": how many of them}}."""
    local = timezone(timedelta(hours=cfg.settings["utc_offset_hours"]))
    since = (now - timedelta(days=cfg.settings["usage_window_days"])).isoformat()
    found = {w: {"hours": [0] * 24, "simulated": 0} for w in wards(cfg)}
    for row in conn.execute("SELECT ts, qty, \"from\" AS ward, simulated FROM events"
                            " WHERE type='used' AND ts >= ?", (since,)):
        if row["ward"] in found:
            hour = datetime.fromisoformat(row["ts"]).astimezone(local).hour
            found[row["ward"]]["hours"][hour] += row["qty"]
            if row["simulated"]:
                found[row["ward"]]["simulated"] += row["qty"]
    return found
