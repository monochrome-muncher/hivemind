# Bug and security review: changes since 2.34.3

Date: 2026-12-01. Range: `3586ad4` (release PR #573, v2.34.3) to `107a202` (main after #580).
PRs covered: #574 (eval labels), #575 and #576 (docs drift), #577 (near-copy list, ADR 0173),
#578 (topic tags in keyword search, migration 0037, ADR 0172), #579 (tag directory, ADR 0174),
#580 (gap hint, ADR 0171).

## Result

No security vulnerability and no correctness bug that needs a fix. One low item about the tag
directory cache, and two nits. CI on main is green for every job at `107a202`, and at `2d59a8e`
(#579, which merged before its own CI ran).

## What was checked

### Scope and permission leaks

- **`GET /v1/admin/tags` and `GET /v1/admin/near-copies`** sit on the admin router, which
  requires the admin key for every route (`src/hivemind/api/routes/admin_entries.py:56`). The
  near-copy route takes no credential argument, but the router guard covers it; the unit test
  `test_the_route_bounds_its_page_and_refuses_an_agent_key` pins the 403.
- **`GET /v1/portal/tags`** sits on the agent-key router (`src/hivemind/api/routes/portal.py:62`)
  and passes `credential.visibility()` (`portal.py:117`). No `fleet_id` parameter is exposed.
- **Store queries** reuse the list filter and visibility clauses: Postgres through
  `filter_conditions(..., visibility)` (`src/hivemind/store/pgstore/entries.py:463`), the memory
  store through `_visible` (`src/hivemind/memstore/entries.py:254`). Only active entries count;
  another agent's `self` memories, fleets the key cannot read and level-0 keys get nothing. The
  contract tests cover visibility, fleet filter, heirs, revoked reporters and set-aside ratings.
- **Proxy allowlists**: the admin proxy adds `GET admin/tags` and `GET admin/near-copies`, the
  portal proxy adds `GET portal/tags`; patterns are `fullmatch`ed (`src/hivemind/webapp.py:67`).
- **Front end**: `tagdir.js` and `nearcopies.js` render API data through `h()` (textContent) only;
  links are built with `viewHref`, never from row data. The near-copy CSV goes through `csv.js`,
  which already defuses formula cells.

### Tag directory caching across keys

The cache key is `(Visibility, fleet_id, limit)` (`src/hivemind/services/tag_directory.py:22`,
`:57`). `Visibility` (`src/hivemind/domain/access.py:236`) holds the level, the agent name, the
home fleet, the admin flag and the inherited authors: every field the visibility predicate
(`access.py:255`) reads. Two keys share a cache line only when they can read exactly the same
memories, so no reader can get another reader's rows. A level change, a home-fleet move, a
succession or a rename all produce a new key or drop the cache. The generation counter stops a
read that started before `invalidate()` from caching its stale answer. The LRU is bounded at 256
lines.

### Migration 0037

- The function body and trigger column list change; the column and index do not, so it is
  expand-only (ADR 0020) and an older pod's write only gains terms.
- `SET LOCAL lock_timeout = '5s'` (`0037.tags-in-keyword-index.sql:32`) bounds lock and row-lock
  waits; a failure rolls back and the entrypoint retries.
- The backfill (`:50`) touches only live rows with a topic tag and skips redacted ones.
- Redaction still ends with `search_tsv = NULL`: the redact `UPDATE` changes `tags` and `summary`
  in one statement (`pgstore/entries.py:188`), so the trigger refills from the stub, and then
  `REDACT_CLEAR_TSV` (`:197`) clears it without firing the trigger. No other `UPDATE entries` in
  the code writes `tags`, so a redacted row is never re-indexed. Contract test
  `test_a_redacted_memory_is_not_found_by_the_tag_it_had` pins it.
- The status-tag list is duplicated in SQL and `STATUS_TAGS`; `tests/unit/test_status_tags.py`
  keeps them equal. Rollback is tested.

### Near-copy list (#577)

Admin-only, live, parameterised SQL sharing the echo-rate fragments
(`src/hivemind/store/pgstore/metrics.py:365`). A malformed `fleet_id` matches nothing in both
stores. Only active newer writes are listed, and the earlier entry is always active, so a
redacted summary can never appear. Cost is the same 200 HNSW lookups the cached echo rate makes,
but uncached on each Health page load; fine at production size.

### Keyword search with tags (#578) and the gap hint (#580)

- Both stores leave status tags out and weight tag-only matches below text matches.
- `_may_mark_gap` (`src/hivemind/mcp/app.py:243`) fires only on the first page of an
  unfiltered, non-degraded search. No query text is stored or counted.
- `flagged_condition` (`src/hivemind/store/pgstore/sql_common.py:68`) moves the `flagged` filter
  from a correlated `EXISTS` to an `IN` semi-join. It gives the same rows (same rating rules).

## Findings

### 1. Low: the tag directory keeps a narrowed memory's tags for up to a minute

A memory that is withdrawn, moved to `self` or redacted keeps its tags in every cached directory
that counted it until the 60-second TTL runs out. The cache is dropped only on a merge, a
cleanup, an owner change or a rename (`src/hivemind/services/wiring.py:80-93`). Checked on the
memory store: a fleet mate's `GET /v1/portal/tags` still lists the withdrawn memory's tag right
after an admin withdrawal, while `GET /v1/portal/entries?tags=...` already returns nothing.

Why low: only readers who could read the memory a moment earlier see it; only the tag name and a
count, never the text; and ADR 0174 chose the 60-second staleness on purpose. Withdraw,
move-to-self and redact are the privacy actions, though (a secret pasted into a tag is what
redaction is for), and the ADR did not weigh them.

Not fixed. An in-process drop on these actions would help only partly: the API runs two
replicas and the cache is per pod, and agent withdrawals through MCP (`mcp/app.py:613`) run in
another process. The options are a shorter TTL for the portal, or dropping the cache on the
pod that handled the action and noting the bound in ADR 0174. Owner's call.

### 2. Nit: a tag holding a comma or edge spaces links to an empty list

`check_tags` allows commas and leading or trailing spaces (`src/hivemind/domain/validation.py:192`),
but the panels' tag filter splits on commas and trims (`src/hivemind/admin/static/memfilters.js:14`).
Such a tag shows in the directory, but its link filters on the wrong value. The tag chips have the
same behaviour already, and agents rarely write such tags. Not fixed.

### 3. Nit: empty-string filters turn the gap hint off

An agent that sends an optional filter as `""` (for example `author: ""`) counts as a narrowed
search, so the gap hint does not show. `author: ""` already matches no memory (`EntryFilters.matches`,
`src/hivemind/domain/entry.py:364`), so that search was empty before this change too. Not fixed.

## No action needed

- Docs PRs #575 and #576, eval-label PR #574 and the tag measurement harness change no runtime
  code. `tests/eval/test_tags_measurement.py` runs in the normal suite but only pins the machinery
  on the hash embedder (0.05 s); the real measurement stays behind `make measure-tags`.
- Skill text: the plugin, Antigravity and both client copies of the tag sentence match.
