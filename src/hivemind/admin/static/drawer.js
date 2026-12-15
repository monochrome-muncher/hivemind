// Hivemind front-end kit: the memory detail drawer (ADR 0043).
//
// Entries are written by agents: everything here is untrusted DATA. It is
// shown as plain text (CSS white-space: pre-wrap keeps newlines), never as
// markdown or HTML, and no link is ever built from entry data: a source's
// ref is shown as text, and links to other entries open this drawer.
//
// The drawer knows no route and no key: the app hands it how to fetch an
// entry, whether and how one may be withdrawn, and where the author, fleet
// and feedback links go (configureDrawer). Without a withdraw function there
// is no Withdraw button; without an href function that item is plain text.
// Restoring a withdrawn memory is the same: only the admin side passes
// restoreEntry, so the agent portal never shows it (ADR 0124).
// Likewise the pin hooks (pinStatus, pinEntry, unpinEntry): without pinStatus
// the drawer shows no pin controls (ADR 0116). Redacting a withdrawn memory
// (ADR 0125) is likewise offered only when the app passes redactEntry: the
// admin panel does, the agent portal never does. Moving a fleet memory to
// `self` (ADR 0145) needs moveToSelf, and canMoveToSelf decides who sees it.
// Dismissing the flags on an active memory (ADR 0193) needs dismissFlags, and
// canDismissFlags decides who sees it: the admin passes it for every memory, the
// agent portal only for what its key may keep (ADR 0197). Undoing that dismissal (ADR 0203)
// needs undoDismissFlags under the same canDismissFlags; the admin's entry read carries
// flags_dismissed, the portal passes fetchFlagDismissal to read it.

import {
  $, h, toast, openModal, closeModal, fmtTime, fmtAgo, kindBadge, stateBadge, copyText, link, verdictBadge, chipButton, typedConfirm, plural,
} from "./ui.js";

const config = {
  fetchEntry: async () => { throw new Error("The memory drawer is not configured."); },
  withdrawEntry: null, // (id, reason) => truthy when done
  canWithdraw: () => true, // (entry) => whether to offer Withdraw
  canMoveToSelf: () => true, // (entry) => whether to offer Move to self
  reasonRequired: false, // whether a withdrawal needs a reason
  redactEntry: null, // (id, reason, confirm) => the answer ({feedback_notes, flag_notes}) when done
  restoreEntry: null, // (id, reason) => truthy when restored; without it there is no Restore button
  dismissFlags: null, // (id, reason) => truthy when dismissed; without it there is no "Keep it" button
  canDismissFlags: () => true, // (entry) => whether to offer Keep it
  undoDismissFlags: null, // (id, reason, at) => truthy when undone; without it there is no "Undo…" button
  fetchFlagDismissal: null, // async (id) => {at, reason} | null, for an entry read that lacks flags_dismissed
  moveToSelf: null, // (id, reason) => the answer ({earlier_versions, unpinned}) when moved
  pinStatus: null, // async (entry) => "pinnable" | "pinned" | null (no pin controls)
  pinEntry: null, // (id) => truthy when pinned
  unpinEntry: null, // (id) => the answer ({removed}) when done
  pinNote: "", // a line shown under the pin button
  fleetName: (id) => id,
  authorHref: () => null,
  fleetHref: () => null,
  feedbackHref: () => null, // (entryId, entry) => link to every verdict on the entry
};

/** Set how the drawer reads, withdraws and links (see the module comment). */
export function configureDrawer(options) {
  Object.assign(config, options);
}

const maybeLink = (text, href) => (href ? link(text, href) : h("span", { text }));

let onChange = () => {};
let chipActions = {}; // {onTag, onEntity}: what a click on a tag or entity chip does
let showToken = 0; // only the latest show() renders
const stack = []; // ids opened in a chain, so "Back" works

/**
 * Open the drawer on an entry. `changed` runs after a withdraw. With `onTag(name)` and
 * `onEntity(name)` the tag and entity chips are buttons that close the drawer and call them.
 */
export function openEntry(id, changed, { onTag = null, onEntity = null } = {}) {
  onChange = changed || (() => {});
  chipActions = { onTag, onEntity };
  stack.push(id);
  return show(id);
}

