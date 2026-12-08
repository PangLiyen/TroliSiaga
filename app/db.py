"""SQLite schema and helpers."""
import sqlite3
from contextlib import contextmanager
from datetime import datetime, timezone

SCHEMA = """
CREATE TABLE IF NOT EXISTS batches (
    id INTEGER PRIMARY KEY,
    item TEXT NOT NULL,
    lot TEXT,                      -- NULL: not read
    expiry TEXT,                   -- ISO date; NULL: not read
    qty INTEGER NOT NULL CHECK (qty > 0),
    location TEXT NOT NULL,
    drawer TEXT,                   -- NULL while in transit
    last_verified TEXT,            -- NULL: never verified
    transfer_id INTEGER REFERENCES transfers(id),  -- set while held for a transfer
    simulated INTEGER NOT NULL DEFAULT 0
);

CREATE TABLE IF NOT EXISTS events (
    id INTEGER PRIMARY KEY,
    ts TEXT NOT NULL,
    type TEXT NOT NULL CHECK (type IN ('received','picked','dispatched','arrived',
        'used','removed_expired','corrected','planned_transfer')),
    item TEXT NOT NULL,
    lot TEXT,
    expiry TEXT,
    qty INTEGER NOT NULL,
    "from" TEXT,
    "to" TEXT,
    who TEXT NOT NULL,
    reason TEXT,
    simulated INTEGER NOT NULL DEFAULT 0
);

CREATE TRIGGER IF NOT EXISTS events_no_update BEFORE UPDATE ON events
BEGIN SELECT RAISE(ABORT, 'event log is append-only'); END;
CREATE TRIGGER IF NOT EXISTS events_no_delete BEFORE DELETE ON events
BEGIN SELECT RAISE(ABORT, 'event log is append-only'); END;

-- Tracing one lot reads events by (item, lot). Read-only: an index holds no rows.
CREATE INDEX IF NOT EXISTS events_item_lot ON events (item, lot);

CREATE TABLE IF NOT EXISTS transfers (
    id INTEGER PRIMARY KEY,
    source TEXT NOT NULL,
    destination TEXT NOT NULL,
    status TEXT NOT NULL CHECK (status IN ('requested','picked','in_transit','arrived')),
    lines TEXT NOT NULL,           -- JSON: [{"item": ..., "qty": ...}]
    requested_by TEXT NOT NULL,
    requested_at TEXT NOT NULL,
    picked_at TEXT,
    dispatched_at TEXT,
    arrived_at TEXT,
    simulated INTEGER NOT NULL DEFAULT 0
);

CREATE TABLE IF NOT EXISTS checks (
    id INTEGER PRIMARY KEY,
    kind TEXT NOT NULL DEFAULT 'scan' CHECK (kind IN ('scan','signoff')),
    location TEXT,                 -- NULL until a marker or the user sets it
    drawer TEXT,
    started_at TEXT NOT NULL,
    confirmed_at TEXT,
    who TEXT,
    result TEXT,                   -- JSON of the reviewed reading; photos are never stored
    simulated INTEGER NOT NULL DEFAULT 0
);

-- Latest gateway report per tag. Positions only: never stock.
CREATE TABLE IF NOT EXISTS sightings (
    asset TEXT PRIMARY KEY,        -- trolley:<location> or transfer:<id>
    gateway TEXT NOT NULL,
    since TEXT NOT NULL,           -- first report from this gateway
    seen_at TEXT NOT NULL,
    simulated INTEGER NOT NULL DEFAULT 0
);

CREATE TABLE IF NOT EXISTS metrics (
    id INTEGER PRIMARY KEY,
    ts TEXT NOT NULL,
    kind TEXT NOT NULL,
    value REAL NOT NULL,
    network_label TEXT
);
"""

TABLES = ("batches", "events", "transfers", "checks", "sightings", "metrics")


def utcnow() -> datetime:
    return datetime.now(timezone.utc)


def connect(path: str) -> sqlite3.Connection:
    # isolation_level=None: transactions are explicit, see transaction().
    conn = sqlite3.connect(path, isolation_level=None, check_same_thread=False)
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA foreign_keys = ON")
    conn.executescript(SCHEMA)
    return conn


@contextmanager
def transaction(conn: sqlite3.Connection):
    conn.execute("BEGIN IMMEDIATE")
    try:
        yield conn
    except BaseException:
        conn.execute("ROLLBACK")
        raise
    conn.execute("COMMIT")


def reset(conn: sqlite3.Connection) -> None:
    """Empty the demo scene. Dropping is the only way past append-only.

    Measured timings are real and are kept. Call inside transaction() with foreign keys
    off, so that no one sees the tables missing. (executescript would commit early.)
    """
    for table in (t for t in TABLES if t != "metrics"):
        conn.execute(f"DROP TABLE IF EXISTS {table}")
    statement = ""
    for line in SCHEMA.splitlines(keepends=True):
        statement += line
        if sqlite3.complete_statement(statement):
            conn.execute(statement)
            statement = ""
