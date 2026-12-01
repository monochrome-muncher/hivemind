-- ADR 0172: the keyword index holds an entry's topic tags, at weight C, below
-- the summary (A) and the body (B). A tag that names a system the text only
-- describes ("pgbouncer" on a note that says "the connection pooler") is now
-- found by a keyword search for it.
--
-- The status tags (`unverified`, `alternative`, `open-question`, `anomaly`,
-- `dead-end`, `security-finding`) describe a memory's state, not its topic, so
-- they are left out: a search for "open question" must not return every entry
-- tagged so. The list is `STATUS_TAGS` in `hivemind/domain/tags.py`;
-- `tests/unit/test_status_tags.py` keeps the two equal.
--
-- The trigger now also fires on a change of `tags`. Redaction (ADR 0125) still
-- empties the tags and then sets `search_tsv` to NULL, so a redacted memory
-- stays out of the index; the backfill skips redacted rows for the same reason.
--
-- ADR 0020 expand-and-contract: the column and the index are unchanged, only
-- the function body and the trigger's column list. An older pod's write runs the
-- new function (it lives in the database), which only adds terms. The backfill
-- rewrites `search_tsv` of every row once (`SET summary = summary` fires the
-- trigger without changing the text); at current sizes that takes seconds.
SET LOCAL lock_timeout = '5s';
CREATE OR REPLACE FUNCTION entries_search_tsv_update() RETURNS trigger
LANGUAGE plpgsql AS $$
BEGIN
    NEW.search_tsv :=
        setweight(to_tsvector('english', coalesce(NEW.summary, '')), 'A') ||
        setweight(to_tsvector('english', coalesce(NEW.body, '')), 'B') ||
        setweight(to_tsvector('english', array_to_string(ARRAY(
            SELECT tag FROM unnest(NEW.tags) AS tag
            WHERE tag <> ALL (ARRAY['unverified', 'alternative', 'open-question', 'anomaly', 'dead-end', 'security-finding'])
        ), ' ')), 'C');
    RETURN NEW;
END;
$$;
DROP TRIGGER IF EXISTS entries_search_tsv_trigger ON entries;
CREATE TRIGGER entries_search_tsv_trigger
    BEFORE INSERT OR UPDATE OF summary, body, tags ON entries
    FOR EACH ROW EXECUTE FUNCTION entries_search_tsv_update();
UPDATE entries SET summary = summary WHERE redacted_at IS NULL;
