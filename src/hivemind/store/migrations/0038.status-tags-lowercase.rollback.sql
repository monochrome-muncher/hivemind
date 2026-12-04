-- Rollback (ADR 0020): the trigger function goes back to the 0037 body, which
-- leaves tags as written. No tag is rewritten: the lowercase status tags are
-- valid under the old code, and the original spelling cannot be recovered.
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
