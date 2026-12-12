// Hivemind admin panel: agent dialogs, scout, and the Agents list.
// Everything API-sourced is rendered with textContent (see core.js).

import {
  api, ApiError, guarded, h, LEVELS, hooks, state, toast, openModal, closeModal, typedConfirm, showKeyOnce, fleetName, fmtAgo, fmtTime, fmtNum, plural, levelBadge, statusBadge, loadAgentsAndFleets, pageHead, refreshButton, table, card, link, fetchActivity, fetchMetrics, miniBar, parseHash, viewHref, unavailable, agentHref, ownerHref, optional, fill, fleetHref,
} from "./core.js";
import { cleanupDialog, cleanupsCard } from "./cleanup.js";
import { retireDialog, successionsCard } from "./retire.js";
import { menu } from "./menu.js";
import { pageWindow, pager } from "./pager.js";

// --- shared agent actions --------------------------------------------------------

/**
 * Run an action on the request the admin is looking at. A newer request filed under the same name
 * answers 409 request_replaced: close the dialog, say so and reload; resolves undefined then.
 */
async function guardedOnRequest(call, onDone) {
  try {
    return await guarded(call);
  } catch (err) {
    if (!(err instanceof ApiError) || err.code !== "request_replaced") throw err;
    closeModal();
    toast(err.message, true);
    onDone();
    return undefined;
  }
}

function levelSelect(selected) {
  return h("select", { id: "f-level" },
    LEVELS.map((l) => h("option", { value: l.value, selected: l.value === selected }, `${l.value} · ${l.name} — ${l.hint}`)));
}

/** Fleet picker with an inline "create a new fleet" option. */
function fleetPicker(selectedId) {
  const NEW = "__new__";
  const select = h("select", { id: "f-fleet" },
    state.fleets.length === 0 ? h("option", { value: "", text: "— no fleets yet —" }) : null,
    state.fleets.map((f) => h("option", { value: f.id, selected: f.id === selectedId, text: f.name })),
    h("option", { value: NEW, text: "+ Create a new fleet…" }));
  const newName = h("input", { id: "f-fleet-new", placeholder: "new fleet name", hidden: true });
  const sync = () => { newName.hidden = select.value !== NEW; if (!newName.hidden) newName.focus(); };
  select.addEventListener("change", sync);
  if (state.fleets.length === 0) { select.value = NEW; newName.hidden = false; }
  return {
    el: h("div", { class: "field" }, h("label", { for: "f-fleet", text: "Home fleet" }), select, newName,
      h("span", { class: "hint", text: "The fleet whose entries the agent reads and writes." })),
    async resolve() {
      if (select.value !== NEW) {
        if (!select.value) throw new Error("Choose a home fleet.");
        return select.value;
      }
      const name = newName.value.trim();
      if (!name) throw new Error("Enter a name for the new fleet.");
      const fleet = await api("POST", "admin/fleets", { body: { name } });
      state.fleets.push(fleet);
      // Pick the new fleet, so a retry after a later failure reuses it instead of creating it again.
      select.insertBefore(h("option", { value: fleet.id, text: fleet.name }), select.lastElementChild);
      select.value = fleet.id;
      newName.value = "";
      sync();
      toast(`Fleet “${fleet.name}” created`);
      return fleet.id;
    },
  };
}

function activateDialog(agent, onDone) {
  const reactivating = agent.status === "revoked";
  const level = levelSelect(reactivating ? agent.trust_level || 1 : 1);
  const fleet = fleetPicker(agent.home_fleet_id);
  openModal({
    title: reactivating ? `Re-activate ${agent.name}` : `Activate ${agent.name}`,
    body: [
      h("p", { class: "muted" },
        agent.owner_alias ? `Owner: ${agent.owner_alias}. ` : "No owner alias was given. ",
        "Activation issues the agent key, shown once — deliver it to the owner out of band."),
      h("div", { class: "field" }, h("label", { for: "f-level", text: "Trust level" }), level),
      fleet.el,
    ],
    actions: [
      { label: "Cancel" },
      {
        label: reactivating ? "Re-activate and issue key" : "Activate and issue key",
        class: "btn-primary",
        submit: true,
        onClick: async () => {
          const homeFleetId = await fleet.resolve();
          const result = await guardedOnRequest(() => api("POST", `admin/agents/${encodeURIComponent(agent.name)}/activate`, {
            body: { trust_level: Number(level.value), home_fleet_id: homeFleetId, created_at: agent.created_at },
          }), onDone);
          if (!result) return;
          showKeyOnce(`Agent key for ${agent.name}`, result.key,
            agent.owner_alias ? `Send it to ${agent.owner_alias}. The agent presents it as its MCP key.` : null);
          onDone();
        },
      },
    ],
  });
}

