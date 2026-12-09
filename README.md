<div align="center">
  <picture>
    <source media="(prefers-color-scheme: dark)" srcset="docs/brand/trolisiaga-wordmark-dark.png" />
    <img src="docs/brand/trolisiaga-wordmark-light.png" alt="TroliSiaga" width="520" />
  </picture>
  <h1>TroliSiaga</h1>
  <p><strong>Every emergency trolley ready, and proof of when it was last checked</strong></p>
  <p>
    <a href="https://trolisiaga.vercel.app"><img src="https://img.shields.io/badge/Live-trolisiaga.vercel.app-0B6E6B?style=flat-square" alt="Live: trolisiaga.vercel.app" /></a>
    <img src="https://img.shields.io/badge/Event-AI_NXT_2026_Track_03-6741D9?style=flat-square" alt="Event: AI NXT 2026, Track 03" />
    <img src="https://img.shields.io/badge/Python-3.12-3776AB?style=flat-square" alt="Python 3.12" />
    <img src="https://img.shields.io/badge/Server-FastAPI-009688?style=flat-square" alt="Server: FastAPI" />
    <img src="https://img.shields.io/badge/Label_reading-RapidOCR-111111?style=flat-square" alt="Label reading: RapidOCR" />
    <a href="LICENSE"><img src="https://img.shields.io/badge/License-MIT-green?style=flat-square" alt="License: MIT" /></a>
  </p>
  <p>Staff photograph a trolley drawer. TroliSiaga reads the labels, tracks each batch across the building, and warns before stock runs short.</p>
  <p>
    <a href="#architecture--workflow">Architecture</a> &middot;
    <a href="#live-deployment">Live deployment</a> &middot;
    <a href="#quick-start">Run it</a> &middot;
    <a href="docs/build-spec.md">Specification</a> &middot;
    <a href="docs/AI_TOOLS.md">AI tools</a>
  </p>
  <p><sub>Prototype using prop labels. Not a clinical system. No real drugs, no patient data. Seeded demo data is labelled "simulated".</sub></p>
</div>

---

## Overview

An emergency trolley is only useful if what should be in it is there and in date. Teams also need to know where spare stock is, what moved, and what will run out.

TroliSiaga tracks emergency-trolley medicines by batch (item, lot, expiry) across one hospital building: a pharmacy and three wards. It holds to one rule:

```text
What was not read or scanned is "not verified". It is never assumed present, and never called lost.
```

The app assists staff. It never declares a trolley ready by itself: a named nurse signs off.

It warns before a trolley drops below its required level. For example, adrenaline in the Emergency Department, with 5 required, an assumed use of 1 unit a day and resupply within 24 hours:

| Units in the trolley | Chance of dropping below 5 | Alert (30% or higher) |
| ---: | ---: | :---: |
| 7 | 8% | No |
| 6 | 26% | No |
| 5 | 63% | **Yes** |
| 4 | already below | **Yes** |

These come from the forecast formula and an assumed rate in `config.yaml`, not from hospital data.

---

## Architecture & workflow

```mermaid
flowchart LR
  subgraph Phones_and_screens[Phones and screens]
    scan[Scan]
    pharmacy[Pharmacy]
    dashboard[Dashboard]
    find[Find]
    runner[Runner]
  end
  gateways[Indoor gateways: simulated]
  subgraph Server[One FastAPI server]
    reading[OCR and marker detection]
    matching[Strict label matching]
    rules[Stock, status and transfers]
    forecast[Shortage and expiry forecast]
  end
  db[(SQLite: batches and event log)]
  scan -- drawer photo --> reading --> matching --> rules
  pharmacy -- send --> rules
  rules <--> db
  forecast --> rules
  rules -- live updates --> dashboard
  rules -- requests and alerts --> pharmacy
  find -- search --> rules
  rules -- delivery tasks --> runner
  gateways -- positions only --> rules
```

