"""FastAPI app. One server process."""
import asyncio
import json
import logging
import os
import time
from contextlib import asynccontextmanager
from datetime import date, datetime
from statistics import median
from typing import Annotated, Literal

from fastapi import (Depends, FastAPI, File, Form, HTTPException, Request, UploadFile, WebSocket,
                     WebSocketDisconnect)
from fastapi.responses import FileResponse, JSONResponse, RedirectResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel, Field, StringConstraints

from . import (agent, checks, db, find, forecast, matching, mor, predict, replenish, status,
               stock, trace, tracking, transfers, vision)
from .config import ROOT, Config, get_config
from .seed import seed

STATIC = ROOT / "app" / "static"
PAGES = ("scan", "dashboard", "pharmacy", "runner", "find", "metrics")
MAX_PHOTO_BYTES = 15 * 1024 * 1024
READING_RESULTS = ROOT / "docs" / "reading-results.json"  # scripts/evaluate.py



@asynccontextmanager
async def lifespan(app: FastAPI):
    watcher = asyncio.create_task(watch_for_stalled())
    yield
    watcher.cancel()


app = FastAPI(title="TroliSiaga (prototype, prop labels only)", lifespan=lifespan)
app.mount("/static", StaticFiles(directory=STATIC), name="static")


def database_path() -> str:
    path = os.environ.get("TROLI_DB")
    if not path:
        (ROOT / "data").mkdir(exist_ok=True)
        path = str(ROOT / "data" / "trolisiaga.db")
    return path


def recording() -> bool:
    """Timings count only on the hosted server (spec section 10): set this there."""
    return os.environ.get("TROLI_RECORD_METRICS") == "1"


def save_metric(conn, kind: str, value: float, network: str) -> None:
    conn.execute("INSERT INTO metrics (ts, kind, value, network_label) VALUES (?,?,?,?)",
                 (db.utcnow().isoformat(), kind, value, network))


def alert_marks() -> tuple:
    """Changes on a new request, pick or dispatch, or a newly stalled transfer."""
    conn = db.connect(database_path())
    try:
        newest = conn.execute("SELECT COALESCE(MAX(id), 0) FROM events"
                              " WHERE type IN ('planned_transfer','picked','dispatched')").fetchone()[0]
        stalled = frozenset(t["id"] for t in
                            transfers.listing(conn, get_config(), db.utcnow()) if t["stalled"])
        return newest, stalled
    finally:
        conn.close()


class Hub:
    """Open pages. An alert is timed from sending it until a page has shown it."""

    def __init__(self):
        self.listeners: set[WebSocket] = set()
        self.sent: dict[int, tuple[float, set]] = {}
        self.marks: tuple | None = None
        self.number = 0

    async def announce(self, only_if_alert: bool = False) -> None:
        marks = alert_marks()
        before = self.marks or (0, frozenset())
        alert = marks[0] > before[0] or bool(marks[1] - before[1])
        self.marks = marks
        if only_if_alert and not alert:
            return
        self.number += 1
        if alert:
            self.sent[self.number] = (time.monotonic(), set())
            self.sent.pop(self.number - 100, None)
        await self.send({"id": self.number, "alert": alert})

    async def send(self, message: dict) -> None:
        for socket in list(self.listeners):
            try:
                await socket.send_json(message)
            except Exception:  # a page that has gone away
                self.listeners.discard(socket)

    def acknowledged(self, socket: WebSocket, text: str) -> bool:
        """{"ack": id, "network": label} from a page that has drawn the alert.

        True if a timing was recorded.
        """
        try:
            message = json.loads(text)
            sent_at, seen = self.sent[message["ack"]]
            network = message["network"]
        except (ValueError, KeyError, TypeError):
            return False
        if socket in seen or network not in get_config().network_labels or not recording():
            return False
        seen.add(socket)
        conn = db.connect(database_path())
        try:
            save_metric(conn, "alert_delivery_ms", (time.monotonic() - sent_at) * 1000, network)
        finally:
            conn.close()
        return True


hub = Hub()


async def watch_for_stalled(every_seconds: float = 5) -> None:
    """A transfer stalls with time, not with a request, so look for it and push it."""
    hub.marks = alert_marks()
    while True:
        await asyncio.sleep(every_seconds)
        try:
            await hub.announce(only_if_alert=True)
        except Exception:  # never let one bad pass end the watch
            logging.getLogger(__name__).exception("stalled check failed")


