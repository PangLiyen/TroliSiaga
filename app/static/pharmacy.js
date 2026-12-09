"use strict";
async function render() {
  const s = await loadState();
  if (document.activeElement && document.activeElement.id === "who") return;
  const name = (k) => s.locations[k].name;
  const order = { requested: 0, picked: 1, in_transit: 2, arrived: 3 };
  const step = (t, status, label) => el("button", { class: "primary", onclick: () => act(async () => {
    await post("/api/transfers/" + t.id + "/status", { status, who: who() });
    await render();
  }) }, label);

  const card = (t) =>
    el("div", { class: "card edge-" + (t.stalled ? "red" : t.status === "arrived" ? "green" : "plain") },
      el("strong", {}, "#" + t.id + " " + name(t.source) + " → " + name(t.destination)), " ", sim(t.simulated),
      el("div", {}, tag(t.status.replace("_", " "), t.status === "arrived" ? "green" : ""),
        t.stalled ? tag("stalled", "red") : null,
        t.auto_reserved && t.status === "picked" ? tag("reserved by agent", "green") : null),
      t.auto_reserved && t.status === "picked" ? el("p", {}, "Put these lots out for the runner.") : null,
      el("ul", {}, t.lines.map((l) => el("li", {}, l.qty + " × " + s.items[l.item].name + " " + s.items[l.item].strength))),
      t.units.map((u) => el("div", {}, "Take lot " + u.lot + ", expires " + u.expiry + ", " + u.qty + " unit(s)" +
        (u.drawer ? " from drawer " + u.drawer : ""))),
      el("div", {}, "Requested " + when(t.requested_at) + (t.dispatched_at ? ", sent " + when(t.dispatched_at) : "")),
      t.status === "requested" ? step(t, "picked", "Approve and pick") : null,
      t.status === "picked" ? step(t, "in_transit", "Send") : null,
      t.status === "in_transit" ? el("div", {}, "Arrival is confirmed by a photo at " + name(t.destination) + ".") : null);

  const sorted = [...s.transfers].sort((a, b) => order[a.status] - order[b.status] || b.id - a.id);
  const open = sorted.filter((t) => t.status !== "arrived");
  const done = sorted.filter((t) => t.status === "arrived");
  swap(document.getElementById("content"), nameField(),
    open.length ? el("div", { class: "cards" }, open.map(card)) : el("p", {}, "No open transfers."),
    done.length ? fold("arrived", "Arrived (" + done.length + ")", el("div", { class: "cards" }, done.map(card))) : "");
}
act(render);
live(() => render().catch((e) => show(e.message, true)), true);
