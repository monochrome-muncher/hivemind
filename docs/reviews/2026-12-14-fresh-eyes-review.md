# Fresh-eyes review for bugs, security and drift

Date: 2026-12-14/15. Baseline: `077c16d` (main after #673; unreleased since 2.40.0: #669 to #673).
Asked for: a thorough review of the whole project with fresh eyes, looking for bugs and security
issues, especially ones that built up from many small changes over time. Earlier reviews
([2026-12-06](2026-12-06-full-review.md), [2026-12-10](2026-12-10-review-since-2.38.0.md),
[2026-12-11](2026-12-11-review-since-2.39.1.md)) and the weekly audit of 2026-12-14 are not
repeated.

## How

Seven independent reviewers, one per area, each told to look for drift (a check one surface has
and its twin lacks, a cache a later mutation forgets, a rule changed in the domain but not in the
SQL, a newer table an older path does not know) and to prove every finding with a probe:

1. Authorization parity across REST, MCP, the admin proxy, the portal proxy and the services.
2. Caches (every `TtlCache` user, the metrics and activity caches, the portal's own) and races.
3. Migrations 0030 to 0042 (up, step-by-step rollback with data, re-migrate, schema diff) and
   PgStore versus MemoryStore.
4. The admin panel and portal: proxy, allowlists, headers, every static module.
5. The agent plugin: hooks, `hivemind-as`, `hivemind-incognito`, per-harness wiring.
6. The `hivemind-memory` packages, the GitHub workflows, Docker, Kubernetes and config.
7. Service lifecycles in combination (rename, retirement, offboarding, merges, cleanup, redaction,
   dismissals) and input validation across surfaces, with a REST fuzz (1,565 requests) and an MCP
   fuzz of every argument.

Every fix was reviewed again by a separate reviewer before it went up; that review caught one
regression in the proxy fix (signed-out portal users could no longer request a key) and three
smaller gaps, all fixed before the PRs opened.

## Result

No high-severity issue. Two medium and a set of low ones, each fixed in its own PR. Most are drift:
a feature added later that an older path did not learn about.

| # | Severity | Finding | Fix |
|---|---|---|---|
| 1 | Medium | A portal fleet withdrawal re-checked only `active` in the store, so a memory moved to `self` or to another fleet after the service check was still withdrawn by the fleet-mate | #674 |
| 2 | Medium | Redaction left the Keep it reason readable (portal and admin) and did not count dismissal audit reasons; redaction predates dismissals | #675 (ADR 0205) |
| 3 | Medium | `hivemind-as` did not see an OpenCode v2 / KiloCode `mcp.servers.hivemind` hand entry, so a profile session ran as that entry's agent; also a caller `--settings` silently dropped a Claude profile, and the DeepSeek Harness `.env` check was narrower than the bundle's | #680 (ADR 0207) |
| 4 | Low | Three newer inputs skipped ADR 0040's bounds and gave a 500 on Postgres: undo `at` (reachable by a contributor agent), key-request `created_at`, `as_agent` with a NUL | #676 |
| 5 | Low | Owner aliases like `..`, `.` or `/lead` could never be offboarded through the admin proxy, and the key-less portal request lets anyone pick one | #677 (ADR 0206) |
| 6 | Low | The proxy's shared httpx client kept upstream cookies and replayed them for every user (latent: the API sets none); a non-ASCII forwarded header gave a bare 500 without security headers | #678 |
| 7 | Low | The portal's `fresh` bypass (ADR 0204) was set only by the drawer of the same list, so "Whole fleet" and near-copies stayed stale after actions elsewhere | #679 |
| 8 | Low | Incognito: Junie extra MCP folders still loaded the server; Codex spellings of the entry missed the override (a daemon-served session got the tools); Antigravity kept the key in the environment | #681 |
| 9 | Low | Python client limits were idle timeouts (a silent server hung it forever); TypeScript connect waited 300 s on two calls; a key with a trailing newline ended up in an exception and the DEBUG log; TS retried at once on a negative `Retry-After` | #682 |
| 10 | Low | Compose-only port variables were not on the strict-env allowlist, so exporting one stopped every local runner | #683 |
| 11 | Low | `check-backward-compat.sh` still ran only the 5 old `test_pgstore*` files and migrated the wrong database | #684 |
| 12 | Info | Name sorts on Postgres used the database collation, MemoryStore code-point order | #685 |
| 13 | Info | The portal cleanup accepted lurkers while ADR 0196 set a contributor floor on portal withdrawals | Owner kept cleanup open: ADR 0208 (this PR) |
| 14 | Info | The runbook's list of concurrently built indexes missed 0041's | Runbook (this PR) |

## Findings

### 1. Fleet withdrawal after the memory left the fleet (medium, #674)

`GovernanceService.withdraw_from_portal` checks `may_act_on_fleet_memory` on an earlier read
(`services/governance.py:113`), and `withdraw_entry_within_cap` re-checked only `state = 'active'`
(`store/pgstore/entries.py:138-141`, `:318-331`, `:551-574`; `memstore/entries.py:293-333`). The
supersede flip already guards the same race (`FLIP_SUPERSEDED`, ADR 0145), but the fleet
withdrawal of ADRs 0196 and 0201 came later and did not. Two reviewers reproduced it on Postgres
by holding the actor's cap lock: the author's move to self landed, then the lead's fleet
withdrawal, leaving `scope=self, state=withdrawn` audited `via: "fleet"`. The store now withdraws
only a `fleet` memory of the checked fleet, else 409 with no audit row and no cap used.

Left open on purpose: the fleet Keep it has the same check-then-act window. A stray dismissal
changes no content and the window is milliseconds; guarding it would add a store error on both
adapters and to the undo.

### 2. Redaction and Keep it reasons (medium, #675)

ADR 0125 wipes every free-text field and counts the audit reasons it cannot edit. Flag dismissals
(migration 0040) and their undo (0042) came later: `REDACT` never touched `flag_dismissals`
(`store/pgstore/entries.py:207-229`), and `REDACT_COUNT_WITHDRAW_REASONS` (`:222-227`) knew only
withdraw, restore and move to self. A probe redacted a memory whose Keep it reason quoted a
password; `GET /v1/portal/entries/{id}/flag-dismissal` (`services/governance.py:308-315`) and the
admin entry read still returned it.

### 3. Key profiles started as the wrong agent (medium, #680)

`child_role` in `bin/hivemind-as` (`:257-266`) treated only `mcp.hivemind` as a hand entry, while
`hivemind-incognito` (`:441`) and the OpenCode plugin (`opencode/hivemind.js:245`, `:310-312`)
also handle `mcp.servers.hivemind`. `hivemind-as` for Claude passed `--settings` before the
caller's arguments (`:541-545`) with no refusal; Claude keeps the last one. The DeepSeek Harness
`.env` check (`:513-514`) used `^` and `[[:space:]]` where the bundle's regex
(`cordis.patch.yml:37`) also takes CR, NBSP and other Unicode blanks. Each case was probed with a
fake HOME and a stub harness.

### 4 to 12

Each PR description has the evidence and the probe. In short:

- #676: `_required_at` (`services/governance.py:52`), `api/schemas/agents.py:45,81,88` and
  `api/schemas/entries.py:647` were the only date and text inputs the REST fuzz could turn into a
  5xx.
- #677: `validate_owner_alias` (`domain/validation.py:281`) against the proxy's dot-segment refusal
  (`webapp.py:267`) and the allowlist `admin/owners/[^/].*/offboard` (`admin/app.py:81`). Applied
  to new values only, so a stored odd alias still re-registers.
- #678: `httpx.AsyncClient(...)` with the default jar (`webapp.py:158`).
- #679: `views.js:170-213` in the portal; verified in Chromium before and after.
- #681: `hivemind-incognito:254-264`, `:342-360`, `:407-415`.
- #682: `clients/python/.../client.py:57`, `:278`, `:301`; `clients/typescript/src/client.ts:105`.
- #683: `config.py:504-511` against both compose files.
- #684: `scripts/check-backward-compat.sh:39`, `:50`.
- #685: `store/inheritance.py:15,23`, `pgstore/agents.py:61` and others; reproduced on an ICU
  en-US database.

## What holds

Checked and found sound, each with a probe or a full read:

- **Access**: every surface calls the same service gates; read, search, history, links and
  near-copies are visibility-filtered; not-visible and not-found answer alike; nothing caches a
  credential, so rename, retire, revoke and trust changes apply on the next call; dormant agents,
  the org key and the admin key's `fleet` refusal behave the same on REST, MCP and the portal.
- **Caches**: every cache keys on the reader's whole `Visibility`; `TtlCache`'s generation guard
  keeps a stale load out; the cross-replica bound is the TTL, as ADRs 0165, 0174 and 0204 accept.
- **Races**: pin caps (25 parallel pins gave exactly 10), withdraw versus supersede versus restore
  (30 rounds), key-request names, the fleet withdraw cap; agent row locks are taken in one order
  everywhere.
- **Migrations**: up to 0042, step-by-step rollback with data to 0034 and back, and a schema diff
  of "fresh to N" against "head rolled back to N" (identical for 0037 to 0041); the audit CHECKs
  equal the domain enums; three concurrent `hivemind-migrate` runs leave one clean chain.
- **Web**: no HTML sinks in any admin or portal module; CSP, frame and referrer headers on every
  reply; allowlists are full-match and cannot be widened with encoded slashes or dot segments; keys
  live in `sessionStorage` per app and never go into a URL; the CSV formula guard holds.
- **Plugin**: the JSONC reader matched OpenCode's parser on 1,500 fuzzed files; marker folders,
  hook input handling and the drift script hold.
- **Supply chain and deploy**: actions pinned by SHA, no `pull_request_target`, OIDC only in gated
  publish jobs, non-root read-only pods, public Ingress routes only `/mcp`, deploy by digest.
- **Clients**: cross-origin redirects never carry the key; Python and TypeScript agree on paging,
  error envelopes, retries and the reminder.

## Merge notes

The fix PRs are independent. #675, #677, #680 and this PR each add a row to `docs/adr/README.md`
(0205, 0206, 0207, 0208), and #676 and #677 both add tests to
`tests/unit/test_input_hardening_followups.py`; whichever merges later needs a trivial rebase.
