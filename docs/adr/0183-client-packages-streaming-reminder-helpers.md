# Reminder helpers for streaming runs

Builds on [ADR 0169](0169-client-reminder-follows-the-stop-hook-rule.md) (the `Conversation` tracker and the non-streaming helpers).

Status: Accepted. Asked for by the owner on 2026-12-07.

## Context

ADR 0169 gave each adapter a helper that runs a task and then, if the end-of-task reminder is due, runs once more with it: `generateTextWithReminder` (AI SDK) and `ainvoke_with_reminder` (LangChain). Both wrap only non-streaming calls. Chat apps mostly stream, and the README asked `streamText` users to count tool calls by hand. The reminder is what gets agents to write and rate, so it was easiest to lose exactly where most apps are.

## Decision

1. **AI SDK:** `streamTextWithReminder(conversation, options)` returns the task's `streamText` result at once, plus `reminder()`. `reminder()` waits for the task's stream to finish (consuming it if the app has not), counts its tool calls, and, if the reminder is due and the run isn't waiting on tool results or an approval, returns a second `streamText` run whose messages are the task's plus the reminder. Otherwise it returns `undefined`. Repeated calls share one promise. The reminder run's tool calls are counted when its stream finishes.
2. **LangChain/LangGraph:** `astream_with_reminder(conversation, agent, input, *, stream_mode="values", **kwargs)` is an async generator over both runs in turn. To know each run's final state whatever the caller streams, it asks for `"values"` as well and yields only the caller's modes, in the shape `astream` would give them: bare chunks for one mode string, `(mode, chunk)` pairs for a list. A final state with `__interrupt__`, or one that ends on unanswered tool calls, gets no reminder. `subgraphs=True` is refused, because its chunks carry a namespace this helper doesn't track.
3. Both share the counting and "waiting on tool results" code with their non-streaming twins, so the rules stay the same.

## Considered and not done

- **One merged AI SDK stream for both runs.** `StreamTextResult` carries promises (`steps`, `response`, `text`) that belong to one run. A merged object would have to fake them, and UI helpers built on it would break.
- **Steering the reminder into the same run** (AI SDK 7.1 `experimental_createSteering().queue()`). It is experimental, and the reminder must come after the task ends, not at a step boundary.
