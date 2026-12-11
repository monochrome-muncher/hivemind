// Hivemind near-copy rows (ADR 0173, ADR 0199): the table behind the echo rate.
//
// Shared with the portal (imports nothing admin-specific): the page passes how
// to read a page, how to name a fleet, whether an author links anywhere and
// what opens a memory. Recent writes that have an earlier active memory at
// cosine 0.9 or more, newest first, each beside the memory it echoes.
// Observation only. Summaries and names are written by agents: plain text only.

import { h, link, fmtAgo, fmtTime } from "./ui.js";
import { pagedTable } from "./lists.js";
import { column } from "./csv.js";

const HEADERS = ["Newer memory", "Earlier near copy", "Cosine"];

const cosineText = (cosine) => cosine.toFixed(3);

function memoryCell(memory, { onOpen, fleetName, authorHref }, sameAuthor) {
  const href = authorHref(memory.author);
  const scope = memory.fleet_id ? `${memory.scope} · ${fleetName(memory.fleet_id)}` : memory.scope;
  return h("td", { class: "cell-summary" },
    h("button", { type: "button", class: "linklike summary-text", text: memory.summary, onclick: () => onOpen(memory.id) }),
    h("div", { class: "muted small" },
      href ? link(memory.author, href, { class: "link" }) : memory.author,
      sameAuthor ? [" ", h("span", { class: "badge badge-muted", title: "The same author wrote both", text: "same author" })] : null,
      ` · ${scope} · `,
      h("span", { title: fmtTime(memory.created_at), text: fmtAgo(memory.created_at) })));
}

/** One near copy: the newer memory, the earlier one it echoes, and their cosine. */
export function nearCopyRow(row, options) {
  const sameAuthor = row.newer.author === row.earlier.author;
  return h("tr", {},
    memoryCell(row.newer, options, false),
    memoryCell(row.earlier, options, sameAuthor),
    h("td", { class: "num nowrap", text: cosineText(row.cosine) }));
}

const memoryColumns = (side, fleetName) => [
  column(`${side}_id`, (r) => r[side].id), column(`${side}_summary`, (r) => r[side].summary), column(`${side}_author`, (r) => r[side].author),
  column(`${side}_scope`, (r) => r[side].scope), column(`${side}_fleet`, (r) => (r[side].fleet_id ? fleetName(r[side].fleet_id) : "")),
  column(`${side}_created_at`, (r) => r[side].created_at),
];

/**
 * The near-copy table. `fetchPage({ limit, offset, fresh })` reads one page,
 * `onOpen(id)` opens a memory, `authorHref(name)` is a link target or null.
 */
export function nearCopyTable({ fetchPage, onOpen, fleetName, authorHref = () => null, emptyText, csvName = "near-copies" }) {
  const options = { onOpen, fleetName, authorHref };
  return pagedTable({
    headers: HEADERS,
    fetchPage,
    renderRow: (row) => nearCopyRow(row, options),
    emptyText,
    statusText: (n) => `${n} shown, newest first`,
    csv: { columns: [...memoryColumns("newer", fleetName), ...memoryColumns("earlier", fleetName), column("cosine")], name: csvName, key: (r) => `${r.newer.id}:${r.earlier.id}` },
  });
}
