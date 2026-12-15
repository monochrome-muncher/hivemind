# Redaction also wipes flag dismissal reasons

Amends [ADR 0125](0125-redact-a-withdrawn-memory.md) (redaction wipes every free-text field of a memory). Builds on
[ADR 0193](0193-an-admin-can-dismiss-the-flags-on-an-entry.md) (the dismissal and its `reason`) and
[ADR 0203](0203-undo-a-flag-dismissal.md) (its undo). Amends SPEC §4.1.

Status: Accepted. No migration.

## Context

ADR 0125 predates "Keep it". A flag dismissal holds a free-text `reason` in `flag_dismissals`, written by an admin or
a portal agent who read the memory, so it may quote the text. Redaction left it in place: the portal's
`GET /v1/portal/entries/{id}/flag-dismissal` and the admin entry read kept serving it. The audit rows of a dismissal
(`entry.dismiss_flags`, `reason`) and of its undo (`entry.undo_dismiss_flags`, `reason` and `dismissed_reason`) were
not among the audit rows the redaction counts for review.

## Decision

- In the redaction transaction, the memory's `flag_dismissals.reason` becomes `[redacted]`. The row stays, so the
  dismissal still covers the flags it covered and the memory stays out of the backlog. An undo deletes the row and
  keeps no earlier reason in a mutable table, so there is nothing else to wipe.
- `withdraw_reasons` also counts the memory's `entry.dismiss_flags` rows with a non-empty `reason` and its
  `entry.undo_dismiss_flags` rows with a non-empty `reason` or `dismissed_reason`. The key keeps its name: it is part of
  the answer and of the `entry.redact` detail. The audit log is still never edited.
- Both adapters do the same; the admin panel's confirmation and the runbook say what is counted.
