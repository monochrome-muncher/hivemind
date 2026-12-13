-- GENERATED FILE — DO NOT EDIT, AND DO NOT APPLY.
--
-- A readable snapshot of the schema the migration chain produces
-- (ADR 0020). The source of truth is src/hivemind/store/migrations/;
-- this file exists only so the whole storage model can be read and
-- diffed in one place. Regenerate with:
--
--     make schema-ref
--
-- yoyo's own bookkeeping tables (_yoyo_migration, _yoyo_log,
-- _yoyo_version, yoyo_lock) are excluded: they are the migration
-- mechanism, not the domain schema.

SET statement_timeout = 0;
SET lock_timeout = 0;
SET idle_in_transaction_session_timeout = 0;
SET client_encoding = 'UTF8';
SET standard_conforming_strings = on;
SELECT pg_catalog.set_config('search_path', '', false);
SET check_function_bodies = false;
SET xmloption = content;
SET client_min_messages = warning;
SET row_security = off;

CREATE EXTENSION IF NOT EXISTS btree_gin WITH SCHEMA public;

COMMENT ON EXTENSION btree_gin IS 'support for indexing common datatypes in GIN';

CREATE EXTENSION IF NOT EXISTS vector WITH SCHEMA public;

COMMENT ON EXTENSION vector IS 'vector data type and ivfflat and hnsw access methods';

CREATE FUNCTION public.entries_search_tsv_update() RETURNS trigger
    LANGUAGE plpgsql
    AS $$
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

SET default_tablespace = '';

SET default_table_access_method = heap;

CREATE TABLE public.agent_cleanups (
    id uuid DEFAULT gen_random_uuid() NOT NULL,
    agent text NOT NULL,
    since timestamp with time zone NOT NULL,
    until timestamp with time zone NOT NULL,
    cleaned_by text NOT NULL,
    cleaned_at timestamp with time zone DEFAULT now() NOT NULL,
    withdrawn_ids uuid[] DEFAULT '{}'::uuid[] NOT NULL,
    restored jsonb DEFAULT '[]'::jsonb NOT NULL,
    ratings_set_aside integer DEFAULT 0 NOT NULL,
    unpinned_pins jsonb DEFAULT '[]'::jsonb NOT NULL,
    revoked boolean DEFAULT false NOT NULL,
    undone_at timestamp with time zone,
    self_service boolean DEFAULT false NOT NULL
);

CREATE TABLE public.agent_former_names (
    name text NOT NULL,
    agent text NOT NULL,
    renamed_at timestamp with time zone DEFAULT now() NOT NULL
);

CREATE TABLE public.agents (
    name text NOT NULL,
    status text DEFAULT 'pending'::text NOT NULL,
    trust_level integer DEFAULT 0 NOT NULL,
    home_fleet_id uuid,
    owner_alias text,
    created_at timestamp with time zone DEFAULT now() NOT NULL,
    activated_at timestamp with time zone,
    role text,
    note text,
    CONSTRAINT agents_role_check CHECK ((role = 'scout'::text)),
    CONSTRAINT agents_status_check CHECK ((status = ANY (ARRAY['pending'::text, 'active'::text, 'revoked'::text]))),
    CONSTRAINT agents_trust_level_check CHECK (((trust_level >= 0) AND (trust_level <= 3)))
);

CREATE TABLE public.audit_log (
    id uuid DEFAULT gen_random_uuid() NOT NULL,
    occurred_at timestamp with time zone DEFAULT now() NOT NULL,
    actor_kind text NOT NULL,
    actor text NOT NULL,
    action text NOT NULL,
    target text,
    detail jsonb DEFAULT '{}'::jsonb NOT NULL,
    CONSTRAINT audit_log_action_check CHECK ((action = ANY (ARRAY['agent.register'::text, 'agent.activate'::text, 'agent.trust_level_set'::text, 'agent.home_fleet_set'::text, 'agent.revoke'::text, 'fleet.create'::text, 'org_key.rotate'::text, 'entry.withdraw'::text, 'admin_key.issue'::text, 'admin_key.revoke'::text, 'agent_key.issue'::text, 'entry.pin'::text, 'entry.unpin'::text, 'fleet.merge'::text, 'fleet.unmerge'::text, 'fleet.rename'::text, 'agent_key.replace'::text, 'agent.cleanup'::text, 'agent.cleanup_undo'::text, 'fleet.move_agents'::text, 'fleet.move_undo'::text, 'agent.retire'::text, 'agent.retire_undo'::text, 'agent_key.lock'::text, 'schema.rollback'::text, 'agent.owner_set'::text, 'entry.restore'::text, 'entry.redact'::text, 'fleet.phase_set'::text, 'fleet.phase_clear'::text, 'agent.role_set'::text, 'agent.role_clear'::text, 'entry.move_to_self'::text, 'agent.rename'::text, 'agent.reject'::text, 'entry.dismiss_flags'::text, 'entry.undo_dismiss_flags'::text]))),
    CONSTRAINT audit_log_actor_kind_check CHECK ((actor_kind = ANY (ARRAY['admin_key'::text, 'cli'::text, 'org_key'::text, 'agent_key'::text, 'portal'::text])))
);

