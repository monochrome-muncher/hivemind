# ROADMAP.md: Hivemind (what is open, what is held)

> **What this document is:** the working plan. It is **not** the spec
> (SPEC.md owns behavior) and **not** the decision log (docs/adr/ owns
> reasons). It sequences work and records what was deliberately left
> open. Section numbers are stable because code and ADRs cite them.

## Where we are

Tiers 1 to 3 are shipped: the retrieval eval harness, the fleet and trust
model, and the production work (deployment, migrations, vector index,
replicas, audit log, admin panel, agent plugin, the 2.0.0 security
review, the 2.1.0 to 2.3.0 retrieval and knowledge-sharing features, and
the 2.4.0 to 2.5.0 search threshold and feedback work). The hive-mind study's
ranking, evidence and fleet-health items shipped in 2.6.0, with every new
ranking feature off by default (§3.15). 2.7.0 added the admin panel's memory
browser, activity and stats (ADR 0080); 2.8.0 added GitHub Copilot CLI
support, `upstream_changed` on search hits (ADR 0081) and faster search;
2.8.1 was documentation only. 2.9.0 added the `HIVEMIND_REQUIRE_STORED_KEYS`
setting (ADR 0082) and the standalone docker stack, and split the entry-read
path, the wire mappers and the MCP package into their own modules
(ADRs 0083 to 0085).
2.10.0 narrowed the author importance factor and turned it on by default
(ADR 0088), added the `near_duplicate` write warning (ADR 0087) and the agent
portal (ADR 0095), and gave the admin panel a feedback log, an agent page,
fleet pins, a flag backlog and CSV export (ADRs 0089 to 0094).
2.11.0 changed ranking with no config change: the Qwen3 query
instruction on by default (ADR 0097), the 0.45 similarity cut-off
(ADR 0100), the recency hint honoured (ADR 0101), the
`relied_on_changed` catch-up filter (ADR 0098), the
`answers_open_question` write warning (ADR 0099), contributor
pinning (ADR 0096) and compact MCP replies (ADR 0102). 2.12.0
removed the twice-measured-worse recency settings (ADR 0103) and
gave the MCP runner its own `GET /metrics` (ADR 0104); 2.12.1 typed
`hive_write` sources (ADR 0105); 2.12.2 fixed an admin
authentication-order bug. 2.13.0 counts a superseded flag at half
weight once a noted helpful report is newer (ADR 0106). 2.14.0
added the admin fleet-and-agent lifecycle: merging and undoing
fleets (ADR 0107), replacing an agent key (ADR 0108), renaming
fleets (ADR 0109), idle agents (ADR 0110), cleaning up after a bad
agent (ADR 0111), moving agents to split a fleet (ADR 0112) and
retiring an agent with a successor (ADR 0113). 2.15.0 gave the
people behind an agent the same self-service in the portal: key
last-use (ADR 0114), a "Needs attention" page (ADR 0115), pinning
(ADR 0116), locking a leaked key (ADR 0117) and cleaning up their
own agent's work (ADR 0118). 2.16.0 was bug fixes and a faster flag
backlog, and dropped the legacy Pi adapter route. 2.17.0 was bug and security
fixes and safer migration rollbacks: `hivemind-migrate --rollback` no longer
erases audit rows, revives revoked keys or unlocks locked keys unless asked
(ADR 0119, migration 0027). 2.18.0 added admin and portal features: the
admin creates an agent for its owner (ADR 0120), a "Needs you" row on the
Overview (ADR 0121), owner alias correction (ADR 0122), an agent's history in
the panel and the portal (ADR 0123), restoring a withdrawn memory (ADR 0124)
and redacting one that holds a secret (ADR 0125), and made fleet merges and
moves fast (ADR 0126). 2.18.1 listed Hivemind in the MCP Registry, and
2.18.2 gave the admin panel and the portal the Hivemind icon and look.
What each later release added, from 2.19.0 on, is in
[plugins/hivemind/CHANGELOG.md](plugins/hivemind/CHANGELOG.md).
Tier 4's measurement items are closed or deferred with their reasons.
The SPEC §10 extensions (Tier 5) stay held until their triggers fire.

