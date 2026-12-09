"use strict";
const seconds = (n) => (n < 90 ? n + " s" : Math.round(n / 60) + " min");

function trackingPanel(t) {
  const heard = t.assets.some((a) => a.zone);
  return panel("Where trolleys and deliveries are",
    el("p", {}, el("strong", {}, t.reporting + " of " + t.expected), " reported in the last " + t.within_seconds + " s. ",
      el("span", { class: "muted" }, "Position only: it does not verify what is inside.")),
    heard ? table(["Tag", "Last heard in", "Heard", "In that zone", ""], t.assets.map((a) => [a.label, a.zone || "not heard",
      a.seconds_ago == null ? "never" : seconds(a.seconds_ago) + " ago",
      a.in_zone_seconds == null ? "-" : seconds(a.in_zone_seconds),
      el("span", {}, a.reporting ? tag("reporting", "green") : tag("silent", "amber"), sim(a.simulated))]))
      : el("p", { class: "muted" }, "No gateway reports yet. This prototype has no gateway hardware: run the simulator."));
}

// Units used by hour of day: one ward at a time, so each chart can be read clearly.
let hourWard = null;
function hourPanel(s, name) {
  const wards = Object.entries(s.usage_by_hour);
  if (!wards.some(([k]) => k === hourWard)) hourWard = wards[0][0];
  const w = s.usage_by_hour[hourWard];
  const top = Math.max(1, ...w.hours);
  const clock = (h) => String(h).padStart(2, "0") + ":00";
  const total = w.hours.reduce((a, b) => a + b, 0);
  const peak = w.hours.indexOf(Math.max(...w.hours));
  const tabs = el("div", { class: "segmented", role: "group", "aria-label": "Ward" }, wards.map(([key]) =>
    el("button", { "aria-pressed": String(key === hourWard), onclick: () => { hourWard = key; render().catch((e) => show(e.message, true)); } }, name(key))));
  const simulated = wards.reduce((n, [, x]) => n + x.simulated, 0);
  return panel("Use by hour of day, last " + s.usage_window_days + " days", tabs,
    el("p", { class: "muted" }, "Malaysia time. Tallest column = " + top + " unit(s) for " + name(hourWard) + ". ",
      simulated ? [sim(true), " " + w.simulated + " of these units are seeded history."] : null),
    el("figure", { class: "hours" },
      el("figcaption", {}, el("strong", {}, name(hourWard)), el("span", { class: "muted" },
        total ? total + " units · most at " + clock(peak) : "no use recorded")),
      el("div", { class: "bars big", role: "img", "aria-label": name(hourWard) + ": units used by hour of day. " + total + " in all, most at " + clock(peak) + "." },
        w.hours.map((n, h) => el("span", { title: clock(h) + ": " + n + " unit(s)" },
          el("i", { style: "height:" + (n / top * 100) + "%" })))),
      el("div", { class: "axis muted" }, ["00", "06", "12", "18", "23"].map((h) => el("span", {}, h)))),
    el("details", { id: "hour-table", open: document.getElementById("hour-table")?.open },
      el("summary", {}, "Show as a table"),
      table(["Hour", ...wards.map(([k]) => name(k))],
        Array.from({ length: 24 }, (_, h) => [clock(h), ...wards.map(([, x]) => x.hours[h])]))));
}

// Units used per item, one bar each, split by ward, longest first.
function usageChart(s, name) {
  const keys = Object.keys(s.trolleys);
  const totals = (item) => keys.map((k) => s.usage.find((u) => u.item === item && u.location === k).used);
  const rows = Object.keys(s.items).map((item) => ({ item, parts: totals(item) }))
    .map((r) => ({ ...r, sum: r.parts.reduce((a, b) => a + b, 0) })).sort((a, b) => b.sum - a.sum);
  const top = Math.max(1, ...rows.map((r) => r.sum));
  const byWard = keys.map((k, i) => rows.reduce((n, r) => n + r.parts[i], 0));
  return el("div", { class: "usage-chart" },
    el("ul", { class: "legend" }, keys.map((k, i) => el("li", {}, el("i", { class: "swatch ward" + i, "aria-hidden": "true" }), name(k) + " (" + byWard[i] + ")"))),
    rows.map((r) => el("div", { class: "usage-row" },
      el("span", { class: "usage-name" }, s.items[r.item].name),
      el("div", { class: "usage-track", role: "img", "aria-label": s.items[r.item].name + ": " + r.sum + " units. " +
        keys.map((k, i) => name(k) + " " + r.parts[i]).join(", ") + "." },
        r.parts.map((n, i) => n ? el("span", { class: "ward" + i, title: name(keys[i]) + ": " + n,
          style: "width:" + (n / top * 100) + "%" }) : null)),
      el("strong", { class: "usage-total" }, r.sum + " units"))));
}