1. **Photograph:** a nurse photographs a drawer. A printed marker identifies which one.
2. **Read:** OCR on the server reads name, strength, lot and expiry. The photo is discarded.
3. **Cross-check:** the agent compares each unit with MOR, the reference library: name, strength, lot and expiry. If everything agrees and nothing recorded is missing, the scan saves itself. Otherwise it stops, says why, and a nurse reviews.
4. **Assess:** each item is marked expired, short, at risk, unverified, expiring or OK.
5. **Request and reserve:** a shortage creates a request. The agent reserves pharmacy stock for it, earliest acceptable expiry first. Taking stock from another ward still needs a person; with no safe source, it is escalated.
6. **Move:** a runner's phone shows what to collect, from where and where to take it. A transfer that takes too long is flagged as stalled.
7. **Arrive:** only a photo at the destination, matching item and lot, confirms arrival.
8. **Sign off:** a named nurse signs off. Any use, scan or removal cancels it.

Gateway reports show where each trolley and delivery was last heard. They never change stock or confirm an arrival. The dashboard also charts units used per item (split by ward) and, one ward at a time, use by hour of day.

The search box on every page lists all items with their usable units. Choosing one shows that item alone; a misspelt name is still searched, with look-alikes listed separately.

At any point, **Trace this lot** on the Find page shows one batch's logged history (received, moved, used, removed as expired) and where it is recorded now. It only reads the log and changes nothing.

### Sequence diagram

```mermaid
sequenceDiagram
  actor Nurse
  participant App as TroliSiaga
  actor Pharmacy
  actor Runner
  Nurse->>App: Photo of a drawer
  App->>App: Cross-check with MOR
  App-->>Nurse: Saved, or what needs checking
  Nurse->>App: Confirm exceptions only
  App->>App: Reserve pharmacy stock
  App->>Pharmacy: Put these lots out
  App->>Runner: Delivery ready to collect
  Runner->>App: Collected, on my way
  App-->>Nurse: Shown as in transit
  Nurse->>App: Photo at the destination
  App->>App: Match item and lot, mark arrived
  Nurse->>App: Sign off as ready
```

---

## Core stack

| | Part | What TroliSiaga uses it for |
| :---: | --- | --- |
| <img src="https://img.shields.io/badge/Python-3776AB?style=flat-square&logo=python&logoColor=white" alt="" /> | **Python 3.12**, managed with uv | The server, forecast and scripts |
| <img src="https://img.shields.io/badge/FastAPI-009688?style=flat-square&logo=fastapi&logoColor=white" alt="" /> | **FastAPI and WebSockets** | The API, the pages and live updates |
| <img src="https://img.shields.io/badge/RapidOCR-005CED?style=flat-square&logo=onnx&logoColor=white" alt="" /> | **RapidOCR** (ONNX Runtime) | Deep-learning label reading, on the server, with no API key |
| <img src="https://img.shields.io/badge/OpenCV-5C3EE8?style=flat-square&logo=opencv&logoColor=white" alt="" /> | **OpenCV ArUco** | The printed marker that identifies each drawer |
| <img src="https://img.shields.io/badge/Poisson-6741D9?style=flat-square" alt="" /> | **Predictive agent** | Learns use rates from the log, tests itself, forecasts shortages and restocks ahead |
| <img src="https://img.shields.io/badge/SQLite-003B57?style=flat-square&logo=sqlite&logoColor=white" alt="" /> | **SQLite** | Batches, transfers, checks, timings and an append-only event log |
| <img src="https://img.shields.io/badge/JavaScript-F7DF1E?style=flat-square&logo=javascript&logoColor=black" alt="" /> | **Plain HTML and JavaScript** | Six pages, with no native app to install |
| <img src="https://img.shields.io/badge/Docker-2496ED?style=flat-square&logo=docker&logoColor=white" alt="" /> <img src="https://img.shields.io/badge/Vercel-000000?style=flat-square&logo=vercel&logoColor=white" alt="" /> | **Docker and Vercel** | The hosted container |
| <img src="https://img.shields.io/badge/pytest-0A9EDC?style=flat-square&logo=pytest&logoColor=white" alt="" /> <img src="https://img.shields.io/badge/Actions-2088FF?style=flat-square&logo=githubactions&logoColor=white" alt="" /> | **pytest and GitHub Actions** | Automated tests |

The agent, name matching, date parsing, status and routing are ordinary rules, not AI. The agent never signs off a trolley or confirms an arrival without a photo. It can be switched off in `config.yaml`.

