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

## Chat bubble (optional)

**Ask** on every page answers questions about stock and trolleys using WorkBuddy's agent engine
(`codebuddy-agent-sdk`). Create an API key at https://www.codebuddy.ai/profile/keys, put
`CODEBUDDY_API_KEY=...` in `.env` (copy `.env.example`; `.env` is not committed), then run:

```sh
uv run --env-file .env uvicorn app.main:app --reload
```

- The agent is given no tools, so it cannot change data. Its answers can still be wrong.
- The question and stock data are sent to Tencent. Staff names are not included from the data.
- Limited to one question at a time and 60 an hour. Each question may use account credits.
- Not yet tried with a real key.

## Demo

1. `uv run python scripts/make_labels.py`, then print `data/prop-labels.pdf` (pages 1-2: ED drawers; page 3: spares).
2. Reset the demo from the dashboard. Open **Scan** on a phone and photograph a whole drawer with its marker.

A phone needs to reach the server: run with `--host 0.0.0.0` on a trusted network and open `http://<computer-ip>:8000`.
There are no logins, so anyone who can reach the server can change or reset the data.

## Measure reading accuracy

1. Print `data/prop-labels.pdf` once. Do not run `make_labels.py` again afterwards (the dates would change).
2. Put trial photos in `data/photos/dev`, and photos you will not tune against in `data/photos/test`.
   Start each file name with the page it shows: `page1-a.jpg`, `page2-dim.jpg`, `page3.jpg`.
3. Try: `uv run python scripts/evaluate.py data/photos/dev --no-record`
4. Measure: `uv run python scripts/evaluate.py` (records `docs/reading-results.json`, shown on **Metrics**).

AirDropped iPhone photos are HEIC; convert with `sips -s format jpeg IN.heic --out page1-a.jpg`.
The prop lot numbers mostly avoid 0 and 1, so real lot numbers may be misread more often.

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
| 5 | Printable prop labels | Labels and accuracy script ready; real phone photos not yet tried |
| 6 | Hosted with HTTPS, metrics | Timing capture built; not deployed ([how](docs/DEPLOY.md)) |

Reading accuracy and timings: **not yet measured**.
