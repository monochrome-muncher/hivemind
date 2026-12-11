# The admin panel lists the near copies behind the echo rate

> **Amended by [ADR 0199](0199-fleet-members-read-the-near-copy-list-in-the-portal.md):** a fleet member reads the list for its home fleet in the portal (`GET /v1/portal/near-copies`), narrowed to the rows whose two entries it can read; the admin's list is unchanged.
Extends [ADR 0075](0075-fleet-health-metrics.md) (the echo rate) and [ADR 0093](0093-admin-flag-backlog.md) (a list behind a Health number); built the way the memory browser of [ADR 0080](0080-admin-memory-browser-and-activity.md) is.

Status: Accepted. Admin-only and observation-only. No migration.

## Context

The Health page shows the echo rate as one number: of the newest 200 writes of the last 30 days, the share that have an earlier active entry at cosine 0.9 or more. A rising rate means agents are writing what the hive already holds, but the operator cannot see which writes those are, so cannot withdraw the duplicate or decide it is fine. The flag backlog had the same gap until ADR 0093.

## Decision

1. **`GET /v1/admin/near-copies`**, admin key only (403 otherwise), lists the echoes of the rate: the same sample as the number (the newest 200 writes of 30 days with an embedding, as of the request), those whose nearest earlier active entry is at cosine 0.9 or more, newest first, then id. Each row carries the newer memory, the earlier one it echoes (id, summary, author, scope, fleet, `created_at` for each) and the `cosine`. Filters: `fleet_id` (the fleet of the newer memory; a malformed id matches nothing), `limit` and `offset`. The panel's proxy forwards it.
2. **The same rules as the rate, one query.** The sample and the nearest-earlier lookup (one HNSW lookup per sampled write, with search's settings) are SQL fragments the echo-rate query and the list share, so they cannot drift. The earlier entry may be anyone's, as for the rate. The rate itself is unchanged: still cached with the health report, no slower.
3. **A withdrawn write is counted but not listed.** The rate samples writes in any state, as ADR 0075 decided; the list leaves out writes that are no longer active (withdrawn, redacted, superseded), because the admin cannot act on them. So the list can be shorter than the rate's hit count. The earlier entry is always active, as for the rate.
4. **Read live.** The list is computed at request time and not cached: it is the admin's own page, up to 200 lookups, and a fleet filter narrows the lookups it makes. It goes through `MetricsService`, which owns the rate, with the service's clock.
5. **The Health page** shows the list under the flagged memories, with a fleet filter kept in the page's hash (`near_fleet`). The echo-rate row links to it (`#/health?near=1`). Each row shows both memories, with author, scope, fleet and age, and the cosine; either opens in the memory drawer, where the operator reads it and withdraws the duplicate with the existing action. It can be exported as CSV. The two lists on the page now keep each other's filters in the hash.
6. **No new write.** Nothing agent-facing reads the list, and the panel acts only through withdraw.

## Consequences

- The store port gains `near_copies` on `MetricsPort`, in both stores, with a contract case that also pins that the list agrees with the rate's sample.
- The nearest-earlier rule is shared inside each store, so the memory store's rate and list cannot differ either.
- Ties between equally near earlier entries are broken by the index, so which of two identical copies is shown as "the" earlier one may differ between stores. The cosine is the same.
