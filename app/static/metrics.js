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

const KINDS = {
  photo_round_trip_ms: "Photo: sent to result shown (includes reading)",
  photo_network_ms: "Photo: round trip minus server time",
  photo_bytes: "Photo size",
  alert_delivery_ms: "Alert: sent to shown on a screen and reported back",
};
const amount = (kind, v) => kind === "photo_bytes" ? (v / 1e6).toFixed(2) + " MB" : Math.round(v) + " ms";

async function render() {
  await loadState();
  const m = await api("/api/metrics");
  const rows = Object.entries(KINDS).flatMap(([kind, label]) => m.network_labels.map((n) => {
    const s = m.summary.find((x) => x.kind === kind && x.network === n);
    return s ? [label, n, s.count, amount(kind, s.median), amount(kind, s.min) + " – " + amount(kind, s.max)]
      : [label, n, 0, "Not yet measured", ""];
  }));
  document.getElementById("content").replaceChildren(
    m.recording ? "" : el("p", { class: "notice" },
      "This server is not recording timings. They are taken on the hosted HTTPS server only."),
    el("h2", {}, "Timings per network label"),
    el("p", {}, "The tester picks the label; a web page cannot detect 5G. Good ward Wi-Fi could also do this."),
    table(["Measure", "Network", "Samples", "Median", "Range"], rows),
    el("h2", {}, "Label reading accuracy"),
    accuracy(m.reading_accuracy));
}
act(render);
