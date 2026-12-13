# The portal's fleet flag backlog and near-copy list are cached per reader

Amends [ADR 0198](0198-fleet-flag-backlog-in-the-portal.md) and
[ADR 0199](0199-fleet-members-read-the-near-copy-list-in-the-portal.md), which left both lists uncached. Builds on
[ADR 0174](0174-tag-directory-for-people.md) and [ADR 0165](0165-portal-fleet-activity-chart.md) (the `TtlCache`
those use).

Status: Accepted. Owner request of 2026-12-11. No migration.

## Context

`GET /v1/portal/fleet-flagged` and `GET /v1/portal/near-copies` run their query on every view. Every fleet member
can open them, and the Fleet page loads the near-copy list each time it is shown. The near-copy list is the costly
one: it looks up the nearest earlier entry for each of the newest 200 writes. On a throwaway pool of 20,000
entries with 1,024-dimension vectors, one page took 1.6 s for a fleet member and the flag backlog 4.6 ms. The admin's
lists are read live, but only the admin opens them.

## Decision

1. **Each list is cached for 60 seconds per reader and page**, in a `TtlCache` (256 entries, oldest out) held by the
   service that answers it: `FeedbackService.fleet_flag_backlog` and `MetricsService.home_fleet_near_copies`.
   The key is the reader's whole `Visibility` (agent, inherited agents, trust level and home fleet) with the page
   parameters (`older_than_days`, `limit`, `offset`). A cached answer is therefore only ever served to the reader it
   was computed for: it never crosses fleets, trust levels or agents, and no new visibility rule is needed.
2. **A withdrawal, a restore, a move to `self`, a "Keep it", its undo (ADR 0203) or a redaction drops both caches** in the process that
   made it (`GovernanceService.on_change`): the REST API's, for the portal and the admin panel. So do the events
   that drop the other caches: a merge, a cleanup, an owner change and a rename. A drop that fails is logged and
   never fails the change, which has already committed. A redaction drops them so the wiped summary is not served
   from the cache.
3. **Everything else shows within the minute**: new flags, new writes, supersessions, and changes made in another
   process, such as an MCP `hive_withdraw` (the MCP runners hold their own services) or an action answered by the
   other REST replica (each replica has its own cache and two run by default, ADR 0026). New flags and writes are
   frequent, and dropping the caches on each would leave them empty most of the time.
4. **`fresh=true` reads past the cache** and stores what it reads. For a minute after an action in the drawer, the
   portal sends it on every read of that list, whichever page or filter, so the agent does not see again the memory
   it just withdrew or kept, even from the other replica. Any agent key may send it; it costs what every read cost
   before this decision.

## Consequences

- A reload, a tab switch or a return to the Fleet page within a minute costs nothing; the measured page went from
  1.6 s to about a microsecond on a hit.
- A fleet-mate on another replica, or anyone after an MCP withdrawal, may still see a withdrawn or kept memory for
  up to a minute; a redacted summary can linger as long on the other replica.
- Both routes gain an optional `fresh` query parameter; the portal proxy passes query strings through unchanged.
- The near-copy query itself is untouched. On the synthetic pool, Postgres chose a sequential scan for the nearest
  earlier lookup, so the uncached cost grows with the pool; the weekly performance check is the place to look at it.
