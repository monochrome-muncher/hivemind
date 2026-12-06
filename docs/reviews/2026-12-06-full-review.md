# Full review before 2.36.0

Date: 2026-12-06. Baseline: `c84811a` (main after #618; v2.35.0 is `64045ab`, so #617 and #618
are unreleased). Asked for: bug hunting, security flaws and maintainability over the whole
project, with extra care for what is not released yet. Builds on the
[deep security review](2026-11-30-deep-security-review.md), the
[bug and security hunt](2026-11-29-bug-security-hunt.md), the
[refactoring review](2026-12-04-refactoring-review.md), the
[adversarial review](2026-12-04-adversarial-review-since-2.34.3.md) and the
[plugins and harnesses review](2026-12-05-plugins-harnesses-review.md); what those settled is
not repeated.

## Result

The server is clean: no vulnerability and no correctness bug in the API, MCP tools, store,
migrations, admin panel or portal. Three bugs, all on the client side, each fixed in its own PR:

| # | Severity | Finding | Fix |
|---|---|---|---|
| 1 | Medium | `hivemind-as` ran an OpenCode, KiloCode or Codex session as the wrong agent when a server started under another profile was running | #619 |
| 2 | Low | `hivemind-as` missed a DeepSeek project `.env` that starts with a byte-order mark | #620 |
| 3 | Low | The Python client failed to connect when a server ends its tool list with an empty cursor | #621 |

`make check` and the full suite (5,058 passed, Postgres included) were green at the baseline.

## Findings

### 1. Key profiles and servers that outlive their launch (medium, #619)

`hivemind-as <profile> <harness>` puts the profile's key in the harness's environment
(`plugins/hivemind/bin/hivemind-as:224-232` at the baseline). Three harnesses can run the session
inside a server that is already running and kept the environment it was started with:

- an OpenCode v2 background service, and any OpenCode or KiloCode `attach`, `--server` or
  `--attach`;
- a KiloCode daemon;
- Codex 0.173 and later: interactive sessions run in the shared `codex app-server` daemon
  (`plugins/hivemind/DEVELOPING.md:647`). The app-server protocol has no field for a client's
  environment (`ThreadStartParams` in `codex app-server generate-json-schema`, 0.174.0: config
  overrides, cwd, model and the like), so the key the setup reads through
  `bearer_token_env_var` is the daemon's.

So `hivemind-as clientB opencode` with a service started under profile A ran as agent A, in A's
fleet, with nothing to say so. `hivemind-incognito` already refuses the same cases
(`hivemind-incognito:116`, `:125`, `:133`) after the 2026-12-05 harness check; `hivemind-as` had
no counterpart. The launcher now refuses them whenever it would put a key in the environment, and
names the way round (`--standalone`, `--no-daemon`, or stopping the server). `codex exec` runs
embedded and is let through. ADR 0177 amends ADR 0150.

Not checked live: the Codex TUI could not be driven headless in the sandbox (it waits on terminal
queries), so the Codex case rests on the documented 0.174.0 behaviour and the protocol schema. A
daemon started with `codex app-server daemon start` was confirmed to keep its own process and
record (`app-server-daemon/daemon.pid`, JSON with `"pid"`).

### 2. DeepSeek `.env` with a byte-order mark (low, #620)

The DeepSeek Harness bundle treats a project `.env` as naming Hivemind settings with
`/^[﻿\s]*(?:export\s+)?HIVEMIND_\w*\s*[=:]/im` (`plugins/hivemind/cordis.patch.yml:37`) and
then reads only `~/.dsh/.env`, the default agent. `hivemind-as` refuses a profile there, but its
own test (`hivemind-as:196`) did not skip a byte-order mark followed by blanks, so such a file
let a profile session start as the default agent.

### 3. Empty tool list cursor in the Python client (low, #621)