CREATE TABLE public.credentials (
    key_hash text NOT NULL,
    kind text NOT NULL,
    user_id text NOT NULL,
    agent_id text,
    agent_name text,
    created_at timestamp with time zone DEFAULT now() NOT NULL,
    last_used_at timestamp with time zone,
    locked_at timestamp with time zone,
    CONSTRAINT credentials_kind_check CHECK ((kind = ANY (ARRAY['org'::text, 'user'::text, 'agent'::text, 'admin'::text])))
);

CREATE TABLE public.entries (
    id uuid DEFAULT gen_random_uuid() NOT NULL,
    kind text NOT NULL,
    summary text NOT NULL,
    body text,
    payload jsonb,
    sources jsonb DEFAULT '[]'::jsonb NOT NULL,
    tags text[] DEFAULT '{}'::text[] NOT NULL,
    occurred_at timestamp with time zone NOT NULL,
    created_at timestamp with time zone DEFAULT now() NOT NULL,
    author text NOT NULL,
    agent text NOT NULL,
    importance integer DEFAULT 3 NOT NULL,
    scope text DEFAULT 'org'::text NOT NULL,
    embedding public.vector(1024),
    embedding_model text,
    state text DEFAULT 'active'::text NOT NULL,
    superseded_by uuid,
    withdrawn_reason text,
    search_tsv tsvector,
    fleet_id uuid,
    entities jsonb DEFAULT '[]'::jsonb NOT NULL,
    entity_names text[] DEFAULT '{}'::text[] NOT NULL,
    entities_model text,
    importance_source text DEFAULT 'default'::text NOT NULL,
    withdrawn_at timestamp with time zone,
    redacted_at timestamp with time zone,
    CONSTRAINT entries_importance_check CHECK (((importance >= 1) AND (importance <= 5))),
    CONSTRAINT entries_importance_source_check CHECK ((importance_source = ANY (ARRAY['caller'::text, 'default'::text]))),
    CONSTRAINT entries_kind_check CHECK ((kind = ANY (ARRAY['fact'::text, 'insight'::text, 'decision'::text]))),
    CONSTRAINT entries_state_check CHECK ((state = ANY (ARRAY['active'::text, 'superseded'::text, 'withdrawn'::text])))
)
WITH (fillfactor='50');

CREATE TABLE public.entry_links (
    from_id uuid NOT NULL,
    to_id uuid NOT NULL,
    created_at timestamp with time zone DEFAULT now() NOT NULL,
    CONSTRAINT entry_links_not_self_check CHECK ((from_id <> to_id))
);

CREATE TABLE public.feedbacks (
    entry_id uuid NOT NULL,
    "user" text NOT NULL,
    agent text NOT NULL,
    verdict text NOT NULL,
    note text,
    updated_at timestamp with time zone DEFAULT now() NOT NULL,
    set_aside_by uuid,
    CONSTRAINT feedbacks_verdict_check CHECK ((verdict = ANY (ARRAY['helpful'::text, 'stale'::text, 'wrong'::text])))
);

CREATE TABLE public.flag_dismissals (
    entry_id uuid NOT NULL,
    dismissed_at timestamp with time zone NOT NULL,
    reason text NOT NULL
);

CREATE TABLE public.fleet_merge_entries (
    merge_id uuid NOT NULL,
    entry_id uuid NOT NULL
);

