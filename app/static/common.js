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

function table(heads, rows, empty) {
  if (!rows.length) return el("p", {}, empty || "Nothing to show.");
  return el("div", { class: "scroll" }, el("table", {},
    el("tr", {}, heads.map((h) => el("th", {}, h))),
    rows.map((cells) => el("tr", {}, cells.map((c) => el("td", {}, c))))));
}

function show(text, isError) {
  const box = document.getElementById("message");
  box.textContent = text;
  box.className = isError ? "error" : "";
  box.hidden = !text;
}

async function api(path, options) {
  const response = await fetch(path, options);
  const body = await response.json().catch(() => ({}));
  if (!response.ok) {
    const detail = typeof body.detail === "string" ? body.detail : "request failed (" + response.status + ")";
    throw new Error(detail);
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

async function networkPicker() {
  const { network_labels } = await api("/api/metrics");
  const picker = el("select", { "aria-label": "Network for timings",
    onchange: () => localStorage.setItem("network", picker.value) },
    el("option", { value: "" }, "Network: not set"),
    network_labels.map((n) => el("option", { value: n, selected: n === network() }, "Network: " + n)));
  document.querySelector("header").append(picker);
}
networkPicker().catch(() => {});

// Reload on any change, and every 15 s so ages and stalled flags move on.
// Pages that alert people (alerts = true) report back once the alert is on screen.
function live(refresh, alerts) {
  const connect = () => {
    const socket = new WebSocket((location.protocol === "https:" ? "wss://" : "ws://") + location.host + "/ws");
    socket.onmessage = async (event) => {
      const message = JSON.parse(event.data);
      await refresh();
      if (alerts && message.alert && !document.hidden) {
        show("Transfer alert: the list below has changed.");
        if (network()) socket.send(JSON.stringify({ ack: message.id, network: network() }));
      }
    };
    socket.onclose = () => setTimeout(connect, 3000);
  };
  connect();
  setInterval(refresh, 15000);
}