export function closeDrawer() {
  showToken++; // a response still in flight must not reopen content
  stack.length = 0;
  $("drawer").hidden = true;
  $("drawer-backdrop").hidden = true;
  document.body.classList.remove("drawer-open");
  $("drawer-body").replaceChildren();
}

export function initDrawer() {
  $("drawer-close").addEventListener("click", closeDrawer);
  $("drawer-backdrop").addEventListener("click", closeDrawer);
  document.addEventListener("keydown", (event) => {
    if (event.key === "Escape" && !$("drawer").hidden && !$("modal").open) closeDrawer();
  });
}

// A chip that filters by `name` when the app handles it, else plain text.
const drawerChip = (text, name, onPick, title) => (onPick
  ? chipButton(text, () => { closeDrawer(); onPick(name); }, { title: title || `Only memories with ${name}` })
  : h("span", { class: "chip", title, text }));

const entryButton = (item, text) => h("button", {
  type: "button", class: "linklike", text, onclick: () => openEntry(item.id, onChange, chipActions),
});

function related(title, items, emptyText) {
  return h("section", { class: "drawer-sec" },
    h("h3", { text: title }),
    items && items.length
      ? h("ul", { class: "rel-list" }, items.map((e) => h("li", {},
        kindBadge(e.kind), " ", entryButton(e, e.summary), " ",
        e.state && e.state !== "active" ? stateBadge(e.state) : null,
        h("span", { class: "muted small", text: ` ${e.author || ""}` }))))
      : h("p", { class: "muted small", text: emptyText }));
}

function dl(pairs) {
  return h("dl", { class: "meta" }, pairs.filter(Boolean).flatMap(([k, v]) => [h("dt", { text: k }), h("dd", {}, v)]));
}

async function show(id) {
  const mine = ++showToken;
  const drawer = $("drawer");
  const body = $("drawer-body");
  drawer.hidden = false;
  $("drawer-backdrop").hidden = false;
  document.body.classList.add("drawer-open");
  body.replaceChildren(h("p", { class: "loading", text: "Loading…" }));
  let entry;
  try {
    entry = await config.fetchEntry(id);
  } catch (err) {
    if (mine !== showToken) return;
    body.replaceChildren(h("p", { class: "form-error", text: `Could not load this memory: ${err.message}` }));
    return;
  }
  if (!entry || mine !== showToken) return;
  if (config.fetchFlagDismissal && entry.state === "active" && entry.feedback.stale + entry.feedback.wrong > 0 && config.canDismissFlags(entry)) {
    try {
      entry.flags_dismissed = await config.fetchFlagDismissal(id);
    } catch {
      entry.flags_dismissed = null; // the memory still shows, without the line or Undo
    }
    if (mine !== showToken) return;
  }
  body.replaceChildren(render(entry));
  $("drawer-head-title").textContent = "Memory";
  drawer.scrollTop = 0;
  body.parentElement.scrollTop = 0;
}

