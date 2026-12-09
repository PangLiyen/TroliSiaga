"use strict";
// Shared helpers. All text goes in through textContent, never innerHTML.
function el(tag, attrs, ...children) {
  const node = document.createElement(tag);
  for (const [key, value] of Object.entries(attrs || {})) {
    if (key.startsWith("on")) node.addEventListener(key.slice(2), value);
    else if (value !== false && value != null) node.setAttribute(key, value === true ? "" : value);
  }
  node.append(...children.flat().filter((c) => c !== null && c !== undefined && c !== false));
  return node;
}

const tag = (text, colour) => el("span", { class: "tag " + (colour || "") }, text);
const sim = (flag) => (flag ? tag("simulated", "sim") : null);
const COLOURS = { expired: "red", short: "red", at_risk: "amber", unverified: "amber", expiring: "amber", ok: "green",
  "not checked": "amber", "not ready": "red", "needs review": "amber", "awaiting sign-off": "", ready: "green" };
const statusTag = (s) => tag(s.replace("_", " "), COLOURS[s]);
const percent = (p) => Math.round(p * 100) + "%";
const when = (iso) => (iso ? new Date(iso).toLocaleString([], { dateStyle: "short", timeStyle: "short" }) : "never");
const age = (hours) => hours == null ? "never verified"
  : hours < 1 ? Math.round(hours * 60) + " min old" : Math.round(hours) + " h old";

const panel = (title, ...children) => el("section", { class: "panel" }, el("h2", {}, title), ...children);
// A section that can be folded away. It stays as the reader left it when the page redraws.
const fold = (id, title, ...children) => {
  const before = document.getElementById(id);
  return el("details", { class: "panel", id, open: before ? before.open : false },
    el("summary", {}, title), ...children);
};
const KINDS = {
  ping_ms: "Small request to the server and back",
  photo_round_trip_ms: "Photo: sent to result shown (includes reading)",
  photo_network_ms: "Photo: round trip minus server time",
  photo_bytes: "Photo size",
  alert_delivery_ms: "Alert: sent to shown on a screen and reported back",
};
const amount = (kind, v) => kind === "photo_bytes" ? (v / 1e6).toFixed(2) + " MB"
  : v >= 1000 ? (v / 1000).toFixed(2) + " s" : Math.round(v) + " ms";

// One column per network, so the three can be compared as samples arrive.
function timingCell(kind, s) {
  if (!s) return el("span", { class: "muted" }, "Not yet measured");
  return el("div", {}, el("strong", {}, amount(kind, s.median)), " median",
    el("div", { class: "muted" }, "latest " + amount(kind, s.latest)),
    el("div", { class: "muted" }, amount(kind, s.min) + " – " + amount(kind, s.max) + ", " + s.count + " sample(s)"));
}
const timingTable = (m, kinds) => table(["Measure", ...m.network_labels], kinds.map((kind) => [KINDS[kind],
  ...m.network_labels.map((n) => timingCell(kind, m.summary.find((x) => x.kind === kind && x.network === n)))]));

// Where there is no room a table becomes one block per row, so no column (such as
// "expired: do not use") is ever hidden off the side. See style.css.
function table(heads, rows, empty) {
  if (!rows.length) return el("p", {}, empty || "Nothing to show.");
  return el("div", { class: "table-wrap" }, el("table", {},
    el("thead", {}, el("tr", {}, heads.map((h) => el("th", { scope: "col" }, h || el("span", { class: "visually-hidden" }, "Action"))))),
    el("tbody", {}, rows.map((cells) => el("tr", {}, cells.map((c, i) => el("td", { "data-label": heads[i] }, c)))))));
}

// Redraw without throwing keyboard and screen-reader users back to the top.
function swap(node, ...children) {
  const focused = document.activeElement;
  const key = (e) => e.id || e.getAttribute("aria-label") || e.textContent.trim();
  const same = (tagName, text) => [...node.querySelectorAll(tagName)].filter((e) => key(e) === text);
  const was = focused && focused !== node && node.contains(focused)
    ? [focused.tagName, key(focused), same(focused.tagName, key(focused)).indexOf(focused)] : null;
  node.replaceChildren(...children.flat().filter((c) => c !== null && c !== undefined && c !== false && c !== ""));
  if (was) same(was[0], was[1])[was[2]]?.focus({ preventScroll: true });
}

