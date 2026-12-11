# Privileged agents read their fleet's feedback log in the portal

Builds on [ADR 0095](0095-agent-portal.md) (the portal's `given` and `received` feedback pages),
[ADR 0196](0196-privileged-agents-withdraw-fleet-memories-from-the-portal.md) (the privileged level and
the home fleet as the gate for acting on fleet memories) and [ADR 0197](0197-agents-keep-flagged-memories-from-the-portal.md).

Status: Accepted. Owner decision of 2026-12-11.

## Context

The admin panel's Feedback log shows who rated what across entries. An agent in the portal sees only the
verdicts it gave and the verdicts on its own memories. A privileged agent already withdraws or keeps its
fleet-mates' fleet memories (ADRs 0196, 0197); to judge a flagged memory it needs to see who rated the
fleet's memories and what they wrote in their notes, not only the ones it authored.

## Decision

1. **`GET /v1/portal/fleet-feedback`**, agent keys only: every rating on the `fleet`-scope memories of the
   key's home fleet, whoever rated and whoever wrote the memory, newest first. Query: `verdict`,
   `entry_id`, `limit`, `offset`. The reply is `GET /v1/portal/feedback`'s (reporter, verdict, note, when,
   and the rated memory's summary, kind, author, scope, fleet and state).
2. **A separate route, not a third `direction`.** `given` and `received` are both "this agent's side" and
   open to every level; the fleet view has a different gate (403 below level 3) and a different subject (a
   fleet, not the agent). A `direction=fleet` would make one route answer 200 or 403 by a query value and
   give its OpenAPI one enum with two kinds of meaning. The route is the shape of `portal/fleet-activity`,
   the other home-fleet read. `given` and `received` are unchanged.
3. **Privileged only.** A trust level below 3 is refused with 403 `forbidden`; an admin or org key with the
   portal's usual 403. A privileged agent without a home fleet gets an empty list, as `fleet-activity` does.
4. **Narrowed, never widened.** `FeedbackLogFilters` gains `scope` (the rated entry's scope, in both
   stores); the service sets `scope="fleet"` and `fleet_id` to the home fleet on top of the key's
   visibility, so the view can never show more than the key reads. Ratings by revoked agents stay left out
   (ADR 0067), as in every feedback log.
5. **The portal page "Fleet ratings"**, in the nav for a privileged agent only (hidden below level 3; the
   server decides). It reuses the shared feedback table and its CSV export (`lists.js`, `csv.js`) and opens
   a row in the drawer, where the privileged agent can withdraw or keep the memory.

## Consequences

- A privileged agent reads fleet-mates' notes on fleet memories, with the rater's name. The notes were
  already readable one memory at a time in the drawer; this lists them across memories.
- No migration, no new audit action (a read), no MCP change, no new setting.
- Revisit if a lower level should read the view, or the log should span several fleets.