`clients/python/src/hivemind_memory/client.py:241` stopped paging only on `None`; the TypeScript
client stops on any falsy cursor (`clients/typescript/src/client.ts:84-89`). A server that ends
its list with `nextCursor: ""` made the Python client ask again with `""` and then refuse the
repeat as `invalid_reply`. Our server never pages, so only other servers or proxies are affected.
This was the info note of the [2026-12-05 review](2026-12-05-review-since-adversarial-review.md).

## Left to the owner

These change behaviour or need a live check, so they are not in a PR:

- **OpenCode and KiloCode hand entries beat a profile.** A `hivemind` entry in `opencode.json`
  or `kilo.jsonc` wins over the plugin's server (`plugins/hivemind/opencode/hivemind.js:244`), and
  the plugin warns only when its URL differs (`:88-97`). An entry with a literal key and the same
  URL keeps every profile session on that key without a word. The same class of problem as Junie
  (ADR 0176). A fix would be a warning, or a refusal in `hivemind-as`, when `HIVEMIND_PROFILE` is
  set and such an entry exists.
- **Hermes's host-wide gateway and profiles.** `hivemind-as` starts Hermes with `-p <profile>`
  (`hivemind-as:185-188`). The host-wide gateway serves every profile with the environment it
  started with; whether it reads each profile's `.env` per session was not checked. Worth a live
  check in the next harness run.
- **A live Codex TUI check** of finding 1 in the next harness run.

## What was checked and found sound

- **REST, fuzzed.** Every route in the OpenAPI document with nasty strings (NUL, lone
  surrogate, 5,000 characters, bidi controls, dot segments, encoded slashes), boundary integers
  and malformed bodies, as admin, contributor and privileged keys, on a migrated Postgres pool:
  about 7,500 requests, no 5xx.
- **Guards.** Every `/v1/admin/*` router carries `require_admin_key`, every `/v1/portal/*` route
  `require_agent_key` (`src/hivemind/api/routes/params.py:22-32`); the rest check the key kind in
  the service. `POST /v1/agents` checks org-or-admin in `AccessService.register`.
- **Visibility.** `visibility_clause` (`src/hivemind/store/pgstore/sql_common.py`) matches
  `entry_is_visible` (`src/hivemind/domain/access.py`) for every level, heirs included; no SQL is
  built from a caller's value.
- **Proxies.** Allowlists are full matches, dot segments refused and segments re-quoted
  (`src/hivemind/webapp.py:194-202`); only `x-api-key`, `content-type` and `accept` go upstream.
  The front ends have no `innerHTML`, `eval` or URL built from data; CSV export neutralises
  formulas (`src/hivemind/admin/static/csv.js:15`).
- **Migrations 0030 to 0038.** Rollbacks undo their migrations; 0030's rollback runs outside a
  transaction through the forward file's header; 0038's trigger keeps `tags` non-null (the column
  is `NOT NULL DEFAULT '{}'`). The plain index builds on `audit_log` in 0031, 0032 and 0035 hold a
  short `SHARE` lock on an append-only table, as their comments say.
- **Concurrency.** Retirements lock both agent rows in name order, so concurrent retirements
  cannot form a cycle; undo is one `DELETE`. Pins, renames and cleanups take their locks.
  Feedback `updated_at` always comes from the database clock (the services never set it).
- **Client packages.** No key in a repr, log, error or URL; httpx does not follow redirects and
  `fetch` drops `Authorization` across origins.

## Maintainability notes (no change proposed)

- Route parameters are bounded unevenly: some use `IdQuery`/`ActorQuery`, others are bare `str`
  (`src/hivemind/api/routes/pins.py:44`, `admin_entries.py:66-72`). The services validate every
  one, so this is consistency only.
- `GET /v1/admin/fleets/{fleet_id}/pins` reads the store from the route
  (`src/hivemind/api/routes/admin_entries.py:308`), the one place a route skips the service
  layer.
- `hivemind-as` now carries copies of four `hivemind-incognito` helpers. Kept as copies because
  each script is linked onto `PATH` on its own; a test keeps them identical, as for the DeepSeek
  resolver copies.