### The predictive agent

| Step | What it does |
| --- | --- |
| **Learn** | Each trolley's use of each item from the log, starting from an assumed rate, and the busy hours of each ward |
| **Check** | Hides the last 7 days, predicts them, keeps the better learning model, and shows how a fixed assumed rate would have done |
| **Predict** | When each trolley is likely to drop below its requirement in the next 30 days |
| **Act** | Reserves pharmacy stock 3 days ahead: for an item as soon as it is used, or for the whole plan with one tap on the dashboard |

It is Bayesian statistical learning (Gamma-Poisson), not a language model or neural network. On the seeded demo history, which was generated from the assumed rates, a fixed rate predicts about as well or slightly better. Its value on real use data is not yet measured. Pages follow the [design system](docs/DESIGN.md): no horizontal scrolling, large targets, and WCAG 2.2 AA as the target (not audited).

### Role of 5G

| Use | What is measured |
| --- | --- |
| Drawer photos uploaded from any ward | Round-trip time and photo size |
| Requests and stalled alerts reaching staff on the move | Alert delivery time |
| One live view of stock across the building | Age of information per location |

Good ward Wi-Fi could also do this. The case for 5G is one connection that does not depend on each area's Wi-Fi or on new cabling. A web page cannot detect 5G, so the tester picks the network.

---

## Live deployment

**<https://trolisiaga.vercel.app>** (Vercel container runtime, Singapore)

