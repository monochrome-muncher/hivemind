# Hermes profiles and Codex TUI, checked live (2026-12-08)

Two items left open by the 2026-12-06 full review: Hermes's host gateway with `hermes -p` profiles (how `hivemind-as` and `hivemind-incognito` behave), and the Codex TUI, which had never been driven live, so ADR 0177's Codex daemon refusal rested on docs only. Read against main `5467ce2` (2.38.0).

## Results

| Item | Result | Fix |
|---|---|---|
| `hivemind-as <profile> hermes` under the host gateway | Works: each profile runs with the key from its own `.env`, whichever profile started the gateway | none |
| `hivemind-incognito hermes -p <name>` | **HIGH: not incognito.** Connected with the profile's key and ran `hive_whoami` (v0.23.6 and v1.0.0) | PR #642, ADR 0186 |
| Hermes key change in a profile's `.env` | The running gateway keeps the old key; restarting the chat is not enough | docs, this PR |
| `hivemind-as <profile> codex` with a live daemon | ADR 0177 confirmed: the TUI joins the daemon and runs as the daemon's agent; the launcher refuses | none |
| `--no-daemon`, `exec` | Run as the profile's agent | none |
| `hivemind-incognito codex` with a live daemon | Holds: no hive tools, no server contact; the key is not in the agent's shell | none |
| Codex `--remote <ADDR>` | **MEDIUM: gets past both launchers** (wrong agent; incognito loads the hive tools) | PR #643, ADR 0187 |

## Hermes

Hermes v1.0.0 was released on 2026-12-08; v0.23.6 is still the scan pin. Both were checked.

**Profiles under the host gateway.** Since v0.23.4 one gateway per OS user (`gateway run --profile default`) serves every profile, recorded in `~/.local/state/hermes/gateway-locks/host-gateway.json`. It builds a secret scope per profile from that profile's `.env` (`build_profile_secret_scope` in `agent/secret_scope.py`) and resolves MCP `${VAR}` references through it (`_interpolate_env_vars` in `tools/mcp/transport.py`). Under multiplexing a miss returns the default and never reads the process environment (`get_secret`).

- `-p work` (key A) and `-p home` (key B) each called the server with their own key, also with the gateway started by the other profile.
- A launch with a third key C exported in the shell, for a profile whose `.env` had no key, never used C. That profile got no hive tools at all.

So `hivemind-as` needs no gateway refusal for Hermes. DEVELOPING now says so.

**Incognito on a named profile (HIGH).** The same rule means the launch's `HIVEMIND_ENABLED=false` reaches only the default profile, which reads the gateway's own environment.

Setup: no gateway running, the config as documented (`enabled: ${HIVEMIND_ENABLED}`).

- `hivemind-incognito hermes -p home` started a fresh gateway, connected with home's key, and ran `hive_whoami`.
- Without `-p`, the default profile stayed off.
- Pointing `HERMES_HOME` at the profile folder did not help.
- Hermes has no per-session switch that reaches a named profile's MCP config.

PR #642 refuses named profiles and points to `-p default`. It also fails closed on unclear input: a path given as `-p`, or `~` or `$` in `HERMES_HOME`. An opus review found those edge cases.

**Key changes need a gateway stop.** We changed home's key in its `.env` while the gateway ran. Later sessions kept the old key, also after `-q /reload-mcp`; whether `/reload-mcp` in an interactive session reloads it was not checked. `hermes gateway stop` fixed it. `hermes -p home gateway stop` does not stop the gateway: it *parks* the profile (no MCP for it until `hermes -p home gateway start`). The setup reference now says this.

**Info.** A gateway started by an incognito default-profile launch still connects the *other* profiles' servers (initialize and tools/list with their keys). The incognito session itself has no hive tools and makes no call.

## Codex 0.174.0

The TUI runs in tmux, which answers the terminal queries that hung a raw pty before. The run used a mock model, a local Hivemind server, and a logging proxy that names the key on each request.

- The TUI started the daemon (`app-server-daemon/daemon.pid`, JSON with `pid`).
- A second TUI with key B called the server with key A. `--no-daemon` and `exec` used key B.
- `hivemind-as client codex` refused for the TUI, `resume`, `fork`, `agents` and `review` while the daemon ran. Whether `review` really uses the daemon was not checked, so this may refuse more than it needs to.
- Incognito with the daemon live: no hive tools and no server contact. A shell command in that session saw `HIVEMIND_INCOGNITO=1` and no key.
- **`--remote` (MEDIUM).** We started `codex app-server --listen ws://…` with key A.
  - `hivemind-as client codex --remote …` ran as A.
  - `hivemind-incognito codex --remote …` listed the hive tools and called `hive_whoami`: the `-c` override stays in the client.
  - `exec` takes `--remote` too.
  - PR #643 refuses it in both launchers.
  - An app server started through `hivemind-incognito` gave `--remote` sessions no hive tools, so the advice in the refusal message works.

## Not done

- The Hermes pin stays at v0.23.6. v1.0.0 is a candidate for the next weekly harness check (scan and install line).

## Method

- Postgres via the SessionStart hook and `hivemind-mcp-http` on a scratch database with three admin keys (A, B, C).
- A hashed-embedding mock model (from `reviews/2026-11-13-harness-rig/mock.py`, plus a shell step), and a proxy on the MCP URL that logs which key made each request.
- Hermes from source: `uv sync --extra mcp` at v0.23.6 and v1.0.0.
- Codex from npm. Every harness ran under `env -i` with its own HOME, from a folder whose `.env` holds a decoy `HIVEMIND_MCP_URL`.
- An opus reviewer checked both fix diffs against the Hermes source.
