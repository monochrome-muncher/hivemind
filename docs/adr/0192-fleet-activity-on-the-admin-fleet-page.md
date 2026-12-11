# The fleet activity chart on the admin fleet page

Amends [ADR 0165](0165-portal-fleet-activity-chart.md) (decision 2, the data). Builds on [ADR 0091](0091-admin-panel-shared-front-end-modules.md) (one more shared module) and [ADR 0080](0080-admin-memory-browser-and-activity.md) (the admin's activity view). Amends SPEC §5.1.

Status: Accepted.

## Context

The admin panel's fleet page (`#/fleet?id=…`) shows a fleet's members, pins, memories, flag backlog, merges and audit log, and three numbers for the window. When it was built there was no per-fleet daily series, so it had no chart: the admin's activity view (`GET /v1/admin/activity`) gives daily totals for the whole pool and per-fleet totals, never a fleet's days. The portal's fleet activity chart (ADRs 0165, 0167) has since added that series, per member and UTC day, but only for the key's own home fleet.

## Decision

1. **A route for any fleet.** `GET /v1/admin/fleets/{fleet_id}/activity?days=N` (admin key; `days` 1 to 90, default 30; on the admin panel's allowlist) answers the same reply as `GET /v1/portal/fleet-activity`, for the named fleet. An unknown fleet is 404. The members are the agents whose home fleet is that fleet now, in any status, as in ADR 0165.
2. **The admin's view counts everything.** The store call runs with the admin's visibility, so writes and ratings count every memory, private ones included. That is what the admin's activity view and feedback log already show per agent (ADRs 0080, 0090).
3. **One cache.** `FleetActivityService.fleet_report(fleet_id, visibility, days)` serves both routes; the portal's `report` passes the key's home fleet. The cache key gains the fleet, since one admin visibility now reads many fleets; size, TTL and invalidation are unchanged.
4. **One chart.** `fleetchart.js` moves from the portal into the admin panel's shared modules and the portal serves it from there. The card takes the note under the chart as an option: the portal says the numbers count what the key can read, the admin page says they count every memory. On the fleet page the card follows the page's own window (7, 30 or 90 days) instead of its 7 and 30 days toggle, so the page has one window. It sits under the fleet's details and is left out for a merged fleet, which has no members.

## Consequences

- The fleet page answers "is this fleet busier or quieter, and who does the work" without leaving the panel.
- The admin's numbers for a fleet can be higher than a member sees on the portal, because private memories count. The note under each chart says which.
- The same activity-only rules hold: agents by name, never ranked, nothing in retrieval reads it.
