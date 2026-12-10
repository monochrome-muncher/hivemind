# A rejection also takes the name out of fleet merge records

Amends decision 6 of [ADR 0188](0188-request-an-agent-key-from-the-portal-and-rejecting-frees-the-name.md).

Status: Accepted.

## Context

ADR 0188 deletes a rejected `pending` agent with its stale key rows and the names it left in a rename, and says nothing else references it. One thing does: a fleet merge or move lists the agents it moved by name (`fleet_merges.moved_agents`, ADRs 0107, 0112), and its undo moves every agent of that name whose home is still the target back to the source. A pending agent has a home fleet once the admin sets one with `PATCH /v1/admin/agents/{name}` (the admin panel offers that only for an active agent), and a merge or move of that fleet then records it.

Checked on Postgres on 2026-12-10: a pending `ci-bot` with a home fleet was merged into another fleet and rejected. The portal then took `ci-bot` again under another owner alias, and the admin activated it into the merge's target. Undoing the merge moved the new `ci-bot` to the old source fleet (`agents_restored: ["ci-bot"]`), a fleet the admin never gave it.

ADR 0188 also says the delete takes the per-name advisory lock a registration takes. The admin route did; `hivemind-keys reject` ran its own copy of the statements without it.

## Decision

1. **A rejection also removes the name from `moved_agents` in every fleet merge and move record**, undone or not, in the transaction that deletes the agent. A rename already rewrites the name there; a rejection removes it, so an agent that later registers the freed name is never part of an earlier merge's undo. Undone records lose it too, because a later rename of whoever takes the name rewrites every record that names it. The audit log stays the only trace of the rejected agent.
2. **An undo reads the names in the statement that moves the agents back**, not from the record it loaded first. The undo spends most of its time moving entries back before that statement, and a rejection followed by a rename of another agent to the freed name can commit in between; reading the names late means the undo sees the rejection whenever the rename could have happened.
3. **Every rejection runs the same statements.** The admin route, `hivemind-keys reject` and an offboarding share one helper: delete the pending agent, its stale key rows, the names it left in a rename and its place in merge records. The admin route and the command line take the per-name advisory lock first; an offboarding works under the owner's row locks it already holds, as before.
4. **A rejection that deadlocks is the retryable `fleet_busy`.** Removing the name updates merge records that a rename, another rejection or an offboarding may be updating in another order, so Postgres can pick the rejection as a deadlock victim. Its whole transaction rolls back, and the route and the offboarding answer 503 `fleet_busy`, as a rename does in the same case; the command line prints the message. Running it again works.

## Consequences

- The history of a merge or move no longer lists a rejected agent among the agents it moved, so its count of moved agents can drop by one. A deleted agent that never had a key counts as never having been there.
- No migration: ADR 0188 is not released, and before it no agent record was ever deleted, so no stored record names an agent that is gone.
- The undo still finds the agents it moves back by name. Renames and rejections, the only ways a name changes hands or disappears, keep `moved_agents` in step, and the undo reads it as late as it can.
- Two admin actions on the same merge records at the same moment can now meet in a deadlock that one of them loses with a 503. Both are rare, and nothing is left half done.
