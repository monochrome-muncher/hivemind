# Review of the changes since 2.40.0

Date: 2026-12-15. Baseline: `b3dc306` (main after #686; v2.40.0 is `aa35de0`). Asked for: a final,
thorough look for new bugs and security issues in everything merged since the last release, before
cutting the next one. Builds on the [fresh-eyes review](2026-12-14-fresh-eyes-review.md), which read
the whole project at `077c16d`; this pass reads the diff `v2.40.0..b3dc306` again, including that
review's own fix PRs.

| PR | Change |
|---|---|
| #669 | Writes-per-scope bars on the Grafana dashboard |
| #670 | Reject and activate name the key request the admin saw (ADR 0202) |
| #671 | Undo a "Keep it" (ADR 0203, migration 0042) |
| #672 | Cache of the portal's fleet flag backlog and near-copy list (ADR 0204) |
| #673 | Python client lockfile off orjson 3.13.0 |
| #674 to #685 | Fixes from the fresh-eyes review (ADRs 0205 to 0207) |
| #686 | Fresh-eyes write-up (ADR 0208) |
| #687 to #689 | Weekly docs drift fixes, Codex 0.177.4 setup note, Hermes pin v1.0.4 |

Method: three Opus reviewers (server state and migrations; web, proxy and auth; plugin scripts,
client packages and CI), each probing its suspicions against Postgres, the real proxy apps or fake
harnesses; Sonnet implementers for the fixes; an Opus re-review of the two riskier fix diffs.

## Result

No high finding. One medium and two low findings in the agent plugin's launchers, one low in the
server, one nit in the client packages. All fixed, one PR each.

| # | Severity | Finding | Fix |
|---|---|---|---|
| 1 | Medium | `hivemind-incognito codex` missed valid TOML spellings of `mcp_servers.hivemind`, so the server stayed on | #690 |
| 2 | Low | `hivemind-incognito claude` ran `python3` with the project folder on `sys.path` | #694 |
| 3 | Low | Junie's `mcp-locations` check missed an escaped key, in both launchers | #691 |
| 4 | Low | Keep it and its undo did not re-check the memory at the store write | #692 |
| 5 | Nit | The two client packages trimmed keys and read `Retry-After` differently | #693 |

## Findings

### 1. Codex incognito missed quoted and escaped spellings (medium, #690)

`codex_defines_hivemind` (`plugins/hivemind/bin/hivemind-incognito:229`) matched regexes that did
not cover a quoted `mcp_servers` key (`["mcp_servers".hivemind]`, `"mcp_servers".hivemind.url`),
a `\u` escape in the name, a multi-line inline table or a BOM. With such a config the launcher said
"no mcp_servers.hivemind" and started Codex without `-c mcp_servers.hivemind.enabled=false`; with an
`http_headers` setup the server was fully reachable. Now `tomllib` decides when `python3 -I` can
parse the file, and an awk key-path reader (quoted segments, multi-line inline tables, BOM, skips
multi-line strings, an escaped name counts as a match) is the fallback. The re-review caught that
the first draft ran `python3 -` without `-I`, which would have run a `tomllib.py` from the project.

### 2. Claude incognito imported modules from the project folder (low, #694)

Found while reviewing #690; it predates 2.40.0. `hivemind-incognito claude` reads the URL from
`~/.claude/settings.json` with `python3 - <file>` (`hivemind-incognito:259`), which puts the current
folder first on `sys.path`, so a `json.py` in the project ran as the user before Claude Code's
folder-trust prompt. Now `python3 -I`. No other plugin script runs `python3`.

### 3. Junie's extra-folder check missed an escaped key (low, #691)

Both `hivemind-incognito:223` and `hivemind-as:137` grepped `config.json` for the literal
`"mcp-locations"`; Junie decodes `"mcp-locations"` too. Both now refuse on any `\u` in either
`config.json`, the rule the MCP file checks already use.

### 4. Keep it and its undo had the #674 window (low, #692)

The service checks scope, fleet and state on the entry it read (`services/governance.py:292`,
`:349`), but `UPSERT_FLAG_DISMISSAL` and `DELETE_FLAG_DISMISSAL`
(`store/pgstore/feedback.py:146`, `:156`) had no guard. A memory moved to `self` in between still
got a fleet-mate's dismissal, and a withdraw plus redaction in between left a reason (which may quote
the text) on a redacted memory, against ADR 0205. The store now takes `FOR SHARE` on the entry and
refuses (`EntryNotActive`, 409) unless it is still active and, on the portal's fleet path, still in
that fleet. A Postgres test holds a withdrawal open and fails without the lock. ADR 0203 point 4
says so; no new ADR.

