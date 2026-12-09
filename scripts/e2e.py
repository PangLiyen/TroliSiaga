"""End-to-end check in a real browser: scan, pick, runner, gateways, arrival, trace.

Usage: uv run python scripts/e2e.py        (or: make e2e)
Needs Google Chrome or Chromium; set CHROME to its path if it is not found.
Starts its own server on a temporary database, so your data is not touched.
Screenshots of every page, at phone and desktop width, go to data/e2e/.
"""
import asyncio
import base64
import itertools
import json
import os
import shutil
import socket
import subprocess
import sys
import tempfile
import urllib.request
from pathlib import Path

import websockets

ROOT = Path(__file__).resolve().parent.parent
SHOTS = ROOT / "data" / "e2e"
PORT = 8788
URL = f"http://127.0.0.1:{PORT}"

CHROME = os.environ.get("CHROME") or shutil.which("google-chrome") or shutil.which("chromium") \
    or "/Applications/Google Chrome.app/Contents/MacOS/Google Chrome"
problems = []


class Tab:
    def __init__(self, ws, name):
        self.ws, self.name, self.ids, self.waiting = ws, name, itertools.count(1), {}
        self.task = asyncio.create_task(self.pump())

    async def pump(self):
        async for raw in self.ws:
            m = json.loads(raw)
            if "id" in m:
                self.waiting.pop(m["id"]).set_result(m)
            elif m["method"] == "Runtime.exceptionThrown":
                problems.append((self.name, m["params"]["exceptionDetails"].get("exception", {}).get("description", "exception")[:300]))
            elif m["method"] == "Log.entryAdded" and m["params"]["entry"]["level"] == "error":
                problems.append((self.name, m["params"]["entry"]["text"][:200] + " " + m["params"]["entry"].get("url", "")))
            elif m["method"] == "Page.javascriptDialogOpening":
                asyncio.create_task(self.send("Page.handleJavaScriptDialog", accept=True))

    async def send(self, method, **params):
        n = next(self.ids)
        self.waiting[n] = asyncio.get_running_loop().create_future()
        future = self.waiting[n]
        await self.ws.send(json.dumps({"id": n, "method": method, "params": params}))
        reply = await asyncio.wait_for(future, 40)
        if "error" in reply:
            raise RuntimeError(f"{method}: {reply['error']}")
        return reply["result"]

    async def js(self, code):
        r = await self.send("Runtime.evaluate", expression=code, awaitPromise=True, returnByValue=True)
        return r["result"].get("value")

    async def wait(self, code, what, seconds=40):
        for _ in range(int(seconds * 5)):
            if await self.js(code):
                return
            await asyncio.sleep(0.2)
        raise AssertionError(f"{self.name}: timed out waiting for {what}")

    async def see(self, text, seconds=40):
        await self.wait(f"document.body.innerText.toLowerCase().includes({json.dumps(text.lower())})", repr(text), seconds)

    async def click(self, label):
        await self.wait(f"""[...document.querySelectorAll('button')].some(b => b.textContent.trim() === {json.dumps(label)} && !b.disabled && b.offsetParent)""", f"button {label}")
        await self.js(f"""[...document.querySelectorAll('button')].find(b => b.textContent.trim() === {json.dumps(label)} && !b.disabled && b.offsetParent).click()""")

    async def go(self, url):
        await self.send("Page.navigate", url=url)
        await asyncio.sleep(0.8)

    async def size(self, width, height):
        await self.send("Emulation.setDeviceMetricsOverride", width=width, height=height, deviceScaleFactor=1, mobile=width < 700)

    async def shot(self, path, full=True):
        r = await self.send("Page.captureScreenshot", format="png", captureBeyondViewport=full)
        open(path, "wb").write(base64.b64decode(r["data"]))

    async def upload(self, path):
        doc = await self.send("DOM.getDocument")
        node = await self.send("DOM.querySelector", nodeId=doc["root"]["nodeId"], selector="input[type=file]")
        await self.send("DOM.setFileInputFiles", files=[path], nodeId=node["nodeId"])