def get_conn():
    conn = db.connect(database_path())
    try:
        yield conn
    finally:
        conn.close()


@app.middleware("http")
async def announce_changes(request: Request, call_next):
    """Tell open pages to reload their data after any successful change."""
    response = await call_next(request)
    if request.method == "POST" and response.status_code < 300:
        if request.url.path == "/api/metrics":
            await hub.send({"metrics": True})  # only the Metrics page redraws
        elif request.url.path == "/api/gateway/reports":
            if request.state.moved:  # reports arrive constantly: redraw only on movement
                await hub.send({"tracking": True})
        else:
            await hub.announce()
    return response


@app.websocket("/ws")
async def live(socket: WebSocket):
    await socket.accept()
    hub.listeners.add(socket)
    try:
        while True:
            if hub.acknowledged(socket, await socket.receive_text()):
                await hub.send({"metrics": True})
    except WebSocketDisconnect:
        hub.listeners.discard(socket)


@app.exception_handler(stock.StockError)
def stock_error(request: Request, exc: stock.StockError):
    body = {"detail": str(exc)}
    if isinstance(exc, checks.Unexplained):
        body["not_seen"] = exc.not_seen
    return JSONResponse(body, status_code=409)


@app.get("/")
def home():
    return RedirectResponse("/dashboard")


for _page in PAGES:
    app.add_api_route(f"/{_page}", lambda p=_page: FileResponse(STATIC / f"{p}.html"),
                      include_in_schema=False)


Name = Annotated[str, StringConstraints(strip_whitespace=True, min_length=1)]


class Usage(BaseModel):
    item: str
    location: str
    qty: int = Field(1, ge=1)
    lot: str | None = None
    who: Name


class Line(BaseModel):
    item: str
    qty: int = Field(ge=1)


class NewTransfer(BaseModel):
    source: str
    destination: str
    lines: list[Line] = Field(min_length=1)
    who: Name


class StatusChange(BaseModel):
    # "arrived" is deliberately absent: only a destination scan confirms arrival.
    status: Literal["picked", "in_transit"]
    who: Name


class SignOff(BaseModel):
    who: Name


@app.get("/api/state")
def state(conn=Depends(get_conn), cfg: Config = Depends(get_config)):
    now = db.utcnow()
    stale_hours = cfg.settings["stale_after_hours"]
    batches = [{**dict(r), "simulated": bool(r["simulated"]),
                "expired": stock.is_expired(r["expiry"], stock.local_date(now))}
               for r in conn.execute("SELECT * FROM batches ORDER BY location, drawer, item")]
    confirmed = {(r[0], r[1]): r[2] for r in conn.execute(
        "SELECT location, drawer, MAX(confirmed_at) FROM checks"
        " WHERE kind='scan' AND confirmed_at IS NOT NULL GROUP BY location, drawer")}
    occupied = {(b["location"], b["drawer"]) for b in batches}
    locations = {}
    for key, place in cfg.locations.items():
        stamps = [b["last_verified"] for b in batches
                  if b["location"] == key and b["last_verified"]]
        # A drawer confirmed empty has no batch to carry the time.
        stamps += [at for d in place["drawers"]
                   if (key, d) not in occupied and (at := confirmed.get((key, d)))]
        # The location is only as fresh as its oldest record.
        oldest = min(stamps, default=None)
        age = ((now - datetime.fromisoformat(oldest)).total_seconds() / 3600 * cfg.demo_speed
               if oldest else None)
        locations[key] = {"name": place["name"], "kind": place["kind"],
                          "last_verified": oldest, "age_hours": age,
                          "stale": age is None or age > stale_hours}
    window = cfg.settings["usage_window_days"]
    usage_totals = [
        {"item": item, "location": ward,
         "used": stock.used_in_window(conn, item, ward, now, window)}
        for ward in forecast.wards(cfg) for item in cfg.items]
    events = [{**dict(r), "simulated": bool(r["simulated"])} for r in conn.execute(
        "SELECT * FROM events WHERE who != 'seed' OR type != 'used'"
        " ORDER BY id DESC LIMIT 50")]
    drawers = {k: list(v["drawers"]) for k, v in cfg.locations.items() if v["drawers"]}
    return {"now": now.isoformat(), "demo_speed": cfg.demo_speed, "locations": locations,
            "drawers": drawers, "usage": usage_totals, "usage_window_days": window,
            "events": events,
            "items": cfg.items, "batches": batches,
            "transfers": transfers.listing(conn, cfg, now),
            "tracking": tracking.summary(conn, cfg, now),
            "usage_by_hour": tracking.usage_by_hour(conn, cfg, now),
            "trolleys": {w: status.trolley_status(conn, cfg, w, now)
                         for w in forecast.wards(cfg)},
            "pharmacy_cover": forecast.pharmacy_cover(conn, cfg, now),
            "expiry_moves": replenish.expiry_moves(conn, cfg, now),
            "prediction": predict.outlook(conn, cfg, now),
            "trends": forecast.trends(conn, cfg, now),
            "escalations": replenish.plan(conn, cfg, now)[1]}