| Page | Used for |
| --- | --- |
| [`/dashboard`](https://trolisiaga.vercel.app/dashboard) | Building view, predictive agent, stalled transfers, positions, usage charts, expiry moves |
| [`/scan`](https://trolisiaga.vercel.app/scan) | Photograph a drawer, review, record use, sign off |
| [`/pharmacy`](https://trolisiaga.vercel.app/pharmacy) | Transfer queue |
| [`/runner`](https://trolisiaga.vercel.app/runner) | Delivery tasks for whoever carries them |
| [`/find`](https://trolisiaga.vercel.app/find) | Nearest usable stock for the item chosen in the search box, and the history of one lot |
| [`/metrics`](https://trolisiaga.vercel.app/metrics) | Measured timings and reading accuracy |

> [!WARNING]
> This hosting is not reliable for a shared demo. It can run several copies of the app, each with its own data, so changes and timings can disappear and two devices may disagree. There are no logins: anyone with the link can change or reset the data.

A push to `main` rebuilds the live site, which resets its demo data and timings. Other hosting options are in [docs/DEPLOY.md](docs/DEPLOY.md).

---

## Status

| Part | State |
| --- | --- |
| Stock by batch, movement log, transfers | **Works** |
| Forecast, status, replenishment, expiry moves | **Works** |
| Lot tracing | **Works**. No recall or quarantine action |
| Runner tasks and usage charts | **Works** |
| Gateway reporting | **Simulated**: the intake works, there is no gateway hardware |
| Label reading and drawer markers | **Works** on generated sheets |
| All six pages | **Works**, checked in headless Chrome at 320, 390 and 1280 px |
| Hosted with HTTPS | **Live**, with the limits above |
| Reading accuracy on printed labels | Not yet measured |
| Network timings on 5G, 4G and Wi-Fi | Not yet measured |
| Live camera and phone layout on a real phone | Pending test |

## Repository structure

| Path | Purpose |
| --- | --- |
| `app/` | Server: stock, transfers, forecast, replenishment, label reading, lot tracing, positions |
| `app/static/` | The six pages |
| `config.yaml` | Items, locations, walking times and thresholds |
| `scripts/` | Prop labels, demo samples, gateway simulator, reading accuracy and browser checks |
| `tests/` | Automated tests |
| `docs/` | Specification, checklist, hosting, 5G and AI tool notes, logo and evidence |
| `Makefile`, `.github/` | Command shortcuts and the test workflow |
| `Dockerfile`, `fly.toml`, `render.yaml`, `vercel.json` | Deployment |

## Quick start

You need **Python 3.12** and [**uv**](https://docs.astral.sh/uv/). `make e2e` also needs Chrome or Chromium.

```sh
make setup
make dev      # http://127.0.0.1:8000
make reset    # in a second terminal: seed the simulated starting scene
```

`make` lists every command. Without `make`, each is a one-line `uv` or `curl` command in the [Makefile](Makefile). API docs are at `/docs`.

Try the demo without a printer:

1. `make samples`, and `make simulate` in another terminal to see trolleys and deliveries move.
2. Reset the demo. On **Scan**, upload `sample1` from `data/demo/`: it saves itself. Upload `sample2`: the agent stops and says why; tap **Confirm and save**.
3. Pharmacy stock is now reserved. On **Runner**, tap **Collected, on my way**.
4. Upload `sample3`: it saves itself and records the arrival. Sign off.

Try a scan with prop labels:

1. `uv run python scripts/make_labels.py`, then print `data/prop-labels.pdf` (pages 1-2: Emergency Department drawers; page 3: spares).
2. Reset the demo from the dashboard. Open **Scan** and photograph a whole drawer with its marker.

To use a phone against your own computer, run `uv run uvicorn app.main:app --host 0.0.0.0` on a trusted network and open `http://<computer-ip>:8000`. The live camera needs HTTPS, so use **Photo from camera app or file** there.

## Testing

```sh
make test     # automated tests, also run by GitHub on every push to main
make e2e      # the whole journey in headless Chrome, with screenshots in data/e2e/
```

Measure reading accuracy on real photos:

1. Print `data/prop-labels.pdf` once. Do not run `make_labels.py` again afterwards (the dates would change).
2. Put trial photos in `data/photos/dev`, and photos you will not tune against in `data/photos/test`. Start each file name with the page it shows: `page1-a.jpg`, `page2-dim.jpg`.
3. Try: `uv run python scripts/evaluate.py data/photos/dev --no-record`
4. Measure: `uv run python scripts/evaluate.py` (records `docs/reading-results.json`, shown on **Metrics**).

AirDropped iPhone photos are HEIC; convert with `sips -s format jpeg IN.heic --out page1-a.jpg`. The prop lot numbers mostly avoid 0 and 1, so real lot numbers may be misread more often.

## Trust assumptions and limits

- **Not clinical:** items, quantities and use rates are illustrative, not a clinical checklist or validated facts.
- **Reading:** OCR can miss or misread a label. A scan that agrees with MOR is saved without review, so a misread that happens to match a registered lot would not be caught. Accuracy on printed labels is not yet measured.
- **MOR:** prototype data built from `config.yaml` and the app's own records, not a hospital formulary or stock system.
- **Reserved stock:** the agent only records the reservation; someone still has to put the units out.
- **Counting:** one label is one unit. Individual ampoules inside a box are not tracked.
- **Unscanned items:** the app knows only what was scanned or recorded. Older than 12 hours is shown as stale.
- **Identity:** there are no logins. Names on records and sign-offs are typed, not verified.
- **Lot tracing:** it shows only logged movements of lots that were read. Seeded demo stock starts with no history. It cannot recall or quarantine a lot.
- **Transfers:** a request cannot be cancelled. If the pharmacy could not fill one and stock returns, check for a duplicate before picking.
- **Recording use:** tapping **Used 1** after photographing a drawer where the unit was already gone takes it off twice. Rescan to correct it.
- **Data:** the database is temporary on the hosted server. Photos are never stored.
- **Positions:** gateway reports are simulated, and the intake accepts them without a key. A real gateway would need one. A position says where a tag was heard, not what is inside.
- **Usage charts:** the seeded history is made up, so its patterns mean nothing.
- **Not covered:** RFID and integration with hospital systems.

## Roadmap

- **Edge computing:** read labels close to the ward.
- **Network slicing:** reserve capacity for stock alerts.
- **RedCap and indoor gateways:** lower-cost 5G devices for trolleys and porters, replacing the simulator.

None of these is built.

## Documentation

- [Build specification](docs/build-spec.md)
- [Checklist: what is done and what is left](docs/CHECKLIST.md)
- [Hosting and collecting timings](docs/DEPLOY.md)
- [5G measurements, live demo and roadmap](docs/5G.md)
- [AI tools: usage log and shift report](docs/AI_TOOLS.md)

<sub>Third-party logos belong to their owners and only show which tools TroliSiaga uses.</sub>
