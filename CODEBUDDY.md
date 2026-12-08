# TroliSiaga: brief for CodeBuddy

Prototype that tracks emergency-trolley medicines across one hospital building. AI NXT 2026, Track 03.
**Deadline: Thu 10 Dec 2026, 12:00 MYT.** Aim to finish by 10:00.

Read first: [docs/build-spec.md](docs/build-spec.md) (what to build),
[docs/CHECKLIST.md](docs/CHECKLIST.md) (state and known issues), [docs/DEPLOY.md](docs/DEPLOY.md).

## Where it stands (Tue 8 Dec)

Milestones 1-4 are built and 99 tests pass. Reading printed labels is untested, the container has
never been built, the app is not hosted and no timings are measured.

## Commands

```sh
uv sync
uv run pytest
uv run uvicorn app.main:app --reload
curl -X POST http://127.0.0.1:8000/api/demo/reset
```

Stack: Python 3.12, FastAPI, SQLite, RapidOCR, OpenCV, plain HTML and JavaScript, one server process.
Server code is in `app/`, pages in `app/static/`, settings in `config.yaml`, tests in `tests/`.

## Rules

- Follow section 0 of the build spec. Build only what it lists.
- Prop labels only. No real drugs, no patient data. It is not a clinical system.
- What was not read or scanned is "not verified". The app never declares a trolley ready by itself.
- Never invent accuracy, speed or benefit figures. Show "not yet measured".
- Do not loosen the name or strength matching rules (section 9). A wrong match is worse than unread.
- No restyling or redesign until the app is hosted.
- Do not add the chat bubble back: no API key is available on the current plan.
- Keep keys and `.env` out of Git.
- Ask before creating any paid service. `render.yaml` names the `standard` plan.

## Tasks, in order

Do one at a time. Run `uv run pytest` after each and commit when it passes.

### 1. Build the container
Build the `Dockerfile` and run it. Fix what fails.
**Done when:** the container serves `/dashboard`, **Reset demo** works, and a sheet from
`scripts/make_labels.py` is read on the scan page. If Docker is not available, say so and go to task 2.

### 2. Host it
Follow [docs/DEPLOY.md](docs/DEPLOY.md): HTTPS on the host itself (no tunnel), one instance,
WebSockets, at least 1 GB memory, `TROLI_RECORD_METRICS=1`. The account and payment need a person.
**Done when:** a phone opens the HTTPS address, takes a drawer photo and sees the result.

### 3. Fix known bugs
Write a failing test for each first.

| Bug | Done when |
|---|---|
| "Used 1" tapped between a photo and its confirmation is undone by the confirmation | The use still counts after confirming |
| A drawer confirmed empty can leave its location showing "never verified" | It shows when it was verified |
| The server accepts a name made only of spaces | The request is rejected |
| A page refreshing during "Reset demo" can get a server error (rare) | Requests during a reset do not fail |

Leave "a transfer request cannot be cancelled" alone unless the owner asks: the spec has no such state.

### 4. Record real results (needs a person with a printer and phones)
- Print the labels and photograph them, then run `scripts/evaluate.py` as the README describes.
- Collect timings on 5G, 4G and Wi-Fi, then save `/api/metrics`: a restart loses them.

**Done when:** `docs/reading-results.json` and the saved timings are committed.

### 5. Finish
- Rehearse the seven demo steps (spec section 13) on the hosted app.
- Update the README with setup, honest limits and roadmap (edge, slicing, RedCap).
- Update the checklist to match what was really done.

**If time runs short:** tasks 2 and 4 matter more than task 3.
