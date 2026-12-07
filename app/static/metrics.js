"use strict";
async function render() {
  await loadState();
  const m = await api("/api/metrics");
  document.getElementById("content").replaceChildren(
    el("h2", {}, "Timings per network label"),
    table(["When", "Kind", "Value", "Network"], m.timings.map((t) => [when(t.ts), t.kind, t.value, t.network_label]),
      "Not yet measured."),
    el("h2", {}, "Label reading accuracy"),
    el("p", {}, "Not yet measured."));
}
act(render);