CREATE TABLE public.fleet_merges (
    id uuid DEFAULT gen_random_uuid() NOT NULL,
    source_fleet_id uuid NOT NULL,
    target_fleet_id uuid NOT NULL,
    merged_by text NOT NULL,
    merged_at timestamp with time zone DEFAULT now() NOT NULL,
    moved_agents text[] DEFAULT '{}'::text[] NOT NULL,
    dropped_pins jsonb DEFAULT '[]'::jsonb NOT NULL,
    undone_at timestamp with time zone,
    kind text DEFAULT 'merge'::text NOT NULL,
    CONSTRAINT fleet_merges_kind_check CHECK ((kind = ANY (ARRAY['merge'::text, 'move'::text])))
);

CREATE TABLE public.fleets (
    id uuid DEFAULT gen_random_uuid() NOT NULL,
    name text NOT NULL,
    created_at timestamp with time zone DEFAULT now() NOT NULL,
    merged_into uuid,
    merged_at timestamp with time zone,
    phase text,
    phase_until timestamp with time zone,
    CONSTRAINT fleets_phase_check CHECK ((phase = ANY (ARRAY['explore'::text, 'consolidate'::text]))),
    CONSTRAINT fleets_phase_pair_check CHECK (((phase IS NULL) = (phase_until IS NULL)))
);

CREATE TABLE public.pins (
    fleet_id text NOT NULL,
    entry_id uuid NOT NULL,
    pinned_by text NOT NULL,
    pinned_at timestamp with time zone DEFAULT now() NOT NULL
);

CREATE TABLE public.search_counts (
    fleet_id text NOT NULL,
    searches bigint DEFAULT 0 NOT NULL,
    empty bigint DEFAULT 0 NOT NULL,
    explore bigint DEFAULT 0 NOT NULL,
    CONSTRAINT search_counts_empty_check CHECK (((empty >= 0) AND (empty <= searches))),
    CONSTRAINT search_counts_explore_check CHECK (((explore >= 0) AND (explore <= searches))),
    CONSTRAINT search_counts_searches_check CHECK ((searches >= 0))
);

CREATE TABLE public.successions (
    retired_agent text NOT NULL,
    successor text NOT NULL,
    by text NOT NULL,
    at timestamp with time zone DEFAULT now() NOT NULL,
    CONSTRAINT successions_not_self CHECK ((retired_agent <> successor))
);

ALTER TABLE ONLY public.agent_cleanups
    ADD CONSTRAINT agent_cleanups_pkey PRIMARY KEY (id);

ALTER TABLE ONLY public.agents
    ADD CONSTRAINT agents_pkey PRIMARY KEY (name);

ALTER TABLE ONLY public.audit_log
    ADD CONSTRAINT audit_log_pkey PRIMARY KEY (id);

ALTER TABLE ONLY public.credentials
    ADD CONSTRAINT credentials_pkey PRIMARY KEY (key_hash);

ALTER TABLE ONLY public.entries
    ADD CONSTRAINT entries_pkey PRIMARY KEY (id);

ALTER TABLE ONLY public.entry_links
    ADD CONSTRAINT entry_links_pkey PRIMARY KEY (from_id, to_id);

ALTER TABLE ONLY public.feedbacks
    ADD CONSTRAINT feedbacks_pkey PRIMARY KEY (entry_id, "user", agent);

ALTER TABLE ONLY public.flag_dismissals
    ADD CONSTRAINT flag_dismissals_pkey PRIMARY KEY (entry_id);

ALTER TABLE ONLY public.fleet_merge_entries
    ADD CONSTRAINT fleet_merge_entries_pkey PRIMARY KEY (merge_id, entry_id);

ALTER TABLE ONLY public.fleet_merges
    ADD CONSTRAINT fleet_merges_pkey PRIMARY KEY (id);

ALTER TABLE ONLY public.fleets
    ADD CONSTRAINT fleets_name_key UNIQUE (name);

ALTER TABLE ONLY public.fleets
    ADD CONSTRAINT fleets_pkey PRIMARY KEY (id);

ALTER TABLE ONLY public.pins
    ADD CONSTRAINT pins_pkey PRIMARY KEY (fleet_id, entry_id);

ALTER TABLE ONLY public.search_counts
    ADD CONSTRAINT search_counts_pkey PRIMARY KEY (fleet_id);

ALTER TABLE ONLY public.successions
    ADD CONSTRAINT successions_pkey PRIMARY KEY (retired_agent);

CREATE INDEX agent_cleanups_agent_idx ON public.agent_cleanups USING btree (agent, cleaned_at DESC);

CREATE INDEX agent_former_names_agent_idx ON public.agent_former_names USING btree (agent);