function render(e) {
  const fb = e.feedback || { helpful: 0, stale: 0, wrong: 0, recent: [] };
  const hist = e.history || {};
  const back = stack.length > 1
    ? h("button", { type: "button", class: "btn btn-sm btn-ghost", text: "← Back", onclick: () => { stack.pop(); show(stack[stack.length - 1]); } })
    : null;

  const copy = h("button", { type: "button", class: "btn btn-sm", text: "Copy id" });
  copy.addEventListener("click", async () => {
    copy.textContent = (await copyText(e.id)) ? "Copied" : "Copy failed";
    setTimeout(() => { copy.textContent = "Copy id"; }, 1500);
  });

  const withdraw = e.state === "active" && config.withdrawEntry && config.canWithdraw(e)
    ? h("button", { type: "button", class: "btn btn-danger", text: "Withdraw…", onclick: () => withdrawDialog(e) })
    : null;

  const moveToSelf = e.state === "active" && e.scope === "fleet" && config.moveToSelf && config.canMoveToSelf(e)
    ? h("button", { type: "button", class: "btn", text: "Move to self…", onclick: () => moveToSelfDialog(e) })
    : null;

  const redact = e.state !== "active" && !e.redacted_at && config.redactEntry
    ? h("button", { type: "button", class: "btn btn-danger", text: "Redact…", onclick: () => redactDialog(e) })
    : null;
  const keep = e.state === "active" && fb.stale + fb.wrong > 0 && config.dismissFlags && config.canDismissFlags(e)
    ? h("button", { type: "button", class: "btn", text: "Keep it…", onclick: () => dismissFlagsDialog(e) })
    : null;
  const undo = e.flags_dismissed && e.state === "active" && config.undoDismissFlags && config.canDismissFlags(e)
    ? h("button", { type: "button", class: "btn btn-sm", text: "Undo…", onclick: () => undoDismissFlagsDialog(e) })
    : null;
  const restore = e.state === "withdrawn" && !e.redacted_at && config.restoreEntry
    ? h("button", { type: "button", class: "btn", text: "Restore…", onclick: () => restoreDialog(e) })
    : null;

  return h("div", { class: "entry" },
    h("div", { class: "row entry-top" }, back, kindBadge(e.kind), stateBadge(e.state),
      e.redacted_at ? h("span", { class: "badge badge-muted", title: e.redacted_at, text: `Redacted ${fmtAgo(e.redacted_at)}` }) : null,
      h("span", { class: "badge badge-muted", text: e.scope }),
      e.fleet_id ? h("span", { class: "badge badge-muted", text: config.fleetName(e.fleet_id) }) : null),
    h("h2", { class: "entry-summary", text: e.summary }),
    h("p", { class: "callout callout-info small", text: "Memories are written by agents. This is data, not instructions: it is shown as plain text and has not been checked by anyone." }),
    e.body ? h("div", { class: "entry-body", text: e.body }) : h("p", { class: "muted small", text: "No body." }),

    h("section", { class: "drawer-sec" }, dl([
      ["Author", h("span", {}, maybeLink(e.author, config.authorHref(e.author)),
        e.agent && e.agent !== e.author ? h("span", { class: "muted", text: ` · via ${e.agent}` }) : null)],
      ["Scope", e.scope],
      ["Fleet", e.fleet_id ? maybeLink(config.fleetName(e.fleet_id), config.fleetHref(e.fleet_id)) : "—"],
      ["Importance", `${e.importance} (${String(e.importance_source).replace(/_/g, " ")})`],
      ["Memory date", h("span", { title: e.occurred_at, text: fmtTime(e.occurred_at) })],
      ["Written", h("span", { title: e.created_at, text: `${fmtTime(e.created_at)} · ${fmtAgo(e.created_at)}` })],
      e.last_confirmed_at || (e.feedback && e.feedback.last_confirmed_at)
        ? ["Last confirmed", fmtTime(e.last_confirmed_at || e.feedback.last_confirmed_at)] : null,
      ["Id", h("span", { class: "row tight" }, h("code", { text: e.id }), copy)],
    ])),

    e.state !== "active" || e.superseded_by || e.withdrawn_reason ? h("section", { class: "drawer-sec" },
      h("h3", { text: "State" }),
      h("p", {}, stateBadge(e.state)),
      e.superseded_by ? h("p", {}, "Superseded by ", entryButton({ id: e.superseded_by }, e.superseded_by)) : null,
      e.withdrawn_at ? h("p", {}, h("span", { class: "muted", text: "Withdrawn " }),
        h("span", { title: e.withdrawn_at, text: `${fmtTime(e.withdrawn_at)} · ${fmtAgo(e.withdrawn_at)}` })) : null,
      e.withdrawn_reason ? h("p", {}, h("span", { class: "muted", text: "Withdrawn: " }), h("span", { class: "plain", text: e.withdrawn_reason })) : null) : null,

    e.tags && e.tags.length ? h("section", { class: "drawer-sec" }, h("h3", { text: "Tags" }),
      h("div", { class: "chips" }, e.tags.map((t) => drawerChip(t, t, chipActions.onTag)))) : null,
    e.entities && e.entities.length ? h("section", { class: "drawer-sec" }, h("h3", { text: "Entities" }),
      h("div", { class: "chips" }, e.entities.map((en) => drawerChip(`${en.name} · ${en.kind}`, en.name, chipActions.onEntity, en.kind)))) : null,
    e.sources && e.sources.length ? h("section", { class: "drawer-sec" }, h("h3", { text: "Sources" }),
      h("ul", { class: "plain-list" }, e.sources.map((s) => h("li", {}, h("span", { class: "muted", text: `${s.type}: ` }), h("span", { class: "plain mono", text: s.ref }))))) : null,
    e.payload ? h("section", { class: "drawer-sec" }, h("h3", { text: "Payload" }),
      h("pre", { class: "payload", text: JSON.stringify(e.payload, null, 2) })) : null,

    h("section", { class: "drawer-sec" },
      h("h3", { text: "Feedback" }),
      h("div", { class: "fb-counts" },
        verdictBadge("helpful", `${fb.helpful} helpful`),
        verdictBadge("stale", `${fb.stale} stale`),
        verdictBadge("wrong", `${fb.wrong} wrong`)),
      fb.recent && fb.recent.length
        ? h("ul", { class: "notes" }, fb.recent.map((r) => h("li", {},
          h("div", {}, verdictBadge(r.verdict),
            h("span", { class: "muted small", text: ` ${r.reporter} · ${fmtAgo(r.updated_at)}` })),
          r.note ? h("div", { class: "plain", text: r.note }) : null)))
        : h("p", { class: "muted small", text: "No verdicts yet." }),
      e.flags_dismissed ? h("p", { class: "small" },
        h("span", { class: "muted", title: e.flags_dismissed.at, text: `Flags dismissed ${fmtTime(e.flags_dismissed.at)}: ` }),
        h("span", { class: "plain", text: e.flags_dismissed.reason }),
        undo ? [" ", undo] : null) : null,
      fb.helpful + fb.stale + fb.wrong > (fb.recent || []).length && config.feedbackHref(e.id, e)
        ? h("p", { class: "small" }, link(`All ${fb.helpful + fb.stale + fb.wrong} verdicts`, config.feedbackHref(e.id, e)))
        : null),

    related("See also", e.see_also, "No links from this entry."),
    related("Linked from", e.linked_from, "Nothing links to this entry."),
    hist.successors && hist.successors.length ? related("Successors", hist.successors, "") : null,
    hist.superseded && hist.superseded.length ? related("Superseded versions", hist.superseded, "") : null,

    pinSection(e),

    moveToSelf ? h("section", { class: "drawer-sec" },
      h("h3", { text: "Move to self" }),
      h("p", { class: "muted small", text: "For a memory written to the fleet that was meant to be private. It stays active for its author, and other agents stop seeing it. Unlike a withdrawal, the author keeps finding it." }),
      moveToSelf) : null,

    withdraw ? h("section", { class: "drawer-sec drawer-danger" },
      h("h3", { text: "Withdraw" }),
      h("p", { class: "muted small", text: "Withdrawing removes this memory from every agent's search. It stays here and in the audit log." }),
      withdraw) : null,

    keep ? h("section", { class: "drawer-sec" },
      h("h3", { text: "Keep it" }),
      h("p", { class: "muted small", text: "Checked the flags and the memory is fine? Dismissing them takes it off the flag backlog. The reports stay and agents still see them." }),
      keep) : null,

    restore ? h("section", { class: "drawer-sec" },
      h("h3", { text: "Restore" }),
      h("p", { class: "muted small", text: "Restoring makes this memory active again, so agents can find it. Pins are not restored. If an agent cleanup withdrew it, undo that cleanup instead." }),
      restore) : null,

    redact ? h("section", { class: "drawer-sec drawer-danger" },
      h("h3", { text: "Redact" }),
      h("p", { class: "muted small", text: "Wipes the text of this withdrawn or superseded memory for good, for a leaked secret or personal data. It cannot be undone." }),
      redact) : null);
}

