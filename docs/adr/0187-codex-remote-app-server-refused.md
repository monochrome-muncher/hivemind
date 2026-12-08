# Codex `--remote` is refused by both launchers

Amends [ADR 0177](0177-key-profiles-refuse-shared-servers.md).

Status: Accepted.

## Context

Codex 0.174.0 takes `--remote <ADDR>` on the TUI, `exec`, `resume`, `fork`, `agents` and `queue`: the client then runs the session on an app server someone already started (`codex app-server --listen ws://…` or `unix://…`). That server resolves `bearer_token_env_var` from its own environment and reads its own config.

Checked live on 2026-12-08 with a mock model, a local Hivemind server and a logging proxy that names the key on each request, driving the TUI in tmux:

- `hivemind-as client codex --remote ws://127.0.0.1:8777`, with the server started under key A and the profile holding key B: the session called `hive_whoami` with key A. ADR 0177 only looked for the local daemon record, so this passed.
- `hivemind-incognito codex --remote ws://…`: the session listed the hive tools and called `hive_whoami`. The `-c mcp_servers.hivemind.enabled=false` override stays in the client.

The same run confirmed what ADR 0177 had from docs only: a TUI started with key B joins a local daemon started with key A and runs as A, `--no-daemon` runs as B, `exec` runs embedded as B, and the local daemon does honour the incognito `-c` override per session.

## Decision

Both launchers refuse any `--remote` or `--remote=…` argument for Codex, whatever the subcommand (`exec` included), with the message they already give for an OpenCode or KiloCode attach: `hivemind-as` exits 2, `hivemind-incognito` exits 1. `--remote-auth-token-env` alone is allowed. The check is one helper, `refuse_remote`, copied in both scripts and kept identical by a test.

## Consequences

- A user who drives a remote app server starts that server with the profile's key (or incognito) instead of passing `--remote` through a launcher. Checked live: an app server started with `hivemind-incognito codex app-server --listen ws://…` gave a plain `codex --remote` session no hive tools and no server contact.
- A remote server named another way (a config key or an environment variable, if Codex adds one) is not seen.
