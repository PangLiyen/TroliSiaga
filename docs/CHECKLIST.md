# TroliSiaga checklist

Deadline: **Thu 10 Dec 2026, 12:00 MYT**. Section numbers (§) refer to [build-spec.md](build-spec.md).
**[you]** marks work that needs a person: a printer, a phone, an account or a decision.

## Status: Tue 8 Dec, evening

- **Done:** milestones 1-4. 154 tests pass. The five known bugs are fixed and pushed.
- **Added:** lot tracing on the Find page (`GET /api/trace`), merged and deployed. It goes beyond the
  spec (§0 says build only what is listed). The panel has not been checked in a browser here.
- **Hosted:** https://trolisiaga.vercel.app. A push to `main` redeploys it and resets its data. It can run several
  copies with separate data, so it does not meet the "one instance" requirement ([DEPLOY.md](DEPLOY.md)).
  A timing seen there earlier in the day was gone by the evening.
- **Part done:** milestone 5 (labels and accuracy script ready; two iPhone photos of a screen tried,
  the full-page one read 15 of 15; no photos of printed labels, nothing recorded).
- **Part done:** milestone 6 (hosted; no timings saved).
- **Added (spec §14):** simulated gateway reports, use by hour, a Runner page, clearer phone layout,
  `make` shortcuts and a browser check (`make e2e`, passed in headless Chrome on a Mac).
  Not yet deployed, and not tried on a real phone.
- **Not tested:** the live camera, a photo and **Used 1** on a real phone against the hosted app.
- **Live timings:** the scan page times a small request (`GET /api/ping`) every 3 s and records it
  under the picked network. Change the picked network when you switch.
- The live camera goes beyond §11 (file input), which is kept as the fallback. No video leaves the device.
- **Biggest risks:** the hosting losing data during the demo, and reading is untested on paper.
- **Waiting on you:** submission format, hosting, printing and photos.

## Added Wed 9 Dec
- [x] Agent: self-saving clean scans and pharmacy reservation, checked against MOR (spec §15)
- [x] Design system, no horizontal scroll, WCAG 2.2 AA as target ([DESIGN.md](DESIGN.md))
- [x] Predictive agent: learns, self-tests, forecasts shortage timing, restocks ahead
- [ ] Measure the agent on real use data
- [ ] **[you]** Screen reader and real-phone test

## Do early [you]
- [ ] Find out what AI NXT needs submitted (repo, video, slides, live link). The spec does not say.
- [ ] Choose a host with HTTPS and enough memory for OCR, and create the account (§10)
- [ ] Check a printer and a phone are available for the label tests

## Milestone 1: stock and movement (target: Tue 8)
- [x] Tables `batches`, `events`, `transfers`, `checks`, `metrics` (§11)
- [x] Append-only event log with all eight types (§5)
- [x] Transfer states; arrival only by matching item and lot (§5)
- [x] Stalled after `2 × walk + 5` minutes (§5)
- [x] Planned moves, restocks and corrections are not usage (§5)
- [x] Seed scene, labelled simulated (§11)

## Milestone 2: forecast and decisions (target: Tue 8)
- [x] Use rate updated from the log (§7.1–2)
- [x] Usable stock and shortage probability per trolley (§7.3–4)
- [x] Pharmacy days of cover, warn below 7 (§7.5)
- [x] Alerts state stock, rate, probability and assumption or logged data (§7.6)
- [x] Item and trolley status (§8)
- [x] Sign-off by a named nurse; any use, scan or removal cancels it (§8)
- [x] Transfer requests: pharmacy first, then a safe ward, else escalate (§8.1–2)
- [x] Expiry-first picking (§8.3)
- [x] Expiry redistribution suggestions, never automatic (§8.4, first to drop)
- [x] Tests: unsafe donor refused, expired never suggested, sign-off cancels on use

