"use strict";
let state = null;
let check = null; // { id, review, rows }
const content = document.getElementById("content");
const scanBox = el("section", { class: "panel review", hidden: true });
const trolleyBox = el("section", { class: "panel" });
const timingBox = el("section", { class: "panel" });
const modeSelect = el("select", { onchange: () => reset() },
  el("option", { value: "check" }, "Routine check"),
  el("option", { value: "after_use" }, "Trolley was used"));
const placeSelect = el("select", { onchange: () => reset() });
const photoInput = el("input", { type: "file", accept: "image/*", capture: "environment",
  class: "visually-hidden", onchange: () => act(async () => {
    const file = photoInput.files[0];
    photoInput.value = "";
    if (file) await upload(file);
  }) });

const places = () => Object.entries(state.drawers).flatMap(([loc, drawers]) =>
  drawers.map((d) => [loc + "/" + d, state.locations[loc].name + ", drawer " + d]));
const split = (value) => { const [location, drawer] = value.split("/"); return { location, drawer }; };

function reset() { check = null; scanBox.replaceChildren(); scanBox.hidden = true; }

async function startCheck() {
  const chosen = placeSelect.value ? split(placeSelect.value) : {};
  const { id } = await post("/api/checks", { who: who(), mode: modeSelect.value, ...chosen });
  check = { id, review: null, rows: [], notSeen: [], explain: {}, place: "" };
}

// Live camera. The picture stays on this device: only a still photo is sent, never video.
let stream = null;
let busy = false;
let last = null; // timings of the latest photo from this device
const video = el("video", { autoplay: true, playsinline: true });
video.muted = true;
const viewfinder = el("div", { class: "viewfinder", hidden: true }, video);
// One button, two taps: the first opens the camera so the person can aim, the second
// takes the photo. Opening and photographing in the same tap captures whatever the phone
// happened to be pointing at, which is not yet the drawer.
const captureButton = el("button", { class: "primary", onclick: () => act(cameraButton) }, "Scan the drawer");
const closeButton = el("button", { hidden: true, onclick: () => closeCamera() }, "Close camera");

function cameraControls() {
  viewfinder.hidden = closeButton.hidden = !stream;
  captureButton.disabled = busy;
  captureButton.textContent = busy ? "Reading…"
    : stream ? "Take the photo" : "Scan the drawer";
}

// A stream that has only just been attached has no frame yet, so drawing from it would
// send a blank picture. Wait for the first frame, but never wait for ever.
function firstFrame() {
  if (video.videoWidth) return Promise.resolve();
  return new Promise((done, fail) => {
    let timer = null;
    const ready = () => { if (timer) clearTimeout(timer); done(); };
    video.addEventListener("loadedmetadata", ready, { once: true });
    timer = setTimeout(() => {
      video.removeEventListener("loadedmetadata", ready);
      fail(new Error("The camera started but sent no picture. Try again, or use a photo."));
    }, 8000);
  });
}

// The button means "open the camera" until there is a camera, then "take the photo".
async function cameraButton() {
  if (!stream) await openCamera();  // aim from here; nothing is captured yet
  else await capture();
}

async function openCamera() {
  if (!navigator.mediaDevices || !navigator.mediaDevices.getUserMedia) {
    throw new Error("The live camera needs HTTPS. Use \"Photo from camera app or file\" instead.");
  }
  try {
    stream = await navigator.mediaDevices.getUserMedia({ audio: false,
      video: { facingMode: { ideal: "environment" }, width: { ideal: 2560 }, height: { ideal: 1440 } } });
  } catch (error) {
    stream = null;
    cameraControls();
    throw new Error(error.name === "NotAllowedError" ? "Camera permission was refused. Allow it in the browser, or use a photo from the camera app below."
      : error.name === "NotFoundError" ? "This device has no camera. Use a photo from the camera app below."
      : "No camera could be opened. Use a photo from the camera app below.");
  }
  video.srcObject = stream;
  cameraControls();
  await video.play();
  // The button now says "Take the photo", so its second tap has a frame to take.
  await firstFrame();
}

function closeCamera() {
  if (stream) stream.getTracks().forEach((t) => t.stop());
  stream = video.srcObject = null;
  cameraControls();
}

async function capture() {
  if (!video.videoWidth) throw new Error("The camera is not ready yet.");
  const canvas = el("canvas", { width: video.videoWidth, height: video.videoHeight });
  canvas.getContext("2d").drawImage(video, 0, 0);
  const blob = await new Promise((done) => canvas.toBlob(done, "image/jpeg", 0.92));
  await upload(new File([blob], "camera.jpg", { type: "image/jpeg" }));
}

