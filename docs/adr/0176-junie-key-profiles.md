# Key profiles reach Junie through the environment, guarded against a `hivemind` server of its own

Amends decision 5 of [ADR 0150](0150-key-profiles-on-the-client.md) for Junie.

Status: Accepted.

## Context

ADR 0150 refused `hivemind-as <profile> junie` because Junie read the key only as a literal in `~/.junie/mcp/mcp.json`, so a switch meant rewriting that file. Junie 26.11.4 (4231.3) expands `${HIVEMIND_MCP_URL}` and `${HIVEMIND_API_KEY}` in the plugin's own `.mcp.json`, so the plugin's server can take the key from the environment Junie starts with, as most other harnesses do.

Junie merges MCP servers by name. Read from 26.11.4's `CliMcpConfigService`: extensions come first, then the extra MCP folders (`--mcp-location`, `JUNIE_MCP_LOCATIONS`, `mcp-locations` in a Junie `config.json`, every file in each whose name ends in `.json`, in any case), then the user file `$JUNIE_HOME/mcp/mcp.json` (default `~/.junie`) and the project's `.junie/mcp/mcp.json`; a later server with the same name replaces the earlier one. A `hivemind` entry in any of those files therefore replaces the plugin's server without a word, and the session runs as whichever agent that entry's key belongs to: the wrong fleet. Junie also expands `${VAR}` in those files, so with a key exported, a project's MCP file that names `HIVEMIND_API_KEY` would receive it. It decodes JSON `\u` escapes before it reads names or expands variables.

## Decision

1. `hivemind-as <profile> junie` exports `~/.config/hivemind/junie.<profile>.env` like the other harnesses; `default` loads `junie.env` when it exists, else changes nothing.
2. Whenever it loads a key file for Junie, the launcher first refuses:
   - a `hivemind` server in the user file or the project's file (the project is `--project` or `-p`, else `JUNIE_PROJECT`, else `EJ_PROJECT`, else the current folder), unless Junie starts with `--mcp-default-locations=false`, which skips both files;
   - a project MCP file that names a `HIVEMIND_` variable, under the same condition (the user's own file may);
   - a `hivemind` server or a `HIVEMIND_` variable in any `.json` file of a `--mcp-location` folder;
   - a checked file that holds a `\u` escape, which a text match cannot see through;
   - extra MCP folders it cannot list from the shell: `JUNIE_MCP_LOCATIONS`, `--config-location`, `JUNIE_CONFIG_LOCATION`, `JUNIE_PROXY_CONFIG`, or `mcp-locations` in `$JUNIE_HOME/config.json` or the project's `.junie/config.json`.
   The check is a plain text match and errs towards refusing: `--mcp-default-locations` counts only in its `=false` form, as the last one given.
3. On this route the user keeps no `hivemind` entry in `~/.junie/mcp/mcp.json`; their usual key goes in `~/.config/hivemind/junie.env`. Before Junie 26.11.4 the plugin's server cannot connect (it sends no key), and the persistent switch in the `hivemind-switch` skill stays the way.

## Considered and not done

- **Always starting Junie with `--mcp-default-locations=false`.** It closes the user and project files without a check, but turns off every other MCP server the user has, on every profile session.
- **Rewriting `~/.junie/mcp/mcp.json` per session.** A crashed or concurrent session would leave another agent's key there for the next one.
- **Warning instead of refusing.** A warning scrolls past as Junie's screen opens, and the cost of missing it is a session in the wrong fleet.

## Consequences

- Junie joins the harnesses that switch per session; the `hivemind-switch` table keeps the persistent steps only for Junie before 26.11.4.
- Extensions installed at project level, which Junie loads for a trusted project, are not checked. If one shipped its own `hivemind` server, the order among extensions would decide.
- A user who wants a `hivemind` entry in `~/.junie/mcp/mcp.json` for their usual sessions can still use profiles with `--mcp-default-locations=false`, at the cost of their other MCP servers in that session.
- Not checked: Junie falls back to Java's `user.home` rather than `$HOME` when `JUNIE_HOME` is unset, options inside an `@argfile`, and a project MCP server run as a command, which inherits Junie's environment and so the key (that is running the repository's code, which no file check can stop).
- The guard rests on what 26.11.4 does; a Junie release that reads MCP servers from another place needs the launcher to follow.