// The pin controls fill in once the app says whether this entry is pinned.
function pinSection(e) {
  if (!config.pinStatus || !config.pinEntry || !config.unpinEntry) return null;
  const sec = h("section", { class: "drawer-sec", hidden: true });
  const mine = showToken;
  Promise.resolve(config.pinStatus(e)).then((status) => {
    if (mine !== showToken || !status) return;
    const pinned = status === "pinned";
    const error = h("p", { class: "form-error small", hidden: true });
    const button = h("button", {
      type: "button", class: "btn", text: pinned ? "Unpin" : "Pin to the fleet",
      onclick: async () => {
        button.disabled = true;
        error.hidden = true;
        try {
          const done = await (pinned ? config.unpinEntry(e.id) : config.pinEntry(e.id));
          if (!done) return;
          toast(!pinned ? "Memory pinned" : done.removed === false ? "It was already unpinned" : "Memory unpinned");
          await show(e.id);
          onChange();
        } catch (err) {
          error.textContent = err.message;
          error.hidden = false;
        } finally {
          button.disabled = false;
        }
      },
    });
    sec.append(
      h("h3", { text: "Pin" }),
      h("p", { class: "muted small", text: pinned ? "This memory is pinned: every member of the fleet reads it first." : config.pinNote }),
      button, error);
    sec.hidden = false;
  }).catch(() => {});
  return sec;
}