## What is open

- **§3.13 follow-ups**: rate limiting in the app (today only at the
  ingress), unverified owner aliases, structural markers on returned
  entries, the remaining performance items, a contract step for
  `credentials_kind_check`, and the next harnesses.
- **Re-measure triggers** on the first real corpus: the recency floor's
  value (§4.6), the HNSW recall cost (§3.6, ADR 0025), fleet-filtered
  read latency once the pool passes ~200k entries (§4.7), the tag
  directory scan at about a million entries (ADR 0174), the provisional
  0.70 bar of the `answers_open_question` warning (ADR 0099), and any
  `rrf_k` change. The off-by-default ranking settings (§3.15) are turned on only
  after their measurement passes with the deployment's embedder.
- **Dropped ideas**: a `question` entry kind was considered and dropped. The
  legacy `pi-mcp-adapter` route in the Pi plugin was dropped once Pi's
  built-in MCP (0.99+) became the norm (2.16.0). Server-side agent key
  switching ([docs/proposals/2026-10-12-agent-key-switching.md](docs/proposals/2026-10-12-agent-key-switching.md))
  was not built; key profiles on the client replaced it in 2.26.0
  ([ADR 0150](docs/adr/0150-key-profiles-on-the-client.md)).
- **Discovery and learning ideas** ([docs/proposals/2026-10-20-discovery-and-learning-ideas.md](docs/proposals/2026-10-20-discovery-and-learning-ideas.md)):
  its first three ideas shipped in 2.11.0 (ADRs 0097 to 0099). Idea 4,
  "the librarian idea" (a re-check queue and a librarian skill), is
  parked. Searchable tags: the keyword step is built (topic tags in the
  keyword index, ADR 0172); the embedding step is still open and needs the
  `make measure-tags` and `make measure-embed-text` numbers. A tag
  directory is built for humans, in the admin panel and the portal only
  (ADR 0174); "used together" trails and an ambient-recall pilot are kept as
  candidates.
- **The hive-mind study** ([docs/proposals/2026-10-10-hive-mind-ideas.md](docs/proposals/2026-10-10-hive-mind-ideas.md)):
  ideas for distillation, ranking evidence and sharing without
  converging, with each item's status. Its unbuilt items are candidates,
  not commitments.
- **A hive that lives and breathes** ([docs/proposals/2026-11-12-living-hive-ideas.md](docs/proposals/2026-11-12-living-hive-ideas.md)):
  ideas for keeping the hive between collapse and scatter. Its first
  three are built: fleet phases, scouts and vital signs
  ([ADRs 0142](docs/adr/0142-vital-signs.md), [0143](docs/adr/0143-fleet-phases.md),
  [0144](docs/adr/0144-scouts.md)), and so is the gap hint on thin searches
  (§5, [ADR 0171](docs/adr/0171-thin-searches-suggest-marking-the-gap.md)).
  The rest (§4 and §6 to §11) are candidates, not commitments.
- **Memories as data, and self versus fleet** ([docs/reviews/2026-11-12-memories-as-data-and-scope.md](docs/reviews/2026-11-12-memories-as-data-and-scope.md)):
  options A to D are built (scope by evidence, the `tentative` warning,
  match strength and the loose note; ADRs 0146 to 0148); the `tentative`
  warning was removed again (ADR 0157). E ("and may be wrong" in the
  always-on text) and F (the `unverified` tag) are built too (ADRs 0155,
  0156).
- **4.1 BM25** stays deferred; revisit only on observed keyword misses.

## Tier 1: validate the core  *(shipped)*

### 1.1 Retrieval eval harness + golden set  *(shipped: `tests/eval/`, `retrieval/eval.py`)*
A deterministic entry set and a golden query set, run through
`SearchService.search`, reporting hit@k, MRR and nDCG, with a CI gate
that pins a floor on them (at landing: hit@5 = 1.0, MRR = 0.75,
nDCG@5 = 0.8155). It turns the config knobs (`rrf_k`, the stream
weights, `candidate_top_k`, `half_life_days`, the `quality_*` weights)
into measured dials, and it is the instrument for the retrieval-quality
triggers in Tier 5.

