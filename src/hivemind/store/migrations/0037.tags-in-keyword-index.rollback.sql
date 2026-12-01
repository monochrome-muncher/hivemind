-- Rollback (ADR 0020): the keyword index goes back to the summary (A) and the
-- body (B), and the `search_tsv` of every live row that has a topic tag is rebuilt
-- without it (the other rows never held one). Redacted rows keep their NULL.
SET LOCAL lock_timeout = '5s';
CREATE OR REPLACE FUNCTION entries_search_tsv_update() RETURNS trigger
LANGUAGE plpgsql AS $$
BEGIN
    NEW.search_tsv :=
        setweight(to_tsvector('english', coalesce(NEW.summary, '')), 'A') ||
        setweight(to_tsvector('english', coalesce(NEW.body, '')), 'B');
    RETURN NEW;
END;
$$;
DROP TRIGGER IF EXISTS entries_search_tsv_trigger ON entries;
CREATE TRIGGER entries_search_tsv_trigger
    BEFORE INSERT OR UPDATE OF summary, body ON entries
    FOR EACH ROW EXECUTE FUNCTION entries_search_tsv_update();
UPDATE entries SET summary = summary
WHERE redacted_at IS NULL
  AND EXISTS (SELECT 1 FROM unnest(tags) AS tag WHERE tag <> ALL (ARRAY['unverified', 'alternative', 'open-question', 'anomaly', 'dead-end', 'security-finding']));