async function upload(file) {
  if (busy) return; // one photo at a time, so one check is not started twice
  busy = true;
  cameraControls();
  let clock = null;
  try {
    if (!check) await startCheck();
    const form = new FormData();
    form.append("photo", file);
    const label = network(); // as it was when the photo was sent
    const started = performance.now();
    const tick = () => {
      const running = amount("photo_round_trip_ms", performance.now() - started);
      shown.photo_round_trip_ms.textContent = running;
      liveLine.textContent = "Sending and reading the photo… " + running;
      show("Reading the photo… " + running);
    };
    shown.photo_network_ms.textContent = "–";
    shown.photo_bytes.textContent = amount("photo_bytes", file.size);
    tick();
    clock = setInterval(tick, 100);
    const review = await api("/api/checks/" + check.id + "/photos", { method: "POST", body: form });
    const roundTrip = performance.now() - started;
    last = { label, values: { photo_round_trip_ms: roundTrip,
      photo_network_ms: Math.max(roundTrip - review.server_ms, 0), photo_bytes: file.size } };
    clearInterval(clock);
    sendTimings(last);
    check.review = review;
    check.rows = review.units.map((u) => ({ ...u }));
    check.notSeen = review.not_seen;
    show("");
    drawReview();
    busy = false;
    drawTimings();
    scanBox.scrollIntoView({ behavior: "smooth" });
  } finally {
    clearInterval(clock);
    busy = false;
    cameraControls();
  }
}

function sendTimings({ label, values }) {
  if (!label) return; // never guess a label
  for (const [kind, value] of Object.entries(values)) {
    post("/api/metrics", { kind, value, network: label }).catch(() => {});
  }
}

// Network timings. The controls are built once and only their text changes, so that a
// tap is never lost to a redraw.
const PROBE_EVERY_MS = 3000;
const MEASURES = [["Result shown after", "photo_round_trip_ms"], ["Of that, outside server", "photo_network_ms"],
  ["Photo size", "photo_bytes"]];
let metrics = null;
let probes = []; // recent round trips from this device on the chosen network
let probeFailed = false;
const liveLine = el("p", { class: "live", "aria-live": "off" }, "Connection: measuring…");
const choice = el("div", { class: "segmented", role: "group", "aria-label": "This device is on" });
const shown = Object.fromEntries(MEASURES.map(([, kind]) => [kind, el("strong", {}, "–")]));
const note = el("p", { class: "muted" }, "No photo sent from this device yet.");
const medianBox = el("div");
timingBox.append(el("h2", {}, "Network timings"),
  el("p", { class: "muted" }, "Pick what this device is on; a web page cannot detect it. Tap it again to stop."), choice,
  el("div", { class: "stats three" }, MEASURES.map(([title, kind]) =>
    el("div", { class: "stat" }, el("span", { class: "muted" }, title), shown[kind]))),
  note, medianBox,
  el("p", { class: "muted" }, "Live camera pictures and camera-app photos differ in size. Compare networks using one method."));

const middle = (values) => {
  const v = [...values].sort((a, b) => a - b);
  return (v[Math.floor((v.length - 1) / 2)] + v[Math.ceil((v.length - 1) / 2)]) / 2;
};

function drawLive() {
  const label = network() || "network not set";
  const recorded = !metrics ? "" : !metrics.recording ? " · not recorded on this server"
    : network() ? " · recording" : " · not recorded";
  liveLine.textContent = probeFailed ? label + ": no answer from the server" : !probes.length ? label + ": measuring…"
    : label + ": " + amount("ping_ms", probes.at(-1)) + " now, " + amount("ping_ms", middle(probes)) +
      " median of last " + probes.length + recorded;
}

async function probe() {
  if (document.hidden || busy) return; // a photo in flight would distort the figure
  const label = network();
  const started = performance.now();
  try {
    await api("/api/ping", { cache: "no-store", signal: AbortSignal.timeout(5000) });
    const took = performance.now() - started;
    if (label !== network() || busy) return;
    probeFailed = false;
    probes = [...probes.slice(-19), took];
    if (label && metrics && metrics.recording) await post("/api/metrics", { kind: "ping_ms", value: took, network: label });
  } catch (error) {
    probeFailed = true;
  }
  drawLive();
}