## Milestone 3: reading labels (target: Tue 8)
- [x] Name matching: 0.85 or higher and 0.08 clear of the next best (§9)
- [x] Contradicting strength is not a match (§9)
- [x] Date formats; month only means last day (§9)
- [x] Lot and expiry attach to the nearest name above; one name is one unit (§9)
- [x] RapidOCR on the server, no API key; photos discarded (§9, §11)
- [x] ArUco location marker, manual choice without one (§4)
- [x] `POST /api/checks`, `/photos`, `/confirm`; confirm replaces that drawer only (§4)
- [x] Confirm also matches arrivals and cancels sign-off (§5, §8)
- [x] Rescan reductions confirmed as used, moved or error (§5)
- [x] Manual entry fallback (§9)
- [x] Tests: generated label sheet reads; look-alike and wrong strength refused

## Milestone 4: pages (target: Wed 9)
- [x] `/scan`: location, photos, review, record use, sign off
- [x] `/dashboard`: building view, risk, stalled transfers, expiry moves, escalations
- [x] `/pharmacy`: transfer queue
- [x] `/find` and `GET /api/find`: typo tolerant, look-alikes separate, ordering (§6)
- [x] Search box on every page (§6)
- [x] Trace one lot from the search results (extra, not in the spec)
- [x] Age of information and "stale" on every location (§4)
- [x] "simulated" label, `demo_speed` shown, one-label-one-unit limit stated (§4, §7, §11)
- [x] Live updates over `WS /ws`
- [x] Full loop works in a browser

## Milestone 5: real photos (target: Wed 9)
- [x] Printable prop labels including one expired, plus location markers
- [ ] **[you]** Print them
- [ ] **[you]** Photograph with a phone; keep a set not used in development
- [x] `scripts/evaluate.py`: correct, wrong (reported separately), unread (§9)
- [ ] Results recorded

## Milestone 6: hosting and measurement (target: Wed 9)
- [x] Deployment files ([DEPLOY.md](DEPLOY.md)); `Dockerfile.vercel` builds on Vercel, `Dockerfile` not build-tested
- [x] Code pushed to GitHub
- [ ] **[you]** Move to a host that keeps one instance, with at least 1 GB memory (Fly.io is set up)
- [x] Deploy with HTTPS, not a tunnel (§10): on Vercel, see the limits above
- [ ] **[you]** Test a photo, **Used 1** and **Reset demo** on a phone against the hosted app
- [x] Network label picker; round-trip time and photo size (§10, 5G-1)
- [x] Alert delivery time, with stalled alerts pushed (§10, 5G-2)
- [x] Age of information per location (§10, 5G-3): shown on the dashboard and in search
- [x] `/metrics` and `GET /api/metrics`; "not yet measured" where empty (records only with `TROLI_RECORD_METRICS=1`)
- [ ] **[you]** Collect timings on each network, and save `/api/metrics` straight away

## Finish (target: Thu 10, before 10:00)
- [ ] Rehearse the seven demo steps (§13). Have the judge swap something other than adrenaline,
      so that step 5 turns amber rather than red.
- [x] README: setup, honest limits, roadmap (edge, slicing, RedCap)
- [ ] **[you]** Submit

## Open points the spec does not settle
- A transfer request cannot be cancelled (no such state in §5). A bad scan could leave one in the queue.
- A stale trolley (over 12 h) can still be signed off (§8 does not block it).
- Put each drawer marker the same way up as the labels; it is used to turn photos upright.
- OCR can read 0 as O in lot numbers. Strict matching is kept, so the nurse corrects it at review.
- A ward cannot give up expiring stock until its replacement has arrived (the donor safety rule).
- `demo_speed` compresses stalled and stale times only, not the usage history.

## Known issues from 8 Dec tests: fixed (tests in `tests/test_known_bugs.py`)
- [x] "Used 1" between a photo and its confirmation now still counts.
- [x] A request the pharmacy can no longer fill no longer hides the escalation.
- [x] A drawer confirmed empty now shows when it was verified.
- [x] A name made only of spaces is rejected.
- [x] A page refreshing during "Reset demo" no longer sees half-built data.

Limits of these fixes:
- If a unit was already gone when photographed and "Used 1" is tapped afterwards, it is taken off
  twice (the count errs low). Rescan the drawer to correct it.
- An unfillable request stays in the pharmacy queue (no cancel). If stock returns, check the queue
  for a duplicate before picking.
