# TroliSiaga: build specification

Track emergency-trolley medicines across a hospital building, so every trolley is ready.
AI NXT 2026, Track 03. Deadline **Thu 10 Dec 2026, 12:00 MYT**.

## 0. Instructions to the coding agent

- Build in the order of section 12. Keep the app runnable and run each acceptance check before moving on.
- This is a prototype using **prop labels**. It is not a clinical system. No real drugs, no patient data.
- The app **assists** staff. It never declares a trolley ready by itself.
- What was not read or not scanned is "not verified". Never assume it is present, and never call it lost.
- Never invent accuracy, speed or benefit figures. Show "not yet measured".
- Build only what is listed. No logins, native app, video streaming, RFID or stored photos.
- Rates, thresholds, items and locations live in `config.yaml`. Values here are starting defaults, not validated facts.

## 1. The goal this must meet

| Requirement | Met by | Section |
|---|---|---|
| A selected category of goods | Emergency (resuscitation) trolley medicines | 2 |
| A defined building or site | One hospital building: pharmacy plus three wards | 2 |
| Location | Which drawer, trolley or store holds each batch, and when last verified | 4 |
| Movement | A log of every transfer, with stalled transfers flagged | 5 |
| Usage | Consumption per ward and item | 5 |
| Locate items efficiently | Search that returns the nearest usable stock | 6 |
| Anticipate shortages | Forecast per location before stock drops below the required level | 7 |
| Replenishment and redistribution | Tasks to pharmacy, and safe ward-to-ward moves | 8 |

## 2. Scope and users

**Locations:** `PHARM` (pharmacy store), `ED`, `WARD5A`, `ICU` (one trolley each, two drawers), and `TRANSIT`.

**Items:** about 8 in `config.yaml`, each with name, strength, required quantity per trolley. They are illustrative, **not a clinical checklist**.

| User | Needs to |
|---|---|
| Ward nurse | Check a trolley by photo, record use, find an item fast, sign off |
| Pharmacy staff | See what to pick, send it, know it arrived |
| Coordinator | See the whole building: readiness, shortages, stalled transfers, expiry |

## 3. Core loop

Photo of drawer → AI reads labels → stock and location updated → shortage or expiry found or forecast → pharmacy task or ward-to-ward move → item in transit → destination photo confirms arrival → nurse signs off.

## 4. Location tracking

- Each drawer and the pharmacy shelf carries a printed location marker (OpenCV ArUco, `DICT_4X4_50`). A photo containing the marker sets the location automatically; without one, the user chooses it.
- Stock is tracked per **batch**: item, lot number, expiry date, quantity, location, `last_verified`.
- A scan **replaces** what is recorded for that drawer only after the user confirms the result.
- Every location shows how old its information is. Older than 12 hours: "stale".
- Individual ampoules inside a box are not tracked. One label = one unit. State this limit in the UI.

## 5. Movement and usage

Append-only event log: `ts, type, item, lot, expiry, qty, from, to, who, reason`.

Types: `received, picked, dispatched, arrived, used, removed_expired, corrected, planned_transfer`.

- **Transfer states:** `requested → picked → in_transit → arrived`.
- **Stalled:** `in_transit` longer than `2 × walk_minutes + 5`. Alert the coordinator with origin, destination and time sent.
- **Arrival** is confirmed only by a scan at the destination, matching item and lot.
- **Usage** is recorded two ways: a nurse taps "used 1" per item, or a "trolley used" rescan where the nurse confirms each reduction as used, moved or error.
- Planned transfers, restocks and corrections **do not** count as usage.

## 6. Finding items

Search box on every page: item name (typo tolerant, but look-alike names are listed separately, never merged).

Results show location, drawer, quantity, expiry, `last_verified` and walking minutes from the user's location. Order: in date and verified first, then nearest, then earliest expiry. Expired stock appears flagged and is never suggested.

## 7. Anticipating shortages

Per item and location:

