# Apps choose which Hivemind tools their model sees

Builds on [ADR 0162](0162-python-and-npm-client-packages.md).

Status: Accepted. Asked for by the owner on 2026-12-07.

## Context

Every tool list the `hivemind-memory` packages give (the Anthropic, OpenAI Chat Completions and OpenAI Responses formats, and the LangChain and AI SDK adapters) held all ten tools. Some apps want fewer. A read-only agent needs only the reads, and an agent key never registers anything. Every tool description also costs context on every model step. Filtering the lists by hand differed per format.

## Decision

1. Each tool list takes `include` and `exclude`, lists of tool names. `include` keeps only those (all when absent), `exclude` then removes some, and the server's order is kept. A name the server does not have is an error that names it, so a typo never silently hides or keeps a tool.
2. The selection is done once per language (`select_tools`, `selectTools`) and exposed as `selected_tools` / `selectedTools` on the client. `hive.tools` stays the full list, and `run_tool` is unchanged: the server enforces what a key may do.
3. `READ_TOOLS` names the five read tools (`hive_search`, `hive_get`, `hive_list`, `hive_pinned`, `hive_whoami`). The retry rule of ADR 0180 uses the same list.
4. `aiSdkTools` also takes `defer`, the tools to mark `deferLoading` so the model meets them only through the app's `toolSearch()` (AI SDK 7.1). A deferred tool must be selected. The optional peer dependency moves to `ai >= 7.1`.

## Considered and not done

- **Choosing by key kind automatically** (no `hive_register` for an agent key, reads only for a lurker). It would surprise people who read the tool list, and the server already refuses what a key may not do.
- **One selection set on the client at connect.** Different models or steps of one app may want different lists, and per-helper arguments keep each call explicit.
