# Hosting for the timings (milestone 6)

The container files have **not been built or tested**: Docker was not available where they were written.

## Requirements
- HTTPS on the host itself, not a tunnel to a laptop (spec section 10). The live camera also needs HTTPS
- One instance, one process (live updates are held in memory)
- Long-lived WebSockets, so not a serverless platform
- Enough memory for OCR (see the figure in the checklist)

## Render (blueprint included)
1. Push the repository to GitHub, including `render.yaml` and `Dockerfile`.
2. In Render: New > Blueprint, choose the repository. Check the plan and price before confirming.
3. Open `https://<name>.onrender.com/dashboard` and press **Reset demo**.

Any other host that runs a Dockerfile works; set `TROLI_RECORD_METRICS=1`.

## Chat bubble
- Set `CODEBUDDY_API_KEY` in the host's settings, never in the repository. Leave it unset to turn chat off.
- It starts a separate engine process for each question. Its memory use is **not measured**; if it
  and OCR together exceed the plan's memory, the whole server can restart and lose the demo data.
- Anyone with the URL can use it, and your credits.

## Warnings
- **No logins** (spec section 0). Anyone who has the URL can change or reset the demo and upload photos.
  Share it only with testers and judges, and stop the service afterwards.
- The disk is temporary. A redeploy or restart loses the demo data **and the timings**:
  save `/api/metrics` after each measuring session.

## Collecting timings
1. On each phone pick **Network** in the header (5G, 4G or Wi-Fi) to match what it is really using.
2. 5G-1: take drawer photos on the **Scan** page.
3. 5G-2: keep **Pharmacy** open and on screen on one phone while another creates a request or sends a transfer.
4. Keep **Metrics** open on a laptop: it updates as each sample arrives. Repeat on each network, then save `/api/metrics`.