/** Register and activate an agent for an owner who did not self-register (ADR 0120). */
function newAgentDialog(onDone) {
  const owner = h("input", { id: "f-owner", maxlength: 128, autocomplete: "off", placeholder: "e.g. jane.doe" });
  const name = h("input", { id: "f-name", maxlength: 63, autocomplete: "off", spellcheck: false, placeholder: "e.g. jane-laptop" });
  const level = levelSelect(1);
  const fleet = fleetPicker(null);
  openModal({
    title: "New agent",
    body: [
      h("p", { class: "muted", text: "For an owner who has not registered their agent themselves. This registers the agent and activates it at once; the key is shown once, so deliver it to the owner out of band." }),
      h("div", { class: "field" }, h("label", { for: "f-owner", text: "Owner alias" }), owner,
        h("span", { class: "hint", text: "Who the agent belongs to and who gets the key." })),
      h("div", { class: "field" }, h("label", { for: "f-name", text: "Agent name" }), name,
        h("span", { class: "hint", text: "Its identity in the hive: the author of everything it writes. Names are never reused." })),
      h("div", { class: "field" }, h("label", { for: "f-level", text: "Trust level" }), level),
      fleet.el,
    ],
    actions: [
      { label: "Cancel" },
      {
        label: "Create and issue key",
        class: "btn-primary",
        submit: true,
        onClick: async () => {
          const ownerAlias = owner.value.trim();
          const agentName = name.value.trim();
          if (!ownerAlias) throw new Error("Enter the owner alias.");
          if (!agentName) throw new Error("Enter the agent name.");
          const taken = state.agents.find((a) => a.name.toLowerCase() === agentName.toLowerCase());
          if (taken) throw new Error(`An agent named ${taken.name} already exists (${taken.status}). Use its Activate, Re-activate or Replace key instead, or pick another name.`);
          const homeFleetId = await fleet.resolve();
          const result = await guarded(() => api("POST", "admin/agents", {
            body: { name: agentName, owner_alias: ownerAlias, trust_level: Number(level.value), home_fleet_id: homeFleetId },
          }));
          if (!result) return;
          showKeyOnce(`Agent key for ${result.name}`, result.key,
            `Send it to ${result.owner_alias}. The agent presents it as its MCP key.`);
          onDone();
        },
      },
    ],
  });
}

function revokeDialog(agent, onDone) {
  openModal({
    title: `Revoke ${agent.name}?`,
    body: h("p", {}, "The agent's key stops working on its next request. The name stays reserved; re-activating issues a new key."),
    actions: [
      { label: "Cancel" },
      {
        label: "Revoke key",
        class: "btn-danger-solid",
        submit: true,
        onClick: async () => {
          await guarded(() => api("POST", `admin/agents/${encodeURIComponent(agent.name)}/revoke`));
          closeModal();
          toast(`${agent.name} revoked`);
          onDone();
        },
      },
    ],
  });
}

function rejectDialog(agent, onDone) {
  openModal({
    title: `Reject ${agent.name}?`,
    body: h("p", {}, "The request is deleted and the name becomes free: the same name can be requested or registered again. Nothing is kept except the audit log entry."),
    actions: [
      { label: "Cancel" },
      {
        label: "Reject",
        class: "btn-danger-solid",
        submit: true,
        onClick: async () => {
          const reply = await guardedOnRequest(() => api("POST", `admin/agents/${encodeURIComponent(agent.name)}/reject`, {
            body: { created_at: agent.created_at },
          }), onDone);
          if (reply === undefined) return;
          closeModal();
          toast(`${agent.name} rejected`);
          onDone();
        },
      },
    ],
  });
}

