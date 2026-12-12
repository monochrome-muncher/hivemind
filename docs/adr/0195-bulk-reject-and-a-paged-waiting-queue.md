# Reject key requests in bulk, and page the waiting queue

> Amended by [ADR 0202](0202-key-request-actions-target-one-request.md): bulk reject also takes `requests` of name and `created_at`.

Builds on [ADR 0188](0188-request-an-agent-key-from-the-portal-and-rejecting-frees-the-name.md) (the key-less request and the reject verb) and [ADR 0189](0189-a-rejection-also-leaves-fleet-merge-records.md) (what a rejection removes). Changes nothing they decided.

Status: Accepted.

## Context

Since ADR 0188 anyone who reaches the agent portal can ask for an agent key without a key, and every request becomes a `pending` agent in the admin panel's "Waiting for activation" queue. The owner chose to ship it with no cap on open requests and no claim code, and kept both choices when this was raised again. A flood is therefore possible, and the review of 2026-12-10 ("A flood stays a chore") measured what it costs the admin: the agent list is not paginated and a rejection is one call, so a few thousand junk requests mean a page with a few thousand rows and a few thousand clicks.

The key-less route also answers 201 for a new name and 409 for a name another owner holds, so anyone who reaches it can probe whether an agent name exists. ADR 0188 accepted the same for the status answer of a matching alias; the existence probe is the same trade.

## Decision

1. **`POST /v1/admin/agents/reject` rejects up to 100 pending agents in one call.** The body is `{"names": [...]}`: 1 to 100 names, none repeated (422 otherwise). Each name is rejected as `POST /v1/admin/agents/{name}/reject` does it: the same store call, the same `agent.reject` audit row per agent (with the owner alias), in the order given. Admin key only. A name is checked like the path of the single route (bounded, no NUL), not against today's naming rule, so an older name stays rejectable.
2. **One name failing does not stop the rest, and the answer says what happened to each.** The call answers 200 with `{"rejected": [names], "skipped": [{"name", "code"}]}`, and every name sent is in exactly one of the two lists. `code` is what the single route would have answered: `not_found`, `invalid_status` (activated since) or `fleet_busy`. `fleet_busy` is the retryable one: a deadlock with a fleet merge record update (ADR 0189) or a rename, which the single route answers as a 503. A client sends those names again.
3. **A store failure ends the call.** When the store is unreachable or a statement times out, the call answers the same 503 as any route. Names rejected before it stay rejected, and the reply that would have listed them is lost; sending the list again reports them as `not_found`. Carrying on would only make every remaining name wait for the same timeout.
4. **The loop is in `AccessService.reject_many`, the route is thin, and there is no new store method.** The 100-name limit is enforced by the schema and again by the service. The loop is not one transaction: a rejection is its own transaction under its own per-name lock (ADR 0188), and one slow or deadlocked name must not undo the others.
5. **The waiting queue pages and selects.** It shows 50 requests a page with Previous, Next and "x–y of n", oldest first. Its filter also matches the request note. A checkbox on each row picks a request; the header checkbox picks every request the filter matches, on every page, and its label says how many ("Select all 312 matching"). "Reject selected (N)" opens a confirmation; from 20 requests on the admin types the number to confirm. The panel sends the names in calls of 100 and toasts a summary ("Rejected 298; 2 skipped"). The selection survives a refresh, minus requests that are gone; a `fleet_busy` name stays selected for a retry.
6. **The queue no longer groups rows by owner.** A page cuts an owner's group in two and the group's count would then describe the page, not the owner. The owner is a column instead, and the filter finds one owner's requests.
7. **The Agents page pages the same way.** It renders 50 rows a page with the same pager, so a flood does not become thousands of rows there either. The pager and its window arithmetic are one shared module (`pager.js`).
8. **Accepted, not fixed: the probe, the cap, the claim code.** The key-less route still lets anyone who reaches it learn whether an agent name is taken (201 against 409; a 201 also leaves a pending request, which this ADR makes cheap to clear). There is still no cap on open requests and no claim code that would tie a request to the person who made it. The owner kept both decisions; this ADR makes a flood cheap to clear, not impossible to start. The portal stays off the public Ingress (ADR 0188), which is the control for who can start one.

## Consequences

- A flood of N requests is cleared in about N / 100 calls and one confirmation, with one audit row per agent, as before.
- A rejection that raced an activation still loses whole: the agent shows up as `invalid_status` in `skipped` and is not touched.
- The refreshed queue starts on its first page and loses the filter text, as it did before; the selection is kept.
- Rejecting by name only: there is no "reject everything matching this filter" call that the server expands itself, so a request filed while the admin is clicking is never rejected unseen.
- The selection is kept as name and `created_at`. After a refresh the UI drops a tick whose agent is gone, no longer pending, or was filed again, so a request re-filed under the same name is never carried over as ticked. A request re-filed under the same name between the last refresh and the click can still be caught: it needs someone else to reject that name and the same name to be requested again in that window. The confirmation dialog lists the names.
- No migration, no new audit action, no new store method.
