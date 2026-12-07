# The client packages tell an app about each tool call

Builds on [ADR 0162](0162-python-and-npm-client-packages.md) and [ADR 0180](0180-client-packages-retry-brief-server-errors.md) (retries).

Status: Accepted. Asked for by the owner on 2026-12-07.

## Context

The server already exports per-tool Prometheus series (calls, errors by code, latency; ADRs 0104, 0161), and the operator sees the whole fleet there. An app built on `hivemind-memory` has no view of its own: to time its calls or count its refusals it has to wrap every method, `run_tool` and the adapters. Retries make that harder, because one call can now take several attempts.

## Decision

1. `connect` takes an optional hook (Python `on_call`, TypeScript `onCall`). After every tool call the client makes (the same set ADR 0180 retries), the hook gets one event: the tool's name, the time it took including retries and their waits, the outcome (`ok`, `refused` for an error envelope, `error` for a raised or thrown error), the error code when there is one, and the number of attempts.
2. The hook runs synchronously and its result is ignored. If it raises, the call isn't affected: Python logs a warning on the `hivemind_memory` logger (a warning filter set to error could otherwise turn it into an exception), and Node emits a process warning, also for a hook that returns a rejected promise.
3. Python's event is a frozen dataclass `ToolCall` (with `seconds`), and TypeScript's is an interface `ToolCall` (with `durationMs`). Both are exported.

## Considered and not done

- **OpenTelemetry spans built in.** That would add a dependency to both packages for something a five-line hook does.
- **An async hook.** It would add latency to every call, and an app can hand the event to its own queue.
- **Events per attempt.** The app wants calls. The attempt count says what retries cost.