function drawTimings() {
  if (!metrics) return;
  if (!choice.children.length) {
    choice.append(...metrics.network_labels.map((n) =>
      el("button", { onclick: () => setNetwork(n === network() ? "" : n) }, n)));
  }
  for (const button of choice.children) button.setAttribute("aria-pressed", String(button.textContent === network()));
  if (last && !busy) {
    for (const [, kind] of MEASURES) shown[kind].textContent = amount(kind, last.values[kind]);
    note.textContent = !metrics.recording
      ? "Not recorded: only the hosted HTTPS server records timings, so this is not a 5G, 4G or Wi-Fi measurement."
      : last.label ? "Last photo recorded as " + last.label + "." : "Last photo not recorded: no network was picked.";
  }
  const rows = [["Server round trip", "ping_ms"], ...MEASURES].map(([title, kind]) => [title,
    ...metrics.network_labels.map((n) => {
      const found = metrics.summary.find((x) => x.kind === kind && x.network === n);
      return found ? el("span", {}, el("strong", {}, amount(kind, found.median)), el("div", { class: "muted" }, "n = " + found.count))
        : el("span", { class: "muted" }, "not yet measured");
    })]);
  medianBox.replaceChildren(table(["Median", ...metrics.network_labels], rows));
  drawLive();
}

async function loadTimings() {
  metrics = await api("/api/metrics");
  drawTimings();
}
window.addEventListener("network", () => { probes = []; probeFailed = false; drawTimings(); });
setInterval(probe, PROBE_EVERY_MS);
probe();


async function byHand() {
  reset();
  if (!placeSelect.value) throw new Error("Choose the drawer first.");
  await startCheck();
  check.rows = [blankRow()];
  drawReview();
}

const blankRow = () => ({ item: Object.keys(state.items)[0], lot: "", expiry: "", qty: 1 });

function drawReview() {
  const r = check.review;
  const located = r ? r.location : placeSelect.value && split(placeSelect.value).location;
  const field = (row, key, attrs) => el("input", { ...attrs, value: row[key] || "",
    oninput: (e) => { row[key] = key === "qty" ? Number(e.target.value) : e.target.value; } });
  const rows = check.rows.map((row, i) => [
    el("select", { onchange: (e) => { row.item = e.target.value; } }, Object.entries(state.items).map(([k, v]) =>
      el("option", { value: k, selected: k === row.item }, v.name + " " + v.strength))),
    field(row, "lot", { size: 8 }),
    el("span", {}, field(row, "expiry", { type: "date" }), row.expiry ? null : tag("not read", "amber")),
    field(row, "qty", { type: "number", min: 1, style: "width:4rem" }),
    el("span", {}, row.strength_read === false ? tag("strength not read: check it", "amber") : null,
      el("button", { onclick: () => { check.rows.splice(i, 1); drawReview(); } }, "Remove")),
  ]);

  const explain = {};  // only the items listed below are sent
  const afterUse = modeSelect.value === "after_use";
  const notSeen = check.notSeen.map((m) => {
    explain[m.item] = check.explain[m.item] = check.explain[m.item] || { used: 0, moved: 0, error: 0 };
    const count = (key) => el("label", {}, " " + key + " ", el("input", { type: "number", min: 0, max: m.missing, value: explain[m.item][key],
      style: "width:4rem", oninput: (e) => { explain[m.item][key] = Number(e.target.value); } }));
    return el("div", {}, el("strong", {}, state.items[m.item].name + ": "),
      m.recorded + " recorded, " + m.seen + " seen. ", afterUse ? [count("used"), count("moved"), count("error")] : null);
  });

  const choose = located ? null : el("select", { id: "late-place", onchange: (e) => { check.place = e.target.value; } },
    el("option", { value: "" }, "choose the drawer…"),
    places().map(([v, label]) => el("option", { value: v, selected: v === check.place }, label)));

  const confirmButton = el("button", { class: "primary", onclick: () => act(async () => {
    let target = {};
    if (!located) {
      if (!choose.value) throw new Error("No marker was found. Choose the drawer.");
      target = split(choose.value);
    }
    const units = check.rows.map((u) => ({ item: u.item, lot: u.lot || null, expiry: u.expiry || null, qty: u.qty }));
    const total = units.reduce((n, u) => n + u.qty, 0);
    if (!confirm("Record " + total + " unit(s) as the whole content of this drawer?")) return;
    let done;
    try {
      done = await post("/api/checks/" + check.id + "/confirm", { units, who: who(), reductions: explain, ...target });
    } catch (error) {
      if (error.body && error.body.not_seen) { check.notSeen = error.body.not_seen; drawReview(); }
      throw error;
    }
    reset();
    localStorage.setItem("trolley", done.location);
    await refresh();
    show("Saved." + (done.used_since_photo ? " " + done.used_since_photo + " unit(s) used after the photo were taken off." : "") + (done.arrived.length ? " Arrival confirmed for transfer #" + done.arrived.join(", #") + "." : "") +
      (done.transfer_requests.length ? " Pharmacy has a request." : ""));
  }) }, "Confirm and save");

  scanBox.hidden = false;
  scanBox.replaceChildren(
    el("h2", {}, "3 · Review before saving"),
    el("p", {}, r ? (r.location ? state.locations[r.location].name + ", drawer " + r.drawer : "No location marker found") +
      ". " + r.photos + " photo(s) read. Nothing is saved yet." : "Entered by hand. This cannot confirm an arrival."),
    r && r.unread.length ? el("div", { class: "notice" }, el("strong", {}, "Not read (add by hand if present):"),
      r.unread.map((u) => el("div", {}, u.text + " (" + u.reason + ")"))) : "",
    table(["Item", "Lot", "Expiry", "Units", ""], rows, "No units. Add them by hand if the drawer is not empty."),
    el("button", { onclick: () => { check.rows.push(blankRow()); drawReview(); } }, "Add a row"),
    notSeen.length ? el("div", {}, el("h2", {}, "Recorded before, not seen now"), notSeen,
      el("p", {}, afterUse ? "Say what happened to each one." : "These are logged as not seen, not as used.")) : "",
    el("div", { class: "actions" }, choose, confirmButton, el("button", { onclick: reset }, "Discard")));
}

