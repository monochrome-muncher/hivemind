// Hivemind admin panel: near copies (ADR 0173), the list behind the echo rate.
//
// Recent writes that have an earlier active memory at cosine 0.9 or more,
// newest first, each beside the memory it echoes. Observation only: the
// operator opens either memory in the drawer and withdraws one there.
// Summaries and names are written by agents: plain text only.

import { api, h, state, guarded, parseHash, fleetName, agentHref } from "./core.js";
import { openEntry } from "./drawer.js";
import { nearCopyTable } from "./nearcopyrows.js";

export const NEAR_COPIES_ID = "near-copies";
const NEAR_FLEET = "near_fleet";

/**
 * The near-copy list as page pieces. `syncHash(values)` keeps its fleet filter
 * in the page's hash; the echo-rate row links here with `near=1`, which also
 * scrolls to it.
 */
export function nearCopiesList(syncHash) {
  const { params } = parseHash();
  const fleet = h("select", { "aria-label": "Fleet of the newer memory" }, h("option", { value: "", text: "All fleets" }),
    state.fleets.map((f) => h("option", { value: f.id, text: f.name, selected: f.id === params.get(NEAR_FLEET) })));
  let applied = null; // the filter the list shows; later pages and an export reuse it
  const list = nearCopyTable({
    fetchPage: ({ limit, offset, fresh }) => {
      if (fresh || !applied) { applied = fleet.value; syncHash({ [NEAR_FLEET]: applied }); }
      return guarded(() => api("GET", "admin/near-copies", { query: { fleet_id: applied, limit, offset } }));
    },
    onOpen: (id) => openEntry(id, () => list.load(true)),
    fleetName,
    authorHref: agentHref,
    emptyText: "No near copies among the newest writes.",
  });
  fleet.addEventListener("change", () => list.load(true));
  const head = h("div", { class: "card", id: NEAR_COPIES_ID },
    h("div", { class: "card-head" }, h("h2", { text: "Near copies" })),
    h("div", { class: "card-body" },
      h("p", { class: "muted small", text: "The new writes behind the echo rate (the newest 200 of 30 days): each one beside the earlier active memory it is at cosine 0.9 or more with. Open either to read it, then withdraw the one that adds nothing. A write already withdrawn is counted in the rate but not listed." }),
      h("div", { class: "filters" }, fleet)));
  const wanted = params.has("near") || Boolean(fleet.value);
  return { els: [head, list.el], load: () => list.load(true), reveal: () => { if (wanted) head.scrollIntoView({ block: "start" }); } };
}
