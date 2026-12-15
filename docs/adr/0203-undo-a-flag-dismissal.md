# A flag dismissal can be undone

Amends [ADR 0193](0193-an-admin-can-dismiss-the-flags-on-an-entry.md) (the admin's dismissal) and
[ADR 0197](0197-agents-keep-flagged-memories-from-the-portal.md) (keeping a memory from the portal).
Builds on [ADR 0027](0027-audit-log-of-admin-actions.md) and [ADR 0123](0123-agent-history.md).

Status: Accepted. Owner decision of 2026-12-11 ("same people as Keep it").

## Context

"Keep it" takes a memory's standing flags out of the flag backlog and the health counts. A dismissal
made by mistake, or one that turns out to be wrong, could only be pushed aside by a new flag from an
agent. Neither the admin nor the agent who kept the memory could take it back.

## Decision

1. **`POST /v1/admin/entries/{id}/undo-dismiss-flags`** (admin key) and
   **`POST /v1/portal/entries/{id}/undo-dismiss-flags`** (agent key), body `{reason, at}`, answer the
   removed dismissal `{at, reason}`. The dismissal row is deleted, so every flag it covered stands
   again: back in the backlog and the health counts, with the 14-day age of the oldest flag. Nothing
   else changed when the memory was kept, so nothing else changes now.
2. **Who may undo: whoever may keep.** The admin undoes any dismissal. From the portal the gate is
   ADR 0197's, one helper for both actions: the caller's own or inherited memory at contributor or
   higher, a fleet-mate's `fleet` memory of its home fleet at privileged. It does not matter who made
   the dismissal; a privileged agent may undo an admin's. An undo only puts flags back in view and
   hides nothing, so it needs no stricter gate than keeping, and every undo is in the audit log.
3. **`at` is required**: the dismissal's time as the caller read it. The store deletes the row only
   when `dismissed_at` matches, so a stale drawer never removes a newer dismissal someone else made in
   between. No dismissal, or one from another time, is 409 `conflict` (`FlagDismissalChanged`): reload
   and look again. A second undo of the same dismissal answers the same.
4. **A reason is required** (non-blank, at most 2000 characters) and the memory must be **active**
   (409 otherwise), as for keeping it. The store re-checks this under a row lock, and on the fleet
   path that the memory is still a `fleet` memory of the fleet the service checked, for the keep
   and the undo alike (as ADR 0201's withdrawal): a withdrawal, redaction or move since the check
   is 409 with nothing written or audited.
5. **Audited as `entry.undo_dismiss_flags`** (migration `0042` widens the CHECK; rolling it back
   deletes those rows and needs `--discard-audit-rows`). Detail `{author, reason, dismissed_at,
   dismissed_reason}`, the removed dismissal kept on the record, plus `via: "portal"` or `"fleet"`
   from the portal.
6. **History**: the agent that undid it reads "Undid keeping a memory despite its flags" (or "... by
   `<author>`" for a fleet-mate's, "... inherited from `<author>`" for a predecessor's). It is not an
   author-subject action, so the author's History does not list another agent's or the admin's undo;
   that would need a second partial index on `detail.author`, and the author sees the memory back on
   Needs attention anyway.
7. **The portal drawer shows the dismissal.** `GET /v1/portal/entries/{id}/flag-dismissal` (agent key)
   answers the latest dismissal, or null, only to a key that may keep the memory (the same gate; 404
   for a memory it cannot read, then 403): the reason may be an admin's or another agent's words,
   which agents did not read before. The data-plane entry read stays unchanged. The shared drawer calls it through a `fetchFlagDismissal`
   hook only for an active memory with stale or wrong verdicts that the key may keep, and then shows
   the same "Flags dismissed" line as the admin drawer. Both drawers put an **Undo…** button on that
   line, behind `canDismissFlags`, opening a reason dialog.

## Consequences

- A wrong "Keep it" is one click and a reason away from being reversed, by the same people who could
  make it.
- ADR 0197's consequence "the portal drawer does not show the earlier dismissal" no longer holds.
- Migration `0042` is the head. No MCP change, no new setting, no change to ranking or to what agents
  see.
