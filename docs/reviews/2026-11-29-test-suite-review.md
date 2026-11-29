# Test suite review: every suite, for speed and reliability

Read against `7cfc95a` (v2.34.0), 2026-11-28/29. Builds on the earlier test reviews of 2026-11-01, 2026-11-10, 2026-11-12 and 2026-11-15, whose fixes (DELETE reset, migration parse memo, `wait_until_blocked`, shared fixtures, worksteal, CI fsync off) are not repeated here.

Scope: the server suite (unit, Postgres integration, eval), the agent plugin tests (they run inside the server suite, `tests/unit/agent_plugin/`), the `hivemind-memory` packages (Python and TypeScript, unit and live), the admin panel and portal tests (also Python, `tests/unit/test_admin_panel.py`, `test_portal*.py`) and the CI workflow.

## Result

- **One flaky test family, fixed in [#551](https://github.com/monochrome-muncher/hivemind/pull/551).** The Postgres vector tests failed in 3 of about 20 local full runs. CI had not hit it in its last 100 runs, but nothing prevented it.
- **CI's critical path was the server test job, and the suite is CPU-bound.** Splitting it across three runners in [#552](https://github.com/monochrome-muncher/hivemind/pull/552) cut the workflow from 76 s to 57 s on its first run: the longest test shard took 48 s, against 74 s for the single job. **Client packages** (54 s) is now the longest job.
- **The server suite itself is at its floor**, as the 2026-11-15 review found. Nothing here removes tests or coverage.
- The client package suites take 1-2 s each, and nothing in them is worth changing.

## Measurements

Local container: 4 CPUs, Postgres 16 + pgvector 0.8, fsync off as in CI.

| Suite | Tests | Time |
|---|---|---|
| Server, `pytest -n 4 --dist worksteal` | 4,794 + 1 skip | 34-42 s wall (varies run to run) |
| of which `tests/unit` + `tests/eval` | 3,976 | 16 s alone |
| of which `tests/integration` without migrations | 776 | 19 s alone |
| of which `tests/integration/test_migration.py` | 43 | 12 s alone, 27 s serial |
| `clients/python` (Python 3.10) | 57 + 2 live | 2.3 s (mypy 6.8 s) |
| `clients/typescript` (Node 22) | 28 + 2 live | 1.3 s with both compiles |

CI, main's last run (46117224554): **Unit + Postgres tests** 74 s (pytest 47 s, setup 22 s), **Client packages** 50 s, **Hermes install scan** 11 s, **Lint + type-check** 11 s. The workflow's wall time is the test job's.

Where the server suite's time goes (sum of per-test durations, 125 s across the four workers):

- `test_migration.py`: 38 s (30%), almost all of it real DDL plus yoyo's own work: a new psycopg connection per migration step (`backend.copy()`, 1,355 calls in the module), a check of yoyo's internal schema per connection, and an entry-point lookup per `get_backend` (2.5 ms each, 381 calls). Parsing is already memoised (`tests/integration/conftest.py:19-47`).
- Subprocess tests in the unit suite: `test_db_guard.py` (6.6 s for 3 tests that run pytest itself, `tests/unit/test_db_guard.py:83`, `:115`), `test_stop_hook.py` (5.2 s, 81 tests that run the real hook scripts), `test_drift_check.py` (3.1 s). Each one exercises a real process boundary, which is what it tests.
- Collection: 3.3-3.6 s per worker, before the first test. About 0.6 s of it is importing the MCP SDK, and the rest is pytest building 4,800 items.
- Between the first and last test the workers are busy 35 s each and finish within 1.5 s of each other. Worksteal balances well.

**The suite is CPU-bound.** The unit and migration parts overlap hardly at all: 16 s and 12 s alone, 27 s together. The xdist workers (Python) and Postgres (the DDL) compete for the same four CPUs. This is why more workers did not help in 2026-11-15 (`-n 6` here: 35 s against 36 s), and why another runner does.

## Findings

### 1. Flaky Postgres vector tests (fixed, #551)

Failures seen: `store_contract/test_search.py::test_vector_search_ranks_nearest_first[pg]`, `::test_similar_entries_score_a_zero_vector_as_zero_not_nan[pg]`, `store_contract/test_entry_restore.py::test_restore_puts_a_withdrawn_memory_back_and_search_finds_it[pg]`. All three expect an exact nearest-first answer from two or three rows. There were two causes.

- **Dead rows.** `reset_tables` empties the tables with `DELETE` (`tests/pg.py:110`), which is fast, but the dead rows stay in `entries` and in its HNSW index until autovacuum runs. As the table grows, a sequential scan looks more expensive, so the planner switches to the index, and an HNSW scan over many dead elements can miss a live row. Reproduced every time by seeding 3,000 rows and deleting them before the module: 2 failures. The fix truncates instead once `entries` is larger than two pages. In a full run that happens 34 times out of 474 resets, so the DELETE speed-up stays. With fsync on (the `make pg` default) a full TRUNCATE costs 28 ms against 0.7 ms for the DELETE, so about 1 s of worker time per run.
- **Zero vectors.** pgvector's cosine HNSW index never contains a zero vector, so the zero-vector case (`test_search.py:75`) can pass only with an exact scan. Reproduced every time with `enable_sort=off` on the database. Its Postgres arm now runs on a second store with `enable_indexscan=off` (`exact_scan` in `store_contract/helpers.py`). With `enable_sort=off` set on every worker database, the only other integration test that fails is the plan test that asserts a plan. So no other test depends on the scan type.

Product note, not a test problem: in production too, the HNSW scan skips zero-norm entries and can miss rows when many dead versions sit in the index between vacuums. ADR 0025 already treats vector search as approximate, and nothing new needs deciding.

### 2. CI runs the CPU-bound suite on one runner (fixed, #552)

`.github/workflows/tests.yml:113-114` ran the whole suite on one 4-CPU runner. #552 makes it a matrix of three shards: `tests --ignore=tests/integration`, `tests/integration --ignore=tests/integration/test_migration.py`, and `tests/integration/test_migration.py`. Together they cover `tests/` by construction (3,976 + 776 + 43 = the full 4,795), and a new directory outside `tests/integration` lands in the first shard. The longest shard locally is 19 s, against 34-42 s for one run. On #552's first CI run the pytest steps took 30 s (unit), 24 s (integration) and 25 s (migrations), against 47 s for the single job. The jobs took 48, 41 and 40 s, against 74 s. The CI runners are about twice as slow as the local container, so shard balance there differs from the local numbers. The cost is two more runners for about a minute each, which is free on a public repository. The check names gain a suffix. `main` has no branch protection, so no required check needs updating.

The same PR drops the **Apply migrations** step (`tests.yml:106`): each xdist worker migrates its own `hivemind_gw<N>`, so the service database it migrated was never used. A full run with that database's schema dropped is green. `hivemind-migrate`'s `main()` is covered by `tests/unit/test_migrate_dsn.py`, and the Client packages job still runs it.

### 3. Looked at and left alone

- **The migration tests' yoyo overhead.** Memoising `get_backend_class` (about 1 s) or reusing yoyo connections would need more test-only patches of yoyo internals, for 1-2 s of wall time. The 2026-11-10 review dropped the first for the same reason. The per-migration rollback tests are the only check that each frozen `.rollback.sql` still works, so they stay.
- **`_rollback_chain` reads and parses the chain up to three times** per CLI rollback (`src/hivemind/store/migrate.py:156-161`, about 0.7 s of sqlparse outside the test memo). This is the operator path and runs rarely. It is noted here and not changed, since a change there needs its own risk review.
- **Subprocess tests** (db guard, hooks, drift check): each tests a real process boundary, they spread across workers, and none is on the critical path.
- **The Python client's `http_server` fixture** costs about 0.2 s per test for uvicorn's shutdown (`clients/python/tests/conftest.py:87-97`): 1 s of a 2.3 s run, in a job that is not the critical path.
- **The TypeScript package compiles twice per `npm test`** (`clients/typescript/package.json:46`), and CI runs `npm test` twice (`tests.yml:170`, `:186`): about 1 s in all.
- **The live-server wait loop** sleeps 1 s between probes (`tests.yml:178`), so it costs at most 1 s. Now that **Client packages** is the longest job (54 s: 9 s to start the runner, 5 s each to install Node, type-check and run the unit tests), this is where the next few seconds would come from. Each step there is short, so none was worth a change.
- **Caching uv's Python download** with an action would save 2-3 s per job, at the cost of a new third-party action. Not worth it.

## PRs

| PR | What | Effect |
|---|---|---|
| [#551](https://github.com/monochrome-muncher/hivemind/pull/551) | `reset_tables` truncates once `entries` has grown; the zero-vector case asks for an exact scan | flaky vector tests fixed; suite time unchanged |
| [#552](https://github.com/monochrome-muncher/hivemind/pull/552) | three CI shards, redundant migrate step removed | workflow 76 s to 57 s; longest test job 74 s to 48 s |
