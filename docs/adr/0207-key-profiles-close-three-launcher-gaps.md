# Key profiles: read `mcp.servers.hivemind`, refuse a caller's `--settings`, read a project `.env` as DeepSeek Harness does

Amends [ADR 0185](0185-key-profiles-read-the-hivemind-entry.md) (the entry `hivemind-as` reads) and decisions 2 and 5 of [ADR 0150](0150-key-profiles-on-the-client.md) (how Claude Code gets the profile, and the DeepSeek Harness refusal). Builds on [ADR 0177](0177-key-profiles-refuse-shared-servers.md) and [ADR 0178](0178-key-profiles-refuse-hand-entries.md).

Status: Accepted.

## Context

A review of `hivemind-as` found three ways a session could start as an agent other than the profile's, each silently.

1. ADR 0185 reads only `mcp.hivemind`. OpenCode v2 and KiloCode also accept `mcp.servers.hivemind` (`hivemind-incognito` overlays both shapes, and the OpenCode plugin yields to either). A hand entry of that shape with a literal key kept the session on that key's agent.
2. For Claude Code the launcher runs `claude --settings <profile file> ...`. Claude Code keeps only the last `--settings`, so one the caller added replaced the profile's `env` block and the session ran as the default agent. `hivemind-incognito` already refuses this.
3. The DeepSeek Harness refusal (ADR 0150, decision 5) used a narrower test than the bundle's. The bundle matches `/^[BOM\s]*(export\s+)?HIVEMIND_\w*\s*[=:]/im` on the whole file, so a line also starts after a lone `\r` or a U+2028/U+2029, and every blank JavaScript's `\s` covers (a no-break space, U+1680, U+2000 to U+200A, U+202F, U+205F, U+3000, a byte-order mark) counts as blank before the name, after `export` and before the `=`. A `.env` the bundle ignored the environment for passed the launcher.

## Decision

1. `hivemind-as` reads an entry named `hivemind` under `mcp.servers` exactly as one directly under `mcp`: same header and `environment` rules, same `{env:HIVEMIND_API_KEY}` exception.
2. `hivemind-as <profile> claude` refuses (exit 2) when an argument is `--settings` or `--settings=...`, as `hivemind-incognito` does. `default` passes no settings, so it is not checked.
3. The DeepSeek Harness refusal runs the bundle's own regex with `node` when it is on `PATH` (a test keeps the launcher's copy identical to `cordis.patch.yml`'s). Without `node`, or when `node` fails, it falls back to a byte-level copy: `LC_ALL=C` `tr` and `awk` take each `\r` and each U+2028/U+2029 as a line end and the UTF-8 sequences of those blanks as blank in all three positions.

## Consequences

- A person who passes their own `--settings` to a profile session moves those settings into a Claude Code settings file.
- No change to the server, SPEC or the key files.
