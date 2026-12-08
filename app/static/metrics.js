"use strict";
function accuracy(a) {
  if (!a) return el("p", {}, "Not yet measured.");
  const t = a.totals;
  return el("div", {},
    el("p", {}, "Measured " + when(a.measured_at) + " on " + a.photos + " photo(s) of printed prop labels, " +
      t.labels + " labels."),
    table(["Correct", "Wrong", "Name read, lot or date missing", "Unread"],
      [[t.correct, t.wrong ? tag(String(t.wrong), "red") : 0, t.incomplete, t.unread]]),
    el("p", {}, "Wrong reads: " + t.wrong_name + " name, " + t.wrong_detail + " lot or date."),
    el("p", {}, a.limit));
}

async function render() {
  await loadState();
  const m = await api("/api/metrics");
  const recent = m.timings.slice(-10).reverse().map((t) => [new Date(t.ts).toLocaleTimeString(), t.network_label,
    KINDS[t.kind] || t.kind, amount(t.kind, t.value)]);
  document.getElementById("content").replaceChildren(
    m.recording ? "" : el("p", { class: "notice" },
      "This server is not recording timings. They are taken on the hosted HTTPS server only."),
    panel("Timings per network, live",
      el("p", { class: "muted" }, "Updated " + new Date().toLocaleTimeString() +
        ". The tester picks the label; a web page cannot detect 5G. Good ward Wi-Fi could also do this."),
      timingTable(m, Object.keys(KINDS))),
    panel("Latest samples", table(["Time", "Network", "Measure", "Value"], recent, "No samples yet.")),
    panel("Label reading accuracy", accuracy(m.reading_accuracy)));
}
act(render);
const redraw = () => render().catch((e) => show(e.message, true));
live(redraw, false, redraw);
