"use strict";
const params = new URLSearchParams(location.search);
const query = params.get("q") || "";
const searchBox = document.querySelector("header input[name=q]");
searchBox.value = query;

// The picker is a shortcut for someone who cannot recall a name. It never replaces
// typing, and it never decides which item is the match: choosing one searches for its
// exact name, so results and look-alike grouping come from the same place as before.
let pickerOpen = false;
searchBox.addEventListener("focus", () => {
  if (!pickerOpen && !searchBox.value.trim()) { pickerOpen = true; act(render); }
});
// A search submitted from the header reloads the page, so closing on input is enough.
searchBox.addEventListener("input", () => {
  const open = !searchBox.value.trim();
  if (open !== pickerOpen) { pickerOpen = open; act(render); }
});

function itemPicker(items) {
  return el("section", { class: "panel" }, el("h2", {}, "Choose an item"),
    el("p", { class: "muted" }, "Or type a name above. A name you cannot quite recall still finds its results."),
    table(["Item", "Strength", "Drawer", "Needed"], Object.values(items).map((v) => [
      el("button", { class: "pick", onclick: () => chooseItem(v) }, v.name),
      v.strength, v.drawer, v.required,
    ]), "No items are configured."));
}

function chooseItem(item) {
  // Set before navigating, so a late focus event cannot reopen the picker.
  pickerOpen = false;
  location.assign("/find?q=" + encodeURIComponent(item.name));
}

async function render() {
  const s = await loadState();
  lastState = s;
  const name = (k) => s.locations[k].name;
  const here = localStorage.getItem("here") || "";
  const picker = el("select", { id: "here", onchange: (e) => { localStorage.setItem("here", e.target.value); act(render); } },
    el("option", { value: "" }, "choose…"),
    Object.keys(s.drawers).map((k) => el("option", { value: k, selected: k === here }, name(k))));
  const found = query ? await api("/api/find?q=" + encodeURIComponent(query) + "&here=" + encodeURIComponent(here)) : null;

  const groups = (found ? found.groups : []).map((g, position) => {
    // Only the best-matching item is ever suggested, never a look-alike listed below it.
    const best = position === 0 ? g.results.findIndex((r) => r.usable) : -1;
    return el("section", {},
      position === 1 ? el("p", { class: "notice" }, "Different items with similar names:") : null,
      el("h2", {}, g.name + " " + g.strength, g.exact ? null : tag("check the name", "amber")),
      table(["Where", "Lot", "Units", "Expiry", "Last verified", "Walk", "Notes"], g.results.map((r, i) => [
        el("span", {}, name(r.location) + (r.drawer ? (r.drawer === "shelf" ? ", shelf" : ", drawer " + r.drawer) : ""),
          i === best ? tag("go here", "green") : null, sim(r.simulated)),
        r.lot || "not read", r.qty, r.expiry || "not read",
        el("span", {}, when(r.last_verified) + " (" + age(r.age_hours) + ")", r.stale ? tag("stale", "amber") : null),
        r.walk_minutes == null ? "-" : r.walk_minutes + " min",
        el("span", {}, r.expired ? tag("expired: do not use", "red") : null, r.verified ? null : tag("unverified", "amber"),
          r.held ? tag("held for transfer", "amber") : null, r.in_transit ? tag("in transit", "amber") : null,
          // A lot that was never read cannot be traced by lot number.
          r.lot ? el("button", { class: "trace", "aria-expanded": String(openTrace.key === g.item + "\u0000" + r.lot),
            onclick: () => toggleTrace(g.item, r.lot) }, "Trace this lot")
            : el("span", { class: "muted" }, " no lot read")),
      ]), "No stock recorded. That does not mean none exists: it has not been scanned."));
  });

  const content = document.getElementById("content");
  content.replaceChildren(
    el("label", {}, "I am at ", picker),
    !query ? (pickerOpen ? itemPicker(s.items)
      : el("p", {}, "Type an item name in the search box above. Tap the box to see every item."))
      : groups.length ? el("div", {}, groups) : el("p", {}, "No item on the list matches “" + query + "”."),
    openTrace.key ? tracePanel() : "");  // replaceChildren would print null as text
}

// --- trace one lot ------------------------------------------------------------
// Read-only: shows what the event log says happened to this lot, and what is
// recorded present now. The two figures are different and are never merged.
const openTrace = { item: null, lot: null, key: null, data: null, error: null, busy: false };
let lastState = null;  // the state render() just loaded, for names in the panel
const TYPES = { received: "Received", planned_transfer: "Transfer planned", picked: "Picked",
  dispatched: "Sent", arrived: "Arrived", used: "Used", removed_expired: "Removed: expired",
  corrected: "Corrected" };