### 1.2 End-to-end dogfood with a real agent + real embedder  *(shipped)*
A real agent ran the full loop (write, search, feedback, supersede) over
live Postgres and the local 512-dim vLLM embedder on 2026-09-20. It
caught one real defect, a forced `scope="org"` default that rejected
every L1/L2 write with an omitted scope, fixed at all three seams.
Friction is logged in `docs/dogfooding-notes.md`.

## Tier 2: access control & fleet model (ADRs 0011 and 0012, SPEC §12)  *(shipped)*

### 2.1 Domain + store: fleets, agents, trust levels  *(shipped)*
`fleets` and `agents` tables, entry scopes `self` / `fleet` (legacy `org`
read-only), visibility-aware reads, omitted-scope resolution.

### 2.2 Registration + admin surface  *(shipped)*
`hive_register` / `POST /v1/agents` and the admin endpoint set; the agent
key is shown once, at activation.

### 2.3 Runners + credential migration  *(shipped)*
The MCP runners present agent keys; `hivemind-keys` is reduced to admin
keys, agent-key issue and org-key rotation.

## Tier 3: productionize  *(shipped; 3.2 superseded by 3.5)*

### 3.1 Ops runbook  *(shipped: `docs/ops-runbook.md`)*
Deployment, backups, monitoring and key rotation for a single node.

### 3.2 Forward-migration path  *(superseded by §3.5: ADR 0013 → ADR 0020)*
An idempotent re-apply of the schema, which could not change existing
objects, had no backward direction and assumed one replica.

### 3.3 Usage counters (trigger instrumentation)  *(shipped: `MetricsService` + `GET /v1/metrics`; Prometheus `GET /metrics`, ADR 0050)*
Entries, fleets, agents (trust distribution, writes per fleet, pending
count), importance source and per-author kind distribution, and searches
and empty searches per fleet (ADR 0056), and per-agent stale/wrong flags later
confirmed by a supersession (ADR 0068), and the admin-only fleet health metrics (ADR 0075). They make the usage-based Tier 5
triggers measurable.

### 3.4 Kubernetes + GitLab CI/CD deployment story  *(shipped: `DEPLOY.md`, `deploy/kubernetes/`, `.gitlab-ci.yml`, `config/`)*
One image with the runner chosen by `HIVEMIND_RUNNER` and the
entrypoint owning migration (ADR 0018), kustomize manifests with probe
endpoints (ADR 0019), a GitLab pipeline with a first-run key bootstrap
(ADR 0044), environment profiles (ADR 0017) and `revoke-admin`.

### 3.5 Versioned migrations with rollback  *(shipped: ADR 0020, SPEC §8.6)*
An ordered yoyo chain with a `.rollback.sql` per step under a Postgres
advisory lock, a generated `schema.sql`, `startupProbe`s, and CI gates for
checksum immutability, reference currency and expand-and-contract against
previous releases.

### 3.6 Vector index on `entries.embedding`  *(shipped: ADR 0025, migration `0004`)*
HNSW (`vector_cosine_ops`, `m = 16`, `ef_construction = 64`) built
`CONCURRENTLY`, with `iterative_scan = strict_order` and `ef_search = 40`
set per query. It is approximate: the Postgres measurement gave hit@5
1.000 exact vs. 0.625 at 2k distractors and 0.375 at 20k, and raising
`ef_search` plateaus below parity, so nothing was tuned to hide it.
Re-measure on the first real corpus of ≥30k entries. Landing it exposed a
deadlock between `CONCURRENTLY` and a blocking advisory lock; `migrate`
now polls `pg_try_advisory_lock`.

### 3.7 Two app-tier replicas  *(shipped: ADR 0026, supersedes ADR 0007)*
Two replicas per runner with `maxSurge: 1` / `maxUnavailable: 0` and a
`minAvailable: 1` PodDisruptionBudget, for availability only (rolling
deploys and node drains), not throughput or AZ tolerance. One Postgres
node, no Redis.