/** The agent's key was locked from the portal; the fix is Replace key. */
const lockedBadge = (agent) => h("span", {
  class: "badge badge-revoked",
  title: `Its key was locked from the agent portal${agent.key_locked_at ? ` ${fmtTime(agent.key_locked_at)}` : ""} (a leak was reported). It fails every request until you replace it.`,
  text: "key locked",
});

function replaceKeyDialog(agent, onDone) {
  openModal({
    title: `Replace the key of ${agent.name}?`,
    body: [
      agent.key_locked ? h("p", { class: "callout", text: "This key was locked from the agent portal after a leak was reported. Replacing it is how the agent gets back in." }) : null,
      h("p", { class: "callout callout-danger", text: "The current key stops working on the agent's next request. The agent has to be given the new key before it can reach Hivemind again." }),
      h("p", { class: "muted small", text: "Its name, trust level, fleet and memories do not change." }),
    ],
    actions: [
      { label: "Cancel" },
      {
        label: "Replace key",
        class: "btn-danger-solid",
        submit: true,
        onClick: async () => {
          const result = await guarded(() => api("POST", `admin/agents/${encodeURIComponent(agent.name)}/key`));
          if (!result) return;
          showKeyOnce(`New agent key for ${agent.name}`, result.key,
            "The previous key has stopped working. Give this one to the agent's owner now: it cannot be shown again.");
          onDone();
        },
      },
    ],
  });
}

const RENAME_WARNING = "Renaming rewrites every memory this agent wrote and may take a while for a busy agent. Its key keeps working, and the old name stays reserved: no agent can register under it. Past audit rows keep the old name.";

/** One dialog for what an admin may correct on any agent: name and owner alias, plus trust level and home fleet while it is active. */
function editDialog(agent, onDone) {
  const active = agent.status === "active";
  const name = h("input", { id: "f-agent-name", maxlength: 63, autocomplete: "off", spellcheck: "false", value: agent.name });
  const owner = h("input", { id: "f-owner-edit", maxlength: 128, autocomplete: "off", value: agent.owner_alias || "", placeholder: "e.g. jane.doe" });
  const level = active ? levelSelect(agent.trust_level) : null;
  const fleet = active ? fleetPicker(agent.home_fleet_id) : null;
  const renameWarning = h("p", { class: "callout callout-warn small", text: RENAME_WARNING, hidden: true });
  name.addEventListener("input", () => { renameWarning.hidden = name.value.trim() === agent.name; });
  // What the server holds now: a retry after a failed rename must not send the saved changes again.
  const saved = { trust_level: agent.trust_level, home_fleet_id: agent.home_fleet_id, owner_alias: agent.owner_alias || "" };
  let patched = false;
  openModal({
    title: `Edit ${agent.name}`,
    body: [
      h("div", { class: "field" }, h("label", { for: "f-agent-name", text: "Name" }), name, renameWarning),
      h("div", { class: "field" }, h("label", { for: "f-owner-edit", text: "Owner alias" }), owner,
        h("span", { class: "hint", text: "Fixes a typo or a changed alias. The agent and its memories stay as they are; only the grouping by owner (Stats, Agents) follows the new alias." })),
      active ? h("div", { class: "field" }, h("label", { for: "f-level", text: "Trust level" }), level,
        h("span", { class: "hint", text: "Demoting to 0 makes the agent dormant: its key stays valid but it can do nothing." })) : null,
      active ? fleet.el : null,
      active ? h("p", { class: "muted small", text: "Moving an agent never moves the entries it already wrote." }) : null,
    ],
    actions: [
      { label: "Cancel" },
      {
        label: "Save",
        class: "btn-primary",
        submit: true,
        onClick: async () => {
          const next = name.value.trim();
          const ownerAlias = owner.value.trim();
          if (!next) throw new Error("Enter the name.");
          if (!ownerAlias && saved.owner_alias) throw new Error("Enter the owner alias.");
          const wanted = ownerAlias ? { owner_alias: ownerAlias } : {};
          if (active) {
            wanted.trust_level = Number(level.value);
            wanted.home_fleet_id = await fleet.resolve();
          }
          const changes = Object.fromEntries(Object.entries(wanted).filter(([key, value]) => value !== saved[key]));
          const encoded = encodeURIComponent(agent.name);
          if (Object.keys(changes).length) {
            await guarded(() => api("PATCH", `admin/agents/${encoded}`, { body: changes }));
            Object.assign(saved, changes);
            patched = true;
          }
          if (next !== agent.name) {
            try {
              await guarded(() => api("POST", `admin/agents/${encoded}/rename`, { body: { name: next } }));
            } catch (err) {
              if (!patched) throw err;
              onDone(); // the page behind the dialog shows what was saved, even if the admin cancels
              throw new Error(`The other changes were saved; the rename was not: ${err.message}`);
            }
          }
          closeModal();
          toast(next === agent.name ? `${agent.name} updated` : `${agent.name} is now ${next}`);
          if (next !== agent.name && parseHash().view === "agent") window.location.hash = agentHref(next);
          else onDone();
        },
      },
    ],
  });
  name.select();
}

