"use strict";
let state = null;
let check = null; // { id, review, rows }
const content = document.getElementById("content");
const scanBox = el("section");
const trolleyBox = el("section");
const modeSelect = el("select", { onchange: () => reset() },
  el("option", { value: "check" }, "Routine check"),
  el("option", { value: "after_use" }, "Trolley was used"));
const placeSelect = el("select", { onchange: () => reset() });
const photoInput = el("input", { type: "file", accept: "image/*", capture: "environment",
  onchange: () => act(upload) });

const places = () => Object.entries(state.drawers).flatMap(([loc, drawers]) =>
  drawers.map((d) => [loc + "/" + d, state.locations[loc].name + ", drawer " + d]));
const split = (value) => { const [location, drawer] = value.split("/"); return { location, drawer }; };

function reset() { check = null; scanBox.replaceChildren(); photoInput.value = ""; }

async function startCheck() {
  const chosen = placeSelect.value ? split(placeSelect.value) : {};
  const { id } = await post("/api/checks", { who: who(), mode: modeSelect.value, ...chosen });
  check = { id, review: null, rows: [] };
}

async function upload() {
  const file = photoInput.files[0];
  if (!file) return;
  if (!check) await startCheck();
  const form = new FormData();
  form.append("photo", file);
  show("Reading the photo…");
  const started = performance.now();
  const review = await api("/api/checks/" + check.id + "/photos", { method: "POST", body: form });
  sendTimings(performance.now() - started, review.server_ms, file.size);
  photoInput.value = "";
  check.review = review;
  check.rows = review.units.map((u) => ({ ...u }));
  show("");
  drawReview();
}

function sendTimings(roundTrip, serverMs, bytes) {
  if (!network()) return;
  const values = { photo_round_trip_ms: roundTrip, photo_network_ms: Math.max(roundTrip - serverMs, 0), photo_bytes: bytes };
  for (const [kind, value] of Object.entries(values)) {
    post("/api/metrics", { kind, value, network: network() }).catch(() => {});
  }
}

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

  const explain = {};
  const afterUse = modeSelect.value === "after_use";
  const notSeen = (r ? r.not_seen : []).map((m) => {
    explain[m.item] = { used: 0, moved: 0, error: 0 };
    const count = (key) => el("label", {}, " " + key + " ", el("input", { type: "number", min: 0, max: m.missing, value: 0,
      style: "width:4rem", oninput: (e) => { explain[m.item][key] = Number(e.target.value); } }));
    return el("div", {}, el("strong", {}, state.items[m.item].name + ": "),
      m.recorded + " recorded, " + m.seen + " seen. ", afterUse ? [count("used"), count("moved"), count("error")] : null);
  });

  const choose = located ? null : el("select", { id: "late-place" }, el("option", { value: "" }, "choose the drawer…"),
    places().map(([v, label]) => el("option", { value: v }, label)));

  const confirmButton = el("button", { onclick: () => act(async () => {
    let target = {};
    if (!located) {
      if (!choose.value) throw new Error("No marker was found. Choose the drawer.");
      target = split(choose.value);
    }
    const units = check.rows.map((u) => ({ item: u.item, lot: u.lot || null, expiry: u.expiry || null, qty: u.qty }));
    const total = units.reduce((n, u) => n + u.qty, 0);
    if (!confirm("Record " + total + " unit(s) as the whole content of this drawer?")) return;
    const done = await post("/api/checks/" + check.id + "/confirm", { units, who: who(), reductions: explain, ...target });
    reset();
    localStorage.setItem("trolley", done.location);
    await refresh();
    show("Saved." + (done.arrived.length ? " Arrival confirmed for transfer #" + done.arrived.join(", #") + "." : "") +
      (done.transfer_requests.length ? " Pharmacy has a request." : ""));
  }) }, "Confirm and save");

  scanBox.replaceChildren(
    el("h2", {}, "Review before saving"),
    el("p", {}, r ? (r.location ? state.locations[r.location].name + ", drawer " + r.drawer : "No location marker found") +
      ". " + r.photos + " photo(s) read. Nothing is saved yet." : "Entered by hand. This cannot confirm an arrival."),
    r && r.unread.length ? el("div", { class: "notice" }, el("strong", {}, "Not read (add by hand if present):"),
      r.unread.map((u) => el("div", {}, u.text + " (" + u.reason + ")"))) : "",
    table(["Item", "Lot", "Expiry", "Units", ""], rows, "No units. Add them by hand if the drawer is not empty."),
    el("button", { onclick: () => { check.rows.push(blankRow()); drawReview(); } }, "Add a row"),
    notSeen.length ? el("div", {}, el("h2", {}, "Recorded before, not seen now"), notSeen,
      el("p", {}, afterUse ? "Say what happened to each one." : "These are logged as not seen, not as used.")) : "",
    el("div", {}, choose, confirmButton, el("button", { onclick: reset }, "Discard")));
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
      : el("button", { disabled: trolley.state !== "awaiting sign-off", onclick: () => act(async () => {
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
}

content.replaceChildren(nameField(),
  el("div", {}, modeSelect, placeSelect),
  el("p", {}, "Photograph the whole drawer, with its marker, labels upright. The photo is discarded after reading."),
  el("label", {}, "Take photo ", photoInput),
  el("button", { onclick: () => act(byHand) }, "Enter by hand"),
  scanBox, trolleyBox);
act(refresh);
live(() => refresh().catch((e) => show(e.message, true)));
