# Review of the changes since 2.38.0

Date: 2026-12-10. Baseline: `3f54a1d` (main after #646; v2.38.0 is `2ca3990`). Asked for: a
thorough look for bugs, logical flaws and security issues in everything merged since the last
release, #638 to #646. The portal key request (#646) got the most attention, since it adds the
first route that takes no key. Builds on the [full review before 2.36.0](2026-12-06-full-review.md)
and the [Hermes profiles and Codex TUI check](2026-12-08-hermes-profiles-codex-tui-check.md);
what those settled is not repeated.

| PR | Change |
|---|---|
| #638, #639 | Docs drift fixes (core docs; plugin and client docs) |
| #640 | Write-up: org-specific write steering on floor models (docs only) |
| #641 | `hivemind-as` reads the OpenCode and KiloCode `hivemind` entry with a JSONC reader (ADR 0185) |
| #642 | `hivemind-incognito hermes` refuses named profiles (ADR 0186) |
| #643 | Both launchers refuse Codex `--remote` (ADR 0187) |
| #644 | Write-up: Hermes profiles and the Codex TUI, live |
| #645 | `actions/setup-node` 7.1.0 to 7.2.0 |
| #646 | The portal's "Request an agent key", and rejecting a pending agent deletes it (ADR 0188, migration 0039) |

## Result

No vulnerability. The key-less route does what ADR 0188 says and nothing more: fuzzing and
races on Postgres gave no 5xx and broke no invariant. Two logic bugs in #646, each fixed in its
own PR:

| # | Severity | Finding | Fix |
|---|---|---|---|
| 1 | Low | A rejected pending agent's name stayed in fleet merge records, so undoing a merge could move a later agent that took the name into a fleet it was never given | #647 |
| 2 | Very low | A cleanup with `also_revoke` on a pending agent answered `already_revoked: true` | #648 |

The launcher changes (#641 to #643) hold up against the harnesses' own code. The full suite on
the #647 branch: 5,418 passed (Postgres included); `make check` clean on both fix branches.

## Findings

### 1. A rejected name stayed in fleet merge records (low, #647)

ADR 0188 deletes a rejected pending agent with its stale key rows and the names it left in a
rename (`src/hivemind/store/pgstore/agents.py:70`, `:83-90`) and says nothing else references
it. A fleet merge or move does: it lists the agents it moved by name in
`fleet_merges.moved_agents`, and its undo moves every agent of those names whose home is still
the target back to the source (`src/hivemind/store/pgstore/fleet_merge.py:126-129`, called at
`:718`). A rename keeps that list in step (`src/hivemind/store/pgstore/agent_rename.py:86`); the
rejection did not.

A pending agent lands in that list when it has a home fleet and that fleet is merged or moved.
`PATCH /v1/admin/agents/{name}` sets a home fleet for any status
(`src/hivemind/api/routes/admin_agents.py:100`); the panel offers it only for an active agent
(`src/hivemind/admin/static/agents.js:213`).

Reproduced on Postgres: a pending `ci-bot` got a home fleet `team-a` through the PATCH; `team-a`
was merged into `team-b`; `ci-bot` was rejected; the portal took `ci-bot` again under the owner
alias `mallory`, and the admin activated it into `team-b`. Undoing the merge answered
`agents_restored: ["ci-bot"]` and moved mallory's agent to `team-a`, a fleet it was never given.

Every step but the new request needs the admin, and the undo's answer names the agent it moved,
so this is a logic bug, not a hole. The fix (ADR 0189, amending ADR 0188):

- A rejection removes the name from `moved_agents` of every merge and move record, undone ones
  too (a later rename of whoever takes the name would rewrite them), in the transaction that
  deletes the agent; the in-memory store does the same.
- The undo reads the names in the statement that moves agents back. An independent review of the
  first version found that an undo already moving entries back still used the list it loaded at
  the start, so a rejection and a rename of another agent to the freed name could commit in
  between; reproduced by holding a lock on one merged entry.
- `hivemind-keys reject` had its own copy of the statements and skipped the per-name advisory
  lock ADR 0188 says the delete takes (`src/hivemind/store/keys.py:76-78`, `:395-407`). It now
  runs the admin route's helper under that lock.
- Removing the name updates rows that a rename, another rejection or an offboarding may lock in
  another order. The first version of the fix let the loser of such a deadlock answer 500;
  `reject_pending` now turns it into the retryable 503 `fleet_busy`, as a rename does.

No migration: #646 is not released, and nothing deleted agent records before it.

### 2. A cleanup claimed a pending agent was already revoked (very low, #648)

`POST /v1/admin/agents/{name}/cleanup` with `also_revoke: true` asks
`AccessService.revocable` first (`src/hivemind/services/agent_cleanup.py:200-202`). Since #646,
`REVOCABLE` holds only `active` (`src/hivemind/domain/access.py:53`), so `revocable` answered
`False` for a pending agent (`src/hivemind/services/access.py:487-497`) and the route reported
`already_revoked: true` (`agent_cleanup.py:227-228`) for an agent that was never revoked.
`revocable` now refuses a pending agent with the 409 `invalid_status` ("reject it instead")
that `revoke` gives, before anything changes. The panel offers a cleanup only for active and
revoked agents (`src/hivemind/admin/static/agents.js:332-333`), so only a hand-made API call
reached it, and a pending agent has nothing to clean.

## Left to the owner

None of these is a bug; they follow from choices ADR 0188 made, or are hardening ideas.

- **The ingress split is the only gate on the key-less route.** `POST /v1/portal/register` is
  public to the API (`src/hivemind/api/guards.py:18`) and to the portal proxy
  (`src/hivemind/webapp.py:44`). In the example manifests the `hivemind-admin-api` Ingress takes
  `/v1/portal` behind its source ranges (`deploy/kubernetes/optional/ingress.yaml:74-114`,
  ranges at `:81`), and the NetworkPolicy limits who reaches the API in-cluster (it is
  optional). An operator with their own ingress that routes `/v1/portal` publicly, or a cluster
  without the NetworkPolicy, lets anyone who reaches it create pending agents. The release note
  should say so, with a check: `curl -X POST https://<public-host>/v1/portal/register` must
  answer 403 or 404; a 422 means the route is reachable.
- **Who can probe names.** Anyone who reaches the route learns whether a name is taken (409)
  or free (201, which leaves a pending request the admin sees). Before #646 only an org-key
  holder could. ADR 0188 accepted the status answer for a matching alias; existence probing is
  the same trade.
- **A flood stays a chore.** The owner chose no cap. The admin agent list is not paginated and
  each rejection is one call, so a few thousand junk requests are slow to clear by hand. A
  bulk reject would be a separate decision.
- **An offboarding can be kept busy.** It acts on every agent whose owner alias is exactly the
  one given, and its apply is refused with 409 `offboard_changed` when the agents differ from the
  preview. Someone who knows the alias and can reach the route can register a new pending agent
  under it between the admin's preview and apply. Rejecting the junk first, or retrying, gets
  through.
- **No Origin check in the proxy.** Cross-site forms cannot post JSON: FastAPI 0.165 parses a
  body as JSON only for a JSON content type, so a form or `text/plain` post gets 422, and a JSON
  post needs a CORS preflight the proxy does not answer. A DNS-rebinding page against a portal
  reachable by IP could still create pending agents. Refusing a cross-site `Origin` or
  `Sec-Fetch-Site` in `src/hivemind/webapp.py` would close that.
- **The portal history says an admin registered the agent.** `by` is `admin` for every actor
  that is not an agent key (`src/hivemind/domain/history.py:112-117`), so a portal request, like
  an org-key registration before it, shows as an admin's doing. Cosmetic.

## What was checked and found sound

- **The key-less route, fuzzed.** About 1,500 requests to `POST /v1/portal/register` on a
  migrated Postgres pool: random JSON bodies (long, empty, nested, wrong types, NUL, lone
  surrogates, bidi and zero-width characters in name, alias and note), raw garbage bodies and
  non-JSON content types. Answers: 422 for 1,467, 201 for 16, 200 for 14, 409 for 12; no 5xx.
  The note is capped at 500 characters with control and zero-width characters refused
  (`src/hivemind/domain/validation.py:54`, `:243`, `:289`); the body cap applies to the route
  like any other.
- **Races, on Postgres.** 60 rounds of concurrent requests (case variants of one name, several
  aliases), rejections, activations and renames: no 5xx, never two case variants of one name,
  no credential for a non-active agent, no orphaned or clashing former name. An activation racing
  a rejection wins whole or loses whole, as ADR 0188 says.
- **What a rejection leaves.** A pending agent never had a key, so it has no entries, ratings,
  pins, succession (`src/hivemind/store/pgstore/successions.py:60-63` refuses a pending agent on
  either side) or cleanup record (an empty cleanup stores none). Merge records were the one
  exception, finding 1. Offboarding's rejections share the same helper.
- **The note and the alias never reach an agent.** The note is on `AdminAgentOut` only, never in
  `hive_whoami`, `GET /v1/whoami` or the portal; the panel renders it as text.
- **Front ends.** The request form and the panel's reject dialog build the page with `textContent`
  and attributes only (`src/hivemind/admin/static/ui.js`); the CSV export neutralises formulas.
  The portal proxy allowlists only `POST portal/register` without a key
  (`src/hivemind/portal/app.py:48`), refuses dot segments and sends only `x-api-key`,
  `content-type` and `accept` upstream; the CSP has `form-action 'none'`
  (`src/hivemind/webapp.py:49`).
- **Path tricks at the ingress.** nginx matches `location` prefixes on the decoded, slash-merged
  path and Starlette routes on the decoded path, so `%2F`, `%6c`, `//` and dot segments land on
  the same side of the `/v1/portal` split in both; a different case is a 404.
- **Migration 0039.** The new action and actor kind are in the CHECK lists; the rollback restores
  the previous lists, deletes the `agent.reject` and `portal` audit rows and is registered with
  `--discard-audit-rows`. Checked against migrations 0014 and 0036 by script.
- **Metrics and reports.** Pending agents add no Prometheus series (those need entries or
  ratings), and the usage report is cached, so a flood of requests does not grow either.
- **`hivemind-as` JSONC reader (#641).** It expands `{env:}` as OpenCode does, refuses
  `{file:}` where it cannot follow it, any parse error, and an unset variable with a `.env` in
  the folder; a duplicate key refuses if any copy is bad. The open gaps are the ones ADR 0185
  lists.
- **Hermes named profiles (#642).** Compared with the pinned Hermes source (`a6d60eda`, v0.23.6):
  the launcher reads `-p`, `--profile` and `--profile=` as Hermes's `scan_profile_flag` does
  (`hermes_cli/_parser.py:440`): the first one wins, and nothing after `--` counts. They differ
  only when a top-level value flag is followed by a bare `-p` (`--model -p default -p work`),
  and Hermes's own argument parser then stops with "expected one argument" before any session
  starts.
- **Codex `--remote` (#643).** The 0.174.0 binary's strings show `--remote` as the remote app
  server flag; `CODEX_EXEC_SERVER_URL` and `codex remote-control` exist but do not attach a
  session to another app server. The binary was read, not run.
- **setup-node (#645).** The pinned SHA `8fccf151` is the `v7.2.0` tag (`git ls-remote`).
- **Docs (#638, #639).** Checked against the code they describe. The "text check" wording #639
  gave the `hivemind-as` key check was replaced when #641 merged, so nothing is stale. #640 and
  #644 record earlier work and were not re-run.

## Release notes

The next release ships #640 to #648. Its notes should carry the ingress warning above for
operators with their own ingress, and mention ADR 0189 next to ADR 0188.
