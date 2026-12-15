# Key profiles read the `hivemind` entry in OpenCode and KiloCode config

Amends [ADR 0178](0178-key-profiles-refuse-hand-entries.md): replaces its decision and its "Parsing the JSON" item.

Status: Accepted; amended by [ADR 0207](0207-key-profiles-close-three-launcher-gaps.md): an `mcp.servers.hivemind` entry is read like `mcp.hivemind`.

## Context

ADR 0178 made `hivemind-as` refuse OpenCode and KiloCode while a config file of theirs had a hand-written `hivemind` server with a key of its own. It matched the text of the whole file: a `"hivemind"` key anywhere, and `{env:HIVEMIND_API_KEY}` anywhere. The weekly docs and harness check of 2026-12-08 found both halves wrong in practice. A file that says `{env:HIVEMIND_API_KEY}` in a comment or for another server passed while its `hivemind` entry held a literal key, and a `"hivemind"` key outside `mcp` (an agent or a permission named so) was refused. ADR 0178 had not parsed the file because `jsonc` allows comments and trailing commas and no JSON tool is sure to be installed.

How OpenCode 1.19.6 reads a config file, from its bundled source (KiloCode 7.8.40 is its fork; its binary was not readable, so it is assumed to match):

1. Every `{env:NAME}` in the raw text, comments and names included, is replaced by that variable's value, or nothing when it is unset, in one pass and without escaping.
2. Every `{file:path}` (up to the next `}`, wherever it is) is replaced by that file's content, JSON-escaped, unless its line starts with `//`.
3. The text is parsed as JSONC with trailing commas allowed; any error stops the harness. A repeated name keeps its last value, and files are merged object by object.
4. Servers are members of the top-level `mcp` object. A remote one sends `headers`; a local one gets `environment`.

The Hivemind server takes the key from `Authorization: Bearer <key>`, else from `X-Api-Key` (`src/hivemind/mcp/http.py`).

## Decision

1. `hivemind-as` reads each config file and inline variable of ADR 0178 (the same places) with a small JSONC reader in POSIX `awk`, embedded in the launcher, so it still needs nothing the user may lack. It first replaces `{env:NAME}` as the harness does, from its own environment, except `HIVEMIND_API_KEY` and `HIVEMIND_MCP_URL`, which it sets itself before the harness starts and so leaves as written. Names are compared decoded (`\u` escapes); values are compared as written, since the harness replaces `{env:...}` only where it is spelled out.
2. An entry is an object under `mcp` › `hivemind`, every repeated one counted. Its key fields are each `Authorization` and `X-Api-Key` header (any case) and, for a local server, each `environment` `HIVEMIND_API_KEY`. The entry is fine only when it has at least one, and each reads exactly `Bearer {env:HIVEMIND_API_KEY}` (`Authorization`) or `{env:HIVEMIND_API_KEY}`. Otherwise the launcher exits 2 with the ADR 0178 message, which now also names the local form.
3. It also exits 2, saying it cannot read the file, when the text is not JSONC it can read, or when the harness could see something the reader cannot:
   - a name holding `{file:`, a `{file:` inside a comment, or one whose `}` is not inside the same string (the replacement could change names or hide an entry in what reads as a comment);
   - an `{env:NAME}` it has no value for while the current folder holds `.env`, `.env.local`, `.env.development`, `.env.production` or `.env.test` (the harness is a Bun program and may load those).
   A NUL byte is read as another character, and a reader failure (very deep nesting) counts as unreadable.
4. `\u` escapes are no longer refused in these files; the Junie guard of ADR 0176 is unchanged.

## Considered and not done

- **Keeping the text match.** It refused config it had no reason to and passed the case it exists for.
- **Using `jq`, `python3` or `node`.** None is sure to be installed, and plain JSON tools refuse `jsonc` comments and trailing commas.
- **Following the harness's last-wins rule.** Every repeated entry and header is checked instead, which can only refuse more.

## Consequences

- A config with a correct `hivemind` entry, comments or other servers that read the key no longer trips the launcher; a literal key in the entry is caught wherever else the file says `{env:HIVEMIND_API_KEY}`.
- An entry that names no key at all is refused, as before. A local server that took the key from the inherited environment adds `"environment": {"HIVEMIND_API_KEY": "{env:HIVEMIND_API_KEY}"}`.
- Not checked: the URL of a passing entry (the plugin warns when it differs from `HIVEMIND_MCP_URL`), a key passed on a local server's `command` line, and any other server in a project config that sends `{env:HIVEMIND_API_KEY}` somewhere; untrusted folders stay a case for `hivemind-incognito`. The managed and remote configs of ADR 0178 stay unchecked.
- The reader is tested with `mawk` (Ubuntu); it uses only POSIX `awk`, but BWK `awk` (macOS) and BusyBox were not run.
- The emulation rests on what OpenCode 1.19.6 does; a release that changes how it substitutes or parses config needs the launcher to follow.