@app.get("/api/find")
def find_stock(q: str = "", here: str | None = None, item: str | None = None,
               conn=Depends(get_conn), cfg: Config = Depends(get_config)):
    return {"query": q, "groups": find.find(conn, cfg, q, here, db.utcnow(), item=item)}


@app.get("/api/mor")
def mor_library(conn=Depends(get_conn), cfg: Config = Depends(get_config)):
    return mor.library(conn, cfg, db.utcnow())


@app.get("/api/items")
def item_list(conn=Depends(get_conn), cfg: Config = Depends(get_config)):
    """For the search box: every item and how much of it is usable."""
    return find.items(conn, cfg, db.utcnow())


@app.get("/api/trace")
def trace_lot(item: str, lot: str, conn=Depends(get_conn),
              cfg: Config = Depends(get_config)):
    """Movement history for one lot. Read-only: it changes no stock and logs nothing."""
    return trace.history(conn, cfg, item, lot, db.utcnow())


class Timing(BaseModel):
    kind: Literal["ping_ms", "photo_round_trip_ms", "photo_network_ms", "photo_bytes"]
    value: float = Field(ge=0, le=100_000_000)
    network: str


class GatewayReport(BaseModel):
    gateway: str
    assets: list[str] = Field(min_length=1, max_length=100)
    simulated: bool = False


@app.post("/api/gateway/reports")
def gateway_report(body: GatewayReport, request: Request, conn=Depends(get_conn),
                   cfg: Config = Depends(get_config)):
    """For indoor gateways. Records positions only; stock is never touched."""
    with db.transaction(conn):
        request.state.moved = tracking.report(conn, cfg, body.gateway, body.assets,
                                              body.simulated, db.utcnow())
    return {"ok": True}


@app.get("/api/ping")
async def ping():
    """Nothing to do, so a page can time the connection itself."""
    return {}


@app.get("/api/metrics")
def metrics(conn=Depends(get_conn), cfg: Config = Depends(get_config)):
    rows = conn.execute("SELECT * FROM metrics ORDER BY id").fetchall()
    grouped: dict = {}
    for r in rows:
        grouped.setdefault((r["kind"], r["network_label"]), []).append(r["value"])
    summary = [{"kind": kind, "network": network, "count": len(values),
                "median": median(values), "min": min(values), "max": max(values),
                "latest": values[-1]}
               for (kind, network), values in sorted(grouped.items())]
    accuracy = (json.loads(READING_RESULTS.read_text())
                if READING_RESULTS.exists() else None)
    return {"recording": recording(), "network_labels": cfg.network_labels, "summary": summary,
            # Latest samples only: pings add up.
            "timings": [dict(r) for r in rows[-100:]], "reading_accuracy": accuracy}


@app.post("/api/metrics")
def add_timing(body: Timing, conn=Depends(get_conn), cfg: Config = Depends(get_config)):
    if body.network not in cfg.network_labels:
        raise HTTPException(422, "unknown network label")
    if recording():
        save_metric(conn, body.kind, body.value, body.network)
    return {"recorded": recording()}


@app.post("/api/usage")
def usage(body: Usage, conn=Depends(get_conn), cfg: Config = Depends(get_config)):
    with db.transaction(conn):
        now = db.utcnow()
        stock.record_use(conn, cfg, now=now, **body.model_dump())
        requested = replenish.run(conn, cfg, now)
        reserved = agent.reserve(conn, cfg, requested, now)
        # A use changes the forecast for this item: look ahead and restock early.
        ahead = predict.act(conn, cfg, now, only=(body.location, body.item))
    return {"ok": True, "transfer_requests": requested + ahead, "reserved": reserved + ahead,
            "ahead": ahead}


@app.post("/api/agent/restock")
def agent_restock(body: SignOff, conn=Depends(get_conn), cfg: Config = Depends(get_config)):
    """Carry out the predictive agent's whole restock plan."""
    with db.transaction(conn):
        made = predict.act(conn, cfg, db.utcnow())
    return {"transfers": made}


