// Hivemind front-end kit: the tag directory both the admin panel and the agent portal show.
//
// One compact table of topic tags with their counts (memories, newest memory date, flagged, open
// questions), a box that narrows it and, where the page offers fleets, a fleet choice. It knows no
// route and no key: the page passes what loads the rows and where a row links to. Counts only, no
// authors and no helpful ratings (ADR 0174).

import { h, link, table, viewHref, fmtDate, fmtNum } from "./ui.js";

const stem = (tag) => tag.toLowerCase().replace(/[-_]/g, "").replace(/s$/, "");

/**
 * Whether two different tags may name one topic: equal after lowercasing and dropping "-", "_" and a
 * trailing "s", or one a prefix of the other (at least 4 characters, at least 2 shorter). A hint
 * for a person to judge, never an action.
 */
export function maySameTopic(a, b) {
  if (a === b) return false;
  const [short, long] = [stem(a), stem(b)].sort((x, y) => x.length - y.length);
  return short === long || (short.length >= 4 && long.startsWith(short) && long.length - short.length >= 2);
}

/** For each tag of `rows`, the other tags that may be the same topic (only tags that have any are keys). */
export function sameTopicIndex(rows) {
  const index = new Map();
  rows.forEach((row, i) => {
    for (const other of rows.slice(i + 1)) {
      if (!maySameTopic(row.tag, other.tag)) continue;
      index.set(row.tag, [...(index.get(row.tag) || []), other.tag]);
      index.set(other.tag, [...(index.get(other.tag) || []), row.tag]);
    }
  });
  return index;
}

/** The rows whose tag contains `text` (case-insensitive); all of them for an empty box. */
export const narrowTags = (rows, text) => {
  const needle = String(text || "").trim().toLowerCase();
  return needle ? rows.filter((row) => row.tag.toLowerCase().includes(needle)) : rows;
};

const FETCH_LIMIT = 500;

/**
 * The directory. `fetchRows(fleetId, limit)` resolves to the API's rows (or undefined after a
 * sign-out); a tag links to the page `view` with the hash filters `rowFilters(tag, fleetId)` (an in-panel
 * route, built by ui.js's `viewHref`, never from the rows); `fleets` ([{id, name}]) adds the fleet
 * choice. Returns `{ el, load }`.
 */
export function tagDirectory({ fetchRows, view, rowFilters, fleets = null, emptyText = "No tags yet." }) {
  const box = h("input", { type: "search", placeholder: "Narrow the tags…", "aria-label": "Narrow the tags" });
  const fleet = fleets ? h("select", { "aria-label": "Fleet" }, h("option", { value: "", text: "All fleets" }),
    fleets.map((f) => h("option", { value: f.id, text: f.name }))) : null;
  const status = h("p", { class: "muted small", role: "status" });
  const body = h("div", {});
  let rows = [];
  let same = new Map();

  const paint = () => {
    const shown = narrowTags(rows, box.value);
    const hint = (tag) => (same.has(tag)
      ? h("div", { class: "muted small", title: "Tags that look alike; a person decides whether they are one topic" },
        "may be the same topic: ", same.get(tag).join(", "))
      : null);
    const num = (n) => h("td", { class: n ? "num" : "num muted", text: fmtNum(n) });
    status.textContent = rows.length === FETCH_LIMIT ? `The ${FETCH_LIMIT} tags with the most memories.`
      : `${shown.length} of ${rows.length} tags`;
    body.replaceChildren(table(
      ["Tag", h("th", { class: "num", text: "Memories" }), h("th", { class: "num", title: "Memory date of the newest one", text: "Newest" }),
        h("th", { class: "num", title: "Memories with a stale or wrong report", text: "Flagged" }),
        h("th", { class: "num", title: "Memories also tagged open-question", text: "Open questions" })],
      shown.map((row) => h("tr", {},
        h("td", {}, link(row.tag, viewHref(view, rowFilters(row.tag, fleet ? fleet.value : ""))), hint(row.tag)),
        num(row.active), h("td", { class: "num", text: fmtDate(row.newest) }), num(row.flagged), num(row.open_questions))),
      rows.length ? "No tag matches." : emptyText));
  };

  const load = async () => {
    const fetched = await fetchRows(fleet ? fleet.value : "", FETCH_LIMIT);
    if (!fetched) return;
    rows = fetched;
    same = sameTopicIndex(rows);
    paint();
  };

  box.addEventListener("input", paint);
  if (fleet) fleet.addEventListener("change", load);
  const el = h("div", { class: "tag-directory" }, h("div", { class: "filters" }, box, fleet), status, body);
  return { el, load };
}
