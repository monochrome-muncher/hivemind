# Hermes incognito runs on the default profile only

Amends [ADR 0035](0035-incognito-sessions.md).

Status: Accepted; amended by [ADR 0191](0191-hermes-incognito-reads-the-real-home.md): `HERMES_HOME` is judged by its real path, so a link into `profiles/` is refused too. Amended by [ADR 0209](0209-hermes-incognito-asks-hermes-which-servers-start.md): the launcher asks Hermes which MCP servers would start and refuses when the Hivemind server would, refuses an installed gateway service and `HERMES_TUI_GATEWAY_URL`, and notes the named profiles the gateway would connect.

## Context

`hivemind-incognito hermes` exports `HIVEMIND_ENABLED=false`, and the user's `hivemind` server entry says `enabled: ${HIVEMIND_ENABLED}`. Since v0.23.4 Hermes runs every session of every profile in one host-wide gateway (`gateway run --profile default`). That gateway resolves a named profile's `${VAR}` references from the profile's own `.env` and its secret sources only. Under multiplexing a miss returns the default and never reads the process environment (`get_secret` in `agent/secret_scope.py`; `_interpolate_env_vars` in `tools/mcp/transport.py`).

So the launch's `HIVEMIND_ENABLED=false` reaches the default profile, which reads the gateway's own environment, and never a named one. Live on v0.23.6 (the pinned release) and v1.0.0, with no gateway running and the config set up as documented, `hivemind-incognito hermes -p home` started a fresh gateway, connected to Hivemind with the `home` profile's key and ran `hive_whoami`. The same launch without `-p` stayed off. Pointing `HERMES_HOME` at the profile folder changes nothing: the host gateway still serves it as a named profile.

Hermes has no per-session switch that reaches a named profile's MCP config: the client environment a session carries is an allowlist of toolchain and behaviour variables, and `-t` replaces the whole toolset list.

## Decision

`hivemind-incognito hermes` exits 1 with a one-line message, starting nothing, unless the session runs on the default profile. The profile is the one `-p`/`--profile` names, else the saved `active_profile`; a `HERMES_HOME` under `profiles/` is that profile unless `-p` is given (as in Hermes, which then uses the root two levels up). Anything unclear fails closed: a `-p` value that is not `default` (a path included) and a `HERMES_HOME` holding `~` or `$`, which Hermes expands and the launcher does not. The message says to use `-p default`. This check comes before the gateway check, because stopping the gateway would not help.

## Considered and not done

- **Allowing a named profile whose `.env` sets `HIVEMIND_ENABLED=false`.** Such a profile is never connected, incognito or not, so it needs no launcher; the docs keep saying not to put the variable in an env file.
- **Following every way Hermes picks its home.** `HERMES_DATA_DIR_SUFFIX` and a `HERMES_HOME` that is a symlink into `profiles/` are not resolved; the gateway check has the same limit.
- **Detecting older Hermes, where a named profile read the launch environment.** Versions before the host gateway are past the pin, and a version probe costs a Python start on every launch.

## Consequences

- Incognito Hermes sessions use the default profile's model and settings.
- A user who relied on `-p <name>` incognito before 0.23.4 now gets a refusal instead of a session.
