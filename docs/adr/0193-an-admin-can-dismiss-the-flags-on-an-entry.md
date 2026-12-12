# An admin can dismiss the flags on an entry

> **Amended by [ADR 0203](0203-undo-a-flag-dismissal.md):** a dismissal can be undone, by an admin or from the portal on this gate; the flags it covered stand again.

> **Amended by [ADR 0197](0197-agents-keep-flagged-memories-from-the-portal.md):** an agent may also keep a flagged memory from the portal (its own at contributor or higher, a fleet-mate's fleet memory of its home fleet at privileged); "only an admin" below no longer holds.

Builds on [ADR 0075](0075-fleet-health-metrics.md) (the flagged backlog and orphaned flagged counts), [ADR 0093](0093-admin-flag-backlog.md) (the admin flag backlog), [ADR 0115](0115-portal-needs-attention.md) (the portal's Needs attention page), [ADR 0121](0121-overview-needs-you-row.md) (the Overview's Needs you row), [ADR 0124](0124-admin-restores-a-withdrawn-memory.md) (the admin entry action it copies) and [ADR 0027](0027-audit-log-of-admin-actions.md). Amends SPEC §4.2, §5.1 and §12.5.

Status: Accepted.

## Context

An active entry with a standing `stale` or `wrong` verdict waits in the flag backlog until someone supersedes or withdraws it. When the admin has checked and the flag is wrong, neither is right: the memory is fine. There was no way to say so, so the entry stayed in the backlog list, in the health counts `flagged_backlog_14d` and `orphaned_flagged` (and so in the Overview's Needs you row and the Prometheus gauges), and in the portal's Needs attention page, for good.

## Decision

`POST /v1/admin/entries/{id}/dismiss-flags` with `{reason}` (required, not blank, at most 2000 characters like a withdraw or restore reason, ADR 0040). Admin key only: any other key gets 403 before anything about the entry is looked up, and the service checks it too. The route is on the admin panel's allowlist and not on the portal's. The answer is `{at, reason}`, the dismissal as stored; the reason is stored trimmed.

It needs an **active** entry: a withdrawn or superseded one has no place in the backlog, so it gets 409 (`EntryNotActive`, code `conflict`, as a second withdrawal does). An unknown or unreadable id is 404.

### What a dismissal covers

A dismissal is one row per entry: when it was made and why. It covers the `stale` and `wrong` verdicts whose `updated_at` is **at or before** that time. A flag filed, or re-filed, after it is not covered: a feedback upsert bumps `updated_at`, so a reporter who flags the entry again puts it back in the backlog. Its 14-day age then starts from the oldest flag that is not covered, not from the first flag ever filed.

A second dismissal replaces the first: the cut-off moves to now and the reason changes. Each one is in the audit log.

The cut-off is stamped by the database clock, the one that stamps feedback, so an app pod whose clock runs ahead cannot cover a flag filed just after. The cut-off is when the admin confirms, not when the drawer was read: a flag filed in between, or whose write started before the dismissal, is covered too. That window is seconds at most, and the reports stay visible on the memory.

A dismissal stays with the memory through a withdrawal and a restore: restoring brings it back without its old, dismissed flags in the backlog.

### What it changes, and nothing else

Covered flags are left out of exactly these:

- The flag backlog list, which serves `GET /v1/admin/flagged` and `GET /v1/portal/flagged`. An entry with no uncovered flag is not listed, and `first_flag_at` is the oldest uncovered one. The verdict counts on a listed row still count every report.
- The two health counts `flagged_backlog_14d` and `orphaned_flagged`, so the Health page, the Needs you row and the Prometheus gauges follow.

Nothing else changes: ranking and the quality multiplier, the correction note on hits, `contested`, the memory browser's "Flagged only" filter, a pin's flagged check, `upstream_changed`, `relied_on_changed`, the verdict counts, the feedback log and the rater metrics (ADR 0068). The verdict rows are never edited or deleted, and agents still see the reports on the entry. A dismissal says the admin looked and is keeping the memory; it does not say agents were wrong to report it.

### Storage

Migration `0040` creates `flag_dismissals (entry_id uuid PRIMARY KEY REFERENCES entries(id) ON DELETE CASCADE, dismissed_at timestamptz NOT NULL, reason text NOT NULL)` and adds `entry.dismiss_flags` to the audit action CHECK. It is expand-and-contract safe (ADR 0020): a new table nothing else reads, and a wider CHECK; an older pod ignores both. Rolling it back drops the table, so every dismissed flag is back in the backlog, and deletes the `entry.dismiss_flags` audit rows the older CHECK cannot hold (`--discard-audit-rows`, ADR 0119).

The feedback port gains `dismiss_flags(entry_id, reason, at=None)` (no `at`: the store's clock) and `get_flag_dismissal(entry_id)`, on both adapters, with a contract case that both pass. The orchestration is in `GovernanceService`, with the other admin entry actions.

### Audit

`entry.dismiss_flags` (target: the entry id; detail `{author, reason, flags}`, with `flags` the number of standing stale and wrong verdicts at the time). It is not in the agent history's subject filter (ADR 0123), which would need its own index.

### Admin panel

The admin entry read (`GET /v1/admin/entries/{id}`, what the drawer fetches) gains `flags_dismissed: {at, reason}`, null when there is none. The agent-facing entry shape and the MCP tools are unchanged. In the memory drawer an active entry with any `stale` or `wrong` verdict shows a **Keep it** button, which opens a reason dialog; the drawer shows the latest dismissal under the feedback. The drawer takes the action as a callback (`dismissFlags`) only the admin panel passes, so the portal, which shares the drawer (ADR 0091), has no button. The open Health list and the Overview refresh after a dismissal.

## Consequences

- An admin can clear a backlog entry whose flags are wrong without hiding the reports or changing how it ranks.
- A dismissal is not a verdict about the reporters. Ranking, the rater metrics and the flag counts per agent still see every flag.
- The backlog and the health counts now read `flag_dismissals` with a left join on the entry id (its primary key), so their cost does not change in a pool with no dismissals.
- Migration `0040` is the head. Rolling back to `0039` restores the earlier backlog.
