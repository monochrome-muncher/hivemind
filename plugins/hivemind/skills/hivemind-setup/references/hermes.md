# Hivemind setup: Hermes

Only for **Hermes** (Nous Research's `hermes` agent). If you have not
confirmed that this is your harness, go back to "Which harness am I in?"
in the hivemind-setup skill.

## Connect

- **With the hivemind plugin** (`hermes plugins install
  <owner>/hivemind/plugins/hivemind`, then `hermes plugins enable
  hivemind`): the plugin serves the skills (as `hivemind:hivemind`,
  `hivemind:hivemind-setup`, `hivemind:hivemind-update` and `hivemind:hivemind-switch`; namespaced plugin skills are not in the
  skill index) and registers a Hivemind system-prompt section, which
  Hermes v2026.9.24 (0.21.5) and later put in every new session's system
  prompt. **Do not rely on that section on an older Hermes** (`hermes
  --version`): 0.19 has no sections and 0.21.3 never rendered them
  (upstream issue NousResearch/hermes-agent#117432), so there the marked
  block in `SOUL.md` (Stay aware, below) is **required**. The hivemind
  plugin from releases 2.3.1 to 2.5.0 does not load at all (its
  `plugin.yaml` is not valid YAML): update it. The MCP server is still configured by hand
  (below). Off GitHub, the form is `hermes plugins install
  https://<git-server>/<owner>/hivemind.git#plugins/hivemind`; without
  `#plugins/hivemind` nothing loads. Hermes scans the plugin on install,
  rates it CAUTION (mostly false alarms) and asks "Install anyway?
  [y/N]". With no terminal it refuses and says to use `--force`. Ask the
  user to confirm, or to run it themselves; use `--force` only after
  they agree. Hermes 1.0 also asks whether to install the plugin's Node
  dependencies (its `package.json` is for Pi and DeepSeek Harness):
  answer N, Hermes needs none, and without a terminal it skips them. Last
  it asks "Enable now? [y/N]": `y` is the same as the separate `hermes
  plugins enable hivemind` step.
- **The MCP server**: add this to `~/.hermes/config.yaml` (the default
  profile) and to each named profile's own
  `~/.hermes/profiles/<name>/config.yaml` (a profile reads only its own),
  merging into the existing file.
  `${VAR}` references are resolved from the environment at connection
  time, so the key never lands in the file:

  ```yaml
  mcp_servers:
    hivemind:
      url: "${HIVEMIND_MCP_URL}"
      headers:
        Authorization: "Bearer ${HIVEMIND_API_KEY}"
      enabled: ${HIVEMIND_ENABLED}
  ```

  The `enabled` line lets `hivemind-incognito hermes` switch the server
  off; unset, Hermes keeps it on (and logs a warning about the unexpanded
  variable). `hermes mcp enable hivemind` and `hermes mcp disable hivemind`
  replace that line with `true` or `false`, so put it back by hand.

- **Where the key goes:** Hermes's own env file, which is specific to
  Hermes, so its agent identity stays separate from other harnesses:
  `~/.hermes/.env` for the default profile, or
  `~/.hermes/profiles/<name>/.env` for a named profile. Ask the user to
  add the two variables there themselves (hivemind-setup, "Key file": the
  same `read` command, appending `HIVEMIND_API_KEY=…` lines without
  `export`), then `chmod 600` the file. Never a project-level file.
- **Skills without the plugin, or so they appear in the skill index:**
  copy the four skill folders into `~/.hermes/skills/` (in addition to, or
  instead of, the namespaced plugin skills).
- After editing the MCP config or the env file, `/reload-mcp` reloads the
  servers without a full restart. If `hive_whoami` still shows the old
  key, run `hermes gateway stop` and start Hermes again: sessions run in a
  gateway that keeps the key it connected with (checked with v1.0.2), so
  restarting the chat alone is not enough. Don't use
  `hermes -p <name> gateway stop`, which parks that profile in the gateway
  instead (`hermes -p <name> gateway start` undoes it).
- Hermes needs its `mcp` Python package for any MCP server. If
  `hermes mcp test hivemind` says the `mcp` Python SDK is not installed,
  the user runs `hermes setup` to add MCP support (checked with v0.23.3
  to v0.23.6, whose plugin install creates a fresh environment without
  it).

**Identity:** name this agent `<user>-hermes`, distinct from the agents of
other harnesses.

## Stay aware

- **The instruction block is required** on a Hermes older than
  v2026.9.24 (0.21.5), and harmless on a newer one: put it in
  `~/.hermes/SOUL.md` (the always-loaded file for the profile; the only
  global always-loaded instructions file in Hermes) as part of Connect.
  Verify it reached you: start a new session and quote the line in the
  block that starts `Hivemind`; if you cannot, the file is not being
  loaded, tell the user.
- **No hook.** On Hermes 0.21.5 and later the plugin's section (under
  `## Plugin Context: hivemind`) is the always-on reminder; check that it
  is in your system prompt before relying on it. Hermes has no hook that
  can hold a stop, so there is no write-and-rate reminder at the end of a
  session.

## Incognito

`hivemind-incognito hermes` sets `HIVEMIND_ENABLED=false`, which switches
the server off through the `enabled: ${HIVEMIND_ENABLED}` line of the
hivemind entry. It works on the **default profile only**: the
host-wide gateway (below) resolves a named profile's `${VAR}` from that
profile's own `.env`, never from the launch, so the launcher refuses a
session whose profile is a named one (`-p <name>`, the one `hermes
profile use` saved, or a `HERMES_HOME` that leads into one) and says to
use `-p default`.

Incognito needs Hermes 1.0 or later. Before it starts the session, the
launcher asks Hermes which MCP servers the session would start
(`hermes mcp list --json`) and refuses, saying what to change, when the
hivemind server would be on, or another server with the Hivemind URL.
That covers an entry without the `enabled` line, a Hermes `.env` that
turns `HIVEMIND_ENABLED` on (Hermes loads it over the environment) and a
`config.yaml` that fails to load, where Hermes uses a backup copy. It also
refuses when `HERMES_TUI_GATEWAY_URL` is set, which it asks Hermes with
`hermes config get HERMES_TUI_GATEWAY_URL`: chat would attach to the
gateway it names, which has its own environment. **Never put
`HIVEMIND_ENABLED` in the Hermes env file**: a value there overrides the
launcher. For normal sessions leave it unset (Hermes then keeps the
server on, logging a warning about the unexpanded `${HIVEMIND_ENABLED}`),
or export `HIVEMIND_ENABLED=true` in the shell profile to silence it. The
launcher unsets `HIVEMIND_API_KEY` and `HIVEMIND_MCP_URL`, but Hermes
loads `~/.hermes/.env` over the environment, so a key kept there is still
in the session's environment; the session is incognito because the
server is disabled.

Hermes runs chat sessions inside a gateway daemon, one per Hermes home
(per profile), and one host-wide gateway per OS user that serves every
profile (each profile with the key from its own `.env`). The first
session starts it, later sessions reuse it, and a gateway a session
starts keeps the environment of that launch until it exits after being
idle (10 minutes by default). So the launcher refuses to start while a
gateway is running for the profile or for the host, because that session
would not be incognito: run `hermes gateway stop` (or wait for the gateway to exit)
and start it again. The old gateway can take a few seconds to exit after
`hermes gateway stop`, and the launcher refuses until it has. The reverse
holds too: the gateway an incognito launch starts is reused by later
normal sessions on the default profile, which then stay incognito. Run
`hermes gateway stop` after an incognito session to get Hivemind back at
once.

A gateway service installed with `hermes gateway install` (systemd, launchd
or s6) is different: Hermes starts it for chat sessions when no gateway is
running, and it runs with the environment it was installed with, never the
launch's. So the launcher asks Hermes (`hermes gateway service-status
--json`) and refuses while a service is installed. Remove it with `hermes
gateway uninstall` and run the launcher again. Inside Hermes's container
image, s6 starts the gateway for chat with the container's environment,
so the launcher refuses there too.

The gateway an incognito session starts serves every profile, so it also
connects the server of each named profile that mentions Hivemind, with that
profile's own key, when it starts. No Hivemind tool reaches the incognito
session, but the server sees those agents connect, and the launcher says
which profiles. Hermes 1.0.4 has no supported way to turn that off.
