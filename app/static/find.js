"use strict";
const params = new URLSearchParams(location.search);
const query = params.get("q") || "";
const searchBox = document.querySelector("header input[name=q]");
searchBox.value = query;

// The picker is a shortcut for someone who cannot recall a name. It never replaces
// typing, and it never decides which item is the match: choosing one searches for its
// exact name, so results and look-alike grouping come from the same place as before.
//
// It is drawn under the search box rather than in the page body, because the box is in
// the header: a list appended to the end of <main> lands below the page title and off a
// phone screen, which looks like the tap did nothing. It has to hang from a wrapper
// around the form, not from the header: the header is a tall flex row on a phone, so
// "top: 100%" from it would still put the list below the fold.
//
// Where that wrapper is, though, is not where a phone screen ends. On a phone the header
// stacks, so the search box sits low, and the keyboard rises over it as soon as the box
// has focus. A list placed "under the box" by the layout therefore opens behind the keys.
// So the list is measured against the visual viewport on the device, not the page: the
// visual viewport is the part of the page the keyboard has not covered.
let pickerOpen = false;
const form = searchBox.closest("form");
const anchor = el("div", { class: "picker-anchor" });
form.replaceWith(anchor);
anchor.append(form);
const pickerHolder = el("div", { class: "picker", hidden: true });
anchor.append(pickerHolder);
searchBox.addEventListener("focus", () => {
  if (!searchBox.value.trim()) showPicker(true);
});
// The keyboard takes its time to rise, and it rises over the list. Re-measuring after the
// fact is what puts the list back on screen under the keys. Reading the field again also
// catches Safari scrolling it into view above the keyboard.
if (window.visualViewport) {
  visualViewport.addEventListener("resize", () => placePicker());
  visualViewport.addEventListener("scroll", () => placePicker());
}
// A search submitted from the header reloads the page, so closing on input is enough.
searchBox.addEventListener("input", () => {
  if (searchBox.value.trim()) showPicker(false);
});
// A tap elsewhere puts the list away, the way a popup is expected to behave. Choosing an
// item also lands outside, so this must not fight with the navigation it starts.
document.addEventListener("pointerdown", (event) => {
  if (!pickerOpen) return;
  if (pickerHolder.contains(event.target) || searchBox.contains(event.target)) return;
  pickerOpen = false;
  pickerHolder.hidden = true;
  act(render);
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

  // The list under the search box. Redrawing it while it is open is what makes it
  // disappear mid-tap, so refresh() asks before calling render at all (see showPicker).
  pickerHolder.hidden = !pickerOpen;
  pickerHolder.replaceChildren(pickerOpen ? itemPicker(s.items) : null);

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
  const children = [
    el("label", {}, "I am at ", picker),
    query ? (groups.length ? el("div", {}, groups)
      : el("p", {}, "No item on the list matches “" + query + "”."))
      // The list itself is under the search box; this only says it is there.
      : el("p", {}, pickerOpen ? "Choose an item from the list below the search box."
        : "Type an item name in the search box above. Tap the box to see every item.")];
  if (openTrace.key) children.push(tracePanel());
  content.replaceChildren(...children);
}

// --- the list under the search box -------------------------------------------
function showPicker(open) {
  if (open === pickerOpen) return;
  pickerOpen = open;
  pickerHolder.hidden = !open;
  if (open) placePicker();  // measured before the live frame arrives, so it opens placed
  act(render);
}

// Put the list where the person can actually see it, on the device rather than on paper.
//
// Measured on open, and again whenever the visual viewport changes, because a phone
// keyboard appears, goes away and changes height (a predictive-text bar, a wider keypad on
// rotation) after the list is already open. The layout viewport does not move for any of
// that, so it is the wrong ruler: window.innerHeight and the header's position on the page
// both stayed the same size while the list was behind the keys.
//
// The box is the only thing that matters: the list starts at its lower edge, and opens
// upward instead when the gap below is smaller than the lettering itself.
function placePicker() {
  if (!pickerOpen) return;
  // The visual viewport is where the keyboard is not. Older browsers have none, and then
  // the whole window is the best estimate. offsetTop is added because the box hangs from
  // the viewport's own top, which moves when the page is panned with the keyboard open.
  const view = window.visualViewport;
  const screenTop = view ? view.offsetTop : 0;
  const screenHeight = view ? view.height : window.innerHeight;
  const box = searchBox.getBoundingClientRect();
  const gap = 6;  // a hair, so the list does not touch the box it belongs to
  const spaceBelow = screenHeight - (box.bottom - screenTop) - gap;
  const spaceAbove = box.top - screenTop - gap;
  // Picking up usually takes two or three rows. Below that it is the first row and part of
  // the second, and opening upward shows more of the list.
  const enoughToRead = 96;
  // Upward only when it is genuinely roomier, not merely when below is tight: at the top of
  // the screen there may be nothing above either, and then below is still the better bet.
  const openUpward = spaceBelow < enoughToRead && spaceAbove > spaceBelow;
  // The room is what was actually measured, and nothing is added to it. The gap is already
  // one of the ends -- `top` sits a gap below the box -- so the height left under that edge
  // is spaceBelow itself. Adding the gap back put the list that far past the bottom of the
  // screen: 6px, the last row's lower edge.
  //
  // A minimum is not applied either. Space that does not exist cannot be granted: on a very
  // short viewport a floor of enoughToRead made the list 96px tall where 31px was free, and
  // 65px of it hung off the screen. The list scrolls instead, which is the honest answer to
  // a small screen.
  const room = Math.max(0, openUpward ? spaceAbove : spaceBelow);

  // Written in one go: setting the parts separately leaves a stale value behind for
  // whichever axis this call does not name. The margin is named for the same reason it
  // has to be cleared: the stylesheet's `margin-top: 0.35rem` is there for the moment
  // before this runs, but `top` is already set from the gap that margin was covering, so
  // leaving it in place pushes the list down by its height and cuts that much off the
  // bottom. On an iPhone with the keyboard up that was the last row.
  pickerHolder.classList.toggle("up", openUpward);
  pickerHolder.style.cssText = openUpward
    ? "position: fixed; top: auto; bottom: " + Math.round(screenHeight - (box.top - screenTop) + gap) +
      "px; max-height: " + Math.round(room) + "px; left: " + Math.round(box.left) + "px; width: " +
      Math.round(box.width) + "px; margin: 0;"
    : "position: fixed; top: " + Math.round(box.bottom - screenTop + gap) + "px; bottom: auto; max-height: " +
      Math.round(room) + "px; left: " + Math.round(box.left) + "px; width: " +
      Math.round(box.width) + "px; margin: 0;";
}

async function refresh() {
  try { await render(); } catch (error) { show(error.message, true); }
}

// A refresh arriving while the picker is open would redraw it under the person's finger:
// the tap lands on nothing, or on the wrong row. So a background refresh waits until the
// picker is closed. Typing still refreshes, because typing closes the picker. The "I am
// at" select is left alone for the same reason: a redraw would shut the open menu.
function canRefresh() {
  const focusing = document.activeElement && document.activeElement.id === "here";
  return !pickerOpen && !focusing;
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
live(() => (canRefresh() ? refresh() : null));
