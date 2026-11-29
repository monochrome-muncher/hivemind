# Bug and security hunt, 2026-11-29

Baseline: `main` at b1c38a2 (2.34.0 plus the unreleased #551-#560). The last
weekly security audit covered up to 6226951, so everything merged since then
(#495-#560) got a line-by-line read, the refactors #554-#560 most of all. The
rest of the repository got a targeted read plus fuzzing.

## Result

One real bug, low severity, fixed in its own PR. No security vulnerability
found. Nothing in #554-#560 changed behaviour in a way that matters for
access or keys.

| # | Severity | What | Fix |
|---|---|---|---|
| 1 | Low (robustness) | An entry id holding a lone surrogate makes the "unknown entry" answer impossible to encode: a 500 on REST, a raw tool error on MCP | #561 |

## 1. Lone surrogate in an entry id breaks the answer (low)

JSON can carry a lone surrogate (`"\ud800"`), and Python decodes it into a
`str` that has no UTF-8 form. Every text field is refused with
`invalid_input` when it holds one (`domain/validation.py` `check_no_nul`),
but entry ids are not checked: `services/chain.py:27` `_can_name_entry`
only rules out NUL and over-long ids, so the id goes on as "unknown" and is
echoed back:

- `services/read.py:138` lists it in the batch read's `not_found`;
- `services/feedback.py:178` names it in the batch feedback's
  `unknown entries: ...`;
- the single-id paths (`hive_get`, `hive_withdraw`, `hive_pin`,
  `hive_feedback`) answer `unknown entry: <id>`.

Encoding that answer fails:

- REST: `POST /v1/entries/get {"entry_ids": ["\ud800"]}` and
  `POST /v1/feedback {"entry_ids": ["\ud800"], "verdict": "helpful"}`
  answer **500** with a traceback in the log (memory store and Postgres
  both; reproduced).
- MCP: `mcp/server.py:110` `to_json(result)` raises
  `PydanticSerializationError`, so the SDK answers a bare
  "Error executing tool hive_get" instead of our error envelope, and the
  metrics count it as `raised`, not as a refusal.

Who can reach it: only a caller with a valid key, about its own malformed
input. No data is exposed. The cost is a 500 and a log traceback per call.

Fix: `_can_name_entry` refuses a lone surrogate with `InvalidInput`
("entry id must not contain lone surrogate characters"), through a new
`check_encodable` in `domain/validation.py` that `check_no_nul` now uses
too. Every read, feedback, pin and withdrawal by id goes through it, so all
surfaces answer `invalid_input` (422 on REST). A NUL id stays `not_found`,
as `tests/unit/test_input_hardening.py` and `test_batch_get.py` pin. One
behaviour change: a batch (`entry_ids`) holding such an id is refused as a
whole, as an over-long batch already is.

## The API key formats (open question from the refactoring review)

The server issues `hm_` + `secrets.token_urlsafe(32)` (`store/auth.py:75-77`,
43 characters); the `hivemind-keys` CLI issues `hm_` + `secrets.token_hex(32)`
(`store/keys.py:142-144`, 64 hex characters). Both are 32 bytes (256 bits)
from the OS CSPRNG, and both are stored only as their SHA-256 hash
(`store/credential_sql.py` `key_hash`). Nothing in the server, the plugins or
the client packages parses, validates or redacts a key by its shape (searched
for `hm_` patterns). So the difference has **no security relevance**; unifying
it is cosmetic and stays your call.

Update: decided the same day; the CLI now issues keys in the server's format from one
shared function, and earlier hex keys keep working (ADR 0170).

## What was checked and came out clean

**The refactors #554-#560**
- One `LazyPool` per store and authenticator (`store/pool.py:72-125`): same
  sizes and timeouts as before, opened once under a lock, `acquire` keeps the
  acquire timeout; `verify` still maps connection failures to
  `StoreUnavailable` (503), never 401.
- Shared key steps (`store/credential_sql.py`): `swap_agent_key`,
  `replace_org_key` and `insert_admin_key` run on the caller's transaction
  under the same row and advisory locks as before; audit rows carry the same
  fingerprints. `issue_admin_key` in the authenticator still writes no audit
  row, as before.
- Route guards on the routers (#521): I listed every route's dependencies
  from `build_router()`. All 39 `/v1/admin/*` routes and `/v1/metrics` carry
  `require_admin_key`, all 16 `/v1/portal/*` routes carry `require_agent_key`,
  and the public ones are only `/v1/health` and `/v1/liveness`.
- `HivemindApp.services` and `build_services_for` (#559): every runner still
  passes `require_stored_keys`; the MCP runners now also take the metrics
  cache lifetime from settings, which is harmless.
- Typed store errors (#518): both adapters raise `UnknownEntry` and
  `EntryNotActiveConflict` where the services now catch them.
- Input checks moved into the services (#519): `entry_draft` still takes the
  author from the key, resolves the scope and requires an agent identity;
  caller filters are validated in the read and search services.
- Front end (#557): every preview-then-apply dialog still sends the preview's
  `expected_*` guards (`admin/static/cleanup.js:97-105`,
  `portal/static/cleanup.js:44-50`, `admin/static/merge.js:173-175`, the
  offboard and retire dialogs); views are looked up in a `Map`; all API data
  still goes through `textContent`.
- OpenCode reminder helpers (#555): the same rule as the two copies it
  replaced.

**The rest**
- Access rules: `domain/access.py` and its SQL twin `visibility_clause`,
  `may_supersede` and the guarded supersede flip (fleet move and move to self
  races), feedback on own and inherited entries, pins, self-service cleanup and
  undo (another agent's cleanup is `not_found`), key lock (needs the key's own
  fingerprint), rename (every name column follows), registration (former names
  stay reserved).
- The new portal fleet activity (ADRs 0165, 0167): visibility applied in both
  CTEs, cache keyed by the whole `Visibility`, level 0 gets nothing.
- Proxy (`webapp.py`): allowlists match the whole path, dot segments are
  refused, segments are re-quoted, only three request headers go upstream and
  no key reaches a log.
- MCP over HTTP: `stateless_http=True` (`mcp/http.py:316`), so the per-request
  credential in the context var is the one the tool call runs with; a missing
  credential fails closed.
- Fuzzing: the ten MCP tools with random odd values (types, sizes, NUL,
  surrogates, dates, ids) as agent, privileged, admin, level 0 and org keys, on
  the memory store and on Postgres; every REST route with a JSON body or query
  parameters, with an agent and the admin key, on both stores. The only
  failure was finding 1.
- Dependencies: `pip-audit` on the locked tree and `npm audit` in
  `clients/typescript` find nothing.
- Static checks: bandit flags only SQL built from internal fragments, never a
  caller value; shellcheck on the plugin scripts flags `test -O` (supported by
  dash and busybox) and an intended literal `~`.
- CI: no untrusted `${{ github.event.* }}` in a `run:` step, no
  `pull_request_target`.
- Deployment: non-root image, read-only root file system, no privilege
  escalation, no service account token except in the bootstrap Job.
- Client packages: no redirects followed with the key, the key goes only in
  the `Authorization` header; reminder rules match the Stop hook.

Not raised again (accepted before): the weak-hash code scanning alert
(ADR 0086), and the items accepted in the 2026-11-28 review (OMP bash word
splitting, `--help` counted as a write, Responses `strict`).

## Minor note, no change proposed

`GET /v1/portal/fleet-activity` caches per key and `days`, and `days` runs
1-90, so one agent key can force up to 90 uncached reports in a row (the perf
check measured 133-248 ms each at 600k entries). The portal is on the internal
ingress and takes agent keys only, so I left it alone.