const SCOUT_NOTE = "A scout gets a one-line hint in hive_whoami to explore: try less-tested rivals, use explore search, re-check old entries and write what it tried. It reads and writes exactly as before.";

export const scoutBadge = (agent) => (agent.role === "scout"
  ? h("span", { class: "badge badge-level", title: "Marked as a scout", text: "Scout" })
  : null);

/** The agent page's Scout card: whether the agent is a scout, and the control to change that (ADR 0144). */
export function scoutCard(agent, onDone) {
  const url = `admin/agents/${encodeURIComponent(agent.name)}/role`;
  const isScout = agent.role === "scout";
  const confirm = ({ title, body, label, call, done }) => openModal({
    title,
    body: h("p", { text: body }),
    actions: [{ label: "Cancel" }, {
      label,
      class: "btn-primary",
      submit: true,
      onClick: async () => {
        await guarded(call);
        closeModal();
        toast(done);
        onDone();
      },
    }],
  });
  const button = isScout
    ? h("button", { type: "button", class: "btn", text: "Stop scouting", onclick: () => confirm({
      title: "Stop scouting?",
      body: `${agent.name} stops getting the scout hint in hive_whoami.`,
      label: "Stop scouting",
      call: () => api("DELETE", url),
      done: `${agent.name} is no longer a scout`,
    }) })
    : h("button", { type: "button", class: "btn btn-primary", text: "Make scout", disabled: agent.status === "revoked",
      title: agent.status === "revoked" ? "A revoked agent cannot be made a scout" : "", onclick: () => confirm({
        title: "Make a scout?",
        body: `${agent.name} gets a hint in hive_whoami to explore more. What it may read and write does not change.`,
        label: "Make scout",
        call: () => api("PUT", url, { body: { role: "scout" } }),
        done: `${agent.name} is now a scout`,
      }) });
  return card("Scout",
    h("div", {},
      h("div", { class: "row" }, isScout ? scoutBadge(agent) : h("span", { class: "muted", text: "Not a scout" }), button),
      h("p", { class: "muted small", text: agent.status === "revoked" ? `${SCOUT_NOTE} The role stays on the record and comes back if the agent is re-activated.` : SCOUT_NOTE })));
}

const CLEANUP_TITLE = "Withdraw what this agent wrote in a time window and set its ratings aside";