const day = (iso) => new Date(iso).toLocaleDateString([], { weekday: "short", day: "numeric", month: "short" });

// The predictive agent: what it learned, what it will do, and when shortages are expected.
function agentPanel(s, name) {
  const p = s.prediction;
  const soon = p.rows.filter((r) => r.likely);
  const plan = p.rows.filter((r) => r.top_up);
  const best = p.tests.find((t) => t.model === p.model);
  const naive = p.tests.find((t) => !t.learns);
  const card = (r) => {
    const colour = r.likely_days === 0 ? "red" : r.likely_days <= 3 ? "amber" : "plain";
    return el("div", { class: "card edge-" + colour },
      el("div", {}, el("strong", {}, s.items[r.item].name), " · " + name(r.location)),
      el("p", { class: "big" }, r.likely_days === 0 ? "Short now"
        : "Likely short in " + (r.likely_days < 1 ? "under a day" : Math.round(r.likely_days) + " day(s)")),
      el("div", {}, r.likely_days === 0 ? r.usable + " usable, " + r.required + " required"
        : "About " + day(r.likely) + ". Restock by " + day(r.act_by) + "."),
      el("div", { class: "muted" }, r.rate.toFixed(2) + " used a day · " + percent(r.within_7_days) + " chance within 7 days" +
        (r.coming ? " · " + r.coming + " on the way" : "") + (r.expiry_matters ? " · includes expiry" : "")));
  };
  const why = (r) => r.top_up + " × " + s.items[r.item].name + " to " + name(r.location) + ": " + percent(r.within_lead) +
    " chance short within " + p.lead_days + " days (" + r.used_30_days + " used in 30 days, " + r.usable + " usable, " + r.required + " required)";
  return panel("Predictive agent",
    el("p", {}, "It learns use from the log, tests itself, and restocks before a shortage. ",
      p.includes_simulated ? [sim(true), " Learning from seeded history."] : null),
    best ? el("p", { class: "muted" }, "Using \u201c" + p.model + "\u201d, chosen by predicting the last " + p.test_days +
      " days: off by " + best.off_by.toFixed(2) + " units per item. A fixed assumed rate was off by " + naive.off_by.toFixed(2) + ".") : null,
    el("h3", {}, plan.length ? "Restock plan: " + plan.length + " item(s) at risk within " + p.lead_days + " days"
      : "Nothing to restock for the next " + p.lead_days + " days."),
    plan.length ? el("ul", {}, plan.slice(0, 4).map((r) => el("li", {}, why(r)))) : null,
    plan.length > 4 ? el("details", { id: "plan-more", open: document.getElementById("plan-more")?.open },
      el("summary", {}, plan.length - 4 + " more"), el("ul", {}, plan.slice(4).map((r) => el("li", {}, why(r))))) : null,
    plan.length ? el("div", { class: "actions" }, nameField(), el("button", { class: "primary", onclick: (event) => act(async () => {
      const person = who();
      event.target.disabled = true; // a double tap must not order twice
      const done = await post("/api/agent/restock", { who: person });
      await render();
      show(done.transfers.length ? "Reserved at the pharmacy: " + done.transfers.length + " delivery(ies) ready to collect."
        : "The pharmacy has no stock to reserve.");
    }) }, "Reserve all from pharmacy")) : null,
    el("h3", {}, "When shortages are expected"),
    soon.length ? el("div", { class: "cards" }, soon.slice(0, 6).map(card)) : el("p", {}, "No shortage expected in 30 days."),
    soon.length > 6 ? el("details", { id: "later", open: document.getElementById("later")?.open },
      el("summary", {}, soon.length - 6 + " more"), el("div", { class: "cards" }, soon.slice(6).map(card))) : null);
}

