# Key profiles refuse a hand-written `hivemind` server in OpenCode and KiloCode config

Amends decision 5 of [ADR 0150](0150-key-profiles-on-the-client.md), as [ADR 0176](0176-junie-key-profiles.md) did for Junie.

Status: Accepted; decision amended by [ADR 0185](0185-key-profiles-read-the-hivemind-entry.md), which parses the config and reads only the `hivemind` entry instead of matching the whole text.

## Context

The OpenCode and KiloCode plugin adds its `hivemind` MCP server from the environment (`HIVEMIND_MCP_URL`, `HIVEMIND_API_KEY`) in its `config` hook, but yields to any `hivemind` entry that is already in the harness config, and warns only when that entry's URL differs from `HIVEMIND_MCP_URL`. A hand-written entry with a literal key therefore keeps every profile session on that key's agent: the wrong fleet, with no sign of it. An entry whose `Authorization` header reads `Bearer {env:HIVEMIND_API_KEY}` is fine, since the harness fills it from the environment `hivemind-as` set; the setup references document that form.

Where each harness reads config, taken from OpenCode 1.19.6 and KiloCode 7.8.40:

- OpenCode: `config.json`, `opencode.json` and `opencode.jsonc` in `${XDG_CONFIG_HOME:-~/.config}/opencode/`; the file `$OPENCODE_CONFIG`; `opencode.json` and `opencode.jsonc` in `$OPENCODE_CONFIG_DIR`; the same two names in the current folder and each parent up to the worktree root (the nearest folder holding `.git`, else `/`), also inside `.opencode/` there; and the inline `$OPENCODE_CONFIG_CONTENT`.
- KiloCode: `config.json`, `kilo.json`, `kilo.jsonc`, `opencode.json` and `opencode.jsonc` in `${XDG_CONFIG_HOME:-~/.config}/kilo/` and in `$KILO_CONFIG_DIR`; the file `$KILO_CONFIG`; `kilo.jsonc`, `kilo.json`, `opencode.jsonc` and `opencode.json` in the current folder and each parent up to the worktree root, also inside `.kilo/` and `.kilocode/` there; and the inline `$KILO_CONFIG_CONTENT`.

Both parse JSON, so a `\u` escape can spell `hivemind` in a way a text match cannot see.

## Decision

When the launcher is about to put a key in the environment (a named profile, or `default` with a `<stem>.env` file) for OpenCode or KiloCode, it checks every file above that exists, and each inline variable as text, before it starts the harness, next to the running-server check of [ADR 0177](0177-key-profiles-refuse-shared-servers.md). It exits 2 and starts nothing when:

1. The text has a `"hivemind"` key (the matcher the Junie guard uses, now shared) and does not contain `{env:HIVEMIND_API_KEY}`. The message names the file or variable, says it has its own `hivemind` server with a key of its own so the session would run as that key's agent instead of the profile, and says to make its `Authorization` header `Bearer {env:HIVEMIND_API_KEY}` or remove the entry.
2. The text holds a `\u` escape. The message is the one the Junie guard gives.

The check is a plain text match and errs towards refusing: an entry that reads `{env:HIVEMIND_API_KEY}` in one place and holds a literal key in another passes. `default` with no `<stem>.env` is not checked, and neither is any other harness.

## Considered and not done

- **Changing the plugin to replace the entry.** The plugin yields on purpose, so a user's own server for another purpose is never overwritten; the launcher is the place that knows a profile is in play.
- **Warning instead of refusing.** A warning scrolls past as the harness opens, and the cost of missing it is a session in the wrong fleet.
- **Parsing the JSON.** `jsonc` has comments and trailing commas, and no JSON tool is guaranteed on the user's machine; a text match needs none.

## Consequences

- A user with a hand-written entry changes its header to `Bearer {env:HIVEMIND_API_KEY}` (with the URL from `{env:HIVEMIND_MCP_URL}` if they want it to follow the profile) or removes it, and keeps their usual key in `~/.config/hivemind/<stem>.env`.
- A cloned project that brings its own `hivemind` entry stops a profile session until it is read and fixed or removed, which is the point.
- The project walk starts at the folder `hivemind-as` runs in; a project folder passed to the harness as an argument is not walked.
- Not checked: the system "managed" config and the remote organization config of both harnesses, and any file a config's `include` or `instructions` style option pulls in.
- The file lists rest on what those releases do; a release that reads config from another place needs the launcher to follow.
