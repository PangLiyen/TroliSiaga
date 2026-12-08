"use strict";
// What to carry, from where, to where. The runner never marks a delivery arrived:
// only a photo of the drawer at the destination does that.
async function render() {
  const s = await loadState();
  if (document.activeElement && document.activeElement.id === "who") return;
  const name = (k) => s.locations[k].name;
  const short = (t) => t.lines.filter((l) => (s.trolleys[t.destination]?.items || [])
    .some((i) => i.item === l.item && i.flags.includes("short"))).map((l) => s.items[l.item].name);
  const heard = (t) => s.tracking.assets.find((a) => a.asset === "transfer:" + t.id);
  const drawers = (t) => [...new Set(t.lines.map((l) => s.items[l.item].drawer))].sort().join(" and ");

  const rank = (t) => (t.stalled ? 0 : short(t).length ? 1 : 2);
  const tasks = s.transfers.filter((t) => t.status === "picked" || t.status === "in_transit")
    .sort((a, b) => rank(a) - rank(b) || a.walk_minutes - b.walk_minutes || a.id - b.id);
  const waiting = s.transfers.filter((t) => t.status === "requested");

  const card = (t) => {
    const urgent = short(t);
    const at = heard(t);
    return el("article", { class: "task edge-" + (t.stalled ? "red" : urgent.length ? "amber" : "plain") },
      el("div", {}, t.stalled ? tag("stalled", "red") : null, urgent.length ? tag("urgent", "amber") : null,
        tag(t.status === "picked" ? "ready to collect" : "on the way", ""), sim(t.simulated),
        el("span", { class: "muted" }, " #" + t.id + " · about " + t.walk_minutes + " min walk")),
      el("div", { class: "route" },
        el("div", {}, el("span", { class: "muted" }, "Collect from"), el("strong", {}, name(t.source))),
        el("div", {}, el("span", { class: "muted" }, "Take to"), el("strong", {}, name(t.destination)))),
      urgent.length ? el("p", {}, name(t.destination) + " is short of " + urgent.join(", ") + ".") : null,
      el("ul", {}, t.units.map((u) => el("li", {}, u.qty + " × " + s.items[u.item].name + " " + s.items[u.item].strength +
        ", lot " + u.lot + ", expires " + u.expiry))),
      at && at.zone ? el("p", { class: "muted" }, "Last heard in " + at.zone + ", " + at.seconds_ago + " s ago ", sim(at.simulated)) : null,
      t.status === "picked"
        ? el("button", { class: "primary wide", onclick: () => act(async () => {
          await post("/api/transfers/" + t.id + "/status", { status: "in_transit", who: who() });
          await render();
        }, "On the way. Ask the ward to photograph the drawer when you hand over.") }, "Collected, on my way")
        : el("p", { class: "handover" }, "At " + name(t.destination) + ", ask staff to photograph drawer " + drawers(t) +
          ". That photo confirms arrival."));
  };

  document.getElementById("content").replaceChildren(nameField(),
    el("p", { class: "muted", role: "status" }, tasks.length ? tasks.length + " delivery task(s), most urgent first." : "No deliveries to carry right now."),
    el("div", { class: "cards" }, tasks.map(card)),
    waiting.length ? panel("Waiting for the pharmacy", el("ul", {}, waiting.map((t) => el("li", {},
      "#" + t.id + " " + name(t.source) + " → " + name(t.destination) + ": " +
      t.lines.map((l) => l.qty + " × " + s.items[l.item].name).join(", "))))) : "");
}
const redraw = () => render().catch((e) => show(e.message, true));
act(render);
live(redraw, true, null, redraw);