### 3.8 Audit log of admin actions  *(shipped: ADR 0027, SPEC §12.5, migration `0005`)*
An insert-only audit log written by the REST admin surface (actor: the
admin key's fingerprint) and the CLI (an unverified `--actor`), read at
`GET /v1/admin/audit-log`. Registrations are audited since ADR 0046.

### 3.9 Admin panel and agent portal  *(shipped: ADRs 0028 and 0029, 0080, 0090 to 0095, 0107 to 0125, 0127, migrations `0006` and later, DEPLOY.md §8 and §9)*
A browser front end for the admin surface, with a pending-agent queue.
It needed the `revoked` agent status first (ADR 0028). The admin key
lives in the tab's `sessionStorage` behind a strict CSP; keep the panel
on an internal ingress. Later increments added the feedback log
(ADR 0090), the shared front-end modules and the agent page (ADR 0091),
per-fleet pins (ADR 0092), the flag backlog (ADR 0093) and CSV export
(ADR 0094), and the fleet-and-agent lifecycle: merging and undoing
fleets (ADR 0107), renaming fleets (ADR 0109), replacing an agent key
(ADR 0108), the idle filter (ADR 0110), cleanups with undo (ADR 0111),
moving agents (ADR 0112), retiring with a successor (ADR 0113), the
key-locked badge (ADR 0117), creating an agent for its owner (ADR 0120),
the "Needs you" row (ADR 0121), correcting an owner alias (ADR 0122), an
agent's history (ADR 0123), restoring a withdrawn memory (ADR 0124) and
redacting one (ADR 0125). The agent portal (ADR 0095,
`hivemind-portal`) is a second front end for a person holding one
agent's key: its memories, the verdicts it gave and got, its home
fleet, search, an audited withdraw, pin and unpin as that agent
(ADR 0116), the key's last use (ADR 0114), a "Needs attention" page of
flagged memories (ADR 0115), locking a leaked key (ADR 0117), a
self-service cleanup with undo (ADR 0118) and the agent's history
(ADR 0123). Keep it on an internal
ingress as well.

### 3.10 Agent plugin and skills  *(shipped: ADRs 0030 and 0031, `plugins/hivemind/`)*
The plugin and skills that make Hivemind an agent's long-term memory, now
for Claude Code, Codex, Cursor, DeepSeek Harness, Gemini CLI, Google
Antigravity, GitHub Copilot CLI, Hermes, Junie, Pi, Oh My Pi, OpenCode,
Cline and KiloCode. It needed `hive_whoami`
(ADR 0030) and the one-key-per-request correction (ADR 0031).

### 3.11 Server-enforced access on every entry path  *(shipped: ADR 0033)*
Reads by id, the supersession chain, feedback and supersession follow
readability; provenance comes from the key on both surfaces.

### 3.12 Incognito sessions and foreign entries  *(shipped in 1.1.0: ADRs 0035 and 0036)*
A client-side off switch with marked local notes, and "use, don't relay"
for privileged agents. **Held:** a per-fleet "sensitive" flag, if the
conservative default proves too loose (ADR 0036).

### 3.13 Security, correctness and performance review  *(shipped in 2.0.0: ADRs 0039 to 0043, migrations `0007` and `0008`)*
An atomic key lifecycle (ADR 0039), shared input bounds (ADR 0040),
provider deadlines (ADR 0041), a per-call MCP credential (ADR 0042),
entries as untrusted data (ADR 0043), atomic supersession, indexed
history walks and a locked, non-root image. Later fixes: the key
bootstrap writes the Secret itself (ADR 0044), case-variant names are
refused (ADR 0045), registrations are audited (ADR 0046), and zero or
out-of-range vectors are rejected.

**Open follow-ups** (found, deliberately not done; each needs a decision
or its own trigger):
- **Rate limiting** (garbage-key amplification on `/mcp`, the 2 MiB body
  parse for a present-but-unknown key): handled at the ingress, which has
  per-IP limits, a `/v1/admin` source allowlist (deny by default) and an
  opt-in default-deny egress policy (`optional/networkpolicy/egress/`).
  The app itself has no limiter.
- **Registration**: the owner alias is unverified; the admin confirms the
  requester out of band.
- Structural untrusted-content markers on returned entries (deferred in
  ADR 0043). Case-variant names registered before ADR 0045 stay, and
  vectors stored before the zero/range checks are not re-checked.
- Performance: search still loads full bodies it partly discards (a
  slim-row port method is open); a query-embedding cache is unmeasured;
  very low-selectivity list filters at ~1M rows can be slower with the
  global list index; the HNSW stream can truncate under a narrow
  visibility filter (ADR 0025).
- Contract step for a later release: narrow `credentials_kind_check` to
  drop `user` once no deployment has such rows.
- **Harnesses**: GitHub Copilot CLI is done (plugin from the existing
  Claude marketplace, `sessionStart` and `Stop` hooks; its MCP server is a
  user entry because Copilot refuses a whole-variable `url`); Cline and
  KiloCode followed in 2.10.0 (their MCP `${env:}` expansion in URLs and
  headers is what the incognito launcher works around). Cursor, Junie
  and Google Antigravity followed after 2.18.2, each checked live (the
  Cursor command line agent, the Junie CLI and the `agy` CLI; the Cursor
  editor and Junie inside JetBrains IDEs are not checked). Kiro and Amp
  are not wired, and Qwen Code remains a Gemini CLI variant. The three earlier
  "unconfirmed" behaviours are all confirmed: Claude Code's
  `deniedMcpServers` matches the plugin-scoped server name (2.3.1),
  Gemini CLI's `SessionStart` injects the reminder, and DeepSeek
  Harness keeps the server instructions through compaction.

### 3.14 Retrieval and knowledge sharing  *(shipped in 2.1.0 to 2.3.0: ADRs 0047 to 0058, migrations `0010` to `0012`)*
The keyword stream matches any term (ADR 0047), at most 16 on Postgres
(ADR 0049), and search falls back to it when the embedder is down
(ADR 0048). A Prometheus scrape endpoint (ADR 0050). Feedback is readable
(ADR 0051); writes return the nearest entries (ADR 0052); batch feedback
and batch reads (ADRs 0053, 0055); a `flagged` filter (ADR 0054);
empty-search counters (ADR 0056); see-also links (ADR 0057); a pinned
fleet briefing (ADR 0058).

### 3.15 Feedback, ranking evidence and fleet health  *(2.4.0 to 2.5.0: ADRs 0061 to 0069, migration `0013`; 2.6.0: ADRs 0070 to 0078, migrations `0014` and `0015`)*
A similarity threshold for the vector stream (ADR 0062, on at 0.45 by default per ADR 0100).
Feedback quality by consensus share and its guards (ADRs 0063 to 0067) and
the rater flag metric (ADR 0068). From the hive-mind study
([docs/proposals/2026-10-10-hive-mind-ideas.md](docs/proposals/2026-10-10-hive-mind-ideas.md)):
one capped budget for social signals (ADR 0070); evidence on hits
(`last_confirmed_at`, `contested`, `correction`, `supersedes`); write check
mode and advisory warnings (ADR 0077); pin integrity (ADR 0076); fleet
health and convergence metrics, admin-only (ADR 0075), with owner-level sibling-verdict figures (ADR 0089); and, off by default
until measured, version grouping (ADR 0074). The confirmation clock (ADR
0071) and per-kind recency (ADR 0072) were measured twice, worse each time,
and removed (ADR 0103). The recency hint (ADR 0073) is on by default since
the Qwen3-Embedding run (ADR 0101). The Qwen3 query instruction is on by
default (ADR 0097), and a noted helpful report newer than every flag
counts those flags at half weight (ADR 0106).
Explore search is opt-in per search (ADR 0078). Results are in
[docs/retrieval-experiments.md](docs/retrieval-experiments.md).

## Tier 4: close the spec's open items (SPEC §11)

*(4.1 to 4.2 are the §11 open items. 4.3 to 4.6 share the §1.1 harness.)*

- **4.1 BM25 vs. Postgres FTS.** *(**DEFERRED**: the analysis below is
  the reason; do not re-derive it. Deferred, not dismissed: the thing
  BM25 would buy is real and named at the end.)* The store uses Postgres
  FTS (`to_tsvector` + `ts_rank`). Two findings moved this off the
  "measure it next" list:

  **1. It is a deployment-topology change, not a query change.**
  Postgres has no native BM25. Getting it means an *extension*:
  ParadeDB `pg_search` or VectorChord-BM25, and neither ships in the
  stock `pgvector/pgvector:pg16` image this deployment runs (ADR 0007,
  `docker-compose.yaml`, `.gitlab-ci.yml`, the k8s manifests). Adopting
  one means building and maintaining a custom Postgres image and
  mirroring it into the air-gapped network the org deploys into. That
  is a different class of decision from "tune a ranker", and it has to
  be priced as one.

  **2. RRF consumes ranks, not scores, so most of BM25's advantage is
  discarded at the fusion seam.** `retrieval/rrf.py` computes
  `w / (k + rank)`; the keyword stream's *scores* never reach the fused
  result. BM25's headline advantages (calibrated magnitudes, IDF
  weighting, document-length normalisation) survive fusion **only**
  insofar as they change the **top-20 ordering** (`candidate_top_k`)
  that `ts_rank` already produces. The upside is bounded by "does BM25
  order the first 20 keyword hits better", not by "is BM25 a better
  scorer", and the honest version of this experiment measures exactly
  that.

  **What BM25 would actually buy, and why this is deferred rather than
  closed:** `ts_rank` has **no IDF at all**: it weights a rare,
  discriminating term the same as a common one. On an org-wide pool
  where nearly every entry says "service", "deploy" or "agent", that is
  a real ranking defect, and it is the one BM25 fixes. Revisit when
  keyword-stream misses are an observed retrieval problem on a real
  corpus (not a synthetic one), and price the custom image in the same
  decision. Note the coupling recorded in §4.6: `rrf_k` controls how
  much the *weaker* ranker's mistakes cost, and `ts_rank` is the weaker
  ranker.
