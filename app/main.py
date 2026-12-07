"""FastAPI app. One server process."""
import os
from datetime import date, datetime
from typing import Literal

from fastapi import (Depends, FastAPI, File, HTTPException, Request, UploadFile, WebSocket,
                     WebSocketDisconnect)
from fastapi.responses import FileResponse, JSONResponse, RedirectResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel, Field

from . import (checks, db, find, forecast, matching, replenish, status, stock, transfers,
               vision)
from .config import ROOT, Config, get_config
from .seed import seed

STATIC = ROOT / "app" / "static"
PAGES = ("scan", "dashboard", "pharmacy", "find", "metrics")
MAX_PHOTO_BYTES = 15 * 1024 * 1024

app = FastAPI(title="TroliSiaga (prototype, prop labels only)")
app.mount("/static", StaticFiles(directory=STATIC), name="static")


def database_path() -> str:
    path = os.environ.get("TROLI_DB")
    if not path:
        (ROOT / "data").mkdir(exist_ok=True)
        path = str(ROOT / "data" / "trolisiaga.db")
    return path


def get_conn():
    conn = db.connect(database_path())
    try:
        yield conn
    finally:
        conn.close()


listeners: set[WebSocket] = set()


@app.middleware("http")
async def announce_changes(request: Request, call_next):
    """Tell open pages to reload their data after any successful change."""
    response = await call_next(request)
    if request.method == "POST" and response.status_code < 300:
        for socket in list(listeners):
            try:
                await socket.send_text("changed")
            except Exception:  # a page that has gone away
                listeners.discard(socket)
    return response


@app.websocket("/ws")
async def live(socket: WebSocket):
    await socket.accept()
    listeners.add(socket)
    try:
        while True:
            await socket.receive_text()
    except WebSocketDisconnect:
        listeners.discard(socket)


@app.exception_handler(stock.StockError)
def stock_error(request: Request, exc: stock.StockError):
    return JSONResponse({"detail": str(exc)}, status_code=409)


@app.get("/")
def home():
    return RedirectResponse("/dashboard")


for _page in PAGES:
    app.add_api_route(f"/{_page}", lambda p=_page: FileResponse(STATIC / f"{p}.html"),
                      include_in_schema=False)


class Usage(BaseModel):
    item: str
    location: str
    qty: int = Field(1, ge=1)
    lot: str | None = None
    who: str = Field(min_length=1)


class Line(BaseModel):
    item: str
    qty: int = Field(ge=1)


class NewTransfer(BaseModel):
    source: str
    destination: str
    lines: list[Line] = Field(min_length=1)
    who: str = Field(min_length=1)


class StatusChange(BaseModel):
    # "arrived" is deliberately absent: only a destination scan confirms arrival.
    status: Literal["picked", "in_transit"]
    who: str = Field(min_length=1)


class SignOff(BaseModel):
    who: str = Field(min_length=1)


@app.get("/api/state")
def state(conn=Depends(get_conn), cfg: Config = Depends(get_config)):
    now = db.utcnow()
    stale_hours = cfg.settings["stale_after_hours"]
    batches = [{**dict(r), "simulated": bool(r["simulated"]),
                "expired": stock.is_expired(r["expiry"], now.date())}
               for r in conn.execute("SELECT * FROM batches ORDER BY location, drawer, item")]
    locations = {}
    for key, place in cfg.locations.items():
        stamps = [b["last_verified"] for b in batches
                  if b["location"] == key and b["last_verified"]]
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
            "trolleys": {w: status.trolley_status(conn, cfg, w, now)
                         for w in forecast.wards(cfg)},
            "pharmacy_cover": forecast.pharmacy_cover(conn, cfg, now),
            "expiry_moves": replenish.expiry_moves(conn, cfg, now),
            "escalations": replenish.plan(conn, cfg, now)[1]}


@app.get("/api/find")
def find_stock(q: str = "", here: str | None = None, conn=Depends(get_conn),
               cfg: Config = Depends(get_config)):
    return {"query": q, "groups": find.find(conn, cfg, q, here, db.utcnow())}


@app.get("/api/metrics")
def metrics(conn=Depends(get_conn)):
    rows = conn.execute("SELECT * FROM metrics ORDER BY id").fetchall()
    return {"timings": [dict(r) for r in rows], "reading_accuracy": None}


@app.post("/api/usage")
def usage(body: Usage, conn=Depends(get_conn), cfg: Config = Depends(get_config)):
    with db.transaction(conn):
        now = db.utcnow()
        stock.record_use(conn, cfg, now=now, **body.model_dump())
        requested = replenish.run(conn, cfg, now)
    return {"ok": True, "transfer_requests": requested}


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
    who: str = Field(min_length=1)
    mode: Literal["check", "after_use"] = "check"


class Unit(BaseModel):
    item: str
    lot: str | None = None
    expiry: date | None = None
    qty: int = Field(ge=1)


class Confirmation(BaseModel):
    units: list[Unit]
    who: str = Field(min_length=1)
    location: str | None = None
    drawer: str | None = None
    reductions: dict[str, dict[str, int]] = {}


@app.post("/api/checks", status_code=201)
def new_check(body: NewCheck, conn=Depends(get_conn), cfg: Config = Depends(get_config)):
    with db.transaction(conn):
        check_id = checks.start(conn, cfg, now=db.utcnow(), **body.model_dump())
    return {"id": check_id}


@app.post("/api/checks/{check_id}/photos")
def check_photo(check_id: int, photo: UploadFile = File(...), conn=Depends(get_conn),
                cfg: Config = Depends(get_config)):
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
        checks.add_photo(conn, cfg, check_id=check_id, reading=reading, markers=markers)
        return checks.review(conn, cfg, check_id, db.utcnow())


@app.post("/api/checks/{check_id}/confirm")
def confirm_check(check_id: int, body: Confirmation, conn=Depends(get_conn),
                  cfg: Config = Depends(get_config)):
    now = db.utcnow()
    data = body.model_dump(mode="json")
    with db.transaction(conn):
        result = checks.confirm(conn, cfg, check_id=check_id, now=now, **data)
        result["transfer_requests"] = replenish.run(conn, cfg, now)
    return result


@app.post("/api/demo/reset")
def demo_reset(conn=Depends(get_conn), cfg: Config = Depends(get_config)):
    seed(conn, cfg)
    return {"ok": True}
