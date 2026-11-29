# Refactoring review of the whole codebase (2026-11-29)

- **Main checked:** `8fdfa32` (after #553; v2.34.0 plus the test suite review).
- **Asked for:** a thorough look for refactoring opportunities in the whole codebase: server, admin panel and portal, the agent plugin for every harness, the client packages, scripts and CI.
- **Not re-raised:** the findings of the 2026-11-26 refactoring review (#516-#525), the 2026-11-10 and 2026-11-15 readability reviews, the 2026-11-01 refactor review, and what they left alone on purpose. Also the owner's decisions: `config.py` stays whole, the hand-built `EntryFilters` are held together by the parity test, the `MemoryStore`/`PgStore` twins are by design, the per-harness plugin copies are required by the harnesses.
- **Focus:** what changed since `d9b4438` (UI refresh #526/#527, client package features #543-#548, Hermes incognito #542/#547, Oh My Pi 19.2 #539, CI shards #552) and the corners the earlier reviews passed over: the Postgres plumbing below the store areas, the `hivemind-keys` CLI, the composition roots, the OpenCode plugin, the front-end dialogs, the toolchain pins.
- **Method:** a duplicate-window scan (six normalised lines, Python and JavaScript, every repeat checked by hand), every function over 55 lines, every class or constant defined under the same name twice, every place a toolchain version is pinned, every name in `src/` referenced nowhere else (none found: the hits are decorators, validators and routes). Line numbers point into `8fdfa32`.

## Result

The layers still hold and #516-#525 did what they set out to do. What is left is mostly one level below where the earlier reviews looked: plumbing that two classes each wrote for themselves, a step sequence that the CLI and the authenticator both spell out, one composition root copied into a second dataclass, and a dialog pattern the admin panel and portal repeat six times.

## Findings, ranked by value against risk

| # | Finding | Value | Risk | Reviewer |
|---|---|---|---|---|
| A | The lazy asyncpg pool is written twice; the authenticator repeats its acquire block nine times | medium-high | medium | yes (connection pool) |
| B | Key steps spelled out in both `store/auth.py` and the `hivemind-keys` CLI; the CLI shadows two domain error names | medium | low-medium | yes (keys) |
| C | Six front-end dialogs repeat the preview-then-confirm flow; both shells repeat the page render | medium | low-medium | no |
| D | `HivemindApp` repeats every `Services` field; four runners repeat the same `build_services` call | medium-low | low | no |
| E | The OpenCode plugin's v1 and v2 halves repeat their reminder rule, server entry and system text | medium-low | low | no |
| F | Toolchain versions pinned in four files with nothing keeping them in step | medium-low | very low | no |
| G | Two wire shapes live in the domain instead of `wire.py` | low | very low | no |

### A. The lazy pool, written twice (medium-high, medium)

`PgConnections.__init__`/`_ensure_pool`/`close` (`store/pgstore/connection.py:58-115`) and `PgAuthenticator.__init__`/`_ensure_pool`/`close` (`store/auth.py:154-189`) are the same 30 lines: the same five attributes, the same double-checked `asyncio.Lock`, the same seven-argument `make_pool` call that unpacks `PoolTimeouts` field by field. The tests confirm it: `tests/unit/test_pool_creation_race.py:30-36` and `tests/unit/test_pgstore_pool.py:22-29` run every case twice, once per copy. A fix to one (say, closing a half-built pool) has to be remembered in the other.

On top of that, every `PgAuthenticator` method opens with `pool = await self._ensure_pool()` and `async with pool.acquire(timeout=self._acquire_timeout) as conn` (`store/auth.py:198`, `:216`, `:226`, `:244`, `:272`, `:289`, `:299`, `:309`), six of them followed by `conn.transaction()`. `PgConnections` already names these `_connection()` and `_transaction()` (`connection.py:93-104`).

**Fix:** a `LazyPool` in `store/pool.py` that owns the dsn, sizes, timeouts, the lock and the pool, with `get()`, `acquire()`, `transaction()` and `close()`; `make_pool` takes the `PoolTimeouts` it is given. `PgConnections` and `PgAuthenticator` each hold one, and the authenticator's methods read `async with self._pool.transaction() as conn`. The two pools stay separate (the authenticator runs its own lane, `test_pgstore_pool.py:5`); the double-checked lock, the acquire timeout and the timeouts reach `asyncpg` unchanged. The race and pool-size tests test `LazyPool` once, plus one check per owner that it threads its settings through.

### B. Key steps written in two places (medium, low-medium)

#516 gave the credential SQL one home (`store/credential_sql.py`). The steps built from it are still written twice:

- **Replace an agent key:** lock the agent row, refuse unless active, delete the old key returning its hash, insert the new one, audit both fingerprints. `PgAuthenticator.replace_agent_key` (`store/auth.py:238-268`) and the CLI's `_rotate_agent` (`store/keys.py:230-257`) are line-for-line the same apart from the error they raise and the audit actor.
- **Replace the org key:** `ORG_KEY_LOCK`, `DELETE_ORG_KEYS`, `ISSUE_ORG_KEY` in `PgAuthenticator.rotate_org_key` (`auth.py:296-305`) and `_replace_org` (`keys.py:295-301`).
- **Issue an admin key:** `auth.py:307-313` and `keys.py:166-171`.
- **Nine connect/transaction/close blocks** in the CLI (`keys.py:157`, `:188`, `:235`, `:266`, `:286`, `:347`, `:380`, `:399`, `:436`), the same shape #520 folded in the migration tests.
- **Shadowed names:** the CLI defines its own `UnknownFleet(Exception)` (`keys.py:98`) and `AgentNotActive(Exception)` (`keys.py:111`), while the domain has `UnknownFleet(KeyError)` (`domain/access.py:82`) and `AgentNotActive(InvalidAgentStatus)` (`domain/access.py:134`) with other meanings. A reader of `keys.py` cannot tell from the name which one is meant, and an import of both would collide.

**Fix:** the shared steps as small functions next to the SQL (`replace_agent_key_rows(conn, name) -> KeyReplacement`, `replace_org_key(conn) -> str`, `insert_admin_key(conn) -> str`), each called by both modules after their own status check and before their own audit; a `_transaction(dsn)` context manager in the CLI; the two CLI errors renamed so they no longer reuse domain names. The SQL text and the order of statements inside each transaction stay as they are (checked by dumping the statements each path sends before and after). Not recommended still: routing the CLI through `AccessService` (the 2026-11-26 review's reasons hold).

### C. The preview-then-confirm dialogs (medium, low-medium)

Six dialogs run the same flow: build a request body, show a "Looking at…" line, ask the API for a dry run, drop the answer if a newer request started meanwhile, render it, show the confirm field, and on any input change throw the preview away. Each keeps its own `ticket` counter and stale check:

- `admin/static/cleanup.js:37-74`
- `admin/static/merge.js:107-147` (merge) and `:210-250` (move agents)
- `admin/static/retire.js:40-59`
- `admin/static/offboard.js:49-71`
- `portal/static/cleanup.js:117-150`

The stale-answer guard is the subtle part (`if (mine !== ticket || !preview) return;` and `if (mine === ticket) …` in the `catch`), and each copy has to get it right on its own; the error and loading paragraphs are copied with it. The shell's page render is the same story at a smaller scale: `route()` in `admin/static/admin.js:80-108` and `portal/static/portal.js:27-54` share the render-into-a-fresh-container block (loading line, `superseded` marker, replace only if still current, the "Could not load this page" card) word for word.

**Fix:** a `previewer({ holder, loading, request, show, onShown, onCleared })` in `ui.js` that owns the counter, the stale guard and the loading and error lines, and returns `run()` and `clear()`; each dialog keeps its own body builder and rendering. A `renderPage(page, view, isCurrent)` beside `showShell` for the two routers. The node-run front-end tests and `test_admin_panel.py`'s module map cover the shared modules.

### D. The composition root, copied (medium-low, low)

`HivemindApp` (`api/deps.py:43-70`) declares the same sixteen service fields as `Services` (`services/wiring.py:28-47`), and `create_app_for_config` copies them one by one (`api/main.py:54-76`). A new service is therefore added in four places (the service, `Services`, `build_services`, `HivemindApp` and its constructor call), not two. Separately, all four runners call `build_services(store, embedder, settings.search_config(), extractor=…, authenticator=…, require_stored_keys=settings.require_stored_keys)` (`api/main.py:45`, `mcp/http.py:294`, `mcp/runners.py:33`, `:101`).

**Fix:** `HivemindApp` holds the `Services` it was built from (`app.services.read_service`), plus the ports and the two REST settings it adds; and a `build_services_for(settings, store, embedder, …)` next to `build_services` that the runners call. Mechanical; the OpenAPI document stays byte-identical.

### E. The OpenCode plugin's two halves (medium-low, low)

`plugins/hivemind/opencode/hivemind.js` carries an OpenCode v1 implementation (`:162-257`) and a v2 one (`:262-365`) on purpose, but they repeat more than the API difference needs: `remind()` (`:169-188` and `:265-279`) repeats the whole due-check, the server entry is built twice (`:213-219`, `:295-301`, differing only in `enabled` vs `disabled`), the system text with the one-shot compaction sentence twice (`:222-227`, `:323-329`), and the "this event ends a turn" test twice (`:248-253`, `:352-356`).

**Fix:** `reminderDue(s)`, `serverEntry(url, key)`, `systemText(s)` and `endsTurn(type, reason)` at module level; each half keeps only what its API needs (how it sends the prompt, how it registers). The `tests/unit/agent_plugin/test_opencode.py` and `test_kilocode.py` node runs cover both halves.

### F. Toolchain pins with no check (medium-low, very low)

- uv `0.13.10`: `.github/workflows/tests.yml:24`, `.github/workflows/publish-clients.yml:49` (a literal, not the env), `Dockerfile:23`, `.claude/hooks/session-start.sh:19`.
- Python `3.14.10`: `tests.yml:25-26`, `session-start.sh:20` (and the base-image digest comment, `Dockerfile:14`).
- pgvector `0.8.7`: `tests.yml:78` and `:136` (same digest twice), `session-start.sh:21`.

The 2026-11-27 dependency refresh had to find each by hand. Nothing fails when one is missed.

**Fix:** `tests/unit/test_toolchain_pins.py` reads each file and asserts the copies agree (uv, Python, pgvector; the two service images identical); `publish-clients.yml` gets the same `UV_VERSION` env as `tests.yml`. No workflow behaviour changes.

### G. Wire shapes in the domain (low, very low)

`wire.py` is "the canonical wire mappers in a neutral module" (AGENTS.md), and holds all of them but two: `Standing.as_dict` (`domain/access.py:234-256`, the `hive_whoami` and `GET /v1/whoami` shape) and `FleetPhase.as_dict` (`domain/fleet_phase.py:68-70`). The surfaces call both (`mcp/app.py:637`, `:772`, `api/schemas/agents.py:165`, `api/schemas/fleets.py:41`). **Fix:** `wire.standing_dict` and `wire.fleet_phase_dict`; the domain keeps the data and the hint text. `test_wire_contract.py` already pins both shapes.

## Looked at and left alone

- **The Python client's spelled-out keyword arguments** (`clients/python/src/hivemind_memory/client.py:316-489`): `search`, `list` and `write` each repeat their parameters in the signature and the call, `write` in two overloads as well. `**options: Unpack[WriteOptions]` would shorten it, but a mistyped argument would then reach the server instead of raising `TypeError`, and the 3.10 floor needs `typing_extensions`. The explicit form is what IDEs show users; it stays.
- **Client parity:** the Python client pages through `list_tools` (`client.py:228-243`) and the TypeScript one reads one page (`client.ts:118`). The server has ten tools and no paging, so nothing is lost; noted for the next client change, not a refactor.
- **`Settings` mirrors 22 `SearchConfig` fields** (`config.py:295-316`, `:412-435`): the owner keeps `config.py` whole, and `test_search_service.py:263` compares the two.
- **Per-harness reminder logic** (Pi `extensions/hivemind.ts`, Hermes `__init__.py`, OpenCode, DeepSeek Harness, Cline, the shell hooks): each harness loads its own language and packaging, and `tests/unit/agent_plugin/test_reminder_texts.py` keeps the texts identical. Sharing one module across Pi and OpenCode would tie two loaders to one file layout.
- **`plugins/hivemind/bin/hivemind-incognito`** (344 lines): one `case` branch per harness, each with the reason it exists. Long, but each branch reads alone.
- **`AccessService`** (646 lines): agents, fleets, keys, whoami. Splitting fleets out would move about 90 lines and every fleet route; after #524 it reads as one access area. Revisit if it grows.
- **MCP `hive_feedback` and `hive_register` replies** are built inline (`mcp/app.py:681-697`, `:752-759`): their REST twins answer a different shape (`FeedbackOut`, `RegisteredAgentOut`), so there is no shared wire shape to extract.
- **`webapp`, `admin/app.py`, `portal/app.py`:** the two apps are thin calls into `create_proxy_app`; nothing left to fold.
- **Embedder and extractor:** already share `ProviderClient` (#443).
- **CI setup steps** (install uv and Python, `uv sync --locked`) repeat in three jobs of `tests.yml`. A composite action would add a file and a level of indirection for two short steps; F's check covers the version drift, which is the real risk.
- **Dead code:** none found in `src/`.

## Suggested order

F and G first (small, no behaviour). Then A with a reviewer, B after A (both touch `store/auth.py`), D, C and E. Each is its own PR.
