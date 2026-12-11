# The agent portal: a browser front end for agent-key holders

> **Amended by [ADR 0200](0200-privileged-agents-read-the-fleets-feedback-log-in-the-portal.md):** a privileged agent also reads its home fleet's feedback log (`GET /v1/portal/fleet-feedback`) on a "Fleet ratings" page.
> **Amended by [ADR 0199](0199-fleet-members-read-the-near-copy-list-in-the-portal.md):** the Fleet page lists the near copies written in the home fleet (`GET /v1/portal/near-copies`), any member reading the rows whose two entries it can read.
> **Amended by [ADR 0196](0196-privileged-agents-withdraw-fleet-memories-from-the-portal.md):** the portal's withdraw needs a contributor for an own memory, and a privileged agent may also withdraw a fleet-mate's fleet memory of its home fleet (at most 20 a day); the "own entries only" rule below no longer holds.
> **Amended by [ADR 0197](0197-agents-keep-flagged-memories-from-the-portal.md):** the portal also keeps a flagged memory (`POST /v1/portal/entries/{id}/dismiss-flags`) for the agent's own memories and, for a privileged agent, its fleet's.
> **Amended by [ADR 0194](0194-proxy-refuses-cross-site-calls-and-opt-in-host-allowlist.md):** the proxy refuses a state-changing call a browser marks cross-site, and `HIVEMIND_PORTAL_ALLOWED_HOSTS` limits the Host names the portal answers.
> **Amended by [ADR 0188](0188-request-an-agent-key-from-the-portal-and-rejecting-frees-the-name.md):** the sign-in screen can request an agent key (`POST /v1/portal/register`), the one portal route that takes no key; the proxy forwards it without an `X-API-Key`.
> **Amended by [ADR 0165](0165-portal-fleet-activity-chart.md):** the home page shows a chart of the fleet's writes or ratings per agent and day (`GET /v1/portal/fleet-activity`).
> **Amended by [ADR 0140](0140-memory-browser-filters.md):** the memory list and the Search page filter by exact state, tags, entity and date ranges (`GET /v1/portal/entries` takes `entities`, the date ranges and `state`; `POST /v1/portal/search` takes `state`).
> **Amended by [ADR 0139](0139-portal-search-explains-the-ranking.md):** the Search page can explain each hit's ranking (`explain` on `POST /v1/portal/search`), over what the key can read.
> **Amended by [ADR 0138](0138-portal-relied-on-page.md):** a "Relied on" page (`GET /v1/portal/relied-on`) of the memories the agent rated helpful that changed since.
> **Extended by [ADR 0123](0123-agent-history.md):** a History page (`GET /v1/portal/history`) of what was done to and by the agent, without naming the admin.
> **Amended by [ADR 0115](0115-portal-needs-attention.md):** a fifth route, `GET /v1/portal/flagged`, and a "Needs attention" page.
> **Amended by [ADR 0116](0116-pin-and-unpin-from-the-portal.md):** the portal can also pin and unpin, audited `via: "portal"`.
> **Amended by [ADR 0118](0118-agent-cleans-up-its-own-work.md):** the portal can also clean up the agent's own work over a time window and undo it (`/v1/portal/cleanup`, `/v1/portal/cleanups`).
>
> **Amended by [ADR 0117](0117-lock-your-own-key-from-the-portal.md):** the portal can also lock the signed-in agent's own key ("This key leaked").

> **Amended by [ADR 0113](0113-retire-an-agent-with-a-successor.md):** the portal's own-memory list and own-withdraw include the memories of agents retired in the caller's favour.

> **Amended by [ADR 0114](0114-key-last-used-in-whoami-and-the-portal-home.md):** the portal home opens with a status card, including when the key was last used.

