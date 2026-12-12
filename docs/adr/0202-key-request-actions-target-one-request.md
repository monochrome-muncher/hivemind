# Reject and activate can name the key request the admin saw

Amends [ADR 0188](0188-request-an-agent-key-from-the-portal-and-rejecting-frees-the-name.md) (reject and activate act on a name) and [ADR 0195](0195-bulk-reject-and-a-paged-waiting-queue.md) (bulk reject takes names).

Status: Accepted.

## Context

A rejection deletes the pending agent and frees its name (ADR 0188), and the portal lets anyone ask for that name again at once. Reject, bulk reject and activate all named the agent only, so an admin acting from a list loaded a few seconds earlier could reject or activate a newer request filed under the same name, by someone else, without seeing it. Activation is the worse half: it would hand a key for a request the admin never read. The review since 2.39.1 noted the window.

The `agents` table has no id; its key is the name. A registration's `created_at` is set once when the row is inserted, and a request filed after a rejection is a new row with a new `created_at`, so name and `created_at` together identify one request. The admin panel already keys its waiting-queue selection by both.

## Decision

- `POST /v1/admin/agents/{name}/activate` takes an optional `created_at` in its body, and `POST /v1/admin/agents/{name}/reject` an optional body `{created_at}`. When it is given and the agent's `created_at` differs, nothing changes and the answer is 409 `request_replaced`.
- `POST /v1/admin/agents/reject` takes either `names`, as before, or `requests: [{name, created_at}]` (same bounds, exactly one of the two, 422 otherwise). A replaced request is skipped with code `replaced`.
- The check is in the guarded `UPDATE` / `DELETE` itself, so it is atomic with the change. When the statement matches nothing the reason is reported in this order: unknown name (404 / `not_found`), replaced, then status (`invalid_status`).
- `created_at` must carry a time zone (422 otherwise).
- The admin panel sends `created_at` on every activate and reject, and `requests` on bulk reject. On `request_replaced` it closes the dialog, says so and reloads the list.
- Without `created_at` the routes behave exactly as before, so scripts that leave it out keep working.

## Consequences

- An admin action never reaches a request the admin did not see when the panel sent it.
- Callers that leave `created_at` out keep the old race. Only the admin panel and scripts call these routes, and the panel always sends it.
- `SkippedRejectionOut.code` gains `replaced`; a strict client that lists the codes needs the new value.
- The `hivemind-keys` CLI acts on the database by name, as before. An operator types the name there, so the window is far smaller than from a stale page.
- No migration: `created_at` already exists and is not null.
