# Agents keep flagged memories from the portal

> **Amended by [ADR 0203](0203-undo-a-flag-dismissal.md):** a dismissal can be undone, by an admin or from the portal on this gate; the flags it covered stand again.

Amends [ADR 0193](0193-an-admin-can-dismiss-the-flags-on-an-entry.md) (only an admin dismisses flags) and
[ADR 0095](0095-agent-portal.md) (the portal's routes). Builds on
[ADR 0196](0196-privileged-agents-withdraw-fleet-memories-from-the-portal.md) (the same gate as a portal
withdrawal), [ADR 0123](0123-agent-history.md) (History wording) and
[ADR 0115](0115-portal-needs-attention.md) (the portal's Needs attention page).

Status: Accepted. Owner decision of 2026-12-11.

## Context

A memory with a standing `stale` or `wrong` verdict waits in the flag backlog until it is superseded,
withdrawn or, since ADR 0193, kept by an admin. The author or a privileged fleet-mate who has checked and
finds the flag wrong could only ask the admin; Needs attention kept listing the memory. ADR 0196 gave the
same agents the stronger power, to withdraw, so the weaker one, "keep it", belongs with them.

## Decision

1. **Own or inherited memory: a contributor (level 2) or higher.** `credential.owns(entry.author)` as for a
   withdrawal. A lower level is refused with 403 `forbidden`.
2. **A fleet-mate's memory: a privileged agent (level 3), a `fleet`-scope memory of its own home fleet.**
   The rule is the one ADR 0196 wrote for withdrawing, now `may_act_on_fleet_memory` in
   `domain/fleet_withdraw.py` (the constants lost their `WITHDRAW` in the name where they are shared).
   Anything else is 403; a memory the key cannot read is 404.
3. **A reason is required** (non-blank, at most 2000 characters, as ADR 0193), and the memory must be
   active: 409 `conflict` otherwise.
4. **`POST /v1/portal/entries/{id}/dismiss-flags`**, agent keys only, with the admin route's request and
   response (`{reason}` in, `{at, reason}` out). The admin route is unchanged; both call one private body in
   `GovernanceService`, which differs only by who may call and the audit `via`.
5. **Audited as `entry.dismiss_flags`**, actor the acting agent, with the admin's detail
   `{author, reason, flags}` plus `via: "portal"` (own or inherited memory) or `via: "fleet"` (a
   fleet-mate's). The admin's row has no `via`.
6. **No daily cap.** Unlike a withdrawal, a dismissal is cheap to undo: any flag filed after it puts the
   memory back on the backlog, nothing is hidden from search or from agents, the reports stay, and the admin
   sees every dismissal in the audit log. A runaway key can quiet a backlog but destroys nothing.
7. **The History page words it.** The acting agent reads "Kept a memory despite its flags" for its own
   memory and "Kept a memory by `<author>` despite its flags" for a fleet-mate's; the author reads "Another
   agent kept this agent's memory despite its flags", never naming the other agent (ADR 0123); an admin's
   dismissal reads "An admin kept a memory by `<author>` despite its flags". The reason is shown to the
   author and the actor. To find the author's rows, `entry.dismiss_flags` joins `AUTHOR_DETAIL_ACTIONS`, with
   a partial index on `detail.author` (migration `0041`, as 0035 did for a move to self).
8. **The portal drawer offers "Keep it"** on an active memory with stale or wrong verdicts, behind the
   same predicate as Withdraw (`canCare` in `session.js`; the server decides). The drawer takes a new
   `canDismissFlags` hook, default always, which the admin panel leaves as it is.

## Consequences

- Needs attention and the health counts drop a memory an agent kept, as for an admin's dismissal.
- A fleet-mate can quiet another agent's flags with a reason on the record; the author sees it in History.
- The portal drawer does not show the earlier dismissal: the data-plane entry read has no
  `flags_dismissed` (only the admin read has), and this decision does not widen it.
- Migration `0041` only adds an index; its rollback drops it and removes no audit row. `0041` is the head.
- No new audit action, no MCP change, no new setting.
