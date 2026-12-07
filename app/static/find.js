"use strict";
const params = new URLSearchParams(location.search);
const query = params.get("q") || "";
document.querySelector("header input[name=q]").value = query;

async function render() {
  const s = await loadState();
  const name = (k) => s.locations[k].name;
  const here = localStorage.getItem("here") || "";
  const picker = el("select", { id: "here", onchange: (e) => { localStorage.setItem("here", e.target.value); act(render); } },
    el("option", { value: "" }, "choose…"),
    Object.keys(s.drawers).map((k) => el("option", { value: k, selected: k === here }, name(k))));
  const found = query ? await api("/api/find?q=" + encodeURIComponent(query) + "&here=" + encodeURIComponent(here)) : null;

  const groups = (found ? found.groups : []).map((g, position) => {
    // Only the best-matching item is ever suggested, never a look-alike listed below it.
    const best = position === 0 ? g.results.findIndex((r) => r.usable) : -1;
    return el("section", {},
      position === 1 ? el("p", { class: "notice" }, "Different items with similar names:") : null,
      el("h2", {}, g.name + " " + g.strength, g.exact ? null : tag("check the name", "amber")),
      table(["Where", "Units", "Expiry", "Last verified", "Walk", "Notes"], g.results.map((r, i) => [
        el("span", {}, name(r.location) + (r.drawer ? (r.drawer === "shelf" ? ", shelf" : ", drawer " + r.drawer) : ""),
          i === best ? tag("go here", "green") : null, sim(r.simulated)),
        r.qty, r.expiry || "not read",
        el("span", {}, when(r.last_verified) + " (" + age(r.age_hours) + ")", r.stale ? tag("stale", "amber") : null),
        r.walk_minutes == null ? "-" : r.walk_minutes + " min",
        el("span", {}, r.expired ? tag("expired: do not use", "red") : null, r.verified ? null : tag("unverified", "amber"),
          r.held ? tag("held for transfer", "amber") : null, r.in_transit ? tag("in transit", "amber") : null),
      ]), "No stock recorded. That does not mean none exists: it has not been scanned."));
  });

  document.getElementById("content").replaceChildren(
    el("label", {}, "I am at ", picker),
    !query ? el("p", {}, "Type an item name in the search box above.")
      : groups.length ? el("div", {}, groups) : el("p", {}, "No item on the list matches “" + query + "”."));
}
act(render);
live(() => { if (!document.activeElement || document.activeElement.id !== "here") render().catch((e) => show(e.message, true)); });
