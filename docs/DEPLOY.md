# Hosting for the timings (milestone 6)

The Dockerfile has not been build-tested locally: Docker was not available.
Fly.io builds it on deploy.

## Requirements
- HTTPS on the host itself, not a tunnel to a laptop (spec section 10). The live camera also needs HTTPS
- One instance, one process (live updates are held in memory)
- Long-lived WebSockets, so not a serverless platform
- Enough memory for OCR (~700 MB peak measured on a Mac; 1 GB allocated)

## Vercel (container runtime, Beta)

Uses `Dockerfile.vercel` and `vercel.json` (Singapore). Set `PORT=8000` in the project settings.
It does **not** meet the "one instance" requirement above:
- Instances start and stop on demand. Each has its own database, seeded at start, so changes and
  timings can disappear, and two devices may see different data.
- Uploads over 4.5 MB are refused. The live camera sends smaller photos than the phone's camera app.

## Fly.io

`fly.toml` is included. It sets 1 GB memory, `TROLI_RECORD_METRICS=1`, and an always-on machine.

1. Install the Fly.io CLI: `curl -L https://fly.io/install.sh | sh`
2. Log in: `flyctl auth login`
3. Create the app (once, if it does not exist): `flyctl apps create trolisiaga`
4. Deploy one machine only: `flyctl deploy --ha=false`
5. Open `https://trolisiaga.fly.dev/dashboard` and press **Reset demo**.

If `trolisiaga` is taken, use a different name in `fly.toml` and the URL changes
to `https://<name>.fly.dev`.

## Render (alternative)

`render.yaml` is also included as an alternative.

1. Push the repository to GitHub, including `render.yaml` and `Dockerfile`.
2. In Render: New > Blueprint, choose the repository. Check the plan and price before confirming.
3. Open `https://<name>.onrender.com/dashboard` and press **Reset demo**.

Any other host that runs a Dockerfile works; set `TROLI_RECORD_METRICS=1`.

## Warnings
- **No logins** (spec section 0). Anyone who has the URL can change or reset the demo and upload photos.
  Share it only with testers and judges, and stop the service afterwards.
- The disk is temporary. A redeploy or restart loses the demo data **and the timings**:
  save `/api/metrics` after each measuring session.

## Collecting timings
1. On each phone pick **Network** at the bottom of the page (5G, 4G or Wi-Fi) to match what it is really using.
2. 5G-1: take drawer photos on the **Scan** page.
3. 5G-2: keep **Pharmacy** open and on screen on one phone while another creates a request or sends a transfer.
4. Keep **Metrics** open on a laptop: it updates as each sample arrives. Repeat on each network, then save `/api/metrics`.
