# Review of the changes since 2.39.1

Date: 2026-12-11. Baseline: `bd381de` (main after #665; v2.39.1 is `234ff1c`). Asked for: a
full, high-effort look for bugs and vulnerabilities in everything merged since the last release
(#654 to #665), and a second look at the two releases before it, v2.39.0 (#638 to #649) and
v2.39.1 (#651, #652). Builds on the [review of the changes since 2.38.0](2026-12-10-review-since-2.38.0.md),
which fuzzed and raced the key-less portal request; what it settled is not repeated.

| PR | Change |
|---|---|
| #654 | Fleet activity chart on the admin fleet page (ADR 0192) |
| #655 | Admin "Keep it": dismiss the flags on a memory (ADR 0193, migration 0040) |
| #656 | Proxy refuses cross-site state-changing calls; opt-in Host allowlists (ADR 0194) |
| #657 | Bulk reject and a paged waiting queue (ADR 0195) |
| #658 | Privileged agents withdraw fleet memories from the portal, capped at 20 a day (ADR 0196) |
| #659 | Agents keep flagged memories from the portal (ADR 0197, migration 0041) |
| #660 | Fleet flag backlog in the portal (ADR 0198) |
| #661 | Near-copy list in the portal (ADR 0199) |
| #662 | Fleet feedback log for privileged agents (ADR 0200) |
| #663 to #665 | Restyle and workbench layout of the admin panel and the portal (front end only) |
| #651, #652 | Skill takes repo URLs from `git remote` (ADR 0190); Hermes v1.0.2 pin and `HERMES_HOME` real-path check (ADR 0191) |

## Result

One finding, fixed. No other vulnerability: every new portal route keeps to the key's home fleet
and to the access model, the proxy checks do what ADR 0194 says, and the migrations roll back
cleanly.

| # | Severity | Finding | Fix |
|---|---|---|---|
| 1 | Medium | The daily cap on fleet withdrawals (20 per privileged agent) could be passed by sending the calls in parallel: 40 at once passed 38 times | #666 (ADR 0201) |

The full suite on main: 5,682 passed with Postgres; on the #666 branch 5,692 passed, and
`make check` is clean.

## Finding

### 1. The fleet withdraw cap could be burst past (medium, #666)

ADR 0196 caps a privileged agent at 20 fleet-mates' memories in a rolling 24 hours, because agents
may call `POST /v1/portal/entries/{id}/withdraw` themselves and a runaway or hijacked key must not
empty a fleet. The service counted the actor's `entry.withdraw` audit rows
(`src/hivemind/services/governance.py:93`, `:111`) and wrote the new row afterwards, in a separate
call after the withdrawal (`:100`). Every request of a burst read the same count before any row
landed. On Postgres, 40 parallel withdrawals by one privileged key at 40 fleet memories gave
38 x 200 and 2 x 429. ADR 0196 had accepted only "two concurrent calls at the limit".

Fix: a new store step, `withdraw_entry_within_cap`, takes an advisory lock on the acting agent,
counts, withdraws and inserts the audit row in one transaction (`PgStore`, and `MemoryStore` under
its lock). The waits are bounded by the fleet write timeout and end as 503 `fleet_busy`. A Postgres
test fires 40 parallel calls and gets exactly 20 x 200 and 20 x 429; it fails on main. ADR 0201
amends 0196 and 0027 (the audit row of this one action is now atomic with it). Reviewed by an
Opus reviewer; its points (glossary "cap", ADR notes, bounded lock wait) are in the PR.

## What was checked and holds

Live on Postgres with real keys: five agents at trust levels 1 to 3 in two fleets, fleet, self and
org memories, flags from inside and outside the fleet.

- **Fleet scoping of the new portal actions.** Withdraw and Keep it on another fleet's memory, an
  org memory, another agent's self memory, or as a lurker: 403 or 404 in every case
  (`src/hivemind/domain/fleet_withdraw.py:28` ties the fleet path to the home fleet and `fleet`
  scope). Odd ids (`..`, `%2e%2e`, braces, 300 characters, the nil UUID) answer 404; uppercase and
  dash-less spellings of a real id resolve to it, as everywhere else. Blank, NUL and overlong
  reasons answer 422.
- **New portal reads.** `fleet-flagged` and `near-copies` read through the key's visibility
  (`src/hivemind/services/feedback.py:315`, `src/hivemind/store/pgstore/metrics.py:703`, both
  sides of a near-copy); level 0 reads nothing; `fleet-feedback` is 403 below level 3
  (`feedback.py:262`) and narrowed to the home fleet's `fleet` memories, so an `entry_id` of another
  fleet returns nothing. A privileged key reads every fleet's fleet memories by design
  (`src/hivemind/store/pgstore/sql_common.py:232`), so its near-copy list can pair a home-fleet
  write with another fleet's memory; that is ADR 0011's reach, not a leak. Portal flag rows never
  say "orphaned" (`src/hivemind/api/routes/portal.py:253`).
- **History wording.** A fleet withdrawal or keep names no other agent to the author; the reason
  shows only to the author and the actor (ADR 0123 holds).
- **Flag dismissal.** The backlog and health counts skip flags filed at or before the dismissal on
  the DB clock; re-filing a verdict bumps `updated_at`, so a newer flag re-enters the backlog.
  Five parallel Keep its all succeed and leave one row; migration 0040's rollback drops the table and
  its audit rows, 0041 is a concurrent index.
- **Proxy checks (#656).** Cross-site is decided by `Sec-Fetch-Site`, else `Origin` against `Host`
  (`src/hivemind/webapp.py:109`); GETs need the key header, which a cross-site page cannot send
  without a preflight the proxy never answers. The Host allowlist (`:162`, `:335`) cannot be
  matched by a rebinding name: `name:*` needs the colon right after the name, so
  `localhost.evil.example` does not match `localhost:*`. With the list empty, as by default, DNS
  rebinding still reaches the key-less register route; ADR 0194 and the 2.39.0 release note say to
  set the portal list.
- **Front end.** No new HTML sink: agent-written text reaches the page through `textContent`;
  CSV exports keep the formula guard; author links are hash routes.
- **Bulk reject (#657).** Names are bounded and checked like the single route; one failing name
  skips, not stops. See the note below.
- **v2.39.0 and v2.39.1.** #647 and #648 (the fixes from the last review) hold; the
  `HERMES_HOME` real-path check in `hivemind-incognito` quotes `$native` in its `case` patterns and
  fails closed on `~`, `$`, edge white space and a missing folder with `.` or `..`.

## Notes for the owner (no change made)

- **Requests are rejected by name only.** The waiting queue remembers each pick with its
  registration time and drops a pick whose request changed on the next refresh
  (`src/hivemind/admin/static/agents.js:445`), but the call sends names only (`:379`), as the
  single reject and activate do. If a request is rejected elsewhere and the name is requested again
  in the seconds between a refresh and the click, the admin acts on the newer request. Activation
  shows the key to the admin only, so nothing is handed to the newcomer. Low value to change.
- **Uncached reads open to every member.** The portal near-copy list runs the echo sample on each
  view and the fleet flag backlog groups the fleet's ratings on each read; ADRs 0198 and 0199 name
  the follow-ups (an `entries(fleet_id, scope)` index, a `TtlCache`) for the weekly perf check.
