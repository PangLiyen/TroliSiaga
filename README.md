# TroliSiaga

Track emergency-trolley medicines across a hospital building, so every trolley is ready.
AI NXT 2026, Track 03.

**Prototype using prop labels. Not a clinical system.** No real drugs, no patient data.
Items and rates in `config.yaml` are illustrative defaults, not a clinical checklist or validated facts.

## Run

```sh
uv sync
uv run uvicorn app.main:app --reload
curl -X POST http://127.0.0.1:8000/api/demo/reset   # seed the simulated starting scene
```

Then open http://127.0.0.1:8000. API docs are at `/docs`.

## Demo

1. `uv run python scripts/make_labels.py`, then print `data/prop-labels.pdf` (pages 1-2: ED drawers; page 3: spares).
2. Reset the demo from the dashboard. Open **Scan** on a phone and photograph a whole drawer with its marker.

A phone needs to reach the server: run with `--host 0.0.0.0` on a trusted network and open `http://<computer-ip>:8000`.
There are no logins, so anyone who can reach the server can change or reset the data.

## Test

```sh
uv run pytest
```

## Progress

Full specification: [docs/build-spec.md](docs/build-spec.md). Task list: [docs/CHECKLIST.md](docs/CHECKLIST.md).

| # | Milestone | State |
|---|---|---|
| 1 | Batches, event log, transfers, seed data | Done |
| 2 | Forecast, status, replenishment, redistribution | Done |
| 3 | Matching, date parsing, OCR, location marker | Done on generated sheets; real photos not yet measured |
| 4 | Scan, dashboard, pharmacy and find pages | Done; loop checked in desktop Chrome with generated images |
| 5 | Printable prop labels | Labels ready; real phone photos not yet tried |
| 6 | Hosted with HTTPS, metrics | Not started |

Reading accuracy and timings: **not yet measured**.