Amends the "a memory UI for anyone else is still a non-goal" line of SPEC §9 and the "Human read-only UI" row of SPEC §10, and the audit rule of SPEC §12.5 (an author's own withdrawal is not audited). Builds on [ADR 0029](0029-admin-panel-runner-with-a-browser-held-key.md) (a static UI and an allowlisted proxy with the key held in the browser) and [ADR 0091](0091-admin-panel-shared-front-end-modules.md) (the shared front-end modules).

Status: Accepted.

## Context

The people who run agents have no way to see what their agents put into the pool or how the fleet judged it, short of `curl` with the agent's key or asking an admin. The admin panel shows all of it, but only to the admin key, and ADR 0029 keeps its proxy off the data plane so it can never relay an agent's key. ADR 0091 split the panel's widgets from the admin session so that a second app could reuse them. What was left open was the SPEC §9 decision and how such an app signs in, counts and audits.

## Decision

1. **A new runner, `hivemind-portal`** (`HIVEMIND_RUNNER=portal`), built like the admin panel: a static UI plus a same-origin proxy with its own allowlist, strict security headers and the key in the browser tab's `sessionStorage`. The proxy code is shared with the panel (`hivemind.webapp`). It holds no DSN and no Secret, never talks to Postgres, and the entrypoint skips the migration for it. Its settings are `HIVEMIND_PORTAL_API_URL` (required) and `HIVEMIND_PORTAL_API_CA_BUNDLE`.
2. **Agent keys only.** The portal signs a person in with one agent's key, checked with `GET /v1/whoami`. Admin and org keys are turned away with a pointer to the admin panel, and every portal route answers 403 to anything but an active agent's own key (a dev-mode identity included). One key at a time, in its own storage slot (never the admin panel's): to look at another agent, sign out and sign in again.
3. **Four agent-key routes**, each bounded by the key's own visibility (ADR 0011), so the portal shows nothing the agent could not already read:

   | Route | What it does |
   |---|---|
   | `GET /v1/portal/entries` | Lists what the key can read, newest first, with `kind`, `tags`, `scope`, `author`, `include_inactive`, `flagged` and `fleet_id` (so a privileged agent's home fleet can be shown alone) |
   | `POST /v1/portal/search` | `POST /v1/search` with a `fleet_id` filter, ranked the same, but **not counted** in the search counters (ADR 0056), so a person browsing does not move the agents' search numbers |
   | `GET /v1/portal/feedback?direction=given\|received` | The feedback log (ADR 0090) for this agent: the verdicts it gave, or the verdicts on its own memories, on entries the key can read |
   | `POST /v1/portal/entries/{id}/withdraw` | Withdraws one of the agent's own entries. A `reason` is required, and the withdrawal is audited as `entry.withdraw` with actor kind `agent_key`, actor the agent's name and detail `{author, reason, via: "portal"}`. Not even an admin key may withdraw someone else's entry here |

4. **The proxy forwards only** `GET /v1/whoami`, `GET /v1/entries/{id}` (the drawer, with `?history=true`), `GET /v1/pins` (the home fleet's pins), the four portal routes and `GET /v1/health`. Every data-plane write, the counted search and the admin surface are 404s from the portal itself.
5. **Pages:** the agent's memories (withdrawn and superseded included), the verdicts it gave, the verdicts on its memories, its home fleet's memories and pins, and search. Each list exports as CSV like the panel's (ADR 0094). They are the shared tables and drawer of ADR 0091; the drawer gained two options for it, `reasonRequired` and an `entry` argument to `feedbackHref`.
6. **Deployment:** `/v1/portal` joins `/v1/admin` on the example's locked source-range Ingress, off the public API host. Its own kustomization (`deploy/kubernetes/portal/`) with **two replicas, a `minAvailable: 1` PDB** and a `maxUnavailable: 0` rollout like the API (ADR 0026), because people other than the operator use it; a ClusterIP Service; and an example **internal** Ingress that no kustomization applies and that fails closed until edited. The portal is never put on a public ingress. The compose stacks run it on loopback (`:8090`, standalone `:8190`), `make portal` on `:8081`.

## Consequences

- SPEC §9 now allows two memory UIs, the admin panel's and the portal's; anything else stays a non-goal. The portal reads only what the agent's key already reads through the API, so it adds no new read right. Its one write, the withdrawal, is a right the author already had (SPEC §4.1).
- An author's withdrawal through `POST /v1/entries/{id}/withdraw` stays unaudited; one through the portal is audited, so an operator can tell a person's withdrawal from the agent's own. The audit log can now hold `entry.withdraw` rows with actor kind `agent_key`.
- A person holding an agent key sees everything that agent can read, its fleet's memories included. That is already true of the key; the portal makes it easy, which is why it belongs on an internal network only. The portal routes would also give an agent on the internet an uncounted search, so the example public Ingress keeps `/v1/portal` behind the same source-range Ingress as `/v1/admin` (the portal calls the API in-cluster and does not need it).
- No migration and no new audit action: `entry.withdraw` was already in the vocabulary. Upgrade `hivemind-api` before or with `hivemind-portal`; an older API answers 404 to the portal routes.
- The portal serves the admin panel's shared files (`ui.js`, `client.js`, `lists.js`, `csv.js`, `drawer.js`, `charts.js`, `admin.css`, `favicon.svg`) by exact name and none of the panel's other files. A change to one of them changes both apps, which `tests/unit/test_portal.py`, `tests/unit/test_admin_proxy.py` and `test_admin_static_js.py` all check.