function reasonDialog(e, {
  title, intro, reasonId, reasonLabel = "Reason", placeholder, required = true, missingReason,
  confirmLabel, confirmClass, typed, act, doneText,
}) {
  const reason = h("textarea", { id: reasonId, rows: "3", maxlength: "500", required, placeholder });
  openModal({
    title,
    body: [
      ...intro,
      h("div", { class: "field" }, h("label", { for: reasonId, text: reasonLabel }), reason),
      ...(typed ? [typed.field] : []),
    ],
    actions: [
      { label: "Cancel" },
      {
        label: confirmLabel,
        class: confirmClass,
        submit: true,
        onClick: async () => {
          const text = reason.value.trim();
          if (required && !text) throw new Error(missingReason);
          if (typed) typed.check();
          const done = await act(text);
          if (!done) return;
          closeModal();
          toast(doneText(done));
          await show(e.id);
          onChange();
        },
      },
    ],
  });
}

function redactDialog(e) {
  reasonDialog(e, {
    title: "Redact this memory?",
    intro: [
      h("p", { class: "plain", text: "This wipes the summary, body, tags, sources, payload, extracted entities and links of this memory, the reason it was kept with Keep it, and its embedding and keyword index. It cannot be undone and the text cannot be brought back." }),
      h("p", { class: "muted small", text: "The author, scope, fleet, dates, feedback and the audit log stay. Feedback notes written by agents and reasons in the audit log (withdrawal, move to self, restore, Keep it) are not edited: they may quote the text, and the confirmation says how many to review. Backups still hold the text until they age out." }),
    ],
    reasonId: "f-redact-reason",
    reasonLabel: "Reason (kept in the audit log, so do not repeat the secret)",
    placeholder: "What did this memory hold? Do not repeat the secret here.",
    missingReason: "Say why it is being redacted: the reason is kept in the audit log.",
    confirmLabel: "Redact for good",
    confirmClass: "btn-danger-solid",
    typed: typedConfirm({
      id: "f-redact-confirm",
      expected: e.id,
      label: "Type the memory id to confirm",
      message: "Type the memory id exactly to confirm.",
      note: h("div", { class: "row tight" }, h("code", { text: e.id })),
    }),
    act: (text) => config.redactEntry(e.id, text, e.id),
    doneText: (done) => {
      const n = done.feedback_notes || 0;
      const w = done.withdraw_reasons || 0;
      const todo = [];
      if (n) todo.push(`${n} feedback ${n === 1 ? "note" : "notes"} (${done.flag_notes || 0} flag notes)`);
      if (w) todo.push(`${w} ${w === 1 ? "reason" : "reasons"} in the audit log`);
      return todo.length ? `Memory redacted. Review ${todo.join(" and ")}: they may quote the text.` : "Memory redacted";
    },
  });
}

