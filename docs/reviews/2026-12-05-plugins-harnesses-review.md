# Plugins, harnesses, skills and client packages review (2026-12-05)

- **Commit checked:** `c83d520` (main after #605, version 2.34.3 plus the unreleased #574 to #605). Every harness installed the plugin from GitHub at main, with its documented line.
- **Baselines:**
  - The 2026-11-29 live harness check, for the versions and incognito routes.
  - The 2026-12-01 weekly docs and harness check, for the install lines.
  - For the client packages: #599 (TypeScript client aligned with Python) and #603 (repeated cursor guard).
- **Next check's baseline:** the versions in the table below.

## Result

- **All 14 harnesses load and work on their newest releases.** In each one:
  - the 10 tools reach the server and the decoy `.env` is ignored;
  - the 4 skills load;
  - the always-on text is present;
  - the Stop reminder works where it can run headless;
  - incognito sends nothing to the server.

  The exceptions are known and already documented (Cline CLI, the headless Stop gaps), and they are listed below.
- **HIGH: incognito leaked through the KiloCode daemon.**
  - KiloCode 7.8.40 has `kilo daemon start`. It is a detached `kilo serve` that records its pid in `~/.local/state/kilo/daemon.json`.
  - While it runs, every `kilo run` session runs inside it, with the environment the daemon started with. `kilo run` has no flag to opt out.
  - Live, with a normal daemon up, `hivemind-incognito kilo run hello`:
    - got the 10 hive tools and no incognito text;
    - answered `hive_whoami` as the real agent (8 MCP requests).
  - A `kilo run` with no key in its own environment also reached Hivemind through the daemon.
  - This is the same kind of leak as the OpenCode v2 service (#566) and the Hermes gateway (#542).
  - Fixed in **#606**: the launcher refuses while the daemon's pid is alive and says to run `kilo daemon stop`.
- **MEDIUM: incognito leaked when a session attached to another server.** These flags and subcommands attach a session to a server that keeps its own environment, so the launcher's unset key and config overlay have no effect:
  - OpenCode v2 2.4.5: `run --server URL`.
  - OpenCode v1 1.19.6: `run --attach URL` and `attach URL`.
  - KiloCode: `run --attach URL` and `kilo attach URL`.

  Live on v2, an incognito `run --server` attached to a normal `opencode serve`, and `hive_whoami` answered as the real agent.

  Fixed in **#606**: the launcher refuses `--server`, `--attach` and any bare `attach` argument, because global options may come before the subcommand (`opencode --pure attach URL`, found by the reviewer).
- **LOW: `hivemind-as` sourced a profile file that others could write.**
  - `private_file` (`plugins/hivemind/bin/hivemind-as:78-83` at `c83d520`) refused a file other users could read, but not one they could write (0620, 0602), nor one another user owns.
  - The file is sourced as shell code, so such a user could run commands as you. Fixed in **#608**.
- **Docs drift, medium** (#609):
  - Pi 1.8.0 refuses the documented fallback entry: `"url": "${HIVEMIND_MCP_URL}"` gives "url must be an http or https URL". Pi expands variables only in `env` and `headers`.
  - Junie 26.11.4 now expands `${VAR}` in the extension's `.mcp.json`, so the key no longer has to sit in a JSON file.
  - Gemini CLI 0.72.0 installs from a Git URL again (#30416 is fixed in practice).
  - Notes added on Codex's shared daemon and on Claude Code's URL deny.
- **Hermes v0.23.6** is out. Its scan is unchanged (CAUTION, 141 findings, installs with `--force`). The pin moves in **#607**.
- **Client packages:** `hivemind-memory` (Python and TypeScript) read in full; nothing to fix.
  - #599 holds:
    - paged tool list;
    - 30 s connect and 300 s reply limits on both;
    - an empty option falls back to the variable;
    - `toAnthropic` keeps the schema.
  - #603's repeated cursor guard is in both clients (`client.py:244-246`, `client.ts:85-88`). The empty-cursor difference is known and not raised again.
  - The 401 capture never rejects or leaks the key.
  - `run_tool`/`runTool` only run tools the server listed, and turn bad JSON into an `invalid_input` envelope.
  - The reminder counting matches the Stop hook rule.

## Harnesses

| Harness | Newest checked | Install (documented line, main) | MCP / 10 tools | Skills | Always-on | Stop | Incognito |
|---|---|---|---|---|---|---|---|
| Claude Code | 2.1.337 | marketplace add + `plugin install` ✔ | ✔ deferred via ToolSearch; `${…}` in `.mcp.json` expands, no placeholder warning | 4 | ✔ first `-p` after install | ✔ | ✔ 0 requests; extra `--settings` refused |
| Codex | 0.174.0 | marketplace add + `plugin add` ✔ | ✔ | 4 | ✔ after hook trust | ✔ | ✔, including with a live `app-server` daemon (the `-c` override is per session) |
| Copilot CLI | 1.0.121 | marketplace add + `plugin install` ✔ | ✔ | 4 | ✔ trusted folder | known headless gap | ✔ |
| Gemini CLI | 0.72.0, 0.73.0-preview.2 | **Git URL ✔ again** | ✔ | 4 | ✔ | ✔ | ✔ |
| OpenCode v1 | 1.19.6 | `plugin -g git+…#main` ✔ | ✔ | 4 | ✔ | headless `run` gap (documented) | ✔; `--attach` / `attach` leaked (#606) |
| OpenCode v2 | 2.4.5 | `plugin add git+…` ✔ | ✔ via Code Mode `execute` | 4 | ✔ | ✔ | service refusal ✔; `--server` leaked (#606) |
| KiloCode | 7.8.40 (7.8.43 rc) | `git:…@main` ✔ | ✔ | 4 | ✔ | ✔ | **daemon leaked (#606)**; overlay ✔ |
| Pi | 1.8.0 | `pi install git:…` ✔ | ✔ | 4 | ✔ | ✔ | ✔; hand-entry doc fixed (#609) |
| Oh My Pi | 19.4.4 | marketplace add + `plugin install` ✔ | ✔ bash tool commands | 4 | ✔ | ✔ | ✔ URL `off` |
| Cline CLI | 3.0.76 | `cline.md` steps ✔ | ✗ no `${env:}` (documented) | 4 | not shown (documented) | not testable without MCP | moot |
| DSH | 0.2.2-rc.5, 0.2.3-alpha.3 | `plugin --profile headless add git+…` ✔ (needs `pnpm` on PATH) | ✔ | 4 | ✔ (server instructions) | ✔ | ✔ 0 tools; project `.env` guard ✔ |
| Hermes | v0.23.6 | `plugins install … --force` ✔ | ✔ deferred, after adding `mcp` | 4 | ✔ | n/a | ✔ gateway refusal |
| Cursor CLI | 2026.12.04-3564be9 (local) | local marketplace at main ✔ | ✔ `CallMcpTool` | 4 (`$0` path, known) | ✔ | not testable in `-p` | ✔ |
| Junie | 26.11.4 (4231.3) | via ACP `/extensions` (TUI driver stuck) | ✔ | 4 | ✔ | ✔ | ✔ |
| Antigravity | 1.5.25 | `plugin install …/tree/main/plugins/antigravity` ✔ | ✔ `call_mcp_tool` | 4 | ✔ | ✔ | calls denied (connects with stored key, documented); extra `--settings` refused |

## Upstream changes read

- **Claude Code 2.1.334 to 2.1.337:**
  - Warns about an MCP `${…}` placeholder that is sent as written; it did not fire for our `.mcp.json`, which expands.
  - Headless first-start plugin loading; the first `-p` after install had the hook and the tools.
  - `/plugin install <git address>`, which is interactive only; `claude plugin install <git url>` is refused.
- **Codex 0.173 and 0.174:**
  - Shared MCP connections by default, and TUI sessions run in an `app-server` daemon. The incognito override still holds per session.
  - Remote plugin archives are checked by digest.
- **Gemini CLI 0.72.0:** the Git-URL install works. #30416 is still open upstream.
- **Pi 1.8.0:**
  - MCP stateless protocol `2026-07-28` (`server/discover`), which our server answers.
  - `"protocol"` and `"$schema"` in `mcp.json`.
  - Variables are allowed only in `env` and `headers`.
- **Oh My Pi 19.4.1 to 19.4.4:** HTTP MCP fixes. A detached `__omp_worker_daemon` now outlives a non-interactive run. It keeps its launch environment but hosts no MCP (checked both ways).
- **Junie 26.11.4:**
  - Extension `${VAR}` expansion.
  - MCP configs from untrusted projects no longer run automatically. The plugin's server and the user file load without a trust step; an untrusted project's file was ignored.
- **Antigravity 1.5.25:** sends `server/discover` and `subscriptions/listen`, then falls back to `tools/list` when we answer "method not found".
- **Hermes v0.23.6:** a plugin manager with its own environments, and a kanban dispatcher inside the gateway. The gateway state files are unchanged.
- **KiloCode 7.8.40:** the `kilo daemon` above.
- **No newer release:** OpenCode v1, Cline and DSH.

## Low and info items, not fixed

- **Background processes that keep the key in their environment** (same user only):
  - Cursor local mode leaves an orphan `worker-server` after each `-p` session.
  - Codex `daemon stop` leaves a `pid-update-loop` helper running.
  - Oh My Pi leaves its worker daemon.

  None of them served a later session, so none is a leak.
- **Claude Code's URL deny matches the address as written.** A hand-made `--mcp-config` server under another name with `localhost` for `127.0.0.1` still loads. That setup is incognito by restraint, and the DEVELOPING row now says so (#609).
- **Pi with a literal key in `mcp.json`:** in incognito the server sees `initialize` and `tools/list`, and the extension blocks every call. The doc now says to keep the key out of `mcp.json`.
- **Not exercised:**
  - the Stop reminder staying quiet after `hive_feedback` (no rating step in the mock);
  - Oh My Pi's 401/403 and reconnect fixes;
  - the KiloCode rc with the plugin alone;
  - signed-in Cursor;
  - DSH Desktop;
  - the interactive `hermes setup` route for the `mcp` package.

## PRs

- #606 https://github.com/monochrome-muncher/hivemind/pull/606: incognito refuses KiloCode daemon sessions (HIGH) and sessions that attach to another server (MEDIUM).
- #607 https://github.com/monochrome-muncher/hivemind/pull/607: Hermes scan pin to v0.23.6.
- #608 https://github.com/monochrome-muncher/hivemind/pull/608: `hivemind-as` refuses a profile file others can write or another user owns (LOW).
- #609 https://github.com/monochrome-muncher/hivemind/pull/609: harness doc drift.

#606 and #609 both edit `bin/hivemind-incognito` and the DEVELOPING incognito table, in different places.

## Method

The rig was:
- a local `hivemind-mcp-http` at main on a scratch database, with a hashed-embedding server;
- two agents in one fleet;
- a scripted mock model per worker, adapted for Code Mode, Oh My Pi tool commands and Cline's `submit_and_exit`.

Every harness ran under `env -i` with a fresh HOME, from a folder with a decoy `.env`. Server requests were counted per session through logging proxies.

The work was split as follows:
- One haiku scoper read the upstream changelogs and registries.
- Three sonnet workers installed and ran the 14 harnesses.
- A sonnet implementer wrote the attach refusal, and an opus reviewer reviewed it.
- The orchestrator wrote the KiloCode daemon refusal and #607 to #609 after re-checking each finding live (the Kilo daemon both ways, the Pi hand entry, the Hermes scan), and read the plugin code and both client packages.