class Browser:
    async def __aenter__(self):
        self.dir = tempfile.mkdtemp()
        self.proc = subprocess.Popen([CHROME, "--headless=new", "--disable-gpu", "--remote-debugging-port=9333",
                                      f"--user-data-dir={self.dir}", "about:blank"],
                                     stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        for _ in range(100):
            try:
                urllib.request.urlopen("http://127.0.0.1:9333/json/version", timeout=1)
                return self
            except OSError:
                await asyncio.sleep(0.2)
        raise RuntimeError("Chrome did not start")

    async def tab(self, name, width=1280, height=900):
        req = urllib.request.Request("http://127.0.0.1:9333/json/new?about:blank", method="PUT")
        info = json.load(urllib.request.urlopen(req))
        ws = await websockets.connect(info["webSocketDebuggerUrl"], max_size=None)
        t = Tab(ws, name)
        for domain in ("Page", "Runtime", "Log", "DOM"):
            await t.send(domain + ".enable")
        await t.send("Emulation.setFocusEmulationEnabled", enabled=True)  # else no focus events
        await t.size(width, height)
        return t

    async def __aexit__(self, *exc):
        self.proc.terminate()
        self.proc.wait()
        shutil.rmtree(self.dir, ignore_errors=True)

state = lambda: json.load(urllib.request.urlopen(URL + "/api/state"))
step = lambda text: print("ok  ", text, flush=True)
simulate = lambda: subprocess.run(
    [sys.executable, str(ROOT / "scripts" / "simulate_gateways.py"), "--url", URL, "--once"],
    check=True, capture_output=True)


ACCESS = """(() => {
  const out = [];
  for (const e of document.querySelectorAll('body *')) {
    const style = getComputedStyle(e);
    if (/(auto|scroll)/.test(style.overflowX) && e.scrollWidth > e.clientWidth + 1) out.push('sideways scroll in ' + e.tagName + '.' + e.className);
  }
  for (const e of document.querySelectorAll('input,select,button,summary,nav a')) {
    const box = e.getBoundingClientRect();
    if (!box.width || e.closest('.visually-hidden') || e.classList.contains('visually-hidden')) continue;
    const name = e.getAttribute('aria-label') || e.labels?.[0]?.textContent || e.textContent || e.placeholder;
    if (!name || !name.trim()) out.push('unnamed ' + e.tagName);
    if (box.height < 44) out.push('small ' + e.tagName + ' ' + Math.round(box.height) + 'px ' + (name || '').trim().slice(0, 20));
  }
  const lum = c => { const [r, g, b] = c.match(/[\\d.]+/g).slice(0, 3).map(v => { v /= 255; return v <= .03928 ? v / 12.92 : ((v + .055) / 1.055) ** 2.4; }); return .2126 * r + .7152 * g + .0722 * b; };
  const back = e => { for (; e; e = e.parentElement) { const c = getComputedStyle(e).backgroundColor; if (c !== 'rgba(0, 0, 0, 0)') return c; } return 'rgb(255,255,255)'; };
  for (const e of document.querySelectorAll('body *')) {
    if (e.disabled || !e.getBoundingClientRect().width || e.closest('.visually-hidden,.skip,option')) continue;
    if (![...e.childNodes].some(n => n.nodeType === 3 && n.textContent.trim())) continue;
    const [a, b] = [lum(getComputedStyle(e).color), lum(back(e))].sort((x, y) => y - x);
    if ((a + .05) / (b + .05) < 4.5) out.push('low contrast: ' + e.textContent.trim().slice(0, 20));
  }
  return [...new Set(out)].slice(0, 8).join('; ');
})()"""


async def journey():
    urllib.request.urlopen(urllib.request.Request(URL + "/api/demo/reset", method="POST"))
    async with Browser() as b:
        nurse = await b.tab("nurse", 390, 844)
        await nurse.go(URL + "/scan")
        await nurse.js("localStorage.setItem('who','Demo'); localStorage.setItem('network','Wi-Fi')")
        runner = await b.tab("runner", 390, 844)
        await runner.go(URL + "/runner")
        await runner.see("1 delivery task(s)")
        await runner.see("stalled")
        await nurse.go(URL + "/scan")
        await nurse.see("Photograph the drawer")
        await nurse.upload(f"{ROOT}/data/demo/sample1-full-drawer.jpg")
        await nurse.see("Saved automatically")
        step("clean drawer saved itself after agreeing with MOR")
        await nurse.go(URL + "/scan")
        await nurse.upload(f"{ROOT}/data/demo/sample2-problem-drawer.jpg")
        await nurse.see("Review before saving")
        await nurse.click("Confirm and save")
        await nurse.see("Pharmacy stock reserved")
        step("problem drawer held for a person, then saved; agent reserved pharmacy stock")
        pharmacy = await b.tab("pharmacy")
        await pharmacy.go(URL + "/pharmacy")
        await pharmacy.see("reserved by agent")
        await runner.see("ready to collect")
        await runner.see("Transfer alert")
        await runner.see("urgent")
        step("runner alerted: urgent task ready to collect")
        await runner.shot(f"{SHOTS}/runner-ready.png")
        await runner.click("Collected, on my way")
        await runner.see("photograph drawer 1")
        assert any(t["status"] == "in_transit" and t["id"] == 2 for t in state()["transfers"])
        step("runner collected: delivery in transit, arrival still needs a photo")
        dash = await b.tab("dashboard")
        await dash.go(URL + "/dashboard")
        await dash.see("No gateway reports yet")
        simulate()
        await dash.see("5 of 5 reported", 20)
        await dash.see("Corridor A", 20)
        step("simulator round 1: dashboard updates by itself, 5 of 5 reporting")
        simulate()
        await runner.see("Last heard in Corridor")
        step("runner sees where the delivery was last heard")
        await dash.shot(f"{SHOTS}/dashboard-desktop.png")
        await runner.shot(f"{SHOTS}/runner-moving.png")
        before = state()["batches"]
        simulate(); simulate()
        assert state()["batches"] == before
        step("further reports changed no stock")
        await nurse.go(URL + "/scan")
        await nurse.upload(f"{ROOT}/data/demo/sample3-after-delivery.jpg")
        await nurse.see("Arrival confirmed for transfer #2")
        await runner.wait("!document.body.innerText.includes('#2 ')", "task to clear")
        step("photo confirms arrival; the runner task clears")
        await nurse.click("Sign off as ready")
        await nurse.see("Signed off")
        assert state()["trolleys"]["ED"]["state"] == "ready"
        step("ED trolley signed off as ready")
        await nurse.go(URL + "/find?q=atropine")
        await nurse.wait("[...document.querySelectorAll('button.trace')].some(b => b.closest('tr').innerText.includes('PH333'))", "PH333 trace button", 15)
        await nurse.js("[...document.querySelectorAll('button.trace')].find(b => b.closest('tr').innerText.includes('PH333')).click()")
        await nurse.see("Movement history")
        await nurse.see("Arrived")
        step("lot trace shows picked, sent, arrived")
        options = "[...document.querySelectorAll('#item-list li[role=option]')]"
        box = "document.querySelector('header input[name=q]')"
        for width in (390, 1280):
            await nurse.size(width, 844)
            await nurse.go(URL + "/dashboard")
            await nurse.js(f"{box}.focus()")
            await nurse.wait(f"{options}.length === 8", "all eight items listed", 10)
            assert await nurse.js("(r => r.left >= 0 && r.right <= innerWidth)(document.getElementById('item-list').getBoundingClientRect())"), "list off screen"
            await nurse.shot(f"{SHOTS}/search-{width}.png", full=False)
        await nurse.js(f"{box}.value = 'atr'; {box}.dispatchEvent(new Event('input'))")
        await nurse.wait(f"{options}.length === 1", "list narrowed to one", 10)
        await nurse.js(f"{box}.dispatchEvent(new KeyboardEvent('keydown', {{key: 'ArrowDown'}}))")
        await nurse.js(f"{box}.dispatchEvent(new KeyboardEvent('keydown', {{key: 'Enter'}}))")
        await nurse.wait("location.search === '?item=atropine'", "atropine page", 10)
        await nurse.wait("[...document.querySelectorAll('#content h2')].map(h => h.textContent).join() === 'Atropine 0.6 mg/mL'", "only atropine shown", 10)
        step("search box lists all items; choosing one shows that item only")
        for name, path in (("scan", "/scan"), ("dashboard", "/dashboard"), ("pharmacy", "/pharmacy"),
                           ("runner", "/runner"), ("find", "/find?q=atropine"), ("metrics", "/metrics")):
            for width, height in ((320, 700), (390, 844), (1280, 900)):
                await nurse.size(width, height)
                await nurse.go(URL + path)
                await asyncio.sleep(0.8)
                # An emulated phone widens itself to fit: compare with the width asked for.
                wide = await nurse.js("document.documentElement.scrollWidth") - width
                # No sideways scroll anywhere, and every control has a name and a usable size.
                bad = await nurse.js(ACCESS)
                if bad:
                    problems.append((name, f"width {width}: {bad}"))
                stray = await nurse.js("/(^|\\n)\\s*(null|undefined|NaN|\\[object [^\\]]*\\])\\s*($|\\n)/.test(document.body.innerText)")
                if wide > 1 or stray:
                    problems.append((name, f"width {width}: overflow {wide}px, stray text {stray}"))
                await nurse.shot(f"{SHOTS}/{name}-{width}.png")
        step("all six pages at 320, 390 and 1280 px: no sideways scroll, controls named and large enough")
    print("browser problems:", problems or "none")
    return not problems


def main() -> int:
    SHOTS.mkdir(parents=True, exist_ok=True)
    subprocess.run([sys.executable, str(ROOT / "scripts" / "make_demo_samples.py")], check=True)
    with socket.socket() as probe:
        if probe.connect_ex(("127.0.0.1", PORT)) == 0:  # an old server would be tested instead
            sys.exit(f"port {PORT} is in use: stop whatever is on it first")
    with tempfile.TemporaryDirectory() as scratch:
        server = subprocess.Popen(
            [sys.executable, "-m", "uvicorn", "app.main:app", "--port", str(PORT)], cwd=ROOT,
            env={**os.environ, "TROLI_DB": f"{scratch}/e2e.db", "TROLI_RECORD_METRICS": "1"},
            stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        try:
            for _ in range(100):
                try:
                    urllib.request.urlopen(URL + "/api/ping", timeout=1)
                    break
                except OSError:
                    if server.poll() is not None:
                        raise RuntimeError("the server did not start")
                    asyncio.run(asyncio.sleep(0.2))
            return 0 if asyncio.run(journey()) else 1
        finally:
            server.terminate()
            server.wait()


if __name__ == "__main__":
    sys.exit(main())