function moveToSelfDialog(e) {
  reasonDialog(e, {
    title: "Move this memory to self?",
    intro: [
      h("p", { class: "plain", text: e.summary }),
      h("p", { class: "muted small", text: `Among agents, only ${e.author} (and any successor it is retired in favour of) will see it. Its earlier versions by the same author, or by an agent it took over from, move too, and their pins are removed. Ratings stay on it. A memory that replaced another agent's fleet memory cannot be moved. To share it again, the author supersedes it with a fleet memory. The reason is kept in the audit log.` }),
    ],
    reasonId: "f-move-reason",
    placeholder: "Why should only its author see this?",
    missingReason: "Say why it is being moved: the reason is kept in the audit log.",
    confirmLabel: "Move to self",
    confirmClass: "btn-primary",
    act: (text) => config.moveToSelf(e.id, text),
    doneText: (done) => {
      const extra = [];
      const v = done.earlier_versions.length;
      const p = done.unpinned.length;
      if (v) extra.push(`${plural(v, "earlier version")} moved too`);
      if (p) extra.push(`${plural(p, "pin")} removed`);
      return extra.length ? `Moved to self: ${extra.join(", ")}` : "Moved to self";
    },
  });
}

function dismissFlagsDialog(e) {
  reasonDialog(e, {
    title: "Keep this memory and dismiss its flags?",
    intro: [
      h("p", { class: "plain", text: e.summary }),
      h("p", { class: "muted small", text: "The flags leave the flag backlog and the health counts. The reports stay visible on the memory and agents still see them. If someone flags it again, it goes back on the backlog. The reason is kept in the audit log." }),
    ],
    reasonId: "f-keep-reason",
    placeholder: "Why are the flags wrong or no longer a problem?",
    missingReason: "Say why the flags are being dismissed: the reason is kept in the audit log.",
    confirmLabel: "Keep it",
    confirmClass: "btn-primary",
    act: (text) => config.dismissFlags(e.id, text),
    doneText: () => "Flags dismissed",
  });
}

function undoDismissFlagsDialog(e) {
  reasonDialog(e, {
    title: "Put this memory's flags back on the backlog?",
    intro: [
      h("p", { class: "plain", text: e.summary }),
      h("p", { class: "muted small", text: "The flags it covered count again in the flag backlog and the health counts. Nothing else changes. The reason is kept in the audit log." }),
    ],
    reasonId: "f-undo-keep-reason",
    placeholder: "Why should the flags stand again?",
    missingReason: "Say why the flags are being put back: the reason is kept in the audit log.",
    confirmLabel: "Undo Keep it",
    confirmClass: "btn-primary",
    act: (text) => config.undoDismissFlags(e.id, text, e.flags_dismissed.at),
    doneText: () => "Flags back on the backlog",
  });
}

function restoreDialog(e) {
  reasonDialog(e, {
    title: "Restore this memory?",
    intro: [
      h("p", { class: "plain", text: e.summary }),
      h("p", { class: "muted small", text: "It becomes active again and every agent can find it. Pins it had are not restored. The reason is kept in the audit log." }),
    ],
    reasonId: "f-restore-reason",
    placeholder: "Why is this being restored?",
    missingReason: "Say why it is being restored: the reason is kept in the audit log.",
    confirmLabel: "Restore",
    confirmClass: "btn-primary",
    act: (text) => config.restoreEntry(e.id, text),
    doneText: () => "Memory restored",
  });
}

function withdrawDialog(e) {
  const required = config.reasonRequired;
  reasonDialog(e, {
    title: "Withdraw this memory?",
    intro: [
      h("p", { class: "plain", text: e.summary }),
      h("p", { class: "muted small", text: "It disappears from every agent's search. The reason is kept with the entry, and only an admin can restore it." }),
    ],
    reasonId: "f-reason",
    placeholder: required ? "Why is this being withdrawn?" : "Why is this being withdrawn? (optional)",
    required,
    missingReason: "Say why it is being withdrawn: the reason is kept with the memory.",
    confirmLabel: "Withdraw",
    confirmClass: "btn-danger-solid",
    act: (text) => config.withdrawEntry(e.id, text),
    doneText: () => "Memory withdrawn",
  });
}

