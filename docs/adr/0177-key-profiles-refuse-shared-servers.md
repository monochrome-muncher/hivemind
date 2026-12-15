# Key profiles refuse a running server that would keep another agent

Amends [ADR 0150](0150-key-profiles-on-the-client.md).

Status: Accepted; amended by [ADR 0187](0187-codex-remote-app-server-refused.md): Codex `--remote` is refused too.

## Context

`hivemind-as` puts a profile's key in the environment of the harness it starts. That only works when the session starts from that environment. Three harnesses can instead run the session inside a long-lived server that kept the environment it was started with:

- OpenCode v2 attaches to a background service (`opencode service start`, recorded in `service.json`) unless started with `--standalone`, and `attach`, `--server` or `--attach` join any server.
- KiloCode runs every session in its daemon (`daemon.json`) and attaches the same way.
- Codex 0.173 and later runs TUI sessions in a shared `codex app-server` daemon (`app-server-daemon/daemon.pid` under `$CODEX_HOME`, default `~/.codex`). The app-server protocol carries no client environment, so the key the plugin reads through `bearer_token_env_var` is never the profile's. `codex --no-daemon` runs without it.

`hivemind-as clientB opencode` with a service started under profile A therefore ran the session as agent A: the wrong fleet, with no sign of it. `hivemind-incognito` already refuses these cases for the same reason.

## Decision

When the launcher is about to put a key in the environment (a named profile, or `default` with a `<stem>.env` file), it exits 2 with a one-line message and starts nothing when:

1. OpenCode has an attach argument, or a live service record unless `--standalone` is given. The message says to run `opencode service stop` or add `--standalone`.
2. KiloCode has an attach argument, or a live daemon record. The message says to run `kilo daemon stop`.
3. A Codex session (not `exec`, which runs embedded) has a live app-server daemon record unless `--no-daemon` is given. The message says to add `--no-daemon` or run `codex app-server daemon stop`.

Each message says the session would run as the agent that server was started with, not as the profile. A record counts only when its pid is alive. `default` with no `<stem>.env` is unchanged, and so is Hermes.

The helpers are copies of the ones in `hivemind-incognito`, because users link each script onto `PATH` on its own; a test keeps the copies identical.

## Considered and not done

- **Stopping the server for the user.** It may hold work for another session.
- **Warning and starting anyway.** The cost of missing the warning is a session in the wrong fleet.
- **A Codex refusal in `hivemind-incognito`.** Its `-c` override holds per session there, so nothing is lost.

## Consequences

- A user with a Codex daemon running adds `--no-daemon` to interactive profile sessions or stops the daemon first.
- A server that starts after the check, or a record the launcher cannot read, is not seen.
