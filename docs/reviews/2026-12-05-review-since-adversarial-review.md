# Review: the follow-ups to the adversarial review

Date: 2026-12-05. Range: `26fa591` (main after #600) to `40c0717` (main after #604). Every merged
PR in the range: the write-up #601 and its three follow-ups, #602 (the tag directory loads its
longest list once per reader and fleet), #603 (both clients refuse a repeated tool list cursor) and
#604 (status tags stored in lowercase, migration 0038, ADR 0175). Builds on
[2026-12-04-adversarial-review-since-2.34.3.md](2026-12-04-adversarial-review-since-2.34.3.md),
whose three notes these PRs answer; read as an attacker would, the same way.

## Result

No vulnerability and no correctness bug, so no fix PR. One informational note below. CI on main is
green for every job at `40c0717` (lint and type check, the three test shards, client packages,
CodeQL, Hermes install scan).

## What was checked

### #602: the tag directory loads once per reader and fleet

- The cache key is now `(Visibility, fleet_id)` (`src/hivemind/services/tag_directory.py:22`);
  `Visibility` still carries the reader's level, name, home fleet and successions, so dropping
  `limit` from the key shares nothing across keys.
- Every read loads `MAX_TAG_DIRECTORY_LIMIT` rows and slices (`tag_directory.py:56`, `:59`). The
  slice equals what the store would return for a smaller `LIMIT` only if the order is total: it is,
  `ORDER BY active DESC, t.tag COLLATE "C"` in Postgres
  (`src/hivemind/store/pgstore/entries.py:483`) and `(-active, tag)` by code point in
  `MemoryStore` (`src/hivemind/memstore/entries.py:279`), and tags are unique per row after the
  `GROUP BY`. The slice is a new list, so a caller cannot change the cached one.
- `limit` is still checked (1..500) before the cache is read, so an out-of-range value never
  reaches the store. The forced-scan note from the last review is closed: a key gets one scan per
  60 s per fleet whatever `limit` it sends.

### #603: a repeated tool list cursor

- Python raises `invalid_reply` on a cursor it has seen
  (`clients/python/src/hivemind_memory/client.py:244`); TypeScript does the same
  (`clients/typescript/src/client.ts:85`). A server that sends a new cursor on every page still
  pages forever; the server is the one the operator configured, so that is accepted, as before.

### #604: status tags in lowercase

- **Python and SQL agree.** `canonical_tags` uses `str.lower()` (`src/hivemind/domain/tags.py:28`);
  the trigger uses `lower(tag COLLATE "C")`, which lowers ASCII only
  (`src/hivemind/store/migrations/0038.status-tags-lowercase.sql:39`). They differ on non-ASCII
  text, but the only non-ASCII character whose Python lowercase is ASCII is the Kelvin sign (to
  `k`, checked over every code point), and no status tag holds a `k`. So no tag is a
  status tag on one side and a topic tag on the other. `İ` lowers to `i` plus a combining dot in
  Python and is left alone in `"C"`; neither matches.
- **Every write passes through it.** `EntryDraft.__post_init__` canonicalises before
  `check_tags` runs (`src/hivemind/domain/entry.py:159`, `:188`); both stores write from the
  draft. The trigger fires on insert and on `UPDATE OF summary, body, tags`
  (`src/hivemind/store/schema.sql:337`), so a pod from before the release cannot store a
  mixed-case status tag either. Dropping a repeated status tag before the count check can only
  lower the count.
- **Filters.** `EntryFilters.__post_init__` canonicalises too (`entry.py:313`). Every surface
  builds it from a tuple (`src/hivemind/mcp/app.py:201`, the REST routes), never from `None`.
  The `unverified`, health and gap counts compare lowercase literals and now see every status tag.
- **The trigger body.** The `CASE` result takes the explicit `"C"` collation, so the inner
  comparison with `lower(w.tag COLLATE "C")` is well defined; a `NULL` array element (never
  written by the application) would be dropped rather than fail. The keyword index is built from
  the canonical `NEW.tags`, so a mixed-case status tag no longer reaches `search_tsv`.
- **Backfill.** `UPDATE entries SET tags = tags` touches only unredacted rows that hold a status
  tag not in lowercase (`0038.status-tags-lowercase.sql:60`). There is no other trigger on
  `entries` that the update could trip. The rollback restores the 0037 function and rewrites no
  tag, which is safe for the older code.

## Notes (not proposed for change)

- **Info: empty tool list cursor.** Python stops paging only on `None`
  (`client.py:242`), TypeScript on any falsy cursor (`client.ts:89`). A server that sent
  `nextCursor: ""` would get one more `tools/list` call from Python (and an `invalid_reply` if it
  sent `""` again) while TypeScript stops. Hivemind's server does not page its ten tools, so
  neither client meets this; noted only because #599 aimed for parity.