1. Prior use rate `r0` (units per day) from `config.yaml`.
2. Update with the log: `r = (r0 × 14 + used_in_window) / (14 + window_days)`, window up to 30 days.
3. Usable stock = in-date, verified units. Subtract units expiring within the horizon.
4. For a trolley: chance of dropping below the required quantity before the next resupply (default 24 h): `P(Poisson(r × horizon) > usable - required)`. Already below: 1.0.
5. For the pharmacy: days of cover = usable ÷ total building rate. Warn below 7 days.
6. Alert at 0.30 or higher. Every alert states stock, rate, probability and whether the rate is mostly assumption or logged data.

`demo_speed` may compress time for the demo and must then be shown on screen.

## 8. Replenishment and redistribution

1. A shortage or forecast alert creates one transfer request per destination, listing items and quantities.
2. Source is pharmacy first. If pharmacy cannot cover it, propose a ward holding **more than its required quantity**, whose own shortage chance after giving stays below 0.30. No safe source: escalate.
3. Expiry first: pharmacy picks the earliest expiry that is still more than 30 days away.
4. Redistribution to cut waste: for a batch expiring within 90 days, compare `1 - exp(-r × days_left)` between wards. Suggest a move when another ward's chance is at least 0.2 higher and the holder gets a replacement. Never automatic.
5. A person approves every transfer.

### Status

| Item | Meaning | Colour |
|---|---|---|
| `expired` | Past its date | Red |
| `short` | Below required | Red |
| `at_risk` | Forecast alert | Amber |
| `unverified` | Date or name not confirmed | Amber |
| `expiring` | Within 30 days | Amber |
| `ok` | None of the above | Green |

Trolley: `not checked`, `not ready` (any red), `needs review` (any amber except `at_risk`), `awaiting sign-off`, `ready` (signed by a named nurse). Any use, scan or removal cancels the sign-off.

## 9. Role of AI

| ID | Component | Does | Decision it changes | Fallback |
|---|---|---|---|---|
| AI-1 | Label reading: deep-learning OCR (RapidOCR, on the server, no API key) | Reads name, strength, lot and expiry | What is recorded as present at that location | Nurse enters by hand |
| AI-2 | Shortage and expiry forecast | Estimates risk from the usage log | When to restock and where to move stock | Configured rates |

Matching, date parsing, status and routing are ordinary code. Do not call them AI. AI-2 is a statistical forecast; describe it as such.

**Matching rules (safety critical):**

- Names look alike (adrenaline, adenosine, atropine, amiodarone). Accept only at similarity 0.85 or higher **and** 0.08 clear of the next best. Otherwise unread.
- A strength that contradicts the checklist is not a match.
- Attach each lot and expiry to the nearest name above it.
- Dates: `2027-03-31`, `31/03/2027`, `03/2027`, `MAR 2027`. Month only means the month's last day.
- Within one photo, one name read is one unit.

`scripts/evaluate.py` runs on real photos not used in development and reports items correct, wrong and unread. A **wrong** match is far worse than unread: report it separately.

## 10. Role of 5G

| ID | Function | Proof |
|---|---|---|
| 5G-1 | Drawer photos uploaded from any ward | Round-trip time and photo size per network label |
| 5G-2 | Pharmacy and porters get transfers and stalled alerts while moving | Alert delivery time |
| 5G-3 | One live view of stock across the building | Age of information per location |

Honest limit: good ward Wi-Fi could also do this. The 5G argument is a single connection that does not depend on each area's Wi-Fi or new cabling. A web page cannot detect 5G, so the tester picks the label. Take timings on a hosted HTTPS server, not through a tunnel. Edge computing, network slicing and RedCap are roadmap only.

## 11. Technical design

Python 3.12, FastAPI, SQLite, RapidOCR, OpenCV, plain HTML and JavaScript. One server process.

Tables: `batches`, `events`, `transfers`, `checks`, `metrics`.

| Page | Shows |
|---|---|
| `/scan` | Choose or detect location, take photos, review, record use, sign off |
| `/dashboard` | Building view, shortage risk, stalled transfers, expiry moves |
| `/pharmacy` | Transfer queue |
| `/find` | Search |
| `/metrics` | Measured timings and reading accuracy |