const trendPanel = (s) => fold("trends", "Weekly use trend, whole building",
  el("p", { class: "muted" }, sim(true), " Units used in each of the last four weeks, oldest first."),
  table(["Item", "3 weeks ago", "2 weeks ago", "Last week", "This week", "Trend"], s.trends.map((t) => [s.items[t.item].name,
    ...t.weeks, { rising: tag("↑ rising", "amber"), falling: tag("↓ falling"), steady: tag("→ steady") }[t.direction]])));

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

  const lastZone = (t) => s.tracking.assets.find((a) => a.asset === "transfer:" + t.id)?.zone || "not heard";
  const stalled = s.transfers.filter((t) => t.stalled).map((t) => [name(t.source), name(t.destination),
    when(t.dispatched_at), lastZone(t), el("span", {}, t.lines.map((l) => l.qty + " × " + item(l.item)).join(", "), " ", sim(t.simulated))]);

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
  const stat = (title, n, colour, target) => el("a", { class: "stat edge-" + (n ? colour : "green"), href: "#" + target },
    el("span", { class: "muted" }, title), el("strong", {}, String(n)));
  const section = (id, node) => { node.id = id; return node; };
  swap(content,
    el("div", { class: "stats" },
      stat("Trolleys not ready", trolleys.filter((t) => t.state !== "ready").length, "amber", "places"),
      stat("Shortage alerts", alerts.length, "amber", "shortage"),
      stat("Stalled transfers", stalled.length, "red", "stalled"),
      stat("No safe source", s.escalations.length, "red", "escalate")),
    section("places", el("div", { class: "cards" }, cards)),
    agentPanel(s, name),
    section("shortage", panel("Shortage risk (statistical forecast, next 24 h)",
      table(["Location", "Item", "Stock", "Use rate", "Chance short", "Rate is"], alerts, "No shortage alerts."))),
    section("escalate", panel("No safe source: escalate",
      table(["Location", "Item", "Units"], s.escalations.map((e) => [name(e.location), item(e.item), e.qty]), "None."))),
    section("stalled", panel("Stalled transfers", table(["From", "To", "Sent", "Last heard in", "Items"], stalled, "None."))),
    trendPanel(s),
    trackingPanel(s.tracking),
    hourPanel(s, name),
    panel("Move before expiry (suggestions)", moves.length && !s.prediction.rows.some((r) => r.top_up) ? nameField() : null,
      table(["Batch", "Units", "Expires", "Move", "Chance used", ""], moves, "No suggestions.")),
    fold("cover", "Pharmacy cover" + (s.pharmacy_cover.some((c) => c.warn) ? " (low stock)" : ""), table(["Item", "Usable", "Days of cover"], s.pharmacy_cover.map((c) => [item(c.item), c.usable,
      el("span", {}, c.days_of_cover == null ? "no use rate" : c.days_of_cover.toFixed(1), c.warn ? tag("below 7 days", "red") : null)]))),
    fold("used", "Units used in the last " + s.usage_window_days + " days, by item",
      el("p", { class: "muted" }, sim(true), " Includes seeded history. Sorted from most used to least used. Transfers and corrections are not counted."),
      usageChart(s, name),
      el("details", { id: "usage-table", open: document.getElementById("usage-table")?.open },
        el("summary", {}, "Show as a table"), table(["Item", ...Object.keys(s.trolleys).map(name)], usage))),
    fold("movement", "Recent movement", table(["When", "What", "Item", "Qty", "From → to", "Who"], s.events.map((e) => [when(e.ts),
      el("span", {}, e.type.replace("_", " "), e.reason ? " (" + e.reason + ")" : "", sim(e.simulated)),
      item(e.item) + (e.lot ? " " + e.lot : ""), e.qty, name(e.from) + (e.to ? " → " + name(e.to) : ""), e.who]), "Nothing yet.")),
    el("p", {}, el("button", { onclick: () => {
      if (confirm("Erase everything and load the simulated starting scene?"))
        act(async () => { await post("/api/demo/reset"); await render(); }, "Demo scene reset.");
    } }, "Reset demo")));
}
act(render);
const redraw = () => render().catch((e) => show(e.message, true));
live(redraw, true, null, redraw);
