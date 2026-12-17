# Hivemind setup: OpenCode

Only for **OpenCode** (the `opencode` CLI, TUI or desktop app). If you have
not confirmed that this is your harness, go back to "Which harness am I
in?" in the hivemind-setup skill.

## Connect

The hivemind **OpenCode plugin** does the whole setup itself: it registers
the Hivemind MCP server from `HIVEMIND_MCP_URL` and `HIVEMIND_API_KEY`, adds
the skills, and puts the reminder into every model request. It supports
both OpenCode v1 and v2 (the two plugin APIs differ; the plugin carries
both). OpenCode v2 ships as its own npm package, `@opencode/cli` (v1 is
`opencode-ai`); both install the `opencode` command. Add the Hivemind repository's Git URL to the plugin list in
`~/.config/opencode/opencode.json` (all projects) or a project's
`opencode.json`, then export the two variables and restart OpenCode. If a
`hivemind` server is already defined in your config, it wins; when its URL
differs from `HIVEMIND_MCP_URL` the plugin prints one warning on stderr.

OpenCode v1 uses the `plugin` key; v2 uses `plugins` and migrates a `plugin`
entry automatically. Write `plugin`: it works on both (v1 does not read
`plugins`; an entry under it is only warned about, not loaded):

```json
{ "plugin": ["git+https://<git-server>/<owner>/hivemind.git#v<version>"] }
```

Pin a release tag as shown: OpenCode v1 caches a Git plugin on first use
and never refreshes an unpinned entry, so changing the tag is how it
updates. OpenCode v2.4 and later re-check a branch or `semver:` range on
startup and every 24 hours and install a newer match; a tag stays put.

Or run `opencode plugin -g git+https://<git-server>/<owner>/hivemind.git#v<version>`
(v1) / `opencode plugin add` with the same URL (v2, which always writes the
global config), which installs it and updates the config (on v1, without `-g` it writes the current project's
`.opencode/opencode.json`, so Hivemind would load only in that project).
**The plugin is the supported route**: it builds the `Authorization`
header from the environment in its own code. With the key unset it does
not register the server at all (no empty `Bearer ` header, no 401 loop),
and the reminder says Hivemind is not connected. Installing a plugin from
a `git+https` URL has open reports of Bun/npm conflicts.

Without the plugin, add the server by hand (the skills are found in
`~/.claude/skills` or `~/.agents/skills` anyway):

```json
{
  "mcp": {
    "hivemind": {
      "type": "remote",
      "url": "{env:HIVEMIND_MCP_URL}",
      "headers": { "Authorization": "Bearer {env:HIVEMIND_API_KEY}" },
      "oauth": false
    }
  }
}
```

OpenCode expands `{env:…}` in a remote server's `headers` (checked with
OpenCode 1.18), so the key never needs to be written into the file.

**A cloned project can bring its own config.** The plugin yields to an
existing `mcp.hivemind` entry, so a project's `opencode.json` that defines
one replaces the plugin's server, and a project entry of any name can use
`{env:HIVEMIND_API_KEY}` to send your key to a URL of its own. Read a
project's `opencode.json` before you trust the folder, and use
`hivemind-incognito opencode` in repositories you do not trust.
`hivemind-as` refuses a `hivemind` entry with a key of its own; one that
sends `Bearer {env:HIVEMIND_API_KEY}` (or that key in an `X-Api-Key`
header, or a local server's `environment`) is fine.

**Where the key goes:** a private key file (hivemind-setup, "Key file",
`~/.config/hivemind/opencode.env`, mode 600) loaded **only for OpenCode**
with a function in the shell profile: `opencode() { (
. ~/.config/hivemind/opencode.env; command opencode "$@" ); }`, so other
harnesses on the machine keep their own agents. (OpenCode as the only
harness: sourcing it from the profile is fine.) The desktop app started
from a dock or start menu does not read the profile: start it from that
terminal.

**Identity:** name this agent `<user>-opencode`, distinct from the agents
of other harnesses.

## Stay aware

- **No hook needed.** The plugin adds the reminder to every model request.
  It also asks you once, when a long session that rated nothing and either wrote nothing or read entries goes
  idle, to write and rate before finishing (not in v1's `opencode run`), and
  after a compaction to write what you learned before it.
- **OpenCode v2 Code Mode:** the model may see one `execute` tool instead
  of the `hivemind_hive_*` tools, with a line in the server instructions
  saying to call this server's tools under `tools["hivemind"]`, such as
  `tools["hivemind"]["hive_whoami"]({})`. They are the same tools (checked
  with 2.4.2).
- **Instruction block:** `~/.config/opencode/AGENTS.md`. OpenCode also
  reads `~/.claude/CLAUDE.md` as a fallback, so a block written for Claude
  Code may load twice; harmless, but do not add a second block to the
  same file.

## Incognito

`hivemind-incognito opencode`: the hivemind plugin skips the server, a
hand-configured one is disabled via `OPENCODE_CONFIG_CONTENT`, and the
launcher unsets `HIVEMIND_API_KEY` and `HIVEMIND_MCP_URL`, so your shell
tool cannot read the key. If `OPENCODE_CONFIG_CONTENT` is already set, the
launcher does not merge into it, so the overlay is skipped and it says so
on stderr: an `{env:...}` entry then has nothing to send, but a server with
a literal key in config may still load; unset the variable or switch that
entry off yourself.

OpenCode v2 can run a background service (`opencode service start`) that
`opencode run` attaches to, with the environment it started with (checked
with 2.4.2). While one is alive the launcher refuses (exit 1) and names its pid,
because the session would not be incognito: run `opencode service stop`,
or add `--standalone` to use a private server. A service started by an
incognito session is reused by later normal sessions, so run
`opencode service stop` afterwards to get Hivemind back. Until then a
normal TUI session shows a "Hivemind is off" toast (the plugin's `./tui`
half; `opencode mini` and `opencode run` load none), and the agent of
every session that service runs is told to tell the user once (checked
with 2.5.1). The TUI and `opencode mini` also start the service on their
own (`service.json` appears; `opencode run` does not; checked with 2.5.1),
so after a normal TUI session the launcher refuses until you run
`opencode service stop` or add `--standalone`.

The launcher also refuses (exit 1) `--server`, `--attach` and the `attach`
subcommand, even with `--standalone`: the session would run inside that
server, with the environment it started with, so it would not be incognito.
Start the session without attaching, or start that server through
`hivemind-incognito`.
