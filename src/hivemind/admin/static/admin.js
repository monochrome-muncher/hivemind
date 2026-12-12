// Hivemind admin panel (ADR 0029): entry point, routing and session.
//
// The panel is plain ES modules served from this directory (no build step).
//
// Shared modules (import nothing admin-specific, ADR 0091), so the portal
// serves them as they are:
//   ui.js         generic DOM helpers, formatting, badges, modal, layout pieces
//   client.js     the API client (one key per tab, its own storage slot)
//   lists.js      paged memory, feedback and flagged tables
//   memfilters.js the memory filters (state, tags, entity, dates)
//   csv.js        CSV export of a list
//   drawer.js     the memory detail drawer (configured below)
//   cleanupblocks.js the preview blocks of the cleanup dialog
//   charts.js     the SVG activity chart
//   fleetchart.js a fleet's activity: daily bars stacked by agent
//   explain.js    "Explain ranking": a hit's score as plain lines
//   since.js      "since you last looked" (last visit in browser storage)
//   tagdir.js     the tag directory table
//   nearcopyrows.js the near-copy table (the admin's and the portal's)
//   pager.js      paging a list held in memory: the window and its Previous / Next line
//
// The admin session and core:
//   admin.js      this file: entry point, routing, login
//   core.js       the admin session and shared state; re-exports ui.js and client.js
//
// The views (pages):
//   overview.js   the landing view: Needs you, pending queue, KPIs
//   memories.js   search and the newest-first listing
//   feedback.js   the Feedback log (who rated what)
//   tags.js       the Tags page: the tag directory (ADR 0174)
//   stats.js      Fleets, Agents and Users rolled up from activity
//   agents.js     the Agents list, with its agent dialogs and Scout card
//   fleets.js     the Fleets list, with rename, phase and pins
//   audit.js      the audit log and its rows
//   keys.js       rotating the org key
//   health.js     fleet health (observation only), with the flagged and near-copy lists
//   nearcopies.js the near-copy list behind the echo rate (a section of Health), with its fleet filter
//   agent.js      one agent's page
//   owner.js      one owner's page
//   fleet.js      one fleet's page
//
// The dialogs and cards the views use:
//   cleanup.js    cleaning up after a bad agent, and undoing it
//   merge.js      merging fleets, moving agents, and undoing either
//   retire.js     retiring an agent with a successor, and undoing it
//   offboard.js   offboarding an owner
//   menu.js       the "More" dropdown on an agent row
//
// Pure helpers (no DOM, so a test runs them as they ship):
//   asagent.js    "Search as an agent"
//   needs.js      what waits on the operator
//   vitals.js     the vital signs of the hive
//   fleetdata.js  what the fleet page works out of its lists
//
// Rules every module keeps: API data reaches the page through textContent
// (h(), svg()) and never through an HTML-parsing sink; the admin key lives in
// sessionStorage for this tab only; a new key is shown once.

import {
  $, h, api, hooks, hasKey, setKey, clearKey, closeModal, guarded, showLogin, showShell, renderPage, parseHash, fleetName, memoriesHref, feedbackHref, agentHref,
} from "./core.js";
import { closeDrawer, configureDrawer, initDrawer } from "./drawer.js";
import { viewOverview } from "./overview.js";
import { viewMemories } from "./memories.js";
import { viewFeedback } from "./feedback.js";
import { viewTags } from "./tags.js";
import { viewStats } from "./stats.js";
import { viewAgents, clearQueueSelection } from "./agents.js";
import { viewFleets } from "./fleets.js";
import { viewAudit } from "./audit.js";
import { viewKeys } from "./keys.js";
import { viewHealth } from "./health.js";
import { viewAgent } from "./agent.js";
import { viewOwner } from "./owner.js";
import { viewFleet } from "./fleet.js";