- **4.2 What goes into the embedded text.** *(rescoped: this item was
  one knob standing in for three separable questions)*

  **(a) WHAT is embedded: measured, no change (2026-10-29).** Today:
  `summary` + a bounded `body` prefix (SPEC §7). Measured against
  Qwen3-Embedding-0.6B and -8B on the sixteen-domain corpus (`make
  measure-embed-text`, `tests/eval/embed_text.py`, in
  [docs/retrieval-experiments.md](docs/retrieval-experiments.md)): the pooled
  MRR move flips sign between the models (`+tags` +0.009 on the 0.6B, -0.008
  on the 8B; `+kind` +0.001, -0.016), and per-domain the effect is
  domain-specific and not the same in both. No field is a consistent win, so
  the current text stands; no code change. The keyword half of the question
  was settled separately: topic tags are in the keyword index (ADR 0172, built;
  `make measure-tags` measures it). Embedding tags is still open.

  **(b) HOW MUCH, and in what unit: settled by ADR 0021.** The budget
  is **2000 whitespace-delimited words** (`HIVEMIND_EMBEDDING_PREFIX_TOKENS`),
  replacing the 2048-character bound. The unit question is closed; the
  *value* stays tunable as ordinary config.

  **Why this could not have been measured before:** the knob was
  **inert on the embedding side**. `OpenAICompatEmbedder` never took a
  prefix parameter and always used the function default, so
  `HIVEMIND_EMBEDDING_PREFIX_CHARS` moved entity extraction and changed
  the embedding not at all. Any sweep of it would have measured a
  constant. ADR 0021 fixed that and pinned the ADR 0016 lockstep with a
  test; *this* is what makes the (a) experiment runnable at all.

  **(c) CHUNKING: explicitly out of scope for this item.** SPEC §4.1
  commits to **one embedding per entry**. Chunking means several
  vectors per entry plus a retrieval change (which chunk's score
  represents the entry, how duplicates collapse before fusion, what a
  `hit` even points at). That is a different decision with its own ADR,
  not a tuning pass; do not fold it in here.

  (The embedding *dimension* is a separate deploy-time decision: the
  default is 1024, ADR 0015.)
