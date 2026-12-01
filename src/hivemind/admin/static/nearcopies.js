// Hivemind admin panel: near copies (ADR 0173), the list behind the echo rate.
//
// Recent writes that have an earlier active memory at cosine 0.9 or more,
// newest first, each beside the memory it echoes. Observation only: the
// operator opens either memory in the drawer and withdraws one there.
// Summaries and names are written by agents: plain text only.

import { api, h, link, state, guarded, parseHash, fleetName, agentHref, fmtAgo, fmtTime } from "./core.js";
import { openEntry } from "./drawer.js";
import { pagedTable } from "./lists.js";
import { column } from "./csv.js";

export const NEAR_COPIES_ID = "near-copies";
const HEADERS = ["Newer memory", "Earlier near copy", "Cosine"];
const NEAR_FLEET = "near_fleet";

const cosineText = (cosine) => cosine.toFixed(3);
const scopeText = (m) => (m.fleet_id ? `${m.scope} · ${fleetName(m.fleet_id)}` : m.scope);

function memoryCell(memory, onOpen, sameAuthor) {
  const href = agentHref(memory.author);
  return h("td", { class: "cell-summary" },
    h("button", { type: "button", class: "linklike summary-text", text: memory.summary, onclick: () => onOpen(memory.id) }),
    h("div", { class: "muted small" },
      href ? link(memory.author, href, { class: "link" }) : memory.author,
      sameAuthor ? [" ", h("span", { class: "badge badge-muted", title: "The same author wrote both", text: "same author" })] : null,
      ` · ${scopeText(memory)} · `,
      h("span", { title: fmtTime(memory.created_at), text: fmtAgo(memory.created_at) })));
}

/** One near copy: the newer memory, the earlier one it echoes, and their cosine. */
export function nearCopyRow(row, onOpen) {
  const sameAuthor = row.newer.author === row.earlier.author;
  return h("tr", {},
    memoryCell(row.newer, onOpen, false),
    memoryCell(row.earlier, onOpen, sameAuthor),
    h("td", { class: "num nowrap", text: cosineText(row.cosine) }));
}

const memoryColumns = (side) => [
  column(`${side}_id`, (r) => r[side].id), column(`${side}_summary`, (r) => r[side].summary), column(`${side}_author`, (r) => r[side].author),
  column(`${side}_scope`, (r) => r[side].scope), column(`${side}_fleet`, (r) => (r[side].fleet_id ? fleetName(r[side].fleet_id) : "")),
  column(`${side}_created_at`, (r) => r[side].created_at),
];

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
  const list = pagedTable({
    headers: HEADERS,
    fetchPage: ({ limit, offset, fresh }) => {
      if (fresh || !applied) { applied = fleet.value; syncHash({ [NEAR_FLEET]: applied }); }
      return guarded(() => api("GET", "admin/near-copies", { query: { fleet_id: applied, limit, offset } }));
    },
    renderRow: (row) => nearCopyRow(row, (id) => openEntry(id, () => list.load(true))),
    emptyText: "No near copies among the newest writes.",
    statusText: (n) => `${n} shown, newest first`,
    csv: { columns: [...memoryColumns("newer"), ...memoryColumns("earlier"), column("cosine")], name: "near-copies", key: (r) => `${r.newer.id}:${r.earlier.id}` },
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
