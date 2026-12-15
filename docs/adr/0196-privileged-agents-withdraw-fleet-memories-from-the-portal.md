# Privileged agents withdraw their fleet's memories from the portal

> **Status note:** amended by [ADR 0201](0201-the-fleet-withdraw-cap-is-a-lock.md): the cap is enforced under a per-agent lock, in the same transaction as the withdrawal and its audit row; a burst can no longer pass it.
>
> **Status note:** amended by [ADR 0208](0208-portal-cleanup-stays-open-to-lurkers.md): the contributor floor covers the drawer's Withdraw and Keep it only; the portal cleanup stays open to lurkers (ADR 0118).

Amends [ADR 0095](0095-agent-portal.md) (a portal withdrawal is the caller's own memory only),
[ADR 0141](0141-every-withdrawal-is-audited.md) (the `via` values of a withdrawal) and
[ADR 0123](0123-agent-history.md) (another agent's withdrawal reason is hidden; two fleet summaries
are added). Builds on [ADR 0011](0011-fleets-and-trust-levels.md) (trust levels and scopes),
[ADR 0113](0113-retire-an-agent-with-a-successor.md) (ownership) and
[ADR 0124](0124-admin-restore-of-withdrawn-memories.md) (restore).

Status: Accepted. Owner decision of 2026-12-11.

## Context

A fleet's memories go stale or wrong while their author is busy, retired out of reach of the
inheritance rules, or gone. Only the author, a successor or an admin could withdraw one, so a
privileged agent that read a wrong fleet memory could rate it but not take it out of the briefing,
and the admin was the only fix. The portal's withdraw also took a lurker's (trust level 1) own
memories; the owner decided it starts at contributor.

## Decision

1. **Own or inherited memory: a contributor (level 2) or higher.** `POST /v1/portal/entries/{id}/withdraw`
   refuses a lower level with 403 `forbidden`. This floor is the portal's only; `hive_withdraw` and
   `POST /v1/entries/{id}/withdraw` keep the author's right at any level.
2. **A fleet-mate's memory: a privileged agent (level 3), a `fleet`-scope memory of its own home
   fleet.** The memory must also be visible to the key, as for every portal read. `org` and `self`
   memories of others, memories of any other fleet and a caller with no home fleet are refused with
   403 `forbidden`. The reason is required, non-blank and at most 2000 characters, as before.
3. **Audited as before, with `via: "fleet"`.** The row is `entry.withdraw`, actor the acting agent,
   detail `{author, reason, via: "fleet"}`; an own withdrawal keeps `via: "portal"`. The withdrawal
   unpins the memory as every withdrawal does (ADR 0096).
4. **A cap of 20 fleet-mates' memories in any rolling 24 hours per agent.** Agents can call the
   route themselves, so the cap bounds a runaway or a hijacked key. It is counted from the audit log
   (the actor's `entry.withdraw` rows from the last 24 hours, filtered by `detail.via = 'fleet'` in the
   store query, so own withdrawals never crowd them out): no new table, no counter service. The 21st is refused with 429 `fleet_withdraw_limit`. Own withdrawals do not
   count. The constants live in `domain/fleet_withdraw.py`.
5. **The History page words it.** The author reads "Another agent withdrew this agent's memory"
   with the reason (free text, which may name the acting agent; the owner decided the author sees it);
   the acting agent reads "Withdrew a memory by <author>" with its reason. The acting agent is not
   named to the author: History names no other agent (ADR 0123).
6. **The portal offers Withdraw** on an own memory at level 2 or higher, and on a fleet memory of the
   home fleet at level 3. Move to self stays for own and inherited memories only.
7. **Unchanged:** the admin key's withdraw, `hive_withdraw`, the MCP tool texts and the skill.

## Consequences

- The undo is the admin's restore (ADR 0124), one memory at a time; pins are not restored. There is
  no author-side undo.
- A fleet-mate can retract another agent's memory with a reason on the record; the author sees it in
  History. A wrong or malicious withdrawal is bounded to 20 a day and is always attributable.
- The cap is not a lock: two concurrent calls at the limit can both pass (a race, accepted for a
  limit that is a guard rail, not an accounting).
- A rename of the agent (an admin action) restarts its count, since the audit actor is the name.
  Accepted.
- The memory drawer does not say who withdrew a memory: the API exposes the reason and time, not the
  withdrawer. History does.
- No migration, no new audit action, no MCP change. `FleetWithdrawLimit` is a REST-only error
  (`tests/unit/test_error_mapping.py` keeps the MCP table to the errors MCP raises).
