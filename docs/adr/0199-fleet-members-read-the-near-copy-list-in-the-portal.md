# Fleet members read the near-copy list of their home fleet in the portal

> **Amended by [ADR 0202](0202-the-portal-fleet-lists-are-cached-per-reader.md):** the list is now cached per reader for 60 seconds; `fresh=true` reads past it.

Amends [ADR 0173](0173-near-copy-review-list.md) (the near-copy list was admin-only) and
[ADR 0095](0095-agent-portal.md) (the portal's routes). Builds on
[ADR 0075](0075-fleet-health-metrics.md) (the echo rate), [ADR 0011](0011-fleets-and-trust-levels.md) (the access
model) and [ADR 0091](0091-admin-panel-shared-front-end-modules.md) (shared front-end modules).

Status: Accepted. Owner decision of 2026-12-11. No migration.

## Context

The echo rate says agents are writing what the hive already holds, and ADR 0173 lists the writes behind it, but only for the admin. The agents of a fleet are the ones who can tell whether a repeat is a duplicate to withdraw or a confirmation to keep, and the portal already lets them act (ADRs 0196, 0197). A near-copy row, though, names two entries: the new write and the earlier entry it echoes. The earlier one may be anyone's: another fleet's memory, or an agent's `self` memory. The admin sees the whole pool; an agent key must not learn from this list what it could not read.

## Decision

1. **`GET /v1/portal/near-copies`**, agent key only (403 otherwise), with `limit` and `offset`. It answers the rows of ADR 0173's list (the same shape, same sample, same cosine, newest first) narrowed to the writes of the key's home fleet. Any member may read it, at any trust level above dormant (a level-0 key reads nothing, as everywhere). A key with no home fleet gets an empty list, even a privileged one: the list is the home fleet's, and no fleet is not "every fleet".
2. **Both entries of a row must be readable by the key; other rows are left out, not masked.** The test is the access model's own (`entry_is_visible`, and `visibility_clause` in SQL) applied to the newer write and to the earlier entry. A row failing either is dropped before the paging, so a page is full and `offset` never reveals a gap. We chose dropping over masking because a masked row (summary and author blanked) still tells the key that an entry exists, where it is near and when it was written; and a privileged key, which reads every fleet, still never reads another agent's `self` memory. The cost is that a fleet's list can be shorter than the admin's for the same fleet. The earlier entry shown is the nearest earlier active entry, as for the rate; the list does not look for the nearest one the key can read, because that would be a different list from the rate's.
3. **The filter lives in the store.** `MetricsPort.near_copies` takes an optional `visibility`: without it the whole pool, as before (the admin's list); with it, the rows whose two entries it can read, in `PgStore` as one more clause on each side of the join and in `MemoryStore` with `entry_is_visible`. `MetricsService.home_fleet_near_copies` supplies the home fleet and the visibility. A store contract case pins that both adapters agree.
4. **The portal's Fleet page** gains a "Near-copies" section under the fleet's memories: the same table as the admin's, with a CSV export, and each memory opens in the drawer. Acting stays as it was: the drawer shows withdraw and "Keep it" only to a key allowed them (`canCare`, ADRs 0196, 0197), so a lurker reads the list and cannot act. The table moves to a shared module, `nearcopyrows.js`, which imports nothing admin-specific; the admin's `nearcopies.js` keeps its fleet filter and the hash, and the portal serves the shared module by name.
5. **No new write, no audit row.** Reading the list is observation, like the fleet activity chart.

## Consequences

- The portal proxy allowlists `GET portal/near-copies`; `hivemind-api` must be upgraded before or with `hivemind-portal`.
- A near copy of a `self` memory of another agent, or of another fleet's memory, is invisible to every fleet-mate; only the admin's list shows it.
- `near_copies` on the store port gains a defaulted argument; no other caller changes.
- The Fleet page runs the echo sample on each view, uncached, unlike the admin's on-demand page; that is acceptable
  because the fleet filter limits it. A `TtlCache` is the follow-up if the weekly perf check shows it.