/** What else can be done to `agent` now, besides Edit…: label, handler and whether it is destructive. */
function otherActions(agent, refresh) {
  const activate = { label: "Activate", primary: true, onClick: () => activateDialog(agent, refresh) };
  const reject = { label: "Reject", danger: true, onClick: () => rejectDialog(agent, refresh) };
  const replaceKey = { label: "Replace key", onClick: () => replaceKeyDialog(agent, refresh) };
  const cleanup = { label: "Clean up…", title: CLEANUP_TITLE, onClick: () => cleanupDialog(agent, refresh) };
  const revoke = { label: "Revoke", danger: true, onClick: () => revokeDialog(agent, refresh) };
  const retire = { label: "Retire…", title: "Hand its memories to a successor and revoke it", danger: agent.status === "active", onClick: () => retireDialog(agent, refresh) };
  const reactivate = { label: "Re-activate", onClick: () => activateDialog(agent, refresh) };
  if (agent.status === "pending") return [activate, reject];
  if (agent.status === "active") return [replaceKey, cleanup, revoke, retire];
  if (agent.status === "revoked") return [cleanup, reactivate, retire];
  return [];
}

const editButton = (agent, refresh) => h("button", { type: "button", class: "btn btn-sm", text: "Edit…", title: "Change the name, owner alias, trust level or home fleet", onclick: () => editDialog(agent, refresh) });

const actionButton = ({ label, title, primary, danger, onClick }) => h("button", {
  type: "button", class: `btn btn-sm${primary ? " btn-primary" : ""}${danger ? " btn-danger" : ""}`, text: label, title, onclick: onClick,
});

/** Every action on `agent` as its own button (the agent page). */
export function agentButtons(agent, refresh) {
  return [editButton(agent, refresh), ...otherActions(agent, refresh).map(actionButton)];
}

/**
 * A list row's controls: Edit… and a More menu. A pending agent's Activate stays a
 * button of its own, because it is what the pending queue is for.
 */
export function agentActions(agent, refresh) {
  const [first, ...rest] = otherActions(agent, refresh);
  const primary = first && first.primary ? first : null;
  const inMenu = primary ? rest : [first, ...rest].filter(Boolean);
  return h("td", { class: "actions" },
    primary ? actionButton(primary) : null,
    editButton(agent, refresh),
    inMenu.length ? menu("More", inMenu) : null);
}

const BULK_REJECT_MAX = 100; // names per call, as the API allows
const TYPED_CONFIRM_FROM = 20; // from this many requests the admin types the count to confirm

/**
 * Requests picked in the waiting queue, name to created_at. It outlives a refresh, so a row action
 * does not clear it; the created_at tells a request from a later one filed under the same name.
 */
const queueSelection = new Map();

export const clearQueueSelection = () => queueSelection.clear();

/** Reject the picked requests (name to created_at) in calls of at most BULK_REJECT_MAX; a call that fails stops the rest. */
async function rejectInChunks(picked) {
  const requests = [...picked].map(([name, createdAt]) => ({ name, created_at: createdAt }));
  const outcome = { rejected: [], skipped: [], error: null, signedOut: false };
  try {
    for (let i = 0; i < requests.length; i += BULK_REJECT_MAX) {
      const reply = await guarded(() => api("POST", "admin/agents/reject", { body: { requests: requests.slice(i, i + BULK_REJECT_MAX) } }));
      if (!reply) {
        outcome.signedOut = true;
        break;
      }
      outcome.rejected.push(...reply.rejected);
      outcome.skipped.push(...reply.skipped);
    }
  } catch (err) {
    outcome.error = err;
  }
  return outcome;
}

function rejectionSummary({ rejected, skipped, error }) {
  const busy = skipped.filter((s) => s.code === "fleet_busy").length;
  const replaced = skipped.filter((s) => s.code === "replaced").length;
  const notes = [
    busy ? `${fmtNum(busy)} busy, still selected, press Reject again to retry them` : null,
    replaced ? `${fmtNum(replaced)} replaced by a newer request with the same name, so left alone` : null,
  ].filter(Boolean);
  return [`Rejected ${fmtNum(rejected.length)}`,
    skipped.length ? `${fmtNum(skipped.length)} skipped${notes.length ? ` (${notes.join("; ")})` : ""}` : null,
    error ? `stopped early: ${error.message}` : null].filter(Boolean).join("; ");
}