function show(text, isError) {
  const box = document.getElementById("message");
  box.setAttribute("role", isError ? "alert" : "status");
  box.textContent = text;
  box.className = isError ? "error" : "";
  box.hidden = !text;
}

async function api(path, options) {
  const response = await fetch(path, options);
  const body = await response.json().catch(() => ({}));
  if (!response.ok) {
    const detail = typeof body.detail === "string" ? body.detail : "request failed (" + response.status + ")";
    throw Object.assign(new Error(detail), { body });
  }
  return body;
}

const post = (path, data) => api(path, { method: "POST",
  headers: { "content-type": "application/json" }, body: JSON.stringify(data || {}) });

// Run an action and report what went wrong, if anything.
async function act(work, done) {
  try { show(""); await work(); if (done) show(done); }
  catch (error) { show(error.message, true); }
}

// The person's name, kept on this device. There are no logins in this prototype.
function nameField() {
  const input = el("input", { id: "who", placeholder: "Your name", value: localStorage.getItem("who") || "",
    oninput: () => localStorage.setItem("who", input.value.trim()) });
  return el("label", {}, "Name ", input);
}
function who() {
  const name = (localStorage.getItem("who") || "").trim();
  if (!name) throw new Error("Enter your name first.");
  return name;
}

async function loadState() {
  const state = await api("/api/state");
  const banner = document.getElementById("demo-speed");
  banner.hidden = state.demo_speed === 1;
  banner.textContent = "Demo speed ×" + state.demo_speed + ": time is compressed.";
  return state;
}

// The tester says which network this device is on. A web page cannot detect 5G.
const network = () => localStorage.getItem("network") || "";
// Other controls listen for "network" so that they all show the same choice.
function setNetwork(value) {
  localStorage.setItem("network", value);
  window.dispatchEvent(new Event("network"));
}

async function networkPicker() {
  const { network_labels, recording } = await api("/api/metrics");
  const picker = el("select", { "aria-label": "Network for timings",
    onchange: () => setNetwork(picker.value) },
    el("option", { value: "" }, "Network: not set"),
    network_labels.map((n) => el("option", { value: n, selected: n === network() }, "Network: " + n)));
  document.querySelector("footer").prepend(el("p", {}, picker));
  const unset = el("p", { class: "notice" }, "Pick this device's network at the bottom of the page, or its timings are not recorded.");
  // The Metrics page only shows results, so it needs no label of its own.
  const check = () => { unset.hidden = !recording || !!picker.value || location.pathname === "/metrics"; };
  window.addEventListener("network", () => { picker.value = network(); check(); });
  document.querySelector("footer").prepend(unset);
  check();
}
networkPicker().catch(() => {});
// A dropped connection often means the device changed network: ask again rather than mislabel.
window.addEventListener("offline", () => setNetwork(""));
for (const link of document.querySelectorAll("nav a")) {
  if (link.pathname === location.pathname) link.setAttribute("aria-current", "page");
}

