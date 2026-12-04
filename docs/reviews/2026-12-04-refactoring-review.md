# Refactoring review of the whole codebase (2026-12-04)

- **Main checked:** `fe8294d` (after #581; v2.34.3 plus #574-#581).
- **Asked for:** a full and thorough look for refactoring opportunities, to make the codebase easier to maintain for agents and easier to understand for people.
- **Not re-raised:** what the 2026-11-10 and 2026-11-15 readability reviews and the 2026-11-26 (#516-#525) and 2026-11-29 (#554-#560) refactoring reviews fixed or left alone on purpose, and the owner's standing decisions (`config.py` stays whole, the `MemoryStore`/`PgStore` twins are by design, the per-harness plugin copies are required by the harnesses).
- **Covered:** the server (domain, services, store, API, MCP), the admin panel and portal, the agent plugin and skills, the `hivemind-memory` client packages, the tests, and the docs that orient agents (AGENTS.md, CONTEXT.md, docs/code-tour.md).
- **Method:** a duplicate-window scan over Python and JavaScript, every repeat checked by hand; every literal that also has a name; every rule written in two layers; the longest functions and test modules; the glossary against the words the code and the UI actually use. Line numbers point into `fe8294d`.

## Result

The layers still hold, and the earlier reviews did what they set out to do. What was left is smaller and mostly of one kind: a rule or value that has a name in one place and is written out again by hand in another, so a change to one has to be remembered in the other. Every fix below is a pure refactor: no wire value, schema, agent-facing text or behaviour changes, except where a PR says so (one 503 detail text in #586).

## Fixed

| PR | Finding | Evidence in `fe8294d` |
|---|---|---|
| #582 | Four admin dialogs (redact, move to self, restore, withdraw) each built the same "reason, confirm, act, toast" dialog; six modules spelled the plural by hand | `admin/static/drawer.js`; `merge.js:38`, `:40`, `:323`, `agents.js:363`, `lists.js:123` |
| #583 | Pi, OpenCode and DSH reminder tests sat in one module named for another harness; the stop and compaction texts were repeated per test | `tests/unit/agent_plugin/` |
| #584 | The admin and portal JavaScript keep their own lists of audit actions, trust levels, kinds, verdicts, scopes, entry states and fleet phases, with nothing checking them against the Python enums | `admin/static/audit.js`, `ui.js`, `merge.js`, `fleets.js`, `overview.js`, `offboard.js` |
| #585 | One 2,198-line migration test module mixed runner, rollback-step and per-migration tests | `tests/integration/test_migration.py` |
| #586 | `key_locked`, `store_unavailable`, its message and the Retry-After seconds written separately by REST and MCP | `api/deps.py:83`, `:135`, `:138`, `:141`; `mcp/errors.py:33`, `:36`; `mcp/http.py:100` |
| #587 | Two services each hand-rolled a TTL cache with a generation guard | `services/tag_directory.py:33-66`, `services/fleet_activity.py:34` |
| #588 | "Needs the agent's own key, and not dormant" written by hand in three services, the refusal copied word for word | `services/agent_cleanup.py:86-92`, `services/agent_history.py:32-38`, `services/access.py` `lock_own_key` |
| #589 | One 1,172-line admin test module mixed the proxy tests with the JavaScript module tests | `tests/unit/test_admin_panel.py` |
| #590 | `reextract()` ran its batch loop, stop checks, classification and report in one long function | `store/reextract.py:118` |
| #591 | The Hermes incognito sentence was wrapped mid-word, so it could not be grepped like its other copies | `plugins/hivemind/__init__.py:64` |
| #592 | CONTEXT.md told everyone to avoid "memory", while the READMEs, admin panel and portal use it for people | `CONTEXT.md:15-17` |
| #593 | SQL fragments (verdict counts, note checks, entry locks and selects, the JIT switch, audit parameters) spelled out in several pgstore modules | `store/pgstore/sql_common.py`, `feedback.py`, `metrics.py`, `entries.py`, `audit.py` |
| #594 | `hive_whoami` re-derived the read and write rules from a bare `key_kind` string in two private helpers | `services/access.py:515-521`, `:589`, `:599` |
| #595 | "up to 10/16" in tool texts beside `MAX_GET_IDS`/`MAX_FEEDBACK_IDS`; five copies of the default page size; status tags and the admin actor as literals; a `getattr`/`cast` lazy loader | `mcp/contract.py:91`, `:135`; `api/routes/admin_entries.py:59-63`, `portal.py:64`; `api/main.py` |
| #596 | Tests carried their own copies of a ticking clock, a draft builder, a write helper and the DSN | `TickingClock` in `tests/unit/test_agent_cleanup.py:42`, `test_fleet_merge.py:45`, `test_fleet_move.py:44`, `test_relied_on_changed.py:29`; nine `_dsn` copies |
| #597 | The migration runner chose its texts and steps by a `work: str` flag and opened and closed each connection by hand; the store imported `default_actor` from the CLI module | `store/migrate.py:289-310`, `:376-382`; `store/keys.py:142` |

## Left alone, and why

- **The client packages' TypeScript and Python halves differ** in four places: TypeScript lists tools once while Python pages through them (`clients/typescript/src/client.ts:118` vs `clients/python/src/hivemind_memory/client.py:228-236`), TypeScript sets no timeout (`client.py:55` uses 30 s, 300 s read), an empty `url`/`apiKey` option counts as set in TypeScript (`client.ts:47`, `??`) but not in Python (`or`), and `toAnthropic` forces `type: "object"` (`formats.ts:26`). Aligning them changes behaviour, so it is the owner's call.
- **`maxItems` on the MCP `entry_ids` schemas.** It would match the limits the server enforces, but it changes the published tool schema.
- **The cleanup "expected totals" rule** stays in the REST routes (`api/routes/portal.py:269-284`): in the service it would change the service contract and, on the portal, the order of 403 and 422 for a dormant agent.
- **Pin restore after a fleet merge** (`store/pgstore/fleet_merge.py:455-477`) repeats part of the pin rules; merging them touches undo, medium risk for little gain.
- **The activity, metrics and Prometheus caches** (`services/activity.py:55-80`, `services/metrics.py:47`) have different keys and eviction than `TtlCache`; forcing them into it would add options, not remove code.
- **Route docstrings that say "up to 10/16"** stay literal: they feed OpenAPI, and an f-string is not a docstring.
- **The REST test client duplication, the `test_api_endpoints.py` split (1,355 lines) and the integration `store_pool` fixture**: worth doing, but each is a large test-only move best done on its own after these land.
- **Test module names that no longer fit** (`test_input_hardening_followups.py`, the four `test_*pool*.py` modules, `test_mcp_app.py:1` saying "six tools" where there are ten): renaming churns history for little gain; the docstring can be fixed in passing.
- **ADR references in `src/`** (about 1,900 lines cite one): dense, but they are how agents find the reason behind a rule, and the route docstrings feed OpenAPI.
- **The Cline hook state-directory duplication**: it is security-relevant shell, copied per harness on purpose.

## Checks

Every PR ran `make check`, the unit suite and the Postgres suites it touches, and is green in CI. The store refactor captured the SQL each touched method sends before and after (identical up to whitespace and keyword case); the constants refactor dumped the OpenAPI document and the MCP tool texts before and after (byte-identical); the whoami refactor adds a parity test over all 44 key kind, trust level and home-fleet combinations; the migration runner refactor was reviewed for lock and error-path equivalence.
