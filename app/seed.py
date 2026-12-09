"""The demo starting scene. Everything written here is flagged simulated."""
import calendar
import random
from datetime import datetime, timedelta

from . import db, forecast, stock, transfers
from .config import Config

# Hours since each location was last verified. ICU is deliberately stale (> 12 h).
VERIFIED_HOURS_AGO = {"PHARM": 1, "ED": 2, "WARD5A": 5, "ICU": 14}
HISTORY_DAYS = 30


def seed(conn, cfg: Config, now: datetime | None = None) -> None:
    now = now or db.utcnow()
    rng = random.Random(2026)  # the same scene on every reset
    hour = random.Random(7)  # separate, so adding hours left the scene as it was

    def expiry(days: int) -> str:
        # Month end, so sample images made on another day of the month still agree.
        day = stock.local_date(now) + timedelta(days=days)
        return day.replace(day=calendar.monthrange(day.year, day.month)[1]).isoformat()

    conn.execute("PRAGMA foreign_keys = OFF")  # cannot change in a transaction
    try:
        with db.transaction(conn):
            db.reset(conn)
            # Past usage, drawn around each prior rate. History only: stock is set below.
            past = []
            for key, item in cfg.items.items():
                for location, rate in item["prior_use"].items():
                    for day in range(1, HISTORY_DAYS + 1):
                        if rng.random() < rate:
                            past.append((now - timedelta(days=day) + timedelta(hours=hour.randrange(24)),
                                         key, location))
            for ts, key, location in sorted(past):
                stock.log_event(conn, now=ts, type="used", item=key, qty=1, source=location,
                                who="seed", simulated=True)

            for n, (key, item) in enumerate(cfg.items.items(), start=1):
                for location, place in cfg.locations.items():
                    if place["kind"] == "transit":
                        continue
                    store = place["kind"] == "store"
                    if store:
                        qty = item["required"] * 6
                    else:
                        # Enough that the scene starts without alerts.
                        rate = forecast.usage_rate(conn, cfg, key, location, now)["rate"]
                        qty = forecast.target_level(cfg, key, rate)
                        if (key, location) == ("adrenaline", "ED"):
                            # Demo step 5: two uses raise the risk without going short.
                            qty = max(qty, item["required"] + 2)
                    # Prop lots avoid 0 and 1, which OCR confuses with O and I in this print.
                    lot = f"{'PH' if store else 'TR'}{(n + 1) * 111}"
                    stock.add_units(
                        conn, item=key, lot=lot,
                        expiry=expiry(400 if store else 200), qty=qty, location=location,
                        drawer="shelf" if store else item["drawer"],
                        last_verified=(now - timedelta(
                            hours=VERIFIED_HOURS_AGO[location])).isoformat(),
                        simulated=True,
                    )

            for location, place in cfg.locations.items():
                at = (now - timedelta(hours=VERIFIED_HOURS_AGO.get(location, 0))).isoformat()
                for drawer in place["drawers"]:
                    conn.execute(
                        "INSERT INTO checks (location, drawer, started_at, confirmed_at, who,"
                        " simulated) VALUES (?,?,?,?,'seed',1)", (location, drawer, at, at))

            # One transfer already overdue, so the stalled alert can be shown.
            sent = now - timedelta(minutes=40)
            transfer_id = transfers.request(
                conn, cfg, source="PHARM", destination="ICU",
                lines=[{"item": "glucose", "qty": 1}], who="seed", now=sent, simulated=True)
            transfers.pick(conn, cfg, transfer_id=transfer_id, who="seed", now=sent)
            transfers.dispatch(conn, transfer_id=transfer_id, who="seed", now=sent)
    finally:
        conn.execute("PRAGMA foreign_keys = ON")
