-- ADR 0175: status tags are lowercase. The write path lowercases them
-- (`canonical_tags` in `hivemind/domain/tags.py`), so a memory tagged
-- `Open-Question` or `UNVERIFIED` was never "unverified" or "open-question"
-- for the filters and the health counts, was indexed by the keyword search
-- (0037 leaves out the status tags only in lowercase) and showed in the tag
-- directory.
--
-- The rule: each status tag becomes lowercase, a status tag is kept once, at
-- its first position, and every other tag keeps its case and its place. The
-- database applies it too, in the `search_tsv` trigger function (0037), which
-- now sets `NEW.tags` before it builds the index. A pod from before the release
-- (the api and the mcp-http runner roll out separately, ADR 0020) can then not
-- store a mixed-case status tag. The trigger itself is unchanged: it already
-- fires on an insert and on an update of `tags`.
--
-- The backfill touches only rows that hold a status tag in a case other than
-- lowercase; any later write to the tags of another row goes through the same
-- function. `SET tags = tags` fires the trigger, which rewrites the tags and
-- rebuilds `search_tsv` without the status tags. Redacted rows have no tags and
-- are skipped.
--
-- Comparisons use the "C" collation: the status tags are ASCII, and Python's
-- `str.lower()` and a locale's `lower()` differ on other text (`İ`).
-- The list is `STATUS_TAGS`; `tests/unit/test_status_tags.py` keeps the two equal.
--
-- ADR 0020 expand-and-contract: no column or index changes, a function body and
-- data. An older pod reads the lowercase tags as it always read them.
SET LOCAL lock_timeout = '5s';
CREATE OR REPLACE FUNCTION entries_search_tsv_update() RETURNS trigger
LANGUAGE plpgsql AS $$
DECLARE
    status_tags CONSTANT text[] :=
        ARRAY['unverified', 'alternative', 'open-question', 'anomaly', 'dead-end', 'security-finding'];
BEGIN
    NEW.tags := ARRAY(
        SELECT t.canonical
        FROM (
            SELECT u.ordinality,
                   CASE WHEN lower(u.tag COLLATE "C") = ANY (status_tags)
                        THEN lower(u.tag COLLATE "C") ELSE u.tag END AS canonical
            FROM unnest(NEW.tags) WITH ORDINALITY AS u(tag, ordinality)
        ) AS t
        WHERE t.canonical <> ALL (status_tags)
           OR t.ordinality = (
                SELECT min(w.ordinality)
                FROM unnest(NEW.tags) WITH ORDINALITY AS w(tag, ordinality)
                WHERE lower(w.tag COLLATE "C") = t.canonical
           )
        ORDER BY t.ordinality
    );
    NEW.search_tsv :=
        setweight(to_tsvector('english', coalesce(NEW.summary, '')), 'A') ||
        setweight(to_tsvector('english', coalesce(NEW.body, '')), 'B') ||
        setweight(to_tsvector('english', array_to_string(ARRAY(
            SELECT tag FROM unnest(NEW.tags) AS tag WHERE tag <> ALL (status_tags)
        ), ' ')), 'C');
    RETURN NEW;
END;
$$;
UPDATE entries SET tags = tags
WHERE redacted_at IS NULL
  AND EXISTS (
    SELECT 1 FROM unnest(tags) AS tag
    WHERE tag <> lower(tag COLLATE "C")
      AND lower(tag COLLATE "C") = ANY (ARRAY['unverified', 'alternative', 'open-question', 'anomaly', 'dead-end', 'security-finding'])
  );
