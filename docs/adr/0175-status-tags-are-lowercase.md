# Status tags are lowercase

Builds on [ADR 0172](0172-tags-in-the-keyword-index.md) (status tags and topic tags) and [ADR 0174](0174-tag-directory-for-people.md) (the tag directory). The migration follows [ADR 0020](0020-versioned-migrations-with-rollback-and-an-advisory-lock.md).

Status: Accepted.

## Context

Every place that reads a status tag compared it as exact lowercase text: the `unverified` filter and the health counts, the open-question counts, the keyword index (0037) and the tag directory. A memory tagged `Open-Question` or `Unverified` was therefore treated as a topic tag. It was not unverified for the filter, it was indexed for keyword search, and it showed as a row in the tag directory.

## Decision

1. **A status tag is stored in lowercase, whatever case the agent gave it.** `canonical_tags` (`hivemind/domain/tags.py`) lowercases a tag whose lowercase form is a status tag. `EntryDraft` applies it when it is built, so every entry that is written goes through it, in both stores.
2. **Topic tags keep the case they were given.** `Postgres` and `postgres` stay two tags, as before. Only status tags are merged.
3. **A status tag is kept once, at its first position.** `UNVERIFIED` and `unverified` on one entry become one `unverified`, and so do two copies of `unverified`. Repeated topic tags are left as they are, so nothing changes for them.
4. **Tag filters are canonical too.** `EntryFilters` applies the same function, so filtering by `Unverified` finds the entries tagged `unverified`, in `MemoryStore` and in the SQL filter alike.
5. **The database applies the rule too.** Migration `0038` extends the `search_tsv` trigger function (0037), which already fires on an insert and on an update of `tags`, so that it first sets `NEW.tags` to the canonical array. The api and the mcp-http runner roll out separately (ADR 0020), so for a while a pod from before the release can still write `Open-Question`; the database lowercases it. Status tags are matched with the `"C"` collation, because they are ASCII and a locale's `lower()` treats some other characters differently from Python.
6. **Migration `0038` also rewrites the rows already stored**, only those that hold a status tag in a case other than lowercase (`SET tags = tags` fires the trigger). The same update leaves those rows out of the keyword index. Any later write to the tags of another row goes through the function. Redacted rows have no tags and are untouched.

## Consequences

An agent that wrote `Open-Question` now gets what it meant. The tags a reader sees on an entry show the lowercase spelling, not the one that was written. The rollback puts the 0037 function back and rewrites no tag: the lowercase tags are valid under the old code, and the original spelling cannot be recovered (ADR 0020, decision 2). `schema.sql` shows the new function body.
