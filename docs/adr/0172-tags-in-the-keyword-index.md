# Topic tags are in the keyword index

Builds on [ADR 0047](0047-keyword-stream-matches-any-term.md) (the keyword stream matches any term) and [ADR 0125](0125-redact-a-withdrawn-memory.md) (redaction clears the index). Closes the keyword half of ROADMAP §4.2 (a); the embedding half stays open.

Status: Accepted. Measured on Qwen3-Embedding-8B on 2026-12-01 (docs/retrieval-experiments.md): pooled MRR +0.015 (hybrid), +0.021 (keyword stream), no status-tag leak. Built from the discovery and learning ideas, §5.

## Context

The keyword index held the summary (weight A) and the body (weight B). Tags were filters only, so an entry tagged `pgbouncer` whose text says "the connection pooler" could not be found by searching "pgbouncer", and the skill spent a sentence telling agents so. `MemoryStore` already matched tags in its keyword search, so the two stores disagreed.

## Decision

1. The keyword index also holds the entry's **topic tags** at weight C, below the summary and the body. Migration `0037` replaces the trigger function, makes the trigger fire on a change of `tags` too, and backfills every row that is not redacted (it rewrites each row's `search_tsv` once).
2. **Status tags are not indexed**: `unverified`, `alternative`, `open-question`, `anomaly`, `dead-end` and `security-finding`. They describe a memory's state, not its topic, and many entries carry them, so indexing them would make a search for "open question" return every such entry. They are matched exactly (case-sensitive), as the metrics and the write warnings already do. The list is `STATUS_TAGS` in `domain/tags.py`; the migration repeats it in SQL, and `tests/unit/test_status_tags.py` fails if the two differ. A migration is frozen once shipped, so a change to the list needs a new migration.
3. Postgres's English parser splits a hyphenated tag (`k8s-upgrade` gives `k8s` and `upgrade`). That is fine for topic tags and is left as is.
4. A redacted memory stays out: redaction still empties the tags and then sets the index to `NULL`, and the backfill skips redacted rows.
5. **Store parity.** `MemoryStore` no longer matches status tags either, and scores a term only a topic tag holds at 0.2 of one the text holds (the weight C against A and B in `ts_rank`'s default weights), so a summary match outranks a tag-only match in both stores. The store contract tests pin: a tag-only match is found, a status tag is not, a summary match outranks a tag-only match, a redacted memory is not found. One divergence is known and pinned as a strict `xfail` on `MemoryStore`: it splits and stems nothing, so a hyphenated topic tag (`k8s-upgrade`) is not found by `upgrade` there, as Postgres finds it.
6. The skill's "tags filter, they are not searched" is replaced by "search weighs summary over body over tags, so key words go in the summary". The sentence says what is true of both streams: the vector stream reads the summary and the start of the body, tags reach the keyword stream only.

## Consequences

The keyword stream returns more entries: those whose topic tag matches a query term. Ranking terms (RRF, recency, feedback, importance) are unchanged; keyword rank is a retrieval stream, not a ranking term. Tags are still not embedded. `make measure-tags` compares the index without and with topic tags on a scratch Postgres pool; its numbers go in [retrieval-experiments.md](../retrieval-experiments.md). Rolling back `0037` restores the old function and trigger and rebuilds the index without tags. An older pod's writes run the new function (it lives in the database), which only adds terms, so the migration is expand-and-contract safe.
