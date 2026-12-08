# Architecture decision records

Each ADR records one decision and why it was made. ADRs are history: a
later decision never edits an earlier one, it supersedes or amends it,
and the earlier ADR gets a status note at the top pointing forward.
SPEC.md says what the system does today; read the ADR for the reason.

To add one: next free number, a `NNNN-short-slug.md` file, and the
matching SPEC.md change in the same PR (see AGENTS.md, Rules). `0038`
is unused.

| ADR | Decision | Status |
|---|---|---|
| [0001](0001-append-only-entries-with-explicit-supersession.md) | Append-only entries with explicit supersession | Accepted; amended by 0124 (an admin can restore a withdrawn memory), 0125 (an admin can redact a withdrawn memory) and 0145 (a fleet memory can be moved to `self`) |
| [0002](0002-flat-org-wide-pool-with-scope-tag.md) | Flat org-wide pool with a scope tag | Superseded by 0011 |
| [0003](0003-kill-switch-is-client-side.md) | The kill switch is client-side | Amended by 0035 |
| [0004](0004-explicit-writes-only-no-passive-capture.md) | Explicit writes only (no passive capture in v1) | Accepted |
| [0005](0005-fixed-dimension-pgvector-with-operator-configured-embeddings.md) | Fixed-dimension pgvector with operator-configured embeddings | Amended by 0015, 0097 |
| [0006](0006-hybrid-rrf-retrieval-no-knowledge-graph.md) | Hybrid retrieval: RRF fusion of BM25 + dense, no knowledge graph in v1 | Amended by 0022, 0025, 0047, 0048, 0049 |
| [0007](0007-single-postgres-node-docker-compose-self-hosted.md) | One Postgres node, docker-compose, self-hosted per org | Superseded by 0026 |
| [0008](0008-per-user-keys-plus-agent-scoped-sub-keys.md) | Per-user keys plus agent-scoped sub-keys, no OAuth in v1 | Superseded by 0012 |
| [0009](0009-pg-backed-mcp-runner-with-per-agent-credentials.md) | Postgres-backed MCP runner with per-agent credentials | Amended by 0012, 0042 |
| [0010](0010-hostable-multi-agent-streamable-http-mcp-runner-with-per-request-credentials.md) | Hostable, multi-agent streamable-HTTP MCP runner with per-request credentials | Amended by 0026, 0042 |
| [0011](0011-fleets-and-trust-levels.md) | Fleets and trust levels: home-fleet scoping with a four-level privilege ladder | Accepted; amended by 0107, 0109, 0112, 0113, 0122 |
| [0012](0012-shared-org-key-with-admin-issued-agent-keys.md) | Shared org key with admin-issued agent keys | Partly superseded by 0031, 0039 |
| [0013](0013-forward-migration-path-with-schema-migrations-tracking.md) | Forward-migration path: idempotent re-apply + schema_migrations tracking | Superseded by 0020 |
| [0014](0014-bounded-retries-on-the-embedder-call.md) | Bounded retries on the embedder call | Amended by 0041 |
| [0015](0015-default-embedding-dimension-1024-with-loud-dim-mismatch-guard.md) | Default embedding dimension 1024, with a loud dim-mismatch guard | Accepted |
| [0016](0016-write-time-entity-extraction-facets-best-effort-optional-extractor.md) | Write-time entity extraction: best-effort, optional, schema-validated | Amended by 0021, 0041, 0130, 0131, 0133 |
| [0017](0017-environment-profile-dotenv-files-selected-by-environment.md) | Environment-profile dotenv files, selected by ENVIRONMENT | Accepted |
| [0018](0018-entrypoint-owned-idempotent-migration.md) | Entrypoint-owned idempotent migration (replaces the k8s initContainer) | Mechanism now 0020 |
| [0019](0019-unauthenticated-orchestrator-probe-endpoints.md) | Unauthenticated orchestrator probe endpoints | Partly superseded by 0037 |
| [0020](0020-versioned-migrations-with-rollback-and-an-advisory-lock.md) | Versioned migrations with rollback, guarded by a Postgres advisory lock | Amended by 0025, 0119; dim guard note |
| [0021](0021-embedded-text-budget-in-whitespace-words-not-model-tokens.md) | The embedded-text budget is counted in whitespace words, not model tokens | Amended by 0040 |
| [0022](0022-recency-floor-so-match-quality-is-the-sort-key.md) | A floor under the recency factor, so match quality is the sort key | Amended by 0023, 0070, 0071, 0072, 0073, 0088, 0103 |
| [0023](0023-recency-floor-gets-a-spelling-for-no-floor.md) | `HIVEMIND_RECENCY_FLOOR` gets an explicit spelling for "no floor" | Accepted |
| [0024](0024-reject-unknown-hivemind-env-vars.md) | Reject unknown `HIVEMIND_*` environment variables | Partly superseded by 0032 |
| [0025](0025-hnsw-vector-index-approximate-nearest-neighbours.md) | An HNSW index on `entries.embedding`: approximate, not exact, nearest neighbours | Accepted |
| [0026](0026-two-app-tier-replicas-for-availability.md) | Two app-tier replicas per runner, for availability — not throughput | Accepted |
| [0027](0027-audit-log-of-admin-actions.md) | An append-only audit log of admin actions, with two actor kinds | Amended by 0028, 0046, 0076, 0095, 0119, 0141 |
| [0028](0028-revoked-agent-status-and-an-activation-guard.md) | A `revoked` agent status, and activation only from `pending` or `revoked` | Refined by 0039; note on 0108 (replace a key in one step) |
| [0029](0029-admin-panel-runner-with-a-browser-held-key.md) | The admin panel: a static UI and an allowlisted proxy, with the key held in the browser | Amended by 0080, 0091; the agent portal (0095) is built the same way |
| [0030](0030-hive-whoami-lets-an-agent-see-its-own-standing.md) | `hive_whoami`: an agent can read its own standing | Accepted; amended by 0113, 0114 |
| [0031](0031-one-key-per-request-and-what-org-key-rotation-stops.md) | One key per request; rotating the org key closes registration, nothing more | Refined by 0039 |
| [0032](0032-unknown-hivemind-env-vars-warn-by-default.md) | Unknown `HIVEMIND_*` variables warn by default; failing is opt-in | Accepted |
| [0033](0033-server-enforced-reads-provenance-and-supersession-scope.md) | Reads by id, write provenance and supersession are enforced by the server | Amended by 0040, 0060, 0113 |
| [0034](0034-supersession-targets-must-be-active.md) | A supersession target must be active | Accepted; amended by 0113 |
| [0035](0035-incognito-sessions.md) | Incognito sessions: one signal, the harness's own off switch, and marked local notes | Accepted |
| [0036](0036-foreign-entries-use-dont-relay.md) | Foreign entries: use, don't relay — an agent rule, not a server rule | Accepted |
| [0037](0037-readiness-is-shallow-the-database-probe-is-separate.md) | Readiness is shallow; the database probe is a separate endpoint | Accepted |
| [0039](0039-key-lifecycle-is-atomic-and-registration-is-owned.md) | Key lifecycle is atomic, keys are unique by schema, and a registration is owned by its alias | Accepted |
| [0040](0040-input-bounds-and-agent-name-rules.md) | Input bounds, NUL rejection and agent-name rules | Amended by 0045, 0159 (a name an agent left in a rename stays reserved) |
| [0041](0041-provider-call-deadline-jitter-and-typed-embedder-errors.md) | Provider calls: an overall deadline, jittered backoff, and typed embedder errors | Amended by 0048 |
| [0042](0042-mcp-credential-is-reverified-per-call-and-fails-closed.md) | The MCP credential is re-verified on every call and a missing one fails closed | Accepted |
| [0043](0043-entries-are-untrusted-data.md) | Entries are untrusted data: framing in the instructions and the skill, not in the payload | Accepted |
| [0044](0044-key-bootstrap-writes-the-secret-directly.md) | The first-run key bootstrap writes the Kubernetes Secret itself | Accepted |
| [0045](0045-agent-names-are-unique-ignoring-case.md) | Agent names are unique ignoring case | Accepted; amended by 0159 (former names are reserved too) |
| [0046](0046-registrations-are-audited.md) | Registrations are audited | Accepted |
| [0047](0047-keyword-stream-matches-any-term.md) | The keyword stream matches any query term | Amended by 0049 |
| [0048](0048-search-falls-back-to-keywords-when-the-embedder-is-down.md) | Search falls back to keywords when the embedder is down | Accepted |
| [0049](0049-keyword-stream-matches-at-most-16-terms.md) | The keyword stream matches at most 16 distinct query terms | Accepted |
| [0050](0050-prometheus-scrape-endpoint.md) | The REST runner serves a Prometheus scrape endpoint | Amended by 0069, 0104 |
| [0051](0051-feedback-is-readable.md) | Feedback is readable by the entry's audience | Amended by 0064, 0102 |
| [0052](0052-writes-report-the-nearest-entries.md) | Writes report the nearest existing entries | Amended by 0077, 0087 |
| [0053](0053-feedback-on-several-entries-at-once.md) | Feedback on several entries at once | Amended by 0065 |
| [0054](0054-a-flagged-filter-for-entries-reported-stale-or-wrong.md) | A `flagged` filter for entries reported stale or wrong | Accepted |
| [0055](0055-read-several-entries-in-one-call.md) | Read several entries in one call | Amended by 0059 |
| [0056](0056-count-searches-that-find-nothing.md) | Count searches that find nothing | Accepted |
| [0057](0057-see-also-links-between-entries.md) | "See also" links between entries | Accepted |
| [0058](0058-pinned-fleet-briefing.md) | A pinned briefing per fleet | Amended by 0076, 0096; touched by 0107 |
| [0059](0059-batch-reads-use-a-fixed-number-of-store-reads.md) | Batch reads use a fixed number of store reads | Accepted |
| [0060](0060-the-admin-key-writes-self-or-org-entries.md) | The admin key writes `self` or `org` entries | Amended by 0066, 0113 |
| [0061](0061-vector-search-needs-positive-similarity.md) | Vector search needs a positive similarity | Amended by 0062 |
| [0062](0062-a-similarity-threshold-for-the-vector-stream.md) | A similarity threshold for the vector stream | Accepted; default amended by 0100 |
| [0063](0063-feedback-quality-by-consensus-share.md) | Feedback quality by consensus share | Amended by 0070, 0106 |
| [0064](0064-corrections-stay-visible-in-recent-feedback.md) | Corrections stay visible in an entry's recent feedback | Accepted |
| [0065](0065-an-author-cannot-rate-its-own-entry.md) | An author cannot rate its own entry | Accepted; amended by 0113 |
| [0066](0066-the-admin-key-has-one-feedback-vote.md) | The admin key has one feedback vote per entry | Accepted |
| [0067](0067-a-revoked-agents-feedback-no-longer-counts.md) | A revoked agent's feedback no longer counts | Accepted; extended by 0111 (a cleanup sets ratings aside) |
| [0068](0068-rater-flag-confirmation-metric.md) | Count the flags a later supersession confirmed | Extended by 0075 |
| [0069](0069-cache-the-entry-scan-behind-the-usage-report.md) | Cache the entry scan behind the usage report | Extended by 0075 |
| [0070](0070-one-capped-budget-for-social-signals.md) | One capped budget for social signals | Amended by 0071, 0072, 0073, 0088, 0103, 0106 |
| [0071](0071-a-confirmation-can-restart-the-recency-clock.md) | A confirmation can restart the recency clock | Superseded by 0103 |
| [0072](0072-recency-profile-per-kind.md) | A recency profile per kind | Superseded by 0103; was amended by 0073 |
| [0073](0073-a-recency-hint-on-search.md) | A recency hint on search | Accepted; on by default since 0101; amended by 0103 |
| [0074](0074-group-unlinked-versions-at-read-time.md) | Group unlinked versions at read time | Accepted (off by default) |
| [0075](0075-fleet-health-metrics.md) | Fleet health metrics: admin-only and observation-only | Extended by 0089, 0142 |
| [0076](0076-pin-integrity.md) | Pin integrity: audited pins and "changed since pinned" | Amended by 0079, 0096 |
| [0077](0077-write-check-mode-and-warnings.md) | Writes can be checked first, and answer with advisory warnings | Amended by 0087, 0099, 0134, 0147, 0152, 0157 |
| [0078](0078-explore-search.md) | Opt-in explore search | Accepted |
| [0079](0079-feedback-dates-on-the-database-clock.md) | Feedback is dated by the store's clock | Accepted |
| [0080](0080-admin-memory-browser-and-activity.md) | The admin panel can read memories and show activity | Extended by 0090, 0092, 0093, 0136 (search as an agent), 0137 (explain ranking); amended by 0124 (restore), 0140 (filters) |
| [0081](0081-upstream-changed-on-hits.md) | A hit shows when an entry it links to changed | Accepted; decision 8 amended by 0154 |
| [0082](0082-dev-mode-credentials-sit-at-trust-level-zero.md) | Dev-mode credentials sit at trust level 0 when the pool requires stored keys | Accepted (off by default) |
| [0083](0083-the-entry-read-path-is-serviced.md) | The entry-read path is serviced | Accepted |
| [0084](0084-the-wire-contract-is-single-sourced-and-the-usage-report-is-typed.md) | The wire contract is single-sourced, and the usage report is typed | Accepted |
| [0085](0085-the-mcp-package-splits-into-contract-server-and-runners.md) | The MCP package splits into contract, server assembly, and runners | Accepted; write guidance amended by 0146 |
| [0086](0086-key-hashes-stay-sha-256.md) | Key hashes stay SHA-256 (the KDF upgrade is held) | Accepted |
| [0087](0087-near-duplicate-write-warning.md) | A write warns when its nearest entry is a near-duplicate | Accepted; skill line amended by 0154 |
| [0088](0088-narrow-importance.md) | A narrower importance factor, so one importance step stays below the peer cap | Accepted |
| [0089](0089-owner-level-rating-metrics.md) | Owner-level rating metrics: sibling verdicts and owner concentration | Accepted; admin-only, observation-only |
| [0090](0090-admin-feedback-log.md) | The admin panel shows who rated what | Accepted; admin-only, observation-only |
| [0091](0091-admin-panel-shared-front-end-modules.md) | The admin panel's generic modules know nothing about the admin | Accepted |
| [0092](0092-admin-fleet-pins.md) | The admin panel shows each fleet's pins | Accepted; admin-only, read-only; withdrawn pins left out per 0096 |
| [0093](0093-admin-flag-backlog.md) | The admin panel lists the flag backlog, oldest flag first | Accepted; admin-only, observation-only |
| [0094](0094-admin-csv-export.md) | The admin panel exports its lists as CSV | Accepted; front end only |
| [0095](0095-agent-portal.md) | The agent portal: a browser front end for agent-key holders | Accepted; amended by 0113, 0114, 0115, 0116, 0117, 0118, 0138 (relied on), 0139 (explain ranking), 0140 (filters), 0165 (fleet activity); extended by 0123 (history) |
| [0096](0096-contributors-pin.md) | Contributors pin, three pins each, and a withdrawn entry leaves the briefing | Accepted; amended by 0113; touched by 0107 |
| [0097](0097-query-instruction-for-instruction-aware-embedders.md) | A query instruction for instruction-aware embedders, on the query side only | Accepted; on by default, empty value turns it off |
| [0098](0098-relied-on-changed-list-filter.md) | A `relied_on_changed` filter for entries an agent rated helpful that have since changed | Accepted; display and filter only |
| [0099](0099-answers-open-question-warning.md) | A write warns when it may answer an open question | Accepted; advisory only, floor 0.70 provisional |
| [0100](0100-vector-similarity-cut-off-on-by-default.md) | The vector similarity cut-off is on by default | Accepted; 0.45, empty value turns it off |
| [0101](0101-recency-hint-on-by-default.md) | The recency hint is on by default | Accepted; amends 0073, `HIVEMIND_RECENCY_HINT=false` turns it off |
| [0102](0102-trim-search-hit-score-and-empty-feedback.md) | Search hits round `score` and omit all-zero `feedback` | Accepted; display only, ranking unchanged |
| [0103](0103-remove-confirmation-clock-and-per-kind-recency.md) | Remove the confirmation clock and the recency profile per kind | Accepted; supersedes 0071 and 0072, amended by 0106, default ranking unchanged |
| [0104](0104-mcp-runner-serves-process-metrics.md) | The MCP HTTP runner serves per-process metrics | Accepted; amends 0050, no usage series, `sum` across api and mcp; tool-call labels amended by 0161 |
| [0105](0105-mcp-hive-write-sources-schema-typed.md) | The MCP `hive_write` `sources` schema is typed, validated leniently | Accepted; schema-only, keeps structured `invalid_input` |
| [0106](0106-confirmation-halves-older-flags.md) | A confirmation newer than every flag halves those flags | Accepted; amends 0063, 0070, 0103 (I3, new I7), `HIVEMIND_CONFIRMATION_HALVES_FLAGS=false` turns it off |
| [0107](0107-fleet-merge.md) | Merge fleets into one home fleet | Accepted; amends 0011, touches 0058 and 0096, migration 0017, admin only, undoable; extended by 0112, speed amended by 0126 |
| [0108](0108-replace-an-agent-key.md) | Replace an agent's key | Accepted; amends 0028, touches 0012, 0027 and 0039, amended by 0117, migration 0020, admin only, old key dies at once |
| [0109](0109-rename-a-fleet.md) | Rename a fleet | Accepted; amends 0011 (no rename), migration 0019, admin only, audited `fleet.rename` |
| [0110](0110-agent-key-last-use.md) | An agent key records its last use | Accepted; amended by 0114, migration 0021, `credentials.last_used_at` (written at most hourly), `HIVEMIND_IDLE_AGENT_DAYS`, observation only |
| [0111](0111-agent-cleanup.md) | Clean up after a bad agent | Accepted; extends 0067, follows 0107, migration 0022, admin only, undoable; amended by 0118 |
| [0112](0112-move-agents-with-their-memories.md) | Move agents with their memories (fleet split) | Accepted; amends 0011, builds on 0107, migration 0023, admin only, undoable; speed amended by 0126 |
| [0113](0113-retire-an-agent-with-a-successor.md) | Retire an agent with a successor | Accepted; amends 0011, 0030, 0033, 0034, 0060, 0065, 0095, 0096, migration 0024, admin only, undoable |
| [0114](0114-key-last-used-in-whoami-and-the-portal-home.md) | An agent sees when its own key was last used | Accepted; amends 0110, 0030, 0095, `key_last_used_at` in `whoami`, a status card on the portal home, no migration |
| [0115](0115-portal-needs-attention.md) | The portal lists the agent's flagged memories on a "Needs attention" page | Accepted; amends 0095, builds on 0093 and 0113, `GET /v1/portal/flagged`, no migration |
| [0116](0116-pin-and-unpin-from-the-portal.md) | Pin and unpin from the agent portal | Accepted; amends 0095, builds on 0058, 0076, 0096, no migration, agent key only |
| [0117](0117-lock-your-own-key-from-the-portal.md) | Lock the agent's own key from the portal | Accepted; amends 0095, 0108, migration 0025, agent key only, audited `agent_key.lock`, cleared by Replace key |
| [0118](0118-agent-cleans-up-its-own-work.md) | An agent cleans up its own work from the portal | Accepted; amends 0095, 0111, builds on 0113, migration 0026, agent key only, undoable |
| [0119](0119-rollbacks-do-not-silently-erase-the-audit-log.md) | Rollbacks do not silently erase the audit log | Accepted; amends 0020, 0027, migration 0027, `hivemind-migrate --rollback` refuses without `--discard-audit-rows` / `--revive-revoked-keys` / `--unlock-locked-keys`, audited `schema.rollback` |
| [0120](0120-admin-creates-an-agent-for-its-owner.md) | An admin creates an agent for its owner | Accepted; amended by 0122; touches 0012, 0029, 0039, 0046, `POST /v1/admin/agents` and the panel's New agent, no migration, audited as `agent.register` + `agent.activate` |
| [0121](0121-overview-needs-you-row.md) | The Overview opens with a "Needs you" row | Accepted; touches 0029, 0093, 0110, 0117, admin panel only (new `needs.js`, Agents page filters in the hash), no new endpoint, no migration |
| [0122](0122-admin-corrects-an-agents-owner-alias.md) | An admin corrects an agent's owner alias | Accepted; amended by 0159 (the name can be renamed too); amends 0011, 0120, `PATCH /v1/admin/agents/{name}` gains `owner_alias`, migration 0029, audited `agent.owner_set`, stats follow because the alias lives only on the agent row |
| [0123](0123-agent-history.md) | One agent's history, in the admin panel and in the agent portal | Accepted; builds on 0027, 0095, 0113, 0118, migration 0030 (audit-log indexes), audit-log `target` and `subject` filters, `GET /v1/portal/history`, agent key only, the admin is never named; amended by 0159 (former names count as the agent) |
| [0124](0124-admin-restores-a-withdrawn-memory.md) | The admin restores one withdrawn memory | Accepted; amends 0001, 0080, migration 0031, `POST /v1/admin/entries/{id}/restore`, audited `entry.restore`, pins not restored, refuses cleanup withdrawals and chain conflicts |
| [0125](0125-redact-a-withdrawn-memory.md) | Redact a withdrawn or superseded memory that holds a secret | Accepted; amends 0001, migration 0032, `POST /v1/admin/entries/{id}/redact`, admin only, irreversible, audited `entry.redact`, no undo path may reactivate a redacted memory |
| [0126](0126-no-index-on-entries-fleet-id-so-fleet-moves-are-hot.md) | No index on `entries.fleet_id`, so fleet moves are HOT updates | Accepted; amends 0107 and 0112, migration 0028, `entries` fillfactor 50, optional `VACUUM FULL entries` in the runbook |
| [0127](0127-find-a-memory-by-id.md) | Find a memory by id in the admin panel and the agent portal | Accepted; builds on 0033, 0080, 0095, front end only, the portal reads with the agent key's visibility, a missing and an unreadable id look the same |
| [0128](0128-feedback-reply-hints-when-the-reporter-may-supersede.md) | The feedback reply says when the reporter may supersede the entry | Accepted; builds on 0033, 0053, 0060, `FeedbackOutcome.may_supersede`, REST `may_supersede`, MCP `fix` only when true, never for `helpful` or the admin key, no always-on text |
| [0129](0129-entries-in-english-replies-in-the-users-language.md) | Entries are written in English; replies stay in the user's language | Accepted; builds on 0043, 0085, `hive_write` description, server `instructions` and skill text only; amended by 0134 (server-side `not_english` warning), paid for inside the 18,000 B always-on budget |
| [0130](0130-extractor-prompt-defines-kinds-and-name-rules-with-worked-examples.md) | The extractor prompt defines the kinds and how to write names, with worked examples | Accepted; amends 0016, builds on 0043, prompt and examples in `extractor.py` only, no schema or response change, no backfill (amended by 0131, 0133) |
| [0131](0131-operator-run-entity-re-extraction.md) | An operator-run command re-extracts the entity facets of stored entries | Accepted; amends 0016 and 0130, follows 0005, `hivemind-reextract` (`HIVEMIND_RUNNER=reextract`), dry run unless `--apply`, resumable batches, facet columns only, no clearing without `--allow-clear`, redacted entries skipped, no migration, no audit row |
| [0132](0132-plugin-update-skill-checks-drift-against-the-latest-release.md) | The plugin's update skill checks for drift against the latest release | Accepted; builds on 0085, a third skill `hivemind-update` loaded on demand, one update file per harness, `hivemind-drift.sh` compares by content with the newest `vX.Y.Z` tag, reads only, never runs fetched code, no session-start network check |
| [0133](0133-opt-in-structured-output-for-entity-extraction.md) | Entity extraction can ask the endpoint for structured output (opt-in) | Accepted; amends 0016 and 0130, `HIVEMIND_EXTRACTOR_STRUCTURED_OUTPUT` off by default, `response_format` JSON schema with an `{"entities": [...]}` root, one plain retry and a per-process fallback when the endpoint answers 400 or 422 |
| [0134](0134-not-english-write-warning.md) | A write warns when the entry is not in English | Accepted; amends 0077 and 0129, advisory `not_english` code from a function-word count, every scope, writes and checks, no library, no always-on text |
| [0135](0135-offboard-an-owner.md) | Offboard an owner | Accepted; builds on 0012, 0113 and 0122, `POST /v1/admin/owners/{alias}/offboard` (`retire` to a successor or `revoke`, `dry_run` required), one transaction, per-agent `agent.retire` / `agent.revoke` rows with `offboarded_owner`, the admin panel's owner page, no migration |
| [0136](0136-admin-search-as-an-agent.md) | The admin can search as an agent | Accepted; extends 0080, builds on 0011, 0056 and 0113, `as_agent` on `POST /v1/admin/search` runs the agent's own visibility and ranking, `Authenticator.credential_for_agent` builds its credential without a key, 404 `unknown_agent` and 409 `agent_not_active`, not counted, not audited, a "Hidden from" card with client-side reasons in the Memories view |
| [0137](0137-admin-search-explains-the-ranking.md) | The admin search can explain the ranking | Accepted; amended by 0139 (the portal search too); extends 0080, builds on 0136, 0022, 0063, 0070, 0073 and 0048, `explain` on `POST /v1/admin/search` (admin only, also with `as_agent`) puts the parts of each hit's score on it from `score_parts`, the same code that ranks, with the keyword and vector ranks and the keyword-only mode; absent from agent surfaces and from the response when off; an "Explain ranking" checkbox in the Memories view |
| [0138](0138-portal-relied-on-page.md) | The portal lists what the agent relied on that has since changed, on a "Relied on" page | Accepted; amends 0095, builds on 0098, 0113 and 0033, `GET /v1/portal/relied-on`, agent key only, new Store method `relied_on_changes`, no migration |
| [0139](0139-portal-search-explains-the-ranking.md) | The portal search can explain the ranking too | Accepted; amends 0137 and 0095, builds on 0033, `explain` on `POST /v1/portal/search` with the same parts over what the key can read (stream ranks count only readable memories); "Explain ranking" checkbox on the portal Search page; `AdminHitOut` renamed `ExplainedHitOut` |
| [0140](0140-memory-browser-filters.md) | The memory browsers filter by exact state, tags, entity and dates | Accepted; amends 0080 and 0095, builds on 0011 and 0040, `state` on `GET /v1/admin/entries`, `POST /v1/admin/search`, `GET /v1/portal/entries` and `POST /v1/portal/search`, the portal list takes `entities` and the date ranges, clickable chips |
| [0141](0141-every-withdrawal-is-audited.md) | Every withdrawal is audited | Accepted; amends 0027, builds on 0095 and 0113, an author's own withdrawal writes `entry.withdraw` with `via: "author"`, no new action, no migration |
| [0142](0142-vital-signs.md) | Vital signs for the hive | Accepted; extends 0075, builds on 0050, 0067 and 0069, 7-day breathing counts (writes, verdicts, supersessions, withdrawals) per fleet in the health scan, `health.breathing_7d` and `hivemind_health_breathing_7d` gauges, a "Vital signs" card on the admin Health page (`vitals.js`, thresholds in one constant), optional `PrometheusRule` alerts at severity `info`, no migration, still admin-only and observation-only |
| [0143](0143-fleet-phases.md) | An admin can put a fleet in an explore or consolidate phase for up to 30 days | Accepted; explore hint amended by 0146; builds on 0011, 0027, 0075, 0078 and 0107, keeps 0043, `PUT` and `DELETE /v1/admin/fleets/{id}/phase` (admin only, audited `fleet.phase_set` and `fleet.phase_clear`), `fleet_phase` with a fixed one-line hint in `hive_whoami` and `hive_pinned` while it is in force, an ended phase counts as none, ranking untouched, `hivemind_fleet_phase` gauge, migration 0033 |
| [0144](0144-scouts.md) | An admin can mark an agent as a scout, which adds a one-line explore hint to its `hive_whoami` | Accepted; builds on 0011, 0027, 0075, 0078 and 0143, keeps 0043, `PUT` and `DELETE /v1/admin/agents/{name}/role` (admin only, audited `agent.role_set` and `agent.role_clear`), `role` and `role_hint` in `hive_whoami` for a scout only, access and ranking untouched, `agents.by_role` and `health.role_activity_30d` with their gauges, migration 0034 |
| [0145](0145-move-a-fleet-memory-to-self.md) | The admin, or the agent's owner from the portal, can move an active fleet memory to `self` | Accepted; points 3 and 4 amended by 0149; amends 0001 for `scope`, builds on 0011, 0033, 0080, 0095, 0096, 0113 and 0141, `POST /v1/admin/entries/{id}/move-to-self` and `POST /v1/portal/entries/{id}/move-to-self` with a required reason, the author's earlier fleet versions move too, refused when a version replaced another agent's fleet memory, pins removed, ratings kept, audited `entry.move_to_self`, a `self` target is superseded only by an owner or an `org` successor in the store too, migration 0035 |
| [0146](0146-scope-by-evidence.md) | Agents pick scope by evidence: fleet for what held or the user decided, `self` for ideas, brainstorms and work in progress, promoted with `supersedes` once tested | Accepted; amends the write guidance of 0085 and the explore hint of 0143, builds on 0011 and 0033, skill and server-instruction text only, no code path, permission or ranking change |
| [0147](0147-tentative-write-warning.md) | A `fleet` or `org` write warns when it reads as an untested idea | Superseded by 0157 |
| [0148](0148-match-strength-on-search-hits.md) | A search hit says which streams found it and its cosine similarity, and the reply says when no hit is a close match | Accepted; decision 3 note text amended by 0171, decision 6 amended by 0158; builds on 0062, 0100 and 0102, `match` and `similarity` on every hit, `closest: "loose"` and a note (MCP) or `X-Hivemind-Closest` (REST) below `HIVEMIND_CLOSE_MATCH_SIMILARITY`, `Store.search_vector` returns `VectorMatch`, default calibrated for Qwen3-Embedding-8B |
| [0149](0149-move-to-self-follows-inheritance.md) | Moving a memory to `self` takes the fleet versions of its author and of every agent the author inherited from; only another agent's version refuses it | Accepted; amends 0145 points 3 and 4, builds on 0113, no route, schema or audit-shape change |
| [0150](0150-key-profiles-on-the-client.md) | One agent per fleet, chosen per session on the client: `hivemind-as <profile> <harness>` and a user-owned folder map, with a `hivemind-switch` skill | Accepted; builds on 0012, 0031 and 0035, no server change, a switch is always a new session, nothing in a project picks a profile, no always-on text (amended by 0151, 0176, 0177, 0178) |
| [0151](0151-whoami-says-a-switch-is-a-new-session.md) | `hive_whoami`'s description says the key is fixed per session and a switch is a new session the user starts (hivemind-switch skill) | Accepted; decision 1 amended by 0158; amends 0150 decision 6, paid for by trimming always-on text that said nothing new |
| [0152](0152-payload-fields-write-warning.md) | A write warns when its `payload` holds a field of the write itself that was left unset, so it was not applied | Accepted; amends 0077 §3, advisory `payload_fields` code, top-level exact keys only, fires only for an unset field (`scope` only when it differs from the applied one), no always-on text |
| [0153](0153-general-questions-get-general-answers.md) | A general question gets the general answer first; a memory about one system or incident is a labelled aside unless it fits the user's case | Accepted; skill text only, builds on 0043 and 0148, no server change |
| [0154](0154-the-skill-does-not-repeat-descriptions-or-replies.md) | The skill does not repeat what a tool description or the server's reply says; advice for one error lives in that error's message | Accepted; amends 0081 decision 8 and 0087's skill line, MCP `embedding_unavailable` message carries the retry advice, always-on text 17,107 B, budget unchanged |
| [0155](0155-always-on-text-says-entries-may-be-wrong.md) | The stay-aware reminder and the server instructions say entries may be wrong | Accepted; builds on 0043, always-on text 17,142 B, instruction block unchanged |
| [0156](0156-unverified-tag-convention.md) | Agents tag untested claims `unverified`; the admin panel and portal badge and filter them, vital signs count them per fleet | Accepted; tag convention, no new field, ranking unchanged; builds on 0103, 0142, 0146 |
| [0157](0157-tentative-write-warning-removed.md) | The `tentative` write warning is removed; scope by evidence stays as text, `not_english` stays | Accepted; supersedes 0147, amends 0077 §3; agent models below a 26-27B open model are out of scope |
| [0158](0158-agent-text-drops-weak-model-clauses.md) | `hive_whoami` keeps "the key is fixed per session" without the how-to; `hive_search` no longer repeats the loose-match note | Accepted; amends 0151 decision 1 and 0148 decision 6; always-on text 17,270 B |
| [0159](0159-admin-renames-an-agent.md) | An admin renames an agent | Accepted; decision 8 amended by 0160 (ratings guarded too); amends 0040, 0045 (former names stay reserved), 0122, 0123 (history follows former names), `POST /v1/admin/agents/{name}/rename` and `hivemind-keys rename-agent`, migration 0036 (`agent_former_names`), audited `agent.rename`, the key keeps working, every stored copy of the name is rewritten in one transaction |
| [0160](0160-ratings-are-guarded-against-a-racing-rename.md) | A rating by a name that a rename left is refused as `fleet_busy`, as an entry or pin is | Accepted; amends 0159 decision 8 |
| [0161](0161-mcp-tool-calls-carry-their-error-code.md) | MCP tool calls are counted by error code, so the dashboard splits refusals from server failures | Accepted; amends 0104 decision 2 (`code` label on `hivemind_mcp_tool_calls_total`) |
| [0162](0162-python-and-npm-client-packages.md) | Python and npm packages, `hivemind-memory`, for agents built outside the supported harnesses | Accepted; decision 2 amended by 0168, decision 6 by 0163, decision 7 by 0179; MCP clients of the hostable endpoint (0010) with the contract text (0085), async, LangChain and Vercel AI SDK adapters as extras, versions in lockstep, OIDC publishing on the tag |
| [0163](0163-client-skill-copy-drops-plugin-only-lines.md) | The packages' copy of the `hivemind` skill drops the lines about the plugin's setup skill and incognito | Accepted; amends 0162 decision 6 |
| [0164](0164-client-packages-type-the-replies.md) | The client packages type the tools' replies; the live tests check the shapes against the real server | Accepted; builds on 0162 |
| [0165](0165-portal-fleet-activity-chart.md) | A fleet activity chart on the portal home: per-agent lines of writes or ratings per UTC day, from data already stored (no migration) | Accepted; amends 0095 (`GET /v1/portal/fleet-activity`); amended by 0167 |
| [0166](0166-mcp-schemas-state-the-input-bounds.md) | The MCP tool schemas state the input bounds the server checks; refusals say how to fix the call | Accepted; extends 0105 |
| [0167](0167-fleet-activity-as-stacked-bars.md) | The portal's fleet activity chart as daily bars stacked by agent, each agent's total in name order, and the fleet-wide verdict mix (never per agent) | Accepted; amends 0165 |
| [0168](0168-client-instructions-are-an-app-copy.md) | The client packages ship their own copy of the server instructions, without the setup skill, and export it as `INSTRUCTIONS` | Accepted; amends 0162 decision 2, extends 0163 |
| [0169](0169-client-reminder-follows-the-stop-hook-rule.md) | The client packages say when the end-of-task reminder is due, by the Stop hook's rule, and ship the post-compaction line | Accepted; builds on 0162; `hive.conversation()`, `ainvoke_with_reminder`, `generateTextWithReminder` |
| [0170](0170-one-key-format.md) | One key format: the API and the `hivemind-keys` CLI issue `hm_` + 32 random bytes as URL-safe base64 from one function; earlier hex CLI keys keep working | Accepted; builds on 0012, 0086 |
| [0171](0171-thin-searches-suggest-marking-the-gap.md) | A search that finds nothing, or only loose matches, with no filter narrowing it says so in its `note` and offers to write an `open-question` fact; no new reply key | Accepted; amends 0148 decision 3, builds on 0048, 0056, 0099 |
| [0172](0172-tags-in-the-keyword-index.md) | Topic tags are in the keyword index at weight C; the status tags are left out; `MemoryStore` matches the same way | Accepted; builds on 0047, 0125; closes the keyword half of ROADMAP §4.2 (a) |
| [0173](0173-near-copy-review-list.md) | The admin panel lists the near copies behind the echo rate, newest first, with a fleet filter | Accepted; extends 0075 and 0093, admin-only, observation-only, `GET /v1/admin/near-copies`, no migration |
| [0174](0174-tag-directory-for-people.md) | A tag directory for people: counts per topic tag (active, newest memory date, flagged, open questions) over what the reader may read, in the admin panel and the portal only; no MCP tool, no authors, no helpful counts, status tags left out | Accepted; builds on 0172, 0054, 0011; closes discovery idea 6 for people |
| [0175](0175-status-tags-are-lowercase.md) | Status tags are stored in lowercase whatever case was written, in entries and in tag filters; topic tags keep their case; migration 0038 fixes stored rows | Accepted; builds on 0172, 0174 |
| [0176](0176-junie-key-profiles.md) | `hivemind-as <profile> junie` exports the profile for the plugin's server (Junie 26.11.4 expands `${VAR}`), and refuses while a `hivemind` server in Junie's own MCP files, or extra MCP folders it cannot check, would replace it | Accepted; amends 0150 decision 5 for Junie |
| [0177](0177-key-profiles-refuse-shared-servers.md) | `hivemind-as` refuses OpenCode, KiloCode and Codex while a running server, or an attach, would keep the session on the agent that server started with; `--standalone` and `--no-daemon` are the ways round | Accepted; amends 0150 |
| [0178](0178-key-profiles-refuse-hand-entries.md) | `hivemind-as` refuses OpenCode and KiloCode while a config file or inline config variable of theirs has a `hivemind` server whose key is not `{env:HIVEMIND_API_KEY}`, or uses `\u` escapes it cannot read past | Accepted; amends 0150 decision 5 (amended by 0185) |
| [0179](0179-client-packages-require-python-3-11.md) | `hivemind-memory` on PyPI requires Python 3.11 or later, now that 3.10 is past its end of life and its dependencies have left it; the `exceptiongroup` backport goes | Accepted; amends 0162 decision 7 |
| [0180](0180-client-packages-retry-brief-server-errors.md) | The `hivemind-memory` clients retry a call up to twice (`retries`) after `fleet_busy` or the key check's 503, and a read also after `store_unavailable` or HTTP 502/503/504; waits follow `Retry-After`, else 1 s doubling | Accepted; builds on 0162 |
| [0181](0181-client-packages-per-call-hook.md) | The `hivemind-memory` clients take an `on_call`/`onCall` hook that hears each tool call (name, duration, outcome, code, attempts); a failing hook only warns | Accepted; builds on 0162, 0180 |
| [0182](0182-client-packages-choose-tools.md) | Every `hivemind-memory` tool list takes `include`/`exclude` (unknown names refused, server order kept), `READ_TOOLS` names the reads, and `aiSdkTools` can `defer` tools behind AI SDK 7.1 tool search | Accepted; builds on 0162 |
| [0183](0183-client-packages-streaming-reminder-helpers.md) | `streamTextWithReminder` (AI SDK) and `astream_with_reminder` (LangChain/LangGraph) give streaming runs the end-of-task reminder by the ADR 0169 rules | Accepted; builds on 0169 |
| [0184](0184-write-what-is-specific-to-the-organization.md) | Agents are asked to write what is specific to their organization, or that a model without Hivemind would miss or get wrong, not textbook knowledge; text only, no server check, `self` stays lenient | Accepted; builds on 0146, 0153 |
| [0185](0185-key-profiles-read-the-hivemind-entry.md) | `hivemind-as` parses OpenCode and KiloCode config (JSONC, `{env:}` as the harness expands it) and refuses only when an `mcp.hivemind` entry's `Authorization`, `X-Api-Key` or local `HIVEMIND_API_KEY` is not `{env:HIVEMIND_API_KEY}`, or the file is one it cannot read safely | Accepted; amends 0178 |
| [0186](0186-hermes-incognito-default-profile-only.md) | `hivemind-incognito hermes` refuses a named Hermes profile, because the host-wide gateway resolves its variables from the profile's own `.env`, never from the launch | Accepted; amends 0035 |
