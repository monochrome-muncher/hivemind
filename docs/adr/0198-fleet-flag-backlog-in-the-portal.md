# The portal lists the home fleet's flagged memories

> **Amended by [ADR 0202](0202-the-portal-fleet-lists-are-cached-per-reader.md):** the backlog is now cached per reader for 60 seconds; `fresh=true` reads past it.

Amends [ADR 0115](0115-portal-needs-attention.md) (the Needs attention page lists only the caller's own and
inherited memories). Builds on [ADR 0093](0093-admin-flag-backlog.md) (the flag backlog),
[ADR 0196](0196-privileged-agents-withdraw-fleet-memories-from-the-portal.md) and
[ADR 0197](0197-agents-keep-flagged-memories-from-the-portal.md) (who may act on a fleet memory).

Status: Accepted. Owner decision of 2026-12-11.

## Context

Since ADRs 0196 and 0197 a privileged agent can withdraw or keep a fleet-mate's `fleet` memory from the portal,
yet the page that lists what is flagged only shows the caller's own memories. A member of a fleet has no way to
see which of the fleet's shared memories other agents called stale or wrong, short of the admin panel.

## Decision

1. **`GET /v1/portal/fleet-flagged`**, agent key only (403 for any other key), lists the active `fleet`-scope
   memories of the caller's **home fleet** with a standing `stale` or `wrong` verdict, whoever wrote them,
   oldest standing flag first, in the ADR 0093 row shape. `older_than_days` (0 to 3650) keeps entries first
   flagged longer ago, as on the admin route; `limit` and `offset` page it. There is no orphan filter. The
   answer is empty for a key with no home fleet or that reads nothing (level 0), as `GET /v1/portal/fleet-activity`
   is. `self` and `org` memories and other fleets' memories never appear, and the key's visibility still bounds
   the list.
2. **Any trust level may read it.** Reading the backlog tells a member nothing its key could not already read:
   the entries and their verdicts are visible to the whole home fleet. **Acting stays gated** by the rules of
   ADRs 0196 and 0197 (own memory at contributor or higher, a fleet-mate's at privileged); the drawer already
   offers "Withdraw" and "Keep it" per those rules.
3. **A separate route, not a flag on `GET /v1/portal/flagged`.** The two views answer different questions with
   different parameters (the fleet view takes an age, the own view none), and the own route keeps its shape and
   its meaning ("what is mine"). One more allowlist entry is the whole cost.
4. **One more filter in the store.** `list_flag_backlog` takes a `scope` in its filters (both `PgStore` and
   `MemoryStore`), because the fleet id alone also matches a `self` memory written while in that fleet.
   `FeedbackService.fleet_flag_backlog` fills it with `fleet` and the home fleet.
5. **The "Needs attention" page gets two tabs**, "This agent" (the page as it was) and "Whole fleet" (shown only
   with a home fleet), the latter with an age filter and the CSV export the own view has. Both use the shared
   flagged table, which shows the Author column; opening a row opens the drawer.

## Consequences

- A fleet's members can work through what is flagged in shared memory, and a privileged agent can then withdraw
  or keep it from the same page.
- A lurker sees flagged fleet memories it cannot act on; the page text says who can.
- No migration. `entries` has no index on `fleet_id` or `scope`, so the fleet and scope filter is a sequential scan
  of `entries`, as the admin's fleet filter is today; that is acceptable at current pool sizes (around a thousand
  active entries). If the weekly perf check shows it, the follow-up is an index on `entries (fleet_id, scope)
  WHERE state = 'active'`.
- The portal rows never carry `orphaned` as true: whether a fleet-mate is revoked or idle stays the admin's to see.
