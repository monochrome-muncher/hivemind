# Hermes incognito asks Hermes which MCP servers would start

Amends [ADR 0035](0035-incognito-sessions.md) (the launcher no longer only "warns" when `~/.hermes/.env` sets `HIVEMIND_ENABLED`) and [ADR 0186](0186-hermes-incognito-default-profile-only.md) (what the launcher checks on the default profile, and what it says about named ones).

Status: Accepted.

## Context

A live review of `hivemind-incognito hermes` (Hermes v1.0.4, plugin 2.41.0) found it printing a note and then running with Hivemind on.

1. The setup YAML (`references/hermes.md` "Connect", the README's Hermes settings) had no `enabled: ${HIVEMIND_ENABLED}` line, and the launcher only printed a note for a config without it (`hivemind-incognito`, `hermes)` case). With the documented YAML the session ran, `hive_whoami` succeeded and the server got five requests with the real key.
2. `HIVEMIND_ENABLED=true` in `~/.hermes/.env` (Hermes loads that file over the environment) also got only a note, and the session ran with Hivemind on (five requests).
3. `HERMES_TUI_GATEWAY_URL` (a `ws://` or `wss://` URL, read from `os.environ`, which `~/.hermes/.env` is loaded over) makes `hermes chat` attach to the gateway it names, with no local fallback (`hermes_cli/gateway_client.py:364`, `hermes_cli/gateway_chat_startup.py:19`, `hermes_cli/env_loader.py:936-1016`). That gateway runs with the environment it started with, so the session would not be incognito. Checked live later: with a quoted key and a multi-line quoted value in `~/.hermes/.env`, `hermes chat -q` dialed the URL ("Gateway connection failed; no local fallback"). The forms Hermes loads (`~/.hermes/.op.env`, the install's own `.env`, quoting) are more than a reader of the `.env` files covers, so `hermes config get HERMES_TUI_GATEWAY_URL` is asked instead.
4. With a named profile (`~/.hermes/profiles/work/`) that holds the documented entry and its own key, a default-profile incognito session passed every check and started the host-wide gateway, which serves every profile and connected the work profile's server at startup with the work key (`server/discover` and `tools/list`, four requests; none with the profile moved away). No Hivemind tool reached the incognito session. Hermes 1.0.4 has no supported way to keep a profile out of the host gateway.
5. An installed gateway service (a systemd user unit, launchd or s6) runs the session with its own environment. When no gateway is running, `hermes` chat starts the installed service instead of spawning a gateway (`hermes_cli/gateway_runtime.py:629-645`, `hermes_cli/gateway_runtime_service.py:317-345`), and the service's environment was fixed when it was installed, so `HIVEMIND_ENABLED=false` never reaches it, and an unexpanded `${HIVEMIND_ENABLED}` counts as on. Reproduced with a stand-in `systemctl` that starts the unit's command with the unit's environment: five requests with the key. Without the unit, Hermes spawned its own gateway, which copies the launch environment: no requests. `hermes gateway service-status --json` (v1.0.0 and later) is a read-only probe answered before any home writes, and prints one JSON line with `"installed"`. It covers systemd, launchd and Windows (`hermes_cli/gateway.py:4787-4799`) but not s6, which chat uses when `s6-svscan` is pid 1, as in Hermes's container image (`hermes_cli/gateway_runtime_service.py:320`, `hermes_cli/service_manager.py:85-103`).
6. Right after `hermes gateway stop` the launcher refused for a few seconds, because the old gateway's pid was still exiting. That is correct, but the text did not say so.

Hermes treats a server as on when `enabled` is not a false word (`false 0 no off`) and `disabled` is not a true word (`true 1 yes on`), after interpolating `${VAR}` (`tools/mcp/models.py:152-153`, `230-249`).

The first fix read the root's `config.yaml` with an awk reader and refused an entry without the gate. A review showed that a reader of the file cannot match what Hermes loads:

- When `config.yaml` fails to parse (a duplicate key, for example), Hermes loads the newest `backups/config/config.yaml.good.*` instead (`hermes_cli/config.py:1874-1912`, `hermes_cli/config_backups.py:131-153`). The backup can hold an ungated copy of the entry.
- Hermes merges a managed scope over the user's config: `get_managed_dir` in `hermes_cli/managed_scope.py` (`$HERMES_MANAGED_DIR` when set and not blank, else `/etc/hermes`, and only a folder that exists counts), the overlay at `hermes_cli/config.py:1915-1928`, and the managed `.env`, which is applied last with override (`hermes_cli/env_loader.py:1105-1120`).
- `HERMES_CONFIG_BACKEND` can move the config elsewhere (`hermes_cli/config_backend.py:33`).
- The reader misread valid YAML (a flow or JSON root, an indented document, multi-line quoted scalars, tags and anchors on keys) and did not follow every `.env` form.

Hermes 1.0 and later answer the question themselves. `hermes mcp list --json` (`hermes_cli/mcp_config.py:1078-1097` in v1.0.4) prints one row per server, `{"name", "transport", "target", "enabled"}`, where `target` is the URL or stdio command with credentials redacted and `enabled` is `mcp_server_enabled(cfg)`, the rule a session uses, on the same `load_config()` result: the backup fallback, the managed overlay, a config backend and the `.env` files Hermes loads over the environment all included. It connects nothing and starts no gateway.

Checked live with Hermes v1.0.4:

- gated entry with `HIVEMIND_ENABLED=false`: `enabled` is false;
- `HIVEMIND_ENABLED=true` in `~/.hermes/.env`: true;
- managed `config.yaml` with `enabled: true`: true;
- managed `.env` with `HIVEMIND_ENABLED=yes`: true;
- duplicate key in `config.yaml` with an ungated good copy in the backups: true (the fallback);
- `${ HIVEMIND_ENABLED }` and `${env:HIVEMIND_ENABLED}`: false;
- `-p default mcp list --json` works;
- it takes 0.75 to 2.2 seconds.

Hermes 0.23.x has no `--json` (argparse error, exit 2); the flag shipped in v1.0.0.

## Decision

The launcher asks Hermes instead of reading Hermes's files. In order:

1. It sets `HIVEMIND_ENABLED=false` and unsets `HIVEMIND_API_KEY` and `HIVEMIND_MCP_URL`, as most other harness branches do. Hermes still loads `~/.hermes/.env` over the environment, so the session is incognito because the server is disabled, not because the key is gone.
2. It refuses a named profile (unchanged, ADR 0186 and 0191) and a live gateway (unchanged, but the text now says the old gateway can take a few seconds to exit).
3. Every question below goes to the same `hermes` with the session's environment, stdin from `/dev/null`, and `-p default` when the user's arguments (before `--`) pick a profile, since the named-profile check has already shown it is the default one. A question Hermes does not answer clearly refuses with exit 1 and a message that names the command and says Hermes 1.0 or later is needed.
4. `hermes gateway service-status --json`: the session runs only when the command exits 0 and its output has `"installed"` followed by `false`. `true` refuses and says to run `hermes gateway uninstall`. Before asking, the launcher refuses when s6 is pid 1 (`/proc/1/comm` is `s6-svscan` and `/run/s6/basedir` exists, the check Hermes makes), since the probe does not cover s6; checked in a pid namespace.
5. `hermes config get HERMES_TUI_GATEWAY_URL` (stdout and stderr together): exit 0 with a value refuses; exit 0 with blank output, or a non-zero exit whose output says `Config key not set`, runs. Hermes reads the value itself; checked live for a value in the environment, in the managed `.env`, and for a quoted key and a multi-line value in `~/.hermes/.env`.
6. `hermes mcp list --json`: the session runs only when the answer is a complete list in the expected format, no row named `hivemind` (any case) is enabled, and no other enabled `http` row has a Hivemind URL: the target of an `http` hivemind row (enabled or not), the launch's `HIVEMIND_MCP_URL`, or the `HIVEMIND_MCP_URL` of `$root/.env` (trailing slashes ignored). A stdio row's target is only its command (`npx`), so it never counts for matching; an enabled stdio row named `hivemind` still refuses. A failed command, no JSON, a truncated list, a value that is not `true` or `false`, a missing key or a key whose value spans lines all refuse. A key a later Hermes may add is skipped when its value fits on its line. The launcher's own `.env` reader is kept only for that `HIVEMIND_MCP_URL`; it works on bytes, skips a UTF-8 BOM and ends a line at a CR as well as a newline.
7. Named profiles are a note, not a refusal, by the owner's decision (2026-12-16). The launcher names the profiles under `profiles/*/config.yaml` that mention hivemind in any case, and says that the gateway this session starts connects their servers with their own keys, that no Hivemind tool reaches the session, and that the server sees those agents connect.
8. The live-gateway refusal runs again right before `exec`, because the questions take a second or two and a gateway started meanwhile would be attached to.
9. The setup YAML gains the `enabled` line. `hermes mcp enable|disable` writes a literal `true` or `false` there (`tools/mcp/models.py:252-254`), so the docs say to put `${HIVEMIND_ENABLED}` back by hand.

Why a note for named profiles: the documented key-profile setup (ADR 0150) puts a Hivemind entry in a named profile, so a refusal would make incognito unusable for everyone who follows it, to prevent a connection that exposes no tool to the session. The server sees only that those agents connect when the gateway starts, as with Antigravity's startup connection.

## Alternatives considered

- **An awk reader of `config.yaml`** (the first draft). Dropped for the reasons in the Context: it cannot see the backup fallback, the managed scope, a config backend or the `.env` files, and it misreads valid YAML.
- **Refusing named profiles that have an entry.** The owner chose the note (above).
- **Giving a profile its own gateway** with Hermes's temporary `gateway.standalone: true` shim (`hermes_cli/gateway_multiplex_mode.py:36-44`). Not supported by Hermes and not tested here.

## Consequences

- Incognito on Hermes needs Hermes 1.0 or later (the `--json` flag shipped in v1.0.0). Older versions are refused with a message that says so.
- Each launch takes about 1.5 to 2 seconds longer in total (three short Hermes runs). The `mcp list` run writes the same config backup any Hermes start writes.
- Incognito is unavailable while a gateway service is installed (`hermes gateway uninstall` removes it) and inside Hermes's s6 container image.
- A config that follows the old setup YAML gets a refusal that names the line to add, instead of a session with Hivemind on.
- ADR 0035's "the launcher warns when the env file sets it" is now a refusal, through Hermes's answer.
- `hivemind-as client hermes` has the same startup connection: the host gateway also connected the default profile's server with the default key (four requests) while the session answered as `client`. The Key profiles table records it.
- SPEC section 8.3 now names Hermes next to Antigravity as a startup connection the server still sees.
- Not covered: MCP servers that other installed Agent Plugins (`plugin.json` packages) bring, which `hermes mcp list` does not show (Hivemind's own Hermes plugin is a `plugin.yaml` plugin and brings none, `hermes_cli/plugins_discovery.py:162-176`); another server that reaches Hivemind through a different URL, including a stdio bridge to the Hivemind URL (for example `npx mcp-remote <url>`); and a `HIVEMIND_MCP_URL` that only the managed `.env` sets (it is not used for URL matching).
