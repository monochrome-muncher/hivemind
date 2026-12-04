# Adversarial review: changes since 2.34.3

Date: 2026-12-04. Range: `v2.34.3` (`3586ad4`) to `26fa591` (main after #600). Every merged PR in
the range: #574-#581 (eval labels, docs drift, near-copy list ADR 0173, topic tags in keyword search
ADR 0172 with migration 0037, tag directory ADR 0174, gap hint ADR 0171, earlier write-up), the
pure refactors #582-#597 and their write-up #598, the TypeScript client alignment #599 and the
Dependabot bump of `cross-spawn` #600. Builds on
[2026-12-01-changes-since-2.34.3.md](2026-12-01-changes-since-2.34.3.md), which covered
#574-#580 for bugs; this pass reads the whole range again as an attacker would.

## Result

No exploitable vulnerability and no correctness bug that needs a fix, so no fix PR. Three low or
informational items below, none of which crosses a trust boundary. CI on main is green for every
job at `26fa591` (lint and type check, the three test shards, client packages, CodeQL, Hermes
install scan).

## Attacks tried and why they fail

### Reading what the key may not read

- **Portal tag directory.** `GET /v1/portal/tags` is on the agent-key router
  (`src/hivemind/api/routes/portal.py:63`), takes no `fleet_id`, and passes
  `credential.visibility()`. The store query reuses `filter_conditions` and `visibility_clause`
  (`src/hivemind/store/pgstore/entries.py:465`, `src/hivemind/store/pgstore/sql_common.py:204`),
  so another agent's `self` memories, fleets outside the key's reach and every memory for a
  level-0 key (`sql_common.py:215`, `FALSE`) contribute no tag and no count. Only active memories
  count; a redacted memory has no tags left. The contract tests pin each case, heirs included.
- **Cache sharing.** The directory cache key is `(Visibility, fleet_id, limit)`
  (`src/hivemind/services/tag_directory.py:21`). `Visibility` carries level, name, home fleet and
  inherited names, so a demotion, re-homing or new heir lands on a fresh key; no two readers who
  may read different things share an answer.
- **Keyword search through tags (ADR 0172).** Tags now feed `search_tsv`, but the keyword stream
  still applies the same visibility clause, so a tag only makes a readable memory findable. Status
  tags are kept out (`src/hivemind/store/migrations/0037.tags-in-keyword-index.sql:41`), and a
  unit test keeps that list equal to `STATUS_TAGS`. Redaction empties the tags and then nulls
  `search_tsv` (`entries.py:192`, `:199`), so the new trigger column does not bring a redacted
  memory back into the index.
- **Admin-only routes.** `GET /v1/admin/tags` and `GET /v1/admin/near-copies` sit on the admin
  router (`src/hivemind/api/routes/admin_entries.py:57`); an agent key gets 403. The proxies add
  only those GET routes (`src/hivemind/admin/app.py:50`, `:62`; `src/hivemind/portal/app.py:53`).

### Escalating or bypassing scope checks

- **`hive_whoami` parity (#594).** `readable_scopes` and `writable_scopes`
  (`src/hivemind/domain/access.py:170`, `:180`) give the same answers as the removed helpers for
  every key kind and level, including a level-0 agent (`write_scopes_for` returns nothing) and an
  agent without a home fleet (no `fleet`). They only describe; the write seam still enforces.
- **`require_own_agent` (#588).** It keeps every refusal of the four inlined copies it replaced:
  admin, org and nameless keys are refused, and a dormant key is refused except for locking its
  own key, which was allowed before too (`src/hivemind/services/guards.py:18`).
- **Cleanup undo ids** (`src/hivemind/store/pgstore/agent_cleanup.py:280`). Ids are still
  validated before use and are now deduplicated after canonicalising, so an upper-case and a
  lower-case spelling of one id count once.

### Injection

- Every new SQL fragment is built from constants (`FLAG_VERDICTS`, `verdict_counts`, `has_note`,
  `flagged_condition`); user values go in as bind parameters, the tag directory's `LIMIT`
  included (`entries.py:465`). The tag trigger feeds tags through `to_tsvector`, never
  `to_tsquery`.
- The new pages (Tags in both apps, Near copies) put agent text on the page through
  `textContent` only; no HTML-parsing sink was added in the range. A tag in a link goes through
  `viewHref` into the page's own hash route.

### Denial of service

- **Migration 0037** rewrites every live tagged row in one transaction (about 8-13 s per 10,000
  rows, measured in the migration header). It is bounded and safe to retry, and the weekly perf
  check already advised deploying it at a quiet time.
- **Near copies** cost the same 200 HNSW lookups as the echo rate, and only the admin can call it.
- **Tag directory**: see item 2 below.

### Supply chain and CI

- `cross-spawn` 7.1.2 (#600) is a dev dependency of the TypeScript client; its lockfile
  integrity matches the npm registry, and the release is by the package's long-time maintainer.
- The only workflow change moves the migration shard to `tests/integration/migrations`
  (`.github/workflows/tests.yml:72`). The refactors dropped no test: every test name at `v2.34.3`
  still exists, and the migration tests went from 43 to 46.
- The plugin and skill text changes are wording only; the incognito sentence is byte-identical.

## Items

1. **Info: both clients page the tool list until the server stops sending a cursor**
   (`clients/typescript/src/client.ts:78`, `clients/python/src/hivemind_memory/client.py:230`).
   A server that repeated its cursor would keep `connect` busy forever. The server is the one the
   user configured and trusts with its memories, so this is not a boundary; noted only.
2. **Low: the tag directory cache does not stop a key from forcing scans.** Any agent key can ask
   for `limit` 1 to 500 (`portal.py:120`), each a separate cache key, and the cache is not
   single-flight, so repeated requests run the full scan (0.25-0.7 s at 600,000 entries per the
   2026-12-03 perf check) as often as the caller likes. This is the same exposure as repeated
   searches or list pages: Hivemind has no per-key rate limit and leaves that to the ingress.
   No change proposed.
3. **Info: status tags are matched case-sensitively.** A memory tagged `Open-Question` is indexed
   for keyword search and listed in the directory as a topic. Tags are not normalised anywhere,
   so this is consistent with the rest of the system.

Already decided and not raised again: the per-pod tag directory cache keeping a withdrawn
memory's tags for up to 60 s (owner, 2026-12-02), and the two front-end nits of the 2026-12-01
review.