function drawTrolley() {
  const current = localStorage.getItem("trolley") || Object.keys(state.trolleys)[0];
  const trolley = state.trolleys[current];
  if (!trolley) return;
  const picker = el("select", { onchange: (e) => { localStorage.setItem("trolley", e.target.value); drawTrolley(); } },
    Object.keys(state.trolleys).map((k) => el("option", { value: k, selected: k === current }, state.locations[k].name)));
  const loc = state.locations[current];
  trolleyBox.replaceChildren(
    el("h2", {}, "Record use and sign off"), picker, " ", statusTag(trolley.state),
    loc.stale ? tag("stale", "amber") : "", " " + age(loc.age_hours),
    table(["Item", "Present", "Status", ""], trolley.items.map((i) => [
      state.items[i.item].name, i.present + " / " + i.required,
      el("span", {}, i.flags.length ? i.flags.map(statusTag) : statusTag("ok")),
      el("button", { onclick: () => act(async () => {
        await post("/api/usage", { item: i.item, location: current, qty: 1, who: who() });
        await refresh();
      }, "Recorded: used 1 " + state.items[i.item].name + ".") }, "Used 1"),
    ])),
    trolley.signoff ? el("p", {}, "Signed off by " + trolley.signoff.who + ", " + when(trolley.signoff.at) + ".")
      : el("button", { class: "primary", disabled: trolley.state !== "awaiting sign-off", onclick: () => act(async () => {
        await post("/api/trolleys/" + current + "/signoff", { who: who() });
        await refresh();
      }, "Signed off.") }, "Sign off as ready"));
}

async function refresh() {
  state = await loadState();
  if (!placeSelect.options.length) {
    placeSelect.append(el("option", { value: "" }, "Detect from marker"),
      ...places().map(([v, label]) => el("option", { value: v }, label)));
  }
  drawTrolley();
  await loadTimings();
}

content.replaceChildren(
  panel("1 · Which drawer", nameField(), el("div", { class: "actions" }, modeSelect, placeSelect)),
  panel("2 · Photograph the drawer",
    el("p", { class: "muted" }, "Whole drawer, with its marker, labels upright. The photo is discarded after reading."),
    liveLine, viewfinder,
    el("div", { class: "actions" }, captureButton, closeButton,
      el("label", { class: "button" }, "Photo from camera app or file", photoInput),
      el("button", { onclick: () => act(byHand) }, "Enter by hand"))),
  scanBox, trolleyBox, timingBox);
// Never leave the camera running on a page nobody is looking at.
document.addEventListener("visibilitychange", () => { if (document.hidden) closeCamera(); });
window.addEventListener("pagehide", closeCamera);
act(refresh);
live(() => refresh().catch((e) => show(e.message, true)), false, () => loadTimings().catch(() => {}));