// The search box lists every item. Choosing one shows that item alone; anything else
// typed is searched by name, with spelling help, as before.
function itemPicker() {
  const form = document.querySelector("header form[role=search]");
  const input = form.querySelector("input[name=q]");
  const list = el("ul", { id: "item-list", role: "listbox", "aria-label": "Items", hidden: true });
  let items = [];
  let shown = [];
  let at = -1; // highlighted option
  form.append(list);
  for (const [key, value] of Object.entries({ role: "combobox", "aria-controls": "item-list",
    "aria-expanded": "false", "aria-autocomplete": "list", autocomplete: "off" })) input.setAttribute(key, value);

  const open = (yes) => {
    list.hidden = !yes;
    input.setAttribute("aria-expanded", String(yes));
    if (!yes) { at = -1; input.removeAttribute("aria-activedescendant"); }
  };
  const choose = (item) => { location.href = "/find?item=" + encodeURIComponent(item.item); };
  const letters = (text) => text.toLowerCase().replace(/[^a-z]/g, "");
  const draw = (all) => {
    const typed = all ? "" : letters(input.value);
    // Start of a word only, so that "adrenaline" never offers a look-alike by its ending.
    shown = items.filter((i) => !typed || [i.name, ...i.name.split(" ")].some((w) => letters(w).startsWith(typed)));
    at = Math.min(at, shown.length - 1);
    list.replaceChildren(...(shown.length ? shown.map((i, n) => el("li", { id: "item-" + n, role: "option",
      "aria-selected": String(n === at), class: i.usable ? "" : "none",
      onmousedown: (e) => e.preventDefault(), onclick: () => choose(i) },
      el("span", {}, el("strong", {}, i.name), " " + i.strength),
      i.usable ? el("span", { class: "tag green" }, i.usable + " usable · " + i.places + " place" + (i.places > 1 ? "s" : ""))
        : tag("none usable", "red")))
      : [el("li", { class: "hint" }, "Not on the list. Press Find to search with spelling help.")]));
    if (at >= 0) {
      input.setAttribute("aria-activedescendant", "item-" + at);
      list.children[at].scrollIntoView({ block: "nearest" });
    }
  };
  const load = async (all) => {
    items = await api("/api/items"); // fresh each time: stock changes
    if (document.activeElement !== input) return;
    draw(all);
    open(true);
  };
  const reveal = () => { input.select(); load(true).catch(() => {}); };
  input.addEventListener("focus", reveal);
  input.addEventListener("click", () => { if (list.hidden) reveal(); });
  input.addEventListener("input", () => { at = -1; if (items.length) { draw(); open(true); } else load().catch(() => {}); });
  input.addEventListener("blur", () => open(false));
  input.addEventListener("keydown", (e) => {
    if (e.key === "Escape") open(false);
    else if ((e.key === "ArrowDown" || e.key === "ArrowUp") && shown.length) {
      e.preventDefault();
      if (list.hidden) { open(true); }
      at = (at + (e.key === "ArrowDown" ? 1 : at < 0 ? 0 : -1) + shown.length) % shown.length;
      draw(input.selectionStart === 0 && input.selectionEnd === input.value.length);
    } else if (e.key === "Enter" && !list.hidden && at >= 0) {
      e.preventDefault();
      choose(shown[at]);
    }
  });
  // A full item name typed out, then Find, means that item.
  form.addEventListener("submit", (e) => {
    const exact = items.find((i) => letters(i.name) === letters(input.value));
    if (exact) { e.preventDefault(); choose(exact); }
  });
}
itemPicker();

// Reload on any change, and every 15 s so ages and stalled flags move on.
// Pages that alert people (alerts = true) report back once the alert is on screen.
function live(refresh, alerts, onTiming, onTracking) {
  const connect = () => {
    const socket = new WebSocket((location.protocol === "https:" ? "wss://" : "ws://") + location.host + "/ws");
    socket.onmessage = async (event) => {
      const message = JSON.parse(event.data);
      if (message.metrics) { // a new timing changes only the pages that show timings
        if (onTiming) await onTiming();
        return;
      }
      if (message.tracking) { // something moved between gateways
        if (onTracking) await onTracking();
        return;
      }
      await refresh();
      if (alerts && message.alert && !document.hidden) {
        // Browsers only allow vibration after the first tap on the page.
        if (location.pathname === "/runner" && navigator.userActivation?.hasBeenActive) navigator.vibrate?.(200);
        show("Transfer alert: the list below has changed.");
        if (network()) socket.send(JSON.stringify({ ack: message.id, network: network() }));
      }
    };
    socket.onopen = () => refresh(); // catch up after a dropped connection
    socket.onclose = () => setTimeout(connect, 3000);
  };
  connect();
  setInterval(refresh, 15000);
}