function rejectSelectedDialog(picked, onDone) {
  const names = [...picked.keys()];
  const confirm = names.length >= TYPED_CONFIRM_FROM
    ? typedConfirm({ id: "rj-confirm", expected: String(names.length), label: `Type the number of requests (${fmtNum(names.length)}) to confirm` })
    : null;
  openModal({
    title: `Reject ${plural(names.length, "request")}?`,
    body: [
      h("p", {}, "These requests are deleted and their names become free: the same names can be requested or registered again. Nothing is kept except the audit log entries."),
      h("p", { class: "muted small", text: names.length <= 5 ? names.join(", ") : `${names.slice(0, 5).join(", ")} and ${fmtNum(names.length - 5)} more` }),
      confirm ? confirm.field : null,
    ],
    actions: [
      { label: "Cancel" },
      {
        label: `Reject ${fmtNum(names.length)}`,
        class: "btn-danger-solid",
        submit: true,
        onClick: async () => {
          if (confirm) confirm.check();
          const outcome = await rejectInChunks(picked);
          if (outcome.signedOut) return;
          // Nothing went through: stay in the dialog with the error, so the admin can retry.
          if (outcome.error && !outcome.rejected.length && !outcome.skipped.length) throw outcome.error;
          closeModal();
          toast(rejectionSummary(outcome), Boolean(outcome.error));
          onDone();
        },
      },
    ],
  });
}

const matchesRequest = (agent, q) => !q || [agent.name, agent.owner_alias || "", agent.note || ""].some((v) => v.toLowerCase().includes(q));

/**
 * The "Waiting for activation" card: oldest request first, PAGE_SIZE rows a page. The filter
 * matches name, owner and note; the header checkbox picks everything the filter matches, on
 * every page, and "Reject selected" rejects the picked requests in bulk. Rows are not grouped by
 * owner: a page cuts a group in two and its count would be wrong.
 */
export function pendingQueue(refresh) {
  const pending = state.agents
    .filter((a) => a.status === "pending")
    .sort((a, b) => (a.created_at || "").localeCompare(b.created_at || ""));
  const pendingSince = new Map(pending.map((a) => [a.name, a.created_at]));
  for (const [name, createdAt] of queueSelection) if (pendingSince.get(name) !== createdAt) queueSelection.delete(name);

  const filter = h("input", { type: "search", placeholder: "Filter by name, owner or note…", "aria-label": "Filter waiting requests" });
  const tbody = h("tbody");
  const headerCheck = h("input", { type: "checkbox" });
  const rejectButton = h("button", { type: "button", class: "btn btn-sm btn-danger", onclick: () => rejectSelectedDialog(new Map(queueSelection), refresh) });
  const selectedNote = h("span", { class: "muted small" });
  const pagerHolder = h("div");
  let matching = pending;
  let page = 0;

  const toggleSelected = (agent, on) => (on ? queueSelection.set(agent.name, agent.created_at) : queueSelection.delete(agent.name));

  const syncSelection = () => {
    const picked = matching.filter((a) => queueSelection.has(a.name)).length;
    headerCheck.checked = matching.length > 0 && picked === matching.length;
    headerCheck.indeterminate = picked > 0 && picked < matching.length;
    headerCheck.disabled = matching.length === 0;
    const label = `Select all ${fmtNum(matching.length)} matching`;
    headerCheck.title = label;
    headerCheck.setAttribute("aria-label", label);
    const hidden = queueSelection.size - picked;
    selectedNote.textContent = queueSelection.size
      ? `${fmtNum(queueSelection.size)} selected${hidden ? `, ${fmtNum(hidden)} of them hidden by the filter` : ""}`
      : "Nothing selected";
    rejectButton.textContent = `Reject selected (${fmtNum(queueSelection.size)})`;
    rejectButton.disabled = queueSelection.size === 0;
  };

  const render = () => {
    const span = pageWindow(matching.length, page);
    page = span.page;
    const rows = matching.slice(span.start, span.end).map((agent) => h("tr", {},
      h("td", { class: "select-col" }, h("input", {
        type: "checkbox", "aria-label": `Select ${agent.name}`, checked: queueSelection.has(agent.name),
        onchange: (event) => { toggleSelected(agent, event.target.checked); syncSelection(); },
      })),
      h("td", {}, h("strong", { text: agent.name }),
        agent.note ? h("div", { class: "plain small request-note", text: agent.note }) : null),
      h("td", { text: agent.owner_alias || "—" }),
      h("td", { title: fmtTime(agent.created_at), text: `registered ${fmtAgo(agent.created_at)}` }),
      agentActions(agent, refresh)));
    tbody.replaceChildren(...(rows.length ? rows : [h("tr", {}, h("td", { class: "empty", colspan: 5,
      text: pending.length ? "No pending agents match the filter." : "No agents are waiting for activation." }))]));
    fill(pagerHolder, pager(matching.length, span, (next) => { page = next; render(); }));
    syncSelection();
  };
  const refilter = () => {
    const q = filter.value.trim().toLowerCase();
    matching = pending.filter((a) => matchesRequest(a, q));
    page = 0;
    render();
  };
  filter.addEventListener("input", refilter);
  headerCheck.addEventListener("change", () => {
    for (const agent of matching) toggleSelected(agent, headerCheck.checked);
    render();
  });
  render();
  return h("div", { class: "card" },
    h("div", { class: "card-head" }, h("h2", {}, "Waiting for activation ", h("span", { class: "badge badge-pending", text: pending.length })), filter),
    h("div", { class: "card-body" }, h("p", { class: "muted small", text: "Agents that registered with the org key or asked for a key in the agent portal, and have not been issued one yet, oldest first. A note says which part of the organization the agent is for." })),
    h("div", { class: "bulk-bar" }, rejectButton, selectedNote),
    h("div", { class: "table-wrap" }, h("table", {},
      h("thead", {}, h("tr", {}, h("th", { class: "select-col" }, headerCheck), h("th", { text: "Agent" }), h("th", { text: "Owner" }), h("th", { text: "Registered" }), h("th", {}))),
      tbody)),
    pagerHolder);
}

