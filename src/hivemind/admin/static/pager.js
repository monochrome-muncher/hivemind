// Hivemind front-end kit: paging a list that is already in memory.
//
// `pageWindow` is pure; `pager` is the "x–y of n" line with Previous and Next. Lists of
// agents render one window at a time, so a flood of registrations never becomes thousands of rows.

import { h, fmtNum } from "./ui.js";

export const PAGE_SIZE = 50;

/** Which rows of `total` page `page` shows: the page is clamped into range, `end` is exclusive. */
export function pageWindow(total, page, size = PAGE_SIZE) {
  const last = Math.max(0, Math.ceil(total / size) - 1);
  const current = Math.min(Math.max(0, page), last);
  const start = current * size;
  return { page: current, start, end: Math.min(total, start + size), last };
}

/** The pager under a list, or null when everything fits on one page. `onPage(n)` asks for page n. */
export function pager(total, span, onPage) {
  if (span.last === 0) return null;
  return h("div", { class: "pager" },
    h("span", { class: "muted small", "aria-live": "polite", text: `${fmtNum(span.start + 1)}–${fmtNum(span.end)} of ${fmtNum(total)}` }),
    h("button", { type: "button", class: "btn btn-sm", text: "Previous", disabled: span.page === 0, onclick: () => onPage(span.page - 1) }),
    h("button", { type: "button", class: "btn btn-sm", text: "Next", disabled: span.page === span.last, onclick: () => onPage(span.page + 1) }));
}