@app.post("/api/trolleys/{location}/signoff")
def signoff(location: str, body: SignOff, conn=Depends(get_conn),
            cfg: Config = Depends(get_config)):
    with db.transaction(conn):
        status.sign_off(conn, cfg, location=location, who=body.who, now=db.utcnow())
    return status.trolley_status(conn, cfg, location, db.utcnow())


@app.post("/api/transfers", status_code=201)
def new_transfer(body: NewTransfer, conn=Depends(get_conn), cfg: Config = Depends(get_config)):
    with db.transaction(conn):
        transfer_id = transfers.request(conn, cfg, now=db.utcnow(), **body.model_dump())
    return transfers.get(conn, transfer_id)


@app.post("/api/transfers/{transfer_id}/status")
def transfer_status(transfer_id: int, body: StatusChange, conn=Depends(get_conn),
                    cfg: Config = Depends(get_config)):
    with db.transaction(conn):
        if body.status == "picked":
            transfers.pick(conn, cfg, transfer_id=transfer_id, who=body.who, now=db.utcnow())
        else:
            transfers.dispatch(conn, transfer_id=transfer_id, who=body.who, now=db.utcnow())
    return transfers.get(conn, transfer_id)


class NewCheck(BaseModel):
    location: str | None = None
    drawer: str | None = None
    who: Name
    mode: Literal["check", "after_use"] = "check"


class Unit(BaseModel):
    item: str
    lot: str | None = None
    expiry: date | None = None
    qty: int = Field(ge=1)


class Confirmation(BaseModel):
    units: list[Unit]
    who: Name
    location: str | None = None
    drawer: str | None = None
    reductions: dict[str, dict[str, int]] = {}


@app.post("/api/checks", status_code=201)
def new_check(body: NewCheck, conn=Depends(get_conn), cfg: Config = Depends(get_config)):
    with db.transaction(conn):
        check_id = checks.start(conn, cfg, now=db.utcnow(), **body.model_dump())
    return {"id": check_id}


@app.post("/api/checks/{check_id}/photos")
def check_photo(check_id: int, photo: UploadFile = File(...), auto: bool = Form(False),
                conn=Depends(get_conn), cfg: Config = Depends(get_config)):
    started = time.monotonic()
    after_event = checks.last_event(conn)  # reading takes a while: note this first
    data = photo.file.read(MAX_PHOTO_BYTES + 1)
    if len(data) > MAX_PHOTO_BYTES:
        raise HTTPException(413, "photo is too large")
    try:
        image = vision.upright(vision.decode(data))
    except ValueError as exc:
        raise HTTPException(422, str(exc)) from exc
    reading = matching.read_units(vision.read_lines(image), cfg)
    markers = vision.marker_places(image, cfg)
    with db.transaction(conn):
        checks.add_photo(conn, cfg, check_id=check_id, reading=reading, markers=markers,
                         after_event=after_event)
        now = db.utcnow()
        review = checks.review(conn, cfg, check_id, now)
        review["holds"] = agent.holds(conn, cfg, review, now)
        review["saved"] = None
        if auto and not review["holds"] and cfg.settings.get("auto_save_clean_scans"):
            who = conn.execute("SELECT who FROM checks WHERE id=?", (check_id,)).fetchone()[0]
            review["saved"] = _save(conn, cfg, check_id, now, units=review["units"], who=who)
    return {**review, "server_ms": (time.monotonic() - started) * 1000}


def _save(conn, cfg: Config, check_id: int, now: datetime, **data) -> dict:
    """Record a drawer, raise what is short and reserve it. Inside a transaction."""
    result = checks.confirm(conn, cfg, check_id=check_id, now=now, **data)
    result["transfer_requests"] = replenish.run(conn, cfg, now)
    result["reserved"] = agent.reserve(conn, cfg, result["transfer_requests"], now)
    return result


@app.post("/api/checks/{check_id}/confirm")
def confirm_check(check_id: int, body: Confirmation, conn=Depends(get_conn),
                  cfg: Config = Depends(get_config)):
    now = db.utcnow()
    data = body.model_dump(mode="json")
    with db.transaction(conn):
        return _save(conn, cfg, check_id, now, **data)


@app.post("/api/demo/reset")
def demo_reset(conn=Depends(get_conn), cfg: Config = Depends(get_config)):
    seed(conn, cfg)
    return {"ok": True}
