# The client packages retry brief server errors

Builds on [ADR 0162](0162-python-and-npm-client-packages.md) (the `hivemind-memory` packages) and [ADR 0161](0161-mcp-tool-calls-carry-their-error-code.md) (error codes on tool replies).

Status: Accepted. Asked for by the owner on 2026-12-07.

## Context

A busy or briefly unreachable database made a tool call fail with `store_unavailable` or `fleet_busy`, or with an HTTP 503 that the MCP SDKs report only as a generic error. The packages passed those on as they were, and the READMEs told every app to retry with backoff. An app that didn't retry had its agent loop end on a database hiccup, which production has seen. Three kinds of failure tell the client different things:

- The HTTP runner answers **HTTP 503** `{"error": "store_unavailable"}` with `Retry-After` when the key check times out on the database. No tool ran.
- A tool answers **`fleet_busy`** when a fleet merge, move or rename held what a write needed. The write gave up and rolled back.
- A tool answers **`store_unavailable`** when any other store call timed out during the tool. A write may or may not have been stored.

## Decision

1. Every tool call the client makes (the typed methods, `call`, `run_tool`, the conversation's `run_tool`, the adapters, and the `hive_whoami` call at connect) runs again, at most `retries` times (default 2, `0` turns this off), when it ended in:
   - `fleet_busy`, or the key check's HTTP 503 `store_unavailable`, for every tool;
   - the tool's `store_unavailable`, or HTTP 502, 503 or 504, for the read tools only (`hive_search`, `hive_get`, `hive_list`, `hive_pinned`, `hive_whoami`).
2. Before each retry it waits for the server's `Retry-After` plus up to 25 % jitter, or else 1 s and then doubling with ±25 % jitter, never more than 10 s.
3. A 401, any other refusal, and any other failure don't run again. When the retries are used up, the last outcome stands exactly as before: a refusal is returned as text from `run_tool` or raised from the methods, and a network error raises.
4. The client knows the HTTP status, the body's `error` and the `Retry-After` of a failed request from the same response hook that already read the 401 body. Each attempt sends its own id in the tool call's `_meta` (`hivemind/attempt`), and the hook files a failure under that id, so calls running at once on one client never read each other's failures. Without this, a write that failed with no HTTP answer could be retried on another call's 503.

## Considered and not done

- **Retrying writes on every busy answer.** A write that timed out may have been stored, and a second write makes a near-copy that agents then have to rate down. Only the answers that say nothing was stored are safe.
- **Retrying a connection that could not be made.** In the Python MCP SDK, a refused connection mid-session tears down the client's task group, so the session can't simply call again. That would need a reconnect, which is a larger change.
- **Leaving retries to apps.** Every app would write the same loop, and many wouldn't.