- **4.3 Entity-extraction facets** *(shipped: ADR 0016, SPEC §13)*. A
  pre-staged §10 extension, not a §11 item: the knowledge-graph trigger
  has not fired. An optional, best-effort write-time extractor with
  schema-validated `{name, kind}` facets and an AND, case-insensitive
  name filter. The graph half stays held in Tier 5.
- **4.4 Gate the recency term to temporal queries.** *(measured: gating
  rejected, no code change.)* The always-on recency term did depress
  non-temporal recall (MRR 0.208 with it vs. 0.917 without), but an
  oracle-gated variant still lost to decay-off on every aggregate. The
  root cause is arithmetic: at the SPEC §6.2 defaults the fused RRF score
  spans at most 2.62x while recency halves every 30 days, so age became
  the sort key. Carried forward as §4.6. Tables and method:
  [docs/retrieval-experiments.md](docs/retrieval-experiments.md#44-gate-the-recency-term-to-temporal-queries).
- **4.5 Record how `importance` was chosen.** *(shipped: migrations
  `0002`/`0003`, SPEC §4.1)* `importance_source` (`caller` / `default`) at
  every write seam, surfaced as `by_importance_source`. `kind` needs no
  such field (it is always required); kind consistency is answered by
  `by_author_kind` on `GET /v1/metrics`.
- **4.6 The form of the recency term is mismatched to RRF's range.**
  *(direction (a) shipped: ADR 0022.)* Sweeping `rrf_k` cannot fix it:
  the whole lever is worth at most ~5.3 half-lives, and `rrf_k` stays 60.
  A floor on the recency factor can: at 0.8 the `old_exact` slice goes
  from 0.000 to 1.000 MRR while `currency_pair` holds at 0.778 (decay-off
  0.611). The floor is a band, not a slider (0.9 measures worse than
  decay-off). Shipping (a) rules out (b), the additive form; reopening (b)
  means replacing the floor under a new ADR. Per-kind half-lives were built
  off by default (ADR 0072) and removed after a worse re-measure (ADR 0103). **Still open:** the value 0.8, from a synthetic fixture.
  **Re-measure trigger:** the first real corpus with meaningful age
  spread; sweep 0.5 to 0.9 and expect to move the value, not the form.
  Tables and method:
  [docs/retrieval-experiments.md](docs/retrieval-experiments.md#46-the-form-of-the-recency-term-is-mismatched-to-rrfs-range).

- **4.7 Reads that filter on `fleet_id` scan the table.** *(a cost taken
  on purpose: ADR 0126, migration 0028.)* With `entries_fleet_idx` gone so
  that fleet merges, undos and moves are HOT updates, the agent portal's
  fleet view and CSV export, portal search with `fleet_id`, the admin
  memory list with a fleet filter, the merge preview counts and the move
  statement itself are seq scans. At 200k entries (figures in the
  ADR): a 20-entry fleet's portal list 0.08 ms to 35 ms, its count 0.04 ms
  to 32 ms, `MOVE_ENTRIES` 268 ms. The cost grows with the pool, not the
  fleet. **Re-measure trigger:** the pool passes ~200k entries, or the
  portal's fleet view feels slow; re-run the portal list, count and a
  merge on a copy. If it matters, the options are a fleet-scoped side
  table (the read path gets an index, the entries keep HOT updates) or
  accepting slower merges (a new ADR restoring the index).

## Tier 5: explicitly held (the §10 extensions)

**Do not build any SPEC §10 extension yet** (passive capture, private
staging, namespaces, binary artifacts, knowledge graph, contradiction
detection, curation, human UI beyond the admin panel and agent portal, multi-tenant SaaS, per-agent retrieval
tuning). SPEC §10 is explicit: build it when its trigger fires. With no
production usage, no trigger has fired.

**Trigger metrics (the instrumented version of §10).** Instead of
"when it feels noisy," define a *measurable* condition per extension
so the later decision is data-driven. Two kinds:

> **Scale ambition (updated).** The org's target has grown from the
> ~50 agents in ADR 0007 to **300+ users/agents across multiple
> fleets**. That still fits comfortably on one Postgres node + a small,
> fixed app tier (a few writes/sec at peak, index-backed reads), so the
> *single-Postgres-node decision* in ADR 0007 holds; what changes is the
> constant, not the decision. "Multiple fleets" is a logical partition
> (`fleet_id` + trust-level visibility, ADR 0011), not a new
> infrastructure. The infra question (Redis / scaling *for load*) only
> opens when the **scale-out trigger** below fires; it is *not*
> triggered by 300 agents or by multiple fleets, and it is *not*
> triggered by ADR 0026's replica count, which is an availability
> decision that explicitly rejects throughput as a motive.

| §10 extension | Trigger (spec wording) | Measure to watch | Instrument |
|---|---|---|---|
| Knowledge graph | "entity linking pays off in retrieval" | hit@k gap on entity-linked queries vs. plain hybrid *(the facet slice is pre-staged and shipped by ADR 0016 / SPEC §13, see Tier 4.3; only the graph half of this row remains held)* | §1.1 harness |
| Per-agent retrieval tuning | "static decay stops beating per-agent profiles" | per-agent MRR/AUC vs. static model | §1.1 harness |
| Passive capture | "agents forget to write" | high-value agent turns with no write; "should have remembered X" reports / wk; the empty-search rate per fleet *(counted since ADR 0056: `hivemind_searches_empty_total` / `hivemind_searches_total`)* | §3.3 counters |
| Private staging | "try before sharing" | fraction of `self`-scoped entries later promoted to the fleet *(the `self` scope is now the staging space, ADR 0011; promotion is the curation story)* | §3.3 counters |
| Namespaces / channels | "flat pool too noisy" | result precision on scope-unspecified queries; count of distinct fleets in use *(partially satisfied by ADR 0011: single-fleet needs are covered; multi-fleet membership is the remaining extension)* | §3.3 counters |
| Binary artifacts | "analyses outgrow file/URL refs" | count of `sources` with `type=file` or payload > threshold | §3.3 counters |
| Contradiction detection | "explicit supersession can't keep up" | count of same-topic, conflicting-value entry pairs *not* linked by a supersession chain | §3.3 counters |
| Curation workflow | "org wants a 'librarian'" | feedback (helpful/stale/wrong) accumulating without action; stale/wrong entries still in top-k *(the set is now listable: the `flagged` filter, ADR 0054)* | §3.3 counters + §1.1 harness |
| Human read-only UI | "analysts want to see the pool" | direct demand for human browsing (usage signal, not a metric) | qualitative *(partially satisfied: the admin panel browses and searches the pool, ADR 0080; the agent portal shows one agent's view, ADR 0095; a UI without a key remains held)* |
| Multi-tenant SaaS / OAuth | "more than one org; an org has an IdP" | count of distinct orgs / tenants requested (count > 1) | §3.3 counters |
| Redis (cache / rate limits / queue) | "API scales to multiple replicas; org demands distributed rate limiting" | API replicas > 1, or distinct orgs > 1, or a cross-process per-agent rate-limit ceiling is needed *(the replica clause is now satisfied (2 replicas per runner, ADR 0026) and still buys nothing: there is no distributed rate limiting, no fan-out, and the only cross-process lock is in Postgres (ADR 0020). The live half of this trigger is the **rate-limit ceiling**, not the replica count; a Redis queue for embedding is superseded by the Postgres-outbox design below)* | §3.3 counters + replica count |
| Async embedding pipeline | "embedding latency/throughput starts blocking writes" | p95 write latency; embedder failure/retry rate; backlog of unembedded entries *(the embedder already has a bounded retry budget for transient failures (ADR 0014, `HIVEMIND_EMBEDDING_RETRIES`, default 2), so this trigger is about the **fallback** (persist without a vector + catch-up), not retries. Design: a Postgres **outbox**: insert entry with `embedding IS NULL` in the same transaction, then a `FOR UPDATE SKIP LOCKED` worker embeds + updates; a single source of truth, no second queue service. New ADR required: it changes write semantics; an entry is vector-searchable only after its vector lands)* | §3.3 counters + p95 write latency |

## How to use this document

- This is a living plan, not a spec. When an item is built it produces
  ADRs and SPEC changes; this document records that it shipped, in a line
  or two, and what it left open.
- It links to SPEC.md, CONTEXT.md and docs/adr/ for behavior and
  rationale; it does not restate them.
