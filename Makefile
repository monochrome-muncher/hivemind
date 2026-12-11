# Hivemind dev workflow. All commands are thin wrappers around uv + docker compose.
.DEFAULT_GOAL := help
PG_DSN ?= postgresql://hivemind:hivemind@localhost:5432/hivemind
# The dev defaults below fill in only what the environment profile file
# (`.env.local`, or the file ENVIRONMENT selects; ADR 0017) leaves unset:
# exporting a default would beat the file, since real env vars win over it.
# A shell export or `make VAR=...` still wins over both.
ENV_NAME := $(strip $(shell printf '%s' '$(ENVIRONMENT)' | tr '[:upper:]' '[:lower:]'))
ENV_PROFILE := $(if $(filter production prod,$(ENV_NAME)),.env.production,$(if $(filter staging,$(ENV_NAME)),.env.staging,$(if $(filter test,$(ENV_NAME)),.env.test,.env.local)))
PROFILE_VARS := $(shell sed -n -E 's/^[[:space:]]*(export[[:space:]]+)?(HIVEMIND_[A-Za-z0-9_]+)[[:space:]]*=.*/\2/p' $(ENV_PROFILE) 2>/dev/null)
# $(call dev_default,NAME,VALUE): export NAME ?= VALUE unless the profile sets NAME.
dev_default = $(eval DEV_DEFAULTS += $(1))$(if $(filter $(1),$(PROFILE_VARS)),,$(eval export $(1) ?= $(2)))
# Local vLLM embedding endpoint (make vllm; ADR 0005). Override per target,
# e.g. `make api HIVEMIND_EMBEDDING_ENDPOINT=https://api.openai.com/v1`.
$(call dev_default,HIVEMIND_DATABASE_URL,$(PG_DSN))
$(call dev_default,HIVEMIND_EMBEDDING_ENDPOINT,http://localhost:8001/v1)
$(call dev_default,HIVEMIND_EMBEDDING_MODEL,Qwen/Qwen3-Embedding-0.6B)
# Dev dim 512 (fast local vLLM). The code default is 1024 (ADR 0015); a
# pool provisioned at another dim fails loudly at `hivemind-migrate`.
$(call dev_default,HIVEMIND_EMBEDDING_DIM,512)
# Locally the environment is entirely ours, so a typo'd HIVEMIND_* variable
# fails startup instead of only warning (ADR 0032).
$(call dev_default,HIVEMIND_STRICT_ENV,true)
# Entity extraction (ADR 0016, SPEC §13): empty endpoint = OFF (empty
# `entities`, no LLM cost). Best-effort: a failure never blocks a write.
# Enable per target, e.g.
#   make api HIVEMIND_EXTRACTOR_ENDPOINT=http://localhost:8002/v1 \
#            HIVEMIND_EXTRACTOR_MODEL=qwen3.8-27b HIVEMIND_EXTRACTOR_API_KEY=dummy
$(call dev_default,HIVEMIND_EXTRACTOR_ENDPOINT,)
$(call dev_default,HIVEMIND_EXTRACTOR_MODEL,)
$(call dev_default,HIVEMIND_EXTRACTOR_API_KEY,)
# Per-agent credential for the Postgres-backed MCP runner (ADR 0009). Leave
# empty unless overriding; an agent's MCP config sets its own key.
$(call dev_default,HIVEMIND_MCP_KEY,)
# Bind host/port for the local REST API (`make api`, ADR 0010).
$(call dev_default,HIVEMIND_HOST,127.0.0.1)
$(call dev_default,HIVEMIND_PORT,8000)
# Port for the streamable-HTTP MCP runner: the host port of the mcp-http
# docker service (the container always binds 8088) and the port of
# `make mcp-http-dev`, so the runner never collides with `make api`.
# docker compose never reads the profile file, so the profile's value is
# passed on here.
HIVEMIND_MCP_HTTP_PORT ?= $(or $(shell sed -n -E 's/^[[:space:]]*(export[[:space:]]+)?HIVEMIND_MCP_HTTP_PORT[[:space:]]*=[[:space:]]*["'"'"']?([0-9]+).*/\2/p' $(ENV_PROFILE) 2>/dev/null | tail -n 1),8088)
export HIVEMIND_MCP_HTTP_PORT
DEV_DEFAULTS += HIVEMIND_MCP_HTTP_PORT

# `make test` runs the suite with the environment CI gives it
# (.github/workflows/tests.yml): of the dev defaults it keeps only the
# database DSN and the embedding dim, which match CI's and the pool
# `make migrate` provisions. The rest are for running the services; a test
# that saw them would pass or fail by how it was started (the MCP 421 that
# HIVEMIND_HOST caused). Only defaults set here are dropped: a shell export
# or `make VAR=...` still reaches the tests.
TEST_ENV_KEEP := HIVEMIND_DATABASE_URL HIVEMIND_EMBEDDING_DIM
TEST_ENV = env $(foreach v,$(filter-out $(TEST_ENV_KEEP),$(DEV_DEFAULTS)),$(if $(filter file,$(origin $(v))),-u $(v)))
PYTEST ?= uv run pytest
# pytest-xdist: one worker per CPU (at most 8, each opens connection pools),
# each on its own database `<name>_gw0`, ... (tests/conftest.py). `worksteal`
# hands each worker a contiguous run of tests (so a module's fixtures are
# mostly built once) and lets an idle worker take the tail of a busy one.
# `make test PYTEST_PARALLEL=` runs serially on the base database.
PYTEST_PARALLEL ?= -n auto --maxprocesses=8 --dist worksteal

.PHONY: help
help: ## Show this help
	@grep -E '^[a-zA-Z_-]+:.*?## ' $(MAKEFILE_LIST) | awk 'BEGIN {FS = ":.*?## "}; {printf "  %-12s %s\n", $$1, $$2}'

.PHONY: install
install: ## Install all dependencies (dev + runtime)
	uv sync

.PHONY: pg
pg: ## Start Postgres + pgvector (docker)
	docker compose up -d postgres

.PHONY: vllm
vllm: ## Start the local vLLM embedding server (CPU docker; Qwen3-Embedding on :8001)
	docker compose up -d vllm

.PHONY: up
up: ## Start the full local stack in docker (postgres, vllm, api :8000, admin :8089, portal :8090, mcp-http :8088; migrations are automatic, ADR 0018)
	docker compose up -d

.PHONY: pg-down
pg-down: ## Stop Postgres
	docker compose down

.PHONY: pg-reset
pg-reset: ## Stop Postgres and wipe its data volume
	docker compose down -v

.PHONY: migrate
migrate: ## Apply outstanding migrations (ADR 0020; provisions the embedding column at $(HIVEMIND_EMBEDDING_DIM) — changing the dim needs `make pg-reset` first)
	uv run hivemind-migrate

.PHONY: rollback
rollback: ## Roll back the most recent migration (ADR 0020; refuses 0001 — that direction is `make pg-reset` or a restore)
	uv run hivemind-migrate --rollback $(or $(N),1) \
		$(if $(and $(filter command line,$(origin DISCARD_AUDIT_ROWS)),$(filter 1,$(DISCARD_AUDIT_ROWS))),--discard-audit-rows) \
		$(if $(and $(filter command line,$(origin REVIVE_REVOKED_KEYS)),$(filter 1,$(REVIVE_REVOKED_KEYS))),--revive-revoked-keys) \
		$(if $(and $(filter command line,$(origin UNLOCK_LOCKED_KEYS)),$(filter 1,$(UNLOCK_LOCKED_KEYS))),--unlock-locked-keys)

.PHONY: schema-ref
schema-ref: ## Regenerate the schema.sql reference from the migrated pool (ADR 0020; generated, never applied)
	scripts/dump-schema-reference.sh

.PHONY: api
api: ## Run the REST API on :8000
	uv run hivemind-api

.PHONY: admin
admin: ## Run the admin panel on :8080 against the local REST API (ADR 0029; start `make api` first)
	HIVEMIND_ADMIN_API_URL=$${HIVEMIND_ADMIN_API_URL:-http://127.0.0.1:8000} HIVEMIND_PORT=8080 uv run hivemind-admin

.PHONY: portal
portal: ## Run the agent portal on :8081 against the local REST API (ADR 0095; start `make api` first)
	HIVEMIND_PORTAL_API_URL=$${HIVEMIND_PORTAL_API_URL:-http://127.0.0.1:8000} HIVEMIND_PORT=8081 uv run hivemind-portal

.PHONY: mcp
mcp: ## Run the MCP server over stdio (wire into your agent's MCP config)
	uv run hivemind-mcp

.PHONY: mcp-pg
mcp-pg: ## Run the Postgres-backed MCP server over stdio (HIVEMIND_MCP_KEY required; ADR 0009)
	uv run hivemind-mcp-pg

.PHONY: mcp-http
mcp-http: ## Run the hostable, multi-agent streamable-HTTP MCP server as a detached docker service (host port $(HIVEMIND_MCP_HTTP_PORT), default 8088; ADR 0010)
	docker compose up -d mcp-http

.PHONY: mcp-http-dev
mcp-http-dev: ## Run the streamable-HTTP MCP server as a local process instead of docker (port $(HIVEMIND_MCP_HTTP_PORT), default 8088, like mcp-http; ADR 0010)
	HIVEMIND_PORT=$(HIVEMIND_MCP_HTTP_PORT) uv run hivemind-mcp-http

.PHONY: mcp-http-down
mcp-http-down: ## Stop the mcp-http docker service
	docker compose down mcp-http

# The standalone stack (docker-compose.standalone.yaml): a Hivemind that
# stays up while you develop. Its database (`hivemind_live` on :5433) is
# NOT the one the test suite wipes — db_guard refuses that name, so a
# test run pointed at it fails loudly instead of TRUNCATE-ing it.
STANDALONE_COMPOSE ?= docker compose -f docker-compose.standalone.yaml

.PHONY: standalone
standalone: ## Start the standalone local stack (pg :5433 db hivemind_live, vllm :8101, api :8100, admin :8189, portal :8190, mcp-http :8188; survives `make test`)
	$(STANDALONE_COMPOSE) up -d

.PHONY: standalone-rebuild
standalone-rebuild: ## Rebuild the standalone images from the current source and recreate the services that changed (code changes do not reach the running stack with `make standalone`)
	$(STANDALONE_COMPOSE) up -d --build

.PHONY: standalone-down
standalone-down: ## Stop the standalone stack
	$(STANDALONE_COMPOSE) down

.PHONY: standalone-reset
standalone-reset: ## Stop the standalone stack and wipe its data volume
	$(STANDALONE_COMPOSE) down -v

.PHONY: test
test: ## Run the full test suite in parallel (unit + integration, one database per xdist worker; integration needs `make pg`), with only CI's dev settings
	$(TEST_ENV) $(PYTEST) $(PYTEST_PARALLEL)

.PHONY: test-unit
test-unit: ## Run unit tests only in parallel (no Postgres needed), with only CI's dev settings
	$(TEST_ENV) $(PYTEST) $(PYTEST_PARALLEL) tests/unit

.PHONY: measure-threshold
measure-threshold: ## Measure a search similarity threshold with the configured embedder (ADR 0062; e.g. after `make vllm`; set HIVEMIND_EMBEDDING_DIM to the deployment's)
	uv run python -m tests.eval.threshold

.PHONY: measure-close-match
measure-close-match: ## Measure the close-match bar for the search reply's loose note with the configured embedder (ADR 0148; set HIVEMIND_EMBEDDING_DIM to the deployment's)
	uv run python -m tests.eval.close_match

.PHONY: measure-ranking measure-versions measure-importance measure-query-instruction measure-embed-text measure-tags measure-longmemeval measure-vector-index measure-experiments measure-flags
measure-ranking: ## Measure the per-search recency hint variants (ADR 0073) against the shipped ranking with the configured embedder (e.g. after `make vllm`; set HIVEMIND_EMBEDDING_DIM to the deployment's)
	uv run python -m tests.eval.ranking

measure-versions: ## Measure the version-grouping cut-off with the configured embedder (ADR 0074; e.g. after `make vllm`; set HIVEMIND_EMBEDDING_DIM to the deployment's)
	uv run python -m tests.eval.versions

measure-importance: ## Measure the narrow importance factor (ADR 0088) with the configured embedder (e.g. after `make vllm`; set HIVEMIND_EMBEDDING_DIM to the deployment's; EVAL_IMPORTANCE_JSON=path also writes JSON)
	uv run python -m tests.eval.importance

measure-query-instruction: ## Measure the Qwen3 query instruction (ADR 0097) with the configured embedder (e.g. after `make vllm`; set HIVEMIND_EMBEDDING_DIM to the deployment's; EVAL_QUERY_INSTRUCTIONS='["..."]' adds variants; EVAL_QUERY_INSTRUCTION_JSON=path also writes JSON)
	uv run python -m tests.eval.query_instruction

measure-embed-text: ## Measure what goes into the embedded text (ROADMAP 4.2(a)): baseline summary+body vs +kind, +tags (the entity-name proxy) and both, with the configured embedder (e.g. after `make vllm`; set HIVEMIND_EMBEDDING_DIM to the deployment's; EVAL_EMBED_TEXT_VARIANTS='["..."]' adds variants; EVAL_EMBED_TEXT_JSON=path also writes JSON)
	uv run python -m tests.eval.embed_text

measure-tags: ## Measure topic tags in the keyword index (ADR 0172), without vs with, on a scratch Postgres (HIVEMIND_DATABASE_URL, TRUNCATEd like `make test`) with the configured embedder (set HIVEMIND_EMBEDDING_DIM to the deployment's; EVAL_EMBED_CACHE=dir caches vectors; EVAL_TAGS_SETS=corpus|vocabulary; EVAL_TAGS_EMBEDDER=hash for a smoke run; EVAL_TAGS_JSON=path also writes JSON)
	uv run python -m tests.eval.tags

measure-longmemeval: ## Measure search-only recall on LongMemEval_S with the configured embedder (e.g. after `make vllm`; set HIVEMIND_EMBEDDING_DIM to the deployment's; EVAL_LONGMEMEVAL_PATH=file or a one-time download; EVAL_LONGMEMEVAL_PER_TYPE=N samples N per question type; EVAL_EMBED_CACHE=dir caches vectors on disk and resumes; EVAL_LONGMEMEVAL_JSON=path also writes JSON)
	uv run python -m tests.eval.longmemeval

measure-vector-index: ## Measure the HNSW index against an exact scan on the golden set (ADR 0025; needs `make pg`; hash embedder, so no vLLM; TRUNCATEs HIVEMIND_DATABASE_URL's database like `make test`; VECTOR_INDEX_EVAL_FILLER=N sets the distractor count)
	$(TEST_ENV) $(PYTEST) tests/integration/test_vector_index_recall.py -m measurement -s

measure-flags: ## Simulate feedback over time with confirmed flags halved and in full (ADR 0106; pure arithmetic, about 30 s, no Postgres, no embedder)
	uv run python -m tests.eval.flag_dynamics

measure-experiments: ## Re-run the settled decay, recency-floor and rrf_k experiments on the age-varied fixture and print their tables (ROADMAP §4.4, §4.6; no Postgres, no embedder; the default run keeps their guards)
	$(TEST_ENV) $(PYTEST) tests/eval/test_decay_experiment.py tests/eval/test_rrf_k_experiment.py -m measurement -s

# Hermes's install scan blocks a plugin it rates dangerous, even with --force.
# The pin is Hermes v1.0.2; move it to each new Hermes release, with the
# ruamel.yaml that release pins in its pyproject.toml (the scan imports it).
HERMES_REPO ?= https://github.com/NousResearch/hermes-agent
HERMES_REF ?= 750c82d8c6ea29fe0d431cd71d4baef86692eb64
HERMES_SCAN_DEPS ?= ruamel.yaml==0.18.16
HERMES_SOURCE ?= .cache/hermes-agent

.PHONY: hermes-scan
hermes-scan: ## Run Hermes's install scan over the plugin and fail if Hermes would refuse it (fetches Hermes at HERMES_REF into HERMES_SOURCE; needs git and uv)
	@if [ "$$(git -C $(HERMES_SOURCE) rev-parse HEAD 2>/dev/null)" != "$(HERMES_REF)" ]; then \
		rm -rf $(HERMES_SOURCE) && git init -q $(HERMES_SOURCE) && \
		git -C $(HERMES_SOURCE) fetch -q --depth 1 $(HERMES_REPO) $(HERMES_REF) && \
		git -C $(HERMES_SOURCE) -c advice.detachedHead=false checkout -q FETCH_HEAD; \
	fi
	uv run --no-project --with '$(HERMES_SCAN_DEPS)' python -I scripts/hermes-scan.py $(HERMES_SOURCE) plugins/hivemind

.PHONY: sync-client-text
sync-client-text: ## Copy the server instructions and the hivemind skill, without their plugin-only lines, and the Stop hook's reminder into the hivemind-memory packages (a unit test checks the copies)
	uv run python clients/sync_text.py

.PHONY: sync-antigravity-skills
sync-antigravity-skills: ## Copy plugins/hivemind/skills into plugins/antigravity/skills (Antigravity 1.5.8 refuses a link there; a unit test checks the copy)
	rm -rf plugins/antigravity/skills
	cp -R plugins/hivemind/skills plugins/antigravity/skills

.PHONY: check
check: ## Type-check + lint (mypy strict + ruff)
	uv run mypy
	uv run ruff check src tests clients
	uv run ruff format --check src tests clients

.PHONY: format
format: ## Auto-format + fix lint issues
	uv run ruff format src tests clients
	uv run ruff check --fix src tests clients