| Endpoint | Purpose |
|---|---|
| `POST /api/checks` | Start a check at a location |
| `POST /api/checks/{id}/photos` | Read one photo |
| `POST /api/checks/{id}/confirm` | Apply the reviewed result |
| `POST /api/usage` | Record use |
| `POST /api/transfers`, `POST /api/transfers/{id}/status` | Move stock |
| `POST /api/trolleys/{id}/signoff` | Sign off |
| `GET /api/find?q=` | Locate stock |
| `GET /api/state`, `GET /api/metrics`, `WS /ws` | Live data |
| `POST /api/demo/reset` | Seed the starting scene |

Photos use a file input with `capture="environment"` and are discarded after reading.

Seed data (other wards, past usage) is labelled **"simulated"** wherever it appears.

## 12. Milestones

| # | Build | Accept when |
|---|---|---|
| 1 | Batches, event log, transfers, seed data | Tests: stock follows movements; planned moves are not usage; stalled is flagged |
| 2 | Forecast, status, replenishment, redistribution | Tests: unsafe donor refused; expired never suggested; sign-off cancels on use |
| 3 | Matching, date parsing, OCR, location marker | Reads a generated label sheet; look-alike and wrong-strength tests pass |
| 4 | Scan, dashboard, pharmacy and find pages | Full loop works in a browser |
| 5 | Printable prop labels, including one expired | Real phone photos read; results recorded |
| 6 | Hosted with HTTPS, metrics | Timings collected per network label |

**If time runs short,** keep scan, location, find, forecast and one pharmacy transfer. Drop ward-to-ward expiry moves first.

## 13. Demo script

1. Building view: three trolleys and pharmacy, with ages of information.
2. A judge removes one item and swaps in an expired label. Nurse photographs the drawer.
3. Trolley turns red; pharmacy receives the exact list.
4. Search "adrenaline": nearest in-date stock, with when it was last verified.
5. Record two uses in ED: shortage risk rises before the stock runs out.
6. Pharmacy sends; the item shows in transit; a delayed one shows as stalled.
7. Destination photo confirms arrival; nurse signs off; trolley turns green.

## 14. Added on 8 December, at the owner's request

These go beyond sections 0-13 and change none of their safety rules.

- **Gateway reports:** `POST /api/gateway/reports` takes `{gateway, assets}` for trolleys and deliveries. Positions only: no stock change, no verification, no arrival. Gateways are listed in `config.yaml`; there is no hardware, and `scripts/simulate_gateways.py` marks its reports simulated.
- **Use by hour:** `used` events grouped by local hour, per ward.
- **Runner page (`/runner`):** picked and in-transit transfers, most urgent first. A pick now raises an alert.
- **Lot tracing:** `GET /api/trace`, read-only.

## 15. Added on 9 December, at the owner's request

These **change** sections 4 and 8: a person no longer confirms every scan or approves every request.

- **MOR:** reference library of items, other spellings and registered lots (`GET /api/mor`).
- **Self-saving scans:** only when every unit agrees with MOR and nothing recorded is missing (`auto_save_clean_scans`).
- **Reservation:** the agent picks system requests from the pharmacy store only (`auto_reserve_from_store`).
- **Unchanged:** a named nurse signs off; only a destination photo confirms arrival.
- **Predictive agent** (`app/predict.py`): learns use, tests itself on the last 7 days, forecasts shortage timing and reserves pharmacy stock 3 days ahead. The 24-hour alert of section 7 is unchanged.
- **Weekly trend**, and the design system in [DESIGN.md](DESIGN.md).

## Summary

**Tracks:** emergency-trolley medicines, by batch, across a pharmacy and three wards.

**Gives teams:** where each item is, how it moved, how fast it is used, what will run short, and where to get it from.

**AI** reads labels and forecasts shortages and expiry. Staff confirm every safety-relevant result.

**5G** connects drawer scans, pharmacy and porters across the building; its value is measured, not assumed.

**Not covered:** individual ampoules, items never scanned, real clinical checklists or hospital system integration.
