"use strict";
async function render() {
  const s = await loadState();
  const name = (k) => (k && s.locations[k] ? s.locations[k].name : k || "");
  const item = (k) => s.items[k].name;
  const has = (loc) => s.batches.some((b) => b.location === loc && b.simulated);

  const cards = Object.entries(s.locations).filter(([, l]) => l.kind !== "transit").map(([key, l]) => {
    const trolley = s.trolleys[key];
    const problems = trolley ? trolley.items.filter((i) => i.status !== "ok") : [];
    const colour = !trolley ? "" : COLOURS[trolley.state] || "";
    return el("div", { class: "card edge-" + (colour || "plain") },
      el("strong", {}, l.name), " ", sim(has(key)),
      el("div", {}, trolley ? statusTag(trolley.state) : null, l.stale ? tag("stale", "amber") : null,
        " ", age(l.age_hours)),
      trolley && trolley.signoff ? el("div", {}, "Signed by " + trolley.signoff.who) : null,
      problems.map((i) => el("div", {}, item(i.item) + " " + i.present + "/" + i.required + " ",
        i.flags.map(statusTag))));
  });

  const alerts = Object.entries(s.trolleys).flatMap(([loc, t]) => t.items.filter((i) => i.forecast.alert).map((i) => {
    const f = i.forecast;
    return [name(loc), item(i.item), f.usable + " usable, " + f.required + " required",
      f.rate.toFixed(2) + " per day", percent(f.probability),
      el("span", {}, f.basis, f.includes_simulated ? tag("includes simulated", "sim") : null)];
  }));

  const stalled = s.transfers.filter((t) => t.stalled).map((t) => [name(t.source), name(t.destination),
    when(t.dispatched_at), el("span", {}, t.lines.map((l) => l.qty + " × " + item(l.item)).join(", "), " ", sim(t.simulated))]);

  const moves = s.expiry_moves.map((m) => [item(m.item) + " lot " + m.lot, m.qty, m.expiry, name(m.from) + " → " + name(m.to),
    percent(m.chance_used_here) + " → " + percent(m.chance_used_there),
    el("button", { onclick: (event) => act(async () => {
      event.target.disabled = true; // a double click must not request twice
      const lines = [{ item: m.item, qty: m.qty }];
      const person = who();
      await post("/api/transfers", { source: m.replacement_from, destination: m.from, lines, who: person });
      await post("/api/transfers", { source: m.from, destination: m.to, lines, who: person });
      await render();
    }, "Two transfers requested. Send the replacement first.") }, "Approve")]);

  const usage = Object.keys(s.items).map((key) => [item(key), ...Object.keys(s.trolleys).map((w) =>
    s.usage.find((u) => u.item === key && u.location === w).used)]);

  const content = document.getElementById("content");
  const typing = document.activeElement && document.activeElement.id === "who";
  if (typing) return;
  const trolleys = Object.values(s.trolleys);
  const stat = (title, n, colour) => el("div", { class: "stat edge-" + (n ? colour : "green") },
    el("span", { class: "muted" }, title), el("strong", {}, String(n)));
  content.replaceChildren(
    el("div", { class: "stats" },
      stat("Trolleys not ready", trolleys.filter((t) => t.state !== "ready").length, "amber"),
      stat("Shortage alerts", alerts.length, "amber"),
      stat("Stalled transfers", stalled.length, "red"),
      stat("No safe source", s.escalations.length, "red")),
    el("div", { class: "cards" }, cards),
    nameField(),
    panel("Shortage risk (statistical forecast, next 24 h)",
      table(["Location", "Item", "Stock", "Use rate", "Chance short", "Rate is"], alerts, "No shortage alerts.")),
    panel("No safe source: escalate",
      table(["Location", "Item", "Units"], s.escalations.map((e) => [name(e.location), item(e.item), e.qty]), "None.")),
    panel("Stalled transfers", table(["From", "To", "Sent", "Items"], stalled, "None.")),
    panel("Move before expiry (suggestions)",
      table(["Batch", "Units", "Expires", "Move", "Chance used", ""], moves, "No suggestions.")),
    panel("Pharmacy cover", table(["Item", "Usable", "Days of cover"], s.pharmacy_cover.map((c) => [item(c.item), c.usable,
      el("span", {}, c.days_of_cover == null ? "no use rate" : c.days_of_cover.toFixed(1), c.warn ? tag("below 7 days", "red") : null)]))),
    panel("Units used in the last " + s.usage_window_days + " days",
      el("p", { class: "muted" }, sim(true), " Includes seeded history. Transfers and corrections are not counted."),
      table(["Item", ...Object.keys(s.trolleys).map(name)], usage)),
    panel("Recent movement", table(["When", "What", "Item", "Qty", "From → to", "Who"], s.events.map((e) => [when(e.ts),
      el("span", {}, e.type.replace("_", " "), e.reason ? " (" + e.reason + ")" : "", sim(e.simulated)),
      item(e.item) + (e.lot ? " " + e.lot : ""), e.qty, name(e.from) + (e.to ? " → " + name(e.to) : ""), e.who]), "Nothing yet.", true)),
    el("p", {}, el("button", { onclick: () => {
      if (confirm("Erase everything and load the simulated starting scene?"))
        act(async () => { await post("/api/demo/reset"); await render(); }, "Demo scene reset.");
    } }, "Reset demo")));
}
act(render);
live(() => render().catch((e) => show(e.message, true)), true);
