# The fleet withdraw cap is a lock

Amends [ADR 0196](0196-privileged-agents-withdraw-fleet-memories-from-the-portal.md) (the daily cap
on fleet withdrawals) and [ADR 0027](0027-audit-log-of-admin-actions.md) (the audit row is written
after the action, not atomic with it) for this one action.

Status: Accepted.

## Context

ADR 0196 caps a privileged agent at 20 fleet withdrawals in a rolling 24 hours, counted from its
`entry.withdraw` audit rows with `via: "fleet"`. The service counted first and wrote the audit row
afterwards in a separate call, so parallel requests all read the same count before any row landed.
ADR 0196 accepted that "two concurrent calls at the limit can both pass". Measured on Postgres, 40
parallel withdrawals by one privileged key against 40 memories gave 38 x 200 and only 2 x 429: a burst
bypasses the cap. The cap exists because agents call the route themselves, so a runaway or hijacked
key is exactly the burst it must stop.

## Decision

1. **Check, withdraw and audit are one atomic store step per acting agent.** A new store method,
   `withdraw_entry_within_cap(entry_id, reason, by_user, audit, cap, fleet_id)`, withdraws like
   `withdraw_entry` and appends the audit row in the same step, unless the capped actor already has the
   limit or more `entry.withdraw` rows with `via: "fleet"` since the window start. Then it raises
   `FleetWithdrawCapReached`, which the service maps to 429 `fleet_withdraw_limit`.
2. **One advisory lock per acting agent.** `PgStore` takes `pg_advisory_xact_lock` on the actor's name
   inside the transaction, before it counts; `MemoryStore` does the same under its lock. Calls for one
   agent are serialised, calls for different agents are not. The wait on that lock and on the entry
   row is bounded by the fleet write timeout (3 s): past it the call answers `FleetBusy`, REST 503
   `fleet_busy`, so a stuck holder cannot pin the pool.
3. **The service builds the audit event and the cap** (`FleetWithdrawCap` in `domain/fleet_withdraw.py`)
   and writes no second row. The own path (`via: "portal"`) and every other withdrawal are unchanged.
4. **The step re-checks the filing.** `fleet_id` is the fleet the service checked: the entry must still
   be a `fleet` memory of it, or the step raises `EntryNotActiveConflict` (409) with no row and no use of
   the cap, so a move to self (ADR 0145) or an admin fleet move (ADR 0112) between the check and the
   step cannot be overridden.

## Consequences

- The cap holds under a burst: 40 parallel calls give exactly 20 x 200 and 20 x 429.
- The audit row of a fleet withdrawal is written in the same transaction as the withdrawal, so ADR
  0027's "after, not atomic" does not apply to it. A refused call leaves the entry active and writes no row.
- The unpin that follows a withdrawal still runs after the step, as before.
- No migration; the count uses the existing audit query and indexes. The REST answers are unchanged.