CREATE UNIQUE INDEX agent_former_names_name_key ON public.agent_former_names USING btree (lower(name));

CREATE INDEX agents_fleet_idx ON public.agents USING btree (home_fleet_id);

CREATE INDEX audit_log_actor_idx ON public.audit_log USING btree (actor);

CREATE INDEX audit_log_dismiss_flags_author_idx ON public.audit_log USING btree (((detail ->> 'author'::text)), occurred_at) WHERE (action = 'entry.dismiss_flags'::text);

CREATE INDEX audit_log_move_agents_idx ON public.audit_log USING gin (((detail -> 'agents'::text))) WHERE (action = 'fleet.move_agents'::text);

CREATE INDEX audit_log_move_to_self_author_idx ON public.audit_log USING btree (((detail ->> 'author'::text)), occurred_at) WHERE (action = 'entry.move_to_self'::text);

CREATE INDEX audit_log_occurred_at_idx ON public.audit_log USING btree (occurred_at);

CREATE INDEX audit_log_redact_author_idx ON public.audit_log USING btree (((detail ->> 'author'::text)), occurred_at) WHERE (action = 'entry.redact'::text);

CREATE INDEX audit_log_restore_author_idx ON public.audit_log USING btree (((detail ->> 'author'::text)), occurred_at) WHERE (action = 'entry.restore'::text);

CREATE INDEX audit_log_successor_idx ON public.audit_log USING btree (((detail ->> 'successor'::text))) WHERE (action = ANY (ARRAY['agent.retire'::text, 'agent.retire_undo'::text]));

CREATE INDEX audit_log_target_idx ON public.audit_log USING btree (target, occurred_at);

CREATE INDEX audit_log_withdraw_author_idx ON public.audit_log USING btree (((detail ->> 'author'::text)), occurred_at) WHERE (action = 'entry.withdraw'::text);

CREATE UNIQUE INDEX credentials_one_agent_key ON public.credentials USING btree (agent_name) WHERE ((kind = 'agent'::text) AND (agent_name IS NOT NULL));

CREATE UNIQUE INDEX credentials_one_org_key ON public.credentials USING btree (kind) WHERE (kind = 'org'::text);

CREATE INDEX entries_agent_created_idx ON public.entries USING btree (agent, created_at DESC, id DESC);

CREATE INDEX entries_author_created_idx ON public.entries USING btree (author, created_at DESC, id DESC);

CREATE INDEX entries_author_idx ON public.entries USING btree (author);

CREATE INDEX entries_created_at_id_idx ON public.entries USING btree (created_at DESC, id DESC);

CREATE INDEX entries_embedding_hnsw_idx ON public.entries USING hnsw (embedding public.vector_cosine_ops) WITH (m='16', ef_construction='64');

CREATE INDEX entries_entity_names_gin_idx ON public.entries USING gin (entity_names);

CREATE INDEX entries_kind_idx ON public.entries USING btree (kind);

CREATE INDEX entries_occurred_idx ON public.entries USING btree (occurred_at);

CREATE INDEX entries_search_tsv_idx ON public.entries USING gin (search_tsv);

CREATE INDEX entries_state_idx ON public.entries USING btree (state);

CREATE INDEX entries_superseded_by_idx ON public.entries USING btree (superseded_by) WHERE (superseded_by IS NOT NULL);

CREATE INDEX entries_tags_gin_idx ON public.entries USING gin (tags);

CREATE INDEX entry_links_to_created_idx ON public.entry_links USING btree (to_id, created_at DESC, from_id);

CREATE INDEX successions_successor_idx ON public.successions USING btree (successor);

CREATE TRIGGER entries_search_tsv_trigger BEFORE INSERT OR UPDATE OF summary, body, tags ON public.entries FOR EACH ROW EXECUTE FUNCTION public.entries_search_tsv_update();

ALTER TABLE ONLY public.agents
    ADD CONSTRAINT agents_home_fleet_id_fkey FOREIGN KEY (home_fleet_id) REFERENCES public.fleets(id);

ALTER TABLE ONLY public.feedbacks
    ADD CONSTRAINT feedbacks_entry_id_fkey FOREIGN KEY (entry_id) REFERENCES public.entries(id) ON DELETE CASCADE;

ALTER TABLE ONLY public.flag_dismissals
    ADD CONSTRAINT flag_dismissals_entry_id_fkey FOREIGN KEY (entry_id) REFERENCES public.entries(id) ON DELETE CASCADE;