const VIEWS = new Map(Object.entries({
  overview: viewOverview, memories: viewMemories, feedback: viewFeedback, tags: viewTags, stats: viewStats, agents: viewAgents,
  fleets: viewFleets, health: viewHealth, audit: viewAudit, keys: viewKeys, agent: viewAgent, owner: viewOwner, fleet: viewFleet,
}));
// A detail page lights up the list it belongs to in the sidebar.
const NAV_PARENT = { agent: "agents", owner: "agents", fleet: "fleets" };

let renderToken = 0;

async function route() {
  if (!hasKey()) { showLogin(); return; }
  const { view: requested } = parseHash();
  const name = VIEWS.has(requested) ? requested : "overview";
  const view = VIEWS.get(name);
  const navName = NAV_PARENT[name] || name;
  document.querySelectorAll(".nav a").forEach((a) => a.classList.toggle("active", a.dataset.view === navName));
  const mine = ++renderToken;
  await renderPage($("view"), (container) => guarded(() => view(container)), () => mine === renderToken);
}

function signOut(message) {
  clearKey();
  clearQueueSelection();
  closeModal();
  closeDrawer();
  renderToken += 1; // drop any view still loading
  $("view").replaceChildren();
  showLogin(message);
}

async function signIn(event) {
  event.preventDefault();
  const input = $("login-key");
  const key = input.value.trim();
  if (!key) return;
  const button = event.target.querySelector("button");
  button.disabled = true;
  try {
    // Any admin-gated read proves the key: 401 unknown, 403 not an admin key.
    await api("GET", "admin/fleets", { key });
    setKey(key);
    input.value = "";
    showShell();
    checkApi();
    await route();
  } catch (err) {
    const message = err.status === 401 ? "That key is not recognised."
      : err.status === 403 ? "That is not an admin key (an org or agent key cannot sign in here)."
      : err.message;
    showLogin(message);
  } finally {
    button.disabled = false;
  }
}

async function checkApi() {
  try {
    await api("GET", "health");
    $("api-status").textContent = "API connected";
  } catch {
    $("api-status").textContent = "API unreachable";
  }
}

// The drawer as the admin sees it: any entry, withdrawable, linked into the panel's views.
configureDrawer({
  fetchEntry: (id) => guarded(() => api("GET", `admin/entries/${encodeURIComponent(id)}`)),
  withdrawEntry: (id, reason) => guarded(() => api("POST", `admin/entries/${encodeURIComponent(id)}/withdraw`, { body: reason ? { reason } : {} })),
  redactEntry: (id, reason, confirm) => guarded(() => api("POST", `admin/entries/${encodeURIComponent(id)}/redact`, { body: { reason, confirm } })),
  restoreEntry: (id, reason) => guarded(() => api("POST", `admin/entries/${encodeURIComponent(id)}/restore`, { body: { reason } })),
  dismissFlags: (id, reason) => guarded(() => api("POST", `admin/entries/${encodeURIComponent(id)}/dismiss-flags`, { body: { reason } })),
  undoDismissFlags: (id, reason, at) => guarded(() => api("POST", `admin/entries/${encodeURIComponent(id)}/undo-dismiss-flags`, { body: { reason, at } })),
  moveToSelf: (id, reason) => guarded(() => api("POST", `admin/entries/${encodeURIComponent(id)}/move-to-self`, { body: { reason } })),
  fleetName,
  authorHref: (author) => agentHref(author),
  fleetHref: (fleet) => memoriesHref({ fleet }),
  feedbackHref: (entry) => feedbackHref({ entry }),
});

hooks.refresh = route;
hooks.signOut = signOut;

document.addEventListener("DOMContentLoaded", () => {
  $("login-form").addEventListener("submit", signIn);
  $("logout").addEventListener("click", () => signOut());
  $("modal").addEventListener("cancel", (event) => {
    if ($("modal").dataset.dismissable === "no") event.preventDefault();
  });
  $("modal").addEventListener("close", () => $("modal-body").replaceChildren());
  initDrawer();
  window.addEventListener("hashchange", () => { closeDrawer(); route(); });
  if (hasKey()) { showShell(); route(); checkApi(); } else { showLogin(); }
});
