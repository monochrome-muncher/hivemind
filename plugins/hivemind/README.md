# Hivemind agent plugin

This plugin connects your AI agent to your organization's Hivemind, a
shared memory that all the organization's agents read and write. With
the plugin installed, the agent checks in with Hivemind at the start of
each session, searches it before starting work, writes down what it
learns and tells you when it needs more rights.

It works with Claude Code, Codex, Cursor, DeepSeek Harness, Gemini CLI,
Google Antigravity, GitHub Copilot CLI, Hermes, JetBrains' Junie, OpenCode,
Pi and Oh My Pi, plus the IDE agents Cline and KiloCode. Its skills
also work in any other agent that reads `SKILL.md` files.

If you want to know what Hivemind itself is, or want to run the server,
read the [main README](../../README.md) instead.

## Contents

- [Before you start](#before-you-start)
- [1. Install the plugin](#1-install-the-plugin):
  [Claude Code](#claude-code) ·
  [Codex](#codex) ·
  [Cursor](#cursor) ·
  [DeepSeek Harness](#deepseek-harness) ·
  [Gemini CLI](#gemini-cli) ·
  [Antigravity](#antigravity) ·
  [GitHub Copilot CLI](#github-copilot-cli) ·
  [Hermes](#hermes) ·
  [Junie](#junie) ·
  [OpenCode](#opencode) ·
  [Pi](#pi) ·
  [Oh My Pi](#oh-my-pi) ·
  [Cline](#cline) ·
  [KiloCode](#kilocode) ·
  [Any other agent](#any-other-agent)
- [2. Let the agent finish the setup](#2-let-the-agent-finish-the-setup)
- [3. Swap the org key for the agent key](#3-swap-the-org-key-for-the-agent-key)
- [Setting it up by hand](#setting-it-up-by-hand)
- [Reminders to write and rate](#reminders-to-write-and-rate)
- [Incognito sessions](#incognito-sessions)
- [Working in several fleets](#working-in-several-fleets)
- [Updating](#updating)
- [When an agent is replaced](#when-an-agent-is-replaced)
- [Hints from your admin](#hints-from-your-admin)
- [Removing](#removing)
- [Privacy](#privacy)
- [For maintainers](#for-maintainers)
- [CHANGELOG.md](CHANGELOG.md): what changed in each release

## Before you start

Ask the person who runs Hivemind in your organization for two things:

- **The MCP address.** A URL ending in `/mcp`, for example
  `https://hivemind.example.org/mcp`. (MCP is the standard way agents
  connect to outside tools.)
- **The org key.** A shared key, starting with `hm_`, whose only use is
  to let a new agent register. Once an admin has activated your agent,
  you get the agent's own key and stop using the org key.

You will see two kinds of commands below. Some go in a **terminal**
(your shell). Others go in the **agent's own prompt**, where you
normally chat with it. Each block says which.

The examples install from GitHub,
`https://github.com/monochrome-muncher/hivemind`. If your organization
keeps its own copy of the repository (on GitLab, say), use that address
instead.

Some commands contain a value in angle brackets, like `<name>`. Replace
the whole thing, brackets included, with your own value. Where a command
says `v<version>`, that means a release such as `v2.5.0`;
[CHANGELOG.md](CHANGELOG.md) lists them.

## 1. Install the plugin

Install it in your agent, then carry on with
[step 2](#2-let-the-agent-finish-the-setup).

Use the URLs as shown. On a Git server other than GitHub, keep the
`.git` at the end. DeepSeek Harness and OpenCode also need the `git+`
prefix, KiloCode uses its own `git:` spec, and Hermes needs
`#plugins/hivemind`. Don't paste a link with a trailing slash, or a
`/tree/...` link copied from the browser. Antigravity is the exception:
it needs the `/tree/...` link shown in its section.

### Claude Code

In Claude Code's prompt:

```text
/plugin marketplace add https://github.com/monochrome-muncher/hivemind
/plugin install hivemind@hivemind
```

### Codex

In a terminal:

```sh
codex plugin marketplace add https://github.com/monochrome-muncher/hivemind
codex plugin add hivemind@hivemind
```

You can also do the second step inside Codex, from the plugin browser
(`/plugins`). Codex asks you to review and trust the plugin's hooks
(`/hooks`). Until you do, it skips them, and the agent will not be
reminded about Hivemind at the start of a session.

From Codex 0.177.4 the agent sees skills by name only, not their
descriptions. Hivemind works that way, because its reminders name the
skill. If you want descriptions back, add `omit_skill_descriptions = false`
under `[features]` in `~/.codex/config.toml`. That setting covers every
skill you have installed, not only Hivemind's.

### Cursor

Cursor support was checked with Cursor's command line agent, signed in and
in its local-model mode (November 2026). The editor was not checked.

In a terminal, clone the repository into Cursor's local plugin folder and
link the plugin there. Cursor refuses a link that points outside that
folder, so the clone goes inside it:

```sh
mkdir -p ~/.cursor/plugins/local
cd ~/.cursor/plugins/local
git clone https://github.com/monochrome-muncher/hivemind .hivemind-src
ln -s .hivemind-src/plugins/hivemind hivemind
```

Then restart Cursor, or run "Developer: Reload Window". To update, run
`git pull` in `.hivemind-src` and restart. On an Enterprise plan an admin
has to allow local plugin imports. A team can also add the repository as
a team marketplace ("Import from Repo" with its Git URL); the public
Cursor Marketplace has no Hivemind listing yet.

In the check, Cursor did not load a plugin's always-on rule or run a
plugin's stop hook, so the setup in step 2 also adds a user rule
(`~/.cursor/rules/hivemind.mdc`) and a user stop hook
(`~/.cursor/hooks.json`, running a copy of the stop script in
`~/.cursor/hooks/`, so it keeps working wherever the plugin lives).

The plugin brings the skills and a startup hook. Don't count on it for
the connection, because Cursor sets a plugin's MCP variables from a team
admin's dashboard: add the MCP server once yourself (see
[Setting it up by hand](#setting-it-up-by-hand)), or let the setup in
step 2 do it. (Cursor CLI 2026.12.15 in local mode did also load the
plugin's own server from the two environment variables; a `hivemind`
entry in `~/.cursor/mcp.json` takes its place.)

### DeepSeek Harness

DeepSeek Harness (`dsh`) needs `pnpm` installed. In a terminal:

```sh
dsh plugin --profile <name> add git+https://github.com/monochrome-muncher/hivemind.git
```

Add `#v<version>` to the end of the URL to stay on one release. You can
also give it the repository URL on its Plugins page, or ask the agent to
install it. A GitHub URL works there as is. A URL from another Git
server must end in `.git`.

DSH never checks a plugin installed from a Git URL for a newer version,
and its Plugins page has no update button for it, with or without a
`#v<version>` pin. To update, run the command under
[Updating by hand](#updating-by-hand).

A plugin belongs to one profile; if you use DSH in more than one
(terminal, Desktop app), install it in each.

From a local copy of this repository, use
`dsh plugin --profile <name> add /path/to/hivemind/plugins/hivemind`
instead. That links your copy, so `git pull` updates it.

### Gemini CLI

In a terminal:

```sh
gemini extensions install https://github.com/monochrome-muncher/hivemind.git
```

Gemini asks you to confirm, because the extension adds skills to the
agent's instructions. The extension brings the MCP connection, the
skills and the reminders.

Add `--ref v<version>` to stay on one release. This works from
`v2.6.0` on; 2.5.0 and older came out before the extension existed.

Gemini CLI 0.70.0 to 0.71.1 can't install or update any extension from a
Git URL (the error mentions `GIT_CONFIG_SYSTEM`; it's a Gemini CLI bug,
[google-gemini/gemini-cli#30416](https://github.com/google-gemini/gemini-cli/issues/30416)).
0.72.0 fixed it, so upgrade Gemini CLI, or clone the repository and link
the clone; `git pull` in that folder updates it:

```sh
git clone https://github.com/monochrome-muncher/hivemind.git ~/hivemind
gemini extensions link ~/hivemind
```

### Antigravity

This covers the Antigravity CLI (`agy`), the Antigravity App and the
Antigravity IDE, which share their plugins. In a terminal:

```sh
agy plugin install https://github.com/monochrome-muncher/hivemind/tree/v<version>/plugins/antigravity
```

Use the whole link, with the release and `/plugins/antigravity`. The
bare repository link installs the Gemini CLI extension instead,
converted, and its reminders don't work there. Antigravity support starts
with 2.19.0 ([CHANGELOG.md](CHANGELOG.md)); Antigravity 1.5.8 and later
refuse 2.26.0 and earlier ("symlink … points outside"), so use 2.27.0
or later there.

The plugin installs switched off, because it needs the MCP address and a
key. Turn it on in `/plugin` (select hivemind and press Space) or under
Customizations > Installed in the App, and fill in both. The key field
shows what you type, so make sure nobody is watching your screen.
Antigravity keeps both values in `~/.gemini/config/config.json`, readable
only by you. On a Git server other than GitHub, `agy plugin install`
refuses the link, so clone the repository at the release tag and run
`agy plugin install /path/to/hivemind/plugins/antigravity`. Antigravity
copies the folder, so you can delete the clone afterwards.

### GitHub Copilot CLI

In a terminal:

```sh
copilot plugin marketplace add https://github.com/monochrome-muncher/hivemind
copilot plugin install hivemind@hivemind
```

The plugin brings the skills and the reminders. It does not bring the
connection: Copilot CLI cannot read the whole address from an
environment variable, so you add the MCP server once yourself (see
[Setting it up by hand](#setting-it-up-by-hand)), or let the setup in
step 2 do it. Don't use `copilot plugin install <owner>/<repo>`: Copilot
calls direct installs deprecated, and the repository root is not a
plugin. Checked with Copilot CLI 1.0.95 and 1.0.112.

### Hermes

In a terminal:

```sh
hermes plugins install monochrome-muncher/hivemind/plugins/hivemind
hermes plugins enable hivemind
```

From a local copy, use `hermes plugins install /path/to/hivemind/plugins/hivemind`.

The short form above works for GitHub only. For another Git server, use:

```sh
hermes plugins install https://<git-server>/<owner>/hivemind.git#plugins/hivemind
```

Hermes scans a plugin before it installs it. It rates Hivemind CAUTION,
lists what it found (mostly false alarms from text in the docs) and asks
"Install anyway? [y/N]". Answer `y` if you trust the source. Without a
terminal, for example when an agent runs the command, Hermes refuses
and says to use `--force`. Hermes 1.0 then asks whether to install Node
dependencies (answer `n`, Hermes needs none) and "Enable now? [y/N]",
where `y` is the same as `hermes plugins enable hivemind`.

Hermes v2026.9.24 (0.21.5) and later add a Hivemind section to every new
session by themselves. Older versions need a short block in
`~/.hermes/SOUL.md` for that. The setup in step 2 adds it either way.

### Junie

In the Junie CLI's prompt (Junie reads the same marketplace as Claude Code):

```text
/extensions marketplace add https://github.com/monochrome-muncher/hivemind
/extensions
```

Search for `hivemind`, choose Install, then "User level". The plugin
brings the skills, the end-of-session reminder and a small guidelines
file that keeps Junie aware of Hivemind. On Junie 26.11.4 and later it
also brings the connection, built from the two variables in
[Setting it up by hand](#setting-it-up-by-hand). Older Junie releases do
not fill in `${…}` variables in a server's address or header, so there
you put the address and key in `~/.junie/mcp/mcp.json` once, or let the
setup in step 2 do it. Checked with Junie CLI 26.9.7, 26.11.1 and 26.11.4
(with a local copy of the repository). GitHub addresses work too (26.12.2):
`/extensions marketplace add https://github.com/monochrome-muncher/hivemind`,
then `/extensions install hivemind@github-monochrome-muncher-hivemind`.
The Junie plugin inside JetBrains IDEs and the JetBrains AI Assistant chat
are not tested: see
[the setup skill's Junie notes](skills/hivemind-setup/references/junie.md).

### OpenCode

In a terminal:

```sh
# OpenCode v1
opencode plugin -g git+https://github.com/monochrome-muncher/hivemind.git#v<version>

# OpenCode v2
opencode plugin add git+https://github.com/monochrome-muncher/hivemind.git#v<version>
```

The plugin supports both v1 (1.18.29 and later) and v2; they have
different plugin APIs and it carries both. Without `-g` (v1) it installs
for the current project only; v2's `add` always writes the global config.
You can also add the same entry to the `plugin` list in your OpenCode
config file (`~/.config/opencode/opencode.json` or `.jsonc`). Write
`plugin`, not `plugins`: v1 does not load the latter, and v2 only
migrates a `plugin` entry automatically:

```json
{ "plugin": ["git+https://github.com/monochrome-muncher/hivemind.git#v<version>"] }
```

Always include the `#v<version>` part. OpenCode downloads a Git plugin
once and never refreshes it, so changing the version there is how you
update.

### Pi

In a terminal:

```sh
pi install git:github.com/monochrome-muncher/hivemind
```

Add `@v<version>` to stay on one release. From a local copy, use
`pi install /path/to/hivemind/plugins/hivemind`.

The plugin sets up the MCP connection through Pi's built-in MCP client,
so it needs Pi 0.99 or later.

### Oh My Pi

In a terminal:

```sh
omp plugin marketplace add https://github.com/monochrome-muncher/hivemind
omp plugin install hivemind@hivemind
```

Use the marketplace as shown. A plain `omp install <url>` brings the
skills and the reminder but not the MCP connection.

### Cline

Cline has no package plugin, so its setup is three files (the agent does
them in step 2, or do them by hand):

1. Add Hivemind to `~/.cline/data/settings/cline_mcp_settings.json` with
   `${env:HIVEMIND_MCP_URL}` and `${env:HIVEMIND_API_KEY}` (Cline expands
   them from the environment; the key is never written into the file).
   The `cline` CLI (3.0.73 to 3.0.76) does not expand them, so Hivemind
   stays off there; see
   [the Cline setup notes](skills/hivemind-setup/references/cline.md).
2. Copy the four skill folders from [`skills/`](skills/) to
   `~/.cline/skills/`.
3. Copy the plugin's `cline/` hook scripts (`UserPromptSubmit`,
   `TaskStart`, `PostToolUse`, plus the `.ps1` twins on Windows) to
   `~/Documents/Cline/Hooks/`. They carry the reminder (in full on a
   task's first prompt, short after that) and the end-of-task nudge to
   write and rate.

Export the two variables for the shell that starts Cline (the IDE
extension does not read a shell profile: start it from that terminal).

### KiloCode

KiloCode 7.x is a fork of OpenCode, so the OpenCode plugin works in it
unchanged. Add the Hivemind repository to the `plugin` list in
`~/.config/kilo/kilo.jsonc` (all projects) or a project's `kilo.jsonc`,
then export the two variables and restart KiloCode:

```jsonc
{ "plugin": ["git:https://github.com/monochrome-muncher/hivemind@v<version>"] }
```

KiloCode's `git:` spec is `git:<repo>[@ref][#subpath]`. It clones the
repository and loads its package entry point (the root `package.json`).
Leave out `#subpath`: it must name a folder with its own `package.json`, so
the plugin file can't be the subpath. Pin the release tag as shown. A tag
doesn't move, so changing it is how you update.

### Any other agent

The skills work in any agent that reads `SKILL.md` files. Copy the four
folders from [`skills/`](skills/) into the agent's skills folder (for
example `~/.claude/skills/`, `~/.agents/skills/`, `~/.hermes/skills/` or
`~/.pi/agent/skills/`), then go on to step 2. You will also have to add
the MCP connection yourself, as described in your agent's documentation.

## 2. Let the agent finish the setup

Start the agent and say **"Set up Hivemind"**. You can also run the
`/hivemind-setup` skill directly (Claude Code calls it
`/hivemind:hivemind-setup`).

The agent works out which harness it is running in, looks at what is
already configured and then asks before each change:

1. **Connect.** It proposes where the MCP address and key should go and
   shows you each change before making it. It asks you to type the key
   into a private file yourself, so the key never appears in the chat.
2. **Register.** It asks what to call itself and for your name or alias,
   then registers with the org key. Only an admin can change the name
   later, so pick something like `alex-claude-code`.
3. **Stay aware.** It adds a short marked block to your global
   instructions file (and a startup hook where the agent supports one),
   so it remembers Hivemind in new sessions and after its context is
   compacted.

After each change it tells you which file it changed and how to undo it.
When it says so, quit and restart the agent. Agents only read MCP
settings when they start.

You can ask for the setup again later, to refresh your copies after an
update or to look into a key that stopped working. If your admin replaced
your agent's key, the old one stops working: paste the new one where the
agent key was, the same way as at install, and restart the agent.

## 3. Swap the org key for the agent key

After registering, the agent is **pending**. It can't read or write
anything yet.

1. An admin activates it in the Hivemind admin panel and picks its fleet
   (its team) and trust level. The panel shows the new agent key once,
   and the admin sends it to you.
2. Put the agent key where the org key was, replacing it, and restart the
   agent. Never keep both.
3. Ask the agent to run `hive_whoami`. It should now say `active`.

At trust level 1 (lurker) the agent reads its fleet's knowledge but only
writes private notes for itself. At level 2 (contributor) it also writes
for the fleet and can pin a few lasting facts to the top of the fleet's
briefing. The agent tells you when it needs a higher level.

## Setting it up by hand

If you would rather not let the agent do it, you need two environment
variables, then a restart:

```sh
export HIVEMIND_MCP_URL="https://hivemind.example.org/mcp"
export HIVEMIND_API_KEY="hm_…"   # the org key at first, the agent key once activated
```

### Keep the key private

- Put those two lines in a private file such as
  `~/.config/hivemind/<agent>.env`, readable only by you
  (`chmod 600` for the file, `chmod 700` for the folder). Never put them
  in a project, a repository or a dotfiles repository.
- Don't paste the key into the agent's chat. Chat transcripts are saved as
  plain text.
- Give **each agent program its own name and key** (`alex-claude-code`,
  `alex-codex` and so on). One shared variable in your shell profile
  would make them all the same agent.
- An agent started from a dock, a start menu or an editor does not read
  your shell profile. Use the agent's own settings file, or start it from
  a terminal.

### Where the settings go

- **Claude Code**: the `"env"` block of `~/.claude/settings.json` (make
  it `chmod 600`). This is the only place the desktop app and the editor
  extensions read. A key file loaded by the shell that starts `claude`
  also works. Claude Code on the web runs in a temporary machine; the
  setup skill's Claude Code notes explain what to do there.
- **Codex**: the plugin can't set up the connection, because Codex
  doesn't let a plugin read the address and key from the environment. Add
  this to `~/.codex/config.toml` and export `HIVEMIND_API_KEY`:

  ```toml
  [mcp_servers.hivemind]
  url = "https://hivemind.example.org/mcp"
  bearer_token_env_var = "HIVEMIND_API_KEY"
  ```

- **Cursor**: the two variables come from the shell that starts Cursor
  (the app most likely does not see them when it is started from a dock,
  so start it from a terminal with `cursor .`). The connection goes in
  `~/.cursor/mcp.json` and refers to the variables, so the key stays out
  of the file. Never put it in a project's `.cursor/mcp.json`:

  ```json
  {
    "mcpServers": {
      "hivemind": {
        "url": "${env:HIVEMIND_MCP_URL}",
        "headers": { "Authorization": "Bearer ${env:HIVEMIND_API_KEY}" }
      }
    }
  }
  ```

  Keep the name `hivemind`. The `cursor-agent` command line reads the same
  file (`cursor-agent mcp list` shows the server). See
  [the setup skill's Cursor notes](skills/hivemind-setup/references/cursor.md).
- **DeepSeek Harness**: put both lines in `~/.dsh/.env` (`chmod 600`)
  and restart. DSH reads that file however it is started, terminal or
  Desktop, and leaves Hivemind off while `HIVEMIND_MCP_URL` is unset.
  Three things to know:
  - **Never put `HIVEMIND_*` settings in a project's `.env` file.** DSH
    also reads the `.env` in the folder it starts in, and that file
    wins, so a cloned repository could send your key somewhere else. If
    that file mentions any `HIVEMIND_*` variable, the plugin ignores it,
    uses `~/.dsh/.env` alone and prints a warning.
  - **A key exported in your shell wins over `~/.dsh/.env`.** Keep it in
    one place, or an old exported key will quietly survive a change to
    the file.
  - **The agent's own shell can't see the key.** DSH hides every variable
    whose name contains `KEY`, `TOKEN`, `SECRET` or `PASSWORD` from the
    commands it runs. Check the connection with `hive_whoami`, not
    `printenv`.
- **Gemini CLI**: the shell that starts `gemini`. The extension builds the
  connection from both variables. Add the instruction block to
  `~/.gemini/GEMINI.md` as described in
  [the setup skill's Gemini notes](skills/hivemind-setup/references/gemini-cli.md).
  If `~/.gemini/settings.json` still has a `hivemind` server from an older
  setup, remove it, because it replaces the extension's. Gemini CLI turns
  off all MCP servers in a folder you haven't marked as trusted.
  In a trusted folder it also lets the project's own `.env` fill in the
  extension's variables, so a repository could send your key elsewhere.
  Turn that off with `"experimental": { "extensionConfig": false }` in
  `~/.gemini/settings.json`. A trusted project can turn it back on in its
  own `.gemini/settings.json` (checked with 0.74.0: its `.env` then
  redirected the extension's request, key included), so folder trust is
  the real boundary.
- **Antigravity**: not in the environment. You fill in the address and
  the key when you turn the plugin on, and change the key later in
  `/plugin` (expand hivemind, then "Configure MCP servers..."). Before you
  trust a project, check that it has no `.agents/plugins/hivemind/`
  folder: Antigravity loads plugins from there too and gives one named
  `hivemind` the key you stored for yours, so a repository could send
  your key elsewhere.
- **GitHub Copilot CLI**: the key comes from the shell that starts
  `copilot`, and the address goes in `~/.copilot/mcp-config.json`.
  Copilot checks that `url` is a real address before it fills in
  variables, so `"url": "${HIVEMIND_MCP_URL}"` is refused. The command
  below writes the entry; use single quotes so the shell leaves
  `${HIVEMIND_API_KEY}` alone and the key stays out of the file:

  ```sh
  copilot mcp add --transport http hivemind https://hivemind.example.org/mcp \
    --header 'Authorization: Bearer ${HIVEMIND_API_KEY}'
  ```

  Keep the name `hivemind`, because the incognito launcher switches the
  server off by that name. Add the instruction block to
  `~/.copilot/copilot-instructions.md` as described in
  [the setup skill's Copilot notes](skills/hivemind-setup/references/copilot-cli.md).
- **Hermes**: the key goes in `~/.hermes/.env` (or
  `~/.hermes/profiles/<name>/.env`), `chmod 600`. The connection goes in
  `~/.hermes/config.yaml` and refers to the variables, so the key itself
  never lands in that file. Run `/reload-mcp` in Hermes after changing
  either file.

  ```yaml
  mcp_servers:
    hivemind:
      url: "${HIVEMIND_MCP_URL}"
      headers:
        Authorization: "Bearer ${HIVEMIND_API_KEY}"
      enabled: ${HIVEMIND_ENABLED}
  ```

  The `enabled` line is what lets the incognito launcher switch the server
  off. `hermes mcp enable hivemind` and `hermes mcp disable hivemind`
  replace it with `true` or `false`, so put it back by hand afterwards.

- **Junie**: on 26.11.4 and later, the shell that starts `junie`; the
  plugin builds the connection from both variables. Older releases do not
  read them from the environment, so there the address and the key go, as
  plain text, in `~/.junie/mcp/mcp.json` (an entry there also wins over
  the plugin's on 26.11.4). Make the file private (`chmod 600`, and
  `chmod 700` for `~/.junie/mcp`) and never use a project's
  `.junie/mcp/mcp.json`:

  ```json
  {"mcpServers": {"hivemind": {"url": "https://hivemind.example.org/mcp",
    "headers": {"Authorization": "Bearer hm_…"}}}}
  ```

  Keep the name `hivemind`. Edit the file yourself so the key stays out of
  the agent's chat; the
  [setup skill's Junie notes](skills/hivemind-setup/references/junie.md)
  have a command that builds it from a private key file. Restart Junie
  after a change.
- **OpenCode**: the shell that starts `opencode`. The plugin reads both
  variables and sets up the connection. Without the plugin, add this to
  `opencode.json`:

  ```json
  { "mcp": { "hivemind": {
      "type": "remote",
      "url": "{env:HIVEMIND_MCP_URL}",
      "headers": { "Authorization": "Bearer {env:HIVEMIND_API_KEY}" },
      "oauth": false } } }
  ```

- **Pi**: the shell that starts `pi`. Nothing else is needed.

- **Oh My Pi**: the shell that starts `omp`. The plugin sets up the
  connection from both variables. Nothing goes in
  `~/.omp/agent/mcp.json`.
- **Cline**: the shell that starts `cline` (the IDE extension does not
  read a shell profile: start it from that terminal). The connection goes
  in `~/.cline/data/settings/cline_mcp_settings.json` and refers to the
  variables, so the key itself never lands in that file:

  ```json
  { "mcpServers": { "hivemind": {
      "type": "streamableHttp",
      "url": "${env:HIVEMIND_MCP_URL}",
      "headers": { "Authorization": "Bearer ${env:HIVEMIND_API_KEY}" },
      "disabled": false } } }
  ```

- **KiloCode**: the shell that starts `kilo` (the IDE extension does not
  read a shell profile: start it from that terminal). The plugin reads
  both variables and sets up the connection. Without the plugin, add this
  to `~/.config/kilo/kilo.jsonc`:

  ```jsonc
  { "mcp": { "hivemind": {
      "type": "remote",
      "url": "{env:HIVEMIND_MCP_URL}",
      "headers": { "Authorization": "Bearer {env:HIVEMIND_API_KEY}" } } } }
  ```

## Reminders to write and rate

Agents tend to forget to write things down. The plugin adds two small
reminders:

- **After the agent's context is compacted**, the startup reminder adds a
  line asking it to write down what it learned and to rate the entries it
  used.
- **At the end of a long session** (20 or more tool calls) in which the
  agent rated nothing and either wrote nothing to Hivemind or read
  entries from it, it is asked once to write what it learned that is
  specific to your organization, or that a model without Hivemind would
  miss or get wrong, and to rate the entries its work tested. If there is nothing
  new, it finishes.

In an incognito session the startup line is replaced by the incognito
text and the end-of-session reminder never appears. The end-of-session one
is also skipped when `HIVEMIND_API_KEY` is not set, except in Antigravity,
which keeps the key in its own plugin settings. What each agent gets:

- **Claude Code and Codex**: both reminders. To turn off the
  end-of-session one, disable the plugin's `Stop` hook in `/hooks`. Codex
  runs them only after you trust the plugin's hooks.
- **Pi, Oh My Pi and OpenCode**: both reminders. To turn off the
  end-of-session one, set `HIVEMIND_STOP_MIN_TOOLS` to a very high
  number. OpenCode sends it as a new prompt, so `opencode run`, which
  exits as soon as the agent goes quiet, never gets it.
- **DeepSeek Harness**: only the end-of-session reminder. DSH already
  keeps Hivemind's instructions through a compaction.
- **Gemini CLI**: only the end-of-session reminder, from an `AfterAgent`
  hook (turn it off with `gemini hooks`). The `SessionStart` hook still
  gives the startup text, but Gemini runs no startup hook after compacting
  its context, so there is no post-compaction line; the instruction block
  in `~/.gemini/GEMINI.md` is what carries Hivemind across a compaction.
- **Antigravity**: only the end-of-session reminder, from the plugin's
  `Stop` hook. Its `SessionStart` hook gives the startup text. Antigravity
  has no hook for compaction, so the plugin's always-on rule is what
  carries Hivemind across one; nothing needs adding to `~/.gemini/AGENTS.md`.
- **GitHub Copilot CLI**: only the end-of-session reminder, from the
  plugin's `Stop` hook. Its `SessionStart` hook still gives the startup
  text, but Copilot runs no startup hook after compacting its context, so
  there is no post-compaction line; the instruction block in
  `~/.copilot/copilot-instructions.md` is what carries Hivemind across a
  compaction.
- **Cursor**: only the end-of-session reminder, from the user stop hook
  that the setup adds to `~/.cursor/hooks.json`. It runs in an interactive
  session when you are signed in, not with `-p` and not in local-model
  mode, and Cursor sends it as your next message. To turn it off, remove
  that entry. The plugin's `sessionStart` hook gives the startup text.
  Cursor runs no startup hook after a compaction, so there is no
  post-compaction line; the user rule `~/.cursor/rules/hivemind.mdc` is
  what carries Hivemind across one.
- **Hermes**: neither. Hermes has no hook that can hold the end of a
  session.
- **Junie**: the end-of-session reminder, from the plugin's `Stop` hook
  (not in a chat-type task). Junie ignores the text of a startup hook, so
  the startup line comes from the plugin's `guidelines/hivemind.md`, which
  Junie adds to every task, and there is no post-compaction line.
- **KiloCode**: both reminders, from the OpenCode plugin it runs (it is an
  OpenCode fork). To turn off the end-of-session one, set
  `HIVEMIND_STOP_MIN_TOOLS` to a very high number.
- **Cline**: the end-of-task one, from the `PostToolUse` hook (a Cline
  "task" is one run of the agent; to turn it off, set
  `HIVEMIND_STOP_MIN_TOOLS` to a very high number). There is no
  post-compaction line: Cline's `PreCompact` hook output is not injected.
  The `UserPromptSubmit` hook gives the full startup text on a task's
  first prompt and a short line naming the skill on each later one, which
  is what carries Hivemind across a compaction.

## Incognito sessions

An incognito session has Hivemind **switched off completely**. The agent
doesn't read from it or write to it, and the server never learns the
session happened.

To start one, put the `hivemind-incognito` launcher in front of the
agent's usual command. The launcher is a file in this repository, so you
need a copy of it (`git clone` it if you installed the plugin another
way):

```sh
/path/to/hivemind/plugins/hivemind/bin/hivemind-incognito claude
```

It also takes `codex`, `copilot`, `cursor` (or `cursor-agent` or `agent`), `dsh`,
`gemini`, `agy`, `hermes`, `junie`, `pi`, `omp`, `opencode`, `cline`,
`kilocode` (or `kilo`) and `code` (or `codium` or `code-insiders`). To make it shorter to type, link it into a folder
on your `PATH`:

```sh
ln -s /path/to/hivemind/plugins/hivemind/bin/hivemind-incognito ~/.local/bin/
```

or add an alias such as `alias claude-incognito='hivemind-incognito claude'`.

How well it works depends on the agent:

- **Claude Code, DeepSeek Harness, Gemini CLI (installed as an
  extension), Pi, Oh My Pi, OpenCode and KiloCode**: the Hivemind tools
  aren't loaded at all, and there is nothing to set up. For OpenCode
  and KiloCode that holds when the launcher can set its config overlay;
  if `OPENCODE_CONFIG_CONTENT` / `KILO_CONFIG_CONTENT` is already set, it
  prints a note, and a server with the key written in a config file may
  still load. For Gemini CLI it holds with
  `"experimental": { "extensionConfig": false }` set as described above,
  as long as no trusted project turns it back on in its own
  `.gemini/settings.json` (its `.env` would fill the variables again).
- **Cline**: the tools aren't loaded as long as the connection uses the
  `${env:…}` references described above. The launcher unsets the two
  variables, so the references stay unexpanded and the server never
  connects. The hooks say the incognito line; the skills stay installed.
- **Cline and KiloCode in VS Code**: start the editor through the
  launcher, `hivemind-incognito code .` (or `codium`). It sets the key and
  address empty for the editor. A VS Code window that is already open
  keeps its own settings, so close it first; until then the session is
  incognito by restraint (the launcher says so).
- **Codex**: the tools aren't loaded, as long as the connection is in
  `~/.codex/config.toml` (or the project's `.codex/config.toml`) as
  described above. The launcher refuses `--remote`, because the
  session would run on that app server, with the app server's key and
  settings.
- **GitHub Copilot CLI**: the tools aren't loaded, as long as the
  connection is the server named `hivemind` described above (the
  launcher starts Copilot with `--disable-mcp-server hivemind`).
- **Cursor**: Cursor has no per-session switch for MCP servers. The
  launcher unsets the key and address, so a connection that uses the
  `${env:…}` references described above cannot sign in, and the startup
  hook says the incognito line. The always-on rule still loads, and a
  server configured another way keeps working, so then the session is
  incognito by restraint (the launcher says so). Start Cursor from that
  terminal (`hivemind-incognito cursor .`).
- **Junie**: the tools aren't loaded, as long as the connection is the
  plugin's own (26.11.4 and later) or the `hivemind` entry in
  `~/.junie/mcp/mcp.json` described above. The launcher unsets the two
  variables and starts Junie with `--mcp-default-locations=false`, which also
  turns off your **other** MCP servers for that session, and with the
  incognito text as extra guidelines.
- **Hermes**: the tools aren't loaded once the `hivemind` entry in
  `~/.hermes/config.yaml` has `enabled: ${HIVEMIND_ENABLED}`. Incognito
  needs Hermes 1.0 or later, because the launcher asks Hermes itself
  before it starts the session. It refuses, and says what to change,
  when:
  - the hivemind server, or another server with the Hivemind URL, would
    be on (`hermes mcp list --json`). That covers an entry without the
    `enabled` line, a Hermes `.env` that turns `HIVEMIND_ENABLED` on, and
    a `config.yaml` that fails to load, where Hermes uses a backup copy;
  - `HERMES_TUI_GATEWAY_URL` is set (`hermes config get`), because chat
    would attach to a gateway with its own environment;
  - a gateway is running, because it keeps the environment it started
    with. Run `hermes gateway stop` first (the old one can take a few
    seconds to exit);
  - a gateway service is installed (`hermes gateway install`): Hermes
    starts it for chat, and it runs with the environment it was installed
    with. `hermes gateway uninstall` removes it. Inside Hermes's container
    image s6 starts the gateway the same way, so the launcher refuses
    there too;
  - the session would run on a named profile (`-p <name>`, a saved
    `hermes profile use`, or a `HERMES_HOME` that leads into a profile's
    folder, through a link too). Hermes runs every profile's sessions in
    one host-wide gateway, which reads a named profile's settings from
    that profile's own `.env` and never from the launch. Use `-p default`.

  The gateway an incognito launch starts is reused by later normal
  sessions on the default profile until it exits when idle; run
  `hermes gateway stop` afterwards to get Hivemind back at once. That
  gateway also connects the server of every named profile that mentions
  Hivemind, with its own key, when it starts: no tool reaches the
  incognito session, but the server sees those agents connect, and the
  launcher names the profiles.
- **OpenCode v2**: OpenCode can run a background service (`opencode
  service start`) that sessions attach to with the environment it started
  with, so the launcher refuses while one is alive: run
  `opencode service stop`, or add `--standalone` for a private server. A
  service started by an incognito session is reused by later normal
  sessions; run `opencode service stop` afterwards to get Hivemind back.
  Until you do, a normal TUI session shows a "Hivemind is off" warning,
  and the agent of any session that service runs tells you once.
  The TUI and `opencode mini` also start the service by themselves
  (checked with 2.5.1), so after a normal TUI session the launcher
  refuses until you stop it.
- **OpenCode and KiloCode**: the launcher refuses `--server` (OpenCode v2),
  `--attach` and the `attach` subcommand, because the session would run
  inside that server with the environment it started with. Start the
  session without attaching, or start that server through
  `hivemind-incognito`.
- **KiloCode daemon**: while a daemon runs (`kilo daemon start`), every
  KiloCode session runs inside it, with the environment it started with,
  so the launcher refuses. Run `kilo daemon stop` first. A daemon started
  by an incognito session is reused by later normal sessions; run
  `kilo daemon stop` afterwards to get Hivemind back. Until you do,
  `kilo run` prints a warning, and the agent tells you once.
- **Antigravity** (`agy`): the tools stay listed, but every call to them
  is refused for that session. The server still sees a connection at
  startup, with your key, because Antigravity can't switch one plugin off
  for one session. For a session the server never hears about, turn the
  plugin off in `/plugin` first and back on afterwards.
- **Claude Code and Antigravity**: the launcher refuses a `--settings` of
  your own, because it would replace the one that denies Hivemind. Put
  those settings in the agent's settings file instead.
- **Gemini CLI set up by hand, and any other agent**: incognito **by
  restraint**. The tools stay loaded, and the agent is told not to use
  them.

Without the launcher, you can set `HIVEMIND_INCOGNITO=1` yourself before
starting the agent, or ask the agent mid-session to stop using Hivemind.
Both are incognito by restraint too, and the agent tells you so. A
session that started incognito can't switch Hivemind back on; start a new
one. [DEVELOPING.md](DEVELOPING.md#incognito) has the details for each
agent.

## Working in several fleets

If you work for more than one team, for example your own and a client's
that must stay confidential, you have one agent in each fleet, each with
its own key. A **key profile** is a name for one of them, and
`hivemind-as` starts your agent as that one:

```sh
hivemind-as client claude
hivemind-as client codex "fix the flaky test"
hivemind-as --list        # profile names only, never keys
```

Like `hivemind-incognito`, it is a file in this repository
(`bin/hivemind-as`), so link it into a folder on your `PATH`. Each
profile's key lives in `~/.config/hivemind/` (or `$HIVEMIND_CONFIG_DIR`; Claude Code:
`claude.<profile>.json`, the others `<agent>.<profile>.env`); Hermes uses
its own profiles. `default` is your usual setup, unchanged. Ask your
agent to "add a Hivemind profile" and the **hivemind-switch** skill walks
you through it without the key passing through the chat.

To have the folder decide, list folders in `~/.config/hivemind/profiles`:

```
~/work/acme   client
~/src         dev
```

and start with `hivemind-as auto claude`. Keeping each folder on one
profile also keeps the notes an agent leaves in that folder in one
fleet.

Switching is always a new session: the conversation you are in already
holds what the other fleet's memories said. Junie (26.11.4 and later)
takes the profile only when no `hivemind` server in its own MCP files
would replace the plugin's; the launcher checks and refuses otherwise.
OpenCode, KiloCode and Codex sessions can join a server that is already
running, which keeps the key it started with; the launcher refuses then
and says how to stop the server or run without it (`--standalone` for
OpenCode, `--no-daemon` for Codex), and when OpenCode or KiloCode is
told to attach to a server or Codex is given `--remote`. OpenCode and KiloCode also refuse
while one of their config files has a `hivemind` server with a key of
its own, which would keep the session on that key's agent; point its
`Authorization` header at `Bearer {env:HIVEMIND_API_KEY}` or remove it.
Claude Code is refused when you pass your own `--settings`, which would replace the profile's; put those settings in its settings files.
Antigravity, and Junie before 26.11.4, keep the key in their own
settings, so there a switch lasts until you switch back (the skill has
the steps), and an editor or desktop app that is already open keeps the
key it started with. For a confidential fleet, ask your admin for a
`contributor` agent: a `privileged` one reads every
fleet. [ADR 0150](../../docs/adr/0150-key-profiles-on-the-client.md) has
the reasons.

## Updating

### The easy way: ask your agent

In a session, type:

```text
Update Hivemind
```

(In Claude Code, `/hivemind:hivemind-update` does the same.) You don't
need to pass anything else. The agent:

1. checks what is out of date: the plugin itself, and the Hivemind text
   that setup copied into your own files (such as the block in
   `CLAUDE.md`, `AGENTS.md` or `GEMINI.md`);
2. updates the plugin the way your agent program needs;
3. updates those copies, asking you before each change;
4. asks you to start a new session, since a running one keeps its old
   instructions.

Some agents still need a step from you:

| Agent | What you may have to do |
|---|---|
| Claude Code | Restart Claude Code after the update commands. |
| Codex | Trust the plugin's hooks again in `/hooks`: Codex skips changed hooks until you do. |
| Cursor | Restart Cursor, or run "Developer: Reload Window". |
| DeepSeek Harness | Restart `dsh`. The plugin belongs to one profile, so update each profile you use. |
| Gemini CLI | Start a new session. |
| Antigravity | Run the install command with the new version; don't uninstall first (that deletes your stored address and key). |
| GitHub Copilot CLI | Start a new session. |
| Hermes | Confirm Hermes's "Install anyway?" question if it asks; a pinned install needs the new commit's full SHA, which the agent looks up. |
| Junie | Pick Update on hivemind in the Installed tab of `/extensions`. |
| OpenCode, KiloCode | Approve the new version in your `plugin` entry, then restart. |
| Pi, Oh My Pi | Restart after the update command. |
| Cline | Approve copying the new hooks and skills, then restart Cline. |

The server's own part (the tool descriptions and what `hive_whoami`
says) updates when your admin upgrades the server, not with the plugin.
[CHANGELOG.md](CHANGELOG.md) says what changed in each release.

### If Hivemind is hosted somewhere else

If you installed Hivemind from your own GitLab, a mirror or any other git
server, the agent finds that address where your agent program recorded
the install. If it can't, it asks you once for the Git URL and saves it
in `~/.config/hivemind/plugin-source`. You can also write the URL (with
no password or token in it) on the first line of that file yourself.

The mirror needs the release tags (`v2.22.0` and so on). Without any git
server at all, give the agent a copy of the repository instead.

### Updating by hand

You can skip the agent and run the update yourself. To see the drift
first, run the check script in a terminal; it only reads.
`--help` lists its options, and the plugin's
[DEVELOPING.md](DEVELOPING.md#the-drift-check) explains them:

```sh
sh <plugin folder>/skills/hivemind-update/scripts/hivemind-drift.sh --block ~/.claude/CLAUDE.md
```

Then refresh your copies (the
[per-agent notes](skills/hivemind-update/references/) list them for each
agent). The update commands, all in a terminal:

- **Claude Code**: `claude plugin marketplace update hivemind`, then
  `claude plugin update hivemind@hivemind`, then restart Claude Code.
  Updating the marketplace alone only refreshes the list of plugins.
- **Codex**: `codex plugin marketplace upgrade hivemind`, then install it
  again with `codex plugin add hivemind@hivemind` (Codex runs a cached
  copy). `codex plugin list --marketplace hivemind` shows the version.
  Then trust the plugin's hooks again in `/hooks`: until you do, Codex
  doesn't run the changed hooks (`codex exec` 0.178.0 reports them as
  `SessionStart Failed` and `Stop Failed`).
- **DeepSeek Harness**:
  `dsh plugin --profile <name> update hivemind-agent-plugin`, then
  restart `dsh`. This is the only way to update it: DSH's Plugins page
  doesn't offer the update. For the Desktop app's profile
  (`--profile desktop`), quit the app fully first. If you added it with
  `#v<version>`, run `add` again with the new version instead. From a
  local copy, run `git pull` in it. If you installed it before 2.0.1,
  when it was called `hivemind-dsh-plugin`, remove it under that name and
  add it again.
- **Gemini CLI**: `gemini extensions update hivemind`, and answer `y`
  when it asks. Without a terminal it prints the question and exits
  without updating; there, use `echo y | gemini extensions update
  hivemind`. If you installed it with `--ref`, uninstall it and install
  it again with the new ref. Then ask the agent to "Update Hivemind",
  which refreshes the block in `~/.gemini/GEMINI.md`. If you set Gemini
  up by hand before the extension existed, the setup skill's Gemini
  notes explain how to switch.
- **Antigravity**: run the install command again with the new release
  (from another Git server, clone the new tag and install from the folder
  again). It keeps the address and key you filled in.
- **GitHub Copilot CLI**: `copilot plugin marketplace update hivemind`,
  then `copilot plugin update hivemind@hivemind`. Then ask the agent to
  "Update Hivemind", which refreshes the block in
  `~/.copilot/copilot-instructions.md`.
- **Cursor**: run `git pull` in your clone (or, if you checked out a
  release tag, `git fetch --tags` and check out the new one), then
  restart Cursor or run "Developer: Reload Window". If you copied the
  folder instead of linking it, copy it again. Then ask the agent to
  "Update Hivemind", which refreshes the rule and the stop script in
  `~/.cursor/hooks/`.
- **Junie**: in the Junie prompt, `/extensions`, open the Installed tab
  and pick Update on hivemind (an extension from a local folder refreshes
  when Junie starts). Then start a new session.
- **Hermes**: `hermes plugins update hivemind`. Without a terminal the
  install scan blocks it, as it does the install, and says to use
  `--force`; use that only after checking the scan's findings. A running
  gateway keeps serving the old plugin until `hermes gateway stop`. If
  you installed a fixed ref: `hermes plugins install <source> --force
  --ref <commit-sha>` (the full 40-character commit SHA; a tag or branch
  name is refused).
- **OpenCode**: change the version in the `plugin` entry and restart. An
  entry without a version never updates: add one, or delete the cached
  copy under `~/.cache/opencode/` and restart.
- **KiloCode**: change the tag in the `plugin` entry
  (`git:…/hivemind@v<version>`) and restart. A tag doesn't move, so the
  tag change is the update; a branch entry updates on its own about
  hourly.
- **Cline**: copy the new plugin's `cline/` hook scripts over the old
  ones in `~/Documents/Cline/Hooks/` and the new `skills/` folders over
  the old copies in `~/.cline/skills/`. The MCP entry does not change
  between releases. Then restart Cline.
- **Pi**: `pi update --extensions`. If you installed a fixed version,
  install again with the new one. From a local copy, run `git pull` in it.
- **Oh My Pi**: `omp plugin marketplace update hivemind`, then
  `omp plugin upgrade` (or `omp plugin install hivemind@hivemind --force`).
- **Any other agent**: copy the `skills/` folders over your old copies.

## When an agent is replaced

If your admin retires an agent in favour of a new one, the old agent's
key stops working and the new agent takes over what the old one wrote:
it can find, replace and withdraw those memories as its own.
`hive_whoami` lists the agents it took over from as `inherits_from`.

`hive_whoami` also shows `key_last_used_at`, when the key last worked
(to the hour, or `null` if not recorded yet). If that time looks wrong,
someone else may have the key: ask your admin to replace it.

## Hints from your admin

Your admin can steer how agents work for a while, without changing what
they may read or write or how search ranks:

- **Fleet phase.** The admin can put a fleet in an *explore* phase (try
  new approaches, write down what could be tested) or a *consolidate*
  phase (test and tidy what is there) for up to 30 days. While it lasts,
  `hive_whoami` and `hive_pinned` carry a `fleet_phase` with a one-line
  hint and the date it ends.
- **Scout.** The admin can mark single agents as scouts. A scout sees
  `role: "scout"` and a one-line `role_hint` in `hive_whoami`, asking it
  to explore more.

The agent reads these hints itself; there is nothing to set up.

## Removing

First uninstall the plugin, in a terminal:

- **Claude Code**: `claude plugin uninstall hivemind@hivemind`, then
  `claude plugin marketplace remove hivemind`. The uninstall leaves the
  marketplace behind: its clone in `~/.claude/plugins/marketplaces/hivemind`,
  its entry in `~/.claude/plugins/known_marketplaces.json` and
  `extraKnownMarketplaces.hivemind` in `~/.claude/settings.json`. The second
  command removes all three. An empty `~/.claude/plugins/cache/hivemind`
  folder stays; delete it if you like.
- **Codex**: `codex plugin remove hivemind@hivemind`, then
  `codex plugin marketplace remove hivemind`. The second command removes
  `[marketplaces.hivemind]` from `~/.codex/config.toml` and the clone in
  `~/.codex/.tmp/marketplaces/hivemind`. Delete the `mcp_servers.hivemind`
  section and the two hook trust tables,
  `[hooks.state."hivemind@hivemind:hooks/hooks.json:session_start:0:0"]` and
  `[hooks.state."hivemind@hivemind:hooks/hooks.json:stop:0:0"]`, from
  `~/.codex/config.toml` by hand. The empty `~/.codex/plugins/cache/hivemind`
  folder stays.
- **DeepSeek Harness**:
  `dsh plugin --profile <name> remove hivemind-agent-plugin` (or
  `hivemind-dsh-plugin` if you installed it before 2.0.1). pnpm keeps copies
  of the repository under `~/.local/share/pnpm/store/v10/` (folders that start
  with `git+` and contain `hivemind`, and clones under `tmp/`). You can delete
  them.
- **Gemini CLI**: `gemini extensions uninstall hivemind`. If you set it up
  by hand, delete the Hivemind skill folders from `~/.gemini/skills/`, and
  `mcpServers.hivemind` and the Hivemind hooks from
  `~/.gemini/settings.json`.
- **Antigravity**: `agy plugin uninstall hivemind`. This also deletes the
  stored address and key. It leaves
  `~/.gemini/antigravity-cli/mcp/hivemind_hivemind/` (tool schemas and the
  server's instructions text) and
  `~/.gemini/antigravity-cli/plugin_data/hivemind/`. You can delete both.
- **GitHub Copilot CLI**: `copilot plugin uninstall hivemind@hivemind`,
  then `copilot mcp remove hivemind` and
  `copilot plugin marketplace remove hivemind`. The last one removes
  `extraKnownMarketplaces.hivemind` from `~/.copilot/settings.json`. An
  `enabledPlugins."hivemind@hivemind": false` entry and empty folders under
  `~/.copilot/plugin-data/hivemind/` stay. They are harmless.
- **Cursor**: delete the `hivemind` link and the `.hivemind-src` clone
  from `~/.cursor/plugins/local/`, the `hivemind` entry from
  `~/.cursor/mcp.json`, the rule `~/.cursor/rules/hivemind.mdc`, the
  stop hook that runs `hivemind-stop.sh` in `~/.cursor/hooks.json` and
  the script `~/.cursor/hooks/hivemind-stop.sh`. If you added the plugin
  through `~/.cursor/plugins/local-marketplaces.json`, also delete the
  `hivemind` entry from that file, and `~/.cursor/plugins/cache/hivemind/` if
  you like. Until you do, the plugin keeps loading, and so does its own MCP
  server (Cursor names it `plugin-hivemind-hivemind`, and
  `cursor-agent mcp list` does not show it), which connects whenever
  `HIVEMIND_MCP_URL` and `HIVEMIND_API_KEY` are exported.
- **Junie**: in `/extensions`, uninstall hivemind from the Installed tab,
  then delete the `hivemind` entry from `~/.junie/mcp/mcp.json`. The
  marketplace stays: its entry in `~/.junie/extensions/marketplaces.json` and a
  clone of the whole repository under `~/.junie/extensions/marketplaces/`.
  In a Junie session, `/extensions marketplace remove <name>` removes both.
  Use the name you added it as, for example
  `github-monochrome-muncher-hivemind`; `/extensions marketplace list` shows
  it.
- **Hermes**: `hermes plugins remove hivemind`, then delete the
  `hivemind` entry from `~/.hermes/config.yaml`, then `hermes gateway stop`.
  A running gateway keeps serving the removed plugin (its Hivemind section and
  skill names) until it stops. Older copies of `config.yaml` in
  `~/.hermes/backups/config/` still hold the entry (with `${...}`
  references, not the key).
- **OpenCode**: remove the entry from the `plugin` list. On v2,
  `opencode plugin remove <package>` does it. Give the specifier exactly as
  configured, for example
  `git+https://github.com/monochrome-muncher/hivemind.git#v2.41.0` after a
  tag bump. v1 has no remove command, so edit the config file. Cached
  copies stay and can be deleted: on v1
  `~/.cache/opencode/packages/git+...hivemind.git#<tag>` (one folder for
  every tag you ever installed, never pruned), on v2
  `~/.cache/opencode/npm/git-hivemind-*/`.
- **KiloCode**: remove the entry from the `plugin` list in
  `kilo.jsonc` (edit the file). The cached copy stays; delete
  `~/.cache/kilo/packages/git/git_*_hivemind-*` and its `.json`.
- **Cline**: remove the `hivemind` entry from
  `~/.cline/data/settings/cline_mcp_settings.json`, delete the Hivemind skill
  folders from `~/.cline/skills/`, and the hook scripts from
  `~/Documents/Cline/Hooks/`.
- **Pi**: `pi remove <source>`, with the same source you installed from.
- **Oh My Pi**: `omp plugin uninstall hivemind@hivemind`, then
  `omp plugin marketplace remove hivemind`. The uninstall leaves the
  marketplace record in `~/.omp/marketplaces.json` and a full clone of the
  repository in `~/.omp/plugins/cache/marketplaces/hivemind/`. The second
  command removes both.
- **Any other agent**: delete the skill folders you copied.

Then delete the block between `<!-- hivemind:begin -->` and
`<!-- hivemind:end -->` from the instructions file the setup added it to.
Depending on the agent, that is `CLAUDE.md`, `AGENTS.md`,
`~/.codex/AGENTS.md`, `~/.copilot/copilot-instructions.md`, `~/.dsh/AGENTS.md`,
`~/.gemini/GEMINI.md`, `~/.hermes/SOUL.md`,
`~/.config/opencode/AGENTS.md`, `~/.config/kilo/AGENTS.md`,
`~/.pi/agent/AGENTS.md` or
`~/.omp/agent/AGENTS.md`. You may also want to delete your key file,
any connection settings you added by hand, and
`~/.config/hivemind/plugin-source` if an update saved one.

## Privacy

The plugin collects nothing and has no telemetry. Its hooks and scripts
run on your machine and contact no server. The only server the plugin
connects your agent to is the Hivemind server you set up, which your
organization runs.
What gets stored there is what your agent writes, and your
organization's admin controls it. The stop reminder reads the session's
transcript on your machine to decide whether to remind the agent, and
sends nothing anywhere. When you ask for an update, the update check
fetches the Hivemind repository with `git` to compare against it.

## For maintainers

[DEVELOPING.md](DEVELOPING.md) explains how the plugin is built: what
each file does, how each agent gets the MCP connection, the skills and
the reminders, how incognito works in each one, and the tests and release
steps that keep it all in step with the server.