### 5. Client parity (nit, #693)

Python stripped Unicode whitespace from the key and parsed `Retry-After` with `float()` (`1_0` gave
10 s); TypeScript trimmed U+FEFF and used `Number()` (`0x10` gave 16 s)
(`clients/python/src/hivemind_memory/client.py:64`, `:207`; `clients/typescript/src/client.ts:60`,
`:129`). Both stayed under the 10 s cap. Both now trim ASCII whitespace only and accept plain decimal
seconds only.

## Noted, no change

- **`fresh` skips the portal list cache for any agent key** (`api/routes/portal.py:309`), so a key
  can ask for the uncached near-copy list in a loop. ADR 0204 accepts this ("it costs what every
  read cost before"); worth a per-key limit only if load shows up.
- **Lock order during the rolling deploy.** #685 sorts the multi-row agent locks by `COLLATE "C"`.
  On a pool whose default collation is not C, an old pod and a new pod could lock two agents in a
  different order and Postgres would abort one of the two transactions (it retries as `fleet_busy`).
  Only during the rollout; the release notes say so.
- **`FORMER_NAMES_OF` tie-break** (`store/pgstore/agent_rename.py:38`) still orders by the default
  collation; it only matters on an exact `renamed_at` tie.
- **A naive `at` on undo is taken as UTC, a naive `created_at` on reject and activate is refused**
  with FastAPI's own 422 shape. The front ends always send the server's own ISO string.
- **`hivemind-as` and a project `{env:HIVEMIND_API_KEY}` entry with another URL.** Not new; the
  OpenCode and KiloCode setup pages already say any project entry can read the variable and to use
  incognito in untrusted repositories.

## What was checked and holds

- Migration 0042 only widens the audit CHECK; its rollback restores 0040's list exactly and deletes
  only `entry.undo_dismiss_flags` rows; `ROLLBACK_AUDIT_DELETES` includes it; v2.40.0 pods never
  write the new action.
- Undo (ADR 0203): admin, or the Keep it gate; lurkers and other fleets refused (also on the GET);
  compare-and-delete on `dismissed_at`; audit complete; history wording leaks no reason.
- Key-request race (ADR 0202): the `created_at` check sits inside the guarded `UPDATE` and `DELETE`;
  extreme values answer 422.
- Portal list cache (ADR 0204): keyed by the whole `Visibility` and the page, so nothing crosses
  readers or fleets; the generation counter drops loads that raced an invalidation; every governance
  change invalidates after commit.
- #674 and #675 hold: the withdraw guard is inside the cap transaction, and redaction wipes the
  dismissal under the row lock.
- Proxy (#678): signed-out empty `X-API-Key` is no key; no upstream cookie kept or relayed; only
  three headers go upstream; malformed headers refused before the body is read; cross-site Origin
  and dot segments refused; each front end forwards only its own routes.
- Input bounds (#676) and the owner alias path rule (#677, ADR 0206) refuse what they should, on
  every route that takes them.
- Front ends: no `innerHTML`; dismissal reasons and names go through text nodes; stale UI sends the
  `at` or `created_at` it showed.
- `hivemind-as` (#680, ADR 0207): literal keys refused in `mcp.servers.hivemind`, `--settings`
  refused for named profiles, the DSH `.env` reader agrees with the bundle on 16 edge inputs, odd
  folder names quoted safely.
- Client time limits (#682) bound the whole connect and each call; the key never reaches an error.
- `clients/python/uv.lock` hashes match PyPI; the dashboard panels query an existing gauge; the
  Antigravity skills copy is identical; `config/.env.example` matches the allowed extra variables.
