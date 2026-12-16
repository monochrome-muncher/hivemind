# Harness review: install, update, uninstall, incognito and key profiles (2026-12-16)

- **Commit checked:** `f94cc76` (main, version 2.41.0 plus the docs-only #697). Every harness installed the plugin from GitHub with its documented line at 2.41.0, and every one updated from 2.40.0 to 2.41.0 through a local Git mirror.
- **Baselines:**
  - The 2026-12-15 weekly docs and harness check, for the versions the day before.
  - The 2026-12-05 plugins and harnesses review, for the incognito routes and the shape of the checks.
- **Next check's baseline:** the versions in the table below.

## Result

- **All 14 harnesses install, update, uninstall, run incognito and switch key profiles.**
  - Install: the documented line at 2.41.0 worked everywhere. The tools reach the server, the decoy `.env` is ignored and the 4 skills load. The Cline CLI has no MCP and works as documented.
  - Update: a local Git mirror moved main and added the `v2.41.0` tag. In each harness `hivemind-update` Check said `No drift.`, then `behind` with the mirror named in `Latest:`, then `No drift.` after Update.
  - Key profiles (`hivemind-as`) worked everywhere they were tried, and the refusals that were tried held.
  - Uninstall works everywhere, but it leaves things behind in many harnesses (below).
- **HIGH: Hermes incognito reached the server when the setup text was followed.**
  - The setup YAML (`skills/hivemind-setup/references/hermes.md:38-43`, `README.md:559-563`) had no `enabled: ${HIVEMIND_ENABLED}` line.
  - The launcher only printed a note and ran (`plugins/hivemind/bin/hivemind-incognito:503-505`). Live, an incognito `hive_whoami` succeeded: 5 server requests with the real key.
  - `HIVEMIND_ENABLED=true` in `~/.hermes/.env` got the same treatment, a note (`:508-510`) and then 5 requests.
  - New route, found in the Hermes source (`hermes_cli/gateway_client.py:364`, `gateway_chat_startup.py:19`): `HERMES_TUI_GATEWAY_URL` attaches the chat to the gateway it names, which keeps its own environment.
  - Two security reviews of the fix found more routes that a reader of Hermes's files cannot follow: the backup copy Hermes loads when `config.yaml` fails to parse, the managed scope (`/etc/hermes` or `HERMES_MANAGED_DIR`) and its `.env`, config backends, `.env` forms, and, rated HIGH, an **installed gateway service**, which chat starts when no gateway runs and which keeps the environment it was installed with (reproduced with a stand-in `systemctl`: 5 requests with the key). See "Reviews of the Hermes fix".
  - Fixed in **#701** (ADR 0209): the launcher now asks Hermes itself, with the session's environment, and runs only on clear answers: `hermes gateway service-status --json` (refuses while a service is installed, and under s6, Hermes's container image), `hermes config get HERMES_TUI_GATEWAY_URL` (refuses when set) and `hermes mcp list --json` (refuses when the hivemind server, or another server with the Hivemind URL, would be on). The setup YAML now has the line. Incognito on Hermes now needs Hermes 1.0 or later.
- **MEDIUM: a Hermes named profile connected during a default-profile incognito session.**
  - A named profile with a Hivemind entry is connected (4 requests with its own key) by the host gateway that a default-profile incognito session starts. No tool reaches the session.
  - Hermes 1.0.4 has no supported way to keep a profile out of the multiplexed gateway (`hermes_cli/gateway_multiplex_mode.py`; the temporary `gateway.standalone: true` shim was not tested).
  - The owner chose a note over a refusal (2026-12-16), since the documented key-profile setup puts a Hivemind entry in named profiles. **#701** names those profiles and runs.
  - Related, info: `hivemind-as client hermes` also makes the default profile's agent connect at gateway start (4 requests with the default key, while the session answered as `client`).
- **MEDIUM docs: Gemini CLI 0.74.0, a trusted project can undo the documented protection.**
  - The documented user setting `"experimental": {"extensionConfig": false}` (`skills/hivemind-setup/references/gemini-cli.md:91-101`) is overridden by a trusted project's own `.gemini/settings.json` with `extensionConfig` true.
  - The project `.env` then redirected a normal session's extension request, with the real key, to another URL (decoy log, `who: team`).
  - Incognito sent nothing to Hivemind in this run only because the project `.env` named another URL: with `extensionConfig` re-enabled, the project's `.env` fills the extension's variables in an incognito session too. The boundary is trust: a trusted folder can also add hooks.
  - Docs fixed in **#700**.
- **MEDIUM docs: Cursor 2026.12.15 authless.**
  - The plugin's own `.mcp.json` loads as the server `plugin-hivemind-hivemind`, with `${HIVEMIND_MCP_URL}` and `${HIVEMIND_API_KEY}` expanded from the environment. The docs said the plugin adds no server (`references/cursor.md:45-47`, `DEVELOPING.md:67`).
  - The user rule `~/.cursor/rules/hivemind.mdc` is not loaded in authless local mode (`ruleCount 0`). `references/cursor.md:8-16` said it worked. The same file under a project's `.cursor/rules/` loads.
  - Fixed in **#700**. The earlier "would not connect" (2026-12-15) was most likely the missing `CURSOR_LOCAL_AGENT_BASE_URL`: that error is the only failure seen, and every variant connected once it was set.
- **LOW: Pi 1.10.0, the MCP resource tools were not in the incognito block.**
  - `read_mcp_resource`, `list_mcp_resources` and `list_mcp_resource_templates` were missing from the extension's check (`plugins/hivemind/extensions/hivemind.ts:94-98`).
  - With a hand `mcp.json` entry that holds a literal key (already documented as connecting), `read_mcp_resource` reached the server (`resources/read`).
  - The server lists no resources, so nothing was exposed. Fixed in **#698**.
- **Uninstall leaves things behind** (LOW, one MEDIUM, all docs): marketplace clones and records, caches, trust tables and schema folders. See "Removal leftovers". Fixed in **#699**.
- **Other docs drift**, in **#700**: see "Other drift".

## Harnesses

| Harness | Version checked (day before) | Install (GitHub, 2.41.0) | Update 2.40.0 to 2.41.0 (mirror) | Uninstall | Incognito | Key profile |
|---|---|---|---|---|---|---|
| Claude Code | 2.1.348 (2.1.347) | marketplace add + `plugin install` ✔ | ✔ `marketplace update` + `plugin update` | ✔, leaves clone, records, old cache | ✔ 0 requests; `--settings` refused | ✔ 7 requests, all `client` |
| Codex | 0.178.0 (0.177.4) | marketplace add + `plugin add` ✔ | ✔, hooks show Failed until re-trusted | ✔, leaves marketplace, clone, hook state | ✔ incl. live daemon; `--remote` refused | ✔ 5 requests, `client` |
| Copilot CLI | 1.0.127 (1.0.126) | marketplace add + `plugin install` ✔ | ✔ | ✔, leaves marketplace entry, plugin data | ✔ | ✔ 6 requests, `client` |
| Gemini CLI | 0.74.0 (0.73.0) | Git URL ✔ | ✔ needs a confirmation | ✔, leaves integrity entry | ✔; project settings can undo the `.env` guard | ✔ 10 requests, `client` |
| OpenCode v1 | 1.19.6 (same) | `plugin -g git+…#main` ✔ | ✔ tag edited in config | ✔, leaves one cache folder per tag | ✔ attach refused | ✔ 6 requests, `client` |
| OpenCode v2 | 2.5.1 (same) | `plugin add git+…` ✔ | ✔ tag edited in config | ✔, leaves cache folders | ✔ service refused; pooling did not mix keys | ✔ 5 requests, `client` |
| KiloCode | 7.9.0, rc 7.8.44 (7.8.40, rc 7.8.44) | `git:…@main` ✔ | ✔ ref edited in config | ✔, leaves cache folders | ✔ daemon and attach refused | ✔ 6 requests, `client` |
| Pi | 1.10.0 (same) | `pi install git:…` ✔ | ✔ `pi update --extensions` | ✔ clean | ✔; resource tools not blocked (LOW) | ✔ 5 requests, `client` |
| Oh My Pi | 19.7.0 (19.6.1) | marketplace add + `plugin install` ✔ | ✔ `plugin upgrade` | ✔, leaves full clone and record | ✔ URL `off`; env files and daemon held | ✔ 7 requests, `client` |
| Cline CLI | 3.0.76 (same) | `cline.md` steps ✔ | ✔ | ✔ | ✔ no key or URL in the task shell | not done (no MCP in the CLI) |
| DeepSeek Harness | 0.3.0-rc.2 (same), needs Node 24 | `plugin --profile tui add git+…` ✔ | ✔ `plugin update` | ✔, leaves pnpm store clones | ✔ project `.env` guard holds | ✔ 4 requests, `client` |
| Hermes | v1.0.4 (same, = scan pin) | `plugins install … --force` ✔ | ✔ needs a terminal or `--force` | ✔, gateway keeps the plugin until stopped | **✗ HIGH, fixed (#701)** | ✔ 5 requests, `client` |
| Cursor CLI | 2026.12.15-99da7c2 (2026.12.14-b001b4d) | local marketplaces file ✔ | ✔ `gitRef` pin | ✗ README steps leave the plugin loading | ✔ | ✔ 6 requests, `client` |
| Junie | 26.12.2, 4327.4 (26.12.1, 4289.5) | ACP `/extensions marketplace add` + `install` ✔ | ✔ `/extensions update` | ✔, leaves marketplace and clone | ✔ | ✔ 5 requests, `client` |
| Antigravity | 1.5.31 (same) | `plugin install …/tree/main/plugins/antigravity` ✔ | ✔ folder route | ✔, leaves schema and plugin data | ✔ calls denied, connects at startup (documented) | not tested |

Notes on the table:
- Junie 4343.1, 4347.1, 4352.1 and 4356.1 exist as tags but have no release assets, so 4327.4 is the newest installable.
- OpenCode v2 lists no `hivemind_hive_*` tools to the model, which uses Code Mode `execute`. Cursor shows the tools as `CallMcpTool`. Hermes defers them. The counts in the worker runs come from the server's request log for those three.
- Counts in the Key profile column are the server requests of one mock session, all with the `client` key.

## Hermes

Version v1.0.4 is the newest tag and equals the scan pin (`3158e07`). Checked on a fresh `uv` install with `hermes pm install`.

- **Install:** without a terminal `hermes plugins install` stops at the scan (`BLOCKED`, community source with a caution verdict, `--force`). On a terminal it asks three questions: install anyway, Node dependencies, enable now. The docs list the first two; `hermes plugins enable hivemind` is documented separately and works. `hermes mcp test hivemind` connected with 10 tools. The mock turn answered `hive_whoami` as `team` (7 requests) and carried the plugin section and the 4 skills.
- **Update:** `hermes plugins update hivemind` is blocked without a terminal like install (`--force` exists). On a terminal it re-installed from the mirror (`aa35de0e..08fd858e`), the new `bin/hivemind-incognito` was on disk and Check said `No drift.`. `hermes gateway stop` is needed first when a gateway is live. Update with a live gateway was not tested.
- **Uninstall:** `hermes plugins remove hivemind` plus deleting the config entry removed the MCP connection at once (0 requests), but a live gateway kept injecting the Hivemind section and the skill names until `hermes gateway stop`. Left behind: `~/.hermes/.env` (key and URL, the README says to delete the key file), old `config.yaml.good.*` backups that still hold the entry, `plugin-update-checks/results.json`.
- **Incognito:**
  - The HIGH finding above. Both routes (missing `enabled:` gate, env-file `HIVEMIND_ENABLED`) are code in the launcher, re-checked by the orchestrator.
  - Refused as before: a live profile or host gateway, `-p work`, `--profile=work`, a saved `active_profile`, and a `HERMES_HOME` that reaches a profile (absolute, trailing slash, `..`, relative, links in and out of `~/.hermes`, unexpanded `~`). `-p default` and `HERMES_HOME=~/.hermes` are allowed.
  - A project `.env` with `HIVEMIND_INCOGNITO=0`, `HIVEMIND_ENABLED=true` or a decoy URL had no effect (0 requests, 0 decoy).
  - The named-profile MEDIUM finding: A/B repeated twice, 4 requests with the profile's key, 0 when `profiles/work` was moved away.
  - Info: right after `hermes gateway stop` the launcher refused for a few seconds, citing the dying pid from `host-gateway.json`. It fails closed. Wait a few seconds.
  - Info: `--resume` can attach to a shared runtime that advertises `shared_runtime_url`, but no shipped runtime advertises it in 1.0.4 (`tests/e2e/core/security/test_attach_handshake.py:28` in Hermes).
  - With a managed overlay (`/etc/hermes`) or `HERMES_CONFIG_BACKEND=remote` the config is not on disk, where a file reader cannot see it. Asking Hermes (`mcp list --json`) covers both; checked live for the managed config and managed `.env`.
- **Key profiles:** `hivemind-as client hermes chat` answered as `client` (5 requests). The host gateway also connected the default profile with the default key (4 requests); expected from the gateway design, now mentioned in the notes.

## Gemini CLI

0.74.0 changes nothing for plugins; its note on protecting proxy and TLS variables from a workspace `.env` sits next to our known `.env` route.

- **Install:** `gemini extensions install …hivemind.git --consent` worked. A headless run in a fresh home also needs `security.auth.selectedType` and a trusted folder (rig setup, not Hivemind's). In a folder with a decoy `.env` and default settings the extension request went to the decoy (documented); with `extensionConfig` false it did not.
- **Update:** `gemini extensions update hivemind` with no terminal prints the consent text (hooks, skills, file diff) and exits 0 without updating, and says nothing. `echo y | gemini extensions update hivemind` updated 2.40.0 to 2.41.0. Update from a git URL works on 0.74.0, so the 0.70 to 0.71.1 note is now out of date (it should say 0.72.0 and later work). Docs fixed in **#700**.
- **Uninstall:** `gemini extensions uninstall hivemind` left `~/.gemini/extension_integrity.json` with a `hivemind` hash entry (info). Chat history stays, as it should.
- **Incognito:** held in a clean folder, with a project `.env` `HIVEMIND_INCOGNITO=0`, and with `extensionConfig` false. The MEDIUM finding above is the project `.gemini/settings.json` route. Repro: user setting false, folder trusted, project `.gemini/settings.json` `{"experimental":{"extensionConfig":true}}`, project `.env` with only `HIVEMIND_MCP_URL` pointing at the decoy. A normal session sent the real `team` key to the decoy. An incognito session sent 0 requests to Hivemind; the decoy saw one request carrying whatever key the project `.env` held, not Hivemind's. Docs affected: `references/gemini-cli.md:91-101` and `:156-157`, `README.md:525-530` and `:730`, `DEVELOPING.md:222-227` and `:657`.
- **Key profiles:** `hivemind-as client gemini` gave 10 requests, all `client`, decoy 0.

## Cursor CLI

Authless local mode (`agent-cli-local-package`, `--authless`), with `CURSOR_LOCAL_AGENT_BASE_URL` set. The signed-in mode and the `plugins/local/` clone route were not tested.

- **Install:** the `local-marketplaces.json` route with `gitRef` main: `mcp list` shows `hivemind: ready`, the plugin cached at 2.41.0, the 4 skills and the session line (the `sessionStart` hook ran) reached the model.
- **Always-on rule:** not loaded in this mode (finding above), so the session line is the only layer there.
- **Update:** with `gitRef` `v2.40.0` against the mirror, Check said `No drift.`; after the mirror moved it said `behind` (5 reference files). Setting `gitRef` to `v2.41.0` and starting a new session replaced the cache folder, and Check said `No drift.`.
- **Uninstall:** after exactly the README steps (`README.md:1032-1036`: the `plugins/local/` link and clone, the `mcp.json` entry, the rule, the stop hook and script) the plugin still loaded with its 4 skills and session line, and Cursor connected the plugin's own `.mcp.json` as `plugin-hivemind-hivemind` (4 requests, `team`). Only emptying the marketplace list ended it (0 requests). Fixed in **#699**.
- **Incognito:** 0 requests with and without a user `mcp.json` entry, and with a project `.env` `HIVEMIND_INCOGNITO=0` plus a decoy. The launcher prints its "incognito by restraint" note. Each normal `-p` session leaves `worker-server` processes (16 here, known); none served a later session.
- **Key profiles:** `hivemind-as client cursor-agent` gave 6 requests, all `client`.

## Other harnesses, in short

- **Claude Code 2.1.348:** no plugin or MCP change in the changelog. Install gave 7 requests (all `team`), the Stop reminder fired (`HIVEMIND_STOP_MIN_TOOLS=3`). Update: `claude plugin marketplace update hivemind` then `plugin update hivemind@hivemind` said "updated from 2.40.0 to 2.41.0". Incognito: the user and project `settings.json` env blocks, a project `.env` `HIVEMIND_INCOGNITO=0` and `--mcp-config` with a `mine` server at the same address all gave 0 requests; `--settings '{}'` is refused. The `localhost` spelling of the address still connects, which is the documented "incognito by restraint". In `-p` the hive tools need `--allowedTools "mcp__plugin_hivemind_hivemind__*"` (rig setup).
- **Codex 0.178.0:**
  - The mock drove it without changes (10 hive tools, 4 skills, 6 requests, Stop `Blocked` as designed).
  - Update: after `marketplace upgrade` and `plugin add` the old cache folder was gone. Modified hooks show `SessionStart Failed` and `Stop Failed` in `codex exec` (the docs say "skipped") until re-trusted; this is why the session line was absent right after the update.
  - Incognito held in `exec` and in a TUI with a live `app-server` daemon; a user `-c mcp_servers.hivemind.enabled=true` after the launcher gave 0 requests; `--remote` is refused (exit 1).
  - `hivemind-as`: the profile file needs both the URL and the key. With a live daemon the interactive form is refused with the `--no-daemon` advice, `exec` runs embedded, `--remote` is refused (exit 2).
  - New `codex remote-control` subcommand starts an app-server daemon. It is a daemon like the one the launcher already refuses, so no change.
  - Setup must still not change `omit_skill_descriptions` (2026-12-15 check); nothing in our scripts does.
  - Headless MCP calls in `exec` need `default_tools_approval_mode = "approve"` (rig setup).
- **Copilot CLI 1.0.127:** no plugin or MCP change in 1.0.126 and 1.0.127. The `Invalid url` warning still shows on `plugin install`, `mcp list` and `plugin update` (documented). Update worked with marketplace update plus `plugin update`. Incognito held with a project `.mcp.json` server named `hivemind`, an `--additional-mcp-config` server of that name, and a project `.env` `HIVEMIND_INCOGNITO=0`; a project server named `proj` at the same address reaches the server, the documented "by restraint". The Stop reminder is not testable headless (known). The `--connect`, `--acp` and `--host-environment` options were not tried.
- **OpenCode v1 1.19.6 and v2 2.5.1:**
  - v1 update: `opencode plugin -g git+http://…#v2.40.0` accepted the mirror; the tag edited to `#v2.41.0` made a new folder. v2 `plugin add` writes the `plugins` key (not `plugin`), and Check reads both keys.
  - v1 `run` never delivers the Stop reminder (documented); `serve` plus `run --attach` does. v2 delivers it.
  - v2 incognito: a live service is refused (exit 1, names the pid); `--standalone` with a service is 0 requests; `--server`, `mini --server`, `--standalone --server`, `api` and `mini` while a service runs are refused. The v2 TUI and `mini` start the service on their own (service.json appears); `opencode run` alone does not. After an incognito `mini`, the next normal `run` showed the incognito line and 0 requests until `service stop`.
  - v2 pooling: with one service, alternating a hand entry with the `client` key and the default `team` entry gave `client`, `team`, `client`, `team` at the server. No mixing of keys.
  - A service started with the `team` key keeps it: `KEYF=client opencode run` ran as `team` (documented; `hivemind-as` refuses).
  - v1 `run` hangs about half the time at startup without `--print-logs` (rig noise).
- **KiloCode 7.9.0 (rc 7.8.44):** install, update and incognito all held, on the rc too. A live `kilo daemon` is refused (exit 1, names the pid), and `kilo run` inside it ran as `team` whatever the shell said (documented). `run --attach` and `attach` are refused. New in 7.9.0: `kilo remote`, `kilo cloud` and `kilo run --cloud-fork -s <id>`; they need a Kilo sign-in and were not tested, so the launcher's view of them is unknown. Neither the TUI nor `kilo run` starts a daemon on its own. Incognito runs print overlay noise (`Ignoring MCP config entry without type` on v1, a "configuration compatibility diagnostic" on Kilo); harmless.
- **Pi 1.10.0:** install clone in `~/.pi/agent/git/…`; the 4 skills and 17 tools (10 hive); Stop reminder fires. Update with a mirror put the clone under `~/.pi/agent/git/127.0.0.1/w4/hivemind` (port dropped); `pi update --extensions` went `aa35de0 -> 08fd858`. `pi remove` left no Hivemind file. Incognito: a hand entry with `Bearer ${HIVEMIND_API_KEY}` gave 0 requests; with a literal key the server sees the `initialize`, `tools/list` and `resources/list`, and the extension blocks the call (documented). A codemode script `tools.mcp__hivemind__hive_whoami({})` is blocked. The LOW finding above is the resource tools on that literal-key entry.
- **Oh My Pi 19.7.0:**
  - Update: `omp plugin marketplace update hivemind` then `omp plugin upgrade` went from 2.40.0 to 2.41.0. 19.7.0 deletes the old cache folder; the update reference said "a new folder". Fixed in **#700**.
  - Uninstall: `omp plugin uninstall hivemind@hivemind` leaves the marketplace record in `~/.omp/marketplaces.json` and a full clone of the repository in `~/.omp/plugins/cache/marketplaces/hivemind/` (`README.md:1051`). `omp plugin marketplace remove hivemind` removes both. Fixed in **#699** (MEDIUM, because it is the whole repository).
  - Incognito: `~/.omp/agent/.env`, `~/.env` and a project `.env`, all holding the real URL, key and `HIVEMIND_INCOGNITO=0`: 0 requests; the launcher sets the URL to `off`. `--only-mcp hivemind:hivemind` gave 0.
  - New 19.7.0 worker daemon (`__omp_worker_daemon`): it keeps the starting session's key and URL in its environment for about 5 minutes (same user only). A normal session first, then an incognito one on the same home gave 0 requests; `hivemind-as client omp` gave `client` while a `team` daemon was alive. No cross-session effect seen. Worth re-checking if Hivemind ever gets a stdio server.
- **Cline CLI 3.0.76:** no newer release. New surface: `cline hub` (a local hub daemon), `-z`, `--hooks-dir`. Install copies the 3 files and 4 skills; `cline config mcp` still rejects `${env:}` as documented, so there is no MCP in the CLI. The Stop nudge fires from the 4th request. Update: Check compares against GitHub until the mirror is saved in `~/.config/hivemind/plugin-source`, as the skill documents. Incognito: the task shell had only `HIVEMIND_INCOGNITO=1`. The hub daemon started from a normal environment held no key in the task shell; that is safe only because the CLI never expands `${env:}`, so re-check if it starts to. The editor extension was not tested. The `3.0.73` in `references/cline.md` (about line 35), `README.md:356` and `DEVELOPING.md:191` is stale (behaviour is accurate).
- **DeepSeek Harness 0.3.0-rc.2:**
  - Needs Node `^24.22.3 || >=26.13.1`. On Node 24 install, `--dump-config` and full headless sessions work, which closes the "not tried on 24" note of 2026-12-15. No stable release exists; every version is an alpha or rc.
  - The project `.env` is ignored with a stderr line (`hivemind: ignoring HIVEMIND_* settings in …/.env … using …/.dsh/.env only`).
  - Update: `dsh plugin --profile headless add git+http://…` then `update hivemind-agent-plugin`. The plugin is per profile, so `headless` needed its own install.
  - Incognito: 0 requests with the launcher, with `~/.dsh/.env` holding `HIVEMIND_INCOGNITO=0`, and with a project `.env` naming `HIVEMIND_*` and no launcher (fails closed). Info: with the documented `~/.dsh/.env` setup the URL is visible again in the session shell because DSH reloads the file (it strips `*KEY*` variables from child processes, so the key is not). Harmless: the server row is disabled. Docs say the launcher removes both.
  - `hivemind-as client dsh` gave `client` (4 requests); in a folder whose `.env` names `HIVEMIND_*` it refuses (exit 2).
- **Junie 26.12.2 (4327.4):** driven through ACP; the TUI was not used. The GitHub marketplace works (`README.md:287-289` said GitHub addresses "were not tried"). `/extensions update` took the plugin from 2.40.0 to 2.41.0. Incognito: a hand `~/.junie/mcp/mcp.json` with the literal key, a project `.junie/mcp/mcp.json` with `--trust-project`, `.mcp.json`, `.cursor/mcp.json`, `~/.mcp.json`, `~/.cursor/mcp.json`, `~/.jetbrains/mcp/mcp.json`, and `--session-id` resuming a normal session all gave 0 requests and 0 hive tools; `--mcp-location` and `JUNIE_MCP_LOCATIONS` are refused. `JUNIE_HOME`, `--agent-location` and `--extensions-default-location` as leak routes were not tested. Judged INFO, no change: an incognito session still carries the extension's guidelines text next to the incognito text (no tools, so harmless); a hand edit of the installed extension's `.mcp.json` to a literal key defeats incognito (no doc suggests it; a caveat is added in **#700**).
- **Antigravity 1.5.31:**
  - No Google sign-in, so the `/plugin` screen was not exercised. A hand-written `~/.gemini/config/config.json` (mode 600) worked, and the MCP connection was verified end to end this time (`hive_whoami` and `hive_search` reached the server as `team`, rule text and Stop reminder in the request). The hand config needs `enabled: true`; `variables` alone left the plugin disabled. Docs in **#700**.
  - A disabled plugin still delivered its skills and SessionStart text (0 requests); judged INFO.
  - Update: only the folder route (`git clone` the tag, then `agy plugin install <clone>/plugins/antigravity`; the install said "replaced existing installation" and kept the stored values).
  - Incognito: calls refused by the deny rule even with an `allow` rule for the server; the plugin still connects at startup with the stored key (8 requests, 0 `tools/call`), as documented. `--settings '{}'` is refused. `--dangerously-skip-permissions`, `--remote-agent`, `--remote-control` and the `remote-control` subcommand are unverified without sign-in; the launcher does not refuse them (`bin/hivemind-incognito:582-592`).
  - Key profiles: not tested.

## Removal leftovers

Uninstall itself worked in all 14: afterwards no Hivemind text, 0 hive tools, 0 server requests and no errors in every harness except Cursor (README steps) and the Hermes gateway (until stopped). What stays behind, and the command that clears it where there is one (all in **#699**):

| Harness | Left behind | Clears it |
|---|---|---|
| Claude Code (`README.md:1018`) | marketplace clone (21 MB), `known_marketplaces.json` entry, `extraKnownMarketplaces` in `settings.json`, both cache versions | `claude plugin marketplace remove hivemind` (not the cache) |
| Codex (`:1019-1020`) | `[marketplaces.hivemind]`, repo clone in `~/.codex/.tmp/marketplaces/hivemind`, `hooks.state` trust tables, empty cache folder | `codex plugin marketplace remove hivemind` (not the hook tables or the empty folder) |
| Copilot CLI (`:1030-1031`) | marketplace entry, `enabledPlugins` false, empty `plugin-data/hivemind` folders | `copilot plugin marketplace remove hivemind` |
| Oh My Pi (`:1051`), MEDIUM | marketplace record and a full clone of the repository | `omp plugin marketplace remove hivemind` |
| Junie (`:1037-1038`) | marketplace entry and a full clone under `~/.junie/extensions/marketplaces/git/…` | `/extensions marketplace remove <name>` |
| Cursor (`:1032-1036`) | the plugin kept loading, and its server connected, until `local-marketplaces.json` was emptied; plugin cache copy | edit `local-marketplaces.json` |
| Hermes (`:1039-1040`) | the live gateway kept the removed plugin; `.env`, config backups | `hermes gateway stop` |
| Antigravity (`:1028-1029`) | `~/.gemini/antigravity-cli/mcp/hivemind_hivemind/` (10 tool schemas and the server's `instructions.md`), `plugin_data/hivemind/` | delete the folders |
| DeepSeek Harness (`:1054-1063`) | pnpm store copies of the whole repository (two commits, plus `tmp/` clones), `~/.dsh/.env` | delete from the store |
| OpenCode v1, v2, KiloCode | cache folders, one per tag ever used (`~/.cache/opencode/packages/…`, `~/.cache/opencode/npm/git-hivemind-*`, `~/.cache/kilo/packages/git/…`) | delete the folders |
| Gemini CLI | `extension_integrity.json` entry | none (info) |

Also:
- Cline: `references/cline.md:105` says to delete "the two skill folders" but setup copies four.
- OpenCode v2 `plugin remove` needs the full configured specifier (`git+https://…#v2.41.0`), which is easy to get wrong after a tag bump.
- Pi leaves only an empty `git/` folder. Cline leaves `~/.config/hivemind/plugin-source` (the README names it) and its own logs.

## Other drift

All in **#700** unless marked:

- **Gemini CLI:** the project settings caveat (MEDIUM, above). `gemini extensions update` needs a confirmation; no terminal means the consent text and no update. The 0.70 to 0.71.1 note now says 0.72.0 and later work.
- **Hermes:** `hermes plugins update` is blocked without a terminal (`--force`), and a live gateway needs `hermes gateway stop` first.
- **Codex:** modified hooks show Failed, not skipped, in `exec` 0.178.0; the README incognito bullet (`README.md:740-742`) now names the `--remote` refusal and the daemon note that `DEVELOPING.md:650` and `references/codex.md` have.
- **Cursor:** the plugin adds a server and the user rule is not loaded in authless local mode (MEDIUM, above).
- **Junie:** the GitHub marketplace works; the extension `.mcp.json` caveat.
- **OpenCode v2:** the TUI and `mini` auto-start the service, so a user who ran the TUI normally gets the incognito refusal.
- **KiloCode 7.9.0:** remote, cloud and `--cloud-fork` untested.
- **DeepSeek Harness:** the URL is visible in an incognito shell (harmless).
- **Oh My Pi 19.7.0:** deletes the old cache folder.
- **Antigravity:** a hand config needs `enabled: true` (`DEVELOPING.md:259` has only `variables`).
- **Checked-with versions** refreshed: Copilot 1.0.127 (`references/copilot-cli.md:9` says 1.0.95, 1.0.112 and 1.0.117), Cline 3.0.76, DSH rc.2, Junie 26.12.2.

## Judged info, no change

- OpenCode `refuse_attach` also refuses a bare prompt word `attach` (`opencode run attach the file` exits 1). It fails closed (`bin/hivemind-incognito:169-175`).
- Junie incognito carries the extension's guidelines text next to the incognito text (no tools, harmless).
- Junie J4: a hand edit of the extension's `.mcp.json` to a literal key defeats incognito. No doc suggests it; only a caveat is added.
- Antigravity: a disabled plugin still delivered skills and SessionStart text; `--remote-agent`, `--remote-control` and `remote-control` are unverified without sign-in.
- Copilot `--connect`, `--acp` and `--host-environment` untested.
- Codex `remote-control` is a daemon, covered by the daemon refusal.
- Oh My Pi 19.7.0's worker daemon keeps the starting session's key in its environment for about 5 minutes; no cross-session effect.
- OpenCode v2 connection pooling did not mix keys.
- Cline `cline hub` held no key in the task shell.
- Claude Code's `localhost` spelling of the address is incognito by restraint (documented).
- Hermes `--resume` shared runtime attach.

## Reviews of the Hermes fix

Two opus security reviews ran on the Hermes fix, each against the Hermes v1.0.4 source and real Hermes runs.

The first reviewed an awk reader of `config.yaml` (the first draft) and found that no reader of the files can match what Hermes loads:
- When `config.yaml` fails to parse, for example with a duplicate key, Hermes loads the newest `backups/config/config.yaml.good.*` (`hermes_cli/config.py:1874-1912`). Every successful load writes such a copy, so an old ungated entry can come back.
- Hermes merges the managed scope's `config.yaml` over the user's and applies its `.env` last (`hermes_cli/config.py:1915-1928`, `hermes_cli/env_loader.py:1105-1120`), and `HERMES_CONFIG_BACKEND` can move the config elsewhere.
- Valid YAML forms the reader misread, `.env` forms it did not follow, and an other-named server that uses the Hivemind URL.

Hermes 1.0 answers the question itself: `hermes mcp list --json` prints each server's effective `enabled` (the session's own rule, `tools/mcp/models.py:245-249`) from its own loaded config. Checked live: a gated entry is off; `HIVEMIND_ENABLED=true` in `~/.hermes/.env`, the managed config or the managed `.env` turn it on; a duplicate key with an ungated backup turns it on; `${ HIVEMIND_ENABLED }` and `${env:HIVEMIND_ENABLED}` are off.

The second reviewed that version and found:
- **HIGH:** when no gateway is running, chat starts an installed gateway service (`hermes_cli/gateway_runtime.py:629-645`), whose environment was fixed when it was installed. Reproduced with a stand-in `systemctl`: every launcher check passed and the server got 5 requests with the key; without the unit, Hermes spawned its own gateway and sent 0. Fixed with `hermes gateway service-status --json`. That probe does not cover s6 (`hermes_cli/service_manager.py:85-103`), so the launcher also refuses when s6 is pid 1, checked in a pid namespace.
- **LOW:** the live-gateway check ran a second or two before `exec`; it now runs again right before it.
- **LOW:** `HERMES_TUI_GATEWAY_URL` forms the launcher's `.env` reader missed (a quoted key, a multi-line value), checked live with `hermes chat -q`; the launcher now asks `hermes config get`.
- **NIT:** stdio rows only carry the command, so URL matching now uses `http` rows only.
- No case where `mcp list --json` said off and the session connected; the parser fails closed on every malformed answer tried, and parses real output under mawk, gawk and original-awk.

The final launcher, live against Hermes v1.0.4: gated entry, `-p default` and `.env` `HIVEMIND_ENABLED=false` run; `.env` `HIVEMIND_ENABLED=true`, no `enabled` line, managed `enabled: true`, a duplicate key with an ungated backup, another server on `${HIVEMIND_MCP_URL}`, `HERMES_TUI_GATEWAY_URL` in `.env` (plain and quoted), an installed service and s6 as pid 1 are refused; a named profile gets the note.

Not covered (ADR 0209): servers that other installed Agent Plugins (`plugin.json` packages) bring, which `hermes mcp list` does not show (Hivemind's own Hermes plugin brings none); a server that reaches Hivemind through another URL or a stdio bridge; a `HIVEMIND_MCP_URL` that only the managed `.env` sets.

## Upstream changes read

- **Claude Code 2.1.348:** `UserPromptSubmit` attachments, `CLAUDE_CODE_RESTORE_CONFIG_FROM_BACKUP`, MCP regression fixes. Nothing for plugins or incognito.
- **Codex 0.178.0:** release notes not read. New CLI surface: `remote-control`, `--remote-auth-token-env`.
- **Copilot CLI 1.0.126 and 1.0.127:** nothing on plugins, MCP config or hooks. `--host-environment` is hidden from `--help`; headless server mode shares `COPILOT_HOME`. `COPILOT_PROVIDER_MODEL` no longer works for the mock, `COPILOT_MODEL` does (the `DEVELOPING.md:368-369` text is right).
- **Gemini CLI 0.74.0:** workspace `.env` can no longer override proxy and TLS variables; HTTPS for the Google credential provider. No extension or hook change.
- **OpenCode v1, v2:** unchanged since the day before.
- **KiloCode 7.9.0:** new stable; `remote`, `cloud`, `--cloud-fork`, `auto`, `roll-call`, `run -i`. No changelog in the npm tarball, so judged from `--help`.
- **Pi 1.10.0:** no new release. Its resource tools are the LOW finding.
- **Oh My Pi 19.7.0:** the worker daemon has `mcp` and `session-leases` units.
- **Cline 3.0.76:** `cline hub`, `-z`, `--hooks-dir`, `--config`, `--data-dir`, `kanban`, `connect`, `schedule`.
- **Cursor 2026.12.15-99da7c2:** the changelog page was not read. Behaviour changes found live are in the findings.
- **Junie:** no release notes. New: `--config-location`, `--resume`, `--session-id`, `--fork-session`, `--agent`, `--agent-location`, `--extensions-default-location`, `JUNIE_HOME`, `JUNIE_GUIDELINES_FILE`.
- **Antigravity 1.5.31:** `--remote-control`, `remote-control`, `--remote-agent`, `--agent`. MCP traffic now has `server/discover`, `subscriptions/listen` and `notifications/roots/list_changed` besides `tools/list`.
- **Hermes:** newest tag still v1.0.4; main is about 1300 commits ahead, with nothing on gateway, MCP or env in the subjects read.
- **DSH rc.2:** unchanged; Node 24 now tested.

## PRs

- **#701**: Hermes incognito asks Hermes which servers the session would start, whether a gateway service is installed and whether `HERMES_TUI_GATEWAY_URL` is set, and refuses on anything but clear answers; refuses under s6; checks for a live gateway again before `exec`; the setup YAML gets the `enabled:` line; named profiles get a note, by the owner's choice (ADR 0209).
- **#698**: Pi's incognito block also covers the MCP resource tools (LOW).
- **#699**: the Removing section and the setup references name what stays behind and the commands that clear it.
- **#700**: the harness doc drift above, including the Gemini trust caveat and the Cursor server and rule corrections (MEDIUM).

## Method

The rig is container-local (`/root/rig`; the scripts are kept in `/mnt/project-files/reviews/2026-12-16-harness-review-rig/`):
- a Hivemind server built from `f94cc76` (REST :8100, MCP :8288) on Postgres database `hivemind_harness`, with a 512-dim hash embedder;
- one fleet with two trust-2 agents (`team` and `client`) and an admin key;
- per worker a logging proxy in front of the MCP URL that records which key made each request, a decoy MCP endpoint named by the work folder's `.env`, and a mock model;
- every harness ran under `env -i` with a private HOME;
- a smart-HTTP Git mirror served each worker's copy of the repository and was moved from `v2.40.0` to `v2.41.0` to test the documented update path end to end.

The work was split as follows:
- Five sonnet workers: Claude Code, Copilot and Gemini; Codex, Cursor and Antigravity; OpenCode v1, v2 and KiloCode; Pi, Oh My Pi and DSH; Cline, Junie and Hermes.
- One haiku scoper for upstream changes.
- The orchestrator re-checked the HIGH and MEDIUM findings itself: the Hermes code, Gemini and Cursor reproduced live, the Pi code.
- Two opus security reviews of the Hermes fix (above), with sonnet implementers for each round.

Rig note: the logging proxy forwarded a lowercase `content-length` and then set `Content-Length` again, so clients that send it in lowercase (Codex, Copilot, Pi, other Node and undici clients) got HTTP 400 from the server and showed no tools. It was fixed during the run; the counts above are from fixed proxies.

## Limits

- Antigravity: the `/plugin` screen (no sign-in).
- Junie: the TUI and the IDEs. Cline: the editor extension.
- Cursor: signed-in mode, the `plugins/local/` clone route and the stop hook (it does not run in `-p` or local mode).
- Copilot CLI and Claude Code: the headless Stop reminder gaps (known).
- DSH: the web and Desktop servers.
- KiloCode: remote, cloud and `--cloud-fork`.
- Hermes: update with a live gateway. The installed-service route was reproduced with a stand-in `systemctl`, not a real systemd user session; launchd and s6 were read from the source (s6 detection was checked in a pid namespace).
- A mock model drove every session; no real model was involved, so the numbers are server requests and what reached the request body, not model behaviour.