// --- agents ---------------------------------------------------------------------------------

export async function viewAgents(root) {
  const [, metrics, activity, cleanups, successions] = await Promise.all([
    loadAgentsAndFleets(), fetchMetrics(), fetchActivity(state.days),
    optional(() => api("GET", "admin/agent-cleanups")),
    optional(() => api("GET", "admin/successions")),
  ]);
  // Stale/wrong reports per agent, and how many a later supersession confirmed.
  const flagged = (metrics && metrics.feedback && metrics.feedback.by_agent) || {};
  const act = new Map(((activity && activity.agents) || []).map((a) => [a.name, a]));
  const maxWrites = Math.max(1, ...[...act.values()].map((a) => a.recent_writes || 0));
  const refresh = () => hooks.refresh();
  const search = h("input", { type: "search", placeholder: "Filter by name, owner or fleet…", "aria-label": "Filter agents" });
  // Filters live in the hash (#/agents?status=pending&activity=locked) so the Overview can link to them.
  const { params } = parseHash();
  const statusFilter = h("select", { "aria-label": "Status" }, ["all", "pending", "active", "revoked"].map((s) => h("option", { value: s, text: s === "all" ? "All statuses" : s })));
  if (["pending", "active", "revoked"].includes(params.get("status"))) statusFilter.value = params.get("status");
  // The server sets the idle window; 30 is the fallback.
  const idleDays = (state.agents[0] && state.agents[0].idle_after_days) || 30;
  const idleCount = state.agents.filter((a) => a.idle).length;
  const lockedCount = state.agents.filter((a) => a.key_locked && a.status === "active").length;
  const idleFilter = h("select", { "aria-label": "Activity" },
    h("option", { value: "all", text: "Any activity" }),
    h("option", { value: "locked", text: `Key locked (${lockedCount})` }),
    h("option", { value: "idle", text: `Idle ${idleDays}+ days (${idleCount})` }));
  if (["locked", "idle"].includes(params.get("activity"))) idleFilter.value = params.get("activity");
  const holder = h("div");
  let page = 0;
  const syncHash = () => {
    const next = viewHref("agents", {
      status: statusFilter.value === "all" ? "" : statusFilter.value, activity: idleFilter.value === "all" ? "" : idleFilter.value,
    });
    if (root.dataset.superseded) return; // the user navigated away while this view loaded
    if (window.location.hash !== next) history.replaceState(null, "", next);
  };
  const render = () => {
    const q = search.value.trim().toLowerCase();
    const shown = state.agents.filter((a) =>
      (statusFilter.value === "all" || a.status === statusFilter.value) &&
      (idleFilter.value === "all" || (idleFilter.value === "locked" ? a.key_locked && a.status === "active" : a.idle)) &&
      (!q || [a.name, a.owner_alias || "", fleetName(a.home_fleet_id)].some((v) => v.toLowerCase().includes(q))));
    const span = pageWindow(shown.length, page);
    page = span.page;
    fill(holder, table(
      ["Agent", "Status", "Trust level", "Home fleet", "Owner", "Entries", `Writes (${state.days}d)`, "Last write", "Flags confirmed", "Activated", "Last active", ""],
      shown.slice(span.start, span.end).map((a) => {
        const x = act.get(a.name);
        const badge = scoutBadge(a);
        return h("tr", {},
          h("td", {}, link(a.name, agentHref(a.name), { class: "link strong" }), badge ? [" ", badge] : null),
          h("td", {}, statusBadge(a.status), a.key_locked && a.status === "active" ? [" ", lockedBadge(a)] : null),
          h("td", {}, a.status === "pending" ? h("span", { class: "muted", text: "—" }) : levelBadge(a.trust_level)),
          h("td", {}, a.home_fleet_id ? link(fleetName(a.home_fleet_id), fleetHref(a.home_fleet_id)) : "—"),
          h("td", {}, a.owner_alias ? link(a.owner_alias, ownerHref(a.owner_alias)) : "—"),
          h("td", { class: "num", title: x ? `${x.active} active` : "", text: x ? fmtNum(x.entries) : "—" }),
          h("td", { class: "num" }, x ? h("div", { class: "inline-bar" }, h("span", { text: fmtNum(x.recent_writes) }), miniBar(x.recent_writes || 0, maxWrites)) : "—"),
          h("td", { title: x ? fmtTime(x.last_write_at) : "", text: x && x.last_write_at ? fmtAgo(x.last_write_at) : "—" }),
          h("td", { title: "Stale or wrong reports later confirmed by a supersession", text: flagged[a.name] ? `${flagged[a.name].confirmed} of ${flagged[a.name].flags}` : "—" }),
          h("td", { title: fmtTime(a.activated_at), text: a.activated_at ? fmtAgo(a.activated_at) : "—" }),
          h("td", { title: a.last_used_at ? fmtTime(a.last_used_at) : "Its key has not been used since last-use tracking started", text: a.last_used_at ? fmtAgo(a.last_used_at) : (a.status === "active" ? "never" : "—") },
            a.idle ? [" ", h("span", { class: "badge badge-pending", title: `No request for ${idleDays}+ days`, text: "idle" })] : null),
          agentActions(a, refresh));
      }),
      state.agents.length ? "No agents match the filter." : "No agents have registered yet.",
      { className: "agents-table" }),
    pager(shown.length, span, (next) => { page = next; render(); }));
  };
  const refilter = () => { page = 0; render(); };
  search.addEventListener("input", refilter);
  statusFilter.addEventListener("change", () => { refilter(); syncHash(); });
  idleFilter.addEventListener("change", () => { refilter(); syncHash(); });
  render();
  fill(root, 
    pageHead("Agents", `${state.agents.length} registered`,
      h("button", { type: "button", class: "btn btn-primary btn-sm", text: "New agent", onclick: () => newAgentDialog(refresh) }),
      refreshButton()),
    card(null, holder, { head: [h("div", { class: "filters" }, search, statusFilter, idleFilter)], flush: true }),
    cleanupsCard(cleanups),
    successions && successions.length ? successionsCard(successions) : null,
    activity ? null : unavailable("Per-agent activity"));
}