async function toggleTrace(item, lot) {
  const key = item + "\u0000" + lot;
  if (openTrace.key === key) { openTrace.key = null; await render(); return; }  // collapse
  Object.assign(openTrace, { item, lot, key, data: null, error: null, busy: true });
  await render();
  const ask = "/api/trace?item=" + encodeURIComponent(item) + "&lot=" + encodeURIComponent(lot);
  try { openTrace.data = await api(ask); } catch (error) { openTrace.error = error.message; }
  openTrace.busy = false;
  if (openTrace.key !== key) return;  // a slower answer must not redraw a closed panel
  await render();
  document.querySelector(".panel.trace")?.scrollIntoView({ behavior: "smooth" });  // it opens below the results
}

function eventRow(e, name) {
  const place = e.type === "received" ? name(e.to)
    : e.from && e.to ? name(e.from) + " → " + name(e.to)
      : e.from ? name(e.from) : e.to ? name(e.to) : "";
  return [
    el("span", { class: "muted" }, when(e.ts)),
    el("strong", {}, TYPES[e.type] || e.type.replace("_", " ")),
    place,
    String(e.qty),
    el("span", {}, e.who, e.reason ? el("div", { class: "muted" }, e.reason) : null),
    el("span", {}, e.simulated ? tag("simulated", "sim") : null),
  ];
}

function tracePanel() {
  const d = openTrace.data;
  const name = (k) => (k && lastState && lastState.locations[k] ? lastState.locations[k].name : k || "");
  const close = el("button", { onclick: () => toggleTrace(openTrace.item, openTrace.lot) }, "Close");
  if (openTrace.busy) return el("section", { class: "panel trace" }, el("h2", {}, "Lot " + openTrace.lot), el("p", {}, "Reading the movement log…"));
  if (openTrace.error) return el("section", { class: "panel trace" }, el("h2", {}, "Lot " + openTrace.lot),
    el("p", { class: "error" }, openTrace.error), close);

  const h = d.history;
  // One transfer is one movement: picked, sent and arrived are the same units, so it is
  // counted once at arrival. Units sent but not yet arrived are in transit, not moved.
  // consumed_or_removed is what is gone, never what remains: current stock is below.
  const historyLine = el("p", {},
    el("strong", {}, "From the movement log: "),
    h.received + " received, " + h.moved + " moved to another location" +
    (h.in_transit ? ", " + h.in_transit + " in transit" : "") + ", " +
    h.consumed_or_removed + " consumed or removed (" +
    h.used + " used, " + h.removed_expired + " expired). ");
  const currentLine = el("p", {},
    el("strong", {}, "Verified current stock: "), d.current.verified_units + " unit(s)",
    d.current.expired_units ? tag(d.current.expired_units + " expired, not counted", "red") : null);
  return el("section", { class: "panel trace" },
    el("h2", {}, d.name + " " + d.strength + " · lot " + d.lot, d.simulated ? tag("simulated", "sim") : null),
    el("p", { class: "muted" }, "Read-only. Quantities are counted from the event log and do not change anything."),
    table(["When", "Event", "From → to", "Units", "Who", ""], d.events.map((e) => eventRow(e, name)),
      "No movements logged for this lot. Seeded demo stock has no logged history, so a seeded lot shows only the record below."),
    // History and current stock side by side, never added together.
    el("div", { class: "reconcile" },
      el("div", {}, el("h3", {}, "Movement history"), historyLine,
        el("p", { class: "muted" }, "What the log recorded. Each transfer is counted once, at arrival, so this is not a running total of events.")),
      el("div", {}, el("h3", {}, "Current recorded stock"), currentLine,
        table(["Location", "Units", "Expiry", "Verified"], d.holders.map((x) => [
          name(x.location) + (x.drawer ? (x.drawer === "shelf" ? ", shelf" : ", drawer " + x.drawer) : ""),
          x.qty, x.expiry || "not read",
          el("span", {}, x.last_verified ? when(x.last_verified) : tag("never verified", "amber"),
            x.expired ? tag("expired", "red") : null, x.held_for_transfer ? tag("held for transfer", "amber") : null)]),
          "Nothing recorded at any location now."))),
    el("div", { class: "actions" }, close));
}

act(render);
live(() => { if (!document.activeElement || document.activeElement.id !== "here") render().catch((e) => show(e.message, true)); });
